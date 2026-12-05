"""v7.2.30: failure-first provider schema and source-qualified flow tests.

All market values below are deliberately test fixtures, not bundled quotes.
"""
import json
from datetime import timedelta
from types import SimpleNamespace

import numpy as np
import pandas as pd
import requests

from swingscreener.data import YahooProvider, ist_now
from swingscreener.config import Config
from swingscreener.flows import flows_snapshot, market_flows


def chart(days=40):
    dates = pd.bdate_range(end=ist_now().date()-timedelta(days=1), periods=days)
    stamps=[int((pd.Timestamp(d).tz_localize('America/New_York')+pd.Timedelta(hours=16)).timestamp()) for d in dates]
    prices=[100+i*.02 for i in range(days)]
    return {'chart':{'result':[{'meta':{'exchangeTimezoneName':'America/New_York'},
        'timestamp':stamps,'indicators':{'quote':[{'open':prices,'high':prices,'low':prices,
        'close':prices,'volume':[100]*days}]}}]}}


def test_yahoo_retries_second_host_on_http_200_empty_chart(monkeypatch):
    calls=[]
    def fake_get(url, **kwargs):
        calls.append(url)
        payload={'chart':{'result':[]}} if len(calls)==1 else chart()
        return SimpleNamespace(status_code=200,headers={},json=lambda:payload)
    monkeypatch.setattr(requests,'get',fake_get)
    got=YahooProvider(Config())._download_v8_single('GC=F',period='6mo',market_session_date=True)
    assert len(calls)==2 and len(got)==40
    assert 'query1' in calls[0] and 'query2' in calls[1]


def test_yahoo_retries_second_host_on_200_blank_close(monkeypatch):
    calls=[]
    def fake_get(url, **kwargs):
        calls.append(url)
        payload=chart()
        if len(calls)==1:payload['chart']['result'][0]['indicators']['quote'][0]['close']=[None]*40
        return SimpleNamespace(status_code=200,headers={},json=lambda:payload)
    monkeypatch.setattr(requests,'get',fake_get)
    got=YahooProvider(Config())._download_v8_single('SI=F',period='6mo',market_session_date=True)
    assert len(calls)==2 and len(got)==40
    assert np.isfinite(got['close']).all()


def test_yahoo_all_schema_invalid_returns_no_price(monkeypatch):
    monkeypatch.setattr(requests,'get',lambda *a,**k:SimpleNamespace(
        status_code=200,headers={},json=lambda:{'chart':{'result':[{'timestamp':[123],'indicators':{'quote':[{}]}}]}}))
    got=YahooProvider(Config())._download_v8_single('HG=F',period='6mo')
    assert got.empty


def flow_cache(tmp_path, dates, *, legacy_last=False):
    cache=tmp_path/'cache';cache.mkdir(exist_ok=True)
    hist={}
    for day in dates:
        hist[day.isoformat()]={'fii':110.,'dii':-55.,'_sources':{
            'fii':'NSE_PROVISIONAL_CASH_API_CRORE','dii':'NSE_PROVISIONAL_CASH_API_CRORE'}}
    if legacy_last:
        hist[ist_now().date().isoformat()]={'fii':100000.,'dii':100000.}
    (cache/'fii_dii.json').write_text(json.dumps(hist))
    return Config(cache_dir=str(cache),deals_dir=str(tmp_path/'missing'))


def test_flow_latest_separates_verified_from_newer_legacy_cache(tmp_path):
    dates=[x.date() for x in pd.bdate_range(end=ist_now().date()-timedelta(days=1),periods=6)]
    cfg=flow_cache(tmp_path,dates,legacy_last=True)
    data=market_flows(cfg,download=False)
    assert data['fii_last']==100000.  # old/legacy shape kept for compatibility
    assert data['verified_fii_last']==110.
    assert data['verified_dii_last']==-55.
    assert data['verified_fii_last_day']==dates[-1].isoformat()
    status=flows_snapshot(cfg)
    assert status['market_source_verified'] is False
    assert status['market_ready_for_current_signal'] is False


def test_sparse_source_tagged_fii_history_has_no_qualified_five_session_sum(tmp_path):
    today=ist_now().date()
    days=[today-timedelta(days=i) for i in (40,30,20,10,0)]
    cfg=flow_cache(tmp_path,days)
    data=market_flows(cfg,download=False)
    assert data['fii_5d'] is not None  # legacy unqualified total
    assert data['verified_fii_5d'] is None
    assert data['verified_dii_5d'] is None
    assert data['rollup_source_quality']=='MISSING_OR_UNVERIFIED_SESSIONS'


def test_fresh_qualified_fii_history_still_passes(tmp_path):
    days=[x.date() for x in pd.bdate_range(end=ist_now().date(),periods=6)]
    cfg=flow_cache(tmp_path,days)
    data=market_flows(cfg,download=False)
    assert data['verified_fii_5d']==550.
    assert data['verified_dii_5d']==-275.


def test_historical_deal_disclosure_exposes_observation_date(tmp_path):
    csvdir=tmp_path/'deals';csvdir.mkdir()
    day=(ist_now().date()-timedelta(days=3)).strftime('%d-%b-%Y').upper()
    (csvdir/'report.csv').write_text(
        'Date,Symbol,Client Name,Buy/Sell,Quantity Traded,Trade Price\n'
        f'{day},EXAMPLE,MUTUAL FUND EXAMPLE,BUY,100000,101.25\n')
    cfg=Config(deals_dir=str(csvdir),cache_dir=str(tmp_path/'cache'))
    status=flows_snapshot(cfg)
    assert status['deal_symbols']==1
    assert status['deals_age_calendar_days']==3
    assert status['deals_source_certainty'].startswith('EXCHANGE_REPORT_OR_OPERATOR_CSV')


def test_windows_full_source_refresh_attempts_all_factors_without_exposing_tokens(monkeypatch,tmp_path):
    import importlib.util
    from swingscreener import macro, flows
    import swingscreener.metal_macro as metals
    path=__import__('pathlib').Path(__file__).resolve().parents[1]/'tools'/'Refresh_Macro_Metals_Flows.py'
    spec=importlib.util.spec_from_file_location('macro_source_refresh_cli',path)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    calls=[]
    def fake_refresh(cfg,force=False):
        calls.append(('macro',force))
        return {'factor_coverage':'0/6','metal_coverage':'0/5',
           'factor_quality':{k:{'status':'PROVIDER_UNAVAILABLE','provider_attempts':[{'source':'yahoo','status':'PROVIDER_ERROR'}]}
                             for k in macro.MACRO_TICKERS},'missing_factors':['brent_crude'],'qualified_metals':[]}
    monkeypatch.setattr(macro,'fetch_live_macro_indicators',fake_refresh)
    monkeypatch.setattr(macro,'refresh_official_rbi_policy',lambda cfg:{'status':'SOURCE_MISSING'})
    monkeypatch.setattr(flows,'market_flows',lambda cfg,download=False:calls.append(('fii_dii',download)))
    monkeypatch.setattr(flows,'download_deals',lambda cfg:calls.append(('deals',True)))
    monkeypatch.setattr(flows,'flows_snapshot',lambda cfg,refresh=False:{'market_status':'MISSING','deal_symbols':0})
    monkeypatch.setenv('UPSTOX_ACCESS_TOKEN','PRIVATE_TEST_SECRET_NEVER_EMIT')
    report=module.refresh_market_sources(tmp_path)
    assert len(report['macro']['factors'])==len(macro.MACRO_TICKERS)==11
    assert calls==[('macro',True),('fii_dii',True),('deals',True)]
    assert report['flows']['market_status']=='MISSING'
    assert report['live_orders_enabled'] is False
    assert 'PRIVATE_TEST_SECRET_NEVER_EMIT' not in json.dumps(report)
