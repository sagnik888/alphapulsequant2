"""NSE cash calendar 2026: conservative, explicit special-session opt-in.

Exchange circular NSE/CMTR/76941 (19 Oct 2026) declares Sunday 08 Nov 2026
special cash continuous session from 14:20 until 15:40 IST. The previous
enterprise build's 18:00-19:00 session was incorrect and MUST NOT be used.
These rules do not certify live exchange availability; verify future holidays.
"""
from datetime import datetime, date, time, timedelta
from zoneinfo import ZoneInfo
from pathlib import Path
import functools
import hashlib
import json
import os
import tempfile

IST = ZoneInfo('Asia/Kolkata')
NSE_CASH_HOLIDAYS_2026 = frozenset(date.fromisoformat(x) for x in (
 '2026-01-15', '2026-01-26', '2026-03-03', '2026-03-26', '2026-03-31',
 '2026-04-03', '2026-04-14', '2026-05-01', '2026-05-28', '2026-06-26',
 '2026-09-14', '2026-10-02', '2026-10-20', '2026-11-10', '2026-11-24', '2026-12-25'))

NSE_SPECIAL_SESSIONS_2026 = {
    date(2026,11,8): (time(14,20),time(15,40),'DIWALI_MUHURAT_NSE_CMTR_76941')
}


# 2026 exchange schedule is bundled. New years must be explicitly imported
# with source metadata; missing or corrupted years fail closed.
CALENDAR_FOLDER = Path(__file__).resolve().parent.parent / 'data' / 'exchange_calendars'


def validate_import_calendar(data: bytes) -> tuple[dict, bytes]:
    if not data or len(data)>100_000 or b'\x00' in data:
        raise ValueError('Calendar JSON empty or exceeds 100 KB')
    try:
        raw=json.loads(data.decode('utf-8-sig'))
    except (ValueError, UnicodeError) as ex:
        raise ValueError('Calendar must be valid UTF-8 JSON') from ex
    if not isinstance(raw,dict):
        raise ValueError('Calendar must be a JSON object')
    yr=raw.get('year')
    if type(yr) is not int or not 2027<=yr<=2036:
        raise ValueError('Calendar year must be 2027..2036; bundled 2026 is immutable')
    source=raw.get('source_document')
    if not isinstance(source,str) or not 10<=len(source.strip())<=300:
        raise ValueError('Identifiable exchange source_document is mandatory')
    holidays=raw.get('holidays')
    if not isinstance(holidays,list) or not holidays or len(holidays)>100:
        raise ValueError('Nonempty holiday list required (<=100)')
    dates=[]
    for value in holidays:
        if not isinstance(value,str) or date.fromisoformat(value).year!=yr:
            raise ValueError('Holiday dates must be YYYY-MM-DD in calendar year')
        dates.append(value)
    if len(set(dates))!=len(dates):
        raise ValueError('Duplicate exchange holiday')
    specials=[]
    for rec in raw.get('special_sessions',[]):
        if not isinstance(rec,dict) or set(rec)!={'date','open','close','reference'}:
            raise ValueError('Special session requires date/open/close/reference')
        d=date.fromisoformat(rec['date'])
        o=time.fromisoformat(rec['open']); c=time.fromisoformat(rec['close'])
        if d.year!=yr or not o<c or not 8<=len(str(rec['reference']))<=240:
            raise ValueError('Invalid special session metadata')
        specials.append({'date':d.isoformat(),'open':o.strftime('%H:%M'),
                         'close':c.strftime('%H:%M'),'reference':str(rec['reference'])})
    if len({x['date'] for x in specials})!=len(specials):
        raise ValueError('Duplicate special session')
    normalized={'year':yr,'source_document':source.strip(),'holidays':sorted(dates),
                'special_sessions':sorted(specials,key=lambda x:x['date']),
                'provenance':'USER_IMPORTED_EXCHANGE_REFERENCE_NOT_INDEPENDENTLY_VERIFIED'}
    payload=(json.dumps(normalized,sort_keys=True,separators=(',',':'))+'\n').encode('utf-8')
    return normalized,payload


def import_calendar(data: bytes) -> dict:
    value,payload=validate_import_calendar(data)
    CALENDAR_FOLDER.mkdir(parents=True,exist_ok=True)
    dest=CALENDAR_FOLDER/f'nse_cash_{value["year"]}.json'
    with tempfile.NamedTemporaryFile(mode='wb',dir=CALENDAR_FOLDER,delete=False,prefix='.nse-calendar-',suffix='.tmp') as f:
        staged=Path(f.name)
        f.write(payload)
    try:
        os.replace(staged,dest)
    finally:
        staged.unlink(missing_ok=True)
    _extra_calendars.cache_clear()
    return {'year':value['year'],'holiday_count':len(value['holidays']),
            'special_count':len(value['special_sessions']),
            'sha256':hashlib.sha256(payload).hexdigest(),
            'source_document':value['source_document'],
            'status':value['provenance'],'broker_verified':False}


@functools.lru_cache(maxsize=1)
def _extra_calendars() -> dict:
    result={}
    for path in sorted(CALENDAR_FOLDER.glob('nse_cash_*.json')) if CALENDAR_FOLDER.exists() else []:
        try:
            raw=path.read_bytes();parsed,normalized=validate_import_calendar(raw)
            if raw!=normalized or path.name!=f'nse_cash_{parsed["year"]}.json':
                continue
            result[parsed['year']]=parsed
        except (ValueError,OSError,UnicodeError,TypeError,KeyError):
            continue
    return result


def special_session_info(day:date):
    if not isinstance(day,date):raise TypeError('Expected local date')
    if day.year==2026:return NSE_SPECIAL_SESSIONS_2026.get(day)
    cal=_extra_calendars().get(day.year)
    if cal:
        for s in cal['special_sessions']:
            if s['date']==day.isoformat():
                return (time.fromisoformat(s['open']),time.fromisoformat(s['close']),s['reference'])
    return None


def is_regular_session(day:date)->bool:
    if not isinstance(day,date):raise TypeError('Expected local date')
    if day.year==2026:
        return day.weekday()<5 and day not in NSE_CASH_HOLIDAYS_2026
    cal=_extra_calendars().get(day.year)
    return bool(cal and day.weekday()<5 and day.isoformat() not in cal['holidays'])


def market_open(now=None,allow_special_sessions:bool=False)->bool:
    now=now or datetime.now(IST)
    if now.tzinfo is None:raise ValueError('Naive exchange timestamp rejected')
    local=now.astimezone(IST)
    special=special_session_info(local.date()) if allow_special_sessions else None
    if special:
        return special[0]<=local.time()<special[1]
    return is_regular_session(local.date()) and time(9,15)<=local.time()<time(15,30)


def last_completed_daily_session(now=None,allow_special_sessions:bool=False):
    now=now or datetime.now(IST)
    if now.tzinfo is None:raise ValueError('Naive exchange timestamp rejected')
    local=now.astimezone(IST)
    d=local.date()
    if not calendar_supported(d):
        # An older known session must not be treated as the latest completed
        # bar in a future year with no authenticated exchange holiday list.
        return None
    for _ in range(370):
        special=special_session_info(d) if allow_special_sessions else None
        if special and (d<local.date() or local.time()>=special[1]):
            return d
        if is_regular_session(d) and (d<local.date() or local.time()>=time(15,30)):
            return d
        d-=timedelta(days=1)
    return None


def calendar_supported(day: date) -> bool:
    """Only dates covered by an explicit local exchange-calendar edition."""
    return isinstance(day,date) and (day.year == 2026 or day.year in _extra_calendars())


def calendar_status(now=None) -> dict:
    now=now or datetime.now(IST)
    if now.tzinfo is None:
        raise ValueError('Naive calendar query')
    today=now.astimezone(IST).date()
    years=[2026]+list(sorted(_extra_calendars()))
    state=('2026_OFFICIAL_SOURCE_CURATED' if today.year==2026 else
           'USER_IMPORTED_REFERENCE_NOT_INDEPENDENTLY_VERIFIED' if today.year in _extra_calendars() else
           'EXCHANGE_CALENDAR_NOT_AVAILABLE_FOR_YEAR')
    return {'asof_ist_date':today.isoformat(),'covered_years':years,
            'today_covered':calendar_supported(today),
            'last_completed_session_available':calendar_supported(today),
            'status':state,
            'source_document':_extra_calendars().get(today.year,{}).get('source_document'),
            'broker_verified':False,
            'next_action':'Import the officially published exchange calendar for this year with source metadata' if not calendar_supported(today) else None}
