"""Optional Windows loopback + authenticated provider read-only probe acceptance.

No broker orders. Running without --probe-providers never requests upstream data.
Provider probe can be executed explicitly with --probe-providers after credentials
are configured; only status metadata is printed, never tokens.
"""
import argparse
import json
import sys
import time
from pathlib import Path
from urllib import request, error

BASE='http://127.1.0.1:6080'
CHECKS={
 '/api/health':200,
 '/api/system/readiness':200,
 '/api/data-source/diagnostics':200,
 '/api/flows/status':200,
 '/api/mcx/india':200,
 '/api/mcx/intelligence?scenario=live':200,
 '/api/mcx/intelligence?scenario=oil_spike':200,
 '/api/mcx/intelligence?scenario=unknown':422,
 '/api/macro/fred-reference':200,
 '/api/flows/operator-disclosure':200,
 '/api/hybrid/stock-macro-projection':200,
 '/api/backtest/cache-diagnostic':200,
 '/api/backtest/s1s2-universe?tf=15m&max_bars=300':200,
 '/api/backtest/s1s2-universe?tf=invalid':422,
 '/api/data-source/probe':200,
 '/pro':200,
}

def hit(path,method='GET',token=None):
 headers={'User-Agent':'AlphaPulseHybrid-ReadOnlyAcceptance/7.2.30'}
 if token:headers['X-AlphaPulse-Token']=token
 req=request.Request(BASE+path,headers=headers,method=method)
 try:
  with request.urlopen(req,timeout=25) as response:
   code=response.status;raw=response.read(512_000)
 except error.HTTPError as exc:
  code=exc.code;raw=exc.read(512_000)
 if path=='/pro':return code,{}
 try:data=json.loads(raw)
 except (ValueError,UnicodeError):data={}
 return code,data

def run(probe=False):
 failures=[]
 for path,expected in CHECKS.items():
  try:
   status,payload=hit(path)
   if status!=expected:failures.append((path,status,expected))
   elif path=='/api/health' and not str(payload.get('version','')).startswith('7.2.30'):failures.append((path,'VERSION_MISMATCH','7.2.30'))
   elif path=='/api/backtest/s1s2-universe?tf=15m&max_bars=300' and payload.get('data_source_policy')!='LOCAL_DATED_CACHE_ONLY_NO_NETWORK_ON_GET':failures.append((path,'NONLOCAL_CACHE_POLICY',''))
   print(('PASS' if status==expected else 'FAIL'),path,status)
  except Exception as exc:
   failures.append((path,type(exc).__name__,'NETWORK_OR_SERVER_ERROR'));print('FAIL',path,type(exc).__name__)
 if probe:
  token_file=Path(__file__).resolve().parents[1]/'output'/'operator_token.txt'
  try:token=token_file.read_text(encoding='utf-8').strip()
  except OSError:token=None
  if not token:
   failures.append(('provider_probe','TOKEN_NOT_CONFIGURED',''))
  else:
   try:
    code,payload=hit('/api/data-source/probe',method='POST',token=token)
    if code not in (200,202):failures.append(('provider_probe',code,'200/202'))
    else:
     for _ in range(20):
      time.sleep(.5)
      _,s=hit('/api/data-source/probe')
      if s.get('status') in ('COMPLETE','ERROR'):break
     print('PROVIDER_READ_ONLY_PROBE_STATUS',s.get('status','UNKNOWN'))
     print('PROVIDER_SOURCE_STATUSES',json.dumps(s.get('sources',{}),default=str)[:1800])
     if s.get('status')!='COMPLETE':failures.append(('provider_probe','NOT_COMPLETE',''))
   except Exception as exc:failures.append(('provider_probe',type(exc).__name__,''))
 print(f'RESULT: {len(CHECKS)-sum(1 for f in failures if f[0] in CHECKS)}/{len(CHECKS)} local checks; provider probe requested={probe}; failures={len(failures)}')
 return 1 if failures else 0

if __name__=='__main__':
 parser=argparse.ArgumentParser()
 parser.add_argument('--probe-providers',action='store_true',help='Explicit read-only broker/source probe; never places orders')
 args=parser.parse_args()
 sys.exit(run(args.probe_providers))
