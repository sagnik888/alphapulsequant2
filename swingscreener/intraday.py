"""Intraday overbought/oversold on 15m bars (completed bars only) + Intraday 15m Edge Study."""
import numpy as np
import pandas as pd
from .features import rsi, sma
from .data import IST
from .sessions import special_session_info


def _drop_open_bar(d, now, minutes=15):
    return d.loc[d.index + pd.Timedelta(minutes=minutes) <= now] if now is not None else d


def _local_clock(now=None):
    clock = pd.Timestamp.now(tz=IST) if now is None else pd.Timestamp(now)
    return clock.tz_convert(IST).tz_localize(None) if clock.tzinfo is not None else clock


def analyze(d, now=None, minutes=15, require_current_session=False):
    """d: intraday OHLCV (naive IST index). Returns dict or None."""
    if d is None or len(d) < 60:
        return None
    if not d.index.is_monotonic_increasing or d.index.has_duplicates:
        return None
    now_ref = _local_clock(now)
    interval = pd.Timedelta(minutes=minutes)
    d = _drop_open_bar(d, now_ref, minutes)
    if len(d) < 60:
        return None
    last = d.index[-1]
    current = last.date() == now_ref.date() and now_ref - (last + interval) < interval
    if require_current_session and not current:
        return None
    day = d.index.normalize()
    last_day = day[-1]
    t = d[day == last_day]
    prev = d[day < last_day]
    if len(t) < 4 or prev.empty:
        return None
    c, h, l, v = d.close, d.high, d.low, d.volume
    r14 = rsi(c, 14)
    tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
    atr = tr.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    m20, s20 = c.rolling(20).mean(), c.rolling(20).std(ddof=0)
    bb = (c - (m20 - 2 * s20)) / (4 * s20).replace(0, np.nan)

    tp = (t.high + t.low + t.close) / 3
    vwap = (tp * t.volume).cumsum() / t.volume.cumsum().replace(0, np.nan)
    px, vw, a = float(t.close.iloc[-1]), float(vwap.iloc[-1]), float(atr.iloc[-1])
    prev_close = float(prev.close.iloc[-1])

    orh, orl = float(t.high.iloc[:2].max()), float(t.low.iloc[:2].min())
    special = special_session_info(last.date())
    opening = pd.Timestamp.combine(last.date(), special[0]) if special else last_day + pd.Timedelta(hours=9, minutes=15)
    complete_prefix = t.index.equals(pd.date_range(opening, last, freq=interval))
    orb = ("UP" if px > orh else "DOWN" if px < orl else "INSIDE") if complete_prefix else "UNAVAILABLE"

    n = len(t)
    cum_today = float(t.volume.sum())
    hist = []
    if complete_prefix:
        slots = t.index - last_day
        for prior_day, prior in prev.groupby(prev.index.normalize()):
            matched = prior.volume.reindex(prior_day + slots)
            if matched.notna().all():
                hist.append(float(matched.sum()))
    normal_volume = np.median(hist) if hist else 0
    rvol_t = cum_today / normal_volume if normal_volume > 0 else np.nan

    return {"price": round(px, 2), "chg_pct": round((px / prev_close - 1) * 100, 2),
            "rsi15": round(float(r14.iloc[-1]), 1), "vwap": round(vw, 2),
            "vwap_atr": round((px - vw) / a, 2) if a > 0 else np.nan,
            "bb15": round(float(bb.iloc[-1]), 2) if pd.notna(bb.iloc[-1]) else np.nan,
            "orb": orb, "rvol_t": round(rvol_t, 2) if pd.notna(rvol_t) else np.nan,
            "atr": round(a, 4), "orb_high": orh if complete_prefix else None,
            "orb_low": orl if complete_prefix else None, "complete_session_prefix": complete_prefix,
            "reversal_up": bool(px > float(t.high.iloc[-2])),
            "reversal_down": bool(px < float(t.low.iloc[-2])),
            "prior_close": prev_close,
            "bar_status": "CURRENT_COMPLETED" if current else "HISTORICAL",
            "day_high": round(float(t.high.max()), 2), "day_low": round(float(t.low.min()), 2),
            "bar_time": str(d.index[-1].time())[:5],
            "session_date_ist": d.index[-1].strftime("%Y-%m-%d"),
            "bar_start_utc": d.index[-1].tz_localize(IST).tz_convert("UTC").isoformat(),
            "bar_end_utc": (d.index[-1] + pd.Timedelta(minutes=minutes)).tz_localize(IST).tz_convert("UTC").isoformat(),
            "bars_today": n}


def label(a, daily_trend="unknown", rsi_os=30.0, rsi_ob=70.0):
    """Return (label, score 0-100, side, note) or None."""
    if not a:
        return None
    va = a["vwap_atr"]
    vol = a["rvol_t"] if pd.notna(a["rvol_t"]) else 1.0
    if va <= -2.0:
        sc = 50 + 50 * _s((-va - 2.0) / 3.0)
        if daily_trend == "up":
            return ("INTRADAY DIP-BUY", round(sc, 1), "OS", "oversold vs VWAP in a daily uptrend; wait for 15m reversal bar")
        if daily_trend == "down":
            return ("INTRADAY FALLING KNIFE", round(sc, 1), "OS", "oversold in a daily downtrend - do not catch")
        return ("INTRADAY OVERSOLD", round(sc, 1), "OS", "oversold, daily trend mixed")
    if va >= 2.0:
        sc = 50 + 50 * _s((va - 2.0) / 3.0)
        if daily_trend == "down":
            return ("INTRADAY FADE-SHORT", round(sc, 1), "OB", "bearish cash-equity research context, NOT an instruction or simulated short order")
        if daily_trend == "up":
            return ("INTRADAY EXTENDED", round(sc, 1), "OB", "stretched in an uptrend - do not chase; book/trail")
        return ("INTRADAY OVERBOUGHT", round(sc, 1), "OB", "overbought, daily trend mixed")
    if a["orb"] == "UP" and va > 0 and vol >= 1.5 and daily_trend != "down":
        return ("ORB MOMENTUM LONG", round(min(100, 40 + 20 * (vol - 1.5) + 10 * max(va, 0)), 1), "MOM",
                "opening-range breakout above VWAP on heavy volume")
    if a["orb"] == "DOWN" and va < 0 and vol >= 1.5 and daily_trend != "up":
        return ("ORB MOMENTUM SHORT", round(min(100, 40 + 20 * (vol - 1.5) + 10 * max(-va, 0)), 1), "MOM",
                "opening-range breakdown below VWAP: bearish cash-equity watch, not a paper short order")
    return None


def _s(x):
    return float(np.clip(x, 0, 1))


def scan_intraday(chain, instruments, trend_map, cfg, now=None, pre_fetched=None, include_active_fallback=False,
                  require_current_session=False):
    """instruments: most-liquid first. trend_map: key -> 'up'|'down'|'mixed' from the daily snapshot."""
    raw = pre_fetched if pre_fetched is not None else chain.fetch_intraday(instruments, cfg.intraday_interval, "5d")
    rows = []
    for key, d in raw.items():
        a = analyze(d, now, require_current_session=require_current_session)
        if not a:
            continue
        tr_dir = trend_map.get(key, "unknown")
        lab = label(a, tr_dir, cfg.intraday_rsi_os, cfg.intraday_rsi_ob)
        if lab:
            rows.append({"key": key, **a, "label": lab[0], "score": lab[1], "side": lab[2], "note": lab[3],
                         "daily_trend": tr_dir})
        elif include_active_fallback:
            rows.append({"key": key, **a, "label": "15m VWAP MONITOR", "score": 0,
                         "side": "NEUTRAL", "note": "No setup matched", "daily_trend": tr_dir})
    df = pd.DataFrame(rows)
    return (df.sort_values(["score", "key"], ascending=[False, True]) if len(df) else df), {"fetched": len(raw), "asked": len(instruments)}


def _series_features(d, minutes=15):
    c, h, l, v = d.close, d.high, d.low, d.volume
    day = d.index.normalize()
    r14 = rsi(c, 14)
    tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
    atr = tr.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    tp = (h + l + c) / 3
    vwap = (tp * v).groupby(day).cumsum() / v.groupby(day).cumsum().replace(0, np.nan)
    m20, s20 = c.rolling(20).mean(), c.rolling(20).std(ddof=0)
    bb = (c - (m20 - 2 * s20)) / (4 * s20).replace(0, np.nan)
    return pd.DataFrame({"day": day, "rsi": r14, "va": (c - vwap) / atr, "bb": bb, "pos": d.groupby(day).cumcount(), "o": d.open, "c": c}, index=d.index)


def next_open_same_session_returns(f, horizons=(2, 4, 8)):
    """A completed-bar signal at t can first be executed at the OPEN of bar t+1.

    For h>=1 the exit is the CLOSE of bar t+h, with both entry and exit
    restricted to the signal's actual exchange session. Missing entry/exit
    observations result in NA, never a carried-forward or synthetic fill.
    This research diagnostic is NOT broker execution or an execution-cost model.
    """
    if not f.index.is_monotonic_increasing or f.index.has_duplicates:
        raise ValueError("Intraday research bars must be strictly chronological and unique")
    day = f["day"]
    entry = f.groupby(day, sort=False)["o"].shift(-1)
    entry = entry.where(np.isfinite(entry) & (entry > 0))
    times = pd.Series(f.index, index=f.index)
    gap = times.groupby(day, sort=False).shift(-1).sub(times).ne(pd.Timedelta(minutes=15))
    results = {}
    for h in horizons:
        contiguous = ~gap
        for offset in range(1, h):
            contiguous &= ~gap.groupby(day, sort=False).shift(-offset, fill_value=True)
        results[h] = (f["c"].groupby(day, sort=False).shift(-h) / entry - 1).where(contiguous)
    return results


def prior_session_trend(bars):
    """Use completed regular sessions strictly before each signal's session."""
    days = bars.index.normalize()
    closes = bars.close.groupby(days).last()
    first = bars.index.to_series().groupby(days).first()
    last = bars.index.to_series().groupby(days).last()
    count = bars.close.groupby(days).count()
    full = (count == 25) & (first - first.index == pd.Timedelta(hours=9, minutes=15)) & (
        last - last.index == pd.Timedelta(hours=15, minutes=15))
    closes = closes[full]
    fast, slow = sma(closes, 20), sma(closes, 50)
    trend = pd.Series(np.select([(closes > slow) & (fast > slow), (closes < slow) & (fast < slow)],
                                ["up", "down"], default="mixed"), index=closes.index).where(slow.notna(), "unknown")
    return trend.reindex(days - pd.Timedelta(days=1), method="ffill",
                         tolerance=pd.Timedelta(days=4)).fillna("unknown").to_numpy()


def study(raw, trend_map, horizons=(2, 4, 8), rsi_os=30.0, rsi_ob=70.0, min_events=40,
          asof=None, interval_minutes=15):
    """Next-open to future-close, same-session returns; no fill on the signal bar.
    Diagnostic date-clustered t statistics are NOT OOS or multiple-test corrected."""
    parts = []
    for key, d in raw.items():
        if d is None or len(d) < 120:
            continue
        # A live feed can include the current unfinished candle; it is never
        # a realized close and must not become the exit of a historical label.
        if asof is not None:
            clock = pd.Timestamp(asof)
            if clock.tzinfo is not None:
                clock = clock.tz_convert(IST).tz_localize(None)
            d = _drop_open_bar(d, clock, interval_minutes)
        if len(d) < 120 or not d.index.is_monotonic_increasing or d.index.has_duplicates:
            continue
        f = _series_features(d)
        returns = next_open_same_session_returns(f, horizons)
        for hh, series in returns.items():
            f[f"f{hh}"] = series
        f["trend"] = prior_session_trend(d)
        parts.append(f[f.pos >= 4])
    if not parts:
        return pd.DataFrame()
    A = pd.concat(parts)
    os_hit, ob_hit = A.va <= -2, A.va >= 2
    groups = {"INTRADAY DIP-BUY": (os_hit, "up", 1), "INTRADAY FALLING KNIFE": (os_hit, "down", 1),
              "INTRADAY EXTENDED": (ob_hit, "up", 1), "INTRADAY FADE-SHORT": (ob_hit, "down", -1)}
    rows = []
    for name, (m, tr_, sign) in groups.items():
        sel, base = m & (A.trend == tr_), (A.trend == tr_)
        for hh in horizons:
            x = A.loc[sel, f"f{hh}"].dropna() * sign
            b = (A.loc[base, f"f{hh}"].dropna() * sign)
            if len(x) < min_events:
                continue
            ex = (A.loc[sel].assign(r=A.loc[sel, f"f{hh}"] * sign).groupby("day")["r"].mean()
                  - (A.loc[base].assign(r=A.loc[base, f"f{hh}"] * sign).groupby("day")["r"].mean())).dropna()
            t = float(ex.mean() / (ex.std(ddof=1) / np.sqrt(len(ex)))) if len(ex) > 5 and ex.std(ddof=1) > 0 else np.nan
            rows.append({"label": name, "bars": hh, "n": int(len(x)), "mean_pct": round(100 * x.mean(), 3), "hit_pct": round(100 * (x > 0).mean(), 1),
                         "baseline_pct": round(100 * b.mean(), 3), "excess_pct": round(100 * ex.mean(), 3), "t_clustered": round(t, 2),
                         "note": "Research only; next-bar open, same-session close; short-side sign flipped" if sign < 0 else
                        "Research only; next-bar open, same-session close; no execution costs",
                "entry_convention": "NEXT_OBSERVED_BAR_OPEN_SAME_SESSION",
                "exit_convention": "CLOSE_OF_SIGNAL_PLUS_H_BARS_SAME_SESSION",
                "validation": "IN_SAMPLE_UNADJUSTED_DATE_CLUSTERED_DIAGNOSTIC_NOT_CALIBRATED"})
    return pd.DataFrame(rows)
