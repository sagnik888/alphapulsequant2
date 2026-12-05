"""Run scanner diagnostics using local historical inputs."""
import sys
from pathlib import Path

# Add project root to path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import api
from swingscreener import indicators

def run_verification():
    print("=" * 60)
    print("RUNNING FULL UNIVERSE QUANT SCAN (RETAIL MODE)")
    print("=" * 60)
    
    # 1. Run scan
    res = api._run_scan({"limit": 0, "no_download": True, "retail_mode": True})
    
    
    rows = res.get("rows", [])
    snapshot = res.get("snapshot", [])
    flows = res.get("market_flows") or res.get("info", {}).get("market_flows", {})
    sector_rotation = res.get("sector_rotation") or res.get("info", {}).get("sector_rotation", {})
    
    print(f"Total Universe Snapshot: {len(snapshot)} stocks")
    print(f"Total Setup Rows Triggered: {len(rows)} setups")
    
    # --- VERIFY ITEM 1: Win Probability Model & Kelly Sizing ---
    r0 = rows[0] if rows else snapshot[0]
    win_prob = r0.get("est_win_prob")
    kelly = r0.get("kelly_half_pct")
    wp_model = r0.get("win_prob_model")
    print("\n--- ITEM 1: Win Probability & Kelly ---")
    print(f"est_win_prob: {win_prob} ({r0.get('estWinProbPct')}%)")
    print(f"kelly_half_pct: {kelly} ({r0.get('kellyHalfPct')}%)")
    print(f"win_prob_model: {wp_model}")
    assert win_prob is None, "Win probability requires OOS calibration"
    assert kelly is None, "Kelly sizing requires OOS calibration"
    assert wp_model == "UNAVAILABLE_NOT_OOS_CALIBRATED", f"Invalid wp_model: {wp_model}"
    print(">>> ITEM 1 PASS")
    
    # --- VERIFY ITEM 2: Fresh Price Gate / Retail Mode Action Verdicts ---
    print("\n--- ITEM 2: Retail Mode Fresh Price Gate ---")
    print(f"current_scan_claim_status: {res.get('current_scan_claim_status')}")
    print(f"current_scan_claims_allowed: {res.get('current_scan_claims_allowed')}")
    print(f"Sample row actionVerdict: {r0.get('actionVerdict')} ({r0.get('actionLabel')})")
    if not res.get("current_scan_claims_allowed"):
        assert res.get("current_scan_claim_status") == "RETAIL_EOD_RESEARCH_ONLY"
        assert r0.get("actionVerdict") == "RESEARCH_ONLY"
        assert r0.get("paperTradeReady") is False
    actions = [r.get("action") for r in rows if r.get("action")]
    print(f"Sample row actions: {actions[:5]}")
    print(">>> ITEM 2 PASS")
    
    # --- VERIFY ITEM 3: Earnings & Events Calendar ---
    print("\n--- ITEM 3: Events Calendar Integration ---")
    event_days_list = [r.get("event_days") for r in rows if r.get("event_days") is not None]
    print(f"Rows with valid event_days: {len(event_days_list)} / {len(rows)}")
    sample_ev = r0.get("event_days")
    print(f"Sample symbol {r0.get('symbol')} event_days: {sample_ev}")
    assert res.get("event_policy") == api.SCAN_EVENT_POLICY
    print(">>> ITEM 3 PASS")
    
    # --- VERIFY ITEM 4: Dynamic Sector Momentum & Rotation ---
    print("\n--- ITEM 4: Dynamic Sector Momentum & Rotation ---")
    print(f"Tracked sectors in rotation: {len(sector_rotation)}")
    sample_sec = list(sector_rotation.items())[:3]
    for sec_name, sec_meta in sample_sec:
        print(f"  {sec_name}: stage={sec_meta.get('stage')}, mom={sec_meta.get('mom_20d')}, breadth50={sec_meta.get('breadth50_pct')}%")
    assert len(sector_rotation) > 0, "No sector rotation computed!"
    stages = {v.get("stage") for v in sector_rotation.values()}
    print(f"Observed rotation stages: {stages}")
    print(">>> ITEM 4 PASS")
    
    # --- VERIFY ITEM 5: Per-Stock Volatility Regime (Garman-Klass) ---
    print("\n--- ITEM 5: Per-Stock Volatility Regime ---")
    gk_vol = r0.get("gk_vol")
    vol_regime = r0.get("vol_regime")
    print(f"Sample symbol {r0.get('symbol')}: gk_vol={gk_vol}, vol_regime={vol_regime}")
    assert gk_vol is not None and gk_vol > 0, f"Invalid gk_vol: {gk_vol}"
    assert vol_regime in ("LOW_VOL_CONTRACTION", "EXPANSION_BREAKOUT", "NORMAL_VOL", "HIGH_VOL_EXHAUSTION"), f"Invalid vol_regime: {vol_regime}"
    all_regimes = {r.get("vol_regime") for r in rows if r.get("vol_regime")}
    print(f"All observed regimes across setups: {all_regimes}")
    print(">>> ITEM 5 PASS")
    
    # --- VERIFY ITEM 6: Weekly / MTF Confluence ---
    print("\n--- ITEM 6: Weekly / MTF Confluence ---")
    mtf_def = r0.get("mtfHorizonDefinition")
    print(f"mtfHorizonDefinition: {mtf_def}")
    print(f"Sample mtf_score: {r0.get('mtf_score')}")
    assert mtf_def == "1W_REAL/1D_REAL/DAILY_ST_ALIGNED", f"Unexpected mtf_def: {mtf_def}"
    print(">>> ITEM 6 PASS")
    
    print("\n--- ITEM 7: Portfolio Correlation Guard ---")
    print("Runtime shortlist has sector caps. Correlation screening requires a supplied return matrix.")
    
    # --- VERIFY ITEM 8: Surface Backtest Stats ---
    print("\n--- ITEM 8: Surface Backtest Stats ---")
    bt_stats = r0.get("backtest_stats")
    print(f"Sample setup {r0.get('setup_type')} backtest stats: {bt_stats}")
    assert bt_stats is None, "Setup metrics require traceable backtest evidence"
    print(">>> ITEM 8 PASS")
    
    # --- VERIFY ITEM 9: Intraday Volume Pace Factor ---
    print("\n--- ITEM 9: RVOL Time Pacing ---")
    pace_factor = indicators.intraday_volume_pace_factor()
    print(f"intraday_volume_pace_factor() output: {pace_factor}")
    assert isinstance(pace_factor, float) and pace_factor >= 1.0, f"Invalid pace factor: {pace_factor}"
    print(">>> ITEM 9 PASS")
    
    # --- VERIFY ITEM 10: Options Flow & Nifty PCR ---
    print("\n--- ITEM 10: Options Flow & Nifty PCR ---")
    nifty_pcr = flows.get("nifty_pcr")
    sentiment = flows.get("options_sentiment")
    print(f"Nifty PCR: {nifty_pcr}")
    print(f"Options Sentiment: {sentiment}")
    print(f"Options Flow Meta: {flows.get('options_flow')}")
    assert nifty_pcr is not None and nifty_pcr > 0, f"Missing or invalid Nifty PCR: {nifty_pcr}"
    assert sentiment is not None, "Missing options_sentiment"
    print(">>> ITEM 10 PASS")
    
    print("\n" + "=" * 60)
    print("SCAN DIAGNOSTIC CHECKS PASSED")
    print("=" * 60)

if __name__ == "__main__":
    run_verification()
