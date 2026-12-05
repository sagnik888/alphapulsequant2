"""Offline replay of observed quotes and point-in-time candidate features."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, time, timedelta
import hashlib
import json
import math
import re

import numpy as np

from cash_fee_schedule import EFFECTIVE_FROM
from cash_shortlist import (
    FEATURES, GROUPS, HORIZONS, MODEL_VERSION, MAX_PER_SECTOR, NOTIONAL_INR, SLOTS,
    baseline_score, fee_bps, number, timestamp,
)
from swingscreener.sessions import IST

VARIANTS = ("rules", "ridge", "boosted_stumps", "state_space_ridge")
INITIAL_NAV = 1_000_000.0


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _required_number(value, name, minimum=None):
    result = number(value)
    if result is None or (minimum is not None and result < minimum):
        raise ValueError("Invalid " + name)
    return result


def _integer(value, name, minimum=1):
    if type(value) is not int or value < minimum:
        raise ValueError("Invalid " + name)
    return value


def _quote(raw, *, short, entry):
    at = timestamp(raw["at"])
    received = timestamp(raw["received_at"])
    bid, ask = (_required_number(raw[side], side, 0.01) for side in ("bid", "ask"))
    if not at <= received <= at + timedelta(seconds=10) or bid > ask:
        raise ValueError("Stale, future or crossed execution quote")
    side = "ask" if short != entry else "bid"
    return received, ask if side == "ask" else bid, _integer(raw[side + "_size"], side + " size")


def _adjustments(actions, symbol, entry_day, exit_day):
    shares, distributions = 1.0, 0.0
    for action in actions.get(symbol, ()):
        ex, ratio, dividend = action
        if entry_day < ex <= exit_day:
            distributions += shares * dividend
            shares *= ratio
    return shares, distributions


def _parse_actions(rows):
    actions = defaultdict(list)
    seen = set()
    for item in rows:
        ex = date.fromisoformat(item["ex_date"])
        published = timestamp(item["published_at"]).astimezone(IST)
        if published.date() >= ex:
            raise ValueError("Corporate action must be dated before its effective session")
        key = (item["symbol"], ex)
        if key in seen:
            raise ValueError("Supply one normalized corporate action per symbol and session")
        seen.add(key)
        actions[key[0]].append((ex, _required_number(item["share_multiplier"], "share multiplier", 0.001),
                               _required_number(item["cash_per_old_share"], "distribution", 0)))
    return {sym: sorted(rows) for sym, rows in actions.items()}


def _event(raw, session_index, actions):
    horizon, side, sym = raw["horizon"], raw["side"], raw["symbol"]
    if horizon not in GROUPS or side not in GROUPS[horizon] or not re.fullmatch(r"[A-Z0-9&._-]{1,32}", sym):
        raise ValueError("Invalid horizon, side or symbol")
    short = side != "buy"
    signal = timestamp(raw["signal_at"])
    observed = timestamp(raw["features_available_at"])
    entry, entry_price, entry_size = _quote(raw["entry_quote"], short=short, entry=True)
    exit_at, exit_price, exit_size = _quote(raw["exit_quote"], short=short, entry=False)
    day, entry_day, exit_day = (ts.astimezone(IST).date() for ts in (signal, entry, exit_at))
    entry_stamp = timestamp(raw["entry_quote"]["at"])
    exit_stamp = timestamp(raw["exit_quote"]["at"])
    if not observed <= signal < entry_stamp <= entry < min(signal + timedelta(minutes=15), exit_at) or exit_stamp <= entry:
        raise ValueError("Features must be available at signal and execution must follow signal within 15 minutes")
    if entry_day != day or day not in session_index or exit_day not in session_index:
        raise ValueError("Entry and exit must match dated sessions")
    if day < date.fromisoformat(EFFECTIVE_FROM):
        raise ValueError("Entry predates available fee schedule")
    length = session_index[exit_day] - session_index[day]
    if horizon == "intraday" and length != 0:
        raise ValueError("Intraday exit must be in the same session")
    if horizon == "btst" and not (length == 1 and time(15, 15) <= entry.astimezone(IST).time() < time(15, 30)
                                  and time(9, 15) <= exit_at.astimezone(IST).time() < time(9, 45)):
        raise ValueError("BTST requires a pre-close entry and first-30-minute exit next session")
    if horizon == "swing" and not 2 <= length <= 5:
        raise ValueError("Swing exit must be in the next two to five sessions")
    if side == "sell_held":
        held = _integer(raw["held_qty"], "held quantity")
    else:
        held = math.inf
    size_limit = _integer(raw["quantity_limit"], "quantity limit") if "quantity_limit" in raw else math.inf
    quantity = min(int(NOTIONAL_INR / entry_price), entry_size, held, size_limit)
    split, distribution = _adjustments(actions, sym, day, exit_day)
    adjusted_quantity = quantity * split
    if quantity <= 0 or adjusted_quantity != int(adjusted_quantity) or exit_size < adjusted_quantity:
        raise ValueError("Unsupported fractional action or insufficient executable size")
    # Apply delivery tax/brokerage to the actual split-adjusted shares.
    if split == 1:
        fees = fee_bps(entry_price, exit_price, quantity, short=short, intraday=horizon == "intraday")
    else:
        from cash_fee_schedule import calculate_leg
        entry_leg, exit_leg = ("SELL", "BUY") if short else ("BUY", "SELL")
        fees = 10_000 * (calculate_leg(entry_leg, quantity, entry_price, product="DELIVERY")["total"]
                         + calculate_leg(exit_leg, int(adjusted_quantity), exit_price, product="DELIVERY")["total"]) / (quantity * entry_price)
    sign = -1 if short else 1
    gross = sign * (exit_price * split + distribution - entry_price) / entry_price * 10_000
    if not -10_000 < gross < 10_000:
        raise ValueError("Extreme label; check corporate action normalization")
    marks = {}
    for mark in raw.get("marks", []):
        mark_at, px, _ = _quote(mark, short=short, entry=False)
        mark_day = mark_at.astimezone(IST).date()
        if mark_day in marks or not entry <= mark_at < exit_at or mark_day >= exit_day:
            raise ValueError("Duplicate or invalid daily mark")
        multiplier, cash = _adjustments(actions, sym, day, mark_day)
        marks[mark_day] = sign * (px * multiplier + cash - entry_price) / entry_price * 10_000
    if len(marks) != length or any(mark_day not in session_index or
                                    not session_index[day] <= session_index[mark_day] < session_index[exit_day]
                                    for mark_day in marks):
        raise ValueError("Supply one observed liquidation mark per open session")
    features = {key: _required_number(raw["features"][key], key) for key in FEATURES}
    return {"day": day, "signal": signal, "entry": entry, "exit": exit_at, "exit_day": exit_day,
            "entry_price": entry_price, "quantity": quantity,
            "symbol": sym, "sector": str(raw["sector"]), "setup": str(raw["setup"]), "side": side,
            "horizon": horizon, "x": features, "gross": gross, "fees": fees,
            "notional": quantity * entry_price, "marks": marks}


def _ridge(x, y):
    means = x.mean(axis=0)
    scales = x.std(axis=0)
    scales = np.where(scales < 1e-8, 1, scales)
    normalized = (x - means) / scales
    target_mean = float(y.mean())
    weights = np.linalg.solve(normalized.T @ normalized + np.eye(x.shape[1]) * 10,
                              normalized.T @ (y - target_mean))
    return (lambda a: target_mean + ((a - means) / scales) @ weights,
            {"means": means.tolist(), "scales": scales.tolist(), "weights": weights.tolist(),
             "intercept": target_mean})


def _boosted_stumps(x, y):
    """Small deterministic gradient-boosted regression trees."""
    center = float(y.mean())
    fitted = np.full(len(y), center)
    leaves = []
    splits = [(i, threshold, x[:, i] <= threshold) for i in range(x.shape[1])
              for threshold in np.unique(np.quantile(x[:, i], (0.2, 0.4, 0.6, 0.8)))
              if np.count_nonzero(x[:, i] <= threshold) >= 5 and np.count_nonzero(x[:, i] > threshold) >= 5]
    for _ in range(24):
        if not splits:
            break
        residual = y - fitted
        best = None
        for i, threshold, left in splits:
            a, b = float(residual[left].mean()), float(residual[~left].mean())
            fit = np.where(left, a, b)
            loss = float(np.square(residual - fit).sum())
            if best is None or loss < best[0]:
                best = (loss, i, threshold, a * 0.12, b * 0.12, left)
        _, i, threshold, a, b, left = best
        leaves.append((i, threshold, a, b))
        fitted += np.where(left, a, b)

    def predict(a):
        return center + sum(np.where(a[:, i] <= threshold, left, right) for i, threshold, left, right in leaves)

    return predict


def _add_state(rows):
    state = {}
    for row in sorted(rows, key=lambda r: (r["signal"], r["setup"])):
        x = np.array([row["x"][k] for k in FEATURES])
        key = (row["horizon"], row["symbol"], row["side"], row["setup"])
        estimate = 0.3 * x + 0.7 * state[key] if key in state else x
        row["state"] = state[key] = estimate


def _predictions(variant, train, test, friction):
    # A ranking cannot know execution prices or size. Estimate fees at the
    # declared strategy notional using only the known product and direction.
    fee_estimates = {
        (intraday, short): fee_bps(NOTIONAL_INR, NOTIONAL_INR, 1, short=short, intraday=intraday)
        for intraday in (False, True) for short in (False, True)
    }
    fees = [fee_estimates[(row["horizon"] == "intraday", row["side"] != "buy")] for row in test]
    if variant == "rules":
        return [baseline_score(row["x"], fee) for row, fee in zip(test, fees)]
    def design(rows):
        return np.array([r["state"] if variant == "state_space_ridge" else [r["x"][key] for key in FEATURES] for r in rows])
    x = design(train)
    y = np.array([r["gross"] for r in train])
    predict = _boosted_stumps(x, y) if variant == "boosted_stumps" else _ridge(x, y)[0]
    return predict(design(test)) - np.asarray(fees) - friction


def _replay(scored, days, friction, *, preselected=False):
    """Cash reserved at entry, overlapping positions valued at observed marks."""
    nav = INITIAL_NAV
    cash = nav
    open_positions = []
    picks, realized, avoided_returns = [], [], []
    by_day = defaultdict(list)
    for row, score in scored:
        by_day[row["day"]].append((row, score))
    marks = []
    for day in days:
        candidates = defaultdict(list)
        for row, score in by_day[day]:
            if score > 0:
                candidates[row["signal"]].append((row, score))
        events = []
        for at, group in candidates.items():
            counts = Counter()
            sectors = Counter()
            symbols = set()
            for row, score in sorted(group, key=lambda pair: (-pair[1], pair[0]["symbol"], pair[0]["setup"])):
                bucket = row["side"]
                sector = (bucket, row["sector"])
                direction = "buy" if bucket == "buy" else "sell"
                if not preselected and (counts[direction] >= SLOTS or sectors[sector] >= MAX_PER_SECTOR
                                        or row["symbol"] in symbols):
                    continue
                counts[direction] += 1
                sectors[sector] += 1
                symbols.add(row["symbol"])
                if bucket == "sell_held":
                    avoided_returns.append(row["gross"] - row["fees"] - friction)
                else:
                    events.append(row)
        for row in sorted(events, key=lambda r: (r["entry"], r["symbol"])):
            for position in open_positions[:]:
                if position["exit"] <= row["entry"]:
                    net = position["gross"] - position["fees"] - friction
                    cash += position["notional"] * (1 + net / 10_000)
                    realized.append(net)
                    open_positions.remove(position)
            if row["notional"] <= cash and len(open_positions) < 10 and not any(p["symbol"] == row["symbol"] for p in open_positions):
                open_positions.append(row)
                cash -= row["notional"]
                picks.append(row)
        for position in open_positions[:]:
            if position["exit_day"] == day:
                net = position["gross"] - position["fees"] - friction
                cash += position["notional"] * (1 + net / 10_000)
                realized.append(net)
                open_positions.remove(position)
        nav = cash + sum(p["notional"] * (1 + (p["marks"][day] - p["fees"] - friction) / 10_000) for p in open_positions)
        marks.append(nav)
    if open_positions:
        raise ValueError("Replay range must cover all admitted exits")
    curve = np.asarray([INITIAL_NAV, *marks])
    daily = curve[1:] / curve[:-1] - 1
    drawdown = float(np.min(curve / np.maximum.accumulate(curve) - 1))
    return {"trades": len(picks), "net_expectancy_bps": float(np.mean(realized)) if realized else None,
            "hit_rate": float(np.mean(np.asarray(realized) > 0)) if realized else None,
            "coverage_days": len({r["day"] for r in picks}), "nav_inr": round(nav, 2),
            "max_drawdown_pct": round(drawdown * 100, 3),
            "sell_held_comparisons": len(avoided_returns),
            "sell_held_vs_hold_bps": float(np.mean(avoided_returns)) if avoided_returns else None,
            "nav_series": [{"date": d.isoformat(), "nav": round(n, 2)} for d, n in zip(days, marks)]}, daily


def _block_lower(daily, trials):
    if not len(daily):
        return None
    # Calendar-session blocks keep contemporaneous names and serial dependence together.
    width = min(5, len(daily))
    rng = np.random.default_rng(72_030)
    starts = rng.integers(0, len(daily) - width + 1, (2000, math.ceil(len(daily) / width)))
    indices = (starts[:, :, None] + np.arange(width)).reshape(2000, -1)[:, :len(daily)]
    return float(np.quantile(daily[indices].mean(axis=1), 0.05 / trials) * 10_000)


def evaluate(packet):
    """Compare locked configurations on purged folds and leave the final slice sealed."""
    source = packet["source"]
    if not str(source["name"]).strip() or any(not re.fullmatch(r"[a-f0-9]{64}", source.get(key, "")) for key in (
            "security_master_sha256", "corporate_actions_sha256", "quote_tape_sha256", "features_sha256")):
        raise ValueError("Supply source identifiers and SHA-256 evidence references")
    days = [date.fromisoformat(day) for day in packet["sessions"]]
    if days != sorted(set(days)) or len(days) < 30:
        raise ValueError("Supply >=30 unique chronological sessions")
    actions = _parse_actions(packet["corporate_actions"])
    if not 1 <= len(packet["candidates"]) <= 25_000:
        raise ValueError("Supply 1..25000 observed candidates")
    base_friction = _required_number(packet["base_friction_bps"], "base friction", 0.01)
    stress_friction = _required_number(packet["stress_friction_bps"], "stress friction", base_friction)
    if stress_friction > 1_000:
        raise ValueError("Stress friction exceeds the supported 1000 bps range")
    day_index = {day: i for i, day in enumerate(days)}
    holdout_start = days[int(len(days) * 0.8)]
    sealed = []
    rows = []
    for raw in packet["candidates"]:
        if timestamp(raw["signal_at"]).astimezone(IST).date() >= holdout_start:
            sealed.append(raw)
        else:
            rows.append(_event(raw, day_index, actions))
    keys = {(r["horizon"], r["symbol"], r["side"], r["setup"], r["signal"]) for r in rows}
    if len(keys) != len(rows):
        raise ValueError("Duplicate candidate observation")
    rows.sort(key=lambda r: (r["signal"], r["symbol"], r["side"], r["setup"]))
    _add_state(rows)
    embargo = _integer(packet.get("embargo_sessions", 1), "embargo")
    if embargo > 5:
        raise ValueError("Embargo must be between one and five sessions")
    digest = _digest(sealed)
    eligible_days = days[:day_index[holdout_start]]
    boundaries = np.linspace(len(eligible_days) // 3, len(eligible_days), 4, dtype=int)
    reports = {}
    models = []
    for horizon in HORIZONS:
        cohort = [r for r in rows if r["horizon"] == horizon and r["exit_day"] < holdout_start]
        folds = []
        for lo, hi in zip(boundaries, boundaries[1:]):
            train = [r for r in cohort if day_index[r["exit_day"]] < lo - embargo]
            test = [r for r in cohort if lo <= day_index[r["day"]] < hi and day_index[r["exit_day"]] < hi]
            if len(train) >= 20 and test:
                folds.append((train, test, eligible_days[lo:hi]))
        if len(folds) < 3:
            reports[horizon] = {"status": "INSUFFICIENT_PURGED_FOLDS", "available_folds": len(folds)}
            continue
        reports[horizon] = {"status": "COMPUTED", "folds": [
            {"train_last_exit": max(r["exit"] for r in train).isoformat(), "test_start": ds[0].isoformat(),
             "test_end": ds[-1].isoformat(), "train_count": len(train), "test_count": len(test)}
            for train, test, ds in folds], "variants": {}}
        for variant in VARIANTS:
            scored = [(row, float(score)) for train, test, _ in folds
                      for row, score in zip(test, _predictions(variant, train, test, base_friction))]
            replay_days = [day for _, _, ds in folds for day in ds]
            base, _ = _replay(scored, replay_days, base_friction)
            stress, daily = _replay(scored, replay_days, stress_friction)
            lower = _block_lower(daily, len(VARIANTS) * len(HORIZONS))
            if variant == "rules":
                rule_daily = daily
            improvement = _block_lower(daily - rule_daily, len(VARIANTS) * len(HORIZONS))
            reports[horizon]["variants"][variant] = {
                "base": base, "stress": stress, "selection_adjusted_daily_nav_lower_bps": lower,
                "selection_adjusted_vs_rules_lower_bps": improvement,
            }
            if variant == "ridge" and lower > 0 and improvement > 0 and stress["trades"] >= 30:
                groups = defaultdict(list)
                for row, predicted in scored:
                    net = row["gross"] - row["fees"] - base_friction
                    groups[(row["side"], row["setup"])].append(net - predicted)
                _, coeff = _ridge(np.array([[r["x"][k] for k in FEATURES] for r in cohort]),
                                  np.array([r["gross"] for r in cohort]))
                for (side, setup), residuals in groups.items():
                    if len(residuals) >= 30:
                        models.append({**coeff, "horizon": horizon, "side": side, "setup": setup,
                                       "residual_p10_bps": float(np.quantile(residuals, 0.10)),
                                       "execution_friction_bps": base_friction, "stress_friction_bps": stress_friction})
        qualified = {
            name: out["selection_adjusted_vs_rules_lower_bps"]
            for name, out in reports[horizon]["variants"].items()
            if out["stress"]["trades"] >= 30 and out["selection_adjusted_vs_rules_lower_bps"] > 0
            and out["selection_adjusted_daily_nav_lower_bps"] > 0
        }
        reports[horizon]["frozen_variant"] = max(qualified, key=qualified.get) if qualified else "rules"
    trained = max((r["exit"] for r in rows if r["exit_day"] < holdout_start), default=None)
    return {"status": "PAPER_REPLAY_REVIEW_REQUIRED", "model_version": MODEL_VERSION, "source": source,
            "source_independently_verified": False, "trained_through": trained.isoformat() if trained else None,
            "holdout_from": holdout_start.isoformat(), "sealed_holdout_sha256": digest, "packet_sha256": _digest(packet),
            "holdout_events": len(sealed), "holdout_scored": False,
            "selection_adjustment": "FIVE_SESSION_BLOCK_BOOTSTRAP_BONFERRONI_ACROSS_12_COMPARISONS",
            "base_friction_bps": base_friction, "stress_friction_bps": stress_friction,
            "horizons": reports, "models": models, "live_certified": False}


def evaluate_holdout(packet, frozen):
    """Score the preselected configurations on the same sealed packet."""
    if frozen.get("packet_sha256") != _digest(packet) or frozen.get("model_version") != MODEL_VERSION:
        raise ValueError("Frozen report does not match the original packet and model version")
    signed = evaluate(packet)
    if signed["horizons"] != frozen.get("horizons") or signed["sealed_holdout_sha256"] != frozen.get("sealed_holdout_sha256"):
        raise ValueError("Frozen walk-forward result or variant selection has changed")
    days = [date.fromisoformat(day) for day in packet["sessions"]]
    index = {day: i for i, day in enumerate(days)}
    cutoff = index[date.fromisoformat(signed["holdout_from"])]
    actions = _parse_actions(packet["corporate_actions"])
    rows = [_event(raw, index, actions) for raw in packet["candidates"]]
    _add_state(rows)
    embargo = packet.get("embargo_sessions", 1)
    base = signed["base_friction_bps"]
    stress = signed["stress_friction_bps"]
    results = {}
    for horizon, report in signed["horizons"].items():
        if report["status"] != "COMPUTED":
            results[horizon] = {"status": report["status"]}
            continue
        cohort = [r for r in rows if r["horizon"] == horizon]
        train = [r for r in cohort if index[r["exit_day"]] < cutoff - embargo]
        test = [r for r in cohort if index[r["day"]] >= cutoff]
        if not test or len(train) < 20:
            results[horizon] = {"status": "INSUFFICIENT_HOLDOUT"}
            continue
        selected = report["frozen_variant"]
        scored = list(zip(test, _predictions(selected, train, test, base)))
        results[horizon] = {"status": "COMPUTED", "variant": selected,
                            "base": _replay(scored, days[cutoff:], base)[0],
                            "stress": _replay(scored, days[cutoff:], stress)[0]}
    return {"status": "HOLDOUT_OPENED_REVIEW_REQUIRED", "holdout_from": signed["holdout_from"],
            "sealed_holdout_sha256": signed["sealed_holdout_sha256"], "horizons": results,
            "source_independently_verified": False, "live_certified": False}


def evaluate_shadow(connection, packet):
    """Join frozen shadow decisions to a separately supplied forward quote tape."""
    days = [date.fromisoformat(day) for day in packet["sessions"]]
    if not days or days != sorted(set(days)):
        raise ValueError("Supply ordered unique sessions for shadow tracking")
    index = {day: i for i, day in enumerate(days)}
    actions = _parse_actions(packet["corporate_actions"])
    friction = _required_number(packet["stress_friction_bps"], "stress friction", 0.01)
    decisions = {}
    for decision_id, captured_at, payload in connection.execute(
        "SELECT decision_id, captured_at, payload FROM cash_shortlist_shadow"
    ):
        row = json.loads(payload)
        when = timestamp(captured_at)
        if days[0] <= when.astimezone(IST).date() <= days[-1]:
            decisions[decision_id] = (when, row)
    observed = set()
    results = defaultdict(list)
    for raw in packet["candidates"]:
        decision_id = raw.get("decision_id")
        if decision_id not in decisions or decision_id in observed:
            raise ValueError("Unknown or duplicate shadow decision")
        when, recorded = decisions[decision_id]
        if any(raw[key] != recorded[key] for key in ("symbol", "horizon", "side", "setup", "sector")):
            raise ValueError("Outcome cannot alter frozen decision identity")
        if timestamp(raw["signal_at"]) != timestamp(recorded["signal_at"]) or raw["features"] != recorded["features"]:
            raise ValueError("Outcome cannot alter frozen event time or features")
        event = _event(raw, index, actions)
        if not when < event["entry"] < timestamp(recorded["expires_at"]):
            raise ValueError("Forward entry must follow capture before the hypothesis expires")
        if not recorded["entry_low"] <= event["entry_price"] <= recorded["entry_high"]:
            raise ValueError("Forward entry is outside the captured entry zone")
        if event["quantity"] > recorded["quantity_for_cost"]:
            raise ValueError("Forward entry exceeds the captured size")
        if event["side"] == "sell_held" and raw["held_qty"] > recorded["quantity_for_cost"]:
            raise ValueError("Outcome exceeds the captured held quantity")
        observed.add(decision_id)
        results[event["horizon"]].append((event, 1.0))
    elapsed = (days[-1] - days[0]).days
    duration = (max(when for when, _ in decisions.values()) - min(when for when, _ in decisions.values())).days if decisions else 0
    horizon_reports = {h: _replay(results[h], days, friction)[0] for h in HORIZONS}
    net_trades = sum(values["trades"] for values in horizon_reports.values())
    return {"status": "SHADOW_TRACK_REVIEW_REQUIRED", "recorded": len(decisions),
            "observed_outcomes": len(observed), "unmatched_decisions": len(decisions) - len(observed),
            "session_window_days": elapsed, "decision_span_days": duration, "closed_simulated_trades": net_trades,
            "meets_duration_and_count": duration >= 180 and net_trades >= 100,
            "horizons": horizon_reports, "source_independently_verified": False, "live_certified": False}
