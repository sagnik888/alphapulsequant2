"""Dedicated 237 F&O underlying analysis & multi-horizon (Intraday, BTST, 2-5D Swing) engine.

NOTE: This module provides quantitative analytical signals on the NSE cash-equity
underlyings of the 237 F&O stocks (plus informational lot sizes and 1-lot notional
values). Broker F&O derivative order execution remains strictly disabled
(fno_enabled=False, cash-only/research scope).
"""
from __future__ import annotations

from collections import Counter
from functools import lru_cache
import json
import math
from pathlib import Path
from typing import Any


_DEFAULT_FNO_JSON = Path(__file__).resolve().parents[1] / "data" / "fno_stocks.json"


def _num(val: Any) -> float | None:
    if isinstance(val, bool) or val is None:
        return None
    try:
        v = float(val)
    except (TypeError, ValueError, OverflowError):
        return None
    return v if math.isfinite(v) else None


def _clip(x: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return float(max(lo, min(hi, x)))


@lru_cache(maxsize=4)
def _cached_fno_list(path_str: str) -> tuple[dict[str, Any], ...]:
    p = Path(path_str)
    if not p.exists():
        return ()
    data = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        return ()
    return tuple(data)


def load_fno_stocks(path: Path | str | None = None) -> list[dict[str, Any]]:
    """Return the canonical 237 F&O stock list with lot sizes & universe mappings."""
    target = str(Path(path) if path is not None else _DEFAULT_FNO_JSON)
    return [dict(item) for item in _cached_fno_list(target)]


def fno_symbol_index(fno_stocks: list[dict[str, Any]] | None = None) -> dict[str, dict[str, Any]]:
    """Map universe_symbol, alt_symbols, and fno_symbol -> F&O descriptor dict."""
    rows = fno_stocks if fno_stocks is not None else load_fno_stocks()
    index: dict[str, dict[str, Any]] = {}
    for row in rows:
        usym = str(row.get("universe_symbol") or "").strip().upper()
        fsym = str(row.get("fno_symbol") or "").strip().upper()
        if usym:
            index[usym] = row
        if fsym and fsym not in index:
            index[fsym] = row
        for alt in row.get("alt_symbols") or ():
            asym = str(alt or "").strip().upper()
            if asym and asym not in index:
                index[asym] = row
    return index


def fno_universe_symbols(fno_stocks: list[dict[str, Any]] | None = None) -> list[str]:
    """Return all unique mapped cash-universe tickers covering the 237 F&O stocks."""
    rows = fno_stocks if fno_stocks is not None else load_fno_stocks()
    seen: set[str] = set()
    ordered: list[str] = []
    for row in rows:
        for sym in [row.get("universe_symbol"), *(row.get("alt_symbols") or ())]:
            s = str(sym or "").strip().upper()
            if s and s not in seen:
                seen.add(s)
                ordered.append(s)
    return ordered


def _price_tick_round(val: float) -> float:
    return round(float(val), 2)


def _score_intraday(d: dict[str, Any], intra: dict[str, Any] | None, px: float, atr14: float) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    trend = str(d.get("trend") or "unknown").lower()
    rs_resid = _num(d.get("rs_resid"))
    rsi14 = _num(d.get("rsi14"))
    rsi2 = _num(d.get("rsi2"))
    rvol_d = _num(d.get("rvol")) or 1.0
    adx14 = _num(d.get("adx14")) or 0.0
    dip = _num(d.get("di_plus14")) or 0.0
    dim = _num(d.get("di_minus14")) or 0.0
    atr_pct = _num(d.get("atr_pct")) or (atr14 / px * 100.0 if px > 0 else 2.0)
    turnover = _num(d.get("turnover_cr")) or 0.0
    win_prob = _num(d.get("est_win_prob"))
    squeeze = bool(d.get("squeeze_on") or d.get("squeeze_recent"))
    atr_ratio = _num(d.get("atr_ratio")) or 1.0
    ext_label = str(d.get("ext_label") or "")

    # Intraday step ATR: use actual 15m ATR*2.5 if available, else 0.45 * daily ATR14
    intra_atr = _num(intra.get("atr")) if intra else None
    step = (intra_atr * 2.5) if (intra_atr and intra_atr > 0) else (0.45 * atr14)
    step = max(step, px * 0.004)
    step = min(step, px * 0.03)

    if intra:
        va = _num(intra.get("vwap_atr"))
        orb = str(intra.get("orb") or "UNAVAILABLE")
        rvol_t = _num(intra.get("rvol_t"))
        rsi15 = _num(intra.get("rsi15"))
        rev_up = bool(intra.get("reversal_up"))
        rev_dn = bool(intra.get("reversal_down"))
        vol = rvol_t if rvol_t is not None else rvol_d

        # 1) 15m ORB Continuation Long
        if orb == "UP" and va is not None and 0.0 <= va <= 2.4 and vol >= 1.15 and trend != "down":
            sc = 56.0 + min(18.0, (vol - 1.0) * 12.0) + (8.0 if trend == "up" else 2.0)
            if rs_resid is not None and rs_resid >= 60:
                sc += min(10.0, (rs_resid - 60.0) * 0.25)
            if win_prob is not None:
                sc += (win_prob - 0.5) * 20.0
            candidates.append({
                "horizon": "intraday",
                "side": "buy",
                "direction": "LONG",
                "setup": "15M_ORB_CONTINUATION",
                "score": round(_clip(sc), 1),
                "entry_low": _price_tick_round(px - 0.25 * step),
                "entry_high": _price_tick_round(px + 0.25 * step),
                "stop": _price_tick_round(px - 1.0 * step),
                "target": _price_tick_round(px + 1.85 * step),
                "rr": 1.85,
                "reason": f"15m ORB=UP, VWAP+{va:.2f} ATR, RVOL(t) {vol:.2f}x",
                "bar_mode": "15M_BAR",
            })

        # 2) 15m VWAP Reversal / Dip-Buy Long
        if va is not None and va <= -1.2 and trend == "up" and (rev_up or (rsi15 is not None and rsi15 <= 38)):
            sc = 55.0 + min(20.0, (-va - 1.2) * 10.0) + (8.0 if rev_up else 0.0)
            if win_prob is not None:
                sc += (win_prob - 0.5) * 18.0
            candidates.append({
                "horizon": "intraday",
                "side": "buy",
                "direction": "LONG",
                "setup": "15M_VWAP_DIP_REVERSAL",
                "score": round(_clip(sc), 1),
                "entry_low": _price_tick_round(px - 0.30 * step),
                "entry_high": _price_tick_round(px + 0.20 * step),
                "stop": _price_tick_round(px - 1.0 * step),
                "target": _price_tick_round(px + 1.8 * step),
                "rr": 1.80,
                "reason": f"VWAP {va:.2f} ATR dip in daily uptrend (RSI15={rsi15 if rsi15 is not None else '—'})",
                "bar_mode": "15M_BAR",
            })

        # 3) 15m ORB Breakdown / VWAP Fade Short-Watch
        if (orb == "DOWN" and va is not None and -2.4 <= va <= 0.0 and vol >= 1.15 and trend != "up") or (
            va is not None and va >= 1.4 and trend == "down" and (rev_dn or (rsi15 is not None and rsi15 >= 65))
        ):
            is_orb_dn = orb == "DOWN" and va <= 0
            setup_name = "15M_ORB_BREAKDOWN" if is_orb_dn else "15M_VWAP_FADE_SHORT"
            sc = 54.0 + min(18.0, abs(va) * 6.0) + min(14.0, max(0.0, vol - 1.0) * 10.0)
            candidates.append({
                "horizon": "intraday",
                "side": "short_candidate",
                "direction": "SHORT-WATCH",
                "setup": setup_name,
                "score": round(_clip(sc), 1),
                "entry_low": _price_tick_round(px - 0.25 * step),
                "entry_high": _price_tick_round(px + 0.25 * step),
                "stop": _price_tick_round(px + 1.0 * step),
                "target": _price_tick_round(max(0.05, px - 1.85 * step)),
                "rr": 1.85,
                "reason": f"{'15m ORB=DOWN' if is_orb_dn else 'VWAP fade short'} @ {va:+.2f} ATR, RVOL(t) {vol:.2f}x",
                "bar_mode": "15M_BAR",
            })

    # Fallback / Pre-session Intraday Readiness from EOD volatility/coil/momentum when no active 15m trigger matched
    if not candidates and turnover >= 8.0 and 1.1 <= atr_pct <= 6.5:
        if trend in ("up", "mixed") and (squeeze or atr_ratio <= 0.92 or ext_label == "BUY-THE-DIP" or (dip > dim and rvol_d >= 1.05)):
            sc = 46.0 + (8.0 if trend == "up" else 2.0) + (8.0 if squeeze else 0.0) + min(10.0, max(0.0, rvol_d - 0.8) * 8.0)
            if rs_resid is not None and rs_resid >= 55:
                sc += min(10.0, (rs_resid - 55.0) * 0.25)
            if ext_label == "BUY-THE-DIP" or (rsi2 is not None and rsi2 <= 25 and trend == "up"):
                sc += 8.0
                label = "INTRADAY_OPEN_DIP_WATCH"
            elif squeeze or atr_ratio <= 0.88:
                label = "INTRADAY_ORB_COIL_WATCH"
            else:
                label = "INTRADAY_MOMENTUM_WATCH"
            candidates.append({
                "horizon": "intraday",
                "side": "buy",
                "direction": "LONG",
                "setup": label,
                "score": round(_clip(sc), 1),
                "entry_low": _price_tick_round(px - 0.25 * step),
                "entry_high": _price_tick_round(px + 0.25 * step),
                "stop": _price_tick_round(px - 1.0 * step),
                "target": _price_tick_round(px + 1.8 * step),
                "rr": 1.80,
                "reason": f"EOD ATR {atr_pct:.1f}%, {'NR/Squeeze coil, ' if squeeze else ''}DI+={dip:.0f}/DI-={dim:.0f}, RVOL {rvol_d:.2f}x",
                "bar_mode": "EOD_WATCH",
            })
        elif trend == "down" and (dim > dip or ext_label in ("FALLING KNIFE", "RALLY IN DOWNTREND")) and adx14 >= 18:
            sc = 45.0 + min(12.0, (adx14 - 18.0) * 0.5) + min(10.0, max(0.0, rvol_d - 0.9) * 8.0)
            if ext_label == "RALLY IN DOWNTREND" or (rsi2 is not None and rsi2 >= 75):
                sc += 10.0
                label = "INTRADAY_RALLY_SHORT_WATCH"
            else:
                label = "INTRADAY_ORB_BREAKDOWN_WATCH"
            candidates.append({
                "horizon": "intraday",
                "side": "short_candidate",
                "direction": "SHORT-WATCH",
                "setup": label,
                "score": round(_clip(sc), 1),
                "entry_low": _price_tick_round(px - 0.25 * step),
                "entry_high": _price_tick_round(px + 0.25 * step),
                "stop": _price_tick_round(px + 1.0 * step),
                "target": _price_tick_round(max(0.05, px - 1.8 * step)),
                "rr": 1.80,
                "reason": f"Downtrend DI-={dim:.0f}>DI+={dip:.0f}, ADX={adx14:.0f}, ATR {atr_pct:.1f}%",
                "bar_mode": "EOD_WATCH",
            })

    return candidates


def _score_btst(d: dict[str, Any], px: float, atr14: float) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    trend = str(d.get("trend") or "unknown").lower()
    close_pos = _num(d.get("close_pos"))
    ibs = _num(d.get("ibs"))
    cpos = close_pos if close_pos is not None else ibs
    rvol = _num(d.get("rvol")) or 1.0
    ret1 = _num(d.get("ret1"))
    ext_atr = _num(d.get("ext_atr"))
    rsi14 = _num(d.get("rsi14"))
    rs_resid = _num(d.get("rs_resid"))
    gap_p90 = _num(d.get("overnight_gap_p90_bps"))
    event_days = _num(d.get("event_days"))
    win_prob = _num(d.get("est_win_prob"))
    pocket = bool(d.get("pocket_pivot"))
    turnover = _num(d.get("turnover_cr")) or 0.0

    if cpos is None or turnover < 5.0:
        return candidates
    if event_days is not None and event_days <= 2:
        return candidates
    if gap_p90 is not None and gap_p90 > 320:
        return candidates

    # Long BTST: Strong close in upper 35% of range, non-downtrend or pocket-pivot reversal, controlled extension
    if cpos >= 0.65 and trend in ("up", "mixed") and (ret1 is None or ret1 >= 0.0) and (ext_atr is None or -0.5 <= ext_atr <= 2.3):
        sc = 45.0 + (cpos - 0.65) * 50.0 + min(15.0, max(0.0, rvol - 0.8) * 12.0)
        if trend == "up":
            sc += 10.0
        if pocket:
            sc += 6.0
        if rs_resid is not None and rs_resid >= 55:
            sc += min(10.0, (rs_resid - 55.0) * 0.25)
        if win_prob is not None:
            sc += (win_prob - 0.45) * 25.0
        if rsi14 is not None and rsi14 > 74:
            sc -= 8.0
        step = min(atr14, px * 0.04)
        candidates.append({
            "horizon": "btst",
            "side": "buy",
            "direction": "LONG",
            "setup": "BTST_CLOSE_STRENGTH",
            "score": round(_clip(sc), 1),
            "entry_low": _price_tick_round(px * 0.996),
            "entry_high": _price_tick_round(px * 1.004),
            "stop": _price_tick_round(px - 1.0 * step),
            "target": _price_tick_round(px + 1.6 * step),
            "rr": 1.60,
            "reason": f"ClosePos {cpos*100:.0f}%, RVOL {rvol:.2f}x, 1D {ret1 or 0:+.2f}%{' · PocketPivot' if pocket else ''}",
            "bar_mode": "EOD_CLOSE",
        })

    # Bearish BTST / STBT: Weak close in bottom 28% in downtrend
    elif cpos <= 0.28 and trend in ("down", "mixed") and (ret1 is None or ret1 <= -0.2) and (ext_atr is None or ext_atr >= -2.5):
        sc = 44.0 + (0.28 - cpos) * 50.0 + min(14.0, max(0.0, rvol - 0.85) * 12.0)
        if trend == "down":
            sc += 10.0
        step = min(atr14, px * 0.04)
        candidates.append({
            "horizon": "btst",
            "side": "short_candidate",
            "direction": "SHORT-WATCH",
            "setup": "STBT_CLOSE_WEAKNESS",
            "score": round(_clip(sc), 1),
            "entry_low": _price_tick_round(px * 0.996),
            "entry_high": _price_tick_round(px * 1.004),
            "stop": _price_tick_round(px + 1.0 * step),
            "target": _price_tick_round(max(0.05, px - 1.6 * step)),
            "rr": 1.60,
            "reason": f"Weak ClosePos {cpos*100:.0f}%, RVOL {rvol:.2f}x, 1D {ret1 or 0:+.2f}%",
            "bar_mode": "EOD_CLOSE",
        })

    return candidates


def _score_swing(d: dict[str, Any], px: float, atr14: float) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    trend = str(d.get("trend") or "unknown").lower()
    setup = str(d.get("setup") or "NEUTRAL-WATCH")
    ext_label = str(d.get("ext_label") or "")
    rs_resid = _num(d.get("rs_resid"))
    rs_pct = _num(d.get("rs_pct")) or _num(d.get("rsRating")) or 50.0
    ext_atr = _num(d.get("ext_atr"))
    rsi2 = _num(d.get("rsi2"))
    rsi14 = _num(d.get("rsi14"))
    rvol = _num(d.get("rvol")) or 1.0
    adx14 = _num(d.get("adx14")) or 0.0
    dip = _num(d.get("di_plus14")) or 0.0
    dim = _num(d.get("di_minus14")) or 0.0
    squeeze = bool(d.get("squeeze_on") or d.get("squeeze_recent"))
    vcp = bool(d.get("vcp_confirmed") or d.get("vcp_proxy"))
    pocket = bool(d.get("pocket_pivot"))
    is_trig = bool(d.get("is_triggered"))
    win_prob = _num(d.get("est_win_prob"))
    base_score = _num(d.get("score")) or 40.0
    mtf = _num(d.get("mtf_score")) or 0.0
    event_days = _num(d.get("event_days"))
    turnover = _num(d.get("turnover_cr")) or 0.0

    if turnover < 3.0:
        return candidates

    ev_pen = -10.0 if (event_days is not None and event_days <= 7) else 0.0
    trigger_px = _num(d.get("trigger")) or px
    stop_px = _num(d.get("stop"))
    target_px = _num(d.get("target"))

    # Case 1: Trend Pullback / Buy-The-Dip (2-5D mean reversion in uptrend)
    if trend == "up" and (ext_label == "BUY-THE-DIP" or (rsi2 is not None and rsi2 <= 30) or setup in ("PULLBACK", "DIP-WATCH", "BOUNCE")):
        sc = 50.0 + (base_score - 40.0) * 0.4 + (10.0 if ext_label == "BUY-THE-DIP" else 4.0)
        if rsi2 is not None and rsi2 <= 20:
            sc += 8.0
        if win_prob is not None:
            sc += (win_prob - 0.45) * 30.0
        sc += ev_pen
        sl = stop_px if (stop_px and stop_px < px) else _price_tick_round(px - 1.5 * atr14)
        risk = max(px - sl, atr14 * 0.8)
        tgt = target_px if (target_px and target_px > px) else _price_tick_round(px + 2.2 * risk)
        rr = round((tgt - px) / risk, 2) if risk > 0 else 2.0
        candidates.append({
            "horizon": "swing",
            "side": "buy",
            "direction": "LONG",
            "setup": "SWING_DIP_PULLBACK",
            "score": round(_clip(sc), 1),
            "entry_low": _price_tick_round(px * 0.992),
            "entry_high": _price_tick_round(max(px * 1.005, trigger_px)),
            "stop": _price_tick_round(sl),
            "target": _price_tick_round(tgt),
            "rr": rr,
            "reason": f"{setup} · RSI2={rsi2 if rsi2 is not None else '—'}, RS={rs_pct:.0f}, MTF={mtf:.0f}",
            "bar_mode": "DAILY_SWING",
        })

    # Case 2: Stage-2 Breakout / VCP / Squeeze / Momentum (2-5D continuation)
    elif trend == "up" and (
        is_trig or setup in ("BREAKOUT", "RS-LEADER", "STAGE2-WATCH", "TREND-WATCH")
    ) and (ext_atr is None or ext_atr <= 2.3):
        sc = 46.0 + (base_score - 40.0) * 0.55 + (8.0 if is_trig else 0.0) + (6.0 if vcp else 0.0) + (5.0 if squeeze else 0.0) + (4.0 if pocket else 0.0)
        if win_prob is not None:
            sc += (win_prob - 0.45) * 30.0
        sc += ev_pen
        sl = stop_px if (stop_px and stop_px < px) else _price_tick_round(px - 1.5 * atr14)
        risk = max(px - sl, atr14 * 0.8)
        tgt = target_px if (target_px and target_px > px) else _price_tick_round(px + 2.2 * risk)
        rr = round((tgt - px) / risk, 2) if risk > 0 else 2.0
        s_tag = "SWING_BREAKOUT_TRIGGERED" if is_trig else ("SWING_VCP_COIL" if (vcp or squeeze) else f"SWING_{setup.replace('-', '_')}")
        candidates.append({
            "horizon": "swing",
            "side": "buy",
            "direction": "LONG",
            "setup": s_tag,
            "score": round(_clip(sc), 1),
            "entry_low": _price_tick_round(px * 0.994),
            "entry_high": _price_tick_round(max(px * 1.006, trigger_px)),
            "stop": _price_tick_round(sl),
            "target": _price_tick_round(tgt),
            "rr": rr,
            "reason": f"{setup}, {'VCP/' if vcp else ''}{'Squeeze, ' if squeeze else ''}RS={rs_pct:.0f}, RVOL={rvol:.2f}x",
            "bar_mode": "DAILY_SWING",
        })

    # Case 3: Downtrend Rally-Fade / Breakdown (2-5D Short-Watch)
    elif trend == "down" and (
        ext_label == "RALLY IN DOWNTREND"
        or (rsi2 is not None and rsi2 >= 72)
        or (adx14 >= 20 and dim > dip and (rs_resid is not None and rs_resid <= 40))
    ):
        is_fade = ext_label == "RALLY IN DOWNTREND" or (rsi2 is not None and rsi2 >= 72)
        sc = 48.0 + (12.0 if is_fade else 6.0) + min(12.0, max(0.0, adx14 - 18.0) * 0.5) + min(8.0, (dim - dip) * 0.25 if dim > dip else 0.0)
        sc += ev_pen
        sl = _price_tick_round(px + 1.5 * atr14)
        tgt = _price_tick_round(max(0.05, px - 2.2 * 1.5 * atr14))
        candidates.append({
            "horizon": "swing",
            "side": "short_candidate",
            "direction": "SHORT-WATCH",
            "setup": "SWING_RALLY_FADE" if is_fade else "SWING_DOWNTREND_BREAKDOWN",
            "score": round(_clip(sc), 1),
            "entry_low": _price_tick_round(px * 0.995),
            "entry_high": _price_tick_round(px * 1.005),
            "stop": sl,
            "target": tgt,
            "rr": 2.20,
            "reason": f"{ext_label or setup} · ADX={adx14:.0f}, DI-={dim:.0f}>DI+={dip:.0f}, RSI14={rsi14 if rsi14 is not None else '—'}",
            "bar_mode": "DAILY_SWING",
        })

    return candidates


def _cap_top(items: list[dict[str, Any]], limit: int = 5, max_per_sector: int = 2) -> list[dict[str, Any]]:
    if limit <= 0:
        return []
    ranked = sorted(items, key=lambda x: (-float(x.get("score") or 0.0), str(x.get("symbol") or "")))
    out: list[dict[str, Any]] = []
    seen_sym: set[str] = set()
    sec_counts: Counter[str] = Counter()
    for row in ranked:
        sym = str(row.get("symbol") or "")
        sec = str(row.get("sector") or "Unclassified")
        if sym in seen_sym or sec_counts[sec] >= max_per_sector:
            continue
        seen_sym.add(sym)
        sec_counts[sec] += 1
        out.append(row)
        if len(out) >= limit:
            break
    # If sector cap leaves fewer than limit, backfill cleanly from remaining symbols
    if len(out) < limit:
        for row in ranked:
            sym = str(row.get("symbol") or "")
            if sym in seen_sym:
                continue
            seen_sym.add(sym)
            out.append(row)
            if len(out) >= limit:
                break
    return out


def build_obos_fno_intelligence(
    daily_scan: dict[str, Any] | None,
    intraday_scan: dict[str, Any] | None = None,
    *,
    holdings: dict[str, int | float] | None = None,
    limit_per_bucket: int = 5,
    fno_path: Path | str | None = None,
) -> dict[str, Any]:
    """Build complete All-Universe + 237 F&O multi-horizon (Intraday, BTST, 2-5D Swing) research intelligence."""
    fno_list = load_fno_stocks(fno_path)
    fno_idx = fno_symbol_index(fno_list)

    daily_data = daily_scan or {}
    snap = daily_data.get("snapshot") or daily_data.get("rows") or []
    daily_by_sym: dict[str, dict[str, Any]] = {}
    for row in snap:
        sym = str(row.get("symbol") or row.get("key") or "").strip().upper()
        if sym:
            daily_by_sym[sym] = row

    intra_data = intraday_scan or {}
    intra_obs = intra_data.get("observations") or intra_data.get("rows") or []
    intra_by_sym: dict[str, dict[str, Any]] = {}
    for row in intra_obs:
        sym = str(row.get("key") or row.get("symbol") or "").strip().upper()
        if sym:
            intra_by_sym[sym] = row

    held_map = {str(k).strip().upper(): float(v) for k, v in (holdings or {}).items() if v and float(v) > 0}

    universe_buckets: dict[str, dict[str, list[dict[str, Any]]]] = {
        "intraday": {"buy": [], "sell_held": [], "short_candidate": []},
        "btst": {"buy": [], "sell_held": [], "short_candidate": []},
        "swing": {"buy": [], "sell_held": [], "short_candidate": []},
    }
    fno_buckets: dict[str, dict[str, list[dict[str, Any]]]] = {
        "intraday": {"buy": [], "sell_held": [], "short_candidate": []},
        "btst": {"buy": [], "sell_held": [], "short_candidate": []},
        "swing": {"buy": [], "sell_held": [], "short_candidate": []},
    }

    analyzed_by_sym: dict[str, dict[str, Any]] = {}
    all_symbols = set(daily_by_sym) | set(intra_by_sym)

    for sym in all_symbols:
        d = daily_by_sym.get(sym) or {}
        intra = intra_by_sym.get(sym)
        px = _num(intra.get("price") if intra else None) or _num(d.get("price")) or _num(d.get("close"))
        if not px or px <= 0:
            continue
        atr14 = _num(d.get("atr14")) or ((_num(intra.get("atr")) * 2.5) if (intra and _num(intra.get("atr"))) else px * 0.025)
        sector = str(d.get("sector") or (intra.get("sector") if intra else None) or "Unclassified")
        f_info = fno_idx.get(sym)
        lot_size = int(f_info["lot_size"]) if f_info else None
        lot_val_lakh = round(px * lot_size / 100_000.0, 2) if lot_size else None

        sigs = (
            _score_intraday(d, intra, px, atr14)
            + _score_btst(d, px, atr14)
            + _score_swing(d, px, atr14)
        )

        # Held exit signals if user holds cash shares
        held_qty = held_map.get(sym, 0.0)
        if held_qty > 0:
            trend = str(d.get("trend") or "").lower()
            ext_label = str(d.get("ext_label") or "")
            if ext_label in ("EXTENDED", "RALLY IN DOWNTREND") or trend == "down":
                exit_item = {
                    "symbol": sym,
                    "horizon": "swing" if ext_label == "EXTENDED" else "intraday",
                    "side": "sell_held",
                    "direction": "EXIT-HELD",
                    "setup": "PROFIT_BOOK_EXTENDED" if ext_label == "EXTENDED" else "HELD_TREND_EXIT",
                    "score": 72.0 if ext_label == "EXTENDED" else 68.0,
                    "price": round(px, 2),
                    "entry_low": round(px * 0.995, 2),
                    "entry_high": round(px * 1.005, 2),
                    "stop": round(px * 0.97, 2),
                    "target": round(px * 1.01, 2),
                    "rr": 1.0,
                    "reason": f"Held qty {int(held_qty)} · {ext_label or trend}",
                    "sector": sector,
                    "is_fno": bool(f_info),
                    "lot_size": lot_size,
                    "lot_value_lakh": lot_val_lakh,
                    "win_prob": _num(d.get("est_win_prob")),
                    "bar_mode": "HELD_REVIEW",
                }
                universe_buckets[exit_item["horizon"]]["sell_held"].append(exit_item)
                if f_info:
                    fno_buckets[exit_item["horizon"]]["sell_held"].append(exit_item)

        best = max(sigs, key=lambda x: x["score"]) if sigs else None
        for sig in sigs:
            item = {
                **sig,
                "symbol": sym,
                "fno_symbol": f_info["fno_symbol"] if f_info else sym,
                "company_name": str(d.get("name") or (f_info["company_name"] if f_info else sym)),
                "sector": sector,
                "price": round(px, 2),
                "chg_pct": _num(intra.get("chg_pct") if intra else None) if intra else _num(d.get("ret1")),
                "ret5": _num(d.get("ret5")),
                "rsi14": _num(d.get("rsi14")),
                "rsi2": _num(d.get("rsi2")),
                "rsi15": _num(intra.get("rsi15")) if intra else None,
                "vwap_atr": _num(intra.get("vwap_atr")) if intra else None,
                "orb": intra.get("orb") if intra else None,
                "rvol": _num(intra.get("rvol_t")) if (intra and _num(intra.get("rvol_t")) is not None) else _num(d.get("rvol")),
                "trend": str(d.get("trend") or (intra.get("daily_trend") if intra else None) or "unknown"),
                "ext_label": d.get("ext_label"),
                "win_prob": _num(d.get("est_win_prob")),
                "kelly_half_pct": _num(d.get("kelly_half_pct")),
                "vol_regime": d.get("vol_regime"),
                "turnover_cr": _num(d.get("turnover_cr")),
                "is_fno": bool(f_info),
                "lot_size": lot_size,
                "lot_value_lakh": lot_val_lakh,
                "bar_status": intra.get("bar_status") if intra else ("DAILY_EOD" if d else "UNKNOWN"),
            }
            universe_buckets[sig["horizon"]][sig["side"]].append(item)
            if f_info:
                fno_buckets[sig["horizon"]][sig["side"]].append(item)

        if f_info:
            base_score = _num(d.get("score")) or 0.0
            win_p = _num(d.get("est_win_prob"))
            best_score = best["score"] if best else round(base_score * 0.8, 1)
            horizons_matched = sorted({s["horizon"].upper() for s in sigs})
            analyzed_by_sym[sym] = {
                "fno_rank": f_info["fno_rank"],
                "fno_symbol": f_info["fno_symbol"],
                "universe_symbol": sym,
                "company_name": f_info["company_name"],
                "mapping_note": f_info.get("mapping_note") or "",
                "lot_size": lot_size,
                "lot_value_lakh": lot_val_lakh,
                "sector": sector,
                "sub_industry": d.get("sub_industry") or "—",
                "price": round(px, 2),
                "chg_pct": round(_num(intra.get("chg_pct")) if (intra and _num(intra.get("chg_pct")) is not None) else (_num(d.get("ret1")) or 0.0), 2),
                "ret5": round(_num(d.get("ret5")) or 0.0, 2),
                "trend": str(d.get("trend") or "unknown"),
                "daily_setup": str(d.get("setup") or "NEUTRAL-WATCH"),
                "ext_label": str(d.get("ext_label") or "NEUTRAL"),
                "os_score": round(_num(d.get("os_score")) or 0.0, 1),
                "ob_score": round(_num(d.get("ob_score")) or 0.0, 1),
                "rsi14": _num(d.get("rsi14")),
                "rsi2": _num(d.get("rsi2")),
                "crsi": _num(d.get("crsi")),
                "rsi15": _num(intra.get("rsi15")) if intra else None,
                "vwap_atr": _num(intra.get("vwap_atr")) if intra else None,
                "orb": intra.get("orb") if intra else None,
                "rvol_t": _num(intra.get("rvol_t")) if intra else None,
                "rvol": _num(d.get("rvol")),
                "close_pos": _num(d.get("close_pos")),
                "ext_atr": _num(d.get("ext_atr")),
                "adx14": _num(d.get("adx14")),
                "squeeze": bool(d.get("squeeze_on") or d.get("squeeze_recent")),
                "pocket_pivot": bool(d.get("pocket_pivot")),
                "vcp": bool(d.get("vcp_confirmed") or d.get("vcp_proxy")),
                "vol_regime": d.get("vol_regime") or "NORMAL",
                "sector_rotation": d.get("sector_rotation_stage") or "—",
                "win_prob_pct": round(win_p * 100.0, 1) if win_p is not None else None,
                "kelly_half_pct": _num(d.get("kelly_half_pct")),
                "turnover_cr": _num(d.get("turnover_cr")),
                "event_days": _num(d.get("event_days")),
                "has_15m": bool(intra),
                "bar_status": intra.get("bar_status") if intra else "DAILY_EOD",
                "bar_time": intra.get("bar_time") if intra else None,
                "best_horizon": best["horizon"] if best else "watch",
                "horizons_matched": horizons_matched,
                "direction": best["direction"] if best else ("SHORT-WATCH" if str(d.get("trend") or "").lower() == "down" else "NEUTRAL"),
                "signal": best["setup"] if best else str(d.get("setup") or "NEUTRAL"),
                "signal_score": best_score,
                "daily_score": round(base_score, 1),
                "signal_tier": "A+" if best_score >= 74 else ("A" if best_score >= 62 else ("B" if best_score >= 48 else "C")),
                "entry_low": best["entry_low"] if best else None,
                "entry_high": best["entry_high"] if best else None,
                "stop": best["stop"] if best else (_num(d.get("stop"))),
                "target": best["target"] if best else (_num(d.get("target"))),
                "rr": best["rr"] if best else _num(d.get("rr")),
                "reason": best["reason"] if best else f"{d.get('ext_label') or d.get('setup') or 'No active trigger'}",
                "signals": sorted(sigs, key=lambda x: -x["score"]),
            }

    # Build the complete 237-item F&O rows (plus note any unpriced symbol)
    fno_rows: list[dict[str, Any]] = []
    seen_fno_rank: set[int] = set()
    for f_entry in fno_list:
        usym = str(f_entry["universe_symbol"]).upper()
        matched = analyzed_by_sym.get(usym)
        if matched:
            fno_rows.append(matched)
            seen_fno_rank.add(int(f_entry["fno_rank"]))
        # Also include demerged alt ticker (e.g. TMCV for TATAMOTORS) if priced
        for alt in f_entry.get("alt_symbols") or ():
            asym = str(alt).upper()
            alt_row = analyzed_by_sym.get(asym)
            if alt_row:
                fno_rows.append({**alt_row, "fno_symbol": f"{f_entry['fno_symbol']} ({asym})"})
        if not matched:
            fno_rows.append({
                "fno_rank": f_entry["fno_rank"],
                "fno_symbol": f_entry["fno_symbol"],
                "universe_symbol": usym,
                "company_name": f_entry["company_name"],
                "mapping_note": f_entry.get("mapping_note") or "",
                "lot_size": f_entry["lot_size"],
                "lot_value_lakh": None,
                "sector": "—",
                "sub_industry": "—",
                "price": None,
                "chg_pct": None,
                "ret5": None,
                "trend": "unknown",
                "daily_setup": "NO_PRICE_DATA",
                "ext_label": "UNPRICED",
                "signal": "AWAITING_SCAN",
                "direction": "NEUTRAL",
                "best_horizon": "watch",
                "horizons_matched": [],
                "signal_score": 0.0,
                "daily_score": 0.0,
                "signal_tier": "C",
                "has_15m": False,
                "bar_status": "UNPRICED",
                "reason": "Run Daily/15m scan to price",
                "signals": [],
            })

    fno_rows.sort(key=lambda r: (-float(r.get("signal_score") or 0.0), -float(r.get("daily_score") or 0.0), int(r.get("fno_rank") or 999)))

    universe_horizons = {
        h: {s: _cap_top(universe_buckets[h][s], limit_per_bucket) for s in ("buy", "sell_held", "short_candidate")}
        for h in ("intraday", "btst", "swing")
    }
    fno_horizons = {
        h: {s: _cap_top(fno_buckets[h][s], limit_per_bucket) for s in ("buy", "sell_held", "short_candidate")}
        for h in ("intraday", "btst", "swing")
    }

    priced_fno = [r for r in fno_rows if (r.get("price") or 0) > 0]
    has_live_15m = any(r.get("bar_status") == "CURRENT_COMPLETED" for r in intra_obs)
    if has_live_15m and daily_by_sym:
        data_mode = "LIVE_15M_AND_DAILY"
    elif intra_by_sym and daily_by_sym:
        data_mode = "RESEARCH_DAILY_EOD_AND_15M"
    elif daily_by_sym:
        data_mode = "RESEARCH_DAILY_EOD"
    else:
        data_mode = "AWAITING_DAILY_SCAN"

    summary = {
        "total_fno_list": len(fno_list),
        "mapped_in_universe": len(fno_list),
        "priced_fno": len(priced_fno),
        "with_15m_bars": sum(1 for r in priced_fno if r.get("has_15m")),
        "long_candidates": sum(1 for r in priced_fno if r.get("direction") == "LONG"),
        "short_candidates": sum(1 for r in priced_fno if r.get("direction") == "SHORT-WATCH"),
        "intraday_ready": sum(1 for r in priced_fno if "INTRADAY" in (r.get("horizons_matched") or ())),
        "btst_ready": sum(1 for r in priced_fno if "BTST" in (r.get("horizons_matched") or ())),
        "swing_ready": sum(1 for r in priced_fno if "SWING" in (r.get("horizons_matched") or ())),
        "buy_the_dip_count": sum(1 for r in priced_fno if r.get("ext_label") == "BUY-THE-DIP"),
        "falling_knife_count": sum(1 for r in priced_fno if r.get("ext_label") == "FALLING KNIFE"),
        "extended_count": sum(1 for r in priced_fno if r.get("ext_label") == "EXTENDED"),
        "rally_in_downtrend_count": sum(1 for r in priced_fno if r.get("ext_label") == "RALLY IN DOWNTREND"),
        "corporate_mappings": [
            {"fno_symbol": r["fno_symbol"], "universe_symbol": r["universe_symbol"], "note": r["mapping_note"]}
            for r in fno_list if r.get("mapping_note")
        ],
    }

    return {
        "status": "READY" if daily_by_sym else "AWAITING_DAILY_SCAN",
        "data_mode": data_mode,
        "research_only": True,
        "fno_execution_enabled": False,
        "asof": daily_data.get("asof"),
        "intraday_at": intra_data.get("at") or intra_data.get("scanned_at"),
        "intraday_scope": (intra_data.get("meta") or {}).get("scope"),
        "universe_priced_count": len(daily_by_sym),
        "universe_horizons": universe_horizons,
        "fno_horizons": fno_horizons,
        "fno_summary": summary,
        "fno_rows": fno_rows,
    }
