"""v7.2.12 independent negative-path checks. ARTIFICIAL fixtures, not market alpha."""
import copy
from datetime import datetime, timezone, timedelta
import pytest
import cash_v725_research as m


def financial_case():
    prev=dict(revenue=100,receivables=10,gross_profit=45,current_assets=30,
              ppe=35,total_assets=100,depreciation=3,sga=10,net_income=8,
              cfo=12,total_debt=20,long_term_debt=15,current_liabilities=15,
              shares_out=10,beginning_total_assets=90,
              period_end='2024-03-31T00:00:00Z',published_at='2024-07-01T00:00:00Z')
    cur={**prev,'revenue':110,'gross_profit':50,'total_assets':110,
         'current_assets':35,'period_end':'2025-03-31T00:00:00Z',
         'published_at':'2025-07-01T00:00:00Z'}
    return dict(sector='Information Technology',source_document='Annual filing declared by operator',
                asof='2025-07-02T00:00:00Z',current=cur,previous=prev)


def dcf_case():
    return dict(sector='Information Technology',source_document='Annual filing declared by operator',
                valuation_asof='2025-07-02T00:00:00Z',fcff_available_at='2025-07-01T00:00:00Z',
                fcff_cr=120,shares_cr=12,net_debt_cr=20,wacc_pct=12,
                growth_pct=10,terminal_growth_pct=4)


@pytest.mark.parametrize('sector',[
    'Financial Services','Credit Services','Capital Markets','Stock Brokerage',
    'Asset Management','Mutual Funds','Securities Broking','Wealth Management',
    'Housing Finance','Microfinance','NBFC','Lending','Banking','Commercial Banks',
    'Insurance','Payment Banks','Mortgage Finance','Stock Exchange',
    'Investment Company','REIT','InvIT','Other','Unclassified',
])
def test_industrial_models_reject_financial_or_unknown(sector):
    f=financial_case();f['sector']=sector
    d=dcf_case();d['sector']=sector
    with pytest.raises(ValueError):m.forensic_scenario(f)
    with pytest.raises(ValueError):m.forward_dcf_scenario(d)


def test_false_financial_issuer_classification_even_if_sector_looks_tech():
    f=financial_case();f['issuer_type']='Credit Services'
    with pytest.raises(ValueError):m.forensic_scenario(f)
    d=dcf_case();d['issuer_type']='Investment Banking'
    with pytest.raises(ValueError):m.forward_dcf_scenario(d)


@pytest.mark.parametrize('good_sector',['IT Services','Automobiles','Pharmaceuticals','Consumer Goods','Industrials'])
def test_industrial_sector_works_without_claiming_verification(good_sector):
    f=financial_case();f['sector']=good_sector
    d=dcf_case();d['sector']=good_sector
    a=m.forensic_scenario(f)
    b=m.forward_dcf_scenario(d)
    assert a['status']=='COMPUTED' and a['issuer_classification_verified'] is False
    assert b['status']=='COMPUTED' and b['issuer_classification_verified'] is False


def test_forensic_does_not_modify_user_payload():
    f=financial_case();before=copy.deepcopy(f)
    result=m.forensic_scenario(f)
    assert result['status']=='COMPUTED' and f==before
    assert type(f['current']['total_assets']) is int


def test_nonadjacent_fiscal_comparatives_fail_closed():
    f=financial_case();f['previous']['period_end']='2022-03-31T00:00:00Z'
    with pytest.raises(ValueError,match='adjacent annual'):m.forensic_scenario(f)


@pytest.mark.parametrize('field,value',[
    ('long_term_debt',-1),('long_term_debt',50),('receivables',31),
    ('current_assets',120),('total_assets',20),
])
def test_incompatible_financial_units_fail(field,value):
    f=financial_case();f['previous'][field]=value
    with pytest.raises(ValueError):m.forensic_scenario(f)


def oof_case(n=120):
    base=datetime(2025,1,1,tzinfo=timezone.utc)
    dates=[base+timedelta(days=i) for i in range(n)]
    probs=[.1+.8*((i*17)%100)/100 for i in range(n)]
    labels=[int((i*23)%100<probs[i]*100) for i in range(n)]
    return dict(oof_probabilities=probs,observed_labels=labels,
                signal_times=[t.isoformat() for t in dates],
                outcome_available_at=[(t+timedelta(hours=12)).isoformat() for t in dates],
                evaluation_asof=(dates[-1]+timedelta(days=4)).isoformat())


def test_oof_rejects_missing_label_resolution_not_guess_from_signal_date():
    p=oof_case();p.pop('outcome_available_at')
    with pytest.raises(ValueError,match='outcome_available_at'):m.oof_calibration_scenario(p)


def test_oof_late_fit_label_is_purged_before_holdout():
    p=oof_case();train_end=int(120*.7)
    p['outcome_available_at'][2]=p['signal_times'][train_end+5]
    p['outcome_available_at'][4]=p['signal_times'][train_end+6]
    r=m.oof_calibration_scenario(p)
    assert r['purged_overlap_count']==2 and r['fit_count']==train_end-2
    assert r['latest_fit_label_available_at'] < r['holdout_start_time']
    assert r['user_asserted_oof_not_verified'] is True


def test_oof_embargo_purges_near_holdout_fit_rows():
    p=oof_case()
    p['embargo_minutes']=3*24*60
    r=m.oof_calibration_scenario(p)
    assert r['purged_overlap_count']==3
    assert r['embargo_minutes']==4320


def test_oof_huge_embargo_rejects_insufficient_fit():
    p=oof_case();p['embargo_minutes']=90*24*60
    with pytest.raises(ValueError,match='Too few'):m.oof_calibration_scenario(p)


def test_oof_unavailable_holdout_label_rejected_at_evaluation_asof():
    p=oof_case();p['outcome_available_at'][-1]=(datetime(2030,1,1,tzinfo=timezone.utc)).isoformat()
    with pytest.raises(ValueError,match='unavailable'):m.oof_calibration_scenario(p)


def test_oof_future_outcome_before_signal_rejected():
    p=oof_case();p['outcome_available_at'][7]=p['signal_times'][6]
    with pytest.raises(ValueError,match='before its signal'):m.oof_calibration_scenario(p)


def test_oof_observed_holdout_labels_cannot_rewrite_calibration():
    p=oof_case();a=m.oof_calibration_scenario(p)
    p['observed_labels'][-1]^=1
    b=m.oof_calibration_scenario(p)
    assert a['calibrated_holdout_probabilities']==b['calibrated_holdout_probabilities']


def test_api_authorization_new_alias_financial_and_oof_negative_paths():
    import api
    from fastapi.testclient import TestClient
    client=TestClient(api.app)
    assert client.get('/api/equity/v726/status').status_code==401
    assert client.post('/api/equity/v726/forward-dcf',json=dcf_case()).status_code==401
    auth={'X-AlphaPulse-Token':api._ADMIN_TOKEN}
    r=client.get('/api/equity/v726/status',headers=auth)
    assert r.status_code==200 and r.json()['oof_label_available_timestamps_required']
    assert r.json()['release_version']=='7.2.30'
    assert client.get('/api/equity/v725/status',headers=auth).status_code==200
    bad=dcf_case();bad['sector']='Financial Services'
    assert client.post('/api/equity/v726/forward-dcf',headers=auth,json=bad).status_code==422
    assert client.post('/api/equity/v726/oof-calibration',headers=auth,json=oof_case()).status_code==200
    # Same endpoint must not expose a path to place paper or live orders.
    assert client.post('/api/equity/v726/live-trade',headers=auth,json={}).status_code==404


def test_no_paper_fill_on_untrusted_stale_or_future_ticks():
    import api
    from datetime import datetime,timezone,timedelta
    clock=datetime(2026,11,12,9,30,tzinfo=timezone.utc)
    def tick(ts,received,auth=True):
        return {'_trusted_feed':auth,'exchangeType':1,'token':'2885','price':100.0,
                'timestamp':ts.isoformat(),'_received_utc':received.isoformat()}
    assert api._fresh_authenticated_cash_ticks([tick(clock,clock,False)],clock)=={}
    assert api._fresh_authenticated_cash_ticks([tick(clock-timedelta(seconds=60),clock)],clock)=={}
    assert api._fresh_authenticated_cash_ticks([tick(clock+timedelta(seconds=1),clock)],clock)=={}
    assert api._fresh_authenticated_cash_ticks([tick(clock,clock+timedelta(seconds=1))],clock)=={}
    assert api._fresh_authenticated_cash_ticks([tick(clock,clock)],clock).get('RELIANCE') is not None
