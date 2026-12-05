"""S1 + S2 Dual Independent Trading Engine v5.4 CE10295.
Partial Python research approximation of the S1+S2 Pine strategy, NOT verified
against the TradingView Pine runtime. Computes shared indicators, confluence,
pattern rules, momentum and MODELED (not broker-confirmed) entries/partial exits.
"""
from __future__ import annotations
import math
from datetime import datetime, timedelta, time as clocktime
from zoneinfo import ZoneInfo
from typing import Any, Dict, List, Optional, Tuple


def calc_sma(data: List[float], period: int) -> List[float]:
    n = len(data)
    out = [float("nan")] * n
    if period <= 0 or n < period:
        return out
    s = sum(data[:period])
    out[period - 1] = s / period
    for i in range(period, n):
        s += data[i] - data[i - period]
        out[i] = s / period
    return out


def calc_ema(data: List[float], period: int) -> List[float]:
    n = len(data)
    out = [float("nan")] * n
    if period <= 0 or n == 0:
        return out
    k = 2.0 / (period + 1.0)
    # First valid EMA is SMA of first 'period' elements
    if n < period:
        return out
    sma_val = sum(data[:period]) / period
    out[period - 1] = sma_val
    for i in range(period, n):
        out[i] = data[i] * k + out[i - 1] * (1.0 - k)
    return out


def calc_rma(data: List[float], period: int) -> List[float]:
    """Wilder's moving average (RMA): alpha = 1 / period."""
    n = len(data)
    out = [float("nan")] * n
    if period <= 0 or n < period:
        return out
    alpha = 1.0 / period
    sma_val = sum(data[:period]) / period
    out[period - 1] = sma_val
    for i in range(period, n):
        out[i] = data[i] * alpha + out[i - 1] * (1.0 - alpha)
    return out


def calc_atr(highs: List[float], lows: List[float], closes: List[float], period: int = 14) -> List[float]:
    n = len(closes)
    tr = [0.0] * n
    for i in range(n):
        if i == 0:
            tr[i] = highs[i] - lows[i]
        else:
            tr[i] = max(
                highs[i] - lows[i],
                abs(highs[i] - closes[i - 1]),
                abs(lows[i] - closes[i - 1])
            )
    return calc_rma(tr, period)


def calc_rsi(closes: List[float], period: int = 14) -> List[float]:
    n = len(closes)
    out = [float("nan")] * n
    if n <= period:
        return out
    gains = [0.0] * n
    losses = [0.0] * n
    for i in range(1, n):
        diff = closes[i] - closes[i - 1]
        if diff > 0:
            gains[i] = diff
        else:
            losses[i] = -diff
    avg_gain = calc_rma(gains, period)
    avg_loss = calc_rma(losses, period)
    for i in range(period, n):
        g = avg_gain[i]
        l = avg_loss[i]
        if math.isnan(g) or math.isnan(l):
            continue
        if l == 0.0:
            out[i] = 100.0 if g > 0 else 50.0
        else:
            rs = g / l
            out[i] = 100.0 - (100.0 / (1.0 + rs))
    return out


def calc_macd(closes: List[float], fast: int = 12, slow: int = 26, signal: int = 9) -> Tuple[List[float], List[float], List[float]]:
    ema_fast = calc_ema(closes, fast)
    ema_slow = calc_ema(closes, slow)
    n = len(closes)
    macd_line = [float("nan")] * n
    for i in range(n):
        if not math.isnan(ema_fast[i]) and not math.isnan(ema_slow[i]):
            macd_line[i] = ema_fast[i] - ema_slow[i]
    # Filter valid macd line for signal EMA
    signal_line = [float("nan")] * n
    # Find first index where macd_line is not nan
    start_idx = 0
    while start_idx < n and math.isnan(macd_line[start_idx]):
        start_idx += 1
    if start_idx + signal <= n:
        clean_slice = macd_line[start_idx:]
        clean_sig = calc_ema(clean_slice, signal)
        for i, v in enumerate(clean_sig):
            signal_line[start_idx + i] = v

    hist = [float("nan")] * n
    for i in range(n):
        if not math.isnan(macd_line[i]) and not math.isnan(signal_line[i]):
            hist[i] = macd_line[i] - signal_line[i]
    return macd_line, signal_line, hist


def calc_dmi(highs: List[float], lows: List[float], closes: List[float], di_len: int = 14, adx_len: int = 14) -> Tuple[List[float], List[float], List[float]]:
    n = len(closes)
    plus_dm = [0.0] * n
    minus_dm = [0.0] * n
    tr = [0.0] * n
    for i in range(n):
        if i == 0:
            tr[i] = highs[i] - lows[i]
            continue
        up = highs[i] - highs[i - 1]
        down = lows[i - 1] - lows[i]
        if up > down and up > 0:
            plus_dm[i] = up
        if down > up and down > 0:
            minus_dm[i] = down
        tr[i] = max(
            highs[i] - lows[i],
            abs(highs[i] - closes[i - 1]),
            abs(lows[i] - closes[i - 1])
        )
    smooth_tr = calc_rma(tr, di_len)
    smooth_pdm = calc_rma(plus_dm, di_len)
    smooth_mdm = calc_rma(minus_dm, di_len)

    di_plus = [float("nan")] * n
    di_minus = [float("nan")] * n
    dx = [float("nan")] * n
    for i in range(di_len, n):
        t = smooth_tr[i]
        if not math.isnan(t) and t > 0:
            p = (smooth_pdm[i] / t) * 100.0
            m = (smooth_mdm[i] / t) * 100.0
            di_plus[i] = p
            di_minus[i] = m
            diff = abs(p - m)
            denom = p + m
            dx[i] = (diff / denom * 100.0) if denom > 0 else 0.0

    start_dx = di_len
    while start_dx < n and math.isnan(dx[start_dx]):
        start_dx += 1
    adx = [float("nan")] * n
    if start_dx + adx_len <= n:
        clean_dx = dx[start_dx:]
        clean_adx = calc_rma(clean_dx, adx_len)
        for i, v in enumerate(clean_adx):
            adx[start_dx + i] = v

    return di_plus, di_minus, adx


def calc_vwap(times: List[str], highs: List[float], lows: List[float], closes: List[float], volumes: List[float]) -> List[float]:
    n = len(closes)
    out = [float("nan")] * n
    cum_pv = 0.0
    cum_vol = 0.0
    current_day = None
    for i in range(n):
        t_day = times[i][:10] if len(times[i]) >= 10 else "day"
        if t_day != current_day:
            current_day = t_day
            cum_pv = 0.0
            cum_vol = 0.0
        hlc3 = (highs[i] + lows[i] + closes[i]) / 3.0
        v = volumes[i] if volumes[i] > 0 else 1.0
        cum_pv += hlc3 * v
        cum_vol += v
        out[i] = cum_pv / cum_vol if cum_vol > 0 else hlc3
    return out


_IST = ZoneInfo("Asia/Kolkata")

def _bar_ist(value):
    """Parse bar OPEN time and normalize to IST."""
    if isinstance(value, datetime):
        parsed = value
    else:
        s = str(value).strip().replace("Z", "+00:00")
        parsed = datetime.fromisoformat(s)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=_IST)
    return parsed.astimezone(_IST)


def _session_closing_bar(when, tf):
    """True for the last intraday bar OPEN ending on or after 15:30 IST."""
    minutes = {"1m":1, "3m":3, "5m":5, "15m":15, "30m":30, "60m":60, "1H":60}.get(tf)
    return bool(minutes and when.time() >= clocktime(9,15) and
                (when + timedelta(minutes=minutes)).time() >= clocktime(15,30))


def _partial_roi(is_long, entry, price):
    return ((price-entry) if is_long else (entry-price)) / max(0.000001,entry) * 100.0


class DualEngineS1S2:
    """Implements S1 & S2 Dual Independent Trading Engine v5.4."""

    def __init__(
        self,
        min_score: int = 60,
        conflict_margin: int = 20,
        min_adx: float = 20.0,
        sl1_pct: float = 0.50,  # configurable, not empirical optimal SL
        sl2_pct: float = 0.70,
        t1_r: float = 2.0,
        t2_r: float = 3.0,
        t3_r: float = 4.0,
        hard_stop_ceiling_pct: float = 1.50,
        use_trail: bool = True,
        trail_start_r: float = 1.5,
        trail_mult: float = 1.8,
        s2_confidence_floor: int = 60,
        enable_s1: bool = True,
        enable_s2: bool = True,
    ):
        self.min_score = min_score
        self.conflict_margin = conflict_margin
        self.min_adx = min_adx
        self.sl1_pct = sl1_pct
        self.sl2_pct = sl2_pct
        self.t1_r = t1_r
        self.t2_r = t2_r
        self.t3_r = t3_r
        self.hard_stop_ceiling_pct = hard_stop_ceiling_pct
        self.use_trail = use_trail
        self.trail_start_r = trail_start_r
        self.trail_mult = trail_mult
        self.s2_confidence_floor = s2_confidence_floor
        self.enable_s1 = enable_s1
        self.enable_s2 = enable_s2

    def analyze(self, bars: List[Dict[str, Any]], timeframe: str = "15m", instrument_type: str = "Index") -> Dict[str, Any]:
        n = len(bars)
        if n < 30:
            return {
                "status": "insufficient_data",
                "bars_count": n,
                "s1_signals": [],
                "s2_signals": [],
                "active_trade": None,
                "live_metrics": {},
                "trades": [],
            }

        times = [b["time"] for b in bars]
        opens = [float(b["open"]) for b in bars]
        highs = [float(b["high"]) for b in bars]
        lows = [float(b["low"]) for b in bars]
        closes = [float(b["close"]) for b in bars]
        volumes = [float(b.get("volume") or 0.0) for b in bars]

        # 1. Base Shared Indicators
        ema9 = calc_ema(closes, 9)
        ema13 = calc_ema(closes, 13)
        ema21 = calc_ema(closes, 21)
        ema50 = calc_ema(closes, 50)
        ema200 = calc_ema(closes, 200)
        vwap = calc_vwap(times, highs, lows, closes, volumes)
        atr14 = calc_atr(highs, lows, closes, 14)
        atr_ma50 = calc_sma(atr14, 50)
        rsi14 = calc_rsi(closes, 14)
        macd_l, macd_s, macd_h = calc_macd(closes, 12, 26, 9)
        di_plus, di_minus, adx14 = calc_dmi(highs, lows, closes, 14, 14)
        vol_sma20 = calc_sma(volumes, 20)

        # Timeframe-adaptive MACD for S2
        tf_macd_map = {
            "1m": (3, 10, 3),
            "3m": (4, 12, 4),
            "5m": (5, 13, 5),
            "15m": (8, 21, 5),
            "30m": (10, 24, 7),
            "60m": (12, 26, 9),
            "1H": (12, 26, 9),
            "4H": (14, 30, 9),
            "1D": (12, 26, 9),
        }
        s2_fast, s2_slow, s2_sig = tf_macd_map.get(timeframe, (8, 21, 5))
        s2_macd_l, s2_macd_s, s2_macd_h = calc_macd(closes, s2_fast, s2_slow, s2_sig)

        s1_signals = []
        s2_signals = []
        trades_ledger = []

        # State tracking for S1
        s1_in_trade = False
        s1_dir = "NONE"
        s1_entry_px = 0.0
        s1_entry_idx = 0
        s1_sl1 = 0.0
        s1_sl2 = 0.0
        s1_tsl = 0.0
        s1_tp1 = 0.0
        s1_tp2 = 0.0
        s1_tp3 = 0.0
        s1_t1_hit = False
        s1_t2_hit = False
        s1_t3_hit = False
        s1_remaining, s1_booked = 1.0, 0.0
        s1_partials = []
        s1_setup_reason = ""
        s1_pending_entry = False
        s1_pending_long = False
        s1_pending_setup = ""
        s1_pending_score = 0
        s1_last_sig_idx = -100

        # State tracking for S2
        s2_in_trade = False
        s2_dir = "NONE"
        s2_entry_px = 0.0
        s2_entry_idx = 0
        s2_sl = 0.0
        s2_tsl = 0.0
        s2_tp1 = 0.0
        s2_tp2 = 0.0
        s2_tp3 = 0.0
        s2_t1_hit = False
        s2_t2_hit = False
        s2_t3_hit = False
        s2_remaining, s2_booked = 1.0, 0.0
        s2_partials = []
        s2_last_sig_idx = -100
        s2_pending_entry = False
        s2_pending_long = False
        s2_pending_signal_idx = -1

        # Historical arrays & latest metrics
        latest_bull_score = 0.0
        latest_bear_score = 0.0
        latest_score_diff = 0.0
        latest_bias = "NEUTRAL"

        intraday_cash = instrument_type.lower() in ("stock", "equity", "cash") and timeframe in (
            "1m", "3m", "5m", "15m", "30m", "60m", "1H")
        parsed_times = [_bar_ist(t) for t in times] if intraday_cash else []
        for i in range(2, n):
            # Prevent old research logic from carrying a cash MIS position to next session.
            # When last-session bars are incomplete, this fallback settles at the last
            # *observed* prior close, NOT at an unknowable or fabricated 15:30 fill.
            if intraday_cash and parsed_times[i].date() != parsed_times[i-1].date():
                for engine in ("S1", "S2"):
                    active = s1_in_trade if engine == "S1" else s2_in_trade
                    if not active: continue
                    entry = s1_entry_px if engine == "S1" else s2_entry_px
                    direction = s1_dir if engine == "S1" else s2_dir
                    remaining = s1_remaining if engine == "S1" else s2_remaining
                    booked = s1_booked if engine == "S1" else s2_booked
                    partials = s1_partials if engine == "S1" else s2_partials
                    pnl = booked + remaining * _partial_roi(direction == "LONG", entry, closes[i-1])
                    trades_ledger.append({"id":f"{engine}_{len(trades_ledger)+1}",
                        "engine":engine,"dir":direction,"entry_bar":s1_entry_idx if engine == "S1" else s2_entry_idx,
                        "entry_time":times[s1_entry_idx if engine == "S1" else s2_entry_idx],
                        "entry_price":round(entry,2),"close_bar":i-1,"close_time":times[i-1],
                        "exit_price":round(closes[i-1],2),"pnl_pct":round(pnl,2),
                        "partial_fills":list(partials),"reason":"EOD_LAST_OBSERVED_BAR_FALLBACK",
                        "setup":s1_setup_reason if engine == "S1" else "Adaptive MACD"})
                    if engine == "S1": s1_in_trade, s1_dir = False, "NONE"
                    else: s2_in_trade, s2_dir = False, "NONE"
                s1_pending_entry = False  # pending next-bar orders never carry between sessions
                s2_pending_entry = False
            closing_bar = intraday_cash and _session_closing_bar(parsed_times[i], timeframe)
            c0, o0, h0, l0 = closes[i], opens[i], highs[i], lows[i]
            c1, o1, h1, l1 = closes[i - 1], opens[i - 1], highs[i - 1], lows[i - 1]
            c2, o2, h2, l2 = closes[i - 2], opens[i - 2], highs[i - 2], lows[i - 2]
            v0 = volumes[i]
            v_sma = vol_sma20[i] if not math.isnan(vol_sma20[i]) else 1.0

            # Vol and ATR factors
            atr_v = atr14[i] if not math.isnan(atr14[i]) else (h0 - l0)
            atr_ma = atr_ma50[i] if not math.isnan(atr_ma50[i]) else atr_v
            atr_exp = (atr_v / atr_ma) if atr_ma > 0 else 1.0
            usable_volume = v_sma > 0 and v0 > 0
            rel_vol = (v0 / v_sma) if usable_volume else 1.0
            vol_spike = v0 > v_sma * 1.5 if usable_volume else False
            vol_above = rel_vol > 1.2 if usable_volume else False
            rng0 = h0 - l0
            body0 = abs(c0 - o0)
            price_volume_proxy = (not usable_volume) and (atr_exp > 1.0) and (adx14[i] >= self.min_adx if not math.isnan(adx14[i]) else False) and (body0 >= atr_v * 0.35)
            vb_vol_ok = (vol_above or vol_spike) if usable_volume else (price_volume_proxy or (instrument_type == "Index" and body0 >= atr_v * 0.20))
            body_pct = (c0 - l0) / rng0 if rng0 > 0 else 0.5
            p_min_body = atr_v * 0.15
            p_big_body = atr_v * 0.55

            # ── 1. CANDLESTICK PATTERN RECOGNITION ──
            c_bull0 = c0 > o0
            c_bear0 = c0 < o0
            c_doji0 = rng0 > 0 and body0 <= rng0 * 0.10
            c_uwick0 = h0 - max(c0, o0)
            c_lwick0 = min(c0, o0) - l0

            c_bull1 = c1 > o1
            c_bear1 = c1 < o1
            c_body1 = abs(c1 - o1)
            c_bull2 = c2 > o2
            c_bear2 = c2 < o2
            c_body2 = abs(c2 - o2)

            pat_valid_bull = False
            pat_valid_bear = False
            pat_strong_bull = False
            pat_strong_bear = False
            pat_name = ""

            # Single Bar
            hammer = body0 >= p_min_body and c_lwick0 >= body0 * 2.0 and c_uwick0 <= body0 * 0.35 and c0 < ema21[i]
            inv_hammer = body0 >= p_min_body and c_uwick0 >= body0 * 2.0 and c_lwick0 <= body0 * 0.35 and c0 < ema21[i]
            shooting_star = body0 >= p_min_body and c_uwick0 >= body0 * 2.0 and c_lwick0 <= body0 * 0.35 and c0 > ema21[i]
            hanging_man = body0 >= p_min_body and c_lwick0 >= body0 * 2.0 and c_uwick0 <= body0 * 0.35 and c0 > ema21[i]
            bull_maru = c_bull0 and body0 >= p_big_body and c_uwick0 <= body0 * 0.05 and c_lwick0 <= body0 * 0.05
            bear_maru = c_bear0 and body0 >= p_big_body and c_uwick0 <= body0 * 0.05 and c_lwick0 <= body0 * 0.05

            # Double Bar
            bull_engulf = c_bear1 and c_bull0 and c_body1 >= p_min_body and body0 >= p_min_body and o0 <= c1 and c0 >= o1
            bear_engulf = c_bull1 and c_bear0 and c_body1 >= p_min_body and body0 >= p_min_body and o0 >= c1 and c0 <= o1
            bull_harami = c_bear1 and c_bull0 and c_body1 >= p_big_body * 0.65 and body0 < c_body1 * 0.55 and o0 > c1 and c0 < o1
            bear_harami = c_bull1 and c_bear0 and c_body1 >= p_big_body * 0.65 and body0 < c_body1 * 0.55 and o0 < c1 and c0 > o1
            piercing = c_bear1 and c_bull0 and c_body1 >= p_big_body * 0.55 and o0 < c1 and c0 > (c1 + (o1 - c1) * 0.5) and c0 < o1
            dark_cloud = c_bull1 and c_bear0 and c_body1 >= p_big_body * 0.55 and o0 > c1 and c0 < (o1 + (c1 - o1) * 0.5) and c0 > o1

            # Triple Bar
            morn_star = c_bear2 and c_body1 <= c_body2 * 0.45 and c_bull0 and c_body2 >= p_big_body * 0.55 and body0 >= p_big_body * 0.40 and c0 >= (c2 + (o2 - c2) * 0.5)
            eve_star = c_bull2 and c_body1 <= c_body2 * 0.45 and c_bear0 and c_body2 >= p_big_body * 0.55 and body0 >= p_big_body * 0.40 and c0 <= (o2 + (c2 - o2) * 0.5)
            soldiers = c_bull0 and c_bull1 and c_bull2 and c0 > c1 > c2 and body0 >= p_big_body * 0.4 and c_body1 >= p_big_body * 0.4 and c_body2 >= p_big_body * 0.4
            crows = c_bear0 and c_bear1 and c_bear2 and c0 < c1 < c2 and body0 >= p_big_body * 0.4 and c_body1 >= p_big_body * 0.4 and c_body2 >= p_big_body * 0.4

            if bull_engulf or morn_star or soldiers:
                pat_valid_bull = True
                pat_strong_bull = True
                pat_name = "Morning Star" if morn_star else ("3 White Soldiers" if soldiers else "Bull Engulf")
            elif hammer or inv_hammer or bull_maru or bull_harami or piercing:
                pat_valid_bull = True
                pat_name = "Hammer" if hammer else ("Inv Hammer" if inv_hammer else ("Marubozu Bull" if bull_maru else ("Bull Harami" if bull_harami else "Piercing")))

            if bear_engulf or eve_star or crows:
                pat_valid_bear = True
                pat_strong_bear = True
                pat_name = "Evening Star" if eve_star else ("3 Black Crows" if crows else "Bear Engulf")
            elif shooting_star or hanging_man or bear_maru or bear_harami or dark_cloud:
                pat_valid_bear = True
                pat_name = "Shooting Star" if shooting_star else ("Hanging Man" if hanging_man else ("Marubozu Bear" if bear_maru else ("Bear Harami" if bear_harami else "Dark Cloud")))

            # ── 2. S1 CONFLUENCE SCORE ENGINE (0-100) ──
            adx_val = adx14[i] if not math.isnan(adx14[i]) else 15.0
            dip = di_plus[i] if not math.isnan(di_plus[i]) else 0.0
            dim = di_minus[i] if not math.isnan(di_minus[i]) else 0.0
            rsi_val = rsi14[i] if not math.isnan(rsi14[i]) else 50.0
            vwap_val = vwap[i] if not math.isnan(vwap[i]) else c0
            vwap_dev = abs(c0 - vwap_val) / vwap_val if vwap_val > 0 else 0.0

            macdl = macd_l[i] if not math.isnan(macd_l[i]) else 0.0
            macds = macd_s[i] if not math.isnan(macd_s[i]) else 0.0
            macdh0 = macd_h[i] if not math.isnan(macd_h[i]) else 0.0
            macdh1 = macd_h[i - 1] if not math.isnan(macd_h[i - 1]) else 0.0
            macd_acc_bull = macdh0 > macdh1
            macd_acc_bear = macdh0 < macdh1

            e9, e21, e50 = ema9[i], ema21[i], ema50[i]
            htf_slope = (e9 - ema9[i - 1]) if i > 0 and not math.isnan(e9) and not math.isnan(ema9[i - 1]) else 0.0

            # Bull Score
            b_score = 0.0
            if adx_val >= self.min_adx and dip > dim:
                b_score += 20.0 if adx_val > 25.0 else (10.0 + (adx_val - self.min_adx) * (10.0 / max(1.0, 25.0 - self.min_adx)))
            if macdl > macds:
                b_score += 18.0 if macd_acc_bull else 10.0
            if c0 > vwap_val:
                b_score += 14.0 if vwap_dev > 0.003 else 7.0
            if not math.isnan(e9) and not math.isnan(e21) and not math.isnan(e50):
                if e9 > e21 > e50:
                    b_score += 14.0
                elif e9 > e21:
                    b_score += 7.0
            if vol_spike and body_pct > 0.6:
                b_score += 12.0
            elif (vol_above or vb_vol_ok) and body_pct > 0.5:
                b_score += 6.0
            b_score += max(0.0, min(10.0, (rsi_val - 50.0) * 0.5))
            if e9 > e21 and htf_slope > 0:
                b_score += 8.0
            if i >= 5 and c0 > max(highs[i - 5 : i]):
                b_score += 4.0
            if pat_strong_bull:
                b_score += 15.0
            elif pat_valid_bull:
                b_score += 10.0
            bull_score = min(b_score, 100.0)

            # Bear Score
            r_score = 0.0
            if adx_val >= self.min_adx and dim > dip:
                r_score += 20.0 if adx_val > 25.0 else (10.0 + (adx_val - self.min_adx) * (10.0 / max(1.0, 25.0 - self.min_adx)))
            if macdl < macds:
                r_score += 18.0 if macd_acc_bear else 10.0
            if c0 < vwap_val:
                r_score += 14.0 if vwap_dev > 0.003 else 7.0
            if not math.isnan(e9) and not math.isnan(e21) and not math.isnan(e50):
                if e9 < e21 < e50:
                    r_score += 14.0
                elif e9 < e21:
                    r_score += 7.0
            if vol_spike and body_pct < 0.4:
                r_score += 12.0
            elif (vol_above or vb_vol_ok) and body_pct < 0.5:
                r_score += 6.0
            r_score += max(0.0, min(10.0, (50.0 - rsi_val) * 0.5))
            if e9 < e21 and htf_slope < 0:
                r_score += 8.0
            if i >= 5 and c0 < min(lows[i - 5 : i]):
                r_score += 4.0
            if pat_strong_bear:
                r_score += 15.0
            elif pat_valid_bear:
                r_score += 10.0
            bear_score = min(r_score, 100.0)

            score_diff = bull_score - bear_score
            bias = "STR BULL" if score_diff >= 40 else ("STR BEAR" if score_diff <= -40 else ("MILD BULL" if score_diff > 0 else ("MILD BEAR" if score_diff < 0 else "NEUTRAL")))

            latest_bull_score = round(bull_score, 1)
            latest_bear_score = round(bear_score, 1)
            latest_score_diff = round(score_diff, 1)
            latest_bias = bias

            # ── 3. S1 TRADE EXECUTION & SIGNAL GATES ──
            # Reconstruct next bar open if pending entry
            if s1_pending_entry and not s1_in_trade:
                s1_in_trade = True
                s1_dir = "LONG" if s1_pending_long else "SHORT"
                s1_entry_px = o0
                s1_entry_idx = i
                s1_setup_reason = s1_pending_setup
                s1_pending_entry = False

                is_long = s1_dir == "LONG"
                eff_sl_pct = min(max(self.sl1_pct, 1.2 * max(0.0, atr_v) / max(s1_entry_px, 0.000001) * 100.0), self.hard_stop_ceiling_pct)
                s1_sl1 = s1_entry_px * (1.0 - eff_sl_pct / 100.0) if is_long else s1_entry_px * (1.0 + eff_sl_pct / 100.0)
                eff_sl2_pct = min(self.sl2_pct, self.hard_stop_ceiling_pct)
                s1_sl2 = s1_entry_px * (1.0 - eff_sl2_pct / 100.0) if is_long else s1_entry_px * (1.0 + eff_sl2_pct / 100.0)
                s1_tsl = s1_sl1

                risk = max(abs(s1_entry_px - s1_sl1), s1_entry_px * 0.001)
                sign = 1.0 if is_long else -1.0
                s1_tp1 = s1_entry_px + sign * risk * self.t1_r
                s1_tp2 = s1_entry_px + sign * risk * self.t2_r
                s1_tp3 = s1_entry_px + sign * risk * self.t3_r
                s1_t1_hit = False
                s1_t2_hit = False
                s1_t3_hit = False
                s1_remaining, s1_booked, s1_partials = 1.0, 0.0, []

            # Manage active S1 trade
            if s1_in_trade:
                is_long = s1_dir == "LONG"
                exit_price = None
                exit_reason = ""

                # Check stop gap / touch
                if (is_long and o0 <= s1_tsl) or (not is_long and o0 >= s1_tsl):
                    exit_price = o0
                    exit_reason = "STOP GAP"
                elif (is_long and l0 <= s1_tsl) or (not is_long and h0 >= s1_tsl):
                    exit_price = s1_tsl
                    exit_reason = "TRAIL/LOCK STOP" if s1_tsl != s1_sl1 else "INITIAL SL1"
                else:
                    # Check target hits
                    if not s1_t1_hit and ((is_long and h0 >= s1_tp1) or (not is_long and l0 <= s1_tp1)):
                        s1_t1_hit = True
                        s1_booked += (1/3) * _partial_roi(is_long,s1_entry_px,s1_tp1)
                        s1_remaining -= 1/3
                        s1_partials.append({"target":"TP1","fraction":round(1/3,4),"price":round(s1_tp1,2),"bar":i})
                        if self.use_trail and s1_tsl == s1_sl1:
                            s1_tsl = s1_entry_px  # Breakeven lock
                    if not s1_t2_hit and ((is_long and h0 >= s1_tp2) or (not is_long and l0 <= s1_tp2)):
                        s1_t2_hit = True
                        s1_booked += (1/3) * _partial_roi(is_long,s1_entry_px,s1_tp2)
                        s1_remaining -= 1/3
                        s1_partials.append({"target":"TP2","fraction":round(1/3,4),"price":round(s1_tp2,2),"bar":i})
                    if not s1_t3_hit and ((is_long and h0 >= s1_tp3) or (not is_long and l0 <= s1_tp3)):
                        s1_t3_hit = True
                        s1_booked += (1/3) * _partial_roi(is_long,s1_entry_px,s1_tp3)
                        s1_remaining = 0.0
                        s1_partials.append({"target":"TP3","fraction":round(1/3,4),"price":round(s1_tp3,2),"bar":i})
                        exit_price, exit_reason = s1_tp3, "TP3_FILLED"

                    # Trailing Stop update
                    if self.use_trail and s1_t1_hit:
                        trail_dist = atr_v * self.trail_mult
                        if is_long:
                            candidate_tsl = h0 - trail_dist
                            if candidate_tsl > s1_tsl:
                                s1_tsl = candidate_tsl
                        else:
                            candidate_tsl = l0 + trail_dist
                            if candidate_tsl < s1_tsl:
                                s1_tsl = candidate_tsl

                if exit_price is not None:
                    pnl_pct = s1_booked + s1_remaining * _partial_roi(is_long, s1_entry_px, exit_price)
                    trades_ledger.append({
                        "id": f"S1_{len(trades_ledger)+1}",
                        "engine": "S1",
                        "dir": s1_dir,
                        "entry_bar": s1_entry_idx,
                        "entry_time": times[s1_entry_idx],
                        "entry_price": round(s1_entry_px, 2),
                        "close_bar": i,
                        "close_time": times[i],
                        "exit_price": round(exit_price, 2),
                        "pnl_pct": round(pnl_pct, 2),
                        "reason": exit_reason,
                        "partial_fills":list(s1_partials),
                        "setup": s1_setup_reason,
                    })
                    s1_in_trade = False
                    s1_dir = "NONE"

            # Check new S1 Signals (Confirmed on closed bar)
            if self.enable_s1 and not closing_bar and not s1_in_trade and not s1_pending_entry and (i - s1_last_sig_idx) >= 3:
                s1_buy_gate = (
                    adx_val >= self.min_adx
                    and bull_score >= self.min_score
                    and (bull_score - bear_score) >= self.conflict_margin
                    and bear_score < 45.0
                    and vb_vol_ok
                    and body_pct > 0.5
                )
                s1_sell_gate = (
                    adx_val >= self.min_adx
                    and bear_score >= self.min_score
                    and (bear_score - bull_score) >= self.conflict_margin
                    and bull_score < 45.0
                    and vb_vol_ok
                    and body_pct < 0.5
                )

                if s1_buy_gate or s1_sell_gate:
                    is_buy = s1_buy_gate
                    setup = pat_name if pat_name else ("Breakout" if i >= 20 and h0 > max(highs[i - 20 : i]) else "Trend")
                    s1_pending_entry = True
                    s1_pending_long = is_buy
                    s1_pending_setup = setup
                    s1_pending_score = int(bull_score if is_buy else bear_score)
                    s1_last_sig_idx = i

                    # Estimated levels at signal bar
                    eff_sl_pct = min(max(self.sl1_pct, 1.2 * max(0.0, atr_v) / max(c0, 0.000001) * 100.0), self.hard_stop_ceiling_pct)
                    est_sl = c0 * (1.0 - eff_sl_pct / 100.0) if is_buy else c0 * (1.0 + eff_sl_pct / 100.0)
                    r = max(abs(c0 - est_sl), c0 * 0.001)
                    s1_signals.append({
                        "bar_index": i,
                        "time": times[i],
                        "type": "BUY" if is_buy else "SELL",
                        "engine": "S1",
                        "price": round(c0, 2),
                        "sl1": round(est_sl, 2),
                        "t1": round(c0 + (r * self.t1_r if is_buy else -r * self.t1_r), 2),
                        "t2": round(c0 + (r * self.t2_r if is_buy else -r * self.t2_r), 2),
                        "t3": round(c0 + (r * self.t3_r if is_buy else -r * self.t3_r), 2),
                        "pattern": setup,
                        "score": s1_pending_score,
                    })

            # ── 4. S2 ADAPTIVE MACD & MOMENTUM BURST ENGINE ──
            # S2 Momentum Burst detection
            lookback_burst = 2 if timeframe in ("15m", "30m") else (3 if timeframe == "5m" else 1)
            burst_thresh = 0.25 if instrument_type == "Index" else 0.60
            price_chg = ((c0 - closes[i - lookback_burst]) / closes[i - lookback_burst] * 100.0) if i >= lookback_burst and closes[i - lookback_burst] > 0 else 0.0
            s2_bull_burst = price_chg >= burst_thresh and vol_above
            s2_bear_burst = price_chg <= -burst_thresh and vol_above

            # S2 Adaptive MACD status
            s2_m_l = s2_macd_l[i] if not math.isnan(s2_macd_l[i]) else 0.0
            s2_m_s = s2_macd_s[i] if not math.isnan(s2_macd_s[i]) else 0.0
            s2_m_h0 = s2_macd_h[i] if not math.isnan(s2_macd_h[i]) else 0.0
            s2_m_h1 = s2_macd_h[i - 1] if not math.isnan(s2_macd_h[i - 1]) else 0.0
            s2_macd_bull = s2_m_l > s2_m_s and s2_m_h0 > 0
            s2_macd_bear = s2_m_l < s2_m_s and s2_m_h0 < 0

            # S2 Confidence Heuristic (0-100)
            s2_conf_bull = 50.0
            if s2_macd_bull:
                s2_conf_bull += 15.0
            if s2_m_h0 > s2_m_h1:
                s2_conf_bull += 10.0
            if c0 > vwap_val:
                s2_conf_bull += 10.0
            if s2_bull_burst:
                s2_conf_bull += 20.0
            if adx_val > 20:
                s2_conf_bull += 10.0
            s2_conf_bull = min(100.0, s2_conf_bull)

            s2_conf_bear = 50.0
            if s2_macd_bear:
                s2_conf_bear += 15.0
            if s2_m_h0 < s2_m_h1:
                s2_conf_bear += 10.0
            if c0 < vwap_val:
                s2_conf_bear += 10.0
            if s2_bear_burst:
                s2_conf_bear += 20.0
            if adx_val > 20:
                s2_conf_bear += 10.0
            s2_conf_bear = min(100.0, s2_conf_bear)

            # A completed-bar signal only schedules an entry. It cannot claim a fill at
            # its own close. S2 fills at the next observed bar's open, with stop distance
            # based on completed prior-bar ATR (no current-bar high/low lookahead).
            if s2_pending_entry and not s2_in_trade:
                is_buy = s2_pending_long
                s2_pending_entry = False
                if o0 > 0 and math.isfinite(o0):
                    s2_in_trade = True
                    s2_dir = "LONG" if is_buy else "SHORT"
                    s2_entry_px = o0
                    s2_entry_idx = i
                    prior_atr = atr14[i - 1] if math.isfinite(atr14[i - 1]) and atr14[i - 1] > 0 else max(h1 - l1, o0 * 0.001)
                    stop_dist = min(prior_atr * 2.0, o0 * self.hard_stop_ceiling_pct / 100.0)
                    s2_sl = (o0 - stop_dist) if is_buy else (o0 + stop_dist)
                    s2_tsl = s2_sl
                    risk = max(abs(s2_entry_px - s2_sl), s2_entry_px * 0.001)
                    s2_tp1 = s2_entry_px + (risk * self.t1_r if is_buy else -risk * self.t1_r)
                    s2_tp2 = s2_entry_px + (risk * self.t2_r if is_buy else -risk * self.t2_r)
                    s2_tp3 = s2_entry_px + (risk * self.t3_r if is_buy else -risk * self.t3_r)
                    s2_t1_hit = s2_t2_hit = s2_t3_hit = False
                    s2_remaining, s2_booked, s2_partials = 1.0, 0.0, []
                    if 0 <= s2_pending_signal_idx < len(s2_signals):
                        s2_signals[s2_pending_signal_idx].update({
                            "entry_status": "FILLED_NEXT_BAR_OPEN_RESEARCH",
                            "entry_price": round(o0, 2), "entry_time": times[i],
                            "sl1": round(s2_sl, 2), "t1": round(s2_tp1, 2),
                            "t2": round(s2_tp2, 2), "t3": round(s2_tp3, 2),
                        })

            # Manage active S2 trade: conservative stop precedence on entry bar.
            if s2_in_trade:
                is_long = s2_dir == "LONG"
                exit_price = None
                exit_reason = ""

                if (is_long and o0 <= s2_tsl) or (not is_long and o0 >= s2_tsl):
                    exit_price = o0
                    exit_reason = "S2 STOP GAP"
                elif (is_long and l0 <= s2_tsl) or (not is_long and h0 >= s2_tsl):
                    exit_price = s2_tsl
                    exit_reason = "S2 TRAIL/SL"
                else:
                    if not s2_t1_hit and ((is_long and h0 >= s2_tp1) or (not is_long and l0 <= s2_tp1)):
                        s2_t1_hit = True
                        s2_booked += (1/3) * _partial_roi(is_long,s2_entry_px,s2_tp1)
                        s2_remaining -= 1/3
                        s2_partials.append({"target":"TP1","fraction":round(1/3,4),"price":round(s2_tp1,2),"bar":i})
                        if s2_tsl == s2_sl:
                            s2_tsl = s2_entry_px  # Breakeven
                    if not s2_t2_hit and ((is_long and h0 >= s2_tp2) or (not is_long and l0 <= s2_tp2)):
                        s2_t2_hit = True
                        s2_booked += (1/3) * _partial_roi(is_long,s2_entry_px,s2_tp2)
                        s2_remaining -= 1/3
                        s2_partials.append({"target":"TP2","fraction":round(1/3,4),"price":round(s2_tp2,2),"bar":i})
                    if not s2_t3_hit and ((is_long and h0 >= s2_tp3) or (not is_long and l0 <= s2_tp3)):
                        s2_t3_hit = True
                        s2_booked += (1/3) * _partial_roi(is_long,s2_entry_px,s2_tp3)
                        s2_remaining = 0.0
                        s2_partials.append({"target":"TP3","fraction":round(1/3,4),"price":round(s2_tp3,2),"bar":i})
                        exit_price, exit_reason = s2_tp3, "S2_TP3_FILLED"

                    if s2_t1_hit:
                        trail_d = atr_v * 1.5
                        if is_long:
                            cand = h0 - trail_d
                            if cand > s2_tsl:
                                s2_tsl = cand
                        else:
                            cand = l0 + trail_d
                            if cand < s2_tsl:
                                s2_tsl = cand

                if exit_price is not None:
                    pnl_pct = s2_booked + s2_remaining * _partial_roi(is_long, s2_entry_px, exit_price)
                    trades_ledger.append({
                        "id": f"S2_{len(trades_ledger)+1}",
                        "engine": "S2",
                        "dir": s2_dir,
                        "entry_bar": s2_entry_idx,
                        "entry_time": times[s2_entry_idx],
                        "entry_price": round(s2_entry_px, 2),
                        "close_bar": i,
                        "close_time": times[i],
                        "exit_price": round(exit_price, 2),
                        "pnl_pct": round(pnl_pct, 2),
                        "reason": exit_reason,
                        "partial_fills":list(s2_partials),
                        "setup": "Burst" if s2_bull_burst or s2_bear_burst else "Adaptive MACD",
                    })
                    s2_in_trade = False
                    s2_dir = "NONE"

            # A signal confirmed at bar close becomes a pending next-bar-open intent.
            if self.enable_s2 and not closing_bar and not s2_in_trade and not s2_pending_entry and (i - s2_last_sig_idx) >= 3:
                s2_buy_gate = (s2_bull_burst or (s2_macd_bull and s2_m_h0 > s2_m_h1 and c0 > ema21[i])) and s2_conf_bull >= self.s2_confidence_floor
                s2_sell_gate = (s2_bear_burst or (s2_macd_bear and s2_m_h0 < s2_m_h1 and c0 < ema21[i])) and s2_conf_bear >= self.s2_confidence_floor
                if s2_buy_gate or s2_sell_gate:
                    is_buy = bool(s2_buy_gate)
                    s2_pending_entry = True
                    s2_pending_long = is_buy
                    s2_last_sig_idx = i
                    s2_pending_signal_idx = len(s2_signals)
                    s2_signals.append({
                        "bar_index": i, "time": times[i], "type": "BUY" if is_buy else "SELL",
                        "engine": "S2", "price": round(c0, 2), "signal_price": round(c0, 2),
                        "entry_status": "PENDING_NEXT_BAR_OPEN_RESEARCH", "entry_price": None,
                        "sl1": None, "t1": None, "t2": None, "t3": None,
                        "burst": bool(s2_bull_burst or s2_bear_burst),
                        "conf": int(s2_conf_bull if is_buy else s2_conf_bear),
                    })

            # Intraday cash MIS exit: settle at the observed closing candle, never
            # carry a cash intraday short through an overnight gap. This simulated
            # settlement is distinct from an accepted broker exit.
            if closing_bar:
                for engine in ("S1", "S2"):
                    active = s1_in_trade if engine == "S1" else s2_in_trade
                    if not active: continue
                    entry = s1_entry_px if engine == "S1" else s2_entry_px
                    direction = s1_dir if engine == "S1" else s2_dir
                    rem = s1_remaining if engine == "S1" else s2_remaining
                    booked = s1_booked if engine == "S1" else s2_booked
                    partials = s1_partials if engine == "S1" else s2_partials
                    pnl = booked + rem * _partial_roi(direction == "LONG", entry, c0)
                    trades_ledger.append({"id":f"{engine}_{len(trades_ledger)+1}",
                        "engine":engine,"dir":direction,
                        "entry_bar":s1_entry_idx if engine == "S1" else s2_entry_idx,
                        "entry_time":times[s1_entry_idx if engine == "S1" else s2_entry_idx],
                        "entry_price":round(entry,2),"close_bar":i,"close_time":times[i],
                        "exit_price":round(c0,2),"pnl_pct":round(pnl,2),
                        "partial_fills":list(partials),"reason":"CASH_INTRADAY_EOD_SIMULATED",
                        "setup":s1_setup_reason if engine == "S1" else "Adaptive MACD"})
                    if engine == "S1": s1_in_trade, s1_dir = False, "NONE"
                    else: s2_in_trade, s2_dir = False, "NONE"
                s1_pending_entry = False

        # Compile active trade snapshot
        active_trade = None
        if s1_in_trade:
            last_c = closes[-1]
            pnl = (last_c - s1_entry_px) / s1_entry_px * 100.0 if s1_dir == "LONG" else (s1_entry_px - last_c) / s1_entry_px * 100.0
            active_trade = {
                "engine": "S1",
                "dir": s1_dir,
                "entry_price": round(s1_entry_px, 2),
                "entry_time": times[s1_entry_idx],
                "current_price": round(last_c, 2),
                "current_pnl_pct": round(pnl, 2),
                "sl": round(s1_tsl, 2),
                "t1": round(s1_tp1, 2),
                "t2": round(s1_tp2, 2),
                "t3": round(s1_tp3, 2),
                "reason": s1_setup_reason,
                "remaining_fraction":round(s1_remaining,4),"partial_fills":list(s1_partials),
            }
        elif s2_in_trade:
            last_c = closes[-1]
            pnl = (last_c - s2_entry_px) / s2_entry_px * 100.0 if s2_dir == "LONG" else (s2_entry_px - last_c) / s2_entry_px * 100.0
            active_trade = {
                "engine": "S2",
                "dir": s2_dir,
                "entry_price": round(s2_entry_px, 2),
                "entry_time": times[s2_entry_idx],
                "current_price": round(last_c, 2),
                "current_pnl_pct": round(pnl, 2),
                "sl": round(s2_tsl, 2),
                "t1": round(s2_tp1, 2),
                "t2": round(s2_tp2, 2),
                "t3": round(s2_tp3, 2),
                "reason": "Adaptive S2",
                "remaining_fraction":round(s2_remaining,4),"partial_fills":list(s2_partials),
            }

        # Both engines may be active. Preserve original active_trade key for older UI.
        active_trades = {"s1": active_trade if active_trade and active_trade.get("engine") == "S1" else None,
                         "s2": active_trade if active_trade and active_trade.get("engine") == "S2" else None,
                         "pending_s1": {"side": "LONG" if s1_pending_long else "SHORT", "setup": s1_pending_setup}
                         if s1_pending_entry else None}
        if s2_in_trade and active_trades["s2"] is None:
            last_c = closes[-1]
            pnl = (last_c - s2_entry_px) / s2_entry_px * 100.0 if s2_dir == "LONG" else (s2_entry_px - last_c) / s2_entry_px * 100.0
            active_trades["s2"] = {"engine":"S2","dir":s2_dir,"entry_price":round(s2_entry_px,2),
                                    "entry_time":times[s2_entry_idx],"current_price":round(last_c,2),
                                    "current_pnl_pct":round(pnl,2),"sl":round(s2_tsl,2),
                                    "t1":round(s2_tp1,2),"t2":round(s2_tp2,2),"t3":round(s2_tp3,2),"reason":"Adaptive S2"}
        # Summary performance metrics
        wins = [t for t in trades_ledger if t["pnl_pct"] > 0]
        losses = [t for t in trades_ledger if t["pnl_pct"] < 0]
        net_pnl = sum(t["pnl_pct"] for t in trades_ledger)
        win_rate = (len(wins) / len(trades_ledger) * 100.0) if trades_ledger else 0.0

        return {
            "status": "ok",
            "timeframe": timeframe,
            "instrument": instrument_type,
            "bars_analyzed": n,
            "s1_signals": s1_signals,
            "s2_signals": s2_signals,
            "active_trade": active_trade,
            "active_trades": active_trades,
            "model_warning": "Research simulation only; Pine bar-for-bar parity, fills and protective stops unverified.",
            "live_metrics": {
                "bull_score": latest_bull_score,
                "bear_score": latest_bear_score,
                "score_diff": latest_score_diff,
                "bias": latest_bias,
                "adx": round(adx14[-1] if not math.isnan(adx14[-1]) else 0.0, 1),
                "rsi": round(rsi14[-1] if not math.isnan(rsi14[-1]) else 50.0, 1),
                "vwap": round(vwap[-1] if not math.isnan(vwap[-1]) else closes[-1], 2),
                "atr": round(atr14[-1] if not math.isnan(atr14[-1]) else 0.0, 2),
            },
            "stats": {
                "total_trades": len(trades_ledger),
                "win_trades": len(wins),
                "loss_trades": len(losses),
                "win_rate_pct": round(win_rate, 1),
                "net_pnl_pct": round(net_pnl, 2),
            },
            "recent_trades": trades_ledger[-30:],
        }
