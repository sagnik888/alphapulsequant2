"""Unified v7.0 cash-equity hybrid gates. All observations are ARITHMETIC FIXTURES,
not actual NSE/BSE market research or empirically validated trades.
"""
from datetime import datetime,timezone,timedelta
from pathlib import Path
import sqlite3
import pytest
from fastapi.testclient import TestClient
import api
import cash_unified_v70 as u
import equity_research_pro as er

AUTH={'X-AlphaPulse-Token':api._ADMIN_TOKEN}

@pytest.fixture
def client(tmp_path,monkeypatch):
    monkeypatch.setattr(api,'DB',tmp_path/'v700.sqlite3')
    old=(api.hub.active,api.hub.last_ticks,api.hub.broker)
    api.hub.active=False;api.hub.last_ticks={}
    with TestClient(api.app) as c:
        try:yield c
        finally:api.hub.active,api.hub.last_ticks,api.hub.broker=old


def test_missing_research_data_empty_not_faked(client):
    r=client.get('/api/equity/unified/tracks?asof=2026-11-11',headers=AUTH)
    assert r.status_code==200,r.text
    x=r.json();assert x['calibrated_win_rate'] is None and x['multibagger_probability'] is None
    assert all(not t['candidates'] for t in x['tracks'].values())
    assert x['tracks']['D_SWING']['status']=='MISSING_AUTHENTICATED_PRICE_EVENT_DATA'
    assert x['tracks']['E_INTRADAY']['status']=='MISSING_AUTHENTICATED_PRICE_EVENT_DATA'


def _seed_real_declared_financials():
    with api.DB_LOCK,api._connect() as con:
        er.initialize(con)
        rows=[]
        for fy, rev,pat,eps in [(2022,100,10,1),(2023,130,16,1.6),(2024,180,27,2.7)]:
            rows.append(('RELIANCE',fy,'USER_CSV',f'{fy+1}-06-30',rev,pat,eps,22,20,.2,10,20,40,1000))
        er.store_versions(con,rows)
        # A separately dated and source-linked sector declaration is required
        # before applying nonfinancial ratios. Annual-ratio CSV alone does not
        # certify that a banking/insurance company is industrial.
        con.execute("""INSERT OR IGNORE INTO cash_filing_facts
            (record_hash,symbol,fiscal_year,sector_group,statement_basis,
             published_at_utc,received_at_utc,source_url,revision_id,imported_at_utc,data_json)
            VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
            ('SECTOR_REL_FIXTURE','RELIANCE',2024,'INDUSTRIAL','CONSOLIDATED',
             '2025-06-30T00:00:00+00:00','2025-06-30T01:00:00+00:00',
             'https://example.org/fundamental-fixture','FIRST','2025-06-30T01:00:00+00:00','{}'))
        con.commit()


def test_five_track_rank_is_from_dated_facts_not_default_signal(client):
    _seed_real_declared_financials()
    d=client.get('/api/equity/unified/tracks?asof=2026-11-11&limit=10',headers=AUTH).json()
    a=d['tracks']['A_QUALITY']['candidates']
    assert a and a[0]['symbol']=='RELIANCE' and a[0]['revenue_cagr_pct']>0
    assert not d['tracks']['D_SWING']['candidates']
    assert not d['tracks']['E_INTRADAY']['candidates']
    assert d['live_quotes_attested'] is False


def test_five_track_cannot_use_same_date_or_future_revisions(client):
    with api.DB_LOCK,api._connect() as con:
        er.store_versions(con,[('TEST',2023,'source','2026-11-11',100,10,1,20,20,.2,10,15,40,100),
                               ('TEST',2024,'source','2026-11-11',130,12,1.2,20,20,.2,10,15,40,100),
                               ('TEST',2025,'source','2026-11-11',140,13,1.3,20,20,.2,10,15,40,100)])
        con.commit()
    d=client.get('/api/equity/unified/tracks?asof=2026-11-11',headers=AUTH).json()
    assert all(not x['candidates'] for x in d['tracks'].values())
    assert client.get('/api/equity/unified/tracks?asof=2099-01-01',headers=AUTH).status_code==422


def test_cost_itemization_never_claims_real_contract_note():
    d=u.cost_scenario({'qty':20,'entry_price':100,'exit_price':105,'producttype':'DELIVERY','exchange':'NSE'})
    assert d['gross_pnl_inr']==100
    assert d['net_pnl_scenario_inr']<100
    assert d['is_actual_contract_note'] is False
    assert d['paper_ledger_unchanged']
    assert d['entry']['stt_inr']>0 and d['exit']['dp_inr']>0


def test_cost_mis_vs_delivery_and_venue_scenarios():
    q={'qty':100,'entry_price':99,'exit_price':100,'exchange':'NSE'}
    delivery=u.cost_scenario({**q,'producttype':'DELIVERY'})
    intraday=u.cost_scenario({**q,'producttype':'MIS'})
    bse=u.cost_scenario({**q,'exchange':'BSE'})
    assert delivery['entry']['stt_inr']>intraday['entry']['stt_inr']==0
    assert intraday['exit']['dp_inr']==0
    assert bse['entry']['exchange_inr']!=delivery['entry']['exchange_inr']
    assert intraday['exit']['stt_inr']>0


@pytest.mark.parametrize('bad',[{'qty':-1,'entry_price':100,'exit_price':101},
                                 {'qty':1.4,'entry_price':100,'exit_price':101},
                                 {'qty':10,'entry_price':100,'exit_price':101,'producttype':'OPTIONS'},
                                 {'qty':10,'entry_price':float('nan'),'exit_price':101},
                                 {'qty':10,'entry_price':10,'exit_price':11,'rates':{'unknown':1}},
                                 {'qty':10,'entry_price':10,'exit_price':11,'exchange':'NFO'}])
def test_cost_rejects_bad_instruments_or_arithmetic(bad):
    with pytest.raises(ValueError):u.cost_scenario(bad)


def _pead_payload():
    return {'symbol':'RELIANCE','public_at':'2026-10-01T07:30:00Z','decision_at':'2026-10-03T07:30:00Z',
            'actual_operating_earnings':120,'expected_operating_earnings':100,'surprise_std':10,
            'day1_stock_return_pct':5,'day1_benchmark_return_pct':1,'beta':1,
            'day1_volume_ratio':3}


def test_pead_needs_publication_first_and_is_not_trade():
    p=_pead_payload();d=u.pead_scenario(p)
    assert d['threshold_candidate'] and not d['signal_is_executable'] and not d['trade_triggered']
    assert d['availability']=='USER_SUPPLIED_PUBLICATION_TIME_NOT_EXCHANGE_VERIFIED'
    with pytest.raises(ValueError,match='predates'):u.pead_scenario({**p,'decision_at':'2026-09-30T07:30:00Z'})
    with pytest.raises(ValueError):u.pead_scenario({**p,'public_at':'2026-10-01T07:30:00'})


def test_regime_five_states_strict_data():
    p={'observed_at':'2026-10-01T08:00:00+00:00','purpose':'HISTORICAL_REPLAY','index_close':25000,'sma50':24500,
       'sma200':23000,'breadth50_pct':60,'breadth200_pct':63,'vix_spot':14,
       'vix_3m':15,'pairwise_corr60':.2}
    d=u.regime_scenario(p);assert d['state']=='TREND_UP' and not d['automatically_changes_paper_rms']
    assert u.regime_scenario({**p,'vix_spot':26})['state']=='HIGH_VOL_STRESS'
    assert u.regime_scenario({**p,'index_close':21000,'breadth50_pct':30})['state']=='TREND_DOWN'
    assert u.regime_scenario({**p,'index_close':24000,'breadth50_pct':50})['state']=='RANGE'
    assert u.regime_scenario({**p,'vix_spot':18,'macro_event_48h':True})['state']=='UNCERTAIN'
    with pytest.raises(ValueError):u.regime_scenario({k:v for k,v in p.items() if k!='vix_spot'})


def test_sector_unclassified_and_bank_are_not_industrial_forensic():
    assert u.sector_profile(sector='')['status']=='SOURCE_SECTOR_REQUIRED'
    d=u.sector_profile(sector='Banking',symbol='HDFCBANK')
    assert d['vertical']=='BANKS' and not d['industrial_forensic_supported'] and d['sector_verified'] is False
    assert u.sector_profile(sector='Software Services')['industrial_forensic_supported']


def test_auth_applies_to_new_reads_and_writes(client):
    assert client.get('/api/equity/unified/status').status_code==401
    assert client.get('/api/equity/unified/tracks?asof=2026-11-11').status_code==401
    assert client.post('/api/equity/unified/cost-scenario',json={}).status_code==401
    assert client.post('/api/equity/unified/not-found',json={},headers=AUTH).status_code==404


def test_api_methods_do_not_mutate_paper_ledger(client):
    before=client.get('/api/cash/ledger?limit=20',headers=AUTH).json()
    payload={'qty':1,'entry_price':100,'exit_price':101,'producttype':'MIS'}
    r=client.post('/api/equity/unified/cost-scenario',json=payload,headers=AUTH)
    assert r.status_code==200,r.text
    assert client.post('/api/equity/unified/sector-requirements',json={'sector':'Banking'},headers=AUTH).status_code==200
    assert client.post('/api/equity/unified/pead-scenario',json=_pead_payload(),headers=AUTH).status_code==200
    assert client.post('/api/equity/unified/five-state-regime',json={
        'observed_at':'2026-10-01T08:00:00Z','index_close':24000,'sma50':23500,'sma200':23000,
        'breadth50_pct':60,'breadth200_pct':60,'vix_spot':14,'vix_3m':15,'pairwise_corr60':.2},headers=AUTH).status_code==200
    after=client.get('/api/cash/ledger?limit=20',headers=AUTH).json()
    assert before==after
    status=client.get('/api/equity/unified/status',headers=AUTH).json()
    assert status['gates']['live_broker_orders_enabled'] is False
    assert not status['source_verified_full_universe']


def test_v70_ui_and_release_identity(client):
    assert client.get('/api/health').json()['release_build']=='7.2.30-integrity-research-hybrid'
    assert client.get('/api/safety').json()['live_order_execution_enabled'] is False
    h=client.get('/pro').text
    js=Path(api.ROOT/'static/cash-unified-v70.js').read_text(encoding='utf-8')
    for key in ('v70-unified-panel','v70-asof','v70-limit','v70-run-tracks',
                'v70-source-readiness','v70-method','v70-evaluate','v70-json','v70-status','v70-output'):
        assert f'id="{key}"' in h
        assert key in js
    assert '/static/cash-unified-v70.js' in h
    assert 'ap64AuthorizedFetch' in js
    assert 'fetch(' not in js.replace('ap64AuthorizedFetch(', '')


def test_insider_event_requires_dated_filing_reference_and_excludes_offmarket():
    p={'symbol':'RELIANCE','source_reference':'TEST-FILING-ONLY','published_at':'2026-10-01T07:00:00Z',
       'filer_category':'PROMOTER','acquisition_mode':'OPEN_MARKET_PURCHASE','transaction_side':'BUY',
       'value_cr':3,'paid_up_capital_pct':.2}
    d=u.insider_event_scenario(p)
    assert d['heuristic_candidate'] and not d['source_verified_by_exchange'] and d['not_an_executable_signal']
    assert not u.insider_event_scenario({**p,'acquisition_mode':'PLEDGE'})['heuristic_candidate']
    assert not u.insider_event_scenario({**p,'transaction_side':'SELL'})['heuristic_candidate']
    with pytest.raises(ValueError):u.insider_event_scenario({**p,'source_reference':''})
    with pytest.raises(ValueError):u.insider_event_scenario({**p,'published_at':'2099-01-01T07:00:00Z'})


def test_concall_scenario_needs_six_observed_quarters_and_source():
    p={'symbol':'RELIANCE','source_reference':'TEST-PREVIOUS-REPORTS',
       'latest_published_at':'2026-10-01T07:00:00Z',
       'guidance_growth_pct':[10,10,10,10,10,10],
       'actual_growth_pct':[11,12,9,13,10,14]}
    d=u.concall_scenario(p)
    assert d['quarters']==6 and d['hit_rate_pct']>50 and d['future_growth_probability'] is None
    assert not d['source_verified_by_exchange']
    with pytest.raises(ValueError):u.concall_scenario({**p,'actual_growth_pct':[11]*5})
    with pytest.raises(ValueError):u.concall_scenario({**p,'guidance_growth_pct':[10,10,float('nan'),10,10,10]})


def test_added_endpoint_auth_and_measured_readiness(client):
    assert client.post('/api/equity/unified/insider-event',json={}).status_code==401
    r=client.get('/api/equity/unified/status',headers=AUTH)
    assert r.status_code==200,r.text
    checks=r.json()['readiness_checks']; assert len(checks)>=14
    assert checks['real_broker_order_execution']=='PERMANENTLY_DISABLED'
    assert checks['exchange_depth_matching']=='NOT_IMPLEMENTED_SCENARIO_ONLY'
    assert not all(v=='ACTIVE' for v in checks.values())
    assert client.post('/api/equity/unified/concall-credibility',json={'symbol':'TEST'},headers=AUTH).status_code==422


def test_legacy_unified_insecure_path_never_imported():
    root=Path(api.ROOT)
    assert 'equity_cash_pro' not in (root/'cash_unified_v70.py').read_text(encoding='utf-8')
    assert 'direct_loopback_ok' not in (root/'api.py').read_text(encoding='utf-8')
    assert 'seed_reference_fundamentals' not in (root/'cash_unified_v70.py').read_text(encoding='utf-8')
    assert 'execute_instant_paper_trade' not in (root/'cash_unified_v70.py').read_text(encoding='utf-8')
    assert not (root/'output/operator_token.txt').is_file() or root.joinpath('output/operator_token.txt').read_text(encoding='utf-8').strip()==api._ADMIN_TOKEN
