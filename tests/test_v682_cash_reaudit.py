"""Cash-only v6.8.2: actual endpoint regression and immutable reference identity cases.

All quotes in this test are fabricated software fixtures and MUST NOT be
reported as empirical Indian market fills, profit factors or model accuracy.
"""
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4
import sqlite3

import pytest
from fastapi.testclient import TestClient
import api
import cash_equity
import screener_export_import as ex

AUTH={'X-AlphaPulse-Token':api._ADMIN_TOKEN}
MASTER=api.ROOT/'indian_stocks_3226_sorted_by_mcap.csv'


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(api,'DB',tmp_path/'v682.sqlite3')
    monkeypatch.setattr(api,'_SECTOR_MAP',None)
    previous=dict(api.KILL_SWITCH)
    before=(api.hub.active,api.hub.broker,api.hub.last_ticks)
    api.KILL_SWITCH.update({'active':False,'reason':'','updated_at':None})
    api.hub.active=False;api.hub.last_ticks={}
    monkeypatch.setenv('PAPER_CAPITAL_INR','100000')
    monkeypatch.setenv('MAX_ORDER_NOTIONAL_INR','80000')
    monkeypatch.setenv('MAX_GROSS_EXPOSURE_PCT','100')
    monkeypatch.setenv('MAX_ORDER_RISK_PCT','5')
    monkeypatch.setattr('swingscreener.sessions.market_open',lambda *a,**k:True)
    with TestClient(api.app) as c:
        try:yield c
        finally:
            api.hub.active,api.hub.broker,api.hub.last_ticks=before
            api.KILL_SWITCH.clear();api.KILL_SWITCH.update(previous)


def tick(value):
    dt=datetime.now(timezone.utc).isoformat()
    api.hub.last_ticks={(1,'2885'):{'token':'2885','exchangeType':1,'price':value,
      'timestamp':dt,'_received_utc':dt,'_trusted_feed':True}}
    api.hub.broker=SimpleNamespace(jwt='OFFLINE_TEST_FIXTURE')
    api.hub.active=True


def test_partial_sell_fifo_unrealized_net_plus_realized_equals_nav(client):
    req={'client_order_id':'V682BUY'+uuid4().hex, 'tradingsymbol':'RELIANCE','symboltoken':'',
      'exchange':'NSE','transactiontype':'BUY','ordertype':'LIMIT','producttype':'DELIVERY',
      'price':1000,'quantity':10,'stoploss':900,'execution_mode':'PAPER'}
    assert client.post('/api/order/place',json=req,headers=AUTH).status_code==200
    tick(990)
    buy=client.post('/api/paper/reconcile',headers=AUTH)
    assert buy.status_code==200 and len(buy.json()['fills'])==1, buy.text
    first=client.get('/api/cash/overview',headers=AUTH).json()
    assert first['pnl_reconciliation_ok'] and first['equity_inr'] is not None
    assert first['realized_pnl_after_fees_inr']==0
    assert first['unrealized_pnl_inr'] < -100  # price 990, bought at 1000, fees
    close=client.post('/api/paper/close',json={'tradingsymbol':'RELIANCE','quantity':4,'limit_price':1100},headers=AUTH)
    assert close.status_code==200,close.text
    tick(1150)
    end=client.post('/api/paper/reconcile',headers=AUTH)
    assert end.status_code==200 and len(end.json()['fills'])==1,end.text
    a=client.get('/api/cash/overview',headers=AUTH).json()
    perf=client.get('/api/cash/performance',headers=AUTH).json()
    assert a['positions'][0]['qty']==6
    assert a['positions'][0]['fifo_open_cost_inr']==6000
    assert a['positions'][0]['unrealized_net_fifo_inr'] == a['unrealized_pnl_inr']
    assert a['realized_pnl_after_fees_inr']==perf['realized_closed_trades_inr']
    assert a['pnl_reconciliation_ok'] is True
    assert a['pnl_reconciliation_difference_inr']==pytest.approx(0,abs=.11)
    assert a['total_pnl_inr']==pytest.approx(a['realized_pnl_after_fees_inr']+a['unrealized_pnl_inr'],abs=.11)
    assert a['legacy_booked_fill_pnl_inr'] != a['realized_pnl_after_fees_inr']
    nav=client.post('/api/cash/nav/capture',headers=AUTH)
    assert nav.status_code==200,nav.text
    assert nav.json()['equity_inr']==a['equity_inr']


def test_inconsistent_legacy_position_cannot_be_reported_as_full_nav(client):
    tick(1000)
    with api.DB_LOCK,api._connect() as con:
        con.execute('''INSERT INTO paper_positions (exchange,symbol,qty,avg_price,realized_pnl,fees_paid,sector,updated,risk_inr,stoploss,target)
            VALUES('NSE','RELIANCE',5,1000,0,0,'Tech',?,500,900,1200)''',(datetime.now(timezone.utc).isoformat(),))
    d=client.get('/api/cash/overview',headers=AUTH).json()
    assert d['equity_inr'] is None
    assert d['pnl_reconciliation_ok'] is False
    assert d['fifo_lot_consistency_errors']
    r=client.post('/api/cash/nav/capture',headers=AUTH)
    assert r.status_code==409


def test_screener_known_isin_unknown_supplied_symbol_is_rejected():
    sample=b'Name,NSE Code,ISIN,P/E\nReliance Industries,FAKE_SYMBOL,INE002A01018,22\n'
    r=ex.parse_export(sample,MASTER,asof='2026-11-10')
    assert not r['rows']
    assert r['issues_by_reason']['UNRECOGNIZED_EXPLICIT_IDENTIFIER']==1


def test_screener_known_symbol_unknown_supplied_isin_is_rejected():
    sample=b'Name,NSE Code,ISIN,P/E\nReliance Industries,RELIANCE,INE000X99999,22\n'
    r=ex.parse_export(sample,MASTER,asof='2026-11-10')
    assert not r['rows']
    assert r['issues_by_reason']['UNRECOGNIZED_EXPLICIT_IDENTIFIER']==1


def test_market_data_not_fabricated_by_authorized_screener_import(client):
    csv=b'Name,NSE Code,ISIN,CMP Rs.,ROCE %\nReliance Industries,RELIANCE,INE002A01018,1200,20\n'
    r=client.post('/api/equity/screener-export/import?asof=2026-11-10',headers=AUTH,
                  files={'file':('export.csv',csv,'text/csv')})
    assert r.status_code==200,r.text
    cash=client.get('/api/cash/overview',headers=AUTH).json()
    assert cash['fresh_cash_symbol_count']==0
    assert cash['positions']==[]
    assert cash['equity_inr']==100000


def test_safety_universe_and_frontend_source_contract(client):
    a=client.get('/api/equity/universe/readiness',params={'page':1,'page_size':20},headers=AUTH)
    assert a.status_code==200
    d=a.json()
    assert d['reference_total']==3226 and sum(d['snapshot_counts'].values())==3226
    assert all(x['current_exchange_eligibility']=='NOT_CERTIFIED_BY_BUNDLED_SNAPSHOT' for x in d['rows'])
    assert client.get('/api/safety').json()['live_order_execution_enabled'] is False
    assert client.post('/api/market/greeks',json={'name':'NIFTY','expirydate':'01JAN2027'},headers=AUTH).status_code==410
    html=client.get('/pro').text
    assert 'regimeLabel: "UNKNOWN"' in html
    assert 'No source-backed sector relative-strength sample' in html


def _upload_snapshot(client, sales='25', eps='23', debt='0.2', pe='17', asof='2026-11-10'):
    csv=(f'Name,NSE Code,ISIN,ROCE %,ROE %,Debt / Equity,Sales growth 3Years,Profit growth 3Years,Stock P/E,Mar Cap Rs Cr,Promoter Holding,Div Yld\n'
         f'Reliance Industries,RELIANCE,INE002A01018,21,17,{debt},{sales},{eps},{pe},1500000,50,1\n').encode()
    return client.post('/api/equity/screener-export/import?asof='+asof,headers=AUTH,
                       files={'file':('import.csv',csv,'text/csv')})


def test_snapshot_rank_requires_auth_and_has_no_fabricated_universe(client):
    assert client.get('/api/equity/screener/snapshot-rank?asof=2026-11-10').status_code==401
    resp=client.get('/api/equity/screener/snapshot-rank?asof=2026-11-10',headers=AUTH)
    assert resp.status_code==200
    d=resp.json()
    assert d['screened_candidates']==0 and d['snapshot_symbols_evaluated']==0
    assert d['calibrated_multibagger_probability'] is None
    assert d['market_prices_or_execution_authorized'] is False


def test_imported_snapshot_quality_growth_value_still_no_trade_readiness(client):
    imp=_upload_snapshot(client)
    assert imp.status_code==200,imp.text
    assert imp.json()['matched_rows']==1
    for style in ('quality','early_growth','value'):
        resp=client.get('/api/equity/screener/snapshot-rank',params={'asof':'2026-11-10','style':style},headers=AUTH)
        assert resp.status_code==200, resp.text
        data=resp.json()
        assert data['screened_candidates']==1
        result=data['results'][0]
        assert result['symbol']=='RELIANCE' and result['metrics']['roce_pct']==21
        assert result['heuristic_score_0_100']>0
        assert result['eligible_for_live_paper_fill'] is False
        assert result['score_is_probability'] is False
        assert result['filing_publication_verified'] is False
    strict=client.get('/api/equity/screener/snapshot-rank',headers=AUTH,
        params={'asof':'2026-11-10','min_roce':25}).json()
    assert strict['screened_candidates']==0 and strict['excluded_reasons']['FAILED_ROCE_PCT']==1
    cash=client.get('/api/cash/overview',headers=AUTH).json()
    assert cash['positions']==[] and cash['fresh_cash_symbol_count']==0


def test_snapshot_same_date_disagreement_is_quarantined_not_ranked(client):
    assert _upload_snapshot(client,sales='25').status_code==200
    assert _upload_snapshot(client,sales='27').status_code==200
    r=client.get('/api/equity/screener/snapshot-rank?asof=2026-11-10',headers=AUTH)
    assert r.status_code==200
    d=r.json()
    assert d['screened_candidates']==0
    assert d['quarantined_conflicts']==['RELIANCE']
    assert d['excluded_reasons']['SAME_DATE_CONFLICT']==1


def test_snapshot_rejects_missing_required_filter_and_invalid_dates(client):
    assert _upload_snapshot(client, debt='').status_code==200
    d=client.get('/api/equity/screener/snapshot-rank',headers=AUTH,
        params={'asof':'2026-11-10','max_debt':0.6}).json()
    assert d['screened_candidates']==0
    assert d['excluded_reasons']['MISSING_DEBT_EQUITY']==1
    for params in ({'asof':'2099-01-01'},{'asof':'bad'},{'asof':'2026-11-10','style':'options'},
                   {'asof':'2026-11-10','min_mcap':float('inf')}):
        resp=client.get('/api/equity/screener/snapshot-rank',headers=AUTH,params=params)
        assert resp.status_code==422,resp.text


def test_snapshot_frontend_ui_contract_and_version_alignment(client):
    h=client.get('/pro').text
    assert 'AlphaPulse Quant 7.2.30' in h
    assert 'AlphaPulse Quant 6.8.2' not in h
    for name in ('cashsnapshot-run','cashsnapshot-rows','cashsnapshot-style',
                 'cashsnapshot-min-roce','cashsnapshot-max-debt','cashsnapshot-asof'):
        assert f'id="{name}"' in h
    assert '/static/cash-snapshot-rank.js' in h
    assert 'FIFO Net P&amp;L Estimates' in h
    assert client.get('/api/health').json()['release_build']=='7.2.30-integrity-research-hybrid'
    assert client.get('/api/safety').json()['live_order_execution_enabled'] is False


def test_screener_today_is_india_calendar_day_not_utc_day(client):
    from zoneinfo import ZoneInfo
    from datetime import datetime as dt
    india_today=dt.now(ZoneInfo('Asia/Kolkata')).date().isoformat()
    uploaded=_upload_snapshot(client,asof=india_today)
    assert uploaded.status_code==200,uploaded.text
    ranked=client.get('/api/equity/screener/snapshot-rank',params={'asof':india_today},headers=AUTH)
    assert ranked.status_code==200,ranked.text
    assert ranked.json()['screened_candidates']==1


def test_reference_only_equity_cannot_create_unfillable_paper_order(client):
    # A mapped CSV row is not an authenticated token+quote subscription.
    body={'client_order_id':'V682UNMATCH'+uuid4().hex,'tradingsymbol':'BAJFINANCE',
          'symboltoken':'','exchange':'NSE','transactiontype':'BUY','ordertype':'LIMIT',
          'producttype':'DELIVERY','price':100,'quantity':2,'stoploss':90,
          'execution_mode':'PAPER'}
    r=client.post('/api/order/place',headers=AUTH,json=body)
    assert r.status_code==422,r.text
    assert 'NO_AUTHENTICATED_CASH_TOKEN_MAPPING' in r.text
    cash=client.get('/api/cash/overview',headers=AUTH).json()
    assert cash['pending_buy_reserve_inr']==0
    assert cash['positions']==[]
