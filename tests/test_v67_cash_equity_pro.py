"""End-to-end cash-equity-only paper OMS with deterministic OFFLINE quote fixtures.

These are synthetic software fixtures; NOT historical market data or exchange
execution evidence. Never connects or submits orders to a broker.
"""
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4
from fastapi.testclient import TestClient
import api
import cash_equity
import equity_research_pro as er
import sqlite3
import pytest

AUTH={'X-AlphaPulse-Token':api._ADMIN_TOKEN}

@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(api,'DB',tmp_path/'cash_pro.sqlite3')
    monkeypatch.setattr(api,'KILL_SWITCH_FILE',tmp_path/'kill.json')
    monkeypatch.setattr(api,'_SECTOR_MAP',None)
    before=dict(api.KILL_SWITCH)
    api.KILL_SWITCH.update({'active':False,'reason':'','updated_at':None})
    prev=(api.hub.active,api.hub.broker,api.hub.last_ticks)
    api.hub.active=False; api.hub.last_ticks={}
    monkeypatch.setenv('PAPER_CAPITAL_INR','100000')
    monkeypatch.setenv('MAX_ORDER_NOTIONAL_INR','80000')
    monkeypatch.setenv('MAX_GROSS_EXPOSURE_PCT','100')
    monkeypatch.setenv('MAX_ORDER_RISK_PCT','5')
    monkeypatch.setattr('swingscreener.sessions.market_open',lambda *a,**k:True)
    with TestClient(api.app) as c:
        try: yield c
        finally:
            api.hub.active,api.hub.broker,api.hub.last_ticks=prev
            api.KILL_SWITCH.clear();api.KILL_SWITCH.update(before)


def intent(*,symbol='RELIANCE',qty=10,price=1000,stop=900,product='DELIVERY',side='BUY'):
    return {'client_order_id':'C67_'+uuid4().hex,'tradingsymbol':symbol,'symboltoken':'',
      'exchange':'NSE','ordertype':'LIMIT','transactiontype':side,'quantity':qty,
      'price':price,'stoploss':stop,'squareoff':0,'producttype':product,'execution_mode':'PAPER'}


def tick(sym='RELIANCE',price=990):
    when=datetime.now(timezone.utc)
    api.hub.last_ticks={(1,'2885'):{'token':'2885','exchangeType':1,'price':price,
      '_received_utc':when.isoformat(),'timestamp':when.isoformat(),'_trusted_feed':True}}
    api.hub.broker=SimpleNamespace(jwt='software_fixture_only')
    api.hub.active=True


def test_cash_fees_delivery_vs_intraday_are_scenario_only():
    d=cash_equity.fees(side='BUY',qty=10,price=1000,product='DELIVERY',exchange='NSE')
    s=cash_equity.fees(side='SELL',qty=10,price=1000,product='DELIVERY',exchange='NSE')
    i=cash_equity.fees(side='SELL',qty=10,price=1000,product='INTRADAY',exchange='NSE')
    assert d['components']['stt']==10
    assert s['components']['stt']==10
    assert i['components']['stt']==2.5
    assert d['components']['brokerage']==0
    assert s['components']['dp']>0
    assert 'ESTIMATE' in d['model']


def test_cash_account_requires_authorization_and_starts_funded(client):
    assert client.get('/api/cash/overview').status_code==401
    d=client.get('/api/cash/overview',headers=AUTH).json()
    assert d['cash_balance_inr']==100000
    assert d['equity_inr']==100000
    assert d['broker_orders_enabled'] is False
    assert d['pending_orders_count']==0


def test_buy_sell_held_only_and_cash_ledger_reconciles(client):
    # Naked short MUST be rejected at intake, even for the old 'INTRADAY' product.
    short=client.post('/api/order/place',json=intent(side='SELL',stop=1100),headers=AUTH)
    assert short.status_code==400 and 'cash-equity' in short.text.lower()
    order=intent(qty=10,price=1000,stop=900)
    p=client.post('/api/order/place',json=order,headers=AUTH)
    assert p.status_code==200,p.text
    before=client.get('/api/cash/overview',headers=AUTH).json()
    assert before['pending_buy_reserve_inr']>10000 and before['cash_balance_inr']==100000
    assert before['available_to_buy_inr']<90000
    # No authenticated market data: no fill and no invented position.
    assert client.post('/api/paper/reconcile',headers=AUTH).status_code==409
    tick(price=990)
    f=client.post('/api/paper/reconcile',headers=AUTH)
    assert f.status_code==200,f.text
    assert len(f.json()['fills'])==1
    after=client.get('/api/cash/overview',headers=AUTH).json()
    assert after['cash_balance_inr']<90000
    assert after['positions'][0]['qty']==10
    assert after['equity_inr'] is not None
    assert after['total_pnl_inr']<0  # buy-side fees, marked at a lower tick
    # SELL cannot exceed actually held quantity.
    excessive=client.post('/api/paper/close',json={'tradingsymbol':'RELIANCE','quantity':11,'limit_price':1010},headers=AUTH)
    assert excessive.status_code==400
    close=client.post('/api/paper/close',json={'tradingsymbol':'RELIANCE','quantity':10,'limit_price':1010},headers=AUTH)
    assert close.status_code==200,close.text
    tick(price=1015)
    filled=client.post('/api/paper/reconcile',headers=AUTH)
    assert filled.status_code==200,filled.text
    assert len(filled.json()['fills'])==1
    end=client.get('/api/cash/overview',headers=AUTH).json()
    assert end['positions']==[]
    assert end['equity_inr']==end['cash_balance_inr']
    assert end['equity_inr']>100000
    assert end['total_pnl_inr'] == pytest.approx(end['equity_inr']-100000,abs=.01)
    assert end['today_simulated_fills']==2
    assert end['today_fees_inr']>0
    assert end['today_traded_turnover_inr']>20000
    assert end['today_realized_fill_pnl_inr']==pytest.approx(end['realized_pnl_after_fees_inr'],abs=.01)
    entries=client.get('/api/cash/ledger',headers=AUTH).json()['entries']
    assert len(entries)==2 and {r['side'] for r in entries}=={'BUY','SELL'}
    assert client.get('/api/audit/verify',headers=AUTH).json()['ok'] is True


def test_missing_authenticated_quote_never_fake_marks(client):
    p=client.post('/api/order/place',json=intent(),headers=AUTH)
    assert p.status_code==200
    tick(price=990)
    assert client.post('/api/paper/reconcile',headers=AUTH).status_code==200
    api.hub.active=False;api.hub.last_ticks={}
    s=client.get('/api/cash/overview',headers=AUTH).json()
    assert s['positions'][0]['last_price'] is None
    assert s['equity_inr'] is None
    assert s['total_pnl_inr'] is None
    assert s['all_positions_marked_with_fresh_ticks'] is False


def test_idempotent_pending_does_not_double_reserve(client):
    req=intent()
    assert client.post('/api/order/place',json=req,headers=AUTH).status_code==200
    twice=client.post('/api/order/place',json=req,headers=AUTH)
    assert twice.status_code==200 and twice.json()['duplicate_suppressed']
    x=client.get('/api/cash/overview',headers=AUTH).json()
    assert x['pending_orders_count']==1


def test_fundamental_versions_are_immutable_and_asof_exclusive(tmp_path):
    con=sqlite3.connect(tmp_path/'research.sqlite3')
    er.initialize(con)
    rows=[]
    for fy, rev, eps in [(2021,50,3),(2022,70,4),(2023,92,5),(2024,121,7)]:
        rows.append(('RELIANCE',fy,'NSE filing example','2025-04-01',rev,rev*.15,eps,20,19,.2,10,21,50,5000))
    first=er.store_versions(con,rows)
    assert first['revisions_new']==4
    assert er.store_versions(con,rows)['revisions_new']==0
    before=er.rank(con,'2025-04-01')
    assert before['ranked']==0
    after=er.rank(con,'2025-04-02')
    assert after['ranked']==1 and after['results'][0]['heuristic_score_0_100']>=50
    edited=list(rows[-1]);edited[4]=145
    assert er.store_versions(con,[tuple(edited)])['revisions_new']==1
    clash=er.rank(con,'2025-04-03')
    assert clash['ranked']==0 and clash['source_conflicts']


def test_authenticated_tick_cannot_fill_during_closed_session(client, monkeypatch):
    request=intent(qty=2,price=1000,stop=900)
    assert client.post('/api/order/place',json=request,headers=AUTH).status_code==200
    tick(price=990)
    monkeypatch.setattr('swingscreener.sessions.market_open',lambda *a,**k: False)
    closed=client.post('/api/paper/reconcile',headers=AUTH)
    assert closed.status_code==409
    cash=client.get('/api/cash/overview',headers=AUTH).json()
    assert cash['pending_orders_count']==1 and not cash['positions']
    assert cash['cash_balance_inr']==100000


def test_cash_release_disables_legacy_derivative_data_routes(client):
    assert client.post('/api/market/greeks',json={'name':'NIFTY','expirydate':'31DEC2026'},headers=AUTH).status_code==410
    assert client.post('/api/market/movers',json={'datatype':'PercPriceBased','expirytype':'NEAR'},headers=AUTH).status_code==410


def test_chart_paper_sell_is_close_only_and_paper_tabs_are_canonical():
    from pathlib import Path
    html=(Path(api.__file__).parent/'webapp/index.html').read_text(encoding='utf-8')
    assert 'apiEndpoint(closing ? "paper/close" : "order/place")' in html
    assert "apiEndpoint('cash/overview')" not in html  # unified helper constructs this from `get`
    assert "get('cash/overview')" in html
    assert "get('cash/ledger?limit=100')" in html
    assert '<option value="NFO">' not in html
    assert 'F&O/Greeks disabled' in (Path(api.__file__).parent/'api.py').read_text(encoding='utf-8')
