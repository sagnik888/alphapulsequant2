"""Release merger regression checks: old Unified Master functions must not disappear.

Market-data fixtures in other modules remain controlled test records, not live prices.
"""
from pathlib import Path
import sqlite3
from fastapi.testclient import TestClient
import api

ROOT=Path(__file__).resolve().parents[1]
TOKEN={'X-AlphaPulse-Token':api._ADMIN_TOKEN}


def test_unified_cash_pro_source_and_legacy_integration_tests_retained():
    from swingscreener import equity_cash_pro as ecp
    for func in ('ensure_p0_p3_tables','compute_intrinsic_dcf_and_reverse_dcf',
                 'compute_cash_contract_note','record_and_query_bitemporal_filing',
                 'compute_full_paper_portfolio_dashboard','compute_exact_daily_dsr',
                 'compute_wilson_lcb_kelly_sizer','evaluate_five_equity_cash_tracks'):
        assert callable(getattr(ecp,func,None)),func
    for name in ('test_v670_equity_cash_pro.py','test_v690_unified_hybrid_complete.py',
                 'test_v695_strategy_screener_audit_fixes.py',
                 'test_v720_audit_c01_to_c16_and_chart_action_verdict.py',
                 'test_v7214_unified_master_integration.py',
                 'test_v7215_end_to_end_audit_fixes.py'):
        assert (ROOT/'tests'/name).is_file(),name


def test_actual_historical_sqlite_cache_retained_but_not_claimed_live():
    p=ROOT/'haiku_market_cache.sqlite3'
    assert p.is_file() and p.stat().st_size>1_000_000
    with sqlite3.connect(f'file:{p}?mode=ro',uri=True) as db:
        n=db.execute('select count(*) from bars').fetchone()[0]
        last=db.execute('select max(time) from bars').fetchone()[0]
    assert n>=38_000 and last is not None


def test_full_cash_routes_and_safety_preserved():
    urls={r.path for r in api.app.routes}
    mandatory={
        '/api/equity_cash/forensics/analyze','/api/equity_cash/valuation/dcf',
        '/api/equity_cash/costs/contract_note','/api/equity_cash/paper/portfolio',
        '/api/equity_cash/paper/reconcile_multi_source',
        '/api/equity_cash/surveillance/mwpl_audit',
        '/api/equity_cash/bitemporal/filing','/api/equity_cash/tax/ledger',
        '/api/equity_cash/counterfactual/ledger',
        '/api/equity_cash/oms/sebi_algo_gate','/api/equity_cash/oms/fault_suite',
        '/api/equity_cash/tracks','/api/equity_cash/institutional/status_14panel',
        '/api/flows/status','/api/flows/refresh','/api/macro/analyze',
        '/api/macro/refresh','/api/data-source/diagnostics',
        '/api/health','/api/safety','/pro',
    }
    assert mandatory <= urls,sorted(mandatory-urls)
    with TestClient(api.app) as c:
        health=c.get('/api/health');assert health.status_code==200
        assert health.json()['release_build']=='7.2.30-integrity-research-hybrid'
        safety=c.get('/api/safety').json()
        assert safety['live_order_execution_enabled'] is False
        assert safety['operator_token_required'] is True
        assert c.post('/api/portfolio/convert',headers=TOKEN,json={}).status_code==423


def test_cash_mutation_auth_and_broker_origin_gates():
    with TestClient(api.app) as c:
        path='/api/equity_cash/fundamentals/seed_reference'
        assert c.post(path).status_code==401
        assert c.post(path,headers={'Origin':'https://untrusted.example',**TOKEN}).status_code==403
        response=c.post(path,headers=TOKEN)
        assert response.status_code==200,response.text[:250]
        assert c.get('/api/equity_cash/paper/portfolio').status_code==401
        assert c.get('/api/equity_cash/paper/portfolio',headers=TOKEN).status_code==200


def test_macro_observed_shocks_rejected_instead_of_server_error():
    with TestClient(api.app) as c:
        assert c.get('/api/macro/analyze?scenario=live&crude_chg_pct=8').status_code==422
        assert c.post('/api/macro/analyze',headers=TOKEN,json={'scenario':'live','crude_chg_pct':8}).status_code==422
        resp=c.get('/api/macro/analyze?scenario=crude_spike')
        assert resp.status_code==200
        data=resp.json()
        assert len(data['sub_industries'])==28
        assert data['market_data_verified'] is False


def test_diagnostics_no_credentials_or_network_required():
    with TestClient(api.app) as c:
        r=c.get('/api/data-source/diagnostics')
        assert r.status_code==200
        d=r.json()
        assert d['read_only'] and d['does_not_fetch_provider_data']
        assert 'factor_coverage' not in d['flows']
        assert 'factors' in d['macro']
        assert 'market_source_verified' in d['flows']
        text=r.text.lower()
        assert 'bearer ' not in text and 'x-alphapulse-token' not in text


def test_frontend_unified_controls_plus_macro_flows_visibility():
    h=(ROOT/'webapp/index.html').read_text(encoding='utf-8')
    js=(ROOT/'static/hybrid-ui.js').read_text(encoding='utf-8')
    for key in ('ap67-seed-fundamentals-btn','data-preset="horizon_intraday"',
                'data-preset="horizon_swing"','data-preset="horizon_positional"',
                'data-preset="horizon_multibagger"','scoreAndPlanStock',
                'openTvSearchModal','trackMacroRefreshToCompletion',
                'trackFlowRefreshToCompletion','market_retrieval_succeeded',
                'market_cache_source_verified','flowTextEscape'):
        assert key in h,key
    assert h.count('href="/api/data-source/diagnostics"')>=2
    assert '/api/equity_cash/' in js and 'window.ap64AuthorizedFetch' in js
