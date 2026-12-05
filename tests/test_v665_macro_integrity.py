"""v6.6.5 adversarial tests of source-level macro truth, UI/API agreement, security, costs.
These examples are fixture-only; no fabricated prices enter runtime feeds.
"""
import datetime as dt
from pathlib import Path
from types import SimpleNamespace
import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient
import api
from swingscreener import macro
from swingscreener import data
from swingscreener.engine import BT,run

AUTH={'X-AlphaPulse-Token':api._ADMIN_TOKEN}

@pytest.fixture(autouse=True)
def reset_macro_memory_fixture(monkeypatch):
    # Refresh now deliberately retains still-fresh observations across failures;
    # tests of isolated provider failure must not inherit a previous case's prices.
    monkeypatch.setattr(macro, '_MACRO_CACHE', {'ts':0.,'state':{},'series':{}})


def _daily(last, end=None, days=70):
    end=end or dt.datetime.now(dt.timezone.utc).date()
    t=pd.bdate_range(end=end, periods=days)
    values=np.linspace(last*.97,last,days)
    return pd.DataFrame({'close':values}, index=t)


def test_reference_explicit_dated_550_not_fabricated_625():
    q=macro._policy_reference(now=dt.datetime(2026,11,10,tzinfo=dt.timezone.utc))
    assert q['status']=='VALID_REFERENCE'
    assert q['value']==5.5
    assert q['asof']=='2026-11-10'
    assert 'rbi.org.in' in q['source']


def test_unverified_macro_response_has_no_fabricated_prices(monkeypatch):
    monkeypatch.setattr(macro, '_MACRO_CACHE', {'ts':0.0,'state':{},'series':{}})
    out=macro.analyze_macro_impact(scenario='live',refresh_live=False)
    assert out['status']=='unavailable'
    assert out['inputs']['brent_usd'] is None
    assert out['inputs']['usdinr'] is None
    assert out['inputs']['us10y_pct'] is None
    assert out['inputs']['india_rbi_repo_pct']==macro._policy_reference()['value']
    assert out['market_data_verified'] is False
    assert out['top_beneficiaries']==[] and out['sub_industries']==[]


def test_partial_failure_never_promotes_stale_quotes_to_live(monkeypatch):
    def fake(self,ticker,**kw):
        if ticker=='BZ=F':return _daily(88.88)
        if ticker=='INR=X':return _daily(93.8579)
        return pd.DataFrame()
    monkeypatch.setattr(data.YahooProvider,'_download_v8_single',fake)
    got=macro.fetch_live_macro_indicators(force=True)
    assert got['is_live_synced'] is False
    assert got['brent_usd']==88.88
    assert got['usdinr']==93.8579
    assert 'natgas_usd' not in got
    assert got['factor_quality']['natgas']['status']=='INSUFFICIENT_HISTORY'
    assert got['factor_quality']['rbi_repo']['value']==macro._policy_reference()['value']


def test_stale_quotes_rejected_but_later_tickers_still_attempted(monkeypatch):
    seen=[]
    def fake(self,ticker,**kw):
        seen.append(ticker)
        return _daily(88, end=dt.date(2026,1,1)) if ticker=='BZ=F' else _daily(94)
    monkeypatch.setattr(data.YahooProvider,'_download_v8_single',fake)
    got=macro.fetch_live_macro_indicators(force=True)
    assert got['factor_quality']['brent_crude']['status']=='STALE'
    assert 'brent_usd' not in got
    assert got['factor_quality']['usdinr']['status']=='VALID_DELAYED_DAILY'
    assert len(seen)==len(macro.MACRO_TICKERS) # existing six plus optional metals


def test_yield_proxy_is_not_fed_policy_and_units_are_pct(monkeypatch):
    monkeypatch.setattr(macro,'_policy_reference',lambda now=None: {'status':'VALID_REFERENCE','value':5.5,'change_bps':0.0,'source':'https://www.rbi.org.in/','asof':'2026-11-10'})
    vals={'BZ=F':85.0,'CL=F':82.0,'NG=F':4.0,'INR=X':93.8,'^TNX':4.864,'^IRX':3.75}
    monkeypatch.setattr(data.YahooProvider,'_download_v8_single',lambda self,ticker,**kw:_daily(vals[ticker]))
    got=macro.fetch_live_macro_indicators(force=True)
    assert got['is_live_synced']
    assert got['us10y_pct']==4.864
    assert got['us13w_tbill_pct']==3.75
    assert got['us_fed_rate_pct'] is None
    assert got['india_10y_gsec_pct'] is None
    assert got['india_us_spread_bps'] is None
    assert got['factor_quality']['us_fed_irx']['status']=='VALID_DELAYED_DAILY'
    assert 'NOT Fed policy' in got['factor_quality']['us_fed_irx']['label']
    normalized=macro.normalize_macro_shocks(got)
    assert normalized['inputs']['us13w_tbill_pct']==3.75
    assert normalized['inputs']['us_fed_rate_pct'] is None


def test_yield_10x_normalization(monkeypatch):
    vals={'BZ=F':80,'CL=F':75,'NG=F':4,'INR=X':93.8,'^TNX':48.64,'^IRX':37.5}
    monkeypatch.setattr(data.YahooProvider,'_download_v8_single',lambda self,ticker,**kw:_daily(vals[ticker]))
    got=macro.fetch_live_macro_indicators(force=True)
    assert got['us10y_pct']==4.864 and got['us13w_tbill_pct']==3.75


def test_real_get_refresh_is_operator_protected_and_scenario_keeps_hypothetical_tag():
    with TestClient(api.app) as client:
        assert client.get('/api/macro/analyze?scenario=live&refresh_live=true').status_code==401
        r=client.get('/api/macro/analyze?scenario=crude_spike')
        assert r.status_code==200
        j=r.json()
        assert j['scenario_mode']=='HYPOTHETICAL_NOT_LIVE'
        assert not j['market_data_verified']
        assert len(j['sub_industries'])==28
        assert all('not a price forecast' in x['expected_move'] or x['verdict']=='NEUTRAL'
                   for x in j['sub_industries'])


def test_source_qualified_frontend_has_no_fake_prices_or_separate_macro_score_engine():
    html=(Path(api.__file__).resolve().parent/'webapp/index.html').read_text(encoding='utf-8')
    assert '₹84.35' not in html and '$74.80' not in html and '>6.25%<' not in html
    assert 'function requestMacroAnalysis(' in html
    assert "STATE.macroBackend?.sub_industries" in html
    assert 'function computeCausalSubIndustryTable() {' in html
    assert 'sens.crude * sCrude' not in html
    assert 'id="macroFactorSources"' in html
    assert 'US 3M short-rate proxy (Treasury / ^IRX)' in html
    assert 'scenario_mode===\'HYPOTHETICAL_NOT_LIVE\'' in html


def test_backtest_refuses_unknowable_intrabar_stop_before_trigger():
    ix=pd.date_range('2026-01-01',periods=3)
    F={'close':pd.DataFrame([100,101,102],index=ix,columns=['AAA'])}
    def a(v):return np.asarray(v,dtype=float).reshape(-1,1)
    arrays=dict(open=a([100,99,100]),high=a([101,110,101]),low=a([98,90,99]),
                close=a([100,101,102]),atr14=a([2,2,2]),turnover_cr=a([50,50,50]))
    E=pd.DataFrame([dict(i=0,j=0,setup='BREAKOUT',score=80,grade='A',trig=105,stop=95,
                         target=130,mult=1.0,regime='RISK-ON')])
    out=run(F,E,None,BT(),arrays=arrays)
    assert out['trades'].empty
    assert out['skipped_ambiguous_entries'][0]['reason']=='UNKNOWN_INTRABAR_TRIGGER_STOP_ORDER'


def test_policy_reference_expires(monkeypatch,tmp_path):
    path=tmp_path/'ref.json'; path.write_text('{"rbi_repo_pct":5.5,"observed_date":"2026-09-01","effective_date":"2026-08-01","source_url":"https://www.rbi.org.in/"}')
    monkeypatch.setattr(macro,'MACRO_REFERENCE_PATH',path)
    assert macro._policy_reference()['value'] is None
    assert macro._policy_reference()['status']=='STALE_REFERENCE'


def test_macro_provider_error_does_not_hide_other_tickers(monkeypatch):
    def fake(self,ticker,**kw):
        if ticker in ('BZ=F','CL=F'):raise RuntimeError('429')
        return _daily(93.8)
    monkeypatch.setattr(data.YahooProvider,'_download_v8_single',fake)
    got=macro.fetch_live_macro_indicators(force=True)
    assert got['factor_quality']['brent_crude']['status']=='PROVIDER_ERROR'
    assert got['factor_quality']['usdinr']['status']=='VALID_DELAYED_DAILY'
    assert not got['is_live_synced']
