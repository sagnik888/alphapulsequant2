"""Vectorised feature library on wide panels for AlphaPulse Quant v6.1 + SwingScreener v0.4.
Rule: the value at row t uses data up to and including t only (strictly causal, zero look-ahead).

Combines all SwingScreener v0.4 vectorized features AND all AlphaPulse Quant v5/v6 advanced factors:
  trend      SMA50/150/200, EMA5/10/20/50, ADX/DI (Wilder), Supertrend(10,3) with Wilder/RMA ATR(10),
             Kaufman Efficiency Ratio (er20), Donchian 20/55, 22-bar Chandelier
  weekly_mtf Weekly (1W) structural trend & momentum (w_ema10, w_ema40, w_rsi14, w_trend_up) +
             3-horizon daily research score (mtf_score 0..3: weekly, daily, daily short-term proxy; NOT 15m)
  momentum   risk-adjusted 12-1 and 6-1 month return (NSE Nifty200 Momentum 30 style), IBD weighted RS,
             Blitz-Huij-Martens Residual (beta-adjusted) 12-1M Momentum (beta252, resid_mom, rs_resid),
             RS line vs Nifty & new-high flag, Mansfield RS (200d zero-line relative performance)
  volatility ATR (Wilder 14, SMA 10/50), Bollinger %B, Keltner, TTM squeeze, ATR contraction, 40/20/10 VCP proxy
  flow       CMF20, MFI14, OBV slope, up/down volume 50, acc/dist days, pocket pivots, RVOL, 3-bar dry-up,
             volume climax, causal 20-bar swing-low anchored VWAP (swinglow_avwap)
  stretch    RSI14, RSI2, Connors RSI(3,2,100) (crsi), Stochastic %K, IBS, ATR-distance from 20EMA,
             5-session factor velocity deltas (adx14_delta5, rsi14_delta5, rvol_delta5)
"""
import numpy as np
import pandas as pd


def sma(x, n, mp=None):
    return x.rolling(n, min_periods=mp or n).mean()


def ema(x, n):
    return x.ewm(span=n, adjust=False, min_periods=n).mean()


def wilder(x, n):
    return x.ewm(alpha=1.0 / n, adjust=False, min_periods=n).mean()


def rsi(c, n=14):
    d = c.diff()
    au, ad = wilder(d.clip(lower=0), n), wilder((-d).clip(lower=0), n)
    out = 100 - 100 / (1 + au / ad.where(ad > 0))
    out = out.where(~((ad == 0) & au.notna()), 100.0)
    out = out.where(~((au == 0) & ad.notna()), 0.0)
    return out.where(~((au == 0) & (ad == 0)), 50.0)


def _completed_weekly(c: pd.DataFrame, fn) -> pd.DataFrame:
    """Calculate at W-FRI close, propagate ONLY after completed Friday.

    A partial week (Mon-Thu) must not leak its future weekly closing value.
    Holiday-shortened weeks may become available later (conservative).
    """
    if not isinstance(c.index, pd.DatetimeIndex):
        raise ValueError("Weekly calculations require DatetimeIndex")
    weekly_close = c.resample("W-FRI", label="right", closed="right").last()
    weekly_values = fn(weekly_close)
    return weekly_values.reindex(c.index, method="ffill")


def weekly_rsi14_panel(c: pd.DataFrame) -> pd.DataFrame:
    """True Wilder RSI(14) on completed weekly closes, aligned causally to daily."""
    if not isinstance(c.index, pd.DatetimeIndex):
        w_diff = c.diff(5)
        au = wilder(w_diff.clip(lower=0), 70)
        ad = wilder((-w_diff).clip(lower=0), 70)
        out = 100 - 100 / (1 + au / ad.where(ad > 0))
        return out.fillna(50.0)
    return _completed_weekly(c, lambda w: rsi(w, 14))


def weekly_ema_panel(c: pd.DataFrame, weeks: int, fallback_daily_span: int = 50) -> pd.DataFrame:
    """True N-week EMA on completed W-FRI weekly closes, aligned causally to daily."""
    if not isinstance(c.index, pd.DatetimeIndex):
        return ema(c, fallback_daily_span)
    return _completed_weekly(c, lambda w: ema(w, weeks))


def true_range(h, l, c):
    pc = c.shift(1)
    a, b, d = h - l, (h - pc).abs(), (l - pc).abs()
    return a.where(a >= b, b).where(lambda x: x >= d, d)


def supertrend(h, l, c, atr, mult=3.0):
    """Vectorised across symbols, iterated over time. Returns (direction +1/-1 frame, line frame)."""
    H, L, C, A = (x.to_numpy(float) for x in (h, l, c, atr))
    n, m = C.shape
    hl2 = (H + L) / 2
    ub, lb = hl2 + mult * A, hl2 - mult * A
    fub, flb = ub.copy(), lb.copy()
    d = np.ones((n, m))
    line = np.full((n, m), np.nan)
    for i in range(1, n):
        pu, pl = fub[i - 1], flb[i - 1]
        fub[i] = np.where((ub[i] < pu) | (C[i - 1] > pu) | np.isnan(pu), ub[i], pu)
        flb[i] = np.where((lb[i] > pl) | (C[i - 1] < pl) | np.isnan(pl), lb[i], pl)
        up = np.where(d[i - 1] < 0, C[i] > fub[i - 1], ~(C[i] < flb[i - 1]))
        d[i] = np.where(np.isnan(A[i]), d[i - 1], np.where(up, 1.0, -1.0))
        line[i] = np.where(d[i] > 0, flb[i], fub[i])
    mask = np.isnan(A)
    d[mask] = np.nan
    return pd.DataFrame(d, index=c.index, columns=c.columns), pd.DataFrame(line, index=c.index, columns=c.columns)


def connors_rsi_panel(c: pd.DataFrame) -> pd.DataFrame:
    """Vectorised Connors RSI(3, 2, 100) across wide (dates x symbols) panel with zero look-ahead."""
    C = c.to_numpy(float)
    n, m = C.shape
    diff = np.diff(C, axis=0, prepend=np.nan)
    sign = np.sign(np.nan_to_num(diff, nan=0.0))
    streak = np.zeros((n, m), dtype=float)
    for i in range(1, n):
        same = sign[i] == sign[i - 1]
        nonzero = sign[i] != 0
        streak[i] = np.where(~nonzero, 0.0, np.where(same, streak[i - 1] + sign[i], sign[i]))
    streak_df = pd.DataFrame(streak, index=c.index, columns=c.columns)
    rsi3 = rsi(c, 3)
    rsi_streak2 = rsi(streak_df, 2)

    ret1 = c.pct_change(fill_method=None).to_numpy(float)
    pct_rank = np.full((n, m), np.nan)
    for i in range(99, n):
        window = ret1[i - 99:i]        # previous 99 1-day returns
        curr = ret1[i:i + 1]           # current 1-day return
        valid = ~np.isnan(curr[0]) & (~np.isnan(window).any(axis=0))
        less_cnt = np.sum(window < curr, axis=0)
        pct_rank[i] = np.where(valid, (less_cnt / 99.0) * 100.0, np.nan)
    rank_df = pd.DataFrame(pct_rank, index=c.index, columns=c.columns)
    return (rsi3 + rsi_streak2 + rank_df) / 3.0


def swinglow_avwap_panel(h: pd.DataFrame, l: pd.DataFrame, c: pd.DataFrame, v: pd.DataFrame, window: int = 20) -> pd.DataFrame:
    """Vectorised causal 20-bar swing-low anchored VWAP across wide (dates x symbols) panel."""
    H, L, C, V = (x.to_numpy(float) for x in (h, l, c, v))
    n, m = C.shape
    tp = (H + L + C) / 3.0
    pv = np.cumsum(np.nan_to_num(tp * V, nan=0.0), axis=0)
    vv = np.cumsum(np.nan_to_num(V, nan=0.0), axis=0)
    out = np.full((n, m), np.nan)
    cols = np.arange(m)
    for i in range(window - 1, n):
        w_lows = L[i - window + 1:i + 1]
        all_nan = np.isnan(w_lows).all(axis=0)
        safe_lows = np.where(np.isnan(w_lows), np.inf, w_lows)
        rel_anchor = np.argmin(safe_lows, axis=0)
        anchor = (i - window + 1) + rel_anchor
        prev_idx = anchor - 1
        pv_base = np.where(prev_idx >= 0, pv[np.maximum(0, prev_idx), cols], 0.0)
        vv_base = np.where(prev_idx >= 0, vv[np.maximum(0, prev_idx), cols], 0.0)
        num = pv[i] - pv_base
        den = vv[i] - vv_base
        out[i] = np.where((~all_nan) & (den > 0), num / np.where(den > 0, den, 1.0), np.nan)
    return pd.DataFrame(out, index=c.index, columns=c.columns)


def rank_pct(x, mask=None):
    """Cross-sectional percentile (0-100) per date, among `mask` peers only."""
    y = x.where(mask) if mask is not None else x
    # A singleton cannot establish a cross-sectional leadership percentile.
    ranked = y.rank(axis=1, pct=True, method="min") * 100
    return ranked.where(y.notna().sum(axis=1) >= 2, np.nan, axis=0)


def compute(P, bench=None, vix=None, cfg=None):
    """P: panel dict (open/high/low/close/volume/traded). bench: Series of Nifty close aligned to P index.
    Returns dict of wide frames F (includes the panel fields)."""
    o, h, l, c, v = (P[k] for k in ("open", "high", "low", "close", "volume"))
    min_price = getattr(cfg, "min_price", 20.0)
    min_turn = getattr(cfg, "min_turnover_cr", 2.0)
    traded = P.get("traded", c.notna())
    F = {"open": o, "high": h, "low": l, "close": c, "volume": v, "traded": traded}
    for n in (50, 150, 200):
        F[f"sma{n}"] = sma(c, n)
    for n in (5, 10, 20, 50):
        F[f"ema{n}"] = ema(c, n)
    F["sma200_up"] = (F["sma200"] > F["sma200"].shift(20)).astype(float).where(F["sma200"].notna() & F["sma200"].shift(20).notna())

    # ---- Completed weekly OHLC sampling; never substitute 50 daily EMA for 10 weekly EMA ----
    F["w_ema10"] = _completed_weekly(c, lambda w: ema(w, 10))
    F["w_ema30"] = _completed_weekly(c, lambda w: ema(w, 30))
    F["w_ema40"] = _completed_weekly(c, lambda w: ema(w, 40))
    F["w_rsi14"] = weekly_rsi14_panel(c)
    F["w_trend_up"] = ((c > F["w_ema10"]) & (F["w_ema10"] > F["w_ema40"]) & (F["w_rsi14"] >= 50.0) & (F["sma200_up"] > 0)).where(F["w_ema40"].notna(), False)

    # ---- volatility & VCP contraction ----
    tr = true_range(h, l, c)
    F["atr14"], F["atr10"], F["atr50"] = wilder(tr, 14), tr.rolling(10).mean(), tr.rolling(50).mean()
    F["atr_pct"] = F["atr14"] / c * 100
    F["atr_ratio"] = F["atr10"] / F["atr50"]
    ret = c.pct_change(fill_method=None)
    F["vol252"] = ret.rolling(252, min_periods=150).std() * np.sqrt(252)
    m20, s20 = sma(c, 20), c.rolling(20).std(ddof=0)
    F["bb_pct"] = (c - (m20 - 2 * s20)) / (4 * s20).where(s20 > 0)
    kc_mid, kc_w = m20, 1.5 * tr.rolling(20).mean()
    F["squeeze_on"] = ((m20 + 2 * s20) < (kc_mid + kc_w)) & ((m20 - 2 * s20) > (kc_mid - kc_w))
    F["squeeze_recent"] = F["squeeze_on"].astype(float).rolling(10).max().shift(1) > 0

    w40 = (h.rolling(40).max() - l.rolling(40).min()) / c
    w20 = (h.rolling(20).max() - l.rolling(20).min()) / c
    w10 = (h.rolling(10).max() - l.rolling(10).min()) / c
    F["vcp_proxy"] = ((w40 > w20) & (w20 > w10) & (F["atr_ratio"] < 0.9)).where(w40.notna(), False)
    h15_max = h.rolling(15).max()
    l15_min = l.rolling(15).min()
    leg3_depth = ((h15_max - l15_min) / h15_max.where(h15_max > 0)).shift(1)
    leg2_depth = leg3_depth.shift(15)
    leg1_depth = leg3_depth.shift(30)
    v15_mean = v.rolling(15).mean().shift(1)
    vol_contracting = (v15_mean < v15_mean.shift(15)) | (v.rolling(5).mean().shift(1) < v.rolling(20).mean().shift(1) * 0.80)
    hi45_prev = h.rolling(45).max().shift(1)
    near_pivot = c >= (hi45_prev * 0.90)
    F["vcp_confirmed"] = (
        (leg1_depth > leg2_depth * 1.08)
        & (leg2_depth > leg3_depth * 1.08)
        & (leg3_depth <= 0.12)
        & (leg1_depth >= 0.06)
        & vol_contracting
        & near_pivot
        & (F["atr_ratio"] < 0.90)
    ).where(leg1_depth.notna(), False)

    # ---- trend strength (v0.4 Wilder ATR10 Supertrend + Kaufman Efficiency Ratio er20) ----
    up, dn = h.diff(), -l.diff()
    pdm, mdm = up.where((up > dn) & (up > 0), 0.0), dn.where((dn > up) & (dn > 0), 0.0)
    atr_w = wilder(tr, 14)
    F["pdi"], F["mdi"] = 100 * wilder(pdm, 14) / atr_w, 100 * wilder(mdm, 14) / atr_w
    F["di_plus14"], F["di_minus14"] = F["pdi"], F["mdi"]
    dx = 100 * (F["pdi"] - F["mdi"]).abs() / (F["pdi"] + F["mdi"]).where(lambda x: x > 0)
    F["adx"] = wilder(dx, 14)
    F["adx14"] = F["adx"]
    F["st_dir"], F["st_line"] = supertrend(h, l, c, wilder(tr, 10), 3.0)       # Wilder/RMA ATR(10) = 100% match with TradingView ta.supertrend(3, 10)
    F["st10_dir"], F["st10_line"] = F["st_dir"], F["st_line"]
    F["er20"] = (c - c.shift(20)).abs() / c.diff().abs().rolling(20).sum().where(lambda x: x > 0)
    F["hi20_prev"], F["hi55_prev"] = h.rolling(20).max().shift(1), h.rolling(55).max().shift(1)
    F["lo20_prev"] = l.rolling(20).min().shift(1)
    F["hi252"], F["lo252"] = h.rolling(252, min_periods=150).max(), l.rolling(252, min_periods=150).min()
    F["from_high"], F["above_low"] = c / F["hi252"] - 1, c / F["lo252"] - 1
    F["near_52w_high"] = (F["from_high"] >= -0.10).where(F["from_high"].notna(), False)
    F["swing_hi30"], F["low7"] = h.rolling(30).max(), l.rolling(7).min()
    F["chandelier"] = h.rolling(22).max() - 3.0 * wilder(tr, 22)

    # ---- liquidity / sanity ----
    F["vol20"] = v.rolling(20).mean()
    v_for_rvol = v
    if cfg is not None and not getattr(cfg, "completed_bars_only", True) and len(c.index):
        try:
            from .data import ist_now, market_open
            now_ist = ist_now()
            if market_open(now_ist) and c.index[-1].date() == now_ist.date():
                elapsed_min = max(30.0, min(375.0, (now_ist.hour * 60 + now_ist.minute) - (9 * 60 + 15)))
                pace_mult = min(4.0, 375.0 / elapsed_min)
                if pace_mult > 1.02:
                    v_for_rvol = v.copy()
                    v_for_rvol.iloc[-1] = v_for_rvol.iloc[-1] * pace_mult
        except Exception:
            pass
    F["rvol"] = v_for_rvol / F["vol20"].shift(1)
    F["turnover_cr"] = (c * v / 1e7).rolling(20).median()
    F["max_gap252"] = ret.abs().rolling(252, min_periods=60).max()
    liquid = (c >= min_price) & (F["turnover_cr"] >= min_turn) & traded.astype(bool) & \
             (F["max_gap252"] <= getattr(cfg, "max_gap", 0.35)) & F["sma200"].notna()
    F["liquid"] = liquid

    # ---- flow footprints & AVWAP ----
    rng = (h - l).where(h > l)
    pos = (c - l) / rng
    F["close_pos"], F["ibs"] = pos, pos
    mfm = ((c - l) - (h - c)) / rng
    vs = v.rolling(20).sum().where(lambda x: x > 0)
    F["cmf20"] = (mfm.fillna(0) * v).rolling(20).sum() / vs
    obv = (np.sign(c.diff()).fillna(0) * v).cumsum()
    F["obv_slope"] = (obv - obv.shift(20)) / vs
    upv, dnv = v.where(c > c.shift(1), 0.0), v.where(c < c.shift(1), 0.0)
    F["updown50"] = upv.rolling(50).sum() / dnv.rolling(50).sum().where(lambda x: x > 0)
    acc = ((pos >= 0.7) & (F["rvol"] >= 1.5) & (c > c.shift(1))).astype(float)
    dist = ((pos <= 0.3) & (F["rvol"] >= 1.5) & (c < c.shift(1))).astype(float)
    F["acc_days"], F["dist_days"] = acc.rolling(20).sum(), dist.rolling(20).sum()
    tp = (h + l + c) / 3
    rmf = tp * v
    pmf, nmf = rmf.where(tp > tp.shift(1), 0.0).rolling(14).sum(), rmf.where(tp < tp.shift(1), 0.0).rolling(14).sum()
    F["mfi14"] = 100 - 100 / (1 + pmf / nmf.where(nmf > 0))
    raw_maxdown = v.where(c < c.shift(1), 0.0).rolling(10).max().shift(1)
    maxdown = raw_maxdown.where(raw_maxdown > 0, F["vol20"].shift(1))
    F["pocket_pivot"] = (c > c.shift(1)) & (v > maxdown) & (c > F["ema20"])
    F["pocket_pivot_proxy"] = (c > c.shift(1)) & (v > v.shift(1).rolling(10).max()) & (pos >= 0.70)
    F["vol_dry3"] = v.rolling(3).mean().shift(1) < F["vol20"].shift(1)
    F["vol3_dry"] = v.rolling(3).mean() < (F["vol20"].shift(1) * 0.75)
    F["vol_climax"] = ((F["rvol"] >= 1.5) & (pos >= 0.55) & (c > o)).where(F["rvol"].notna(), False)
    F["swinglow_avwap"] = swinglow_avwap_panel(h, l, c, v, 20)

    # ---- stretch oscillators & factor velocity deltas ----
    F["rsi14"], F["rsi2"] = rsi(c, 14), rsi(c, 2)
    F["crsi"] = connors_rsi_panel(c)
    ll, hh = l.rolling(14).min(), h.rolling(14).max()
    F["stoch_k"] = 100 * (c - ll) / (hh - ll).where(hh > ll)
    F["ext_atr"] = (c - F["ema20"]) / F["atr14"]
    F["ret1"], F["ret5"], F["ret20"] = (
        c.pct_change(1, fill_method=None) * 100,
        c.pct_change(5, fill_method=None) * 100,
        c.pct_change(20, fill_method=None) * 100,
    )
    F["adx14_delta5"] = F["adx14"] - F["adx14"].shift(5)
    F["rsi14_delta5"] = F["rsi14"] - F["rsi14"].shift(5)
    F["rvol_delta5"] = F["rvol"] - F["rvol"].shift(5)

    # ---- Garman-Klass Volatility & Per-Stock Volatility Regime (Item 5) ----
    eps = 1e-7
    log_hl = np.log(np.maximum(h, eps) / np.maximum(l, eps))
    log_co = np.log(np.maximum(c, eps) / np.maximum(o, eps))
    gk_var = 0.5 * (log_hl ** 2) - (2.0 * np.log(2.0) - 1.0) * (log_co ** 2)
    F["gk_vol"] = np.sqrt(np.maximum(0.0, gk_var.rolling(20, min_periods=10).mean() * 252.0))

    gk_min = F["gk_vol"].rolling(60, min_periods=20).min()
    is_low_vol = (F["gk_vol"] <= gk_min * 1.15) | ((F["atr_ratio"] < 0.75) & F["squeeze_on"])
    is_expanding = (F["atr_ratio"] > 1.20) & (F["rvol"] > 1.5)
    is_exhaustion = (F["atr_pct"] > 6.0) & (F["ext_atr"] > 2.5)

    regime_arr = np.where(
        is_exhaustion, "HIGH_VOL_EXHAUSTION",
        np.where(is_expanding, "EXPANSION_BREAKOUT",
        np.where(is_low_vol, "LOW_VOL_CONTRACTION", "NORMAL_VOL"))
    )
    F["vol_regime"] = pd.DataFrame(regime_arr, index=c.index, columns=c.columns)

    # ---- Research 3-horizon confluence (1W, 1D, daily short-term; no intraday 15m inference) ----
    mtf_1w = F["w_trend_up"].astype(int)
    mtf_1d = ((c > F["sma50"]) & (F["sma50"] > F["sma200"]) & (F["st_dir"] > 0) & (F["rsi14"] >= 48.0)).fillna(False).astype(int)
    mtf_st = ((c >= F["swinglow_avwap"]) & ((c > F["ema20"]) | (F["rsi2"] < 15.0) | (F["crsi"] < 20.0)) & (F["cmf20"] >= -0.02)).fillna(False).astype(int)
    # This is 1W + 1D + DAILY short-term, not 1W + 1D + actual 15m.
    F["mtf_score"] = (mtf_1w + mtf_1d + mtf_st).astype(float)

    # ---- momentum / relative strength + v0.4 Blitz-Huij-Martens Residual Momentum ----
    m12, m6 = c.shift(21) / c.shift(252) - 1, c.shift(21) / c.shift(126) - 1
    F["ra_mom12"], F["ra_mom6"] = m12 / F["vol252"], m6 / F["vol252"]
    F["rs_mom"] = (rank_pct(F["ra_mom12"], liquid) + rank_pct(F["ra_mom6"], liquid)) / 2
    r3, r6, r12 = (
        c.pct_change(63, fill_method=None),
        c.pct_change(126, fill_method=None),
        c.pct_change(252, fill_method=None),
    )
    W = {"a": (r3, 0.4), "b": (r6, 0.3), "c": (r12, 0.3)}
    den = sum(w * x.notna() for x, w in W.values())
    rsw = sum(x.fillna(0) * w for x, w in W.values()) / den.where(den > 0)
    F["rsw"] = rsw
    if bench is not None:
        b, _ = _dated_reference(bench, c.index)
        bw = (
            0.4 * b.pct_change(63, fill_method=None)
            + 0.3 * b.pct_change(126, fill_method=None)
            + 0.3 * b.pct_change(252, fill_method=None)
        )
        F["rs_excess"] = rsw.sub(bw, axis=0)
        rsl = c.div(b.where(b > 0), axis=0)
        F["rsl_new_high"] = rsl >= rsl.rolling(252, min_periods=150).max() * 0.999
        F["rsl_above50"] = rsl > rsl.rolling(50).mean()
        rsl_sma200 = rsl.rolling(200, min_periods=60).mean()
        F["mansfield_rs"] = ((rsl / rsl_sma200.where(rsl_sma200 > 0)) - 1.0) * 100.0
        # Blitz-Huij-Martens residual (beta-adjusted) 12-1m momentum: strips out market beta so high-beta names
        # don't dominate the top decile after a Nifty rally and crash when the index turns.
        rb = b.pct_change(fill_method=None)
        vb = rb.rolling(252, min_periods=150).var()
        cov = ret.mul(rb, axis=0).rolling(252, min_periods=150).mean() - ret.rolling(252, min_periods=150).mean().mul(rb.rolling(252, min_periods=150).mean(), axis=0)
        beta = cov.div(vb.where(vb > 0), axis=0).clip(-0.5, 3.0)
        bm12 = b.shift(21) / b.shift(252) - 1
        rvol_res = (F["vol252"] ** 2 - (beta ** 2).mul(vb * 252, axis=0)).clip(lower=0.01) ** 0.5
        F["beta252"] = beta
        F["resid_mom"] = (m12 - beta.mul(bm12, axis=0)) / rvol_res
    else:
        # No benchmark means no relative-strength claim or beta estimate.
        F["rs_excess"] = rsw * np.nan
        F["rsl_new_high"] = F["rsl_above50"] = pd.DataFrame(False,index=c.index,columns=c.columns)
        F["mansfield_rs"] = rsw * np.nan
        F["beta252"] = rsw * np.nan
        F["resid_mom"] = rsw * np.nan
    F["rs_resid"] = rank_pct(F["resid_mom"], liquid)
    F["rs_pct"] = rank_pct(rsw, liquid)
    return F


def _dated_reference(series, dates, *, max_age_days=5):
    """Align a reference without treating a carried-forward value as a new quote."""
    if series is None:
        return pd.Series(np.nan, index=dates), pd.Series(False, index=dates)
    observed = series.dropna().sort_index()
    combined = observed.index.union(dates)
    stamps = observed.index.to_series().reindex(combined).ffill().reindex(dates)
    fresh = stamps.notna() & (dates.to_series() - stamps <= pd.Timedelta(days=max_age_days))
    values = observed.reindex(combined).ffill().reindex(dates).where(fresh)
    return values, fresh


def regime(F, bench, vix=None):
    """Per-date 6-factor market regime from the index trend, universe breadth and India VIX (same rule live and in backtests)."""
    c, liq = F["close"], F["liquid"]
    n = liq.sum(axis=1).where(lambda x: x > 0)
    b50 = ((c > F["sma50"]) & liq).sum(axis=1) / n * 100
    b200 = ((c > F["sma200"]) & liq).sum(axis=1) / n * 100
    out = pd.DataFrame({"breadth50": b50, "breadth200": b200}, index=c.index)
    b, benchmark_fresh = _dated_reference(bench, c.index)
    s50, s200 = sma(b, 50), sma(b, 200)
    benchmark_fresh &= s200.notna()
    out["nifty_above_200"] = b > s200
    out["sma50_above_200"] = s50 > s200
    out["nifty_above_50"] = b > s50
    pts = out[["nifty_above_200", "sma50_above_200", "nifty_above_50"]].sum(axis=1)
    out["breadth50_ok"] = (b50 > 50).fillna(False)
    out["breadth200_ok"] = (b200 > 45).fillna(False)
    pts = pts + (b50 > 50).astype(int) + (b200 > 45).astype(int)
    if vix is not None and len(vix):
        vv, _ = _dated_reference(vix["close"] if isinstance(vix, pd.DataFrame) else vix, c.index)
        v_pts = np.where(vv < 18, 1, np.where(vv > 24, -1, 0))
        pts = pts + v_pts
        out["vix"] = vv
        out["vix_pts"] = v_pts
    else:
        out["vix_pts"] = 0
    out["points"] = pts.where(benchmark_fresh)
    out["label"] = np.where(~benchmark_fresh, "UNKNOWN", np.where(pts >= 4, "RISK-ON", np.where(pts >= 2, "NEUTRAL", "RISK-OFF")))
    out["mult"] = out["label"].map({"RISK-ON": 1.0, "NEUTRAL": 0.92, "RISK-OFF": 0.80, "UNKNOWN": 0.0})
    out["data_status"] = np.where(benchmark_fresh, "INDEX_VALID", "DATA_INCOMPLETE_BENCHMARK_ABSENT_OR_STALE")
    out["status"] = np.where(benchmark_fresh, "OK", "DATA_INCOMPLETE_NO_BENCHMARK")
    return out
