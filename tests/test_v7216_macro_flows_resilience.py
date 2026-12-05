"""Failure-first regressions for the v7.2.16 Macro and Flows provenance/refresh fixes.

All fixture amounts are fabricated solely for automated testing. Never published as prices.
"""
import json
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pandas as pd

import api
from swingscreener import flows


def _cfg(tmp_path):
    return SimpleNamespace(cache_dir=str(tmp_path/'cache'), deals_dir=str(tmp_path/'deals'),
                           fpi_csv=str(tmp_path/'fpi.csv'),api_utilization=.925)


def test_job_does_not_claim_download_success_from_unverified_cached_flow(monkeypatch):
    today=flows.ist_now().date().isoformat()
    monkeypatch.setattr(flows,'market_flows',lambda cfg,download=True:
                        {'fii_last':112.,'dii_last':-13.,'fii_last_day':today,
                         'dii_last_day':today,'sources':{'fii':'LEGACY_CACHE_SOURCE_UNVERIFIED',
                                                       'dii':'LEGACY_CACHE_SOURCE_UNVERIFIED'}})
    monkeypatch.setattr(flows,'load_deals',lambda cfg:pd.DataFrame({'x':[1]}))
    monkeypatch.setattr(flows,'download_deals',lambda cfg:0)
    monkeypatch.setattr(flows,'_flow_attempt_status',lambda cfg,kind:{'status':'HTTP_ERROR'})
    api._flow_refresh_once()
    job=api._FLOW_JOB_STATUS
    assert job['status']!='READY'
    assert job['market_retrieval_succeeded'] is False
    assert job['deal_retrieval_succeeded'] is False
    assert job['market_cache_source_verified'] is False


def test_job_has_separate_cache_and_current_refresh_evidence(monkeypatch):
    today=flows.ist_now().date().isoformat()
    monkeypatch.setattr(flows,'market_flows',lambda cfg,download=True:
                        {'fii_last':3.,'dii_last':-2.,'fii_last_day':today,
                         'dii_last_day':today,'sources':{'fii':'NSE_PROVISIONAL_CASH_API_CRORE',
                                                       'dii':'NSE_PROVISIONAL_CASH_API_CRORE'}})
    monkeypatch.setattr(flows,'load_deals',lambda cfg:pd.DataFrame({'x':[1]}))
    monkeypatch.setattr(flows,'download_deals',lambda cfg:0)
    monkeypatch.setattr(flows,'_flow_attempt_status',lambda cfg,kind:{'status':'HTTP_ERROR'})
    api._flow_refresh_once()
    assert api._FLOW_JOB_STATUS['market_cache_source_verified'] is True
    assert api._FLOW_JOB_STATUS['market_retrieval_succeeded'] is False
    assert api._FLOW_JOB_STATUS['status']!='READY'


def test_job_exception_records_finished_error_not_endless_running(monkeypatch):
    monkeypatch.setattr(flows,'market_flows',lambda cfg,download=True:None)
    monkeypatch.setattr(flows,'download_deals',lambda cfg:0)
    def fail(_):
        raise RuntimeError('disclosure-store-broken')
    monkeypatch.setattr(flows,'load_deals',fail)
    api._flow_refresh_once()
    assert api._FLOW_JOB_STATUS['status']=='ERROR'
    assert 'completed_utc' in api._FLOW_JOB_STATUS
    assert not api._FLOW_JOB_LOCK.locked()


def test_nse_conflicting_same_day_rows_not_accepted(monkeypatch,tmp_path):
    cfg=_cfg(tmp_path)
    today=flows.ist_now().date()
    raw_date=today.strftime('%d-%b-%Y')
    payload=[{'category':'FII/FPI','date':raw_date,'netValue':'100.50'},
             {'category':'FII/FPI','date':raw_date,'netValue':'-300.50'},
             {'category':'DII','date':raw_date,'netValue':'21.00'}]
    monkeypatch.delenv('UPSTOX_ACCESS_TOKEN',raising=False)
    monkeypatch.delenv('UPSTOX_ANALYTICS_TOKEN',raising=False)
    monkeypatch.setattr(flows,'get_limiter',lambda *a,**kw:SimpleNamespace(acquire=lambda:None))
    class R:
        status_code=200
        def json(self):return payload
    class Session:
        def __init__(self):self.headers={}
        def get(self,*args,**kwargs):return R()
    monkeypatch.setattr('requests.Session',Session)
    got=flows.market_flows(cfg,download=True)
    raw=json.loads((Path(cfg.cache_dir)/'fii_dii.json').read_text(encoding='utf-8'))
    assert 'fii' not in raw[ today.isoformat() ]
    assert raw[today.isoformat()]['dii']==21.0
    assert flows._flow_attempt_status(cfg,'fii_dii')['status']=='DUPLICATE_CONFLICT'


def test_flows_ui_displays_cached_vs_fresh_source_labels():
    html=(Path(__file__).parents[1]/'webapp/index.html').read_text(encoding='utf8')
    assert 'market_cache_source_verified' in html
    assert 'market_retrieval_succeeded' in html


def test_upstox_bad_analytics_token_falls_back_to_valid_daily_token(monkeypatch,tmp_path):
    monkeypatch.setenv('UPSTOX_ANALYTICS_TOKEN','bad-analytics-fixture')
    monkeypatch.setenv('UPSTOX_ACCESS_TOKEN','working-daily-fixture')
    today=flows.ist_now().date()
    now=int(pd.Timestamp(today).tz_localize('Asia/Kolkata').timestamp()*1000)
    calls=[]
    def fake_get(url,**kw):
        bearer=kw.get('headers',{}).get('Authorization','')
        calls.append(bearer)
        if bearer=='Bearer bad-analytics-fixture':
            return SimpleNamespace(status_code=401)
        return SimpleNamespace(status_code=200,json=lambda:{'status':'success','data':{
            'NSE_EQ|CASH':[{'time_stamp':now,'buy_amount':20000000,'sell_amount':10000000}]}})
    monkeypatch.setattr('requests.get',fake_get)
    result=flows._upstox_cash_flow_observations(_cfg(tmp_path))
    assert result[today.isoformat()]=={'fii':1.0,'dii':1.0}
    assert calls==['Bearer bad-analytics-fixture','Bearer working-daily-fixture']*2
    assert flows._flow_attempt_status(_cfg(tmp_path),'upstox_fii')['status']=='SUCCESS'


def test_upstox_both_tokens_denied_records_explicit_auth_failure(monkeypatch,tmp_path):
    monkeypatch.setenv('UPSTOX_ANALYTICS_TOKEN','invalid1')
    monkeypatch.setenv('UPSTOX_ACCESS_TOKEN','invalid2')
    monkeypatch.setattr('requests.get',lambda url,**kw:SimpleNamespace(status_code=401))
    cfg=_cfg(tmp_path)
    assert flows._upstox_cash_flow_observations(cfg)=={}
    assert flows._flow_attempt_status(cfg,'upstox_fii')['status']=='AUTH_REJECTED'
    assert flows._flow_attempt_status(cfg,'upstox_dii')['status']=='AUTH_REJECTED'


def test_current_market_flow_does_not_depend_on_deal_disclosure_success(monkeypatch):
    """The market-level data and bulk/block deals have separate source readiness."""
    from datetime import datetime,timezone
    today=flows.ist_now().date().isoformat()
    monkeypatch.setattr(flows,'market_flows',lambda cfg,download=True:{
        'fii_last':10.0,'dii_last':-10.0,'fii_last_day':today,'dii_last_day':today,
        'sources':{'fii':'NSE_PROVISIONAL_CASH_API_CRORE','dii':'NSE_PROVISIONAL_CASH_API_CRORE'}})
    monkeypatch.setattr(flows,'load_deals',lambda cfg:None)
    monkeypatch.setattr(flows,'download_deals',lambda cfg:0)
    monkeypatch.setattr(flows,'_flow_attempt_status',lambda cfg,kind:{
        'status':'SUCCESS' if kind=='fii_dii' else 'HTTP_ERROR',
        'last_attempt_utc':datetime.now(timezone.utc).isoformat()})
    api._flow_refresh_once()
    assert api._FLOW_JOB_STATUS['status']=='READY_MARKET_ONLY'
    assert api._FLOW_JOB_STATUS['market_retrieval_succeeded'] is True
    assert api._FLOW_JOB_STATUS['deal_retrieval_succeeded'] is False
