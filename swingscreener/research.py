from .data import is_job_cancelled
"""Evidence & Validation Suite for AlphaPulse Quant v6.0 + SwingScreener v0.4.
  signal_study    forward returns after each setup / oversold-overbought label vs a TREND-MATCHED baseline
                  (so an oversold label isn't credited for merely being in an uptrend); date-clustered t-stats
  tournament      indicator/confirmation/exit variants through the portfolio engine, ranked on in-sample (first 60%),
                  re-scored out-of-sample (last 40%); warns when in-sample ranking does not carry over.
"""
import numpy as np
import pandas as pd
from . import setups as ST, scoring as SC, engine as EN, stats as STT, meanrev as MR

HORIZONS = (1, 3, 5, 10, 20)


def forward_returns(F, horizons=HORIZONS):
    """Use observed next opens and horizon closes for forward returns."""
    opens, closes = F["open"], F["close"]
    if "traded" in F:
        opens = opens.where(F["traded"])
        closes = closes.where(F["traded"])
    next_open = opens.shift(-1)
    return {h: closes.shift(-h) / next_open - 1 for h in horizons}


def _clustered(excess_by_date):
    x = excess_by_date.dropna()
    if len(x) < 20:
        return np.nan
    return float(x.mean() / (x.std(ddof=1) / np.sqrt(len(x)))) if x.std(ddof=1) > 0 else np.nan


def signal_study(F, horizons=HORIZONS, min_events=30):
    S, _ = ST.signals(F)
    lite = ST.trend_flags(F)[1] & F["liquid"]
    stage2 = ST.trend_flags(F)[0] & F["liquid"]
    L, T = MR.label_panels(F)
    liq = F["liquid"]
    items = [(k, S[k], stage2 if k in ("BREAKOUT", "RS-LEADER") else lite) for k in ST.ORDER]
    items += [(k, v & liq, T["up"] & liq if k in ("BUY-THE-DIP", "EXTENDED") else T["down"] & liq) for k, v in L.items()]
    FR = forward_returns(F, horizons)
    rows = []
    for name, M, B in items:
        for h in horizons:
            r = FR[h]
            ev = r.where(M)
            vals = ev.to_numpy().ravel()
            vals = vals[~np.isnan(vals)]
            if len(vals) < min_events:
                continue
            base = r.where(B)
            bm = float(np.nanmean(base.to_numpy()))
            ex = ev.mean(axis=1) - base.mean(axis=1)
            rows.append({
                "label": name, "h": h, "n": int(len(vals)), "mean_pct": round(100 * vals.mean(), 3),
                "median_pct": round(100 * np.median(vals), 3), "hit_pct": round(100 * (vals > 0).mean(), 1),
                "baseline_pct": round(100 * bm, 3), "excess_pct": round(100 * (vals.mean() - bm), 3),
                "t_clustered": round(_clustered(ex), 2),
            })
    return pd.DataFrame(rows)


def build_events(F, reg, params=None, avail=None):
    S, aux = ST.signals(F, params)
    code = ST.resolve(S)
    pl, valid = ST.plans(F, code, params)
    return SC.score_events(ST.extract_events(F, code, valid, pl, aux, reg), avail)


def _metrics(r, bt, bench=None):
    tr = r["trades"]
    tr = tr[tr.reason != "open"] if len(tr) else tr
    if len(tr) < 3:
        return None
    S = STT.summarize(r, bench)
    if S.get("error"):
        return None  # missing terminal execution evidence; never rank this strategy
    return {"trades": S["trades"], "exp_R": S["expectancy_R"], "ci_lo": S["expectancy_ci"][0], "pf": S["pf"], "cagr": S["cagr_pct"],
            "sharpe": S["sharpe"], "maxdd": S["max_dd_pct"], "win": S["win_pct"]}


VARIANTS = [
    ("baseline (grade B+, fixed exit)", ST.Params(), dict(min_grade="B")),
    ("grade A only", ST.Params(), dict(min_grade="A")),
    ("all graded C+", ST.Params(), dict(min_grade="C")),
    ("trailing exit (3 ATR chandelier)", ST.Params(), dict(min_grade="B", exit_model="trail", max_hold=40)),
    ("no ADX filter", ST.Params(use_adx=False), dict(min_grade="B")),
    ("no squeeze requirement", ST.Params(use_squeeze=False), dict(min_grade="B")),
    ("bounce = IBS", ST.Params(bounce_mode="ibs"), dict(min_grade="B")),
    ("bounce = RSI2 or IBS", ST.Params(bounce_mode="either"), dict(min_grade="B")),
    ("bounce = RSI2 or Connors RSI<15", ST.Params(bounce_mode="crsi"), dict(min_grade="B")),
    ("trend setups only (BREAKOUT+RS-LEADER)", ST.Params(enabled=("BREAKOUT", "RS-LEADER")), dict(min_grade="B")),
    ("mean-reversion only (PULLBACK+BOUNCE)", ST.Params(enabled=("PULLBACK", "BOUNCE")), dict(min_grade="B")),
    ("skip RISK-OFF days", ST.Params(), dict(min_grade="B", block_risk_off=True)),
    ("residual-momentum filter (rank >= 60)", ST.Params(resid_min=60.0), dict(min_grade="B")),
    ("trend-quality filter (efficiency ratio >= 0.30)", ST.Params(er_min=0.30), dict(min_grade="B")),
    ("strict confirmation (ADX>=22 + AVWAP)", ST.Params(confirmation_mode="strict"), dict(min_grade="B")),
    ("institutional MTF (1W bull + ER>=0.28 + ResMom>=55)", ST.Params(confirmation_mode="institutional", er_min=0.28, resid_min=55.0), dict(min_grade="B", block_risk_off=True)),
]


def tournament(F, reg, bench=None, sectors=None, split=0.6, base_bt=None):
    """Run VARIANTS; rank on in-sample (first `split` of the history after warm-up), re-score out-of-sample."""
    idx = F["close"].index
    w0 = min(260, len(idx) // 3)
    cut_i = w0 + int((len(idx) - w0) * split)
    if not 0 < w0 < cut_i < len(idx):
        raise ValueError("Insufficient chronological bars for nonoverlapping IS/OOS split")
    cut = idx[cut_i]
    is_end = idx[cut_i - 1]  # inclusive engine end; never count the split bar twice
    base = base_bt or EN.BT()
    cache, rows = {}, []
    for name, params, kw in VARIANTS:
        key = repr(params)
        if key not in cache:
            cache[key] = build_events(F, reg, params)
        E = cache[key]
        res = {}
        for tag, (a, b_) in {"IS": (idx[w0], is_end), "OOS": (cut, idx[-1])}.items():
            bt = EN.BT(**{**base.__dict__, **kw, "start": str(a.date()), "end": str(b_.date()),
                          "exit_model": kw.get("exit_model", params.exit_model), "max_hold": kw.get("max_hold", params.max_hold)})
            r = EN.run(F, E, reg, bt, sectors)
            res[tag] = _metrics(r, bt, bench[a:b_] if bench is not None else None)
        if res["IS"] and res["OOS"]:
            rows.append({"variant": name, **{f"IS_{k}": v for k, v in res["IS"].items()}, **{f"OOS_{k}": v for k, v in res["OOS"].items()}})
    df = pd.DataFrame(rows)
    out = {"table": df, "split_date": str(cut.date()),
           "is_end_date": str(is_end.date()), "oos_start_date": str(cut.date()),
           "temporal_overlap": False,
           "validation_warning": "Chronological disjoint split only; NOT purged/embargoed or an untouched independent test."}
    if len(df) >= 5:
        rho = df["IS_sharpe"].corr(df["OOS_sharpe"], method="spearman")
        out["rank_corr"] = None if pd.isna(rho) else round(float(rho), 2)
        out["verdict"] = ("In-sample ranking carried over out-of-sample." if rho is not None and rho > 0.4
                          else "In-sample ranking did NOT carry over: differences between variants are mostly noise - keep the simple defaults.")
    return out
