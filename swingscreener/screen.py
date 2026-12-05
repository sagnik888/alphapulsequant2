"""Live scan = the SAME panel features/setups/scores the backtester uses, evaluated on the last bar.
Also computes the full 100-point sub-scores, risk geometry, Event Risk (v0.4), Kaufman ER20, Residual Momentum,
Weekly (1W) + Daily (1D) + Intraday/Short-Term MTF Confluence (`mtf_score`), Uncalibrated win-probability placeholder (`est_win_prob`),
disabled Kelly sizing (`kelly_half_pct`), and OB/OS labels across the entire liquid snapshot (`sn`)."""
import numpy as np
import pandas as pd
from collections import Counter
from . import features as FT, setups as ST, scoring as SC
from .panel import build_panel, bench_series
from .meanrev import build_extremes, os_score, ob_score, classify_extreme
from .flows import flow_tags, big_flag
from .eventrisk import load_events, days_to_event
from .macro import infer_sub_industry, analyze_macro_impact
from cash_strategy_v722 import strict_vcp, pocket_pivot

GRADE_RANK = {"A": 3, "B": 2, "C": 1, "-": 0}
SCAN_BARS = 420          # enough for 252-bar windows + warm-up; keeps the daily scan to seconds

SHOW = [
    "key", "name", "sector", "setup", "is_triggered", "grade", "score", "close", "ret1", "trigger", "stop", "target",
    "rr", "qty", "risk_rs", "position_rs", "sub_industry", "macro_score", "macro_bonus", "macro_verdict", "macro_driver_summary", "macro_expected_move", "rs_pct", "rs_mom", "rs_resid", "beta252", "er20", "w_rsi14", "w_trend_up",
    "mtf_score", "est_win_prob", "kelly_half_pct", "mansfield_rs", "rsl_new_high", "gk_vol", "vol_regime", "sector_rotation_stage", "sector_momentum", "sector_breadth50",
    "rsi14", "rsi2", "crsi", "adx", "adx14", "di_plus14", "di_minus14", "st10_dir", "squeeze_on", "squeeze_recent",
    "vcp_proxy", "vcp_confirmed", "pocket_structure_confirmed", "vol3_dry", "pocket_pivot", "pocket_pivot_proxy", "near_52w_high", "vol_climax", "swinglow_avwap",
    "atr_pct", "rvol", "cmf20", "mfi14", "obv_slope", "updown50", "acc_days", "dist_days", "turnover_cr", "from_high",
    "flow_flag", "flow_tags", "flow_side", "event_days", "ext_label", "ext_score", "os_score", "ob_score", "category", "why", "asof",
]


def _num(r, k, default=np.nan):
    v = r.get(k, default)
    try:
        return default if v is None or pd.isna(v) else float(v)
    except Exception:
        return default


def _why(r):
    w = [str(r["setup"]).title()]
    if r.get("stage2"):
        w.append("Stage-2 uptrend")
    if r.get("sub_industry") and abs(_num(r, "macro_score", 0)) >= 1.2:
        w.append(f"{r['sub_industry']}: {r.get('macro_verdict', 'MACRO')} ({r['macro_score']:+.1f}pt)")
    if _num(r, "mtf_score", 0) >= 3:
        w.append("3/3 MTF (1W+1D+ST) bull")
    elif r.get("w_trend_up"):
        w.append("1W trend bull")
    w.append(f"RS {r['rs_pct']:.0f}")
    if r.get("rsl_new_high"):
        w.append("RS line at new high")
    if r.get("squeeze_recent") or r.get("squeeze_on"):
        w.append("post-squeeze")
    if r.get("vcp_confirmed"):
        w.append("strict VCP swing contraction confirmed (research)")
    if r.get("pocket_structure_confirmed"):
        w.append("pocket pivot base/MA structure confirmed (research)")
    if r.get("vcp_proxy"):
        w.append("VCP overlapping-window proxy (not swing-leg confirmed)")
    if _num(r, "er20", 0) >= 0.40:
        w.append(f"smooth trend (ER {r['er20']:.2f})")
    if _num(r, "rs_resid", 0) >= 75:
        w.append(f"ResMom {r['rs_resid']:.0f}")
    if r["cmf20"] > 0.05:
        w.append("accumulation (CMF+)")
    if r["acc_days"] - r["dist_days"] >= 2:
        w.append(f"{int(r['acc_days'])} acc vs {int(r['dist_days'])} dist days")
    if _num(r, "deliv_ratio") > 1.1:
        w.append("delivery rising")
    if _num(r, "deal_foreign_cr", 0) > 2:
        w.append("bulk/block deal; institution type inferred")
    if _num(r, "deal_dii_cr", 0) > 2:
        w.append("bulk/block deal; fund attribution unverified")
    if _num(r, "deal_hni_cr", 0) > 2:
        w.append("HNI buying")
    if _num(r, "fpi_streak", 0) >= 2:
        w.append(f"reported FPI% up {int(r['fpi_streak'])}Q (publication confirmation required)")
    if _num(r, "event_days", 999) <= 14:
        w.append(f"RESULTS/EVENT in {int(r['event_days'])}d (gap risk)")
    if r.get("extended"):
        w.append("EXTENDED-don't chase")
    if isinstance(r.get("flow_tags"), str) and r["flow_tags"]:
        w.append(r["flow_tags"])
    return "; ".join(w)


def trend_label(sn):
    up = (sn["close"] > sn["sma200"]) & (sn["sma50"] > sn["sma200"])
    dn = (sn["close"] < sn["sma200"]) & (sn["sma50"] < sn["sma200"])
    return np.where(sn["sma200"].isna(), "unknown", np.where(up, "up", np.where(dn, "down", "mixed")))


def build_features(data, bench, vix, cfg, bars=SCAN_BARS):
    """-> (P, F, reg_frame, bench_close). Trims history to the last `bars` rows for the live scan."""
    if bars:
        data = {k: v.iloc[-bars:] for k, v in data.items()}
    if bench is not None and len(bench) > 250:
        last_benchmark = bench.index[-1]
        tail_dates = {day for frame in data.values() for day in frame.index[frame.index.searchsorted(last_benchmark, side="right"):]}
        cal = bench.index.union(sorted(tail_dates))[-bars:]
    else:
        cal = None
    P = build_panel(data, cal)
    bc = bench_series(bench, P["close"].index)
    F = FT.compute(P, bc, vix, cfg)
    F["traded"] = P["traded"]
    return P, F, FT.regime(F, bc, vix), bc


def _prefilter(data, cfg):
    """Cheap tail-based gate so the heavy panel is built only for plausible candidates."""
    keep, dropped = {}, 0
    for k, d in data.items():
        t = d.iloc[-20:]
        if len(d) >= 200 and len(t) >= 15 and (t.close * t.volume).median() / 1e7 >= cfg.min_turnover_cr and t.close.iloc[-1] >= cfg.min_price:
            keep[k] = d
        else:
            dropped += 1
    return keep, dropped


def sector_rotation_stage(rs_val, mom_val):
    """Classify sector into rotation quadrants: LEADING, WEAKENING, IMPROVING, LAGGING."""
    if rs_val >= 60.0:
        return "LEADING" if mom_val >= 0 else "WEAKENING"
    else:
        return "IMPROVING" if mom_val > 0 else "LAGGING"

_sector_stage = sector_rotation_stage


def run_screen(data, bench, vix, flows, avail, inst_map, cfg, sectors=None):
    data, pre_dropped = _prefilter(data, cfg)
    if not data:
        return pd.DataFrame(), {
            "skipped": {"illiquid / low price / short history": pre_dropped},
            "liquid": 0,
            "regime": {"label": "UNKNOWN", "points": None, "breadth50": None, "breadth200": None, "vix": None, "mult": 0.92},
            "raw_signals": 0,
            "extremes": pd.DataFrame(),
            "flowtable": pd.DataFrame(),
            "trend_map": {},
            "sectors": [],
        }
    P, F, regf, _ = build_features(data, bench, vix, cfg)
    # Strict structures are checked only on the latest eligible bar. No historical
    # backtest claim is manufactured from these new detector results.
    if 'vcp_confirmed' not in F:
        F['vcp_confirmed'] = pd.DataFrame(False,index=F['close'].index,columns=F['close'].columns)
    F['pocket_structure_confirmed'] = pd.DataFrame(False,index=F['close'].index,columns=F['close'].columns)
    for key,df in data.items():
        if key not in F['close'].columns or len(df)<70:continue
        try:
            records=[]
            for date,row in df.iloc[-230:].iterrows():
                t=pd.Timestamp(date)
                if t.tzinfo is None:
                    t=t.tz_localize('Asia/Kolkata').replace(hour=15,minute=30)
                records.append({'time':t.isoformat(), 'open':float(row.open),
                     'high':float(row.high), 'low':float(row.low),
                     'close':float(row.close),'volume':float(row.volume)})
            if bool(F['close'].iloc[-1][key]>F['hi20_prev'].iloc[-1][key]) and len(records)>=70:
                F['vcp_confirmed'].at[F['close'].index[-1],key]=bool(F['vcp_confirmed'].at[F['close'].index[-1],key] or strict_vcp({'daily_bars':records})['vcp_confirmed'])
            if bool(F['pocket_pivot'].iloc[-1][key]):
                F['pocket_structure_confirmed'].at[F['close'].index[-1],key]=bool(pocket_pivot({'daily_bars':records})['pocket_pivot_confirmed'])
        except (ValueError,TypeError,KeyError,OverflowError):
            # Failure to validate evidence never becomes a confirmed signal.
            pass
    n = len(P["close"])
    last = F["close"].index[-1]
    row = lambda k: F[k].iloc[-1]
    present = row("close").notna()
    # This is a trigger/scan-readiness gate, not a historical interpolation window:
    # the symbol MUST have printed a real bar on the scan's common latest date.
    # Prior-session observations are available for history, never a fresh setup.
    traded = F["traded"].iloc[-1].astype(bool)
    liq = row("liquid") & traded
    skip = Counter()
    skip["short history (<~200 bars)"] = int((present & row("sma200").isna()).sum())
    skip["stale (no bar on last date)"] = int((present & ~traded).sum())
    skip["corp-action gap / suspect"] = int((present & traded & row("sma200").notna() & (row("max_gap252") > cfg.max_gap)).sum())
    skip["illiquid / low price"] = int((present & traded & row("sma200").notna() & (row("max_gap252") <= cfg.max_gap) & ~liq).sum())
    skip["no data"] = len(data) - int(present.sum())
    skip["illiquid / low price / short history (pre-filter)"] = pre_dropped

    r = regf.iloc[-1]
    reg = {
        "label": r["label"], "points": int(r["points"]),
        "breadth50": round(float(r["breadth50"]), 1) if pd.notna(r["breadth50"]) else None,
        "breadth200": round(float(r["breadth200"]), 1) if pd.notna(r["breadth200"]) else None,
        "vix": float(r["vix"]) if "vix" in r and pd.notna(r["vix"]) else None,
        "mult": float(r["mult"]),
        "nifty_above_200": bool(r.get("nifty_above_200", True)),
        "sma50_above_200": bool(r.get("sma50_above_200", True)),
        "nifty_above_50": bool(r.get("nifty_above_50", True)),
        "breadth50_ok": bool(r.get("breadth50_ok", True)),
        "breadth200_ok": bool(r.get("breadth200_ok", True)),
        "vix_pts": int(r.get("vix_pts", 0)),
    }
    info = {
        "skipped": {k: v for k, v in skip.items() if v}, "liquid": int(liq.sum()), "regime": reg,
        "raw_signals": 0, "extremes": pd.DataFrame(), "flowtable": pd.DataFrame(), "trend_map": {}, "sectors": [],
    }
    if not liq.any():
        return pd.DataFrame(), info

    # ---- universe snapshot (last bar, liquid names) ----
    keys = [k for k in F["close"].columns if liq[k]]
    snap_cols = [
        "close", "open", "high", "low", "ret1", "sma50", "sma150", "sma200", "sma200_up", "ema20", "ema50",
        "w_ema10", "w_ema40", "w_rsi14", "w_trend_up", "mtf_score",
        "atr14", "atr10", "atr50", "atr_pct", "atr_ratio", "rsi14", "rsi2", "crsi", "bb_pct",
        "stoch_k", "ext_atr", "rvol", "close_pos", "ibs", "ret5", "ret20", "rs_pct", "rs_mom",
        "rs_resid", "beta252", "er20", "mansfield_rs", "from_high", "cmf20", "updown50", "obv_slope", "acc_days", "dist_days",
        "turnover_cr", "adx", "adx14", "di_plus14", "di_minus14", "mfi14", "pocket_pivot",
        "pocket_pivot_proxy", "rsl_new_high", "st_dir", "st10_dir", "st_line", "swinglow_avwap",
        "squeeze_on", "squeeze_recent", "vcp_proxy", "vcp_confirmed", "pocket_structure_confirmed", "vol_dry3", "vol3_dry", "near_52w_high",
        "vol_climax", "low7", "swing_hi30", "adx14_delta5", "rsi14_delta5", "rvol_delta5", "gk_vol", "vol_regime",
    ]
    sn = pd.DataFrame({c: F[c].iloc[-1][keys] for c in snap_cols if c in F})
    traded_tail = F["traded"][keys].iloc[-61:]
    prior_close = F["close"][keys].iloc[-61:].shift(1)
    gaps = (F["open"][keys].iloc[-61:] / prior_close - 1).abs()
    observed_gaps = gaps.where(traded_tail & traded_tail.shift(1, fill_value=False))
    sn["overnight_gap_p90_bps"] = (observed_gaps.quantile(0.90) * 10_000).where(observed_gaps.count() >= 40)
    sn.index.name = "key"
    sn = sn.reset_index()
    sn["asof"] = last.date()
    sn["trend"] = trend_label(sn)
    s2_flag, lite_flag = ST.trend_flags(F)
    sn["stage2"] = s2_flag.iloc[-1][keys].to_numpy()
    sn["lite"] = lite_flag.iloc[-1][keys].to_numpy()
    sn["trend_lite"] = sn["lite"]
    sn["extended"] = ST.extended(F).iloc[-1][keys].to_numpy()
    sn["above50"] = sn["close"] > sn["sma50"]
    sn["sup50_only"] = (sn["low"] <= sn["ema50"] * 1.01) & (sn["close"] >= sn["ema50"] * 0.985) & ~((sn["low"] <= sn["ema20"] * 1.01) & (sn["close"] >= sn["ema20"] * 0.985))
    sn["mult"] = float(reg["mult"])

    for col, fn in (("name", lambda i: i.name), ("category", lambda i: i.category),
                    ("mcap_cr", lambda i: i.mcap_cr), ("nse", lambda i: i.nse),
                    ("bse", lambda i: i.bse), ("isin", lambda i: i.isin),
                    ("rank", lambda i: getattr(i, "rank", 0))):
        sn[col] = sn["key"].map(lambda k: fn(inst_map[k]))
    sec = sectors or {}
    smap = pd.Series({k: sec.get(inst_map[k].nse or inst_map[k].key, "Unclassified") for k in keys})
    rp = F["rs_pct"].iloc[-1][keys]
    cnt = smap.value_counts()
    srs = rp.groupby(smap).median()
    srs = srs[(cnt.reindex(srs.index) >= 2) & (srs.index != "Unclassified")]
    sn["sector"] = sn["key"].map(smap).fillna("Unclassified")
    sn["sector_rs"] = sn["sector"].map(srs)
    lo, hi = (srs.quantile(0.3), srs.quantile(0.7)) if len(srs) >= 4 else (None, None)

    # Dynamic 20-day Sector Momentum & Breadth Rotation (Item 4)
    sec_mom = pd.Series(0.0, index=srs.index)
    if len(F.get("rs_pct", [])) > 20:
        try:
            rp_past = F["rs_pct"].iloc[-21][keys]
            srs_past = rp_past.groupby(smap).median()
            sec_mom = (srs - srs_past).round(1)
        except Exception:
            pass
    sec_b50 = pd.Series(50.0, index=srs.index)
    if "above50" in F:
        try:
            ab50 = F["above50"].iloc[-1][keys]
            sec_b50 = (ab50.groupby(smap).mean() * 100.0).round(1)
        except Exception:
            pass

    def _sector_stage(rs_val, mom_val):
        if rs_val >= 60.0:
            return "LEADING" if mom_val >= 0 else "WEAKENING"
        else:
            return "IMPROVING" if mom_val > 0 else "LAGGING"

    info["sectors"] = [
        {
            "sector": k,
            "n": int(cnt[k]),
            "rs": round(float(v), 1),
            "mom_20d": round(float(sec_mom.get(k, 0.0)), 1),
            "breadth50_pct": round(float(sec_b50.get(k, 50.0)), 1),
            "rotation_stage": _sector_stage(float(v), float(sec_mom.get(k, 0.0))),
        }
        for k, v in srs.sort_values(ascending=False).items()
    ]
    info["sector_rotation"] = {
        s["sector"]: {"stage": s["rotation_stage"], "rs": s["rs"], "mom_20d": s["mom_20d"], "breadth50_pct": s["breadth50_pct"]}
        for s in info["sectors"]
    }
    sn["sector_momentum"] = sn["sector"].map(sec_mom).fillna(0.0)
    sn["sector_breadth50"] = sn["sector"].map(sec_b50).fillna(50.0)
    stage_map = {s["sector"]: s["rotation_stage"] for s in info["sectors"]}
    sn["sector_rotation_stage"] = sn["sector"].map(stage_map).fillna("IMPROVING")
    if flows is not None and len(flows):
        sn = sn.merge(flows, left_on="nse", right_index=True, how="left")
    recs = sn.to_dict("records")
    sn["flow_tags"] = [" | ".join(flow_tags(x, cfg)) for x in recs]
    sn["flow_flag"] = [big_flag(x.get("deal_net_cr"), x.get("turnover_cr"), cfg) for x in recs]

    def _side(t):
        b = any(x in t for x in ("BIG BUY", "ACCUMULATION", "delivery surge", "holding rising"))
        s_ = any(x in t for x in ("BIG SELL", "DISTRIBUTION", "FPI cutting"))
        return "MIXED" if (b and s_) else "BUY" if b else "SELL" if s_ else ""
    sn["flow_side"] = [_side(t) for t in sn["flow_tags"]]
    sn["os_score"] = [os_score(x) for x in recs]
    sn["ob_score"] = [ob_score(x) for x in recs]
    ext_tuples = [classify_extreme(x) for x in recs]
    sn["ext_label"] = [t[0] if t else "TRENDING / NEUTRAL" for t in ext_tuples]
    sn["ext_score"] = [t[1] if t else max(os_score(x), ob_score(x)) for t, x in zip(ext_tuples, recs)]
    sn["ext_side"] = [t[2] if t else "" for t in ext_tuples]
    sn["ext_note"] = [t[3] if t else "" for t in ext_tuples]

    # v0.4 Corporate Event / Results Risk
    ev_map = load_events(getattr(cfg, "events_csv", "data/events.csv"))
    sn["event_days"] = [days_to_event(ev_map, n_ or k_, last) for n_, k_ in zip(sn["nse"], sn["key"])] if ev_map else np.nan
    sn["event_window"] = float(getattr(cfg, "event_penalty_days", 14))

    info["trend_map"] = dict(zip(sn["key"], sn["trend"]))
    info["extremes"] = build_extremes(sn)
    info["flowtable"] = sn[sn.flow_tags != ""].copy()

    # ---- setups on the last bar ----
    params = ST.Params(
        min_rr=cfg.min_rr,
        max_atr_pct=cfg.max_atr_pct,
        stop_atr=cfg.stop_atr,
        target_r=cfg.target_r,
        max_hold=cfg.max_hold,
        confirmation_mode=getattr(cfg, "confirmation_mode", "baseline"),
        require_strict_vcp=getattr(cfg,"require_strict_vcp",False),
        require_pocket_structure=getattr(cfg,"require_pocket_structure",False),
    )
    S, aux = ST.signals(F, params)
    code = ST.resolve(S)
    pl, valid = ST.plans(F, code, params)
    info["raw_signals"] = int(sum(v.iloc[-1].sum() for v in S.values()))

    # Enrich EVERY stock in `sn` with its structural trade plan, setup/watch label, and 100-pt sub-scores
    last_code = code.iloc[-1][keys].to_numpy()
    last_valid = valid.iloc[-1][keys].to_numpy()
    sn["is_triggered"] = (last_code > 0) & last_valid
    trig_setup_names = np.where(last_code > 0, np.array(ST.ORDER)[np.maximum(0, last_code - 1)], "")
    watch_names = np.where(
        sn["stage2"], "STAGE2-WATCH",
        np.where(sn["ext_label"] == "BUY-THE-DIP", "DIP-WATCH",
                 np.where(sn["lite"], "TREND-WATCH",
                          np.where(sn["trend"] == "down", "AVOID-DOWNTREND", "NEUTRAL-WATCH")))
    )
    sn["setup"] = np.where(sn["is_triggered"], trig_setup_names, watch_names)
    sn["trig"] = pl["trig"].iloc[-1][keys].to_numpy()
    sn["stop"] = pl["stop"].iloc[-1][keys].to_numpy()
    sn["target"] = pl["target"].iloc[-1][keys].to_numpy()
    sn["R"] = pl["R"].iloc[-1][keys].to_numpy()
    sn["rr"] = pl["rr"].iloc[-1][keys].to_numpy()
    sn["risk_pct_px"] = sn["R"] / sn["trig"] * 100.0

    # 4-Layer Causal Macro-Sector & Sub-Industry Impact Attribution (Zero Feature Compression)
    sn["sub_industry"] = [
        infer_sub_industry(n_ or k_, nm_, s_)
        for n_, k_, nm_, s_ in zip(sn["nse"], sn["key"], sn["name"], sn["sector"])
    ]
    macro_pack = analyze_macro_impact(cfg=cfg, refresh_live=False)
    sub_imp_map = {r["sub_industry"]: r for r in macro_pack.get("sub_industries", [])}
    sn["macro_score"] = [float(sub_imp_map.get(si, {}).get("macro_score", 0.0)) for si in sn["sub_industry"]]
    sn["macro_bonus"] = [float(sub_imp_map.get(si, {}).get("macro_bonus", 0.0)) for si in sn["sub_industry"]]
    sn["macro_verdict"] = [str(sub_imp_map.get(si, {}).get("verdict", "NEUTRAL")) for si in sn["sub_industry"]]
    sn["macro_driver_summary"] = [str(sub_imp_map.get(si, {}).get("driver_summary", "")) for si in sn["sub_industry"]]
    sn["macro_expected_move"] = [str(sub_imp_map.get(si, {}).get("expected_move", "")) for si in sn["sub_industry"]]

    sr_sn = sn["sector_rs"].to_numpy(float)
    bonus_sn = np.zeros(len(sn)) if lo is None else np.where(np.isnan(sr_sn), 0, np.where(sr_sn >= hi, 3, np.where(sr_sn <= lo, -3, 0)))
    sn["sector_bonus"] = bonus_sn
    combined_bonus = np.clip(bonus_sn + sn["macro_bonus"].to_numpy(float), -6.0, 6.0)
    sn = SC.score_events(sn, avail, (cfg.grade_a, cfg.grade_b, cfg.grade_c), sector_bonus=combined_bonus)
    sn = sn.rename(columns={"trig": "trigger"})
    risk_amt = cfg.capital * cfg.risk_pct / 100.0
    q_risk_sn = risk_amt * sn["mult"] / np.maximum(sn["R"], 0.05)
    q_cap_sn = cfg.capital * cfg.max_pos_pct / 100.0 / np.maximum(sn["trigger"], 1.0)
    q_adv_sn = sn["turnover_cr"] * 1e7 * cfg.adv_cap_pct / 100.0 / np.maximum(sn["trigger"], 1.0)
    caps = np.minimum(np.minimum(q_risk_sn, q_cap_sn), q_adv_sn)
    caps = caps.where(np.isfinite(caps) & (caps >= 0), 0.0)
    valid_plan = np.isfinite(sn["trigger"]) & np.isfinite(sn["stop"]) & np.isfinite(sn["target"]) & np.isfinite(sn["R"]) & (sn["R"] > 0) & (sn["trigger"] > sn["stop"])
    sn["qty"] = np.floor(caps.where(valid_plan, 0.0)).clip(lower=0).astype(int)
    sn["position_rs"] = (sn["qty"] * sn["trigger"]).round(0)
    sn["risk_rs"] = (sn["qty"] * sn["R"]).round(0)
    sn["why"] = sn.apply(_why, axis=1)
    info["snap"] = sn
    info["macro"] = analyze_macro_impact(sn.to_dict("records"), cfg=cfg, refresh_live=False)

    # Strict confirmed setups for `out` (`res["rows"]`)
    out = sn[sn["is_triggered"] & (sn["qty"] >= 1) & (sn["grade"].map(GRADE_RANK) >= GRADE_RANK[cfg.min_grade])].copy()
    return out.sort_values("score", ascending=False), info
