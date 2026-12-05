"""Incremental OHLCV store (`float32` panels).
A daily run downloads ~a week of bars per symbol instead of years (~95% less traffic, far fewer 429s).
Self-healing rules:
  * the last SAFETY days are always re-fetched and overwritten (replaces a partial intraday bar with the final one)
  * Yahoo history is dividend/split ADJUSTED; if the overlap no longer matches what we stored (split, bonus, dividend)
    that symbol's full history is re-downloaded - old and new adjustment bases are never mixed
  * expanding lookback `years` (e.g. from 1.6y scan to 5.0y backtest) automatically bypasses the intraday TTL cache
    and downloads the deeper history
  * a fetch that returns < 50% coverage never overwrites a good store
"""
import os, time, pickle, datetime as dt
from pathlib import Path
import numpy as np
import pandas as pd
from .data import log, ist_now, COLS, check_job_cancelled

SAFETY = 6
MISMATCH = 0.003            # 0.3% change on an overlapping close => adjustment event


class Store:
    def __init__(self, cfg, tag):
        self.cfg, self.tag = cfg, tag
        self.path = Path(cfg.cache_dir) / f"store_{tag}.pkl"
        self.data, self.meta = {}, {}
        if self.path.exists():
            try:
                x = pickle.loads(self.path.read_bytes())
                self.data, self.meta = x["data"], x.get("meta", {})
            except Exception:
                log("store unreadable - starting fresh")
        else:
            # Inherit from existing base store (e.g. store_yahoo.pkl) if present
            is_idx = "-idx" in tag
            candidates = [
                p for p in Path(cfg.cache_dir).glob("store_*.pkl")
                if p != self.path and p.is_file() and (("-idx" in p.stem) == is_idx)
            ]
            candidates.sort(key=lambda p: p.stat().st_size, reverse=True)
            for candidate in candidates:
                try:
                    x = pickle.loads(candidate.read_bytes())
                    self.data, self.meta = dict(x.get("data", {})), dict(x.get("meta", {}))
                    if self.data:
                        break
                except Exception:
                    pass

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_bytes(pickle.dumps({"data": self.data, "meta": self.meta}, protocol=4))
        os.replace(tmp, self.path)

    @staticmethod
    def _slim(d):
        return d[COLS].astype("float32")

    def last_dates(self):
        return {k: d.index[-1] for k, d in self.data.items() if len(d)}

    def _merge(self, old, new):
        """Replace returned sessions and preserve unreturned bars; flag mismatched adjustments."""
        ov = old.index.intersection(new.index)
        if len(ov) >= 3:
            a, b = old.loc[ov, "close"].astype(float), new.loc[ov, "close"].astype(float)
            if ((a / b - 1).abs() > MISMATCH).any():
                return None
        return pd.concat([old.loc[~old.index.isin(new.index)], self._slim(new)]).sort_index()

    def sync(self, instruments, chain, years, force_full=False, min_gap_min=0, bench_keys=(), expected_session=None):
        """Bring the store up to date. instruments: Instrument list. Returns coverage dict."""
        check_job_cancelled()
        now = ist_now()
        today = now.date()
        full_start = (today - dt.timedelta(days=int(years * 365))).isoformat()
        end = (today + dt.timedelta(days=1)).isoformat()
        last = self.last_dates()
        now_ts = time.time()
        unresolved = self.meta.get("unresolved", {}).copy()
        unresolved_ttl = 86400.0

        # Check if requested window `years` is deeper than previously stored history
        need_full = [
            i for i in instruments
            if force_full or (
                i.key not in last and (now_ts - float(unresolved.get(i.key, 0) or 0) > unresolved_ttl)
            )
        ]
        short = [
            i for i in instruments
            if i.key in self.data and len(self.data[i.key])
            and (self.data[i.key].index[0] - pd.Timestamp(full_start)).days > 60
            and not self.meta.get("listed_" + i.key)
        ]
        if short and (len(short) > 0.3 * max(len(instruments), 1) or years > float(self.meta.get("max_years") or 0) + 0.1):
            need_full = list({i.key: i for i in need_full + short}.values())

        # Only use the TTL cache shortcut if we don't need full downloads for missing/expanded-window symbols
        requested_cached = {i.key for i in instruments if i.key in last}
        if (
            not force_full
            and not need_full
            and min_gap_min
            and self.meta.get("synced_at")
            and (now_ts - self.meta["synced_at"]) / 60 < min_gap_min
            and requested_cached
            and requested_cached.issubset(self.meta.get("synced_keys", ()))
            and (expected_session is None or all(last[k].date() == expected_session for k in requested_cached))
        ):
            log(f"store fresh ({(time.time() - self.meta['synced_at']) / 60:.0f} min old) - no download")
            return {"mode": "cached", "updated": 0, "full": 0, "coverage": len(self.data)}

        full_keys = {i.key for i in need_full}
        inc = [i for i in instruments if i.key not in full_keys and i.key in last]
        n_full = n_inc = n_adj = 0
        refreshed = set()
        if need_full:
            log(f"store: full download for {len(need_full)} symbols (window {years}y)")
            part = chain.fetch(need_full, full_start, end)
            check_job_cancelled()
            for k, d in part.items():
                if k in last and d.index[-1] < last[k]:
                    continue
                self.data[k] = self._slim(d)
                refreshed.add(k)
                unresolved.pop(k, None)
                # If a full download starts >60 days after full_start, record its IPO/listing bound so we don't re-fetch endlessly
                if len(d) and (d.index[0] - pd.Timestamp(full_start)).days > 60:
                    self.meta["listed_" + k] = str(d.index[0].date())
            for i in need_full:
                if i.key not in part:
                    unresolved[i.key] = now_ts
            n_full = len(refreshed)
        if inc:
            recent_dates = [last[i.key] for i in inc if i.key in last and (today - last[i.key].date()).days <= 30]
            ref = min(recent_dates) if recent_dates else min((last[i.key] for i in inc if i.key in last), default=None)
            if ref is not None:
                start_dt = max(ref - pd.Timedelta(days=SAFETY + 3), pd.Timestamp(today - dt.timedelta(days=25)))
                start = start_dt.date().isoformat()
                log(f"store: incremental from {start} for {len(inc)} symbols")
                part = chain.fetch(inc, start, end)
                check_job_cancelled()
                redo = []
                for k, d in part.items():
                    merged = self._merge(self.data[k], d) if k in self.data else self._slim(d)
                    if merged is None:
                        redo.append(k)
                    else:
                        self.data[k] = merged
                        n_inc += 1
                        if d.index[-1] >= last[k]:
                            refreshed.add(k)
                if redo:
                    log(f"store: {len(redo)} symbols had split/dividend adjustments - re-downloading their full history")
                    by = {i.key: i for i in inc}
                    full = chain.fetch([by[k] for k in redo], full_start, end)
                    check_job_cancelled()
                    for k, d in full.items():
                        if d.index[-1] < last[k]:
                            continue
                        self.data[k] = self._slim(d)
                        refreshed.add(k)
                        n_adj += 1
        got = sum(1 for i in instruments if i.key in self.data)
        if got < self.cfg.cache_min_coverage * len(instruments) and len(instruments) >= 20:
            log("store: coverage too low - NOT saving (keeps the previous good store)")
            return {"mode": "failed", "updated": 0, "full": 0, "coverage": got}
        check_job_cancelled()
        metadata_changed = unresolved != self.meta.get("unresolved", {})
        self.meta["unresolved"] = unresolved
        updated = n_inc + n_full + n_adj
        if refreshed:
            prev_max_y = float(self.meta.get("max_years") or 0.0)
            self.meta.update({
                "synced_at": time.time(),
                "synced_iso": now.isoformat(timespec="minutes"),
                "synced_keys": sorted(refreshed),
                "max_years": max(prev_max_y, float(years)),
            })
        if updated or metadata_changed:
            self.save()
        mode = ("full" if need_full else "incremental") if refreshed else ("retained" if got else "failed")
        return {"mode": mode, "updated": n_inc, "full": n_full, "adjusted": n_adj, "coverage": got}

    def frames(self, instruments, years):
        cut = pd.Timestamp(ist_now().date() - dt.timedelta(days=int(years * 365)))
        return {i.key: self.data[i.key][self.data[i.key].index >= cut].astype(float)
                for i in instruments if i.key in self.data and len(self.data[i.key])}
