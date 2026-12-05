"""v7.2.15 independent negative-paths. All observations here are synthetic test fixtures ONLY."""
import datetime as dt
import json
from types import SimpleNamespace
from pathlib import Path
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from swingscreener import macro, flows
import api


def cfg(tmp_path):
    return SimpleNamespace(cache_dir=str(tmp_path/'cache'),deals_dir=str(tmp_path/'deals'),
                           fpi_csv=str(tmp_path/'fpi.csv'),api_utilization=.925)


def test_observed_mode_rejects_user_supplied_shocks_get_and_post():
    with TestClient(api.app) as client:
        response=client.get('/api/macro/analyze?scenario=live&crude_chg_pct=8')
        assert response.status_code==422
        # This is an intentional invalid-input test: neither should trigger external feeds.
        response=client.post('/api/macro/analyze', json={'scenario':'live','crude_chg_pct':8})
        assert response.status_code in (401,422)  # untrusted mutation must be refused

def test_internal_live_analyst_rejects_hidden_hypothetical_override():
    with pytest.raises(ValueError,match='explicit hypothetical'):
        macro.analyze_macro_impact(scenario='live',custom_overrides={'crude_chg_pct':8})

def test_automatic_macro_refresh_has_job_diagnostics(monkeypatch):
    class Stop:
        def __init__(self):self.n=0
        def wait(self, seconds):
            self.n+=1
            return self.n>=3
        def is_set(self):return self.n>=3
    monkeypatch.setattr(macro,'refresh_official_rbi_policy',lambda cfg:{'status':'PROVIDER_UNAVAILABLE'})
    monkeypatch.setattr(macro,'fetch_live_macro_indicators',lambda cfg,force:{'factor_coverage':'2/6','missing_factors':['brent_crude'], 'is_live_synced':False})
    # Patch the API-module imported wrappers rather than reaching network.
    api._macro_background_refresh(Stop())
    assert api._MACRO_JOB_STATUS.get('status')=='PARTIAL_OR_UNAVAILABLE'
    assert api._MACRO_JOB_STATUS.get('factor_coverage')=='2/6'
    assert api._MACRO_JOB_STATUS.get('refresh_origin')=='AUTOMATIC'


def test_old_but_not_expired_flow_session_is_not_marked_current(tmp_path):
    d=flows.ist_now().date()-dt.timedelta(days=9)
    path=Path(cfg(tmp_path).cache_dir)/'fii_dii.json'
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({d.isoformat():{'fii':125,'dii':-24,
       '_sources':{'fii':'NSE_PROVISIONAL_CASH_API_CRORE','dii':'NSE_PROVISIONAL_CASH_API_CRORE'}}}))
    snap=flows.flows_snapshot(cfg(tmp_path),refresh=False)
    assert snap['market_status']=='DELAYED_OLD_OBSERVATION'
    assert snap['market'] is not None
    assert snap['market_source_verified'] is True
    assert snap['market_ready_for_current_signal'] is False


def test_unverified_legacy_cache_not_claimed_current(tmp_path):
    d=flows.ist_now().date().isoformat()
    path=Path(cfg(tmp_path).cache_dir)/'fii_dii.json'
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({d:{'fii':240,'dii':-150}}))
    snap=flows.flows_snapshot(cfg(tmp_path),refresh=False)
    assert snap['market_source_verified'] is False
    assert snap['market_ready_for_current_signal'] is False


def test_upstox_conflicting_duplicate_daily_row_is_withheld(monkeypatch,tmp_path):
    monkeypatch.setenv('UPSTOX_ANALYTICS_TOKEN','test-not-a-real-secret')
    now=int(pd.Timestamp(flows.ist_now().date()).tz_localize('Asia/Kolkata').timestamp()*1000)
    rows=[{'time_stamp':now,'buy_amount':100_000_000,'sell_amount':20_000_000},
          {'time_stamp':now,'buy_amount':70_000_000,'sell_amount':20_000_000}]
    def fake_get(url,**kwargs):
        return SimpleNamespace(status_code=200,json=lambda:{'status':'success','data':{'NSE_EQ|CASH':rows}})
    monkeypatch.setattr('requests.get',fake_get)
    got=flows._upstox_cash_flow_observations(cfg(tmp_path))
    assert got=={}
    assert flows._flow_attempt_status(cfg(tmp_path),'upstox_fii')['status']=='DUPLICATE_CONFLICT'


def test_client_display_escapes_exchange_disclosure_symbols():
    html=(Path(__file__).resolve().parents[1]/'webapp'/'index.html').read_text(encoding='utf-8')
    assert 'macroEsc(s.symbol)' in html


def test_local_data_diagnostics_are_read_only_and_hide_credentials(monkeypatch):
    monkeypatch.setenv('UPSTOX_ANALYTICS_TOKEN','DO_NOT_EXPOSE_SECRET_TOKEN_123')
    with TestClient(api.app) as client:
        r=client.get('/api/data-source/diagnostics')
        assert r.status_code==200
        response=r.json()
        assert response['read_only'] and response['does_not_fetch_provider_data']
        assert response['release_version']=='7.2.30'
        assert 'missing_factors' in response['macro']
        assert response['flows']['upstox_analytics_token_configured'] is True
        assert 'DO_NOT_EXPOSE_SECRET_TOKEN_123' not in r.text


def test_dashboard_links_directly_to_diagnostics():
    html=(Path(__file__).resolve().parents[1]/'webapp'/'index.html').read_text(encoding='utf-8')
    assert html.count('href="/api/data-source/diagnostics"')>=2
