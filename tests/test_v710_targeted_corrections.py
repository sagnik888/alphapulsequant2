import sys
"""v7.1 audited-invariant tests. Fixtures are manufactured; not investment evidence."""
import json
import sqlite3
from datetime import datetime,timedelta,timezone
from zoneinfo import ZoneInfo
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
import api
import equity_research_pro as er
import cash_unified_v70 as unified
import cash_fee_schedule as fs
import cash_equity
import cash_hybrid_quant as q
import cash_intraday_risk as mis
import cash_signal_contract as signals

AUTH={'X-AlphaPulse-Token':api._ADMIN_TOKEN}
IST=ZoneInfo('Asia/Kolkata')

@pytest.fixture(autouse=True)
def clean_scanner_snapshots():
    signals.reset_for_tests()
    yield
    signals.reset_for_tests()

@pytest.fixture
def client(tmp_path,monkeypatch):
    monkeypatch.setattr(api,'DB',tmp_path/'cash.db')
    signals.reset_for_tests()
    with TestClient(api.app) as c:yield c
    signals.reset_for_tests()


def register_financials(con,sym,sector=None):
    rows=[(sym,y,'OPERATOR_CSV',f'{y+1}-06-01',r,p,e,23,20,.2,50,15,30,100)
        for y,r,p,e in [(2022,100,10,1),(2023,125,13,1.4),(2024,170,20,2.1)]]
    er.store_versions(con,rows)
    if sector:
        con.execute('''INSERT INTO cash_filing_facts(record_hash,symbol,fiscal_year,sector_group,statement_basis,
           published_at_utc,received_at_utc,source_url,revision_id,imported_at_utc,data_json)
           VALUES(?,?,?,?,?,?,?,?,?,?,?)''',
           ('FIXTURE_'+sym,sym,2024,sector,'CONSOLIDATED','2025-07-01T00:00:00+00:00',
            '2025-07-01T01:00:00+00:00','https://example.org/fixture','FIRST',
            '2025-07-01T01:00:00+00:00','{}'))


def test_f01_banks_cannot_get_industrial_quality_score(client):
    with api.DB_LOCK,api._connect() as con:
        register_financials(con,'HDFCBANK','BANK')
        register_financials(con,'RELIANCE','INDUSTRIAL')
    data=client.get('/api/equity/unified/tracks?asof=2026-11-11',headers=AUTH).json()
    a=data['tracks']['A_QUALITY'];symbols={x['symbol'] for x in a['candidates']}
    assert 'RELIANCE' in symbols and 'HDFCBANK' not in symbols
    assert any(x.get('reason')=='FINANCIAL_SECTOR_SPECIALIST_REQUIRED' for x in a['excluded_preview'])
    assert a['candidates'][0]['sector_group']=='INDUSTRIAL'
    assert not a['candidates'][0]['score_is_probability']


def test_f01_unknown_sector_abstains(client):
    with api.DB_LOCK,api._connect() as con:register_financials(con,'RELIANCE')
    d=client.get('/api/equity/unified/tracks?asof=2026-11-11',headers=AUTH).json()
    assert d['tracks']['A_QUALITY']['candidates']==[]
    assert any(x.get('reason')=='INSUFFICIENT_SECTOR_DATA' for x in d['tracks']['A_QUALITY']['excluded_preview'])


@pytest.mark.parametrize('exchange,product', [('NSE','DELIVERY'),('NSE','MIS'),('BSE','CNC')])
def test_f03_shared_fee_schedule_matches_paper_by_leg(exchange,product):
    p={'qty':500,'entry_price':1000,'exit_price':1020,'producttype':product,'exchange':exchange}
    s=unified.cost_scenario(p)
    for side,which,price in [('BUY','entry',1000),('SELL','exit',1020)]:
        paper=cash_equity.fees(side=side,qty=500,price=price,product=product,exchange=exchange)
        assert s[which]['estimated_fees_inr']==paper['total']
        assert s['schedule_id']==paper['schedule_id']
        for k in ('stt','brokerage','stamp','gst','dp','sebi','exchange'):
            assert s[which][f'{k}_inr']==paper['components'][k]
    assert s['paper_ledger_unchanged']


def test_f03_scenario_rate_override_is_isolated(monkeypatch):
    paper=cash_equity.fees(side='BUY',qty=100,price=100,product='MIS')['total']
    base=unified.cost_scenario({'qty':100,'entry_price':100,'exit_price':101,'producttype':'MIS'})
    custom=unified.cost_scenario({'qty':100,'entry_price':100,'exit_price':101,'producttype':'MIS',
                                 'rates':{'nse_txn_pct':.5}})
    assert custom['entry']['estimated_fees_inr']>base['entry']['estimated_fees_inr']
    assert cash_equity.fees(side='BUY',qty=100,price=100,product='MIS')['total']==paper
    assert custom['schedule_id']!=base['schedule_id']


def surveillance_db():
    con=sqlite3.connect(':memory:')
    con.executescript('''CREATE TABLE paper_positions(exchange TEXT,symbol TEXT,qty INTEGER,producttype TEXT,
       stoploss REAL,target REAL,updated TEXT);
       CREATE TABLE orders(client_order_id TEXT,symbol TEXT,side TEXT,qty INTEGER,producttype TEXT,created TEXT,mode TEXT,status TEXT);
       CREATE TABLE cash_equity_movements(id INTEGER,exchange TEXT,symbol TEXT,side TEXT,qty INTEGER,
          filled_at TEXT,product TEXT);''')
    return con


def test_f02_prior_mis_lot_remains_overdue_even_when_position_updated_today():
    con=surveillance_db()
    con.execute('INSERT INTO paper_positions VALUES(?,?,?,?,?,?,?)',
                ('NSE','RELIANCE',10,'MIS',100,110,'2026-11-11T04:50:00+00:00'))
    con.execute('INSERT INTO cash_equity_movements VALUES(?,?,?,?,?,?,?)',
                (1,'NSE','RELIANCE','BUY',10,'2026-11-09T06:00:00+00:00','MIS'))
    now=datetime(2026,11,11,10,30,tzinfo=IST)
    d=mis.report(con,clock=now)
    assert d['overdue_risk'] and d['requires_operator_closeout']
    assert d['overnight_breaches'][0]['reason']=='MIS_OVERNIGHT_BREACH'
    assert not d['auto_closeout_executed'] and d['real_broker_orders_sent']==0


def test_f02_mis_closed_and_current_day_are_not_falsely_overnight():
    con=surveillance_db()
    con.execute('INSERT INTO paper_positions VALUES(?,?,?,?,?,?,?)',
                ('NSE','RELIANCE',10,'MIS',100,110,'2026-11-11T04:40:00+00:00'))
    con.execute('INSERT INTO cash_equity_movements VALUES(?,?,?,?,?,?,?)',
                (1,'NSE','RELIANCE','BUY',10,'2026-11-11T04:40:00+00:00','MIS'))
    d=mis.report(con,clock=datetime(2026,11,11,10,30,tzinfo=IST))
    assert not d['overnight_breaches'] and not d['overdue_risk']


def test_f04_benchmark_key_direction():
    d=q.independent_benchmarks(strategy_daily_returns=[.01]*30,
                               benchmark_daily_returns={'Flat benchmark':[0.0]*30})
    b=d['benchmarks']['Flat benchmark'];assert b['strategy_excess_total_return_pct_vs_benchmark']>0
    assert 'excess_total_return_pct_vs_strategy' not in b


def regime_payload(**extra):
    return {'observed_at':'2024-01-05T09:30:00+00:00','index_close':25000,'sma50':24500,
      'sma200':23000,'breadth50_pct':60,'breadth200_pct':55,'vix_spot':14,'vix_3m':15,'pairwise_corr60':.2,**extra}


def test_f05_stale_regime_not_a_current_signal():
    d=unified.regime_scenario(regime_payload())
    assert d['status']=='STALE_FOR_CURRENT_DECISION' and d['state'] is None
    assert not d['current_decision_eligible'] and d['illustrative_risk_multiplier'] is None
    replay=unified.regime_scenario(regime_payload(purpose='HISTORICAL_REPLAY'))
    assert replay['state']=='TREND_UP' and not replay['current_decision_eligible']


def test_f06_source_gated_swing_capture_from_completed_scan():
    now=datetime(2026,11,11,7,0,tzinfo=timezone.utc)
    signals.reset_for_tests()
    payload={'data_policy':'REAL_ONLY','synthetic':False,'asof':'2026-11-11','rows':[
        {'key':'RELIANCE','symbol':'RELIANCE','score':85,'price':100,'grade':'A',
          'source':'yahoo','isTriggered':True,'tradePlanReady':True,'asof':'2026-11-11','setup':'Breakout'},
        {'key':'HDFCBANK','score':99,'price':100,'grade':'A','source':'UNKNOWN',
          'isTriggered':True,'tradePlanReady':True,'asof':'2026-11-11'}]}
    d=signals.capture('swing',payload,received_at=now,run_id='FINISHED_SCAN_1')
    assert d=={'accepted':1,'rejected':1}
    status=signals.snapshot('swing',asof='2026-11-11',now=now,limit=10)
    assert len(status['candidates'])==1 and status['candidates'][0]['symbol']=='RELIANCE'
    assert status['candidates'][0]['not_order_eligible']
    assert not signals.snapshot('swing',asof='2026-11-11',now=now+timedelta(hours=2))['candidates']


def test_f06_stale_intraday_broker_event_and_public_delay_rejected(monkeypatch):
    now=datetime(2026,11,11,10,30,tzinfo=IST)
    payload={'data_policy':'REAL_ONLY','synthetic':False,'market_open':True,
       'sources':{'RELIANCE':'yahoo'},'rows':[{'key':'RELIANCE','score':83,'price':100,
           'label':'INTRADAY DIP-BUY','bar_time':'10:00', 'session_date_ist':'2026-11-11', 'bar_start_utc':'2026-11-11T04:30:00+00:00', 'bar_end_utc':'2026-11-11T04:45:00+00:00'}]}
    signals.reset_for_tests()
    assert signals.capture('intraday',payload,received_at=now)['accepted']==0
    payload['sources']['RELIANCE']='angelone'
    assert signals.capture('intraday',payload,received_at=now)['accepted']==1
    monkeypatch.setattr('swingscreener.sessions.market_open',lambda clock:True)
    d=signals.snapshot('intraday',asof='2026-11-11',now=now)
    assert d['candidates'][0]['source']=='angelone'
    assert not d['candidates'][0]['not_order_eligible'] is False


def test_f07_frontend_audit_is_read_only_and_release_safe(tmp_path):
    import subprocess,hashlib
    root=Path(__file__).resolve().parents[1]
    target=root/'docs'/'V700_FRONTEND_CONTROL_INVENTORY.json'
    before=hashlib.sha256(target.read_bytes()).hexdigest()
    subprocess.run([sys.executable,str(root/'tools/audit_frontend_controls.py')],cwd=root,check=True,capture_output=True)
    assert hashlib.sha256(target.read_bytes()).hexdigest()==before

def test_f06_completed_scan_job_provides_read_only_track_not_fill(tmp_path,monkeypatch):
    """Integration contract: only completed internally executed scanner job is published."""
    now=datetime.now(IST);today=now.date().isoformat()
    data={'synthetic':False,'data_policy':'REAL_ONLY','asof':today,
          'rows':[{'key':'RELIANCE','symbol':'RELIANCE','score':88,'price':1000,
                   'source':'angelone','asof':today,'grade':'A','setup':'SWING',
                   'isTriggered':True,'tradePlanReady':True}]}
    previous=dict(api.J['scan'])
    monkeypatch.setitem(api.FUNCTIONS,'scan',lambda _:data)
    monkeypatch.setitem(api.FILES,'scan',tmp_path/'scanner.json')
    monkeypatch.setattr(api,'_save',lambda *args,**kwargs:None)
    monkeypatch.setitem(api.TASKS,'scan','RUN71')
    try:
        api._task('scan','scan','RUN71',{},None)
        track=signals.snapshot('swing',asof=today)
        assert track['candidates'][0]['symbol']=='RELIANCE'
        assert track['candidates'][0]['not_order_eligible'] is True
        assert track['run_id']=='RUN71'
    finally:
        api.J['scan'].clear();api.J['scan'].update(previous)


def test_f06_synthetic_data_never_published():
    now=datetime.now(timezone.utc)
    raw={'synthetic':True,'data_policy':'REAL_ONLY','rows':[
        {'key':'RELIANCE','score':95,'price':1000,'source':'angelone','grade':'A',
         'isTriggered':True,'tradePlanReady':True,'asof':now.astimezone(IST).date().isoformat()}]}
    assert signals.capture('swing',raw,received_at=now)['accepted']==0
    assert not signals.snapshot('swing',asof=now.astimezone(IST).date().isoformat(),now=now)['candidates']
