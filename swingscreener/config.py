from dataclasses import dataclass


@dataclass
class Config:
    universe_csv: str = "indian_stocks_3226_sorted_by_mcap.csv"
    cache_dir: str = "cache"
    out_dir: str = "output"
    deals_dir: str = "data/deals"          # NSE bulk/block CSV exports go here
    fpi_csv: str = "data/fpi_holding.csv"  # symbol,quarter,fpi_pct
    events_csv: str = "data/events.csv"    # symbol,date[,type] - results / board-meeting dates (v0.4)
    event_penalty_days: int = 14           # penalise / flag setups with an event inside this many calendar days (v0.4)
    providers: tuple = ("auto",)           # Broker-first during market hours, Yahoo for wide daily scans
    benchmark: str = "^NSEI"
    vix: str = "^INDIAVIX"
    years: float = 1.6                     # scan history; use 5+ for backtest
    chunk_size: int = 100
    delivery_days: int = 45
    completed_bars_only: bool = True       # drop today's unfinished daily bar while NSE is open
    cache_min_coverage: float = 0.5        # never cache a fetch that got < 50% of the universe
    cache_ttl_min: int = 20                # intraday-hours cache lifetime (minutes)

    # API Rate Limiter (pushed to 90-95% of max safe ping limit without getting banned)
    api_utilization: float = 0.95          # 95.0% of max provider rate limit (clamped to 0.90..0.95)

    # intraday module
    intraday_top: int = 300                # most-liquid names scanned on 15m (rate-limit friendly)
    intraday_interval: str = "15m"
    intraday_period: str = "5d"
    intraday_rsi_os: float = 30.0
    intraday_rsi_ob: float = 70.0

    # flow tags
    big_deal_cr: float = 25.0              # absolute net block/bulk value for BIG BUY / BIG SELL
    big_deal_turnover_x: float = 0.5       # or net value >= this x median daily turnover (and >= 2 cr)

    # quality / liquidity gates (risk control)
    min_bars: int = 230
    min_price: float = 20.0
    min_turnover_cr: float = 2.0           # median 20d traded value, Rs crore
    max_atr_pct: float = 7.0
    max_gap: float = 0.35                  # >35% 1-day move in 1y => suspect corp action
    max_stale_days: int = 5

    # risk & portfolio model
    capital: float = 1_000_000.0
    risk_pct: float = 0.75                 # % of capital risked per trade
    max_pos_pct: float = 15.0              # max % of capital in one position
    adv_cap_pct: float = 2.0               # max position as % of median daily turnover
    max_positions: int = 10                # max simultaneous open positions in portfolio backtest
    max_heat_pct: float = 6.0              # max total open portfolio risk (% of equity)
    max_per_sector: int = 3                # max open positions in a single sector
    min_rr: float = 2.0
    stop_atr: float = 2.0
    target_r: float = 2.0                  # breakout / RS-leader target in R
    max_hold: int = 15                     # time stop (bars)
    cost_pct: float = 0.25                 # round-trip costs+slippage estimate, % of price

    # grading & confirmation
    grade_a: float = 72.0
    grade_b: float = 60.0
    grade_c: float = 48.0
    confirmation_mode: str = "balanced"    # baseline | balanced | strict
    require_strict_vcp: bool = False  # opt-in; otherwise existing proxy remains labeled proxy
    require_pocket_structure: bool = False
    min_grade: str = "B"
    top_n: int = 40
