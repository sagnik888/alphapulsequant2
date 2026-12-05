"""Explicit Windows-host read-only refresh for the full Macro, metals and Flows dataset.

Use when server background provider requests are blocked or when validating
Upstox/Yahoo/NSE access. Never submits orders. Saves a redacted data-quality
report; quote caches remain subject to normal dated source qualifications.
"""
from __future__ import annotations
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

CREDENTIAL_ENV={'UPSTOX_ANALYTICS_TOKEN','UPSTOX_ACCESS_TOKEN','ANGELONE_API_KEY',
                'ANGELONE_CLIENT_CODE','ANGELONE_PASSWORD','ANGELONE_TOTP_SECRET',
                'MACRO_BROKER_MAP','MCX_BROKER_MAP','MCX_BROKER_AUTO'}


def load_local_source_configuration(path: Path):
    """Load only source-related .env keys, never display or persist token contents."""
    if not path.is_file():return
    for line in path.read_text(encoding='utf-8-sig',errors='replace').splitlines():
        if '=' not in line or line.lstrip().startswith('#'):continue
        k,v=line.split('=',1);k=k.strip()
        if k in CREDENTIAL_ENV:
            os.environ.setdefault(k,v.strip().strip('"').strip("'"))


def refresh_market_sources(root: Path=ROOT):
    from swingscreener.config import Config
    from swingscreener.macro import fetch_live_macro_indicators, refresh_official_rbi_policy, MACRO_TICKERS
    from swingscreener.metal_macro import METALS
    from swingscreener.flows import market_flows, download_deals, flows_snapshot
    from swingscreener.mcx_india import mcx_snapshot

    cfg=Config(cache_dir=str(root/'cache'), deals_dir=str(root/'data'/'deals'))
    load_local_source_configuration(root/'.env')
    started=datetime.now(timezone.utc).isoformat()
    issues=[]
    try:
        policy=refresh_official_rbi_policy(cfg)
    except Exception as exc:
        policy={'status':'PROVIDER_ERROR','error_type':type(exc).__name__}
    try:
        macro=fetch_live_macro_indicators(cfg,force=True)
    except Exception as exc:
        issues.append('MACRO_'+type(exc).__name__)
        macro={'factor_quality':{},'factor_coverage':'0/6','metal_coverage':'0/5',
               'missing_factors':list(MACRO_TICKERS),'qualified_metals':[]}
    try:
        market_flows(cfg,download=True)
    except Exception as exc:
        issues.append('FII_DII_'+type(exc).__name__)
    try:
        download_deals(cfg)
    except Exception as exc:
        issues.append('DEALS_'+type(exc).__name__)
    try:
        flow=flows_snapshot(cfg,refresh=False)
    except Exception as exc:
        issues.append('FLOW_STATUS_'+type(exc).__name__)
        flow={}

    try:
        mcx=mcx_snapshot(cfg,root=root/'data'/'mcx_import',broker=True)
    except Exception as exc:
        issues.append('MCX_'+type(exc).__name__)
        mcx={'dated_coverage':'0/7','commodities':{},'errors':[{'reason':type(exc).__name__}]}

    factors={}
    for factor in MACRO_TICKERS:
        m=(macro.get('factor_quality') or {}).get(factor) or {}
        factors[factor]={
            'status':m.get('status','MISSING'),'asof':m.get('asof'),
            'age_days':m.get('age_days'),'source':m.get('source'),
            'unit':m.get('unit'), 'attempts':[
                {'source':a.get('source'),'status':a.get('status'),'error_type':a.get('error_type')}
                for a in m.get('provider_attempts',[]) if isinstance(a,dict)]}
    report={'report_type':'REAL_PROVIDER_REFRESH_DIAGNOSTIC',
        'started_utc':started,'finished_utc':datetime.now(timezone.utc).isoformat(),
        'read_only_market_data':True,'live_orders_enabled':False,
        'test_fixtures_used':False,
        'macro':{'factor_coverage':macro.get('factor_coverage','0/6'),
                 'metal_coverage':macro.get('metal_coverage','0/5'),
                 'missing_factors':macro.get('missing_factors',[]),
                 'qualified_metals':macro.get('qualified_metals',[]),
                 'factors':factors,'rbi_check_status':policy.get('status')},
        'mcx_india':{'dated_coverage':mcx.get('dated_coverage','0/7'),
                     'authenticated_broker_coverage':mcx.get('authenticated_broker_coverage','0/7'),
                     'files_scanned':mcx.get('files_scanned',0),
                     'commodities':mcx.get('commodities',{}),
                     'errors':mcx.get('errors',[]),
                     'broker_diagnostics':mcx.get('broker_diagnostics',{})},
        'flows':{'market_status':flow.get('market_status','UNAVAILABLE'),
                 'market_source_verified':flow.get('market_source_verified',False),
                 'market_ready_for_current_signal':flow.get('market_ready_for_current_signal',False),
                 'deals_asof':flow.get('deals_asof'),
                 'deals_age_calendar_days':flow.get('deals_age_calendar_days'),
                 'deal_symbols':flow.get('deal_symbols',0),
                 'refresh_diagnostics':flow.get('refresh_diagnostics',{})},
        'errors':issues,
        'note':'Accepted source dates and factors are not broker-order entitlement or current full NSE coverage. This report contains no tokens.'}
    return report


if __name__=='__main__':
    report=refresh_market_sources()
    p=ROOT/'output'/'market_feed_refresh_report.json'
    p.parent.mkdir(parents=True,exist_ok=True)
    p.write_text(json.dumps(report,indent=2,sort_keys=True,allow_nan=False),encoding='utf-8')
    print(json.dumps(report,indent=2,sort_keys=True,allow_nan=False))
    print('Diagnostic report:',p)
