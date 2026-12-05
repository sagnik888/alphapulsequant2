"""v7.2.30 Unified Master Hybrid regression suite verifying all bug & gap fixes end-to-end."""
from __future__ import annotations
from pathlib import Path
from types import SimpleNamespace
import pandas as pd
import numpy as np
from fastapi.testclient import TestClient
import api
import cash_fee_schedule as cash_fees
from swingscreener import data as market_data
from swingscreener.costs import CostModel

ROOT = Path(__file__).resolve().parent.parent


def test_v7230_frontend_filter_gate_shows_all_3226_mapped_stocks():
    html = (ROOT / "webapp" / "index.html").read_text(encoding="utf-8")
    assert "if (STATE.hideUnresolved && !s.isTradable) return false;" in html
    assert "!(s.turnoverCr >= 2.0) || /REFERENCE_CATALOG_ONLY" not in html


def test_v7230_pro_unified_js_bootstraps_signals_when_scan_empty():
    js = (ROOT / "static" / "pro-unified.js").read_text(encoding="utf-8")
    assert "api('/api/result/scan')" in js
    assert "api('/api/result?auto_bootstrap=true')" in js


def test_v7230_readonly_post_tv_analyze_and_pine_scan_succeed_without_operator_token():
    with TestClient(api.app) as c:
        r_ana = c.post("/api/tv/analyze", json={"symbol": "RELIANCE", "tf": "1D", "pine_code": ""})
        assert r_ana.status_code == 200, r_ana.text
        d_ana = r_ana.json()
        assert d_ana["symbol"] == "RELIANCE"
        assert d_ana["timeframe"] == "1D"
        assert len(d_ana["bars"]) > 50

        r_pine = c.post("/api/tv/pine/scan", json={"symbol": "RELIANCE", "timeframe": "15m", "pine_code": "", "mode": "universe", "limit": 25})
        assert r_pine.status_code == 200, r_pine.text
        assert r_pine.json()["status"] == "ok"

        # Untrusted cross-origin requests are still hard-blocked with 403
        assert c.post("/api/tv/analyze", json={}, headers={"Origin": "https://evil.example"}).status_code == 403
        assert c.post("/api/tv/pine/scan", json={}, headers={"Origin": "https://evil.example"}).status_code == 403


def test_v7230_timeframe_case_normalization_and_invalid_rejection():
    with TestClient(api.app) as c:
        for tf_in, tf_expected in [("1d", "1D"), ("1w", "1W"), ("15M", "15m"), ("30M", "30m")]:
            r = c.get(f"/api/tv/analyze?symbol=RELIANCE&tf={tf_in}")
            assert r.status_code == 200, (tf_in, r.text)
            assert r.json()["timeframe"] == tf_expected
        assert c.get("/api/tv/analyze?symbol=RELIANCE&tf=2.3SECONDS").status_code == 422


def test_v7230_screener_summary_and_stocks_endpoints_expose_full_3226_universe():
    with TestClient(api.app) as c:
        for url in ("/api/screener/summary", "/api/stocks"):
            r = c.get(url)
            assert r.status_code == 200, r.text
            d = r.json()
            assert d["ok"] is True
            assert d["total_universe"] == 3226
            assert len(d["rows"]) == 3226
            assert d["priced_count"] >= 5


def test_v7230_index_fallbacks_yahoo_v8_upstox_and_angelone(monkeypatch):
    idx_dates = pd.bdate_range("2026-10-01", periods=10)
    sample_df = pd.DataFrame({
        "open": np.linspace(24000.0, 24500.0, 10),
        "high": np.linspace(24100.0, 24600.0, 10),
        "low": np.linspace(23900.0, 24400.0, 10),
        "close": np.linspace(24050.0, 24550.0, 10),
        "volume": np.full(10, 100000.0),
    }, index=idx_dates)

    # 1. YahooProvider.fetch_index falls back to _download_v8_single when batch _download returns empty
    yp = market_data.YahooProvider(SimpleNamespace(api_utilization=0.925, chunk_size=50))
    monkeypatch.setattr(yp, "_download", lambda tickers, start, end: pd.DataFrame())
    monkeypatch.setattr(yp, "_download_v8_single", lambda ticker, start, end, interval="1d": sample_df if ticker == "^NSEI" else pd.DataFrame())
    got_yf = yp.fetch_index("^NSEI", "2026-10-01", "2026-11-10")
    assert got_yf is not None and len(got_yf) == 10

    # 2. UpstoxProvider.fetch_index maps ^NSEI -> NSE_INDEX%7CNifty%2050
    up = market_data.UpstoxProvider(SimpleNamespace(api_utilization=0.925))
    monkeypatch.setenv("UPSTOX_ACCESS_TOKEN", "test-token")
    seen_up = []
    def fake_up_get(key, unit, interval, to_d, from_d):
        seen_up.append(key)
        return [["2026-11-10T00:00:00+05:30", 24100.0, 24250.0, 24050.0, 24200.0, 1000.0]]
    monkeypatch.setattr(up, "_get", fake_up_get)
    got_up = up.fetch_index("^NSEI", "2026-10-01", "2026-11-11")
    assert got_up is not None and len(got_up) == 1
    assert seen_up == ["NSE_INDEX%7CNifty%2050"]

    # 3. AngelOneProvider.fetch_index maps ^NSEI -> token 99926000
    ap = market_data.AngelOneProvider(SimpleNamespace(api_utilization=0.925))
    monkeypatch.setattr(ap, "_login", lambda: None)
    ap.native_broker = SimpleNamespace(
        historical=lambda exch, tok, iv, frm, to: [["2026-11-10T09:15:00+05:30", 24100.0, 24250.0, 24050.0, 24200.0, 1000.0]] if (exch, tok, iv) == ("NSE", "99926000", "ONE_DAY") else []
    )
    got_ao = ap.fetch_index("^NSEI", "2026-10-01", "2026-11-11")
    assert got_ao is not None and len(got_ao) == 1


def test_v7230_start_bat_escaped_ampersand_and_release_manifest_verified():
    from tools import verify_release_manifest as vrm
    from tools import windows_preflight as wp

    bat = (ROOT / "start.bat").read_text(encoding="utf-8")
    for line in bat.splitlines():
        s = line.strip()
        if s.lower().startswith("echo "):
            # Every & in an unquoted echo command must be escaped as ^&
            idx = s.find("&")
            while idx != -1:
                assert idx > 0 and s[idx - 1] == "^", f"Unescaped & in start.bat line: {line}"
                idx = s.find("&", idx + 1)

    res = vrm.verify()
    assert res["ok"] is True
    assert res["unlisted_files"] == 0
    assert res["verified_files"] == res["listed_files"]

    pre = wp.run_preflight(ROOT, verify_manifest=True, check_port=False)
    assert pre["checks"]["immutable_release_manifest"]["ok"] is True
    assert "RELEASE_INTEGRITY_FAILURE" not in pre["warnings"]


def test_v7230_release_identities_are_consistent():
    with TestClient(api.app) as c:
        assert c.get('/api/health').json()['version'] == '7.2.30-cash-equity-pro'
        assert c.get('/api/safety').json()['version'] == '7.2.30'
        assert c.get('/openapi.json').json()['info']['version'] == '7.2.30'
    assert 'AlphaPulse Quant 7.2.30' in (ROOT / 'webapp' / 'index.html').read_text(encoding='utf-8')
    assert (ROOT / 'static' / 'hybrid_v730.js').is_file()


def test_v7230_backtest_and_paper_share_one_delivery_cost_schedule():
    model = CostModel()
    for side in ('buy', 'sell'):
        expected = cash_fees.calculate_leg(side.upper(), 1, 100_000.0, product='DELIVERY', exchange='NSE')
        assert model.fees(100_000.0, side) == expected['total']
        assert expected['schedule_effective_from'] == cash_fees.EFFECTIVE_FROM
        assert expected['contract_note_reconciled'] is False


def test_v7230_stale_or_unauthenticated_scan_is_research_only():
    with TestClient(api.app) as c:
        payload = c.get('/api/result?auto_bootstrap=true').json()['result']
    assert payload['current_scan_claims_allowed'] is False
    assert payload['current_scan_claim_status'] == 'RESEARCH_ONLY_FRESH_AUTHENTICATED_PRICE_COVERAGE_INCOMPLETE'
    assert payload['fresh_authenticated_price_coverage']['all_scanned_symbols_covered'] is False
    assert all(row['actionVerdict'] == 'RESEARCH_ONLY' for row in payload['rows'])


def test_v7230_profitability_requires_complete_evidence_and_never_certifies():
    headers = {'X-AlphaPulse-Token': api._ADMIN_TOKEN}
    with TestClient(api.app) as c:
        missing = c.post('/api/equity/quant/profitability-readiness', headers=headers, json={'evidence': {}})
        assert missing.status_code == 200
        assert missing.json()['status'] == 'EVIDENCE_INCOMPLETE'
        assert missing.json()['profitability_validated'] is False
        evidence = {
            'point_in_time_data': {'source_authenticated': True, 'corporate_actions_adjusted': True, 'as_of_timestamp_enforced': True},
            'purged_walkforward': {'computed': True, 'embargo_applied': True, 'holdout_sealed': True, 'outcomes_source_authenticated': True},
            'selection_correction': {'method': 'SPA', 'passed': True, 'variants_tested': 2},
            'stressed_execution': {'broker_contract_note_reconciled': True, 'net_positive_after_stress': True, 'cost_stress_bps': 25, 'slippage_stress_bps': 15},
            'portfolio_nav': {'cash_reconciled': True, 'all_positions_marked': True, 'corporate_actions_reconciled': True},
            'shadow_paper': {'contract_notes_reconciled': True, 'no_unresolved_positions': True, 'elapsed_days': 180, 'closed_fills': 100},
        }
        complete = c.post('/api/equity/quant/profitability-readiness', headers=headers, json={'evidence': evidence})
    assert complete.status_code == 200
    assert complete.json()['status'] == 'EVIDENCE_COMPLETE_INDEPENDENT_REVIEW_REQUIRED'
    assert complete.json()['profitability_validated'] is False
    assert complete.json()['live_execution_authorized'] is False
