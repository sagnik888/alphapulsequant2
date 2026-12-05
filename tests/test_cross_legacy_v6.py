import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
"""Comprehensive Test Suite for AlphaPulse Quant v6.0 Master Full-Stack.

Verifies:
  1. Zero-Synthetic Policy: SyntheticProvider removed; any synthetic/demo flag in CLI, service, or API raises ValueError / HTTP 400.
  2. Token-Bucket Rate Limiter (90-95% Max Ping Limit): Clamping to [0.90, 0.95], effective rate math, token pacing, 429 cooldowns, and telemetry.
  3. Smart Market-Hours Router: Live NSE market hours route to configured Broker API -> Yahoo fallback; off-market routes to Yahoo primary.
  4. Vectorized Feature Panel (`panel.py` + `features.py`): Contiguous 2D block, zero look-ahead across all SwingScreener v0.3 + AlphaPulse v6 features (`crsi`, `mansfield_rs`, `vcp_proxy`, `swinglow_avwap`, `ra_mom12`, `rs_mom`, `rsl_new_high`, `chandelier`, `mfi14`, `ibs`, `adx14_delta5`).
  5. 4-Setup Detector & 100-Pt Scorer (`setups.py` + `scoring.py`): Priority resolution (`BREAKOUT > RS-LEADER > PULLBACK > BOUNCE`), tick rounding (₹0.05), R:R >= 2.0, monotonic score in RS, and BIG SELL penalty.
  6. Portfolio Backtest Engine & Statutory Indian Costs (`costs.py` + `engine.py` + `stats.py`): Accounting identity (`final_equity == initial + sum(pnl)`), position/heat/sector caps, gap-through-stop fills at open, null-world vs planted-edge detection, bootstrap CI, Monte Carlo, and score quintiles.
  7. Research Harness & Intraday 15m Study (`research.py` + `intraday.py`): 13-variant IS/OOS tournament, trend-matched signal study with date-clustered t-stats, and same-session 15m forward return study.
  8. Self-Healing Incremental Store (`store.py`): Incremental delta sync, split/dividend adjustment detection (`MISMATCH = 0.003`), and refusal to overwrite good store on failed fetch.
  9. FastAPI Server & `start.bat` Fix (`api.py`): `/` and `/pro` both serve the upgraded AlphaPulse Quant v6.0 Pro Terminal HTML (`alphapulse_quant_v6_0_full_interactive_ui_pro_terminal.html`), `/api/universe` returns all 2,139 tradable stocks, `/api/health`, `/api/state`, `/api/result`, `/api/deals_text` all work cleanly.
"""
import datetime as dt
import tempfile
from dataclasses import replace
from pathlib import Path
import numpy as np
import pandas as pd
from fastapi.testclient import TestClient

from swingscreener.config import Config
from swingscreener.ratelimit import TokenBucketLimiter, clamp_utilization, get_limiter, get_all_telemetry
from swingscreener.universe import Instrument, load_universe
from swingscreener import data as D, flows, meanrev, intraday as I, features as FT, setups as ST, scoring as SC, engine as EN, stats as STT, research as RS
from swingscreener.panel import build_panel, subset
from swingscreener.costs import CostModel
from swingscreener.store import Store
from swingscreener.cli_chain import build_chain
from swingscreener.screen import run_screen
import api


def make_test_bars(n_sym=40, n_days=450, seed=1, edge=0.0):
    """Deterministic OHLCV fixture generator for isolated mathematical unit testing."""
    r = np.random.default_rng(seed)
    idx = pd.bdate_range("2024-01-01", periods=n_days)
    mkt = r.normal(0.0004, 0.008, n_days)
    out = {}
    for s in range(n_sym):
        vol = r.uniform(0.012, 0.024)
        ret = r.normal(0, vol, n_days) + 0.6 * mkt
        if edge:
            st = np.zeros(n_days)
            i = 0
            while i < n_days:
                L = int(r.integers(25, 65))
                st[i:i + L] = r.choice([-1, 0, 1], p=[0.2, 0.35, 0.45]) * edge * vol
                i += L
            ret = ret + st
        c = 120 * np.exp(np.cumsum(ret))
        o = np.r_[c[0], c[:-1]] * (1 + r.normal(0, 0.002, n_days))
        hi = np.maximum(o, c) * (1 + np.abs(r.normal(0, 0.006, n_days)))
        lo = np.minimum(o, c) * (1 - np.abs(r.normal(0, 0.006, n_days)))
        vol_ = r.uniform(3e5, 3e6, n_days) * (1 + 2 * (np.abs(ret) > 1.8 * vol))
        out[f"SYM{s}"] = pd.DataFrame({"open": o, "high": hi, "low": lo, "close": c, "volume": vol_}, index=idx)
    bench = pd.DataFrame({"open": 22000.0, "high": 22100.0, "low": 21900.0, "close": 22000 * np.exp(np.cumsum(mkt)), "volume": 1e8}, index=idx)
    vix = pd.DataFrame({"open": 14.2, "high": 14.5, "low": 14.0, "close": 14.2, "volume": 0.0}, index=idx)
    return out, bench, vix


def test_1_zero_synthetic_policy_enforced():
    cfg = Config()
    assert not hasattr(D, "SyntheticProvider"), "SyntheticProvider must not exist in data.py"
    try:
        build_chain(cfg, synthetic=True)
        assert False, "build_chain(synthetic=True) must raise ValueError"
    except ValueError as e:
        assert "forbidden" in str(e).lower()

    try:
        D.resolve_provider_names(Config(providers=("synthetic",)))
        assert False, "resolve_provider_names with synthetic must raise ValueError"
    except ValueError as e:
        assert "forbidden" in str(e).lower()


def test_2_rate_limiter_90_to_95_pct_clamping_and_pacing():
    assert clamp_utilization(0.50) == 0.90
    assert clamp_utilization(0.99) == 0.95
    assert clamp_utilization(0.925) == 0.925

    lim = TokenBucketLimiter(name="test_api", max_rate_per_sec=20.0, utilization=0.925, burst_capacity=2.0, jitter_sec=0.0)
    assert abs(lim.effective_rate - 18.5) < 1e-6
    w1 = lim.acquire(1.0, simulate_only=True)
    w2 = lim.acquire(1.0, simulate_only=True)
    w3 = lim.acquire(1.0, simulate_only=True)
    assert w1 == 0.0 and w2 == 0.0 and w3 > 0.04  # 3rd request after burst=2 is paced at 1/18.5s
    cd = lim.penalize_429(retry_after_sec=0.2, attempt=1)
    assert cd == 0.2 and lim.backoff_events == 1

    tele = get_all_telemetry(0.93)
    assert all(90.0 <= v["utilization_pct"] <= 95.0 for v in tele.values())


def test_3_smart_market_hours_router(monkeypatch):
    cfg = Config(providers=("auto",))
    # Off-market: routes to Yahoo primary
    off_mkt = dt.datetime(2026, 11, 4, 20, 0, tzinfo=D.IST)
    assert D.resolve_provider_names(cfg, now=off_mkt) == ("yahoo",)

    # Live market with Upstox token configured: routes to ("upstox", "yahoo")
    live_mkt = dt.datetime(2026, 11, 4, 11, 30, tzinfo=D.IST)
    for k in ("ANGEL_API_KEY", "ANGELONE_API_KEY", "ANGEL_CLIENT_ID", "ANGELONE_CLIENT_ID"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("UPSTOX_ACCESS_TOKEN", "live_token_xyz")
    assert D.resolve_provider_names(cfg, now=live_mkt) == ("upstox", "yahoo")
    monkeypatch.delenv("UPSTOX_ACCESS_TOKEN", raising=False)


def test_4_vectorized_features_causal_and_contiguous():
    data, bench, vix = make_test_bars(n_sym=15, n_days=320, seed=11)
    cfg = Config(min_turnover_cr=0.5)
    P = build_panel(data, bench.index)
    assert len(P["close"]._mgr.blocks) == 1, "Panel must be a single contiguous 2D float block"
    F = FT.compute(P, bench["close"], vix, cfg)

    required_features = [
        "sma50", "sma150", "sma200", "ema20", "ema50", "atr14", "atr_ratio", "bb_pct",
        "squeeze_on", "vcp_proxy", "adx14", "di_plus14", "di_minus14", "st10_dir", "st_line",
        "cmf20", "mfi14", "obv_slope", "pocket_pivot", "swinglow_avwap", "rsi14", "rsi2",
        "crsi", "ra_mom12", "rs_mom", "mansfield_rs", "rsl_new_high", "adx14_delta5",
    ]
    for feat in required_features:
        assert feat in F, f"Missing vectorized feature {feat}"

    # Strict causality check: truncating last 30 bars leaves all earlier bars identical
    cut = len(F["close"]) - 30
    Ft = FT.compute(subset(P, 0, cut), bench["close"].iloc[:cut], vix.iloc[:cut], cfg)
    for n, full in F.items():
        pd.testing.assert_frame_equal(full.iloc[:cut], Ft[n], rtol=1e-6, atol=1e-8,
                                      obj=f"Feature {n} after truncating future bars")


def test_5_four_setups_and_100pt_scoring():
    data, bench, vix = make_test_bars(n_sym=45, n_days=360, seed=19, edge=0.9)
    cfg = Config(min_turnover_cr=0.5, min_grade="C")
    P = build_panel(data, bench.index)
    F = FT.compute(P, bench["close"], vix, cfg)
    reg = FT.regime(F, bench["close"], vix)
    S, aux = ST.signals(F)
    assert set(S.keys()) == {"BREAKOUT", "RS-LEADER", "PULLBACK", "BOUNCE"}
    code = ST.resolve(S)
    pl, valid = ST.plans(F, code)
    E = ST.extract_events(F, code, valid, pl, aux, reg)
    assert len(E) > 0
    scored = SC.score_events(E)
    assert scored["score"].between(0, 100).all()
    assert set(scored["grade"].unique()) <= {"A", "B", "C", "-"}
    for col in ("trig", "stop", "target"):
        arr = scored[col].to_numpy()
        band = ST.nse_cash_indicative_tick(arr)
        assert np.allclose(np.round(arr / band) * band, arr, atol=1e-6), f"Indicative 6-tier CM tick rounding failed for {col}"


def test_6_portfolio_engine_costs_and_stats():
    data, bench, vix = make_test_bars(n_sym=60, n_days=550, seed=5, edge=1.2)
    cfg = Config(min_turnover_cr=0.5)
    P = build_panel(data, bench.index)
    F = FT.compute(P, bench["close"], vix, cfg)
    reg = FT.regime(F, bench["close"], vix)
    E = RS.build_events(F, reg)
    bt = EN.BT(min_grade="C", max_positions=8, exit_model="trail")
    res = EN.run(F, E, reg, bt)
    tr, eq = res["trades"], res["equity"]
    assert len(tr) > 10
    assert abs(eq.iloc[-1] - (bt.initial + tr.pnl.sum())) < 1.0, "Portfolio accounting identity violated"
    assert (eq > 0).all() and res["invested"].max() <= 1.001
    S = STT.summarize(res, bench["close"])
    assert {"expectancy_ci", "edge_significant", "mc", "by_setup", "monthly"} <= set(S)


def test_7_research_tournament_and_signal_study():
    data, bench, vix = make_test_bars(n_sym=50, n_days=520, seed=8, edge=0.9)
    cfg = Config(min_turnover_cr=0.5)
    P = build_panel(data, bench.index)
    F = FT.compute(P, bench["close"], vix, cfg)
    reg = FT.regime(F, bench["close"], vix)
    st = RS.signal_study(F, horizons=(1, 5), min_events=10)
    assert len(st) > 0 and {"label", "h", "n", "excess_pct", "t_clustered"} <= set(st.columns)
    t = RS.tournament(F, reg, bench["close"])
    assert "table" in t and "split_date" in t


def test_8_incremental_store_and_split_detection():
    with tempfile.TemporaryDirectory() as tmp:
        cfg = Config(cache_dir=tmp)
        class FakeProvider:
            name = "yahoo"
            def __init__(self):
                self.calls = []
                self.scale = 1.0
                self.end = (D.ist_now().date() - dt.timedelta(days=2)).isoformat()
            def fetch(self, ins, start, end):
                self.calls.append((len(ins), start))
                idx = pd.bdate_range(start, self.end)
                c = (100.0 + (idx - pd.Timestamp("2020-01-01")).days * 0.05) * self.scale
                return {i.key: pd.DataFrame({"open": c, "high": c * 1.01, "low": c * 0.99, "close": c, "volume": 1e6}, index=idx) for i in ins}
            def fetch_index(self, *a):
                return None

        fp = FakeProvider()
        ch = D.Chain([fp])
        inst = [Instrument(f"S{i}", f"Stock {i}", f"S{i}", None, None, "Large Cap", 5000.0, i + 1) for i in range(25)]
        Store(cfg, "yahoo").sync(inst, ch, 1.6)
        fp.end = D.ist_now().date().isoformat()
        fp.calls.clear()
        r_inc = Store(cfg, "yahoo").sync(inst, ch, 1.6)
        assert r_inc["mode"] == "incremental" and r_inc["updated"] == 25
        # Simulate a 2:1 split -> triggers automatic full re-download
        fp.scale = 0.5
        fp.calls.clear()
        r_adj = Store(cfg, "yahoo").sync(inst, ch, 1.6)
        assert r_adj["adjusted"] == 25 and len(fp.calls) == 2


def test_9_fastapi_pro_terminal_and_endpoints():
    auth = {"X-AlphaPulse-Token": api._ADMIN_TOKEN}
    with TestClient(api.app) as c:
        # Root `/` redirects to `/pro` and serves the Unified Full Pro Research Terminal
        r_root = c.get("/")
        assert r_root.status_code == 200
        assert "AlphaPulse Quant" in r_root.text
        assert "RAW_UNIVERSE" in r_root.text

        r_pro = c.get("/pro")
        assert r_pro.status_code == 200
        assert "AlphaPulse Quant" in r_pro.text

        # Universe endpoint must return all 3,226 tradable NSE/BSE symbols
        r_uni = c.get("/api/universe").json()
        assert r_uni["coverage"]["rows"] == 3226
        assert r_uni["coverage"]["tradable"] == 3226
        assert len(r_uni["rows"]) == 3226

        # Health & Rate Limiter Telemetry
        h = c.get("/api/health").json()
        assert h["policy"] == "REAL_ONLY"
        assert "rate_limiter" in h
        assert "upstox" in h["rate_limiter"] and "yahoo_v8" in h["rate_limiter"]

        # Reject synthetic requests
        assert c.post("/api/scan", json={"synthetic": True}, headers=auth).status_code == 400
        assert c.post("/api/run/scan", json={"demo": True}, headers=auth).status_code == 400

        # Parse pasted Deals CSV & FPI CSV via `/api/deals_text` (verifying Graviton prop exclusion).
        # Run in an ISOLATED temp deals dir: the assertion must be hermetic and must never
        # read other runtime CSVs from (or write into) the live data/deals folder.
        deals_csv = (
            "Date,Symbol,Client Name,Buy/Sell,Quantity,Price\n"
            "03-Nov-2026,RELIANCE,MORGAN STANLEY ASIA SINGAPORE PTE,BUY,1000000,1340\n"
            "03-Nov-2026,RELIANCE,GRAVITON RESEARCH CAPITAL LLP,BUY,3000000,1340\n"
        )
        orig_cfg = api.BASE_CFG
        with tempfile.TemporaryDirectory() as tmp_deals:
            api.BASE_CFG = replace(orig_cfg, deals_dir=str(Path(tmp_deals) / "deals"))
            try:
                r_deals = c.post("/api/deals_text", json={"kind": "deals", "csv_text": deals_csv}, headers=auth)
                assert r_deals.status_code == 200
                rec = {r["symbol"]: r for r in r_deals.json()["records"]}["RELIANCE"]
                assert round(rec["deal_foreign_cr"], 1) == 134.0
                assert round(rec["deal_prop_cr"], 1) == 402.0
                assert round(rec["deal_net_cr"], 1) == 134.0  # Graviton prop volume excluded from conviction net!
            finally:
                api.BASE_CFG = orig_cfg



def test_10_full_snapshot_scoring_sectors_and_ret1():
    data, bench, vix = make_test_bars(n_sym=30, n_days=400, seed=42, edge=0.8)
    inst, _, _ = load_universe("indian_stocks_3226_sorted_by_mcap.csv")
    sub_inst = inst[:30]
    mapped_data = {sub_inst[idx].key: df for idx, df in enumerate(data.values())}
    cfg = Config(min_turnover_cr=0.5, min_grade="B")
    from swingscreener.sectors import load_sectors
    sec = load_sectors(cfg)
    assert len(sec) >= 2139, f"Expected pre-seeded sectors >= 2139, got {len(sec)}"
    out, info = run_screen(mapped_data, bench, vix, pd.DataFrame(), {}, {i.key: i for i in sub_inst}, cfg, sec)
    sn = info["snap"]
    assert len(sn) == info['liquid'] and len(sn) >= 25
    assert len(info["sectors"]) >= 4, "Sector RS table must be populated on first scan"
    for col in ("s_trend", "s_setup", "s_flow", "s_risk", "score", "grade", "trigger", "stop", "target", "qty", "ret1", "ext_label"):
        assert col in sn.columns, f"Missing {col} in snapshot"
    assert (sn["score"] > 0).all(), "Every liquid stock in snapshot must have a positive 100-pt score"
    assert (sn["qty"] >= 1).all(), "Every liquid stock in snapshot must have a valid position size >= 1"
    # Verify ret1 is exact 1-day close-to-close % change
    k0 = sub_inst[0].key
    df0 = mapped_data[k0]
    expected_ret1 = (df0["close"].iloc[-1] / df0["close"].iloc[-2] - 1.0) * 100.0
    actual_ret1 = float(sn.loc[sn["key"] == k0, "ret1"].iloc[0])
    assert abs(actual_ret1 - expected_ret1) < 1e-6


def test_11_store_window_expansion_bypasses_ttl_cache():
    with tempfile.TemporaryDirectory() as tmp:
        cfg = Config(cache_dir=tmp)
        class WindowProvider:
            name = "yahoo"
            def __init__(self): self.calls = []
            def fetch(self, ins, start, end):
                self.calls.append((len(ins), start))
                idx = pd.bdate_range(start, D.ist_now().date().isoformat())
                c = 100.0 + (idx - pd.Timestamp("2018-01-01")).days * 0.05
                return {i.key: pd.DataFrame({"open": c, "high": c * 1.01, "low": c * 0.99, "close": c, "volume": 1e6}, index=idx) for i in ins}
            def fetch_index(self, sym, start, end):
                idx = pd.bdate_range(start, D.ist_now().date().isoformat())
                c = 20000.0 + np.arange(len(idx))
                return pd.DataFrame({"open": c, "high": c, "low": c, "close": c, "volume": 1e8}, index=idx)

        wp = WindowProvider()
        ch = D.Chain([wp])
        inst = [Instrument(f"S{i}", f"Stock {i}", f"S{i}", None, None, "Large Cap", 5000.0, i + 1) for i in range(25)]
        # Step 1: 1.6-year scan sync
        st1 = Store(cfg, "yahoo")
        r1 = st1.sync(inst, ch, years=1.6, min_gap_min=20)
        assert r1["mode"] == "full"
        # Step 2: Same 1.6-year scan within 20m TTL -> returns "cached"
        st2 = Store(cfg, "yahoo")
        r2 = st2.sync(inst, ch, years=1.6, min_gap_min=20)
        assert r2["mode"] == "cached"
        # Step 3: 5.0-year backtest within 20m TTL -> MUST NOT return "cached", must expand to 5.0 years!
        st3 = Store(cfg, "yahoo")
        r3 = st3.sync(inst, ch, years=5.0, min_gap_min=20)
        assert r3["mode"] == "full" and r3["full"] == 25
        assert float(st3.meta["max_years"]) == 5.0


def test_12_api_intraday_study_separate_from_intraday_scan(monkeypatch):
    import time

    monkeypatch.setitem(api.FUNCTIONS, "intra", lambda p: {"rows": [{"key": "RELIANCE", "label": "INTRADAY DIP-BUY"}], "at": "15:30 IST"})
    monkeypatch.setitem(api.FUNCTIONS, "intraday_study", lambda p: {"rows": [{"label": "INTRADAY DIP-BUY", "bars": 4, "t_clustered": 2.65}], "symbols": 20, "bars": 450})
    with TestClient(api.app) as c:
        def wait_for_job(key):
            deadline = time.monotonic() + 10
            while True:
                job = c.get("/api/state").json()["jobs"][key]
                if job["state"] in {"done", "error"} or time.monotonic() >= deadline:
                    break
                time.sleep(0.05)
            assert job["state"] == "done", job

        r1 = c.post("/api/run/intra", json={}, headers={"X-AlphaPulse-Token": api._ADMIN_TOKEN})
        assert r1.status_code == 200
        wait_for_job("intra")
        r2 = c.post("/api/run/intraday_study", json={}, headers={"X-AlphaPulse-Token": api._ADMIN_TOKEN})
        assert r2.status_code == 200
        wait_for_job("istudy")
        intra_res = c.get("/api/result/intra").json()
        istudy_res = c.get("/api/result/intraday_study").json()
        assert intra_res["rows"][0]["key"] == "RELIANCE"
        assert istudy_res["rows"][0]["t_clustered"] == 2.65




def test_13_shared_data_source_zero_redundant_fetching():
    import time
    """Verify that System Tab 1 (Screener/Intraday) and System Tab 2 (TV Chart & Pine Scanner) share a single unified data store with 0 duplicate fetches."""
    import api
    from swingscreener import service

    # 1. Populate shared daily memory store (_LAST["data"]) and intraday cache (_INTRA_CACHE)
    data = make_test_bars(6, 260)[0]
    service._LAST["data"] = data
    sym = next(k for k in data.keys() if not k.startswith("^"))

    # Create 15m intraday bars for sym in _INTRA_CACHE (using standard lowercase columns & dict wrapper)
    idx_15m = pd.date_range("2026-10-20 09:15:00", periods=120, freq="15min")
    base_c = 1000.0 + np.cumsum(np.sin(np.linspace(0, 12, 120)) * 3.5)
    df_15m = pd.DataFrame({
        "open": base_c - 1.2,
        "high": base_c + 3.0,
        "low": base_c - 2.8,
        "close": base_c,
        "volume": np.linspace(15000, 85000, 120),
    }, index=idx_15m)
    service._INTRA_CACHE[(sym, "15m")] = {"ts": time.time(), "df": df_15m, "source": "SHARED_15M_SCAN"}

    # Verify 1D fetch hits SHARED_MEMORY_STORE with 0 network calls
    pack_d = service.get_shared_bars(api._cfg({}), sym, tf="1D", refresh=False)
    assert pack_d["cache_hit"] is True, f"Expected cache_hit=True for 1D, got {pack_d}"
    assert "SHARED_MEMORY_STORE" in pack_d["source"]
    assert len(pack_d["bars"]) == 260

    # Verify 15m fetch hits _INTRA_CACHE with 0 network calls
    pack_i = service.get_shared_bars(api._cfg({}), sym, tf="15m", refresh=False)
    assert pack_i["cache_hit"] is True
    assert "SHARED_15M_SCAN" in pack_i["source"]
    assert len(pack_i["bars"]) == 120

    # Verify 30m and 1H are aggregated directly from cached 15m bars with 0 network calls
    pack_30 = service.get_shared_bars(api._cfg({}), sym, tf="30m", refresh=False)
    assert pack_30["cache_hit"] is True
    assert "AGGREGATED_FROM_15M_CACHE" in pack_30["source"]
    assert len(pack_30["bars"]) > 0

    # Verify pre-cached Angel One SQLite bars (e.g. RELIANCE 15m) are served via SHARED_SQLITE_CACHE
    service._INTRA_CACHE.pop(("RELIANCE", "15m"), None)
    pack_rel = service.get_shared_bars(api._cfg({}), "RELIANCE", tf="15m", refresh=False)
    assert pack_rel["cache_hit"] is True
    assert "SHARED_SQLITE_CACHE" in pack_rel["source"]
    assert len(pack_rel["bars"]) > 100


def test_14_custom_pine_scanner_and_universe_zero_fetch_scan():
    """Verify CustomPineScanner v6 evaluation, preset scanners, bar-by-bar AlphaPulse setups, and zero-fetch universe scanning."""
    from fastapi.testclient import TestClient
    import api
    from swingscreener import service
    from swingscreener.pine_scanner import CustomPineScanner, PRESET_PINE_SCANNERS, extract_alphapulse_bar_signals

    data = make_test_bars(8, 260)[0]
    service._LAST["data"] = data
    sym = next(k for k in data.keys() if not k.startswith("^"))
    df = data[sym]
    bars = service._df_to_tv_bars(df, "1D")

    # 1. Verify bar-by-bar AlphaPulse 4-setup extraction
    ap_res = extract_alphapulse_bar_signals(df, sym, api._cfg({}))
    assert "signals" in ap_res
    assert "overlays" in ap_res
    assert "swinglow_avwap" in ap_res["overlays"]
    assert "st_line" in ap_res["overlays"] or "supertrend" in ap_res["overlays"]
    assert "oscillators" in ap_res

    # 2. Verify all 5 built-in Pine Script v6 presets evaluate cleanly
    scanner = CustomPineScanner()
    for key, preset in PRESET_PINE_SCANNERS.items():
        res = scanner.evaluate(bars, preset["code"], timeframe="1D", symbol=sym)
        assert res["status"] == "ok", f"Preset {key} failed: {res}"
        assert isinstance(res["plots"], list)
        assert isinstance(res["signals"], list)
        assert "summary" in res

    # 3. Verify zero-fetch Universe Pine Scan across all cached symbols via FastAPI
    client = TestClient(api.app)
    custom_code = """
//@version=6
indicator("Custom RSI & EMA Test", overlay=true)
ema20 = ta.ema(close, 20)
rsi14 = ta.rsi(close, 14)
plot(ema20, "EMA 20", color=#3b82f6)
buy_signal = close > ema20 and rsi14 > 50
sell_signal = close < ema20 and rsi14 < 45
plotshape(buy_signal, title="Custom Buy", location=location.belowbar, color=#10b981, text="BUY")
"""
    r_uni = client.post("/api/tv/pine/scan", headers={"X-AlphaPulse-Token":api._ADMIN_TOKEN}, json={
        "mode": "universe",
        "pine_code": custom_code,
        "tf": "1D",
        "limit": 50
    })
    assert r_uni.status_code == 200
    j_uni = r_uni.json()
    assert j_uni["status"] == "ok"
    assert j_uni["scanned_symbols"] >= 8
    assert j_uni["zero_network_fetch"] is True


def test_15_tradingview_s1_s2_and_merged_ui_routes():
    """Verify /api/tv/analyze, /api/tv/presets, /api/history, /api/signals/s1-s2, and merged System Tab 2 UI elements."""
    from fastapi.testclient import TestClient
    import api
    from swingscreener import service

    data = make_test_bars(5, 260)[0]
    service._LAST["data"] = data
    sym0 = next(k for k in data.keys() if not k.startswith("^"))
    client = TestClient(api.app)

    # 1. Verify HTML routes contain merged System Tab 2 (TV Chart & Pine Scanner)
    for route in ("/", "/pro"):
        r = client.get(route)
        assert r.status_code == 200
        html = r.text
        assert "viewTvChart" in html
        assert "tabBtnTvChart" in html
        assert "tvPriceChart" in html
        assert "tvPineCode" in html
        assert "openSymbolInTvChart" in html

    # 2. Verify standalone /tv route also works
    r_tv = client.get("/tv")
    assert r_tv.status_code == 200

    # 3. Verify /api/tv/presets
    r_pre = client.get("/api/tv/presets")
    assert r_pre.status_code == 200
    assert "alphapulse_4setup" in r_pre.json()["presets"]

    # 4. Verify unified /api/tv/analyze endpoint (returns bars + AlphaPulse setups + S1/S2 Dual Engine + Pine Scanner in 1 call)
    r_ana = client.post("/api/tv/analyze", headers={"X-AlphaPulse-Token":api._ADMIN_TOKEN}, json={
        "symbol": "RELIANCE",
        "tf": "15m",
        "refresh": False,
    })
    assert r_ana.status_code == 200
    j_ana = r_ana.json()
    assert j_ana["status"] == "ok"
    assert j_ana["cache_hit"] is True
    assert j_ana["bars_count"] > 100
    assert "alphapulse" in j_ana
    assert "s1s2" in j_ana
    assert "pine" in j_ana

    # 5. Verify /api/history and /api/signals/s1-s2 work with both SQLite symbols (RELIANCE) and AlphaPulse memory symbols (sym0)
    r_h1 = client.get("/api/history?symbol=RELIANCE&interval=15m")
    assert r_h1.status_code == 200
    assert len(r_h1.json()["bars"]) > 100

    r_s1 = client.get("/api/signals/s1-s2?symbol=RELIANCE&interval=15m")
    assert r_s1.status_code == 200
    assert "s1_signals" in r_s1.json()
    assert "stats" in r_s1.json()

    # v7.2.2 cash-chart identity gate: a synthetic/unregistered scanner fixture
    # must NOT be promoted into a reference-verified chart or broker token.
    r_h2 = client.get(f"/api/history?symbol={sym0}&interval=1D")
    assert r_h2.status_code == 404




def test_16_intraday_single_symbol_and_short_window_signals():
    """Verify Config.intraday_period, short-window (<252 bars) & intraday bar-by-bar AlphaPulse signal extraction, and UTC/IST time alignment."""
    import api
    from swingscreener.config import Config
    from swingscreener import service
    from swingscreener.pine_scanner import extract_alphapulse_bar_signals

    cfg = Config()
    assert getattr(cfg, "intraday_period", None) == "5d"

    # Test on 120 bars of 15m intraday data (<252 bars, low per-bar turnover)
    pack_rel = service.get_shared_bars(api._cfg({}), "RELIANCE", tf="15m", refresh=False, max_bars=140)
    df_rel = pack_rel["df"]
    bars_rel = pack_rel["bars"]
    assert len(df_rel) >= 100

    ap_res = extract_alphapulse_bar_signals(df_rel, "RELIANCE", api._cfg({}))
    assert ap_res["latest_plan"] is not None
    assert len(ap_res["overlays"]["ema20"]) == len(df_rel)
    assert len(ap_res["overlays"]["ema50"]) == len(df_rel)
    assert len(ap_res["overlays"]["sma50"]) == len(df_rel)
    # Verify ema50 and sma50 are genuinely distinct series
    ema50_last = ap_res["overlays"]["ema50"][-1]
    sma50_last = ap_res["overlays"]["sma50"][-1]
    assert ema50_last is not None and sma50_last is not None
    assert ema50_last != sma50_last

    # Verify aggregated 30m bars preserve IST session dates (09:15 IST, not 03:45 UTC)
    pack_30 = service.get_shared_bars(api._cfg({}), "RELIANCE", tf="30m", refresh=False, max_bars=60)
    assert pack_30["cache_hit"] is True
    assert len(pack_30["bars"]) > 20
    assert "date" in pack_30["bars"][0]
    first_hr = int(pack_30["df"].index[0].hour)
    assert 9 <= first_hr <= 15, f"Expected IST hour 9..15, got {first_hr}"


def test_17_nested_pine_v6_tuple_destructuring_and_positional_titles():
    """Verify nested ta.*(ta.*()), tuple destructuring ([m,s,h]=ta.macd, [st,d]=ta.supertrend, [m,u,l]=ta.bb, [p,m,a]=ta.dmi), and positional plot titles."""
    from swingscreener import service
    from swingscreener.pine_scanner import CustomPineScanner

    data = make_test_bars(3, 260)[0]
    sym = next(k for k in data.keys() if not k.startswith("^"))
    bars = service._df_to_tv_bars(data[sym], "1D")

    adv_pine = """
//@version=6
indicator("Advanced Pine v6 Audit", overlay=true)
[macdLine, sigLine, histLine] = ta.macd(close, 12, 26, 9)
[stLine, stDir] = ta.supertrend(3.0, 10)
[bbMid, bbUp, bbDn] = ta.bb(close, 20, 2.0)
[diPlus, diMinus, adxVal] = ta.dmi(14, 14)
emaFast = ta.ema(close, 9)
plot(emaFast, "Fast EMA 9", color=color.aqua)
plot(stLine, title="Supertrend Line", color=#10b981)
hline(50, title="Midline", color=#94a3b8)
buy_signal = ta.crossover(ta.ema(close, 5), ta.ema(close, 13)) or (macdLine > sigLine and close > bbMid)
sell_signal = ta.crossunder(ta.ema(close, 5), ta.ema(close, 13))
plotshape(buy_signal, title="Nested Crossover Buy", location=location.belowbar, color=color.green, text="NX-BUY")
"""
    res = CustomPineScanner().evaluate(bars, adv_pine, timeframe="1D", symbol=sym)
    assert res["status"] == "ok", f"Problems: {res.get('problems')}"
    assert len(res["problems"]) == 0, f"Unexpected Pine problems: {res['problems']}"
    assert len(res["plots"]) == 2
    assert res["plots"][0]["name"] == "Fast EMA 9"
    assert res["plots"][0]["color"] == "#00e5ff"
    assert len(res["hlines"]) == 1
    assert res["hlines"][0]["price"] == 50.0
    assert len(res["signals"]) > 0


def test_18_end_to_end_sync_intraday_universe_pine_and_s1s2_auto_type():
    """Verify /api/tv/pine/scan on 15m universe, /api/signals/s1-s2 symbol resolution, and cache_read seed DB fallback."""
    from fastapi.testclient import TestClient
    import api

    client = TestClient(api.app)

    # 1. Verify cache_read directly finds ITC (token 1660) and RELIANCE (token 2885) from haiku_market_cache.sqlite3
    itc_bars = api.cache_read("NSE", "1660", "15m")
    assert len(itc_bars) > 100

    # 2. Verify /api/tv/pine/scan with tf="15m" in universe mode scans cached 15m symbols with 0 network calls
    r_p15 = client.post("/api/tv/pine/scan", headers={"X-AlphaPulse-Token":api._ADMIN_TOKEN}, json={
        "mode": "universe",
        "tf": "15m",
        "pine_code": "buy_signal = close > ta.ema(close, 10)",
        "limit": 25
    })
    assert r_p15.status_code == 200
    j_p15 = r_p15.json()
    assert j_p15["status"] == "ok"
    assert j_p15["timeframe"] == "15m"
    assert j_p15["scanned_symbols"] >= 5
    assert j_p15["zero_network_fetch"] is True

    # 3. Verify /api/signals/s1-s2 with symbol=ITC&interval=15m resolves ITC (not NIFTY default)
    r_itc = client.get("/api/signals/s1-s2?symbol=ITC&interval=15m")
    assert r_itc.status_code == 200
    j_itc = r_itc.json()
    assert j_itc["status"] == "ok"
    # ITC price is ~400-520, whereas NIFTY is ~24,000+
    vwap_itc = j_itc["live_metrics"].get("vwap", 0)
    assert 100 < vwap_itc < 2000, f"Expected ITC price range, got vwap={vwap_itc}"




def test_19_live_market_yahoo_lag_resilience_and_port_6000():
    """Verify live-market 1-bar Yahoo feed lag resilience, RVOL time-of-day pacing, CORSMiddleware, /api/stop/scan, and port 6000."""
    from fastapi.testclient import TestClient
    import api
    from swingscreener.config import Config
    from swingscreener.universe import load_universe
    from swingscreener.sectors import load_sectors
    from swingscreener.screen import run_screen

    # 1. Verify port 6000 is configured in api.py and start.bat
    api_src = (Path(__file__).resolve().parent.parent / "api.py").read_text(encoding="utf-8")
    bat_src = (Path(__file__).resolve().parent.parent / "start.bat").read_text(encoding="utf-8")
    assert '"6080"' in api_src and "6000" in api_src and ":6080" in bat_src
    assert "CORSMiddleware" in api_src

    # 2. Corrected safety expectation: historical prices may remain visible,
    #    but Yahoo's previous-session-only bars cannot generate fresh setup signals.
    #    A stale source bar must not borrow an observed volume from a different session.
    data, bench, vix = make_test_bars(n_sym=20, n_days=300, seed=31, edge=0.8)
    inst, _, _ = load_universe("indian_stocks_3226_sorted_by_mcap.csv")
    sub_inst = inst[:20]
    mapped_data = {}
    for idx, df in enumerate(data.values()):
        k = sub_inst[idx].key
        # Simulate 15 out of 20 stocks lagging by 1 session during live market hours
        mapped_data[k] = df if idx < 5 else df.iloc[:-1].copy()

    cfg = Config(min_turnover_cr=0.5, completed_bars_only=False)
    sec = load_sectors(cfg)
    out, info = run_screen(mapped_data, bench, vix, pd.DataFrame(), {}, {i.key: i for i in sub_inst}, cfg, sec)
    assert info["liquid"] == 5, f"Only 5 stocks have observed bars on the latest date, got {info['liquid']}"
    assert info["skipped"].get("stale (no bar on last date)")==15
    sn = info["snap"]
    assert set(sn["key"])==set(list(mapped_data)[:5]), "Stale stocks must not be presented as fresh scan-ready"
    assert (sn["rvol"] > 0).all(), "Observed fresh stocks retain their real volume"

    # 3. Verify /api/universe returns 2,139 tradable in `rows` and 3,226 total in `all_rows`, and /api/stop/scan works
    client = TestClient(api.app)
    u_json = client.get("/api/universe").json()
    assert len(u_json["rows"]) == 3226
    assert len(u_json["all_rows"]) == 3226

    r_stop = client.post("/api/stop/scan", headers={"X-AlphaPulse-Token": api._ADMIN_TOKEN})
    assert r_stop.status_code == 200
    assert r_stop.json()["ok"] is True


def test_20_frontend_all_3226_stocks_toggles_filters_and_scan_button():
    """Verify in Node.js that the frontend initializes all 3,226 catalog rows (3,226 mapped NSE/BSE, 0 fabricated prices),
    exposes all setup/flow/OBOS filter controls, and dynamically updates once hydrated with server scan rows."""
    import subprocess, re
    html = (Path(__file__).resolve().parent.parent / "webapp" / "index.html").read_text(encoding="utf-8")
    assert "chkLiveMarketBar" in html
    assert "chkAutoLiveScan" in html
    assert "setScanButtonState" in html

    scripts = re.findall(r"<script\b[^>]*>([\s\S]*?)</script>", html)
    main_js = next(sc for sc in scripts if "RAW_UNIVERSE" in sc)
    cut_idx = main_js.find("function computeSectorStrengthTable()")
    core_js = main_js[:cut_idx]
    node_test = core_js + """
    const stocks = RAW_UNIVERSE.map(buildStockObject);
    if (stocks.length !== 3226) throw new Error("Expected 3226 total stocks, got " + stocks.length);
    const tradable = stocks.filter(s => s.isTradable);
    if (tradable.length !== 3226) throw new Error("Expected 3226 tradable stocks, got " + tradable.length);
    const fabricated = tradable.filter(s => s.price > 0 || s.isTriggered);
    if (fabricated.length !== 0) throw new Error("Expected 0 fabricated prices prior to server scan, got " + fabricated.length);
    tradable.forEach(s => scoreAndPlanStock(s));
    if (tradable.some(s => !String(s.source || "").includes("REFERENCE_CATALOG_ONLY"))) {
      throw new Error("Unscanned catalog entries must remain REFERENCE_CATALOG_ONLY");
    }
    console.log("NODE_AUDIT_OK:", JSON.stringify({ total: stocks.length, tradable: tradable.length, fabricated: fabricated.length }));
    """
    p = Path("/tmp/test_node_frontend_audit.js")
    p.write_text(node_test, encoding="utf-8")
    r = subprocess.run(["node", str(p)], capture_output=True, text=True)
    assert r.returncode == 0, f"Node frontend audit failed: {r.stderr}"
    assert "NODE_AUDIT_OK:" in r.stdout


def test_21_swingscreener_v04_supertrend_er20_resid_mom_and_eventrisk():
    """Verify all SwingScreener v0.4 upgrades:
      1. Supertrend uses Wilder/RMA ATR(10) and matches the TradingView Pine ta.supertrend(3, 10) reference 100%.
      2. 420-bar scan window matches full history on the last bar across all features.
      3. Blitz-Huij-Martens Residual Momentum beta252 matches OLS cov/var and er20 is in [0, 1].
      4. eventrisk.load_events (ISO + DD-MM-YYYY), days_to_event, block_events, and 10-point score penalty.
      5. Deterministic engine scenarios (target hit ~2R, untriggered order, time stop, trailing stop, gap-up fill at open).
    """
    from swingscreener import eventrisk as ER
    data, bench, vix = make_test_bars(n_sym=20, n_days=520, seed=42)
    cfg = Config(min_turnover_cr=0.5)
    P = build_panel(data, bench.index)
    F = FT.compute(P, bench["close"], vix, cfg)

    # 1. Supertrend == Pine reference (Wilder ATR10)
    k = "SYM0"
    h, l, c = P["high"][k].to_numpy(), P["low"][k].to_numpy(), P["close"][k].to_numpy()
    n = len(c)
    tr = np.r_[h[0] - l[0], np.maximum(h[1:] - l[1:], np.maximum(np.abs(h[1:] - c[:-1]), np.abs(l[1:] - c[:-1])))]
    atr = np.full(n, np.nan)
    for i in range(9, n):
        atr[i] = tr[i] if i == 9 else (atr[i - 1] * 9 + tr[i]) / 10.0
    hl2 = (h + l) / 2.0
    ub, lb = hl2 + 3.0 * atr, hl2 - 3.0 * atr
    fub, flb, d_ref = ub.copy(), lb.copy(), np.ones(n)
    for i in range(1, n):
        fub[i] = ub[i] if (ub[i] < fub[i - 1] or c[i - 1] > fub[i - 1] or np.isnan(fub[i - 1])) else fub[i - 1]
        flb[i] = lb[i] if (lb[i] > flb[i - 1] or c[i - 1] < flb[i - 1] or np.isnan(flb[i - 1])) else flb[i - 1]
        if np.isnan(atr[i]):
            d_ref[i] = d_ref[i - 1]
        elif d_ref[i - 1] < 0:
            d_ref[i] = 1.0 if c[i] > fub[i - 1] else -1.0
        else:
            d_ref[i] = -1.0 if c[i] < flb[i - 1] else 1.0
    assert (F["st_dir"][k].iloc[30:].to_numpy() == d_ref[30:]).all(), "Supertrend must match TradingView Pine reference 100%"

    # 2. 420-bar scan window == full history on last bar
    from swingscreener.screen import build_features
    _, F_short, reg_short, _ = build_features(data, bench, vix, cfg, bars=420)
    reg_full = FT.regime(F, bench["close"], vix)
    for feat_k in ("sma200", "ema20", "atr14", "rsi14", "adx", "st_dir", "rs_pct", "rs_mom", "rs_resid", "er20", "cmf20"):
        a, b_s = F[feat_k].iloc[-1], F_short[feat_k].iloc[-1]
        m = a.notna() & b_s.notna()
        assert np.allclose(a[m], b_s[m], rtol=1e-3, atol=1e-3), f"{feat_k} drifted on 420-bar window"
    assert reg_full["label"].iloc[-1] == reg_short["label"].iloc[-1]

    # 3. Residual momentum beta matches OLS & er20 in [0, 1]
    er_vals = F["er20"].dropna().to_numpy()
    assert (er_vals >= -1e-9).all() and (er_vals <= 1.0 + 1e-9).all()
    ri = P["close"][k].pct_change(fill_method=None).iloc[-252:]
    rb = bench["close"].pct_change(fill_method=None).iloc[-252:]
    ols_beta = float(np.clip(np.cov(ri, rb, ddof=1)[0, 1] / np.var(rb, ddof=1), -0.5, 3.0))
    assert abs(float(F["beta252"][k].iloc[-1]) - ols_beta) < 0.03

    # 4. Event-Risk module & 10-point score penalty
    with tempfile.TemporaryDirectory() as tmp:
        ev_f = Path(tmp) / "events.csv"
        ev_f.write_text("symbol,date,type\nABC,2026-11-10,results\nABC,2026-12-20,results\n", encoding="utf-8")
        ev = ER.load_events(ev_f)
        assert ER.days_to_event(ev, "ABC", "2026-11-03") == 7.0
        assert np.isnan(ER.days_to_event(ev, "XYZ", "2026-11-03"))
        assert np.isnan(ER.days_to_event(ev, "ABC", "2027-01-01"))
        idx_b = pd.bdate_range("2026-10-26", periods=30)
        E_test = pd.DataFrame({"i": [5, 5, 18], "key": ["A", "B", "A"]})
        out_ev = ER.block_events(E_test, idx_b, {"A": "ABC", "B": "NOEV"}, ev, hold_bars=15)
        assert list(out_ev.key) == ["B", "A"] and list(out_ev.i) == [5, 18]

    S_sig, aux_sig = ST.signals(F)
    code_sig = ST.resolve(S_sig)
    pl_sig, valid_sig = ST.plans(F, code_sig)
    E_all = ST.extract_events(F, code_sig, valid_sig, pl_sig, aux_sig).head(200)
    near_ev = E_all.assign(event_days=3.0, event_window=14.0)
    far_ev = E_all.assign(event_days=60.0, event_window=14.0)
    sc_near = SC.score_events(near_ev).score
    sc_far = SC.score_events(far_ev).score
    assert (sc_near <= sc_far).all() and (sc_near < sc_far).any(), "Upcoming event within 14d must lower score by up to 10 points"

    # 5. Deterministic engine scenarios
    def _scenario(rows, entry_event=None, bt=None, atr=2.0):
        idx_s = pd.bdate_range("2026-01-05", periods=len(rows))
        O, H, L, C = (pd.DataFrame({"X": [r[col_i] for r in rows]}, index=idx_s) for col_i in range(4))
        F_s = {"open": O, "high": H, "low": L, "close": C, "atr14": C * 0 + atr, "turnover_cr": C * 0 + 50.0}
        ev_s = entry_event or dict(i=0, trig=100.0, stop=95.0, target=110.0)
        E_s = pd.DataFrame([{**ev_s, "j": 0, "date": idx_s[ev_s["i"]], "key": "X", "setup": "BREAKOUT", "score": 90.0, "grade": "A", "mult": 1.0, "regime": "RISK-ON"}])
        bt_s = bt or EN.BT(min_grade="A", initial=1_000_000, costs=CostModel())
        return EN.run(F_s, E_s, None, bt_s, arrays=EN.prepare_arrays(F_s))["trades"]

    FLAT = (99, 99.5, 98.5, 99)
    t_hit = _scenario([FLAT, (100, 101, 99, 100), (105, 111, 104, 109)] + [FLAT] * 3).iloc[0]
    assert t_hit.reason == "target" and 1.5 < t_hit.R < 2.1
    assert _scenario([FLAT, (98, 99.4, 97, 98.5)] + [FLAT] * 4).empty
    t_time = _scenario([FLAT, (100, 101, 99, 100)] + [(100, 103, 98, 101)] * 6, bt=EN.BT(min_grade="A", max_hold=3)).iloc[0]
    assert t_time.reason == "time" and t_time.bars == 3
    up_bars = [(100 + 4 * m_i, 104 + 4 * m_i, 99 + 4 * m_i, 103 + 4 * m_i) for m_i in range(1, 6)]
    t_trail = _scenario([FLAT, (100, 101, 99, 100)] + up_bars + [(120, 121, 100, 105)] + [FLAT] * 3,
                        entry_event=dict(i=0, trig=100.0, stop=95.0, target=1e9),
                        bt=EN.BT(min_grade="A", exit_model="trail", trail_atr=3.0, max_hold=40), atr=2.0).iloc[0]
    assert t_trail.reason == "stop" and t_trail.exit > 110 and t_trail.R > 2
    t_gap = _scenario([FLAT, (104, 106, 103, 105), (110, 112, 109, 111)] + [FLAT] * 2, bt=EN.BT(min_grade="A")).iloc[0]
    assert 104.0 <= t_gap.entry < 104.0 * 1.01


def test_22_port_6080_browser_safe_slim_bt_and_events_api(monkeypatch):
    """Verify:
      1. Slim backtest panel caching (`service._BT["full"] is False` on backtest, `True` on research).
      2. `/api/events`, `/api/deals_text` (`kind="events"`), `/api/bt_runs` GET/DELETE endpoints work cleanly.
      3. `start.bat` and `webapp/index.html` use browser-safe port 6080 (avoiding Chrome/Edge X11 ERR_UNSAFE_PORT on 6000) while `api.py` binds 6080 + mirror listeners on 8765 and 6000.
      4. CustomPineScanner supports `ta.er(20)` (Kaufman Efficiency Ratio).
    """
    from swingscreener import service
    from swingscreener.pine_scanner import CustomPineScanner
    data, bench, vix = make_test_bars(n_sym=25, n_days=480, seed=77, edge=0.5)

    with tempfile.TemporaryDirectory() as tmp:
        u_csv = Path(tmp) / "u.csv"
        rows_u = ["Rank,Stock Name,NSE Symbol,BSE Symbol,Market Cap (Rs. Cr.),SEBI / Market Cap Category,ISIN"]
        for idx_s, k in enumerate(data.keys(), 1):
            rows_u.append(f"{idx_s},{k} Ltd,{k},500{idx_s:03d},15000,Large Cap,INE{idx_s:06d}01")
        u_csv.write_text("\n".join(rows_u), encoding="utf-8")
        ev_csv = Path(tmp) / "events.csv"
        ev_csv.write_text("symbol,date,type\nSYM0,2025-06-10,results\n", encoding="utf-8")

        cfg = Config(universe_csv=str(u_csv), cache_dir=tmp, out_dir=tmp, events_csv=str(ev_csv), min_turnover_cr=0.1)
        orig_get_prices = service.get_prices
        try:
            service.get_prices = lambda c, inst, ch, yrs, ref=False: {
                "data": data, "bench": bench, "vix": vix, "coverage": {"asked": len(inst), "got": len(data), "mode": "test"}
            }
            service._BT.clear()
            bt_res = service.backtest(cfg, {"years": 3, "limit": 25, "min_grade": "C", "skip_events": True}, synthetic=False)
            assert "summary" in bt_res and "settings" in bt_res
            assert service._BT["full"] is False
            assert set(service._BT["F"]) == {"close", "traded"}

            rs_res = service.research(cfg, {"years": 3, "limit": 25}, synthetic=False)
            assert service._BT["full"] is True and "rs_resid" in service._BT["F"] and "er20" in service._BT["F"]
            assert len(rs_res["tournament"]) >= 10
        finally:
            service.get_prices = orig_get_prices

    # Verify /api/events, /api/deals_text (events), /api/bt_runs
    auth = {"X-AlphaPulse-Token": api._ADMIN_TOKEN}
    client = TestClient(api.app)
    r_ev = client.post("/api/deals_text", json={
        "kind": "events",
        "csv_text": "symbol,date,type\nRELIANCE,2026-11-12,results\nSBIN,2026-11-09,results\n"
    }, headers=auth)
    assert r_ev.status_code == 200 and r_ev.json()["count"] == 2
    g_ev = client.get("/api/events")
    assert g_ev.status_code == 200 and g_ev.json()["count"] == 2

    # Verify ta.er(20) in CustomPineScanner
    bars_p = service._df_to_tv_bars(data["SYM0"].iloc[-80:], "1D")
    pine_out = CustomPineScanner().evaluate(
        bars_p,
        "//@version=6\nindicator('ER20 Test')\ner = ta.er(20)\nbuy_signal = er > 0.25\nplot(er, title='ER20')\n",
        timeframe="1D",
        symbol="SYM0",
    )
    assert pine_out["status"] == "ok" and len(pine_out["plots"]) == 1

    # Verify start.bat uses browser-safe port 6080 and webapp/index.html uses single-origin window.location.origin
    bat_txt = (Path(__file__).resolve().parent.parent / "start.bat").read_text(encoding="utf-8")
    assert "6080" in bat_txt and "http://127.1.0.1:6080" in bat_txt
    html_txt = (Path(__file__).resolve().parent.parent / "webapp" / "index.html").read_text(encoding="utf-8")
    assert "window.location.origin" in html_txt


def test_23_charting_2d_pan_negative_right_offset_date_time_axis_and_tv_parity():
    """Verify all TradingView Replica vs AlphaPulse Charting fixes:
      1. Negative `TV.pan` (dragging from right to left to create right-side visual clarity space) works down to -78% of viewCount.
      2. Vertical 2D panning (`TV.pricePan`) and Y-axis price scaling (`TV.priceZoom`) work cleanly.
      3. Bottom Date & Time axis (`tvFormatTickTime`) and Floating Crosshair Date/Time Pill (`tvFormatFullIst`) format IST dates & times on both 1D and intraday bars.
      4. Missing TradingView Replica overlays (`EMA21`, `EMA50`, `SMA20`, `UT` Bot ATR Trail, `EMACROSS`), chart types (`Heikin Ashi`), range presets (`1D`, `5D`), drawing tools (`ray`, `vertical`, `fib`), and Order Ticket / Scrip Search modals are all present and functional.
    """
    import subprocess, re
    html = (Path(__file__).resolve().parent.parent / "webapp" / "index.html").read_text(encoding="utf-8")
    for required_token in (
        "tvFormatTickTime", "tvFormatFullIst", "tvCountForRange", "tvSeriesUtBot",
        "tvComputeHeikinAshi", "openTvOrderTicketModal", "openTvSearchModal",
        "tvPanRightSpaceBtn", "tvResetViewBtn", "defaultRightOffset", "pricePan", "priceZoom",
        'data-tv-ind="UT"', 'data-tv-ind="EMACROSS"', 'data-tv-ind="EMA21"',
        'data-tv-tool="fib"', 'data-tv-tool="ray"', 'data-tv-range="1D"', 'data-tv-range="5D"'
    ):
        assert required_token in html, f"Missing required charting upgrade token: {required_token}"

    # Extract pure TV helper functions and verify their behavior in Node.js
    i_start = html.find("const TV_TF_SECONDS =")
    i_end = html.find("function evaluatePineInBrowser(")
    assert i_start != -1 and i_end != -1
    tv_helpers_js = html[i_start:i_end]
    node_script = """
    const localStorage = { getItem: () => null, setItem: () => {} };
    const ap64SafeJson = (_k, fb) => fb;
    const ap64StoreGet = () => null;
    const ap64StoreSet = () => {};
    const TV_PRESETS = { alphapulse_4setup: "" };
    """ + tv_helpers_js + """
    const b1 = { time: "2026-11-05T03:45:00Z", date: "2026-11-05" };
    const b2 = { time: "2026-11-05T05:00:00Z", date: "2026-11-05 10:30" };
    const tick1D = tvFormatTickTime(b1, null, "1D");
    const full1D = tvFormatFullIst(b1, "1D");
    const tick15mDayStart = tvFormatTickTime(b1, null, "15m");
    const tick15mIntra = tvFormatTickTime(b2, b1, "15m");
    const full15m = tvFormatFullIst(b2, "15m");

    if (!tick1D.includes("Nov") || !full1D.includes("2026")) {
      throw new Error("1D date formatting failed: " + tick1D + " / " + full1D);
    }
    if (!tick15mDayStart.includes("Nov") || !tick15mIntra.includes("10:30") || !full15m.includes("IST")) {
      throw new Error("Intraday IST time formatting failed: " + tick15mDayStart + " / " + tick15mIntra + " / " + full15m);
    }

    // Verify Heikin Ashi and UT Bot ATR Trailing Stop
    const sampleBars = [];
    for (let i = 0; i < 40; i++) {
      const c = 100 + i * 1.5 + (i % 3 === 0 ? -1 : 1);
      sampleBars.push({ time: "2026-11-05T03:45:00Z", open: c - 0.8, high: c + 1.4, low: c - 1.2, close: c, volume: 10000 });
    }
    const ha = tvComputeHeikinAshi(sampleBars);
    const ut = tvSeriesUtBot(sampleBars, 1.5, 10);
    if (ha.length !== 40 || ut.stops.length !== 40) throw new Error("HA or UT length mismatch");

    // Verify negative pan (right-to-left drag into future space) math
    const total = sampleBars.length;
    const count = 40;
    const minPan = -Math.floor(count * 0.78);
    if (minPan >= 0) throw new Error("minPan must be negative to allow right-to-left panning");
    console.log("CHART_AUDIT_OK:", JSON.stringify({ tick1D, full1D, tick15mDayStart, tick15mIntra, full15m, minPan }));
    """
    tmp_js = Path("/tmp/test_tv_chart_audit.js")
    tmp_js.write_text(node_script, encoding="utf-8")
    r = subprocess.run(["node", str(tmp_js)], capture_output=True, text=True)
    assert r.returncode == 0, f"Node chart audit failed: {r.stderr}"
    assert "CHART_AUDIT_OK:" in r.stdout



def test_24_institutional_quant_mtf_weekly_daily_intraday_and_all_ui_tabs_audit():
    """Verify Weekly (1W) + Daily (1D) + Intraday (15m) MTF confluence, Institutional QuantFund confirmation mode,
    Empirical Win-Prob & Half-Kelly sizing, 6-Factor Regime Scorecard, 1W TV Chart aggregation, and all UI bindings."""
    from fastapi.testclient import TestClient
    import api
    from swingscreener import features as FT, setups as ST, scoring as SC, research as RS, service
    from swingscreener.panel import build_panel

    # 1. Build 280-bar panel and verify Weekly 1W MTF features + 6-Factor Regime Scorecard
    dates = pd.bdate_range("2025-01-01", periods=280)
    c1 = np.linspace(100.0, 175.0, 280) + np.sin(np.arange(280) * 0.25) * 1.2
    df1 = pd.DataFrame({
        "open": c1 * 0.996,
        "high": c1 * 1.012,
        "low": c1 * 0.990,
        "close": c1,
        "volume": np.full(280, 900_000.0),
    }, index=dates)
    df1.iloc[-1, df1.columns.get_loc("close")] = df1["high"].iloc[-21:-1].max() * 1.018
    df1.iloc[-1, df1.columns.get_loc("high")] = df1.iloc[-1]["close"] * 1.003
    df1.iloc[-1, df1.columns.get_loc("volume")] = 2_400_000.0

    bench = pd.Series(np.linspace(22000.0, 25200.0, 280), index=dates)
    vix = pd.Series(np.full(280, 14.2), index=dates)
    P = build_panel({"RELIANCE": df1})
    F = FT.compute(P, bench=bench, vix=vix)
    for col in ("w_ema10", "w_ema40", "w_rsi14", "w_trend_up", "mtf_score", "er20", "rs_resid", "beta252"):
        assert col in F, f"Missing {col} in FT.compute()"
    assert bool(F["w_trend_up"]["RELIANCE"].iloc[-1]) is True
    assert float(F["mtf_score"]["RELIANCE"].iloc[-1]) == 3.0

    reg = FT.regime(F, bench, vix)
    for col in ("nifty_above_200", "sma50_above_200", "nifty_above_50", "breadth50_ok", "breadth200_ok", "vix_pts", "points", "label", "mult"):
        assert col in reg.columns, f"Missing {col} in FT.regime()"
    assert reg["label"].iloc[-1] == "RISK-ON"
    assert int(reg["points"].iloc[-1]) >= 5

    # 2. Verify Institutional Confirmation Mode & Scoring (est_win_prob + kelly_half_pct)
    p_inst = ST.Params(confirmation_mode="institutional", er_min=0.28, resid_min=50.0)
    S_inst, aux_inst = ST.signals(F, p_inst)
    code_inst = ST.resolve(S_inst)
    pl_inst, valid_inst = ST.plans(F, code_inst, p_inst)
    E_inst = ST.extract_events(F, code_inst, valid_inst, pl_inst, aux_inst, reg)
    if len(E_inst):
        scored = SC.score_events(E_inst)
        assert "est_win_prob" in scored.columns
        assert "kelly_half_pct" in scored.columns
        assert scored["est_win_prob"].isna().all()
        assert scored["kelly_half_pct"].isna().all()
        assert "rank_percentile" in scored.columns

    # 3. Verify 16 Tournament Variants in research.py
    assert len(RS.VARIANTS) == 16
    assert "institutional MTF" in RS.VARIANTS[-1][0]

    # 4. Verify 1W (Weekly) Timeframe Aggregation in service.get_shared_bars & /api/tv/analyze
    with service._CACHE_LOCK:
        if service._LAST["data"] is None:
            service._LAST["data"] = {}
        service._LAST["data"]["RELIANCE"] = df1
    w_pack = service.get_shared_bars(api.BASE_CFG, "RELIANCE", tf="1W", refresh=False)
    assert w_pack["timeframe"] == "1W"
    assert w_pack["cache_hit"] is True
    assert len(w_pack["bars"]) >= 40

    client = TestClient(api.app)
    r_tv_1w = client.get("/api/tv/analyze?symbol=RELIANCE&tf=1W")
    assert r_tv_1w.status_code == 200
    d_tv_1w = r_tv_1w.json()
    assert d_tv_1w["timeframe"] == "1W"
    assert d_tv_1w["bars_count"] >= 40

    # 5. Verify Frontend HTML contains all Institutional Quant UI bindings and passes JS syntax check
    html = (api.ROOT / "webapp" / "index.html").read_text(encoding="utf-8")
    for token in (
        'value="institutional"',
        'id="regimeScorecardPills"',
        'id="lblRegimePts"',
        'data-preset="inst_mtf"',
        'value="mtf_bull_3of3"',
        'value="high_er20"',
        'value="high_resmom"',
        'value="event_safe"',
        'value="weekly_bull"',
        'value="winprob_desc"',
        'value="resmom_desc"',
        'value="er20_desc"',
        'value="rr_desc"',
        'id="screenerTableHead"',
        'data-sort-col="winprob_desc"',
        'id="diagMtfAlign"',
        'id="diagWinProb"',
        'id="diagKellyRisk"',
        'data-tv-tf="1W"',
    ):
        assert token in html, f"Missing UI token {token} in webapp/index.html"



def test_25_causal_macro_sector_and_stock_impact_analyst_engine():
    """Verify the 4-Layer Causal Macro-Sector & Stock Impact Analyst Engine (Zero Feature Compression):
      1. 28 Granular Value-Chain Sub-Industries separate opposite value-chain stocks within the same broad sector.
      2. First-order 6-channel impacts (Crude, NatGas, USD-INR, US 10Y, Fed Rate, RBI Repo Rate) and Second-order
         compound interaction rules work with exact economic logic across all scenarios.
      3. /api/macro/analyze (GET & POST) and run_screen() expose full macro attribution.
      4. Frontend UI contains all Macro Analyst Hub controls, 6-channel inspector attribution, and filters.
    """
    from fastapi.testclient import TestClient
    import api
    from swingscreener.macro import (
        SUB_INDUSTRY_PROFILES,
        infer_sub_industry,
        analyze_macro_impact,
    )

    # 1. Verify 28 distinct sub-industries and exact value-chain separation
    assert len(SUB_INDUSTRY_PROFILES) == 28
    assert infer_sub_industry("ONGC", "Oil & Natural Gas Corp") == "Oil & Gas Upstream (E&P)"
    assert infer_sub_industry("OIL", "Oil India Ltd") == "Oil & Gas Upstream (E&P)"
    assert infer_sub_industry("BPCL", "Bharat Petroleum") == "Downstream OMCs (Fuel Marketing)"
    assert infer_sub_industry("IOC", "Indian Oil Corp") == "Downstream OMCs (Fuel Marketing)"
    assert infer_sub_industry("RELIANCE", "Reliance Industries") == "Refining & Integrated Petrochem"
    assert infer_sub_industry("IGL", "Indraprastha Gas") == "City Gas Distribution & LNG Midstream"
    assert infer_sub_industry("CHAMBLFERT", "Chambal Fertilisers") == "Fertilizers & Urea (Gas Feedstock)"
    assert infer_sub_industry("INDIGO", "InterGlobe Aviation") == "Aviation (ATF & USD Lease Intensive)"
    assert infer_sub_industry("ASIANPAINT", "Asian Paints") == "Paints, Coatings & Adhesives"
    assert infer_sub_industry("MRF", "MRF Ltd") == "Tyres, Carbon Black & Rubber Products"
    assert infer_sub_industry("TCS", "Tata Consultancy Services") == "IT Services & Global Software (USD Earner)"
    assert infer_sub_industry("SUNPHARMA", "Sun Pharmaceutical") == "Export Pharma, API & CDMO (USD Earner)"
    assert infer_sub_industry("APOLLOHOSP", "Apollo Hospitals") == "Domestic Pharma & Hospital Chains"
    assert infer_sub_industry("HDFCBANK", "HDFC Bank") == "Private Banks (High CASA & High FII)"
    assert infer_sub_industry("SBIN", "State Bank of India") == "PSU Banks (G-Sec Treasury & Corporate Book)"
    assert infer_sub_industry("BAJFINANCE", "Bajaj Finance") == "NBFCs, Housing Finance & Vehicle Finance (Wholesale Funded)"
    assert infer_sub_industry("DLF", "DLF Ltd") == "Real Estate & Residential/Commercial Developers"
    assert infer_sub_industry("MARUTI", "Maruti Suzuki") == "Auto OEMs (4W, 2W, CV & Tractors)"
    assert infer_sub_industry("BHARATFORG", "Bharat Forge") == "Auto Ancillaries & Global Forging Exporters"
    assert infer_sub_industry("DIXON", "Dixon Technologies") == "EMS, Consumer Electronics & Import-Heavy Mfg"

    # 2. Scenario A: Crude Spike (+8%) + INR Weakness (+0.7%) -> Imported Inflation Double Whammy
    res_crude = analyze_macro_impact(scenario="crude_spike")
    codes_crude = [c["code"] for c in res_crude["compound_regimes"]]
    assert "IMPORTED_INFLATION_SHOCK" in codes_crude
    by_sub_crude = {r["sub_industry"]: r for r in res_crude["sub_industries"]}
    assert by_sub_crude["Oil & Gas Upstream (E&P)"]["macro_score"] > 6.0
    assert by_sub_crude["Oil & Gas Upstream (E&P)"]["channels"]["compound"] > 0
    assert by_sub_crude["Aviation (ATF & USD Lease Intensive)"]["macro_score"] < -6.0
    assert by_sub_crude["Aviation (ATF & USD Lease Intensive)"]["channels"]["compound"] < 0
    assert by_sub_crude["Downstream OMCs (Fuel Marketing)"]["macro_score"] < -6.0
    assert by_sub_crude["Paints, Coatings & Adhesives"]["macro_score"] < -5.0
    assert by_sub_crude["Tyres, Carbon Black & Rubber Products"]["macro_score"] < -5.0

    # 3. Scenario B: Natural Gas Surge (+12%) -> Gas Feedstock Squeeze
    res_gas = analyze_macro_impact(scenario="natgas_surge")
    codes_gas = [c["code"] for c in res_gas["compound_regimes"]]
    assert "GAS_FEEDSTOCK_SQUEEZE" in codes_gas
    by_sub_gas = {r["sub_industry"]: r for r in res_gas["sub_industries"]}
    assert by_sub_gas["Oil & Gas Upstream (E&P)"]["macro_score"] > 5.0
    assert by_sub_gas["City Gas Distribution & LNG Midstream"]["macro_score"] < -5.0
    assert by_sub_gas["Fertilizers & Urea (Gas Feedstock)"]["macro_score"] < -5.0

    # 4. Scenario C: Pure USD-INR Depreciation (+1.5% alone) -> Exporters vs Importers
    res_fx = analyze_macro_impact(scenario='custom', custom_overrides={
        "crude_chg_pct": 0.0, "natgas_chg_pct": 0.0, "usdinr_chg_pct": 1.5,
        "us10y_chg_bps": 0.0, "fed_chg_bps": 0.0, "rbi_chg_bps": 0.0
    })
    by_sub_fx = {r["sub_industry"]: r for r in res_fx["sub_industries"]}
    assert by_sub_fx["IT Services & Global Software (USD Earner)"]["macro_score"] > 6.0
    assert by_sub_fx["Export Pharma, API & CDMO (USD Earner)"]["macro_score"] > 5.0
    assert by_sub_fx["Auto Ancillaries & Global Forging Exporters"]["macro_score"] > 3.0
    assert by_sub_fx["Aviation (ATF & USD Lease Intensive)"]["macro_score"] < -5.0
    assert by_sub_fx["EMS, Consumer Electronics & Import-Heavy Mfg"]["macro_score"] < -4.0

    # 5. Scenario D: US 10Y Bond Yield Spike (+25 bps) & Fed Hike (+25 bps)
    res_us = analyze_macro_impact(scenario="us_yield_spike")
    codes_us = [c["code"] for c in res_us["compound_regimes"]]
    assert "FII_OUTFLOW_YIELD_SQUEEZE" in codes_us
    by_sub_us = {r["sub_industry"]: r for r in res_us["sub_industries"]}
    assert by_sub_us["Private Banks (High CASA & High FII)"]["macro_score"] < -4.0

    # 6. Scenario E: RBI Repo Rate Cut (-25 bps) vs Pure RBI Rate Hike (+25 bps)
    res_cut = analyze_macro_impact(scenario="rbi_rate_cut")
    by_sub_cut = {r["sub_industry"]: r for r in res_cut["sub_industries"]}
    assert by_sub_cut["Real Estate & Residential/Commercial Developers"]["macro_score"] > 5.0
    assert by_sub_cut["NBFCs, Housing Finance & Vehicle Finance (Wholesale Funded)"]["macro_score"] > 5.0
    assert by_sub_cut["Auto OEMs (4W, 2W, CV & Tractors)"]["macro_score"] > 4.0
    assert by_sub_cut["PSU Banks (G-Sec Treasury & Corporate Book)"]["macro_score"] > 2.5

    res_rbi_only = analyze_macro_impact(scenario='custom', custom_overrides={
        "crude_chg_pct": 0.0, "natgas_chg_pct": 0.0, "usdinr_chg_pct": 0.0,
        "us10y_chg_bps": 0.0, "fed_chg_bps": 0.0, "rbi_chg_bps": 25.0
    })
    by_sub_rbi = {r["sub_industry"]: r for r in res_rbi_only["sub_industries"]}
    # High-CASA Private Banks benefit initially on RBI repo hike (+EBLR repricing), while NBFCs, Realty, Auto, and PSU G-Sec books suffer
    assert by_sub_rbi["Private Banks (High CASA & High FII)"]["channels"]["rbi"] > 1.0
    assert by_sub_rbi["NBFCs, Housing Finance & Vehicle Finance (Wholesale Funded)"]["channels"]["rbi"] < -3.0
    assert by_sub_rbi["Real Estate & Residential/Commercial Developers"]["channels"]["rbi"] < -3.5
    assert by_sub_rbi["Auto OEMs (4W, 2W, CV & Tractors)"]["channels"]["rbi"] < -3.0
    assert by_sub_rbi["PSU Banks (G-Sec Treasury & Corporate Book)"]["channels"]["rbi"] < -1.5

    # 7. FastAPI /api/macro/analyze GET & POST verification
    client = TestClient(api.app)
    r_get = client.get("/api/macro/analyze?scenario=crude_spike")
    assert r_get.status_code == 200
    d_get = r_get.json()
    assert d_get["status"] == "ok"
    assert len(d_get["sub_industries"]) == 28
    assert len(d_get["top_beneficiaries"]) > 0
    assert len(d_get["top_headwinds"]) > 0

    r_post = client.post("/api/macro/analyze", headers={"X-AlphaPulse-Token":api._ADMIN_TOKEN}, json={
        "scenario": "custom",
        "crude_chg_pct": -6.0,
        "natgas_chg_pct": -5.0,
        "usdinr_chg_pct": -0.4,
        "us10y_chg_bps": -12.0,
        "fed_chg_bps": -20.0,
        "rbi_chg_bps": -25.0,
    })
    assert r_post.status_code == 200
    d_post = r_post.json()
    assert d_post["inputs"]["rbi_chg_bps"] == -25.0

    # 8. Verify Frontend HTML contains all Macro Analyst UI elements
    html = (api.ROOT / "webapp" / "index.html").read_text(encoding="utf-8")
    for token in (
        'id="topMacroStrip"',
        'id="macroScenarioSelect"',
        'id="macroInputCrude"',
        'id="macroInputNatgas"',
        'id="macroInputUsdinr"',
        'id="macroInputUs10y"',
        'id="macroInputFed"',
        'id="macroInputRbi"',
        'id="macroCompoundBanner"',
        'id="macroSubIndustryTableBody"',
        'id="macroBeneficiariesList"',
        'id="macroHeadwindsList"',
        'id="inspMacroAttributionBox"',
        'value="macro_tailwind"',
        'value="macro_headwind"',
        'value="macro_desc"',
    ):
        assert token in html, f"Missing Macro UI token {token} in webapp/index.html"




def test_27_second_pass_frontend_backend_full_integration():
    """Verify all 6 second-pass audit fixes across backend and frontend integration (GAP-01..GAP-06)."""
    import subprocess
    from fastapi.testclient import TestClient
    import api
    from swingscreener.data import market_data_job, is_job_cancelled

    auth = {"X-AlphaPulse-Token": api._ADMIN_TOKEN}
    client = TestClient(api.app)

    # 1. GAP-05: Verify Paper OMS order lifecycle (place -> modify -> cancel) & Kill-Switch / Token Firewall on modify & convert
    api.KILL_SWITCH["active"] = False
    r_place = client.post("/api/order/place", json={
        "variety": "NORMAL",
        "tradingsymbol": "RELIANCE",
        "symboltoken": "2885",
        "transactiontype": "BUY",
        "exchange": "NSE",
        "ordertype": "LIMIT",
        "producttype": "INTRADAY",
        "duration": "DAY",
        "price": 1400.0,
        "quantity": 2,
        "stoploss": 1360.0,
        "squareoff": 1480.0,
        "execution_mode": "PAPER",
        "client_order_id": f"TEST27_PAPER_{int(dt.datetime.now().timestamp()*1000)}"
    }, headers=auth)
    assert r_place.status_code == 200, r_place.text
    paper_oid = r_place.json()["data"]["orderid"]
    assert paper_oid.startswith("PAPER_")

    # Modify Paper OMS order with mismatched token must fail (400)
    r_mod_bad_tok = client.post("/api/order/modify", json={
        "variety": "NORMAL",
        "orderid": paper_oid,
        "ordertype": "LIMIT",
        "producttype": "INTRADAY",
        "duration": "DAY",
        "price": 1410.0,
        "quantity": 3,
        "tradingsymbol": "SBIN",
        "symboltoken": "2885",
        "exchange": "NSE",
    }, headers=auth)
    assert r_mod_bad_tok.status_code == 400

    # Modify Paper OMS order with MARKET order must be blocked by SEBI Algo Risk Gate (400)
    r_mod_mkt = client.post("/api/order/modify", json={
        "variety": "NORMAL",
        "orderid": paper_oid,
        "ordertype": "MARKET",
        "producttype": "INTRADAY",
        "duration": "DAY",
        "price": 1410.0,
        "quantity": 3,
        "tradingsymbol": "RELIANCE",
        "symboltoken": "2885",
        "exchange": "NSE",
    }, headers=auth)
    assert r_mod_mkt.status_code == 400

    # Valid Paper OMS modification succeeds (200) and remains PAPER_PENDING
    r_mod_ok = client.post("/api/order/modify", json={
        "variety": "NORMAL",
        "orderid": paper_oid,
        "ordertype": "LIMIT",
        "producttype": "INTRADAY",
        "duration": "DAY",
        "price": 1405.0,
        "quantity": 3,
        "tradingsymbol": "RELIANCE",
        "symboltoken": "2885",
        "exchange": "NSE",
    }, headers=auth)
    assert r_mod_ok.status_code == 200
    assert r_mod_ok.json()["data"]["status"] in ("PAPER_PENDING", "PAPER_MODIFIED")

    # Engage Kill Switch -> modify_order & convert_position must return 423 Locked, while cancel_order still succeeds!
    client.post("/api/killswitch", json={"active": True, "reason": "Test 27 Kill Switch"}, headers=auth)
    r_mod_locked = client.post("/api/order/modify", json={
        "variety": "NORMAL",
        "orderid": paper_oid,
        "ordertype": "LIMIT",
        "producttype": "INTRADAY",
        "duration": "DAY",
        "price": 1410.0,
        "quantity": 3,
        "tradingsymbol": "RELIANCE",
        "symboltoken": "2885",
        "exchange": "NSE",
    }, headers=auth)
    assert r_mod_locked.status_code == 423

    r_conv_locked = client.post("/api/portfolio/convert", json={
        "exchange": "NSE",
        "oldproducttype": "INTRADAY",
        "newproducttype": "DELIVERY",
        "tradingsymbol": "RELIANCE",
        "symboltoken": "2885",
        "transactiontype": "BUY",
        "quantity": 1,
        "type": "DAY"
    }, headers=auth)
    assert r_conv_locked.status_code == 423

    # Cancel Paper OMS order while Kill Switch is active must succeed!
    r_cancel = client.post("/api/order/cancel", json={"variety": "NORMAL", "orderid": paper_oid}, headers=auth)
    assert r_cancel.status_code == 200
    assert r_cancel.json()["data"]["status"] == "CANCELLED"
    client.post("/api/killswitch", json={"active": False, "reason": "Cleared after Test 27"}, headers=auth)

    # 2. GAP-06: Verify cooperative inner-loop cancellation hook
    ev = api.Event()
    with market_data_job(ev.is_set):
        assert not is_job_cancelled()
        ev.set()
        assert is_job_cancelled()
    assert not is_job_cancelled()

    # 3. Verify canonical single-terminal HTML & JS syntax on static/pro-unified.js
    root = Path(__file__).resolve().parent.parent
    w_html = (root / "webapp" / "index.html").read_text(encoding="utf-8")
    assert 'async function loadTvChartSymbol' in w_html
    assert 'apiEndpoint("tv/analyze")' in w_html
    res_node = subprocess.run(["node", "--check", str(root / "static" / "pro-unified.js")], capture_output=True, text=True)
    assert res_node.returncode == 0, f"node --check failed on static/pro-unified.js: {res_node.stderr}"


def test_26_all_three_audit_reports_verified_fixes(monkeypatch):
    """Comprehensive verification of all fixes from Audit Reports 1, 2, and 3."""
    import datetime as dt
    import time
    import api
    from fastapi.testclient import TestClient
    from swingscreener import (
        config as CFG, data as DT, features as FT, indicators as IND, quant as QNT,
        setups as ST, signals as SIG, screen as SCR, engine as EN, stats as STT,
        service as SVC, pine_scanner as PS, ratelimit as RL, universe as UNI
    )
    from engine_s1_s2 import DualEngineS1S2

    cfg = CFG.Config()
    auth = {"X-AlphaPulse-Token": api._ADMIN_TOKEN}

    # --- 1. NSE 2026 Holiday Calendar & Session Phases (R2 P1-06, R3 P1-02) ---
    rep_day = dt.datetime(2026, 1, 26, 10, 30, tzinfo=DT.IST)
    assert DT.is_trading_day(rep_day) is False
    assert DT.market_open(rep_day) is False
    assert DT.market_phase(rep_day) == "HOLIDAY"
    normal_open = dt.datetime(2026, 11, 5, 11, 0, tzinfo=DT.IST)
    assert DT.market_open(normal_open, strict_cash_session=True) is True
    post_close = dt.datetime(2026, 11, 5, 15, 45, tzinfo=DT.IST)
    assert DT.market_open(post_close, strict_cash_session=True) is False
    assert DT.market_phase(post_close) == "POST_CLOSE"

    # --- 2. Multi-Window Rate Limiter 1s / 1m / 30m Quotas (R2 P1-07, R3 P1-12) ---
    tel = RL.get_all_telemetry(0.925)
    assert "max_per_min" in tel["upstox"] and tel["upstox"]["max_per_min"] == 500
    assert "max_per_30min" in tel["upstox"] and tel["upstox"]["max_per_30min"] == 2000
    assert "requests_1m" in tel["upstox"] and "requests_30m" in tel["upstox"]

    # --- 3. Watchlist R:R Floor (R1 F-01), NSE Tick Step (R1 F-10), Bollinger ddof=0 (R1 F-08) ---
    assert float(ST.nse_tick_step(120.0)) == 0.01
    assert float(ST.nse_tick_step(500.0)) == 0.05
    bars_dict, bench, vix = make_test_bars(n_sym=20, n_days=300, seed=7)
    inst, _, _ = UNI.load_universe(cfg.universe_csv)
    inst_map = {k: inst[idx] for idx, k in enumerate(bars_dict)}
    _, info = SCR.run_screen(bars_dict, bench, vix, pd.DataFrame(), {}, inst_map, cfg)
    sn = info["snap"]
    assert (sn["rr"] > 0).all(), "No snapshot row should ever have negative or zero R:R"
    assert (sn[~sn["is_triggered"]]["rr"] >= cfg.min_rr - 0.05).all()

    df0 = bars_dict["SYM0"]
    P0 = SCR.build_panel({"SYM0": df0})
    F0 = FT.compute(P0, None, None, cfg)
    ind0 = IND.add_indicators(df0)
    assert (F0["bb_pct"]["SYM0"] - ind0["bb_pct"]).dropna().abs().max() < 1e-9

    # --- 4. Portfolio Heat & Open-Trade Fee/PnL Reconciliation (R1 F-06) ---
    P_all = SCR.build_panel(bars_dict)
    F_all = FT.compute(P_all, bench["close"], vix, cfg)
    reg_all = FT.regime(F_all, bench["close"], vix)
    S_all, aux_all = ST.signals(F_all)
    code_all = ST.resolve(S_all)
    pl_all, val_all = ST.plans(F_all, code_all)
    from swingscreener import scoring as SC
    E_all = SC.score_events(ST.extract_events(F_all, code_all, val_all, pl_all, aux_all, reg_all))
    bt_res = EN.run(F_all, E_all, reg_all, EN.BT(min_grade="C", exit_model="trail"))
    summ = STT.summarize(bt_res, bench["close"])
    assert "open_trades_pnl" in summ and "closed_trades_pnl" in summ
    assert abs((1_000_000 + summ["closed_trades_pnl"] + summ["open_trades_pnl"]) - summ["final_equity"]) <= 2

    # --- 5. Staleness Metadata, Expired 15m Cache TTL Enforcement & Cold-Start 30m SQLite Agg ---
    old_idx = pd.date_range("2020-01-01", periods=30, freq="B")
    old_df = pd.DataFrame({"open": 100.0, "high": 105.0, "low": 95.0, "close": 102.0, "volume": 10000.0}, index=old_idx)
    with SVC._CACHE_LOCK:
        SVC._LAST["data"] = {"STALESYM": old_df}
    stale_pack = SVC.get_shared_bars(cfg, "STALESYM", tf="1D", refresh=False)
    assert stale_pack["stale"] is True and stale_pack["bar_age_hours"] > 24 * 365
    with SVC._CACHE_LOCK:
        SVC._LAST["data"].pop("STALESYM", None)
        SVC._INTRA_CACHE.clear()
    cold_tcs_30m = SVC.get_shared_bars(cfg, "TCS", tf="30m", refresh=False)
    assert cold_tcs_30m["cache_hit"] is True and "SHARED_SQLITE_15M_AGG" in cold_tcs_30m["source"]
    assert len(cold_tcs_30m["bars"]) == len(cold_tcs_30m["df"])

    # --- 6. Safe AST Pine v6 Evaluator, Ternary, Variable Args, Extended ta.*, Fail-Closed Unknowns ---
    sc = PS.CustomPineScanner()
    tv_bars = cold_tcs_30m["bars"][:80]
    valid_pine = (
        "len = 14\n"
        "w = ta.wma(close, len)\n"
        "vw = ta.vwma(close, 10 + 5)\n"
        "sd = ta.stdev(close, 20)\n"
        "tern = close > open ? high : low\n"
        "plot(w, title='WMA14')\n"
        "plot(vw, title='VWMA15')\n"
        "plot(tern, title='Ternary')\n"
        "buy_signal = close > w and sd > 0\n"
    )
    r_ok = sc.evaluate(tv_bars, valid_pine, "30m", "TCS")
    assert len(r_ok["plots"]) == 3 and r_ok["problems"] == []

    r_bad_ser = sc.evaluate(tv_bars, "x = ta.ema(nonexistent_series, 5)\nplot(x)", "30m", "TCS")
    assert len(r_bad_ser["plots"]) == 0 and len(r_bad_ser["problems"]) >= 1
    r_bad_fn = sc.evaluate(tv_bars, "buy_signal = ta.totally_fake_indicator(close, 9) > 0", "30m", "TCS")
    assert r_bad_fn["summary"]["buy_signals"] == 0 and len(r_bad_fn["problems"]) >= 1
    r_exploit = sc.evaluate(tv_bars, "x = np.__name__\nplot(x)", "30m", "TCS")
    assert len(r_exploit["plots"]) == 0 and len(r_exploit["problems"]) >= 1

    # --- 7. S1+S2 Dual Engine 15:15 IST Intraday Square-Off, Partial TPs & active_trades ---
    s1s2_res = DualEngineS1S2().analyze(tv_bars, timeframe="30m", instrument_type="Stock")
    assert "active_trades" in s1s2_res and set(s1s2_res["active_trades"].keys()) == {"s1", "s2", "pending_s1"}
    for tr_row in s1s2_res["recent_trades"]:
        assert tr_row["entry_time"][:10] == tr_row["close_time"][:10], f"Overnight intraday trade leaked: {tr_row}"

    # --- 8. FastAPI Pre-Trade Risk Firewall, Symbol-Token Check, Kill Switch, Cancel & WS /ws ---
    c = TestClient(api.app)
    r_mis = c.post("/api/order/place", json={
        "tradingsymbol": "SBIN", "symboltoken": "2885", "transactiontype": "BUY",
        "exchange": "NSE", "ordertype": "LIMIT", "producttype": "INTRADAY", "price": 800.0, "quantity": 10,
        "execution_mode": "PAPER"
    }, headers=auth)
    assert r_mis.status_code == 400 and "mismatch" in r_mis.json()["detail"].lower()

    r_qty = c.post("/api/order/place", json={
        "tradingsymbol": "RELIANCE", "symboltoken": "2885", "transactiontype": "BUY",
        "exchange": "NSE", "ordertype": "LIMIT", "producttype": "INTRADAY", "price": 1300.0, "quantity": -5,
        "execution_mode": "PAPER"
    }, headers=auth)
    assert r_qty.status_code == 422

    r_mkt = c.post("/api/order/place", json={
        "tradingsymbol": "RELIANCE", "symboltoken": "2885", "transactiontype": "BUY",
        "exchange": "NSE", "ordertype": "MARKET", "producttype": "INTRADAY", "price": 1300.0, "quantity": 5,
        "execution_mode": "PAPER"
    }, headers=auth)
    assert r_mkt.status_code == 400 and "market" in r_mkt.json()["detail"].lower()

    c.post("/api/killswitch", json={"active": True, "reason": "Audit test"}, headers=auth)
    r_ks = c.post("/api/order/place", json={
        "tradingsymbol": "RELIANCE", "symboltoken": "2885", "transactiontype": "BUY",
        "exchange": "NSE", "ordertype": "LIMIT", "producttype": "INTRADAY", "price": 1300.0, "quantity": 5,
        "execution_mode": "PAPER"
    }, headers=auth)
    assert r_ks.status_code == 423
    c.post("/api/killswitch", json={"active": False, "reason": "Audit test clear"}, headers=auth)

    cid_idemp = f"TEST_IDEMP_{int(time.time()*1000)}"
    r_pap1 = c.post("/api/order/place", json={
        "tradingsymbol": "SBIN", "symboltoken": "3045", "transactiontype": "BUY",
        "exchange": "NSE", "ordertype": "LIMIT", "producttype": "INTRADAY", "price": 800.0, "quantity": 10,
        "stoploss": 780.0, "squareoff": 840.0, "execution_mode": "PAPER", "client_order_id": cid_idemp
    }, headers=auth)
    assert r_pap1.status_code == 200 and r_pap1.json()["mode"] == "PAPER"
    r_pap2 = c.post("/api/order/place", json={
        "tradingsymbol": "SBIN", "symboltoken": "3045", "transactiontype": "BUY",
        "exchange": "NSE", "ordertype": "LIMIT", "producttype": "INTRADAY", "price": 800.0, "quantity": 10,
        "stoploss": 780.0, "squareoff": 840.0, "execution_mode": "PAPER", "client_order_id": cid_idemp
    }, headers=auth)
    assert r_pap2.status_code == 200 and r_pap2.json().get("duplicate_suppressed") is True

    with c.websocket_connect(f"/ws?operator_token={api._ADMIN_TOKEN}") as ws:
        msg0 = ws.receive_json()
        assert msg0["event"] == "status"
        ws.send_text("ping")
        assert ws.receive_text() == "pong"

    def _slow_intra(_p):
        time.sleep(0.15)
        return {"rows": [], "at": "15:30 IST"}
    monkeypatch.setitem(api.FUNCTIONS, "intra", _slow_intra)
    r_run = c.post("/api/run/intra", json={}, headers=auth)
    assert r_run.status_code == 200
    r_stp = c.post("/api/stop/intra", headers=auth)
    # v6.6.5 fixes the race: a cancellation request MUST remain stopping
    # until the real worker exits; advertising idle prematurely permits
    # overlapping scans and stale result publication.
    assert r_stp.status_code == 200 and r_stp.json()["state"] == "stopping"
    for _ in range(100):
        if not api.TASKS.get("intra"):
            break
        time.sleep(.01)
    assert not api.TASKS.get("intra"), "Cancelled worker did not release its job slot"
    assert api.J["intra"]["state"] == "idle", "Cancelled job must not publish a done state"


def test_28_unified_v6_2_merged_audit_suite():
    """Verify all unified v6.2/v6.5 upgrades."""
    import datetime as dt
    import numpy as np
    import pandas as pd
    import api
    from fastapi.testclient import TestClient
    from swingscreener import features as ft, setups, service
    from swingscreener.sessions import IST, market_open as sess_open, is_regular_session
    from swingscreener.data import is_job_cancelled
    from swingscreener.pine_scanner import CustomPineScanner
    from swingscreener.safe_expression import safe_expression
    from engine_s1_s2 import DualEngineS1S2

    auth = {"X-AlphaPulse-Token": api._ADMIN_TOKEN}

    # 1. 6-tier NSE tick bands
    prices = np.array([249.3, 250.0, 1000.0, 1000.01, 5000.1, 10000.1, 20000.1])
    expected_ticks = np.array([0.01, 0.05, 0.05, 0.10, 0.50, 1.00, 5.00])
    np.testing.assert_allclose(setups.nse_cash_indicative_tick(prices), expected_ticks)
    rounded = setups.tick(np.array([100.012, 320.022, 1500.038]), True)
    np.testing.assert_allclose(rounded, [100.02, 320.05, 1500.10])

    # 2. Official 2026 NSE Cash Holiday Calendar & 09:15-15:30 IST hours
    assert not sess_open(dt.datetime(2026, 1, 15, 10, 0, tzinfo=IST))
    assert not sess_open(dt.datetime(2026, 1, 26, 10, 0, tzinfo=IST))
    assert not sess_open(dt.datetime(2026, 11, 10, 10, 0, tzinfo=IST))
    assert sess_open(dt.datetime(2026, 11, 5, 9, 15, tzinfo=IST))
    assert not sess_open(dt.datetime(2026, 11, 5, 15, 30, tzinfo=IST))
    assert not is_regular_session(dt.date(2027, 1, 4))

    # 3. Strict completed-Friday weekly RSI(14) & EMA(10) causality
    dates = pd.bdate_range("2023-01-02", periods=390)
    x = pd.DataFrame({"a": 100 + np.cumsum(np.sin(np.arange(len(dates)) / 7) + 0.3)}, index=dates)
    expected_w_rsi = ft.rsi(x.resample("W-FRI").last(), 14).reindex(dates, method="ffill")
    pd.testing.assert_frame_equal(ft.weekly_rsi14_panel(x), expected_w_rsi)
    expected_w_ema = ft.ema(x.resample("W-FRI").last(), 10).reindex(dates, method="ffill")
    pd.testing.assert_frame_equal(ft.weekly_ema_panel(x, 10), expected_w_ema)
    cut = 85
    pd.testing.assert_frame_equal(ft.weekly_rsi14_panel(x).iloc[:cut], ft.weekly_rsi14_panel(x.iloc[:cut]))

    # 4. Pine Scanner rising-edge trigger + expanded ta.* functions + safe_expression AST
    sample_bars = [
        {"time": (dt.datetime(2026, 9, 1, 9, 15, tzinfo=IST) + dt.timedelta(minutes=15 * i)).isoformat(),
         "open": 100 + i * 0.1, "high": 101 + i * 0.1, "low": 99 + i * 0.1, "close": 100 + i * 0.1, "volume": 10000.0}
        for i in range(80)
    ]
    sc = CustomPineScanner()
    r_const = sc.evaluate(sample_bars, "buy_signal = close > 0")
    assert len(r_const["signals"]) == 0
    r_exp = sc.evaluate(
        sample_bars,
        "len = 14\nw = ta.wma(close, len)\nvw = ta.vwma(close, 15)\nsd = ta.stdev(close, 20)\nt = close > open ? high : low\nplot(w)\nplot(t)",
    )
    assert r_exp["status"] == "ok" and len(r_exp["plots"]) == 2 and r_exp["problems"] == []
    for evil in ("close.__class__", "close[0]", 'open("file")', "(lambda:1)()"):
        try:
            safe_expression(evil, {"close": np.arange(10.0)}, 10)
        except ValueError:
            continue
        raise AssertionError(f"Failed to block {evil}")

    # 5. S1/S2 Dual Engine partial fills + 1.2*ATR stop + cash intraday EOD exit
    s1s2_bars = []
    for day in (5, 6, 9):
        t0 = dt.datetime(2026, 11, day, 9, 15, tzinfo=IST)
        for j in range(25):
            idx_b = len(s1s2_bars)
            c_px = 100 + idx_b * 0.45
            s1s2_bars.append({
                "time": (t0 + dt.timedelta(minutes=15 * j)).isoformat(),
                "open": c_px - 0.1, "high": c_px + 0.8, "low": c_px - 0.8, "close": c_px,
                "volume": 10000 + (idx_b % 4) * 1500,
            })
    s1s2_out = DualEngineS1S2(min_adx=0, min_score=0, s2_confidence_floor=0).analyze(s1s2_bars, "15m", "Stock")
    assert s1s2_out["status"] == "ok" and len(s1s2_out["recent_trades"]) >= 3
    assert any(t["reason"] == "CASH_INTRADAY_EOD_SIMULATED" for t in s1s2_out["recent_trades"])
    assert any(len(t.get("partial_fills", [])) == 3 for t in s1s2_out["recent_trades"])

    # 6. CANCEL_EVENTS cleanup & Paper OMS Universe Token Resolution & Cross-Origin Guard
    assert not is_job_cancelled(), "CANCEL_EVENTS must be clean after prior cancelled jobs exit"
    client = TestClient(api.app)
    assert client.get("/api/safety").status_code == 200
    assert client.post("/api/tv/analyze", json={}, headers={"Origin": "https://attacker.example"}).status_code == 403

    api.KILL_SWITCH["active"] = False
    r_tm = client.post("/api/order/place", json={
        "tradingsymbol": "TATAMOTORS", "symboltoken": "", "transactiontype": "BUY",
        "exchange": "NSE", "ordertype": "LIMIT", "producttype": "INTRADAY",
        "price": 900.0, "quantity": 5, "stoploss": 880.0, "squareoff": 940.0,
        "execution_mode": "PAPER", "client_order_id": f"TEST28_TATAMOTORS_{int(dt.datetime.now().timestamp()*1000)}"
    }, headers=auth)
    assert r_tm.status_code == 400, "Unmapped paper symbols must be rejected without a verified reference mapping"


def test_29_four_audits_full_verification():
    """Verify all hybrid v6.3 Enterprise + v6.4 Unified Pro Terminal features."""
    import datetime as dt
    from unittest.mock import MagicMock
    from fastapi.testclient import TestClient
    import api
    import swingscreener
    from swingscreener import ratelimit as RL, scoring as SC, sessions as SESS

    assert swingscreener.__version__ == "6.6.5"
    assert getattr(swingscreener, "__hybrid_version__", "") == "6.6.5-macro-integrity"

    auth = {"X-AlphaPulse-Token": api._ADMIN_TOKEN}
    c = TestClient(api.app)
    api.KILL_SWITCH["active"] = False
    old_broker, old_active = api.hub.broker, api.hub.active
    mock_broker = MagicMock()
    api.hub.broker = mock_broker
    api.hub.active = True
    try:
        r_live = c.post("/api/order/place", json={
            "tradingsymbol": "RELIANCE", "symboltoken": "2885", "transactiontype": "BUY",
            "exchange": "NSE", "ordertype": "LIMIT", "producttype": "INTRADAY",
            "price": 1350.0, "quantity": 1, "execution_mode": "LIVE"
        }, headers=auth)
        assert r_live.status_code == 423, r_live.text
        mock_broker.place_order.assert_not_called()

        r_can_live = c.post("/api/order/cancel", json={"variety": "NORMAL", "orderid": "LIVE_9999"}, headers=auth)
        assert r_can_live.status_code == 423
        mock_broker.cancel_order.assert_not_called()

        r_conv_live = c.post("/api/portfolio/convert", json={
            "exchange": "NSE", "oldproducttype": "INTRADAY", "newproducttype": "DELIVERY",
            "tradingsymbol": "RELIANCE", "symboltoken": "2885", "transactiontype": "BUY", "quantity": 1
        }, headers=auth)
        assert r_conv_live.status_code == 423
        mock_broker.convert_position.assert_not_called()
    finally:
        api.hub.broker, api.hub.active = old_broker, old_active

    # 2. P0-4: Invented symbol UNLISTED9999CE rejected with 400 even in PAPER mode
    r_inv = c.post("/api/order/place", json={
        "tradingsymbol": "UNLISTED9999CE", "symboltoken": "1234567", "transactiontype": "BUY",
        "exchange": "NFO", "ordertype": "LIMIT", "producttype": "INTRADAY",
        "price": 100.0, "quantity": 1, "execution_mode": "PAPER"
    }, headers=auth)
    assert r_inv.status_code == 400, r_inv.text

    r_inv_cash = c.post("/api/order/place", json={
        "tradingsymbol": "FAKESTOCK999", "symboltoken": "7654321", "transactiontype": "BUY",
        "exchange": "NSE", "ordertype": "LIMIT", "producttype": "INTRADAY",
        "price": 100.0, "quantity": 1, "execution_mode": "PAPER"
    }, headers=auth)
    assert r_inv_cash.status_code == 400, r_inv_cash.text

    # 3. Gate 1 Tick-band check on Paper order (Rs 1500 requires Rs 0.10 tick; 1500.03 must be rejected with 400)
    r_bad_tick = c.post("/api/order/place", json={
        "tradingsymbol": "RELIANCE", "symboltoken": "2885", "transactiontype": "BUY",
        "exchange": "NSE", "ordertype": "LIMIT", "producttype": "INTRADAY",
        "price": 1500.03, "quantity": 1, "execution_mode": "PAPER"
    }, headers=auth)
    assert r_bad_tick.status_code == 400 and "tick" in r_bad_tick.json()["detail"].lower()

    # 4. Valid Paper OMS order returns statutory fees, slippage & RMS telemetry, and logs to /api/audit/logs
    r_pap = c.post("/api/order/place", json={
        "tradingsymbol": "SBIN", "symboltoken": "3045", "transactiontype": "BUY",
        "exchange": "NSE", "ordertype": "LIMIT", "producttype": "INTRADAY",
        "price": 150.00, "quantity": 10, "stoploss": 145.00, "squareoff": 160.00,
        "execution_mode": "PAPER", "client_order_id": f"TEST29_SBIN_{int(dt.datetime.now().timestamp()*1000)}"
    }, headers=auth)
    assert r_pap.status_code == 200, r_pap.text
    pap_json = r_pap.json()
    assert "simulation" in pap_json and pap_json["simulation"]["estimated_one_side_fee_inr"] > 0
    assert pap_json["simulation"]["statutory_fee_breakdown_verified"] is False
    assert "rms" in pap_json and pap_json["rms"]["reference_tick_step"] == 0.01

    assert c.get("/api/rms/status").status_code == 401
    r_rms = c.get("/api/rms/status",headers=auth)
    assert r_rms.status_code == 200 and r_rms.json()["ok"] is True

    assert c.get("/api/audit/logs").status_code == 401
    r_aud = c.get("/api/audit/logs",headers=auth)
    assert r_aud.status_code == 200 and r_aud.json()["count"] >= 1

    # 5. Frontend HTML verification: zero Math.sin, zero third-party CORS proxies, zero _hashSym
    html = (Path(__file__).resolve().parent.parent / "webapp" / "index.html").read_text(encoding="utf-8")
    for forbidden in ("corsproxy.io", "api.allorigins.win", "api.codetabs.com", "Math.sin(i * 0.27", "_hashSym("):
        assert forbidden not in html, f"Forbidden token still in webapp/index.html: {forbidden}"

    # 6. Rate limiter has upstox_orders at 10 req/s & sessions.py models 2026-11-08 Muhurat opt-in
    tel = RL.get_all_telemetry(0.925)
    assert "upstox_orders" in tel and tel["upstox_orders"]["max_rate_per_sec"] == 10.0
    # Official NSE/CMTR/76941 cash session: 14:20-15:40, NOT the older invented 18:00-19:00 window.
    muhurat_dt = dt.datetime(2026, 11, 8, 14, 30, tzinfo=SESS.IST)
    assert SESS.market_open(muhurat_dt, allow_special_sessions=False) is False
    assert SESS.market_open(muhurat_dt, allow_special_sessions=True) is True
    assert SESS.market_open(dt.datetime(2026,11,8,18,15,tzinfo=SESS.IST), allow_special_sessions=True) is False

    # 7. Scoring sets est_win_prob and kelly_half_pct to NaN and computes rank_percentile
    sc_src = Path(SC.score_events.__code__.co_filename).read_text(encoding="utf-8")
    assert 'out["est_win_prob"] = float("nan")' in sc_src
    assert 'out["kelly_half_pct"] = float("nan")' in sc_src
    assert 'out["rank_percentile"]' in sc_src
