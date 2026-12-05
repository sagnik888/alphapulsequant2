"""Backtest statistics. Reports uncertainty, not just point estimates: bootstrap CI on expectancy, Monte-Carlo
trade-resampling for drawdown/return ranges, score-bucket monotonicity, institutional tail/ulcer ratios,
holding-period attribution, and by-year stability."""
import math
import numpy as np
import pandas as pd


def _dd(eq):
    return eq / eq.cummax() - 1


def _group(tr, col):
    out = []
    for k, g in tr.groupby(col, observed=False):
        if len(g) == 0:
            continue
        w, l = g.pnl[g.pnl > 0].sum(), -g.pnl[g.pnl < 0].sum()
        out.append({col: str(k), "n": int(len(g)), "win_pct": round(100 * (g.R > 0).mean(), 1), "avg_R": round(g.R.mean(), 3),
                    "pf": round(w / l, 2) if l > 0 else None, "pnl": round(g.pnl.sum()), "avg_bars": round(g.bars.mean(), 1)})
    return out


def _streaks(r_series):
    max_w, max_l, cur_w, cur_l = 0, 0, 0, 0
    for val in np.asarray(r_series, float):
        if not np.isfinite(val):
            continue
        if val > 0:
            cur_w += 1
            cur_l = 0
            if cur_w > max_w:
                max_w = cur_w
        else:
            cur_l += 1
            cur_w = 0
            if cur_l > max_l:
                max_l = cur_l
    return int(max_w), int(max_l)


def bootstrap_ci(x, n=3000, seed=7):
    x = np.asarray(x, float)
    if len(x) < 10:
        return (np.nan, np.nan)
    rng = np.random.default_rng(seed)
    m = rng.choice(x, (n, len(x))).mean(axis=1)
    return float(np.percentile(m, 2.5)), float(np.percentile(m, 97.5))


def monte_carlo(contrib, n_sims=2000, seed=11):
    """contrib: per-trade P&L as fraction of equity at entry. Resample trade order+selection with replacement."""
    c = np.asarray(contrib, float)
    if len(c) < 20:
        return None
    rng = np.random.default_rng(seed)
    paths = np.cumprod(1 + rng.choice(c, (n_sims, len(c))), axis=1)
    peak = np.maximum.accumulate(paths, axis=1)
    mdd = (paths / peak - 1).min(axis=1)
    fin = paths[:, -1] - 1
    q = lambda a, p: float(np.percentile(a, p))
    return {"ret_p5": q(fin, 5), "ret_p50": q(fin, 50), "ret_p95": q(fin, 95), "dd_p50": q(mdd, 50), "dd_p95": q(mdd, 5),
            "prob_loss": float((fin < 0).mean()), "n_trades": int(len(c))}


def summarize(res, bench=None, rf=0.06, initial=None):
    if res.get("unresolved_positions"):
        return {"error": "UNVERIFIED_TERMINAL_VALUATION",
                "unresolved_positions": res["unresolved_positions"],
                "note": "Cannot report performance from carried-forward prices for unliquidatable holdings."}
    eq, tr, inv = res["equity"].dropna(), res["trades"], res.get("invested")
    if len(eq) < 30:
        return {"error": "too little history for statistics"}
    closed = tr[tr.reason != "open"] if len(tr) else tr
    yrs = max((eq.index[-1] - eq.index[0]).days / 365.25, 1e-9)
    rets = eq.pct_change(fill_method=None).dropna()
    cagr = (eq.iloc[-1] / eq.iloc[0]) ** (1 / yrs) - 1
    vol = rets.std() * np.sqrt(252)
    dn = rets[rets < 0].std() * np.sqrt(252)
    dd = _dd(eq)
    under = (dd < 0).astype(int)
    run = under.groupby((under == 0).cumsum()).cumsum()

    # Institutional Ulcer Index, Martin Ratio (UPI), Omega Ratio, Tail Ratio, and Daily CVaR 95%
    ulcer_pct = float(np.sqrt(np.mean((100.0 * dd.to_numpy(float)) ** 2))) if len(dd) else 0.0
    martin = round((100.0 * cagr - 100.0 * rf) / ulcer_pct, 2) if ulcer_pct > 1e-6 else None
    rf_daily = rf / 252.0
    rets_arr = rets.to_numpy(float)
    gains_ex = np.maximum(0.0, rets_arr - rf_daily).sum()
    losses_ex = np.maximum(0.0, rf_daily - rets_arr).sum()
    omega = round(float(gains_ex / losses_ex), 2) if losses_ex > 1e-9 else None
    p95_d = float(np.percentile(rets_arr, 95)) if len(rets_arr) >= 20 else 0.0
    p5_d = float(np.percentile(rets_arr, 5)) if len(rets_arr) >= 20 else 0.0
    tail_ratio = round(abs(p95_d) / abs(p5_d), 2) if p5_d < -1e-9 else None
    tail_slice = rets_arr[rets_arr <= p5_d] if len(rets_arr) >= 20 else np.array([])
    cvar_95_pct = round(100.0 * float(tail_slice.mean()), 2) if len(tail_slice) else None

    S = {"start": str(eq.index[0].date()), "end": str(eq.index[-1].date()), "years": round(yrs, 2),
         "final_equity": round(float(eq.iloc[-1])), "total_return_pct": round(100 * (eq.iloc[-1] / eq.iloc[0] - 1), 1),
         "cagr_pct": round(100 * cagr, 2), "vol_pct": round(100 * vol, 2),
         "sharpe": round((rets.mean() * 252 - rf) / vol, 2) if vol > 0 else None,
         "sortino": round((rets.mean() * 252 - rf) / dn, 2) if dn and dn > 0 else None,
         "max_dd_pct": round(100 * dd.min(), 2), "max_dd_days": int(run.max()), "calmar": round(cagr / -dd.min(), 2) if dd.min() < 0 else None,
         "ulcer_index_pct": round(ulcer_pct, 2), "martin_ratio": martin,
         "omega_ratio": omega, "tail_ratio": tail_ratio, "cvar_95_daily_pct": cvar_95_pct,
         "exposure_pct": round(100 * float(inv.mean()), 1) if inv is not None and len(inv) else None}
    if len(closed):
        w, l = closed.pnl[closed.pnl > 0].sum(), -closed.pnl[closed.pnl < 0].sum()
        lo, hi = bootstrap_ci(closed.R)
        open_tr = tr[tr.reason == "open"] if len(tr) else tr
        total_fees = float(closed["fees"].sum()) if "fees" in closed else 0.0
        all_fees = float(tr["fees"].sum()) if "fees" in tr else total_fees
        open_pnl = float(open_tr["pnl"].sum()) if len(open_tr) and "pnl" in open_tr else 0.0
        closed_pnl = float(closed["pnl"].sum()) if len(closed) and "pnl" in closed else 0.0
        avg_w_r = round(float(closed.R[closed.R > 0].mean()), 2) if (closed.R > 0).any() else None
        avg_l_r = round(float(closed.R[closed.R <= 0].mean()), 2) if (closed.R <= 0).any() else None
        payoff_r = round(avg_w_r / abs(avg_l_r), 2) if (avg_w_r is not None and avg_l_r is not None and avg_l_r < 0) else None
        med_r = round(float(closed.R.median()), 3)
        std_r = round(float(closed.R.std(ddof=1)), 3) if len(closed) > 1 else None
        sqn_val = round(math.sqrt(min(len(closed), 100)) * float(closed.R.mean()) / float(closed.R.std(ddof=1)), 2) if (len(closed) >= 5 and float(closed.R.std(ddof=1)) > 1e-9) else None
        ordered_closed = closed.sort_values("exit_date") if "exit_date" in closed else closed
        max_w_strk, max_l_strk = _streaks(ordered_closed.R)
        S.update({"trades": int(len(closed)), "total_trades_incl_open": int(len(tr)), "trades_per_year": round(len(closed) / yrs, 1), "win_pct": round(100 * (closed.R > 0).mean(), 1),
                  "avg_win_R": avg_w_r,
                  "avg_loss_R": avg_l_r,
                  "payoff_ratio": payoff_r,
                  "median_R": med_r, "std_R": std_r, "sqn": sqn_val,
                  "max_win_streak": max_w_strk, "max_loss_streak": max_l_strk,
                  "expectancy_R": round(closed.R.mean(), 3), "expectancy_ci": [round(lo, 3) if not np.isnan(lo) else None, round(hi, 3) if not np.isnan(hi) else None],
                  "edge_significant": None,  # no empirical significance certification
                  "iid_bootstrap_lower_positive": bool(not np.isnan(lo) and lo > 0),
                  "statistical_evidence": "UNADJUSTED_IID_TRADE_BOOTSTRAP_ONLY",
                  "statistical_warning": "A positive IID bootstrap lower bound is NOT independent, clustered, multiple-test-adjusted or out-of-sample proof of alpha.",
                  "pf": round(w / l, 2) if l > 0 else None,
                  "total_fees_inr": round(all_fees), "closed_fees_inr": round(total_fees),
                  "closed_trades_pnl": round(closed_pnl), "open_trades_pnl": round(open_pnl),
                  "forced_final_liquidations": int(len(open_tr)),
                  "forced_final_liquidation_pnl_inr": round(open_pnl, 2),
                  "all_realized_trade_pnl_inr": round(closed_pnl + open_pnl, 2),
                  "avg_bars": round(closed.bars.mean(), 1), "open_trades": int(len(open_tr))})
        S["mc"] = monte_carlo(closed.pnl / closed.eq_at_entry)
        S["by_setup"], S["by_grade"] = _group(closed, "setup"), _group(closed, "grade")
        S["by_regime"] = _group(closed[closed.regime != ""], "regime") if (closed.regime != "").any() else []
        S["by_reason"] = _group(closed, "reason")
        c2 = closed.assign(year=closed.exit_date.dt.year)
        S["by_year"] = _group(c2, "year")
        if "bars" in closed:
            hb = pd.cut(closed["bars"], bins=[0, 3, 7, 12, 10000], labels=["1-3d", "4-7d", "8-12d", "13d+"])
            c_hb = closed.assign(holding_bucket=hb.astype(str))
            S["by_holding_bucket"] = _group(c_hb, "holding_bucket")
        if closed.score.nunique() > 5 and len(closed) >= 50:
            q = pd.qcut(closed.score.rank(method="first"), 5, labels=False)
            S["score_buckets"] = [{"bucket": int(k) + 1, "score_lo": round(g.score.min(), 1), "score_hi": round(g.score.max(), 1),
                                   "n": int(len(g)), "avg_R": round(g.R.mean(), 3), "win_pct": round(100 * (g.R > 0).mean(), 1)}
                                  for k, g in closed.groupby(q)]
            S["score_spearman"] = round(float(closed.score.corr(closed.R, method="spearman")), 3)
    try:
        m = eq.resample("ME").last().pct_change(fill_method=None).dropna()
    except ValueError:
        m = eq.resample("M").last().pct_change(fill_method=None).dropna()
    S["monthly"] = [{"y": int(d.year), "m": int(d.month), "r": round(100 * float(x), 2)} for d, x in m.items()]
    S["nav_mark_coverage_complete"] = bool(res.get("nav_mark_coverage_complete", True))
    S["unverified_nav_count"] = int(res.get("unverified_nav_count", 0))
    if not S["nav_mark_coverage_complete"]:
        S["performance_data_quality"] = "PARTIAL_LAST_OBSERVED_PRICE_CARRY_FORWARD"
        S["performance_warning"] = "Intermediate portfolio NAVs use last-observed closes for missing holding bars; drawdown, Sharpe and return timing may be biased. Not a verified equity curve."
    else:
        S["performance_data_quality"] = "OBSERVED_POSITION_MARKS_OR_FLAT"
    if bench is not None:
        b = bench.reindex(eq.index)
        if b.isna().any() or (b <= 0).any():
            S["benchmark_status"] = "INCOMPLETE_UNADJUSTED_BENCHMARK_DO_NOT_FORWARD_FILL"
        elif len(b) > 30:
            S["benchmark_status"] = "OBSERVED_ALIGNED_BENCHMARK"
            bc = (b.iloc[-1] / b.iloc[0]) ** (1 / yrs) - 1
            br = b.pct_change(fill_method=None).dropna()
            j = pd.concat([rets, br], axis=1).dropna()
            beta = float(np.cov(j.iloc[:, 0], j.iloc[:, 1])[0, 1] / j.iloc[:, 1].var()) if len(j) > 30 else None
            S["bench"] = {"cagr_pct": round(100 * bc, 2), "max_dd_pct": round(100 * _dd(b).min(), 2), "beta": round(beta, 2) if beta else None,
                          "excess_cagr_pct": round(100 * (cagr - bc), 2)}
    return S


def curves(res, bench=None, step=5):
    eq = res["equity"].dropna()
    d = _dd(eq)
    out = {"dates": [x.strftime("%Y-%m-%d") for x in eq.index[::step]], "equity": [round(float(x)) for x in eq.iloc[::step]],
           "dd": [round(100 * float(x), 2) for x in d.iloc[::step]]}
    if bench is not None:
        b = bench.reindex(eq.index)
        if b.notna().all() and (b > 0).all():
            out["bench"] = [round(float(x / b.iloc[0] * eq.iloc[0])) for x in b.iloc[::step]]
        else:
            out["bench"] = []  # no artificial flatline through unavailable benchmark dates
    return out
