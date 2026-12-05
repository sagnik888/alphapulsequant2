import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path
import numpy as np
import pandas as pd
from fastapi.testclient import TestClient

import api
import cash_signal_contract
from swingscreener import features as FT
from swingscreener import setups as ST
from swingscreener import indicators as IND
from swingscreener import regime as REG
from swingscreener import flows as FL
from swingscreener import service as SVC

ROOT = Path(__file__).resolve().parent.parent


class TestV720AuditC01ToC16AndChartActionVerdict(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(api.app)

    def test_c01_no_hardcoded_intraday_study_metrics_in_ui_or_service(self):
        """Acceptance Test 6 (C01): Disable backend /api/intraday_study and verify UI never renders 0.28 / 2.46."""
        html = (ROOT / "webapp" / "index.html").read_text(encoding="utf-8")
        self.assertNotIn("0.28,39,1.21,2.46", html)
        self.assertNotIn("0.22,37,1.18,1.94", html)
        self.assertIn("NO_VALIDATED_STUDY", html)

        res_empty = SVC.intraday_study(api.BASE_CFG, no_download=True, include_sqlite_fallback=False)
        self.assertEqual(res_empty.get("status"), "NO_VALIDATED_STUDY")
        self.assertIsNone(res_empty.get("dataset_id"))
        self.assertEqual(res_empty.get("rows"), [])
        res_comp = SVC.intraday_study(api.BASE_CFG, no_download=True, include_sqlite_fallback=True)
        self.assertEqual(res_comp.get("status"), "COMPUTED")
        self.assertIsNotNone(res_comp.get("dataset_id"))
        self.assertIsNotNone(res_comp.get("date_window", {}).get("start"))

    def test_c02_and_c13_intraday_bar_time_contract_rejects_hhmm_only_and_prior_session(self):
        """Acceptance Test 1 (C02, C13): Feed yesterday's 15m candle at same HH:MM during today's open session -> rejected."""
        ist = timezone(timedelta(hours=5, minutes=30))
        clock_now = datetime(2026, 4, 15, 10, 32, tzinfo=ist)

        # Case A: Dateless HH:MM bar_time must fail with MISSING_ACTUAL_CANDLE_DATE_HHMM_ONLY
        res_hhmm = cash_signal_contract.capture(
            "intraday",
            [{
                "symbol": "RELIANCE.NS",
                "source": "nse_15m",
                "setup": "ORB + VWAP",
                "trigger": 2950.0,
                "sl": 2920.0,
                "target1": 3010.0,
                "rr1": 2.0,
                "bar_time": "10:15",
            }],
            clock=clock_now,
            market_open=True,
        )
        self.assertEqual(res_hhmm["accepted_count"], 0)
        self.assertEqual(
            res_hhmm["rejected"][0]["reason"],
            "MISSING_ACTUAL_CANDLE_DATE_HHMM_ONLY",
        )

        # Case B: Prior-session 15m candle at 10:15 IST (yesterday 2026-04-14) during open market on 2026-04-15 -> rejected!
        res_stale = cash_signal_contract.capture(
            "intraday",
            [{
                "symbol": "RELIANCE.NS",
                "source": "nse_15m",
                "setup": "ORB + VWAP",
                "trigger": 2950.0,
                "sl": 2920.0,
                "target1": 3010.0,
                "rr1": 2.0,
                "bar_time": "2026-04-14T10:15:00+05:30",
                "session_date_ist": "2026-04-14",
                "bar_end_utc": "2026-04-14T05:00:00+00:00",
            }],
            clock=clock_now,
            market_open=True,
        )
        self.assertEqual(res_stale["accepted_count"], 0)
        self.assertEqual(
            res_stale["rejected"][0]["reason"],
            "STALE_PRIOR_SESSION_INTRADAY_BAR",
        )

        # Case C: Current-session completed 15m candle (bar_start 10:15 IST, bar_end 10:30 IST, clock 10:32 IST) -> accepted!
        res_fresh = cash_signal_contract.capture(
            "intraday",
            [{
                "symbol": "RELIANCE.NS",
                "source": "nse_15m",
                "setup": "ORB + VWAP",
                "trigger": 2950.0,
                "sl": 2920.0,
                "target1": 3010.0,
                "rr1": 2.0,
                "bar_time": "2026-04-15T10:15:00+05:30",
                "session_date_ist": "2026-04-15",
                "bar_start_utc": "2026-04-15T04:45:00+00:00",
                "bar_end_utc": "2026-04-15T05:00:00+00:00",
                "vwap_hold": True,
                "rel_vol": 1.6,
            }],
            clock=clock_now,
            market_open=True,
        )
        self.assertEqual(res_fresh["accepted_count"], 1)
        self.assertFalse(res_fresh["paper_order_eligible"])
        self.assertFalse(res_fresh["accepted"][0]["paper_order_eligible"])

    def test_c03_mtf_labels_honest_1w_1d_daily_st(self):
        """C03: Verify UI labels MTF score honestly as 1W/1D/Daily-ST rather than claiming 15m bars."""
        html = (ROOT / "webapp" / "index.html").read_text(encoding="utf-8")
        self.assertIn("1W/1D/Daily-ST", html)
        self.assertNotIn("QuantFund MTF (1W/1D/15m)", html)

    def test_c04_deals_and_fpi_upload_fail_closed_and_require_backend_validation(self):
        """Acceptance Test 5 (C04): Invalid FPI CSV returns 4xx and leaves prior backend/frontend state untouched."""
        headers = {"x-alphapulse-token": api._ADMIN_TOKEN}
        r = self.client.post(
            "/api/deals_text",
            json={"kind": "fpi", "text": "not,a,valid,fpi,csv\n1,2,3,4,5"},
            headers=headers,
        )
        self.assertEqual(r.status_code, 400)

        html = (ROOT / "webapp" / "index.html").read_text(encoding="utf-8")
        self.assertIn("Deals CSV rejected by backend", html)
        self.assertIn("FPI CSV rejected by backend", html)

    def test_c05_fpi_slow_accumulation_requires_delivery_confirmation(self):
        """Acceptance Test 3 (C05): Rising FPI % + rising OBV/CMF + rising price with deliv_ratio=0.80 or NaN -> UNCONFIRMED_DELIVERY."""
        base_row = {
            "fpi_streak": 3,
            "fpi_qoq": 0.85,
            "cmf20": 0.14,
            "updown50": 1.35,
            "acc_days": 5,
            "dist_days": 2,
            "from_high": -0.05,
        }
        tags_low = FL.flow_tags({**base_row, "deliv_ratio": 0.80}, api.BASE_CFG)
        self.assertTrue(any("FPI_HOLDING_RISE_PV_UNCONFIRMED_DELIVERY" in t for t in tags_low))
        self.assertFalse(any("FPI SLOW ACCUMULATION (CONFIRMED" in t for t in tags_low))

        tags_nan = FL.flow_tags({**base_row, "deliv_ratio": float("nan")}, api.BASE_CFG)
        self.assertTrue(any("FPI_HOLDING_RISE_PV_UNCONFIRMED_DELIVERY" in t for t in tags_nan))
        self.assertFalse(any("FPI SLOW ACCUMULATION (CONFIRMED" in t for t in tags_nan))

        tags_ok = FL.flow_tags({**base_row, "deliv_ratio": 1.25}, api.BASE_CFG)
        self.assertTrue(any("FPI SLOW ACCUMULATION (CONFIRMED" in t for t in tags_ok))

    def test_c06_and_c12_missing_benchmark_disables_stage2_and_returns_unknown_regime(self):
        """Acceptance Test 2 (C06, C12): Run FT.compute(P, bench=None) on rising single-stock fixture -> rs_excess is NaN, 0 stage2 bars, regime UNKNOWN."""
        idx = pd.date_range("2025-01-01", periods=260, freq="B")
        c = pd.Series(np.linspace(100.0, 200.0, 260), index=idx)
        P = {
            "close": pd.DataFrame({"SOLO.NS": c}),
            "open": pd.DataFrame({"SOLO.NS": c * 0.995}),
            "high": pd.DataFrame({"SOLO.NS": c * 1.01}),
            "low": pd.DataFrame({"SOLO.NS": c * 0.99}),
            "volume": pd.DataFrame({"SOLO.NS": np.full(260, 500000.0)}, index=idx),
        }
        F = FT.compute(P, bench=None, vix=None, cfg=api.BASE_CFG)
        self.assertTrue(F["rs_excess"]["SOLO.NS"].isna().all())
        self.assertTrue(F["rs_mom"]["SOLO.NS"].isna().all())
        stage2_df, lite_df = ST.trend_flags(F)
        self.assertEqual(int(stage2_df["SOLO.NS"].sum()), 0)
        self.assertEqual(int(lite_df["SOLO.NS"].sum()), 0)

        reg = FT.regime(F, bench=None, vix=None)
        self.assertEqual(reg["label"].iloc[-1], "UNKNOWN")
        self.assertEqual(reg["status"].iloc[-1], "DATA_INCOMPLETE_NO_BENCHMARK")
        self.assertTrue(pd.isna(reg["points"].iloc[-1]))

        df_ind = IND.add_indicators(
            pd.DataFrame({
                "open": c * 0.995,
                "high": c * 1.01,
                "low": c * 0.99,
                "close": c,
                "volume": np.full(260, 500000.0),
            }, index=idx),
            bench_close=None,
        )
        self.assertTrue(df_ind["rs_excess"].isna().all())
        self.assertTrue(df_ind["mansfield_rs"].isna().all())

        reg_legacy = REG.market_regime(None, None, 0.5)
        self.assertEqual(reg_legacy["label"], "UNKNOWN")
        self.assertEqual(reg_legacy["status"], "DATA_INCOMPLETE_NO_BENCHMARK")

    def test_c07_classify_client_separates_brokers_prop_dii_and_unknown_corporates(self):
        """Acceptance Test 4 (C07): KOTAK SECURITIES LTD must not classify as dii."""
        self.assertEqual(FL.classify_client("KOTAK SECURITIES LTD"), "prop")
        self.assertEqual(FL.classify_client("HDFC SECURITIES LIMITED"), "prop")
        self.assertEqual(FL.classify_client("GRAVITON RESEARCH CAPITAL LLP"), "prop")
        self.assertEqual(FL.classify_client("KOTAK MAHINDRA MUTUAL FUND"), "dii")
        self.assertEqual(FL.classify_client("LIFE INSURANCE CORPORATION OF INDIA"), "dii")
        self.assertEqual(FL.classify_client("GOVERNMENT OF SINGAPORE"), "foreign")
        self.assertEqual(FL.classify_client("ACME INDUSTRIAL HOLDINGS PVT LTD"), "unknown_institution")

    def test_c08_event_safe_rejects_null_event_days(self):
        """Acceptance Test 7 (C08): Filter event_safe must exclude rows with eventDays = null."""
        html = (ROOT / "webapp" / "index.html").read_text(encoding="utf-8")
        self.assertIn("s.eventDays == null || (s.eventDays >= 0 && s.eventDays <= 14)", html)

    def test_c09_vcp_confirmed_requires_3_contracting_swing_legs(self):
        """Acceptance Test 10 (C09): vcp_confirmed requires 3 progressive swing contractions + volume drying."""
        idx = pd.date_range("2025-01-01", periods=260, freq="B")
        prices = np.linspace(100.0, 180.0, 215).tolist()
        vols = [600000.0] * 215
        leg1_c = np.concatenate([np.linspace(198, 166, 7), np.linspace(168, 196, 8)])
        leg2_c = np.concatenate([np.linspace(197, 180, 7), np.linspace(181, 197, 8)])
        leg3_c = np.concatenate([np.linspace(198, 191, 7), np.linspace(192, 198.5, 8)])
        prices.extend(leg1_c.tolist() + leg2_c.tolist() + leg3_c.tolist())
        vols.extend([800000.0] * 15 + [500000.0] * 15 + [280000.0] * 15)

        c = pd.Series(prices, index=idx)
        h = c * 1.005
        l = c * 0.995
        o = c * 0.998
        v = pd.Series(vols, index=idx)
        bench = pd.Series(np.linspace(100.0, 130.0, 260), index=idx)

        P = {
            "close": pd.DataFrame({"VCP.NS": c}),
            "open": pd.DataFrame({"VCP.NS": o}),
            "high": pd.DataFrame({"VCP.NS": h}),
            "low": pd.DataFrame({"VCP.NS": l}),
            "volume": pd.DataFrame({"VCP.NS": v}),
        }
        F = FT.compute(P, bench=bench, vix=None, cfg=api.BASE_CFG)
        self.assertTrue(bool(F["vcp_confirmed"]["VCP.NS"].iloc[-1]))

    def test_action_verdict_and_3226_stock_charting_engine_connected(self):
        """Verify BUY/HOLD/WATCH/SELL/AVOID verdict in _map_row_for_pro_ui and 3,226-stock TV charting."""
        buy_row = api._map_row_for_pro_ui({
            "ticker": "HAL.NS",
            "close": 4250.0,
            "chg_1d": 2.4,
            "score": 84.5,
            "grade": "A",
            "setup": "BREAKOUT",
            "status": "TRIGGERED",
            "is_triggered": True,
            "stage2": True,
            "vcp": True,
            "vcp_confirmed": True,
            "falling_knife": False,
            "trigger": 4240.0,
            "stop": 4050.0,
            "target": 4620.0,
            "rr": 2.0,
            "qty": 10,
            "Data Provenance": "REAL_OHLCV",
        })
        self.assertEqual(buy_row["actionVerdict"], "BUY")
        self.assertIn("BUY", buy_row["actionLabel"])
        self.assertEqual(buy_row["vcpState"], "VCP_CONFIRMED")

        avoid_row = api._map_row_for_pro_ui({
            "ticker": "WEAK.NS",
            "close": 120.0,
            "chg_1d": -4.5,
            "score": 28.0,
            "grade": "C",
            "setup": "Monitor",
            "status": "WATCH",
            "stage2": False,
            "falling_knife": True,
            "Data Provenance": "REAL_OHLCV",
        })
        self.assertEqual(avoid_row["actionVerdict"], "AVOID")

        r_nse = self.client.get("/api/tv/analyze?symbol=RELIANCE.NS&timeframe=1D&bars=120")
        self.assertEqual(r_nse.status_code, 200)
        d_nse = r_nse.json()
        self.assertEqual(d_nse["status"], "ok")
        self.assertTrue(len(d_nse["bars"]) >= 60)

        # ASMTEC is a BSE-only reference instrument in the bundled catalog.
        with SVC._CACHE_LOCK:
            if SVC._LAST.get("data") is None:
                SVC._LAST["data"] = {}
            idx_b = pd.bdate_range("2025-01-01", periods=120)
            c_b = np.linspace(400.0, 520.0, 120)
            SVC._LAST["data"]["ASMTEC"] = pd.DataFrame({
                "open": c_b * 0.995, "high": c_b * 1.01, "low": c_b * 0.99, "close": c_b, "volume": np.full(120, 150000.0)
            }, index=idx_b)
        r_bse = self.client.get("/api/tv/analyze?symbol=BSE:ASMTEC&tf=1D")
        self.assertEqual(r_bse.status_code, 200)
        d_bse = r_bse.json()
        self.assertEqual(d_bse["status"], "ok")
        self.assertEqual(d_bse["symbol"], "ASMTEC")
        self.assertEqual(d_bse["exchange"], "BSE")
        self.assertTrue(len(d_bse["bars"]) >= 60)





    def test_c10_legacy_scalar_and_vectorized_parity_acceptance_test_9(self):
        """Acceptance Test 9 (C10): FT.compute + ST.signals and IND.add_indicators + SIG.classify match on 260-bar fixtures."""
        from swingscreener import signals as SIG
        from swingscreener.panel import build_panel

        idx = pd.bdate_range("2025-01-01", periods=260)
        closes = np.linspace(100.0, 220.0, 260)
        opens = closes - 0.2
        highs = closes + 0.5
        lows = closes - 0.5
        vols = np.full(260, 100_000.0)
        vols[-1] = 50_000.0  # 10 consecutive up-days with low volume on last bar -> pocket_pivot must be False in BOTH paths

        df = pd.DataFrame({"open": opens, "high": highs, "low": lows, "close": closes, "volume": vols}, index=idx)
        bench = pd.Series(np.linspace(100.0, 130.0, 260), index=idx)

        F_no_bench = FT.compute(build_panel({"STEADY": df}), bench=None, vix=None, cfg=api.BASE_CFG)
        d_no_bench = IND.add_indicators(df, bench_close=None)
        self.assertEqual(bool(F_no_bench["pocket_pivot"]["STEADY"].iloc[-1]), bool(d_no_bench["pocket_pivot_proxy"].iloc[-1]))
        self.assertFalse(bool(d_no_bench["pocket_pivot_proxy"].iloc[-1]))

        S_no_bench, _ = ST.signals(F_no_bench, ST.Params())
        code_no_bench = ST.resolve(S_no_bench)
        vec_setup_nb = ST.ORDER[int(code_no_bench["STEADY"].iloc[-1]) - 1] if int(code_no_bench["STEADY"].iloc[-1]) > 0 else ""
        leg_setup_nb = str(SIG.classify(d_no_bench).iloc[-1])
        self.assertEqual(vec_setup_nb, "")
        self.assertEqual(leg_setup_nb, "")

        # Now with rising benchmark and high last-bar volume -> pocket_pivot True in BOTH paths
        vols2 = vols.copy()
        vols2[-1] = 160_000.0
        df2 = pd.DataFrame({"open": opens, "high": highs, "low": lows, "close": closes, "volume": vols2}, index=idx)
        F_with_bench = FT.compute(build_panel({"STEADY": df2}), bench=bench, vix=None, cfg=api.BASE_CFG)
        d_with_bench = IND.add_indicators(df2, bench_close=bench)
        self.assertTrue(bool(F_with_bench["pocket_pivot"]["STEADY"].iloc[-1]))
        self.assertTrue(bool(d_with_bench["pocket_pivot_proxy"].iloc[-1]))

    def test_c11_c14_c15_c16_pipeline_counts_bootstrap_regime_and_governance_matrix(self):
        """Acceptance Test 8 (C11, C14, C15, C16): Verify universe_counts pipeline separation, bootstrap regime honesty, and README matrix."""
        res = self.client.get("/api/result?auto_bootstrap=true").json()
        scan = res["result"]
        by_sym = {r["symbol"]: r for r in scan.get("rows", [])}
        # SBIN's research classification remains AVOID-DOWNTREND, but no
        # current scan label survives without fresh authenticated coverage.
        self.assertEqual(by_sym["SBIN"]["setupCode"], "AVOID-DOWNTREND")
        self.assertFalse(by_sym["SBIN"]["isTriggered"])
        self.assertEqual(by_sym["SBIN"]["research_action_verdict"], "AVOID")
        self.assertEqual(by_sym["SBIN"]["actionVerdict"], "RESEARCH_ONLY")
        # SQLite OHLCV bars have no NSE delivery column -> delivRatio must be None (not hardcoded 1.15)
        self.assertIsNone(by_sym["RELIANCE"]["delivRatio"])
        uc = scan.get("universe_counts")
        self.assertIsNotNone(uc)
        self.assertEqual(uc["reference_universe_count"], 3226)
        self.assertGreaterEqual(uc["ohlcv_loaded_count"], 5)
        self.assertIn("scan_eligible_count", uc)
        self.assertIn("setup_detected_count", uc)
        self.assertIn("risk_passed_triggered_count", uc)
        self.assertIn("paper_execution_certified_count", uc)
        self.assertIn("action_verdict_counts", uc)

        # Verify HTTP endpoint /api/equity_cash/signals/capture enforces C02
        cap = self.client.post("/api/equity_cash/signals/capture", headers={"x-alphapulse-token": api._ADMIN_TOKEN}, json={
            "track": "intraday",
            "market_open": True,
            "candidates": [{"symbol": "RELIANCE.NS", "source": "nse_15m", "bar_time": "10:15"}],
        }).json()
        self.assertEqual(cap["accepted_count"], 0)
        self.assertEqual(cap["rejected"][0]["reason"], "MISSING_ACTUAL_CANDLE_DATE_HHMM_ONLY")

        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("System Capability & Boundary Matrix", readme)
        self.assertIn("Blocked by Design (`READ_ONLY_BROKER_POLICY`)", readme)


def _run_case_720(method_name: str):
    tc = TestV720AuditC01ToC16AndChartActionVerdict(method_name)
    tc.setUp()
    getattr(tc, method_name)()

def test_v720_c01_no_hardcoded_intraday_study():
    _run_case_720("test_c01_no_hardcoded_intraday_study_metrics_in_ui_or_service")

def test_v720_c02_c13_intraday_bar_time_contract():
    _run_case_720("test_c02_and_c13_intraday_bar_time_contract_rejects_hhmm_only_and_prior_session")

def test_v720_c03_mtf_labels():
    _run_case_720("test_c03_mtf_labels_honest_1w_1d_daily_st")

def test_v720_c04_deals_and_fpi_fail_closed():
    _run_case_720("test_c04_deals_and_fpi_upload_fail_closed_and_require_backend_validation")

def test_v720_c05_fpi_slow_accumulation_delivery():
    _run_case_720("test_c05_fpi_slow_accumulation_requires_delivery_confirmation")

def test_v720_c06_c12_missing_benchmark_stage2_and_regime():
    _run_case_720("test_c06_and_c12_missing_benchmark_disables_stage2_and_returns_unknown_regime")

def test_v720_c07_classify_client():
    _run_case_720("test_c07_classify_client_separates_brokers_prop_dii_and_unknown_corporates")

def test_v720_c08_event_safe_null_guard():
    _run_case_720("test_c08_event_safe_rejects_null_event_days")

def test_v720_c09_vcp_confirmed_3_legs():
    _run_case_720("test_c09_vcp_confirmed_requires_3_contracting_swing_legs")

def test_v720_action_verdict_and_3226_charting():
    _run_case_720("test_action_verdict_and_3226_stock_charting_engine_connected")


def test_v720_c10_legacy_vectorized_parity():
    _run_case_720("test_c10_legacy_scalar_and_vectorized_parity_acceptance_test_9")

def test_v720_c11_c14_c15_c16_pipeline_and_governance():
    _run_case_720("test_c11_c14_c15_c16_pipeline_counts_bootstrap_regime_and_governance_matrix")

if __name__ == "__main__":
    unittest.main()
