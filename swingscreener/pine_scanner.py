"""Unified Custom Pine Script v6 Scanner & Multi-Engine Signal Bridge for AlphaPulse Quant v6.0.

Provides:
  1. Bar-by-bar extraction of all AlphaPulse Quant v6.0 setups (BREAKOUT, RS-LEADER, PULLBACK, BOUNCE,
     BUY-THE-DIP, FALLING KNIFE, Pocket Pivot, VCP, TTM Squeeze) and trade plans (Buy-Stop, Stop, Target, AVWAP).
  2. Integration with S1 + S2 Dual Independent Engine v5.4 (`engine_s1_s2.py`).
  3. Safe, fast, zero-dependency Custom Pine Script v6 expression & scanner evaluator (`CustomPineScanner`)
     supporting `ta.ema`, `ta.sma`, `ta.rma`, `ta.vwap`, `ta.rsi`, `ta.atr`, `ta.macd`, `ta.supertrend`,
     `ta.bb`, `ta.dmi`, `ta.adx`, `ta.highest`, `ta.lowest`, `ta.crossover`, `ta.crossunder`, `ta.change`,
     `ta.crsi`, `ta.cmf`, `ta.rvol`, `ta.avwap`, `ta.ibs`, `plot()`, `hline()`, `plotshape()`,
     `alertcondition()`, `strategy.entry()`, and custom `buy_signal` / `sell_signal` / `scan_cond` rules.
  4. Zero-redundancy Universe Pine Scanner that evaluates custom Pine scripts across the shared
     AlphaPulse `Store` / `_LAST["data"]` / `_INTRA_CACHE` without duplicate network fetches.
"""
from __future__ import annotations
import ast
import math
import re
from typing import Any, Dict, List, Optional, Tuple
import numpy as np
import pandas as pd

from . import features as FT, setups as ST
from .safe_expression import safe_expression
from .panel import build_panel
from engine_s1_s2 import (
    DualEngineS1S2,
    calc_sma,
    calc_ema,
    calc_rma,
    calc_atr,
    calc_rsi,
    calc_macd,
    calc_dmi,
    calc_vwap,
)

PRESET_PINE_SCANNERS: Dict[str, Dict[str, str]] = {
    "alphapulse_4setup": {
        "name": "AlphaPulse 4-Setup Unified Scanner (Breakout / RS-Leader / Pullback / Bounce)",
        "description": "Checks all 4 AlphaPulse swing setups + VCP + Pocket Pivot + Buy-Stop/SL/Target on the chart",
        "code": (
            "//@version=6\n"
            "indicator('AlphaPulse 4-Setup Unified Scanner', overlay=true)\n"
            "ema20 = ta.ema(close, 20)\n"
            "sma50 = ta.sma(close, 50)\n"
            "sma200 = ta.sma(close, 200)\n"
            "avwap20 = ta.avwap(20)\n"
            "st = ta.supertrend(3.0, 10)\n"
            "rsi14 = ta.rsi(close, 14)\n"
            "rsi2 = ta.rsi(close, 2)\n"
            "crsi = ta.crsi(100)\n"
            "adx14 = ta.adx(14)\n"
            "rvol = ta.rvol(20)\n"
            "hi20 = ta.highest(high[1], 20)\n"
            "stage2 = close > sma50 and sma50 > sma200\n"
            "breakout_sig = stage2 and close > hi20 and rvol >= 1.5 and adx14 >= 18\n"
            "pullback_sig = close > sma200 and rsi14 >= 32 and rsi14 <= 55 and low <= ema20 * 1.015 and close >= ema20 * 0.985 and close > open\n"
            "bounce_sig = close > sma200 and (rsi2 < 10 or crsi <= 18) and close > ema20 * 0.94\n"
            "buy_signal = breakout_sig or pullback_sig or bounce_sig\n"
            "sell_signal = close < sma50 and rsi14 > 72\n"
            "plot(ema20, title='EMA 20', color='#38bdf8')\n"
            "plot(sma50, title='SMA 50', color='#fbbf24')\n"
            "plot(sma200, title='SMA 200', color='#a855f7')\n"
            "plot(avwap20, title='SwingLow AVWAP(20)', color='#22d3ee')\n"
            "plotshape(breakout_sig, title='BREAKOUT', style='labelup', location='belowbar', color='#a855f7', text='BRK')\n"
            "plotshape(pullback_sig, title='PULLBACK', style='labelup', location='belowbar', color='#06b6d4', text='PB')\n"
            "plotshape(bounce_sig, title='BOUNCE', style='labelup', location='belowbar', color='#f59e0b', text='BNC')\n"
        ),
    },
    "haiku_s1_s2": {
        "name": "Haiku S1 + S2 Dual Independent Engine v5.4 CE10295",
        "description": "10-part Confluence Score, 55+ Candlestick Patterns, Adaptive MACD & Momentum Bursts",
        "code": (
            "//@version=6\n"
            "indicator('S1 + S2 | DUAL INDEPENDENT v5.4 CE10295', overlay=true)\n"
            "ema9 = ta.ema(close, 9)\n"
            "ema21 = ta.ema(close, 21)\n"
            "ema50 = ta.ema(close, 50)\n"
            "vwap_line = ta.vwap(hlc3)\n"
            "rsi14 = ta.rsi(close, 14)\n"
            "adx14 = ta.adx(14)\n"
            "rvol = ta.rvol(20)\n"
            "buy_signal = ta.crossover(ema9, ema21) and close > vwap_line and adx14 >= 20 and rsi14 > 52\n"
            "sell_signal = ta.crossunder(ema9, ema21) and close < vwap_line and adx14 >= 20 and rsi14 < 48\n"
            "plot(ema9, title='EMA 9', color='#f59e0b')\n"
            "plot(ema21, title='EMA 21', color='#3b82f6')\n"
            "plot(ema50, title='EMA 50', color='#a855f7')\n"
            "plot(vwap_line, title='Session VWAP', color='#ec4899')\n"
            "plotshape(buy_signal, title='EMA9x21 Bull', style='triangleup', location='belowbar', color='#10b981', text='EMA+VWAP')\n"
            "plotshape(sell_signal, title='EMA9x21 Bear', style='triangledown', location='abovebar', color='#f43f5e', text='BEAR')\n"
        ),
    },
    "vcp_pocket_pivot": {
        "name": "VCP Contraction + TTM Squeeze + Pocket Pivot Institutional Scanner",
        "description": "Detects volatility contraction breakouts and institutional pocket-pivot volume surges",
        "code": (
            "//@version=6\n"
            "indicator('VCP + Pocket Pivot Institutional Scanner', overlay=true)\n"
            "ema20 = ta.ema(close, 20)\n"
            "sma50 = ta.sma(close, 50)\n"
            "atr10 = ta.atr(10)\n"
            "atr50 = ta.atr(50)\n"
            "cmf20 = ta.cmf(20)\n"
            "rvol = ta.rvol(20)\n"
            "hi20 = ta.highest(high[1], 20)\n"
            "vcp_tight = atr10 < atr50 * 0.90\n"
            "pocket_piv = close > close[1] and close > ema20 and rvol >= 1.35 and cmf20 > 0.05\n"
            "vcp_brk = vcp_tight and close > hi20 and rvol >= 1.4\n"
            "buy_signal = vcp_brk or pocket_piv\n"
            "plot(ema20, title='EMA 20', color='#38bdf8')\n"
            "plot(sma50, title='SMA 50', color='#f59e0b')\n"
            "plotshape(vcp_brk, title='VCP Breakout', style='labelup', location='belowbar', color='#a855f7', text='VCP-BRK')\n"
            "plotshape(pocket_piv, title='Pocket Pivot', style='triangleup', location='belowbar', color='#10b981', text='PP')\n"
        ),
    },
    "meanrev_crsi_dip": {
        "name": "Connors RSI(3,2,100) + RSI(2) + IBS Uptrend Buy-The-Dip Scanner",
        "description": "Finds deeply oversold pullbacks inside a primary Stage-2 / 200-DMA uptrend",
        "code": (
            "//@version=6\n"
            "indicator('Connors RSI + RSI(2) Buy-The-Dip Scanner', overlay=true)\n"
            "ema5 = ta.ema(close, 5)\n"
            "ema20 = ta.ema(close, 20)\n"
            "sma200 = ta.sma(close, 200)\n"
            "rsi2 = ta.rsi(close, 2)\n"
            "crsi = ta.crsi(100)\n"
            "ibs = ta.ibs()\n"
            "uptrend = close > sma200\n"
            "dip_buy = uptrend and (rsi2 < 10 or crsi <= 18 or (ibs < 0.20 and close < ema5))\n"
            "overbought_exit = rsi2 > 90 and close > ema5\n"
            "buy_signal = dip_buy\n"
            "sell_signal = overbought_exit\n"
            "plot(ema5, title='EMA 5', color='#22d3ee')\n"
            "plot(ema20, title='EMA 20', color='#6366f1')\n"
            "plot(sma200, title='SMA 200', color='#f59e0b')\n"
            "plotshape(dip_buy, title='BUY THE DIP', style='labelup', location='belowbar', color='#10b981', text='DIP')\n"
            "plotshape(overbought_exit, title='RSI2 > 90 Exit', style='triangledown', location='abovebar', color='#f43f5e', text='OB90')\n"
        ),
    },
    "intraday_orb_vwap": {
        "name": "Intraday 15m ORB + Session VWAP + Supertrend Momentum Scanner",
        "description": "Scans for Session VWAP + Supertrend(10,3) + RVOL > 1.3x momentum breakouts",
        "code": (
            "//@version=6\n"
            "indicator('Intraday ORB + VWAP + Supertrend Scanner', overlay=true)\n"
            "vwap_s = ta.vwap(hlc3)\n"
            "st = ta.supertrend(3.0, 10)\n"
            "ema9 = ta.ema(close, 9)\n"
            "rsi14 = ta.rsi(close, 14)\n"
            "adx14 = ta.adx(14)\n"
            "rvol = ta.rvol(20)\n"
            "buy_signal = close > vwap_s and close > st and ta.crossover(close, ema9) and rsi14 >= 55 and rvol >= 1.2\n"
            "sell_signal = close < vwap_s and close < st and ta.crossunder(close, ema9) and rsi14 <= 45\n"
            "plot(vwap_s, title='Session VWAP', color='#e879f9')\n"
            "plot(st, title='Supertrend(10,3)', color='#34d399')\n"
            "plot(ema9, title='EMA 9', color='#fbbf24')\n"
            "plotshape(buy_signal, title='VWAP+ST Long', style='labelup', location='belowbar', color='#10b981', text='ORB-L')\n"
            "plotshape(sell_signal, title='VWAP+ST Short', style='labeldown', location='abovebar', color='#f43f5e', text='ORB-S')\n"
        ),
    },
}


def _clean_float_list(arr: Any) -> List[Optional[float]]:
    out: List[Optional[float]] = []
    for x in arr:
        try:
            fx = float(x)
            out.append(round(fx, 2) if math.isfinite(fx) else None)
        except Exception:
            out.append(None)
    return out


def extract_alphapulse_bar_signals(df: pd.DataFrame, symbol: str, cfg: Any) -> Dict[str, Any]:
    """Compute bar-by-bar AlphaPulse Quant v6.0 setups, trade plans, and overlays on a symbol's OHLCV DataFrame.
    Uses the exact same `features.py` and `setups.py` pipeline as the main screener — zero drift, zero re-fetch.
    Also adapts cleanly when inspecting intraday timeframes (15m/30m/1H) or windows shorter than 252 bars."""
    if df is None or len(df) < 25:
        return {
            "symbol": symbol,
            "signals": [],
            "latest_plan": None,
            "overlays": {},
            "oscillators": {},
        }

    from dataclasses import replace as _replace
    d = df.iloc[-500:].copy()
    d.columns = [str(c).lower() for c in d.columns]
    # For single-symbol chart inspection, do not suppress bars via the daily ₹2 Cr turnover gate
    chart_cfg = _replace(cfg, min_turnover_cr=0.0, min_price=0.01) if hasattr(cfg, "__dataclass_fields__") else cfg
    P = build_panel({symbol: d})
    F = FT.compute(P, None, None, chart_cfg)

    # Ensure single-symbol or <252-bar series (e.g. 15m/30m intraday or newly listed stocks) have valid trend & RS baselines
    c_df = F["close"]
    if F["sma200"].isna().all().all():
        F["sma200"] = c_df.rolling(200, min_periods=20).mean()
        F["sma150"] = c_df.rolling(150, min_periods=20).mean()
        F["sma50"] = c_df.rolling(50, min_periods=15).mean()
        F["sma200_up"] = (F["sma200"] >= F["sma200"].shift(5)).astype(float)
    else:
        s200_fb = c_df.rolling(200, min_periods=25).mean()
        s150_fb = c_df.rolling(150, min_periods=20).mean()
        s50_fb = c_df.rolling(50, min_periods=15).mean()
        F["sma200"] = F["sma200"].fillna(s200_fb)
        F["sma150"] = F["sma150"].fillna(s150_fb)
        F["sma50"] = F["sma50"].fillna(s50_fb)
        F["sma200_up"] = F["sma200_up"].fillna((F["sma200"] >= F["sma200"].shift(10)).astype(float))

    F["liquid"] = c_df.notna() & (c_df > 0) & F["sma50"].notna()
    if F["rs_mom"].isna().all().all():
        # Single-symbol time-series momentum percentile when cross-sectional universe is not passed
        r20 = c_df.pct_change(20, fill_method=None).fillna(0.0)
        F["rs_mom"] = r20.rolling(120, min_periods=15).rank(pct=True) * 100.0
    else:
        F["rs_mom"] = F["rs_mom"].fillna(82.0)
    F["from_high"] = F["from_high"].fillna(c_df / c_df.rolling(252, min_periods=20).max() - 1.0)
    F["above_low"] = F["above_low"].fillna(c_df / c_df.rolling(252, min_periods=20).min() - 1.0)
    F["rsl_new_high"] = F["rsl_new_high"] | (F["from_high"] >= -0.03)

    params = ST.Params(
        min_rr=getattr(cfg, "min_rr", 2.0),
        max_atr_pct=getattr(cfg, "max_atr_pct", 7.0),
        stop_atr=getattr(cfg, "stop_atr", 2.0),
        target_r=getattr(cfg, "target_r", 2.0),
        max_hold=getattr(cfg, "max_hold", 15),
        confirmation_mode=getattr(cfg, "confirmation_mode", "balanced"),
    )
    S, aux = ST.signals(F, params)
    code = ST.resolve(S)
    pl, valid = ST.plans(F, code, params)

    import datetime as dt
    idx = F["close"].index
    times = []
    dates_str = []
    for ts in idx:
        if getattr(ts, "hour", 0) == 0 and getattr(ts, "minute", 0) == 0:
            times.append(f"{ts.strftime('%Y-%m-%d')}T03:45:00Z")
            dates_str.append(ts.strftime("%Y-%m-%d"))
        else:
            ist_dt = ts.to_pydatetime().replace(tzinfo=dt.timezone(dt.timedelta(hours=5, minutes=30)))
            times.append(ist_dt.astimezone(dt.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"))
            dates_str.append(ts.strftime("%Y-%m-%d %H:%M"))

    c_ser = F["close"][symbol]
    o_ser = F["open"][symbol]
    h_ser = F["high"][symbol]
    l_ser = F["low"][symbol]
    rsi14_ser = F["rsi14"][symbol]
    rsi2_ser = F["rsi2"][symbol]
    crsi_ser = F["crsi"][symbol]
    adx14_ser = F["adx14"][symbol]
    rvol_ser = F["rvol"][symbol]
    cmf20_ser = F["cmf20"][symbol]
    avwap_ser = F["swinglow_avwap"][symbol]
    st_line_ser = F["st_line"][symbol]
    st_dir_ser = F["st_dir"][symbol]
    vcp_ser = F["vcp_proxy"][symbol]
    sqz_ser = F["squeeze_on"][symbol]
    pp_ser = F["pocket_pivot"][symbol]
    sma200_ser = F["sma200"][symbol]
    sma50_ser = F["sma50"][symbol]
    ema50_ser = F["ema50"][symbol]
    ema20_ser = F["ema20"][symbol]

    code_arr = code[symbol].to_numpy()
    valid_arr = valid[symbol].to_numpy()
    trig_arr = pl["trig"][symbol].to_numpy()
    stop_arr = pl["stop"][symbol].to_numpy()
    tgt_arr = pl["target"][symbol].to_numpy()
    rr_arr = pl["rr"][symbol].to_numpy()

    signals: List[Dict[str, Any]] = []
    for i in range(len(idx)):
        c_val = float(c_ser.iloc[i]) if pd.notna(c_ser.iloc[i]) else 0.0
        if c_val <= 0:
            continue
        setup_idx = int(code_arr[i])
        is_val = bool(valid_arr[i])
        rsi14_v = float(rsi14_ser.iloc[i]) if pd.notna(rsi14_ser.iloc[i]) else 50.0
        rsi2_v = float(rsi2_ser.iloc[i]) if pd.notna(rsi2_ser.iloc[i]) else 50.0
        crsi_v = float(crsi_ser.iloc[i]) if pd.notna(crsi_ser.iloc[i]) else 50.0
        adx_v = float(adx14_ser.iloc[i]) if pd.notna(adx14_ser.iloc[i]) else 15.0
        rvol_v = float(rvol_ser.iloc[i]) if pd.notna(rvol_ser.iloc[i]) else 1.0
        cmf_v = float(cmf20_ser.iloc[i]) if pd.notna(cmf20_ser.iloc[i]) else 0.0
        s200_v = float(sma200_ser.iloc[i]) if pd.notna(sma200_ser.iloc[i]) else 0.0
        s50_v = float(sma50_ser.iloc[i]) if pd.notna(sma50_ser.iloc[i]) else 0.0

        if setup_idx > 0:
            setup_name = ST.ORDER[setup_idx - 1]
            trig_v = round(float(trig_arr[i]), 2) if math.isfinite(float(trig_arr[i])) else round(c_val * 1.001, 2)
            stop_v = round(float(stop_arr[i]), 2) if math.isfinite(float(stop_arr[i])) else round(c_val * 0.96, 2)
            tgt_v = round(float(tgt_arr[i]), 2) if math.isfinite(float(tgt_arr[i])) else round(c_val * 1.08, 2)
            rr_v = round(float(rr_arr[i]), 2) if math.isfinite(float(rr_arr[i])) else 2.0
            signals.append({
                "bar_index": i,
                "time": times[i],
                "date": dates_str[i],
                "engine": "ALPHAPULSE",
                "type": "BUY",
                "setup": setup_name,
                "confirmed": is_val,
                "price": round(c_val, 2),
                "trigger": trig_v,
                "stop": stop_v,
                "target": tgt_v,
                "rr": rr_v,
                "rsi14": round(rsi14_v, 1),
                "rsi2": round(rsi2_v, 1),
                "crsi": round(crsi_v, 1),
                "adx14": round(adx_v, 1),
                "rvol": round(rvol_v, 2),
                "cmf20": round(cmf_v, 2),
                "vcp": bool(vcp_ser.iloc[i]),
                "pocket_pivot": bool(pp_ser.iloc[i]),
                "squeeze": bool(sqz_ser.iloc[i]),
            })
        elif s200_v > 0 and c_val > s200_v and s50_v > s200_v and (rsi2_v < 8.0 or crsi_v <= 15.0):
            trig_v = round(float(trig_arr[i]), 2) if math.isfinite(float(trig_arr[i])) else round(c_val * 1.001, 2)
            stop_v = round(float(stop_arr[i]), 2) if math.isfinite(float(stop_arr[i])) else round(c_val * 0.96, 2)
            tgt_v = round(float(tgt_arr[i]), 2) if math.isfinite(float(tgt_arr[i])) else round(c_val * 1.08, 2)
            signals.append({
                "bar_index": i,
                "time": times[i],
                "date": dates_str[i],
                "engine": "ALPHAPULSE",
                "type": "BUY",
                "setup": "BUY-THE-DIP",
                "confirmed": True,
                "price": round(c_val, 2),
                "trigger": trig_v,
                "stop": stop_v,
                "target": tgt_v,
                "rr": 2.0,
                "rsi14": round(rsi14_v, 1),
                "rsi2": round(rsi2_v, 1),
                "crsi": round(crsi_v, 1),
                "adx14": round(adx_v, 1),
                "rvol": round(rvol_v, 2),
                "cmf20": round(cmf_v, 2),
                "vcp": bool(vcp_ser.iloc[i]),
                "pocket_pivot": bool(pp_ser.iloc[i]),
                "squeeze": bool(sqz_ser.iloc[i]),
            })

    last_i = len(idx) - 1
    last_c = float(c_ser.iloc[last_i]) if last_i >= 0 and pd.notna(c_ser.iloc[last_i]) else 0.0
    last_trig = float(trig_arr[last_i]) if last_i >= 0 and math.isfinite(float(trig_arr[last_i])) else round(last_c * 1.001, 2)
    last_stop = float(stop_arr[last_i]) if last_i >= 0 and math.isfinite(float(stop_arr[last_i])) else round(last_c * 0.96, 2)
    last_tgt = float(tgt_arr[last_i]) if last_i >= 0 and math.isfinite(float(tgt_arr[last_i])) else round(last_c * 1.08, 2)
    last_rr = float(rr_arr[last_i]) if last_i >= 0 and math.isfinite(float(rr_arr[last_i])) else 2.0
    last_setup_code = int(code_arr[last_i]) if last_i >= 0 else 0
    last_setup_name = ST.ORDER[last_setup_code - 1] if last_setup_code > 0 else "TREND-WATCH"

    latest_plan = {
        "symbol": symbol,
        "setup": last_setup_name,
        "is_triggered": bool(last_setup_code > 0 and valid_arr[last_i]),
        "close": round(last_c, 2),
        "trigger": round(last_trig, 2),
        "stop": round(last_stop, 2),
        "target": round(last_tgt, 2),
        "rr": round(last_rr, 2),
        "avwap": round(float(avwap_ser.iloc[last_i]), 2) if last_i >= 0 and pd.notna(avwap_ser.iloc[last_i]) else round(last_c, 2),
        "st_line": round(float(st_line_ser.iloc[last_i]), 2) if last_i >= 0 and pd.notna(st_line_ser.iloc[last_i]) else None,
        "st_bull": bool(float(st_dir_ser.iloc[last_i]) > 0) if last_i >= 0 and pd.notna(st_dir_ser.iloc[last_i]) else False,
        "chandelier": round(float(F["chandelier"][symbol].iloc[last_i]), 2) if "chandelier" in F and last_i >= 0 and pd.notna(F["chandelier"][symbol].iloc[last_i]) else None,
        "er20": round(float(F["er20"][symbol].iloc[last_i]), 2) if "er20" in F and last_i >= 0 and pd.notna(F["er20"][symbol].iloc[last_i]) else None,
    }

    return {
        "symbol": symbol,
        "signals": signals[-120:],
        "latest_plan": latest_plan,
        "overlays": {
            "ema20": _clean_float_list(ema20_ser),
            "ema50": _clean_float_list(ema50_ser),
            "sma50": _clean_float_list(sma50_ser),
            "sma200": _clean_float_list(sma200_ser),
            "avwap": _clean_float_list(avwap_ser),
            "swinglow_avwap": _clean_float_list(avwap_ser),
            "st_line": _clean_float_list(st_line_ser),
            "st_dir": _clean_float_list(st_dir_ser),
            "hi20_prev": _clean_float_list(F["hi20_prev"][symbol]),
            "chandelier": _clean_float_list(F["chandelier"][symbol]) if "chandelier" in F else [],
        },
        "oscillators": {
            "rsi14": _clean_float_list(rsi14_ser),
            "rsi2": _clean_float_list(rsi2_ser),
            "crsi": _clean_float_list(crsi_ser),
            "adx14": _clean_float_list(adx14_ser),
            "cmf20": _clean_float_list(cmf20_ser),
            "rvol": _clean_float_list(rvol_ser),
            "er20": _clean_float_list(F["er20"][symbol]) if "er20" in F else [],
        },
    }


class CustomPineScanner:
    """Evaluates custom Pine Script v6 indicators & signal scanners on OHLCV bars."""

    PALETTE = ["#38bdf8", "#fbbf24", "#a855f7", "#34d399", "#f472b6", "#60a5fa", "#fb923c", "#a3e635"]

    @staticmethod
    def _shift(arr: np.ndarray, k: int) -> np.ndarray:
        if k <= 0:
            return arr.copy()
        out = np.full_like(arr, np.nan, dtype=float)
        if k < len(arr):
            out[k:] = arr[:-k]
        return out

    @staticmethod
    def _crossover(a: np.ndarray, b: np.ndarray) -> np.ndarray:
        pa = CustomPineScanner._shift(a, 1)
        pb = CustomPineScanner._shift(b, 1)
        with np.errstate(invalid="ignore"):
            return (a > b) & (pa <= pb) & (~np.isnan(a)) & (~np.isnan(b))

    @staticmethod
    def _crossunder(a: np.ndarray, b: np.ndarray) -> np.ndarray:
        pa = CustomPineScanner._shift(a, 1)
        pb = CustomPineScanner._shift(b, 1)
        with np.errstate(invalid="ignore"):
            return (a < b) & (pa >= pb) & (~np.isnan(a)) & (~np.isnan(b))

    def evaluate(self, bars: List[Dict[str, Any]], pine_code: str, timeframe: str = "1D", symbol: str = "") -> Dict[str, Any]:
        n = len(bars)
        if n > 10000 or len(pine_code or "") > 32000:
            return {"status": "unsupported", "plots": [], "hlines": [], "signals": [],
                    "problems": ["Script/bar budget exceeded; full Pine v6 is not supported"],
                    "summary": {"total_signals": 0, "buy_signals": 0, "sell_signals": 0, "last_bar_triggered": False, "trade_eligible": False}}
        if n < 5 or not (pine_code or "").strip():
            return {"status": "empty", "plots": [], "hlines": [], "signals": [], "problems": [], "summary": {"total_signals": 0, "buy_signals": 0, "sell_signals": 0, "last_bar_triggered": False}}

        times = [str(b.get("time") or b.get("date") or "") for b in bars]
        O = np.array([float(b.get("open") or b.get("close") or 0.0) for b in bars], dtype=float)
        H = np.array([float(b.get("high") or b.get("close") or 0.0) for b in bars], dtype=float)
        L = np.array([float(b.get("low") or b.get("close") or 0.0) for b in bars], dtype=float)
        C = np.array([float(b.get("close") or 0.0) for b in bars], dtype=float)
        V = np.array([float(b.get("volume") or 0.0) for b in bars], dtype=float)

        s_open = pd.Series(O)
        s_high = pd.Series(H)
        s_low = pd.Series(L)
        s_close = pd.Series(C)
        s_vol = pd.Series(V)

        env: Dict[str, np.ndarray] = {
            "open": O,
            "high": H,
            "low": L,
            "close": C,
            "volume": V,
            "hl2": (H + L) / 2.0,
            "hlc3": (H + L + C) / 3.0,
            "ohlc4": (O + H + L + C) / 4.0,
            "bar_index": np.arange(n, dtype=float),
        }

        def _resolve_scalar(expr: str, default_val: float = 14.0) -> float:
            ex = expr.strip()
            try:
                return float(ex)
            except Exception:
                pass
            if ex in env:
                arr = np.asarray(env[ex], dtype=float)
                valid_vals = arr[np.isfinite(arr)]
                if len(valid_vals) > 0:
                    if not np.allclose(valid_vals, valid_vals[0], rtol=0, atol=1e-12):
                        raise ValueError("Pine parameter is a time-varying series; causal dynamic-length evaluation is unsupported")
                    return float(valid_vals[0])
            # Check simple constant arithmetic like "10 + 10"
            try:
                tree = ast.parse(ex, mode="eval")
                def _eval_const(node):
                    if isinstance(node, ast.Expression):
                        return _eval_const(node.body)
                    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
                        return float(node.value)
                    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
                        v = _eval_const(node.operand)
                        return v if isinstance(node.op, ast.UAdd) else -v
                    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div)):
                        l_v, r_v = _eval_const(node.left), _eval_const(node.right)
                        if isinstance(node.op, ast.Add): return l_v + r_v
                        if isinstance(node.op, ast.Sub): return l_v - r_v
                        if isinstance(node.op, ast.Mult): return l_v * r_v
                        if isinstance(node.op, ast.Div): return l_v / r_v if r_v != 0 else default_val
                    if isinstance(node, ast.Name) and node.id in env:
                        arr = np.asarray(env[node.id], dtype=float)
                        vv = arr[np.isfinite(arr)]
                        if len(vv) > 0:
                            if not np.allclose(vv, vv[0], rtol=0, atol=1e-12):
                                raise ValueError("Pine scalar expression depends on future time-varying values")
                            return float(vv[0])
                    raise ValueError(f"Non-numeric scalar '{ex}'")
                return float(_eval_const(tree))
            except Exception as e:
                raise ValueError(f"Invalid numeric parameter '{ex}'") from e

        def _resolve_series(expr: str) -> np.ndarray:
            ex = expr.strip()
            m_idx = re.fullmatch(r"([A-Za-z_]\w*)\[(\d{1,3})\]", ex)
            if m_idx:
                base_name, lag = m_idx.group(1), int(m_idx.group(2))
                if base_name not in env:
                    raise ValueError(f"Undefined series '{base_name}' in '{ex}'")
                return self._shift(np.asarray(env[base_name], dtype=float), lag)
            if ex in env:
                return np.asarray(env[ex], dtype=float)
            try:
                val = float(ex)
                return np.full(n, val, dtype=float)
            except Exception:
                pass
            if any(op in ex for op in ("+", "-", "*", "/", "?", "(", ")", "<", ">")):
                return _eval_expr(ex).astype(float)
            raise ValueError(f"Undefined series or identifier '{ex}'")

        def _ta_ema(src_expr: str, length: int) -> np.ndarray:
            s = pd.Series(_resolve_series(src_expr))
            return s.ewm(span=max(1, int(length)), adjust=False, min_periods=max(1, min(int(length), n // 2))).mean().to_numpy(float)

        def _ta_sma(src_expr: str, length: int) -> np.ndarray:
            s = pd.Series(_resolve_series(src_expr))
            return s.rolling(max(1, int(length)), min_periods=max(1, min(int(length), n // 2))).mean().to_numpy(float)

        def _ta_wma(src_expr: str, length: int) -> np.ndarray:
            s = pd.Series(_resolve_series(src_expr))
            w_len = max(1, int(length))
            weights = np.arange(1, w_len + 1, dtype=float)
            w_sum = weights.sum()
            return s.rolling(w_len, min_periods=max(1, min(w_len, n // 2))).apply(
                lambda x: float(np.dot(x, np.arange(1, len(x) + 1, dtype=float)) / (len(x) * (len(x) + 1) / 2.0)), raw=True
            ).to_numpy(float)

        def _ta_vwma(src_expr: str, length: int) -> np.ndarray:
            src_a = _resolve_series(src_expr)
            w_len = max(1, int(length))
            mp = max(1, min(w_len, n // 2))
            pv = pd.Series(src_a * V).rolling(w_len, min_periods=mp).sum().to_numpy(float)
            vv = s_vol.rolling(w_len, min_periods=mp).sum().to_numpy(float)
            return np.where(vv > 0, pv / vv, src_a)

        def _ta_stdev(src_expr: str, length: int) -> np.ndarray:
            s = pd.Series(_resolve_series(src_expr))
            w_len = max(2, int(length))
            return s.rolling(w_len, min_periods=2).std(ddof=0).to_numpy(float)

        def _ta_mom(src_expr: str, length: int = 10) -> np.ndarray:
            a = _resolve_series(src_expr)
            return a - self._shift(a, max(1, int(length)))

        def _ta_roc(src_expr: str, length: int = 10) -> np.ndarray:
            a = _resolve_series(src_expr)
            prev = self._shift(a, max(1, int(length)))
            return np.where(prev != 0, (a - prev) / prev * 100.0, 0.0)

        def _ta_cci(src_expr: str = "hlc3", length: int = 20) -> np.ndarray:
            s = pd.Series(_resolve_series(src_expr))
            w_len = max(2, int(length))
            ma = s.rolling(w_len, min_periods=2).mean()
            md = s.rolling(w_len, min_periods=2).apply(lambda x: float(np.mean(np.abs(x - np.mean(x)))), raw=True)
            return ((s - ma) / (0.015 * md.replace(0, np.nan))).fillna(0.0).to_numpy(float)

        def _ta_mfi(src_expr: str = "hlc3", length: int = 14) -> np.ndarray:
            tp = pd.Series(_resolve_series(src_expr))
            w_len = max(2, int(length))
            rmf = tp * s_vol
            pmf = rmf.where(tp > tp.shift(1), 0.0).rolling(w_len, min_periods=2).sum()
            nmf = rmf.where(tp < tp.shift(1), 0.0).rolling(w_len, min_periods=2).sum()
            return (100.0 - 100.0 / (1.0 + pmf / nmf.replace(0, np.nan))).fillna(50.0).to_numpy(float)

        def _ta_stoch(c_expr: str = "close", h_expr: str = "high", l_expr: str = "low", length: int = 14) -> np.ndarray:
            sc = pd.Series(_resolve_series(c_expr))
            sh = pd.Series(_resolve_series(h_expr))
            sl = pd.Series(_resolve_series(l_expr))
            w_len = max(2, int(length))
            hh = sh.rolling(w_len, min_periods=2).max()
            ll = sl.rolling(w_len, min_periods=2).min()
            return (100.0 * (sc - ll) / (hh - ll).replace(0, np.nan)).fillna(50.0).to_numpy(float)

        def _ta_rma(src_expr: str, length: int) -> np.ndarray:
            s = pd.Series(_resolve_series(src_expr))
            p = max(1, int(length))
            return s.ewm(alpha=1.0 / p, adjust=False, min_periods=max(1, min(p, n // 2))).mean().to_numpy(float)

        def _ta_rsi(src_expr: str, length: int = 14) -> np.ndarray:
            arr = _resolve_series(src_expr).tolist()
            return np.array(calc_rsi(arr, max(1, int(length))), dtype=float)

        def _ta_atr(length: int = 14) -> np.ndarray:
            return np.array(calc_atr(H.tolist(), L.tolist(), C.tolist(), max(1, int(length))), dtype=float)

        def _ta_vwap(_src: str = "hlc3") -> np.ndarray:
            return np.array(calc_vwap(times, H.tolist(), L.tolist(), C.tolist(), V.tolist()), dtype=float)

        def _ta_avwap(window: int = 20) -> np.ndarray:
            w = max(2, int(window))
            tp = (H + L + C) / 3.0
            out = np.full(n, np.nan, dtype=float)
            for i in range(n):
                st_i = max(0, i - w + 1)
                seg_l = L[st_i : i + 1]
                anc = st_i + int(np.argmin(seg_l))
                vv = np.sum(V[anc : i + 1])
                out[i] = float(np.sum(tp[anc : i + 1] * V[anc : i + 1]) / vv) if vv > 0 else float(tp[i])
            return out

        def _ta_supertrend(factor: float = 3.0, atr_len: int = 10) -> np.ndarray:
            atr_arr = _ta_atr(int(atr_len))
            hl2 = (H + L) / 2.0
            ub = hl2 + float(factor) * atr_arr
            lb = hl2 - float(factor) * atr_arr
            fub, flb = ub.copy(), lb.copy()
            d = np.ones(n, dtype=float)
            line = np.full(n, np.nan, dtype=float)
            for i in range(1, n):
                if np.isnan(atr_arr[i]):
                    continue
                if np.isnan(fub[i - 1]):
                    fub[i], flb[i], d[i], line[i] = ub[i], lb[i], 1.0, lb[i]
                    continue
                fub[i] = ub[i] if (ub[i] < fub[i - 1] or C[i - 1] > fub[i - 1]) else fub[i - 1]
                flb[i] = lb[i] if (lb[i] > flb[i - 1] or C[i - 1] < flb[i - 1]) else flb[i - 1]
                if d[i - 1] < 0 and C[i] > fub[i - 1]:
                    d[i] = 1.0
                elif d[i - 1] > 0 and C[i] < flb[i - 1]:
                    d[i] = -1.0
                else:
                    d[i] = d[i - 1]
                line[i] = flb[i] if d[i] > 0 else fub[i]
            return line

        def _ta_adx(length: int = 14) -> np.ndarray:
            _, _, adx_l = calc_dmi(H.tolist(), L.tolist(), C.tolist(), int(length), int(length))
            return np.array(adx_l, dtype=float)

        def _ta_rvol(length: int = 20) -> np.ndarray:
            v_ma = s_vol.rolling(max(2, int(length)), min_periods=2).mean().shift(1).to_numpy(float)
            return np.divide(V, v_ma, out=np.ones_like(V, dtype=float), where=(v_ma > 0))

        def _ta_cmf(length: int = 20) -> np.ndarray:
            rng = np.where((H - L) > 0, H - L, 1.0)
            mfm = ((C - L) - (H - C)) / rng
            vs = s_vol.rolling(max(2, int(length)), min_periods=2).sum().to_numpy(float)
            ms = pd.Series(mfm * V).rolling(max(2, int(length)), min_periods=2).sum().to_numpy(float)
            return np.where(vs > 0, ms / vs, 0.0)

        def _ta_crsi(length: int = 100) -> np.ndarray:
            df_c = pd.DataFrame({"c": C})
            return FT.connors_rsi_panel(df_c)["c"].fillna(50.0).to_numpy(float)

        def _ta_ibs() -> np.ndarray:
            rng = np.where((H - L) > 0, H - L, 1.0)
            return (C - L) / rng

        def _ta_er(length: int = 20) -> np.ndarray:
            w = max(2, int(length))
            s_c = pd.Series(C)
            num = (s_c - s_c.shift(w)).abs()
            den = s_c.diff().abs().rolling(w, min_periods=2).sum().where(lambda x: x > 0)
            return (num / den).fillna(0.5).to_numpy(float)

        def _ta_highest(src_expr: str, length: int = 20) -> np.ndarray:
            s = pd.Series(_resolve_series(src_expr))
            return s.rolling(max(1, int(length)), min_periods=1).max().to_numpy(float)

        def _ta_lowest(src_expr: str, length: int = 20) -> np.ndarray:
            s = pd.Series(_resolve_series(src_expr))
            return s.rolling(max(1, int(length)), min_periods=1).min().to_numpy(float)

        def _safe_ast_eval(py_expr: str) -> np.ndarray:
            """Evaluate a Pine-transpiled expression via a strict AST whitelist (zero Python eval())."""
            tree = ast.parse(py_expr, mode="eval")

            def _to_arr(v):
                if isinstance(v, np.ndarray):
                    return v
                return np.full(n, v)

            def _bool_arr(value):
                """Pine NA is never true. NumPy bool(NaN) is True and
                previously generated false buy/sell edges after missing bars.
                """
                arr=_to_arr(value)
                if arr.dtype.kind == 'b':
                    return arr
                try:
                    numeric=arr.astype(float)
                    return np.isfinite(numeric) & (numeric != 0)
                except (ValueError, TypeError, OverflowError):
                    return np.asarray([v is True for v in arr], dtype=bool)

            def _walk(node):
                if isinstance(node, ast.Expression):
                    return _walk(node.body)
                if isinstance(node, ast.Constant):
                    if isinstance(node.value, (int, float, bool)):
                        return np.full(n, node.value)
                    raise ValueError(f"Unsupported constant {node.value!r}")
                if isinstance(node, ast.Name):
                    if node.id == "True":
                        return np.full(n, True, dtype=bool)
                    if node.id == "False":
                        return np.full(n, False, dtype=bool)
                    if node.id in ("na", "nan"):
                        return np.full(n, np.nan, dtype=float)
                    if node.id in env:
                        return np.asarray(env[node.id])
                    raise ValueError(f"Undefined series or variable '{node.id}'")
                if isinstance(node, ast.UnaryOp):
                    val = _to_arr(_walk(node.operand))
                    if isinstance(node.op, ast.UAdd):
                        return +val.astype(float)
                    if isinstance(node.op, ast.USub):
                        return -val.astype(float)
                    if isinstance(node.op, (ast.Invert, ast.Not)):
                        return ~_bool_arr(val)
                    raise ValueError(f"Unsupported unary op {type(node.op).__name__}")
                if isinstance(node, ast.BinOp):
                    left = _to_arr(_walk(node.left))
                    right = _to_arr(_walk(node.right))
                    with np.errstate(invalid="ignore", divide="ignore"):
                        if isinstance(node.op, ast.Add):
                            return left.astype(float) + right.astype(float)
                        if isinstance(node.op, ast.Sub):
                            return left.astype(float) - right.astype(float)
                        if isinstance(node.op, ast.Mult):
                            return left.astype(float) * right.astype(float)
                        if isinstance(node.op, ast.Div):
                            return np.where(right.astype(float) != 0, left.astype(float) / right.astype(float), np.nan)
                        if isinstance(node.op, ast.Mod):
                            return np.mod(left.astype(float), right.astype(float))
                        if isinstance(node.op, ast.Pow):
                            return np.power(left.astype(float), right.astype(float))
                        if isinstance(node.op, ast.BitAnd):
                            return _bool_arr(left) & _bool_arr(right)
                        if isinstance(node.op, ast.BitOr):
                            return _bool_arr(left) | _bool_arr(right)
                        if isinstance(node.op, ast.BitXor):
                            return _bool_arr(left) ^ _bool_arr(right)
                    raise ValueError(f"Unsupported binary op {type(node.op).__name__}")
                if isinstance(node, ast.BoolOp):
                    vals = [_bool_arr(_walk(v)) for v in node.values]
                    out_b = vals[0]
                    for v_next in vals[1:]:
                        out_b = (out_b & v_next) if isinstance(node.op, ast.And) else (out_b | v_next)
                    return out_b
                if isinstance(node, ast.Compare):
                    left = _to_arr(_walk(node.left))
                    res_cmp = None
                    for op, comp in zip(node.ops, node.comparators):
                        right = _to_arr(_walk(comp))
                        with np.errstate(invalid="ignore"):
                            if isinstance(op, ast.Lt): c_step = left < right
                            elif isinstance(op, ast.LtE): c_step = left <= right
                            elif isinstance(op, ast.Gt): c_step = left > right
                            elif isinstance(op, ast.GtE): c_step = left >= right
                            elif isinstance(op, ast.Eq): c_step = left == right
                            elif isinstance(op, ast.NotEq): c_step = left != right
                            else: raise ValueError(f"Unsupported comparison {type(op).__name__}")
                        c_step = np.asarray(c_step, dtype=bool)
                        res_cmp = c_step if res_cmp is None else (res_cmp & c_step)
                        left = right
                    return res_cmp
                if isinstance(node, ast.IfExp):
                    cond_a = _bool_arr(_walk(node.test))
                    t_a = _to_arr(_walk(node.body))
                    f_a = _to_arr(_walk(node.orelse))
                    return np.where(cond_a, t_a, f_a)
                if isinstance(node, ast.Call):
                    if not isinstance(node.func, ast.Name):
                        raise ValueError("Attribute/method calls are forbidden in Pine sandbox")
                    fname = node.func.id
                    c_args = [_to_arr(_walk(a)) for a in node.args]
                    if fname == "abs" and len(c_args) == 1:
                        return np.abs(c_args[0].astype(float))
                    if fname == "max" and len(c_args) >= 2:
                        return np.maximum(c_args[0].astype(float), c_args[1].astype(float))
                    if fname == "min" and len(c_args) >= 2:
                        return np.minimum(c_args[0].astype(float), c_args[1].astype(float))
                    if fname == "sqrt" and len(c_args) == 1:
                        return np.sqrt(np.maximum(0.0, c_args[0].astype(float)))
                    if fname == "log" and len(c_args) == 1:
                        return np.log(np.maximum(1e-12, c_args[0].astype(float)))
                    if fname == "nz" and len(c_args) >= 1:
                        rep = c_args[1].astype(float) if len(c_args) > 1 else 0.0
                        return np.where(np.isnan(c_args[0].astype(float)), rep, c_args[0].astype(float))
                    if fname == "na" and len(c_args) == 1:
                        return np.isnan(c_args[0].astype(float))
                    if fname == "where" and len(c_args) == 3:
                        return np.where(_bool_arr(c_args[0]), c_args[1], c_args[2])
                    raise ValueError(f"Unsupported function '{fname}()'")
                raise ValueError(f"Disallowed syntax node '{type(node).__name__}'")

            return np.asarray(_walk(tree))

        def _split_pine_args(value: str) -> List[str]:
            """Split top-level args, preserving nested function calls and quoted commas."""
            parts, start, depth, quote, escaped = [], 0, 0, None, False
            for i, ch in enumerate(value):
                if quote:
                    if escaped:
                        escaped = False
                    elif ch == "\\":
                        escaped = True
                    elif ch == quote:
                        quote = None
                elif ch in ("'", '"'):
                    quote = ch
                elif ch in "([":
                    depth += 1
                elif ch in ")]":
                    depth -= 1
                    if depth < 0:
                        raise ValueError("Unbalanced Pine argument parentheses")
                elif ch == "," and depth == 0:
                    parts.append(value[start:i].strip())
                    start = i + 1
            if quote or depth:
                raise ValueError("Unbalanced Pine argument expression")
            parts.append(value[start:].strip())
            return parts

        def _eval_expr(raw_expr: str) -> np.ndarray:
            expr = raw_expr.strip()
            counter = [0]

            def _sub_ta(m: re.Match) -> str:
                fn = m.group(1)
                args_str = m.group(2)
                args = [a.strip() for a in _split_pine_args(args_str) if a.strip()]
                tmp_key = f"__ta_{counter[0]}"
                counter[0] += 1
                if fn == "ema":
                    env[tmp_key] = _ta_ema(args[0] if args else "close", int(_resolve_scalar(args[1], 20)) if len(args) > 1 else 20)
                elif fn == "sma":
                    env[tmp_key] = _ta_sma(args[0] if args else "close", int(_resolve_scalar(args[1], 20)) if len(args) > 1 else 20)
                elif fn == "wma":
                    env[tmp_key] = _ta_wma(args[0] if args else "close", int(_resolve_scalar(args[1], 20)) if len(args) > 1 else 20)
                elif fn == "vwma":
                    env[tmp_key] = _ta_vwma(args[0] if args else "close", int(_resolve_scalar(args[1], 20)) if len(args) > 1 else 20)
                elif fn == "stdev":
                    env[tmp_key] = _ta_stdev(args[0] if args else "close", int(_resolve_scalar(args[1], 20)) if len(args) > 1 else 20)
                elif fn == "mom":
                    env[tmp_key] = _ta_mom(args[0] if args else "close", int(_resolve_scalar(args[1], 10)) if len(args) > 1 else 10)
                elif fn == "roc":
                    env[tmp_key] = _ta_roc(args[0] if args else "close", int(_resolve_scalar(args[1], 10)) if len(args) > 1 else 10)
                elif fn == "cci":
                    if len(args) == 1:
                        env[tmp_key] = _ta_cci("hlc3", int(_resolve_scalar(args[0], 20)))
                    else:
                        env[tmp_key] = _ta_cci(args[0] if args else "hlc3", int(_resolve_scalar(args[1], 20)) if len(args) > 1 else 20)
                elif fn == "mfi":
                    if len(args) == 1:
                        env[tmp_key] = _ta_mfi("hlc3", int(_resolve_scalar(args[0], 14)))
                    else:
                        env[tmp_key] = _ta_mfi(args[0] if args else "hlc3", int(_resolve_scalar(args[1], 14)) if len(args) > 1 else 14)
                elif fn == "stoch":
                    env[tmp_key] = _ta_stoch(
                        args[0] if len(args) > 0 else "close",
                        args[1] if len(args) > 1 else "high",
                        args[2] if len(args) > 2 else "low",
                        int(_resolve_scalar(args[3], 14)) if len(args) > 3 else 14,
                    )
                elif fn == "tr":
                    env[tmp_key] = _ta_atr(1)
                elif fn == "rma":
                    env[tmp_key] = _ta_rma(args[0] if args else "close", int(_resolve_scalar(args[1], 14)) if len(args) > 1 else 14)
                elif fn == "rsi":
                    if len(args) == 1 and (args[0].isdigit() or (args[0] in env and np.ndim(env[args[0]]) == 0)):
                        env[tmp_key] = _ta_rsi("close", int(_resolve_scalar(args[0], 14)))
                    else:
                        env[tmp_key] = _ta_rsi(args[0] if args else "close", int(_resolve_scalar(args[1], 14)) if len(args) > 1 else 14)
                elif fn == "atr":
                    env[tmp_key] = _ta_atr(int(_resolve_scalar(args[0], 14)) if args else 14)
                elif fn == "vwap":
                    env[tmp_key] = _ta_vwap(args[0] if args else "hlc3")
                elif fn == "avwap":
                    env[tmp_key] = _ta_avwap(int(_resolve_scalar(args[0], 20)) if args else 20)
                elif fn == "supertrend":
                    env[tmp_key] = _ta_supertrend(_resolve_scalar(args[0], 3.0) if args else 3.0, int(_resolve_scalar(args[1], 10)) if len(args) > 1 else 10)
                elif fn == "adx":
                    env[tmp_key] = _ta_adx(int(_resolve_scalar(args[0], 14)) if args else 14)
                elif fn == "rvol":
                    env[tmp_key] = _ta_rvol(int(_resolve_scalar(args[0], 20)) if args else 20)
                elif fn == "cmf":
                    env[tmp_key] = _ta_cmf(int(_resolve_scalar(args[0], 20)) if args else 20)
                elif fn == "crsi":
                    env[tmp_key] = _ta_crsi(int(_resolve_scalar(args[0], 100)) if args else 100)
                elif fn == "ibs":
                    env[tmp_key] = _ta_ibs()
                elif fn == "er":
                    env[tmp_key] = _ta_er(int(_resolve_scalar(args[-1], 20)) if args else 20)
                elif fn == "highest":
                    env[tmp_key] = _ta_highest(args[0] if len(args) > 1 else "high", int(_resolve_scalar(args[-1], 20)) if args else 20)
                elif fn == "lowest":
                    env[tmp_key] = _ta_lowest(args[0] if len(args) > 1 else "low", int(_resolve_scalar(args[-1], 20)) if args else 20)
                elif fn == "crossover" and len(args) >= 2:
                    env[tmp_key] = self._crossover(_resolve_series(args[0]), _resolve_series(args[1]))
                elif fn == "crossunder" and len(args) >= 2:
                    env[tmp_key] = self._crossunder(_resolve_series(args[0]), _resolve_series(args[1]))
                elif fn == "change":
                    s_a = _resolve_series(args[0] if args else "close")
                    lag = int(_resolve_scalar(args[1], 1)) if len(args) > 1 else 1
                    env[tmp_key] = s_a - self._shift(s_a, lag)
                elif fn == "rising" and len(args) >= 2:
                    s_a = pd.Series(_resolve_series(args[0]))
                    w_l = max(1, int(_resolve_scalar(args[1], 1)))
                    env[tmp_key] = (s_a.diff() > 0).rolling(w_l, min_periods=w_l).sum().eq(w_l).to_numpy(bool)
                elif fn == "falling" and len(args) >= 2:
                    s_a = pd.Series(_resolve_series(args[0]))
                    w_l = max(1, int(_resolve_scalar(args[1], 1)))
                    env[tmp_key] = (s_a.diff() < 0).rolling(w_l, min_periods=w_l).sum().eq(w_l).to_numpy(bool)
                elif fn == "macd":
                    src_s = _resolve_series(args[0] if args else "close").tolist()
                    fast_l = int(_resolve_scalar(args[1], 12)) if len(args) > 1 else 12
                    slow_l = int(_resolve_scalar(args[2], 26)) if len(args) > 2 else 26
                    sig_l = int(_resolve_scalar(args[3], 9)) if len(args) > 3 else 9
                    ml, sl, hl = calc_macd(src_s, fast_l, slow_l, sig_l)
                    env[tmp_key] = np.array(ml, dtype=float)
                    env[tmp_key + "_sig"] = np.array(sl, dtype=float)
                    env[tmp_key + "_hist"] = np.array(hl, dtype=float)
                elif fn == "bb":
                    src_s = pd.Series(_resolve_series(args[0] if args else "close"))
                    bb_l = max(2, int(_resolve_scalar(args[1], 20)) if len(args) > 1 else 20)
                    bb_m = _resolve_scalar(args[2], 2.0) if len(args) > 2 else 2.0
                    mid = src_s.rolling(bb_l, min_periods=2).mean().to_numpy(float)
                    sd = src_s.rolling(bb_l, min_periods=2).std(ddof=0).to_numpy(float)
                    env[tmp_key] = mid
                    env[tmp_key + "_up"] = mid + bb_m * sd
                    env[tmp_key + "_dn"] = mid - bb_m * sd
                elif fn == "dmi":
                    di_l = int(_resolve_scalar(args[0], 14)) if args else 14
                    adx_l = int(_resolve_scalar(args[1], di_l)) if len(args) > 1 else di_l
                    dp_l, dm_l, ax_l = calc_dmi(H.tolist(), L.tolist(), C.tolist(), di_l, adx_l)
                    env[tmp_key] = np.array(ax_l, dtype=float)
                    env[tmp_key + "_dip"] = np.array(dp_l, dtype=float)
                    env[tmp_key + "_dim"] = np.array(dm_l, dtype=float)
                else:
                    raise ValueError(f"Unsupported Pine function 'ta.{fn}()'")
                return tmp_key

            for _ in range(8):
                if not re.search(r"ta\.([A-Za-z_]\w*)\(([^()]*)\)", expr):
                    break
                expr = re.sub(r"ta\.([A-Za-z_]\w*)\(([^()]*)\)", _sub_ta, expr)

            # Replace history indexing `var[k]`
            def _sub_lag(m: re.Match) -> str:
                vname, lag = m.group(1), int(m.group(2))
                tmp_key = f"__lag_{vname}_{lag}"
                env[tmp_key] = self._shift(_resolve_series(vname), lag)
                return tmp_key

            expr = re.sub(r"\b([A-Za-z_]\w*)\[(\d{1,3})\]", _sub_lag, expr)

            # Transpile Pine ternary `cond ? tr_val : fa_val` (supports nested ternaries from right to left)
            for _ in range(5):
                if "?" not in expr or ":" not in expr:
                    break
                m_tern = re.search(r"([^?:]+?)\?([^?:]+?):(.+)", expr)
                if not m_tern:
                    break
                c_part, t_part, f_part = m_tern.group(1).strip(), m_tern.group(2).strip(), m_tern.group(3).strip()
                expr = f"where(({c_part}), ({t_part}), ({f_part}))"

            py_expr = re.sub(r"\band\b", " and ", expr)
            py_expr = re.sub(r"\bor\b", " or ", py_expr)
            py_expr = re.sub(r"\bnot\b", " not ", py_expr)
            py_expr = py_expr.replace("true", "True").replace("false", "False")

            return _safe_ast_eval(py_expr)

        plots: List[Dict[str, Any]] = []
        hlines: List[Dict[str, Any]] = []
        shape_defs: List[Dict[str, Any]] = []
        problems: List[str] = []

        lines = (pine_code or "").splitlines()
        for raw_line in lines:
            line = raw_line.split("//")[0].strip()
            if not line or line.startswith("@") or line.startswith("indicator(") or line.startswith("strategy("):
                continue

            # Check `plot(...)`
            if line.startswith("plot(") and line.endswith(")"):
                inner = line[5:-1]
                parts = [p.strip() for p in _split_pine_args(inner)]
                series_expr = parts[0]
                title_m = re.search(r"title\s*=\s*['\"]([^'\"]+)['\"]", inner)
                pos_title_m = re.match(r"^['\"]([^'\"]+)['\"]$", parts[1]) if len(parts) > 1 and "=" not in parts[1] else None
                color_m = re.search(r"color\s*=\s*['\"]?([#A-Za-z0-9_.]+)['\"]?", inner)
                title = title_m.group(1) if title_m else (pos_title_m.group(1) if pos_title_m else series_expr)
                color = color_m.group(1) if color_m else self.PALETTE[len(plots) % len(self.PALETTE)]
                if color.startswith("color."):
                    cname = color.split(".", 1)[1].lower()
                    color = {"aqua": "#00e5ff", "blue": "#3b82f6", "green": "#10b981", "red": "#f43f5e", "orange": "#f59e0b", "yellow": "#eab308", "purple": "#a855f7", "white": "#ffffff"}.get(cname, "#38bdf8")
                try:
                    arr = _eval_expr(series_expr).astype(float)
                    plots.append({
                        "name": title,
                        "color": color,
                        "data": [round(float(x), 2) if math.isfinite(float(x)) else None for x in arr],
                    })
                except Exception as e:
                    problems.append(f"plot({series_expr}): {e}")
                continue

            # Check `hline(...)`
            if line.startswith("hline(") and line.endswith(")"):
                inner = line[6:-1]
                parts = [p.strip() for p in _split_pine_args(inner)]
                try:
                    price_val = float(parts[0])
                    title_m = re.search(r"title\s*=\s*['\"]([^'\"]+)['\"]", inner)
                    color_m = re.search(r"color\s*=\s*['\"]?([#A-Za-z0-9_.]+)['\"]?", inner)
                    hlines.append({
                        "price": price_val,
                        "title": title_m.group(1) if title_m else f"Level {price_val}",
                        "color": color_m.group(1) if color_m else "#94a3b8",
                    })
                except Exception:
                    pass
                continue

            # Check `plotshape(...)` or `alertcondition(...)`
            if (line.startswith("plotshape(") or line.startswith("alertcondition(")) and line.endswith(")"):
                is_alert = line.startswith("alertcondition(")
                inner = line[15:-1] if is_alert else line[10:-1]
                parts = [p.strip() for p in _split_pine_args(inner)]
                cond_expr = parts[0]
                title_m = re.search(r"title\s*=\s*['\"]([^'\"]+)['\"]", inner)
                text_m = re.search(r"text\s*=\s*['\"]([^'\"]+)['\"]", inner)
                loc_m = re.search(r"location\s*=\s*(?:location\.)?['\"]?([a-zA-Z]+)['\"]?", inner)
                col_m = re.search(r"color\s*=\s*['\"]?([#A-Za-z0-9_.]+)['\"]?", inner)
                loc = (loc_m.group(1).lower() if loc_m else "belowbar")
                is_sell = "above" in loc or "sell" in cond_expr.lower() or "bear" in cond_expr.lower() or "short" in cond_expr.lower()
                try:
                    raw_cond = np.asarray(_eval_expr(cond_expr))
                    cond_arr = np.isfinite(raw_cond.astype(float)) & (raw_cond.astype(float) != 0)
                    shape_defs.append({
                        "cond": cond_arr,
                        "title": title_m.group(1) if title_m else cond_expr,
                        "text": text_m.group(1) if text_m else (title_m.group(1)[:6].upper() if title_m else ("SELL" if is_sell else "BUY")),
                        "type": "SELL" if is_sell else "BUY",
                        "color": col_m.group(1) if col_m else ("#f43f5e" if is_sell else "#10b981"),
                    })
                except Exception as e:
                    problems.append(f"plotshape({cond_expr}): {e}")
                continue

            # Tuple destructuring assignment: `[a, b, ...] = ta.fn(...)`
            m_tuple = re.match(r"^\[([A-Za-z0-9_,\s]+)\]\s*:?=\s*ta\.([A-Za-z_]\w*)\(([^()]*)\)$", line)
            if m_tuple:
                vnames = [v.strip() for v in m_tuple.group(1).split(",") if v.strip()]
                fn_t = m_tuple.group(2).strip()
                t_args = [a.strip() for a in _split_pine_args(m_tuple.group(3)) if a.strip()]
                try:
                    if fn_t == "macd":
                        src_s = _resolve_series(t_args[0] if t_args else "close").tolist()
                        fl = int(_resolve_scalar(t_args[1], 12)) if len(t_args) > 1 else 12
                        sl = int(_resolve_scalar(t_args[2], 26)) if len(t_args) > 2 else 26
                        sg = int(_resolve_scalar(t_args[3], 9)) if len(t_args) > 3 else 9
                        ml, sgl, hl = calc_macd(src_s, fl, sl, sg)
                        for idx_v, arr_v in enumerate((ml, sgl, hl)):
                            if idx_v < len(vnames):
                                env[vnames[idx_v]] = np.array(arr_v, dtype=float)
                    elif fn_t == "supertrend":
                        fac = _resolve_scalar(t_args[0], 3.0) if t_args else 3.0
                        alen = int(_resolve_scalar(t_args[1], 10)) if len(t_args) > 1 else 10
                        st_l = _ta_supertrend(fac, alen)
                        st_d = np.where(C >= st_l, -1.0, 1.0)
                        if len(vnames) >= 1:
                            env[vnames[0]] = st_l
                        if len(vnames) >= 2:
                            env[vnames[1]] = st_d
                    elif fn_t == "bb":
                        src_s = pd.Series(_resolve_series(t_args[0] if t_args else "close"))
                        bl = max(2, int(_resolve_scalar(t_args[1], 20)) if len(t_args) > 1 else 20)
                        bm = _resolve_scalar(t_args[2], 2.0) if len(t_args) > 2 else 2.0
                        mid = src_s.rolling(bl, min_periods=2).mean().to_numpy(float)
                        sd = src_s.rolling(bl, min_periods=2).std(ddof=0).to_numpy(float)
                        for idx_v, arr_v in enumerate((mid, mid + bm * sd, mid - bm * sd)):
                            if idx_v < len(vnames):
                                env[vnames[idx_v]] = arr_v
                    elif fn_t == "dmi":
                        dl = int(_resolve_scalar(t_args[0], 14)) if t_args else 14
                        al = int(_resolve_scalar(t_args[1], dl)) if len(t_args) > 1 else dl
                        dp_l, dm_l, ax_l = calc_dmi(H.tolist(), L.tolist(), C.tolist(), dl, al)
                        for idx_v, arr_v in enumerate((dp_l, dm_l, ax_l)):
                            if idx_v < len(vnames):
                                env[vnames[idx_v]] = np.array(arr_v, dtype=float)
                except Exception as e:
                    problems.append(f"tuple {vnames}: {e}")
                continue

            # Variable assignment: `[type] var = expr` or `var := expr`
            m_assign = re.match(r"^(?:(?:float|int|bool|string)\s+)?([A-Za-z_]\w*)\s*:?=\s*(.+)$", line)
            if m_assign:
                var_name, rhs = m_assign.group(1), m_assign.group(2).strip()
                try:
                    env[var_name] = _eval_expr(rhs)
                except Exception as e:
                    problems.append(f"{var_name}: {e}")

        if problems:
            return {
                "status": "unsupported",
                "trade_eligible": False,
                "runtime": "restricted-ast-pine-v6-engine",
                "symbol": symbol,
                "timeframe": timeframe,
                "bars_analyzed": n,
                "plots": [],
                "hlines": [],
                "signals": [],
                "problems": problems,
                "summary": {
                    "total_signals": 0,
                    "buy_signals": 0,
                    "sell_signals": 0,
                    "last_bar_triggered": False,
                    "latest_signal": None,
                    "trade_eligible": False,
                },
            }

        # If user didn't write explicit plotshape(), check standard signal variable names
        if not shape_defs:
            for sig_var, s_type, s_lbl, s_col in (
                ("buy_signal", "BUY", "PINE-BUY", "#10b981"),
                ("long_cond", "BUY", "LONG", "#10b981"),
                ("scan_cond", "BUY", "SCAN-HIT", "#06b6d4"),
                ("signal", "BUY", "SIGNAL", "#38bdf8"),
                ("sell_signal", "SELL", "PINE-SELL", "#f43f5e"),
                ("short_cond", "SELL", "SHORT", "#f43f5e"),
            ):
                if sig_var in env:
                    shape_defs.append({
                        "cond": np.isfinite(np.asarray(env[sig_var],dtype=float)) & (np.asarray(env[sig_var],dtype=float) != 0),
                        "title": sig_var.upper(),
                        "text": s_lbl,
                        "type": s_type,
                        "color": s_col,
                    })

        # Extract bar-by-bar rising-edge signal events (`cond[i] and not cond[i-1]`) with ATR-based levels
        atr14 = _ta_atr(14)
        signals_out: List[Dict[str, Any]] = []
        for sdef in shape_defs:
            cond_arr = sdef["cond"]
            for i in range(1, n):
                if bool(cond_arr[i]) and not bool(cond_arr[i - 1]):
                    px = float(C[i])
                    atr_v = float(atr14[i]) if math.isfinite(float(atr14[i])) and atr14[i] > 0 else px * 0.02
                    is_buy = sdef["type"] == "BUY"
                    trig = round(float(H[i] * 1.001 if is_buy else L[i] * 0.999), 2)
                    stop = round(float(trig - 2.0 * atr_v if is_buy else trig + 2.0 * atr_v), 2)
                    risk = max(abs(trig - stop), px * 0.005)
                    tgt = round(float(trig + 2.0 * risk if is_buy else trig - 2.0 * risk), 2)
                    signals_out.append({
                        "bar_index": i,
                        "time": times[i],
                        "engine": "CUSTOM_PINE",
                        "type": sdef["type"],
                        "setup": sdef["title"],
                        "label": sdef["text"],
                        "color": sdef["color"],
                        "price": round(px, 2),
                        "trigger": trig,
                        "stop": stop,
                        "target": tgt,
                        "rr": 2.0,
                    })

        signals_out.sort(key=lambda x: x["bar_index"])
        buy_cnt = sum(1 for s in signals_out if s["type"] == "BUY")
        sell_cnt = sum(1 for s in signals_out if s["type"] == "SELL")
        last_triggered = any(s["bar_index"] >= n - 3 for s in signals_out)

        return {
            "status": "ok",
            "subset_status": "subset_only",
            "trade_eligible": False,
            "runtime": "restricted-ast-pine-v6-engine",
            "symbol": symbol,
            "timeframe": timeframe,
            "bars_analyzed": n,
            "plots": plots,
            "hlines": hlines,
            "signals": signals_out[-150:],
            "problems": problems,
            "summary": {
                "total_signals": len(signals_out),
                "buy_signals": buy_cnt,
                "sell_signals": sell_cnt,
                "last_bar_triggered": last_triggered,
                "latest_signal": signals_out[-1] if signals_out else None,
                "trade_eligible": False,
            },
        }
