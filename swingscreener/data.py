"""Real-Only Price Providers & Smart Market-Hours Router for AlphaPulse Quant v6.0.

STRICT POLICY:
  - ZERO synthetic / fake / RNG data generation in production or runtime pipelines.
  - During LIVE market hours (09:15-16:00 IST Mon-Fri), if Broker API credentials
    (Upstox V3 or Angel One SmartAPI) are configured, Broker API is automatically
    used as the primary source with Yahoo Finance API as fallback.
  - During OFF-MARKET hours (or when broker credentials are not configured / fail),
    Yahoo Finance API (multi-ticker batch + direct v8 HTTP chart client) is used.
  - All outbound API calls are paced at 90-95% (default 92.5%) of each provider's
    maximum rate limit via `TokenBucketLimiter` with adaptive chunk-halving and backoff.
"""
from __future__ import annotations
import datetime as dt
import os
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from contextvars import ContextVar, copy_context
from threading import Lock
import numpy as np
import pandas as pd
from .ratelimit import get_limiter, clamp_utilization

COLS = ["open", "high", "low", "close", "volume"]
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


def ist_now() -> dt.datetime:
    return dt.datetime.now(IST)


# Official NSE / BSE Equity & Derivatives Trading Holidays (2025 - 2026)

_CANCEL_CHECKER = None
_JOB_CANCEL_CHECKER = ContextVar("market_data_cancel_checker", default=None)
_YAHOO_DOWNLOAD_LOCK = Lock()


@contextmanager
def market_data_job(cancel_check):
    token = _JOB_CANCEL_CHECKER.set(cancel_check)
    try:
        yield
    finally:
        _JOB_CANCEL_CHECKER.reset(token)

def set_cancel_checker(fn):
    """Register a callable fn() -> bool that returns True if any active job is cancelled."""
    global _CANCEL_CHECKER
    _CANCEL_CHECKER = fn

def is_job_cancelled() -> bool:
    check = _JOB_CANCEL_CHECKER.get() or _CANCEL_CHECKER
    if check is not None:
        try:
            return bool(check())
        except Exception:
            return False
    return False


class MarketDataCancelled(RuntimeError):
    """The operator cancelled the active market data job."""


def check_job_cancelled():
    if is_job_cancelled():
        raise MarketDataCancelled("Market data job cancelled")


from .sessions import NSE_CASH_HOLIDAYS_2026, is_regular_session, last_completed_daily_session

NSE_HOLIDAYS: set[str] = {
    # 2025 NSE Holidays
    "2025-02-26", "2025-03-14", "2025-03-31", "2025-04-10", "2025-04-14",
    "2025-04-18", "2025-05-01", "2025-08-15", "2025-08-27", "2025-10-02",
    "2025-10-21", "2025-10-22", "2025-11-05", "2025-12-25",
    # 2026 Official NSE Cash Holidays (cross-checked against NSE circular + sessions.py)
    *(d.isoformat() for d in NSE_CASH_HOLIDAYS_2026),
    "2026-02-17", "2026-03-20", "2026-05-27", "2026-08-15", "2026-11-09",
}


def is_trading_day(d: dt.date | dt.datetime | None = None) -> bool:
    """Return True if date `d` is an NSE trading weekday and not an exchange holiday."""
    now_d = (d.date() if isinstance(d, dt.datetime) else d) or ist_now().date()
    if now_d.year == 2026:
        return is_regular_session(now_d)
    return now_d.weekday() < 5 and now_d.isoformat() not in NSE_HOLIDAYS


def market_phase(now: dt.datetime | None = None) -> str:
    """Return granular NSE session phase: HOLIDAY, WEEKEND, PRE_OPEN, CONTINUOUS, POST_CLOSE, or CLOSED."""
    n = now or ist_now()
    if not is_trading_day(n) and n.weekday() < 5:
        return "HOLIDAY"
    if n.weekday() >= 5:
        return "WEEKEND"
    t = n.time()
    if dt.time(9, 0) <= t < dt.time(9, 15):
        return "PRE_OPEN"
    if dt.time(9, 15) <= t < dt.time(15, 30):
        return "CONTINUOUS"
    if dt.time(15, 30) <= t < dt.time(16, 0):
        return "POST_CLOSE"
    return "CLOSED"


def market_open(now: dt.datetime | None = None, strict_cash_session: bool = True) -> bool:
    """NSE cash session 09:15-15:30 IST (plus 15:30-16:00 finalization unless strict_cash_session=True).
    Returns False on weekends and official NSE holidays (e.g. 2026-01-26 Republic Day)."""
    n = now or ist_now()
    if not is_trading_day(n):
        return False
    # Post-close finalization is distinct from exchange continuous trading.
    # Keep old argument for API compatibility; never return tradable after 15:30.
    end_t = dt.time(15, 30)
    return dt.time(9, 15) <= n.time() < end_t


def _angel_env_credentials() -> dict[str, str]:
    e = os.environ
    def _pick(*names: str) -> str:
        for n in names:
            v = e.get(n, "").strip()
            if v:
                return v
        return ""
    return {
        "api_key": _pick("ANGEL_API_KEY", "ANGELONE_API_KEY"),
        "client_id": _pick("ANGEL_CLIENT_ID", "ANGELONE_CLIENT_ID"),
        "pin": _pick("ANGEL_PIN", "ANGELONE_PIN", "ANGEL_PASSWORD", "ANGELONE_PASSWORD"),
        "totp": _pick("ANGEL_TOTP_SECRET", "ANGELONE_TOTP_SECRET", "ANGEL_TOTP_KEY", "ANGELONE_TOTP_KEY"),
    }


def broker_credentials_status() -> dict[str, bool]:
    e = os.environ
    upstox_ok = bool(e.get("UPSTOX_ACCESS_TOKEN", "").strip())
    ac = _angel_env_credentials()
    angel_ok = all(bool(ac[k]) for k in ("api_key", "client_id", "pin", "totp"))
    return {"upstox": upstox_ok, "angelone": angel_ok, "any_broker": upstox_ok or angel_ok}


def resolve_provider_names(cfg, now: dt.datetime | None = None) -> tuple[str, ...]:
    """Resolve provider chain:
      - Never allows 'synthetic' or 'demo'.
      - If 'auto' or 'smart': routes to configured Broker API(s) first during live market hours
        with 'yahoo' as fallback, and routes to 'yahoo' (or broker->yahoo if explicitly requested)
        during off-market hours.
    """
    raw = tuple(getattr(cfg, "providers", ("auto",)) or ("auto",))
    for p in raw:
        if str(p).lower() in ("synthetic", "demo", "fake", "mock"):
            raise ValueError("Synthetic data is strictly forbidden in AlphaPulse Quant v6.0. Use real Broker API or Yahoo Finance API.")

    creds = broker_credentials_status()
    is_live = market_open(now)

    if raw == ("auto",) or "auto" in raw or "smart" in raw:
        chain = []
        if is_live:
            if creds["upstox"]:
                chain.append("upstox")
            if creds["angelone"]:
                chain.append("angelone")
        chain.append("yahoo")
        return tuple(dict.fromkeys(chain))

    # Explicit chain requested by user (e.g. ("upstox", "yahoo") or ("upstox", "angelone", "yahoo"))
    valid = []
    for p in raw:
        pl = str(p).lower().strip()
        if pl in ("upstox", "angelone", "yahoo"):
            valid.append(pl)
        elif pl in ("angel",):
            valid.append("angelone")
        elif pl in ("both", "broker_chain"):
            valid.extend(["upstox", "angelone", "yahoo"])
        else:
            raise ValueError(f"Unsupported provider '{p}'. Allowed: auto, yahoo, upstox, angelone, broker_chain.")
    if "yahoo" not in valid:
        valid.append("yahoo")  # Always guarantee Yahoo Finance fallback
    return tuple(dict.fromkeys(valid))


def trim_incomplete(df: pd.DataFrame | None, now: dt.datetime | None = None) -> pd.DataFrame | None:
    """Drop today's unfinished daily bar while NSE is open so partial-day volume/range doesn't distort signals."""
    if df is None or len(df) == 0:
        return df
    n = now or ist_now()
    if market_open(n) and df.index[-1].date() == n.date():
        return df.iloc[:-1]
    return df


def log(*a):
    print("[data]", *a, flush=True)


def _norm(df: pd.DataFrame | None) -> pd.DataFrame:
    """Normalize daily OHLCV frame, converting timezone-aware timestamps to IST before dropping tz."""
    if df is None or len(df) == 0:
        return pd.DataFrame(columns=COLS)
    d = df.copy()
    d.columns = [str(c).lower() for c in d.columns]
    if not set(COLS) <= set(d.columns):
        return pd.DataFrame(columns=COLS)
    d = d[COLS].apply(pd.to_numeric, errors="coerce").dropna(subset=["open", "high", "low", "close"])
    d = d[(d.open > 0) & (d.close > 0) & (d.high >= d.low - 1e-4)
          & (d.high >= d[["open", "close"]].max(axis=1) - 1e-4)
          & (d.low <= d[["open", "close"]].min(axis=1) + 1e-4)]
    idx = pd.to_datetime(d.index)
    if getattr(idx, "tz", None) is not None:
        idx = idx.tz_convert(IST).tz_localize(None)
    d.index = idx.normalize()
    d = d[~d.index.duplicated(keep="last")].sort_index()
    d["volume"] = d["volume"].fillna(0)
    return d


def _norm_intra(df: pd.DataFrame | None) -> pd.DataFrame:
    """Normalize intraday OHLCV frame, keeping timestamp in naive IST."""
    if df is None or len(df) == 0:
        return pd.DataFrame(columns=COLS)
    d = df.copy()
    d.columns = [str(c).lower() for c in d.columns]
    if not set(COLS) <= set(d.columns):
        return pd.DataFrame(columns=COLS)
    d = d[COLS].apply(pd.to_numeric, errors="coerce").dropna(subset=["open", "high", "low", "close"])
    d = d[(d.open > 0) & (d.close > 0) & (d.high >= d.low - 1e-4)
          & (d.high >= d[["open", "close"]].max(axis=1) - 1e-4)
          & (d.low <= d[["open", "close"]].min(axis=1) + 1e-4)]
    idx = pd.to_datetime(d.index)
    if getattr(idx, "tz", None) is not None:
        idx = idx.tz_convert(IST).tz_localize(None)
    d.index = idx
    d["volume"] = d["volume"].fillna(0)
    return d[~d.index.duplicated(keep="last")].sort_index()


class YahooProvider:
    """Dual-engine Yahoo Finance provider:
      1. Multi-ticker batch download via `yfinance` (when installed) with adaptive chunk-halving on 429s.
      2. Direct Yahoo Finance v8 HTTP Chart API (`query1`/`query2.finance.yahoo.com/v8/finance/chart`)
         fallback paced by `TokenBucketLimiter` at 92.5% utilization so real data works even without `yfinance`.
    """
    name = "yahoo"
    HOSTS = ("https://query1.finance.yahoo.com", "https://query2.finance.yahoo.com")
    HDR = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/122.0.0.0 Safari/537.36",
        "Accept": "application/json,text/plain,*/*",
    }

    def __init__(self, cfg):
        self.cfg = cfg
        util = clamp_utilization(getattr(cfg, "api_utilization", 0.925))
        self.batch_limiter = get_limiter("yahoo_batch", util)
        self.v8_limiter = get_limiter("yahoo_v8", util)
        self._host_idx = 0
        self._unindexed = set()

    def _download_v8_single(self, ticker: str, start: str | None = None, end: str | None = None,
                            interval: str = "1d", period: str | None = None,
                            market_session_date: bool = False) -> pd.DataFrame:
        """Fetch OHLCV directly from Yahoo Finance v8 chart JSON endpoint.

        Macro factors can preserve their native exchange session date; converting
        a US evening close to IST would otherwise relabel it as the *next* date.
        """
        import requests
        self.v8_limiter.acquire(cancel_check=check_job_cancelled)
        # Independently try query1 and query2. The old implementation selected
        # ONE host and retried that same blocked host three times, leaving all
        # macro factors blank when Yahoo's edge blocked only that hostname.
        start_host = self._host_idx % len(self.HOSTS)
        self._host_idx += 1
        params: dict[str, str | int] = {"interval": interval, "includeAdjustedClose": "true"}
        if period:
            params["range"] = period
        else:
            p1 = int(pd.Timestamp(start or "2020-01-01", tz="UTC").timestamp())
            p2 = int(pd.Timestamp(end or dt.date.today().isoformat(), tz="UTC").timestamp()) + 86400
            params["period1"] = p1
            params["period2"] = p2

        for attempt in range(3):
            try:
                # Both hosts are Yahoo-operated; this is not a third-party proxy.
                host = self.HOSTS[(start_host + attempt) % len(self.HOSTS)]
                url = f"{host}/v8/finance/chart/{ticker}"
                if attempt:
                    self.v8_limiter.acquire(cancel_check=check_job_cancelled)
                r = requests.get(url, params=params, headers=self.HDR, timeout=(4, 9))
                if r.status_code == 429:
                    retry_after = float(r.headers.get("Retry-After", 0) or 0)
                    self.v8_limiter.penalize_429(retry_after, attempt)
                    continue
                if r.status_code == 404:
                    # 404 is not proof of delisting; the opposite Yahoo edge may
                    # still have the requested futures contract mapped.
                    continue
                if r.status_code != 200:
                    continue
                payload = r.json()
                res = ((payload.get("chart") or {}).get("result") or [None])[0]
                if not isinstance(res, dict):
                    # A 200 response is NOT proof that a quote exists. Retry
                    # the independent Yahoo hostname on an empty/schema-only
                    # response rather than stopping the entire macro factor.
                    continue
                ts = res.get("timestamp") or []
                ind = res.get("indicators") or {}
                quote_items = ind.get("quote") or []
                quote = quote_items[0] if isinstance(quote_items,list) and quote_items else None
                if not ts or not isinstance(quote,dict) or not isinstance(quote.get("close"),list):
                    continue
                # Heal missing/null close in latest bar from meta.regularMarketPrice
                meta = res.get("meta") or {}
                m_px = meta.get("regularMarketPrice") or meta.get("fulldayPrice")
                if m_px and quote.get("close") and quote["close"][-1] is None:
                    try:
                        m_px_f = float(m_px)
                        if m_px_f > 0:
                            quote["close"][-1] = m_px_f
                            if quote.get("high") and quote["high"][-1] is None:
                                quote["high"][-1] = float(meta.get("regularMarketDayHigh") or m_px_f)
                            if quote.get("low") and quote["low"][-1] is None:
                                quote["low"][-1] = float(meta.get("regularMarketDayLow") or m_px_f)
                            if quote.get("open") and quote["open"][-1] is None:
                                quote["open"][-1] = float(meta.get("chartPreviousClose") or quote["low"][-1] or m_px_f)
                            if quote.get("volume") and quote["volume"][-1] is None:
                                quote["volume"][-1] = float(meta.get("regularMarketVolume") or 0.0)
                    except (ValueError, TypeError):
                        pass
                if len(ts)!=len(quote['close']) or not any(
                    x is not None and isinstance(x,(float,int)) and np.isfinite(x) and x>0
                    for x in quote['close']):
                    # Truncated/blank result: try alternate upstream, not a fake bar.
                    continue
                df = pd.DataFrame({
                    "open": quote.get("open"),
                    "high": quote.get("high"),
                    "low": quote.get("low"),
                    "close": quote.get("close"),
                    "volume": quote.get("volume"),
                }, index=pd.to_datetime(ts, unit="s", utc=True))
                if interval == "1d":
                    if market_session_date:
                        tz = str((res.get('meta') or {}).get('exchangeTimezoneName') or 'UTC')
                        try:
                            session_index=df.index.tz_convert(tz)
                        except (ValueError, TypeError, KeyError):
                            session_index=df.index
                        df.index=session_index.normalize().tz_localize(None)
                    adj = ((ind.get("adjclose") or [{}])[0]).get("adjclose")
                    # Cross-asset analysis must display the *actual quoted*
                    # futures/yield close. Yahoo adjusted-close factors are for
                    # equity/corporate-action adjustment; applying them to
                    # international commodity futures changes their quoted
                    # price and can generate a fictitious Macro shock.
                    if not market_session_date and adj and len(adj) == len(df):
                        adj_s = pd.Series(adj, index=df.index, dtype=float)
                        raw_c = pd.Series(df["close"], index=df.index, dtype=float)
                        ratio = (adj_s / raw_c.replace(0, np.nan)).fillna(1.0)
                        for col in ("open", "high", "low", "close"):
                            df[col] = pd.to_numeric(df[col], errors="coerce") * ratio
                return _norm(df) if interval == "1d" else _norm_intra(df)
            except (requests.exceptions.RequestException, ValueError, TypeError, KeyError, IndexError):
                # Never manufacture or promote a price after transport/schema failure.
                if attempt < 2:
                    time.sleep(0.15 * (attempt + 1))
        return pd.DataFrame()

    def _download(self, tickers, start, end):
        self.batch_limiter.acquire(cancel_check=check_job_cancelled)
        try:
            import yfinance as yf, contextlib, io
            for attempt in range(3):
                check_job_cancelled()
                try:
                    sink = io.StringIO()
                    with _YAHOO_DOWNLOAD_LOCK, contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
                        check_job_cancelled()
                        raw = yf.download(tickers, start=start, end=end, interval="1d",
                                          auto_adjust=True, group_by="ticker",
                                          threads=8, progress=False, repair=True, timeout=10)
                        from yfinance import shared
                        errs = getattr(shared, "_ERRORS", {})
                        for t, err in errs.items():
                            e_str = str(err).lower()
                            if any(w in e_str for w in ("delisted", "no price data", "no timezone", "not found")):
                                self._unindexed.add(t)
                        errs.clear()
                    if raw is not None and len(raw) > 0:
                        return raw
                    break
                except MarketDataCancelled:
                    raise
                except Exception as e:
                    log("yahoo batch error", type(e).__name__, "retrying")
                    self.batch_limiter.penalize_429(attempt=attempt)
                    self.batch_limiter.acquire(cancel_check=check_job_cancelled)
        except ImportError:
            pass
        # Fallback to direct Yahoo Finance v8 HTTP Chart API
        out = {}
        with ThreadPoolExecutor(max_workers=6) as pool:
            futs = {pool.submit(copy_context().run, self._download_v8_single, t, start, end, "1d"): t for t in tickers}
            for fut in as_completed(futs):
                t = futs[fut]
                try:
                    d = fut.result()
                    if d is not None and len(d):
                        out[t] = d
                except MarketDataCancelled:
                    raise
                except Exception:
                    continue
        if not out:
            return pd.DataFrame()
        if len(tickers) == 1 and tickers[0] in out:
            return out[tickers[0]]
        return pd.concat(out, axis=1)

    @staticmethod
    def _split(raw, tickers):
        out = {}
        if raw is None or len(raw) == 0:
            return out
        if isinstance(raw.columns, pd.MultiIndex):
            lv0 = set(raw.columns.get_level_values(0))
            if not (lv0 & set(tickers)):           # field-first layout
                raw = raw.swaplevel(axis=1)
                lv0 = set(raw.columns.get_level_values(0))
            for t in tickers:
                if t in lv0:
                    d = _norm(raw[t])
                    if len(d):
                        out[t] = d
        elif len(tickers) == 1:
            d = _norm(raw)
            if len(d):
                out[tickers[0]] = d
        return out

    def _get_chunk(self, chunk, start, end):
        """Adaptive chunk-halving retry: if >20% of a chunk is missing (HTTP 429), back off via TokenBucket
        and retry only the missing symbols in smaller batches so no symbol is silently dropped."""
        res, size, wait = {}, len(chunk), 4.0
        prev_missing = None
        for attempt in range(3):
            check_job_cancelled()
            todo = [t for t in chunk if t not in res and t not in self._unindexed]
            if not todo:
                break
            for i in range(0, len(todo), size):
                check_job_cancelled()
                part = todo[i:i + size]
                res.update(self._split(self._download(part, start, end), part))
            missing = [t for t in chunk if t not in res and t not in self._unindexed]
            if not missing:
                break
            if len(missing) / max(len(chunk), 1) <= 0.20:
                # Missing <=20% is normal for BSE-only / unindexed tickers; let rank 1 or fallback handle them without backoff
                break
            # Partial batch failures can be throttling, transport or data-mapping errors.
            # Do not poison a lifetime unindexed cache. Retry remaining symbols individually
            # only when the adaptive batch stages have been exhausted.
            if attempt == 2:
                for ticker in missing:
                    check_job_cancelled()
                    try:
                        single = self._download_v8_single(ticker, start, end)
                        if len(single):
                            res[ticker] = _norm(single)
                        else:
                            self._unindexed.add(ticker)
                    except MarketDataCancelled:
                        raise
                    except Exception as e:
                        self._unindexed.add(ticker)
                        log("yahoo temporary symbol failure", ticker, type(e).__name__)
                break
            prev_missing = len(missing)
            self.batch_limiter.penalize_429(retry_after_sec=wait, attempt=attempt)
            size, wait = max(1, min(size // 2, len(missing))), wait * 2.5
        return res

    def fetch(self, instruments, start, end):
        cands = {}
        for ins in instruments:
            c = []
            if ins.nse:
                c.append(f"{ins.nse}.NS")
            if ins.bse:
                c.append(f"{ins.bse}.BO")
            cands[ins.key] = c
        got, pending = {}, set(cands)
        for rank in (0, 1):                         # .NS first, then .BO for BSE-only or missing NSE tickers
            todo = [(k, c[rank]) for k, c in cands.items()
                    if k in pending and len(c) > rank and c[rank] not in self._unindexed]
            tick = [t for _, t in todo]
            res = {}
            for i in range(0, len(tick), self.cfg.chunk_size):
                chunk = tick[i:i + self.cfg.chunk_size]
                res.update(self._get_chunk(chunk, start, end))
                log(f"yahoo rank{rank}: {min(i + self.cfg.chunk_size, len(tick))}/{len(tick)} asked, {len(res)} received")
            for k, t in todo:
                if t in res:
                    got[k] = res[t]
                    pending.discard(k)
        # Recover unindexed SME / missing tickers via Upstox historical candles
        # A batch outage must not become thousands of serial broker requests.
        if 0 < len(pending) <= 100:
            try:
                upstox_fallback = UpstoxProvider(self.cfg)
                missing_insts = [i for i in instruments if i.key in pending]
                recovered = upstox_fallback.fetch(missing_insts, start, end)
                if recovered:
                    log(f"yahoo fallback (upstox): recovered {len(recovered)}/{len(pending)} unindexed symbols")
                    for k, d in recovered.items():
                        got[k] = d
                        pending.discard(k)
            except MarketDataCancelled:
                raise
            except Exception as e:
                log("yahoo upstox fallback error:", type(e).__name__)
        return got

    def fetch_index(self, symbol, start, end):
        d = self._split(self._download([symbol], start, end), [symbol])
        res = d.get(symbol)
        if res is not None and len(res):
            return res
        try:
            v8 = self._download_v8_single(symbol, start, end, "1d")
            if v8 is not None and len(v8):
                return _norm(v8)
        except MarketDataCancelled:
            raise
        except Exception:
            pass
        return None

    def fetch_intraday(self, instruments, interval="15m", period="5d"):
        """Fetch 15m intraday candles for top-liquid instruments, paced by 92.5% TokenBucketLimiter."""
        tick = {f"{i.nse}.NS": i.key for i in instruments if i.nse}
        out, names = {}, list(tick)
        for i in range(0, len(names), 50):
            chunk = names[i:i + 50]
            self.batch_limiter.acquire(cancel_check=check_job_cancelled)
            raw = None
            try:
                import yfinance as yf
                with _YAHOO_DOWNLOAD_LOCK:
                    check_job_cancelled()
                    raw = yf.download(chunk, period=period, interval=interval, auto_adjust=True,
                                      group_by="ticker", threads=8, progress=False, repair=True, timeout=10)
            except MarketDataCancelled:
                raise
            except ImportError:
                raw = None
            except Exception as e:
                log("yahoo intraday error", type(e).__name__)
                raw = None

            if raw is not None and len(raw) > 0:
                if isinstance(raw.columns, pd.MultiIndex):
                    lv0 = set(raw.columns.get_level_values(0))
                    if not (lv0 & set(chunk)):
                        raw = raw.swaplevel(axis=1)
                        lv0 = set(raw.columns.get_level_values(0))
                    for t in chunk:
                        if t in lv0:
                            d = _norm_intra(raw[t])
                            if len(d):
                                out[tick[t]] = d
                elif len(chunk) == 1:
                    d = _norm_intra(raw)
                    if len(d):
                        out[tick[chunk[0]]] = d
            else:
                # Fallback to direct v8 HTTP chart endpoint
                for t in chunk:
                    d = self._download_v8_single(t, interval=interval, period=period)
                    if d is not None and len(d):
                        out[tick[t]] = d
        return out


class UpstoxProvider:
    """Upstox Historical Candle API V3 (GET /v3/historical-candle/{key}/{unit}/{interval}/{to}/{from}).
    ISIN-keyed (NSE_EQ|<ISIN>) and paced by TokenBucketLimiter at 92.5% of Upstox's 25 req/sec ceiling."""
    name = "upstox"
    BASE = "https://api.upstox.com/v3/historical-candle"

    def __init__(self, cfg, delay=None):
        self.cfg = cfg
        util = clamp_utilization(getattr(cfg, "api_utilization", 0.95))
        self.limiter = get_limiter("upstox", util)
        self.delay = delay
        self._auth_rejected = False
        self._key_map = None
        self._load_instruments()

    def _load_instruments(self):
        if self._key_map is not None:
            return
        self._key_map = {}
        import pathlib, json, gzip
        candidates = [
            pathlib.Path("data/upstox_instruments.json"),
            pathlib.Path("upstox_instruments.json"),
            pathlib.Path("data/upstox_eq_instruments.json.gz"),
            pathlib.Path(__file__).resolve().parents[1] / "data" / "upstox_eq_instruments.json.gz",
        ]
        for loc in candidates:
            if loc.exists():
                try:
                    raw_txt = gzip.decompress(loc.read_bytes()).decode("utf-8") if loc.suffix == ".gz" else loc.read_text(encoding="utf-8")
                    data = json.loads(raw_txt)
                    for item in data:
                        seg = item.get("segment")
                        if seg in ("NSE_EQ", "BSE_EQ", "NSE_INDEX", "BSE_INDEX"):
                            ts = (item.get("trading_symbol") or "").strip()
                            isin = (item.get("isin") or "").strip()
                            key = item.get("instrument_key")
                            if ts and ts not in self._key_map:
                                self._key_map[ts] = key
                            if isin and isin not in self._key_map:
                                self._key_map[isin] = key
                    return
                except Exception:
                    pass

    def _get(self, key, unit, interval, to_d, from_d):
        import requests
        h = {"Accept": "application/json"}
        if os.environ.get("UPSTOX_ACCESS_TOKEN"):
            h["Authorization"] = "Bearer " + os.environ["UPSTOX_ACCESS_TOKEN"]
        for attempt in range(3):
            if self._auth_rejected:
                return []
            self.limiter.acquire(cancel_check=check_job_cancelled)
            if self._auth_rejected:
                return []
            try:
                r = requests.get(f"{self.BASE}/{key}/{unit}/{interval}/{to_d}/{from_d}", headers=h, timeout=30)
            except Exception:
                continue
            if r.status_code == 429:
                retry_after = float(r.headers.get("Retry-After", 0) or 0)
                self.limiter.penalize_429(retry_after, attempt)
                continue
            if r.status_code in (401, 403):
                self._auth_rejected = True
                return []
            if r.status_code in (400, 404):
                return []
            if r.status_code != 200:
                continue
            return (r.json().get("data") or {}).get("candles") or []
        return []

    def _get_intraday_today(self, key, unit, interval):
        """Authorized Upstox V3 intraday endpoint, for current trading session."""
        import requests
        h = {"Accept": "application/json"}
        access = os.environ.get("UPSTOX_ACCESS_TOKEN", "")
        if not access:
            return []
        h["Authorization"] = "Bearer " + access
        for attempt in range(3):
            if self._auth_rejected:
                return []
            self.limiter.acquire(cancel_check=check_job_cancelled)
            r = requests.get(f"{self.BASE}/intraday/{key}/{unit}/{interval}", headers=h, timeout=30)
            if r.status_code in (401, 403):
                self._auth_rejected = True
                return []
            if r.status_code == 429:
                self.limiter.penalize_429(float(r.headers.get("Retry-After", 0) or 0), attempt)
                continue
            r.raise_for_status()
            return (r.json().get("data") or {}).get("candles") or []
        return []

    @staticmethod
    def _frame(rows, intraday):
        if not rows:
            return pd.DataFrame(columns=COLS)
        d = pd.DataFrame(rows).iloc[:, :6]
        d.columns = ["ts", *COLS]
        ts = pd.to_datetime(d.pop("ts"), utc=True).dt.tz_convert(IST).dt.tz_localize(None)
        d.index = ts
        return _norm_intra(d) if intraday else _norm(d.set_axis(ts.dt.normalize()))

    def fetch(self, instruments, start, end):
        out = {}
        try:
            to_d = (dt.date.fromisoformat(end) - dt.timedelta(days=1)).isoformat()
        except Exception:
            to_d = end
        self._load_instruments()

        def _fetch_one(ins):
            check_job_cancelled()
            if self._auth_rejected:
                return None, None
            key = None
            if self._key_map:
                key = (self._key_map.get(ins.nse) or
                       self._key_map.get(ins.key) or
                       self._key_map.get(ins.bse) or
                       (self._key_map.get(ins.isin) if ins.isin else None))
            if not key:
                if ins.isin:
                    key = f"NSE_EQ|{ins.isin}"
                else:
                    return None, None
            try:
                url_key = str(key).replace("|", "%7C")
                candles = self._get(url_key, "days", "1", to_d, start)
                if not candles and ins.isin and not str(key).startswith("NSE_"):
                    candles = self._get(f"NSE_EQ%7C{ins.isin}", "days", "1", to_d, start)
                if candles:
                    d = self._frame(candles, False)
                    if len(d):
                        return ins.key, d
            except MarketDataCancelled:
                raise
            except Exception as e:
                log("upstox", ins.key, type(e).__name__)
            return None, None

        if len(instruments) > 5:
            with ThreadPoolExecutor(max_workers=8) as pool:
                futs = {pool.submit(copy_context().run, _fetch_one, ins): ins for ins in instruments}
                for fut in as_completed(futs):
                    k, d = fut.result()
                    if k and d is not None:
                        out[k] = d
        else:
            for ins in instruments:
                k, d = _fetch_one(ins)
                if k and d is not None:
                    out[k] = d
        return out

    INDEX_KEYS = {
        "^NSEI": "NSE_INDEX%7CNifty%2050",
        "NIFTY": "NSE_INDEX%7CNifty%2050",
        "NIFTY50": "NSE_INDEX%7CNifty%2050",
        "^INDIAVIX": "NSE_INDEX%7CIndia%20VIX",
        "INDIAVIX": "NSE_INDEX%7CIndia%20VIX",
        "^NSEBANK": "NSE_INDEX%7CNifty%20Bank",
        "BANKNIFTY": "NSE_INDEX%7CNifty%20Bank",
    }

    def fetch_index(self, symbol, start, end):
        idx_key = self.INDEX_KEYS.get(str(symbol or "").strip().upper())
        if not idx_key or not os.environ.get("UPSTOX_ACCESS_TOKEN"):
            return None
        try:
            to_d = (dt.date.fromisoformat(end) - dt.timedelta(days=1)).isoformat()
        except Exception:
            to_d = end
        try:
            d = self._frame(self._get(idx_key, "days", "1", to_d, start), False)
            return d if len(d) else None
        except MarketDataCancelled:
            raise
        except Exception as e:
            log("upstox index", symbol, type(e).__name__)
            return None

    def fetch_intraday(self, instruments, interval="15m", period="5d"):
        import re as _re
        mins = {"1m": "1", "5m": "5", "15m": "15", "30m": "30", "60m": "60", "1H": "60"}.get(interval, "15")
        p_days = int(_re.sub(r"[^0-9]", "", str(period or "5d")) or 5) + 3
        to_d = ist_now().date().isoformat()
        from_d = (ist_now().date() - dt.timedelta(days=max(7, p_days))).isoformat()
        out = {}
        for ins in instruments:
            check_job_cancelled()
            if self._auth_rejected:
                break
            if not ins.isin:
                continue
            try:
                key = f"NSE_EQ%7C{ins.isin}"
                # Historical API only for completed previous days. Current-day candles
                # must use the dedicated V3 intraday API, then combine timestamped bars.
                yesterday = (ist_now().date() - dt.timedelta(days=1)).isoformat()
                history = self._frame(self._get(key, "minutes", mins, yesterday, from_d), True)
                today = self._frame(self._get_intraday_today(key, "minutes", mins), True)
                pieces = [d for d in (history, today) if len(d)]
                if pieces:
                    d = pd.concat(pieces).sort_index()
                    out[ins.key] = d[~d.index.duplicated(keep="last")]
            except MarketDataCancelled:
                raise
            except Exception as e:
                log("upstox intraday", ins.key, type(e).__name__)
        return out


class AngelOneProvider:
    """Angel One SmartAPI Historical Candle adapter paced by TokenBucketLimiter at 92.5% of 3 req/sec ceiling.
    Supports both SmartApi SDK and the built-in zero-dependency `angel.Angel` HTTP client, plus both
    `ANGEL_*` and `ANGELONE_*` environment variable conventions."""
    name = "angelone"
    MASTER = "https://margincalculator.angelbroking.com/OpenAPI_File/files/OpenAPIScripMaster.json"

    def __init__(self, cfg, delay=None):
        self.cfg = cfg
        util = clamp_utilization(getattr(cfg, "api_utilization", 0.95))
        self.limiter = get_limiter("angelone", util)
        self.api, self.tokens = None, None
        self.native_broker = None

    def _load_tokens(self):
        import pathlib, json, requests
        for loc in [pathlib.Path("data/angel_instruments.json"), pathlib.Path("scrip_master.json")]:
            if loc.exists():
                try:
                    m = json.loads(loc.read_text(encoding="utf-8"))
                    self.tokens = {}
                    for x in m:
                        seg = x.get("exch_seg")
                        sym = str(x.get("symbol", ""))
                        name = str(x.get("name", ""))
                        tok = str(x.get("token", ""))
                        if seg in ("NSE", "BSE") and (sym.endswith(("-EQ", "-SM", "-ST")) or seg == "BSE"):
                            clean = sym.split("-")[0].strip()
                            if clean and clean not in self.tokens:
                                self.tokens[clean] = tok
                            if name and name not in self.tokens:
                                self.tokens[name] = tok
                    if self.tokens:
                        return
                except Exception:
                    pass
        try:
            m = requests.get(self.MASTER, timeout=15).json()
            self.tokens = {}
            for x in m:
                seg = x.get("exch_seg")
                sym = str(x.get("symbol", ""))
                name = str(x.get("name", ""))
                tok = str(x.get("token", ""))
                if seg in ("NSE", "BSE") and (sym.endswith(("-EQ", "-SM", "-ST")) or seg == "BSE"):
                    clean = sym.split("-")[0].strip()
                    if clean and clean not in self.tokens:
                        self.tokens[clean] = tok
                    if name and name not in self.tokens:
                        self.tokens[name] = tok
        except Exception:
            if not self.tokens:
                self.tokens = {"RELIANCE": "2885", "TCS": "11536", "INFY": "1594", "HDFCBANK": "1333",
                               "ICICIBANK": "4963", "SBIN": "3045", "ITC": "1660", "BHARTIARTL": "10604", "LT": "11483"}

    def _login(self):
        if (self.api is not None or self.native_broker is not None) and self.tokens is not None:
            return
        ac = _angel_env_credentials()
        if not all(ac.values()) and not os.environ.get("ANGEL_JWT"):
            raise RuntimeError("Angel One credentials not configured")
        try:
            from SmartApi import SmartConnect
            import pyotp
            self.limiter.acquire(cancel_check=check_job_cancelled)
            self.api = SmartConnect(api_key=ac["api_key"])
            res = self.api.generateSession(ac["client_id"], ac["pin"], pyotp.TOTP(ac["totp"]).now())
            if isinstance(res, dict) and res.get("status") is True:
                self._load_tokens()
                return
            else:
                self.api = None
        except MarketDataCancelled:
            raise
        except Exception:
            self.api = None
        # Fallback to built-in zero-dependency angel.Angel client
        from angel import Angel
        self.limiter.acquire(cancel_check=check_job_cancelled)
        b = Angel()
        b.connect()
        self.native_broker = b
        self._load_tokens()

    def fetch(self, instruments, start, end):
        try:
            self._login()
        except MarketDataCancelled:
            raise
        except Exception as e:
            log("angelone login failed:", type(e).__name__, "- falling back to next provider")
            return {}
        out = {}
        for ins in instruments:
            check_job_cancelled()
            tok = None
            if self.tokens:
                tok = self.tokens.get(ins.nse) or self.tokens.get(ins.key) or self.tokens.get(ins.bse)
            if not tok:
                continue
            try:
                self.limiter.acquire(cancel_check=check_job_cancelled)
                if self.api is not None:
                    r = self.api.getCandleData({"exchange": "NSE", "symboltoken": tok,
                                                "interval": "ONE_DAY",
                                                "fromdate": f"{start} 09:15", "todate": f"{end} 15:30"})
                    rows = (r or {}).get("data") or []
                else:
                    rows = self.native_broker.historical("NSE", tok, "ONE_DAY", f"{start} 09:15", f"{end} 15:30")
                if rows:
                    d = pd.DataFrame(rows, columns=["ts", *COLS]).set_index("ts")
                    d.index = pd.to_datetime(d.index, utc=True).tz_convert(IST).tz_localize(None)
                    d = _norm(d)
                    if len(d):
                        out[ins.key] = d
            except MarketDataCancelled:
                raise
            except Exception as e:
                log("angelone", ins.key, type(e).__name__)
                self.limiter.penalize_429(attempt=1)
        return out

    INDEX_TOKENS = {
        "^NSEI": "99926000",
        "NIFTY": "99926000",
        "NIFTY50": "99926000",
        "^NSEBANK": "99926009",
        "BANKNIFTY": "99926009",
        "^INDIAVIX": "99926017",
        "INDIAVIX": "99926017",
    }

    def fetch_index(self, symbol, start, end):
        tok = self.INDEX_TOKENS.get(str(symbol or "").strip().upper())
        if not tok:
            return None
        try:
            self._login()
            self.limiter.acquire(cancel_check=check_job_cancelled)
            if self.api is not None:
                r = self.api.getCandleData({"exchange": "NSE", "symboltoken": tok,
                                            "interval": "ONE_DAY",
                                            "fromdate": f"{start} 09:15", "todate": f"{end} 15:30"})
                rows = (r or {}).get("data") or []
            else:
                rows = self.native_broker.historical("NSE", tok, "ONE_DAY", f"{start} 09:15", f"{end} 15:30")
            if rows:
                d = pd.DataFrame(rows, columns=["ts", *COLS]).set_index("ts")
                d.index = pd.to_datetime(d.index, utc=True).tz_convert(IST).tz_localize(None)
                d = _norm(d)
                return d if len(d) else None
        except MarketDataCancelled:
            raise
        except Exception as e:
            log("angelone index", symbol, type(e).__name__)
        return None

    def fetch_intraday(self, instruments, interval="15m", period="5d"):
        try:
            self._login()
        except MarketDataCancelled:
            raise
        except Exception as e:
            log("angelone login failed:", type(e).__name__)
            return {}
        import re as _re
        iv = {"1m": "ONE_MINUTE", "3m": "THREE_MINUTE", "5m": "FIVE_MINUTE", "10m": "TEN_MINUTE",
              "15m": "FIFTEEN_MINUTE", "30m": "THIRTY_MINUTE", "60m": "ONE_HOUR", "1H": "ONE_HOUR"}.get(interval, "FIFTEEN_MINUTE")
        p_days = int(_re.sub(r"[^0-9]", "", str(period or "5d")) or 5) + 2
        to, frm = ist_now(), ist_now() - dt.timedelta(days=max(7, p_days))
        out = {}
        for ins in instruments:
            check_job_cancelled()
            tok = self.tokens.get(ins.nse) if ins.nse else None
            if not tok:
                continue
            try:
                self.limiter.acquire(cancel_check=check_job_cancelled)
                if self.api is not None:
                    r = self.api.getCandleData({"exchange": "NSE", "symboltoken": tok, "interval": iv,
                                                "fromdate": frm.strftime("%Y-%m-%d 09:15"),
                                                "todate": to.strftime("%Y-%m-%d %H:%M")})
                    rows = (r or {}).get("data") or []
                else:
                    rows = self.native_broker.historical("NSE", tok, iv, frm.strftime("%Y-%m-%d 09:15"), to.strftime("%Y-%m-%d %H:%M"))
                if rows:
                    d = pd.DataFrame(rows, columns=["ts", *COLS]).set_index("ts")
                    d.index = pd.to_datetime(d.index, utc=True).tz_convert(IST).tz_localize(None)
                    d = _norm_intra(d)
                    if len(d):
                        out[ins.key] = d
            except MarketDataCancelled:
                raise
            except Exception as e:
                log("angelone intraday", ins.key, type(e).__name__)
                self.limiter.penalize_429(attempt=1)
        return out


class Chain:
    """Provider priority list; later providers only fetch what earlier ones missed or returned stale."""

    def __init__(self, providers, max_stale_days=5):
        for p in providers:
            if getattr(p, "name", "") in ("synthetic", "demo", "fake"):
                raise ValueError("Synthetic data providers are strictly forbidden in AlphaPulse Quant v6.0.")
        self.providers, self.max_stale = providers, max_stale_days
        self.report = {}
        self.source_map = {}

    def _fresh(self, part):
        if not part:
            return part
        valid_ends = [d.index[-1] for d in part.values() if len(d)]
        if not valid_ends:
            return {}
        ref = max(valid_ends)
        now_date = ist_now().date()
        # An absolute exchange-local SLA matters even when every provider series is old.
        # Weekend/holiday adjustment belongs in the session calendar, never an opaque
        # 60x/365-day grace period. Hard reject future-dated candles as well.
        return {
            k: d for k, d in part.items()
            if len(d) and 0 <= (ref - d.index[-1]).days <= self.max_stale
            and 0 <= (now_date - d.index[-1].date()).days <= self.max_stale
            and d.index[-1].year >= 2010
        }

    def fetch(self, instruments, start, end):
        got, left = {}, list(instruments)
        for p in self.providers:
            if not left:
                break
            check_job_cancelled()
            part = self._fresh(p.fetch(left, start, end))
            check_job_cancelled()
            log(f"{p.name}: {len(part)}/{len(left)} instruments")
            self.report[p.name] = {"asked": len(left), "got": len(part)}
            got.update(part)
            self.source_map.update({k: p.name for k in part})
            left = [i for i in left if i.key not in got]
        self.report["missing"] = [i.key for i in left]
        return got

    def fetch_intraday(self, instruments, interval="15m", period="5d", *, prefer_current_15m=False):
        got, left = {}, list(instruments)
        self.intraday_source_map = {}
        clock = ist_now()
        expected = None
        if prefer_current_15m and interval == "15m" and market_open(clock):
            local = pd.Timestamp(clock).tz_localize(None)
            start = local.normalize() + pd.Timedelta(hours=9, minutes=15)
            last = local.floor("15min") - pd.Timedelta(minutes=15)
            if last >= start + pd.Timedelta(minutes=45):
                expected = pd.date_range(start, last, freq="15min")
        ready = set()
        for p in self.providers:
            if not left or not hasattr(p, "fetch_intraday"):
                continue
            check_job_cancelled()
            part = p.fetch_intraday(left, interval, period)
            check_job_cancelled()
            log(f"{p.name} intraday: {len(part)}/{len(left)}")
            for key, frame in part.items():
                if frame is None or frame.empty:
                    continue
                current = expected is None or (len(frame) >= 60 and expected.isin(frame.index).all())
                previous = got.get(key)
                if current or previous is None or frame.index[-1] > previous.index[-1]:
                    got[key] = frame
                    self.intraday_source_map[key] = p.name
                if current:
                    ready.add(key)
            left = [i for i in left if i.key not in ready]
        return got

    def fetch_index(self, symbol, start, end):
        for p in self.providers:
            check_job_cancelled()
            d = p.fetch_index(symbol, start, end)
            check_job_cancelled()
            if d is not None and len(d):
                return d
        return None


def get_prices(cfg, instruments, chain, years, refresh=False, no_download=False):
    """Fetch real OHLCV prices via the self-healing incremental Store (`store.py`).
    Completed bars only while NSE is open. A failed/partial fetch never overwrites a good store."""
    for p in chain.providers:
        if getattr(p, "name", "") in ("synthetic", "demo", "fake"):
            raise ValueError("Synthetic data is forbidden in get_prices().")

    from .store import Store
    now = ist_now()
    today = now.date()
    expected = today if not cfg.completed_bars_only and market_open(now) else last_completed_daily_session(now)
    tag = "-".join(p.name for p in chain.providers)
    st = Store(cfg, tag)
    if no_download:
        cov = {"mode": "cached", "updated": 0, "full": 0, "coverage": len(st.data)}
    else:
        cov = st.sync(instruments, chain, years, force_full=refresh,
                      min_gap_min=getattr(cfg, "cache_ttl_min", 15.0), expected_session=expected)
    start = (today - dt.timedelta(days=int(years * 365))).isoformat()
    end = (today + dt.timedelta(days=1)).isoformat()
    idx_store = Store(cfg, tag + "-idx")
    bench_data = idx_store.data.get(cfg.benchmark)
    idx_stale = (bench_data is None or len(bench_data) == 0 or
                 (st.data and max((d.index[-1] for d in st.data.values() if len(d)), default=bench_data.index[-1]) > bench_data.index[-1]))
    if not no_download and (
        refresh or not idx_store.data or idx_stale or cov.get("mode") != "cached"
        or float(idx_store.meta.get("max_years") or 0) < float(years)
    ):
        index_updated = False
        for sym in (cfg.benchmark, cfg.vix):
            d = chain.fetch_index(sym, start, end)
            existing = idx_store.data.get(sym)
            if d is not None and len(d) and (
                existing is None or existing.empty or d.index[-1] >= existing.index[-1]
            ):
                idx_store.data[sym] = d[COLS].astype("float32")
                index_updated = True
        if index_updated:
            idx_store.meta["max_years"] = max(float(idx_store.meta.get("max_years") or 0), float(years))
            idx_store.save()
    data = st.frames(instruments, years)
    bench = idx_store.data.get(cfg.benchmark)
    vix = idx_store.data.get(cfg.vix)
    bench = bench.astype(float) if bench is not None else None
    vix = vix.astype(float) if vix is not None else None
    if cfg.completed_bars_only:
        data = {k: trim_incomplete(v, now) for k, v in data.items()}
        bench, vix = trim_incomplete(bench, now), trim_incomplete(vix, now)
    bar_dates = [frame.index[-1].date() for frame in data.values() if len(frame)]
    rep = dict(getattr(chain, "report", {}))
    sources = dict(getattr(chain, "source_map", {}))
    for k in data:
        if k not in sources:
            sources[k] = tag
    return {
        "data": data,
        "bench": bench,
        "vix": vix,
        "fetched_at": ist_now().isoformat(timespec="minutes"),
        "sources": sources,
        "provider_chain": [p.name for p in chain.providers],
        "coverage": {
            **cov,
            "asked": len(instruments),
            "got": len(data),
            "expected_bar_date": expected.isoformat() if expected else None,
            "latest_bar_date": max(bar_dates).isoformat() if bar_dates else None,
            "current_bar_symbols": sum(day == expected for day in bar_dates),
            "providers": {k: v for k, v in rep.items() if k != "missing"},
            "missing": len(rep.get("missing", [])),
        },
    }
