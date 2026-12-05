"""v6.9.5 Strategy, Screener, Bootstrap 1D Resampling, Flow Provenance & Frontend Trade-Plan Audit Regression Suite."""
from __future__ import annotations

import unittest
from pathlib import Path
import numpy as np
import pandas as pd
from fastapi.testclient import TestClient

import api
from swingscreener import features as FT, setups as ST
from swingscreener.panel import build_panel
from swingscreener import service as ecp


class TestV695StrategyScreenerAuditFixes(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(api.app)

    def test_fix1_and_fix2_pullback_bounce_confirmation_and_target_floor(self):
        idx = pd.bdate_range("2025-01-01", periods=260)
        base = np.linspace(100.0, 200.0, 260)
        closes = base.copy()
        closes[-3] = 197.0
        closes[-2] = 191.5
        closes[-1] = 190.0
        opens = closes - 0.5
        highs = closes + 1.2
        lows = closes - 1.5
        vols = np.full(260, 500_000.0)

        df = pd.DataFrame({"open": opens, "high": highs, "low": lows, "close": closes, "volume": vols}, index=idx)
        P = build_panel({"DIP_LEADER": df})
        bench = pd.Series(np.linspace(100.0, 120.0, len(idx)), index=idx)
        F = FT.compute(P, bench, None, api.BASE_CFG)

        self.assertLess(float(F["rsi2"]["DIP_LEADER"].iloc[-1]), 10.0)
        self.assertLess(float(F["pdi"]["DIP_LEADER"].iloc[-1]), float(F["mdi"]["DIP_LEADER"].iloc[-1]))

        p_bal = ST.Params(confirmation_mode="balanced")
        S_bal, _ = ST.signals(F, p_bal)
        self.assertTrue(bool(S_bal["BOUNCE"]["DIP_LEADER"].iloc[-1]))

        code = ST.resolve(S_bal)
        pl, valid = ST.plans(F, code, p_bal)
        self.assertGreaterEqual(float(pl["rr"]["DIP_LEADER"].iloc[-1]), p_bal.min_rr)
        self.assertTrue(bool(valid["DIP_LEADER"].iloc[-1]))

    def test_fix3_pocket_pivot_zero_down_volume_guard(self):
        idx = pd.bdate_range("2025-01-01", periods=240)
        closes = np.linspace(100.0, 220.0, 240)
        opens = closes - 0.2
        highs = closes + 0.5
        lows = closes - 0.5
        vols = np.full(240, 100_000.0)
        vols[-1] = 50_000.0

        df = pd.DataFrame({"open": opens, "high": highs, "low": lows, "close": closes, "volume": vols}, index=idx)
        P = build_panel({"STEADY_UP": df})
        F = FT.compute(P, None, None, api.BASE_CFG)
        self.assertFalse(bool(F["pocket_pivot"]["STEADY_UP"].iloc[-1]))

        vols[-1] = 150_000.0
        df2 = pd.DataFrame({"open": opens, "high": highs, "low": lows, "close": closes, "volume": vols}, index=idx)
        F2 = FT.compute(build_panel({"STEADY_UP": df2}), None, None, api.BASE_CFG)
        self.assertTrue(bool(F2["pocket_pivot"]["STEADY_UP"].iloc[-1]))

    def test_fix4_sqlite_bootstrap_resamples_1d_and_computes_distinct_causal_indicators(self):
        res = self.client.get("/api/result?auto_bootstrap=true").json()
        rows = res["result"]["rows"]
        self.assertGreaterEqual(len(rows), 5)
        distinct_rsi2 = [r for r in rows if abs(float(r["rsi2"]) - float(r["swingRsi"])) > 0.1]
        self.assertGreaterEqual(len(distinct_rsi2), 3)
        adx_vals = {float(r["adx14"]) for r in rows}
        self.assertGreaterEqual(len(adx_vals), 3)
        er_vals = {float(r["er20"]) for r in rows}
        self.assertGreaterEqual(len(er_vals), 2)

    def test_fix5_fpi_stealth_accumulation_separated_from_inferred_quiet_accumulation(self):
        row_quiet = {
            "key": "TESTQUIET", "symbol": "TESTQUIET", "close": 500.0,
            "fpi_streak": 0, "fpi_qoq": 0.0,
            "flow_tags": "QUIET ACCUMULATION (inferred from price/volume, delivery rising)",
        }
        mapped_quiet = api._map_row_for_pro_ui(row_quiet)
        self.assertFalse(mapped_quiet["isFpiSlowAccum"])
        self.assertTrue(mapped_quiet["isQuietAccum"])

        row_fpi = {
            "key": "TESTFPI", "symbol": "TESTFPI", "close": 500.0,
            "fpi_streak": 3, "fpi_qoq": 0.85,
            "flow_tags": "FPI SLOW ACCUMULATION (CONFIRMED: 3Q rising, price-volume & delivery x1.25 confirm)",
        }
        mapped_fpi = api._map_row_for_pro_ui(row_fpi)
        self.assertTrue(mapped_fpi["isFpiSlowAccum"])

    def test_fix6_frontend_preserves_backend_plan_and_never_fabricates_win_prob(self):
        html = self.client.get("/pro").text
        self.assertIn("function scoreAndPlanStock(item, forceRecalc = false)", html)
        self.assertIn("const hasBackendPlan = Boolean(!forceRecalc && item.stopLoss > 0 && item.stopLoss < trig && item.target3R > trig);", html)
        self.assertIn("item.estWinProbPct = null;", html)
        self.assertIn("item.kellyHalfPct = null;", html)
        self.assertIn('if (preset === "vcp_high_win" && !(s.setupCode === "BREAKOUT" || ((s.vcpConfirmed || s.vcpProxy) && s.stage2))) return false;', html)
        self.assertIn("Weekly 1W + Daily 1D + Daily Short-Term AVWAP/CMF Bull Confluence", html)

        unsetup_smallcap = ecp.classify_stock_horizon_tracks({
            "symbol": "SMALLTEST", "rank": 1500, "price": 120.0, "score": 45.0,
            "setup": "NEUTRAL-WATCH", "stage2": False, "vcp_proxy": False, "deal_net_cr": 0.0,
        })
        self.assertNotIn("horizon_swing", unsetup_smallcap["horizonTracks"])




def _run_case_695(method_name: str):
    tc = TestV695StrategyScreenerAuditFixes(method_name)
    tc.setUp()
    getattr(tc, method_name)()

def test_v695_fix1_and_fix2():
    _run_case_695("test_fix1_and_fix2_pullback_bounce_confirmation_and_target_floor")

def test_v695_fix3_pocket_pivot():
    _run_case_695("test_fix3_pocket_pivot_zero_down_volume_guard")

def test_v695_fix4_sqlite_bootstrap():
    _run_case_695("test_fix4_sqlite_bootstrap_resamples_1d_and_computes_distinct_causal_indicators")

def test_v695_fix5_fpi_stealth():
    _run_case_695("test_fix5_fpi_stealth_accumulation_separated_from_inferred_quiet_accumulation")

def test_v695_fix6_frontend_plan():
    _run_case_695("test_fix6_frontend_preserves_backend_plan_and_never_fabricates_win_prob")

if __name__ == "__main__":
    unittest.main()
