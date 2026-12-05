import argparse, datetime as dt
from dataclasses import fields, replace
from pathlib import Path
import pandas as pd
from .config import Config
from .universe import load_universe


def make_cfg(a):
    cfg = Config()
    for f in fields(Config):
        v = getattr(a, f.name, None)
        if v is not None:
            cfg = replace(cfg, **{f.name: tuple(v.split(",")) if f.name == "providers" else v})
    return cfg


def _print(title, rows, cols, n=15):
    if not rows:
        print(f"\n{title}: none")
        return
    print(f"\n{title} ({len(rows)})")
    print(pd.DataFrame(rows)[[c for c in cols if c in rows[0]]].head(n).to_string(index=False))


def cmd_scan(a):
    from .service import scan
    cfg = make_cfg(a)
    R = scan(cfg, a.limit or 0, False, a.refresh, a.no_download)
    reg = R["regime"]
    print(f"\nRegime: {reg['label']} (pts {reg['points']}, breadth>50DMA {reg['breadth50']}%, >200DMA {reg['breadth200']}%, "
          f"VIX {reg['vix']}) | priced {R['fetched']}/{R['universe']} | liquid {R['liquid']} | skipped {R['skipped']} "
          f"| overlays {R['overlays'] or 'none'} | last bar {R['asof']}")
    m = R["market_flows"]
    if m:
        print(f"FII/DII cash (Rs cr) {m['last_day']}: FII {m['fii_last']:+.0f}  DII {m['dii_last']:+.0f} | 5d FII {m['fii_5d']:+.0f}")
    _print("SWING SETUPS", R["rows"], ["key", "setup", "grade", "score", "close", "trigger", "stop", "target", "rr", "qty", "flow_flag"], 25)
    _print("OVERSOLD", R["oversold"], ["key", "ext_label", "ext_score", "close", "rsi14", "rsi2", "bb_pct", "trend"], 10)
    _print("OVERBOUGHT", R["overbought"], ["key", "ext_label", "ext_score", "close", "rsi14", "bb_pct", "trend"], 10)
    _print("FLOWS", R["flows"], ["key", "flow_side", "flow_flag", "flow_tags"], 15)
    Path(cfg.out_dir).mkdir(parents=True, exist_ok=True)
    stamp = dt.date.today().strftime("%Y%m%d")
    for k in ("rows", "oversold", "overbought", "flows"):
        if R[k]:
            pd.DataFrame(R[k]).to_csv(Path(cfg.out_dir) / f"{ {'rows':'swing_candidates'}.get(k, k) }_{stamp}.csv", index=False)
    if R["rows"]:
        (Path(cfg.out_dir) / f"watchlist_{stamp}.txt").write_text(",".join(f"NSE:{r['key']}" for r in R["rows"][:cfg.top_n]))
    print(f"\nSaved CSVs to {cfg.out_dir}/. No candidates is a valid result - do not force trades.")


def cmd_intraday(a):
    from .service import intraday
    cfg = make_cfg(a)
    R = intraday(cfg, False, a.top)
    print(f"Intraday scan {R['at']} (market {'OPEN' if R['market_open'] else 'closed - showing last session'}): "
          f"{R['meta']['fetched']}/{R['meta']['asked']} fetched")
    _print("INTRADAY", R["rows"], ["key", "label", "score", "price", "chg_pct", "rsi15", "vwap_atr", "orb", "rvol_t", "daily_trend"], 30)


def cmd_refresh_universe(a):
    from .universe import refresh_universe
    print("saved", refresh_universe())


def _bt_params(a):
    return {
        "years": a.bt_years, "limit": a.limit or 0, "min_grade": a.min_grade, "exit_model": a.exit_model,
        "max_positions": a.max_positions, "block_risk_off": a.block_risk_off, "risk_pct": a.risk_pct,
        "capital": a.capital, "refresh": a.refresh,
    }


def cmd_backtest(a):
    from .service import backtest
    cfg = make_cfg(a)
    R = backtest(cfg, _bt_params(a), False)
    if "error" in R:
        print(R["error"])
        return
    S = R["summary"]
    print(f"\nPORTFOLIO BACKTEST {S['start']} -> {S['end']} ({S['years']}y) | {R['assumptions']['symbols']} symbols | "
          f"round-trip cost ~{R['assumptions']['round_trip_cost_pct']}% incl. slippage")
    print(f"  CAGR {S['cagr_pct']}% | max DD {S['max_dd_pct']}% | Sharpe {S['sharpe']} | Sortino {S['sortino']} | Calmar {S['calmar']} | exposure {S['exposure_pct']}%")
    if S.get("bench"):
        print(f"  Nifty CAGR {S['bench']['cagr_pct']}% (DD {S['bench']['max_dd_pct']}%) | excess {S['bench']['excess_cagr_pct']}% | beta {S['bench']['beta']}")
    print(f"  trades {S['trades']} ({S['trades_per_year']}/yr) | win {S['win_pct']}% | avg win {S['avg_win_R']}R / loss {S['avg_loss_R']}R | "
          f"expectancy {S['expectancy_R']}R  95% CI {S['expectancy_ci']} | PF {S['pf']}")
    print("  EDGE STATISTICALLY DISTINGUISHABLE FROM ZERO" if S["edge_significant"] else "  edge NOT distinguishable from zero at 95% (CI includes 0)")
    mc = S.get("mc")
    if mc:
        print(f"  Monte-Carlo: 5-95% return {mc['ret_p5']*100:.0f}%..{mc['ret_p95']*100:.0f}% | typical max DD {mc['dd_p50']*100:.0f}% | bad-luck DD {mc['dd_p95']*100:.0f}% | P(loss) {mc['prob_loss']*100:.0f}%")
    for k in ("by_setup", "by_grade", "score_buckets", "by_year"):
        if S.get(k):
            print(f"\n{k}\n" + pd.DataFrame(S[k]).to_string(index=False))
    if S.get("score_spearman") is not None:
        print(f"\nscore vs trade R rank-correlation: {S['score_spearman']} (should be > 0 if the grade means anything)")
    Path(cfg.out_dir).mkdir(parents=True, exist_ok=True)
    pd.DataFrame(R["trades"]).to_csv(Path(cfg.out_dir) / "backtest_trades.csv", index=False)
    print("\nAssumptions:", R["assumptions"]["survivorship"])


def cmd_research(a):
    from .service import research
    cfg = make_cfg(a)
    R = research(cfg, {"years": a.bt_years, "limit": a.limit or 0, "refresh": a.refresh}, False)
    print(f"\nVARIANT TOURNAMENT (in-sample before {R['split']}, out-of-sample after)")
    if R["tournament"]:
        print(pd.DataFrame(R["tournament"])[["variant", "IS_trades", "IS_exp_R", "IS_sharpe", "OOS_trades", "OOS_exp_R", "OOS_sharpe"]].to_string(index=False))
    print(f"\nIS/OOS Sharpe rank correlation: {R['rank_corr']}  ->  {R['verdict']}")
    print("\nSIGNAL STUDY (forward return from next open vs trend-matched baseline; t is date-clustered)")
    if R["study"]:
        print(pd.DataFrame(R["study"]).to_string(index=False))


def cmd_intraday_study(a):
    from .service import intraday_study
    cfg = make_cfg(a)
    R = intraday_study(cfg, False, a.top)
    print(f"Intraday label study on {R['symbols']} symbols (~{R['bars']} 15m bars each, gross of costs)")
    print(pd.DataFrame(R["rows"]).to_string(index=False) if R["rows"] else "not enough events")


def cmd_universe(a):
    cfg = make_cfg(a)
    _, unresolved, cov = load_universe(cfg.universe_csv)
    Path(cfg.out_dir).mkdir(parents=True, exist_ok=True)
    unresolved.to_csv(Path(cfg.out_dir) / "unresolved_symbols.csv", index=False)
    print(cov)


def cmd_build_sectors(a):
    from .sectors import build_sectors
    cfg = make_cfg(a)
    inst, _, _ = load_universe(cfg.universe_csv)
    if a.limit:
        inst = inst[:a.limit]
    m = build_sectors(inst, cfg, progress=lambda d, t: print(f"[sectors] {d}/{t} cached"))
    print(f"Saved {len(m)} sector mappings to {cfg.cache_dir}/sectors.json")


def main():
    p = argparse.ArgumentParser(prog="swingscreener")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name, fn in (
        ("scan", cmd_scan), ("intraday", cmd_intraday), ("backtest", cmd_backtest), ("research", cmd_research),
        ("intraday-study", cmd_intraday_study), ("universe", cmd_universe),
        ("refresh-universe", cmd_refresh_universe), ("build-sectors", cmd_build_sectors),
    ):
        s = sub.add_parser(name)
        s.set_defaults(fn=fn)
        s.add_argument("--universe-csv", dest="universe_csv")
        s.add_argument("--providers", help="comma list, priority order: auto | yahoo | upstox,yahoo | angelone,yahoo")
        s.add_argument("--capital", type=float)
        s.add_argument("--risk-pct", dest="risk_pct", type=float)
        s.add_argument("--min-turnover-cr", dest="min_turnover_cr", type=float)
        s.add_argument("--min-grade", dest="min_grade", choices=["A", "B", "C", "-"])
        s.add_argument("--confirmation", dest="confirmation_mode", choices=["baseline", "balanced", "strict"])
        s.add_argument("--target-r", dest="target_r", type=float)
        s.add_argument("--limit", type=int, help="first N instruments only")
        s.add_argument("--refresh", action="store_true", help="ignore today's price cache")
        s.add_argument("--no-download", action="store_true", help="skip NSE delivery file download")
        s.add_argument("--top", type=int, help="intraday: scan N most-liquid names")
        s.add_argument("--bt-years", type=float, default=5.0)
        s.add_argument("--exit-model", dest="exit_model", choices=["fixed", "trail"], default="fixed")
        s.add_argument("--max-positions", dest="max_positions", type=int, default=10)
        s.add_argument("--block-risk-off", dest="block_risk_off", action="store_true", help="backtest: no new entries in RISK-OFF regime")
    a = p.parse_args()
    a.fn(a)
