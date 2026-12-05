"""Independent v6.8 offline fixtures — mathematical/software only, not market evidence."""
from datetime import datetime,timezone,timedelta
from pathlib import Path
from fastapi.testclient import TestClient
import csv
import io
import sqlite3
import pytest
import cash_fundamental_labs as labs
import paper_analytics as analytics
import cash_decision_journal as journal
import cash_equity
import api

AUTH={'X-AlphaPulse-Token':api._ADMIN_TOKEN}


def sample_row(*,year=2024,received='2025-05-01T15:10:00+00:00',published='2025-05-01T15:00:00+00:00',
               sector='INDUSTRIAL',basis='CONSOLIDATED',revision='ORIGINAL',net=150.0,shares=10.0):
    # Constructed textbook accounting values. NOT a real security filing.
    return dict(symbol='RELIANCE',fiscal_year=str(year),sector_group=sector,statement_basis=basis,
       published_at_utc=published,received_at_utc=received,
       source_url='https://example.org/accounting-math-fixture',revision_id=revision,
       revenue_cr=1000 if year==2024 else 900,net_income_cr=net,cfo_cr=200,total_assets_cr=1200,
       total_debt_cr=160,current_assets_cr=400,current_liabilities_cr=200,
       receivables_cr=75,gross_profit_cr=500,ppe_cr=600,depreciation_cr=50,sga_cr=100,
       shares_cr=shares,free_cash_flow_cr=100,eps_inr=15,roce_pct=19,gnpa_pct='')


def csv_bytes(rows):
    f=io.StringIO();writer=csv.DictWriter(f,fieldnames=list(labs.META)+list(labs.FIELD_NAMES))
    writer.writeheader();writer.writerows(rows)
    return f.getvalue().encode()


def old_and_new():
    prior=sample_row(year=2023,published='2024-05-01T15:00:00+00:00',
                    received='2024-05-01T15:10:00+00:00',net=110.0,shares=10.0,revision='FY23')
    recent=sample_row()
    return prior,recent


def test_asof_import_requires_time_zone_source_and_separate_statement_basis():
    prior,recent=old_and_new()
    parsed=labs.parse_csv(csv_bytes([prior,recent]),{'RELIANCE'})
    with sqlite3.connect(':memory:') as con:
        assert labs.store(con,parsed)['new_immutable_versions']==2
        assert labs.store(con,parsed)['new_immutable_versions']==0
        snap=labs.select_asof(con,'RELIANCE','2025-05-01T15:09:59Z')
        assert [x['fiscal_year'] for x in snap['financials']]==[2023]
        after=labs.select_asof(con,'RELIANCE','2025-05-01T15:10:01Z')
        assert [x['fiscal_year'] for x in after['financials']]==[2024,2023]
        assert not labs.select_asof(con,'RELIANCE','2025-05-02T00:00:00Z','STANDALONE')['financials']


def test_reject_missing_broken_or_future_source_timestamps():
    _,r=old_and_new()
    for change in ({'received_at_utc':'2025-05-01T15:10:00'},
                   {'source_url':'synthetic source'},
                   {'received_at_utc':'2027-01-01T00:00:00+00:00'},
                   {'received_at_utc':'2025-05-01T14:59:00+00:00'}):
        with pytest.raises(ValueError):labs.parse_csv(csv_bytes([{**r,**change}]),{'RELIANCE'})


def test_conflicting_same_timestamp_revisions_are_quarantined():
    p,r=old_and_new()
    conflicting={**r,'revision_id':'RESTATED','net_income_cr':220}
    rows=labs.parse_csv(csv_bytes([p,r,conflicting]),{'RELIANCE'})
    with sqlite3.connect(':memory:') as con:
        labs.store(con,rows)
        x=labs.forensic(con,'RELIANCE','2025-06-01T00:00:00Z')
        assert x['status']=='QUARANTINED_CONFLICT'
        assert x['conflicts'] and x['piotroski'] is None


def test_nonfinancial_piotroski_is_dimensionally_consistent_and_beneish_never_calls_fraud():
    p,r=old_and_new();rows=labs.parse_csv(csv_bytes([p,r]),{'RELIANCE'})
    with sqlite3.connect(':memory:') as con:
        labs.store(con,rows)
        out=labs.forensic(con,'RELIANCE','2025-06-01T00:00:00Z')
        assert out['piotroski']['score'] is not None
        assert out['piotroski']['signals']['cfo_assets_gt_roa']==1
        assert out['beneish']['m_score'] is not None
        assert 'NOT proof of manipulation' in out['beneish']['warning']
        assert out['status']=='RESEARCH_INDICATORS_AVAILABLE'


def test_incomplete_industrial_data_does_not_impute_missing_scores():
    p,r=old_and_new();del r['receivables_cr']
    with sqlite3.connect(':memory:') as con:
        labs.store(con,labs.parse_csv(csv_bytes([p,r]),{'RELIANCE'}))
        out=labs.forensic(con,'RELIANCE','2025-06-01T00:00:00Z')
        assert out['beneish']['m_score'] is None
        assert 'DSRI' in out['beneish']['missing']


def test_bank_is_not_forced_through_industrial_forensic_equations():
    p,r=old_and_new();p['sector_group']='BANK';r['sector_group']='BANK'
    p['gnpa_pct']=3.2;r['gnpa_pct']=2.6
    with sqlite3.connect(':memory:') as con:
        labs.store(con,labs.parse_csv(csv_bytes([p,r]),{'RELIANCE'}))
        out=labs.forensic(con,'RELIANCE','2025-06-01T00:00:00Z')
        assert out['piotroski'] is None and out['beneish'] is None
        assert out['sector_metrics_present']['gnpa_pct']==2.6
        assert out['status']=='FINANCIAL_SECTOR_SPECIALIST_REQUIRED'


def test_multibagger_is_arithmetic_not_probability():
    d=labs.multibagger_scenario(years=3,eps_growth_pct=20,entry_pe=20,exit_pe=20)
    assert d['illustrative_total_multiple']==pytest.approx(1.728,abs=.001)
    assert d['reaches_2x'] is False and d['event_probability'] is None
    diluted=labs.multibagger_scenario(years=3,eps_growth_pct=20,entry_pe=20,exit_pe=20,annual_dilution_pct=10)
    assert diluted['illustrative_total_multiple']<d['illustrative_total_multiple']
    with pytest.raises(ValueError):labs.multibagger_scenario(years=3,eps_growth_pct=20,entry_pe=20,exit_pe=20,annual_dilution_pct=-100)


def test_dcf_has_terminal_rate_sanity_and_earnings_units():
    d=labs.dcf_scenario(base_fcf_cr=120,net_debt_cr=100,shares_cr=10,discount_pct=12,growth_pct=8,terminal_growth_pct=4,years=5)
    assert d['illustrative_equity_value_cr']>0
    assert d['illustrative_value_per_share_inr']==pytest.approx(d['illustrative_equity_value_cr']/10,abs=.001)
    with pytest.raises(ValueError):labs.dcf_scenario(base_fcf_cr=120,net_debt_cr=100,shares_cr=10,discount_pct=4,growth_pct=8,terminal_growth_pct=4)


def movement_db():
    c=sqlite3.connect(':memory:')
    c.executescript('''CREATE TABLE cash_equity_movements (
        id INTEGER PRIMARY KEY,fill_id INTEGER,filled_at TEXT,exchange TEXT,symbol TEXT,
        side TEXT,product TEXT,qty INTEGER,price REAL,gross_inr REAL,fee_inr REAL,cash_delta_inr REAL,
        origin TEXT);''')
    return c


def insert_move(c,fid,side,qty,price,fees,date='2025-08-01T10:00:00+00:00'):
    gross=qty*price;cash=(-gross-fees) if side=='BUY' else gross-fees
    c.execute('INSERT INTO cash_equity_movements VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
       (fid,fid,date,'NSE','RELIANCE',side,'DELIVERY',qty,price,gross,fees,cash,'SOFTWARE_MATH_FIXTURE'))


def test_fifo_partial_sell_charges_open_fees_to_open_shares():
    c=movement_db()
    insert_move(c,1,'BUY',10,100,10)
    insert_move(c,2,'BUY',10,110,20)
    insert_move(c,3,'SELL',15,120,15)
    d=analytics.fifo_report(c)
    # 10*(120-100) + 5*(120-110) - (10 + 5*2) - 15 = 215
    assert d['realized_closed_trades_inr']==215
    assert d['open_entry_fees_deferred_inr']==10
    assert d['open_lots'][0]['qty']==5
    assert d['closed_trades']==1 and not d['data_errors']
    assert d['recent_closed_trades'][0]['gross_pnl_inr']==250


def test_fifo_reports_legacy_short_or_broken_missing_purchase():
    c=movement_db();insert_move(c,1,'SELL',12,120,8)
    d=analytics.fifo_report(c)
    assert d['data_errors'] and not d['ok']


def test_nav_no_mark_with_missing_authenticated_quotes():
    c=movement_db();x={'mode':'EQUITY_CASH_PAPER','all_positions_marked_with_fresh_ticks':False,'equity_inr':100000}
    with pytest.raises(ValueError):analytics.mark_snapshot(c,x)
    assert not analytics.performance(c)['nav_marks']


def test_nav_capture_and_drawdown_uses_observed_complete_samples_only():
    c=movement_db()
    v={'mode':'EQUITY_CASH_PAPER','initial_capital_inr':100000,'cash_balance_inr':100000,
       'market_value_inr':0,'equity_inr':100000,'unrealized_pnl_inr':0,
       'all_positions_marked_with_fresh_ticks':True,'positions':[]}
    a=datetime(2025,8,1,4,0,tzinfo=timezone.utc)
    analytics.mark_snapshot(c,v,captured_utc=a)
    v['equity_inr']=105000;v['cash_balance_inr']=105000
    analytics.mark_snapshot(c,v,captured_utc=a+timedelta(minutes=1))
    v['equity_inr']=98700;v['cash_balance_inr']=98700
    analytics.mark_snapshot(c,v,captured_utc=a+timedelta(minutes=2))
    d=analytics.performance(c)
    assert d['observed_max_drawdown_pct']==pytest.approx(-6,abs=.001)
    assert d['nav_marks_count']==3


def test_manual_candidate_journal_idempotency_and_order_isolation():
    c=sqlite3.connect(':memory:')
    args=dict(decision_id='CASE_12345',symbol='RELIANCE',track='SWING',decision='REJECTED',side='NONE',
      event_time_utc='2025-01-01T00:00:00+00:00',source_ref='Research study version 100',
      explanation='Spread not verified; abstained from execution.',feature_snapshot={'rank':82})
    a=journal.record(c,**args)
    assert a['order_placed'] is False
    assert journal.record(c,**args)['duplicate_suppressed'] is True
    with pytest.raises(ValueError):journal.record(c,**{**args,'feature_snapshot':{'rank':83}})
    assert journal.report(c)['counts']=={'REJECTED':1}


@pytest.fixture
def client(tmp_path,monkeypatch):
    monkeypatch.setattr(api,'DB',tmp_path/'v68.sqlite3')
    monkeypatch.setattr(api,'KILL_SWITCH_FILE',tmp_path/'kill.json')
    with TestClient(api.app) as c:yield c


def test_cash_research_api_is_protected_and_no_fno_added(client):
    assert client.get('/api/cash/performance').status_code==401
    a=client.get('/api/cash/performance',headers=AUTH)
    assert a.status_code==200 and a.json()['closed_trades']==0
    assert client.get('/api/equity/forensic/RELIANCE?asof_utc=2025-10-01T00:00:00Z').status_code==401
    assert client.get('/api/equity/scenario/multibagger?years=3&eps_growth_pct=20&entry_pe=20&exit_pe=20').json()['event_probability'] is None
    assert client.post('/api/market/greeks',json={'name':'NIFTY','expirydate':'31DEC2026'},headers=AUTH).status_code==410


def test_api_filing_import_forensic_and_decision_journal(client):
    p,r=old_and_new()
    response=client.post('/api/equity/filings/import',files={'file':('facts.csv',csv_bytes([p,r]),'text/csv')},headers=AUTH)
    assert response.status_code==200,response.text
    assert response.json()['new_immutable_versions']==2
    r=client.get('/api/equity/forensic/RELIANCE?asof_utc=2025-06-01T00:00:00Z',headers=AUTH)
    assert r.status_code==200,r.text
    assert r.json()['piotroski']['score'] is not None
    body=dict(decision_id='RESEARCH_CASE_123',symbol='RELIANCE',track='COMPOUNDER',decision='ABSTAINED',
      side='NONE',event_time_utc='2025-01-01T00:00:00+00:00',source_ref='https://example.org/reference',
      explanation='Price source stale, cannot make a cash investment decision.',
      feature_snapshot={'score':78},abstention_reason='No authorized current cash price')
    recorded=client.post('/api/equity/decisions',json=body,headers=AUTH)
    assert recorded.status_code==200,recorded.text
    assert recorded.json()['order_placed'] is False
    assert len(client.get('/api/equity/decisions',headers=AUTH).json()['decisions'])==1
    assert client.get('/api/oms/orders',headers=AUTH).json()['orders']==[]


def test_frontend_cash_only_controls_are_supported_and_syntax_files_present():
    root=Path(api.__file__).parent
    html=(root/'webapp/index.html').read_text(encoding='utf-8')
    assert 'cashlab-capture-nav' in html and 'cashlab-forensic-run' in html
    assert '/static/cash-labs-v68.js' in html
    assert 'data-tv-btab="greeks"' not in html and 'tvFetchGreeksBtn' not in html
    assert 'Cash Equities' in html


def test_unfilled_cash_day_intents_expire_at_ist_date_change_and_preserve_fills():
    import hybrid_core as hybrid
    c=sqlite3.connect(':memory:')
    c.row_factory=sqlite3.Row
    c.executescript('''
        CREATE TABLE orders(client_order_id TEXT PRIMARY KEY, created TEXT, updated TEXT,
          mode TEXT, status TEXT, symbol TEXT, reason TEXT);
        CREATE TABLE hybrid_audit(id INTEGER PRIMARY KEY AUTOINCREMENT,time_utc TEXT NOT NULL,
          action TEXT NOT NULL,actor TEXT NOT NULL,symbol TEXT NOT NULL,status TEXT NOT NULL,
          metadata_json TEXT NOT NULL,previous_hash TEXT NOT NULL,entry_hash TEXT NOT NULL UNIQUE);
        CREATE TRIGGER hybrid_audit_no_update BEFORE UPDATE ON hybrid_audit
          BEGIN SELECT RAISE(ABORT,'Audit entries are immutable');END;
    ''')
    c.executemany('INSERT INTO orders VALUES (?,?,?,?,?,?,?)',[
      ('YESTERDAY','2025-07-01T11:00:00+00:00','', 'PAPER','PAPER_PENDING','RELIANCE','Paper buy'),
      ('TODAY','2025-07-02T04:00:00+00:00','', 'PAPER','PAPER_PENDING','TCS','Paper buy'),
      ('FILLED','2025-07-01T11:00:00+00:00','', 'PAPER','PAPER_SIMULATED_FILL','INFY','Paper fill'),
      ('PREVIOUS_CLOSE','2025-07-01T12:00:00+00:00','', 'PAPER','PAPER_PENDING','HDFCBANK','PAPER_CLOSE_ONLY: old'),
    ])
    asof=datetime(2025,7,2,5,0,tzinfo=timezone.utc)
    status=hybrid.expire_previous_day_cash_orders(c,asof)
    assert status['expired']==2
    state={r['client_order_id']:r['status'] for r in c.execute('SELECT client_order_id,status FROM orders')}
    assert state=={'YESTERDAY':'PAPER_EXPIRED','TODAY':'PAPER_PENDING',
                   'FILLED':'PAPER_SIMULATED_FILL','PREVIOUS_CLOSE':'PAPER_EXPIRED'}
    assert hybrid.expire_previous_day_cash_orders(c,asof)['expired']==0
    assert hybrid.verify_audit(c)['ok'] is True


def test_legacy_annual_screen_asof_uses_immutable_revisions_not_latest_overwrites():
    import equity_research_pro as stock_versions
    import hybrid_fundamentals as basic
    c=sqlite3.connect(':memory:')
    stock_versions.initialize(c)
    c.execute('''CREATE TABLE fundamentals(symbol TEXT,fiscal_year INTEGER,source TEXT,asof TEXT,
            revenue_cr REAL,pat_cr REAL,eps REAL,roce_pct REAL,roe_pct REAL,debt_equity REAL,
            fcf_cr REAL,pe REAL,promoter_pct REAL,marketcap_cr REAL)''')
    # Newer latest-value table must not pollute a backtest as-of 2025-06-01.
    for yr in (2021,2022,2023):
        asof=f'{yr+1}-04-20'
        rec=('RELIANCE',yr,'test_fixture_not_real_market',asof,
             1000+(yr-2021)*150,100+(yr-2021)*50,10+(yr-2021)*3,
             25,19,.1,150,15,45,10000)
        stock_versions.store_versions(c,[rec])
    c.execute('INSERT INTO fundamentals VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
        ('RELIANCE',2024,'future_test_fixture','2026-01-01',9000,9999,1000,100,100,.1,9999,2,90,90000))
    early=basic.screen(c,min_years=3,asof='2022-04-20')
    assert early['stocks_scored']==0
    historical=basic.screen(c,min_years=3,asof='2025-06-01')
    assert historical['stocks_scored']==1
    assert historical['rows'][0]['symbol']=='RELIANCE'
    assert historical['rows'][0]['fiscal_year_latest']==2023
    # A same-day contradictory FY source cannot be resolved by arbitrary insertion order.
    amended=('RELIANCE',2023,'contradicting_test_fixture','2024-04-20',
             9999,999,99,25,19,.1,150,15,45,10000)
    stock_versions.store_versions(c,[amended])
    quarantined=basic.screen(c,min_years=3,asof='2025-06-01')
    assert quarantined['stocks_scored']==0
    assert 'RELIANCE' in quarantined['version_conflicts_quarantined']


def test_nav_marks_are_immutable_for_repeated_capture_within_minute():
    c=movement_db()
    t=datetime(2025,8,1,4,0,5,tzinfo=timezone.utc)
    v={'mode':'EQUITY_CASH_PAPER','initial_capital_inr':100000,'cash_balance_inr':100000,
       'market_value_inr':0,'equity_inr':100000,'unrealized_pnl_inr':0,
       'all_positions_marked_with_fresh_ticks':True,'positions':[]}
    assert analytics.mark_snapshot(c,v,captured_utc=t)['persisted'] is True
    different={**v,'cash_balance_inr':99999,'equity_inr':99999}
    repeated=analytics.mark_snapshot(c,different,captured_utc=t+timedelta(seconds=20))
    assert repeated['persisted'] is False and repeated['duplicate_minute'] is True
    assert repeated['equity_inr']==100000
    assert analytics.performance(c)['nav_marks_count']==1
