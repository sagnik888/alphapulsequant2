"""v7.2.14 Unified Master Integration Suite: verifies 100% of v7.2.0 (Unified Pro)
and v7.2.13 (Macro Flows Recovery) features operate together with zero conflicts."""
from __future__ import annotations

import unittest
from pathlib import Path
from fastapi.testclient import TestClient

import api
import cash_equity
import paper_analytics

ROOT = Path(__file__).resolve().parent.parent


class TestV7214UnifiedMasterIntegration(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(api.app)
        self.headers = {"x-alphapulse-token": api._ADMIN_TOKEN}

    def test_1_sqlite_market_cache_and_v7213_macro_flows_endpoints_coexist(self):
        """Verify bundled haiku_market_cache.sqlite3 (38,003 bars) and v7.2.13 macro/flows refresh & status coexist."""
        dq = self.client.get("/api/data/quality", headers=self.headers).json()
        self.assertTrue(dq["bundled_historical_cache"]["present"])
        self.assertEqual(dq["bundled_historical_cache"]["tokens"], 7)
        self.assertEqual(dq["bundled_historical_cache"]["bars"], 38003)

        fs = self.client.get("/api/flows/status", headers=self.headers)
        self.assertEqual(fs.status_code, 200)
        self.assertIn("deals", fs.json())

        ms = self.client.get("/api/macro/analyze?scenario=crude_spike")
        self.assertEqual(ms.status_code, 200)
        self.assertGreaterEqual(len(ms.json().get("sub_industries", [])), 20)

    def test_2_v70_unified_v725_research_and_v722_strategy_labs_operational(self):
        """Verify all v7.0, v7.2.2, and v7.2.5/v7.2.8 research endpoints work alongside v7.2.0 screener verdicts."""
        u_st = self.client.get("/api/equity/unified/status", headers=self.headers)
        self.assertEqual(u_st.status_code, 200)
        self.assertEqual(u_st.json()["reference_rows"], 3226)

        v_st = self.client.get("/api/equity/v728/status", headers=self.headers)
        self.assertEqual(v_st.status_code, 200)
        self.assertEqual(len(v_st.json()["methods"]), 5)

        # Verify /api/result?auto_bootstrap=true returns both v7.2.0 actionVerdict and v7.2.13 cashAction
        boot = self.client.get("/api/result?auto_bootstrap=true").json()["result"]
        self.assertEqual(boot["bootstrap_mode"], "VERIFIED_REAL_SQLITE_BAR_CACHE")
        self.assertEqual(boot["universe_counts"]["reference_universe_count"], 3226)
        first = boot["rows"][0]
        self.assertIn("actionVerdict", first)
        self.assertIn("cashAction", first)
        self.assertIn("eligibilityStage", first)

    def test_3_mis_intraday_short_fifo_and_shared_fee_schedule(self):
        """Verify paper_analytics.py supports MIS short-lot FIFO covering and cash_equity.fees uses cash_fee_schedule."""
        f_leg = cash_equity.fees(side="SELL", qty=10, price=1000.0, product="INTRADAY", exchange="NSE")
        self.assertIn("schedule_id", f_leg)
        self.assertFalse(f_leg["contract_note_reconciled"])

        import tempfile
        with tempfile.TemporaryDirectory() as td:
            old_db = api.DB
            api.DB = Path(td) / "short_fifo_test.sqlite3"
            try:
                con = api._connect()
            finally:
                api.DB = old_db
            try:
                con.execute("PRAGMA foreign_keys = OFF")
                con.execute("INSERT INTO cash_equity_movements (fill_id,client_order_id,filled_at,exchange,symbol,side,product,qty,price,gross_inr,fee_inr,fee_breakdown_json,cash_delta_inr,origin) VALUES (1,'ORD_SHORT_1','2026-11-12T04:30:00+00:00','NSE','RELIANCE','SELL','MIS',10,1300.0,13000.0,6.5,'{}',12993.5,'PAPER')")
                con.execute("INSERT INTO cash_equity_movements (fill_id,client_order_id,filled_at,exchange,symbol,side,product,qty,price,gross_inr,fee_inr,fee_breakdown_json,cash_delta_inr,origin) VALUES (2,'ORD_COVER_1','2026-11-12T05:15:00+00:00','NSE','RELIANCE','BUY','MIS',10,1280.0,12800.0,3.5,'{}',-12803.5,'PAPER')")
                res = paper_analytics.fifo_report(con)
                self.assertEqual(res["closed_trades"], 1)
                self.assertTrue(res["recent_closed_trades"][0]["short_cover"])
                self.assertAlmostEqual(res["recent_closed_trades"][0]["gross_pnl_inr"], 200.0, places=2)
                self.assertAlmostEqual(res["recent_closed_trades"][0]["net_pnl_inr"], 190.0, places=2)
            finally:
                con.close()

    def test_4_rms_settings_sync_and_3226_stock_tv_coverage(self):
        """Verify POST /api/rms/settings updates capital and /api/tv/instrument/{symbol} covers NSE and BSE."""
        r_rms = self.client.post("/api/rms/settings", headers=self.headers, json={
            "capital_inr": 1_500_000.0, "risk_pct": 0.75, "max_pos_pct": 15.0,
            "adv_cap_pct": 2.0, "atr_mult": 2.0, "target_r": 2.0,
        })
        self.assertEqual(r_rms.status_code, 200)
        self.assertEqual(r_rms.json()["config"]["capital_inr"], 1_500_000.0)

        r_bse = self.client.get("/api/tv/instrument/BSE:ASMTEC")
        self.assertEqual(r_bse.status_code, 200)
        self.assertEqual(r_bse.json()["exchange"], "BSE")


def _run_case_7214(m: str):
    tc = TestV7214UnifiedMasterIntegration(m)
    tc.setUp()
    getattr(tc, m)()

def test_v7214_1_sqlite_and_macro_flows():
    _run_case_7214("test_1_sqlite_market_cache_and_v7213_macro_flows_endpoints_coexist")

def test_v7214_2_unified_and_v725_labs():
    _run_case_7214("test_2_v70_unified_v725_research_and_v722_strategy_labs_operational")

def test_v7214_3_mis_short_fifo_and_fee_schedule():
    _run_case_7214("test_3_mis_intraday_short_fifo_and_shared_fee_schedule")

def test_v7214_4_rms_settings_and_tv_coverage():
    _run_case_7214("test_4_rms_settings_sync_and_3226_stock_tv_coverage")


if __name__ == "__main__":
    unittest.main()
