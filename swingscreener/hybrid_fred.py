"""Official FRED *reference series*, not automatically interchangeable futures.

Only DEXINUS has the exact 'INR per USD' identity usable as an optionally enabled
indicative USDINR macro fallback. Spot Brent/HH are visibly proxy-only and never
fill a Brent futures / NG futures channel.
"""
from __future__ import annotations
import io
import os
from datetime import timedelta
import pandas as pd
from .data import ist_now
from .ratelimit import get_limiter, clamp_utilization

SERIES={
 'usdinr':('DEXINUS','INR/USD','FX_REFERENCE_INDICATIVE','FX_RATE_INR_PER_USD'),
 'us10y':('DGS10','pct','TREASURY_YIELD_REFERENCE','10Y_CONSTANT_MATURITY_MARKET_YIELD'),
 'us3m_discount':('DTB3','pct','TREASURY_DISCOUNT_BASIS_REFERENCE','3M_BILL_DISCOUNT_RATE_NOT_FED_TARGET'),
 'brent_spot':('DCOILBRENTEU','USD/barrel','SPOT_REFERENCE_NOT_FUTURES','EIA_BRENT_EUROPE_SPOT'),
 'wti_spot':('DCOILWTICO','USD/barrel','SPOT_REFERENCE_NOT_FUTURES','EIA_WTI_CUSHING_SPOT'),
 'henry_hub_spot':('DHHNGSP','USD/MMBtu','SPOT_REFERENCE_NOT_FUTURES','EIA_HENRY_HUB_SPOT'),
}

def fetch_reference(key:str,cfg=None,*,http_get=None):
 if key not in SERIES:raise ValueError('Unknown FRED reference series')
 if os.environ.get('PYTEST_CURRENT_TEST') and os.environ.get('ALPHAPULSE_FRED_TEST_NETWORK')!='1' and http_get is None:
  raise RuntimeError('FRED_NETWORK_DISABLED_IN_TESTS')
 from urllib.parse import urlparse
 import requests
 sid,unit,cls,identity=SERIES[key]
 if http_get is None:http_get=requests.get
 get_limiter('fred_treasury',clamp_utilization(getattr(cfg,'api_utilization',.925))).acquire()
 start=(ist_now().date()-timedelta(days=180)).isoformat()
 url='https://fred.stlouisfed.org/graph/fredgraph.csv'
 res=http_get(url,params={'id':sid,'cosd':start},timeout=(3,8),
              headers={'Accept':'text/csv','User-Agent':'AlphaPulseQuant/7.2.30 (read-only reference research)'})
 if res.status_code!=200 or not res.text or res.text.lstrip().startswith(('<','{')):
  raise ValueError('FRED_INVALID_HTTP_OR_BODY')
 frame=pd.read_csv(io.StringIO(res.text))
 # FRED graph CSV commonly uses 'observation_date'; older exports use 'DATE'.
 # Whichever header is present, demand the *exact* requested series ID.
 date_column=next((c for c in ('observation_date','DATE') if c in frame.columns),None)
 if not date_column or sid not in frame.columns:
  raise ValueError('FRED_UNEXPECTED_SERIES_ID_OR_SCHEMA')
 dates=pd.to_datetime(frame[date_column],errors='coerce')
 values=pd.to_numeric(frame[sid],errors='coerce')
 valid=dates.notna() & values.notna() & (values>0) & (dates.dt.date<=ist_now().date())
 if not valid.any():raise ValueError('FRED_NO_VALID_DATED_ROWS')
 tmp=pd.DataFrame({'close':values[valid].astype(float).to_numpy()},index=dates[valid].dt.normalize())
 lo=tmp.groupby(level=0)['close'].min();hi=tmp.groupby(level=0)['close'].max()
 if ((hi/lo)>1.005).any():raise ValueError('FRED_CONFLICTING_SAME_DATE_OBSERVATIONS')
 tmp=tmp.groupby(level=0).last().sort_index()
 if len(tmp)<22 or (ist_now().date()-tmp.index[-1].date()).days>10:
  raise ValueError('FRED_INSUFFICIENT_OR_STALE_HISTORY')
 return {'series':sid,'unit':unit,'reference_class':cls,'benchmark_identity':identity,
         'asof':tmp.index[-1].date().isoformat(),'value':float(tmp['close'].iloc[-1]),
         'observation_count':len(tmp),'source':'FRED_OFFICIAL_DAILY','can_substitute_futures':False,
         'bars':tmp,'can_trigger_trade':False}

def as_macro_usdinr_daily(cfg=None):
 """Only allowed core fallback: FRED DEXINUS *indicative* daily FX reference."""
 rec=fetch_reference('usdinr',cfg)
 return rec['bars'],rec
