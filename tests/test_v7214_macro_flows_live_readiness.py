"""v7.2.15 focused negative-path tests; fixtures are never presented as market prices."""
from __future__ import annotations
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
import pandas as pd
from swingscreener import macro, macro_sources
import api


def cfg(tmp_path):
    return SimpleNamespace(cache_dir=str(tmp_path/'cache'),deals_dir=str(tmp_path/'deals'),
        fpi_csv=str(tmp_path/'fpi.csv'),api_utilization=.925)


def meta(source='YAHOO_FINANCE_V8_DAILY'):
    return {'status':'MISSING','source':source}


def frame(dates,values=None):
    return pd.DataFrame({'close':values or [78.0]*len(dates)},index=pd.to_datetime(dates))


def test_duplicated_daily_bars_cannot_fake_20_session_history():
    today=pd.Timestamp.now(tz='Asia/Kolkata').date()
    dates=[today]*25
    rec={}
    quality=meta()
    assert macro._extract_macro_close_series(frame(dates),today,'brent_crude',rec,quality) is False
    assert quality['status']=='INSUFFICIENT_DISTINCT_DAILY_BARS'
    assert rec.get('brent_usd') is None


def test_sparse_20_session_quote_is_rejected_even_if_last_bar_recent():
    today=pd.Timestamp.now(tz='Asia/Kolkata').date()
    older=pd.bdate_range(end=pd.Timestamp(today)-timedelta(days=100),periods=21).tolist()
    recent=[pd.Timestamp(today)]
    quality=meta();rec={}
    assert macro._extract_macro_close_series(frame(older+recent),today,'brent_crude',rec,quality) is False
    assert quality['status']=='SPARSE_DAILY_HISTORY'
    assert rec.get('brent_usd') is None


def test_genuine_dense_history_still_qualifies():
    today=pd.Timestamp.now(tz='Asia/Kolkata').date()
    dates=pd.bdate_range(end=today,periods=30)
    quality=meta();rec={}
    assert macro._extract_macro_close_series(frame(dates),today,'brent_crude',rec,quality) is True
    assert rec['brent_usd']==78.0
    assert rec['crude_chg_5d_pct']==0.0


def test_yahoo_fallback_invoked_after_v8_missing(monkeypatch,tmp_path):
    from swingscreener.data import YahooProvider
    # Explicit opt-in is safe here: the fallback is fully mocked below.
    monkeypatch.setenv('ALPHAPULSE_ENABLE_YFINANCE_IN_TESTS', '1')
    monkeypatch.setattr(macro_sources,'configured_macro_mappings',lambda:{})
    monkeypatch.setattr(YahooProvider,'_download_v8_single',lambda *a,**kw:pd.DataFrame(columns=['close']))
    dates=pd.bdate_range(end=pd.Timestamp.now(tz='Asia/Kolkata').date(),periods=30)
    calls=[]
    def provider(ticker,cfg):
        calls.append(ticker)
        return frame(dates)
    monkeypatch.setattr(macro_sources,'yfinance_macro_history',provider)
    state={'factor_quality':{}}
    macro._refresh_macro_sources(state,cfg(tmp_path),pd.Timestamp.now(tz='Asia/Kolkata').date())
    assert len(calls)==len(macro.MACRO_TICKERS)
    assert state['factor_quality']['brent_crude']['status']=='VALID_DELAYED_DAILY'
    assert state['factor_quality']['brent_crude']['source']=='YAHOO_YFINANCE_DAILY'
    attempts=state['factor_quality']['brent_crude']['provider_attempts']
    assert attempts[-2]['status']=='INSUFFICIENT_HISTORY'
    assert attempts[-1]['status']=='VALID_DELAYED_DAILY'


def test_yfinance_exchange_timezone_keeps_us_daily_date(monkeypatch):
    import sys
    fake_yf=SimpleNamespace()
    monkeypatch.setitem(sys.modules,'yfinance',fake_yf)
    yf=fake_yf
    dates=pd.bdate_range(end='2026-11-11',periods=25,tz='America/New_York')
    raw=pd.DataFrame({'Close':[4.25]*25},index=dates)
    idx=pd.MultiIndex.from_product([['Close'],['^TNX']])
    raw.columns=idx
    monkeypatch.setattr(yf,'download',lambda *a,**kw:raw,raising=False)
    monkeypatch.setattr(macro_sources,'get_limiter',lambda *a,**kw:SimpleNamespace(acquire=lambda:None),raising=False)
    out=macro_sources.yfinance_macro_history('^TNX',cfg=cfg(Path('/tmp')))
    assert len(out)==25
    assert out.index[-1].date().isoformat()=='2026-11-11'
    assert out.close.iloc[-1]==4.25


def test_flow_job_does_not_claim_success_for_provider_success_flags_without_records(monkeypatch,tmp_path):
    from swingscreener import flows
    monkeypatch.setattr(flows,'market_flows',lambda cfg,download=True:None)
    monkeypatch.setattr(flows,'download_deals',lambda cfg:None)
    monkeypatch.setattr(flows,'load_deals',lambda cfg:None)
    monkeypatch.setattr(flows,'_flow_attempt_status',lambda cfg,kind:{'status':'SUCCESS'})
    api._flow_refresh_once()
    assert api._FLOW_JOB_STATUS['status']=='SOURCES_UNAVAILABLE'
    assert api._FLOW_JOB_STATUS['market_retrieval_succeeded'] is False
    assert api._FLOW_JOB_STATUS['deal_retrieval_succeeded'] is False


def test_flow_single_fii_valid_remains_partial_not_market_ready(monkeypatch):
    from swingscreener import flows
    today=pd.Timestamp.now(tz='Asia/Kolkata').date().isoformat()
    monkeypatch.setattr(flows,'market_flows',lambda cfg,download=True:{'fii_last':12.0,'fii_last_day':today,'dii_last':None,'dii_last_day':None})
    monkeypatch.setattr(flows,'download_deals',lambda cfg:None)
    monkeypatch.setattr(flows,'load_deals',lambda cfg:None)
    api._flow_refresh_once()
    assert api._FLOW_JOB_STATUS['status']=='PARTIAL'
    assert api._FLOW_JOB_STATUS['fii_qualified'] is True
    assert api._FLOW_JOB_STATUS['dii_qualified'] is False


def test_frontend_tracks_refresh_completion_and_source_status():
    s=(Path(__file__).resolve().parents[1]/'webapp/index.html').read_text(encoding='utf-8')
    assert 'trackFlowRefreshToCompletion' in s
    assert 'trackMacroRefreshToCompletion' in s
    assert "d.refresh_job?.status||'NOT_REQUESTED'" in s
    assert 'provider_attempts' in s


def test_upstox_documented_list_response_is_parsed(monkeypatch,tmp_path):
    from swingscreener import flows
    import requests
    monkeypatch.setenv('UPSTOX_ANALYTICS_TOKEN','not-a-real-token')
    today=flows.ist_now().date()
    stamp=int(pd.Timestamp(today).tz_localize('Asia/Kolkata').timestamp()*1000)
    def get(url,**kw):
        rows=[{'time_stamp':stamp,'buy_amount':130_000_000,'sell_amount':90_000_000},
              {'segment':'NSE_FO|INDEX_OPTIONS','time_stamp':stamp,'buy_amount':200_000_000,'sell_amount':0}]
        return SimpleNamespace(status_code=200,json=lambda:{'status':'success','data':rows})
    monkeypatch.setattr(requests,'get',get)
    out=flows._upstox_cash_flow_observations(cfg(tmp_path))
    assert out[today.isoformat()]=={'fii':4.0,'dii':4.0}


def test_upstox_list_with_only_wrong_segment_is_unavailable(monkeypatch,tmp_path):
    from swingscreener import flows
    import requests
    monkeypatch.setenv('UPSTOX_ACCESS_TOKEN','not-a-real-token')
    monkeypatch.delenv('UPSTOX_ANALYTICS_TOKEN',raising=False)
    stamp=int(pd.Timestamp(flows.ist_now().date()).tz_localize('Asia/Kolkata').timestamp()*1000)
    def get(url,**kw):
        return SimpleNamespace(status_code=200,json=lambda:{'status':'success','data':[
            {'segment':'NSE_FO|INDEX_FUTURES','time_stamp':stamp,'buy_amount':100,'sell_amount':10}]})
    monkeypatch.setattr(requests,'get',get)
    assert flows._upstox_cash_flow_observations(cfg(tmp_path))=={}


def test_refresh_buttons_explain_missing_operator_authorization():
    source=(Path(__file__).resolve().parents[1]/'webapp'/'index.html').read_text(encoding='utf-8')
    assert 'before refreshing institutional data' in source
    assert 'before refreshing macro observations' in source
