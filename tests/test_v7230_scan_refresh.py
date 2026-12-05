from contextlib import closing
from datetime import datetime
from threading import Event
from types import SimpleNamespace

import pandas as pd
import pytest

from swingscreener import data, ratelimit, service, store
from swingscreener.config import Config
from swingscreener.universe import Instrument


NOW = datetime(2026, 11, 18, 10, 0, tzinfo=data.IST)


def instrument(key):
    return Instrument(key, key, key, None, None, "Large Cap", 5000)


def bars(*dates):
    return pd.DataFrame([[100, 101, 99, 100, 1000]] * len(dates),
                        index=pd.DatetimeIndex(dates), columns=data.COLS, dtype=float)


@pytest.mark.parametrize(("size", "requested", "routed"), [
    (301, ("auto",), ("yahoo",)),
    (300, ("auto",), ("auto",)),
    (301, ("upstox", "yahoo"), ("upstox", "yahoo")),
])
def test_daily_bulk_route_preserves_small_and_explicit_scan_modes(monkeypatch, size, requested, routed):
    monkeypatch.setattr(service, "load_universe", lambda _: ([instrument(str(i)) for i in range(size)], {}, {}))

    class RouteChecked(Exception):
        pass

    def verify_route(cfg, synthetic):
        assert cfg.providers == routed
        raise RouteChecked

    monkeypatch.setattr(service, "build_chain", verify_route)
    with pytest.raises(RouteChecked):
        service.scan(Config(providers=requested))


def test_cache_only_has_zero_provider_calls_and_reports_exchange_bar_dates(monkeypatch, tmp_path):
    monkeypatch.setattr(data, "ist_now", lambda: NOW)
    monkeypatch.setattr(store, "ist_now", lambda: NOW)
    cfg = Config(cache_dir=str(tmp_path), completed_bars_only=False)
    cache = store.Store(cfg, "yahoo")
    cache.data = {"AAA": bars("2026-11-17"), "BBB": bars("2026-11-18")}
    cache.save()
    provider = SimpleNamespace(name="yahoo")  # Deliberately exposes no fetch methods.
    result = data.get_prices(cfg, [instrument("AAA"), instrument("BBB")], data.Chain([provider]), 1.6,
                             refresh=True, no_download=True)
    assert result["coverage"]["expected_bar_date"] == "2026-11-18"
    assert result["coverage"]["latest_bar_date"] == "2026-11-18"
    assert result["coverage"]["current_bar_symbols"] == 1
    assert result["bench"] is None
    assert list(tmp_path.glob("store_*.pkl")) == [cache.path]


def test_failed_and_older_downloads_preserve_bars_and_refresh_metadata(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "ist_now", lambda: NOW)
    cfg = Config(cache_dir=str(tmp_path))
    requested = [instrument("AAA"), instrument("BBB")]
    cache = store.Store(cfg, "yahoo")
    cache.data = {i.key: bars("2026-11-16", "2026-11-17") for i in requested}
    cache.meta = {"synced_keys": ["AAA"], "synced_at": store.time.time()}
    before = cache.meta["synced_at"]
    calls = []

    def fetch(inst, start, end):
        calls.append([i.key for i in inst])
        return {"AAA": bars("2026-11-16")} if len(calls) == 1 else {}

    chain = SimpleNamespace(fetch=fetch)
    first = cache.sync(requested, chain, 1.6, min_gap_min=20, expected_session=NOW.date())
    second = cache.sync(requested, chain, 1.6, min_gap_min=20, expected_session=NOW.date())
    assert first["mode"] == second["mode"] == "retained"
    assert calls == [["AAA", "BBB"], ["AAA", "BBB"]]
    persisted = store.Store(cfg, "yahoo")
    assert persisted.data["AAA"].index[-1] == pd.Timestamp("2026-11-17")
    assert persisted.meta["synced_at"] == before
    assert persisted.meta["synced_keys"] == ["AAA"]


def test_yahoo_wide_outage_cannot_trigger_unbounded_broker_requests(monkeypatch):
    p = data.YahooProvider(Config())
    monkeypatch.setattr(p, "_get_chunk", lambda *_: {})

    def unexpected(*_):
        pytest.fail("Wide Yahoo outage attempted per-symbol broker fallback")

    monkeypatch.setattr(data, "UpstoxProvider", unexpected)
    assert p.fetch([instrument(f"S{i}") for i in range(101)], "2026-11-17", "2026-11-19") == {}


def test_provider_cancellation_interrupts_quota_wait(monkeypatch):
    stopped = Event()
    monkeypatch.setattr(data, "_CANCEL_CHECKER", stopped.is_set)
    sleeps = []

    def stop_on_sleep(seconds):
        sleeps.append(seconds)
        stopped.set()

    monkeypatch.setattr(ratelimit.time, "sleep", stop_on_sleep)
    limiter = ratelimit.TokenBucketLimiter(name="test", max_rate_per_sec=1, burst_capacity=1)
    limiter.penalize_429(retry_after_sec=120)
    with pytest.raises(data.MarketDataCancelled):
        limiter.acquire(cancel_check=data.check_job_cancelled)
    assert sleeps == [0.25]


def test_rejected_upstox_session_is_not_retried_for_every_symbol(monkeypatch):
    provider = data.UpstoxProvider(Config())
    calls = []

    def reject(*args, **kwargs):
        calls.append(args)
        return SimpleNamespace(status_code=401)

    monkeypatch.setattr("requests.get", reject)
    monkeypatch.setattr(provider.limiter, "acquire", lambda **_: None)
    for symbol in ("AAA", "BBB"):
        assert provider._get(symbol, "days", "1", "2026-11-18", "2026-11-17") == []
    assert len(calls) == 1


def test_force_stop_keeps_running_worker_ownership(monkeypatch):
    import api

    cancellation = Event()
    monkeypatch.setattr(api, "TASKS", {"scan": "current"})
    monkeypatch.setattr(api, "THREADS", {"scan": SimpleNamespace(is_alive=lambda: True)})
    monkeypatch.setattr(api, "CANCEL_EVENTS", {"scan": cancellation})
    monkeypatch.setattr(api, "J", {"scan": {"state": "running", "ver": 7}})
    assert api.stop_running_job("scan", force=True)["state"] == "stopping"
    assert api.stop_running_job("scan")["state"] == "stopping"
    assert api.TASKS == {"scan": "current"}
    assert api.J["scan"]["ver"] == 7
    assert cancellation.is_set()


def test_quote_filter_checks_relevant_paper_risk_without_write_path(monkeypatch, tmp_path):
    import api

    monkeypatch.setattr(api, "DB", tmp_path / "test-pulse.sqlite3")
    monkeypatch.setenv("CASH_PAPER_AUTO_MATCH", "1")
    monkeypatch.setattr(api, "hub", SimpleNamespace(active=True, broker=SimpleNamespace(jwt="test")))
    monkeypatch.setattr(api, "PAPER_MATCH_TOKEN_SYMBOL", {"1": "AAA"})
    matches = []
    monkeypatch.setattr(api, "reconcile_paper", lambda: matches.append(True))
    api._connect().close()

    def unexpected():
        pytest.fail("Quote filter attempted the writable SQLite initialization path")

    monkeypatch.setattr(api, "_connect", unexpected)
    tick = {"_trusted_feed": True, "token": "1", "timestamp": NOW.isoformat()}
    api._auto_cash_paper_matching(tick)
    assert not matches
    with closing(api.sqlite3.connect(api.DB)) as con, con:
        con.execute(
            "INSERT INTO paper_positions (exchange,symbol,qty,avg_price,realized_pnl,fees_paid,sector,updated,stoploss) "
            "VALUES ('NSE','AAA',1,101,0,0,'Test','2026-11-18',100)"
        )
    api._auto_cash_paper_matching(tick)
    assert matches == [True]
