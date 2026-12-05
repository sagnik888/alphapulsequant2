"""v7.2.13 new regression cases: real-source semantics, no fabricated values."""
import datetime as dt
import json
import math
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pandas as pd
import pytest

from swingscreener import flows, macro


def cfg(tmp_path):
    return SimpleNamespace(cache_dir=str(tmp_path/'cache'),deals_dir=str(tmp_path/'deals'),
                           fpi_csv=str(tmp_path/'fpi.csv'),api_utilization=0.925)


def payload(category, date=None, buy=250_000_000.0, sell=100_000_000.0):
    date=date or flows.ist_now().date()
    millis=int(pd.Timestamp(date).tz_localize('Asia/Kolkata').timestamp()*1000)
    return {'status':'success','data':{'NSE_EQ|CASH':[
        {'time_stamp':millis,'buy_amount':buy,'sell_amount':sell}]}}


def response(data, status=200):
    r=Mock(status_code=status)
    r.json.return_value=data
    return r


def test_upstox_cash_currency_is_inr_not_crore(tmp_path,monkeypatch):
    monkeypatch.setenv('UPSTOX_ANALYTICS_TOKEN','test-placeholder-do-not-export')
    monkeypatch.delenv('UPSTOX_ACCESS_TOKEN',raising=False)
    called=[]
    def get(url, **kw):
        called.append((url,kw))
        return response(payload('fii' if url.endswith('fii') else 'dii'))
    monkeypatch.setattr('requests.get',get)
    obs=flows._upstox_cash_flow_observations(cfg(tmp_path))
    key=flows.ist_now().date().isoformat()
    assert obs[key]=={'fii':15.0,'dii':15.0}
    assert len(called)==2
    assert all(x[1]['params']=={'data_type':'NSE_EQ|CASH','interval':'1D'} for x in called)
    assert all(x[1]['headers']['Authorization'].startswith('Bearer ') for x in called)
    assert flows._flow_attempt_status(cfg(tmp_path),'upstox_fii')['status']=='SUCCESS'


def test_upstox_absence_does_not_make_fake_values(tmp_path,monkeypatch):
    monkeypatch.delenv('UPSTOX_ANALYTICS_TOKEN',raising=False)
    monkeypatch.delenv('UPSTOX_ACCESS_TOKEN',raising=False)
    monkeypatch.setattr('requests.get',lambda *_a,**_kw: pytest.fail('network on no token'))
    assert flows._upstox_cash_flow_observations(cfg(tmp_path))=={}
    assert flows._flow_attempt_status(cfg(tmp_path),'upstox_dii')['status']=='NO_AUTHENTICATED_TOKEN'


def test_upstox_rejects_future_negative_and_wrong_segment(tmp_path,monkeypatch):
    monkeypatch.setenv('UPSTOX_ACCESS_TOKEN','fake')
    monkeypatch.delenv('UPSTOX_ANALYTICS_TOKEN',raising=False)
    cases=[payload('fii',date=flows.ist_now().date()+dt.timedelta(days=3)),
           payload('fii',buy=-2),{'status':'success','data':{'NSE_FO|INDEX_FUTURES':[]}}]
    idx=[0]
    def get(*a,**kw):
        q=cases[idx[0]%len(cases)];idx[0]+=1
        return response(q)
    monkeypatch.setattr('requests.get',get)
    for _ in range(3):
        assert flows._upstox_cash_flow_observations(cfg(tmp_path))=={}


def test_upstox_invalid_timestamp_ms_never_reinterpreted_as_seconds(tmp_path,monkeypatch):
    monkeypatch.setenv('UPSTOX_ACCESS_TOKEN','fake')
    row=payload('fii')
    row['data']['NSE_EQ|CASH'][0]['time_stamp']=int(row['data']['NSE_EQ|CASH'][0]['time_stamp']/1000)
    monkeypatch.setattr('requests.get',lambda *_a,**_kw:response(row))
    assert flows._upstox_cash_flow_observations(cfg(tmp_path))=={}


def test_nse_fallback_does_not_override_authenticated_broker_same_day(tmp_path,monkeypatch):
    monkeypatch.setenv('UPSTOX_ACCESS_TOKEN','fake')
    monkeypatch.setattr('requests.get',lambda url,**kw:response(payload('fii' if url.endswith('fii') else 'dii')))
    class Session:
        headers={}
        def get(self,url,**kw):
            if url.endswith('/api/fiidiiTradeReact'):
                day=flows.ist_now().date().strftime('%d-%b-%Y')
                return response([{'category':'FII/FPI','date':day,'netValue':'-900'},
                                 {'category':'DII','date':day,'netValue':'-400'}])
            return response({})
    monkeypatch.setattr('requests.Session',Session)
    monkeypatch.setattr(flows,'get_limiter',lambda *_a,**_kw:SimpleNamespace(acquire=lambda:None))
    got=flows.market_flows(cfg(tmp_path),download=True)
    assert got['fii_last']==15.0 and got['dii_last']==15.0
    assert got['sources']=={'fii':'UPSTOX_NSE_EQ_CASH_INR_CONVERTED_CRORE',
                            'dii':'UPSTOX_NSE_EQ_CASH_INR_CONVERTED_CRORE'}
    saved=json.loads((tmp_path/'cache'/'fii_dii.json').read_text(encoding='utf-8'))
    today=flows.ist_now().date().isoformat()
    assert saved[today]['_sources']['fii'].startswith('UPSTOX_')


def test_partial_macro_only_verified_factor_contributions(monkeypatch):
    fake={'is_live_synced':False,'factor_coverage':'2/6',
          'qualified_factors':['brent_crude','rbi_repo'],
          'missing_factors':['natgas','usdinr','us10y','us_fed_irx'],
          'factor_quality':{'brent_crude':{'status':'VALID_DELAYED_DAILY'},'rbi_repo':{'status':'VALID_REFERENCE'}},
          'crude_chg_5d_pct':8.0,'rbi_chg_bps':0.0,'brent_usd':95.1}
    monkeypatch.setattr(macro,'fetch_live_macro_indicators',lambda *_a,**_kw:fake)
    result=macro.analyze_macro_impact(scenario='live')
    assert result['status']=='partial'
    assert result['scenario_mode']=='PARTIAL_OBSERVED_NOT_TRADE_SIGNAL'
    assert len(result['sub_industries'])==28
    assert not result['market_data_verified']
    assert not result['stock_specific_market_signals_available']
    assert result['top_beneficiaries']==[]
    for row in result['sub_industries']:
        assert row['channels']['natgas'] is None and row['channels']['usdinr'] is None
        assert row['channels']['compound'] is None
        assert row['macro_bonus']==0 and row['verdict']=='PARTIAL EVIDENCE ONLY'
        assert 'Not a price forecast' in row['expected_move']


def test_rbi_alone_does_not_make_partial_macro_ranking(monkeypatch):
    fake={'is_live_synced':False,'factor_coverage':'1/6',
          'qualified_factors':['rbi_repo'], 'missing_factors':['brent_crude','natgas','usdinr','us10y','us_fed_irx']}
    monkeypatch.setattr(macro,'fetch_live_macro_indicators',lambda *_a,**_kw:fake)
    result=macro.analyze_macro_impact(scenario='live')
    assert result['status']=='unavailable' and result['sub_industries']==[]


def test_macro_explicit_preset_still_renders_full_hypothetical_matrix():
    result=macro.analyze_macro_impact(scenario='crude_spike')
    assert len(result['sub_industries'])==28
    assert result['scenario_mode']=='HYPOTHETICAL_NOT_LIVE'
    assert not result['market_data_verified']


def test_flow_scheduler_reserves_lock_before_thread_launch(monkeypatch):
    import api
    started=[]
    class FrozenThread:
        def __init__(self,*a,**kw):started.append(kw)
        def start(self):pass
    assert not api._FLOW_JOB_LOCK.locked()
    monkeypatch.setattr(api,'Thread',FrozenThread)
    try:
        assert api._schedule_flow_refresh()['status']=='SCHEDULED'
        assert api._schedule_flow_refresh()['status']=='ALREADY_RUNNING'
        assert len(started)==1
    finally:
        api._FLOW_JOB_LOCK.release()


def test_frontend_has_partial_evidence_guard_and_async_status():
    content=(Path(__file__).parents[1]/'webapp'/'index.html').read_text(encoding='utf-8')
    assert 'PARTIAL_OBSERVED_NOT_TRADE_SIGNAL' in content
    assert 'UPSTOX' in content
