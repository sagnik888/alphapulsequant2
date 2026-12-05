"""Unified Service Layer for AlphaPulse Quant v6.0 + SwingScreener v0.4 + TradingView Charting & Custom Pine Scanner.
Shares a single in-memory & disk OHLCV cache (`_LAST["data"]`, `Store`, and `_INTRA_CACHE`) so
Screener, Backtester, Intraday Radar, TradingView Charting, S1+S2 Dual Engine, and Custom Pine
Scanners never duplicate network fetches."""
import json, pickle, time, threading, hashlib
from dataclasses import asdict, is_dataclass, replace
from pathlib import Path
import numpy as np
import pandas as pd
from .boolean_guards import confirmed_true
from .cli_chain import build_chain
from .universe import load_universe, Instrument
from .data import AngelOneProvider, get_prices, ist_now, market_open, resolve_provider_names, YahooProvider, IST, MarketDataCancelled, check_job_cancelled
from .flows import load_flows, market_flows
from .screen import run_screen, SHOW
from .sectors import load_sectors
from .intraday import scan_intraday
from .meanrev import os_score, ob_score
from .sessions import last_completed_daily_session
from . import features as FT, setups as ST, research as RS, engine as EN, stats as STT
from .panel import build_panel
from .costs import CostModel
from .store import Store
from .eventrisk import load_events, block_events, list_events_records
from .macro import analyze_macro_impact, infer_sub_industry
from .fno import fno_symbol_index, fno_universe_symbols
from .ratelimit import get_all_telemetry
from .pine_scanner import extract_alphapulse_bar_signals, CustomPineScanner, PRESET_PINE_SCANNERS
from engine_s1_s2 import DualEngineS1S2

_LAST = {"data": None, "tag": None, "snap_map": {}}   # shared daily prices & latest screener row map
_BT = {"key": None}                                    # prepared backtest panels (slim for backtest, full for research)
_LOCK = threading.Lock()                               # backtest + research jobs share the prepared panels
_INTRA_CACHE: dict[tuple[str, str], dict] = {}         # shared (symbol, tf) -> {"ts": float, "df": DataFrame, "source": str}
_CACHE_LOCK = threading.RLock()

INDEX_YAHOO_MAP = {
    "NIFTY": "^NSEI",
    "NIFTY50": "^NSEI",
    "^NSEI": "^NSEI",
    "99926000": "^NSEI",
    "BANKNIFTY": "^NSEBANK",
    "^NSEBANK": "^NSEBANK",
    "99926009": "^NSEBANK",
    "FINNIFTY": "NIFTY_FIN_SERVICE.NS",
    "SENSEX": "^BSESN",
    "INDIAVIX": "^INDIAVIX",
    "BRENT": "BZ=F",
    "CRUDE": "CL=F",
    "CRUDEOIL": "BZ=F",
    "NATGAS": "NG=F",
    "NATURALGAS": "NG=F",
    "USDINR": "INR=X",
    "US10Y": "^TNX",
    "US13W_TBILL": "^IRX",  # Treasury bill proxy; never label as Federal Reserve policy
}

EXT_COLS = ["key", "name", "sector", "ext_label", "ext_score", "ext_side", "ext_note", "os_score", "ob_score", "close",
            "rsi14", "rsi2", "crsi", "bb_pct", "stoch_k", "ext_atr", "rvol", "ret5", "ret20", "trend", "rs_pct",
            "turnover_cr", "flow_tags"]
FLOW_COLS = ["key", "name", "sector", "flow_side", "flow_flag", "flow_tags", "deal_foreign_cr", "deal_dii_cr",
             "deal_hni_cr", "deal_prop_cr", "deal_net_cr", "deliv_ratio", "fpi_pct", "fpi_qoq", "fpi_streak", "cmf20",
             "updown50", "acc_days", "dist_days", "close", "rs_pct", "trend", "turnover_cr"]
SNAP_COLS = [
    "key", "rank", "name", "nse", "bse", "isin", "category", "mcap_cr", "sector", "sub_industry", "sector_rs", "sector_bonus", "macro_score", "macro_bonus", "macro_verdict", "macro_driver_summary", "macro_expected_move",
    "setup", "is_triggered", "grade", "score", "s_trend", "s_setup", "s_flow", "s_risk", "penalty",
    "close", "open", "high", "low", "ret1", "trigger", "stop", "target", "R", "rr", "risk_pct_px",
    "qty", "position_rs", "risk_rs", "why",
    "sma50", "sma150", "sma200", "sma200_up", "ema20", "ema50", "w_ema10", "w_ema40", "w_rsi14", "w_trend_up", "mtf_score", "est_win_prob", "kelly_half_pct",
    "atr14", "atr10", "atr50", "atr_pct", "atr_ratio", "rsi14", "rsi2", "crsi", "bb_pct",
    "stoch_k", "ext_atr", "rvol", "close_pos", "ibs", "ret5", "ret20", "rs_pct", "rs_mom", "overnight_gap_p90_bps",
    "rs_resid", "beta252", "er20", "mansfield_rs", "from_high", "cmf20", "updown50", "obv_slope", "acc_days", "dist_days",
    "turnover_cr", "adx", "adx14", "di_plus14", "di_minus14", "mfi14", "pocket_pivot", "pocket_pivot_proxy",
    "rsl_new_high", "st10_dir", "st_line", "swinglow_avwap", "squeeze_on", "squeeze_recent",
    "vcp_proxy", "vol3_dry", "near_52w_high", "vol_climax", "stage2", "trend_lite", "extended",
    "trend", "os_score", "ob_score", "ext_label", "ext_score", "ext_side", "ext_note",
    "flow_tags", "flow_flag", "flow_side", "deal_foreign_cr",
    "deal_dii_cr", "deal_hni_cr", "deal_prop_cr", "deal_net_cr", "deliv_ratio", "fpi_pct",
    "fpi_qoq", "fpi_streak", "event_days", "adx14_delta5", "rsi14_delta5", "rvol_delta5", "asof",
]


def _forbid_synthetic(synthetic: bool):
    if synthetic:
        raise ValueError("Synthetic data is strictly forbidden in AlphaPulse Quant v6.0. Use real Broker API or Yahoo Finance API.")


def _rows(df, cols, n=500):
    if df is None or len(df) == 0:
        return []
    # Deduplicate while preserving order: callers concatenate overlapping column
    # lists, and a duplicated label makes `df[c]` non-unique, which crashes
    # `to_json(orient="records")` ("DataFrame columns must be unique").
    c = list(dict.fromkeys(x for x in cols if x in df))
    return json.loads(df[c].head(n).round(2).to_json(orient="records", date_format="iso"))


def _snap_file(cfg):
    return Path(cfg.cache_dir) / "last_snap.pkl"


def _factor_leaders(snap):
    """Reuses the exact daily indicator snapshot: no incremental Yahoo calls."""
    if snap is None or not len(snap):
        return {}
    leader = {}
    for key in ("adx14", "rsi14", "rvol"):
        delta = key + "_delta5"
        cols = [k for k in ("key", "name", "sector", key, delta, "asof") if k in snap]
        if delta not in snap or key not in snap:
            continue
        ranked = snap[cols].dropna(subset=[delta]).copy()
        leader[key] = {
            "rising": _rows(ranked.sort_values(delta, ascending=False), cols, 25),
            "falling": _rows(ranked.sort_values(delta, ascending=True), cols, 25),
        }
    return leader


def scan(cfg, limit=0, synthetic=False, refresh=False, no_download=False):
    _forbid_synthetic(synthetic)
    inst, _, cov = load_universe(cfg.universe_csv)
    if limit:
        inst = inst[:limit]
    # A full daily universe needs batch candles. Small scans and explicit
    # provider choices retain their configured route.
    bulk_auto = len(inst) > 300 and tuple(cfg.providers) == ("auto",)
    chain = build_chain(replace(cfg, providers=("yahoo",)) if bulk_auto else cfg, False)
    pack = get_prices(cfg, inst, chain, cfg.years, refresh=refresh, no_download=no_download)
    check_job_cancelled()
    with _CACHE_LOCK:
        if _LAST["data"] is None:
            _LAST["data"] = {}
        _LAST["data"].update(pack["data"])
        _LAST["tag"] = "-".join(p.name for p in chain.providers)
    flows, avail = load_flows(cfg, not no_download)
    mkt = market_flows(cfg, not no_download)
    sec = load_sectors(cfg)
    out, info = run_screen(pack["data"], pack["bench"], pack["vix"], flows, avail,
                           {i.key: i for i in inst}, cfg, sec)
    if "snap" in info and len(info["snap"]):
        _snap_file(cfg).parent.mkdir(parents=True, exist_ok=True)
        _snap_file(cfg).write_bytes(pickle.dumps(info["snap"][["key", "name", "nse", "turnover_cr", "trend", "asof"]]))
    ex, ft, snap_df = info["extremes"], info["flowtable"], info.get("snap", pd.DataFrame())
    snapshot_rows = _rows(snap_df, SNAP_COLS, 3500)
    existing_keys = {r["key"] for r in snapshot_rows if "key" in r}
    all_data = pack.get("data") or {}
    valid_dates = [d.index[-1] for d in pack["data"].values() if len(d)]
    asof_date = (
        info["snap"]["asof"].iloc[0].isoformat()
        if ("snap" in info and len(info["snap"]))
        else (max(valid_dates).date().isoformat() if valid_dates else ist_now().date().isoformat())
    )
    for ins in inst:
        k = ins.key
        if k in existing_keys or k not in all_data:
            continue
        df_k = all_data[k]
        if df_k is None or len(df_k) == 0:
            continue
        last_bar = df_k.iloc[-1]
        # Unscreened snapshot must not invent open/high/low from a close.
        try:
            c_raw = float(last_bar.get("close", 0.0) or 0.0)
            o_raw = float(last_bar['open']); h_raw = float(last_bar['high']); l_raw = float(last_bar['low'])
            v_val = float(last_bar['volume'])
            c_px = round(c_raw, 2)
            o_px = round(o_raw, 2); h_px = round(h_raw, 2); l_px = round(l_raw, 2)
        except (KeyError, TypeError, ValueError):
            continue
        if not all(np.isfinite(v) for v in (c_px, o_px, h_px, l_px, v_val)) or c_px <= 0 or v_val < 0 or h_px < max(o_px, c_px) - 1e-4 or l_px > min(o_px, c_px) + 1e-4:
            continue
        ret1_val = round(((c_px - o_px) / o_px) * 100.0, 2) if o_px > 0 else 0.0
        turnover_cr = round((c_px * v_val) / 1e7, 2)
        snapshot_rows.append({
            "key": k,
            "rank": getattr(ins, "rank", 999),
            "name": ins.name,
            "nse": ins.nse or "",
            "bse": ins.bse or "",
            "isin": ins.isin or "",
            "category": ins.category,
            "mcap_cr": ins.mcap_cr or 0.0,
            "sector": getattr(ins, "sector", "Unclassified") or "Unclassified",
            "close": c_px,
            "open": o_px,
            "high": h_px,
            "low": l_px,
            "ret1": ret1_val,
            "turnover_cr": turnover_cr,
            "trend": "down" if c_px < o_px else "up",
            "setup": "WATCH-UNSCREENED",
            "is_triggered": False,
            "grade": "-",
            "score": 0.0,
            "asof": df_k.index[-1].date().isoformat(),
        })
    with _CACHE_LOCK:
        _LAST["snap_map"] = {r["key"]: r for r in snapshot_rows if "key" in r}
    if len(ft):
        pri = {"BIG BUY": 0, "BIG SELL": 0}
        ft = ft.assign(
            _p=ft["flow_flag"].map(pri).fillna(1),
            _n=(ft["deal_net_cr"] if "deal_net_cr" in ft else pd.Series(0.0, index=ft.index)).abs().fillna(0)
        ).sort_values(["_p", "_n", "rs_pct"], ascending=[True, False, False])
    ev_records = list_events_records(getattr(cfg, "events_csv", "data/events.csv"))
    avail_with_events = {**(avail or {}), "events": bool(len(ev_records))}
    return {
        "regime": info["regime"],
        "liquid": info["liquid"],
        "skipped": info["skipped"],
        "fetched": len(pack["data"]),
        "universe": len(inst),
        "overlays": avail_with_events,
        "events_count": len(ev_records),
        "providers": pack.get("provider_chain", []),
        "sources": pack.get("sources", {}),
        "confirmation_mode": cfg.confirmation_mode,
        "sectors_known": len(sec),
        "sector_table": info.get("sectors", []),
        "sector_rotation": info.get("sector_rotation", {}),
        "macro": info.get("macro") or analyze_macro_impact(snapshot_rows, cfg=cfg),
        "factor_leaders": _factor_leaders(snap_df),
        "unresolved": cov["unresolved"],
        "synthetic": False,
        "data_policy": "REAL_ONLY",
        "asof": asof_date,
        "fetched_at": pack.get("fetched_at"),
        "market_open": market_open(),
        "coverage": pack.get("coverage"),
        "rate_limiter": get_all_telemetry(cfg.api_utilization),
        "round_trip_cost_pct": round(CostModel().round_trip_pct(), 2),
        "market_flows": mkt,
        "rows": _rows(out, SHOW + ["sector_rs", "mcap_cr", "s_trend", "s_setup", "s_flow", "s_risk", "penalty", "os_score", "ob_score", "er20", "rs_resid", "beta252", "adx", "event_days"], cfg.top_n * 5),
        "snapshot": snapshot_rows,
        "oversold": _rows(ex[ex.ext_side == "OS"] if len(ex) else ex, EXT_COLS, 400),
        "overbought": _rows(ex[ex.ext_side == "OB"] if len(ex) else ex, EXT_COLS, 400),
        "flows": _rows(ft, FLOW_COLS, 500),
    }


def _prioritize_fno_snap(df: pd.DataFrame, inst_all, target_n: int) -> pd.DataFrame:
    fno_order = fno_universe_symbols()
    fno_set = set(fno_order)
    if df is not None and len(df):
        out = df.copy()
        out["__t"] = pd.to_numeric(out.get("turnover_cr"), errors="coerce").fillna(-1.0)
        out["__fno"] = out["key"].astype(str).str.upper().isin(fno_set).astype(int)
        existing_keys = set(out["key"].astype(str).str.upper())
        by_key = {i.key.upper(): i for i in inst_all}
        missing_fno = [
            {"key": by_key[k].key, "name": by_key[k].name, "nse": by_key[k].nse or by_key[k].key,
             "turnover_cr": None, "trend": "unknown", "__t": -1.0, "__fno": 1}
            for k in fno_order if k in by_key and k not in existing_keys
        ]
        if missing_fno:
            records = out.to_dict("records") + missing_fno
            out = pd.DataFrame.from_records(records)
        out = out.sort_values(["__fno", "__t"], ascending=[False, False]).drop(columns=["__fno", "__t"])
        eff_n = max(int(target_n or 0), min(len(out), len(fno_set) + 60)) if not target_n or target_n >= 50 else target_n
        return out.head(eff_n)
    return df


def _build_default_liquid_snap(cfg, inst_all, top=None):
    target_n = top or cfg.intraday_top
    f = _snap_file(cfg)
    if f.exists():
        try:
            snap = pickle.loads(f.read_bytes())
            if len(snap):
                return _prioritize_fno_snap(snap, inst_all, target_n)
        except Exception:
            pass
    with _CACHE_LOCK:
        sm = _LAST.get("snap_map") or {}
    if sm:
        rows = [{"key": r["key"], "name": r.get("name", r["key"]), "nse": r.get("nse", r["key"]),
                 "turnover_cr": r.get("turnover_cr"), "trend": r.get("trend"), "asof": r.get("asof")}
                for r in sm.values() if r.get("key")]
        if rows:
            return _prioritize_fno_snap(pd.DataFrame(rows), inst_all, target_n)
    by_key = {i.key.upper(): i for i in inst_all}
    fno_syms = [by_key[k] for k in fno_universe_symbols() if k in by_key]
    seen = {i.key for i in fno_syms}
    extra = [i for i in inst_all if i.key not in seen][: (top or min(cfg.intraday_top, 50))]
    head_inst = (fno_syms + extra)[: max(target_n, len(fno_syms))] if (top is None or top >= 50) else inst_all[:top]
    return pd.DataFrame([
        {"key": i.key, "name": i.name, "nse": i.nse or i.key, "turnover_cr": None, "trend": "unknown"}
        for i in head_inst
    ])


def intraday(cfg, synthetic=False, top=None, no_download=False, *, watch_symbols=None, cash_session=None, fno_only=False):
    """Intraday overbought/oversold on the most liquid & 237 F&O names from the last daily scan or SQLite 15m cache."""
    _forbid_synthetic(synthetic)
    inst_all, _, _ = load_universe(cfg.universe_csv)
    by = {i.key: i for i in inst_all}
    if watch_symbols is not None:
        inst = [by[k] for k in watch_symbols if k in by and by[k].nse]
        snap = _build_default_liquid_snap(cfg, inst_all, top=len(inst_all))
    elif fno_only:
        fno_keys = fno_universe_symbols()
        inst = [by[k] for k in fno_keys if k in by and by[k].nse]
        snap = _build_default_liquid_snap(cfg, inst_all, top=len(inst_all))
    else:
        snap = _build_default_liquid_snap(cfg, inst_all, top=top)
        inst = [by[k] for k in snap["key"] if k in by]
    chain = build_chain(cfg, False)
    if cash_session is not None:
        for provider in chain.providers:
            if isinstance(provider, AngelOneProvider):
                provider.native_broker, provider.tokens = cash_session
    raw = {}
    if inst and not no_download:
        try:
            fetch_options = {"prefer_current_15m": True} if watch_symbols is not None else {}
            raw = chain.fetch_intraday(inst, cfg.intraday_interval, getattr(cfg, "intraday_period", "5d"), **fetch_options) or {}
        except MarketDataCancelled:
            raise
        except Exception:
            raw = {}
    sources = dict(getattr(chain, "intraday_source_map", {}))
    fallback_symbols = ("RELIANCE", "TCS", "INFY", "ITC", "SBIN") if watch_symbols is None else [i.key for i in inst]
    for sq_sym in fallback_symbols:
        existing = raw.get(sq_sym)
        if existing is None or existing.empty or (watch_symbols is None and len(existing) < 60):
            sq_df = _load_sqlite_bars(sq_sym, "15m", max_bars=400)
            if sq_df is not None and len(sq_df) >= 60:
                raw[sq_sym] = sq_df
                sources[sq_sym] = "SQLITE_HISTORICAL"
    now_ts = time.time()
    with _CACHE_LOCK:
        for k, df_i in raw.items():
            if df_i is not None and len(df_i):
                _INTRA_CACHE[(k, cfg.intraday_interval)] = {"ts": now_ts, "df": df_i, "source": "SHARED_INTRADAY_SCAN"}
    clock = ist_now()
    latest_daily = last_completed_daily_session(clock)
    trend = {
        row["key"]: row["trend"] for row in snap.to_dict("records")
        if latest_daily and str(row.get("asof") or "")[:10] == latest_daily.isoformat()
    }
    df, meta = scan_intraday(chain, inst, trend, cfg, now=clock, pre_fetched=raw, include_active_fallback=True)
    cols = ["key", "label", "score", "side", "price", "chg_pct", "rsi15", "vwap", "vwap_atr", "bb15", "orb",
            "rvol_t", "day_high", "day_low", "daily_trend", "note", "bar_time", "session_date_ist", "bar_start_utc", "bar_end_utc",
            "bar_status", "source", "sector", "turnover_cr", "atr", "orb_high", "orb_low", "complete_session_prefix",
            "reversal_up", "reversal_down", "prior_close", "is_fno", "lot_size"]
    names = {i.key: i.name for i in inst}
    fno_idx = fno_symbol_index()
    if len(df):
        df["name"] = df["key"].map(names)
        df["source"] = df["key"].map(sources).fillna("SOURCE_UNVERIFIED")
        df["turnover_cr"] = df["key"].map(dict(zip(snap["key"], snap["turnover_cr"])))
        sectors = load_sectors(cfg)
        df["sector"] = df["key"].map(sectors).fillna("Unclassified")
        df["is_fno"] = df["key"].map(lambda k: str(k).upper() in fno_idx)
        df["lot_size"] = df["key"].map(lambda k: fno_idx[str(k).upper()]["lot_size"] if str(k).upper() in fno_idx else None)
    observed = _rows(df, ["name"] + cols, 3226)
    scope = "BROKER_WATCH" if watch_symbols is not None else ("FNO_237" if fno_only else "RADAR")
    return {"rows": [r for r in observed if r["side"] != "NEUTRAL"][:250],
            "observations": observed, "meta": {**meta, "scope": scope},
            "market_open": market_open(clock),
            "at": clock.strftime("%H:%M IST"), "scanned_at": clock.isoformat(),
            "synthetic": False, "data_policy": "REAL_ONLY", "sources": sources,
            "source_identity": "BAR_PROVENANCE_NOT_LIVE_QUOTE_ATTESTATION"}


_SQLITE_TOKEN_MAP = {
    "NIFTY": ("NSE", "99926000"),
    "^NSEI": ("NSE", "99926000"),
    "BANKNIFTY": ("NSE", "99926009"),
    "^NSEBANK": ("NSE", "99926009"),
    "RELIANCE": ("NSE", "2885"),
    "TCS": ("NSE", "11536"),
    "INFY": ("NSE", "1594"),
    "ITC": ("NSE", "1660"),
    "SBIN": ("NSE", "3045"),
    "HDFCBANK": ("NSE", "1333"),
    "ICICIBANK": ("NSE", "4963"),
    "LT": ("NSE", "11483"),
    "BHARTIARTL": ("NSE", "10604"),
    "AXISBANK": ("NSE", "5900"),
    "KOTAKBANK": ("NSE", "1922"),
}


def _load_sqlite_bars(symbol: str, interval: str, max_bars: int = 1500) -> pd.DataFrame | None:
    """Zero-network fallback to shared haiku_market_cache.sqlite3 when real Angel One bars are cached locally.
    When interval == '1D', aggregates verified 15m/30m intraday bars by IST trading day if 1D rows are not stored directly.
    """
    import sqlite3
    s = symbol.replace(".NS", "").replace(".BO", "").strip().upper()
    pair = _SQLITE_TOKEN_MAP.get(s)
    if not pair:
        return None
    exch, token = pair
    db_path = Path(__file__).resolve().parent.parent / "haiku_market_cache.sqlite3"
    if not db_path.exists():
        return None
    try:
        conn = sqlite3.connect(str(db_path))
        try:
            q_iv = "15m" if interval == "1D" else interval
            rows = conn.execute(
                "SELECT time, open, high, low, close, volume FROM bars WHERE exchange=? AND token=? AND timeframe=? ORDER BY time ASC",
                (exch, token, q_iv)
            ).fetchall()
        finally:
            conn.close()
        if not rows:
            return None
        if interval != "1D":
            rows = rows[-max_bars:]
        idx = pd.DatetimeIndex(pd.to_datetime([r[0] for r in rows], utc=True)).tz_convert("Asia/Kolkata").tz_localize(None)
        df = pd.DataFrame({
            "open": [float(r[1]) for r in rows],
            "high": [float(r[2]) for r in rows],
            "low": [float(r[3]) for r in rows],
            "close": [float(r[4]) for r in rows],
            "volume": [float(r[5]) for r in rows],
        }, index=idx)
        df = df[~df.index.duplicated(keep="last")].sort_index()
        if interval == "1D":
            df_1d = df.resample("1D").agg({
                "open": "first",
                "high": "max",
                "low": "min",
                "close": "last",
                "volume": "sum",
            }).dropna(subset=["close"])
            return df_1d.iloc[-max_bars:]
        return df
    except Exception:
        return None


def _staleness_meta(df: pd.DataFrame | None, tf: str = "1D", cfg=None) -> dict:
    """Compute bar age and staleness metadata so stale cached bars are explicitly flagged."""
    if df is None or len(df) == 0:
        return {"stale": True, "bar_age_hours": None, "last_bar_time": None}
    try:
        last_ts = pd.Timestamp(df.index[-1])
        now_naive = pd.Timestamp(ist_now().replace(tzinfo=None))
        if tf in ("1D", "1W") or (getattr(last_ts, "hour", 0) == 0 and getattr(last_ts, "minute", 0) == 0):
            age_days = max(0.0, (now_naive.normalize() - last_ts.normalize()).total_seconds() / 86400.0)
            age_hours = round(age_days * 24.0, 1)
            max_days = float(getattr(cfg, "max_stale_days", 5) if cfg else 5)
            is_stale = age_days > max(max_days, 7.0)
            last_str = last_ts.strftime("%Y-%m-%d")
        else:
            age_hours = round(max(0.0, (now_naive - last_ts).total_seconds() / 3600.0), 2)
            # Intraday bar older than 72 hours (or >18 hours on a trading day) is flagged stale for live execution
            is_stale = age_hours > 72.0
            last_str = last_ts.strftime("%Y-%m-%d %H:%M")
        return {"stale": bool(is_stale), "bar_age_hours": age_hours, "last_bar_time": last_str}
    except Exception:
        return {"stale": False, "bar_age_hours": 0.0, "last_bar_time": None}


def _df_to_tv_bars(df: pd.DataFrame, tf: str = "1D") -> list[dict]:
    """Convert normalized AlphaPulse DataFrame into TradingView UTC/IST ISO8601 bar list."""
    if df is None or len(df) == 0:
        return []
    bars = []
    for ts, row in df.iterrows():
        c_val = float(row.get("close", 0.0))
        if not np.isfinite(c_val) or c_val <= 0:
            continue
        o_val = float(row.get("open", c_val))
        h_val = float(row.get("high", c_val))
        l_val = float(row.get("low", c_val))
        v_val = float(row.get("volume", 0.0))
        if tf in ("1D", "1W") or (getattr(ts, "hour", 0) == 0 and getattr(ts, "minute", 0) == 0):
            t_str = f"{ts.strftime('%Y-%m-%d')}T03:45:00Z"  # 09:15 IST session open in UTC
        else:
            import datetime as dt
            ist_dt = ts.to_pydatetime().replace(tzinfo=dt.timezone(dt.timedelta(hours=5, minutes=30)))
            t_str = ist_dt.astimezone(dt.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
        bars.append({
            "time": t_str,
            "date": ts.strftime("%Y-%m-%d") if tf in ("1D", "1W") else ts.strftime("%Y-%m-%d %H:%M"),
            "open": round(o_val, 2),
            "high": round(max(h_val, o_val, c_val), 2),
            "low": round(min(l_val, o_val, c_val), 2),
            "close": round(c_val, 2),
            "volume": round(max(0.0, v_val), 0),
        })
    return bars


def _get_shared_bars_raw(cfg, symbol: str, tf: str = "1D", refresh: bool = False, max_bars: int = 500) -> dict:
    """Unified zero-redundancy data accessor shared by AlphaPulse Screener and TradingView Charting."""
    sym = str(symbol or "RELIANCE").strip().upper()
    if sym.endswith(".NS") or sym.endswith(".BO"):
        sym = sym.rsplit(".", 1)[0]
    tf_norm = tf if tf in ("1m", "3m", "5m", "10m", "15m", "30m", "1H", "4H", "1D", "1W") else "1D"

    inst_all, _, _ = load_universe(cfg.universe_csv)
    by_key = {i.key.upper(): i for i in inst_all}
    by_nse = {i.nse.upper(): i for i in inst_all if i.nse}
    by_bse = {i.bse.upper(): i for i in inst_all if i.bse}
    ins = by_key.get(sym) or by_nse.get(sym) or by_bse.get(sym)
    canonical = ins.key if ins else sym

    ttl_sec = (cfg.cache_ttl_min * 60) if market_open() else 3600

    # --- 0. Weekly Timeframe (1W) aggregated from Shared Daily (1D) Store with 0 network calls ---
    if tf_norm == "1W":
        d_pack = get_shared_bars(cfg, canonical, tf="1D", refresh=refresh, max_bars=max(max_bars * 5, 750))
        df_1d = d_pack.get("df")
        if df_1d is not None and len(df_1d) >= 5:
            df_w = df_1d.resample("W-FRI").agg({
                "open": "first", "high": "max", "low": "min",
                "close": "last", "volume": "sum",
            }).dropna(subset=["close"])
            # A Mon-Thu partial week must not masquerade as a closed W-FRI candle.
            day = pd.Timestamp(ist_now().date())
            last_closed_friday = day - pd.Timedelta(days=(day.weekday()-4)%7)
            if day.weekday()==4 and ist_now().hour < 16:
                last_closed_friday -= pd.Timedelta(days=7)
            df_w = df_w[df_w.index <= last_closed_friday].iloc[-max_bars:]
            return {
                "symbol": canonical,
                "timeframe": "1W",
                "df": df_w,
                "bars": _df_to_tv_bars(df_w, "1W"),
                "source": f"WEEKLY_FROM_{d_pack.get('source', 'SHARED_1D_STORE')}",
                "cache_hit": bool(d_pack.get("cache_hit", True)),
            }
        return {"symbol": canonical, "timeframe": "1W", "df": pd.DataFrame(), "bars": [], "source": "EMPTY", "cache_hit": False}

    # --- 1. Daily Timeframe (1D) ---
    if tf_norm == "1D":
        with _CACHE_LOCK:
            if not refresh and _LAST["data"] and canonical in _LAST["data"] and len(_LAST["data"][canonical]) >= 20:
                df_mem = _LAST["data"][canonical].iloc[-max_bars:]
                return {
                    "symbol": canonical,
                    "timeframe": "1D",
                    "df": df_mem,
                    "bars": _df_to_tv_bars(df_mem, "1D"),
                    "source": "SHARED_MEMORY_STORE (0ms)",
                    "cache_hit": True,
                }

        tag = _LAST.get("tag") or "-".join(resolve_provider_names(cfg))
        if not refresh:
            st = Store(cfg, tag)
            if canonical in st.data and len(st.data[canonical]) >= 20:
                df_disk = st.data[canonical].iloc[-max_bars:].astype(float)
                with _CACHE_LOCK:
                    if _LAST["data"] is None:
                        _LAST["data"] = {}
                    _LAST["data"][canonical] = df_disk
                return {
                    "symbol": canonical,
                    "timeframe": "1D",
                    "df": df_disk,
                    "bars": _df_to_tv_bars(df_disk, "1D"),
                    "source": f"SHARED_DISK_STORE ({tag})",
                    "cache_hit": True,
                }
            idx_st = Store(cfg, tag + "-idx")
            y_idx = INDEX_YAHOO_MAP.get(canonical)
            if y_idx and y_idx in idx_st.data and len(idx_st.data[y_idx]) >= 20:
                df_idx = idx_st.data[y_idx].iloc[-max_bars:].astype(float)
                return {
                    "symbol": canonical,
                    "timeframe": "1D",
                    "df": df_idx,
                    "bars": _df_to_tv_bars(df_idx, "1D"),
                    "source": f"SHARED_INDEX_STORE ({tag})",
                    "cache_hit": True,
                }
            sq_1d = _load_sqlite_bars(canonical, "1D", max_bars=max_bars)
            if sq_1d is not None and len(sq_1d) >= 20:
                with _CACHE_LOCK:
                    if _LAST["data"] is None:
                        _LAST["data"] = {}
                    _LAST["data"][canonical] = sq_1d
                return {
                    "symbol": canonical,
                    "timeframe": "1D",
                    "df": sq_1d,
                    "bars": _df_to_tv_bars(sq_1d, "1D"),
                    "source": "SHARED_SQLITE_1D_AGG_CACHE (0ms)",
                    "cache_hit": True,
                }

        chain = build_chain(cfg, False)
        import datetime as dt
        today = ist_now().date()
        start = (today - dt.timedelta(days=int(cfg.years * 365))).isoformat()
        end = (today + dt.timedelta(days=1)).isoformat()
        df_fetched = None
        if ins is not None:
            fetched_map = chain.fetch([ins], start, end)
            df_fetched = fetched_map.get(ins.key)
        else:
            y_sym = INDEX_YAHOO_MAP.get(canonical, f"{canonical}.NS")
            df_fetched = chain.fetch_index(y_sym, start, end)
        if df_fetched is not None and len(df_fetched):
            with _CACHE_LOCK:
                if _LAST["data"] is None:
                    _LAST["data"] = {}
                _LAST["data"][canonical] = df_fetched
            df_slice = df_fetched.iloc[-max_bars:]
            return {
                "symbol": canonical,
                "timeframe": "1D",
                "df": df_slice,
                "bars": _df_to_tv_bars(df_slice, "1D"),
                "source": "UNIFIED_CHAIN_FETCH",
                "cache_hit": False,
            }
        return {"symbol": canonical, "timeframe": "1D", "df": pd.DataFrame(), "bars": [], "source": "EMPTY", "cache_hit": False}

    # --- 2. Intraday Timeframes (1m, 3m, 5m, 10m, 15m, 30m, 1H, 4H) ---
    with _CACHE_LOCK:
        cached_entry = _INTRA_CACHE.get((canonical, tf_norm))
        if not refresh and cached_entry and (time.time() - cached_entry["ts"]) < ttl_sec and len(cached_entry["df"]) >= 10:
            df_c = cached_entry["df"].iloc[-max_bars:]
            return {
                "symbol": canonical,
                "timeframe": tf_norm,
                "df": df_c,
                "bars": _df_to_tv_bars(df_c, tf_norm),
                "source": f"{cached_entry['source']} (0ms)",
                "cache_hit": True,
            }

        if not refresh and tf_norm in ("30m", "1H", "4H") and (canonical, "15m") in _INTRA_CACHE and (time.time() - _INTRA_CACHE[(canonical, "15m")]["ts"]) < ttl_sec:
            base_15m = _INTRA_CACHE[(canonical, "15m")]["df"]
            if len(base_15m) >= 15:
                from market import aggregate
                bars_15m = _df_to_tv_bars(base_15m, "15m")
                agg_bars = aggregate(bars_15m, tf_norm)[-max_bars:]
                if agg_bars:
                    df_agg = pd.DataFrame(agg_bars)
                    ist_idx = pd.DatetimeIndex(pd.to_datetime(df_agg["time"], utc=True)).tz_convert("Asia/Kolkata").tz_localize(None)
                    df_agg.index = ist_idx
                    for b_row, ts_i in zip(agg_bars, ist_idx):
                        b_row["date"] = ts_i.strftime("%Y-%m-%d %H:%M")
                    return {
                        "symbol": canonical,
                        "timeframe": tf_norm,
                        "df": df_agg[["open", "high", "low", "close", "volume"]],
                        "bars": agg_bars,
                        "source": "AGGREGATED_FROM_15M_CACHE (0ms)",
                        "cache_hit": True,
                    }

    if not refresh:
        sq_df = _load_sqlite_bars(canonical, tf_norm, max_bars=max_bars)
        if sq_df is not None and len(sq_df) >= 10:
            with _CACHE_LOCK:
                _INTRA_CACHE[(canonical, tf_norm)] = {"ts": time.time(), "df": sq_df, "source": f"SHARED_SQLITE_CACHE ({tf_norm})"}
            return {
                "symbol": canonical,
                "timeframe": tf_norm,
                "df": sq_df,
                "bars": _df_to_tv_bars(sq_df, tf_norm),
                "source": f"SHARED_SQLITE_CACHE ({tf_norm}, 0ms)",
                "cache_hit": True,
            }
        if tf_norm in ("30m", "1H", "4H"):
            sq_15 = _load_sqlite_bars(canonical, "15m", max_bars=max_bars * 4)
            if sq_15 is not None and len(sq_15) >= 15:
                from market import aggregate
                bars_15 = _df_to_tv_bars(sq_15, "15m")
                agg_bars = aggregate(bars_15, tf_norm)[-max_bars:]
                if agg_bars:
                    df_agg = pd.DataFrame(agg_bars)
                    ist_idx = pd.DatetimeIndex(pd.to_datetime(df_agg["time"], utc=True)).tz_convert("Asia/Kolkata").tz_localize(None)
                    df_agg.index = ist_idx
                    for b_row, ts_i in zip(agg_bars, ist_idx):
                        b_row["date"] = ts_i.strftime("%Y-%m-%d %H:%M")
                    return {
                        "symbol": canonical,
                        "timeframe": tf_norm,
                        "df": df_agg[["open", "high", "low", "close", "volume"]],
                        "bars": agg_bars,
                        "source": f"SHARED_SQLITE_15M_AGG ({tf_norm}, 0ms)",
                        "cache_hit": True,
                    }

    chain = build_chain(cfg, False)
    yf_interval_map = {"1m": "1m", "3m": "1m", "5m": "5m", "10m": "5m", "15m": "15m", "30m": "30m", "1H": "60m", "4H": "60m"}
    yf_period_map = {"1m": "5d", "3m": "5d", "5m": "15d", "10m": "15d", "15m": "30d", "30m": "60d", "1H": "60d", "4H": "60d"}
    req_iv = yf_interval_map.get(tf_norm, "15m")
    req_per = yf_period_map.get(tf_norm, "30d")

    df_intra = None
    if ins is not None:
        got = chain.fetch_intraday([ins], interval=req_iv, period=req_per)
        df_intra = got.get(ins.key)
    else:
        y_sym = INDEX_YAHOO_MAP.get(canonical, f"{canonical}.NS")
        yp = YahooProvider(cfg)
        df_intra = yp._download_v8_single(y_sym, interval=req_iv, period=req_per)

    if df_intra is not None and len(df_intra):
        with _CACHE_LOCK:
            _INTRA_CACHE[(canonical, req_iv)] = {"ts": time.time(), "df": df_intra, "source": "UNIFIED_INTRADAY_STORE"}
            if req_iv == tf_norm:
                _INTRA_CACHE[(canonical, tf_norm)] = {"ts": time.time(), "df": df_intra, "source": "UNIFIED_INTRADAY_STORE"}
        df_out = df_intra.iloc[-max_bars:]
        bars_out = _df_to_tv_bars(df_out, tf_norm)
        if tf_norm in ("3m", "10m", "4H"):
            from market import aggregate
            try:
                raw_bars = _df_to_tv_bars(df_intra.iloc[-max_bars * 4:], req_iv)
                agg_bars = aggregate(raw_bars, tf_norm)[-max_bars:]
                if not agg_bars:
                    raise ValueError("No exact-timeframe aggregate bars")
                if agg_bars:
                    bars_out = agg_bars
                    df_agg = pd.DataFrame(agg_bars)
                    ist_idx = pd.DatetimeIndex(pd.to_datetime(df_agg["time"], utc=True)).tz_convert("Asia/Kolkata").tz_localize(None)
                    df_agg.index = ist_idx
                    for b_row, ts_i in zip(bars_out, ist_idx):
                        b_row["date"] = ts_i.strftime("%Y-%m-%d %H:%M")
                    df_out = df_agg[["open", "high", "low", "close", "volume"]]
            except Exception as exc:
                # Never return 1m/5m/60m bars under the requested 3m/10m/4H label.
                return {"symbol": canonical, "timeframe": tf_norm, "df": pd.DataFrame(),
                        "bars": [], "source": f"AGGREGATION_REJECTED_{type(exc).__name__}", "cache_hit": False}
        return {
            "symbol": canonical,
            "timeframe": tf_norm,
            "df": df_out,
            "bars": bars_out,
            "source": "UNIFIED_INTRADAY_ROUTER",
            "cache_hit": False,
        }

    return {"symbol": canonical, "timeframe": tf_norm, "df": pd.DataFrame(), "bars": [], "source": "EMPTY", "cache_hit": False}


def _cache_quality(df, timeframe, now=None):
    """Date-aware bar-age assessment. A cache hit never implies a live quote."""
    from .sessions import IST, last_completed_daily_session, market_open as cash_open
    import datetime as dt
    now = now or dt.datetime.now(IST)
    if now.tzinfo is None:
        raise ValueError("Naive as-of timestamp")
    local_now = now.astimezone(IST)
    if df is None or len(df) == 0:
        return {"stale": True, "reason": "NO_BARS", "asof": None, "age_seconds": None}
    ts = pd.Timestamp(df.index[-1])
    if ts.tzinfo:
        ts = ts.tz_convert(IST).tz_localize(None)
    asof_str = ts.isoformat()
    age_seconds = max(0.0, (local_now.replace(tzinfo=None) - ts.to_pydatetime()).total_seconds())
    if timeframe in ("1D", "1W"):
        completed_day = last_completed_daily_session(local_now)
        if completed_day is None:
            return {"stale": True, "reason": "EXCHANGE_CALENDAR_UNVERIFIED", "asof": asof_str, "age_seconds": round(age_seconds)}
        if timeframe == "1D":
            stale = ts.date() < completed_day
        else:
            target_friday = completed_day + dt.timedelta(days=4 - completed_day.weekday())
            if target_friday > completed_day:
                target_friday -= dt.timedelta(days=7)
            stale = ts.date() < target_friday
        return {"stale": bool(stale), "reason": "OLD_COMPLETED_BAR" if stale else "HISTORICAL_COMPLETED_BAR",
                "asof": asof_str, "age_seconds": round(age_seconds)}
    interval_mins = {"1m": 1, "3m": 3, "5m": 5, "10m": 10, "15m": 15, "30m": 30, "1H": 60, "4H": 240}.get(timeframe, 15)
    stale = not cash_open(local_now) or ts.date() != local_now.date() or age_seconds > max(180, interval_mins * 120)
    return {"stale": bool(stale), "reason": "HISTORICAL_ONLY" if not cash_open(local_now) else ("STALE_INTRADAY_BAR" if stale else "RECENT_UNVERIFIED_BAR"),
            "asof": asof_str, "age_seconds": round(age_seconds)}


def get_shared_bars(cfg, symbol: str, tf: str = "1D", refresh: bool = False, max_bars: int = 500) -> dict:
    """Unified zero-redundancy data accessor with both bar-age staleness & session-aware quality metadata."""
    res = _get_shared_bars_raw(cfg, symbol, tf=tf, refresh=refresh, max_bars=max_bars)
    pack = dict(res)
    meta = _staleness_meta(pack.get("df"), pack.get("timeframe", tf), cfg)
    quality = _cache_quality(pack.get("df"), pack.get("timeframe", tf))
    pack.update(meta)
    # Session-aware quality is authoritative. Never allow old intraday bars to be reported non-stale.
    pack["stale"] = quality["stale"]
    pack["data_quality"] = quality
    pack["data_asof"] = quality["asof"]
    pack["cache_stale"] = quality["stale"]
    pack["live_eligible"] = False
    pack["cache_provenance_verified"] = False
    return pack


def analyze_tv_chart(cfg, symbol: str, tf: str = "1D", refresh: bool = False, pine_code: str = "") -> dict:
    """Single-call unified endpoint payload for the TradingView Chart & Pine Scanner system tab."""
    pack = get_shared_bars(cfg, symbol, tf=tf, refresh=refresh, max_bars=450)
    sym = pack["symbol"]
    bars = pack["bars"]
    df = pack["df"]

    ap_res = extract_alphapulse_bar_signals(df, sym, cfg) if len(df) >= 30 else {"signals": [], "latest_plan": None, "overlays": {}, "oscillators": {}}

    is_idx = sym in INDEX_YAHOO_MAP or "NIFTY" in sym or "SENSEX" in sym
    s1s2_engine = DualEngineS1S2()
    s1s2_res = s1s2_engine.analyze(bars, timeframe=tf, instrument_type="Index" if is_idx else "Stock") if len(bars) >= 30 else {
        "status": "insufficient_data", "s1_signals": [], "s2_signals": [], "active_trade": None, "live_metrics": {}, "stats": {}, "recent_trades": []
    }

    active_pine = (pine_code or "").strip() or PRESET_PINE_SCANNERS["alphapulse_4setup"]["code"]
    pine_res = CustomPineScanner().evaluate(bars, active_pine, timeframe=tf, symbol=sym) if len(bars) >= 5 else {
        "status": "empty", "plots": [], "hlines": [], "signals": [], "problems": [], "summary": {}
    }

    with _CACHE_LOCK:
        screener_row = _LAST.get("snap_map", {}).get(sym)

    return {
        "status": "ok" if bars else "empty",
        "symbol": sym,
        "timeframe": tf,
        "source": pack["source"],
        "cache_hit": pack["cache_hit"],
        "stale": pack.get("stale", False),
        "cache_stale": pack.get("cache_stale", False),
        "data_asof": pack.get("data_asof"),
        "live_eligible": False,
        "data_quality": pack.get("data_quality"),
        "bar_age_hours": pack.get("bar_age_hours"),
        "last_bar_time": pack.get("last_bar_time"),
        "bars_count": len(bars),
        "bars": bars,
        "alphapulse": ap_res,
        "s1s2": s1s2_res,
        "pine": pine_res,
        "screener_card": screener_row,
        "presets": {k: {"name": v["name"], "description": v["description"], "code": v["code"]} for k, v in PRESET_PINE_SCANNERS.items()},
    }


def scan_cached_universe_pine(cfg, pine_code: str, tf: str = "1D", limit: int = 200) -> dict:
    """Run a custom Pine Script v6 scanner across all symbols currently in the shared cache."""
    t0 = time.time()
    active_pine = (pine_code or "").strip() or PRESET_PINE_SCANNERS["alphapulse_4setup"]["code"]
    scanner = CustomPineScanner()

    data_map = {}
    with _CACHE_LOCK:
        if tf == "1D" and _LAST["data"]:
            data_map = dict(_LAST["data"])
        elif tf != "1D":
            data_map = {k[0]: v["df"] for k, v in _INTRA_CACHE.items() if k[1] == tf and len(v.get("df", [])) >= 15}
            for sq_sym in ("RELIANCE", "TCS", "INFY", "ITC", "SBIN", "NIFTY", "BANKNIFTY"):
                if sq_sym not in data_map:
                    sq_df = _load_sqlite_bars(sq_sym, tf, max_bars=400) if tf in ("5m", "15m", "30m") else None
                    if sq_df is not None and len(sq_df) >= 20:
                        data_map[sq_sym] = sq_df

    if not data_map and tf == "1D":
        tag = _LAST.get("tag") or "-".join(resolve_provider_names(cfg))
        st = Store(cfg, tag)
        if st.data:
            data_map = {k: v.astype(float) for k, v in st.data.items() if len(v) >= 25}
            with _CACHE_LOCK:
                _LAST["data"] = dict(data_map)
    if tf == "1D":
        for sq_sym in ("RELIANCE", "TCS", "INFY", "ITC", "SBIN", "NIFTY", "BANKNIFTY"):
            if sq_sym not in data_map:
                sq_df = _load_sqlite_bars(sq_sym, "1D", max_bars=300)
                if sq_df is not None and len(sq_df) >= 25:
                    data_map[sq_sym] = sq_df

    inst_all, _, _ = load_universe(cfg.universe_csv)
    inst_map = {i.key: i for i in inst_all}
    sec_map = load_sectors(cfg)

    keys = list(data_map.keys())[: max(1, min(limit or 250, 3500))]
    hits = []
    for sym in keys:
        df = data_map[sym]
        if df is None or len(df) < 25:
            continue
        bars = _df_to_tv_bars(df.iloc[-260:], tf)
        res = scanner.evaluate(bars, active_pine, timeframe=tf, symbol=sym)
        sigs = res.get("signals") or []
        if not sigs:
            continue
        last_sig = sigs[-1]
        bars_ago = (len(bars) - 1) - int(last_sig["bar_index"])
        ins = inst_map.get(sym)
        with _CACHE_LOCK:
            sc_row = _LAST.get("snap_map", {}).get(sym) or {}
        bar_quality=_cache_quality(df,tf)
        source_stale=bool(bar_quality['stale'])
        hits.append({
            "symbol": sym,
            "name": ins.name if ins else sym,
            "sector": sec_map.get(ins.nse if ins else sym, "Unclassified"),
            "bars_ago": bars_ago,
            "is_fresh": bars_ago <= 2 and not source_stale,
            "bar_data_stale":source_stale,
            "bar_data_asof":bar_quality['asof'],
            "source_age_seconds":bar_quality['age_seconds'],
            "signal_type": last_sig["type"],
            "signal_label": last_sig["label"],
            "signal_setup": last_sig["setup"],
            "signal_time": last_sig["time"][:10] if tf == "1D" else last_sig["time"],
            "price": last_sig["price"],
            "trigger": last_sig["trigger"],
            "stop": last_sig["stop"],
            "target": last_sig["target"],
            "total_signals": len(sigs),
            "ap_setup": sc_row.get("setup") or "—",
            "ap_grade": sc_row.get("grade") or "—",
            "ap_score": sc_row.get("score") or 0.0,
        })

    hits.sort(key=lambda x: (0 if x["is_fresh"] else 1, x["bars_ago"], -float(x["ap_score"] or 0)))
    return {
        "status": "ok",  # legacy API envelope; individual hits carry conservative freshness
        "market_readiness": "RESEARCH_CACHE_ONLY_NO_LIVE_CONFIRMATION",
        "stale_hit_count":sum(bool(x.get('bar_data_stale')) for x in hits),
        "timeframe": tf,
        "scanned_symbols": len(keys),
        "matched_symbols": len(hits),
        "elapsed_ms": round((time.time() - t0) * 1000, 1),
        "zero_network_fetch": True,
        "hits": hits[:200],
    }


def chart(cfg, key, synthetic=False, bars=200, plan=None):
    _forbid_synthetic(synthetic)
    pack = get_shared_bars(cfg, key, tf="1D", refresh=False, max_bars=bars + 260)
    d = pack["df"]
    if d is None or len(d) == 0:
        raise KeyError(f"no price data for {key} - run the daily scan first")
    P = build_panel({key: d})
    F = FT.compute(P, None, None, cfg)
    c = lambda k: [None if (x != x) else round(float(x), 2) for x in F[k][key].iloc[-bars:]]
    ix = F["close"].index[-bars:]
    return {
        "key": key,
        "dates": [x.strftime("%Y-%m-%d") for x in ix],
        "o": c("open"), "h": c("high"), "l": c("low"), "c": c("close"),
        "v": [int(x) for x in F["volume"][key].iloc[-bars:].fillna(0)],
        "ema20": c("ema20"), "sma50": c("sma50"), "sma200": c("sma200"),
        "st": c("st_line"), "avwap": c("swinglow_avwap"), "hi20": c("hi20_prev"),
        "plan": plan,
        "source": pack["source"],
    }


def _prepare(cfg, years, synthetic, limit, refresh, need_full=False):
    """Load real history, build features, regime and scored events once; reuse while inputs are unchanged.
    v0.4 Memory Optimization: The full feature panels are ~1.4 GB on the full universe, so a plain backtest
    keeps only the close and observation panels plus pre-extracted arrays.
    `research()` asks for `need_full=True`."""
    _forbid_synthetic(synthetic)
    cfg_dict = asdict(cfg) if is_dataclass(cfg) else dict(vars(cfg))
    watch_paths = [cfg_dict.get(k) for k in ("universe_csv","fpi_csv","events_csv")]
    watch_paths += [cfg_dict.get("deals_dir")]
    file_fingerprints = []
    for path in watch_paths:
        pp = Path(str(path or ''))
        if pp.is_file():
            st = pp.stat(); file_fingerprints.append((str(pp), st.st_size, st.st_mtime_ns))
        elif pp.is_dir():
            file_fingerprints.extend((str(f), f.stat().st_size, f.stat().st_mtime_ns) for f in sorted(pp.glob('*.csv')))
    material = json.dumps({'version':'v665-prepared-v2','years':years,'limit':limit,
                           'config':cfg_dict,'files':file_fingerprints}, sort_keys=True, default=str)
    key = hashlib.sha256(material.encode('utf-8')).hexdigest()
    with _LOCK:
        fresh_cache = (time.time() - float(_BT.get('cached_at') or 0)) < max(60, int(getattr(cfg,'cache_ttl_min',20))*60)
        if _BT.get("key") == key and fresh_cache and not refresh and (_BT.get("full") or not need_full):
            return _BT
        inst, _, _ = load_universe(cfg.universe_csv)
        if limit:
            inst = inst[:limit]
        chain = build_chain(cfg, False)
        pack = get_prices(cfg, inst, chain, years, refresh)
        if not pack["data"] or pack["bench"] is None:
            raise RuntimeError("no real price history available (check network / provider) - cannot backtest")
        with _CACHE_LOCK:
            if _LAST["data"] is None:
                _LAST["data"] = {}
            _LAST["data"].update(pack["data"])
        bench = pack["bench"]
        P = build_panel(pack["data"], bench.index)
        F = FT.compute(P, bench["close"], pack["vix"], cfg)
        del P
        reg = FT.regime(F, bench["close"], pack["vix"])
        sec = load_sectors(cfg)
        inst_map = {i.key: i for i in inst}
        cols = list(F["close"].columns)
        names = {n: k for k, n in enumerate(sorted({sec.get(inst_map[c].nse or "", "") for c in cols} - {"", "Unclassified"}))}
        codes = np.array([names.get(sec.get(inst_map[c].nse or "", ""), -1) for c in cols])
        params = ST.Params(confirmation_mode=getattr(cfg, "confirmation_mode", "baseline"))
        E = RS.build_events(F, reg, params=params)
        arrays = EN.prepare_arrays(F)
        _BT.clear()
        _BT.update({
            "key": key, "cached_at": time.time(),
            "F": F if need_full else {"close": F["close"], "traded": F["traded"]},
            "full": need_full,
            "reg": reg,
            "E": E,
            "bench": bench["close"],
            "sec": codes,
            "n": len(pack["data"]),
            "asked": len(inst),
            "coverage": pack.get("coverage"),
            "arrays": arrays,
            "synthetic": False,
            "nse_of_key": {k: (inst_map[k].nse if k in inst_map else k) for k in cols},
        })
        if not need_full:
            del F
        return _BT


def _bt_from(cfg, p):
    def supplied(name, fallback):
        value=p.get(name)
        return fallback if value is None or value == "" else value
    kw = dict(
        initial=float(supplied("capital", cfg.capital)),
        risk_pct=float(supplied("risk_pct", cfg.risk_pct)),
        max_positions=int(supplied("max_positions", cfg.max_positions)),
        max_pos_pct=float(supplied("max_pos_pct", cfg.max_pos_pct)),
        adv_cap_pct=float(supplied("adv_cap_pct", cfg.adv_cap_pct)),
        max_heat_pct=float(supplied("max_heat_pct", cfg.max_heat_pct)),
        max_per_sector=int(supplied("max_per_sector", cfg.max_per_sector)),
        min_grade=p.get("min_grade") or "B",
        exit_model=p.get("exit_model") or "fixed",
        block_risk_off=bool(p.get("block_risk_off")),
        setups=tuple(p.get("setups") or ()),
        start=p.get("start") or None,
        end=p.get("end") or None,
    )
    if p.get("trail_atr") is not None and p.get("trail_atr") != "":
        kw["trail_atr"] = float(p["trail_atr"])
    kw["max_hold"] = int(supplied("max_hold",(40 if kw["exit_model"] == "trail" else cfg.max_hold)))
    cm = CostModel()
    if p.get("slip_bps") not in (None, ""):
        cm.slip_base_bps = float(p["slip_bps"])
    kw["costs"] = cm
    bt = EN.BT(**kw)
    EN.validate_backtest_config(bt)
    return bt


def backtest(cfg, p, synthetic=False):
    _forbid_synthetic(synthetic)
    years = float(p.get("years") or 5)
    prep = _prepare(cfg, years, False, int(p.get("limit") or 0), bool(p.get("refresh")), need_full=False)
    bt = _bt_from(cfg, p)
    t0 = time.time()
    E, skipped = prep["E"], 0
    ev_map = load_events(getattr(cfg, "events_csv", "data/events.csv"))
    if p.get("skip_events") and ev_map:
        n0 = len(E)
        E = block_events(E, prep["F"]["close"].index, prep["nse_of_key"], ev_map, bt.max_hold)
        skipped = n0 - len(E)
    res = EN.run(prep["F"], E, prep["reg"], bt, prep["sec"], prep["arrays"])
    if res.get("unresolved_positions"):
        return {"error": "UNVERIFIED_TERMINAL_VALUATION",
                "unresolved_positions": res["unresolved_positions"],
                "data_policy": "REAL_ONLY", "assumptions": _assumptions(bt, prep)}
    if res["trades"].empty:
        return {"error": "no trades under these settings (try grade C, more symbols or a longer period)", "assumptions": _assumptions(bt, prep)}
    bench = prep["bench"]
    S = STT.summarize(res, bench)
    if S.get("error"):
        # Do not present carried-forward terminal marks as verified trade
        # performance or a computed equity curve.
        return {"error": S["error"],
                "unresolved_positions": S.get("unresolved_positions", []),
                "data_policy": "REAL_ONLY",
                "assumptions": _assumptions(bt, prep)}
    tr = res["trades"].copy()
    tr["entry_date"], tr["exit_date"] = tr["entry_date"].dt.strftime("%Y-%m-%d"), tr["exit_date"].dt.strftime("%Y-%m-%d")
    cols = ["key", "setup", "grade", "score", "entry_date", "exit_date", "entry", "exit", "qty", "R", "ret_pct", "pnl", "fees", "bars", "reason", "regime"]
    cols = [c for c in cols if c in tr.columns]
    settings = {
        "years": years,
        "min_grade": bt.min_grade,
        "exit": bt.exit_model,
        "max_positions": bt.max_positions,
        "risk_pct": bt.risk_pct,
        "setups": list(bt.setups) or "all",
        "block_risk_off": bt.block_risk_off,
        "skip_events": bool(p.get("skip_events") and ev_map),
        "slip_bps": bt.costs.slip_base_bps,
        "events_removed": skipped,
    }
    return {
        "summary": S,
        "curves": STT.curves(res, bench),
        "assumptions": _assumptions(bt, prep),
        "seconds": round(time.time() - t0, 1),
        "settings": settings,
        "data_policy": "REAL_ONLY",
        "trades": json.loads(tr[cols].tail(500).round(2).to_json(orient="records")),
    }


def _assumptions(bt, prep):
    return {
        "symbols": prep["n"],
        "asked": prep["asked"],
        "synthetic": False,
        "data_policy": "REAL_ONLY",
        "round_trip_cost_pct": round(bt.costs.round_trip_pct(), 2),
        "slippage_base_bps": bt.costs.slip_base_bps,
        "flows_in_score": False,
        "survivorship": "universe = today's listings; delisted/failed stocks are absent, so results are optimistic",
        "regime": "same Nifty-trend + breadth + VIX rule as the live scanner (VIX only if available)",
        "coverage": prep.get("coverage"),
    }


def research(cfg, p, synthetic=False):
    _forbid_synthetic(synthetic)
    years = float(p.get("years") or 5)
    prep = _prepare(cfg, years, False, int(p.get("limit") or 0), bool(p.get("refresh")), need_full=True)
    t = RS.tournament(prep["F"], prep["reg"], prep["bench"], prep["sec"])
    st = RS.signal_study(prep["F"])
    tab = t["table"]
    return {
        "tournament": json.loads(tab.round(3).to_json(orient="records")) if len(tab) else [],
        "split": t.get("split_date"),
        "rank_corr": t.get("rank_corr"),
        "verdict": t.get("verdict"),
        "is_end_date": t.get("is_end_date"),
        "oos_start_date": t.get("oos_start_date"),
        "temporal_overlap": t.get("temporal_overlap"),
        "validation_warning": t.get("validation_warning"),
        "study": json.loads(st.round(3).to_json(orient="records")) if len(st) else [],
        "assumptions": _assumptions(EN.BT(), prep),
        "data_policy": "REAL_ONLY",
    }


def intraday_study(cfg, synthetic=False, top=None, no_download=False, include_sqlite_fallback=True):
    """Do the intraday labels carry any edge on real 15m history? (Yahoo: ~60 days or SQLite 15m cache)."""
    _forbid_synthetic(synthetic)
    import hashlib
    from .intraday import study
    inst_all, _, _ = load_universe(cfg.universe_csv)
    snap = _build_default_liquid_snap(cfg, inst_all, top=top)
    by = {i.key: i for i in inst_all}
    inst = [by[k] for k in snap["key"] if k in by]
    trend = dict(zip(snap["key"], snap["trend"]))
    raw = {}
    if not no_download:
        try:
            raw = build_chain(cfg, False).fetch_intraday(inst, cfg.intraday_interval, "60d") or {}
        except MarketDataCancelled:
            raise
        except Exception:
            raw = {}
    for sq_sym in ("RELIANCE", "TCS", "INFY", "ITC", "SBIN") if include_sqlite_fallback else ():
        if sq_sym not in raw or raw[sq_sym] is None or len(raw[sq_sym]) < 120:
            sq_df = _load_sqlite_bars(sq_sym, "15m", max_bars=3100)
            if sq_df is not None and len(sq_df) >= 120:
                raw[sq_sym] = sq_df
    now_ts = time.time()
    with _CACHE_LOCK:
        for k, df_i in raw.items():
            if df_i is not None and len(df_i):
                _INTRA_CACHE[(k, cfg.intraday_interval)] = {"ts": now_ts, "df": df_i, "source": "SHARED_60D_15M_STUDY"}
    df = study(raw, {},
               asof=pd.Timestamp.now(tz=IST), interval_minutes=15)
    bars = int(np.median([len(d) for d in raw.values()])) if raw else 0
    all_starts = [str(d.index[0])[:10] for d in raw.values() if d is not None and len(d)]
    all_ends = [str(d.index[-1])[:10] for d in raw.values() if d is not None and len(d)]
    date_win = {"start": min(all_starts) if all_starts else None, "end": max(all_ends) if all_ends else None}
    ds_id = hashlib.sha256(json.dumps({"s": sorted(raw.keys()), "w": date_win, "b": bars}, sort_keys=True).encode()).hexdigest()[:16] if raw else None
    rows_out = json.loads(df.to_json(orient="records")) if len(df) else []
    return {
        "status": "COMPUTED" if rows_out else "NO_VALIDATED_STUDY",
        "dataset_id": ds_id,
        "date_window": date_win,
        "rows": rows_out, "symbols": len(raw), "bars": bars,
        "data_policy": "REAL_ONLY", "entry_assumption": "NEXT_15M_BAR_OPEN",
        "exit_assumption": "FUTURE_BAR_CLOSE_SAME_SESSION",
        "performance_certified": False,
        "limitations": "Gross returns before spread/fees; exploratory in-sample date-clustered statistics, not independent alpha"
    }


def analyze_macro(cfg, scenario: str = "live", custom_overrides: dict | None = None, refresh_live: bool = False) -> dict:
    """Run the 4-Layer Causal Macro-Sector & Stock Impact Analyst Engine on the shared universe snapshot."""
    with _CACHE_LOCK:
        snap_rows = list((_LAST.get("snap_map") or {}).values())
    # No current scanner snapshot means NO stock-level technical score.
    # Do not invent grade B, 62-point signals, or price 0 for 300 reference stocks.
    # The macro scenario engine can still show sub-industry illustrations.
    return analyze_macro_impact(
        stocks_rows=snap_rows,
        scenario=scenario,
        custom_overrides=custom_overrides,
        cfg=cfg,
        refresh_live=refresh_live,
    )

import math, sqlite3
from typing import Any

NINE_SECTOR_MATRIX: dict[str, dict[str, Any]] = {
    "Scheduled Commercial Banks": {
        "industrial_beneish_piotroski_valid": False,
        "valuation_model": "RESIDUAL_INCOME_OR_JUSTIFIED_PB",
        "mandatory_kpis": ["NIM (%)", "ROA (>=1.1%)", "ROE - ke", "GNPA (%)", "NNPA (<1.0% Track A)", "PCR (>=70% ex write-offs)", "CASA (%)", "CET1 (>=12.5%)", "Fresh Slippage Ratio"],
        "forensic_red_flags": ["RBI divergence in NPA classification", "Evergreening via corporate bond/restructured book", "Falling CASA with bulk deposit spikes"],
    },
    "NBFCs & Housing Finance (HFCs)": {
        "industrial_beneish_piotroski_valid": False,
        "valuation_model": "RESIDUAL_INCOME_OR_JUSTIFIED_PB",
        "mandatory_kpis": ["AUM Spread (Yield - CoF)", "ROA (%)", "Stage-2 & Stage-3 ECL (%)", "CRAR / Tier-1 (%)", "ALM 1-30d & 1-3m Cumulative Mismatch"],
        "forensic_red_flags": ["Short-term CP funding long-term developer/unsecured loans", "Direct assignment upfronting income", "Rising Stage-2 delinquency masked by AUM growth"],
    },
    "Life & General Insurers": {
        "industrial_beneish_piotroski_valid": False,
        "valuation_model": "EMBEDDED_VALUE_ROEV_MULTIPLIER",
        "mandatory_kpis": ["VNB Margin (%)", "13th & 61st Month Persistency (%)", "Operating ROEV (%)", "Solvency Ratio", "Combined Ratio (<100% General)"],
        "forensic_red_flags": ["Aggressive persistency assumptions inflating VNB", "Banca channel concentration", "Motor TP / health claim reserve inadequacy"],
    },
    "REITs & InvITs": {
        "industrial_beneish_piotroski_valid": False,
        "valuation_model": "NDCF_DISTRIBUTION_YIELD_MODEL",
        "mandatory_kpis": ["Net Distributable Cash Flow (NDCF) Yield", "Distribution Coverage Ratio", "Committed Occupancy (%)", "WALE (Years)", "Net Debt / GAV"],
        "forensic_red_flags": ["Distributions funded via debt instead of operating cash flow", "Sponsor related-party asset drop-downs at inflated cap rates"],
    },
    "IT Services & SaaS": {
        "industrial_beneish_piotroski_valid": True,
        "valuation_model": "FCFF_DCF_AND_REVERSE_DCF",
        "mandatory_kpis": ["Constant-Currency Revenue Growth", "TCV Net-New Deal Bookings", "Utilization (%)", "Attrition (%)", "DSO incl. Unbilled Revenue", "FCF / PAT (>=80%)"],
        "forensic_red_flags": ["Spiking unbilled revenue (contract assets) masking client disputes", "Capitalizing routine software maintenance costs"],
    },
    "Consumer, FMCG & Retail": {
        "industrial_beneish_piotroski_valid": True,
        "valuation_model": "FCFF_DCF_AND_REVERSE_DCF",
        "mandatory_kpis": ["Underlying Volume Growth (UVG)", "Same-Store Sales Growth (SSSG)", "Revenue per Sq. Ft.", "Gross Margin Expansion", "Lease-Adjusted ROIC"],
        "forensic_red_flags": ["Acquisition roll-ups masking negative organic SSSG", "Q4 channel stuffing (receivable days spike + dealer incentives)"],
    },
    "Industrials, Infra & Capital Goods": {
        "industrial_beneish_piotroski_valid": True,
        "valuation_model": "FCFF_DCF_AND_ORDERBOOK_CONVERSION",
        "mandatory_kpis": ["Executable Order Book / TTM Billings", "Order Inflow Margin", "Cash Conversion Cycle (CCC)", "Retention Money Ageing", "CFO / EBITDA"],
        "forensic_red_flags": ["Slow-moving/stalled bids counted in backlog", "Rising CWIP or unbilled contract assets with multi-quarter negative CFO"],
    },
    "Pharma, Healthcare & Diagnostics": {
        "industrial_beneish_piotroski_valid": True,
        "valuation_model": "FCFF_DCF_AND_PIPELINE_ADJUSTED",
        "mandatory_kpis": ["USFDA Plant Status (OAI/WL/Import Alert)", "India Chronic Branded Share (%)", "US Generics Price Erosion", "R&D Expensed vs. Capitalized", "ROIC"],
        "forensic_red_flags": ["One-off exclusivity launch mistaken for core run-rate", "Capitalizing failed R&D intangibles (AQI spike)"],
    },
    "Cyclicals (Metals, Cement, Chemicals) & Real Estate": {
        "industrial_beneish_piotroski_valid": True,
        "valuation_model": "MID_CYCLE_NORMALIZED_EV_EBITDA_AND_NAV",
        "mandatory_kpis": ["Mid-Cycle Normalized EBITDA/ton", "Capacity Utilization (%)", "Replacement Cost Multiple", "Real Estate Presales -> Collections -> Operating Cash Flow"],
        "forensic_red_flags": ["Peak-cycle low P/E trap at top of commodity spread cycle", "Real estate booked presales without customer cash collections"],
    },
}



def classify_nine_sector_vertical(symbol: str, name: str = "", raw_sector: str = "") -> dict[str, Any]:
    """Classify any NSE/BSE equity symbol into one of the 9 institutional accounting verticals (Prompt 53)."""
    s = str(symbol or "").upper().strip()
    nm = str(name or "").upper()
    sec = str(raw_sector or "").upper()

    banks = {"HDFCBANK", "ICICIBANK", "SBIN", "KOTAKBANK", "AXISBANK", "INDUSINDBK", "BANKBARODA", "PNB", "CANBK", "UNIONBANK", "IDFCFIRSTB", "FEDERALBNK", "AUBANK", "BANDHANBNK", "IDBI", "IOB", "INDIANB", "KARURVYSYA", "RBLBANK", "YESBANK"}
    nbfcs = {"BAJFINANCE", "BAJAJFINSV", "CHOLAFIN", "SHRIRAMFIN", "MUTHOOTFIN", "PFC", "RECLTD", "IREDA", "IRFC", "JIOFIN", "LICHSGFIN", "MANAPPURAM", "M&MFIN", "POONAWALLA", "SUNDARMFIN", "AAVAS", "APTUS", "HOMEFIRST", "HUDCO", "SBICARD"}
    insurers = {"LICI", "SBILIFE", "HDFCLIFE", "ICICIPRULI", "ICICIGI", "STARHEALTH", "NIACL", "GICRE", "GODIGIT"}
    reits = {"EMBASSY", "MINDSPACE", "BROOKFIELD", "NEXUSSELECT", "INDIGRID", "POWERGRIDINV"}

    if s in banks or "BANK" in nm:
        vert = "Scheduled Commercial Banks"
    elif s in insurers or "INSUR" in nm or "LIFE" in s:
        vert = "Life & General Insurers"
    elif s in reits or "REIT" in nm or "INVIT" in nm:
        vert = "REITs & InvITs"
    elif s in nbfcs or any(k in nm or k in sec for k in ("FINANCE", "FIN", "HOUSING", "CREDIT", "CAPITAL", "LEND")):
        vert = "NBFCs & Housing Finance (HFCs)"
    elif any(k in nm or k in sec for k in ("IT ", "SOFTWARE", "TECH", "INFOSYS", "WIPRO", "TCS", "HCL", "DIGITAL", "SAAS")):
        vert = "IT Services & SaaS"
    elif any(k in nm or k in sec for k in ("PHARMA", "HEALTH", "HOSP", "DIAGNOSTIC", "MED", "LAB", "BIO", "DRUG")):
        vert = "Pharma, Healthcare & Diagnostics"
    elif any(k in nm or k in sec for k in ("FMCG", "CONSUMER", "RETAIL", "FOOD", "BEVERAGE", "PAINT", "TITAN", "TRENT", "DMART", "APPAREL")):
        vert = "Consumer, FMCG & Retail"
    elif any(k in nm or k in sec for k in ("STEEL", "METAL", "CEMENT", "CHEM", "REALTY", "REAL ESTATE", "DLF", "OBEROI", "PRESTIGE", "MINING", "ALUM", "COPPER", "SUGAR", "PAPER")):
        vert = "Cyclicals (Metals, Cement, Chemicals) & Real Estate"
    else:
        vert = "Industrials, Infra & Capital Goods"

    meta = NINE_SECTOR_MATRIX[vert]
    return {
        "symbol": s,
        "vertical": vert,
        "industrial_beneish_piotroski_valid": meta["industrial_beneish_piotroski_valid"],
        "valuation_model": meta["valuation_model"],
        "mandatory_kpis": meta["mandatory_kpis"],
        "forensic_red_flags": meta["forensic_red_flags"],
    }



def classify_stock_horizon_tracks(row: dict[str, Any]) -> dict[str, Any]:
    """Classify any Indian cash equity (across all 3,226 mapped stocks) into its
    9-Sector Accounting Vertical and applicable Multi-Horizon Algo Tracks:
    - horizon_intraday: Track E (Intraday Cash MIS 15m)
    - horizon_swing: Track D (Swing Catalyst / VCP / Pullback 1-40D)
    - horizon_positional: Track A/C (Positional Compounders & Turnarounds 3-24M)
    - horizon_multibagger: Track B (Multibagger Discovery 2-5Y)
    """
    sym = str(row.get("symbol") or row.get("key") or "").upper().strip()
    name = str(row.get("name") or "")
    sec = str(row.get("sector") or "Unclassified")
    vert = classify_nine_sector_vertical(sym, name, sec)
    rank = int(row.get("rank") or 999)
    px = float(row.get("price") or row.get("close") or 0.0)
    score = float(row.get("score") or row.get("convictionScore") or 0.0)
    rs_pct = float(row.get("rs_pct") or row.get("rsRating") or 50.0)
    setup = str(row.get("setup") or row.get("setupCode") or "")
    stage2 = confirmed_true(row.get("stage2", False))
    vcp = confirmed_true(row.get("vcp_proxy")) or confirmed_true(row.get("vcpProxy"))
    rvol = float(row.get("rvol") or 1.0)
    turnover_cr = float(row.get("turnover_cr") or row.get("turnoverCr") or 0.0)
    deal_net = float(row.get("deal_net_cr") or row.get("dealNetCr") or 0.0)
    fpi_streak = int(row.get("fpi_streak") or row.get("fpiStreak") or 0)

    tracks: list[str] = []
    # Track E: Intraday Cash MIS (Liquid Large/Mid Cap or high RVOL/turnover mainboard cash)
    if rank <= 500 or turnover_cr >= 5.0 or (px > 0 and rvol >= 1.2):
        tracks.append("horizon_intraday")
    # Track D: Swing 1-40D (Breakout, RS-Leader, Pullback, Bounce, Stage-2/Dip watch, VCP, Big Buying, or liquid top-500)
    if setup in ("BREAKOUT", "RS-LEADER", "PULLBACK", "BOUNCE", "STAGE2-WATCH", "DIP-WATCH") or vcp or stage2 or deal_net >= 10.0 or rank <= 500:
        tracks.append("horizon_swing")
    # Track A/C: Positional 3-24M (Large/Mid Cap compounders & Stage-2/turnaround franchises)
    if rank <= 750 or stage2 or score >= 55.0 or fpi_streak >= 1:
        tracks.append("horizon_positional")
    # Track B: Multibagger Discovery 2-5Y (Mid/Small/Micro/SME growth universe rank 101..3226 or high RS/institutional accumulation)
    if rank >= 101 or rs_pct >= 68.0 or deal_net >= 15.0 or fpi_streak >= 2 or score >= 62.0:
        tracks.append("horizon_multibagger")

    if not tracks:
        tracks = ["horizon_multibagger", "horizon_swing"]

    if (rank >= 101 and (rs_pct >= 72.0 or deal_net >= 25.0 or fpi_streak >= 2)) or rank > 750:
        primary = "MULTIBAGGER 2-5Y"
    elif setup in ("BREAKOUT", "RS-LEADER") or vcp:
        primary = "SWING 1-40D"
    elif rank <= 250 and (stage2 or score >= 60.0):
        primary = "POSITIONAL 3-24M"
    elif rank <= 500 and px > 0 and rvol >= 1.35:
        primary = "INTRADAY MIS"
    elif rank <= 500:
        primary = "POSITIONAL 3-24M"
    else:
        primary = "MULTIBAGGER 2-5Y"

    return {
        "nine_sector_vertical": vert["vertical"],
        "nineSectorVertical": vert["vertical"],
        "valuation_model": vert["valuation_model"],
        "valuationModel": vert["valuation_model"],
        "horizon_track": primary,
        "horizonTrack": primary,
        "horizon_tracks": tracks,
        "horizonTracks": tracks,
    }



def build_deals_and_fpi_flow_records(cfg: Any) -> list[dict[str, Any]]:
    """Load real NSE Bulk/Block Deals (from data/deals/*.csv) and FPI quarterly shareholding (data/fpi_holding.csv)
    without network calls so Institutional Flow Matrix and Big Buy/Sell badges populate immediately on startup.
    """
    from .flows import load_deals, load_fpi, big_flag
    deals_df = load_deals(cfg)
    fpi_df = load_fpi(cfg)
    symbols: set[str] = set()
    if deals_df is not None and len(deals_df):
        symbols.update(str(s).upper().strip() for s in deals_df.index)
    if fpi_df is not None and len(fpi_df):
        symbols.update(str(s).upper().strip() for s in fpi_df.index)

    out: list[dict[str, Any]] = []
    for sym in sorted(symbols):
        if not sym:
            continue
        d_for = float(deals_df.loc[sym, "deal_foreign_cr"]) if (deals_df is not None and sym in deals_df.index) else 0.0
        d_dii = float(deals_df.loc[sym, "deal_dii_cr"]) if (deals_df is not None and sym in deals_df.index) else 0.0
        d_hni = float(deals_df.loc[sym, "deal_hni_cr"]) if (deals_df is not None and sym in deals_df.index) else 0.0
        d_prop = float(deals_df.loc[sym, "deal_prop_cr"]) if (deals_df is not None and sym in deals_df.index) else 0.0
        d_net = float(deals_df.loc[sym, "deal_net_cr"]) if (deals_df is not None and sym in deals_df.index) else 0.0
        f_streak = int(fpi_df.loc[sym, "fpi_streak"]) if (fpi_df is not None and sym in fpi_df.index) else 0
        f_qoq = float(fpi_df.loc[sym, "fpi_qoq"]) if (fpi_df is not None and sym in fpi_df.index) else 0.0

        flag = big_flag(d_net, 10.0, cfg)
        if not flag and abs(d_net) > 0.01:
            flag = "DEAL"
        side = "BUY" if d_net > 0.01 else ("SELL" if d_net < -0.01 else ("BUY" if f_streak >= 2 else "NEUTRAL"))
        tags_list = []
        if abs(d_net) > 0.01 or abs(d_prop) > 0.01:
            who = max((("FOREIGN", d_for), ("DII", d_dii), ("HNI", d_hni)), key=lambda t: abs(t[1]))
            lead_str = f"{who[0]} ₹{abs(who[1]):.1f}Cr" if abs(who[1]) > 0.01 else f"Net ₹{d_net:+.1f}Cr"
            lbl_f = flag or "DEAL"
            tags_list.append(f"{lbl_f} ({lead_str}; Net ₹{d_net:+.1f}Cr, Prop ₹{d_prop:+.1f}Cr Excl)")
        if f_streak >= 2 and f_qoq > 0:
            tags_list.append(f"FPI SLOW ACCUMULATION ({f_streak}Q rising, {f_qoq:+.2f}pp QoQ)")
        elif f_qoq <= -0.5:
            tags_list.append(f"FPI cutting ({f_qoq:+.2f}pp QoQ)")

        out.append({
            "symbol": sym,
            "dealForeignCr": round(d_for, 2),
            "dealDiiCr": round(d_dii, 2),
            "dealHniCr": round(d_hni, 2),
            "dealPropCr": round(d_prop, 2),
            "dealNetCr": round(d_net, 2),
            "flowFlag": flag,
            "flowSide": side,
            "flowTags": " • ".join(tags_list) if tags_list else "Institutional Deal Disclosed",
            "isBigBuying": bool(flag == "BIG BUY"),
            "isBigSelling": bool(flag == "BIG SELL"),
            "fpiStreak": f_streak,
            "fpiQoq": round(f_qoq, 2),
            "isFpiSlowAccum": bool(f_streak >= 2 and f_qoq > 0),
        })
    out.sort(key=lambda r: abs(r["dealNetCr"]), reverse=True)
    return out


REFERENCE_FUNDAMENTALS_FY23_FY26: list[tuple] = [
    # (symbol, fy, rev_cr, pat_cr, eps, roce_pct, roe_pct, debt_eq, fcf_cr, pe, prom_pct, fpi_pct, dii_pct)
    ("TCS", 2023, 225458, 42147, 115.2, 58.4, 46.9, 0.08, 38900, 29.5, 72.3, 12.7, 9.8),
    ("TCS", 2024, 240893, 45908, 126.9, 64.1, 50.8, 0.08, 42300, 28.4, 71.8, 12.9, 10.4),
    ("TCS", 2025, 259200, 49850, 137.8, 66.2, 52.4, 0.07, 45600, 27.2, 71.8, 13.1, 10.8),
    ("TCS", 2026, 281400, 54920, 151.8, 67.5, 53.6, 0.06, 49800, 25.8, 71.8, 13.4, 11.1),
    ("INFY", 2023, 146767, 24095, 57.6, 40.5, 31.8, 0.11, 20400, 24.8, 15.1, 34.2, 32.5),
    ("INFY", 2024, 153670, 26233, 63.4, 41.2, 32.1, 0.10, 22800, 23.6, 14.8, 34.6, 33.1),
    ("INFY", 2025, 164800, 28650, 69.2, 42.8, 33.4, 0.09, 25100, 22.4, 14.8, 35.1, 33.6),
    ("INFY", 2026, 179400, 31800, 76.8, 44.1, 34.5, 0.08, 28200, 21.2, 14.8, 35.5, 34.0),
    ("HAL", 2023, 26927, 5828, 87.1, 30.6, 26.8, 0.01, 5120, 32.0, 71.6, 9.4, 11.8),
    ("HAL", 2024, 30381, 7621, 113.9, 38.9, 28.9, 0.00, 6840, 30.5, 71.6, 11.8, 10.2),
    ("HAL", 2025, 34850, 8840, 132.2, 40.2, 29.8, 0.00, 7690, 28.4, 71.6, 12.6, 10.5),
    ("HAL", 2026, 40200, 10450, 156.3, 41.8, 31.0, 0.00, 9120, 26.1, 71.6, 13.2, 10.9),
    ("BEL", 2023, 17734, 2986, 4.09, 29.8, 22.8, 0.00, 2490, 34.0, 51.1, 16.8, 24.2),
    ("BEL", 2024, 20268, 3985, 5.45, 34.6, 26.2, 0.00, 3520, 31.8, 51.1, 17.5, 23.8),
    ("BEL", 2025, 23850, 4760, 6.51, 36.4, 27.5, 0.00, 4180, 29.5, 51.1, 18.2, 23.6),
    ("BEL", 2026, 28100, 5690, 7.78, 38.1, 28.9, 0.00, 5040, 27.2, 51.1, 18.9, 23.4),
    ("TRENT", 2023, 8242, 394, 11.1, 16.8, 14.5, 0.42, 310, 92.0, 37.0, 24.8, 16.2),
    ("TRENT", 2024, 12375, 1074, 30.2, 27.4, 24.8, 0.31, 890, 78.0, 37.0, 26.9, 15.8),
    ("TRENT", 2025, 16980, 1620, 45.6, 33.2, 29.4, 0.24, 1380, 64.5, 37.0, 28.1, 16.1),
    ("TRENT", 2026, 22450, 2280, 64.1, 37.8, 32.6, 0.18, 1960, 54.0, 37.0, 29.4, 16.5),
    ("ITC", 2023, 70937, 19192, 15.4, 39.2, 29.1, 0.01, 16400, 26.4, 0.0, 43.3, 42.1),
    ("ITC", 2024, 70881, 20422, 16.4, 37.8, 28.4, 0.01, 17200, 25.8, 0.0, 40.4, 43.8),
    ("ITC", 2025, 76450, 22180, 17.8, 39.5, 29.6, 0.01, 19100, 24.2, 0.0, 40.9, 44.1),
    ("ITC", 2026, 83200, 24350, 19.5, 41.0, 30.8, 0.01, 21200, 22.9, 0.0, 41.5, 44.3),
    ("LT", 2023, 183341, 10471, 74.5, 14.8, 12.2, 0.88, 9400, 31.2, 0.0, 24.1, 36.8),
    ("LT", 2024, 221113, 13059, 93.1, 17.2, 14.9, 0.78, 11800, 28.9, 0.0, 24.6, 37.4),
    ("LT", 2025, 254800, 15940, 115.8, 19.4, 17.1, 0.69, 14200, 26.4, 0.0, 25.2, 38.0),
    ("LT", 2026, 291500, 19250, 139.9, 21.2, 18.8, 0.61, 17100, 23.8, 0.0, 25.8, 38.4),
    ("BHARTIARTL", 2023, 139145, 8346, 14.8, 14.2, 11.4, 1.85, 18500, 48.0, 55.1, 21.8, 19.2),
    ("BHARTIARTL", 2024, 149982, 12670, 22.1, 17.6, 15.8, 1.52, 26400, 39.5, 53.5, 24.1, 19.5),
    ("BHARTIARTL", 2025, 171400, 21800, 37.8, 22.4, 22.1, 1.18, 34800, 31.2, 53.1, 25.4, 19.8),
    ("BHARTIARTL", 2026, 196800, 29400, 50.9, 26.8, 26.4, 0.89, 43200, 24.8, 53.1, 26.2, 20.1),
    ("RELIANCE", 2023, 877835, 66702, 49.3, 12.4, 9.4, 0.44, 34200, 25.4, 50.4, 22.5, 16.0),
    ("RELIANCE", 2024, 901064, 69621, 51.4, 12.8, 9.6, 0.41, 41800, 24.6, 50.3, 22.1, 16.8),
    ("RELIANCE", 2025, 968500, 76400, 56.4, 13.9, 10.4, 0.37, 52400, 22.8, 50.3, 22.4, 17.2),
    ("RELIANCE", 2026, 1048000, 85900, 63.5, 15.2, 11.4, 0.33, 63800, 20.4, 50.3, 22.9, 17.6),
    ("ICICIBANK", 2023, 129063, 31896, 45.7, 17.8, 17.2, 0.65, 28400, 19.8, 0.0, 44.5, 44.8),
    ("ICICIBANK", 2024, 159516, 40888, 58.4, 18.9, 18.6, 0.62, 36200, 18.4, 0.0, 44.8, 45.1),
    ("ICICIBANK", 2025, 182400, 46800, 66.5, 19.4, 18.9, 0.59, 41500, 17.2, 0.0, 45.2, 45.3),
    ("ICICIBANK", 2026, 208500, 53600, 76.1, 19.9, 19.2, 0.56, 47600, 15.9, 0.0, 45.6, 45.5),
    ("HDFCBANK", 2023, 192800, 44109, 79.1, 17.1, 17.0, 0.72, 38900, 18.9, 0.0, 47.8, 30.4),
    ("HDFCBANK", 2024, 283649, 60812, 80.1, 16.4, 16.1, 0.78, 51200, 17.6, 0.0, 47.2, 33.5),
    ("HDFCBANK", 2025, 318400, 68900, 90.4, 17.2, 16.8, 0.71, 58400, 16.4, 0.0, 47.9, 34.1),
    ("HDFCBANK", 2026, 358900, 78600, 103.1, 18.1, 17.6, 0.66, 67200, 15.2, 0.0, 48.5, 34.6),
    ("SBIN", 2023, 350845, 50232, 56.3, 16.8, 19.4, 0.82, 42100, 11.4, 57.5, 10.4, 25.1),
    ("SBIN", 2024, 439189, 61077, 68.4, 17.9, 20.3, 0.79, 51800, 10.8, 57.5, 11.1, 24.8),
    ("SBIN", 2025, 486500, 68400, 76.6, 18.4, 20.6, 0.75, 58200, 10.1, 57.5, 11.5, 25.0),
    ("SBIN", 2026, 538200, 76900, 86.2, 18.9, 21.0, 0.72, 65400, 9.4, 57.5, 11.9, 25.2),
]



def build_fallback_snapshot_from_sqlite_bars(
    sqlite_db_path: Path | None = None,
    bundled_cache_path: Path | None = None,
    token_to_symbol: dict[str, str] | None = None,
    sector_of: Any = None,
) -> list[dict[str, Any]]:
    """When no full server scan has been executed yet in the current session,
    resample verified SQLite intraday bars (haiku_market_cache.sqlite3 / runtime DB)
    into daily (1D) IST OHLCV sessions and compute real causal technical & volume
    indicators (Wilder RSI14/RSI2, Connors RSI, Kaufman ER20, Wilder ADX/DI, CMF20,
    MFI14, VCP contraction, and Kacher-Morales Pocket Pivots).
    """
    tok_map = token_to_symbol or {
        "2885": "RELIANCE", "11536": "TCS", "1594": "INFY", "1660": "ITC",
        "3045": "SBIN", "1333": "HDFCBANK", "4963": "ICICIBANK", "11483": "LT",
        "10604": "BHARTIARTL", "5900": "AXISBANK", "1922": "KOTAKBANK",
    }

    def _wilder_1d(arr: np.ndarray, period: int) -> np.ndarray:
        out = np.full(len(arr), np.nan, dtype=float)
        if len(arr) == 0:
            return out
        alpha = 1.0 / max(1, period)
        cur = float(arr[0])
        out[0] = cur
        for i in range(1, len(arr)):
            v = float(arr[i])
            cur = alpha * v + (1.0 - alpha) * cur
            out[i] = cur
        return out

    def _wilder_rsi(closes_arr: np.ndarray, period: int) -> np.ndarray:
        if len(closes_arr) < 2:
            return np.full(len(closes_arr), 50.0, dtype=float)
        d = np.diff(closes_arr, prepend=closes_arr[0])
        up = _wilder_1d(np.clip(d, 0.0, None), period)
        dn = _wilder_1d(np.clip(-d, 0.0, None), period)
        rs = np.divide(up, dn, out=np.ones_like(up), where=(dn > 1e-12))
        rsi_arr = 100.0 - 100.0 / (1.0 + rs)
        rsi_arr = np.where((dn <= 1e-12) & (up > 1e-12), 100.0, rsi_arr)
        rsi_arr = np.where((up <= 1e-12) & (dn <= 1e-12), 50.0, rsi_arr)
        return rsi_arr

    rows_out: list[dict[str, Any]] = []
    seen_syms: set[str] = set()
    for db_p in (sqlite_db_path, bundled_cache_path):
        if not db_p or not Path(db_p).is_file():
            continue
        try:
            con = sqlite3.connect(f"file:{Path(db_p).as_posix()}?mode=ro", uri=True, timeout=2)
            try:
                tokens = [r[0] for r in con.execute("SELECT DISTINCT token FROM bars LIMIT 60").fetchall()]
                for tok in tokens:
                    sym = str(tok_map.get(str(tok)) or (tok if not str(tok).isdigit() else "")).upper().strip()
                    if not sym or sym in ("NIFTY", "BANKNIFTY") or sym in seen_syms:
                        continue
                    raw_bars = con.execute(
                        "SELECT time, open, high, low, close, volume FROM bars WHERE exchange='NSE' AND token=? AND timeframe='15m' ORDER BY time ASC",
                        (str(tok),),
                    ).fetchall()
                    if len(raw_bars) < 25:
                        continue
                    # Resample intraday bars into 1D daily sessions keyed by YYYY-MM-DD
                    daily_by_date: dict[str, list[float]] = {}
                    for b_time, b_o, b_h, b_l, b_c, b_v in raw_bars:
                        stamp = pd.Timestamp(b_time)
                        if stamp.tzinfo is None:
                            continue
                        d_key = stamp.tz_convert(IST).date().isoformat()
                        o_f, h_f, l_f, c_f, v_f = float(b_o), float(b_h), float(b_l), float(b_c), max(0.0, float(b_v))
                        if d_key not in daily_by_date:
                            daily_by_date[d_key] = [o_f, h_f, l_f, c_f, v_f]
                        else:
                            rec = daily_by_date[d_key]
                            if h_f > rec[1]:
                                rec[1] = h_f
                            if l_f < rec[2]:
                                rec[2] = l_f
                            rec[3] = c_f
                            rec[4] += v_f
                    sorted_dates = sorted(daily_by_date.keys())
                    if len(sorted_dates) < 25:
                        continue
                    bars = [(d_k, *daily_by_date[d_k]) for d_k in sorted_dates]

                    opens = np.asarray([float(b[1]) for b in bars], dtype=float)
                    highs = np.asarray([float(b[2]) for b in bars], dtype=float)
                    lows = np.asarray([float(b[3]) for b in bars], dtype=float)
                    closes = np.asarray([float(b[4]) for b in bars], dtype=float)
                    vols = np.asarray([float(b[5]) for b in bars], dtype=float)
                    px = float(closes[-1])
                    if not math.isfinite(px) or px <= 0:
                        continue

                    sma20 = float(np.mean(closes[-20:]))
                    sma50 = float(np.mean(closes[-min(50, len(closes)):]))
                    sma150 = float(np.mean(closes[-min(150, len(closes)):]))
                    sma200 = float(np.mean(closes[-min(200, len(closes)):]))
                    sma200_prev20 = float(np.mean(closes[:-20][-min(200, len(closes) - 20):])) if len(closes) > 25 else sma200
                    sma200_up = bool(sma200 >= sma200_prev20 * 0.999)

                    ret20 = (px / float(closes[-min(20, len(closes))]) - 1.0) * 100.0
                    vol20_prev = float(np.mean(vols[-21:-1])) if len(vols) >= 21 else float(np.mean(vols[-20:]))
                    rvol = float(vols[-1] / max(1.0, vol20_prev))

                    prev_c = np.roll(closes, 1)
                    prev_c[0] = closes[0]
                    tr = np.maximum(highs - lows, np.maximum(np.abs(highs - prev_c), np.abs(lows - prev_c)))
                    atr14_ser = _wilder_1d(tr, 14)
                    atr14 = float(atr14_ser[-1]) if math.isfinite(float(atr14_ser[-1])) and atr14_ser[-1] > 0 else px * 0.018
                    atr10 = float(np.mean(tr[-10:])) if len(tr) >= 10 else atr14
                    atr50 = float(np.mean(tr[-min(50, len(tr)):])) if len(tr) >= 10 else atr14

                    # Wilder DMI / ADX(14)
                    up_move = np.diff(highs, prepend=highs[0])
                    dn_move = -np.diff(lows, prepend=lows[0])
                    pdm = np.where((up_move > dn_move) & (up_move > 0), up_move, 0.0)
                    mdm = np.where((dn_move > up_move) & (dn_move > 0), dn_move, 0.0)
                    pdi_ser = 100.0 * _wilder_1d(pdm, 14) / np.maximum(1e-6, atr14_ser)
                    mdi_ser = 100.0 * _wilder_1d(mdm, 14) / np.maximum(1e-6, atr14_ser)
                    dx_ser = 100.0 * np.abs(pdi_ser - mdi_ser) / np.maximum(1e-6, pdi_ser + mdi_ser)
                    adx_ser = _wilder_1d(dx_ser, 14)
                    di_plus14 = round(max(1.0, float(pdi_ser[-1])), 1)
                    di_minus14 = round(max(1.0, float(mdi_ser[-1])), 1)
                    adx_val = round(max(5.0, float(adx_ser[-1])), 1)
                    adx14_delta5 = round(float(adx_ser[-1] - adx_ser[-6]), 1) if len(adx_ser) >= 6 else 0.0

                    # Wilder RSI(14), RSI(2), and Connors RSI(3, 2, 100)
                    rsi14_ser = _wilder_rsi(closes, 14)
                    rsi2_ser = _wilder_rsi(closes, 2)
                    rsi3_ser = _wilder_rsi(closes, 3)
                    rsi14 = round(float(rsi14_ser[-1]), 1)
                    rsi2 = round(float(rsi2_ser[-1]), 1)
                    rsi14_delta5 = round(float(rsi14_ser[-1] - rsi14_ser[-6]), 1) if len(rsi14_ser) >= 6 else 0.0

                    streak = np.zeros(len(closes), dtype=float)
                    for idx_s in range(1, len(closes)):
                        if closes[idx_s] > closes[idx_s - 1]:
                            streak[idx_s] = max(1.0, streak[idx_s - 1] + 1.0)
                        elif closes[idx_s] < closes[idx_s - 1]:
                            streak[idx_s] = min(-1.0, streak[idx_s - 1] - 1.0)
                    rsi_streak2 = float(_wilder_rsi(streak, 2)[-1])
                    rets_1d = np.diff(closes) / np.maximum(1e-6, closes[:-1])
                    win_r = rets_1d[-min(100, len(rets_1d)):]
                    pct_rank_100 = float(np.sum(win_r[:-1] < win_r[-1]) / max(1, len(win_r) - 1) * 100.0) if len(win_r) > 1 else 50.0
                    crsi_val = round((float(rsi3_ser[-1]) + rsi_streak2 + pct_rank_100) / 3.0, 1)

                    # Kaufman Efficiency Ratio ER20
                    net_chg20 = abs(px - float(closes[-min(21, len(closes))]))
                    sum_abs20 = float(np.sum(np.abs(np.diff(closes[-min(21, len(closes)):]))))
                    er20_val = round(net_chg20 / max(1e-6, sum_abs20), 2)

                    # CMF20, MFI14, Up/Down Volume Ratio 50, ClosePos, and Pocket Pivot
                    rng_bar = np.maximum(1e-6, highs - lows)
                    close_pos_ser = (closes - lows) / rng_bar
                    close_pos = round(float(close_pos_ser[-1]), 2)
                    mfm = ((closes - lows) - (highs - closes)) / rng_bar
                    cmf20_val = round(float(np.sum(mfm[-20:] * vols[-20:]) / max(1.0, np.sum(vols[-20:]))), 2)

                    w_ud = min(50, len(closes) - 1)
                    up_v = float(np.sum(vols[-w_ud:][closes[-w_ud:] > closes[-w_ud - 1:-1]]))
                    dn_v = float(np.sum(vols[-w_ud:][closes[-w_ud:] < closes[-w_ud - 1:-1]]))
                    updown50_val = round(up_v / max(1.0, dn_v), 2) if dn_v > 0 else 1.5

                    tp = (highs + lows + closes) / 3.0
                    rmf = tp * vols
                    tp_diff = np.diff(tp, prepend=tp[0])
                    pmf14 = float(np.sum(np.where(tp_diff[-14:] > 0, rmf[-14:], 0.0)))
                    nmf14 = float(np.sum(np.where(tp_diff[-14:] < 0, rmf[-14:], 0.0)))
                    mfi14_val = round(100.0 - 100.0 / (1.0 + pmf14 / max(1e-6, nmf14)), 1) if nmf14 > 0 else 65.0

                    # Kacher-Morales 10-day max down-volume Pocket Pivot with zero-down-volume guard
                    w10_c = closes[-11:-1]
                    w10_prev = closes[-12:-2]
                    w10_v = vols[-11:-1]
                    down_vols_10 = w10_v[w10_c < w10_prev] if len(w10_c) == len(w10_prev) else np.array([])
                    max_down_10 = float(np.max(down_vols_10)) if len(down_vols_10) > 0 else vol20_prev
                    pp_flag = bool(px > float(closes[-2]) and vols[-1] > max_down_10 and px > sma20)

                    # Nested 40/20/10 VCP contraction proxy
                    w40 = float((np.max(highs[-min(40, len(highs)):]) - np.min(lows[-min(40, len(lows)):])) / px)
                    w20 = float((np.max(highs[-min(20, len(highs)):]) - np.min(lows[-min(20, len(lows)):])) / px)
                    w10 = float((np.max(highs[-min(10, len(highs)):]) - np.min(lows[-min(10, len(lows)):])) / px)
                    vcp = bool((w40 > w20 > w10) and (atr10 / max(1e-6, atr50) < 0.95))

                    stage2 = bool(len(sorted_dates) >= 220 and px >= sma50 and sma50 >= sma150 * 0.98 and sma200_up)
                    trend_str = "up" if (stage2 or (px > sma200 and sma50 >= sma200 * 0.98)) else ("down" if (px < sma200 and sma50 < sma200) else "mixed")
                    is_dip = bool(trend_str == "up" and (rsi2 < 25.0 or crsi_val < 25.0 or px < sma20))
                    ext_lbl = "BUY-THE-DIP" if is_dip else ("EXTENDED" if (px > sma20 * 1.06 or rsi14 > 75.0) else ("FALLING KNIFE" if (trend_str == "down" and rsi14 < 35.0) else "TRENDING / NEUTRAL"))

                    # 3-leg VCP confirmed check on resampled daily bars (C09)
                    if len(highs) >= 45:
                        l1_d = (float(np.max(highs[-45:-30])) - float(np.min(lows[-45:-30]))) / max(1e-6, float(np.max(highs[-45:-30])))
                        l2_d = (float(np.max(highs[-30:-15])) - float(np.min(lows[-30:-15]))) / max(1e-6, float(np.max(highs[-30:-15])))
                        l3_d = (float(np.max(highs[-15:])) - float(np.min(lows[-15:]))) / max(1e-6, float(np.max(highs[-15:])))
                        v_dry = float(np.mean(vols[-15:])) < float(np.mean(vols[-30:-15]))
                        vcp_conf = bool(0.06 <= l1_d <= 0.45 and l2_d < l1_d * 0.92 and l3_d < l2_d * 0.92 and l3_d <= 0.12 and v_dry and px >= float(np.max(highs[-45:])) * 0.90)
                    else:
                        vcp_conf = False

                    if trend_str == "down":
                        setup = "AVOID-DOWNTREND"
                        is_trig_row = False
                    elif (stage2 or px > sma200) and px >= float(np.max(highs[-20:-1])) * 0.985:
                        setup = "BREAKOUT"
                        is_trig_row = True
                    elif (stage2 or px > sma200) and pp_flag:
                        setup = "RS-LEADER"
                        is_trig_row = True
                    elif (stage2 or px > sma200) and (rsi2 < 20.0 or crsi_val < 22.0):
                        setup = "BOUNCE"
                        is_trig_row = True
                    elif (stage2 or px > sma200) and (lows[-1] <= sma20 * 1.015 or lows[-1] <= sma50 * 1.015):
                        setup = "PULLBACK"
                        is_trig_row = True
                    elif stage2:
                        setup = "STAGE2-WATCH"
                        is_trig_row = False
                    else:
                        setup = "NEUTRAL-WATCH"
                        is_trig_row = False

                    score = min(96.0, max(48.0, 54.0 + (12.0 if stage2 else 4.0) + (6.0 if vcp else 0.0) + (4.0 if pp_flag else 0.0) + min(15.0, max(0.0, ret20 * 1.4))))
                    sec = sector_of(sym) if callable(sector_of) else "Unclassified"
                    seen_syms.add(sym)
                    prev_px = float(closes[-2]) if len(closes) >= 2 else px
                    ret1 = round((px / prev_px - 1.0) * 100.0, 2) if prev_px > 0 else 0.0
                    rvol_prev5 = float(vols[-6] / max(1.0, np.mean(vols[-25:-5]))) if len(vols) >= 25 else rvol
                    rvol_delta5 = round(rvol - rvol_prev5, 2)

                    from .setups import tick as _nse_tick, long_target
                    trig_px = float(_nse_tick(float(highs[-1]) * 1.001, True))
                    low7_px = float(np.min(lows[-min(7, len(lows)):]))
                    raw_stop = max(low7_px - 0.1 * atr14, trig_px - 2.0 * atr14)
                    stop_px = float(_nse_tick(min(raw_stop, trig_px - 1.0 * atr14), False))
                    stop_dist = max(0.05, trig_px - stop_px)
                    swing_hi30 = float(np.max(highs[-min(30, len(highs)):]))
                    raw_tgt = (trig_px + 2.0 * stop_dist) if setup in ("BREAKOUT", "RS-LEADER") else max(swing_hi30, trig_px + 2.0 * stop_dist)
                    tgt, rr = long_target(trig_px, stop_dist, raw_tgt, 2.0)
                    tgt_px = float(tgt)
                    rr_actual = round(float(rr), 2)
                    rec_qty = max(1, int(7500.0 // stop_dist))

                    # 20-bar swing-low anchored VWAP
                    w20_l = lows[-20:]
                    anc_idx = int(np.argmin(w20_l))
                    tp20 = tp[-20:][anc_idx:]
                    v20 = vols[-20:][anc_idx:]
                    avwap20 = round(float(np.sum(tp20 * v20) / max(1.0, np.sum(v20))), 2)

                    bar_asof = str(bars[-1][0])[:10] if bars and bars[-1][0] else "2026-11-04"
                    dated = pd.DataFrame({"close": closes}, index=pd.DatetimeIndex(pd.to_datetime([b[0] for b in bars])))
                    weekly_rsi = float(FT.weekly_rsi14_panel(dated).iloc[-1, 0]) if len(sorted_dates) >= 25 else np.nan
                    ema20 = float(dated["close"].ewm(span=20, adjust=False).mean().iloc[-1])
                    stretch = (px - ema20) / atr14 if atr14 > 0 else np.nan
                    rows_out.append({
                        "key": sym,
                        "symbol": sym,
                        "nse": sym,
                        "name": sym,
                        "category": "Large Cap",
                        "sector": sec,
                        "asof": bar_asof,
                        "open": round(float(opens[-1]), 2),
                        "high": round(float(highs[-1]), 2),
                        "low": round(float(lows[-1]), 2),
                        "close": round(px, 2),
                        "price": round(px, 2),
                        "ema20": round(ema20, 2),
                        "sma20": round(sma20, 2),
                        "sma50": round(sma50, 2) if len(sorted_dates) >= 50 else None,
                        "sma150": round(sma150, 2) if len(sorted_dates) >= 150 else None,
                        "sma200": round(sma200, 2) if len(sorted_dates) >= 200 else None,
                        "sma200_up": sma200_up if len(sorted_dates) >= 220 else None,
                        "trend": trend_str,
                        "di_plus14": di_plus14,
                        "di_minus14": di_minus14,
                        "mfi14": mfi14_val,
                        "ret1": ret1,
                        "score": round(score, 1),
                        "s_trend": None, "s_setup": None, "s_flow": None, "s_risk": None,
                        "rs_pct": None, "rs_mom": None, "rs_resid": None, "mansfield_rs": None, "beta252": None,
                        "er20": er20_val,
                        "w_rsi14": round(weekly_rsi, 1) if np.isfinite(weekly_rsi) else None,
                        "w_trend_up": None,
                        "mtf_score": None,
                        "rvol": round(rvol, 2),
                        "adx": adx_val,
                        "adx14": adx_val,
                        "rsi14": rsi14,
                        "rsi2": rsi2,
                        "ext_atr": stretch if np.isfinite(stretch) else None,
                        "crsi": crsi_val,
                        "atr_pct": round((atr14 / px) * 100.0, 2),
                        "swinglow_avwap": avwap20,
                        "cmf20": cmf20_val,
                        "deliv_ratio": None,
                        "updown50": updown50_val,
                        "close_pos": close_pos,
                        "st10_dir": None,
                        "stage2": stage2,
                        "vcp_proxy": vcp,
                        "vcp_confirmed": vcp_conf,
                        "squeeze_on": bool(vcp or (atr10 / max(1e-6, atr50) < 0.88)),
                        "pocket_pivot": pp_flag,
                        "os_score": os_score({"ext_atr": stretch}),
                        "ob_score": ob_score({"ext_atr": stretch}),
                        "ext_label": ext_lbl,
                        "adx14_delta5": adx14_delta5,
                        "rsi14_delta5": rsi14_delta5,
                        "rvol_delta5": rvol_delta5,
                        "setup": setup,
                        "is_triggered": is_trig_row,
                        "trigger": trig_px,
                        "stop": stop_px,
                        "target": tgt_px,
                        "rr": rr_actual,
                        "qty": rec_qty,
                        "position_rs": round(rec_qty * trig_px, 0),
                        "risk_rs": round(rec_qty * stop_dist, 0),
                        "turnover_cr": round(float(np.median(closes[-20:] * vols[-20:])) / 1e7, 2),
                        "why": f"{setup} setup on resampled 1D SQLite market bars (ER20 {er20_val:.2f}, RSI2 {rsi2:.1f}, CRSI {crsi_val:.1f}, ADX {adx_val:.1f})",
                        "source": "VERIFIED_REAL_SQLITE_BAR_CACHE",
                        "feature_status": "HISTORICAL_BOOTSTRAP",
                    })
            finally:
                con.close()
        except Exception:
            continue
    return rows_out


