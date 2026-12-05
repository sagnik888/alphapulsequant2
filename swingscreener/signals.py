"""Long-only single-symbol swing setup helpers (used by backtest.py and single-symbol tests)."""
import numpy as np
import pandas as pd
from .quant import confirmation_mask
from .boolean_guards import confirmed_true


def stage2(d):
    return ((d.close > d.sma50) & (d.sma50 > d.sma150) & (d.sma150 > d.sma200) & d.sma200_up
            & (d.from_high >= -0.25) & (d.above_low >= 0.30) & (d.rs_excess > 0))


def trend_lite(d):
    return (d.close > d.sma200) & (d.sma50 > d.sma200) & d.sma200_up & (d.rs_excess > 0)


def _confirmed_flag(d, field, lag=0):
    """Only an explicitly observed positive flag can confirm a setup.

    In particular Pandas bool(NaN) evaluates True, which must not turn
    absent volume/VCP/squeeze data into an entry confirmation.
    """
    val = d[field]
    if lag:
        val = val.shift(lag)
    return val.map(confirmed_true).fillna(False).astype(bool)


def sig_breakout(d):
    atr_tight = (d.atr10 / d.atr50).shift(1) < 0.9
    vcp_prev = _confirmed_flag(d, "vcp_proxy", lag=1) if "vcp_proxy" in d else atr_tight
    vol_dry = _confirmed_flag(d, "vol3_dry") if "vol3_dry" in d else atr_tight
    sqz_rec = _confirmed_flag(d, "squeeze_recent") if "squeeze_recent" in d else False
    tight = (atr_tight & (vcp_prev | vol_dry)) | sqz_rec | vcp_prev
    adx_ok = (d.adx14 >= 18.0) if "adx14" in d else True
    brk = (d.close > d.hi20_prev) & (d.rvol >= 1.5) & (d.close_pos >= 0.7)
    ok = ((d.close - d.ema20) / d.atr14 <= 3.5) & (d.rsi14 < 80)
    return stage2(d) & tight & brk & ok & adx_ok


def sig_pullback(d):
    cooled = d.rsi14.between(32, 55)
    sup20 = (d.low <= d.ema20 * 1.01) & (d.close >= d.ema20 * 0.985)
    sup50 = (d.low <= d.ema50 * 1.01) & (d.close >= d.ema50 * 0.985)
    turn = (d.close > d.open) & (d.close > d.close.shift(1))
    return trend_lite(d) & (d.from_high >= -0.30) & cooled & (sup20 | sup50) & turn


def sig_bounce(d):
    return (trend_lite(d) & (d.rsi2 < 10) & (d.close > d.ema50 * 0.95))


def extended(d):
    return (d.rsi14 > 75) | ((d.close - d.ema20) / d.atr14 > 4)


def sig_rs_leader(d):
    near_hi = d.from_high >= -0.07
    rsl_rec = _confirmed_flag(d, "rsl_new_high").astype(float).rolling(10, min_periods=1).max() > 0 if "rsl_new_high" in d else near_hi
    pp = d.pocket_pivot_proxy if "pocket_pivot_proxy" in d else (d.rvol >= 1.3)
    st_ok = (d.st10_dir > 0) if "st10_dir" in d else True
    return stage2(d) & rsl_rec & near_hi & pp & st_ok & (((d.close - d.ema20) / d.atr14) <= 3.0) & (d.rsi14 < 78)


def classify(d):
    s = pd.Series("", index=d.index, dtype=object)
    return (s.mask(sig_bounce(d), "BOUNCE").mask(sig_pullback(d), "PULLBACK")
             .mask(sig_rs_leader(d), "RS-LEADER").mask(sig_breakout(d), "BREAKOUT"))


from .setups import tick, nse_cash_indicative_tick, nse_tick_step, long_target


def trade_plan(d, setup, cfg):
    trig = tick(d.high * 1.001, up=True)
    stop = np.maximum(d.low7 - 0.1 * d.atr14, trig - cfg.stop_atr * d.atr14)
    stop = tick(np.minimum(stop, trig - 1.0 * d.atr14), up=False)
    R = trig - stop
    pb_tgt = np.maximum(d.swing_hi30, trig + cfg.min_rr * R)
    tgt = pd.Series(np.where(setup.isin(["BREAKOUT", "RS-LEADER"]), trig + cfg.target_r * R, pb_tgt), index=d.index)
    tgt, rr = long_target(trig, R, tgt, cfg.min_rr)
    return pd.DataFrame({"trigger": trig, "stop": stop, "target": tgt, "R": R, "rr": rr})


def valid_mask(d, setup, plan, cfg):
    return ((setup != "") & (plan.R > 0) & (plan.rr >= cfg.min_rr) &
            (d.atr_pct <= cfg.max_atr_pct) & confirmation_mask(d, setup, getattr(cfg, "confirmation_mode", "baseline")))
