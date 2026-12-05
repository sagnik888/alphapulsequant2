import numpy as np
import pandas as pd
from .quant import advanced_indicators


def rsi(c, n=14):
    d = c.diff()
    au = d.clip(lower=0).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    ad = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    out = 100 - 100 / (1 + au / ad.where(ad > 0))
    out = out.where(~((ad == 0) & au.notna()), 100.0)
    out = out.where(~((au == 0) & ad.notna()), 0.0)
    return out.where(~((au == 0) & (ad == 0)), 50.0)


def true_range(d):
    pc = d.close.shift(1)
    return pd.concat([d.high - d.low, (d.high - pc).abs(), (d.low - pc).abs()], axis=1).max(axis=1)


def intraday_volume_pace_factor(dt=None):
    """Normalized pace factor for intraday Indian cash equities (09:15 to 15:30 IST)."""
    try:
        from .data import ist_now, market_open
        now_ist = dt or ist_now()
        if not market_open(now_ist):
            return 1.0
        elapsed_min = max(30.0, min(375.0, (now_ist.hour * 60 + now_ist.minute) - (9 * 60 + 15)))
        return float(min(4.0, 375.0 / elapsed_min))
    except Exception:
        return 1.0


def _rs_weighted(c):
    """IBD-style weighted 3/6/12-month return, re-normalised when history is short."""
    R = pd.concat(
        [
            c.pct_change(63, fill_method=None),
            c.pct_change(126, fill_method=None),
            c.pct_change(252, fill_method=None),
        ],
        axis=1,
    )
    W = np.array([0.4, 0.3, 0.3])
    den = (R.notna().to_numpy() * W).sum(axis=1)
    num = np.nansum(R.to_numpy() * W, axis=1)
    return pd.Series(np.where(den > 0, num / np.where(den > 0, den, 1), np.nan), index=c.index)


def add_indicators(df, bench_close=None, completed_bars_only=True):
    """Every column at bar t uses data up to and including t only (no look-ahead)."""
    d = df.copy()
    c, h, l, v = d.close, d.high, d.low, d.volume
    for n in (50, 150, 200):
        d[f"sma{n}"] = c.rolling(n).mean()
    for n in (5, 10, 20, 50):
        d[f"ema{n}"] = c.ewm(span=n, adjust=False).mean()
    d["sma200_up"] = d.sma200 > d.sma200.shift(20)
    d["rsi14"], d["rsi2"] = rsi(c, 14), rsi(c, 2)
    tr = true_range(d)
    d["atr14"] = tr.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    d["atr10"], d["atr50"] = tr.rolling(10).mean(), tr.rolling(50).mean()
    d["atr_pct"] = d.atr14 / c * 100
    d["hi252"] = h.rolling(252, min_periods=150).max()
    d["lo252"] = l.rolling(252, min_periods=150).min()
    d["from_high"], d["above_low"] = c / d.hi252 - 1, c / d.lo252 - 1
    d["vol20"] = v.rolling(20).mean()
    v_for_rvol = v
    if not completed_bars_only and len(d.index):
        try:
            from .data import ist_now, market_open
            now_ist = ist_now()
            if market_open(now_ist) and hasattr(d.index[-1], 'date') and d.index[-1].date() == now_ist.date():
                pace = intraday_volume_pace_factor(now_ist)
                if pace > 1.02:
                    v_for_rvol = v.copy()
                    v_for_rvol.iloc[-1] = v_for_rvol.iloc[-1] * pace
        except Exception:
            pass
    d["rvol"] = v_for_rvol / d.vol20.shift(1)
    d["turnover_cr"] = (c * v / 1e7).rolling(20).median()

    rng = (h - l).replace(0, np.nan)
    pos = (c - l) / rng
    d["close_pos"] = pos
    d["ibs"] = pos
    mfm = ((c - l) - (h - c)) / rng
    vs = v.rolling(20).sum().replace(0, np.nan)
    d["cmf20"] = (mfm.fillna(0) * v).rolling(20).sum() / vs
    obv = (np.sign(c.diff()).fillna(0) * v).cumsum()
    d["obv_slope"] = (obv - obv.shift(20)) / vs
    up, dn = v.where(c > c.shift(1), 0.0), v.where(c < c.shift(1), 0.0)
    d["updown50"] = up.rolling(50).sum() / dn.rolling(50).sum().replace(0, np.nan)
    acc = ((pos >= 0.7) & (d.rvol >= 1.5) & (c > c.shift(1))).astype(float)
    dist = ((pos <= 0.3) & (d.rvol >= 1.5) & (c < c.shift(1))).astype(float)
    d["acc_days"], d["dist_days"] = acc.rolling(20).sum(), dist.rolling(20).sum()

    d["rsw"] = _rs_weighted(c)
    if bench_close is not None:
        b_aligned = bench_close.reindex(d.index).ffill()
        bw = _rs_weighted(b_aligned)
        rp_ratio = c / b_aligned.replace(0, np.nan)
        rp_sma200 = rp_ratio.rolling(200, min_periods=60).mean()
        d["mansfield_rs"] = ((rp_ratio / rp_sma200.replace(0, np.nan)) - 1.0) * 100.0
        d["rsl_new_high"] = rp_ratio >= rp_ratio.rolling(252, min_periods=150).max() * 0.999
    else:
        bw = np.nan
        d["mansfield_rs"] = np.nan
        d["rsl_new_high"] = False
    d["rs_excess"] = d.rsw - bw
    d["swing_hi30"] = h.rolling(30).max()
    d["hi20_prev"] = h.rolling(20).max().shift(1)
    d["low7"] = l.rolling(7).min()
    m20, sd20 = c.rolling(20).mean(), c.rolling(20).std(ddof=0)
    d["bb_pct"] = (c - (m20 - 2 * sd20)) / (4 * sd20).replace(0, np.nan)
    ll14, hh14 = l.rolling(14).min(), h.rolling(14).max()
    d["stoch_k"] = 100 * (c - ll14) / (hh14 - ll14).replace(0, np.nan)
    d["ext_atr"] = (c - d.ema20) / d.atr14
    d["ret5"], d["ret20"] = c.pct_change(5, fill_method=None) * 100, c.pct_change(20, fill_method=None) * 100
    d["max_gap252"] = c.pct_change(fill_method=None).abs().rolling(252, min_periods=60).max()
    d = advanced_indicators(d)
    for feature in ("adx14", "rsi14", "rvol"):
        d[f"{feature}_delta5"] = d[feature] - d[feature].shift(5)
    return d
