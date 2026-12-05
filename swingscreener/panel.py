"""Wide (dates x symbols) price panels. Every indicator, setup and score in v6.0 is computed on these panels, so the
live scanner and the backtester run the *same* vectorised code (and a 2,139-stock scan takes seconds, not minutes)."""
import numpy as np
import pandas as pd

FIELDS = ("open", "high", "low", "close", "volume")


def _block(df):
    """pd.concat(axis=1) leaves one internal block PER COLUMN, which makes every later op ~5-10x slower.
    Re-materialise as a single contiguous 2-D float block."""
    return pd.DataFrame(np.ascontiguousarray(df.to_numpy(dtype=float)), index=df.index, columns=df.columns)


def build_panel(data, calendar=None, max_ffill=3):
    """data: {key: OHLCV DataFrame}. Returns dict of wide frames plus 'traded' (True where the symbol really printed
    a bar that day). Gaps of <= max_ffill days are bridged (flat bar, zero volume) so rolling windows don't go NaN
    because of one missing Yahoo row; longer gaps stay NaN."""
    keys = list(data)
    if not keys:
        raise ValueError("no price data")
    idx = pd.DatetimeIndex(calendar) if calendar is not None and len(calendar) else \
        pd.DatetimeIndex(sorted(set().union(*[d.index for d in data.values()])))
    P = {f: _block(pd.concat({k: data[k][f] for k in keys}, axis=1).reindex(idx)) for f in FIELDS}
    traded = _block(P["close"].notna().astype(float)).astype(bool)
    c = P["close"].ffill(limit=max_ffill)
    P["open"], P["high"], P["low"] = (_block(P[f].where(P[f].notna(), c)) for f in ("open", "high", "low"))
    P["close"] = _block(c)
    v_raw = P["volume"].where(traded, 0.0).where(c.notna())
    # A carried-forward close is permitted only for valuation/rolling-window continuity.
    # NEVER replay a previous session's volume as today's observed trading activity:
    # that can falsely satisfy RVOL and setup-volume gates on a missing latest bar.
    P["volume"] = _block(v_raw)
    P["traded"] = traded
    return P


def bench_series(bench, idx):
    if bench is None or len(bench) == 0:
        return None
    return bench["close"].reindex(idx)


def subset(P, i0, i1):
    """Row slice [i0:i1) of every panel (used by the no-look-ahead tests)."""
    return {k: v.iloc[i0:i1] for k, v in P.items()}
