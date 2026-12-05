"""v7.2.2: independently verifiable accounting and funded-risk regressions.

Fixtures exercise software only; no broker connection, real orders, or market quotes.
"""
from __future__ import annotations
from datetime import datetime, timezone
from uuid import uuid4
from pathlib import Path

from fastapi.testclient import TestClient
import pytest
import api
import cash_equity
import hybrid_core as hybrid


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(api, 'DB', tmp_path / 'v691_paper.db')
    monkeypatch.setattr(api, 'KILL_SWITCH_FILE', tmp_path / 'kill-switch.json')
    previous=dict(api.KILL_SWITCH)
    api.KILL_SWITCH.update({'active':False,'reason':'','updated_at':None})
    hub_state=(api.hub.active, api.hub.broker, api.hub.last_ticks)
    api.hub.active=False
    api.hub.last_ticks={}
    # Persist smaller funded seed, then change the .env setting to simulate
    # an operator editing config after the funded account was created.
    monkeypatch.setenv('PAPER_CAPITAL_INR','50000')
    monkeypatch.delenv('MAX_ORDER_NOTIONAL_INR', raising=False)
    monkeypatch.setenv('MAX_GROSS_EXPOSURE_PCT','20')
    monkeypatch.setenv('MAX_ORDER_RISK_PCT','3')
    with TestClient(api.app) as c:
        try:
            response=c.get('/api/cash/overview',headers=AUTH)
            assert response.status_code==200, response.text
            assert response.json()['initial_capital_inr']==50000
            yield c
        finally:
            api.KILL_SWITCH.clear();api.KILL_SWITCH.update(previous)
            api.hub.active,api.hub.broker,api.hub.last_ticks=hub_state

AUTH={'X-AlphaPulse-Token':api._ADMIN_TOKEN}


def paper_request(qty=10, price=1000):
    return {'client_order_id':'V691_'+uuid4().hex,'tradingsymbol':'RELIANCE',
       'symboltoken':'','exchange':'NSE','ordertype':'LIMIT','transactiontype':'BUY',
       'quantity':qty,'price':price,'stoploss':900,'squareoff':0,
       'producttype':'DELIVERY','execution_mode':'PAPER'}


def test_persisted_cash_seed_not_changed_by_later_environment(client, monkeypatch):
    monkeypatch.setenv('PAPER_CAPITAL_INR','1000000')
    s=client.get('/api/rms/status',headers=AUTH).json()
    assert s['capital_inr']==50000, s
    assert s['risk_capital_source']=='PERSISTED_CASH_ACCOUNT_SEED'
    assert s['max_order_notional_inr']==7500, s
    # Would pass a 20% limit if the stale .env capital of 1M were wrongly used.
    over=client.post('/api/order/place',headers=AUTH,json=paper_request(qty=9,price=1000))
    assert over.status_code==400 and 'notional' in over.text.lower(),over.text
    under=client.post('/api/order/place',headers=AUTH,json=paper_request(qty=7,price=1000))
    assert under.status_code==200,under.text
    cash=client.get('/api/cash/overview',headers=AUTH).json()
    assert cash['initial_capital_inr']==50000
    assert cash['pending_orders_count']==1
    assert cash['cash_balance_inr']==50000


def test_operator_old_order_notional_is_safely_capped_by_seed(client, monkeypatch):
    monkeypatch.setenv('PAPER_CAPITAL_INR','1000000')
    monkeypatch.setenv('MAX_ORDER_NOTIONAL_INR','900000')
    with api._connect() as con:
        l=hybrid.limits(con)
    assert l.capital==50000
    assert l.order_notional==50000


def test_integrity_endpoint_uses_db_not_quotes(client):
    assert client.get('/api/cash/integrity').status_code==401
    r=client.get('/api/cash/integrity',headers=AUTH)
    assert r.status_code==200,r.text
    d=r.json()
    assert d['status']=='ACCOUNTING_RECONCILED'
    assert d['ok'] and d['risk_capital_basis_inr']==50000
    assert d['risk_limits']['capital_inr']==50000
    assert d['live_quote_coverage_certified'] is False
    assert d['exchange_fills_certified'] is False
    assert d['cash_ledger_equation_difference_inr']==0


def test_integrity_fails_closed_on_holdings_without_fifo(client):
    with api._connect() as con:
        con.execute('''INSERT INTO paper_positions
          (exchange,symbol,qty,avg_price,realized_pnl,fees_paid,sector,updated,risk_inr,stoploss,target,producttype)
          VALUES ('NSE','RELIANCE',3,1000,0,0,'Energy',?,300,900,0,'DELIVERY')''',
          (datetime.now(timezone.utc).isoformat(),))
    r=client.get('/api/cash/integrity',headers=AUTH)
    d=r.json()
    assert d['ok'] is False
    assert d['status']=='BLOCKED_ACCOUNTING_INCONSISTENCY'
    assert d['holding_fifo_mismatches'][0]['position_qty']==3
    assert any(x['reason']=='HOLDINGS_NOT_RECONCILED_WITH_FIFO' for x in d['errors'])
    overview=client.get('/api/cash/overview',headers=AUTH).json()
    assert overview['pnl_reconciliation_ok'] is False
    assert overview['equity_inr'] is None


def test_integrity_rejects_orphan_fill_even_when_holdings_zero(client):
    with api._connect() as con:
        con.execute('INSERT INTO orders (client_order_id) VALUES (?)',('V691_BAD_'+uuid4().hex,))
        oid=con.execute('SELECT client_order_id FROM orders ORDER BY rowid DESC LIMIT 1').fetchone()[0]
        con.execute('''INSERT INTO paper_fills (client_order_id,filled_at,exchange,symbol,side,qty,
          assumed_price,tick_price,fee_estimate,realized_delta,source)
          VALUES (?,?,?,?,?,?,?,?,?,?,?)''',
          (oid,datetime.now(timezone.utc).isoformat(),'NSE','RELIANCE','BUY',1,1000,1000,2,-2,'TEST_CORRUPTION'))
        # Cash ledger normally reconstructs older fills during initialization.
        # Here insert is deliberately within an already initialized transaction,
        # so the read-only integrity checker must not mutate it to hide a gap.
    r=client.get('/api/cash/integrity',headers=AUTH).json()
    assert not r['ok']
    assert any(x['reason']=='FILLS_WITHOUT_CASH_MOVEMENT' for x in r['errors'])
    assert r['paper_fill_events']==1 and r['cash_movement_count']==0


def test_ui_has_real_integrity_api_and_visible_result():
    root=Path(__file__).resolve().parents[1]
    html=(root/'webapp/index.html').read_text(encoding='utf-8')
    js=(root/'static/cash-pro.js').read_text(encoding='utf-8')
    assert 'id="cashpro-integrity-status"' in html
    assert "get('cash/integrity')" in js
    assert "integrity.ok ?" in js
    assert "@app.get('/api/cash/integrity')" in (root/'api.py').read_text(encoding='utf-8')


def test_corrupted_cashbook_blocks_new_cash_paper_intent(client):
    with api._connect() as con:
        # A broker fill without the correlated movement can never be quietly
        # admitted as cash buying power or treated as a historical migration.
        cid='V691_BROKEN_'+uuid4().hex
        con.execute('INSERT INTO orders (client_order_id) VALUES (?)',(cid,))
        con.execute('''INSERT INTO paper_fills (client_order_id,filled_at,exchange,symbol,side,
          qty,assumed_price,tick_price,fee_estimate,realized_delta,source)
          VALUES (?,?,?,?,?,?,?,?,?,?,?)''',
          (cid,datetime.now(timezone.utc).isoformat(),'NSE','RELIANCE','BUY',1,1000,1000,2,-2,'INJECTED_INVALID'))
    r=client.post('/api/order/place',json=paper_request(qty=2),headers=AUTH)
    assert r.status_code==409,r.text
    assert 'PAPER_ACCOUNTING_INTEGRITY_BLOCKED' in r.text
    assert 'FILLS_WITHOUT_CASH_MOVEMENT' in r.text
    assert client.get('/api/cash/integrity',headers=AUTH).json()['ok'] is False


def test_cancel_still_operational_when_auditing_cashbook(client):
    original=client.post('/api/order/place',json=paper_request(qty=2),headers=AUTH).json()
    orderid=original['data']['orderid']
    with api._connect() as con:
        con.execute('''INSERT INTO paper_positions (exchange,symbol,qty,avg_price,realized_pnl,
          fees_paid,sector,updated,risk_inr,stoploss,target,producttype) VALUES 
          ('NSE','HDFCBANK',5,1000,0,0,'Financial Services',?,100,900,0,'DELIVERY')''',
          (datetime.now(timezone.utc).isoformat(),))
    assert client.get('/api/cash/integrity',headers=AUTH).json()['ok'] is False
    r=client.post('/api/order/cancel',json={'orderid':orderid},headers=AUTH)
    assert r.status_code==200,r.text
    assert r.json()['data']['status']=='CANCELLED'


def test_reconciliation_refuses_authenticated_fixture_if_cashbook_broken(client,monkeypatch):
    from types import SimpleNamespace
    monkeypatch.setattr('swingscreener.sessions.market_open',lambda *a,**k:True)
    good=client.post('/api/order/place',headers=AUTH,json=paper_request(qty=2))
    assert good.status_code==200,good.text
    now=datetime.now(timezone.utc).isoformat()
    api.hub.active=True
    api.hub.broker=SimpleNamespace(jwt='TEST_DUMMY_ONLY')
    api.hub.last_ticks={(1,'2885'):{'exchangeType':1,'token':'2885','price':995,
       'timestamp':now,'_received_utc':now,'_trusted_feed':True}}
    with api._connect() as con:
        con.execute('''INSERT INTO paper_positions (exchange,symbol,qty,avg_price,realized_pnl,
          fees_paid,sector,updated,risk_inr,stoploss,target,producttype) VALUES
          ('NSE','HDFCBANK',2,1000,0,0,'Banking',?,100,900,0,'DELIVERY')''',
          (now,))
    r=client.post('/api/paper/reconcile',headers=AUTH)
    assert r.status_code==409,r.text
    assert 'PAPER_ACCOUNTING_INTEGRITY_BLOCKED' in r.text
    fills=client.get('/api/paper/fills',headers=AUTH).json()
    assert not fills.get('fills',[]),fills
    orders=client.get('/api/oms/orders',headers=AUTH).json()
    # No unauthorized fill can settle while the journal is inconsistent.
    assert all(x.get('status')!='PAPER_SIMULATED_FILL' for x in orders.get('orders',[]))
