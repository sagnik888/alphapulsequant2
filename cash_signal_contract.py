"""Read-only five-track bridge from completed AlphaPulse scanner jobs.

Only internal completed scanner results enter this ephemeral store. Captured
research events NEVER authorize paper orders, prove an authenticated fill, or
create calibrated probabilities. No user-facing endpoint can post candidates.
"""
from __future__ import annotations
from datetime import date,datetime,timedelta,timezone
from threading import RLock
from zoneinfo import ZoneInfo
import math
import re

IST=ZoneInfo('Asia/Kolkata')
_LOCK=RLock();_LATEST={}
KNOWN_SOURCES={'yahoo','angelone','upstox'}
BROKER_SOURCES={'angelone','upstox'}

def _positive(v):
    if isinstance(v,bool):return None
    try:x=float(v)
    except (ValueError,TypeError,OverflowError):return None
    return x if math.isfinite(x) and x>0 else None

def _symbol(v):
    s=str(v or '').upper().removesuffix('-EQ')
    return s if 1<=len(s)<=32 and re.fullmatch(r'[A-Z0-9&_-]+',s) else None

def _capture_scanner_dict(kind: str, result:dict, *,received_at:datetime|None=None,run_id:str='') ->dict:
    """Publish only source-annotated internally completed scanner result."""
    if kind not in ('swing','intraday') or not isinstance(result,dict):raise ValueError('Unknown scanner stream')
    now=received_at or datetime.now(timezone.utc)
    if now.tzinfo is None:raise ValueError('Timestamp must be timezone-aware')
    now=now.astimezone(timezone.utc)
    if result.get('synthetic') is not False or result.get('data_policy')!='REAL_ONLY':
        return {'accepted':0,'reason':'SCANNER_SOURCE_NOT_REAL_ONLY'}
    valid=[];rejected=0
    for raw in result.get('rows',[]):
        if not isinstance(raw,dict):rejected+=1;continue
        sym=_symbol(raw.get('symbol') or raw.get('key'))
        score=_positive(raw.get('score') or raw.get('convictionScore'))
        price=_positive(raw.get('price') or raw.get('close'))
        if not sym or score is None or not 0<score<=100 or price is None:
            rejected+=1;continue
        if kind=='swing':
            source=str(raw.get('source') or result.get('sources',{}).get(sym,'')).lower()
            if source not in KNOWN_SOURCES:rejected+=1;continue
            if raw.get('isTriggered') is not True or raw.get('tradePlanReady') is not True:
                rejected+=1;continue
            if raw.get('grade') not in ('A','B'):
                rejected+=1;continue
            day=str(raw.get('asof') or result.get('asof') or '')[:10]
            try:bar_day=date.fromisoformat(day)
            except ValueError:rejected+=1;continue
            gap=(now.astimezone(IST).date()-bar_day).days
            if gap<0 or gap>7:rejected+=1;continue
            valid.append({'symbol':sym,'score':score,'price':price,'bar_date_ist':day,
                'scanner_grade':raw.get('grade'),'setup':raw.get('setupCode') or raw.get('setup'),
                'source':source,'source_readiness':'DATED_DAILY_PRICE_RESEARCH_NOT_FRESH_BROKER_TICK',
                'not_order_eligible':True,'calibrated_win_probability':None,
                'scanner_result_key':str(raw.get('key') or sym)})
        else:
            source=str((result.get('sources') or {}).get(sym,'')).lower()
            if source not in BROKER_SOURCES or result.get('market_open') is not True:
                rejected+=1;continue
            label=str(raw.get('label') or '')
            if label not in ('INTRADAY DIP-BUY','ORB MOMENTUM LONG'):
                rejected+=1;continue
            try:
                start=datetime.fromisoformat(str(raw.get('bar_start_utc') or '').replace('Z','+00:00'))
                end=datetime.fromisoformat(str(raw.get('bar_end_utc') or '').replace('Z','+00:00'))
                session=date.fromisoformat(str(raw.get('session_date_ist') or ''))
                if start.tzinfo is None or end.tzinfo is None:raise ValueError('Missing source timezone')
                start=start.astimezone(timezone.utc);end=end.astimezone(timezone.utc)
                if start.astimezone(IST).date()!=session or (end-start).total_seconds()!=900:
                    raise ValueError('Inconsistent 15m candle')
                age=(now-end).total_seconds()/60
                if session!=now.astimezone(IST).date() or age < 0 or age > 15:
                    raise ValueError('Stale/incomplete 15m bar')
            except (TypeError, ValueError, OverflowError):rejected+=1;continue
            valid.append({'symbol':sym,'score':score,'price':price,'bar_at_ist':start.astimezone(IST).isoformat(),
               'bar_end_utc':end.isoformat(),'session_date_ist':session.isoformat(),
               'setup':label,'source':source,'source_readiness':'BROKER_AUTHENTICATED_COMPLETED_BAR_RESEARCH',
               'not_order_eligible':True,'calibrated_win_probability':None})
    with _LOCK:
        _LATEST[kind]={'received_at':now,'run_id':run_id,'candidates':valid,'rejected':rejected,
                        'source_count':len(result.get('rows',[]))}
    return {'accepted':len(valid),'rejected':rejected}

def snapshot(kind:str,*,asof:str,now:datetime|None=None,limit:int=25)->dict:
    if kind not in ('swing','intraday'):raise ValueError('Unknown track')
    now=now or datetime.now(timezone.utc)
    if now.tzinfo is None:raise ValueError('Timestamp must be timezone-aware')
    date.fromisoformat(asof)
    with _LOCK:state=dict(_LATEST.get(kind) or {})
    missing={'status':'MISSING_AUTHENTICATED_PRICE_EVENT_DATA','candidates':[],
             'source_readiness':'RUN_SOURCE_VALIDATED_SCANNER_FIRST'}
    if not state:return missing
    age=(now.astimezone(timezone.utc)-state['received_at']).total_seconds()/60
    if age<0 or age>(60 if kind=='swing' else 5):
        return {'status':'STALE_SCANNER_SNAPSHOT','candidates':[],
                'source_readiness':'RE_RUN_SCANNER','capture_age_minutes':round(age,2)}
    current_date=now.astimezone(IST).date()
    if date.fromisoformat(asof)<current_date:
        return {'status':'HISTORICAL_RESEARCH_NO_SAME_DAY_SIGNAL','candidates':[],
                'source_readiness':'TRACK_ASOF_PREDATES_CAPTURED_SCAN'}
    rows=[dict(x) for x in state['candidates']]
    if kind=='swing':
        rows=[x for x in rows if 0<=(current_date-date.fromisoformat(x['bar_date_ist'])).days<=7]
    else:
        from swingscreener.sessions import market_open
        if not market_open(now):
            return {'status':'CASH_MARKET_CLOSED','candidates':[],
                    'source_readiness':'BROKER_BAR_NOT_A_CURRENT_MARKET_SIGNAL'}
    rows.sort(key=lambda x:(-x['score'],x['symbol']))
    return {'status':('SCANNER_RESEARCH_CANDIDATES_NOT_TRADE_SIGNALS' if rows else 'NO_QUALIFIED_SOURCE_DATED_SIGNALS'),
            'candidates':rows[:limit],'source_readiness':'INTERNAL_COMPLETED_SCANNER_ONLY',
            'run_id':state['run_id'],'captured_at_utc':state['received_at'].isoformat(),
            'rejected_input_rows':state['rejected'],'calibrated_probability':None}

def reset_for_tests():
    with _LOCK:_LATEST.clear()


def capture(kind: str, result_or_candidates, *, received_at: datetime | None = None, run_id: str = '',
            clock: datetime | None = None, market_open: bool = True, max_latency_minutes: int = 45) -> dict:
    """Unified signal contract supporting both v7.2.13 scanner result dicts and v7.2.0 candidate lists."""
    if isinstance(result_or_candidates, dict):
        return _capture_scanner_dict(kind, result_or_candidates, received_at=received_at or clock, run_id=run_id)
    now_utc = clock or received_at or datetime.now(timezone.utc)
    if now_utc.tzinfo is None:
        raise ValueError("clock must be timezone-aware")
    now_ist = now_utc.astimezone(IST)
    today_ist = now_ist.date()
    accepted = []
    rejected = []
    for item in (result_or_candidates or []):
        if not isinstance(item, dict):
            rejected.append({"item": str(item), "reason": "INVALID_RECORD"})
            continue
        sym = str(item.get("symbol") or item.get("key") or item.get("ticker") or "").strip().upper()
        if not sym:
            rejected.append({"symbol": "", "reason": "MISSING_SYMBOL"})
            continue
        if bool(item.get("synthetic", False)):
            rejected.append({"symbol": sym, "reason": "SYNTHETIC_FORBIDDEN"})
            continue
        src = str(item.get("source") or "").strip().lower()
        if not src or src in ("synthetic", "demo", "fake", "unknown"):
            rejected.append({"symbol": sym, "reason": "UNVERIFIED_SOURCE"})
            continue
        if str(kind).lower() == "intraday":
            if not market_open:
                rejected.append({"symbol": sym, "reason": "MARKET_CLOSED"})
                continue
            sess_date_str = str(item.get("session_date_ist") or "").strip()
            bar_start_str = str(item.get("bar_start_utc") or item.get("bar_start_ist") or "").strip()
            bar_end_str = str(item.get("bar_end_utc") or item.get("bar_end_ist") or "").strip()
            raw_bt = str(item.get("bar_time") or "").strip()
            if not sess_date_str and not bar_start_str and re.fullmatch(r"\d{1,2}:\d{2}(:\d{2})?", raw_bt):
                rejected.append({"symbol": sym, "bar_time": raw_bt, "reason": "MISSING_ACTUAL_CANDLE_DATE_HHMM_ONLY"})
                continue
            parsed_date: date | None = None
            if sess_date_str:
                try: parsed_date = date.fromisoformat(sess_date_str[:10])
                except ValueError: parsed_date = None
            elif len(raw_bt) >= 10 and re.match(r"^\d{4}-\d{2}-\d{2}", raw_bt):
                try: parsed_date = date.fromisoformat(raw_bt[:10])
                except ValueError: parsed_date = None
            elif bar_start_str:
                try: parsed_date = datetime.fromisoformat(bar_start_str.replace("Z", "+00:00")).astimezone(IST).date()
                except ValueError: parsed_date = None
            if parsed_date is None:
                rejected.append({"symbol": sym, "reason": "UNPARSEABLE_CANDLE_DATE"})
                continue
            if parsed_date != today_ist:
                rejected.append({"symbol": sym, "session_date_ist": parsed_date.isoformat(), "expected_date_ist": today_ist.isoformat(), "reason": "STALE_PRIOR_SESSION_INTRADAY_BAR"})
                continue
            if bar_end_str:
                try:
                    dt_end = datetime.fromisoformat(bar_end_str.replace("Z", "+00:00")).astimezone(timezone.utc)
                    if dt_end > now_utc:
                        rejected.append({"symbol": sym, "reason": "UNCOMPLETED_INTRADAY_BAR"})
                        continue
                    age_min = (now_utc - dt_end).total_seconds() / 60.0
                    if age_min > max_latency_minutes:
                        rejected.append({"symbol": sym, "age_minutes": round(age_min, 1), "reason": "STALE_INTRADAY_LATENCY_EXCEEDED"})
                        continue
                except ValueError:
                    rejected.append({"symbol": sym, "reason": "INVALID_BAR_END_TIMESTAMP"})
                    continue
        accepted.append({**item, "symbol": sym, "track": kind, "captured_at_utc": now_utc.isoformat(), "paper_order_eligible": False})
    return {
        "ok": True, "track": kind, "accepted_count": len(accepted), "rejected_count": len(rejected),
        "accepted": accepted, "rejected": rejected, "paper_order_eligible": False,
    }
