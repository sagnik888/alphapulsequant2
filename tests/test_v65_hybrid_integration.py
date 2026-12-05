"""Isolated offline acceptance: no real credentials, traffic, real-money orders, fabricated market data."""
from __future__ import annotations
from datetime import datetime, timedelta, timezone
from uuid import uuid4
from unittest.mock import MagicMock
import sqlite3
import pytest
from fastapi.testclient import TestClient
import api
import hybrid_core as core

AUTH={'X-AlphaPulse-Token':api._ADMIN_TOKEN}

@pytest.fixture
def client(tmp_path,monkeypatch):
    # Existing legacy order fixtures model a verified open cash session, not the
    # present wall-clock date (which may be an NSE holiday). Separate session
    # tests verify fail-closed non-trading dates.
    monkeypatch.setattr('swingscreener.sessions.market_open',lambda *a,**k: True)
    monkeypatch.setattr(api,'DB',tmp_path/'test_hybrid.sqlite3')
    monkeypatch.setattr(api,'KILL_SWITCH_FILE',tmp_path/'kill_switch.json')
    monkeypatch.setattr(api,'_SECTOR_MAP',None)
    before=dict(api.KILL_SWITCH)
    api.KILL_SWITCH.clear()
    api.KILL_SWITCH.update({'active':False,'reason':'','updated_at':None})
    old_broker, old_active, old_ticks=api.hub.broker,api.hub.active,api.hub.last_ticks
    api.hub.last_ticks={}
    with TestClient(api.app) as cli:
        yield cli
    api.KILL_SWITCH.clear();api.KILL_SWITCH.update(before)
    api.hub.broker=old_broker;api.hub.active=old_active;api.hub.last_ticks=old_ticks


def paper(symbol='RELIANCE',side='BUY',qty=1,price=1300,stop=1200,**extra):
    d={'tradingsymbol':symbol,'symboltoken':'','exchange':'NSE','transactiontype':side,
       'ordertype':'LIMIT','producttype':'INTRADAY','price':price,'quantity':qty,
       'stoploss':stop,'client_order_id':'H65_'+uuid4().hex,'execution_mode':'PAPER'}
    d.update(extra);return d


def test_new_endpoints_require_token(client):
    for path in ['/api/rms/status','/api/audit/logs','/api/audit/verify','/api/paper/positions',
                 '/api/paper/fills','/api/fundamentals/screen','/api/fundamentals/status']:
        assert client.get(path).status_code==401,path
        assert client.get(path,headers=AUTH).status_code==200,path
    assert client.post('/api/paper/reconcile').status_code==401
    assert client.post('/api/fundamentals/import').status_code==401


def test_clean_new_database_and_source_empty(client):
    assert client.get('/api/fundamentals/status',headers=AUTH).json()['annual_records']==0
    assert client.get('/api/paper/positions',headers=AUTH).json()['positions']==[]
    assert client.get('/api/audit/verify',headers=AUTH).json()['count']==0
    assert client.get('/api/rms/status',headers=AUTH).json()['gross_exposure_inr']==0


def test_paper_place_risk_audit_idempotency_and_live_locked(client):
    req=paper()
    assert client.post('/api/order/place',json={**req,'execution_mode':'LIVE'},headers=AUTH).status_code==423
    created=client.post('/api/order/place',json=req,headers=AUTH)
    assert created.status_code==200,created.text
    d=created.json()
    assert d['rms']['notional_inr']==1300
    assert d['data']['filled_quantity']==0 and d['data']['status']=='PAPER_PENDING'
    same=client.post('/api/order/place',json=req,headers=AUTH)
    assert same.status_code==200 and same.json()['duplicate_suppressed']
    for field,value in [('transactiontype','SELL'),('stoploss',1190),('exchange','BSE'),('price',1301),('quantity',2)]:
        assert client.post('/api/order/place',json={**req,field:value},headers=AUTH).status_code==409,field
    assert client.get('/api/audit/verify',headers=AUTH).json()['count']==1
    r=client.get('/api/rms/status',headers=AUTH).json()
    assert r['pending_orders_count']==1 and r['open_heat_inr']==100
    assert r['gross_exposure_pct']<r['max_gross_exposure_pct']


@pytest.mark.parametrize('stop,reason',[ (0,'missing'),(1300,'touching'),(1450,'wrong-side') ])
def test_fail_closed_protective_stop(client,stop,reason):
    r=client.post('/api/order/place',json=paper(stop=stop),headers=AUTH)
    assert r.status_code==400,(reason,r.text)


def test_max_single_notional_is_enforced(client):
    r=client.post('/api/order/place',json=paper(price=1300,qty=130,stop=1290),headers=AUTH)
    assert r.status_code==400 and 'notional' in r.text.lower()


def test_portfolio_gross_cap_blocks_second_order(client):
    a=client.post('/api/order/place',json=paper(qty=110,stop=1290),headers=AUTH)
    assert a.status_code==200,a.text
    b=client.post('/api/order/place',json=paper(symbol='SBIN',qty=50,stop=1290),headers=AUTH)
    assert b.status_code==400 and 'gross exposure' in b.text.lower(),b.text


def test_explicit_heat_limit_and_per_order_risk(client,monkeypatch):
    monkeypatch.setenv('MAX_PORTFOLIO_HEAT_PCT','0.1')
    r=client.post('/api/order/place',json=paper(qty=12,stop=1200),headers=AUTH)
    assert r.status_code==400 and 'stop risk' in r.text.lower()
    monkeypatch.setenv('MAX_PORTFOLIO_HEAT_PCT','6')
    r=client.post('/api/order/place',json=paper(qty=110,stop=1200),headers=AUTH)
    assert r.status_code==400 and 'per-order' in r.text.lower()


def test_sector_concentration_enforced_for_pending(client,monkeypatch):
    monkeypatch.setenv('MAX_SECTOR_POSITIONS','2')
    for sym in ['SBIN','HDFCBANK']:
        r=client.post('/api/order/place',json=paper(symbol=sym,price=1000,stop=990),headers=AUTH)
        assert r.status_code==200,(sym,r.text)
    rejected=client.post('/api/order/place',json=paper(symbol='AXISBANK',price=1000,stop=990),headers=AUTH)
    assert rejected.status_code==400 and 'sector' in rejected.text.lower(),rejected.text


def test_modify_rechecks_rms_and_cannot_turn_stopless(client):
    req=paper(stop=1295)
    d=client.post('/api/order/place',json=req,headers=AUTH).json()
    oid=d['data']['orderid']
    patch={'orderid':oid,'tradingsymbol':req['tradingsymbol'],'symboltoken':'2885','exchange':'NSE',
           'ordertype':'LIMIT','price':1300,'quantity':200}
    assert client.post('/api/order/modify',json=patch,headers=AUTH).status_code==400
    patch.update(quantity=2)
    assert client.post('/api/order/modify',json=patch,headers=AUTH).status_code==200
    patch.update(ordertype='STOPLOSS_LIMIT')
    assert client.post('/api/order/modify',json=patch,headers=AUTH).status_code==400
    assert client.get('/api/audit/verify',headers=AUTH).json()['count']==2


def test_paper_cancellation_is_audited_and_no_broker_calls(client):
    d=client.post('/api/order/place',json=paper(),headers=AUTH).json()
    c=client.post('/api/order/cancel',json={'orderid':d['data']['orderid']},headers=AUTH)
    assert c.status_code==200
    assert client.get('/api/rms/status',headers=AUTH).json()['pending_orders_count']==0
    assert client.get('/api/audit/verify',headers=AUTH).json()['count']==2
    assert client.post('/api/order/cancel',json={'orderid':'real_exchange_order'},headers=AUTH).status_code==423


def test_killswitch_blocks_new_paper_and_reconcile(client):
    assert client.post('/api/killswitch',json={'active':True,'reason':'test emergency'},headers=AUTH).status_code==200
    assert client.post('/api/order/place',json=paper(),headers=AUTH).status_code==423
    assert client.post('/api/paper/reconcile',headers=AUTH).status_code==423
    assert client.get('/api/audit/verify',headers=AUTH).json()['count']==1


def test_simulated_matching_requires_authenticated_fresh_subsequent_tick(client):
    req=paper(qty=2)
    d=client.post('/api/order/place',json=req,headers=AUTH).json()
    assert client.post('/api/paper/reconcile',headers=AUTH).status_code==409
    broker=MagicMock()
    broker.jwt='test-jwt'
    api.hub.broker=broker;api.hub.active=True
    assert client.post('/api/paper/reconcile',headers=AUTH).json()['fills']==[]
    ts=(datetime.now(timezone.utc)-timedelta(seconds=90)).isoformat()
    api.hub.last_ticks={(1,'2885'):{'exchangeType':1,'token':'2885','price':1299,
         'timestamp':ts,'_received_utc':ts,'_trusted_feed':True}}
    assert client.post('/api/paper/reconcile',headers=AUTH).json()['fills']==[]
    ts=datetime.now(timezone.utc).isoformat()
    api.hub.last_ticks={(1,'2885'):{'exchangeType':1,'token':'2885','price':1320,
         'timestamp':ts,'_received_utc':ts,'_trusted_feed':True}}
    assert client.post('/api/paper/reconcile',headers=AUTH).json()['fills']==[] # BUY price not crossed
    ts=datetime.now(timezone.utc).isoformat()
    api.hub.last_ticks={(1,'2885'):{'exchangeType':1,'token':'2885','price':1299,
         'timestamp':ts,'_received_utc':ts,'_trusted_feed':True}}
    res=client.post('/api/paper/reconcile',headers=AUTH)
    assert res.status_code==200,res.text
    assert len(res.json()['fills'])==1,res.text
    positions=client.get('/api/paper/positions',headers=AUTH).json()['positions']
    assert len(positions)==1 and positions[0]['qty']==2 and positions[0]['avg_price']==1300
    assert client.get('/api/audit/verify',headers=AUTH).json()['count']==2
    assert client.post('/api/paper/reconcile',headers=AUTH).json()['fills']==[] # idempotent
    broker.place_order.assert_not_called()
    broker.modify_order.assert_not_called()
    broker.cancel_order.assert_not_called()


def test_reconcile_rejects_untrusted_tick_even_when_fresh(client):
    req=paper()
    client.post('/api/order/place',json=req,headers=AUTH)
    api.hub.active=True;api.hub.broker=MagicMock(jwt='test-jwt')
    ts=datetime.now(timezone.utc).isoformat()
    api.hub.last_ticks={(1,'2885'):{'exchangeType':1,'token':'2885','price':1290,
        'timestamp':ts,'_received_utc':ts,'_trusted_feed':False}}
    assert client.post('/api/paper/reconcile',headers=AUTH).json()['fills']==[]


def test_audit_immutable_and_chain_verified(client):
    client.post('/api/order/place',json=paper(),headers=AUTH)
    with api._connect() as con:
        assert core.verify_audit(con)['ok']
        with pytest.raises(sqlite3.DatabaseError):
            con.execute('UPDATE hybrid_audit SET action="FAKE" WHERE id=1')
        with pytest.raises(sqlite3.DatabaseError):
            con.execute('DELETE FROM hybrid_audit WHERE id=1')
    assert client.get('/api/audit/verify',headers=AUTH).json()['ok']


def test_fundamentals_start_empty_and_import_preserves_source(client):
    header='symbol,fiscal_year,source,asof,revenue_cr,pat_cr,eps,roce_pct,roe_pct,debt_equity,fcf_cr,pe,promoter_pct,marketcap_cr\n'
    years=[2022,2023,2024,2025]
    csv=header+''.join(f'RELIANCE,{year},Annual Report NSE filed,2026-01-15,{1000*(1.2**i):.3f},{200*(1.2**i):.3f},{20*(1.2**i):.3f},22,20,0.2,40,24,48,1800000\n' for i,year in enumerate(years))
    resp=client.post('/api/fundamentals/import',files={'file':('records.csv',csv,'text/csv')},headers=AUTH)
    assert resp.status_code==200,resp.text
    assert resp.json()['imported']==4
    assert client.get('/api/fundamentals/status',headers=AUTH).json()['symbols']==1
    result=client.get('/api/fundamentals/screen',headers=AUTH).json()
    assert result['stocks_scored']==1
    assert result['rows'][0]['passes_all_filters'] is True
    assert result['rows'][0]['source']=='Annual Report NSE filed'
    assert result['rows'][0]['quality_score_0_100']==100
    assert client.get('/api/audit/verify',headers=AUTH).json()['count']==1


@pytest.mark.parametrize('line',[
    'UNKNOWN,2025,Annual Report NSE,2026-01-15,100,20,2',
    'RELIANCE,2025,SYNTHETIC,2026-01-15,100,20,2',
    'RELIANCE,2025,Annual Report NSE,2026-01-15,nan,20,2',
    'RELIANCE,2025,Annual Report NSE,2035-01-15,100,20,2',
])
def test_fundamentals_rejects_fabricated_source_unknown_or_bad_numbers(client,line):
    header='symbol,fiscal_year,source,asof,revenue_cr,pat_cr,eps\n'
    r=client.post('/api/fundamentals/import',files={'file':('bad.csv',header+line+'\n','text/csv')},headers=AUTH)
    assert r.status_code==422,(line,r.text)
    assert client.get('/api/fundamentals/status',headers=AUTH).json()['annual_records']==0


def test_normalized_chart_stale_flag_is_not_optimistic():
    from swingscreener import service
    from swingscreener.config import Config
    import pandas as pd
    from datetime import datetime
    # Pure local regression: deliberately old bars must not be interpreted as current.
    bars=pd.DataFrame({'open':[100],'high':[101],'low':[99],'close':[100],'volume':[100]},
                      index=pd.DatetimeIndex([datetime(2020,1,2,10,0)]))
    q=service._cache_quality(bars,'15m')
    assert q['stale'] is True


def test_asset_load_and_unified_execution_status(client):
    r=client.get('/pro')
    assert r.status_code==200 and 'fundamentals-research' in r.text
    assert 'hybrid-ui.js' in r.text
    assert client.get('/static/hybrid-ui.js').status_code==200
    assert client.get('/static/fundamentals_import_template.csv').text.startswith('symbol,fiscal_year,source')
    assert client.get('/api/health').json()['version']=='7.2.30-cash-equity-pro'
    assert client.get('/api/safety').json()['live_order_execution_enabled'] is False


def test_filled_position_heat_uses_actual_requested_stop_distance(client):
    d=client.post('/api/order/place',json=paper(qty=2,stop=1200),headers=AUTH)
    assert d.status_code==200,d.text
    api.hub.active=True; api.hub.broker=MagicMock(jwt='test-jwt')
    ts=datetime.now(timezone.utc).isoformat()
    api.hub.last_ticks={(1,'2885'):{'exchangeType':1,'token':'2885','price':1280,
         'timestamp':ts,'_received_utc':ts,'_trusted_feed':True}}
    r=client.post('/api/paper/reconcile',headers=AUTH)
    assert r.status_code==200 and len(r.json()['fills'])==1,r.text
    status=client.get('/api/rms/status',headers=AUTH).json()
    assert status['open_heat_inr']==200,status
    assert status['positions_count']==1
    assert status['pending_orders_count']==0


def test_daily_loss_breaker_is_not_a_narrative_only_claim(client,monkeypatch):
    monkeypatch.setenv('MAX_DAILY_LOSS_PCT','0.1')
    client.get('/api/rms/status',headers=AUTH)
    with api._connect() as con:
        con.execute('INSERT INTO orders (client_order_id) VALUES (?)',('ISOLATED_UNIT_FIXTURE',))
        con.execute('INSERT INTO paper_fills (client_order_id,filled_at,exchange,symbol,side,qty,assumed_price,tick_price,fee_estimate,realized_delta,source) VALUES (?,?,?,?,?,?,?,?,?,?,?)',
            ('ISOLATED_UNIT_FIXTURE',datetime.now(timezone.utc).isoformat(),'NSE','RELIANCE','SELL',1,1,1,0,-1100,'UNIT_FIXTURE_ONLY'))
    r=client.post('/api/order/place',json=paper(),headers=AUTH)
    assert r.status_code==400 and 'Daily realized paper loss' in r.text,r.text


def _fresh_tick_for_close(price):
    ts=datetime.now(timezone.utc).isoformat()
    api.hub.active=True
    api.hub.broker=MagicMock(jwt='test-jwt')
    api.hub.last_ticks={(1,'2885'):{'exchangeType':1,'token':'2885','price':price,
                         'timestamp':ts,'_received_utc':ts,'_trusted_feed':True}}


def test_safe_paper_close_only_full_lifecycle(client):
    open_req=paper(qty=2,price=1300,stop=1200)
    assert client.post('/api/order/place',json=open_req,headers=AUTH).status_code==200
    _fresh_tick_for_close(1299)
    first=client.post('/api/paper/reconcile',headers=AUTH)
    assert len(first.json()['fills'])==1,first.text
    held=client.get('/api/paper/positions',headers=AUTH).json()['positions'][0]
    assert held['qty']==2
    # Opposite generic orders could otherwise accidentally reverse a held position.
    no_reversal=client.post('/api/order/place',json=paper(side='SELL',qty=3,price=1310,stop=1350),headers=AUTH)
    assert no_reversal.status_code==400 and 'close-only' in no_reversal.text.lower()
    assert client.post('/api/paper/close',json={'tradingsymbol':'RELIANCE','quantity':2,'limit_price':1310}).status_code==401
    invalid=client.post('/api/paper/close',json={'tradingsymbol':'RELIANCE','quantity':3,'limit_price':1310},headers=AUTH)
    assert invalid.status_code==400 and 'exceeds' in invalid.text
    payload={'tradingsymbol':'RELIANCE','quantity':2,'limit_price':1310,'client_order_id':'CLOSE_SAFE_1'}
    created=client.post('/api/paper/close',json=payload,headers=AUTH)
    assert created.status_code==200 and created.json()['close_only'],created.text
    assert created.json()['side']=='SELL'
    again=client.post('/api/paper/close',json=payload,headers=AUTH)
    assert again.status_code==200 and again.json()['duplicate_suppressed']
    assert client.get('/api/rms/status',headers=AUTH).json()['gross_exposure_inr']==2600
    assert client.get('/api/rms/status',headers=AUTH).json()['open_heat_inr']==200
    more=client.post('/api/order/place',json=paper(qty=1),headers=AUTH)
    assert more.status_code==400 and 'close-only' in more.text.lower()
    # No fill yet: close limit requires a subsequent genuine tick >= 1310.
    assert client.post('/api/paper/reconcile',headers=AUTH).json()['fills']==[]
    _fresh_tick_for_close(1312)
    done=client.post('/api/paper/reconcile',headers=AUTH)
    assert len(done.json()['fills'])==1,done.text
    assert client.get('/api/paper/positions',headers=AUTH).json()['positions']==[]
    assert client.get('/api/rms/status',headers=AUTH).json()['gross_exposure_inr']==0
    assert client.get('/api/audit/verify',headers=AUTH).json()['ok'] is True
    assert client.post('/api/paper/reconcile',headers=AUTH).json()['fills']==[]
    api.hub.broker.place_order.assert_not_called()
    api.hub.broker.modify_order.assert_not_called()
    api.hub.broker.cancel_order.assert_not_called()


def test_close_only_pending_must_be_cancelled_before_replacement(client):
    assert client.post('/api/paper/close',json={'tradingsymbol':'RELIANCE','quantity':1,'limit_price':1300},headers=AUTH).status_code==400
    assert client.post('/api/order/place',json=paper(qty=1),headers=AUTH).status_code==200
    assert client.post('/api/paper/close',json={'tradingsymbol':'RELIANCE','quantity':1,'limit_price':1300},headers=AUTH).status_code==400
    _fresh_tick_for_close(1298)
    assert len(client.post('/api/paper/reconcile',headers=AUTH).json()['fills'])==1
    c=client.post('/api/paper/close',json={'tradingsymbol':'RELIANCE','quantity':1,'limit_price':1320},headers=AUTH)
    assert c.status_code==200,c.text
    oid=c.json()['data']['orderid']
    replace=client.post('/api/paper/close',json={'tradingsymbol':'RELIANCE','quantity':1,'limit_price':1322},headers=AUTH)
    assert replace.status_code==409
    amend={'orderid':oid,'tradingsymbol':'RELIANCE','symboltoken':'2885','exchange':'NSE','ordertype':'LIMIT','price':1325,'quantity':1}
    assert client.post('/api/order/modify',json=amend,headers=AUTH).status_code==400
    assert client.post('/api/order/cancel',json={'orderid':oid},headers=AUTH).status_code==200
    new=client.post('/api/paper/close',json={'tradingsymbol':'RELIANCE','quantity':1,'limit_price':1322},headers=AUTH)
    assert new.status_code==200,new.text


def test_ist_day_paper_realized_pnl_boundaries(client):
    from datetime import timedelta
    with api._connect() as con:
        # Daily breaker has to use India session calendar; UTC rollover differs by 5h30.
        ist_today=(datetime.now(timezone.utc)+timedelta(hours=5,minutes=30)).date()
        fixed=datetime.combine(ist_today,datetime.min.time(),tzinfo=timezone.utc)-timedelta(hours=5,minutes=30)+timedelta(minutes=30)
        con.execute('INSERT INTO orders (client_order_id) VALUES (?)',('IST_TEST',))
        con.execute('INSERT INTO paper_fills (client_order_id,filled_at,exchange,symbol,side,qty,assumed_price,tick_price,fee_estimate,realized_delta,source) VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                    ('IST_TEST',fixed.isoformat(),'NSE','RELIANCE','SELL',1,1,1,0,-50,'TEST_ONLY'))
        assert core._daily_realized_ist(con)==-50


def test_watchlist_cannot_reassign_known_cash_token_or_overwrite_paper_fill_identity(client):
    attempt={'items':[{'symbol':'SBIN','exchange':'NSE','token':'2885'}]}
    assert client.post('/api/watch',json=attempt).status_code==401
    blocked=client.post('/api/watch',json=attempt,headers=AUTH)
    assert blocked.status_code==400 and 'token' in blocked.text.lower()
    assert api.PAPER_MATCH_TOKEN_SYMBOL['2885']=='RELIANCE'
    assert client.get('/api/audit/verify',headers=AUTH).status_code==200
