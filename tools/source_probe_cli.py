"""Run on the user's own Windows PC. Operator-triggered; no order endpoints."""
from pathlib import Path
import json
import os
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from swingscreener.provider_probe import probe_market_sources

ROOT=Path(__file__).resolve().parents[1]
# Adopt local .env only for permitted source-token names; never echo values.
p=ROOT/'.env'
if p.exists():
    for line in p.read_text(encoding='utf-8-sig',errors='replace').splitlines():
        if '=' not in line or line.lstrip().startswith('#'):continue
        k,v=line.split('=',1)
        if k.strip() in ('UPSTOX_ANALYTICS_TOKEN','UPSTOX_ACCESS_TOKEN'):
            os.environ.setdefault(k.strip(),v.strip().strip('"').strip("'"))
result=probe_market_sources(timeout=5.0)
out=ROOT/'output'/'provider_probe_results.json'
out.parent.mkdir(exist_ok=True)
out.write_text(json.dumps(result,indent=2,sort_keys=True),encoding='utf-8')
print(json.dumps(result,indent=2,sort_keys=True))
print('Read-only provider diagnostics saved:',out)
