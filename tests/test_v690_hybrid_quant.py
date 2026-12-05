"""Cash equity hybrid: numeric fixtures only, NOT historical Indian market evidence.
No fabricated observations enter the live quote cache or simulated order ledger.
"""
import math
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
import api
import cash_hybrid_quant as q

AUTH={'X-AlphaPulse-Token':api._ADMIN_TOKEN}


def test_dsr_keeps_units_and_finite_result():
    # Deterministic arithmetic-only test fixture, not an empirical trading strategy.
    r=[.001*math.sin(i*.4)+.0003 for i in range(80)]
    out=q.dsr(r,n_trials=25)
    assert out['status']=='COMPUTED'
    assert 0 <= out['dsr'] <= 1
    assert out['daily_unit_consistency'] is True
    assert out['sharpe_annualized']==pytest.approx(out['sharpe_daily']*math.sqrt(252),abs=.0002)
    assert out['release_certified'] is False


def test_dsr_rejects_fake_observations():
    for returns in ([0.01]*4,[0.1]*30+[float('nan')],[True]*31):
        with pytest.raises(ValueError): q.dsr(returns)
    assert q.dsr([.01]*50)['status']=='ZERO_VARIANCE'
    with pytest.raises(ValueError): q.dsr([.001*math.sin(i) for i in range(50)],n_trials=0)


def test_cscv_honest_noncalibrated_overfitting_measure():
    matrix=[[.01*math.sin(i*.2)+.004, .01*math.cos(i*.2)-.001, .008*math.sin(i*.8)] for i in range(80)]
    d=q.cscv_pbo(matrix,partitions=8)
    assert d['status']=='COMPUTED' and d['comparisons']==70
    assert 0 <= d['pbo'] <= 1
    assert not d['chronological_holdout_done'] and not d['release_certified']
    with pytest.raises(ValueError): q.cscv_pbo([[.1,.2],[.3,.4]]*30,partitions=5)


def test_cscv_rejects_placeholder_or_equal_strategies():
    m=[[.01,.01] for _ in range(80)]
    d=q.cscv_pbo(m)
    assert d['pbo'] is None
    with pytest.raises(ValueError):q.cscv_pbo([[.01,float('inf')]]*80)


def _bars(prices):
    return [{'open':v,'high':v*1.005,'low':v*.995,'close':v} for v in prices]


def test_triple_barrier_next_executable_open_not_lookahead():
    b=_bars([100,101,101,103,103,103])
    d=q.triple_barrier(b,[0],horizon=4,take_profit_pct=1,stop_loss_pct=1,round_trip_cost_pct=0)
    e=d['events'][0]
    assert e['entry_index']==1 and e['entry']==101
    assert e['reason']=='TARGET_GAP' and e['exit']==103 and e['exit_index']==3
    assert d['calibrated_probability'] is None


def test_triple_barrier_stop_first_on_intrabar_ambiguity():
    b=_bars([100,100,100,100,100])
    b[1]['high']=103;b[1]['low']=97
    d=q.triple_barrier(b,[0],horizon=2,take_profit_pct=2,stop_loss_pct=2,round_trip_cost_pct=0)
    e=d['events'][0]
    assert e['reason']=='AMBIGUOUS_STOP_FIRST' and e['ambiguous']
    assert e['net_r']==pytest.approx(-1)


def test_triple_barrier_open_gap_through_stop_is_not_stop_price():
    b=_bars([100,100,95,95,95])
    d=q.triple_barrier(b,[0],horizon=3,take_profit_pct=5,stop_loss_pct=2,round_trip_cost_pct=0)
    e=d['events'][0]
    assert e['reason']=='STOP_GAP' and e['exit']==95
    assert e['net_r'] < -2


def test_triple_barrier_inconsistent_ohlc_and_duplicates_fail():
    with pytest.raises(ValueError):q.triple_barrier([{'open':100,'high':99,'low':98,'close':100}]*5,[0])
    with pytest.raises(ValueError):q.triple_barrier(_bars([100]*5),[0,0])
    with pytest.raises(ValueError):q.triple_barrier(_bars([100]*5),[4])


def test_reverse_dcf_requires_external_assumptions_and_honest_bracket():
    args=dict(price=100,fcf_cr=100,shares_cr=10,net_debt_cr=0,discount_pct=12,terminal_growth_pct=4,years=5)
    d=q.reverse_dcf(**args)
    assert d['status'] in {'COMPUTED','OUTSIDE_GROWTH_BRACKET'}
    assert not d['source_verified'] and not d['release_certified']
    with pytest.raises(ValueError):q.reverse_dcf(**{**args,'terminal_growth_pct':11.9})
    with pytest.raises(ValueError):q.reverse_dcf(**{**args,'shares_cr':0})


def test_impact_never_authorizes_execution_or_defaults_fake_adv():
    d=q.liquidity_impact(order_value_inr=100000,adv60_inr=10000000,daily_vol_pct=2,
                         half_spread_bps=3)
    assert d['participation_pct_adv']==1
    assert not d['paper_fill_authorized']
    with pytest.raises(ValueError):q.liquidity_impact(order_value_inr=10,adv60_inr=0,daily_vol_pct=2,half_spread_bps=3)


@pytest.fixture
def client(tmp_path,monkeypatch):
    monkeypatch.setattr(api,'DB',tmp_path/'hybrid690.sqlite3')
    old=(api.hub.active,api.hub.broker,api.hub.last_ticks)
    api.hub.active=False;api.hub.last_ticks={}
    with TestClient(api.app) as c:
        try:yield c
        finally:api.hub.active,api.hub.broker,api.hub.last_ticks=old


def test_quant_status_is_actual_coverage_and_never_pass_by_declaration(client):
    assert client.get('/api/equity/quant/status').status_code==401
    r=client.get('/api/equity/quant/status',headers=AUTH)
    assert r.status_code==200,r.text
    d=r.json()
    assert d['release_build']=='7.2.30-integrity-research-hybrid'
    assert d['fresh_authenticated_cash_symbols']==0
    assert d['paper_fill_events']==0
    assert not d['trade_ready_all_reference_symbols']
    assert not d['live_broker_orders_enabled']
    assert d['quant_requires_user_supplied_daily_or_OHLC_data']


def test_quant_api_full_flow_preserves_cash_ledger(client):
    before=client.get('/api/cash/ledger',headers=AUTH).json()['entries']
    data={'daily_returns':[.001*math.sin(i*.4)+.0003 for i in range(80)],'n_trials':20}
    assert client.post('/api/equity/quant/dsr',json=data).status_code==401
    r=client.post('/api/equity/quant/dsr',headers=AUTH,json=data)
    assert r.status_code==200,r.text
    assert r.json()['status']=='COMPUTED'
    assert r.json()['release_certified'] is False
    after=client.get('/api/cash/ledger',headers=AUTH).json()['entries']
    assert before==after==[]
    assert client.get('/api/safety').json()['live_order_execution_enabled'] is False


def test_quant_api_all_methods_reject_missing_data(client):
    for route in ('dsr','pbo','triple-barrier','reverse-dcf','liquidity-impact'):
        r=client.post('/api/equity/quant/'+route,headers=AUTH,json={})
        assert r.status_code==422,(route,r.text)
    assert client.post('/api/equity/quant/fno',headers=AUTH,json={}).status_code==404


def test_quant_frontend_controls_all_wired_to_real_api(client):
    html=client.get('/pro').text
    js=client.get('/static/cash-hybrid-quant.js').text
    for id_ in ('cashhybrid-quant-panel','cashhybrid-method','cashhybrid-run',
                'cashhybrid-readiness','cashhybrid-payload','cashhybrid-output','cashhybrid-schema','cashhybrid-status'):
        assert 'id="'+id_+'"' in html
        assert "$('"+id_+"')" in js or id_=='cashhybrid-quant-panel'
    assert '/static/cash-hybrid-quant.js' in html
    assert "'equity/quant/'+method" in js
    assert 'equity/quant/status' in js
    assert 'NEVER become live paper-fill quotes' in html


def test_broker_routes_still_locked_and_release_identity_consistent(client):
    assert client.get('/api/safety').json()['release_build']=='7.2.30-integrity-research-hybrid'
    assert client.get('/api/health').json()['release_build']=='7.2.30-integrity-research-hybrid'
    assert client.get('/openapi.json').json()['info']['version']=='7.2.30'
    assert '7.2.30-integrity-research-hybrid' in (api.ROOT/'tools/open_when_ready.py').read_text(encoding='utf-8')
    assert client.post('/api/market/greeks',json={'name':'NIFTY','expirydate':'01JAN2027'},headers=AUTH).status_code==410


def test_wilson_risk_requires_net_payoff_and_is_only_ceiling():
    a=q.wilson_risk_ceiling(wins=45,trials=100,mean_win_r=2,mean_loss_r=1,cost_r=.1)
    assert a['status']=='SCENARIO_ONLY' and a['observed_win_fraction']==.45
    assert a['wilson_lcb_95']<.45
    assert not a['paper_order_authorized'] and 0<=a['risk_ceiling_pct_of_capital']<=.5
    with pytest.raises(ValueError):q.wilson_risk_ceiling(wins=7,trials=12,mean_win_r=2,mean_loss_r=1,cost_r=.1)
    with pytest.raises(ValueError):q.wilson_risk_ceiling(wins=45,trials=100,mean_win_r=.1,mean_loss_r=1,cost_r=.2)


def test_cusum_drift_needs_baseline_not_invented():
    d=q.cusum_drift([-.5]*12,baseline_mean_r=.5,baseline_std_r=1)
    assert d['status']=='DESCRIPTIVE_MONITOR' and d['sample_breached']
    assert d['OMS_permission_changed'] is False
    with pytest.raises(ValueError):q.cusum_drift([-.5]*12,baseline_mean_r=.5,baseline_std_r=0)
    with pytest.raises(ValueError):q.cusum_drift([-.5]*12,baseline_mean_r=.5,baseline_std_r=1,expected_hist=[.2,.8])


def test_independent_benchmark_computes_only_from_supplied_series():
    s=[.001]*30;b=[-.002]*30
    d=q.independent_benchmarks(strategy_daily_returns=s,benchmark_daily_returns={'real_input_index':b})
    assert d['strategy']['total_return_pct']>0
    assert d['benchmarks']['real_input_index']['total_return_pct']<0
    assert not d['source_and_date_alignment_verified_by_system']
    assert 'real_input_index' in d['benchmarks']
    with pytest.raises(ValueError):q.independent_benchmarks(strategy_daily_returns=s,benchmark_daily_returns={'idx':b[:-1]})


def test_all_eight_quant_api_methods_are_exposed_and_private(client):
    for path in ('wilson-risk','cusum-drift','independent-benchmarks'):
        assert client.post('/api/equity/quant/'+path,json={}).status_code==401
        assert client.post('/api/equity/quant/'+path,json={},headers=AUTH).status_code==422
    request={'wins':45,'trials':100,'mean_win_r':2,'mean_loss_r':1,'cost_r':.1}
    r=client.post('/api/equity/quant/wilson-risk',json=request,headers=AUTH)
    assert r.status_code==200 and not r.json()['paper_order_authorized']
    assert client.post('/api/equity/quant/independent-benchmarks',json={
        'strategy_daily_returns':[.001]*30,'benchmark_daily_returns':{'Nifty sample':[-.002]*30}},headers=AUTH).status_code==200
    html=client.get('/pro').text
    for name in ('wilson-risk','cusum-drift','independent-benchmarks'):
        assert 'value="'+name+'"' in html


def test_even_direct_broker_adapter_cannot_send_real_money_order(monkeypatch):
    from angel import Angel
    # Avoid network entirely: any live-write path must fail *before* HTTP.
    obj=Angel.__new__(Angel)
    for suffix in ('/rest/secure/angelbroking/order/v1/placeOrder',
                   '/rest/secure/angelbroking/order/v1/modifyOrder',
                   '/rest/secure/angelbroking/order/v1/cancelOrder',
                   '/rest/secure/angelbroking/portfolio/v1/convertPosition'):
        with pytest.raises(RuntimeError,match='LIVE_BROKER_MUTATION_PERMANENTLY_DISABLED'):
            obj._request(suffix,data={'symbol':'TEST'})
