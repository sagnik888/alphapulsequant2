"""Portfolio backtester (daily bars) driven by the SAME features/setups/scores as the live scanner.

Realism rules
  * signal on the close of day s -> day-order buy-stop live on day s+1 only; fill = max(open, trigger) + slippage
  * position size from equity at the prior close: risk% x regime multiplier / (fill - stop), capped by max-position %,
    % of median daily turnover, available cash (no leverage), max open positions, portfolio heat and per-sector count
  * stop checked before target on the same bar (pessimistic); gap through a stop fills at the open
  * entry-day stop-out is honoured; entry-day target is ignored (intrabar order unknown)
  * trailing model: chandelier stop ratchets from the bar AFTER the high is made (no look-ahead)
  * Indian delivery costs + liquidity-scaled slippage on every fill (costs.py)
"""
from dataclasses import dataclass, field
import math
import numpy as np
import pandas as pd
from .costs import CostModel
from .setups import tick


@dataclass
class BT:
    initial: float = 1_000_000.0
    risk_pct: float = 0.75
    max_positions: int = 10
    max_pos_pct: float = 15.0
    adv_cap_pct: float = 2.0
    max_heat_pct: float = 6.0
    max_per_sector: int = 3
    min_grade: str = "B"                 # A | B | C | -  (events below are ignored)
    min_score: float = 0.0
    setups: tuple = ()                   # () = all
    block_risk_off: bool = False
    exit_model: str = "fixed"            # fixed | trail
    trail_atr: float = 3.0
    be_at_r: float = 1.0
    max_hold: int = 15
    start: str | None = None
    end: str | None = None
    costs: CostModel = field(default_factory=CostModel)


GRADE_RANK = {"A": 3, "B": 2, "C": 1, "-": 0}


def prepare_arrays(F):
    return {k: F[k].to_numpy(float) for k in ("open", "high", "low", "close", "atr14", "turnover_cr")}


def validate_backtest_config(bt: BT) -> None:
    """Reject impossible or optimistic research settings before any simulation.

    The ranges are conservative operational guards, not alpha-optimized values.
    A negative or non-finite slippage parameter could otherwise create a
    fictitious *favorable* fill and distort the entire performance study.
    """
    ranges = {"initial": (1.0, 1e12), "risk_pct": (0.001, 5.0),
              "max_pos_pct": (0.001, 100.0), "adv_cap_pct": (0.001, 10.0),
              "max_heat_pct": (0.001, 100.0), "trail_atr": (0.1, 20.0),
              "be_at_r": (0.0, 10.0)}
    for name, (lo, hi) in ranges.items():
        value = getattr(bt, name)
        if not isinstance(value, (int, float)) or not math.isfinite(value) or not lo <= value <= hi:
            raise ValueError(f"Backtest {name} must be finite and within [{lo}, {hi}]")
    for name, lo, hi in [("max_positions",1,100), ("max_per_sector",1,100), ("max_hold",1,250)]:
        value = getattr(bt, name)
        if type(value) is not int or not lo <= value <= hi:
            raise ValueError(f"Backtest {name} must be integer in [{lo}, {hi}]")
    if bt.min_grade not in GRADE_RANK or bt.exit_model not in ("fixed","trail"):
        raise ValueError("Unsupported grade or exit model")
    costs = bt.costs
    for name, hi in [("slip_base_bps",1000), ("slip_cap_bps",1000),
                     ("slip_impact_bps_per_pct_adv",1000), ("brokerage_flat",1000),
                     ("brokerage_pct_cap",0.01), ("stt",0.01), ("exch_txn",0.01),
                     ("sebi",0.01), ("stamp_buy",0.01), ("gst",1.0), ("dp_sell",1000)]:
        value = getattr(costs, name)
        if not isinstance(value, (int,float)) or not math.isfinite(value) or not 0 <= value <= hi:
            raise ValueError(f"Backtest cost {name} cannot be negative, nonfinite or excessive")
    if costs.slip_cap_bps < costs.slip_base_bps:
        raise ValueError("Slippage cap below slippage base")


def run(F, E, reg, bt: BT, sectors=None, arrays=None):
    """F: feature panels; E: scored events (needs i,j,setup,score,grade,trig,stop,target,R); reg: regime frame."""
    validate_backtest_config(bt)
    A = arrays or prepare_arrays(F)
    O, H, L, C, ATR, TO = (A[k] for k in ("open", "high", "low", "close", "atr14", "turnover_cr"))
    # A forward-filled bar is not an observable execution. Backtests supplied
    # with the panel's source-bar mask must not trade through missing sessions.
    if "traded" in F:
        observed = F["traded"].to_numpy(dtype=bool)
    else:
        observed = np.isfinite(O) & np.isfinite(H) & np.isfinite(L) & np.isfinite(C)
    if observed.shape != C.shape:
        raise ValueError("Source-bar observation mask does not match price panel")
    idx, keys = F["close"].index, list(F["close"].columns)
    n, m = C.shape
    t0 = idx.searchsorted(pd.Timestamp(bt.start)) if bt.start else 0
    t1 = idx.searchsorted(pd.Timestamp(bt.end), side="right") if bt.end else n
    t0 = max(t0, 1)

    ev = E[(E["grade"].map(GRADE_RANK) >= GRADE_RANK[bt.min_grade]) & (E["score"] >= bt.min_score)]
    if bt.setups:
        ev = ev[ev["setup"].isin(bt.setups)]
    if bt.block_risk_off and "regime" in ev:
        ev = ev[ev["regime"] != "RISK-OFF"]
    ev = ev.sort_values(["i", "score"], ascending=[True, False])
    ei = ev["i"].to_numpy()
    cols = {c_: ev[c_].to_numpy() for c_ in ("j", "setup", "score", "grade", "trig", "stop", "target", "mult", "regime") if c_ in ev}
    sec = np.asarray(sectors if sectors is not None else np.full(m, -1))
    cm = bt.costs

    cash, open_pos, trades = bt.initial, [], []
    skipped_ambiguous_entries = []  # OHLC bars cannot prove high-vs-low sequence
    unverified_nav_dates = []  # position held through missing market observation
    eq = np.full(n, np.nan)
    eq[t0 - 1] = bt.initial
    invested = np.zeros(n)
    last_close = np.where(np.isnan(C[0]), 0.0, C[0])

    def close_pos(p, t, px, reason):
        nonlocal cash
        v = p["qty"] * px
        slip = cm.slip_bps(v, TO[t, p["j"]] if not np.isnan(TO[t, p["j"]]) else 1.0)
        px_net = px * (1 - slip / 1e4) if reason != "time" and reason != "open" else px * (1 - slip / 2e4)
        v = p["qty"] * px_net
        fee = cm.fees(v, "sell")
        cash += v - fee
        pnl = p["qty"] * (px_net - p["entry"]) - p["fee_in"] - fee
        trades.append({
            "key": keys[p["j"]], "setup": p["setup"], "score": p["score"], "grade": p["grade"],
            "regime": p["regime"], "entry_date": idx[p["t"]], "exit_date": idx[t], "entry": round(p["entry"], 2),
            "exit": round(px_net, 2), "qty": p["qty"], "stop0": p["stop0"], "R0": p["R0"], "pnl": pnl,
            "fees": round(p["fee_in"] + fee, 2),
            "R": pnl / (p["qty"] * p["R0"]), "ret_pct": pnl / (p["qty"] * p["entry"]) * 100,
            "bars": t - p["t"], "reason": reason, "eq_at_entry": p["eq0"],
        })

    for t in range(t0, t1):
        # ---- 1. manage open positions with bar t ----
        for p in list(open_pos):
            j = p["j"]
            o, h, l, c = O[t, j], H[t, j], L[t, j], C[t, j]
            if np.isnan(c) or not observed[t, j]:
                continue  # no observed bar => never simulate stop, target or time exit
            reason = px = None
            # Opening auction is observable before any intrabar high/low.
            # A pre-existing sell-limit target crossed AT OPEN precedes a
            # subsequent same-bar low; do not blindly apply stop-first there.
            if bt.exit_model == "fixed" and o >= p["target"] and o > p["stop"]:
                px, reason = o, "gap_target_open"
            elif l <= p["stop"]:
                px, reason = (o if o < p["stop"] else p["stop"]), "stop"
            elif bt.exit_model == "fixed" and h >= p["target"]:
                px, reason = (o if o > p["target"] else p["target"]), "target"
            elif t - p["t"] >= bt.max_hold:
                px, reason = c, "time"
            if reason:
                close_pos(p, t, px, reason)
                open_pos.remove(p)
                continue
            if bt.exit_model == "trail":                      # ratchet effective from the NEXT bar
                p["hh"] = max(p["hh"], h)
                if p["hh"] >= p["entry"] + bt.be_at_r * p["R0"]:
                    p["stop"] = max(p["stop"], p["entry"])
                if not np.isnan(ATR[t, j]):
                    p["stop"] = max(p["stop"], float(tick(p["hh"] - bt.trail_atr * ATR[t, j], False)))
        # ---- 2. new entries from yesterday's signals ----
        eq_prev = eq[t - 1] if not np.isnan(eq[t - 1]) else bt.initial
        lo, hi = np.searchsorted(ei, t - 1, "left"), np.searchsorted(ei, t - 1, "right")
        held = {p["j"] for p in open_pos}
        for k in range(lo, hi):
            if len(open_pos) >= bt.max_positions:
                break
            j = int(cols["j"][k])
            if j in held:
                continue
            trig, stop, tgt = cols["trig"][k], cols["stop"][k], cols["target"][k]
            if not observed[t, j] or np.isnan(H[t, j]) or H[t, j] < trig:
                continue
            # If opening was BELOW the trigger, a same-bar low below stop might
            # precede the high that triggers entry. Without ticks the outcome is
            # unknowable; don't fabricate an entry-then-stop chronology.
            if O[t,j] < trig and L[t,j] <= stop:
                skipped_ambiguous_entries.append({'key':keys[j], 'date':str(idx[t]),
                    'reason':'UNKNOWN_INTRABAR_TRIGGER_STOP_ORDER'})
                continue
            fill = max(O[t, j], trig)
            if fill >= tgt or fill <= stop:
                continue
            R0 = fill - stop
            mult = float(cols["mult"][k]) if "mult" in cols else 1.0
            to = TO[t - 1, j] if not np.isnan(TO[t - 1, j]) else 1.0
            qty = int(min(eq_prev * bt.risk_pct / 100 * mult / R0, eq_prev * bt.max_pos_pct / 100 / fill,
                          bt.adv_cap_pct / 100 * to * 1e7 / fill))
            if qty < 1:
                continue
            if sec[j] >= 0 and sum(1 for p in open_pos if sec[p["j"]] == sec[j]) >= bt.max_per_sector:
                continue
            slip = cm.slip_bps(qty * fill, to)
            fill_net = fill * (1 + slip / 1e4)
            while qty > 0 and qty * fill_net + cm.fees(qty * fill_net, "buy") > cash:
                qty = int(qty * 0.9) if qty > 10 else qty - 1
            if qty < 1:
                continue
            # Enforce the heat ceiling using the actual post-slippage entry cost.
            heat = sum(max(0.0, p["entry"] - p["stop"]) * p["qty"] for p in open_pos)
            heat += max(0.0, fill_net - stop) * qty
            if heat > bt.max_heat_pct / 100 * eq_prev:
                continue
            fee_in = cm.fees(qty * fill_net, "buy")
            cash -= qty * fill_net + fee_in
            p = {
                "j": j, "t": t, "qty": qty, "entry": fill_net, "stop": float(stop), "stop0": float(stop),
                "R0": fill_net - stop, "target": float(tgt), "hh": H[t, j], "fee_in": fee_in,
                "setup": cols["setup"][k], "score": float(cols["score"][k]),
                "grade": cols["grade"][k], "regime": cols["regime"][k] if "regime" in cols else "", "eq0": eq_prev,
            }
            open_pos.append(p)
            held.add(j)
            if L[t, j] <= p["stop"]:                          # stopped out the same day it was bought
                close_pos(p, t, p["stop"], "stop")
                open_pos.remove(p)
        # ---- 3. mark to market ----
        mv = 0.0
        for p in open_pos:
            c = C[t, p["j"]]
            if not observed[t, p["j"]] or not np.isfinite(c):
                unverified_nav_dates.append({'date': str(idx[t].date()),
                                             'key': keys[p['j']],
                                             'reason': 'LAST_OBSERVED_CLOSE_CARRIED_FOR_MISSING_POSITION_BAR'})
            if observed[t, p["j"]] and not np.isnan(c):
                last_close[p["j"]] = c
            mv += p["qty"] * last_close[p["j"]]
        eq[t] = cash + mv
        invested[t] = mv / eq[t] if eq[t] > 0 else 0

    unresolved = []
    # Forced terminal liquidation is a research convention, NOT an actual fill.
    # It is only permitted when the final date contains an observed price bar.
    for p in list(open_pos):
        if not observed[t1 - 1, p["j"]]:
            unresolved.append({"key": keys[p["j"]], "qty": p["qty"],
                               "reason": "NO_OBSERVED_TERMINAL_BAR"})
            continue
        close_pos(p, t1 - 1, last_close[p["j"]], "open")
    if not unresolved:
        eq[t1 - 1] = cash
    else:
        eq[t1 - 1] = cash + sum(p["qty"] * last_close[p["j"]] for p in open_pos
                                if not observed[t1 - 1, p["j"]])
    tr = pd.DataFrame(trades)
    equity = pd.Series(eq, index=idx).iloc[t0 - 1:t1].ffill()
    return {"trades": tr, "equity": equity, "invested": pd.Series(invested, index=idx).iloc[t0:t1],
            "skipped_ambiguous_entries": skipped_ambiguous_entries,
            "unresolved_positions": unresolved,
            "terminal_equity_estimated": bool(unresolved),
            "nav_mark_coverage_complete": not bool(unverified_nav_dates),
            "unverified_nav_dates": unverified_nav_dates,
            "unverified_nav_count": len(unverified_nav_dates),
            "intrabar_sequence_policy": "OPEN_GAPS_FIRST_THEN_STOP_BEFORE_TARGET;SKIP_UNRESOLVABLE_ENTRY"}
