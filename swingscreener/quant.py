"""Causal single-series quant indicators & confirmation masks for AlphaPulse Quant v6.0."""
from __future__ import annotations
from .boolean_guards import confirmed_true
import numpy as np
import pandas as pd


def _rsi(series: pd.Series, n: int) -> pd.Series:
    change = series.diff()
    up = change.clip(lower=0).ewm(alpha=1 / n, min_periods=n, adjust=False).mean()
    dn = (-change.clip(upper=0)).ewm(alpha=1 / n, min_periods=n, adjust=False).mean()
    result = 100 - 100 / (1 + up / dn.replace(0, np.nan))
    result = result.where(~((dn == 0) & up.notna()), 100.0)
    result = result.where(~((up == 0) & dn.notna()), 0.0)
    return result.where(~((up == 0) & (dn == 0)), 50.0)


def advanced_indicators(d: pd.DataFrame) -> pd.DataFrame:
    """Add quant factors to an existing indexed OHLCV frame without future leakage."""
    c, h, l, v = d.close, d.high, d.low, d.volume
    prev = c.shift(1)
    tr = pd.concat([h - l, (h - prev).abs(), (l - prev).abs()], axis=1).max(axis=1)
    atr = tr.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    plus = h.diff().clip(lower=0)
    minus = (-l.diff()).clip(lower=0)
    p_dm = plus.where(plus > minus, 0.0)
    m_dm = minus.where(minus > plus, 0.0)
    smooth = lambda s: s.ewm(alpha=1 / 14, min_periods=14, adjust=False).mean()
    di_plus = 100 * smooth(p_dm) / atr.replace(0, np.nan)
    di_minus = 100 * smooth(m_dm) / atr.replace(0, np.nan)
    dx = 100 * (di_plus - di_minus).abs() / (di_plus + di_minus).replace(0, np.nan)
    d["di_plus14"], d["di_minus14"] = di_plus, di_minus
    d["adx14"] = smooth(dx)

    st_atr = tr.ewm(alpha=1 / 10, min_periods=10, adjust=False).mean().to_numpy()
    hi2 = ((h + l) / 2).to_numpy()
    close = c.to_numpy()
    trend = np.full(len(d), np.nan)
    line = np.full(len(d), np.nan)
    upband, loband = np.nan, np.nan
    prevdir = 1
    for i in range(len(d)):
        if not np.isfinite(st_atr[i]):
            continue
        ub = hi2[i] + 3 * st_atr[i]
        lb = hi2[i] - 3 * st_atr[i]
        if not np.isfinite(upband):
            upband, loband, prevdir = ub, lb, 1
        else:
            upband = min(ub, upband) if close[i - 1] <= upband else ub
            loband = max(lb, loband) if close[i - 1] >= loband else lb
            if prevdir == 1 and close[i] < loband:
                prevdir = -1
            elif prevdir == -1 and close[i] > upband:
                prevdir = 1
        trend[i] = prevdir
        line[i] = loband if prevdir == 1 else upband
    d["st10_dir"] = trend
    d["st10_line"] = line

    chg = c.diff()
    sign = np.sign(chg.fillna(0).to_numpy())
    streak = np.zeros(len(d), dtype=float)
    for i in range(1, len(d)):
        if sign[i] == 0:
            streak[i] = 0
        elif sign[i] == sign[i - 1]:
            streak[i] = streak[i - 1] + sign[i]
        else:
            streak[i] = sign[i]
    one_day = c.pct_change(fill_method=None)
    rank = one_day.rolling(100, min_periods=100).apply(
        lambda a: float(np.count_nonzero(a[:-1] < a[-1]) / 99 * 100), raw=True
    )
    d["crsi"] = (_rsi(c, 3) + _rsi(pd.Series(streak, index=d.index), 2) + rank) / 3

    basis = c.rolling(20).mean()
    std = c.rolling(20).std(ddof=0)
    atr20 = tr.rolling(20).mean()
    d["squeeze_on"] = (basis + 2 * std < basis + 1.5 * atr20) & (basis - 2 * std > basis - 1.5 * atr20)
    d["squeeze_on"] = d["squeeze_on"].where(atr20.notna(), False)
    width = lambda n: (h.rolling(n).max() - l.rolling(n).min()) / c
    w40, w20, w10 = width(40), width(20), width(10)
    d["squeeze_recent"] = d["squeeze_on"].rolling(5, min_periods=1).max() > 0
    d["vcp_proxy"] = (w40 > w20) & (w20 > w10) & (d.atr10 / d.atr50 < 0.9)
    d["vcp_proxy"] = d["vcp_proxy"].where(w40.notna(), False)
    d["vol3_dry"] = v.rolling(3).mean() < (v.rolling(20).mean().shift(1) * 0.75)
    d["vol_dry3"] = d["vol3_dry"]
    # C09: True 3-leg VCP contraction on single-symbol DataFrame (matching features.py)
    leg_d = (h.rolling(15).max() - l.rolling(15).min()) / h.rolling(15).max().replace(0, np.nan)
    leg1_d, leg2_d, leg3_d = leg_d.shift(30), leg_d.shift(15), leg_d
    leg_v = v.rolling(15).mean()
    vol_c = (leg_v < leg_v.shift(15)) & ((leg_v <= leg_v.shift(30)) | d["vol3_dry"])
    hi45 = h.rolling(45, min_periods=30).max()
    d["vcp_confirmed"] = (
        (leg1_d >= 0.06) & (leg1_d <= 0.45)
        & (leg2_d < leg1_d * 0.92)
        & (leg3_d < leg2_d * 0.92)
        & (leg3_d <= 0.12)
        & vol_c
        & (c >= hi45 * 0.90)
    ).fillna(False)
    # C10 / Fix3: O'Neil/Kacher 10-day down-volume max with zero-down-day guard (matching features.py)
    down_v = v.where(c < prev, 0.0)
    maxdown10 = down_v.rolling(10).max().shift(1)
    vol20_prev = v.rolling(20).mean().shift(1)
    eff_hurdle = maxdown10.where(maxdown10 > 0, vol20_prev)
    ema20_s = d["ema20"] if "ema20" in d else c.ewm(span=20, adjust=False).mean()
    pp_exact = ((c > d["open"]) & (c > prev) & (v > eff_hurdle) & (d.close_pos >= 0.50) & (c >= ema20_s * 0.98)).fillna(False)
    d["pocket_pivot"] = pp_exact
    d["pocket_pivot_proxy"] = pp_exact

    typical = (h + l + c) / 3
    # Do not count volume for an invalid OHLC observation in the denominator.
    # Otherwise missing candle prices depress VWAP while retaining their volume.
    good = (np.isfinite(typical) & np.isfinite(l) & np.isfinite(v) & (v > 0))
    valid_volume = v.where(good, 0.0)
    pv = (typical.where(good, 0.0) * valid_volume).cumsum().to_numpy()
    vv = valid_volume.cumsum().to_numpy()
    lows = l.to_numpy()
    avwap = np.full(len(d), np.nan)
    for i in range(len(d)):
        if i < 19:
            continue
        local_lows = lows[i - 19:i + 1]
        if not np.isfinite(local_lows).any():
            continue  # Entire anchor window missing: never raise or invent VWAP
        anchor = i - 19 + int(np.nanargmin(local_lows))
        numerator = pv[i] - (pv[anchor - 1] if anchor > 0 else 0.0)
        denom = vv[i] - (vv[anchor - 1] if anchor > 0 else 0.0)
        if denom > 0:
            avwap[i] = numerator / denom
    d["swinglow_avwap"] = avwap
    d["near_52w_high"] = (d["from_high"] >= -0.10).fillna(False) if "from_high" in d else pd.Series(False, index=d.index)
    d["vol_climax"] = ((d["rvol"] >= 1.5) & (d["close_pos"] >= 0.55) & (c > d["open"])).fillna(False) if "rvol" in d else pd.Series(False, index=d.index)
    return d


def confirmation_mask(d: pd.DataFrame, setup: pd.Series, mode: str = "balanced") -> pd.Series:
    """Research confirmation tier (baseline | balanced | strict)."""
    if mode == "baseline":
        return pd.Series(True, index=d.index)
    is_dip = setup.isin(["PULLBACK", "BOUNCE"])
    # Missing trend flags are not positive confirmations.
    trend_flag = d["sma200_up"].map(confirmed_true).fillna(False)
    dip_ok = trend_flag & (d["close"] > d["sma200"])
    bullish = (d["st10_dir"] > 0) & (d["di_plus14"] > d["di_minus14"])
    if mode == "strict":
        trend_ok = (
            bullish
            & (d["adx14"] >= 22)
            & (d["close"] >= d["swinglow_avwap"])
            & ((setup != "BREAKOUT") | d["vcp_proxy"].map(confirmed_true).fillna(False).shift(1, fill_value=False))
        )
        return np.where(is_dip, dip_ok & ((d["st10_dir"] > 0) | (d["close"] >= d["ema50"])), trend_ok)
    if mode != "balanced":
        raise ValueError("Unknown confirmation mode")
    trend_ok = bullish & (d["adx14"] >= 17) & ((setup != "BREAKOUT") | (d["rvol"] >= 1.5))
    return pd.Series(np.where(is_dip, dip_ok, trend_ok), index=d.index)
