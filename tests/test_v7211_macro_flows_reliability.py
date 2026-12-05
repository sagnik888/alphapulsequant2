"""Regression coverage for market-flow scheduler and macro source integrity (fixtures only)."""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock
import numpy as np
import pandas as pd
from fastapi.testclient import TestClient
import api
from swingscreener import macro, flows
from swingscreener.config import Config


def conf(tmp_path):
    return Config(cache_dir=str(tmp_path/'cache'),deals_dir=str(tmp_path/'deals'),
                  fpi_csv=str(tmp_path/'fpi.csv'))


def test_yahoo_mixed_yield_scale_rejected():
    today=datetime.now(timezone.utc).date()
    ix=pd.bdate_range(end=today,periods=30)
    vals=[42.3]*30;vals[-3]=4.3
    state={};meta={'source':'YAHOO_FINANCE_V8_DAILY'}
    ok=macro._extract_macro_close_series(pd.DataFrame({'close':vals},index=ix),today,'us10y',state,meta)
    assert not ok and meta['status']=='MIXED_YIELD_SCALE'
    assert 'us10y_pct' not in state


def test_yahoo_consistent_yield_scale_normalizes_all_reference_values():
    today=datetime.now(timezone.utc).date();ix=pd.bdate_range(end=today,periods=35)
    vals=np.linspace(41,44,35)
    state={};meta={'source':'YAHOO_FINANCE_V8_DAILY'}
    assert macro._extract_macro_close_series(pd.DataFrame({'close':vals},index=ix),today,'us10y',state,meta)
    assert state['us10y_pct']==4.4 and meta['yield_scale_divisor']==10
    assert abs(state['us10y_chg_5d_bps'])<10


def test_market_flow_refuses_future_and_nan_records(tmp_path,monkeypatch):
    cfg=conf(tmp_path)
    day=datetime.now(timezone.utc).date()
    valid=day.strftime('%d-%b-%Y')
    future=(day+timedelta(days=2)).strftime('%d-%b-%Y')
    rows=[{'category':'FII/FPI','date':valid,'netValue':'1,023.5'},
          {'category':'DII','date':valid,'netValue':'-150.2'},
          {'category':'FII/FPI','date':future,'netValue':'999999'},
          {'category':'DII','date':future,'netValue':'nan'}]
    class Response:
        status_code=200
        def json(self):return rows
    class Session:
        headers={}
        def get(self,*a,**k):return Response()
    import requests
    monkeypatch.setattr(requests,'Session',lambda:Session())
    monkeypatch.setattr(flows.get_limiter('nse_archives'), 'acquire', lambda:None)
    out=flows.market_flows(cfg,download=True)
    assert out['fii_last']==1023.5 and out['dii_last']==-150.2
    data=json.loads((Path(cfg.cache_dir)/'fii_dii.json').read_text(encoding='utf-8'))
    assert list(data)==[day.isoformat()]
    assert flows._flow_attempt_status(cfg,'fii_dii')['status']=='SUCCESS'


def test_flow_provider_error_retains_cache_and_reports_failure(tmp_path,monkeypatch):
    cfg=conf(tmp_path);c=Path(cfg.cache_dir);c.mkdir()
    day=datetime.now(timezone.utc).date().isoformat()
    (c/'fii_dii.json').write_text(json.dumps({day:{'fii':100,'dii':-20}}))
    import requests
    def fail():raise RuntimeError('blocked')
    monkeypatch.setattr(requests,'Session',fail)
    out=flows.market_flows(cfg,download=True)
    assert out['fii_last']==100 and out['dii_last']==-20
    assert flows._flow_attempt_status(cfg,'fii_dii')['status']=='PROVIDER_ERROR'


def test_deal_rejects_ambiguous_side_future_and_nonpositive(tmp_path):
    cfg=conf(tmp_path);p=Path(cfg.deals_dir);p.mkdir()
    from swingscreener.data import ist_now
    day=ist_now().date().strftime('%d-%b-%Y')
    future=(ist_now().date()+timedelta(days=1)).strftime('%d-%b-%Y')
    (p/'actual.csv').write_text('Date,Symbol,Client Name,Buy/Sell,Quantity,Price\n'
        +f'{day},RELIANCE,RAM KUMAR,BUY,1000,2000\n'
        +f'{day},RELIANCE,RAM KUMAR,CANCELLED,1000,2000\n'
        +f'{day},RELIANCE,RAM KUMAR,SELL,-1000,2000\n'
        +f'{future},RELIANCE,RAM KUMAR,BUY,1000,2000\n')
    d=flows.load_deals(cfg)
    assert d is not None and d.loc['RELIANCE','deal_n']==1
    assert d.loc['RELIANCE','deal_net_cr']==0.2


def test_header_only_and_rejected_only_deals_do_not_crash_flows(tmp_path):
    cfg=conf(tmp_path)
    folder=Path(cfg.deals_dir);folder.mkdir()
    (folder/'no_records.csv').write_text('Date,Symbol,Client Name,Buy/Sell,Quantity,Price\nNO RECORDS,,,,,\n')
    assert flows.load_deals(cfg) is None
    resp=flows.flows_snapshot(cfg,refresh=False)
    assert resp['deal_symbols']==0 and resp['deals_status']=='NO_RECENT_DEALS'


def test_flow_snapshot_includes_refresh_diagnostics(tmp_path):
    cfg=conf(tmp_path)
    flows._record_flow_attempt(cfg,'fii_dii','HTTP_ERROR',detail='HTTP 403')
    out=flows.flows_snapshot(cfg,refresh=False)
    assert out['refresh_diagnostics']['market']['status']=='HTTP_ERROR'
    assert out['market'] is None


def test_macro_incomplete_coverage_is_explicit(monkeypatch):
    today=datetime.now(timezone.utc).date()
    fake={'factor_quality':{'brent_crude':{'asof':today.isoformat(),
       'status':'VALID_DELAYED_DAILY','source':'YAHOO_FINANCE_V8_DAILY'}},'brent_usd':82,'crude_chg_5d_pct':1.5}
    monkeypatch.setattr(macro,'_policy_reference',lambda:{'status':'STALE_REFERENCE','value':None,'change_bps':None})
    got=macro._macro_state_validity(fake,today)
    assert got['factor_coverage']=='1/6' and 'rbi_repo' in got['missing_factors']
    assert not got['is_live_synced']


def test_flow_worker_uses_independent_background_path(monkeypatch):
    calls=[]
    from swingscreener import flows as f
    monkeypatch.setattr(f,'market_flows',lambda cfg,download=True:calls.append('market'))
    monkeypatch.setattr(f,'download_deals',lambda cfg:calls.append('deals'))
    class Stop:
        count=0
        def wait(self,delay):
            self.count+=1
            return self.count>1
        def is_set(self):return False
    api._flows_background_refresh(Stop())
    assert calls==['market','deals']


def test_http_flow_status_is_unauthenticated_read_only_and_refresh_is_protected():
    c=TestClient(api.app)
    assert c.get('/api/flows/status').status_code==200
    assert c.post('/api/flows/refresh').status_code==401
    assert c.get('/api/macro/analyze?scenario=crude_spike').status_code==200
    assert c.get('/api/macro/analyze?scenario=live&refresh_live=true').status_code==401


def test_ui_source_diagnostics_and_no_implicit_macro_custom():
    root=Path(__file__).resolve().parents[1]
    html=(root/'webapp/index.html').read_text(encoding='utf-8')
    assert 'data.refresh_diagnostics' in html and 'STATE.flowAutoPollStarted' in html
    assert "await requestMacroAnalysis({scenario:chosen,custom:chosen==='custom'})" in html
    assert '<option value="custom">Custom HYPOTHETICAL' in html
    assert "custom:chosen==='live'&&filled===6" not in html
