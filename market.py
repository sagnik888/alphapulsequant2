"""Exchange-time and OHLC invariants. All timestamps here are UTC-aware ISO8601.
No candles or ticks are synthesized from sample/random prices.
"""
from datetime import datetime, date, timedelta, timezone
from zoneinfo import ZoneInfo
import struct
from math import isfinite

IST = ZoneInfo('Asia/Kolkata')
TF_MINUTES = {'1m':1,'3m':3,'5m':5,'10m':10,'15m':15,'30m':30,'1H':60,'4H':240,'1D':1440,'1W':10080}
ANGEL_INTERVAL = {'1m':'ONE_MINUTE','3m':'THREE_MINUTE','5m':'FIVE_MINUTE','10m':'TEN_MINUTE','15m':'FIFTEEN_MINUTE','30m':'THIRTY_MINUTE','1H':'ONE_HOUR','4H':'ONE_HOUR','1D':'ONE_DAY','1W':'ONE_DAY'}
MAX_DAYS = {'1m':25,'3m':50,'5m':90,'10m':90,'15m':180,'30m':180,'1H':350,'4H':350,'1D':1000,'1W':1825}
EXCHANGE_TYPE = {'NSE':1,'NFO':2,'BSE':3,'BFO':4,'MCX':5}

def parse_time(value):
    if isinstance(value,(int,float)):
        if not isfinite(value): raise ValueError('Invalid timestamp')
        return datetime.fromtimestamp(value / 1000 if value > 10_000_000_000 else value, timezone.utc)
    raw = str(value).strip().replace('Z','+00:00')
    try: dt = datetime.fromisoformat(raw)
    except ValueError: raise ValueError('Timestamp must include a timezone')
    if dt.tzinfo is None: raise ValueError('Naive timestamp rejected: add +05:30 or Z')
    return dt.astimezone(timezone.utc)

def utc_stamp(dt):
    return dt.astimezone(timezone.utc).isoformat(timespec='seconds').replace('+00:00','Z')

def ist_bucket(timestamp, timeframe):
    """Session-anchor intraday at 09:15 IST; handles 1h/4h partial bar at end, 1D daily, and 1W weekly."""
    dt = parse_time(timestamp).astimezone(IST)
    if timeframe not in TF_MINUTES: raise ValueError('Unsupported timeframe')
    if timeframe == '1W':
        monday = dt.date() - timedelta(days=dt.weekday())
        return utc_stamp(datetime(monday.year, monday.month, monday.day, 0, 0, tzinfo=IST))
    if timeframe == '1D':
        return utc_stamp(datetime(dt.year,dt.month,dt.day,0,0,tzinfo=IST))
    base = datetime(dt.year,dt.month,dt.day,9,15,tzinfo=IST)
    elapsed = int((dt - base).total_seconds() // 60)
    # Pre-open timestamps don't advance today's intraday bar.
    if elapsed < 0: raise ValueError('Tick predates 09:15 IST')
    # 09:15-15:30 NSE continuous market; don't append after-hours ticks to live bars.
    if elapsed >= 375: raise ValueError('Tick is outside the 09:15–15:30 IST cash session')
    interval = TF_MINUTES[timeframe]
    return utc_stamp(base + timedelta(minutes=(elapsed // interval) * interval))

def normalize_row(row):
    if isinstance(row,dict):
        stamp = row.get('time') or row.get('timestamp')
        fields=[row.get(k) for k in ('open','high','low','close','volume')]
    elif isinstance(row,(list,tuple)) and len(row) >= 5:
        stamp=row[0]; fields=[row[1],row[2],row[3],row[4],row[5] if len(row)>5 else 0]
    else: raise ValueError('Invalid OHLC row')
    values=[float(v) for v in fields]
    o,h,l,c,v=values
    if not all(map(isfinite,values)) or min(o,h,l,c) <= 0 or v < 0 or h+1e-8 < max(o,c,l) or l-1e-8 > min(o,c,h):
        raise ValueError('OHLC/volume invariants failed')
    return dict(time=utc_stamp(parse_time(stamp)),open=o,high=h,low=l,close=c,volume=v)

def unique_bars(rows):
    found={}
    for row in rows:
        r=normalize_row(row); found[r['time']]=r
    return [found[k] for k in sorted(found)]

def aggregate(rows, timeframe):
    if timeframe not in TF_MINUTES: raise ValueError('Unsupported timeframe')
    # Inputs from cache/provider may be unordered. In each bucket, the close
    # must be the latest trade/candle by exchange timestamp, not file order.
    chunks={}
    normalized=sorted((normalize_row(raw) for raw in rows),key=lambda r:r['time'])
    for bar in normalized:
        try: key=ist_bucket(bar['time'],timeframe)
        except ValueError: continue
        if key not in chunks:
            chunks[key]=dict(bar,time=key)
        else:
            dest=chunks[key]
            dest['high']=max(dest['high'],bar['high'])
            dest['low']=min(dest['low'],bar['low'])
            dest['close']=bar['close']
            dest['volume']+=bar['volume']
    return [chunks[k] for k in sorted(chunks)]

def merge_tick(bars, price, timestamp, timeframe, incremental_volume=None):
    """Update *same* timestamped bucket; never create one candle per quote.
    Volume delta must be verified incremental volume; never use total daily volume as bar volume.
    """
    if not isfinite(float(price)) or float(price)<=0: raise ValueError('Invalid LTP')
    key=ist_bucket(timestamp,timeframe)
    ordered=list(bars)
    if ordered and key < ordered[-1]['time']: return ordered,False
    volume=float(incremental_volume) if incremental_volume is not None else 0.0
    if not isfinite(volume) or volume<0: raise ValueError('Invalid volume increment')
    if ordered and ordered[-1]['time']==key:
        bar=dict(ordered[-1]); bar['high']=max(bar['high'],float(price)); bar['low']=min(bar['low'],float(price)); bar['close']=float(price); bar['volume']+=volume; ordered[-1]=bar
    else:
        ordered.append(dict(time=key,open=float(price),high=float(price),low=float(price),close=float(price),volume=volume))
    return ordered[-3000:], True

def decode_smart_packet(data):
    """Angel One WebSocket 2.0 little-endian binary protocol: see smartWebSocketV2.py.
    The price divisor is 100 for NSE/NFO/BSE/BFO; MCX instrument precision varies.
    MCX is deliberately not decoded until instrument-specific tick size is supplied.
    """
    if not isinstance(data,(bytes,bytearray)) or len(data)<51: return None
    mode,exchange=struct.unpack_from('<BB',data,0)
    if mode not in (1,2,3) or exchange not in (1,2,3,4): return None
    token=data[2:27].split(b'\x00',1)[0].decode('ascii','ignore')
    if not token.isdigit(): return None
    seq,timestamp,rawprice=struct.unpack_from('<qqq',data,27)
    if rawprice <= 0: return None
    result=dict(mode=mode,exchangeType=exchange,token=token,sequence=seq,
                timestamp=utc_stamp(parse_time(timestamp)) if timestamp>1000000000000 else None,
                price=rawprice/100)
    if len(data)>=123 and mode in (2,3):
        result['dayVolume']=struct.unpack_from('<q',data,67)[0]
        for name,offset in (('open',91),('high',99),('low',107),('prevClose',115)):
            result[name]=struct.unpack_from('<q',data,offset)[0]/100
    return result
