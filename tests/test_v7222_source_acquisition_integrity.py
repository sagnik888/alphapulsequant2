"""v7.2.30: adversarial, controlled-response source recovery tests.

No test uses live market data, synthetic values are confined to test fixtures,
and no producer is allowed to turn a missing quote into a tradable observation.
"""
import json
from datetime import timedelta
from types import SimpleNamespace

import pandas as pd
import requests
from swingscreener import data, flows, macro
from swingscreener.config import Config


def _fixture_chart():
    dates=pd.bdate_range(end=pd.Timestamp.now(tz='Asia/Kolkata').date()-timedelta(days=1),periods=66)
    # Exchange-hosted daily observations are dated in native session timezone.
    times=[int((pd.Timestamp(x).tz_localize('America/New_York')+pd.Timedelta(hours=16)).timestamp()) for x in dates]
    close=[78+i*.02 for i in range(len(times))]
    return {'chart':{'result':[{'timestamp':times,'meta':{'exchangeTimezoneName':'America/New_York'},
             'indicators':{'quote':[{'open':close,'high':[c+1 for c in close],
              'low':[c-1 for c in close],'close':close,'volume':[1000]*len(close)}]}}]}}


def test_yahoo_switches_hosts_after_http_403(monkeypatch):
    calls=[]
    class Response:
        def __init__(self,status):self.status_code=status;self.headers={}
        def json(self):return _fixture_chart()
    def fake_get(url,**kwargs):
        calls.append(url)
        return Response(403 if 'query1' in url else 200)
    monkeypatch.setattr(requests,'get',fake_get)
    p=data.YahooProvider(Config())
    got=p._download_v8_single('BZ=F',period='6mo',market_session_date=True)
    assert len(got)>=22
    assert 'query1.finance.yahoo.com' in calls[0]
    assert 'query2.finance.yahoo.com' in calls[1]
    assert got.index[-1].date() <= data.ist_now().date()


def test_yahoo_switches_after_transient_transport_error(monkeypatch):
    hosts=[]
    class Response:
        status_code=200;headers={}
        def json(self):return _fixture_chart()
    def fake_get(url,**kwargs):
        hosts.append(url)
        if len(hosts)==1:raise requests.ConnectionError('offline edge')
        return Response()
    monkeypatch.setattr(requests,'get',fake_get)
    got=data.YahooProvider(Config())._download_v8_single('GC=F',period='6mo',market_session_date=True)
    assert len(got)>30 and len(hosts)==2


def test_both_yahoo_hosts_unavailable_return_empty_not_fake(monkeypatch):
    calls=[]
    def denied(url,**kwargs):
        calls.append(url)
        return SimpleNamespace(status_code=403,headers={})
    monkeypatch.setattr(requests,'get',denied)
    got=data.YahooProvider(Config())._download_v8_single('INR=X',period='6mo')
    assert got.empty and len(calls)==3
    assert any('query1' in x for x in calls) and any('query2' in x for x in calls)


def _flow_cache(tmp_path,source_mask):
    root=tmp_path/'cache';root.mkdir()
    session_days=pd.bdate_range(end=data.ist_now().date(),periods=6)
    hist={}
    for i,day in enumerate(session_days):
        rec={'fii':float(100+i),'dii':float(-50-i),'_sources':{}}
        for cat in ('fii','dii'):
            if source_mask(i,cat):rec['_sources'][cat]='NSE_PROVISIONAL_CASH_API_CRORE'
        hist[day.date().isoformat()]=rec
    (root/'fii_dii.json').write_text(json.dumps(hist))
    return Config(cache_dir=str(root))


def test_all_verified_flow_days_have_distinct_verified_rollups(tmp_path):
    cfg=_flow_cache(tmp_path,lambda *_:True)
    r=flows.market_flows(cfg,download=False)
    assert r['verified_fii_5d']==r['fii_5d']
    assert r['verified_dii_5d']==r['dii_5d']
    assert r['rollup_source_quality']=='VERIFIED_ALL_SESSIONS'


def test_one_unverified_flow_day_does_not_create_verified_aggregate(tmp_path):
    cfg=_flow_cache(tmp_path,lambda i,cat:not(i==3 and cat=='fii'))
    r=flows.market_flows(cfg,download=False)
    assert r['fii_5d'] is not None   # Backward-compatible raw sum, explicitly not verified
    assert r['verified_fii_5d'] is None
    assert r['verified_dii_5d'] is not None
    assert r['rollup_source_quality']=='MISSING_OR_UNVERIFIED_SESSIONS'


def test_missing_market_data_stays_unavailable(monkeypatch,tmp_path):
    monkeypatch.setattr(macro,'_MACRO_CACHE',{'ts':0.,'state':{},'series':{}})
    monkeypatch.setattr(data.YahooProvider,'_download_v8_single',lambda *a,**k:pd.DataFrame())
    monkeypatch.setattr('swingscreener.macro_sources.yfinance_macro_history',lambda *a,**k:pd.DataFrame())
    monkeypatch.delenv('MACRO_BROKER_MAP',raising=False)
    state=macro.fetch_live_macro_indicators(Config(cache_dir=str(tmp_path)),force=True)
    assert not state['is_live_synced']
    assert state['metal_coverage']=='0/5'
    assert 'brent_crude' in state['missing_factors']
    assert state.get('brent_usd') is None
