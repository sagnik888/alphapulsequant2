"""Overbought / oversold detection (daily swing/positional).

Principle: an oscillator extreme only means something in the context of the trend.
  oversold  + uptrend    -> BUY-THE-DIP        (actionable long, feeds the swing setups)
  oversold  + downtrend  -> FALLING KNIFE      (avoid; do not catch)
  overbought + uptrend   -> EXTENDED           (do not chase; trail stops / book partial)
  overbought + downtrend -> RALLY IN DOWNTREND (fade/short candidate - F&O / intraday only in India)
Scores are 0-100 measures of distance from the 20-day EMA in ATR units.
"""
import numpy as np
import pandas as pd


def _c(x, lo, hi):
    return float(np.clip(x, lo, hi))


def _v(r, k):
    v = r.get(k, np.nan)
    try:
        return np.nan if v is None else float(v)
    except Exception:
        return np.nan


def os_score(r):
    """0-100 oversold using one stretch feature."""
    ext = _v(r, "ext_atr")
    return round(100 * _c((-ext - 1) / 2, 0, 1), 1) if np.isfinite(ext) else 0.0


def ob_score(r):
    """0-100 overbought using one stretch feature."""
    ext = _v(r, "ext_atr")
    return round(100 * _c((ext - 1) / 2, 0, 1), 1) if np.isfinite(ext) else 0.0


def trend_state(r):
    c, s50, s200 = _v(r, "close"), _v(r, "sma50"), _v(r, "sma200")
    if np.isnan(s200):
        return "unknown"
    if c > s200 and s50 > s200:
        return "up"
    if c < s200 and s50 < s200:
        return "down"
    return "mixed"


def classify_extreme(r, min_score=45.0):
    """Returns (label, score, side, note) or None when nothing is stretched."""
    o, b, tr = os_score(r), ob_score(r), trend_state(r)
    capit = (_v(r, "rvol") >= 2.0) and (_v(r, "close_pos") >= 0.5)          # selling climax w/ strong close
    if o >= min_score and o >= b:
        if tr == "up":
            return ("BUY-THE-DIP", o, "OS", "oversold inside an uptrend" + (" + volume climax reversal" if capit else ""))
        if tr == "down":
            return ("FALLING KNIFE", o, "OS", "oversold in a downtrend - avoid" + (" (climax bar, still wait)" if capit else ""))
        return ("OVERSOLD", o, "OS", "oversold, trend mixed - needs confirmation")
    if b >= min_score:
        if tr == "up":
            return ("EXTENDED", b, "OB", "overbought in an uptrend - do not chase; trail stop")
        if tr == "down":
            return ("RALLY IN DOWNTREND", b, "OB", "overbought bounce in a downtrend - short/fade (F&O only)")
        return ("OVERBOUGHT", b, "OB", "overbought, trend mixed")
    return None


def build_extremes(snap, min_score=45.0):
    """snap: DataFrame of last-bar indicator rows (one per liquid stock). Adds label/score/side columns."""
    rows = []
    for r in snap.to_dict("records"):
        res = classify_extreme(r, min_score)
        if res:
            rows.append({**r, "ext_label": res[0], "ext_score": res[1], "ext_side": res[2], "ext_note": res[3],
                         "os_score": os_score(r), "ob_score": ob_score(r)})
    if not rows:
        return pd.DataFrame()
    return pd.DataFrame(rows).sort_values("ext_score", ascending=False)


# ---------------- vectorised versions (DataFrames/Series) used by research.signal_study ----------------
def os_score_v(rsi, rsi2, bb, st, ext):
    return (100 * ((-ext.where(np.isfinite(ext)) - 1) / 2).clip(0, 1)).fillna(0).round(1)


def ob_score_v(rsi, rsi2, bb, st, ext):
    return (100 * ((ext.where(np.isfinite(ext)) - 1) / 2).clip(0, 1)).fillna(0).round(1)


def label_panels(F, min_score=45.0):
    """-> dict label -> bool panel, and trend panels for matched baselines."""
    c = F["close"]
    o = os_score_v(F["rsi14"], F["rsi2"], F["bb_pct"], F["stoch_k"], F["ext_atr"])
    b = ob_score_v(F["rsi14"], F["rsi2"], F["bb_pct"], F["stoch_k"], F["ext_atr"])
    up = (c > F["sma200"]) & (F["sma50"] > F["sma200"])
    dn = (c < F["sma200"]) & (F["sma50"] < F["sma200"])
    os_, ob_ = (o >= min_score) & (o >= b), (b >= min_score) & ~((o >= min_score) & (o >= b))
    L = {"BUY-THE-DIP": os_ & up, "FALLING KNIFE": os_ & dn, "EXTENDED": ob_ & up, "RALLY IN DOWNTREND": ob_ & dn}
    return L, {"up": up, "down": dn}
