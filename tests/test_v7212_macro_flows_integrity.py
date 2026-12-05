"""v7.2.12 adversarial source-integrity and manual-refresh acceptance tests."""
import io
import json
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock
import pandas as pd
from fastapi.testclient import TestClient
import api
from swingscreener import flows, macro
from swingscreener.config import Config
from swingscreener.data import ist_now


def conf(tmp_path):
    return Config(cache_dir=str(tmp_path/'cache'),deals_dir=str(tmp_path/'deals'),fpi_csv=str(tmp_path/'fpi.csv'))


def test_malformed_nse_html_and_fake_csv_are_not_accepted():
    assert flows._validate_official_deal_csv(b'<html>blocked,please login</html>'*20)[0]=='INVALID_FORMAT'
    assert flows._validate_official_deal_csv(b'Timestamp,Message,Code\n2026-11-12,NO ACCESS,403\n' * 3)[0]=='INVALID_SCHEMA'
    assert flows._validate_official_deal_csv(b'Date,Symbol,Client Name,Buy/Sell,Quantity,Price\n')[0]=='INVALID_SIZE'


def test_valid_nse_deal_csv_is_accepted_and_parseable(tmp_path):
    d=ist_now().date().strftime('%d-%b-%Y')
    payload=(f'Date,Symbol,Client Name,Buy/Sell,Quantity,Price\n{d},RELIANCE,FIDELITY FUNDS,BUY,10000,1200\n').encode()
    assert flows._validate_official_deal_csv(payload)==('VALID_DISCLOSURE',1)
    cfg=conf(tmp_path);f=Path(cfg.deals_dir)/'bulk.csv';f.parent.mkdir(parents=True);f.write_bytes(payload)
    data=flows.load_deals(cfg)
    assert data is not None and data.loc['RELIANCE','deal_n']==1


def test_provider_html_rejection_does_not_poison_previous_deals(tmp_path,monkeypatch):
    cfg=conf(tmp_path);folder=Path(cfg.deals_dir);folder.mkdir()
    previous=folder/f"auto_bulk_{ist_now():%Y%m%d}.csv"
    previous.write_text('Date,Symbol,Client Name,Buy/Sell,Quantity,Price\n')
    class Response:
        status_code=200
        content=b'<html>Access denied,NSExxx</html>'*20
    class Session:
        def __init__(self):self.headers={}
        def get(self,*args,**kwargs):return Response()
    import requests
    monkeypatch.setattr(requests,'Session',Session)
    monkeypatch.setattr(flows.get_limiter('nse_archives'),'acquire',lambda:None)
    assert flows.download_deals(cfg)==0
    assert previous.read_text(encoding='utf-8').startswith('Date,Symbol')
    assert flows._flow_attempt_status(cfg,'deals')['status']=='UNAVAILABLE'


def test_partial_fii_dii_shows_independent_values_and_dates(tmp_path):
    cfg=conf(tmp_path);p=Path(cfg.cache_dir);p.mkdir()
    today=ist_now().date();yesterday=(today-timedelta(days=1)).isoformat()
    p.joinpath('fii_dii.json').write_text(json.dumps({yesterday:{'fii':120.4,'dii':-40},today.isoformat():{'fii':-33.5}}))
    status=flows.flows_snapshot(cfg)
    assert status['market_status']=='PARTIAL'
    assert status['market']['fii_last']==-33.5
    assert status['market']['dii_last']==-40
    assert status['market']['dii_last_day']==yesterday
    assert status['market']['fii_last_day']==today.isoformat()


def test_recent_rbi_rate_unquantified_change_cannot_create_verified_macro(monkeypatch):
    today=datetime.now(timezone.utc).date()
    factors={k:{'status':'VALID_DELAYED_DAILY','asof':today.isoformat()} for k in macro.MACRO_TICKERS}
    state={'factor_quality':factors,**{f:80.0 for f,_,_ in macro._MACRO_FIELDS.values()}}
    monkeypatch.setattr(macro,'_policy_reference',lambda:{'status':'CHANGE_UNAVAILABLE','value':5.5,'change_bps':None})
    result=macro._macro_state_validity(state,today)
    assert not result['is_live_synced'] and 'rbi_repo' in result['missing_factors']
    assert result['rbi_chg_bps'] is None


def test_official_rbi_refresh_unchanged_dated_rate(monkeypatch,tmp_path):
    policy=tmp_path/'reference.json'
    old={'rbi_repo_pct':5.5,'effective_date':'2026-10-07','observed_date':'2026-11-10','source_url':'https://www.rbi.org.in/'}
    policy.write_text(json.dumps(old))
    monkeypatch.setattr(macro,'MACRO_REFERENCE_PATH',policy)
    class Response:
        status_code=200
        headers={'Content-Type':'text/html; charset=UTF-8'}
        text='<html><body>'+'X'*200+'<table><tr><td>Policy Repo Rate</td><td>: 5.50%</td></tr></table></body></html>'
        content=text.encode()
    import requests
    monkeypatch.setattr(requests,'get',lambda *a,**kw:Response())
    cfg=conf(tmp_path)
    result=macro.refresh_official_rbi_policy(cfg)
    assert result['status']=='VERIFIED_UNCHANGED_RATE'
    assert macro._policy_reference(cfg=cfg)['status']=='VALID_REFERENCE'


def test_official_rbi_rate_change_fails_closed_until_effective_date_verified(monkeypatch,tmp_path):
    policy=tmp_path/'reference.json'
    policy.write_text(json.dumps({'rbi_repo_pct':5.5,'effective_date':'2026-10-07','observed_date':'2026-11-10','source_url':'https://www.rbi.org.in/'}))
    monkeypatch.setattr(macro,'MACRO_REFERENCE_PATH',policy)
    class Response:
        status_code=200
        headers={'Content-Type':'text/html'}
        text='<html><body>'+'X'*200+'Policy Repo Rate : 6.00%</body></html>'
        content=text.encode()
    import requests
    monkeypatch.setattr(requests,'get',lambda *a,**kw:Response())
    cfg=conf(tmp_path)
    assert macro.refresh_official_rbi_policy(cfg)['status']=='EFFECTIVE_DATE_UNVERIFIED'
    assert macro._policy_reference(cfg=cfg)['status']=='POLICY_CHANGE_UNVERIFIED'
    assert macro._policy_reference(cfg=cfg)['value'] is None


def test_rbi_network_failure_keeps_reference_unmodified(monkeypatch,tmp_path):
    p=tmp_path/'policy.json';p.write_text(json.dumps({'rbi_repo_pct':5.5,'effective_date':'2026-10-07','observed_date':'2026-11-10','source_url':'https://www.rbi.org.in/'}))
    monkeypatch.setattr(macro,'MACRO_REFERENCE_PATH',p)
    import requests
    def err(*a,**kw):raise requests.Timeout('blocked')
    monkeypatch.setattr(requests,'get',err)
    cfg=conf(tmp_path)
    assert macro.refresh_official_rbi_policy(cfg)['status']=='PROVIDER_UNAVAILABLE'
    assert not (Path(cfg.cache_dir)/'rbi_policy_autofetched.json').exists()


def test_background_refresh_posts_are_protected_and_quick(monkeypatch):
    monkeypatch.setattr(api,'_schedule_flow_refresh',lambda:{'status':'SCHEDULED'})
    monkeypatch.setattr(api,'_schedule_macro_refresh',lambda:{'status':'SCHEDULED'})
    with TestClient(api.app) as c:
        assert c.post('/api/flows/refresh').status_code==401
        assert c.post('/api/macro/refresh').status_code==401
        headers={'X-AlphaPulse-Token':api._ADMIN_TOKEN}
        assert c.post('/api/flows/refresh',headers=headers).json()['refresh_job']['status']=='SCHEDULED'
        assert c.post('/api/macro/refresh',headers=headers).json()['refresh_job']['status']=='SCHEDULED'
        assert c.get('/api/macro/analyze?scenario=crude_spike').status_code==200


def test_dashboard_uses_nonblocking_jobs_and_independent_cash_fields():
    s=(Path(__file__).resolve().parents[1]/'webapp/index.html').read_text(encoding='utf-8')
    assert "apiEndpoint('macro/refresh')" in s
    assert "apiEndpoint(refresh?'flows/refresh':'flows/status')" in s
    assert 'cashLabel(market?.fii_last,market?.fii_last_day)' in s
    assert 'cashLabel(market?.dii_last,market?.dii_last_day)' in s


def test_archive_fallback_recovers_official_disclosure_when_daily_is_empty(monkeypatch,tmp_path):
    cfg=conf(tmp_path)
    date=ist_now().strftime('%d-%b-%Y')
    valid=(f'Date,Symbol,Client Name,Buy/Sell,Quantity,Price\n{date},RELIANCE,FIDELITY FUNDS,BUY,4000,900\n').encode()
    class Response:
        status_code=200
        def __init__(self,content):self.content=content
    class Session:
        def __init__(self):self.headers={};self.urls=[]
        def get(self,url,**kw):
            self.urls.append(url)
            if 'historicalOR/' in url:return Response(valid)
            if 'nsearchives' in url:return Response(b'<html>blocked,please login</html>'*20)
            return Response(b'<html><body>NSE home</body></html>'*20)
    import requests
    monkeypatch.setattr(requests,'Session',Session)
    monkeypatch.setattr(flows.get_limiter('nse_archives'),'acquire',lambda:None)
    assert flows.download_deals(cfg)==2
    loaded=flows.load_deals(cfg)
    assert loaded is not None and int(loaded.loc['RELIANCE','deal_n'])>=1
    diag=flows._flow_attempt_status(cfg,'deals')
    assert diag['status']=='SUCCESS' and 'historical_VALID_DISCLOSURE' in diag['detail']


def test_cached_macro_prices_without_history_cannot_become_false_zero_shocks(monkeypatch):
    today=datetime.now(timezone.utc).date()
    quoted={k:{'status':'VALID_DELAYED_DAILY','source':'YAHOO_FINANCE_V8_DAILY','asof':today.isoformat()}
            for k in macro.MACRO_TICKERS}
    state={'factor_quality':quoted,**{field:80.0 for field,unit,label in macro._MACRO_FIELDS.values()}}
    monkeypatch.setattr(macro,'_policy_reference',lambda:{'status':'VALID_REFERENCE','value':5.5,'change_bps':0.0})
    result=macro._macro_state_validity(state,today)
    assert result['factor_coverage']=='1/6'
    assert result['missing_factor_reasons']['brent_crude']=='CHANGE_HISTORY_UNAVAILABLE'
    assert not result['is_live_synced']
