"""v7.2.2 cash-paper invariants and UI/route regressions.

All fills in this module are synthetic accounting fixtures, not simulated
broker executions or evidence of market liquidity.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
import api
import cash_equity

AUTH = {'X-AlphaPulse-Token': api._ADMIN_TOKEN}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(api, 'DB', tmp_path / 'v692_paper.db')
    monkeypatch.setattr(api, 'KILL_SWITCH_FILE', tmp_path / 'killswitch.json')
    old = dict(api.KILL_SWITCH)
    old_hub = (api.hub.active, api.hub.last_ticks, api.hub.broker)
    api.KILL_SWITCH.update({'active': False, 'reason': '', 'updated_at': None})
    api.hub.active = False
    api.hub.last_ticks = {}
    monkeypatch.setenv('PAPER_CAPITAL_INR', '250000')
    with TestClient(api.app) as c:
        assert c.get('/api/cash/integrity', headers=AUTH).status_code == 200
        yield c
    api.KILL_SWITCH.clear()
    api.KILL_SWITCH.update(old)
    api.hub.active, api.hub.last_ticks, api.hub.broker = old_hub


def request(symbol='RELIANCE', *, client_id=None):
    return {'client_order_id': client_id or 'V692_' + uuid4().hex,
            'tradingsymbol': symbol, 'symboltoken': '', 'exchange': 'NSE',
            'ordertype': 'LIMIT', 'transactiontype': 'BUY', 'quantity': 2,
            'price': 1000, 'stoploss': 900, 'squareoff': 1100,
            'producttype': 'DELIVERY', 'execution_mode': 'PAPER'}


def seeded_fill():
    """Build an internally reconciled *fixture*, then mutate it in tests."""
    now = datetime.now(timezone.utc).isoformat()
    with api._connect() as con:
        cid = 'V692_ACCOUNTING_FIXTURE_' + uuid4().hex
        con.execute('INSERT INTO orders (client_order_id) VALUES (?)', (cid,))
        cursor = con.execute('''INSERT INTO paper_fills
          (client_order_id,filled_at,exchange,symbol,side,qty,assumed_price,
           tick_price,fee_estimate,realized_delta,source)
          VALUES (?,?,?,?,?,?,?,?,?,?,?)''',
          (cid,now,'NSE','RELIANCE','BUY',2,1000,1000,4,-4,'TEST_ONLY_ACCOUNTING_FIXTURE'))
        fid = cursor.lastrowid
        con.execute('''INSERT INTO cash_equity_movements
          (fill_id,client_order_id,filled_at,exchange,symbol,side,product,qty,
           price,gross_inr,fee_inr,cash_delta_inr,fee_breakdown_json,origin)
          VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
          (fid,cid,now,'NSE','RELIANCE','BUY','DELIVERY',2,1000,2000,4,-2004,'{}',
           'HISTORICAL_FILLS_RECONSTRUCTED'))
        con.execute('''INSERT INTO paper_positions
          (exchange,symbol,qty,avg_price,realized_pnl,fees_paid,sector,updated,
           risk_inr,stoploss,target,producttype)
          VALUES (?,?,?,?,?,?,?,?,?,?,?,?)''',
          ('NSE','RELIANCE',2,1000,-4,4,'Energy',now,200,900,1100,'DELIVERY'))
    return fid


def test_cash_economic_ledger_matches_initial_fill(client):
    seeded_fill()
    r = client.get('/api/cash/integrity',headers=AUTH)
    assert r.status_code == 200
    assert r.json()['ok'], r.json()
    assert r.json()['cash_balance_inr'] == 247996


@pytest.mark.parametrize('column,value,expected', [
    ('cash_delta_inr', -1804, 'CASH_DELTA_NOT_BALANCED'),
    ('gross_inr', 1800, 'GROSS_NOT_QTY_TIMES_PRICE'),
    ('fee_inr', 14, 'FILL_FEE_MISMATCH'),
    ('price', 950, 'FILL_PRICE_MISMATCH'),
    ('qty', 3, 'QTY_MISMATCH'),
])
def test_corrupt_movements_fail_accounting_and_block_buy(client,column,value,expected):
    fid=seeded_fill()
    with api._connect() as con:
        con.execute(f'UPDATE cash_equity_movements SET {column}=? WHERE fill_id=?', (value,fid))
    audit=client.get('/api/cash/integrity',headers=AUTH).json()
    assert not audit['ok'], audit
    assert any(x['reason']=='FILL_CASH_ECONOMICS_MISMATCH' for x in audit['errors'])
    assert any(expected in row['checks'] for row in audit['movement_reconciliation_errors'])
    rejection=client.post('/api/order/place',headers=AUTH,json=request('INFY'))
    assert rejection.status_code==409 and 'ACCOUNTING_INTEGRITY' in rejection.text


def test_duplicate_alias_positions_cannot_disappear_in_dictionary(client):
    fid=seeded_fill()
    with api._connect() as con:
        con.execute('''INSERT INTO paper_positions
          (exchange,symbol,qty,avg_price,realized_pnl,fees_paid,sector,updated,
           risk_inr,stoploss,target,producttype) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)''',
          ('NSE','RELIANCE-EQ',1,1000,0,0,'Energy',datetime.now(timezone.utc).isoformat(),100,900,1100,'DELIVERY'))
    result=client.get('/api/cash/integrity',headers=AUTH).json()
    assert not result['ok'], result
    assert result['duplicate_symbol_aliases'][0]['aliases']==['RELIANCE','RELIANCE-EQ']
    assert any(x['reason']=='DUPLICATE_POSITION_IDENTITY_ALIASES' for x in result['errors'])


def test_new_suffix_order_canonical_and_same_id_is_idempotent(client):
    cid='V692_ALIAS_'+uuid4().hex
    first=client.post('/api/order/place',headers=AUTH,json=request('RELIANCE-EQ',client_id=cid))
    assert first.status_code==200,first.text
    second=client.post('/api/order/place',headers=AUTH,json=request('RELIANCE',client_id=cid))
    assert second.status_code==200,second.text
    assert second.json()['duplicate_suppressed']
    with api._connect() as con:
        record=con.execute('SELECT symbol FROM orders WHERE client_order_id=?',(cid,)).fetchone()
        assert record[0]=='RELIANCE'
        assert con.execute('SELECT COUNT(*) FROM orders WHERE client_order_id=?',(cid,)).fetchone()[0]==1


def test_old_suffix_holding_close_only_keeps_original_position_identity(client):
    now=datetime.now(timezone.utc).isoformat()
    with api._connect() as con:
        con.execute('''INSERT INTO paper_positions
          (exchange,symbol,qty,avg_price,realized_pnl,fees_paid,sector,updated,
           risk_inr,stoploss,target,producttype)
          VALUES ('NSE','RELIANCE-EQ',2,1000,0,0,'Energy',?,200,900,1100,'DELIVERY')''',(now,))
    new=client.post('/api/order/place',headers=AUTH,json=request('RELIANCE'))
    assert new.status_code==400 and 'Legacy' in new.text
    close=client.post('/api/paper/close',headers=AUTH,json={
       'tradingsymbol':'RELIANCE','exchange':'NSE','quantity':1,'limit_price':1050})
    assert close.status_code==200,close.text
    assert close.json()['close_only']
    with api._connect() as con:
        row=con.execute("SELECT symbol,side,qty FROM orders WHERE reason LIKE 'PAPER_CLOSE_ONLY:%'").fetchone()
    assert tuple(row)==('RELIANCE-EQ','SELL',1)


def test_old_day_order_modification_expires_and_cannot_revive(client):
    created=client.post('/api/order/place',headers=AUTH,json=request())
    assert created.status_code==200,created.text
    order_id=created.json()['data']['orderid']
    with api._connect() as con:
        con.execute("UPDATE orders SET created=? WHERE broker_order_id=?",
                    ((datetime.now(timezone.utc)-timedelta(days=2)).isoformat(),order_id))
    modification=client.post('/api/order/modify',headers=AUTH,json={
      'orderid':order_id,'tradingsymbol':'RELIANCE','symboltoken':'2885',
      'exchange':'NSE','ordertype':'LIMIT','quantity':2,
      'price':1000,'stoploss':900,'squareoff':1100})
    assert modification.status_code==409,modification.text
    with api._connect() as con:
        status=con.execute('SELECT status FROM orders WHERE broker_order_id=?',(order_id,)).fetchone()[0]
    assert status=='PAPER_EXPIRED',status


def test_cash_dashboard_shows_integrity_detail_and_no_stale_success_on_error():
    root=Path(__file__).resolve().parents[1]
    html=(root/'webapp/index.html').read_text(encoding='utf-8')
    js=(root/'static/cash-pro.js').read_text(encoding='utf-8')
    assert 'id="cashpro-integrity-details"' in html
    assert 'movement_reconciliation_errors' in js
    assert 'ACCOUNTING INTEGRITY UNVERIFIED' in js
    assert "get('cash/integrity')" in js
