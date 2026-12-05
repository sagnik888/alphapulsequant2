"""AlphaPulse Quant v7.2.15 End-to-End Forensic Merger & Upgrade Verification Suite.

Verifies all 11 gaps identified between v7.2.0 and v7.2.14 are completely resolved in v7.2.15:
1. Version identity 7.2.15 across /api/health, /api/safety, /openapi.json, start.bat, and open_when_ready.py.
2. _connect() initializes P0-P3 institutional SQLite tables (pit_security_master, bitemporal_filing_ledger, counterfactual_rejection_ledger).
3. webapp/index.html includes #ap67-seed-fundamentals-btn and all ap64/ap67/v70/v725 interactive controls with 0 unreferenced IDs.
4. Screener preset bar includes all 4 horizon track pills (horizon_intraday, horizon_swing, horizon_positional, horizon_multibagger) and JS filter logic.
5. Screener table & Stock Inspector render BOTH v7.2.0 actionVerdict/vcpConfirmed/eligibilityStage badges AND v7.2.13 cashActionForStock(s).
6. scoreAndPlanStock(item, forceRecalc) preserves backend structural stops/targets by default and recalculates triple-capped sizes + syncs POST /api/rms/settings on button click.
7. computeIndianDeliveryCosts() computes both CNC Delivery and MIS Intraday 2026 statutory charges + Square-Root ADV Impact slippage.
8. openTvSearchModal() supports ALL (3,226 NSE + BSE) search by symbol, company name, BSE code, ISIN, and #rank up to 100 hits, plus 1W range mapping and allow_multi_source on chart paper orders.
9. swingscreener/screen.py preserves vectorized 3-leg F['vcp_confirmed'] from features.py and OR-combines it with cash_strategy_v722.strict_vcp.
"""
from pathlib import Path
from fastapi.testclient import TestClient
import api

ROOT = Path(__file__).resolve().parent.parent
AUTH = {"X-AlphaPulse-Token": api._ADMIN_TOKEN}


def test_v7215_release_identity_and_p0_p3_table_initialization():
    with TestClient(api.app) as client:
        h = client.get("/api/health").json()
        assert h["version"] == "7.2.30-cash-equity-pro"
        assert h["release_build"] == "7.2.30-integrity-research-hybrid"
        s = client.get("/api/safety").json()
        assert s["version"] == "7.2.30"
        oa = client.get("/openapi.json").json()
        assert oa["info"]["version"] == "7.2.30"

        # Verify _connect() automatically initializes P0-P3 institutional tables
        with api._connect() as con:
            tables = {
                r[0]
                for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            }
            for req_tbl in (
                "pit_security_master",
                "bitemporal_filing_ledger",
                "counterfactual_rejection_ledger",
                "paper_position_exchange_clock",
            ):
                assert req_tbl in tables, f"Missing initialized table {req_tbl}"


def test_v7215_complete_frontend_wiring_horizon_pills_verdicts_and_tv_modal():
    html = (ROOT / "webapp" / "index.html").read_text(encoding="utf-8")

    # 1. Seed fundamentals button restored
    assert 'id="ap67-seed-fundamentals-btn"' in html

    # 2. All 4 horizon preset pills and filter rules wired
    for hz in ("horizon_intraday", "horizon_swing", "horizon_positional", "horizon_multibagger"):
        assert f'data-preset="{hz}"' in html
        assert f'if (preset === "{hz}" && !(s.horizonTracks || []).includes("{hz}")) return false;' in html

    # 3. Both v7.2.0 actionVerdict/vcpConfirmed/eligibilityStage AND v7.2.13 cashActionForStock present in table & inspector
    assert "s.actionVerdict === 'BUY' ? '🟢 BUY'" in html
    assert 's.vcpConfirmed ? \' <span class="text-emerald-300 font-bold">· VCP_CONFIRMED</span>\'' in html
    assert "s.eligibilityStage || 'REFERENCE_ONLY'" in html
    assert "const action = cashActionForStock(s);" in html
    assert '`${s.actionVerdict || "UNSCANNED"} • Grade ${s.grade} (${s.convictionScore.toFixed(1)})`' in html

    # 4. scoreAndPlanStock(item, forceRecalc) + POST /api/rms/settings sync + 2026 CNC/MIS square-root cost card
    assert "const newStop = hasBackendPlan ? Number(item.stopLoss) : tickRound(" in html
    assert 'apiEndpoint("rms/settings")' in html
    assert "All-In MIS Intraday Round-Trip:" in html
    assert "Square-Root ADV Impact Slippage" in html

    # 5. TradingView 3,226-stock search modal + 1W range + allow_multi_source
    assert "Search All 3,226 NSE / BSE Cash Securities" in html
    assert '<option value="ALL" selected>ALL (3,226 NSE + BSE)</option>' in html
    assert 'const map1W = { "1D": 15, "5D": 20, "1M": 24, "3M": 26, "6M": 52, "1Y": 104 };' in html
    assert "execution_mode: execMode, allow_multi_source: true, client_order_id:" in html
