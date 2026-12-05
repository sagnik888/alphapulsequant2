"""v7.2.2 cash-only evidence-gated setup laboratory.

Consumes independently supplied chronological bars and source metadata. No network,
user accounts, order creation or cash movements. All outputs are research hypotheses.
A strict VCP uses confirmed historical swing pivots, rather than nested range sizes.
"""
from __future__ import annotations
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
import math
import numpy as np
import pandas as pd

IST=ZoneInfo('Asia/Kolkata')

def _bars(rows, *, minimum=20, maximum=1200):
    if not isinstance(rows,list) or not minimum<=len(rows)<=maximum:
        raise ValueError(f'Require {minimum}..{maximum} chronological authentic OHLCV observations')
    clean=[]
    for row in rows:
        if not isinstance(row,dict) or not all(k in row for k in ('time','open','high','low','close','volume')):
            raise ValueError('Bar requires time/open/high/low/close/volume')
        try:
            ts=datetime.fromisoformat(str(row['time']).replace('Z','+00:00'))
            if ts.tzinfo is None: raise ValueError('Bar timestamp must include explicit UTC offset')
            vals=[float(row[k]) for k in ('open','high','low','close','volume')]
        except (ValueError,TypeError,OverflowError) as e:
            raise ValueError('Invalid timestamp or numerical OHLCV') from e
        o,h,l,c,v=vals
        if not all(map(math.isfinite,vals)) or min(o,h,l,c)<=0 or v<0 or l>min(o,c) or h<max(o,c):
            raise ValueError('Nonfinite/inconsistent OHLCV')
        clean.append((ts.astimezone(timezone.utc),o,h,l,c,v))
    if any(a[0]>=b[0] for a,b in zip(clean,clean[1:])):
        raise ValueError('Duplicate or unsorted bars')
    return pd.DataFrame(clean,columns=['time','open','high','low','close','volume'])

def _pivot_indices(arr, window, kind):
    # Confirm a swing only after `window` bars have closed to its right.
    out=[]
    for i in range(window,len(arr)-window):
        block=arr[i-window:i+window+1]
        if (kind=='high' and arr[i]==max(block) and list(block).count(arr[i])==1) or \
           (kind=='low' and arr[i]==min(block) and list(block).count(arr[i])==1):
            out.append(i)
    return out

def strict_vcp(payload):
    d=_bars(payload.get('daily_bars'),minimum=70)
    pivot_window=int(payload.get('pivot_window',2))
    if not 2<=pivot_window<=5: raise ValueError('pivot_window must be 2..5')
    # Analyze pre-breakout base, so the breakout bar cannot create a pivot.
    base=d.iloc[-91:-1] if len(d)>91 else d.iloc[:-1]
    highs=_pivot_indices(base.high.tolist(),pivot_window,'high')
    lows=_pivot_indices(base.low.tolist(),pivot_window,'low')
    pairs=[]
    for hi in highs:
        next_hi=next((x for x in highs if x>hi),len(base))
        candidates=[lo for lo in lows if hi<lo<next_hi]
        if candidates:
            lo=candidates[0]
            depth=(float(base.high.iloc[hi])-float(base.low.iloc[lo]))/float(base.high.iloc[hi])
            if 0<depth<=0.60:pairs.append((hi,lo,depth))
    # Need two or three distinct, NON-overlapping swing-high to subsequent swing-low legs.
    best=[]
    for start in range(max(0,len(pairs)-5),len(pairs)):
        chain=[]
        for item in pairs[start:]:
            if chain and item[0]<=chain[-1][1]:continue
            if chain and item[2]>=chain[-1][2]*0.95:break
            chain.append(item)
            if len(chain)>=4:break
        if len(chain)>len(best):best=chain
    contractions=best[-4:]
    vol=base.volume
    dry=float(vol.iloc[-5:].mean()/vol.iloc[-50:].mean()) if len(vol)>=50 and vol.iloc[-50:].mean()>0 else math.nan
    pivot=float(base.high.iloc[-20:].max())
    latest=d.iloc[-1]
    rv=float(latest.volume/vol.iloc[-20:].mean()) if vol.iloc[-20:].mean()>0 else math.nan
    structure=len(contractions)>=2 and all(contractions[i][2]<contractions[i-1][2]*0.95 for i in range(1,len(contractions)))
    tight=bool(contractions and contractions[-1][2]<=0.12)
    dry_ok=math.isfinite(dry) and dry<=0.75
    breakout=float(latest.close)>pivot and math.isfinite(rv) and rv>=1.5
    confirmed=bool(structure and tight and dry_ok and breakout)
    return {'status':'CONFIRMED_STRUCTURE' if confirmed else 'UNCONFIRMED_WATCH',
        'vcp_confirmed':confirmed,'swing_legs':len(contractions),
        'contraction_depth_pct':[round(x[2]*100,2) for x in contractions],
        'pivot_price':round(pivot,4),'breakout_close':float(latest.close),
        'breakout_rvol':round(rv,3) if math.isfinite(rv) else None,
        'dry_volume_ratio':round(dry,3) if math.isfinite(dry) else None,
        'checks':{'nonoverlap_progressive':bool(structure),'last_depth_le_12pct':tight,
                  'volume_dry_le_75pct':dry_ok,'breakout_close_and_rvol':bool(breakout)},
        'data_end_utc':latest.time.isoformat(),'paper_order_eligible':False,
        'note':'Distinct confirmed pivots only; heuristic research, not certified predictive alpha.'}

def pocket_pivot(payload):
    d=_bars(payload.get('daily_bars'),minimum=45)
    latest=d.iloc[-1]; hist=d.iloc[-11:-1]
    down=hist[hist.close<hist.close.shift(1)]
    # Evaluate prior DOWN days against the preceding day's close in the original series.
    prev=d.close.shift(1).iloc[-11:-1]
    downvol=hist.volume[hist.close.to_numpy()<prev.to_numpy()]
    max_down=float(downvol.max()) if len(downvol) else None
    ema10=d.close.ewm(span=10,adjust=False,min_periods=10).mean()
    sma20=d.close.rolling(20).mean()
    near=abs(float(latest.close)/float(ema10.iloc[-1])-1)<=0.05 or abs(float(latest.close)/float(sma20.iloc[-1])-1)<=0.05
    rising=bool(ema10.iloc[-1]>ema10.iloc[-6]); up=bool(latest.close>d.close.iloc[-2] and latest.close>=latest.open)
    base=float(d.high.iloc[-41:-1].max())
    not_extended=bool(latest.close<=base*1.08)
    volume=bool(max_down is not None and latest.volume>max_down)
    confirmed=bool(volume and near and rising and up and not_extended)
    return {'status':'CONFIRMED_STRUCTURE' if confirmed else 'UNCONFIRMED_WATCH','pocket_pivot_confirmed':confirmed,
        'checks':{'volume_exceeds_max_prior_10_down_days':volume,'near_ema10_or_sma20':near,
                  'ema10_rising':rising,'up_day':up,'no_8pct_base_extension':not_extended},
        'prior_down_day_max_volume':max_down,'source_end_utc':latest.time.isoformat(),
        'paper_order_eligible':False,'note':'Daily base context only; source provenance must be independently established.'}

def mtf_confluence(payload):
    # Caller cannot pass booleans to claim an independent timeframe: bars are required.
    week=_bars(payload.get('weekly_bars'),minimum=45,maximum=600)
    day=_bars(payload.get('daily_bars'),minimum=220)
    intr=_bars(payload.get('intraday_15m_bars'),minimum=60,maximum=1200)
    asof=datetime.fromisoformat(str(payload.get('asof_utc','')).replace('Z','+00:00'))
    if asof.tzinfo is None:raise ValueError('asof_utc must be offset-aware')
    asof=asof.astimezone(timezone.utc)
    if any(x.time.iloc[-1]>=asof for x in [week,day,intr]):raise ValueError('No future/open bars in confluence')
    # 15m candles must represent an NSE/BSE cash regular-session grid.
    from datetime import time as clock_time
    intra_ist=[ts.astimezone(IST) for ts in intr.time]
    for ts in intra_ist:
        if ts.weekday()>=5 or not clock_time(9,15)<=ts.time()<clock_time(15,30) or ts.minute%15!=0 or ts.second!=0:
            raise ValueError('15m bar outside ordinary cash market session or off 15m grid')
    it=intr.time.iloc[-1]
    if (asof-it)>timedelta(minutes=60) or (asof-it)<timedelta(minutes=15):
        raise ValueError('15m input is open or stale relative to asof_utc')
    if it.astimezone(IST).date()!=asof.astimezone(IST).date():
        raise ValueError('Intraday bar belongs to different IST session')
    if (asof-day.time.iloc[-1])>timedelta(days=7) or (asof-week.time.iloc[-1])>timedelta(days=16):
        raise ValueError('Daily/weekly evidence stale')
    wc=week.close; dc=day.close; ic=intr.close
    wbool=bool(wc.iloc[-1]>wc.ewm(span=10,adjust=False).mean().iloc[-1]>wc.ewm(span=40,adjust=False).mean().iloc[-1])
    dbool=bool(dc.iloc[-1]>dc.rolling(50).mean().iloc[-1]>dc.rolling(200).mean().iloc[-1])
    im20=ic.ewm(span=20,adjust=False).mean()
    ibool=bool(ic.iloc[-1]>im20.iloc[-1] and im20.iloc[-1]>im20.iloc[-4])
    score=sum((wbool,dbool,ibool))
    return {'status':'TRUE_1W_1D_15M_OBSERVED','mtf_score':score,'mtf_3_of_3':score==3,
      'components':{'weekly_closed':wbool,'daily_closed':dbool,'15m_closed':ibool},
      'asof_utc':asof.isoformat(),'intraday_bar_start_utc':it.isoformat(),
      'observed_sources_only':True,'paper_order_eligible':False,
      'warning':'Supplier data not authenticated by this calculation. The existing daily proxy is a separate field.'}

def evaluate(method,payload):
    if not isinstance(payload,dict):raise ValueError('JSON object required')
    methods={'strict-vcp':strict_vcp,'pocket-pivot':pocket_pivot,'true-mtf':mtf_confluence}
    if method not in methods:raise ValueError('Unknown strategy research method')
    return methods[method](payload)
