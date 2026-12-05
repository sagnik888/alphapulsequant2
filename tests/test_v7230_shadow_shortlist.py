"""Regression fixtures only. No market or profitability evidence."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sqlite3
from threading import Event
import time
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

import api
import cash_shortlist as shortlist
from cash_shortlist_validation import VARIANTS, _event, evaluate, evaluate_holdout, evaluate_shadow
from swingscreener import intraday, meanrev, service
from swingscreener.config import Config
from swingscreener.screen import build_features


def _bars(index, closes, volumes=10_000):
    return pd.DataFrame({"open": closes, "high": closes + 1, "low": closes - 1,
                         "close": closes, "volume": volumes}, index=index)


def test_intraday_stale_missing_bar_and_no_forced_action():
    days = pd.bdate_range(end="2026-11-18", periods=5)
    index = pd.DatetimeIndex([day + pd.Timedelta(minutes=555 + 15 * i) for day in days for i in range(25)])
    bars = _bars(index, np.linspace(95., 101., len(index)))
    now = pd.Timestamp("2026-11-18 10:34", tz="Asia/Kolkata")
    row = intraday.analyze(bars, now, require_current_session=True)
    assert row["bar_time"] == "10:15"
    assert row["complete_session_prefix"]
    assert intraday.analyze(bars[bars.index.date < now.date()], now, require_current_session=True) is None
    assert intraday.analyze(bars, now + pd.Timedelta(days=1), require_current_session=True) is None
    missing = bars.drop(pd.Timestamp("2026-11-18 09:30"))
    assert intraday.analyze(missing, now)["orb"] == "UNAVAILABLE"
    with patch.object(intraday, "label", return_value=None):
        result, _ = intraday.scan_intraday(None, [], {}, Config(), now, {"TEST": bars})
        assert result.empty
        result, _ = intraday.scan_intraday(None, [], {}, Config(), now, {"TEST": bars}, include_active_fallback=True)
        assert result.iloc[0]["side"] == "NEUTRAL"
        assert result.iloc[0]["daily_trend"] == "unknown"


def test_prior_trend_and_intraday_labels_are_causal():
    days = pd.bdate_range(end="2026-11-18", periods=70)
    index = pd.DatetimeIndex([day + pd.Timedelta(minutes=555 + 15 * i) for day in days for i in range(25)])
    bars = _bars(index, np.linspace(100, 130, len(index)))
    before = intraday.prior_session_trend(bars)
    bars.loc[bars.index.normalize() == days[-1], "close"] = 1.0
    assert np.array_equal(before, intraday.prior_session_trend(bars))
    assert before[-1] == "up"
    frame = intraday._series_features(bars.iloc[-25:].drop(index[-23]))
    assert np.isnan(intraday.next_open_same_session_returns(frame, (2,))[2].iloc[0])


def test_stale_benchmark_and_bootstrap_proxies_are_unavailable():
    index = pd.bdate_range("2025-01-01", periods=300)
    bars = _bars(index, np.linspace(100., 200., len(index)))
    _, _, regime, _ = build_features({"TEST": bars}, bars.iloc[:-12], None, Config())
    assert regime.iloc[-1]["label"] == "UNKNOWN"
    assert regime.loc[index[-13], "data_status"] == "INDEX_VALID"
    rows = service.build_fallback_snapshot_from_sqlite_bars(
        bundled_cache_path=Path(service.__file__).resolve().parents[1] / "haiku_market_cache.sqlite3")
    assert rows
    assert all(r["beta252"] is None and r["rs_resid"] is None and r["mtf_score"] is None for r in rows)
    assert all(r["w_rsi14"] != round(min(85, max(35, r["rsi14"] + 1.5)), 1) for r in rows)
    assert meanrev.os_score({"ext_atr": -2, "rsi14": 5}) == meanrev.os_score({"ext_atr": -2, "rsi14": 90})


def _live_inputs():
    now = datetime.fromisoformat("2026-11-18T15:16:00+05:30").astimezone(timezone.utc)
    bar_end = now - timedelta(minutes=1)
    # Six independent groups supply peers and allow the cap to be exercised.
    symbols = [f"LONG{i}" for i in range(6)] + [f"PEER{i}" for i in range(6)] + ["BEAR"]
    bars, daily, quotes = [], [], {}
    for i, sym in enumerate(symbols):
        bear = sym == "BEAR"
        peer = sym.startswith("PEER")
        bars.append({"key": sym, "price": 100, "complete_session_prefix": True, "source": "broker",
                     "bar_end_utc": bar_end.isoformat(), "sector": str(i % 6), "day_low": 95 if not bear else 99,
                     "day_high": 101 if not bear else 105, "chg_pct": -3 if bear else 0 if peer else 2,
                     "vwap_atr": -1 if bear else 0 if peer else 1, "rvol_t": 2, "atr": 1,
                     "orb": "DOWN" if bear else "INSIDE" if peer else "UP"})
        daily.append({"symbol": sym, "asof": "2026-11-17", "source": "yahoo", "atr14": 2,
                      "trend": "down" if bear else "up", "turnover_cr": 25,
                      "rs_resid": 25 if bear else 90, "ext_atr": 1, "setup": "BREAKOUT",
                      "overnight_gap_p90_bps": 110, "atr_ratio": .9,
                      "is_triggered": not peer})
        quotes[sym] = (100., now - timedelta(seconds=2))
    return now, {"observations": bars, "rows": [], "meta": {"asked": len(bars)}}, {"snapshot": daily}, quotes


def test_ranker_horizons_stale_clock_caps_and_held_short_distinction():
    now, bars, daily, quotes = _live_inputs()
    result = shortlist.shortlist(bars, daily, quotes, now, holdings={"BEAR": 3})
    assert result["confirmed_live_picks"] == 0
    assert all(len(result["horizons"][h]["buy"]) == 5 for h in shortlist.HORIZONS)
    assert result["horizons"]["intraday"]["sell_held"][0]["quantity_for_cost"] == 3
    assert result["horizons"]["intraday"]["short_candidate"] == []
    no_inventory = shortlist.shortlist(bars, daily, quotes, now)
    assert no_inventory["horizons"]["intraday"]["short_candidate"][0]["symbol"] == "BEAR"
    assert no_inventory["horizons"]["intraday"]["sell_held"] == []
    assert shortlist.shortlist(bars, daily, quotes, now + timedelta(seconds=11))["status"] == "NO_FRESH_AUTHENTICATED_COVERAGE"
    assert all(r["expected_net_bps"] is None for r in no_inventory["horizons"]["intraday"]["buy"])


def test_authenticated_api_capture_is_idempotent_and_journal_private(tmp_path, monkeypatch):
    now, bars, daily, quotes = _live_inputs()
    monkeypatch.setattr(api, "DB", tmp_path / "shadow.sqlite3")
    monkeypatch.setattr(api, "OUT", tmp_path)
    monkeypatch.setitem(api.J, "intra", {"result": bars})
    monkeypatch.setitem(api.J, "scan", {"result": daily})
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now if tz else now.replace(tzinfo=None)
    monkeypatch.setattr(api, "datetime", Clock)
    monkeypatch.setattr(api, "_fresh_authenticated_cash_ticks", lambda ticks, clock: quotes)
    client = TestClient(api.app)
    headers = {"X-AlphaPulse-Token": api._ADMIN_TOKEN}
    assert client.get("/api/equity/shortlist/journal").status_code == 401
    assert client.post("/api/equity/shortlist/capture").status_code == 401
    assert client.get("/api/result/intra").json()["shortlist"]["horizons"]["btst"]["buy"]
    first = client.post("/api/equity/shortlist/capture", headers=headers).json()
    assert first["new_shadow_decisions"] > 0
    assert client.post("/api/equity/shortlist/capture", headers=headers).json()["new_shadow_decisions"] == 0
    log = client.get("/api/equity/shortlist/journal", headers=headers).json()["decisions"]
    assert len(log) == first["new_shadow_decisions"] and log[0]["decision_id"]


def test_watch_refresh_replaces_legacy_result_while_daily_worker_is_stopping(tmp_path, monkeypatch):
    from swingscreener.data import is_job_cancelled

    now, bars, daily, quotes = _live_inputs()
    daily["asof"] = "2026-11-17"
    daily["event_policy"] = api.SCAN_EVENT_POLICY
    current_partial = {"asof": "2026-11-18", "snapshot": []}
    legacy = {"rows": [{"key": "LONG0", "label": "DIP BUY"}], "at": "15:30 IST"}
    monkeypatch.setattr(api, "DB", tmp_path / "shadow.sqlite3")
    monkeypatch.setattr(api, "OUT", tmp_path)
    monkeypatch.setattr(api, "FILES", {k: tmp_path / (k + ".json") for k in api.FILES})
    for field in ("TASKS", "CANCEL_EVENTS", "THREADS"):
        monkeypatch.setattr(api, field, {})
    monkeypatch.setattr(api, "J", {
        "scan": {"result": current_partial, "state": "idle", "msg": "", "ver": 0},
        "intra": {"result": legacy, "state": "idle", "msg": "", "ver": 0},
    })

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now.astimezone(tz) if tz else now.replace(tzinfo=None)

    monkeypatch.setattr(api, "datetime", Clock)
    monkeypatch.setattr(api, "ist_now", lambda: now.astimezone(shortlist.IST))
    monkeypatch.setattr(api, "_fresh_authenticated_cash_ticks", lambda ticks, clock: quotes)
    monkeypatch.setattr(api.signal_contract, "capture", lambda *args, **kwargs: None)
    tokens = {str(i): key for i, key in enumerate(quotes)}
    monkeypatch.setattr(api, "PAPER_MATCH_TOKEN_SYMBOL", tokens)
    broker = SimpleNamespace(jwt="fixture-session")
    monkeypatch.setattr(api.hub, "broker", broker)
    monkeypatch.setattr(api.hub, "active", True)
    monkeypatch.setattr(api.hub, "watch", [{"exchange": "NSE", "token": key} for key in tokens] +
                        [{"exchange": "NSE", "token": "index"}])

    def intraday_fetch(cfg, *, watch_symbols, cash_session, **kwargs):
        assert watch_symbols == list(quotes)
        assert cash_session == (broker, {symbol: token for token, symbol in tokens.items()})
        assert cfg.providers[0] == "angelone"
        assert not is_job_cancelled()
        return bars

    monkeypatch.setattr(api.service, "intraday", intraday_fetch)
    started, release = Event(), Event()

    def active_daily(_params):
        started.set()
        assert release.wait(timeout=10)
        assert is_job_cancelled()
        return current_partial

    monkeypatch.setitem(api.FUNCTIONS, "scan", active_daily)
    with closing(api._connect()) as con, con:
        con.executemany(
            "INSERT INTO runs VALUES (?, 'scan', ?, 'done', '{}', ?, NULL)",
            [("partial", "2026-11-17T09:50:00+00:00", api._json({**daily, "snapshot": []})),
             ("completed", "2026-11-17T10:10:00+00:00", api._json(daily)),
             ("current", "2026-11-18T05:10:00+00:00", api._json(current_partial))],
        )
        con.execute(
            "INSERT INTO paper_positions (exchange,symbol,qty,avg_price,realized_pnl,fees_paid,sector,updated) "
            "VALUES ('NSE','BEAR-EQ',3,100,0,0,'Test','2026-11-18')"
        )
    client = TestClient(api.app)
    auth = {"X-AlphaPulse-Token": api._ADMIN_TOKEN}
    assert client.get("/api/result/intra").json()["shortlist"]["status"] == "RESCAN_REQUIRED_FOR_BAR_PROVENANCE"
    assert client.get("/api/equity/shortlist", headers=auth).json()["status"] == "RESCAN_REQUIRED_FOR_BAR_PROVENANCE"
    assert client.post("/api/run/scan", headers=auth, json={}).status_code == 200
    workers = list(api.THREADS.values())
    try:
        assert started.wait(timeout=3)
        assert client.post("/api/stop/scan", headers=auth).json()["state"] == "stopping"
        assert client.post("/api/run/intra", headers=auth, json={"watch_only": True}).status_code == 200
        workers.extend(api.THREADS.values())
        deadline = time.monotonic() + 5
        while api.J["intra"]["state"] == "running" and time.monotonic() < deadline:
            time.sleep(.02)
        assert api.J["intra"]["state"] == "done", api.J["intra"]["msg"]
        assert api.J["scan"]["state"] == "stopping"
        saved = api._load_json(api.FILES["intra"])
        assert len(saved["observations"]) == len(quotes)
        context = saved["daily_context"]
        assert context["event_policy"] == api.SCAN_EVENT_POLICY
        assert [row["symbol"] for row in context["snapshot"]] == [row["symbol"] for row in daily["snapshot"]]
        public = client.get("/api/result/intra").json()
        assert "daily_context" not in public and "observations" not in public
        assert public["shortlist"]["coverage"]["fresh_authenticated_quotes"] == len(quotes)
        assert public["shortlist"]["horizons"]["btst"]["buy"]
        assert not public["shortlist"]["horizons"]["intraday"]["sell_held"]
        authorized = client.get("/api/result/intra", headers=auth).json()["shortlist"]
        assert authorized["horizons"]["intraday"]["sell_held"][0]["symbol"] == "BEAR"
    finally:
        release.set()
        for worker in set(workers):
            worker.join(timeout=3)
    assert api.J["scan"]["state"] == "idle"


def test_watch_scan_limits_provider_and_sqlite_reads_to_mapped_cash_symbols(tmp_path, monkeypatch):
    from swingscreener.universe import Instrument

    instruments = [Instrument("AAA", "A", "AAA", None, None, "Large Cap", 5000),
                   Instrument("BBB", "B", "BBB", None, None, "Large Cap", 5000)]
    calls = []
    monkeypatch.setattr(service, "load_universe", lambda _: (instruments, {}, {}))
    chain = SimpleNamespace(fetch_intraday=lambda inst, *args, **kwargs: calls.append(("provider", [i.key for i in inst], kwargs)) or {})
    monkeypatch.setattr(service, "build_chain", lambda *args: chain)
    monkeypatch.setattr(service, "_load_sqlite_bars", lambda key, *args, **kwargs: calls.append(("sqlite", key)))
    result = service.intraday(Config(cache_dir=str(tmp_path)), watch_symbols=["BBB", "UNKNOWN"])
    assert calls == [("provider", ["BBB"], {"prefer_current_15m": True}), ("sqlite", "BBB")]
    assert result["meta"] == {"fetched": 0, "asked": 1, "scope": "BROKER_WATCH"}
    assert result["observations"] == []


def test_watch_scan_reuses_authenticated_candle_session(tmp_path, monkeypatch):
    from swingscreener import data
    from swingscreener.universe import Instrument

    cfg = Config(cache_dir=str(tmp_path), providers=("angelone",))
    inst = Instrument("AAA", "A", "AAA", None, None, "Large Cap", 5000)
    provider = data.AngelOneProvider(cfg)
    monkeypatch.setattr(service, "load_universe", lambda _: ([inst], {}, {}))
    monkeypatch.setattr(service, "build_chain", lambda *args: data.Chain([provider]))
    monkeypatch.setattr(service, "_load_sqlite_bars", lambda *args, **kwargs: None)
    monkeypatch.setattr(provider.limiter, "acquire", lambda **kwargs: None)
    calls = []

    def historical(exchange, token, interval, *dates):
        calls.append((exchange, token, interval))
        return []

    service.intraday(cfg, watch_symbols=["AAA"], cash_session=(SimpleNamespace(historical=historical), {"AAA": "123"}))
    assert calls == [("NSE", "123", "FIFTEEN_MINUTE")]


def test_watch_provider_fallback_replaces_stale_or_incomplete_bars(monkeypatch):
    from swingscreener import data

    now = datetime.fromisoformat("2026-11-18T10:32:00+05:30")
    monkeypatch.setattr(data, "ist_now", lambda: now)
    days = pd.bdate_range(end="2026-11-18", periods=4)
    index = pd.DatetimeIndex([day + pd.Timedelta(minutes=555 + 15 * i) for day in days for i in range(25)])
    frame = _bars(index, np.linspace(95., 101., len(index)))
    frame = frame.loc[frame.index <= "2026-11-18T10:15:00"]
    incomplete = frame.drop(pd.Timestamp("2026-11-18 09:30"))
    calls = []

    def fallback(inst, *args):
        calls.append([i.key for i in inst])
        return {"BBB": frame}

    chain = data.Chain([SimpleNamespace(name="broker", fetch_intraday=lambda *args: {"AAA": frame, "BBB": incomplete}),
                        SimpleNamespace(name="fallback", fetch_intraday=fallback)])
    raw = chain.fetch_intraday([SimpleNamespace(key="AAA"), SimpleNamespace(key="BBB")], prefer_current_15m=True)
    assert calls == [["BBB"]]
    assert raw["BBB"].equals(frame)
    assert chain.intraday_source_map == {"AAA": "broker", "BBB": "fallback"}


def _quote(day, hm, px):
    at = day + "T" + hm + ":00+05:30"
    return {"at": at, "received_at": at, "bid": px - .01, "ask": px + .01, "bid_size": 2000, "ask_size": 2000}


def _packet():
    days = pd.bdate_range("2026-07-01", periods=80).strftime("%Y-%m-%d").tolist()
    rows = []
    for i, day in enumerate(days[:-5]):
        for horizon, hold, hh, next_hh in (("intraday", 0, "10:00", "11:00"),
                                           ("btst", 1, "15:15", "09:30"),
                                           ("swing", 3, "10:00", "11:00")):
            hour, minute = map(int, hh.split(":"))
            for j in range(3):
                rows.append({"horizon": horizon, "side": "buy", "symbol": f"TEST{j}", "sector": str(j),
                             "setup": "FIXTURE", "signal_at": day + f"T{hh}:00+05:30",
                             "features_available_at": day + f"T{hh}:00+05:30",
                             "entry_quote": _quote(day, f"{hour:02}:{minute+1:02}", 100),
                             "exit_quote": _quote(days[i + hold], next_hh, 100.5 + j * .3),
                             "marks": [_quote(d, "15:29", 100.1) for d in days[i:i+hold]],
                             "features": dict(zip(shortlist.FEATURES, (j, 1.5, .2 * j, 1.2, 100)))})
    return {"sessions": days, "corporate_actions": [], "base_friction_bps": 3,
            "stress_friction_bps": 15, "candidates": rows,
            "source": {"name": "Test fixture", **{k: "0" * 64 for k in
               ("security_master_sha256", "corporate_actions_sha256", "quote_tape_sha256", "features_sha256")}}}


def test_validation_purges_folds_leaves_holdout_sealed_and_marks_nav():
    packet = _packet()
    result = evaluate(packet)
    assert result["holdout_events"] > 0 and result["holdout_scored"] is False
    heldout = evaluate_holdout(packet, result)
    assert heldout["status"] == "HOLDOUT_OPENED_REVIEW_REQUIRED"
    for horizon in shortlist.HORIZONS:
        out = result["horizons"][horizon]
        assert heldout["horizons"][horizon]["variant"] == out["frozen_variant"]
        assert out["status"] == "COMPUTED" and set(out["variants"]) == set(VARIANTS)
        for fold in out["folds"]:
            assert fold["train_last_exit"][:10] < fold["test_start"]
        metrics = out["variants"]["ridge"]
        assert metrics["base"]["trades"] > 0
        assert metrics["stress"]["nav_inr"] < metrics["base"]["nav_inr"]
    packet["candidates"][-1]["exit_quote"] = {}
    second = evaluate(packet)
    assert second["horizons"] == result["horizons"]
    assert second["sealed_holdout_sha256"] != result["sealed_holdout_sha256"]
    with pytest.raises(ValueError, match="Frozen report"):
        evaluate_holdout(packet, result)


def test_shortlist_selection_cannot_see_realized_fees():
    from datetime import date
    from cash_shortlist_validation import _add_state, _event, _predictions

    packet = _packet()
    index = {date.fromisoformat(day): i for i, day in enumerate(packet["sessions"])}
    events = [_event(raw, index, {}) for raw in packet["candidates"] if raw["horizon"] == "intraday"]
    _add_state(events)
    train, test = events[:30], events[30:36]
    changed_fills = [{**row, "fees": row["fees"] + 100, "gross": -100} for row in test]
    for variant in VARIANTS:
        np.testing.assert_allclose(_predictions(variant, train, test, 3),
                                   _predictions(variant, train, changed_fills, 3))


def test_validation_corporate_adjustment_and_future_feature_rejection():
    packet = _packet()
    raw = next(r for r in packet["candidates"] if r["horizon"] == "btst")
    next_day = datetime.fromisoformat(packet["sessions"][1]).date()
    raw["exit_quote"] = _quote(packet["sessions"][1], "09:30", 50.25)
    sessions = {datetime.fromisoformat(d).date(): i for i, d in enumerate(packet["sessions"])}
    rec = _event(raw, sessions, {raw["symbol"]: [(next_day, 2., 0.)]})
    assert 40 < rec["gross"] < 50
    raw["features_available_at"] = raw["entry_quote"]["at"]
    with pytest.raises(ValueError, match="Features must be available"):
        _event(raw, sessions, {})


def test_forward_outcome_must_join_frozen_shadow_decision():
    packet = _packet()
    raw = packet["candidates"][0]
    signal = shortlist.timestamp(raw["signal_at"])
    captured = signal + timedelta(seconds=5)
    entry = shortlist.timestamp(raw["entry_quote"]["at"])
    with closing(sqlite3.connect(":memory:")) as connection:
        row = {k: raw[k] for k in ("horizon", "side", "symbol", "sector", "setup", "signal_at", "features")}
        row.update(entry_low=99.0, entry_high=101.0, quantity_for_cost=1000)
        row["expires_at"] = (entry + timedelta(seconds=1)).isoformat()
        result = {"asof": captured.isoformat(), "horizons": {"intraday": {"buy": [row]}}}
        assert shortlist.record_shadow(connection, result) == 1
        raw["decision_id"] = connection.execute("SELECT decision_id FROM cash_shortlist_shadow").fetchone()[0]
        report = evaluate_shadow(connection, {**packet, "candidates": [raw]})
        assert report["observed_outcomes"] == 1 and report["closed_simulated_trades"] == 1
        assert report["meets_duration_and_count"] is False
        raw["features"] = {**raw["features"], "strength": 100}
        with pytest.raises(ValueError, match="frozen"):
            evaluate_shadow(connection, {**packet, "candidates": [raw]})


def test_shortlist_explains_each_gate_and_empty_inventory():
    now, bars, daily, quotes = _live_inputs()
    result = shortlist.shortlist(bars, {}, quotes, now, holdings={})
    assert result["blockers"]["intraday"]["buy"]["NO_DATED_DAILY_CONTEXT"] == len(quotes)
    assert result["blockers"]["intraday"]["sell_held"]["NO_PAPER_HOLDINGS"] == len(quotes)
    for row in daily["snapshot"]:
        row.pop("overnight_gap_p90_bps")
    result = shortlist.shortlist(bars, daily, quotes, now)
    assert result["blockers"]["btst"]["buy"]["OVERNIGHT_GAP_GATE"] == len(quotes)
    assert result["blockers"]["btst"]["sell_held"]["PAPER_INVENTORY_NOT_LOADED"] == len(quotes)
    assert shortlist.shortlist({}, daily, quotes, now)["status"] == "NO_CURRENT_COMPLETED_BARS"


def test_quote_replay_shared_rules_and_no_future_catalyst():
    from cash_quote_replay import evaluate_quote_tape
    from swingscreener.sessions import IST, is_regular_session
    now, bars, daily, quotes = _live_inputs()
    days = [day.date() for day in pd.date_range("2026-10-07", "2026-11-27") if is_regular_session(day.date())]
    start = days.index(now.astimezone(IST).date())
    assert start >= int(len(days) * .8)

    def entry_at(clock, px):
        return {"at": clock.isoformat(), "received_at": clock.isoformat(), "bid": px - .01, "ask": px + .01,
                "bid_size": 2000, "ask_size": 2000}

    def same_day(i, h, m):
        return datetime.combine(days[i], datetime.min.time(), IST).replace(hour=h, minute=m, second=1)

    tape = {}
    for symbol, (price, traded) in quotes.items():
        first = {**entry_at(now, price), "last": price, "last_at": traded.isoformat()}
        better = 102 if symbol == "LONG5" else 101
        tape[symbol] = [first, entry_at(now + timedelta(seconds=2), price),
                        entry_at(same_day(start, 15, 25), better),
                        entry_at(same_day(start + 1, 9, 30), better),
                        entry_at(same_day(start + 1, 15, 25), better),
                        entry_at(same_day(start + 2, 15, 25), better),
                        entry_at(same_day(start + 3, 15, 15), better)]
    catalysts = [
        {"event_id": "filing-1", "symbol": "LONG5", "kind": "earnings", "signed_score": 1,
         "source_ref": "TEST FIXTURE", "published_at": (now - timedelta(minutes=10)).isoformat(),
         "received_at": (now - timedelta(minutes=9)).isoformat()},
        {"event_id": "filing-2", "symbol": "LONG5", "kind": "other", "signed_score": 1,
         "source_ref": "TEST FIXTURE", "published_at": (now - timedelta(minutes=10)).isoformat(),
         "received_at": (now + timedelta(seconds=1)).isoformat()},
    ]
    packet = {"source": {"name": "TEST FIXTURE", **{f"{prefix}_sha256": "a" * 64 for prefix in
              ("quote_tape", "decision_frames", "corporate_actions", "catalyst_tape")}},
              "sessions": [day.isoformat() for day in days], "corporate_actions": [],
              "base_friction_bps": 1, "stress_friction_bps": 15, "catalysts": catalysts, "quote_tape": tape,
              "frames": [{"at": now.isoformat(), "available_at": now.isoformat(), "intraday": bars, "daily": daily}]}
    out = evaluate_quote_tape(packet)
    assert out["status"] == "REPLAY_REVIEW_REQUIRED"
    live = shortlist.shortlist(bars, daily, quotes, now)["horizons"]
    for horizon in shortlist.HORIZONS:
        r = out["horizons"][horizon]
        assert r["baseline"]["base"]["trades"] == sum(len(rows) for rows in live[horizon].values())
        assert r["earnings"]["stress"]["nav_inr"] > r["baseline"]["stress"]["nav_inr"]
        assert r["other"]["stress"] == r["baseline"]["stress"]
        assert r["earnings"]["comparison_status"] == "INSUFFICIENT_HOLDOUT"
    tape["LONG0"][1]["bid"] = 101
    with pytest.raises(ValueError, match="crossed execution quote"):
        evaluate_quote_tape(packet)
    assert evaluate_quote_tape({})["status"] == "MISSING_OBSERVED_BOOKS_OR_DECISION_FRAMES"
