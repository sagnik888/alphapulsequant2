"""Vectorised 0-100 trade score: trend/RS 30 + setup quality 25 + flow 25 + risk/reward 20 - penalties, x regime.
Also computes Institutional Multi-Timeframe (1W+1D+15m) bonus, Kaufman Efficiency & Residual Momentum quality,
Risk-disabled placeholder columns (`est_win_prob`, `kelly_half_pct`) until OOS calibration."""
import numpy as np
import pandas as pd


def _clip(x, lo, hi):
    return np.clip(x, lo, hi)


def _w(cond_list, vals, default=0.0):
    return np.select(cond_list, vals, default=default)


def score_events(E, avail=None, grades=(72.0, 60.0, 48.0), sector_bonus=None):
    """E: events frame (setups.extract_events + optional flow & event_days columns). Returns E with s_* columns, score, grade."""
    avail = avail or {}
    g = lambda c, d=np.nan: E[c].to_numpy(float) if c in E else np.full(len(E), d)
    num = lambda c, d=0.0: np.nan_to_num(g(c, d), nan=d)
    setup = E["setup"].to_numpy()

    # Trend & RS sub-score (0..30): includes RS percentile, Stage-2 structure, 200SMA slope, Weekly 1W MTF, and Residual Momentum
    mtf_sc = num("mtf_score", 0.0)
    rs_res = num("rs_resid", 0.0)
    er_val = num("er20", 0.0)
    t_raw = (
        _clip((g("rs_pct") - 60) / 40, 0, 1) * 12
        + np.where(E["stage2"], 7, np.where(E["lite"], 3.5, 0))
        + 2.5 * (g("sma200_up") > 0)
        + 1.5 * E["above50"].to_numpy()
        + 2.5 * (g("from_high") >= -0.10)
        + np.where(mtf_sc >= 3, 2.5, np.where(mtf_sc >= 2, 1.0, 0.0))
        + np.where(rs_res >= 75, 2.0, np.where(rs_res >= 60, 1.0, 0.0))
    )
    t = _clip(t_raw, 0, 30)

    con = g("atr10") / g("atr50")
    er_bonus = np.where(er_val >= 0.40, 2.0, np.where(er_val >= 0.28, 1.0, 0.0))
    q_brk = 10 + _clip((g("rvol") - 1.5) * 5, 0, 5) + np.where(con < 0.75, 5, np.where(con < 0.9, 3, 0)) \
        + np.where(g("close_pos") >= 0.8, 5, 2) + np.where(E.get("squeeze_recent", False), 2, 0) \
        + np.where(g("adx") >= 25, 2, 0) + er_bonus
    q_rsl = 12 + np.where(g("rs_mom") >= 90, 5, 2) + np.where(g("rvol") >= 1.5, 4, 2) + np.where(g("from_high") >= -0.03, 4, 2) + er_bonus
    q_pb = 10 + np.where((g("rsi14") >= 38) & (g("rsi14") <= 48), 5, 2) + np.where(E.get("vol_dry3", False), 5, 0) \
        + np.where(E.get("sup50_only", False), 5, 3) + er_bonus * 0.5
    q_bn = 8 + _clip((10 - g("rsi2")) / 10, 0, 1) * 7 + np.where(E["above50"], 5, 0) + np.where(g("rs_pct") > 70, 5, 0)
    q = np.minimum(_w([setup == "BREAKOUT", setup == "RS-LEADER", setup == "PULLBACK"], [q_brk, q_rsl, q_pb], q_bn), 25)

    cmf, obv, ud = g("cmf20"), g("obv_slope"), g("updown50")
    f = np.where(cmf > 0.10, 4, np.where(cmf > 0.05, 2, 0)) + np.where(obv > 0.05, 3, np.where(obv > 0, 1.5, 0)) \
        + np.where(ud > 1.3, 4, np.where(ud > 1.1, 2, 0))
    net = g("acc_days") - g("dist_days")
    f = f + np.where(net >= 3, 4, np.where(net >= 1, 2, 0))
    fmax = np.full(len(E), 15.0)
    if avail.get("delivery") and "deliv_ratio" in E:
        dr = g("deliv_ratio")
        has = ~np.isnan(dr)
        fmax = fmax + 4 * has
        f = f + np.where(has, np.where(dr > 1.15, 4, np.where(dr > 1.0, 2, 0)), 0)
    if avail.get("deals") and "deal_verified_institutional_cr" in E:
        # Named broker/dealer regex classifications do NOT establish FPI/DII ownership.
        inst = g("deal_verified_institutional_cr")
        has_verified = ~np.isnan(inst)
        fmax = fmax + 4 * has_verified
        f = f + np.where(has_verified, np.where(inst >= 5, 4, np.where(inst > 0, 2, np.where(inst <= -5, -4, 0))), 0)
    if avail.get("fpi") and "fpi_qoq" in E:
        q1, st = g("fpi_qoq"), num("fpi_streak")
        has = ~np.isnan(q1) & (g("fpi_available_verified", 0) > 0)
        fmax = fmax + 2 * has
        f = f + np.where(has, np.where(st >= 2, 2, np.where(q1 > 0, 1, np.where(q1 < 0, -2, 0))), 0)
    fp = 25 * _clip(f, 0, fmax) / fmax

    rr_val = num("rr", 2.0)
    rr = np.where(g("rr") >= 3, 8, np.where(g("rr") >= 2.5, 6, 4)) + np.where(g("atr_pct") <= 3, 4, np.where(g("atr_pct") <= 5, 2, 0)) \
        + np.where(g("turnover_cr") >= 10, 4, np.where(g("turnover_cr") >= 5, 2, 0)) \
        + np.where(g("risk_pct_px") <= 6, 4, np.where(g("risk_pct_px") <= 8, 2, 0))
    flag = E["flow_flag"].to_numpy() if "flow_flag" in E else np.full(len(E), "")
    ftag = E["flow_tags"].fillna("").to_numpy() if "flow_tags" in E else np.full(len(E), "")
    pen = np.where(E["extended"], 10, 0) + np.where(g("dist_days") >= 4, 5, 0) + np.where(flag == "BIG SELL", 8, 0) \
        + np.where(np.char.find(ftag.astype(str), "DISTRIBUTION") >= 0, 5, 0) \
        + np.where(g("event_days") <= g("event_window", 14), 10, 0)

    mult = g("mult", 1.0) if "mult" in E else np.ones(len(E))
    raw = t + q + fp + rr - pen
    bonus = sector_bonus if sector_bonus is not None else 0.0
    sc = _clip(raw * mult + bonus, 0, 100)
    out = E.copy()
    out["s_trend"], out["s_setup"], out["s_flow"], out["s_risk"], out["penalty"] = t.round(1), q.round(1), fp.round(1), rr.round(1), pen
    out["score"] = sc.round(2)
    a, b, c_ = grades
    out["grade"] = np.where(sc >= a, "A", np.where(sc >= b, "B", np.where(sc >= c_, "C", "-")))

    # Cross-sectional rank is strictly a within-batch relative score, never an
    # estimated win probability. In single-row scans it is 100% by definition.
    sc_ser = pd.Series(sc, index=out.index)
    out["rank_percentile"] = sc_ser.rank(pct=True).mul(100.0).round(1)

    # A ranking heuristic is NOT a calibrated estimate of future success.
    # Never use a score-to-probability transform as a Kelly allocation input.
    out["est_win_prob"] = float("nan")
    out["kelly_half_pct"] = float("nan")
    out["win_prob_model"] = "UNAVAILABLE_NOT_OOS_CALIBRATED"
    return out
