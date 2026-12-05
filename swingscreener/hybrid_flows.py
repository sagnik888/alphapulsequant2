"""Operator FII/DII disclosure imports as UNVERIFIED read-only observations.

Source labels and a CSV uploaded by an operator never establish NSE authentication.
This module does not insert any values into the trusted FII/DII live-signal cache.
"""
import csv
import datetime as dt
import hashlib
import io
import math
from pathlib import Path
from .data import ist_now

MAX_BYTES=2_000_000

def parse_flow_csv(raw:bytes, *, today=None):
 today=today or ist_now().date()
 if not raw or len(raw)>MAX_BYTES:raise ValueError('CSV empty or exceeds 2 MiB')
 try:
  rows=list(csv.DictReader(io.StringIO(raw.decode('utf-8-sig'))))
 except (ValueError,UnicodeError,csv.Error) as exc:raise ValueError('Unreadable CSV') from exc
 if not rows or len(rows)>5000:raise ValueError('CSV has no records or exceeds 5000 records')
 hdr={str(x).lower().replace(' ','').replace('_',''):x for x in rows[0].keys() if x}
 def col(*opts):
  for name in opts:
   k=name.lower().replace(' ','').replace('_','')
   if k in hdr:return hdr[k]
  return None
 c,d,n,b,s,u=col('category','investor type'),col('date'),col('netvalue','net','netamount'),col('buyvalue','buyamount'),col('sellvalue','sellamount'),col('unit','units')
 if not(c and d and (n or (b and s)) and u):raise ValueError('Require category,date,netValue (or buyValue/sellValue),unit')
 dedup={}; conflicts=set(); rejected=0
 for row in rows:
  kind=str(row.get(c,'')).upper().strip()
  typ='fii' if kind in ('FII','FPI','FOREIGN INSTITUTIONAL INVESTORS') else 'dii' if kind in ('DII','DOMESTIC INSTITUTIONAL INVESTORS') else None
  unit=str(row.get(u,'')).strip().upper().replace(' ','').replace('_','')
  try: day=dt.date.fromisoformat(str(row.get(d,'')).strip())
  except ValueError:rejected+=1;continue
  if not typ or unit not in ('INRCRORE','INRCRORES','CRORE','CRORES') or day>today or (today-day).days>45:
   rejected+=1;continue
  def amt(field):
   x=float(str(row.get(field,'')).replace(',',''))
   return x if math.isfinite(x) else None
  try: value=amt(n) if n else amt(b)-amt(s)
  except (TypeError,ValueError,OverflowError):rejected+=1;continue
  if value is None or abs(value)>1_000_000:rejected+=1;continue
  key=(day.isoformat(),typ)
  if key in dedup and abs(dedup[key]-value)>1e-6:conflicts.add(key)
  else:dedup[key]=value
 for k in conflicts:dedup.pop(k,None)
 return {'status':'OPERATOR_CSV_UNAUTHENTICATED','source_verified':False,'live_signal_ready':False,
         'trusted_market_flows_cache_updated':False,
         'records':[{'date':d,'category':t,'net_crore':round(v,4)} for (d,t),v in sorted(dedup.items())],
         'accepted':len(dedup),'conflicts':len(conflicts),'rejected':rejected,
         'sha256':hashlib.sha256(raw).hexdigest(),
         'warning':'Requires independently verified NSE publication and an authenticated acquisition path for live trading decisions.'}

def preview_file(path:Path):
 try:
  if not path.is_file() or path.is_symlink():return {'status':'NO_OPERATOR_FILE','accepted':0,'source_verified':False,'records':[]}
  return parse_flow_csv(path.read_bytes())
 except (OSError,ValueError) as exc:return {'status':'INVALID_OPERATOR_FILE','error':str(exc),'accepted':0,'source_verified':False,'records':[]}
