"""Failure-first v7.2.30: source reachability is not market coverage or execution authorization.
All provider prices below are synthetic unit-test fixtures; no prices enter the bundled cache.
"""
import datetime as dt
import json
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo
from concurrent.futures import ThreadPoolExecutor

import pytest
from swingscreener import provider_probe as pp


def resp(status=200,data=None):
    return SimpleNamespace(status_code=status,json=lambda: data)


def today_ist():
    return dt.datetime.now(ZoneInfo('Asia/Kolkata')).date()


def test_probe_skips_upstox_when_no_token(monkeypatch):
    monkeypatch.delenv('UPSTOX_ANALYTICS_TOKEN',raising=False)
    monkeypatch.delenv('UPSTOX_ACCESS_TOKEN',raising=False)
    calls=[]
    out=pp.probe_market_sources(http_get=lambda url,**kw:(calls.append(url) or resp(403)),today=today_ist())
    assert len(calls)==2
    assert out['probes']['upstox_fii']['status']=='TOKEN_NOT_CONFIGURED'
    assert out['probes']['nse_cash_fii_dii']['status']=='AUTH_OR_ACCESS_DENIED'
    assert out['live_orders_attempted'] is False


def test_probe_validates_dated_responses_and_hides_secret():
    import time
    now=today_ist()
    unix=int(dt.datetime.now(dt.timezone.utc).timestamp())
    ms=unix*1000
    yahoo={'chart':{'result':[{'timestamp':[unix],'indicators':{'quote':[{'close':[84.1]}]}}]}}
    nse=[{'category':'FII/FPI','date':now.strftime('%d-%b-%Y'),'netValue':'100.00'},
         {'category':'DII','date':now.strftime('%d-%b-%Y'),'netValue':'-20.00'}]
    upstox={'status':'success','data':[{'segment':'NSE_EQ|CASH','time_stamp':ms,
                                       'buy_amount':5e8,'sell_amount':2e8}]}
    args=[]
    def get(url,**kw):
        args.append((url,kw))
        if 'finance.yahoo' in url:return resp(data=yahoo)
        if 'nseindia' in url:return resp(data=nse)
        return resp(data=upstox)
    data=pp.probe_market_sources(http_get=get,today=now,token='THE_PRIVATE_SECRET')
    assert all(d['status']=='VALID_DATED_RESPONSE' for d in data['probes'].values())
    assert 'THE_PRIVATE_SECRET' not in json.dumps(data)
    assert len(args)==4
    assert any('Bearer THE_PRIVATE_SECRET' in c[1].get('headers',{}).get('Authorization','') for c in args)
    assert data['trading_data_updated'] is False


def test_probe_rejects_stale_or_corrupt_even_http_200():
    data=pp.probe_market_sources(http_get=lambda *_a,**_kw:resp(200,{'data':[]}),
                                 today=today_ist(),token='masked')
    assert all(d['status']=='INVALID_OR_STALE_RESPONSE' for d in data['probes'].values())


def test_probe_rejects_absurd_timeouts_without_request():
    with pytest.raises(ValueError,match='TIMEOUT'):
        pp.probe_market_sources(http_get=lambda *_a,**_kw:1,timeout=100)


def test_provider_probe_http_requires_token_and_never_stores_quotes(monkeypatch):
    import api
    from fastapi.testclient import TestClient
    client=TestClient(api.app)
    assert client.post('/api/data-source/probe').status_code==401
    assert client.get('/api/data-source/probe').status_code==200
    fake={'read_only':True,'trading_data_updated':False,'live_orders_attempted':False,
          'probes':{'yahoo_usdinr':{'status':'RATE_LIMITED','validated_dated_payload':False}}}
    monkeypatch.setattr(pp,'probe_market_sources',lambda **_:fake)
    result=client.post('/api/data-source/probe',headers={'x-alphapulse-token':api._ADMIN_TOKEN})
    assert result.status_code==200
    for _ in range(300):
        status=client.get('/api/data-source/probe').json()
        if status.get('status')=='COMPLETE':break
        import time;time.sleep(.002)
    assert status['status']=='COMPLETE'
    assert status['probes']['yahoo_usdinr']['status']=='RATE_LIMITED'
    assert status['trading_data_updated'] is False


def test_readiness_never_claims_certified_execution_with_empty_source(monkeypatch):
    import api
    from swingscreener import macro
    from fastapi.testclient import TestClient
    monkeypatch.setattr(macro,'fetch_live_macro_indicators',lambda *a,**kw:
                        {'factor_coverage':'1/6','is_live_synced':False,
                         'missing_factors':['brent_crude','usdinr']})
    monkeypatch.setattr(api,'flows_snapshot',lambda *_a,**_k:
                        {'market_ready_for_current_signal':False,'market_status':'MISSING','deal_symbols':52})
    monkeypatch.setattr(api,'_fresh_authenticated_cash_ticks',lambda *_a,**_k:{})
    got=TestClient(api.app).get('/api/system/readiness')
    assert got.status_code==200
    obj=got.json()
    assert obj['live_oms']['status']=='LOCKED_NOT_CERTIFIED'
    assert obj['cash_universe']['full_universe_quote_coverage_proven'] is False
    assert obj['flows']['historical_deal_symbols']==52
    assert 'NO_CURRENT_AUTHENTICATED_CASH_QUOTES' in obj['blocking_reasons']


def test_local_first_run_preflight_does_not_echo_credentials(monkeypatch):
    import sys
    root=Path(__file__).parents[1]
    sys.path.insert(0,str(root/'tools'))
    import windows_preflight
    monkeypatch.setenv('UPSTOX_ANALYTICS_TOKEN','DO_NOT_ECHO_SECRET_123')
    obj=windows_preflight.run_preflight(root,verify_manifest=False,check_port=False)
    assert obj['source_configured']['UPSTOX_ANALYTICS_TOKEN'] is True
    assert obj['broker_orders']['certified_live_execution'] is False
    assert 'DO_NOT_ECHO_SECRET_123' not in json.dumps(obj)
    assert obj['market_data']['historical_bars']>=38000


def test_unified_routes_preserved_with_new_diagnostics():
    import api
    paths={r.path for r in api.app.routes}
    assert {'/api/data-source/diagnostics','/api/data-source/probe','/api/system/readiness',
            '/api/equity_cash/paper/portfolio','/api/macro/analyze','/api/flows/status'}<=paths
    assert api.app.version=='7.2.30'
