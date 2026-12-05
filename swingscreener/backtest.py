"""Single-stock event backtest (confirmation mode comparison helper).
For portfolio-level Rupee equity, cash/heat/sector caps, and statutory delivery costs, use `engine.py`."""
import numpy as np
import pandas as pd
from .indicators import add_indicators
from .signals import classify, trade_plan, valid_mask, extended
from .regime import bench_state


def _sim(d, sigs, plan, cfg):
    o, h, l, c = (d[x].to_numpy() for x in ("open", "high", "low", "close"))
    trg, stp, tgt = (plan[x].to_numpy() for x in ("trigger", "stop", "target"))
    n, free, out, fired = len(d), 0, [], 0
    for i in sigs:
        j = i + 1
        if i < free or j >= n:
            continue
        if h[j] < trg[i]:
            continue
        # An OHLC candle cannot establish whether its stop-low preceded a
        # later trigger-high. Do not synthesize a bought-and-stopped sequence.
        if o[j] < trg[i] and l[j] <= stp[i]:
            continue
        fired += 1
        entry = max(o[j], trg[i])
        if entry >= tgt[i] or entry <= stp[i]:
            continue
        R = entry - stp[i]
        end = min(n, j + cfg.max_hold)
        px, kx, why = c[end - 1], end - 1, "time"
        for k in range(j, end):
            if k > j and o[k] <= stp[i]:
                px, kx, why = o[k], k, "gap_stop"
                break
            if k > j and o[k] >= tgt[i]:
                px, kx, why = o[k], k, "target"
                break
            if l[k] <= stp[i]:
                px, kx, why = stp[i], k, "stop"
                break
            if h[k] >= tgt[i]:
                px, kx, why = tgt[i], k, "target"
                break
        r = (px - entry - entry * cfg.cost_pct / 100) / R
        out.append((d.index[j], d.index[kx], r, kx - j + 1, why))
        free = kx + 1
    return out, fired


def run_backtest(data, bench, cfg, regime_gate=True):
    bclose = bench.close if bench is not None else None
    allow = None
    if bench is not None and regime_gate:
        st = bench_state(bench)
        allow = st.above200 & st.trend
    rows, signals, fired = [], 0, 0
    for key, df in data.items():
        if len(df) < cfg.min_bars + 40:
            continue
        d = add_indicators(df, bclose)
        setup = classify(d)
        plan = trade_plan(d, setup, cfg)
        ok = valid_mask(d, setup, plan, cfg) & (d.turnover_cr >= cfg.min_turnover_cr) \
            & (d.close >= cfg.min_price) & (d.max_gap252 <= cfg.max_gap)
        if allow is not None:
            ok &= allow.reindex(d.index).fillna(False)
        sigs = np.flatnonzero(ok.to_numpy())
        signals += len(sigs)
        tr, f = _sim(d, sigs, plan, cfg)
        fired += f
        ext = extended(d).to_numpy()
        for (t0, t1, r, hold, why), i in zip(tr, [d.index.get_loc(t) - 1 for t, *_ in tr]):
            rows.append((key, setup.iloc[i], bool(ext[i]), t0, t1, r, hold, why))
    t = pd.DataFrame(rows, columns=["key", "setup", "extended", "entry", "exit", "R", "hold", "why"])
    return t, {"signals": signals, "triggered": fired}


def summarize(t):
    if t.empty:
        return pd.DataFrame()

    def f(g):
        w, ls = g.R[g.R > 0], g.R[g.R <= 0]
        eq = g.sort_values("exit").R.cumsum()
        return pd.Series({
            "trades": len(g), "win_%": 100 * len(w) / len(g), "avg_R": g.R.mean(),
            "avg_win_R": w.mean() if len(w) else 0.0, "avg_loss_R": ls.mean() if len(ls) else 0.0,
            "profit_factor": w.sum() / abs(ls.sum()) if ls.sum() < 0 else np.inf,
            "max_dd_R": (eq - eq.cummax()).min(), "avg_hold": g.hold.mean(),
        })
    parts = {"ALL": t}
    parts.update({k: g for k, g in t.groupby("setup")})
    parts["ALL not-extended"] = t[~t.extended]
    cut = t.entry.quantile(0.65)
    parts["ALL in-sample (first 65%)"] = t[t.entry <= cut]
    parts["ALL out-of-sample (last 35%)"] = t[t.entry > cut]
    r = pd.DataFrame({k: f(g) for k, g in parts.items() if len(g)}).T.round(2)
    r["trades"] = r["trades"].astype(int)
    return r


def get_setup_backtest_stats(setup_code: str) -> dict | None:
    """No traceable, precomputed historical setup statistics are available."""
    return None
