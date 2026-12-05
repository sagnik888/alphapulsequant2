"""Corporate-event / results-date risk (SwingScreener v0.4 + AlphaPulse Quant v6.0).

Indian exchanges have no free, clean forward earnings calendar API, so dates are read from `data/events.csv`
(`symbol,date[,type]` - feed it from NSE corporate-announcements / BSE / Screener exports or the UI Event Manager).
When actionable dates are absent, every lookup returns NaN / no-op.
"""
import hashlib
from io import BytesIO
from pathlib import Path
import numpy as np
import pandas as pd

# The original v7.2.30 package included generated results dates without a type
# marker. Recognize that exact legacy input without rewriting local CSV files.
LEGACY_ESTIMATED_CALENDAR_SHA256 = "c778d8aaa038c16e71fab7a7eec1d2f18dcc367f13a6866c65888ded788cef48"


def _read_calendar(path):
    p = Path(path) if path else None
    if not p:
        return pd.DataFrame()
    try:
        raw = p.read_bytes()
        normalized = raw.removeprefix(b"\xef\xbb\xbf").replace(b"\r\n", b"\n").strip() + b"\n"
        if hashlib.sha256(normalized).hexdigest() == LEGACY_ESTIMATED_CALENDAR_SHA256:
            return pd.DataFrame()
        d = pd.read_csv(BytesIO(raw))
    except (OSError, ValueError, UnicodeError):
        return pd.DataFrame()
    type_column = next((column for column in d if column.strip().lower() == "type"), None)
    if type_column is not None:
        estimated = d[type_column].astype("string").str.strip().str.lower().eq("estimated_results")
        d = d.loc[~estimated.fillna(False)].copy()
    return d


def load_events(path):
    """-> dict NSE_SYMBOL -> sorted DatetimeIndex of event dates."""
    d = _read_calendar(path)
    cols = {c.strip().lower(): c for c in d.columns}
    sc, dc = cols.get("symbol"), cols.get("date")
    if not sc or not dc or d.empty:
        return {}
    d["sym"] = d[sc].astype(str).str.upper().str.strip().str.replace(".NS", "", regex=False)
    # Try ISO YYYY-MM-DD first; only fall back to day-first for Indian DD-MM-YYYY strings so 2026-11-10 is never misread as Oct 11
    dt = pd.to_datetime(d[dc], format="%Y-%m-%d", errors="coerce")
    if dt.isna().any():
        dt = dt.fillna(pd.to_datetime(d[dc], errors="coerce", dayfirst=True))
    d["dt"] = dt.dt.normalize()
    d = d.dropna(subset=["dt"])
    return {s: pd.DatetimeIndex(sorted(g["dt"].unique())) for s, g in d.groupby("sym") if s}


def list_events_records(path):
    """Return list of dicts [{'symbol': ..., 'date': 'YYYY-MM-DD', 'type': ...}] from events.csv for the UI."""
    d = _read_calendar(path)
    if d.empty:
        return []
    cols = {c.strip().lower(): c for c in d.columns}
    sc, dc, tc = cols.get("symbol"), cols.get("date"), cols.get("type")
    if not sc or not dc:
        return []
    d["sym"] = d[sc].astype(str).str.upper().str.strip().str.replace(".NS", "", regex=False)
    dt = pd.to_datetime(d[dc], format="%Y-%m-%d", errors="coerce")
    if dt.isna().any():
        dt = dt.fillna(pd.to_datetime(d[dc], errors="coerce", dayfirst=True))
    d["dt"] = dt.dt.normalize()
    d = d.dropna(subset=["dt"]).sort_values(["dt", "sym"])
    out = []
    for _, r in d.iterrows():
        out.append({
            "symbol": str(r["sym"]),
            "date": r["dt"].strftime("%Y-%m-%d"),
            "type": str(r[tc]).strip() if tc and pd.notna(r.get(tc)) else "results",
        })
    return out


def days_to_event(ev_map, nse, asof):
    """Calendar days from `asof` to the next event for `nse` (>=0), or NaN if none known."""
    dts = ev_map.get(str(nse or "").upper())
    if dts is None or not len(dts):
        return np.nan
    t0 = pd.Timestamp(asof).normalize()
    k = dts.searchsorted(t0)
    return float((dts[k] - t0).days) if k < len(dts) else np.nan


def block_events(E, dates, nse_of_key, ev_map, hold_bars=15):
    """Drop event rows where the symbol has a scheduled event inside [signal_bar, signal_bar + hold_bars]."""
    if E.empty or not ev_map:
        return E
    n = len(dates)
    t0 = dates[E["i"].to_numpy()]
    t1 = dates[np.minimum(E["i"].to_numpy() + hold_bars, n - 1)]
    keep = np.ones(len(E), bool)
    for idx_pos, (k, a, b) in enumerate(zip(E["key"], t0, t1)):
        dts = ev_map.get(nse_of_key.get(k) or k)
        if dts is not None and len(dts):
            j = dts.searchsorted(a.normalize())
            if j < len(dts) and dts[j] <= b.normalize():
                keep[idx_pos] = False
    return E[keep].reset_index(drop=True)
