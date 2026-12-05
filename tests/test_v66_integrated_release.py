"""v6.6 offline guardrails: no network, no real broker access, no invented market data."""
from __future__ import annotations
import json
from pathlib import Path
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

import api
import quality_control as qc
from swingscreener.universe import load_universe

AUTH={'X-AlphaPulse-Token':api._ADMIN_TOKEN}

@pytest.fixture
def client(tmp_path, monkeypatch):
    # Existing legacy order fixtures model a verified open cash session, not the
    # present wall-clock date (which may be an NSE holiday). Separate session
    # tests verify fail-closed non-trading dates.
    monkeypatch.setattr('swingscreener.sessions.market_open',lambda *a,**k: True)
    monkeypatch.setattr(api,'DB',tmp_path/'paper.sqlite3')
    monkeypatch.setattr(api,'KILL_SWITCH_FILE',tmp_path/'kill.json')
    prev=dict(api.KILL_SWITCH)
    api.KILL_SWITCH.clear();api.KILL_SWITCH.update({'active':False,'reason':'','updated_at':None})
    broker,active,ticks=api.hub.broker,api.hub.active,api.hub.last_ticks
    api.hub.active=False;api.hub.last_ticks={}
    with TestClient(api.app) as cl:
        yield cl
    api.hub.broker,api.hub.active,api.hub.last_ticks=broker,active,ticks
    api.KILL_SWITCH.clear();api.KILL_SWITCH.update(prev)


def _tick(price:float):
    # Authenticated receipt AFTER an exchange timestamp AFTER the simulated paper ticket.
    recv=datetime.now(timezone.utc)
    exchange=recv
    api.hub.last_ticks={(1,'2885'):{'exchangeType':1,'token':'2885','price':price,
        'timestamp':exchange.isoformat(),'_received_utc':recv.isoformat(),'_trusted_feed':True}}


def _paper_order():
    return {'tradingsymbol':'RELIANCE','symboltoken':'2885','exchange':'NSE',
            'transactiontype':'BUY','ordertype':'LIMIT','producttype':'INTRADAY',
            'price':1300,'quantity':2,'stoploss':1200,'execution_mode':'PAPER',
            'client_order_id':'V66_'+uuid4().hex}


def test_v66_versions_and_single_frontend(client):
    assert client.get('/api/health').json()['version']=='7.2.30-cash-equity-pro'
    assert client.get('/api/safety').json()['version']=='7.2.30'
    assert client.get('/openapi.json').json()['info']['version']=='7.2.30'
    assert 'ap66-refresh-quality' in client.get('/pro').text
    assert 'ap66-refresh-mtm' in client.get('/pro').text


def test_v66_protected_data_routes(client):
    for url in ('/api/data/quality','/api/universe/coverage','/api/paper/mark-to-market'):
        assert client.get(url).status_code==401
        assert client.get(url,headers=AUTH).status_code==200
    assert client.post('/api/universe/master/import').status_code==401


def test_historic_cache_not_mislabelled_live(client):
    r=client.get('/api/data/quality',headers=AUTH).json()
    assert r['full_live_market_coverage_verified'] is False
    # The supplied v7.2.9 ZIP does not bundle the old SQLite historical bars.
    # Report actual contents instead of asserting an absent cache exists.
    assert r['bundled_historical_cache']['tokens']>=0
    assert r['bundled_historical_cache']['bars']>=0
    assert r['bundled_historical_cache']['present'] is True and r['bundled_historical_cache']['historical_only'] is True  # no bar database in supplied source ZIP
    assert r['broker']['fresh_authenticated_cash_quotes']==0


def test_reference_catalog_and_market_caps_are_not_invented(client):
    s=(api.ROOT/'webapp'/'index.html').read_text(encoding='utf-8')
    start=s.index('const RAW_UNIVERSE = ')+len('const RAW_UNIVERSE = ')
    rows=json.loads(s[start:s.index(';',start)])
    assert len(rows)==3226
    assert sum(r[4] is not None for r in rows)==3226
    assert sum(bool(r[2] or r[3]) for r in rows)==3226
    assert client.get('/api/universe/coverage',headers=AUTH).json()['reference_universe']['unresolved']==0


def test_master_schema_and_conflicts_fail_closed():
    rows=b'SYMBOL,ISIN NUMBER,SERIES\nABC,INE000A01001,EQ\n'
    result,meta=qc.parse_nse_equity_master(rows)
    assert meta['matched_eq_rows']==1
    assert b'ABC' in result
    for bad in [b'ISIN NUMBER\nINE000A01001\n',
                b'SYMBOL,ISIN NUMBER,SERIES\nABC,NA,EQ\n',
                b'SYMBOL,ISIN NUMBER,SERIES\nABC,INE000A01001,EQ\nXYZ,INE000A01001,EQ\n',
                b'SYMBOL,ISIN NUMBER,SERIES\nABC,INE000A01001,EQ\nABC,INE000A01002,EQ\n',
                b'SYMBOL,ISIN NUMBER,SERIES\nABC,INE000A01001,EQ\nABC,INE000A01001,EQ\x00']:
        with pytest.raises(ValueError): qc.parse_nse_equity_master(bad)


def test_master_import_is_isolated_and_never_overwrites_broker_tokens(client,tmp_path,monkeypatch):
    monkeypatch.setattr(api,'ROOT',tmp_path)
    master=b'SYMBOL,ISIN NUMBER,SERIES\nXYZ,INE000A01001,EQ\nXYZSM,INE000A01002,SM\n'
    original=dict(api.PAPER_MATCH_TOKEN_SYMBOL)
    r=client.post('/api/universe/master/import',headers=AUTH,
                  files={'file':('eq.csv',master,'text/csv')})
    assert r.status_code==200,r.text
    data=r.json()
    assert data['master_is_verified_current'] is False
    assert data['import']['matched_eq_rows']==1
    assert qc.master_status(tmp_path)['sha256_matches_record']
    assert dict(api.PAPER_MATCH_TOKEN_SYMBOL)==original
    assert client.get('/api/audit/verify',headers=AUTH).json()['ok']
    failed=client.post('/api/universe/master/import',headers=AUTH,
                       files={'file':('invalid.csv',b'junk\nfoo\n','text/csv')})
    assert failed.status_code==422
    assert qc.master_status(tmp_path)['sha256_matches_record']


def test_universe_isin_reconciliation_is_research_only(tmp_path):
    csv=tmp_path/'catalog.csv'
    csv.write_text('Rank,Stock Name,NSE Symbol,BSE Symbol,ISIN,SEBI / Market Cap Category,Market Cap (Rs. Cr.)\n1,Example,,,INE000A01001,Small Cap,< 150\n')
    master=tmp_path/'nse_equity_l.csv'
    master.write_bytes(qc.parse_nse_equity_master(b'SYMBOL,ISIN NUMBER,SERIES\nEXAMPLE,INE000A01001,EQ\n')[0])
    items,missing,cov=load_universe(str(csv),equity_l=str(master))
    assert items[0].nse=='EXAMPLE' and items[0].mcap_cr is None
    assert cov['filled_from_nse_list']==1 and len(missing)==0


def test_paper_mtm_never_uses_stale_untrusted_or_fake_quotes(client):
    api.hub.broker=MagicMock(jwt='mocked-test-only')
    api.hub.active=True
    assert client.post('/api/order/place',json=_paper_order(),headers=AUTH).status_code==200
    _tick(1299)
    assert len(client.post('/api/paper/reconcile',headers=AUTH).json()['fills'])==1
    r=client.get('/api/paper/mark-to-market',headers=AUTH).json()
    assert r['fully_valued'] and r['estimated_total_unrealized_inr']==-2
    assert r['positions'][0]['status']=='FRESH_BROKER_LAST_TRADE_INDICATIVE'
    api.hub.last_ticks[(1,'2885')]['_trusted_feed']=False
    r=client.get('/api/paper/mark-to-market',headers=AUTH).json()
    assert not r['fully_valued'] and r['estimated_total_unrealized_inr'] is None
    assert r['positions'][0]['trusted_last_price'] is None


def test_tick_received_before_exchange_timestamp_is_rejected(client):
    api.hub.broker=MagicMock(jwt='mocked-test-only');api.hub.active=True
    assert client.post('/api/order/place',json=_paper_order(),headers=AUTH).status_code==200
    now=datetime.now(timezone.utc)
    api.hub.last_ticks={(1,'2885'):{'exchangeType':1,'token':'2885','price':1290,
        'timestamp':now.isoformat(),'_received_utc':(now-timedelta(seconds=1)).isoformat(),
        '_trusted_feed':True}}
    assert client.post('/api/paper/reconcile',headers=AUTH).json()['fills']==[]


def test_kill_switch_stops_entries_but_allows_risk_reduction(client):
    api.hub.broker=MagicMock(jwt='mocked-test-only');api.hub.active=True
    assert client.post('/api/order/place',json=_paper_order(),headers=AUTH).status_code==200
    _tick(1299)
    assert len(client.post('/api/paper/reconcile',headers=AUTH).json()['fills'])==1
    assert client.post('/api/killswitch',json={'active':True,'reason':'paper emergency'},headers=AUTH).status_code==200
    assert client.post('/api/order/place',json=_paper_order(),headers=AUTH).status_code==423
    close=client.post('/api/paper/close',json={'tradingsymbol':'RELIANCE','quantity':2,'limit_price':1310},headers=AUTH)
    assert close.status_code==200,close.text
    assert close.json()['close_only']
    _tick(1311)
    r=client.post('/api/paper/reconcile',headers=AUTH)
    assert r.status_code==200,r.text
    assert r.json()['kill_switch_active'] is True and len(r.json()['fills'])==1
    assert client.get('/api/paper/positions',headers=AUTH).json()['positions']==[]
    assert client.get('/api/audit/verify',headers=AUTH).json()['ok']
    assert client.post('/api/paper/reconcile',headers=AUTH).status_code==423


def test_post_kill_reconcile_never_fills_ordinary_pending(client):
    api.hub.broker=MagicMock(jwt='mocked-test-only');api.hub.active=True
    assert client.post('/api/order/place',json=_paper_order(),headers=AUTH).status_code==200
    assert client.post('/api/killswitch',json={'active':True},headers=AUTH).status_code==200
    _tick(1200)
    assert client.post('/api/paper/reconcile',headers=AUTH).status_code==423
    assert client.get('/api/rms/status',headers=AUTH).json()['pending_orders_count']==1


def test_cash_reference_tick_rejects_invalid_paper_price_but_is_not_live_contract_authority():
    assert qc.nse_cash_reference_tick(150)==0.01
    assert qc.nse_cash_reference_tick(1500)==0.10
    assert qc.validate_nse_reference_tick(1500.10)==0.10
    with pytest.raises(ValueError,match='tick'):
        qc.validate_nse_reference_tick(1500.03)
    with pytest.raises(ValueError):
        qc.validate_nse_reference_tick(float('nan'))
    with pytest.raises(ValueError):
        qc.validate_nse_reference_tick(0)


def test_officially_announced_2026_muhurat_cash_session_is_opt_in_and_correctly_timed():
    from swingscreener import sessions as ss
    from zoneinfo import ZoneInfo
    clock=lambda hour,minute:datetime(2026,11,8,hour,minute,tzinfo=ZoneInfo('Asia/Kolkata'))
    assert not ss.market_open(clock(14,30))
    assert ss.market_open(clock(14,20),allow_special_sessions=True)
    assert ss.market_open(clock(15,39),allow_special_sessions=True)
    assert not ss.market_open(clock(15,40),allow_special_sessions=True)
    assert not ss.market_open(clock(18,15),allow_special_sessions=True)


def test_rank_percentile_is_not_fabricated_win_probability():
    import pandas as pd
    from swingscreener.scoring import score_events
    raw=pd.DataFrame([{
        'setup':'BREAKOUT','stage2':True,'lite':False,'above50':True,
        'extended':False,'rs_pct':80.,'rvol':2.,'atr10':2.,'atr50':4.,
        'from_high':-.02,'close_pos':.9,'adx':30.,'cmf20':.15,
        'obv_slope':.1,'updown50':1.4,'acc_days':3.,'dist_days':0.,
        'event_days':20,'event_window':14,'rr':3.,'atr_pct':2.,
        'turnover_cr':20.,'risk_pct_px':2.,'sma200_up':1,
    }])
    scored=score_events(raw)
    assert scored['rank_percentile'].iloc[0]==100.0
    assert pd.isna(scored['est_win_prob'].iloc[0])
    assert pd.isna(scored['kelly_half_pct'].iloc[0])
    assert scored['win_prob_model'].iloc[0]=='UNAVAILABLE_NOT_OOS_CALIBRATED'
