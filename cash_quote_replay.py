"""Replay the shortlist with observed books and point-in-time catalyst rankings."""
from bisect import bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
import re

from cash_shortlist import HORIZONS, number, shortlist, timestamp
from cash_shortlist_validation import (
    _block_lower, _event, _parse_actions, _quote, _replay, _required_number,
)
from swingscreener.sessions import IST, market_open

ARMS = ("baseline", "earnings", "other", "combined")
BOOK_WINDOW = timedelta(minutes=2)
CATALYST_WINDOW = timedelta(days=3)


@dataclass
class Tape:
    receipts: list
    books: list
    last_trades: list

    @classmethod
    def parse(cls, rows):
        receipts, trades = [], []
        latest_trade = None
        for row in rows:
            received, _, _ = _quote(row, short=False, entry=True)
            _quote(row, short=False, entry=False)
            if receipts and received <= receipts[-1]:
                raise ValueError("Each symbol's book receipts must be strictly chronological")
            if row.get("last") is not None:
                price = _required_number(row["last"], "last trade", 0.01)
                traded_at = timestamp(row["last_at"])
                if traded_at > timestamp(row["at"]):
                    raise ValueError("Last trade is later than its book observation")
                if latest_trade is None or traded_at >= latest_trade[1]:
                    latest_trade = (price, traded_at)
            receipts.append(received)
            trades.append(latest_trade)
        return cls(receipts, rows, trades)

    def asof_trade(self, clock):
        index = bisect_right(self.receipts, clock) - 1
        return self.last_trades[index] if index >= 0 else None

    def after(self, target, deadline):
        start = bisect_right(self.receipts, target)
        for index in range(start, len(self.receipts)):
            if self.receipts[index] >= deadline:
                break
            quote = self.books[index]
            if timestamp(quote["at"]) > target:
                return quote
        return None


def _catalysts(rows):
    seen = set()
    events = defaultdict(list)
    for row in rows:
        ident, symbol, kind = row["event_id"], row["symbol"], row["kind"]
        published, received = timestamp(row["published_at"]), timestamp(row["received_at"])
        score = _required_number(row["signed_score"], "catalyst score")
        if (not ident or ident in seen or not symbol or kind not in ("earnings", "other")
                or received < published or abs(score) > 1 or not str(row.get("source_ref") or "").strip()):
            raise ValueError("Invalid catalyst identity, timestamps, source or signed score")
        seen.add(ident)
        events[symbol].append((received, published, ident, kind, score))
    return {symbol: sorted(items) for symbol, items in events.items()}


def _adjuster(events, arm):
    def adjust(symbol, direction, now):
        latest = {}
        for received, published, _, kind, score in events.get(symbol, ()):
            if received > now:
                break
            if now - published > CATALYST_WINDOW or arm not in ("combined", kind):
                continue
            if kind not in latest or published >= latest[kind][0]:
                latest[kind] = (published, score)
        return 2 * direction * max(-1, min(1, sum(score for _, score in latest.values())))
    return adjust


def _local(day, hour, minute):
    return datetime.combine(day, time(hour, minute), IST)


def _execution(row, tape, now, days, index, actions):
    """Use the first observed book after each fixed decision or exit time."""
    day = now.astimezone(IST).date()
    horizon = row["horizon"]
    day_i = index[day]
    length = {"intraday": 0, "btst": 1, "swing": 3}[horizon]
    if day_i + length >= len(days):
        return None, "INSUFFICIENT_FUTURE_SESSIONS"
    exit_day = days[day_i + length]
    entry = tape.after(now, min(timestamp(row["expires_at"]), _local(day, 15, 30)))
    if entry is None:
        return None, "NO_ENTRY_BOOK_BEFORE_EXPIRY"
    short = row["side"] != "buy"
    entry_at, entry_price, _ = _quote(entry, short=short, entry=True)
    if not row["entry_low"] <= entry_price <= row["entry_high"]:
        return None, "EXECUTABLE_ENTRY_OUTSIDE_BAND"
    if horizon == "intraday":
        target = min(now + timedelta(minutes=30), _local(day, 15, 25))
    elif horizon == "btst":
        target = _local(exit_day, 9, 30)
    else:
        target = _local(exit_day, 15, 15)
    if target <= entry_at:
        return None, "EXIT_WINDOW_ELAPSED"
    exit_quote = tape.after(target, target + BOOK_WINDOW)
    if exit_quote is None:
        return None, "NO_SCHEDULED_EXIT_BOOK"
    marks = []
    for mark_day in days[day_i:day_i + length]:
        mark_at = max(_local(mark_day, 15, 25), entry_at)
        mark = tape.after(mark_at, _local(mark_day, 15, 30))
        if mark is None:
            return None, "MISSING_CLOSING_MARK"
        marks.append(mark)
    event = {**row, "signal_at": now.isoformat(), "features_available_at": now.isoformat(),
             "entry_quote": entry, "exit_quote": exit_quote, "marks": marks,
             "quantity_limit": row["quantity_for_cost"]}
    if row["side"] == "sell_held":
        event["held_qty"] = row["quantity_for_cost"]
    try:
        return _event(event, index, actions), None
    except ValueError:
        return None, "SIZE_ACTION_OR_EXECUTION_DATA_GATE"


def evaluate_quote_tape(packet):
    """Compare fixed ranking variants on the same chronological holdout."""
    source = packet.get("source") or {}
    if not packet.get("quote_tape") or not packet.get("frames"):
        return {"status": "MISSING_OBSERVED_BOOKS_OR_DECISION_FRAMES", "live_certified": False}
    hashes = ("quote_tape_sha256", "decision_frames_sha256", "corporate_actions_sha256")
    if packet.get("catalysts"):
        hashes += ("catalyst_tape_sha256",)
    if not str(source.get("name") or "").strip() or any(
        not re.fullmatch(r"[0-9a-f]{64}", str(source.get(key, ""))) for key in hashes
    ):
        raise ValueError("Supply source name and evidence hashes")
    days = [date.fromisoformat(day) for day in packet["sessions"]]
    if len(days) < 2 or days != sorted(set(days)):
        raise ValueError("Supply ordered unique replay sessions")
    index = {day: i for i, day in enumerate(days)}
    start = int(len(days) * .8)
    tape = {symbol: Tape.parse(rows) for symbol, rows in packet["quote_tape"].items()}
    actions = _parse_actions(packet["corporate_actions"])
    catalysts = _catalysts(packet.get("catalysts", []))
    base = _required_number(packet["base_friction_bps"], "base slippage", 0)
    stress = _required_number(packet["stress_friction_bps"], "stress slippage", base)
    if stress > 1_000:
        raise ValueError("Stress slippage exceeds 1000 bps")
    adjusters = {arm: _adjuster(catalysts, arm) for arm in ARMS[1:]}
    executed = {arm: defaultdict(list) for arm in ARMS}
    decisions = {arm: set() for arm in ARMS}
    unobtainable = {arm: defaultdict(Counter) for arm in ARMS}
    processed, last = 0, None
    observed_days = set()
    for frame in packet["frames"]:
        now = timestamp(frame["at"])
        if last is not None and now <= last:
            raise ValueError("Decision frames must be strictly chronological")
        last = now
        day = now.astimezone(IST).date()
        if day not in index or not market_open(now) or timestamp(frame["available_at"]) > now:
            raise ValueError("Decision frame requires an open session and as-of inputs")
        if index[day] < start:
            continue
        processed += 1
        observed_days.add(day)
        intraday = frame["intraday"]
        keys = {row["key"] for row in intraday["observations"]}
        quotes = {symbol: q for symbol in keys & tape.keys() if (q := tape[symbol].asof_trade(now))}
        for arm in ARMS if catalysts else ("baseline",):
            result = shortlist(intraday, frame["daily"], quotes, now, holdings=frame.get("holdings"),
                               rank_adjustment=adjusters.get(arm))
            for horizon, groups in result["horizons"].items():
                for picks in groups.values():
                    for row in picks:
                        key = (horizon, row["side"], row["symbol"], row["setup"], row["signal_at"])
                        if key in decisions[arm]:
                            continue
                        decisions[arm].add(key)
                        event, reason = _execution(row, tape[row["symbol"]], now, days, index, actions)
                        if event:
                            executed[arm][horizon].append((event, 1))
                        else:
                            unobtainable[arm][horizon][reason] += 1

    reports = {}
    for horizon in HORIZONS:
        reports[horizon] = {}
        for arm in ARMS if catalysts else ("baseline",):
            trades = executed[arm][horizon]
            normal, _ = _replay(trades, days[start:], base, preselected=True)
            stressed, returns = _replay(trades, days[start:], stress, preselected=True)
            rep = {"base": normal, "stress": stressed, "observed_outcomes": len(trades),
                   "unresolved_outcomes": dict(unobtainable[arm][horizon])}
            if arm == "baseline":
                reference = returns
                ref_trades = stressed["trades"]
                reference_unresolved = bool(rep["unresolved_outcomes"])
            else:
                diff = returns - reference
                comparable = not reference_unresolved and not rep["unresolved_outcomes"]
                enough = comparable and len(observed_days) >= 20 and min(ref_trades, stressed["trades"]) >= 30
                rep["incremental_stress_bps_per_day"] = float(diff.mean() * 10_000)
                rep["selection_adjusted_lower_bps_per_day"] = _block_lower(diff, 9) if enough else None
                rep["comparison_status"] = ("COMPUTED" if enough else
                                            "INSUFFICIENT_HOLDOUT" if comparable else "UNRESOLVED_EXECUTION_OUTCOMES")
            reports[horizon][arm] = rep
    measured = any(report["baseline"]["observed_outcomes"] for report in reports.values())
    return {"status": "REPLAY_REVIEW_REQUIRED" if measured else "NO_OBSERVABLE_SHORTLIST_OUTCOMES",
            "holdout_start": days[start].isoformat(), "holdout_frames": processed,
            "holdout_decision_sessions": len(observed_days),
            "catalyst_status": "PAIRED_HOLDOUT" if catalysts else "MISSING_TIMESTAMPED_CATALYSTS",
            "horizons": reports, "source_independently_verified": False, "live_certified": False}
