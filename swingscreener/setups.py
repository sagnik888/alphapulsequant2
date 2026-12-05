"""Long-only swing setups on panels, plus trade plans (buy-stop, stop, target, R:R) and event extraction.
Same code is used by the live scanner (last row) and the backtester (every row) - zero drift between them.

Setups (priority order if several fire on the same bar):
  BREAKOUT   Stage-2 leader breaks its 20-day high on volume after a volatility squeeze/contraction (ADX confirms)
  RS-LEADER  pocket-pivot continuation in a relative-strength leader whose RS line is at a new high, near 52w highs
  PULLBACK   cooled RSI in an uptrend, support at 20/50EMA, bullish reversal bar
  BOUNCE     RSI(2)/IBS/CRSI capitulation inside an uptrend (short-term reversal), confirmed by break of signal high
Overbought is never a long trigger. Shorting is not offered here (no delivery shorting in India).
"""
from dataclasses import dataclass
import numpy as np
import pandas as pd

ORDER = ["BREAKOUT", "RS-LEADER", "PULLBACK", "BOUNCE"]


@dataclass
class Params:
    """Everything the research harness and confirmation selector may vary. Defaults = the shipped logic."""
    use_adx: bool = True
    adx_min: float = 18.0
    use_squeeze: bool = True
    bounce_mode: str = "rsi2"            # rsi2 | ibs | either | crsi
    rs_leader_min: float = 80.0
    resid_min: float = 0.0               # >0 requires residual (beta-adjusted) momentum percentile >= resid_min (v0.4)
    er_min: float = 0.0                  # >0 requires 20d Kaufman efficiency ratio >= er_min on trend setups (v0.4)
    use_weekly_mtf: bool = False         # True requires Weekly (1W) structural bull trend & RSI>=50 alignment
    enabled: tuple = tuple(ORDER)
    min_rr: float = 2.0
    max_atr_pct: float = 7.0
    stop_atr: float = 2.0
    target_r: float = 2.0
    exit_model: str = "fixed"            # fixed | trail  (used by the backtester)
    trail_atr: float = 3.0
    max_hold: int = 15
    require_strict_vcp: bool = False
    require_pocket_structure: bool = False
    confirmation_mode: str = "baseline"  # baseline | balanced | strict | institutional


def nse_cash_indicative_tick(x):
    """6-tier NSE CM price-band tick schedule (NSE/CMTR/67133):
    <250: 0.01 | <=1000: 0.05 | <=5000: 0.10 | <=10000: 0.50 | <=20000: 1.00 | >20000: 5.00.
    """
    a = np.asarray(x, dtype=float)
    ts = np.select(
        [a < 250, a <= 1000, a <= 5000, a <= 10000, a <= 20000],
        [0.01, 0.05, 0.10, 0.50, 1.00],
        default=5.0,
    )
    if isinstance(x, pd.DataFrame):
        return pd.DataFrame(ts, index=x.index, columns=x.columns)
    if isinstance(x, pd.Series):
        return pd.Series(ts, index=x.index)
    return float(ts) if np.ndim(ts) == 0 else ts


nse_tick_step = nse_cash_indicative_tick


def tick(x, up=True, t=None):
    """Round entries up and stops/targets down using 6-tier NSE price-band ticks by default."""
    step = nse_cash_indicative_tick(x) if (t is None or t == "band") else t
    return np.round((np.ceil(x / step - 1e-9) if up else np.floor(x / step + 1e-9)) * step, 2)


def long_target(trigger, risk, raw_target, min_rr):
    """Keep a qualifying target above the reward floor on the tick grid."""
    price_tolerance = 1e-8
    floor = trigger + min_rr * risk
    cap = trigger + 4 * risk
    target = tick(np.minimum(raw_target, cap), up=False)
    first_valid_tick = tick(floor, up=True)
    lost_to_rounding = (
        (raw_target >= floor - price_tolerance)
        & (target < floor - price_tolerance)
        & (first_valid_tick <= cap + price_tolerance)
        & (risk > 0)
    )
    if isinstance(target, (pd.DataFrame, pd.Series)):
        target = target.mask(lost_to_rounding, first_valid_tick)
    else:
        target = np.where(lost_to_rounding, first_valid_tick, target)

    rr = (target - trigger) / np.where(risk > 0, risk, np.nan)
    # Compare prices before dividing so an exact floor cannot fail by floating-point noise.
    return target, np.maximum(rr, np.where(target >= floor - price_tolerance, min_rr, -np.inf))


def trend_flags(F):
    c = F["close"]
    stage2 = (c > F["sma50"]) & (F["sma50"] > F["sma150"]) & (F["sma150"] > F["sma200"]) & (F["sma200_up"] > 0) \
             & (F["from_high"] >= -0.25) & (F["above_low"] >= 0.30) & (F["rs_excess"] > 0)
    lite = (c > F["sma200"]) & (F["sma50"] > F["sma200"]) & (F["sma200_up"] > 0) & (F["rs_excess"] > 0)
    return stage2, lite


def extended(F):
    return (F["rsi14"] > 75) | (F["ext_atr"] > 4)


def signals(F, p=None):
    """-> dict setup -> bool panel (already gated by liquidity), plus helper panels in F-like dict."""
    p = p or Params()
    c, o, h, l = F["close"], F["open"], F["high"], F["low"]
    stage2, lite = trend_flags(F)
    liq = F["liquid"]
    vcp_prev = (F["vcp_proxy"].shift(1) > 0) if "vcp_proxy" in F else (F["atr_ratio"].shift(1) < 0.9)
    vol_dry_prev = F["vol_dry3"] if "vol_dry3" in F else (F["atr_ratio"].shift(1) < 0.9)
    contraction = (F["atr_ratio"].shift(1) < 0.9) & (vcp_prev | vol_dry_prev)
    if p.use_squeeze:
        contraction = contraction | F["squeeze_recent"] | vcp_prev
    adx_ok = (F["adx"] >= p.adx_min) if p.use_adx else (c > 0)
    er_ok = (F["er20"] >= p.er_min) if (p.er_min > 0 and "er20" in F) else (c > 0)
    resid_ok = (F["rs_resid"] >= p.resid_min) if (p.resid_min > 0 and "rs_resid" in F) else (c > 0)
    w_ok = F["w_trend_up"] if (p.use_weekly_mtf and "w_trend_up" in F) else (c > 0)
    brk = (c > F["hi20_prev"]) & (F["rvol"] >= 1.5) & (F["close_pos"] >= 0.7)
    ok = (F["ext_atr"] <= 3.5) & (F["rsi14"] < 80)
    S = {"BREAKOUT": stage2 & contraction & brk & ok & adx_ok & er_ok & resid_ok & w_ok}
    if p.require_strict_vcp:
        S["BREAKOUT"] &= F.get("vcp_confirmed", pd.DataFrame(False, index=c.index, columns=c.columns)).fillna(False)

    near_hi = F["from_high"] >= -0.07
    rsl_recent = F["rsl_new_high"].astype(float).rolling(10).max() > 0
    S["RS-LEADER"] = (stage2 & rsl_recent & (F["rs_mom"] >= p.rs_leader_min) & near_hi & F["pocket_pivot"]
                      & (F["st_dir"] > 0) & (F["ext_atr"] <= 3.0) & (F["rsi14"] < 78) & adx_ok & er_ok & resid_ok & w_ok)
    if p.require_pocket_structure:
        S["RS-LEADER"] &= F.get("pocket_structure_confirmed", F.get("pocket_pivot", pd.DataFrame(False, index=c.index, columns=c.columns))).fillna(False)

    sup20 = (l <= F["ema20"] * 1.01) & (c >= F["ema20"] * 0.985)
    sup50 = (l <= F["ema50"] * 1.01) & (c >= F["ema50"] * 0.985)
    turn = (c > o) & (c > c.shift(1))
    S["PULLBACK"] = lite & (F["from_high"] >= -0.30) & ((F["rsi14"] >= 32) & (F["rsi14"] <= 55)) & (sup20 | sup50) & turn & w_ok

    rsi2 = F["rsi2"] < 10
    ibs = (F["ibs"] < 0.2) & (c < F["ema5"])
    crsi_cond = (F["crsi"] < 15) if "crsi" in F else rsi2
    cond = {"rsi2": rsi2, "ibs": ibs, "either": rsi2 | ibs, "crsi": rsi2 | crsi_cond}.get(p.bounce_mode, rsi2)
    S["BOUNCE"] = lite & cond & (c > F["ema50"] * 0.95) & w_ok

    # Optional confirmation mode gate (baseline / balanced / strict / institutional)
    # Trend-continuation setups (BREAKOUT, RS-LEADER) require bullish DMI & Supertrend;
    # Mean-reversion dip setups in an uptrend (PULLBACK, BOUNCE) preserve their primary Stage-2/Lite
    # 200-DMA uptrend filter without requiring lagging +DI > -DI during the pullback/dip bar.
    mode = getattr(p, "confirmation_mode", "baseline") or "baseline"
    if mode in ("balanced", "strict", "institutional") and "pdi" in F and "mdi" in F:
        bull_dmi = (F["st_dir"] > 0) & (F["pdi"] > F["mdi"])
        dip_structurally_sound = lite & (F["sma200_up"] > 0)
        if mode == "balanced":
            conf_trend = bull_dmi & (F["adx"] >= 17)
            conf_dip = dip_structurally_sound
        elif mode == "strict":
            avwap_ok = (c >= F["swinglow_avwap"]) if "swinglow_avwap" in F else (c > 0)
            conf_trend = bull_dmi & (F["adx"] >= 22) & avwap_ok
            conf_dip = dip_structurally_sound & ((F["st_dir"] > 0) | (c >= F["ema50"]))
            if "vcp_proxy" in F:
                S["BREAKOUT"] = S["BREAKOUT"] & (F["vcp_proxy"].shift(1) > 0)
        else:
            # Institutional QuantFund Confirmation: Weekly 1W Bull + Daily Supertrend/DMI + AVWAP + ER20>=0.28 + ResMom>=55
            avwap_ok = (c >= F["swinglow_avwap"]) if "swinglow_avwap" in F else (c > 0)
            w_bull = F["w_trend_up"] if "w_trend_up" in F else (c > 0)
            er_inst = (F["er20"] >= 0.28) if "er20" in F else (c > 0)
            rm_inst = (F["rs_resid"] >= 55.0) if "rs_resid" in F else (c > 0)
            conf_trend = bull_dmi & (F["adx"] >= 20) & avwap_ok & w_bull
            conf_dip = dip_structurally_sound & w_bull & rm_inst
            S["BREAKOUT"] = S["BREAKOUT"] & er_inst & rm_inst
            S["RS-LEADER"] = S["RS-LEADER"] & er_inst & rm_inst
        for k in ("BREAKOUT", "RS-LEADER"):
            S[k] = S[k] & conf_trend
        for k in ("PULLBACK", "BOUNCE"):
            S[k] = S[k] & conf_dip

    for k in S:
        S[k] = (S[k] & liq & c.notna()).fillna(False) if k in p.enabled else (c < 0)
    aux = {"sup50_only": sup50 & ~sup20, "stage2": stage2, "lite": lite, "extended": extended(F)}
    return S, aux


def resolve(S):
    """Priority-resolve into one int-coded panel: 0 none, 1..4 per ORDER."""
    code = pd.DataFrame(0, index=S[ORDER[0]].index, columns=S[ORDER[0]].columns, dtype=np.int8)
    for i, k in reversed(list(enumerate(ORDER, 1))):
        code = code.mask(S[k], i)
    return code


def plans(F, code, p=None):
    p = p or Params()
    h, atr = F["high"], F["atr14"]
    trig = tick(h * 1.001, True)
    stop = np.maximum(F["low7"] - 0.1 * atr, trig - p.stop_atr * atr)
    stop = tick(np.minimum(stop, trig - 1.0 * atr), False)
    R = trig - stop
    trend_type = (code == 1) | (code == 2)
    watch_floor_tgt = trig + np.maximum(p.target_r, p.min_rr) * R
    pb_bounce_tgt = np.maximum(F["swing_hi30"], trig + p.min_rr * R)
    raw_tgt = (trig + p.target_r * R).where(trend_type, pb_bounce_tgt)
    raw_tgt = raw_tgt.where((code > 0) | (raw_tgt >= watch_floor_tgt), watch_floor_tgt)
    tgt, rr = long_target(trig, R, raw_tgt, p.min_rr)
    valid = (code > 0) & (R > 0) & (rr >= p.min_rr) & (F["atr_pct"] <= p.max_atr_pct)
    return {"trig": trig, "stop": stop, "target": tgt, "R": R, "rr": rr}, valid


EVENT_FEATURES = [
    "close", "open", "high", "low", "atr14", "atr_pct", "atr10", "atr50", "rs_pct", "rs_mom", "rs_resid", "beta252",
    "er20", "w_ema10", "w_ema40", "w_rsi14", "w_trend_up", "mtf_score", "from_high", "sma50", "sma200_up", "rvol",
    "close_pos", "rsi14", "rsi2", "crsi", "cmf20", "obv_slope", "updown50", "acc_days", "dist_days", "turnover_cr",
    "adx", "adx14", "di_plus14", "di_minus14", "mfi14", "ext_atr", "bb_pct", "stoch_k", "ret1", "ret5", "ret20",
    "vol_dry3", "vol3_dry", "squeeze_on", "squeeze_recent", "vcp_proxy", "vcp_confirmed", "pocket_pivot", "pocket_pivot_proxy",
    "near_52w_high", "vol_climax", "swinglow_avwap", "mansfield_rs", "rsl_new_high", "st_dir", "st10_dir", "chandelier",
]


def extract_events(F, code, valid, pl, aux, reg=None, rows=None):
    """Pull one row per (date, symbol) signal. rows: optional boolean/int mask over dates to restrict (e.g. last bar)."""
    m = valid.to_numpy()
    if rows is not None:
        keep = np.zeros(m.shape[0], bool)
        keep[rows] = True
        m = m & keep[:, None]
    i, j = np.nonzero(m)
    idx, cols = valid.index, valid.columns
    E = pd.DataFrame({"i": i, "j": j, "date": idx[i], "key": cols[j].to_numpy(),
                      "setup": np.array(ORDER)[code.to_numpy()[i, j] - 1]})
    for name in EVENT_FEATURES:
        if name in F:
            E[name] = F[name].to_numpy()[i, j]
    for name, arr in pl.items():
        E[name] = arr.to_numpy()[i, j]
    for name in ("stage2", "lite", "extended", "sup50_only"):
        E[name] = aux[name].to_numpy()[i, j]
    E["risk_pct_px"] = E["R"] / E["trig"] * 100
    E["above50"] = E["close"] > E["sma50"]
    if reg is not None:
        E["regime"] = reg["label"].to_numpy()[i]
        E["mult"] = reg["mult"].to_numpy()[i]
    return E
