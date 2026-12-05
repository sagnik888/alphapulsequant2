"""v7.2.12 macro and institutional flow repair regressions (test-only market fixtures)."""
from datetime import datetime, timedelta
from pathlib import Path
import json

import pytest
from fastapi.testclient import TestClient

import api
from swingscreener import flows, macro
from swingscreener.config import Config
from swingscreener.data import ist_now


def cfg_for(tmp_path):
    c=Config(cache_dir=str(tmp_path/'cache'),deals_dir=str(tmp_path/'deals'),fpi_csv=str(tmp_path/'fpi.csv'))
    Path(c.cache_dir).mkdir(parents=True,exist_ok=True)
    Path(c.deals_dir).mkdir(parents=True,exist_ok=True)
    return c


def test_flows_are_available_without_stock_scan(tmp_path):
    cfg=cfg_for(tmp_path)
    date=ist_now().date()
    (Path(cfg.deals_dir)/'bulk.csv').write_text(
        'Date,Symbol,Client Name,Buy/Sell,Quantity,Price\n'
        f'{date:%d-%b-%Y},RELIANCE,JOHN DOE,BUY,10000,1000\n'
        f'{date:%d-%b-%Y},HDFCBANK,SBI MUTUAL FUND,SELL,10000,1500\n')
    s=flows.flows_snapshot(cfg)
    assert s['market_status']=='MISSING'
    assert s['deals_status']=='AVAILABLE_DISCLOSURE_NOT_LIVE'
    assert s['deal_symbols']==2
    assert s['deals_asof']==str(date)
    assert s['market'] is None
    assert {r['symbol'] for r in s['deals']}=={'RELIANCE','HDFCBANK'}
    assert all(r['classification']=='INFERRED_FROM_DISCLOSED_CLIENT_NAME' for r in s['deals'])


def test_market_partial_history_does_not_turn_missing_into_zero(tmp_path):
    cfg=cfg_for(tmp_path)
    today=ist_now().date()
    days=[(today-timedelta(days=i)).isoformat() for i in range(6)]
    obs={d:{'fii':100.} for d in days}
    obs[days[0]]['dii']=-25.
    (Path(cfg.cache_dir)/'fii_dii.json').write_text(json.dumps(obs))
    x=flows.market_flows(cfg,download=False)
    assert x is not None
    assert x['fii_last']==100 and x['dii_last']==-25
    assert x['dii_5d'] is None
    assert x['fii_5d']==500
    assert x['fii_20d'] is None
    assert flows.flows_snapshot(cfg)['market_status']=='UNVERIFIED_CACHE_SOURCE'


def test_stale_or_invalid_fii_cache_cannot_masquerade_as_live(tmp_path):
    cfg=cfg_for(tmp_path)
    old=(ist_now().date()-timedelta(days=27)).isoformat()
    (Path(cfg.cache_dir)/'fii_dii.json').write_text(json.dumps({old:{'fii':500,'dii':-500},'garbage':{}}))
    s=flows.flows_snapshot(cfg)
    assert s['market_status']=='STALE' and s['market'] is None
    assert s['market_last_cached_day']==old
    assert s['market_age_calendar_days']>=27


def test_flow_endpoint_works_without_scan_and_refresh_is_token_protected():
    with TestClient(api.app) as c:
        r=c.get('/api/flows/status');assert r.status_code==200
        j=r.json();assert j['ok'] is True and 'deals' in j and 'market_status' in j
        assert c.post('/api/flows/refresh').status_code==401
        assert c.post('/api/flows/refresh',headers={'Origin':'https://evil.test','X-AlphaPulse-Token':api._ADMIN_TOKEN}).status_code==403


def test_unknown_macro_preset_and_infinite_shock_rejected():
    with TestClient(api.app) as c:
        assert c.get('/api/macro/analyze?scenario=not-real').status_code==422
        assert c.get('/api/macro/analyze?scenario=live&crude_chg_pct=inf').status_code==422
        r=c.get('/api/macro/analyze?scenario=crude_spike')
        assert r.status_code==200 and len(r.json()['sub_industries'])==28
        assert r.json()['market_data_verified'] is False


def test_dated_cache_loaded_again_after_restart_and_revalidated(tmp_path,monkeypatch):
    c=cfg_for(tmp_path)
    today=ist_now().date()
    q={k:{'status':'VALID_DELAYED_DAILY','asof':today.isoformat(),'value':75.0} for k in macro.MACRO_TICKERS}
    state={'factor_quality':q,'brent_usd':78.,'natgas_usd':4.,'usdinr':90.,
           'us10y_pct':4.5,'us13w_tbill_pct':4.,'wti_usd':76.,'is_live_synced':True}
    (Path(c.cache_dir)/'macro_factor_observations.json').write_text(json.dumps(state))
    monkeypatch.setattr(macro,'_MACRO_CACHE',{'ts':0.,'state':{},'series':{}})
    out=macro.fetch_live_macro_indicators(c,force=False)
    assert out['brent_usd']==78. and out['usdinr']==90.
    assert out['factor_quality']['brent_crude']['status']=='VALID_DELAYED_DAILY'
    assert out['india_10y_gsec_pct'] is None if 'india_10y_gsec_pct' in out else True


def test_cached_quotes_expire_and_never_count_as_verified(tmp_path,monkeypatch):
    c=cfg_for(tmp_path)
    old=(ist_now().date()-timedelta(days=30)).isoformat()
    (Path(c.cache_dir)/'macro_factor_observations.json').write_text(json.dumps({
        'factor_quality':{k:{'status':'VALID_DELAYED_DAILY','asof':old} for k in macro.MACRO_TICKERS},
        'brent_usd':80,'wti_usd':70,'natgas_usd':4,'usdinr':95,'us10y_pct':4,'us13w_tbill_pct':3,
        'is_live_synced':True}))
    monkeypatch.setattr(macro,'_MACRO_CACHE',{'ts':0.,'state':{},'series':{}})
    out=macro.fetch_live_macro_indicators(c,force=False)
    assert not out['is_live_synced']
    assert out['brent_usd'] is None
    assert out['factor_quality']['brent_crude']['status']=='STALE_CACHE'


def test_dashboard_no_hardcoded_quoted_macro_and_flow_import_examples():
    html=(Path(api.__file__).resolve().parent/'webapp/index.html').read_text(encoding='utf-8')
    assert 'id="btnRefreshFlowSources"' in html
    assert 'function loadFlowsStatus(' in html
    assert 'await loadFlowsStatus()' in html
    assert "await requestMacroAnalysis({scenario:'crude_spike'})" not in html  # v7.2.12: no hypothetical on startup
    assert 'id="lblMacroBrent" class="text-emerald-400">—<' in html
    assert '03-Nov-2026,RELIANCE,MORGAN STANLEY' not in html
    assert 'SBIN,2026-03-31,10.2' not in html
    assert 'SBIN,2026-11-08,results' not in html
