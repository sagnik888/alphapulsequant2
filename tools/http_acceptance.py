"""Read-only loopback HTTP smoke from an installed Windows application.

Does not authenticate, mutate paper accounts, or place any orders.
"""
import json
import sys
from urllib import request,error
HOST='http://127.1.0.1:6080'
TESTS=[('/api/health',200),('/pro',200),('/api/data-source/diagnostics',200),
       ('/api/data-source/probe',200),('/api/system/readiness',200),
       ('/api/flows/status',200),('/api/macro/analyze?scenario=live',200),
       ('/api/macro/analyze?scenario=crude_spike',200),('/api/mcx/india',200),
       ('/api/mcx/refresh/status',200),
       ('/api/macro/analyze?scenario=custom',422),
       ('/api/macro/analyze?scenario=live&crude_chg_pct=5',422),
       ('/api/mcx/refresh',401,'POST'),
       ('/api/macro/refresh',401,'POST'),
       ('/api/flows/refresh',405),('/api/order/place',401)]

def run():
    failures=[]
    for check in TESTS:
        path,expected=check[:2]
        method=check[2] if len(check)>2 else 'GET'
        req=request.Request(HOST+path,method=method,headers={'User-Agent':'AlphaPulse-ReadOnlyAcceptance'})
        try:
            with request.urlopen(req,timeout=12) as response:
                code=response.status
                text=response.read(512_000)
        except error.HTTPError as exc:
            code=exc.code;text=exc.read(512_000)
        except Exception as exc:
            failures.append((path,'CONNECTION_ERROR',type(exc).__name__));continue
        if code!=expected:failures.append((path,code,'EXPECTED_'+str(expected)))
        elif path=='/api/health':
            try:
                if json.loads(text).get('release_build')!='7.2.30-integrity-research-hybrid':
                    failures.append((path,'WRONG_BUILD','CLOSE_OLD_SERVER'))
            except (ValueError,TypeError):failures.append((path,'INVALID_JSON',''))
        print(path,code,'PASS' if code==expected else 'FAIL')
    return failures

if __name__=='__main__':
    faults=run()
    print(f'{len(TESTS)-len(faults)}/{len(TESTS)} expected HTTP checks passed; failures={faults}')
    sys.exit(1 if faults else 0)
