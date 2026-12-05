"""Offline, dependency-light Windows first-run audit. No broker network or orders.

The preflight checks whether the *installation* can start, not whether a
live broker account, current feed, profitable strategy or OMS is certified.
"""
from __future__ import annotations
import csv
import datetime as dt
import importlib.util
import json
import os
from pathlib import Path
import platform
import socket
import sqlite3
import sys
import urllib.request

ROOT=Path(__file__).resolve().parents[1]
PORT=6080
EXPECTED_BUILD='7.2.30-integrity-research-hybrid'


def run_preflight(root=ROOT, *, verify_manifest=True, check_port=True):
    root=Path(root)
    versions=(3,11) <= sys.version_info[:2] <= (3,15)
    result={'release':'7.2.30','offline_only':True,'live_order_certified':False,
            'platform':platform.system(),'python_version':platform.python_version(),
            'python_supported':versions,'windows_runtime_observed':sys.platform=='win32',
            'windows_install_certified':False,'requirements':{},'market_data':{},
            'source_configured':{},'checks':{},'warnings':[]}
    for name in ('fastapi','uvicorn','numpy','pandas','requests','scipy','httpx','yfinance','websocket','multipart'):
        result['requirements'][name]=bool(importlib.util.find_spec(name))
    if not all(result['requirements'].values()):result['warnings'].append('MISSING_PYTHON_DEPENDENCIES')
    if verify_manifest and root==ROOT:
        try:
            try:
                from tools.verify_release_manifest import verify
            except ImportError:
                from verify_release_manifest import verify
            result['checks']['immutable_release_manifest']=verify()
        except Exception as exc:
            result['checks']['immutable_release_manifest']={'ok':False,'error_type':type(exc).__name__}
            result['warnings'].append('RELEASE_INTEGRITY_FAILURE')
    master=root/'indian_stocks_3226_sorted_by_mcap.csv'
    try:
        with master.open(encoding='utf-8-sig',newline='') as fp:
            result['market_data']['reference_universe_rows']=max(0,sum(1 for _ in csv.reader(fp))-1)
    except (OSError,UnicodeError,csv.Error):
        result['market_data']['reference_universe_rows']=0
        result['warnings'].append('REFERENCE_MASTER_NOT_FOUND')
    sqlite=root/'haiku_market_cache.sqlite3'
    try:
        with sqlite3.connect('file:'+str(sqlite)+'?mode=ro',uri=True,timeout=2) as db:
            count, newest=db.execute('SELECT COUNT(*),MAX(time) FROM bars').fetchone()
        result['market_data']['historical_bars']=count
        result['market_data']['latest_historical_bar']=newest
        if not count:result['warnings'].append('HISTORICAL_BARS_UNAVAILABLE')
    except (OSError,sqlite3.Error):
        result['market_data']['historical_bars']=0
        result['market_data']['latest_historical_bar']=None
        result['warnings'].append('HISTORICAL_BARS_UNAVAILABLE')
    # Only report whether keys are set, never echo any credential material.
    env_names=('UPSTOX_ANALYTICS_TOKEN','UPSTOX_ACCESS_TOKEN','ANGELONE_API_KEY','MACRO_BROKER_MAP')
    local_env={}
    p=root/'.env'
    if p.exists():
        for line in p.read_text(encoding='utf-8-sig',errors='replace').splitlines():
            if '=' in line and not line.strip().startswith('#'):
                k,v=line.split('=',1)
                if k.strip() in env_names:local_env[k.strip()]=bool(v.strip().strip('"').strip("'"))
    for name in env_names:
        result['source_configured'][name]=bool(os.getenv(name) or local_env.get(name))
    if not (result['source_configured']['UPSTOX_ANALYTICS_TOKEN'] or result['source_configured']['UPSTOX_ACCESS_TOKEN']):
        result['warnings'].append('UPSTOX_FII_DII_AUTH_NOT_CONFIGURED')
    if not result['source_configured']['MACRO_BROKER_MAP']:
        result['warnings'].append('MACRO_BROKER_BENCHMARKS_NOT_EXPLICITLY_MAPPED')
    if check_port:
        try:
            with urllib.request.urlopen('http://127.1.0.1:6080/api/health',timeout=1.5) as response:
                payload=json.load(response)
            result['checks']['local_server_build']={'matches':payload.get('release_build')==EXPECTED_BUILD,
                                                      'reported_build':payload.get('release_build')}
            if not result['checks']['local_server_build']['matches']:
                result['warnings'].append('OLDER_OR_DIFFERENT_SERVER_RUNNING')
        except Exception:
            with socket.socket() as sock:
                sock.settimeout(0.5)
                occupied=(sock.connect_ex(('127.1.0.1',PORT))==0)
            result['checks']['local_server_build']={'matches':False,'server_detected':occupied}
            if occupied:result['warnings'].append('PORT_OCCUPIED_BY_UNKNOWN_SERVER')
    if sys.platform!='win32':result['warnings'].append('NATIVE_WINDOWS_ACCEPTANCE_REQUIRED')
    result['market_data']['current_live_prices_verified']=False
    result['market_data']['whole_reference_universe_live_coverage_verified']=False
    result['broker_orders']={'permanently_locked':True,'certified_live_execution':False}
    result['local_setup_ok']=versions and all(result['requirements'].values()) and 'RELEASE_INTEGRITY_FAILURE' not in result['warnings']
    return result


if __name__=='__main__':
    result=run_preflight()
    output=ROOT/'output'/'first_run_diagnostics.json'
    output.parent.mkdir(exist_ok=True)
    output.write_text(json.dumps(result,indent=2,sort_keys=True),encoding='utf-8')
    print(json.dumps(result,indent=2,sort_keys=True))
    print('Local-only diagnostics:',output)
    sys.exit(0 if result['local_setup_ok'] else 2)
