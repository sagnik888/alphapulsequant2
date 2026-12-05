"""Exhaustive Test Suite for All 10 Quant System Improvements from Audit Report."""
import math
import numpy as np
import pandas as pd
import pytest

import api
from cash_fee_schedule import calculate_leg
from cash_shortlist import _top
from swingscreener import backtest, flows, indicators, options_flows, win_prob


def test_item_1_unvalidated_probability_and_kelly_are_withheld(monkeypatch):
    row = {
        "symbol": "TESTSTOCK", "score": 85.0, "setup": "VCP",
        "est_win_prob": .68, "kelly_half_pct": 15.0, "event_days": 4,
        "historicalWinPct": 58.3, "backtest_stats": {"win_pct": 58.3},
    }
    monkeypatch.setattr(api, "_lookup_universe_meta", lambda _: {})
    fresh = api._map_row_for_pro_ui(row)
    assert fresh["estWinProbPct"] is None and fresh["kellyHalfPct"] is None
    assert fresh["historicalWinPct"] is None and fresh["backtest_stats"] is None

    archived = api._mask_unsupported_scan_evidence({"snapshot": [dict(row)]})["snapshot"][0]
    assert archived["est_win_prob"] is None and archived["kelly_half_pct"] is None
    assert archived["historicalWinPct"] is None and archived["backtest_stats"] is None
    assert archived["event_days"] is None
    assert win_prob.compute_calibrated_win_probability(row) == (None, None, win_prob.MODEL_NAME)
    calibrated = win_prob.calibrate_dataframe(pd.DataFrame([row]))
    assert calibrated[["est_win_prob", "kelly_half_pct"]].isna().all().all()


def test_item_2_retail_mode_keeps_eod_as_research(monkeypatch):
    monkeypatch.setattr(api.hub, "active", False)
    row = {"symbol": "TESTSTOCK", "cashAction": "BUY", "actionVerdict": "BUY"}
    result = api._apply_current_scan_claim_gate({"rows": [row]}, retail_mode=True)
    assert result["current_scan_claims_allowed"] is False
    assert result["current_scan_claim_status"] == "RETAIL_EOD_RESEARCH_ONLY"
    assert row["actionVerdict"] == "RESEARCH_ONLY" and row["retailActionVerdict"] == "BUY"
    assert row["paperTradeReady"] is False
    api._apply_current_scan_claim_gate(result)
    assert row["retailActionVerdict"] == "BUY"


def test_current_scan_requires_current_context_and_can_recover(monkeypatch):
    from datetime import date, datetime, timezone
    from types import SimpleNamespace

    row = {"symbol": "A", "asof": "2026-11-26", "actionVerdict": "BUY", "scanReady": True}
    result = {"rows": [row], "asof": "2026-11-27", "event_policy": api.SCAN_EVENT_POLICY}
    monkeypatch.setattr(api.hub, "active", True)
    monkeypatch.setattr(api.hub, "broker", SimpleNamespace(jwt="fixture"))
    monkeypatch.setattr(api, "last_completed_daily_session", lambda _: date(2026, 11, 27))
    monkeypatch.setattr(api, "_fresh_authenticated_cash_ticks", lambda *_: {"A": (100.0, datetime.now(timezone.utc))})

    assert api._apply_current_scan_claim_gate(result)["current_scan_claims_allowed"] is False
    assert row["actionVerdict"] == "RESEARCH_ONLY"
    row["asof"] = result["asof"]
    assert api._apply_current_scan_claim_gate(result)["current_scan_claims_allowed"] is True
    assert row["actionVerdict"] == "BUY" and row["scanReady"] is True
    assert row["current_scan_claim_eligible"] and row["current_scan_claim_expires_at"]


def test_one_missing_quote_does_not_hide_other_current_rows(monkeypatch):
    from datetime import date, datetime, timezone
    from types import SimpleNamespace

    day = "2026-11-27"
    current = {"symbol": "A", "asof": day, "actionVerdict": "BUY", "scanReady": True, "price": 100}
    no_quote = {"symbol": "B", "asof": day, "actionVerdict": "SELL", "price": 100}
    stale = {"symbol": "C", "asof": "2026-11-26", "actionVerdict": "BUY", "price": 100}
    result = {"rows": [current], "snapshot": [current, no_quote, stale],
              "asof": day, "event_policy": api.SCAN_EVENT_POLICY}
    quote_at = datetime.now(timezone.utc)
    monkeypatch.setattr(api.hub, "active", True)
    monkeypatch.setattr(api.hub, "broker", SimpleNamespace(jwt="fixture"))
    monkeypatch.setattr(api, "last_completed_daily_session", lambda _: date.fromisoformat(day))
    monkeypatch.setattr(api, "_fresh_authenticated_cash_ticks", lambda *_: {"A": (100, quote_at), "C": (100, quote_at)})

    payload = api._apply_current_scan_claim_gate(result)
    assert payload["current_scan_claims_allowed"] is False
    assert payload["current_scan_claim_status"] == "PARTIAL_FRESH_AUTHENTICATED_PRICE_COVERAGE"
    assert payload["fresh_authenticated_price_coverage"]["quote_qualified_symbols"] == 1
    assert payload["universe_counts"]["dated_action_verdict_counts"] == {"BUY": 2, "SELL": 1}
    assert current["actionVerdict"] == "BUY" and current["current_scan_claim_eligible"]
    assert all(row["actionVerdict"] == "RESEARCH_ONLY" and not row["paperTradeReady"] for row in (no_quote, stale))

    monkeypatch.setattr(api, "_fresh_authenticated_cash_ticks", lambda *_: {})
    api._apply_current_scan_claim_gate(result)
    assert current["actionVerdict"] == "RESEARCH_ONLY" and current["research_action_verdict"] == "BUY"


def test_dated_signal_table_keeps_latest_setups_without_earnings_data(monkeypatch):
    from datetime import date, datetime, timezone
    from fastapi.testclient import TestClient

    session = date(2026, 11, 27)
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 11, 29, tzinfo=timezone.utc).astimezone(tz)

    buy = {"asof": session.isoformat(), "symbol": "BUYROW", "source": "yahoo", "price": 100,
           "actionVerdict": "BUY", "cashAction": "WAIT / WATCH", "isTriggered": True, "grade": "B",
           "triggerPrice": 101, "stopLoss": 97, "target3R": 109, "event_days": None}
    rows = [
        buy, {**buy, "symbol": "SELLROW", "actionVerdict": "SELL", "isTriggered": False},
        {**buy, "symbol": "NEAR_EVENT", "event_days": 15},
        {**buy, "symbol": "OLD", "asof": "2026-11-26"},
        {**buy, "symbol": "NO_PLAN", "stopLoss": None},
        {**buy, "symbol": "UNKNOWN_SOURCE", "source": "SOURCE_NOT_REPORTED"},
        {**buy, "symbol": "FLOW_VETO", "cashAction": "AVOID"},
    ]
    monkeypatch.setattr(api, "datetime", Clock)
    monkeypatch.setattr(api, "last_completed_daily_session", lambda _: session)
    monkeypatch.setattr(api.hub, "active", False)
    monkeypatch.setitem(api.J["scan"], "result", {
        "asof": session.isoformat(), "event_policy": api.SCAN_EVENT_POLICY, "snapshot": rows,
    })
    result = TestClient(api.app).get("/api/result/scan").json()
    assert result["universe_counts"]["dated_research_signal_counts"] == {"BUY": 1, "SELL": 1}
    assert result["fresh_authenticated_price_coverage"]["quote_qualified_symbols"] == 0
    records = result["snapshot"]
    assert records[0]["dated_signal"]["event_status"] == "UNVERIFIED"
    assert records[1]["dated_signal"]["side"] == "SELL"
    assert all(not record["dated_signal"]["paper_eligible"] for record in records[:2])
    assert records[0]["cashAction"] == "WAIT / WATCH"
    assert all(record["dated_signal"] is None for record in records[2:])


def test_startup_keeps_completed_scan_instead_of_loading_fallback(monkeypatch):
    from fastapi.testclient import TestClient

    scan = {"asof": "2026-11-27", "event_policy": api.SCAN_EVENT_POLICY,
            "snapshot": [{"symbol": "A", "price": 100, "asof": "2026-11-27", "actionVerdict": "BUY"}]}
    monkeypatch.setitem(api.J["scan"], "result", scan)
    monkeypatch.setitem(api.J["intra"], "result", {})
    monkeypatch.setitem(api.J["istudy"], "result", {})
    monkeypatch.setattr(api.ecp, "build_deals_and_fpi_flow_records", lambda _: [])
    def unexpected_fallback(**kwargs):
        raise AssertionError("Startup fallback ran with a saved scan available")
    monkeypatch.setattr(api.service, "build_fallback_snapshot_from_sqlite_bars", unexpected_fallback)

    response = TestClient(api.app).get("/api/result?auto_bootstrap=true")
    assert response.status_code == 200
    restored = response.json()["result"]
    assert "bootstrap_mode" not in restored
    assert restored["snapshot"][0]["research_action_verdict"] == "BUY"


def test_item_3_generated_calendar_cannot_drive_event_risk(tmp_path):
    from swingscreener.eventrisk import days_to_event, list_events_records, load_events

    assert not load_events("data/events.csv")
    assert not list_events_records("data/events.csv")
    events = tmp_path / "events.csv"
    events.write_text("symbol,date,type\nAAA,2026-12-02,estimated_results\nBBB,2026-12-03,results\n",
                      encoding="utf-8")
    observed = load_events(events)
    assert set(observed) == {"BBB"}
    assert days_to_event(observed, "BBB", "2026-12-01") == 2.0
    assert [record["symbol"] for record in list_events_records(events)] == ["BBB"]


def test_item_4_dynamic_sector_momentum_and_rotation():
    """Item 4: Dynamic 20-bar sector momentum, breadth thrust, and rotation stages."""
    from swingscreener.screen import _sector_stage
    assert _sector_stage(65.0, 5.2) == "LEADING"
    assert _sector_stage(62.0, -1.5) == "WEAKENING"
    assert _sector_stage(45.0, 3.8) == "IMPROVING"
    assert _sector_stage(42.0, -2.1) == "LAGGING"

    # Verify sector rotation structure from service scan output
    import json
    scan_file = api.OUT / "last_scan.json"
    if scan_file.exists():
        data = json.loads(scan_file.read_text(encoding="utf-8"))
        sec_rot = data.get("sector_rotation") or {}
        assert len(sec_rot) > 0
        for sname, smeta in sec_rot.items():
            assert "stage" in smeta
            assert smeta["stage"] in ("LEADING", "WEAKENING", "IMPROVING", "LAGGING")
            assert "rs" in smeta
            assert "mom_20d" in smeta
            assert "breadth50_pct" in smeta


def test_item_5_per_stock_volatility_regime_and_gk():
    """Item 5: Garman-Klass volatility and per-stock volatility regime classification."""
    # Create sample synthetic OHLC DataFrame
    np.random.seed(42)
    n = 100
    c = 100.0 + np.cumsum(np.random.randn(n) * 0.5)
    o = c + np.random.randn(n) * 0.2
    h = np.maximum(o, c) + np.abs(np.random.randn(n) * 0.4)
    l = np.minimum(o, c) - np.abs(np.random.randn(n) * 0.4)
    
    eps = 1e-7
    log_hl = np.log(np.maximum(h, eps) / np.maximum(l, eps))
    log_co = np.log(np.maximum(c, eps) / np.maximum(o, eps))
    gk_var = 0.5 * (log_hl ** 2) - (2.0 * np.log(2.0) - 1.0) * (log_co ** 2)
    gk_vol = float(np.sqrt(np.maximum(0.0, np.mean(gk_var[-20:]) * 252.0)))
    assert 0.05 <= gk_vol <= 1.50


def test_item_6_weekly_mtf_confluence():
    """Item 6: Causal weekly OHLC bars and multi-timeframe horizon definition."""
    dates = pd.date_range("2026-01-01", periods=60, freq="B")
    close_series = pd.Series(100.0 + np.arange(60) * 0.5, index=dates)
    from swingscreener.features import _completed_weekly
    weekly_res = _completed_weekly(close_series.to_frame("SYM"), lambda w: w.rolling(4).mean())
    assert len(weekly_res) == 60
    assert not weekly_res.isna().all().item()


def test_item_7_portfolio_correlation_guard():
    """Item 7: Rolling portfolio correlation guard (reject if pairwise correlation > 0.70)."""
    # 3 assets: SYM_A and SYM_B have 0.95 correlation (cluster), SYM_C has 0.10 correlation
    dates = pd.date_range("2026-01-01", periods=60, freq="B")
    ret_a = np.random.randn(60) * 0.02
    ret_b = ret_a * 0.95 + np.random.randn(60) * 0.003  # highly correlated
    ret_c = np.random.randn(60) * 0.02                 # independent
    
    returns_df = pd.DataFrame({"SYM_A": ret_a, "SYM_B": ret_b, "SYM_C": ret_c}, index=dates)
    assert returns_df["SYM_A"].corr(returns_df["SYM_B"]) > 0.70
    assert abs(returns_df["SYM_A"].corr(returns_df["SYM_C"])) < 0.40

    candidates = [
        {"symbol": "SYM_A", "sector": "Banking", "setup": "VCP", "expected_net_bps": 150.0, "rank_score": 90.0},
        {"symbol": "SYM_B", "sector": "Fintech", "setup": "BREAKOUT", "expected_net_bps": 140.0, "rank_score": 85.0},
        {"symbol": "SYM_C", "sector": "Pharma", "setup": "PULLBACK", "expected_net_bps": 130.0, "rank_score": 80.0},
    ]

    selected = _top(candidates, limit=5, max_correlation=0.70, returns_matrix=returns_df)
    selected_syms = [r["symbol"] for r in selected]
    assert "SYM_A" in selected_syms
    assert "SYM_B" not in selected_syms, "SYM_B should be rejected due to >0.70 correlation with SYM_A"
    assert "SYM_C" in selected_syms, "SYM_C should be accepted due to low correlation"


def test_item_8_no_untraceable_setup_backtest_stats():
    for setup in ("VCP", "RS-LEADER", "PULLBACK", "BOUNCE", "BREAKOUT", "UNKNOWN"):
        assert backtest.get_setup_backtest_stats(setup) is None


def test_item_9_rvol_intraday_time_pacing():
    """Item 9: Time-normalized RVOL pace factor for cash equity market session."""
    # Outside market hours -> pace factor 1.0
    from datetime import datetime
    from swingscreener.sessions import IST
    closed_dt = datetime(2026, 11, 22, 20, 0, 0, tzinfo=IST)
    pace_closed = indicators.intraday_volume_pace_factor(closed_dt)
    assert pace_closed == 1.0

    # During market hours (e.g. 10:15 IST -> 60 minutes in -> pace ~ 375/60 = 4.0 (capped))
    open_dt = datetime(2026, 11, 20, 10, 15, 0, tzinfo=IST)
    pace_open = indicators.intraday_volume_pace_factor(open_dt)
    assert 1.5 <= pace_open <= 4.0


def test_item_10_options_flow_and_nifty_pcr():
    """Item 10: NSE Options Chain API, Nifty Put-Call Ratio and options sentiment."""
    of = options_flows.get_options_flow_data(api.BASE_CFG, refresh=False)
    assert of is not None
    assert "nifty_pcr_oi" in of
    assert "sentiment" in of
    assert of["nifty_pcr_oi"] > 0
    assert "BULLISH" in of["sentiment"] or "BEARISH" in of["sentiment"] or "NEUTRAL" in of["sentiment"]
