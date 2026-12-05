"""New cash-equity v7.2.2 audit acceptance fixtures; no exchange credentials.
All prices, events and filings in this suite are arithmetic-only fixtures.
"""
from __future__ import annotations
import json
from datetime import datetime,timedelta,timezone
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
import api
import cash_master_reconcile as cm
import cash_walkforward as wf
import cash_settlement as settlement

AUTH={'X-AlphaPulse-Token':api._ADMIN_TOKEN}
ROOT=Path(__file__).resolve().parents[1]


def sample_master(*, conflict=False):
    entries=[{'token':'2885','symbol':'RELIANCE-EQ','exch_seg':'NSE','instrumenttype':''},
             {'token':'1333','symbol':'HDFCBANK-EQ','exch_seg':'NSE','instrumenttype':''},
             {'token':'0001','symbol':'NIFTY25NOVFUT','exch_seg':'NFO','instrumenttype':'FUTIDX'},
             {'token':'0004','symbol':'SOMEEQUITY-ETF','exch_seg':'NSE','instrumenttype':''}]
    if conflict:entries.append({'token':'99999','symbol':'RELIANCE-EQ','exch_seg':'NSE','instrumenttype':''})
    return json.dumps(entries).encode()


def test_master_validates_identity_without_quote_entitlement():
    d=cm.parse_angel_master(sample_master(),ROOT/'indian_stocks_3226_sorted_by_mcap.csv',
                            ROOT/'data/nse_equity_l.csv','2026-11-11',clock=datetime(2026,11,11,tzinfo=timezone.utc))
    assert d['count']==2
    assert d['paper_matching_authorized'] is False
    assert all(x['source_segment']=='NSE' for x in d['rows'])
    assert all(x['broker_token'].isdigit() for x in d['rows'])


def test_conflicting_instrument_tokens_are_quarantined():
    d=cm.parse_angel_master(sample_master(conflict=True),ROOT/'indian_stocks_3226_sorted_by_mcap.csv',
                            ROOT/'data/nse_equity_l.csv','2026-11-11',clock=datetime(2026,11,11,tzinfo=timezone.utc))
    assert d['conflicts']==1
    assert not any(r['symbol']=='RELIANCE' for r in d['rows'])


@pytest.mark.parametrize('bad', [b'{}',b'not json',b'[true]',b'[]' * 0])
def test_bad_master_input_cannot_activate_matching(bad):
    with pytest.raises(ValueError):
        cm.parse_angel_master(bad,ROOT/'indian_stocks_3226_sorted_by_mcap.csv',
                              ROOT/'data/nse_equity_l.csv','2026-11-11',clock=datetime(2026,11,11,tzinfo=timezone.utc))


def make_events(n=90,overlap_days=4):
    out=[];base=datetime(2026,1,1,tzinfo=timezone.utc)
    for i in range(n):
        t=base+timedelta(days=i*2)
        out.append({'event_id':f'EV_{i}','signal_at_utc':(t-timedelta(hours=1)).isoformat(),
                    'entry_at_utc':t.isoformat(),
                    'exit_at_utc':(t+timedelta(days=overlap_days)).isoformat(),
                    'net_result_r':round((i%7-3)*.15,3)})
    return out


def test_walkforward_purges_overlaps_and_seals_holdout():
    d=wf.purged_walkforward(make_events(),folds=4,embargo_days=1)
    assert d['status']=='COMPUTED' and d['locked_chronological_holdout_events']==18
    assert len(d['folds'])==4
    assert all(x['purged_or_embargoed']>=2 for x in d['folds'])
    assert not d['release_certified'] and d['holdout_result_not_opened']
    assert 'holdout_net_mean_r' not in d


def test_walkforward_future_exit_leakage_rejected_by_purge():
    e=make_events(overlap_days=120)
    with pytest.raises(ValueError,match='too few matured'):
        wf.purged_walkforward(e,embargo_days=1)


def test_walkforward_missing_source_fails_closed():
    e=make_events();e[0]['entry_at_utc']=e[0]['signal_at_utc']
    with pytest.raises(ValueError):wf.purged_walkforward(e)
    with pytest.raises(ValueError):wf.purged_walkforward(make_events(20))


def test_walkforward_respects_signal_time_with_delayed_entries_and_ties():
    events = make_events()
    events[25]['entry_at_utc'] = events[30]['entry_at_utc']
    events[25]['exit_at_utc'] = events[30]['exit_at_utc']
    events[71]['signal_at_utc'] = events[72]['signal_at_utc'] = events[70]['signal_at_utc']
    result = wf.purged_walkforward(events)
    assert result['locked_chronological_holdout_events'] == 20
    assert result['holdout_first_signal'] == events[70]['signal_at_utc']
    assert sum(fold['validation_outcomes_purged'] for fold in result['folds']) > 0
    for fold in result['folds']:
        train_exit = datetime.fromisoformat(fold['train_exit_last'])
        test_signal = datetime.fromisoformat(fold['test_signal_first'])
        assert train_exit < test_signal - timedelta(days=1)


def test_settlement_projection_is_provisional_not_actual():
    d=settlement.settlement_projection('2026-11-09T07:00:00+00:00')
    assert d['projected_settlement_date_ist']=='2026-11-11'  # 10 Nov is NSE holiday
    assert d['status'].startswith('PROVISIONAL')
    assert settlement.settlement_projection('2027-01-10T07:00:00+00:00')['projected_settlement_date_ist'] is None


@pytest.fixture
def client(tmp_path,monkeypatch):
    monkeypatch.setattr(api,'DB',tmp_path/'v693.sqlite3')
    old=(api.hub.active,api.hub.last_ticks,api.hub.broker)
    api.hub.active=False;api.hub.last_ticks={}
    with TestClient(api.app) as c:
        yield c
    api.hub.active,api.hub.last_ticks,api.hub.broker=old


def test_cash_master_import_api_never_changes_fill_eligibility(client):
    assert client.get('/api/equity/master/coverage').status_code==401
    before=dict(api.PAPER_MATCH_TOKEN_SYMBOL)
    response=client.post('/api/equity/master/import?declared_asof=2026-11-11',
                         headers=AUTH,files={'file':('master.json',sample_master(),'application/json')})
    assert response.status_code==200,response.text
    d=response.json();assert d['candidates']==2 and not d['paper_matching_authorized']
    assert dict(api.PAPER_MATCH_TOKEN_SYMBOL)==before
    assert client.get('/api/equity/master/coverage',headers=AUTH).json()['candidates']==2
    assert client.post('/api/equity/master/import?declared_asof=2026-11-11',
                       headers=AUTH,files={'file':('master.json',sample_master(),'application/json')}).json()['duplicate']
    assert client.get('/api/cash/ledger',headers=AUTH).json()['entries']==[]


def test_walkforward_api_and_settlement_are_read_only(client):
    d=client.post('/api/equity/quant/purged-walkforward',headers=AUTH,json={'events':make_events()})
    assert d.status_code==200,d.text
    assert d.json()['holdout_result_not_opened']
    assert client.post('/api/equity/quant/purged-walkforward',json={'events':make_events()}).status_code==401
    d=client.get('/api/cash/settlement-preview',headers=AUTH)
    assert d.status_code==200 and d.json()['count']==0
    assert not d.json()['ready_for_cash_reuse']
    assert client.get('/api/cash/ledger',headers=AUTH).json()['entries']==[]


def test_frontend_controls_have_real_script_handlers():
    html=(ROOT/'webapp/index.html').read_text(encoding='utf-8')
    js=(ROOT/'static/cash-master-settlement.js').read_text(encoding='utf-8')
    for k in ('cashmaster-form','cashmaster-refresh','cashmaster-rows','cashsettle-refresh',
              'cashsettle-status','cashsettle-rows'):
        assert f'id="{k}"' in html and k in js
    assert 'purged-walkforward' in (ROOT/'static/cash-hybrid-quant.js').read_text(encoding='utf-8')
    assert 'static/cash-master-settlement.js' in html


def test_three_consecutive_annual_reports_rank_correctly_and_missing_years_do_not():
    import sqlite3, equity_research_pro as er
    conn=sqlite3.connect(':memory:')
    er.initialize(conn)
    def rows_for(symbol,years):
        out=[]
        for i,y in enumerate(years):
            out.append((symbol,y,'EXCHANGE_REPORT_PDF_RESEARCH_REFERENCE',f'{y+1}-04-05',
                        float(100+i*20),float(10+i*2),float(1+i*.2),20.0,16.0,.2,
                        8.0,18.0,50.0,1500.0))
        return out
    er.store_versions(conn,rows_for('RELIANCE',[2022,2023,2024])+rows_for('INFY',[2021,2023,2024]))
    result=er.rank(conn,asof='2026-11-11',track='quality')
    assert result['ranked']==1,result
    assert result['results'][0]['symbol']=='RELIANCE'
    assert any(x['symbol']=='INFY' and x['reason']=='nonconsecutive_financial_history' for x in result['insufficient'])


def test_broker_low_level_rejects_unknown_mutation_paths_before_network(monkeypatch):
    from angel import Angel
    broker=Angel()
    for path in ('/rest/secure/angelbroking/order/v3/basketOrder',
                 '/rest/secure/angelbroking/order/v1/placeOrder',
                 '/rest/secure/angelbroking/portfolio/v1/convertPosition',
                 '/rest/secure/angelbroking/order/v1/details/../placeOrder',
                 '/rest/secure/angelbroking/marketData/v1/optionGreek'):
        with pytest.raises(RuntimeError):broker._request(path,{'symbol':'TEST'},authenticated=False)
    assert "'/rest/secure/angelbroking/market/v1/quote/'" in Path(broker.__class__.__module__.replace('.','/')+'.py').read_text(encoding='utf-8')


def test_depth_scenario_is_read_only_partial_and_spread_gated(client):
    from cash_depth_scenario import estimate
    args={'side':'BUY','quantity':100,'limit_price':150,
          'bid_price':149.95,'ask_price':150,'bid_size':200,'ask_size':25,'max_spread_bps':20}
    d=estimate(**args)
    assert d['hypothetical_available_qty']==25 and d['partial_fill_scenario']
    assert d['paper_fill_authorized'] is False and d['fills_inserted']==0
    assert estimate(**{**args,'max_spread_bps':1})['hypothetical_available_qty']==0
    with pytest.raises(ValueError):estimate(**{**args,'bid_price':155})
    r=client.post('/api/equity/quant/depth-scenario',headers=AUTH,json=args)
    assert r.status_code==200 and r.json()['hypothetical_available_qty']==25
    assert client.get('/api/cash/ledger',headers=AUTH).json()['entries']==[]


def test_halted_auth_tick_not_accepted_as_cash_mark():
    t=datetime.now(timezone.utc)
    sample={'_trusted_feed':True,'exchangeType':1,'token':'2885','price':1000,
            '_received_utc':t.isoformat(),'timestamp':(t-timedelta(milliseconds=50)).isoformat()}
    assert 'RELIANCE' in api._fresh_authenticated_cash_ticks([sample],clock=t)
    assert not api._fresh_authenticated_cash_ticks([{**sample,'isHalted':True}],clock=t)
    assert not api._fresh_authenticated_cash_ticks([{**sample,'tradingStatus':'SUSPENDED'}],clock=t)


def test_intraday_closeout_alert_without_synthetic_fill(client):
    import cash_intraday_risk as risk
    from datetime import datetime
    with api.DB_LOCK, api._connect() as con:
        con.execute('''INSERT INTO paper_positions
          (exchange,symbol,qty,avg_price,realized_pnl,fees_paid,sector,updated,risk_inr,stoploss,target,producttype)
          VALUES ('NSE','RELIANCE',10,100,0,0,'OIL','2026-11-11T08:00:00Z',100,95,110,'INTRADAY')''')
        t=risk.report(con,clock=datetime.fromisoformat('2026-11-11T15:16:00+05:30'))
        assert t['intraday_open_positions']==1 and t['overdue_risk']
        assert t['requires_operator_closeout'] and not t['auto_closeout_executed']
        assert not t['forced_close_without_authenticated_quote']
        assert con.execute('SELECT COUNT(*) FROM paper_fills').fetchone()[0]==0
        x=risk.report(con,clock=datetime.fromisoformat('2026-11-11T12:00:00+05:30'))
        assert x['intraday_open_positions']==1 and not x['requires_operator_closeout']
    assert client.get('/api/cash/intraday-closeout').status_code==401
    assert client.get('/api/cash/intraday-closeout',headers=AUTH).status_code==200


def test_intraday_frontend_control_connected():
    h=(ROOT/'webapp/index.html').read_text(encoding='utf-8')
    js=(ROOT/'static/cash-master-settlement.js').read_text(encoding='utf-8')
    assert 'id="cashintraday-refresh"' in h
    assert "$('cashintraday-refresh')?.addEventListener('click',intraday)" in js
