"""Point-in-time, cost-aware shadow shortlist for three cash equity horizons."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, time, timedelta, timezone
import hashlib
import json
import math
from statistics import median
from pathlib import Path
import pandas as pd

from cash_fee_schedule import calculate_leg
from swingscreener.sessions import IST, last_completed_daily_session, market_open

HORIZONS = ("intraday", "btst", "swing")
GROUPS = {
    "intraday": ("buy", "sell_held", "short_candidate"),
    "btst": ("buy", "sell_held"),
    "swing": ("buy", "sell_held"),
}
FEATURES = ("strength", "rvol", "sector_relative_pct", "stretch_atr", "risk_bps")
MODEL_VERSION = "cash-shadow-2"
SLOTS = 5
MAX_PER_SECTOR = 2
NOTIONAL_INR = 100_000


def number(value):
    if isinstance(value, bool):
        return None
    try:
        value = float(value)
    except (ValueError, TypeError, OverflowError):
        return None
    return value if math.isfinite(value) else None


def baseline_score(features, costs):
    return features["sector_relative_pct"] * 10 + min(3, features["rvol"]) - costs / 10


def read_models(path: Path, *, now):
    """Load an offline model for shadow use only. Never deserialize executable objects."""
    try:
        if path.stat().st_size > 131_072:
            return {}
        packet = json.loads(path.read_text(encoding="utf-8"))
        age = now - timestamp(packet["trained_through"])
        if packet["model_version"] != MODEL_VERSION or not timedelta(0) <= age <= timedelta(days=90):
            return {}
        result = {}
        for item in packet["models"]:
            key = (item["horizon"], item["side"], item["setup"])
            if key[0] not in GROUPS or key[1] not in GROUPS[key[0]]:
                return {}
            names = ("weights", "means", "scales")
            weights, means, scales = [[number(v) for v in item[name]] for name in names]
            intercept = number(item["intercept"])
            lower = number(item["residual_p10_bps"])
            cost_bps = number(item["execution_friction_bps"])
            stress_bps = number(item["stress_friction_bps"])
            if not all(len(vector) == len(FEATURES) and None not in vector for vector in (weights, means, scales)):
                return {}
            if min(scales) <= 0 or None in (intercept, lower, cost_bps, stress_bps) or not 0 < cost_bps <= stress_bps:
                return {}

            def predict(features, fees, w=weights, m=means, s=scales, bias=intercept,
                        floor=lower, friction=cost_bps, stress=stress_bps):
                gross = bias + sum(wi * (features[k] - mi) / si for k, wi, mi, si in zip(FEATURES, w, m, s))
                return {"net_bps": round(gross - fees - friction, 2),
                        "stress_net_bps": round(gross - fees - stress, 2),
                        "downside_net_bps": round(gross - fees - friction + floor, 2)}

            result[key] = predict
        return result
    except (OSError, ValueError, KeyError, TypeError, OverflowError):
        return {}


def timestamp(value):
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Timestamp must include a UTC offset")
    return parsed.astimezone(timezone.utc)


def fee_bps(entry, exit_price, quantity, *, short=False, intraday=False):
    """Use the same exchange-charge estimate as the paper ledger."""
    product = "INTRADAY" if intraday else "DELIVERY"
    entry_side, exit_side = ("SELL", "BUY") if short else ("BUY", "SELL")
    fees = calculate_leg(entry_side, quantity, entry, product=product)["total"]
    fees += calculate_leg(exit_side, quantity, exit_price, product=product)["total"]
    return 10_000 * fees / (entry * quantity)


def current_observations(rows, now):
    found = {}
    for row in rows:
        try:
            end = timestamp(row["bar_end_utc"])
            price = number(row["price"])
            if (row.get("complete_session_prefix") is True and price and price > 0
                    and row.get("source") not in (None, "SOURCE_UNVERIFIED", "SQLITE_HISTORICAL")
                    and end.astimezone(IST).date() == now.astimezone(IST).date()
                    and timedelta(0) <= now - end < timedelta(minutes=15)):
                found[row["key"]] = (row, end)
        except (KeyError, ValueError, TypeError, OverflowError):
            continue
    return found


def _rules(bar, daily, local, relative, held):
    """Setup and direction are separate from the predicted return."""
    stretch, rvol = number(bar.get("vwap_atr")), number(bar.get("rvol_t"))
    if stretch is None or rvol is None or not 0.5 <= rvol:
        return
    trend = daily.get("trend")
    if bar.get("orb") == "UP" and 0 < stretch < 2 and rvol >= 1.5 and trend in ("up", "mixed"):
        yield "intraday", "buy", "ORB_CONTINUATION", 1
    if bar.get("orb") == "DOWN" and -2 < stretch < 0 and rvol >= 1.5 and trend in ("down", "mixed"):
        yield "intraday", "short_candidate", "ORB_BREAKDOWN", -1
        if held:
            yield "intraday", "sell_held", "ORB_BREAKDOWN", -1
    if stretch <= -1.5 and trend == "up" and bar.get("reversal_up") is True:
        yield "intraday", "buy", "VWAP_REVERSAL", 1
    if stretch >= 1.5 and trend == "down" and bar.get("reversal_down") is True:
        yield "intraday", "short_candidate", "VWAP_FADE", -1
        if held:
            yield "intraday", "sell_held", "VWAP_FADE", -1

    close, low, high = map(number, (bar.get("price"), bar.get("day_low"), bar.get("day_high")))
    close_location = (close - low) / (high - low) if None not in (close, low, high) and high > low else None
    gap_p90 = number(daily.get("overnight_gap_p90_bps"))
    if (time(15, 15) <= local.time() < time(15, 30) and close_location is not None and relative is not None
            and gap_p90 is not None and 0 <= gap_p90 <= 250):
        if trend == "up" and close_location >= 0.75 and 0 < stretch <= 1.5 and relative > 0:
            yield "btst", "buy", "CLOSE_STRENGTH", 1
        if held and trend == "down" and close_location <= 0.25 and stretch < 0 and relative < 0:
            yield "btst", "sell_held", "CLOSE_WEAKNESS", -1

    momentum, extension = map(number, (daily.get("rs_resid"), daily.get("ext_atr")))
    if trend == "up" and momentum is not None and momentum >= 70 and extension is not None and extension <= 2:
        contraction = number(daily.get("atr_ratio"))
        if (daily.get("setup") in ("BREAKOUT", "RS-LEADER") and daily.get("is_triggered") is True
                and (daily.get("vcp_confirmed") is True or (contraction is not None and contraction <= .95))):
            yield "swing", "buy", "RELATIVE_STRENGTH_BREAKOUT", 1
        elif daily.get("setup") in ("PULLBACK", "BOUNCE", "DIP-WATCH") and bar.get("reversal_up") is True:
            yield "swing", "buy", "PULLBACK_RECOVERY", 1
    if held and trend == "down" and momentum is not None and momentum <= 30 and stretch < 0:
        yield "swing", "sell_held", "RELATIVE_WEAKNESS", -1


def _plan(bar, daily, horizon, direction, qty_held, quote, end, now, drift, model, blocked):
    bar_px, price, tick_at = float(bar["price"]), float(quote[0]), quote[1]
    atr = number(bar.get("atr")) if horizon == "intraday" else number(daily.get("atr14"))
    if tick_at < end:
        blocked["QUOTE_BEFORE_BAR_CLOSE"] += 1
        return None
    if not atr or atr <= 0:
        blocked["MISSING_ATR"] += 1
        return None
    if abs(price - bar_px) > atr / 2:
        blocked["PRICE_OUTSIDE_ENTRY_BAND"] += 1
        return None
    risk_bps = atr / price * 10_000
    if horizon == "btst":
        risk_bps = max(risk_bps, float(daily["overnight_gap_p90_bps"]))
    quantity = min(qty_held, int(NOTIONAL_INR / price)) if qty_held else int(NOTIONAL_INR / price)
    if not quantity or not 0 < risk_bps <= (200 if horizon == "intraday" else 700):
        blocked["SIZE_OR_RISK_LIMIT"] += 1
        return None
    invalidation = price - direction * atr
    if invalidation <= 0:
        blocked["SIZE_OR_RISK_LIMIT"] += 1
        return None
    costs = fee_bps(price, price, quantity, short=direction < 0, intraday=horizon == "intraday")
    stretch, rvol = float(bar["vwap_atr"]), float(bar["rvol_t"])
    strength = number(daily.get("rs_resid")) if horizon == "swing" else number(bar.get("chg_pct"))
    if strength is None or drift is None:
        blocked["MISSING_RANK_INPUT"] += 1
        return None
    features = dict(zip(FEATURES, (direction * strength, rvol, direction * drift, direction * stretch, risk_bps)))
    forecast = model(features, costs) if model else None
    score = forecast["net_bps"] if forecast else baseline_score(features, costs)
    return {"quote_at": tick_at.isoformat(), "quote_age_seconds": round((now - tick_at).total_seconds(), 2),
            "signal_at": end.isoformat(), "expires_at": min(end + timedelta(minutes=15), tick_at + timedelta(seconds=10)).isoformat(),
            "entry_low": round(max(0.01, bar_px - atr / 2), 2), "entry_high": round(bar_px + atr / 2, 2),
            "invalidation": round(invalidation, 2), "indicative_price": price, "quantity_for_cost": quantity,
            "risk_bps": round(risk_bps, 2), "fee_estimate_bps": round(costs, 2), "spread_bps": None,
            "expected_net_bps": forecast["net_bps"] if forecast else None,
            "stress_net_bps": forecast["stress_net_bps"] if forecast else None,
            "downside_net_bps": forecast["downside_net_bps"] if forecast else None,
            "rank_score": round(score, 6), "features": features}


def _top(candidates, limit=SLOTS, max_correlation=0.70, returns_matrix=None):
    if limit <= 0:
        return []
    sector_count = Counter()
    symbols = set()
    selected = []
    for row in sorted(candidates, key=lambda r: (r["expected_net_bps"] is None, -r["rank_score"], r["symbol"], r["setup"])):
        sector, symbol = row["sector"], row["symbol"]
        if symbol in symbols or sector_count[sector] >= MAX_PER_SECTOR:
            continue
        # Portfolio Correlation Guard (Item 7)
        if returns_matrix is not None and symbols and symbol in returns_matrix.columns:
            too_correlated = False
            for prev_sym in symbols:
                if prev_sym in returns_matrix.columns:
                    try:
                        corr = returns_matrix[symbol].corr(returns_matrix[prev_sym])
                        if pd.notna(corr) and corr > max_correlation:
                            too_correlated = True
                            break
                    except Exception:
                        pass
            if too_correlated:
                continue
        selected.append(row)
        symbols.add(symbol)
        sector_count[sector] += 1
        if len(selected) == limit:
            break
    return selected


def shortlist(intraday, daily, quotes, now, *, holdings=None, models=None, min_turnover_cr=2,
              rank_adjustment=None):
    """Rank only contemporaneous observations in the authenticated subset."""
    inventory_loaded = holdings is not None
    holdings, models = holdings or {}, models or {}
    result = {h: {side: [] for side in GROUPS[h]} for h in HORIZONS}
    blockers = {h: {side: Counter() for side in GROUPS[h]} for h in HORIZONS}
    side_keys = [(h, side) for h, sides in GROUPS.items() for side in sides]
    local = now.astimezone(IST)
    days = last_completed_daily_session(now)
    bars = current_observations(intraday.get("observations") or [], now)
    eligible = {}
    for sym, quote in quotes.items():
        if sym in bars and timedelta(0) <= now - quote[1] <= timedelta(seconds=10):
            eligible[sym] = quote
    status = "SHADOW_ONLY"
    if not market_open(now):
        status = "MARKET_CLOSED"
    elif not bars:
        status = "NO_CURRENT_COMPLETED_BARS"
    elif not eligible:
        status = "NO_FRESH_AUTHENTICATED_COVERAGE"
    elif not days:
        status = "NO_COMPLETED_DAILY_SESSION"
    if status == "SHADOW_ONLY":
        refs = defaultdict(list)
        for sym in eligible:
            bar, end = bars[sym]
            chg = number(bar.get("chg_pct"))
            if chg is not None and bar.get("sector") not in (None, "", "Unclassified"):
                refs[(bar["sector"], end)].append((sym, chg))
        day_rows = {
            r["symbol"]: r for r in daily.get("snapshot") or daily.get("rows") or []
            if r.get("symbol") and str(r.get("asof") or "")[:10] == days.isoformat()
            and r.get("source") not in (None, "VERIFIED_REAL_SQLITE_BAR_CACHE", "SOURCE_UNVERIFIED", "SOURCE_NOT_REPORTED")
            and r.get("setup") != "WATCH-UNSCREENED"
            and r.get("feature_status") != "HISTORICAL_BOOTSTRAP"
        }
        for sym, quote in eligible.items():
            daily_row = day_rows.get(sym)
            bar, end = bars[sym]
            turnover = number(daily_row.get("turnover_cr")) if daily_row else None
            chg = number(bar.get("chg_pct"))
            peers = [value for key, value in refs[(bar.get("sector"), end)] if key != sym]
            drift = chg - median(peers) if chg is not None and peers else None
            held = holdings.get(sym, 0)
            rule_matches = {(h, side): (setup, direction) for h, side, setup, direction in
                            (_rules(bar, daily_row, local, drift, held) if daily_row else ())}
            for horizon, side in side_keys:
                blocked = blockers[horizon][side]
                if side == "sell_held" and not held:
                    blocked["NO_PAPER_HOLDINGS" if inventory_loaded else "PAPER_INVENTORY_NOT_LOADED"] += 1
                    continue
                if horizon == "btst" and not time(15, 15) <= local.time() < time(15, 30):
                    blocked["OUTSIDE_BTST_WINDOW"] += 1
                    continue
                if not daily_row:
                    blocked["NO_DATED_DAILY_CONTEXT"] += 1
                    continue
                if turnover is None or turnover < min_turnover_cr:
                    blocked["DAILY_LIQUIDITY_GATE"] += 1
                    continue
                if drift is None:
                    blocked["NO_FRESH_SECTOR_PEER"] += 1
                    continue
                if horizon == "btst":
                    gap = number(daily_row.get("overnight_gap_p90_bps"))
                    if gap is None or not 0 <= gap <= 250:
                        blocked["OVERNIGHT_GAP_GATE"] += 1
                        continue
                match = rule_matches.get((horizon, side))
                if not match:
                    blocked["SETUP_RULES_UNMET"] += 1
                    continue
                setup, direction = match
                event_days = number(daily_row.get("event_days"))
                if horizon != "intraday" and event_days is not None and event_days <= (2 if horizon == "btst" else 7):
                    blocked["NEAR_DATED_EVENT"] += 1
                    continue
                plan = _plan(bar, daily_row, horizon, direction, held if side == "sell_held" else 0,
                             quote, end, now, drift, models.get((horizon, side, setup)), blocked)
                if plan is None:
                    continue
                if plan["stress_net_bps"] is not None and (
                    plan["stress_net_bps"] <= 0 or plan["downside_net_bps"] < -plan["risk_bps"]
                ):
                    blocked["MODEL_COST_OR_DOWNSIDE_GATE"] += 1
                    continue
                if rank_adjustment:
                    plan["rank_score"] += rank_adjustment(sym, direction, now)
                result[horizon][side].append({**plan, "symbol": sym, "sector": bar["sector"], "setup": setup,
                                             "horizon": horizon, "side": side, "bar_source": bar["source"],
                                             "event_status": "NO_DATED_EVENT" if event_days is None else "EVENT_DISTANCE_KNOWN"})

    for horizon, sides in result.items():
        for side, candidates in sides.items():
            pre_limit = len(candidates)
            if side == "short_candidate":
                sell_held = sides["sell_held"]
                held_symbols = {r["symbol"] for r in sell_held}
                candidates = [r for r in candidates if r["symbol"] not in held_symbols]
                sides[side] = _top(candidates, SLOTS - len(sell_held))
            else:
                sides[side] = _top(candidates)
            if len(sides[side]) < pre_limit:
                blockers[horizon][side]["RANK_OR_DIVERSIFICATION_CAP"] += pre_limit - len(sides[side])
    if status != "SHADOW_ONLY":
        for horizon, side in side_keys:
            blockers[horizon][side][status] += 1
    if status == "SHADOW_ONLY" and not any(rows for sides in result.values() for rows in sides.values()):
        status = "NO_QUALIFYING_SETUPS"
    return {"status": status, "mode": "SHADOW_ONLY", "asof": now.isoformat(), "horizons": result,
            "coverage": {"requested": intraday.get("meta", {}).get("asked", 0),
                         "fetched": intraday.get("meta", {}).get("fetched", 0),
                         "scope": intraday.get("meta", {}).get("scope"),
                         "current_completed_bars": len(bars), "fresh_authenticated_quotes": len(eligible)},
            "max_per_side": SLOTS, "confirmed_live_picks": 0, "orders_enabled": False,
            "paper_inventory_included": inventory_loaded, "blockers": blockers,
            "feed_depth": "SPREAD_AND_FILL_NOT_AVAILABLE_FROM_LTP",
            "model_version": MODEL_VERSION}


def record_shadow(connection, result):
    """Freeze each qualifying paper hypothesis once per signal bar and setup."""
    if not any(rows for sides in result["horizons"].values() for rows in sides.values()):
        return 0
    connection.execute("""CREATE TABLE IF NOT EXISTS cash_shortlist_shadow (
        decision_id TEXT PRIMARY KEY, captured_at TEXT NOT NULL, signal_at TEXT NOT NULL,
        payload TEXT NOT NULL
    )""")
    changes = connection.total_changes
    for sides in result["horizons"].values():
        for rows in sides.values():
            for row in rows:
                key = [MODEL_VERSION, row["horizon"], row["side"], row["symbol"], row["setup"], row["signal_at"]]
                digest = hashlib.sha256(json.dumps(key, separators=(",", ":")).encode()).hexdigest()
                connection.execute("INSERT OR IGNORE INTO cash_shortlist_shadow VALUES (?, ?, ?, ?)",
                                   (digest, result["asof"], row["signal_at"], json.dumps(row, allow_nan=False)))
    return connection.total_changes - changes
