"""Read-only source reachability and schema probe for the operator's actual host.

No price observations are stored or promoted to research/trading feeds. All URLs
are fixed upstream providers. Headers, credentials and response bodies are
never included in returned diagnostics. This probe is operator-initiated only.
"""
from __future__ import annotations
import datetime as dt
import math
import os
import time
from zoneinfo import ZoneInfo

SOURCES = ('yahoo_usdinr', 'nse_cash_fii_dii', 'upstox_fii', 'upstox_dii')
# Probe the exact same Yahoo ticker that feeds the live Macro engine.
YAHOO_URL = 'https://query1.finance.yahoo.com/v8/finance/chart/INR=X'
NSE_URL = 'https://www.nseindia.com/api/fiidiiTradeReact'
UPSTOX_URL = 'https://api.upstox.com/v2/market/'


def _response_status(response):
    code = int(getattr(response, 'status_code', 0))
    if code in (401, 403): return 'AUTH_OR_ACCESS_DENIED'
    if code == 429: return 'RATE_LIMITED'
    if code != 200: return 'HTTP_ERROR'
    return None


def _valid_yahoo(data, today):
    if not isinstance(data, dict): return False
    chart=data.get('chart', {})
    items=chart.get('result') if isinstance(chart, dict) else None
    if not isinstance(items, list) or not items or not isinstance(items[0], dict): return False
    obj=items[0]
    stamps=obj.get('timestamp')
    ind=obj.get('indicators', {})
    quotes=ind.get('quote') if isinstance(ind, dict) else None
    closes=quotes[0].get('close') if isinstance(quotes,list) and quotes and isinstance(quotes[0],dict) else None
    if not isinstance(stamps,list) or not isinstance(closes,list):return False
    for stamp,close in reversed(list(zip(stamps,closes))):
        try:
            day=dt.datetime.fromtimestamp(int(stamp),dt.timezone.utc).date()
            price=float(close)
            if math.isfinite(price) and price>0 and 0 <= (today-day).days <= 14:return True
        except (ValueError,TypeError,OverflowError,OSError):continue
    return False


def _valid_nse(data, today):
    if isinstance(data,dict): data=data.get('data') or data.get('records')
    if not isinstance(data,list):return False
    valid=set()
    for rec in data:
        if not isinstance(rec,dict):continue
        label=str(rec.get('category','')).upper()
        cat='fii' if ('FII' in label or 'FPI' in label) else 'dii' if 'DII' in label else None
        if not cat:continue
        try:
            raw=str(rec.get('date',''))
            day=next((dt.datetime.strptime(raw,fmt).date() for fmt in ('%d-%b-%Y','%d/%m/%Y','%Y-%m-%d') if _matches_date(raw,fmt)),None)
            val=float(str(rec.get('netValue','')).replace(',',''))
            if day and math.isfinite(val) and 0 <= (today-day).days <=14:valid.add(cat)
        except (ValueError,TypeError,OverflowError):pass
    return valid=={'fii','dii'}


def _matches_date(raw, fmt):
    try:dt.datetime.strptime(raw,fmt);return True
    except ValueError:return False


def _valid_upstox(data,category,today):
    if not isinstance(data,dict) or data.get('status')!='success':return False
    rec=data.get('data')
    if isinstance(rec,dict):rec=rec.get('NSE_EQ|CASH')
    if isinstance(rec,dict):rec=[rec]
    if not isinstance(rec,list):return False
    for row in rec:
        if not isinstance(row,dict) or row.get('segment','NSE_EQ|CASH')!='NSE_EQ|CASH':continue
        try:
            ms=int(row.get('time_stamp',0))
            if not 1_500_000_000_000 <= ms <= 4_100_000_000_000:continue
            day=dt.datetime.fromtimestamp(ms/1000,dt.timezone.utc).astimezone(ZoneInfo('Asia/Kolkata')).date()
            buy=float(row['buy_amount']);sell=float(row['sell_amount'])
            if all(math.isfinite(x) and 0<=x<1e14 for x in (buy,sell)) and 0<=(today-day).days<=14:
                return True
        except (ValueError,TypeError,OverflowError,OSError,KeyError):continue
    return False


def probe_market_sources(*, http_get=None, today=None, timeout=4.0, token=None):
    """Return only access / schema diagnostics, never prices, URLs or secrets.

    Caller must authorize this operation; no background polling and no orders.
    This is deliberately *not* proof that all instruments or dates are covered.
    """
    warming_session = None
    if http_get is None:
        import requests
        warming_session=requests.Session()
        http_get=warming_session.get
    today=today or dt.datetime.now(ZoneInfo('Asia/Kolkata')).date()
    if not 0.5 <= float(timeout) <= 8.0:raise ValueError('PROBE_TIMEOUT_OUT_OF_RANGE')
    token=token if token is not None else (os.getenv('UPSTOX_ANALYTICS_TOKEN','').strip() or os.getenv('UPSTOX_ACCESS_TOKEN','').strip())
    out={}
    for name in SOURCES:
        if name.startswith('upstox') and not token:
            out[name]={'status':'TOKEN_NOT_CONFIGURED','validated_dated_payload':False}
            continue
        started=time.monotonic()
        try:
            if name=='yahoo_usdinr':
                response=http_get(YAHOO_URL,params={'range':'1mo','interval':'1d'},
                    headers={'User-Agent':'Mozilla/5.0 (compatible; AlphaPulseReadOnlyProbe/1.0)','Accept':'application/json'},timeout=timeout)
            elif name=='nse_cash_fii_dii':
                # Production NSE requests need exchange cookies / referer. An
                # unprimed one-off HTTP request can show a false ACCESS_DENIED
                # even when the regular flow-downloader succeeds. Injected
                # HTTP fixtures do not trigger any extra requests.
                if warming_session is not None:
                    try:
                        warming_session.get('https://www.nseindia.com',
                            headers={'User-Agent':'Mozilla/5.0'},timeout=timeout)
                        warming_session.get('https://www.nseindia.com/reports/fii-dii',
                            headers={'User-Agent':'Mozilla/5.0'},timeout=timeout)
                    except Exception:
                        pass
                response=http_get(NSE_URL,
                    headers={'User-Agent':'Mozilla/5.0','Accept':'application/json','Referer':'https://www.nseindia.com/reports/fii-dii'},timeout=timeout)
            else:
                category='fii' if name.endswith('fii') else 'dii'
                response=http_get(UPSTOX_URL+category,
                    params={'data_type':'NSE_EQ|CASH','interval':'1D'},
                    headers={'Authorization':'Bearer '+token,'Accept':'application/json'},timeout=timeout)
            error=_response_status(response)
            if error:
                out[name]={'status':error,'http_status':int(response.status_code),'validated_dated_payload':False}
            else:
                try:data=response.json()
                except (ValueError,TypeError):data=None
                valid=(_valid_yahoo(data,today) if name=='yahoo_usdinr' else
                       _valid_nse(data,today) if name=='nse_cash_fii_dii' else
                       _valid_upstox(data,category,today))
                out[name]={'status':'VALID_DATED_RESPONSE' if valid else 'INVALID_OR_STALE_RESPONSE',
                           'http_status':200,'validated_dated_payload':bool(valid)}
        except Exception as exc:
            out[name]={'status':'CONNECTION_ERROR','error_type':type(exc).__name__,
                       'validated_dated_payload':False}
        out[name]['elapsed_ms']=round((time.monotonic()-started)*1000)
    return {'read_only':True,'trading_data_updated':False,'live_orders_attempted':False,
            'probed_at_utc':dt.datetime.now(dt.timezone.utc).isoformat(),
            'probes':out,
            'interpretation':'One accepted dated response proves only this source/example endpoint, not the macro 6-factor set, full NSE coverage or trading entitlement.'}
