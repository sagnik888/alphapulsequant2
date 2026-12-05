"""Regression & integration tests for the 237 F&O & Multi-Horizon Intraday/BTST/Swing Engine."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pandas as pd
from fastapi.testclient import TestClient

import api
from swingscreener import fno, service
from swingscreener.config import Config
from swingscreener.universe import load_universe


ROOT = Path(__file__).resolve().parents[1]


def test_fno_237_list_completeness_and_universe_resolution():
    rows = fno.load_fno_stocks()
    assert len(rows) == 237
    assert [r["fno_rank"] for r in rows] == list(range(1, 238))
    assert all(isinstance(r["lot_size"], int) and r["lot_size"] > 0 for r in rows)

    inst_all, _, _ = load_universe(str(ROOT / "indian_stocks_3226_sorted_by_mcap.csv"))
    univ_syms = {i.key.upper() for i in inst_all}
    idx = fno.fno_symbol_index(rows)

    for r in rows:
        usym = r["universe_symbol"].upper()
        assert usym in univ_syms, f"{usym} ({r['fno_symbol']}) missing from 3226 universe"
        for alt in r.get("alt_symbols") or ():
            assert alt.upper() in univ_syms

    # Verify the 4 renamed/demerged corporate mappings explicitly
    assert idx["WAAREE"]["universe_symbol"] == "WAAREEENER"
    assert idx["VISHALMART"]["universe_symbol"] == "VMM"
    assert idx["PEL"]["universe_symbol"] == "PIRAMALFIN"
    assert idx["TATAMOTORS"]["universe_symbol"] == "TMPV"
    assert "TMCV" in idx


def test_fno_empty_daily_scan_returns_awaiting_status():
    res = fno.build_obos_fno_intelligence(None, None)
    assert res["status"] == "AWAITING_DAILY_SCAN"
    assert res["data_mode"] == "AWAITING_DAILY_SCAN"
    assert res["fno_summary"]["total_fno_list"] == 237
    assert res["fno_execution_enabled"] is False


def test_fno_and_universe_multihorizon_scoring_and_trade_plans():
    daily_scan = {
        "asof": "2026-11-25",
        "snapshot": [
            # Strong F&O BTST + Intraday ORB long
            {
                "symbol": "RELIANCE", "name": "Reliance Industries", "sector": "Energy",
                "sub_industry": "Integrated Oil & Gas", "price": 1400.0, "ret1": 2.4, "ret5": 4.1,
                "trend": "up", "setup": "STAGE2-WATCH", "score": 74.0, "atr14": 28.0, "atr_pct": 2.0,
                "atr_ratio": 0.85, "close_pos": 0.92, "rvol": 1.65, "rsi14": 63.0, "rsi2": 82.0,
                "ext_atr": 1.1, "rs_pct": 85.0, "rs_resid": 78.0, "adx14": 31.0,
                "di_plus14": 32.0, "di_minus14": 14.0, "squeeze_on": True, "pocket_pivot": True,
                "vcp_confirmed": True, "est_win_prob": 0.64, "turnover_cr": 1800.0,
                "overnight_gap_p90_bps": 120.0, "event_days": 20.0, "ext_label": "TRENDING / NEUTRAL",
            },
            # Strong F&O Swing dip pullback (using corporate-mapped WAAREEENER)
            {
                "symbol": "WAAREEENER", "name": "Waaree Energies", "sector": "Industrials",
                "sub_industry": "Renewables", "price": 2400.0, "ret1": -0.6, "ret5": -2.5,
                "trend": "up", "setup": "PULLBACK", "score": 68.0, "atr14": 70.0, "atr_pct": 2.9,
                "atr_ratio": 0.88, "close_pos": 0.45, "rvol": 1.15, "rsi14": 51.0, "rsi2": 12.0,
                "ext_atr": -0.3, "rs_pct": 88.0, "rs_resid": 75.0, "adx14": 27.0,
                "di_plus14": 26.0, "di_minus14": 17.0, "est_win_prob": 0.61, "turnover_cr": 420.0,
                "overnight_gap_p90_bps": 150.0, "event_days": None, "ext_label": "BUY-THE-DIP",
            },
            # F&O Bearish Short-Watch + STBT weak close
            {
                "symbol": "SUZLON", "name": "Suzlon Energy", "sector": "Industrials",
                "sub_industry": "Power Equipment", "price": 50.0, "ret1": -3.1, "ret5": -6.0,
                "trend": "down", "setup": "AVOID-DOWNTREND", "score": 25.0, "atr14": 2.0, "atr_pct": 4.0,
                "atr_ratio": 1.1, "close_pos": 0.12, "rvol": 1.45, "rsi14": 34.0, "rsi2": 78.0,
                "ext_atr": 0.2, "rs_pct": 20.0, "rs_resid": 22.0, "adx14": 28.0,
                "di_plus14": 12.0, "di_minus14": 34.0, "est_win_prob": 0.35, "turnover_cr": 300.0,
                "overnight_gap_p90_bps": 180.0, "event_days": None, "ext_label": "RALLY IN DOWNTREND",
            },
            # Non-F&O cash stock (should appear in universe_horizons ONLY, not fno_horizons)
            {
                "symbol": "CENTUM", "name": "Centum Electronics", "sector": "Capital Goods",
                "sub_industry": "EMS", "price": 1800.0, "ret1": 4.2, "ret5": 9.0,
                "trend": "up", "setup": "BREAKOUT", "is_triggered": True, "score": 82.0,
                "atr14": 54.0, "atr_pct": 3.0, "atr_ratio": 0.85, "close_pos": 0.96, "rvol": 2.1,
                "rsi14": 66.0, "rsi2": 80.0, "ext_atr": 1.2, "rs_pct": 94.0, "rs_resid": 86.0,
                "adx14": 35.0, "di_plus14": 35.0, "di_minus14": 10.0, "pocket_pivot": True,
                "est_win_prob": 0.68, "turnover_cr": 60.0, "overnight_gap_p90_bps": 140.0,
                "event_days": 30.0, "ext_label": "TRENDING / NEUTRAL",
            },
        ],
    }
    intraday_scan = {
        "at": "11:15 IST",
        "meta": {"scope": "FNO_237"},
        "observations": [
            {
                "key": "RELIANCE", "price": 1405.0, "chg_pct": 2.5, "rsi15": 68.0,
                "vwap_atr": 1.1, "orb": "UP", "rvol_t": 1.8, "atr": 9.0,
                "bar_status": "HISTORICAL", "bar_time": "11:00",
            },
        ],
    }

    res = fno.build_obos_fno_intelligence(daily_scan, intraday_scan, holdings={"SUZLON": 100})
    assert res["status"] == "READY"
    assert res["data_mode"] == "RESEARCH_DAILY_EOD_AND_15M"

    # Cash stock CENTUM must NOT leak into fno_horizons, MUST be eligible in universe_horizons
    fno_btst_syms = {r["symbol"] for r in res["fno_horizons"]["btst"]["buy"]}
    univ_btst_syms = {r["symbol"] for r in res["universe_horizons"]["btst"]["buy"]}
    assert "RELIANCE" in fno_btst_syms
    assert "CENTUM" not in fno_btst_syms
    assert "CENTUM" in univ_btst_syms

    # Verify Intraday 15m ORB long & BTST/Swing plans have consistent stop/target bounds
    rel_intra = res["fno_horizons"]["intraday"]["buy"][0]
    assert rel_intra["symbol"] == "RELIANCE"
    assert rel_intra["setup"] == "15M_ORB_CONTINUATION"
    assert rel_intra["stop"] < rel_intra["entry_low"] <= rel_intra["entry_high"] < rel_intra["target"]
    assert rel_intra["lot_size"] == 500
    assert rel_intra["lot_value_lakh"] > 0

    # WAAREEENER swing dip-pullback present & corporate alias resolved
    waaree_row = next(r for r in res["fno_rows"] if r["universe_symbol"] == "WAAREEENER")
    assert waaree_row["fno_symbol"] == "WAAREE"
    assert waaree_row["lot_size"] == 175
    assert waaree_row["best_horizon"] == "swing"

    # Bearish SUZLON short_candidate & sell_held
    assert any(r["symbol"] == "SUZLON" for r in res["fno_horizons"]["swing"]["short_candidate"])
    assert any(r["symbol"] == "SUZLON" for r in res["fno_horizons"]["intraday"]["sell_held"])


def test_service_prioritizes_fno_and_respects_fno_only_without_breaking_watch(tmp_path, monkeypatch):
    inst_all, _, _ = load_universe(str(ROOT / "indian_stocks_3226_sorted_by_mcap.csv"))
    snap = pd.DataFrame([
        {"key": "NON_FNO_TOP", "name": "CashCo", "nse": "NON_FNO_TOP", "turnover_cr": 9999.0, "trend": "up"},
        {"key": "RELIANCE", "name": "Reliance", "nse": "RELIANCE", "turnover_cr": 500.0, "trend": "up"},
        {"key": "WAAREEENER", "name": "Waaree", "nse": "WAAREEENER", "turnover_cr": 50.0, "trend": "up"},
    ])
    monkeypatch.setattr(service, "_snap_file", lambda cfg: tmp_path / "missing_snap.pkl")
    monkeypatch.setattr(service, "_LAST", {"snap_map": {r["key"]: r for r in snap.to_dict("records")}})
    out = service._build_default_liquid_snap(Config(cache_dir=str(tmp_path)), inst_all, top=250)
    top_keys = list(out["key"])
    assert "RELIANCE" in top_keys
    assert "WAAREEENER" in top_keys
    # F&O prioritized ahead of non-F&O regardless of lower turnover
    assert top_keys.index("WAAREEENER") < top_keys.index("NON_FNO_TOP")

    # Test fno_only=True strictly passes F&O symbols to provider chain
    captured = []
    monkeypatch.setattr(service, "build_chain", lambda *a: SimpleNamespace(
        fetch_intraday=lambda inst, *args, **kwargs: captured.append([i.key for i in inst]) or {}
    ))
    monkeypatch.setattr(service, "_load_sqlite_bars", lambda *a, **k: None)
    res = service.intraday(Config(cache_dir=str(tmp_path)), fno_only=True)
    assert res["meta"]["scope"] == "FNO_237"
    assert len(captured[0]) >= 237


def test_api_fno_analysis_endpoint_and_ui_elements(monkeypatch):
    monkeypatch.setitem(api.J, "scan", {"result": {"asof": "2026-11-25", "snapshot": [
        {"symbol": "TCS", "name": "TCS", "sector": "IT", "price": 3500.0, "ret1": 1.8, "trend": "up",
         "setup": "STAGE2-WATCH", "score": 70.0, "atr14": 60.0, "close_pos": 0.85, "rvol": 1.3,
         "turnover_cr": 900.0, "overnight_gap_p90_bps": 100.0}
    ]}})
    monkeypatch.setitem(api.J, "intra", {"result": None})
    monkeypatch.setattr(api, "_shortlist_holdings", lambda: {"TCS": 50})
    client = TestClient(api.app, base_url="http://127.1.0.1:6080")

    pub = client.get("/api/fno/analysis")
    assert pub.status_code == 200
    body = pub.json()
    assert body["fno_summary"]["total_fno_list"] == 237
    assert body["fno_horizons"]["btst"]["buy"][0]["symbol"] == "TCS"
    # Public call must never expose paper holdings
    assert body["fno_horizons"]["intraday"]["sell_held"] == []

    html = (ROOT / "webapp" / "index.html").read_text(encoding="utf-8")
    for elem_id in (
        "btnScanFno237", "btnHorizonScopeFno", "btnHorizonScopeUniverse", "btnHorizonScopeLive",
        "researchHorizonRows", "btnObosScopeAll", "btnObosScopeFno",
        "fnoEnginePanel", "fnoSummaryBar", "fnoDirFilter", "fnoSearchInput", "fnoSortSelect", "fnoTableBody",
    ):
        assert f'id="{elem_id}"' in html
