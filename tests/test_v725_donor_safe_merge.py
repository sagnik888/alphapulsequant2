"""v7.2.12 donor research integration: synthetic *test fixtures*, not real market evidence."""
from datetime import datetime,timedelta,timezone
from pathlib import Path
import json
import math
import numpy as np
import pytest

import cash_v725_research as m

ROOT=Path(__file__).resolve().parents[1]
UTC=timezone.utc

def _fin():
    p={'revenue':100,'receivables':10,'gross_profit':45,'current_assets':30,'ppe':35,
       'total_assets':100,'depreciation':3,'sga':10,'net_income':8,'cfo':12,'total_debt':20,
       'long_term_debt':15,'current_liabilities':15,'shares_out':10,
       'period_end':'2024-03-31T00:00:00+00:00','published_at':'2024-06-01T00:00:00+00:00',
       'beginning_total_assets':90}
    c={**p,'revenue':114,'gross_profit':55,'total_assets':110,'net_income':15,'cfo':17,
       'shares_out':10,'period_end':'2025-03-31T00:00:00+00:00',
       'published_at':'2025-06-01T00:00:00+00:00'}
    return {'sector':'Information Technology','source_document':'EXCHANGE_FILING_2025_001',
            'asof':'2025-06-15T00:00:00+00:00','current':c,'previous':p}


def test_forensics_computes_real_ratio_formula_and_fscore():
    p=_fin(); result=m.evaluate('forensic-financials',p)
    assert result['status']=='COMPUTED' and 0<=result['piotroski_f_score']<=9
    assert len(result['piotroski_signals'])==9
    assert result['piotroski_signals']['cfo_over_assets_gt_roa']==1
    assert math.isfinite(result['beneish_m_score']) and result['release_certified'] is False


def test_forensic_sector_missing_input_and_late_publication_abstain():
    for sector in ('Banking','NBFC Lending','Life Insurance','REIT'):
        p=_fin();p['sector']=sector
        with pytest.raises(ValueError):m.forensic_scenario(p)
    p=_fin();p['current'].pop('receivables')
    with pytest.raises(ValueError,match='receivables'):m.forensic_scenario(p)
    p=_fin();p['current']['published_at']='2025-07-01T00:00:00+00:00'
    with pytest.raises(ValueError,match='as-of'):m.forensic_scenario(p)
    p=_fin();p['previous']['receivables']=0
    with pytest.raises(ValueError):m.forensic_scenario(p)


def test_forward_dcf_and_valuation_assumption_sensitivity():
    p={'sector':'IT Services','source_document':'Annual report 2025','valuation_asof':'2025-07-01T00:00:00Z',
       'fcff_available_at':'2025-06-10T00:00:00Z','fcff_cr':100,'shares_cr':10,
       'net_debt_cr':20,'wacc_pct':12,'growth_pct':10,'terminal_growth_pct':4}
    r=m.forward_dcf_scenario(p)
    assert r['status']=='COMPUTED' and r['intrinsic_per_share_scenario']>0
    assert len(r['sensitivity'])==3 and r['release_certified'] is False
    p2=dict(p,wacc_pct=15)
    assert m.forward_dcf_scenario(p2)['intrinsic_per_share_scenario']<r['intrinsic_per_share_scenario']
    for bad in [dict(p,fcff_available_at='2025-08-01T00:00:00Z'),dict(p,wacc_pct=5,terminal_growth_pct=4),dict(p,sector='BANKING')]:
        with pytest.raises(ValueError):m.forward_dcf_scenario(bad)


def test_tax_scenario_no_ledger_guessing_and_no_hidden_tax_rate():
    p=dict(stcg_net_inr=1000,ltcg_net_inr=200000,intraday_net_inr=-1000,dividends_inr=2000,
           stcg_tax_pct=20,ltcg_tax_pct=12.5,speculative_tax_pct=30,dividend_tax_pct=30,
           ltcg_exemption_inr=125000,tax_year=2026,assumption_source='USER_DECLARED_SCENARIO_V1')
    d=m.annual_tax_scenario(p)
    assert d['estimated_tax_inr']['stcg']==200
    assert d['estimated_tax_inr']['ltcg']==9375
    assert d['estimated_tax_inr']['intraday']==0
    assert d['unnetted_losses_inr']['intraday_net_inr']==1000
    assert d['does_not_reclassify_fifo_holding_periods'] is True
    with pytest.raises(ValueError):m.annual_tax_scenario({k:v for k,v in p.items() if k!='ltcg_tax_pct'})
    with pytest.raises(ValueError):m.annual_tax_scenario(dict(p,stcg_tax_pct=-1))


def test_stressed_pca_true_index_stress_window_and_no_invented_matrix():
    n=100
    ts=[(datetime(2025,1,1,tzinfo=UTC)+timedelta(days=i)).isoformat() for i in range(n)]
    mat=[[math.sin(i*.21)*.01+math.cos(i*.53)*.002,math.cos(i*.14)*.012+math.sin(i*.31)*.002] for i in range(n)]
    bm=[-.07 if i%10==0 else .002 for i in range(n)]
    p=dict(returns_matrix=mat,nifty_daily_returns=bm,dates=ts)
    r=m.stressed_pca_scenario(p)
    assert r['n_days']==100 and r['stress_days']==10
    assert 1<=r['effective_pca_bets']<=2.00001
    with pytest.raises(ValueError):m.stressed_pca_scenario({**p,'nifty_daily_returns':[]})
    bad=list(ts);bad[-1]=bad[-2]
    with pytest.raises(ValueError):m.stressed_pca_scenario({**p,'dates':bad})
    with pytest.raises(ValueError):m.stressed_pca_scenario({})
    with pytest.raises(ValueError,match='100..3000'):
        m.stressed_pca_scenario({**p,'returns_matrix':mat[:60],
                                 'nifty_daily_returns':bm[:60],'dates':ts[:60]})


def test_chronological_oof_calibration_unseen_holdout_only():
    n=120
    times=[(datetime(2025,1,1,tzinfo=UTC)+timedelta(days=i)).isoformat() for i in range(n)]
    probs=[.1+.8*((i*17)%100)/100 for i in range(n)]
    ys=[int((i*23)%100<probs[i]*100) for i in range(n)]
    p=dict(oof_probabilities=probs,observed_labels=ys,signal_times=times,
           outcome_available_at=[(datetime.fromisoformat(t)+timedelta(hours=12)).isoformat() for t in times],
           evaluation_asof=(datetime.fromisoformat(times[-1])+timedelta(days=5)).isoformat())
    r=m.oof_calibration_scenario(p)
    assert r['fit_count']==84 and r['untouched_holdout_count']==36
    assert r['chronological_no_overlap'] and not r['probabilistic_edge_certified']
    ys2=ys.copy();ys2[-1]=1-ys2[-1]
    r2=m.oof_calibration_scenario({**p,'observed_labels':ys2})
    assert r2['calibrated_holdout_probabilities']==r['calibrated_holdout_probabilities']
    with pytest.raises(ValueError):m.oof_calibration_scenario({**p,'oof_probabilities':[.5]*10})
    with pytest.raises(ValueError):m.oof_calibration_scenario({**p,'signal_times':[times[0]]*n})


def test_endpoint_operator_auth_and_stateless_paper_account():
    from fastapi.testclient import TestClient
    import api
    client=TestClient(api.app)
    p={'stcg_net_inr':1000,'ltcg_net_inr':1000,'intraday_net_inr':0,'dividends_inr':0,
       'stcg_tax_pct':20,'ltcg_tax_pct':12.5,'speculative_tax_pct':30,'dividend_tax_pct':30,
       'ltcg_exemption_inr':0,'tax_year':2026,'assumption_source':'USER_DECLARED_SCENARIO_V1'}
    assert client.post('/api/equity/v725/annual-tax',json=p).status_code==401
    assert client.get('/api/equity/v725/status').status_code==401
    tok={'x-alphapulse-token':api._ADMIN_TOKEN}
    before=client.get('/api/cash/overview',headers=tok)
    r=client.post('/api/equity/v725/annual-tax',headers=tok,json=p)
    assert r.status_code==200 and r.json()['status']=='SCENARIO_ONLY'
    after=client.get('/api/cash/overview',headers=tok)
    assert before.status_code==200 and before.json()==after.json()
    assert client.post('/api/equity/v725/paper-trade',headers=tok,json={}).status_code==404
    assert client.post('/api/equity/v725/forward-dcf',headers=tok,json={}).status_code==422
    readiness=client.get('/api/equity/v725/status',headers=tok)
    assert readiness.status_code==200 and len(readiness.json()['methods'])==5


def test_single_terminal_wired_and_no_donor_risk_modules():
    html=(ROOT/'webapp/index.html').read_text(encoding='utf-8')
    js=(ROOT/'static/cash-v725-research.js').read_text(encoding='utf-8')
    api_src=(ROOT/'api.py').read_text(encoding='utf-8')
    for ref in ('v725-evaluate','v725-method','v725-json','v725-output','cash-v725-research.js'):
        assert ref in html
    assert 'ap64AuthorizedFetch' in js and '/api/equity/v728/' in js
    assert 'import cash_v725_research as cv725' in api_src
    assert 'equity_cash_pro' not in (ROOT/'cash_v725_research.py').read_text(encoding='utf-8')
    assert 'seed_reference_fundamentals' not in (ROOT/'cash_v725_research.py').read_text(encoding='utf-8')
