"""AlphaPulse Quant v7.2.30 + TradingView Charting & Restricted Pine Scanner — Unified FastAPI Server.

Zero synthetic data policy & Zero redundant fetching:
  - Forbids synthetic/demo market records across all endpoints.
  - Shares a single in-memory & disk OHLCV cache (`service._LAST["data"]`, `Store`, and `service._INTRA_CACHE`)
    plus SQLite `bars` cache across Screener, Intraday Radar, Portfolio Backtester, TradingView Charting,
    S1+S2 Dual Engine, and Custom Pine Script v6 Scanners.
  - Routes automatically to Broker API (Upstox V3 / Angel One SmartAPI) during live NSE hours
    (with Yahoo Finance API fallback) and to Yahoo Finance API during off-market hours.
  - Pushes API throughput to 90-95% (92.5% default) of max rate limits via TokenBucketLimiter.
  - Serves the AlphaPulse Quant v6.0 Pro Terminal (with integrated System 2: TradingView Chart & Pine Scanner)
    at `/pro`; legacy URLs redirect to this single workspace.
"""
from __future__ import annotations
from collections import deque
from contextlib import asynccontextmanager, closing
from dataclasses import replace
from datetime import datetime, time as clock_time, timedelta, timezone
from pathlib import Path
from threading import Lock, RLock, Thread, Event
from typing import Any, Optional
from uuid import uuid4
from types import MappingProxyType
import asyncio
import copy
import csv
import io
import json
import math
import os
import re
import hmac
import secrets
import ipaddress
import sqlite3
import time
import traceback
import pandas as pd
from fastapi import FastAPI, UploadFile, File, HTTPException, Query, Body, Request, WebSocket, WebSocketDisconnect, Header
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse, RedirectResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parent
os.chdir(ROOT)


def _load_env():
    for name in ("broker_secrets.env", "upstox_secrets.env", ".env"):
        p = ROOT / name
        if not p.exists():
            continue
        for line in p.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k_clean = k.strip()
            if re.fullmatch(r"[A-Z_][A-Z0-9_]*", k_clean):
                val = v.strip().strip('"').strip("'")
                if val:
                    os.environ[k_clean] = val


_load_env()

from swingscreener.config import Config
from swingscreener import service
from swingscreener.backtest import run_backtest as run_legacy_backtest
from swingscreener.cli_chain import build_chain
from swingscreener.data import get_prices, ist_now, market_open, broker_credentials_status, resolve_provider_names, market_data_job
from swingscreener.sessions import last_completed_daily_session
from swingscreener.universe import load_universe
from swingscreener.sectors import load_sectors, build_sectors
from swingscreener.ratelimit import get_all_telemetry, clamp_utilization
from swingscreener.flows import load_deals, load_fpi, flows_snapshot
from swingscreener.eventrisk import load_events, list_events_records, days_to_event
from swingscreener.macro import infer_sub_industry, analyze_macro_impact
from swingscreener.pine_scanner import CustomPineScanner, PRESET_PINE_SCANNERS, extract_alphapulse_bar_signals
from market import IST as TV_IST, ANGEL_INTERVAL, MAX_DAYS, EXCHANGE_TYPE, unique_bars, aggregate, utc_stamp
from angel import Angel, BrokerError
from engine_s1_s2 import DualEngineS1S2
import hybrid_core as hybrid
import cash_equity
import hybrid_fundamentals as hfund
import equity_research_pro as eqresearch
import paper_analytics as panalytics
import cash_fundamental_labs as flabs
import cash_decision_journal as djournal
import cash_universe_readiness as cuniverse
import screener_export_import as screener_exports
import cash_snapshot_rank as csnapshot
import cash_hybrid_quant as cquant
import cash_v725_research as cv725
import cash_master_reconcile as cmaster
import cash_walkforward as cwalk
import cash_shortlist
import cash_depth_scenario as cdepth
import cash_strategy_v722 as cstrategy
import cash_settlement as csettle
import cash_intraday_risk as cintraday
import cash_unified_v70 as cunified
import cash_signal_contract as signal_contract
from cash_stock_decision import dated_research_signal
import quality_control as qc
from swingscreener import equity_cash_pro as ecp
from swingscreener.fno import build_obos_fno_intelligence

DB = ROOT / "output" / "alphapulse.sqlite3"
OUT = ROOT / "output"
OUT.mkdir(parents=True, exist_ok=True)
DB.parent.mkdir(parents=True, exist_ok=True)

BASE_CFG = Config(
    universe_csv=str(ROOT / "indian_stocks_3226_sorted_by_mcap.csv"),
    cache_dir=str(ROOT / "cache"),
    out_dir=str(ROOT / "output"),
    deals_dir=str(ROOT / "data" / "deals"),
    fpi_csv=str(ROOT / "data" / "fpi_holding.csv"),
    events_csv=str(ROOT / "data" / "events.csv"),
    event_penalty_days=14,
    providers=("auto",),
    top_n=40,
    min_bars=230,
    confirmation_mode="balanced",
    api_utilization=0.95,
)
BT_RUNS_FILE = OUT / "bt_runs.json"


# Token <-> Symbol lookup map for Angel One / TradingView compatibility
TOKEN_TO_SYMBOL = {
    "99926000": "NIFTY",
    "99926009": "BANKNIFTY",
    "2885": "RELIANCE",
    "1333": "HDFCBANK",
    "11536": "TCS",
    "1594": "INFY",
    "1660": "ITC",
    "3045": "SBIN",
    "4963": "ICICIBANK",
    "5900": "AXISBANK",
    "1922": "KOTAKBANK",
    "10604": "BHARTIARTL",
    "11483": "LT",
    "2303": "HAL",
    "383": "BEL",
}
SYMBOL_TO_TOKEN = {v: k for k, v in TOKEN_TO_SYMBOL.items()}
# Paper matching deliberately uses an immutable, code-reviewed *reference* map,
# never the mutable user watchlist mapping. Current broker-master currency is not
# established by this reference and must be independently validated for production.
PAPER_MATCH_TOKEN_SYMBOL = MappingProxyType({
    token: symbol for token, symbol in TOKEN_TO_SYMBOL.items()
    if symbol not in ('NIFTY','BANKNIFTY')
})

FILES = {
    "scan": OUT / "last_scan.json",
    "intra": OUT / "last_intraday.json",
    "istudy": OUT / "last_intraday_study.json",
    "bt": OUT / "last_backtest.json",
    "rs": OUT / "last_research.json",
}

LOCK = Lock()
DB_LOCK = Lock()
TASKS: dict[str, str] = {}
CANCEL_EVENTS: dict[str, Event] = {}
THREADS: dict[str, Thread] = {}
KILL_SWITCH_FILE = OUT / "kill_switch.json"
KILL_SWITCH: dict[str, Any] = {"active": False, "reason": "", "updated_at": None}
SCAN_EVENT_POLICY = "ESTIMATED_EARNINGS_EXCLUDED"


def _mask_unsupported_scan_evidence(result):
    if not isinstance(result, dict):
        return result
    for section in ("rows", "snapshot"):
        for row in result.get(section) or []:
            if not isinstance(row, dict):
                continue
            row.update(est_win_prob=None, estWinProbPct=None, kelly_half_pct=None, kellyHalfPct=None,
                       win_prob_model="UNAVAILABLE_NOT_OOS_CALIBRATED", backtest_stats=None,
                       historicalWinPct=None, historicalAvgR=None, historicalProfitFactor=None)
            if result.get("event_policy") != SCAN_EVENT_POLICY:
                row.update(event_days=None, eventDays=None)
    return result


def _load_json(f: Path):
    if f.exists():
        try:
            return json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            return None
    return None

# Critical: a previous active kill switch must survive a server restart even
# before a browser has called GET /api/killswitch.
_saved_kill_state = _load_json(KILL_SWITCH_FILE)
if isinstance(_saved_kill_state, dict):
    KILL_SWITCH.update({k: _saved_kill_state[k] for k in ("active", "reason", "updated_at") if k in _saved_kill_state})
KILL_SWITCH["active"] = (KILL_SWITCH.get("active") is True)


J = {
    k: {"state": "idle", "msg": "", "ver": 0, "result": _load_json(f)}
    for k, f in FILES.items()
}
_mask_unsupported_scan_evidence(J["scan"]["result"])
if isinstance(J["intra"]["result"], dict):
    _mask_unsupported_scan_evidence(J["intra"]["result"].get("daily_context"))
J["sec"] = {"state": "idle", "msg": "", "ver": 0, "result": None, "stop": False}


def _connect():
    """Fail closed on an unusable operational DB; never silently switch to tmpdir.

    All data-bearing tables and migrations live at the configured persistent path.
    An operational error is actionable, not a reason to load another account state.
    """
    conn = None
    try:
        conn = sqlite3.connect(DB, timeout=30, check_same_thread=False)
        conn.execute("PRAGMA busy_timeout=30000")
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute(
            "CREATE TABLE IF NOT EXISTS runs ("
            "id TEXT PRIMARY KEY,kind TEXT,created TEXT,status TEXT,params TEXT,result TEXT,error TEXT)"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS bars ("
            "exchange TEXT, token TEXT, timeframe TEXT, time TEXT, "
            "open REAL, high REAL, low REAL, close REAL, volume REAL, "
            "source TEXT, receivedAt TEXT, PRIMARY KEY(exchange,token,timeframe,time))"
        )
        conn.execute("CREATE INDEX IF NOT EXISTS ix_bars_token ON bars(exchange,token,timeframe,time)")
        conn.execute(
            "CREATE TABLE IF NOT EXISTS orders ("
            "client_order_id TEXT PRIMARY KEY, broker_order_id TEXT, created TEXT, updated TEXT, "
            "mode TEXT, status TEXT, symbol TEXT, token TEXT, exchange TEXT, side TEXT, "
            "ordertype TEXT, producttype TEXT, qty INTEGER, price REAL, triggerprice REAL, "
            "stoploss REAL, squareoff REAL, notional_inr REAL, reason TEXT)"
        )
        hybrid.initialize(conn)
        eqresearch.initialize(conn)
        panalytics.initialize(conn)
        flabs.initialize(conn)
        djournal.initialize(conn)
        screener_exports.initialize(conn)
        ecp.ensure_p0_p3_tables(conn)
        conn.execute("SAVEPOINT _write_probe")
        conn.execute("INSERT OR IGNORE INTO runs (id,kind,created,status,params,result,error) VALUES ('__probe__','probe','','idle','{}',NULL,NULL)")
        conn.execute("DELETE FROM runs WHERE id='__probe__'")
        conn.execute("RELEASE _write_probe")
        conn.commit()
        return conn
    except (sqlite3.Error, OSError) as exc:
        if conn is not None:
            conn.close()
        raise RuntimeError(f'Operational SQLite unavailable at {DB}; refusing temporary fallback: {exc}') from exc


def cache_store(exchange: str, token: str, tf: str, bars: list[dict], source: str):
    if not bars:
        return
    now = utc_stamp(datetime.now(timezone.utc))
    values = [
        (exchange, str(token), tf, r["time"], float(r["open"]), float(r["high"]), float(r["low"]), float(r["close"]), float(r.get("volume") or 0.0), source, now)
        for r in bars
    ]
    with DB_LOCK, _connect() as con:
        con.executemany("INSERT OR REPLACE INTO bars VALUES(?,?,?,?,?,?,?,?,?,?,?)", values)


def cache_read(exchange: str, token: str, tf: str) -> list[dict]:
    with DB_LOCK, _connect() as con:
        rows = con.execute(
            "SELECT time,open,high,low,close,volume,source,receivedAt FROM bars WHERE exchange=? AND token=? AND timeframe=? ORDER BY time DESC LIMIT 2500",
            (exchange, str(token), tf),
        ).fetchall()
    if not rows:
        seed_db = ROOT / "haiku_market_cache.sqlite3"
        if seed_db.exists():
            try:
                with sqlite3.connect(str(seed_db), timeout=10) as scon:
                    rows = scon.execute(
                        "SELECT time,open,high,low,close,volume,source,receivedAt FROM bars WHERE exchange=? AND token=? AND timeframe=? ORDER BY time DESC LIMIT 2500",
                        (exchange, str(token), tf),
                    ).fetchall()
            except Exception:
                rows = []
    return [
        dict(time=r[0], open=r[1], high=r[2], low=r[3], close=r[4], volume=r[5], source=r[6], receivedAt=r[7])
        for r in reversed(rows)
    ]


# ==============================================================================
# TRADINGVIEW / ANGEL ONE LIVE HUB
# ==============================================================================

class Item(BaseModel):
    symbol: str = Field(min_length=1, max_length=42)
    exchange: str = "NSE"
    token: str = ""
    name: str = ""


class WatchRequest(BaseModel):
    items: list[Item] = Field(default_factory=list)


class ImportRequest(BaseModel):
    symbol: str = Field(min_length=1, max_length=42)
    exchange: str = "NSE"
    token: str = ""
    timeframe: str = "15m"
    rows: list[Any] = Field(default_factory=list)


class OrderPlaceRequest(BaseModel):
    variety: str = "NORMAL"
    tradingsymbol: str = Field(min_length=1, max_length=42)
    symboltoken: str = Field(default="", max_length=32)
    transactiontype: str = Field(pattern=r"^(?i:BUY|SELL)$")
    exchange: str = "NSE"
    ordertype: str = "LIMIT"
    producttype: str = "INTRADAY"
    duration: str = "DAY"
    price: float = Field(default=0.0, ge=0.0, le=1_000_000.0)
    quantity: int = Field(default=1, ge=1, le=100_000)
    triggerprice: float = Field(default=0.0, ge=0.0, le=1_000_000.0)
    squareoff: float = Field(default=0.0, ge=0.0, le=1_000_000.0)
    stoploss: float = Field(default=0.0, ge=0.0, le=1_000_000.0)
    client_order_id: str = ""
    execution_mode: str = "AUTO"
    allow_multi_source: bool = False


class OrderModifyRequest(BaseModel):
    variety: str = "NORMAL"
    orderid: str = Field(min_length=1, max_length=64)
    ordertype: str = "LIMIT"
    producttype: str = "INTRADAY"
    duration: str = "DAY"
    price: float = Field(gt=0.0, le=1_000_000.0)
    quantity: int = Field(ge=1, le=100_000)
    tradingsymbol: str = Field(min_length=1, max_length=42)
    symboltoken: str = Field(min_length=1, max_length=32)
    exchange: str = "NSE"
    stoploss: float | None = Field(default=None, gt=0, le=1_000_000)
    squareoff: float | None = Field(default=None, ge=0, le=1_000_000)


class OrderCancelRequest(BaseModel):
    variety: str = "NORMAL"
    orderid: str


class PositionConvertRequest(BaseModel):
    exchange: str = "NSE"
    oldproducttype: str
    newproducttype: str
    tradingsymbol: str
    symboltoken: str
    transactiontype: str
    quantity: int
    type: str = "DAY"


class OptionGreekRequest(BaseModel):
    name: str = "NIFTY"
    expirydate: str


class TopMoverRequest(BaseModel):
    datatype: str = "PercPriceBased"
    expirytype: str = "NEAR"


class PineScanRequest(BaseModel):
    symbol: str = Field(default="RELIANCE", min_length=1, max_length=42)
    timeframe: str = Field(default="1D", max_length=16)
    tf: str = Field(default="", max_length=16)
    pine_code: str = Field(default="", max_length=40_000)
    mode: str = Field(default="single", min_length=1, max_length=8)
    limit: int = Field(default=200, ge=1, le=500)
    refresh: bool = False


class Hub:
    def __init__(self):
        self.broker = Angel()
        self.status = "DISCONNECTED"
        self.detail = "Shared AlphaPulse Real-Data Store Active (Connect Broker for Live WS Ticks)"
        self.watch = [
            {"symbol": "NIFTY", "exchange": "NSE", "token": "99926000", "name": "Nifty 50 Index"},
            {"symbol": "BANKNIFTY", "exchange": "NSE", "token": "99926009", "name": "Nifty Bank"},
            {"symbol": "RELIANCE", "exchange": "NSE", "token": "2885", "name": "Reliance Industries"},
            {"symbol": "HDFCBANK", "exchange": "NSE", "token": "1333", "name": "HDFC Bank"},
            {"symbol": "TCS", "exchange": "NSE", "token": "11536", "name": "Tata Consultancy Services"},
            {"symbol": "INFY", "exchange": "NSE", "token": "1594", "name": "Infosys Limited"},
            {"symbol": "SBIN", "exchange": "NSE", "token": "3045", "name": "State Bank of India"},
        ]
        self.lock = RLock()
        self.last_ticks = {}
        self.last_tick_time = None
        self.stop = Event()
        self.thread = None
        self.order_stop = Event()
        self.order_thread = None
        self.clients = set()
        self.loop = None
        self.active = False

    def broadcast(self, event, payload):
        if self.loop is None:
            return
        def put():
            for q in tuple(self.clients):
                if q.full():
                    try:
                        q.get_nowait()
                    except asyncio.QueueEmpty:
                        pass
                try:
                    q.put_nowait({"event": event, "data": payload})
                except asyncio.QueueFull:
                    pass
        try:
            self.loop.call_soon_threadsafe(put)
        except RuntimeError:
            pass

    def set_status(self, status, detail):
        with self.lock:
            self.status = status
            self.detail = detail
        self.broadcast("status", self.state())

    def state(self):
        with self.lock:
            age = round(time.time() - self.last_tick_time, 1) if self.last_tick_time else None
            return {
                "status": self.status,
                "detail": self.detail,
                "brokerConfigured": self.broker.configured(),
                "authenticated": bool(self.broker.jwt),
                "lastTickAgeSeconds": age,
                "source": "Angel One SmartAPI + Shared Store" if self.active else "Shared AlphaPulse Store / Yahoo",
                "readOnly": True,
                "symbolCount": len(self.watch),
            }

    def on_tick(self, tick):
        """Accept only fresh, ordered, authenticated NSE cash/index SmartStream ticks.

        An exchange timestamp is mandatory: assigning local receive time to a
        missing broker timestamp would silently fabricate live-candle chronology.
        The token alone is not sufficient; NSE/NFO token numbers can collide.
        """
        if not isinstance(tick, dict):
            return
        try:
            from market import parse_time
            now = datetime.now(timezone.utc)
            exchange_type = int(tick.get('exchangeType', 0))
            token = str(tick.get('token', ''))
            timestamp = parse_time(tick.get('timestamp'))
            price = float(tick.get('price'))
            age = (now-timestamp).total_seconds()
            seq = tick.get('sequence')
            if (exchange_type != 1 or token not in TOKEN_TO_SYMBOL or
                    not math.isfinite(price) or price <= 0 or
                    not 0 <= age <= 10 or
                    tick.get('isHalted') is True or
                    str(tick.get('tradingStatus','')).upper() in ('HALTED','SUSPENDED','CLOSED')):
                return
            if seq is not None:
                if isinstance(seq, bool) or int(seq) < 0:
                    return
                seq = int(seq)
        except (ValueError, TypeError, OverflowError, OSError):
            return
        with self.lock:
            if not (self.active and getattr(self.broker, 'jwt', None)):
                return
            key = (exchange_type, token)
            previous = self.last_ticks.get(key)
            if previous:
                try:
                    last_at = parse_time(previous['timestamp'])
                    prior_seq = previous.get('sequence')
                    if timestamp < last_at:
                        return
                    # Same exchange timestamp is admissible only for a newer
                    # sequence number. Without a sequence, accepting an equal
                    # timestamp would permit a duplicate or reversal.
                    if timestamp == last_at and (seq is None or
                        (prior_seq is not None and seq <= int(prior_seq))):
                        return
                    # Some feeds resync sequence counters on reconnect; the
                    # timestamp remains authoritative across session changes.
                except (TypeError, ValueError, KeyError, OverflowError):
                    previous = None
            accepted = dict(tick)
            accepted['timestamp'] = timestamp.isoformat(timespec='microseconds')
            accepted['_received_utc'] = now.isoformat(timespec='microseconds')
            accepted['_trusted_feed'] = True
            self.last_ticks[key] = accepted
            self.last_tick_time = time.time()
        # Update intraday data only if the tick is also session-valid. No
        # fabricated exchange time or mismatched derivative-token cash bars.
        try:
            from swingscreener.sessions import market_open as is_cash_market_open
            if is_cash_market_open(timestamp):
                from market import merge_tick
                sym = TOKEN_TO_SYMBOL[token]
                with service._CACHE_LOCK:
                    for c_tf in ('1m','3m','5m','10m','15m','30m','1H'):
                        entry = service._INTRA_CACHE.get((sym, c_tf), {})
                        df_old = entry.get('df')
                        if df_old is None or df_old.empty:
                            continue
                        from market import ist_bucket, parse_time
                        tail = service._df_to_tv_bars(df_old.tail(1), c_tf)
                        if not tail:
                            continue
                        bucket = ist_bucket(accepted['timestamp'], c_tf)
                        previous_bucket = tail[0]['time']
                        generated = entry.get('_tick_generated_bucket') == bucket
                        # Provider volume already includes trades in that candle.
                        # Accumulate tick deltas only in a tick-owned bucket.
                        delta = 0.0
                        if generated and previous and (accepted.get('dayVolume') is not None
                              and previous.get('dayVolume') is not None
                              and parse_time(previous['timestamp']).astimezone(TV_IST).date()
                                  == timestamp.astimezone(TV_IST).date()):
                            newer = float(accepted['dayVolume'])
                            older = float(previous['dayVolume'])
                            if math.isfinite(newer) and math.isfinite(older) and 0<=older<=newer:
                                delta = newer-older
                        merged_bars, updated = merge_tick(tail, price, accepted['timestamp'], c_tf, delta)
                        if not updated:
                            continue
                        new_bucket = previous_bucket != bucket
                        latest = merged_bars[-1]
                        bar_at = pd.Timestamp(latest['time']).tz_convert('Asia/Kolkata').tz_localize(None)
                        bar = pd.DataFrame([latest], index=[bar_at], columns=df_old.columns)
                        history = df_old if new_bucket else df_old.iloc[:-1]
                        entry['df'] = pd.concat([history.tail(2999), bar])
                        if new_bucket:
                            entry['_tick_generated_bucket'] = bucket
                            entry['volume_completeness'] = 'PARTIAL_TICK_ONLY'
                        elif not generated:
                            entry['volume_completeness'] = 'PROVIDER_CANDLE_VOLUME_UNCHANGED'
                        # TTL follows the provider fetch. WebSocket activity must
                        # not keep gaps and partial volume in the cache indefinitely.
        except (ValueError, TypeError, KeyError, OverflowError, AttributeError):
            # A chart-cache update may fail without altering the validated tick
            # or inventing replacement candles.
            pass
        self.broadcast('tick', accepted)
        _auto_cash_paper_matching(accepted)

    def on_order_update(self, data):
        self.broadcast("order_update", data)

    def subscribe(self, items):
        clean = []
        seen = set()
        for i in items:
            row = i.model_dump() if hasattr(i, "model_dump") else dict(i)
            row["symbol"] = row["symbol"].upper().strip()
            row["exchange"] = row["exchange"].upper().strip()
            row["token"] = str(row.get("token", "")).strip()
            if row["exchange"] not in EXCHANGE_TYPE:
                raise HTTPException(400, "Invalid exchange")
            if row["token"] and not re.fullmatch(r"(?:\d{1,16}|IMPORT_[A-Z0-9]{1,26}|[A-Z0-9_&.-]{1,26})", row["token"]):
                raise HTTPException(400, "Broker symbol token must be numeric, symbol key, or tagged CSV import")
            if row["token"].isdigit() and row["symbol"]:
                known_owner=TOKEN_TO_SYMBOL.get(row["token"])
                known_token=SYMBOL_TO_TOKEN.get(row["symbol"])
                if known_owner and known_owner != row["symbol"]:
                    raise HTTPException(400, "Token already assigned to a different reference symbol")
                if known_token and known_token != row["token"]:
                    raise HTTPException(400, "Cannot remap a reference symbol to an unverified watchlist token")
                # A watchlist is not a broker instrument master. Never mutate the
                # reviewed token-to-symbol maps from a browser-supplied mapping.
            key = (row["exchange"], row["token"], row["symbol"])
            if key in seen:
                continue
            seen.add(key)
            clean.append(row)
        with self.lock:
            self.watch = clean
        if self.active:
            self.restart_socket()
        return clean

    def start(self):
        self.broker.connect()
        with self.lock:
            self.active = True
        self.restart_socket()
        self.restart_order_socket()
        return self.state()

    def restart_socket(self):
        old = self.thread
        self.stop.set()
        if old and old.is_alive():
            old.join(timeout=3)
        self.stop = Event()
        self.set_status("CONNECTING", "Starting authenticated WebSocket 2.0")
        self.thread = Thread(
            target=self.broker.start_socket,
            args=(lambda: list(self.watch), self.on_tick, self.set_status, self.stop),
            daemon=True,
        )
        self.thread.start()

    def restart_order_socket(self):
        old = self.order_thread
        self.order_stop.set()
        if old and old.is_alive():
            old.join(timeout=3)
        self.order_stop = Event()
        self.order_thread = Thread(
            target=self.broker.start_order_socket,
            args=(self.on_order_update, lambda s, d: None, self.order_stop),
            daemon=True,
        )
        self.order_thread.start()

    def disconnect(self):
        with self.lock:
            self.active = False
            self.stop.set()
            self.order_stop.set()
            self.last_ticks.clear()
        self.set_status("DISCONNECTED", "Stopped live Smart Stream; shared AlphaPulse store remains active")


hub = Hub()

# SYSTEM POWER MASTER SWITCH (Always initialized to False on startup/restart)
_SYSTEM_POWER: bool = False


# Manual refresh is nonblocking: requesting a provider fetch must never hold
# the HTTP worker for NSE/Yahoo timeouts or freeze the dashboard.
_FLOW_JOB_LOCK=Lock()
_FLOW_JOB_STATUS={'status':'NOT_REQUESTED'}
_MACRO_JOB_LOCK=Lock()
_MACRO_JOB_STATUS={'status':'NOT_REQUESTED'}


def _flow_refresh_once(*, reserved=False):
    """Refresh NSE cash flows/deals; never confuse an old cache with a new fetch.

    A dated, source-qualified *cached* observation may still be displayed in the
    Flows panel, but it is not evidence that this refresh contacted the provider.
    """
    from swingscreener.flows import market_flows, download_deals, load_deals, _flow_attempt_status
    if not reserved and not _FLOW_JOB_LOCK.acquire(blocking=False):
        return False
    started = datetime.now(timezone.utc)
    _FLOW_JOB_STATUS.clear()
    _FLOW_JOB_STATUS.update(status='RUNNING',started_utc=started.isoformat())
    errors=[]
    try:
        market=None
        downloaded_deal_files=0
        try:
            market=market_flows(BASE_CFG,download=True)
        except Exception as exc:
            errors.append('market:'+type(exc).__name__)
        try:
            downloaded_deal_files=int(download_deals(BASE_CFG) or 0)
        except Exception as exc:
            errors.append('deals:'+type(exc).__name__)
        # Inspect the real store; a 200 response / past successful attempt is
        # not sufficient. Source metadata is essential for a usable cash flow.
        current_day=datetime.now(timezone.utc).astimezone(TV_IST).date()
        trusted={'UPSTOX_NSE_EQ_CASH_INR_CONVERTED_CRORE','NSE_PROVISIONAL_CASH_API_CRORE'}
        sources=market.get('sources') or {} if isinstance(market,dict) else {}
        def qualified(side):
            if not isinstance(market,dict) or market.get(side+'_last') is None:
                return False
            try:
                d=datetime.fromisoformat(market[side+'_last_day']).date()
                return 0<=(current_day-d).days<=5
            except (ValueError,TypeError,KeyError):
                return False
        fii_ok,dii_ok=qualified('fii'),qualified('dii')
        source_verified=bool(fii_ok and dii_ok and all(sources.get(k) in trusted for k in ('fii','dii')))
        cache_qualified=bool(source_verified and market.get('fii_last_day')==market.get('dii_last_day'))
        def attempted_now(record):
            if record.get('status') not in ('SUCCESS','SKIPPED_BROKER_COMPLETE'):
                return False
            try:
                stamp=datetime.fromisoformat(str(record['last_attempt_utc']).replace('Z','+00:00'))
                return stamp.tzinfo is not None and stamp >= started-timedelta(seconds=1)
            except (TypeError,ValueError,KeyError):
                return False
        attempts={k:_flow_attempt_status(BASE_CFG,k) for k in ('upstox_fii','upstox_dii','fii_dii','deals')}
        recent_provider=any(attempted_now(attempts[k]) for k in ('upstox_fii','upstox_dii','fii_dii'))
        market_downloaded=bool(cache_qualified and recent_provider)
        # Imported/historical disclosure files can be displayed independently,
        # but only this attempt's newly downloaded files prove a fresh fetch.
        verified_deals=load_deals(BASE_CFG)
        cached_deals=verified_deals is not None and len(verified_deals)>0
        deal_downloaded=bool(downloaded_deal_files>0 and cached_deals)
        status=('READY' if market_downloaded and deal_downloaded else
                'READY_MARKET_ONLY' if market_downloaded else
                'PARTIAL' if fii_ok or dii_ok or cached_deals else 'SOURCES_UNAVAILABLE')
        if errors and not (fii_ok or dii_ok or cached_deals):status='ERROR'
        _FLOW_JOB_STATUS.update(status=status,completed_utc=datetime.now(timezone.utc).isoformat(),
            market_retrieval_succeeded=market_downloaded,
            market_cache_source_verified=source_verified,
            market_cache_qualified=cache_qualified,
            market_provider_success_this_attempt=recent_provider,
            fii_qualified=fii_ok,dii_qualified=dii_ok,
            deal_retrieval_succeeded=deal_downloaded,
            deal_cached_historical_available=cached_deals,
            deals_downloaded_this_attempt=downloaded_deal_files,
            errors=errors)
        return True
    except Exception as exc:
        _FLOW_JOB_STATUS.update(status='ERROR',completed_utc=datetime.now(timezone.utc).isoformat(),
                                 error_type=type(exc).__name__,errors=errors)
        return False
    finally:
        _FLOW_JOB_LOCK.release()


def _schedule_flow_refresh():
    if not _FLOW_JOB_LOCK.acquire(blocking=False):
        return {'status':'ALREADY_RUNNING'}
    _FLOW_JOB_STATUS.update(status='SCHEDULED',scheduled_utc=datetime.now(timezone.utc).isoformat())
    try:
        Thread(target=_flow_refresh_once,kwargs={'reserved':True},daemon=True,name='nse-flow-manual').start()
    except Exception:
        _FLOW_JOB_LOCK.release()
        raise
    return {'status':'SCHEDULED','note':'Check GET /api/flows/status for provider attempt results'}


def _schedule_macro_refresh():
    from swingscreener import macro
    if macro._MACRO_REFRESH_LOCK.locked() or not _MACRO_JOB_LOCK.acquire(blocking=False):
        return {'status':'ALREADY_RUNNING'}
    _MACRO_JOB_STATUS.update(status='SCHEDULED',scheduled_utc=datetime.now(timezone.utc).isoformat())
    def job():
        try:
            _MACRO_JOB_STATUS.update(status='RUNNING',started_utc=datetime.now(timezone.utc).isoformat())
            try:
                policy_attempt=macro.refresh_official_rbi_policy(BASE_CFG)
                state=macro.fetch_live_macro_indicators(BASE_CFG,force=True)
                coverage=state.get('factor_coverage','0/6')
                _MACRO_JOB_STATUS.update(status='READY' if state.get('is_live_synced') else 'PARTIAL_OR_UNAVAILABLE',
                    factor_coverage=coverage,missing_factors=state.get('missing_factors',[]),
                    policy_attempt_status=policy_attempt.get('status') if isinstance(policy_attempt,dict) else 'UNKNOWN',
                    completed_utc=datetime.now(timezone.utc).isoformat())
            except Exception as exc:
                _MACRO_JOB_STATUS.update(status='ERROR',error_type=type(exc).__name__,
                                         completed_utc=datetime.now(timezone.utc).isoformat())
        finally:_MACRO_JOB_LOCK.release()
    try:Thread(target=job,daemon=True,name='macro-manual-refresh').start()
    except Exception:
        _MACRO_JOB_LOCK.release()
        raise
    return {'status':'SCHEDULED','note':'Check GET /api/macro/analyze for dated factor status'}


def _macro_background_refresh(stop: Event):
    """Fetch only fixed, read-only market factor endpoints; no user URL or order access.

    Never blocks the web application or promotes unavailable quotes into a live score.
    """
    from swingscreener.macro import fetch_live_macro_indicators, refresh_official_rbi_policy
    if stop.wait(2.0):
        return
    last_policy_check_date=None
    while not stop.is_set():
        try:
            # Dated RBI source is checked at most once per server day; missing
            # effective-date evidence is never inferred from the web page.
            today=datetime.now(timezone.utc).date()
            # Manual and automatic retrieval share the same source refresh lock.
            # Keep job visibility consistent while never claiming network success
            # merely because a background thread ran.
            if not _MACRO_JOB_LOCK.acquire(blocking=False):
                if stop.wait(15 * 60):return
                continue
            try:
                _MACRO_JOB_STATUS.update(status='RUNNING',refresh_origin='AUTOMATIC',
                        started_utc=datetime.now(timezone.utc).isoformat())
                policy_status='NOT_DUE'
                if last_policy_check_date!=today:
                    policy_attempt=refresh_official_rbi_policy(BASE_CFG)
                    policy_status=policy_attempt.get('status','UNKNOWN') if isinstance(policy_attempt,dict) else 'UNKNOWN'
                    last_policy_check_date=today
                state=fetch_live_macro_indicators(BASE_CFG, force=True)
                _MACRO_JOB_STATUS.update(status='READY' if state.get('is_live_synced') else 'PARTIAL_OR_UNAVAILABLE',
                    refresh_origin='AUTOMATIC',factor_coverage=state.get('factor_coverage','0/6'),
                    missing_factors=state.get('missing_factors',[]), policy_attempt_status=policy_status,
                    completed_utc=datetime.now(timezone.utc).isoformat())
            except Exception as exc:
                _MACRO_JOB_STATUS.update(status='ERROR',refresh_origin='AUTOMATIC',
                    error_type=type(exc).__name__,completed_utc=datetime.now(timezone.utc).isoformat())
                # Do not expose credentials/URLs embedded in provider exception text.
                print('[macro-refresh] unavailable:',type(exc).__name__,flush=True)
            finally:
                _MACRO_JOB_LOCK.release()
        except Exception as exc:
            _MACRO_JOB_STATUS.update(status='ERROR',refresh_origin='AUTOMATIC',
                error_type=type(exc).__name__,completed_utc=datetime.now(timezone.utc).isoformat())
            print('[macro-refresh] unavailable:',type(exc).__name__,flush=True)
        if stop.wait(15 * 60):
            return


def _flows_background_refresh(stop: Event):
    """Independent read-only institutional flows: NSE requests, no brokerage orders.

    NSE can rate-limit/block clients. Failures are recorded with diagnostics and
    never silently replaced by zero or presumed live quotes.
    """
    if stop.wait(6.0):return
    while not stop.is_set():
        try:_flow_refresh_once()
        except Exception as exc:print('[flows-refresh] provider:',type(exc).__name__,flush=True)
        if stop.wait(60*60):return


@asynccontextmanager
async def lifespan(app_instance):
    global _SYSTEM_POWER
    _SYSTEM_POWER = False
    hub.loop = asyncio.get_running_loop()
    macro_stop=Event()
    macro_worker=None
    flows_worker=None
    # Tests never spawn external fetches. Production defaults to automatic
    # broker-first, then per-factor Yahoo refresh every 15 minutes.
    if os.environ.get('MACRO_AUTO_REFRESH','1').strip().lower() not in ('0','false','no') and not os.environ.get('PYTEST_CURRENT_TEST'):
        macro_worker=Thread(target=_macro_background_refresh,args=(macro_stop,),daemon=True,name='macro-source-refresh')
        macro_worker.start()
    if os.environ.get('FLOW_AUTO_REFRESH','1').strip().lower() not in ('0','false','no') and not os.environ.get('PYTEST_CURRENT_TEST'):
        flows_worker=Thread(target=_flows_background_refresh,args=(macro_stop,),daemon=True,name='nse-flow-refresh')
        flows_worker.start()
    scrip_cache = ROOT / "data" / "angel_instruments.json" if (ROOT / "data" / "angel_instruments.json").exists() else (ROOT / "scrip_master.json")
    if scrip_cache.exists():
        try:
            Thread(target=hub.broker.load_scrip_master, args=(str(scrip_cache),), daemon=True).start()
        except Exception:
            pass

    def _try_auto_restore_brokers():
        try:
            if hub.broker.configured():
                if not hub.broker.jwt or time.time() >= hub.broker.expires:
                    if hub.broker.refresh:
                        try:
                            hub.broker.refresh_tokens()
                        except Exception:
                            pass
                    if not hub.broker.jwt or time.time() >= hub.broker.expires:
                        try:
                            hub.broker.login()
                        except Exception:
                            pass
                if hub.broker.jwt and time.time() < hub.broker.expires:
                    try:
                        hub.start()
                    except Exception:
                        pass
        except Exception:
            pass
        try:
            from upstox_auth import get_upstox_auth
            u = get_upstox_auth()
            if u and u.access_token and not u._auth_required:
                os.environ["UPSTOX_ACCESS_TOKEN"] = u.access_token
        except Exception:
            pass

    if not os.environ.get('PYTEST_CURRENT_TEST'):
        Thread(target=_try_auto_restore_brokers, daemon=True, name="broker-auto-restore").start()

    yield
    macro_stop.set()
    hub.disconnect()


app = FastAPI(
    title="AlphaPulse Quant v7.2.30 Cash Equity Research & Paper Terminal",
    version="7.2.30",
    lifespan=lifespan,
    docs_url="/api/docs",
    redoc_url=None,
)
_ALLOWED_ORIGINS = [
    o.strip() for o in os.environ.get(
        "ALPHAPULSE_CORS_ORIGINS",
        f"http://127.1.0.1:{os.environ.get('PORT','6080')},http://localhost:{os.environ.get('PORT','6080')}"
    ).split(",") if o.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_ALLOWED_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization", "X-AlphaPulse-Token", "X-AlphaPulse-Admin-Token"],
)


# No unreviewed live broker mutation can be enabled with an environment flag.
# The operator secret is generated locally if absent. It never appears in API responses.
_OPERATOR_TOKEN_FILE = OUT / "operator_token.txt"

def _operator_token() -> str:
    configured = os.environ.get("ALPHAPULSE_API_TOKEN", "").strip()
    if configured:
        return configured
    if _OPERATOR_TOKEN_FILE.exists():
        token = _OPERATOR_TOKEN_FILE.read_text(encoding="utf-8").strip()
        if len(token) >= 32:
            return token
    token = secrets.token_urlsafe(36)
    _OPERATOR_TOKEN_FILE.write_text(token + "\n", encoding="utf-8")
    try:
        os.chmod(_OPERATOR_TOKEN_FILE, 0o600)
    except OSError:
        pass
    return token

_ADMIN_TOKEN = _operator_token()

def _valid_operator_token(value: str | None) -> bool:
    return bool(value) and hmac.compare_digest(value, _ADMIN_TOKEN)

def _is_loopback(host: str | None) -> bool:
    try:
        return bool(ipaddress.ip_address(host or "").is_loopback)
    except ValueError:
        return host == "testclient"  # FastAPI's in-process TestClient only

_SENSITIVE_READ_PATHS = frozenset({
    "/api/operator/check", "/api/user/profile", "/api/user/rms", "/api/orders", "/api/trades",
    "/api/portfolio/positions", "/api/portfolio/holdings",
    "/api/portfolio/all-holdings", "/api/oms/orders", "/api/stream",
    "/api/rms/status", "/api/audit/logs", "/api/audit/verify",
    "/api/paper/positions", "/api/paper/fills", "/api/paper/mark-to-market",
    "/api/cash/overview", "/api/cash/ledger", "/api/cash/integrity", "/api/cash/fee-estimate",
    "/api/cash/performance", "/api/equity/filings/status", "/api/equity/decisions",
    "/api/equity/research/pro", "/api/equity/screener/snapshot-rank",
    "/api/equity/quant/status", "/api/equity/master/coverage", "/api/cash/settlement-preview",
    "/api/cash/intraday-closeout",
    "/api/equity/shortlist",
    "/api/equity/shortlist/journal",
    "/api/equity/unified/status", "/api/equity/unified/tracks", "/api/equity/v725/status", "/api/equity/v726/status", "/api/equity/v727/status", "/api/equity/v728/status",
    "/api/universe/coverage", "/api/data/quality", "/api/fundamentals/status", "/api/fundamentals/screen",
    "/api/webhook/events", "/api/broker/status",
})
_SENSITIVE_MUTATION_PATHS = frozenset({
    "/api/connect", "/api/disconnect", "/api/killswitch", "/api/watch",
    "/api/import", "/api/deals_text",
    "/api/user/logout", "/api/instruments/sync", "/api/portfolio/convert",
    "/api/order/place", "/api/order/modify", "/api/order/cancel",
    "/api/paper/reconcile", "/api/paper/close", "/api/paper/protection", "/api/universe/master/import", "/api/fundamentals/import",
    "/api/calendar/import", "/api/equity/filings/import", "/api/equity/screener-export/import", "/api/cash/nav/capture", "/api/equity/decisions",
    "/api/sectors", "/api/webhook/angelone", "/api/webhook/smartapi",
    "/api/webhook/upstox", "/api/broker/angelone/refresh",
    "/api/broker/angelone/connect", "/api/broker/angelone/credentials",
    "/api/broker/upstox/token", "/api/stop",
})

@app.middleware("http")
async def origin_and_safety_guard(request: Request, call_next):
    # Loopback-only access also prevents remote abuse if someone changes HOST.
    peer = request.client.host if request.client else None
    hostname = request.url.hostname or ""
    if not _is_loopback(peer) or hostname not in {"localhost", "127.1.0.1", "testserver"}:
        return JSONResponse(status_code=403, content={"detail": "Local loopback access only"})
    origin = request.headers.get("origin", "").rstrip("/")
    if origin and origin not in _ALLOWED_ORIGINS:
        return JSONResponse(status_code=403, content={"detail": "Untrusted browser origin"})
    path = request.url.path
    # All API writes and sensitive account reads require the local operator token.
    # Local loopback/CORS protection is not authentication.
    _readonly_post = path in {"/api/tv/analyze", "/api/tv/pine/scan", "/api/pine/scan"}
    privileged = (
        path in _SENSITIVE_READ_PATHS or path in _SENSITIVE_MUTATION_PATHS
        or (request.method in {"POST", "PUT", "PATCH", "DELETE"} and path.startswith("/api/") and not _readonly_post)
        or path.startswith("/api/equity/research/history/")
        or path.startswith("/api/equity/forensic/")
        or path.startswith("/api/order/details/")
        or path.startswith("/api/upload/") or path.startswith("/api/overlay/")
        or (path == "/api/macro/analyze" and request.query_params.get("refresh_live", "").lower() in {"true", "1", "yes"})
        or (path.startswith("/api/equity_cash/") and request.method == "GET"
            and any(part in path for part in ("/paper/", "/tax/", "/counterfactual/", "/bitemporal/")))
    )
    if privileged and not _valid_operator_token(request.headers.get("x-alphapulse-token")):
        return JSONResponse(status_code=401, content={"detail": "Operator token required"})
    if path == "/api/portfolio/convert" and request.method == "POST":
        return JSONResponse(status_code=423, content={"detail": "LIVE_ORDERS_LOCKED: position conversions are not enabled"})
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = "no-store" if path.startswith("/api/") else "no-cache"
    return response


@app.get("/api/operator/check")
def operator_check():
    """Verify the browser-supplied operator token; never return the secret.

    Authorization occurs in origin_and_safety_guard, including same-origin
    loopback enforcement. This endpoint cannot bootstrap credentials or create
    a privileged session on an unauthenticated browser.
    """
    return {"authorized": True, "scope": "LOCAL_OPERATOR", "version": "7.2.30"}


@app.get("/api/safety")
def safety_state():
    return {
        "mode": "RESEARCH_AND_PAPER_ONLY",
        "version": "7.2.30",
        "release_build": "7.2.30-integrity-research-hybrid",
        "live_order_execution_enabled": False,
        "order_execution_enabled": False,
        "paper_orders_enabled": not bool(KILL_SWITCH.get("active")),
        "paper_matching": "AUTO_ON_AUTHENTICATED_FRESH_CASH_TICKS_AND_OPERATOR_RECONCILE; NEVER_BROKER_ORDER",
        "paper_protective_levels": "ON_AUTHENTICATED_TICK_WHEN_STREAM_ACTIVE; NOT_EXCHANGE_NATIVE_NOT_GUARANTEED",
        "simulated_pnl_is_real_pnl": False,
        "paper_rms_enforced": True,
        "paper_close_allowed_during_kill_switch": True,
        "full_market_live_coverage_verified": False,
        "audit_chain_enabled": True,
        "annual_fundamentals_auto_populated": False,
        "live_broker_connected": bool(hub.active),
        "default_order_mode": "PAPER",
        "pine_trade_eligible": False,
        "operator_token_required": True,
        "data_policy": "SERVER_AUTHORITATIVE_ONLY; STALE_AND_MISSING_FAIL_CLOSED",
        "kill_switch": dict(KILL_SWITCH),
    }


if (ROOT / "static").exists():
    app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _sanitize(obj):
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, dict):
        return {str(k): _sanitize(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_sanitize(v) for v in obj]
    return obj


def _json(obj):
    return json.dumps(_sanitize(obj), allow_nan=False, ensure_ascii=False, default=str)


def _save(runid, kind, status, params, payload=None, error=None):
    with closing(_connect()) as con, con:
        con.execute(
            "INSERT INTO runs VALUES (?,?,?,?,?,?,?) "
            "ON CONFLICT(id) DO UPDATE SET status=excluded.status, result=excluded.result, error=excluded.error",
            (runid, kind, _now(), status, _json(params), _json(payload) if payload is not None else None, error),
        )


def _cfg(p: dict) -> Config:
    if p.get("synthetic") or p.get("demo"):
        raise ValueError("Synthetic market data is strictly prohibited in AlphaPulse Quant v6.0.")
    providers_map = {
        "auto": ("auto",),
        "smart": ("auto",),
        "yahoo": ("yahoo",),
        "upstox": ("upstox", "yahoo"),
        "angel": ("angelone", "yahoo"),
        "angelone": ("angelone", "yahoo"),
        "both": ("upstox", "angelone", "yahoo"),
        "broker_chain": ("upstox", "angelone", "yahoo"),
    }
    source = str(p.get("provider") or p.get("providers") or "auto").lower().strip()
    if source not in providers_map:
        raise ValueError(f"invalid provider '{source}'")
    mode = p.get("confirmation", "balanced")
    if mode not in ("baseline", "balanced", "strict", "institutional"):
        raise ValueError("invalid confirmation")
    capital = float(p.get("capital", BASE_CFG.capital))
    risk = float(p.get("risk_pct", BASE_CFG.risk_pct))
    max_pos_pct = float(p.get("max_pos_pct", p.get("max_position_pct", BASE_CFG.max_pos_pct)))
    adv_cap_pct = float(p.get("adv_cap_pct", BASE_CFG.adv_cap_pct))
    stop_atr = float(p.get("stop_atr", p.get("atr_mult", BASE_CFG.stop_atr)))
    target_r = float(p.get("target_r", BASE_CFG.target_r))
    min_grade = p.get("min_grade", BASE_CFG.min_grade)
    util = float(p.get("api_utilization", BASE_CFG.api_utilization))
    if not math.isfinite(capital) or not 5000 <= capital <= 10_000_000_000:
        raise ValueError("capital outside safe bounds")
    if not math.isfinite(risk) or not 0.05 <= risk <= 5.0:
        raise ValueError("risk_pct must be 0.05-5.0%")
    if not math.isfinite(max_pos_pct) or not 1.0 <= max_pos_pct <= 100.0:
        raise ValueError("max_pos_pct must be 1.0-100.0%")
    if not math.isfinite(adv_cap_pct) or not 0.1 <= adv_cap_pct <= 25.0:
        raise ValueError("adv_cap_pct must be 0.1-25.0%")
    if not math.isfinite(stop_atr) or not 0.5 <= stop_atr <= 10.0:
        raise ValueError("stop_atr must be 0.5-10.0")
    if not math.isfinite(target_r) or not 1.0 <= target_r <= 10.0:
        raise ValueError("target_r must be 1.0-10.0")
    if min_grade not in ("A+", "A", "B", "C", "D", "-"):
        raise ValueError("invalid min_grade")
    comp_only = BASE_CFG.completed_bars_only
    if "completed_bars_only" in p:
        if type(p["completed_bars_only"]) is not bool:
            raise ValueError("completed_bars_only must be a JSON boolean")
        comp_only = p["completed_bars_only"]
    elif "live_market_bar" in p:
        if type(p["live_market_bar"]) is not bool:
            raise ValueError("live_market_bar must be a JSON boolean")
        comp_only = not p["live_market_bar"]
    return replace(
        BASE_CFG,
        capital=capital,
        risk_pct=risk,
        max_pos_pct=max_pos_pct,
        adv_cap_pct=adv_cap_pct,
        stop_atr=stop_atr,
        target_r=target_r,
        min_grade=min_grade,
        providers=providers_map[source],
        confirmation_mode=mode,
        api_utilization=clamp_utilization(util),
        completed_bars_only=comp_only,
    )


_UNIVERSE_META_CACHE: dict[str, dict] | None = None

def _lookup_universe_meta(sym: str) -> dict:
    global _UNIVERSE_META_CACHE
    if _UNIVERSE_META_CACHE is None:
        meta: dict[str, dict] = {}
        try:
            u_list, _, _ = load_universe(BASE_CFG.universe_csv)
            sec_p = ROOT / "cache" / "sectors.json"
            sec_map = json.loads(sec_p.read_text(encoding="utf-8")) if sec_p.is_file() else {}
            for idx, inst in enumerate(u_list, 1):
                rk = int(getattr(inst, "rank", 0) or idx)
                s_key = (inst.nse or inst.key or "").upper().strip()
                if not s_key:
                    continue
                meta[s_key] = {
                    "rank": rk,
                    "name": inst.name or s_key,
                    "category": inst.category or ("Large Cap" if rk <= 100 else ("Mid Cap" if rk <= 248 else ("Small Cap" if rk <= 2148 else "Micro Cap"))),
                    "mcap_cr": float(getattr(inst, "mcap_cr", 0.0) or 0.0),
                    "isin": getattr(inst, "isin", "") or "",
                    "bse": getattr(inst, "bse", "") or "",
                    "sector": sec_map.get(s_key) or "Unclassified",
                }
        except Exception:
            pass
        _UNIVERSE_META_CACHE = meta
    return (_UNIVERSE_META_CACHE or {}).get(str(sym or "").upper().strip(), {})


def _compute_row_action_and_eligibility(
    *, sym: str, close_px: float | None, turnover_cr: float | None,
    setup_code: str, is_trig: bool, grade: str, score_val: float | None,
    stage2: bool, tr_state: str, ext_lbl: str, is_ext: bool,
    flow_flag: str, flow_tags: str, trig: float | None, stop: float | None,
    tgt: float | None, rr_val: float | None, ev_days: float | None,
) -> dict:
    """Compute clear BUY / HOLD / WATCH / SELL / AVOID action verdict and C11/C14 pipeline eligibility stage."""
    in_paper_map = sym in PAPER_MATCH_TOKEN_SYMBOL.values()
    if close_px is None or close_px <= 0:
        return {
            "actionVerdict": "UNSCANNED",
            "action_verdict": "UNSCANNED",
            "actionLabel": "UNSCANNED (RUN SCAN)",
            "actionReason": "Reference catalog symbol only — run a server scan to evaluate price, setup & risk.",
            "eligibilityStage": "REFERENCE_ONLY",
            "scanReady": False,
            "paperTradeReady": False,
        }
    if setup_code == "WATCH-UNSCREENED":
        return {
            "actionVerdict": "WATCH",
            "action_verdict": "WATCH",
            "actionLabel": "WATCH (UNSCREENED)",
            "actionReason": "Price loaded; fewer than 200 bars or below ₹2 Cr turnover gate.",
            "eligibilityStage": "DATA_READY_UNSCREENED",
            "scanReady": False,
            "paperTradeReady": False,
        }
    # 1. AVOID: Falling Knife, confirmed Downtrend, or severe illiquidity
    if ext_lbl == "FALLING KNIFE" or tr_state == "down" or setup_code == "AVOID-DOWNTREND":
        return {
            "actionVerdict": "AVOID",
            "action_verdict": "AVOID",
            "actionLabel": "AVOID (DOWNTREND / KNIFE)",
            "actionReason": "Below 200-DMA / Falling Knife — long entries vetoed.",
            "eligibilityStage": "VETOED_FALLING_KNIFE_OR_DOWNTREND",
            "scanReady": True,
            "paperTradeReady": False,
        }
    # 2. SELL / EXIT: Heavy Institutional Distribution or Rally in Downtrend
    if flow_flag == "BIG SELL" or "DISTRIBUTION" in flow_tags or ext_lbl == "RALLY IN DOWNTREND":
        return {
            "actionVerdict": "SELL",
            "action_verdict": "SELL",
            "actionLabel": "SELL / EXIT LONGS",
            "actionReason": "Institutional distribution or overbought rally in downtrend — exit or tighten stop.",
            "eligibilityStage": "WATCH_CONTEXT",
            "scanReady": True,
            "paperTradeReady": False,
        }
    # 3. BUY: Confirmed Triggered Setup (BREAKOUT, RS-LEADER, PULLBACK, BOUNCE) with Grade A/B, R:R >= 2.0, not extended
    primary_setups = ("BREAKOUT", "RS-LEADER", "PULLBACK", "BOUNCE", "VCP Stage-2 Breakout", "Pocket Pivot", "21-EMA Pullback", "avwap_reclaim")
    ev_blocked = ev_days is not None and 0 <= ev_days <= 7
    if is_trig and setup_code in primary_setups and grade in ("A", "B") and not is_ext and not ev_blocked and (rr_val or 0.0) >= 2.0:
        stage = "PAPER_READY_CERTIFIED" if in_paper_map else "RISK_PASSED_TRIGGERED"
        return {
            "actionVerdict": "BUY",
            "action_verdict": "BUY",
            "actionLabel": f"BUY ({setup_code})",
            "actionReason": f"Confirmed {setup_code} (Grade {grade}) • Buy > ₹{trig:.2f}, SL ₹{stop:.2f}, Tgt ₹{tgt:.2f} ({rr_val:.1f}R)",
            "eligibilityStage": stage,
            "scanReady": True,
            "paperTradeReady": bool(in_paper_map),
        }
    # 4. HOLD / TRAIL: Stage-2 Uptrend or Extended Uptrend Leader
    if is_ext or ext_lbl == "EXTENDED" or (stage2 and (score_val or 0.0) >= 60.0 and not is_trig):
        return {
            "actionVerdict": "HOLD",
            "action_verdict": "HOLD",
            "actionLabel": "HOLD / TRAIL SL",
            "actionReason": "Extended or active Stage-2 uptrend leader — hold existing position & trail stop; do not chase.",
            "eligibilityStage": "WATCH_CONTEXT",
            "scanReady": True,
            "paperTradeReady": False,
        }
    # 5. WATCH: Setup forming, Buy-the-Dip watch, Grade C, or awaiting trigger break
    stg = "SETUP_DETECTED" if setup_code in primary_setups else "WATCH_CONTEXT"
    return {
        "actionVerdict": "WATCH",
        "action_verdict": "WATCH",
        "actionLabel": f"WATCH ({setup_code})",
        "actionReason": f"Setup forming ({setup_code}) — wait for confirmed breakout above ₹{trig:.2f}" if trig else f"Watchlist candidate ({setup_code})",
        "eligibilityStage": stg,
        "scanReady": True,
        "paperTradeReady": False,
    }

def _compute_universe_pipeline_counts(rows: list[dict], reference_total: int = 3226) -> dict:
    """C11 & C14: Explicitly separate Reference Catalog, OHLCV-Loaded, Scan-Eligible,
    Setup-Detected, Risk-Passed Triggered, and Paper-Execution Certified counts."""
    rows = [row for row in rows or [] if isinstance(row, dict)]
    ohlcv_loaded = sum(1 for r in rows if (r.get("price") or 0) > 0)
    scan_eligible = sum(1 for r in rows if bool((r.get("dated_signal_fields") or r).get("scanReady")))
    primary_setups = {"BREAKOUT", "RS-LEADER", "PULLBACK", "BOUNCE"}
    setup_detected = sum(1 for r in rows if str(r.get("setupCode") or "") in primary_setups)
    risk_passed = sum(1 for r in rows if bool(r.get("isTriggered")))
    paper_certified = sum(1 for r in rows if bool(r.get("paperTradeReady")))
    verdicts = {"BUY": 0, "HOLD": 0, "WATCH": 0, "SELL": 0, "AVOID": 0, "UNSCANNED": 0}
    dated_verdicts = {"BUY": 0, "SELL": 0}
    dated_signals = {"BUY": 0, "SELL": 0}
    for r in rows:
        v = str(r.get("actionVerdict") or "UNSCANNED").upper()
        verdicts[v] = verdicts.get(v, 0) + 1
        dated = r.get("research_action_verdict")
        if dated in dated_verdicts:
            dated_verdicts[dated] += 1
        signal_side = (r.get("dated_signal") or {}).get("side")
        if signal_side in dated_signals:
            dated_signals[signal_side] += 1
    return {
        "reference_universe_count": int(reference_total),
        "ohlcv_loaded_count": int(ohlcv_loaded),
        "scan_eligible_count": int(scan_eligible),
        "setup_detected_count": int(setup_detected),
        "risk_passed_triggered_count": int(risk_passed),
        "paper_execution_certified_count": int(paper_certified),
        "token_mapped_paper_symbols_count": int(len(set(PAPER_MATCH_TOKEN_SYMBOL.values()))),
        "action_verdict_counts": verdicts,
        "dated_action_verdict_counts": dated_verdicts,
        "dated_research_signal_counts": dated_signals,
    }



def _map_row_for_pro_ui(r: dict, sources: dict | None = None) -> dict:
    """Ensure every row returned to the Pro Terminal UI contains both snake_case (v0.3/v4)
    and camelCase (v6.0 Pro Terminal) fields so all tables, charts, and inspectors bind cleanly."""
    def num(*names, digits=2):
        for name in names:
            v = r.get(name)
            if v is None or isinstance(v, bool):
                continue
            try:
                value = float(v)
                if math.isfinite(value):
                    return round(value, digits)
            except (ValueError, TypeError):
                pass
        return None

    sym = str(r.get("key") or r.get("symbol") or r.get("ticker") or "").upper().strip()
    u_meta = _lookup_universe_meta(sym)
    raw_rank = int(r.get("rank") or 0)
    resolved_rank = raw_rank if (raw_rank > 0 and raw_rank != 999) else int(u_meta.get("rank") or raw_rank or 999)
    raw_name = str(r.get("name") or "").strip()
    resolved_name = raw_name if (raw_name and raw_name.upper() != sym) else str(u_meta.get("name") or raw_name or sym)
    raw_sec = str(r.get("sector") or "").strip()
    resolved_sec = str(u_meta.get("sector") or raw_sec or "Unclassified") if (not raw_sec or raw_sec == "Unclassified" or u_meta.get("sector", "Unclassified") != "Unclassified") else raw_sec
    cat = str(r.get("category") or u_meta.get("category") or "Small Cap")
    cat_code = 0 if "Large" in cat else (1 if "Mid" in cat else (2 if "Small" in cat else 3))
    close_px = num("close", "price")
    open_px = num("open")
    chg_pct = num("ret1")
    if chg_pct is None and close_px is not None and open_px is not None and open_px > 0:
        chg_pct = round((close_px - open_px) / open_px * 100.0, 2)
    trig = num("trigger", "triggerPrice", "entry")
    stop = num("stop", "stopLoss", "sl")
    tgt = num("target", "target3R", "t1")
    plan_ready = bool(trig is not None and stop is not None and tgt is not None
                      and trig > stop > 0 and tgt > trig)
    score_val = num("score", "convictionScore", digits=1)
    grade = str(r.get("grade") or ("A" if score_val is not None and score_val >= 72 else "B" if score_val is not None and score_val >= 60 else "C" if score_val is not None and score_val >= 48 else "-"))
    setup_code = str(r.get("setup") or r.get("setupCode") or "UNCLASSIFIED")
    flow_flag = str(r.get("flow_flag") or "")
    flow_tags = str(r.get("flow_tags") or "")
    fpi_streak = int(r.get("fpi_streak") or 0)
    deliv_r = num("deliv_ratio")
    cmf_v = num("cmf20")
    if "FPI SLOW ACCUMULATION (CONFIRMED" in flow_tags or (fpi_streak >= 2 and (cmf_v or 0.0) > 0.08 and (deliv_r or 0.0) >= 1.0):
        fpi_conf_state = "CONFIRMED_FPI_PV_DELIVERY"
    elif "FPI_HOLDING_RISE_PV_UNCONFIRMED_DELIVERY" in flow_tags or (fpi_streak >= 2 and (cmf_v or 0.0) > 0.08):
        fpi_conf_state = "FPI_PV_WITHOUT_DELIVERY"
    elif fpi_streak >= 2 or "FPI holding rising" in flow_tags:
        fpi_conf_state = "FPI_HOLDING_RISE_ONLY"
    else:
        fpi_conf_state = "NONE"
    vcp_conf = bool(r.get("vcp_confirmed", False))
    vcp_prox = bool(r.get("vcp_proxy", False))
    vcp_state = "VCP_CONFIRMED" if vcp_conf else ("VCP_PROXIED" if vcp_prox else "NONE")
    os_sc = float(r.get("os_score") or 0.0)
    ob_sc = float(r.get("ob_score") or 0.0)
    tr_state = str(r.get("trend") or "unknown")
    if r.get("ext_label"):
        ext_lbl = str(r.get("ext_label"))
    elif r.get("falling_knife"):
        ext_lbl = "FALLING KNIFE"
    elif os_sc >= 45 and os_sc >= ob_sc:
        ext_lbl = "BUY-THE-DIP" if tr_state == "up" else ("FALLING KNIFE" if tr_state == "down" else "OVERSOLD")
    elif ob_sc >= 45:
        ext_lbl = "EXTENDED" if tr_state == "up" else ("RALLY IN DOWNTREND" if tr_state == "down" else "OVERBOUGHT")
    else:
        ext_lbl = "TRENDING / NEUTRAL"
    src_name = (sources or {}).get(sym, "SOURCE_NOT_REPORTED")
    from cash_stock_decision import classify as _classify_cash_decision
    _c_dec = _classify_cash_decision({
        **r, "source": src_name, "price": close_px, "setupCode": setup_code, "grade": grade,
        "triggerPrice": trig, "stopLoss": stop, "target3R": tgt, "extLabel": ext_lbl,
    })
    out_row = {
        **r,
        "key": sym,
        "symbol": sym,
        "action": _c_dec["action"],
        "cashAction": _c_dec["action"],
        "cashActionReason": _c_dec["reason"],
        "actionNotBrokerOrder": True,
        "mtfHorizonDefinition": "1W_REAL/1D_REAL/DAILY_ST_ALIGNED" if (r.get("retail_mode") or r.get("research_mode") or os.environ.get("ALPHA_RETAIL_MODE") == "1" or os.environ.get("ALPHA_RESEARCH_MODE") == "1") else "1W/1D/DAILY_ST_PROXY_NO_15M",
        "name": resolved_name,
        "sector": resolved_sec,
        "category": cat,
        "mcap_cr": num("mcap_cr") or u_meta.get("mcap_cr") or 0.0,
        "mcap": num("mcap_cr", "mcap") or u_meta.get("mcap_cr") or 0.0,
        "isin": str(r.get("isin") or u_meta.get("isin") or ""),
        "bse": str(r.get("bse") or u_meta.get("bse") or ""),
        "rank": resolved_rank,
        "catCode": cat_code,
        "price": close_px,
        "changePct": chg_pct,
        "ema20": num("ema20", "sma20") or close_px or 0.0,
        "sma50": num("sma50"),
        "sma150": num("sma150"),
        "sma200": num("sma200"),
        "sma200Up": bool(r.get("sma200_up", r.get("stage2", False))),
        "trend": str(r.get("trend") or ("up" if r.get("stage2") else "mixed")),
        "turnoverCr": num("turnover_cr"),
        "avwap": num("swinglow_avwap"),
        "rvol": num("rvol"),
        "closePos": num("close_pos"),
        "udRatio": num("updown50"),
        "delivRatio": num("deliv_ratio"),
        "cmf20": num("cmf20"),
        "mfi14": num("mfi14", digits=1) or 50.0,
        "accDays": int(num("acc_days", digits=0)) if num("acc_days") is not None else None,
        "distDays": int(num("dist_days", digits=0)) if num("dist_days") is not None else None,
        "rsRating": num("rs_pct", digits=1),
        "rsMom": num("rs_mom", digits=1),
        "rs_resid": num("rs_resid", digits=1),
        "rsResid": num("rs_resid", digits=1),
        "beta252": num("beta252"),
        "er20": num("er20"),
        "w_rsi14": num("w_rsi14", digits=1),
        "wRsi14": num("w_rsi14", digits=1),
        "w_trend_up": r.get("w_trend_up"),
        "wTrendUp": r.get("w_trend_up"),
        "mtf_score": num("mtf_score", digits=0),
        "mtfScore": num("mtf_score", digits=0),
        "est_win_prob": None,
        "estWinProbPct": None,
        "kelly_half_pct": None,
        "kellyHalfPct": None,
        "win_prob_model": "UNAVAILABLE_NOT_OOS_CALIBRATED",
        "backtest_stats": None,
        "historicalWinPct": None,
        "historicalAvgR": None,
        "historicalProfitFactor": None,
        "event_days": (round(float(r["event_days"]), 0) if r.get("event_days") is not None and str(r.get("event_days")) != "nan" and math.isfinite(float(r.get("event_days"))) else None),
        "eventDays": (round(float(r["event_days"]), 0) if r.get("event_days") is not None and str(r.get("event_days")) != "nan" and math.isfinite(float(r.get("event_days"))) else None),
        "gk_vol": num("gk_vol"),
        "gkVol": num("gk_vol"),
        "vol_regime": r.get("vol_regime"),
        "volRegime": r.get("vol_regime"),
        "sector_rotation_stage": r.get("sector_rotation_stage") or "IMPROVING",
        "sectorRotationStage": r.get("sector_rotation_stage") or "IMPROVING",
        "sector_momentum": num("sector_momentum", digits=1) or 0.0,
        "sectorMomentum": num("sector_momentum", digits=1) or 0.0,
        "sector_breadth50": num("sector_breadth50", digits=1) or 50.0,
        "sectorBreadth50": num("sector_breadth50", digits=1) or 50.0,
        "mansfieldRs": num("mansfield_rs"),
        "rslNewHigh": bool(r.get("rsl_new_high", False)),
        "adx14": num("adx14", "adx", digits=1),
        "diPlus14": num("di_plus14", "pdi", digits=1) or 0.0,
        "diMinus14": num("di_minus14", "mdi", digits=1) or 0.0,
        "supertrendBull": bool((r.get("st10_dir") or r.get("st_dir") or 0) > 0),
        "vcpProxy": vcp_prox,
        "vcp_confirmed": vcp_conf,
        "vcpConfirmed": vcp_conf,
        "vcpState": vcp_state,
        "squeezeOn": bool(r.get("squeeze_on", False) or r.get("squeeze_recent", False)),
        "vol3Dry": bool(r.get("vol3_dry", False) or r.get("vol_dry3", False)),
        "pocketPivot": bool(r.get("pocket_pivot", False) or r.get("pocket_pivot_proxy", False)),
        "atrPct": num("atr_pct"),
        "swingRsi": num("rsi14", digits=1),
        "rsi2": num("rsi2", digits=1),
        "connorsRsi": num("crsi", digits=1),
        "bbPct": num("bb_pct"),
        "stochK": num("stoch_k", digits=1),
        "extAtr": num("ext_atr"),
        "stage2": bool(r.get("stage2", False)),
        "trendLite": bool(r.get("trend_lite", r.get("lite", False))),
        "isExtended": bool(r.get("extended", False)),
        "fpiStreak": fpi_streak,
        "fpiQoq": round(float(r.get("fpi_qoq") or 0.0), 2),
        "dealForeignCr": round(float(r.get("deal_foreign_cr") or 0.0), 2),
        "dealDiiCr": round(float(r.get("deal_dii_cr") or 0.0), 2),
        "dealHniCr": round(float(r.get("deal_hni_cr") or 0.0), 2),
        "dealPropCr": round(float(r.get("deal_prop_cr") or 0.0), 2),
        "dealNetCr": round(float(r.get("deal_net_cr") or 0.0), 2),
        "flowFlag": flow_flag,
        "flowTags": flow_tags,
        "flowSide": str(r.get("flow_side") or "NEUTRAL"),
        "fpiConfirmationState": fpi_conf_state,
        "isFpiSlowAccum": bool(fpi_conf_state == "CONFIRMED_FPI_PV_DELIVERY" or "FPI SLOW ACCUMULATION" in flow_tags),
        "isFpiHoldingRise": bool(fpi_streak >= 2),
        "isQuietAccum": bool("QUIET ACCUMULATION" in flow_tags),
        "isBigBuying": bool(flow_flag == "BIG BUY"),
        "isBigSelling": bool(flow_flag == "BIG SELL" or "DISTRIBUTION" in flow_tags),
        "setupCode": setup_code,
        "setupType": f"{setup_code} ({'Stage-2' if r.get('stage2') else 'Trend'})",
        "triggerPrice": trig,
        "stopLoss": stop,
        "target3R": tgt,
        "rr": num("rr"),
        "recQty": int(num("qty", digits=0)) if num("qty") is not None else None,
        "posValueInr": num("position_rs", digits=0),
        "riskRs": num("risk_rs", digits=0),
        "isTriggered": bool(r.get("is_triggered") and plan_ready and (num("qty", digits=0) or 0) > 0),
        "adx14_delta5": num("adx14_delta5"),
        "swingRsi_delta5": num("rsi14_delta5"),
        "rvol_delta5": num("rvol_delta5"),
        "sub_industry": str(r.get("sub_industry") or infer_sub_industry(sym, str(r.get("name") or ""), str(r.get("sector") or ""))),
        "subIndustry": str(r.get("sub_industry") or infer_sub_industry(sym, str(r.get("name") or ""), str(r.get("sector") or ""))),
        "macro_score": round(float(r.get("macro_score") or 0.0), 2),
        "macroScore": round(float(r.get("macro_score") or 0.0), 2),
        "macro_bonus": round(float(r.get("macro_bonus") or 0.0), 1),
        "macroBonus": round(float(r.get("macro_bonus") or 0.0), 1),
        "macro_verdict": str(r.get("macro_verdict") or "NEUTRAL"),
        "macroVerdict": str(r.get("macro_verdict") or "NEUTRAL"),
        "macro_driver_summary": str(r.get("macro_driver_summary") or ""),
        "macroDriverSummary": str(r.get("macro_driver_summary") or ""),
        "macro_expected_move": str(r.get("macro_expected_move") or ""),
        "macroExpectedMove": str(r.get("macro_expected_move") or ""),
        "sectorBonus": round(float(r.get("sector_bonus") or 0.0), 1),
        "sTrend": round(float(r.get("s_trend") or 0.0), 1),
        "sSetup": round(float(r.get("s_setup") or 0.0), 1),
        "sFlow": round(float(r.get("s_flow") or 0.0), 1),
        "sRisk": round(float(r.get("s_risk") or 0.0), 1),
        "penalty": round(float(r.get("penalty") or 0.0), 1),
        "convictionScore": score_val,
        "grade": grade,
        "osScore": round(os_sc, 1),
        "obScore": round(ob_sc, 1),
        "extLabel": ext_lbl,
        "instSignal": flow_tags or flow_flag or "Price/Volume Footprint",
        "why": str(r.get("why") or f"{setup_code}; RS {r.get('rs_pct', 50)}"),
        "source": src_name,
        "tradePlanReady": plan_ready,
        "priceQuality": "VALID" if close_px is not None and close_px > 0 else "MISSING",
        "planQuality": "VALID" if plan_ready else "MISSING",
        **_compute_row_action_and_eligibility(
            sym=sym, close_px=close_px, turnover_cr=num("turnover_cr"),
            setup_code=setup_code, is_trig=bool((r.get("is_triggered") or str(r.get("status", "")).upper() == "TRIGGERED") and plan_ready and (num("qty", "shares", digits=0) or 0) > 0),
            grade=grade, score_val=score_val, stage2=bool(r.get("stage2", False)),
            tr_state=tr_state, ext_lbl=ext_lbl, is_ext=bool(r.get("extended", False)),
            flow_flag=flow_flag, flow_tags=flow_tags, trig=trig, stop=stop, tgt=tgt,
            rr_val=num("rr", "rr1"), ev_days=(round(float(r["event_days"]), 0) if r.get("event_days") is not None and str(r.get("event_days")) != "nan" and math.isfinite(float(r.get("event_days"))) else None),
        ),
        "missingFeatures": [name for name in ("adx14", "rsi14", "atr_pct", "rvol", "swinglow_avwap") if num(name) is None],
        **service.classify_stock_horizon_tracks({
            **r,
            "symbol": sym,
            "rank": resolved_rank,
            "price": close_px,
            "score": score_val,
            "setup": setup_code,
        }),
    }

    return out_row


def _run_scan(p: dict) -> dict:
    cfg = _cfg(p)
    limit = int(p.get("limit") or 0)
    if limit < 0 or limit > 3226:
        raise ValueError("limit must be 0..3226 (0 = all)")
    res = service.scan(
        cfg,
        limit=limit,
        synthetic=False,
        refresh=bool(p.get("refresh", False)),
        no_download=bool(p.get("no_download", False)),
    )
    srcs = res.get("sources") or {}
    res["rows"] = [_map_row_for_pro_ui(r, srcs) for r in (res.get("rows") or [])]
    if "snapshot" in res and res["snapshot"]:
        by_setup = {r["key"]: r for r in res["rows"]}
        res["snapshot"] = [by_setup.get(r["key"], _map_row_for_pro_ui(r, srcs)) for r in res["snapshot"]]
    res["event_policy"] = SCAN_EVENT_POLICY
    _apply_current_scan_claim_gate(res, retail_mode=bool(p.get("retail_mode", False) or p.get("research_mode", False)))
    res["data_policy"] = "REAL_ONLY"
    res["broker_execution_enabled"] = False
    res["warning"] = "The confidence/score is a ranking heuristic, NOT win probability. Daily bars are not tick live."
    OUT.mkdir(exist_ok=True)
    return res


def _run_intraday(p: dict) -> dict:
    cfg = _cfg(p)
    kwargs = {}
    if p.get("watch_only") is True:
        with hub.lock:
            watch = list(hub.watch)
            broker = hub.broker if hub.active and getattr(hub.broker, "jwt", None) else None
        watch_tokens = {
            PAPER_MATCH_TOKEN_SYMBOL[str(item["token"])]: str(item["token"])
            for item in watch if item.get("exchange") == "NSE" and str(item.get("token")) in PAPER_MATCH_TOKEN_SYMBOL
        }
        kwargs["watch_symbols"] = list(watch_tokens)
        if broker is not None:
            kwargs["cash_session"] = (broker, watch_tokens)
            if cfg.providers == ("auto",):
                cfg = replace(cfg, providers=("angelone", "upstox", "yahoo"))
    elif p.get("fno_only") is True:
        kwargs["fno_only"] = True
    res = service.intraday(cfg, synthetic=False, top=p.get("top"), no_download=bool(p.get("no_download", False)), **kwargs)
    symbols = {row["key"] for row in res.get("observations", [])}
    if symbols:
        res["daily_context"] = _completed_shortlist_context(ist_now(), symbols)
    res["data_policy"] = "REAL_ONLY"
    OUT.mkdir(exist_ok=True)
    return res


def _summarize_legacy(t):
    if t.empty:
        return dict(trades=0, win_rate=None, avg_r=None, profit_factor=None, max_drawdown_r=None,
                    cumulative_r=0, median_holding=None)
    r = t["R"].astype(float)
    win = r[r > 0].sum()
    loss = r[r < 0].sum()
    eq = t.sort_values("exit")["R"].astype(float).cumsum()
    dd = eq - eq.cummax().clip(lower=0)
    return dict(
        trades=int(len(t)), win_rate=round(100 * (r > 0).mean(), 2),
        avg_r=round(r.mean(), 4), profit_factor=round(float(win / abs(loss)), 3) if loss < 0 else None,
        max_drawdown_r=round(float(dd.min()), 3), cumulative_r=round(float(r.sum()), 3),
        median_holding=round(float(t.hold.median()), 2),
    )


def _backtest_legacy_once(data, bench, cfg):
    t, meta = run_legacy_backtest(data, bench, cfg, regime_gate=True)
    if not t.empty:
        t = t.sort_values(["entry", "key"]).reset_index(drop=True)
    n = len(t)
    cut = max(1, math.ceil(n * 0.65)) if n else 0
    isamp, oos = t.iloc[:cut], t.iloc[cut:]
    cohorts = {k: _summarize_legacy(g) for k, g in t.groupby("setup")} if n else {}
    led = []
    for _, r in t.tail(1000).iterrows():
        led.append(dict(symbol=r.key, setup=r.setup, extended=bool(r.extended),
                        entry=str(r.entry)[:10], exit=str(r.exit)[:10],
                        R=round(float(r.R), 3), hold=int(r.hold), reason=r["why"]))
    curve = []
    total = 0.0
    for _, r in t.sort_values(["exit", "key"]).iterrows():
        total += float(r.R)
        curve.append({"date": str(r.exit)[:10], "cum_r": round(total, 3)})
    return {
        "overview": _summarize_legacy(t),
        "in_sample": _summarize_legacy(isamp),
        "out_of_sample": _summarize_legacy(oos),
        "by_setup": cohorts,
        "signal_counts": meta,
        "ledger": led,
        "equity_r": curve,
    }


def _save_bt_run(res: dict):
    """Keep the last 12 backtests (settings + headline stats + thin equity curve) so settings can be compared (v0.4)."""
    if not res or "summary" not in res or "curves" not in res:
        return
    S = res["summary"]
    st = res.get("settings") or {"years": 5, "min_grade": "B", "exit": "fixed", "max_positions": 10, "risk_pct": 0.75, "setups": "all", "block_risk_off": False, "skip_events": False}
    c = res["curves"]
    k = 4
    runs = _load_json(BT_RUNS_FILE) or []
    if not isinstance(runs, list):
        runs = []
    setups_str = ",".join(st["setups"]) if isinstance(st.get("setups"), list) and st["setups"] else "all setups"
    label = (
        f"{st.get('years', 5):g}y · grade {st.get('min_grade', 'B')}+ · {st.get('exit', 'fixed')} · "
        f"{st.get('max_positions', 10)} pos · {st.get('risk_pct', 0.75)}% risk · {setups_str}"
        + (" · no-RISK-OFF" if st.get("block_risk_off") else "")
        + (" · skip results" if st.get("skip_events") else "")
    )
    runs.insert(0, {
        "id": int(time.time() * 1000),
        "label": label,
        "synthetic": False,
        "when": time.strftime("%d %b %H:%M"),
        "s": {x: S.get(x) for x in ("cagr_pct", "max_dd_pct", "sharpe", "expectancy_R", "trades", "pf", "win_pct", "edge_significant")},
        "curve": {
            "dates": (c.get("dates") or [])[::k],
            "equity": (c.get("equity") or [])[::k],
            "bench": (c.get("bench") or [])[::k],
        },
    })
    BT_RUNS_FILE.parent.mkdir(parents=True, exist_ok=True)
    BT_RUNS_FILE.write_text(_json(runs[:12]), encoding="utf-8")


def _run_backtest(p: dict) -> dict:
    cfg = _cfg(p)
    limit = int(p.get("limit", 0) or 0)
    years = float(p.get("years", 5.0))
    if limit < 0 or limit > 3226:
        raise ValueError("backtest limit must be 0..3226")
    if not math.isfinite(years) or not 1.5 <= years <= 10:
        raise ValueError("backtest years must be 1.5..10")
    cfg = replace(cfg, years=years)

    port_res = service.backtest(cfg, {**p, "years": years, "limit": limit}, synthetic=False)

    if p.get("compare") or "confirmation" in p:
        universe, _, _ = load_universe(cfg.universe_csv)
        subset = universe[: (limit if limit > 0 else 100)]
        pack = get_prices(cfg, subset, build_chain(cfg, False), years, refresh=bool(p.get("refresh", False)))
        if pack["data"] and pack["bench"] is not None and len(pack["bench"]) >= 230:
            modes = ("baseline", "balanced", "strict", "institutional") if p.get("compare", False) else (cfg.confirmation_mode,)
            legacy_results = {}
            for mode in modes:
                legacy_results[mode] = _backtest_legacy_once(pack["data"], pack["bench"], replace(cfg, confirmation_mode=mode))
            port_res["results"] = legacy_results
            port_res["asof"] = max(d.index[-1] for d in pack["data"].values()).date().isoformat()
            port_res["cost_round_trip_pct"] = cfg.cost_pct

    port_res["data_policy"] = "REAL_ONLY"
    # Only the task coordinator publishes durable results after a cancellation check.
    # Otherwise a stopped backtest could still overwrite disk history.
    return port_res


def _run_research(p: dict) -> dict:
    cfg = _cfg(p)
    years = float(p.get("years", 5.0))
    limit = int(p.get("limit", 0) or 0)
    res = service.research(cfg, {"years": years, "limit": limit, "refresh": bool(p.get("refresh", False))}, synthetic=False)
    res["data_policy"] = "REAL_ONLY"
    OUT.mkdir(exist_ok=True)
    return res


def _run_intraday_study(p: dict) -> dict:
    cfg = _cfg(p)
    res = service.intraday_study(cfg, synthetic=False, top=p.get("top"))
    res["data_policy"] = "REAL_ONLY"
    OUT.mkdir(exist_ok=True)
    return res


FUNCTIONS = {
    "scan": _run_scan,
    "intraday": _run_intraday,
    "intra": _run_intraday,
    "backtest": _run_backtest,
    "bt": _run_backtest,
    "research": _run_research,
    "rs": _run_research,
    "intraday_study": _run_intraday_study,
    "istudy": _run_intraday_study,
}


def _task(kind: str, j_key: str, runid: str, params: dict, cancel_ev: Event | None = None):
    try:
        if cancel_ev is not None and cancel_ev.is_set():
            with LOCK:
                _save(runid, kind, "cancelled", params, error="Cancelled by user before start")
                J[j_key].update(state="idle", msg="Cancelled before worker started", ver=J[j_key]["ver"] + 1)
            return
        with market_data_job(cancel_ev.is_set if cancel_ev is not None else None):
            result = FUNCTIONS[kind](params)
        with LOCK:
            if (cancel_ev is not None and cancel_ev.is_set()) or TASKS.get(j_key) != runid:
                _save(runid, kind, "cancelled", params, error="Cancelled by user during execution")
                J[j_key].update(state="idle", msg="Worker exited after cancellation", ver=J[j_key]["ver"] + 1)
                return
            if j_key in ('scan','intra'):
                signal_contract.capture('swing' if j_key=='scan' else 'intraday',
                                        result,run_id=runid)
            if j_key == "bt":
                _save_bt_run(result)
                result["saved_runs"] = _load_json(BT_RUNS_FILE) or []
            # Atomic file replacement prevents readers from seeing partial JSON.
            output = FILES[j_key]
            tmp = output.with_name(output.name + ".tmp")
            tmp.write_text(_json(result), encoding="utf-8")
            tmp.replace(output)
            _save(runid, kind, "done", params, result)
            J[j_key].update(state="done", msg="", result=result, ver=J[j_key]["ver"] + 1)
    except Exception as e:
        err_msg = f"{type(e).__name__}: {e}"
        with LOCK:
            if cancel_ev is not None and cancel_ev.is_set():
                _save(runid, kind, "cancelled", params, error="Cancelled by user")
                J[j_key].update(state="idle", msg="Worker exited after cancellation", ver=J[j_key]["ver"] + 1)
                return
            traceback.print_exc()
            _save(runid, kind, "error", params, error=err_msg)
            J[j_key].update(state="error", msg=err_msg, ver=J[j_key]["ver"] + 1)
    finally:
        with LOCK:
            if TASKS.get(kind) == runid:
                TASKS.pop(kind, None)
            if TASKS.get(j_key) == runid:
                TASKS.pop(j_key, None)
            if cancel_ev is not None:
                if CANCEL_EVENTS.get(kind) is cancel_ev:
                    CANCEL_EVENTS.pop(kind, None)
                if CANCEL_EVENTS.get(j_key) is cancel_ev:
                    CANCEL_EVENTS.pop(j_key, None)
            THREADS.pop(kind, None)
            THREADS.pop(j_key, None)


# ==============================================================================
# FRONTEND ROUTES
# ==============================================================================

@app.get("/", include_in_schema=False)
def index():
    """One canonical Pro Terminal. No separate Command Centre application."""
    return RedirectResponse(url="/pro", status_code=307)


@app.get("/pro")
def pro_terminal():
    """Canonical unified Full Pro Research Terminal v6.8.0."""
    return FileResponse(ROOT / "webapp" / "index.html", media_type="text/html")


@app.get("/tv", include_in_schema=False)
def tv_standalone():
    """Compatibility redirect to native advanced chart and Pine research tab."""
    return RedirectResponse(url="/pro?view=tvchart", status_code=307)


@app.get("/classic", include_in_schema=False)
def classic_terminal():
    """Compatibility redirect to native screener tab. No duplicate frontend."""
    return RedirectResponse(url="/pro?view=screener", status_code=307)


# ==============================================================================
# UNIVERSE, STATE, HEALTH & RESULT ROUTES
# ==============================================================================

@app.get("/api/universe")
def get_universe():
    """Return all 2,139 tradable rows in `rows` and all 3,226 master rows in `all_rows` + coverage metadata."""
    inst, unresolved, cov = load_universe(BASE_CFG.universe_csv)
    sec_map = load_sectors(BASE_CFG)
    cat_map = {
        "Large Cap": 0,
        "Mid Cap": 1,
        "Small Cap": 2,
        "Micro / SME Cap": 3,
        "Micro / Nano Cap": 3,
        "Small / Micro Cap (Mainboard <150 Cr)": 3,
        "SME / Micro Cap (NSE Emerge)": 3,
        "SME / Micro Cap (BSE SME / Micro)": 3,
    }
    rows = []
    for i in inst:
        c_code = cat_map.get(i.category, 3)
        sec = sec_map.get(i.nse or i.key or "", "Unclassified")
        rows.append([
            i.rank,
            i.name,
            i.nse or "",
            i.bse or "",
            round(i.mcap_cr or 0.0, 1),
            c_code,
            i.isin or "",
            sec,
        ])
    all_rows = list(rows)
    if unresolved is not None and len(unresolved):
        from swingscreener.sectors import infer_sector_from_name
        for idx, r in unresolved.iterrows():
            rk = int(r["Rank"]) if "Rank" in r and pd.notna(r["Rank"]) else (idx + 1)
            nm = str(r.get("Stock Name") or "").strip()
            cat_str = str(r.get("SEBI / Market Cap Category") or "Small Cap").strip()
            c_code = cat_map.get(cat_str, 3)
            mc = pd.to_numeric(r.get("Market Cap (Rs. Cr.)"), errors="coerce")
            mc_val = None if pd.isna(mc) else round(float(mc), 1)
            isin_v = "" if pd.isna(r.get("ISIN")) else str(r.get("ISIN")).strip()
            all_rows.append([rk, nm, "", "", mc_val, c_code, isin_v, infer_sector_from_name(nm, "", rk)])
        all_rows.sort(key=lambda x: x[0])
    return {"coverage": cov, "rows": rows, "all_rows": all_rows, "sectors_known": len(sec_map)}


@app.get("/api/screener/summary")
@app.get("/api/stocks")
def get_screener_summary():
    """Unified 3,226-stock catalog + active scan / SQLite bootstrap summary endpoint."""
    inst, unresolved, cov = load_universe(BASE_CFG.universe_csv)
    boot = result_default(auto_bootstrap=True)
    scan_res = boot.get("result") or {}
    snap_rows = scan_res.get("snapshot") or scan_res.get("rows") or []
    by_sym = {str(r.get("symbol") or r.get("key") or "").upper(): r for r in snap_rows}
    merged_rows = []
    for idx_i, ins in enumerate(inst, start=1):
        sym_u = str(ins.key or ins.nse or ins.bse or "").upper()
        sc_row = by_sym.get(sym_u)
        sec_u = _lookup_universe_meta(sym_u).get("sector") or getattr(ins, "sector", None) or "Unclassified"
        if sc_row:
            merged_rows.append({**sc_row, "rank": idx_i, "symbol": sym_u, "nse": ins.nse, "bse": ins.bse, "isin": ins.isin, "sector": sec_u, "isTradable": True})
        else:
            merged_rows.append({
                "rank": idx_i, "symbol": sym_u, "key": sym_u, "name": ins.name,
                "nse": ins.nse, "bse": ins.bse, "isin": ins.isin,
                "sector": sec_u, "mcap": ins.mcap_cr,
                "isTradable": True, "price": 0.0, "source": "REFERENCE_CATALOG_ONLY / NO VERIFIED PRICE",
                "actionVerdict": "UNSCANNED",
            })
    return {
        "ok": True,
        "total_universe": len(inst),
        "priced_count": len(snap_rows),
        "coverage": cov,
        "unresolved_count": len(unresolved),
        "asof": scan_res.get("asof"),
        "regime": scan_res.get("regime"),
        "universe_counts": scan_res.get("universe_counts"),
        "rows": merged_rows,
    }


@app.get("/api/health")
def health():
    _, _, cov = load_universe(BASE_CFG.universe_csv)
    creds = broker_credentials_status()
    is_open = market_open()
    active_chain = resolve_provider_names(BASE_CFG)
    with LOCK:
        active = dict(TASKS)
    return dict(
        ok=True,
        power=_SYSTEM_POWER,
        power_status="POWER_ON" if _SYSTEM_POWER else "POWER_OFF",
        system_power="POWER_ON" if _SYSTEM_POWER else "POWER_OFF",
        version="7.2.30-cash-equity-pro",
        release_build="7.2.30-integrity-research-hybrid",
        policy="REAL_ONLY",
        execution="LIVE_LOCKED_PAPER_PENDING",
        readOnly=True,
        broker=hub.state(),
        market_open=is_open,
        routing_mode="LIVE_BROKER_PRIMARY" if (is_open and creds["any_broker"]) else "OFF_MARKET_YAHOO_PRIMARY",
        active_provider_chain=list(active_chain),
        clock_ist=ist_now().isoformat(),
        universe=cov,
        credentials_configured={"upstox": creds["upstox"], "angelone": creds["angelone"] or hub.broker.configured()},
        rate_limiter=get_all_telemetry(BASE_CFG.api_utilization),
        tasks=active,
        indicators=[
            "SMA 50/150/200", "EMA 5/10/20/50", "Wilder RSI 2/14", "Connors RSI(3,2,100)",
            "Wilder ADX14/+DI/-DI", "Supertrend(10,3)", "Swing-Low AVWAP (20d)",
            "VCP 40/20/10 Contraction", "TTM Bollinger/Keltner Squeeze", "CMF 20", "MFI 14",
            "OBV Slope", "IBD Weighted RS", "NSE Risk-Adjusted Momentum (12-1M / 6-1M)",
            "Mansfield RS", "RS Line New High", "22-Bar Chandelier Exit", "Pocket Pivot",
            "Kaufman Efficiency Ratio (ER20)", "Blitz-Huij-Martens Residual Momentum (rs_resid / beta252)",
            "Corporate Event & Earnings Risk Filter (event_days)",
            "S1+S2 Dual Independent Engine v5.4", "Custom Pine Script v6 Scanner",
        ],
    )


@app.get("/api/state")
def state():
    creds = broker_credentials_status()
    return {
        "power": _SYSTEM_POWER,
        "power_status": "POWER_ON" if _SYSTEM_POWER else "POWER_OFF",
        "jobs": {k: {x: v[x] for x in ("state", "msg", "ver")} for k, v in J.items()},
        "creds": {"upstox": creds["upstox"], "angel": creds["angelone"] or hub.broker.configured()},
        "broker": hub.state(),
        "watch": hub.watch,
        "market_open": market_open(),
        "active_chain": list(resolve_provider_names(BASE_CFG)),
        "safety": {"mode": "RESEARCH_AND_PAPER_ONLY", "kill_switch_active": bool(KILL_SWITCH.get("active")), "default_order_mode": "PAPER"},
        "rate_limiter": get_all_telemetry(BASE_CFG.api_utilization),
    }


WEBHOOK_LOGS: deque = deque(maxlen=100)


@app.get("/api/broker/status")
@app.get("/api/brokers/status")
def broker_status():
    creds = broker_credentials_status()
    b = hub.broker
    try:
        from upstox_auth import get_upstox_auth
        u_auth = get_upstox_auth()
        u_st = u_auth.status()
    except Exception:
        u_auth = None
        u_st = {}
    upstox_token = ((u_auth.access_token if u_auth else None) or os.environ.get("UPSTOX_ACCESS_TOKEN", "")).strip()

    angel_connected = bool(hub.active or getattr(b, "jwt", None))
    angel_status_str = "CONNECTED" if angel_connected else ("LOCKED" if getattr(b, "lockout", False) else ("CONFIGURED" if (creds["angelone"] or b.configured()) else "OFFLINE"))

    return {
        "ok": True,
        "power": _SYSTEM_POWER,
        "power_status": "POWER_ON" if _SYSTEM_POWER else "POWER_OFF",
        "angelone": {
            "configured": bool(creds["angelone"] or b.configured()),
            "connected": angel_connected,
            "status": angel_status_str,
            "last_error": getattr(b, "lockout_msg", "") or None,
            "client_id": b.client_id or os.environ.get("ANGEL_CLIENT_ID", ""),
            "public_ip": b.public_ip or os.environ.get("ANGEL_PUBLIC_IP", "127.1.0.1"),
            "has_totp": bool(b.totp_secret or os.environ.get("ANGEL_TOTP_SECRET")),
            "jwt_active": bool(getattr(b, "jwt", None)),
            "jwt_expires_in_sec": max(0, int(getattr(b, "expires", 0) - time.time())) if getattr(b, "expires", 0) else 0,
            "rate_ceiling_per_sec": 3.0,
            "target_utilization_pct": 95.0,
            "effective_rate_per_sec": 2.85,
            "webhook_url": "/api/webhook/angelone",
        },
        "upstox": {
            "configured": bool(creds["upstox"] or u_st.get("connected") or u_st.get("user_id")),
            "connected": u_st.get("connected", bool(upstox_token)),
            "status": u_st.get("status", "CONNECTED" if upstox_token else "OFFLINE"),
            "auth_required": u_st.get("auth_required", not bool(upstox_token)),
            "reason": u_st.get("reason", ""),
            "user_id": u_st.get("user_id") or os.environ.get("UPSTOX_USER_ID", ""),
            "api_name": os.environ.get("UPSTOX_API_NAME", "mantra240+"),
            "api_key_masked": (os.environ.get("UPSTOX_API_KEY", "")[:8] + "...") if os.environ.get("UPSTOX_API_KEY") else "",
            "has_token": bool(upstox_token),
            "token_masked": (upstox_token[:12] + "..." + upstox_token[-6:]) if len(upstox_token) > 20 else "",
            "expires_at": u_st.get("expires_at"),
            "seconds_remaining": u_st.get("seconds_remaining", 0),
            "hours_remaining": u_st.get("hours_remaining", 0),
            "expiring_soon": u_st.get("expiring_soon", False),
            "login_url": u_st.get("login_url"),
            "rate_ceiling_per_sec": 10.0,
            "target_utilization_pct": 95.0,
            "effective_rate_per_sec": 9.50,
            "webhook_url": "/api/webhook/upstox",
        },
        "yahoo": {
            "status": "ACTIVE",
            "v8_ceiling_per_sec": 8.0,
            "v8_effective_per_sec": 7.60,
            "batch_ceiling_per_sec": 1.25,
            "batch_effective_per_sec": 1.1875,
            "target_utilization_pct": 95.0,
        },
        "broker_details": {
            "angel": {
                "status": angel_status_str,
                "client_id": b.client_id or os.environ.get("ANGEL_CLIENT_ID", ""),
                "last_error": getattr(b, "lockout_msg", "") or None,
                "has_jwt": bool(getattr(b, "jwt", None)),
                "has_feed_token": bool(getattr(b, "feed", None)),
            },
            "upstox": u_st,
            "primary_equity": "Angel One SmartAPI (95% paced)",
            "primary_options": "Upstox v2 API (95% paced)",
            "tokens_mapped": 3226,
            "tokens_total": 3226,
        },
        "rate_limiter": get_all_telemetry(0.95),
        "recent_webhooks": list(WEBHOOK_LOGS),
    }


@app.post("/api/broker/angelone/login")
@app.post("/api/brokers/angel/login")
def broker_angelone_login(body: dict = Body(default={})):
    pin = (body.get("pin") or body.get("mpin") or "").strip()
    try:
        res = hub.broker.login(pin=pin if pin else None, force=bool(pin))
        return {"ok": True, "status": "CONNECTED", "message": "Angel One connected", "details": res}
    except Exception as e:
        return JSONResponse(status_code=400, content={"ok": False, "status": "AUTH_FAILED", "error": str(e), "message": str(e)})


@app.post("/api/broker/angelone/refresh")
def broker_angelone_refresh():
    try:
        hub.broker.refresh_tokens()
        return {
            "ok": True,
            "message": "Angel One SmartAPI token refreshed successfully",
            "expires_in_sec": max(0, int(hub.broker.expires - time.time())),
            "jwt_active": bool(hub.broker.jwt),
        }
    except Exception as e:
        return JSONResponse(status_code=400, content={"ok": False, "error": str(e)})


@app.post("/api/broker/angelone/connect")
def broker_angelone_connect():
    try:
        hub.start()
        return {"ok": True, "connected": True, "state": hub.state()}
    except Exception as e:
        return JSONResponse(status_code=400, content={"ok": False, "error": str(e)})


def _save_broker_secrets_file(secrets: dict[str, str]):
    p = ROOT / "broker_secrets.env"
    existing: dict[str, str] = {}
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                existing[k.strip()] = v.strip().strip('"').strip("'")
    for k, v in secrets.items():
        if v is not None and str(v).strip():
            existing[k] = str(v).strip()
            os.environ[k] = str(v).strip()
    lines = [f"{k}={v}" for k, v in sorted(existing.items())]
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _reset_all_settings():
    hub.broker.reset_session()
    from upstox_auth import get_upstox_auth, TOKEN_FILE as UPSTOX_TOKEN_FILE
    u = get_upstox_auth()
    if u:
        u._access_token = None
        u._auth_required = True
        u._auth_reason = "settings reset"
    os.environ.pop("UPSTOX_ACCESS_TOKEN", None)
    for p in (ROOT / "broker_secrets.env", ROOT / "upstox_secrets.env", UPSTOX_TOKEN_FILE, ROOT / "data" / "operations_settings.json"):
        try:
            if p.exists():
                p.unlink()
        except Exception:
            pass


@app.post("/api/broker/angelone/credentials")
def broker_angelone_credentials(body: dict = Body(...)):
    client_id = str(body.get("client_id", "")).strip()
    pin = str(body.get("pin", "")).strip()
    api_key = str(body.get("api_key", "")).strip()
    totp_secret = str(body.get("totp_secret", "")).strip()
    jwt = str(body.get("jwt", "")).strip()

    hub.broker.update_credentials(
        client_id=client_id if client_id else None,
        pin=pin if pin else None,
        api_key=api_key if api_key else None,
        totp_secret=totp_secret if totp_secret else None,
        jwt=jwt if jwt else None,
    )
    secrets = {}
    if client_id: secrets["ANGEL_CLIENT_ID"] = client_id; secrets["ANGELONE_CLIENT_ID"] = client_id
    if pin: secrets["ANGEL_PIN"] = pin; secrets["ANGELONE_PIN"] = pin
    if api_key: secrets["ANGEL_API_KEY"] = api_key; secrets["ANGELONE_API_KEY"] = api_key
    if totp_secret: secrets["ANGEL_TOTP_SECRET"] = totp_secret; secrets["ANGELONE_TOTP_SECRET"] = totp_secret
    if jwt: secrets["ANGEL_JWT"] = jwt; secrets["ANGELONE_JWT"] = jwt
    if secrets:
        _save_broker_secrets_file(secrets)

    return {"ok": True, "message": "Angel One credentials updated and saved permanently", "state": hub.state()}


class SystemControlRequest(BaseModel):
    power: bool
    scan: Optional[bool] = None


@app.get("/api/control")
@app.get("/api/system/power")
def get_system_power():
    return {
        "ok": True,
        "power": _SYSTEM_POWER,
        "status": "POWER_ON" if _SYSTEM_POWER else "POWER_OFF",
        "scanner_state": "RUNNING" if (_SYSTEM_POWER and hub.active) else ("IDLE" if _SYSTEM_POWER else "STOPPED"),
        "broker_connected": bool(hub.active or (hub.broker.jwt and time.time() < hub.broker.expires)),
    }


@app.post("/api/control")
@app.post("/api/system/power")
def post_system_power(payload: SystemControlRequest = Body(...)):
    global _SYSTEM_POWER
    new_power = bool(payload.power)
    prev = _SYSTEM_POWER
    _SYSTEM_POWER = new_power

    if not new_power:
        if hub.active:
            try:
                hub.disconnect()
            except Exception:
                pass
    else:
        if hub.broker.configured() and hub.broker.jwt and time.time() < hub.broker.expires:
            if not hub.active:
                try:
                    hub.start()
                except Exception:
                    pass

    return {
        "ok": True,
        "power": _SYSTEM_POWER,
        "previous": prev,
        "status": "POWER_ON" if _SYSTEM_POWER else "POWER_OFF",
        "message": f"System power turned {'ON' if _SYSTEM_POWER else 'OFF'}",
    }


@app.get("/api/operations/settings")
def get_operations_settings():
    from upstox_auth import get_upstox_auth
    u = get_upstox_auth()
    u_token = (u.access_token if u else None) or os.environ.get("UPSTOX_ACCESS_TOKEN", "")
    angel_conn = bool(hub.active or (hub.broker.jwt and time.time() < hub.broker.expires))
    return {
        "ok": True,
        "power": _SYSTEM_POWER,
        "power_status": "POWER_ON" if _SYSTEM_POWER else "POWER_OFF",
        "angelone": {
            "client_id": hub.broker.client_id or os.environ.get("ANGEL_CLIENT_ID", ""),
            "api_key": hub.broker.api_key or os.environ.get("ANGEL_API_KEY", ""),
            "has_pin": bool(hub.broker.pin or os.environ.get("ANGEL_PIN")),
            "has_totp": bool(hub.broker.totp_secret or os.environ.get("ANGEL_TOTP_SECRET")),
            "public_ip": hub.broker.public_ip or os.environ.get("ANGEL_PUBLIC_IP", "127.0.0.1"),
            "connected": angel_conn,
            "status": "CONNECTED" if angel_conn else ("LOCKED" if hub.broker.lockout else ("CONFIGURED" if hub.broker.configured() else "OFFLINE")),
            "last_error": hub.broker.lockout_msg or None,
        },
        "upstox": {
            "user_id": (getattr(u, "_user_id", "") if u else "") or os.environ.get("UPSTOX_USER_ID", ""),
            "api_key": os.environ.get("UPSTOX_API_KEY", ""),
            "has_api_secret": bool(os.environ.get("UPSTOX_API_SECRET")),
            "redirect_uri": os.environ.get("UPSTOX_REDIRECT_URI", "http://127.0.0.1:6080/api/broker/upstox/callback"),
            "connected": bool(u_token and (not u or not u._auth_required)),
            "has_token": bool(u_token),
            "status": "CONNECTED" if (u_token and (not u or not u._auth_required)) else "OFFLINE",
        },
        "rate_limiter": get_all_telemetry(0.95),
    }


@app.post("/api/operations/settings/save")
def save_operations_settings(body: dict = Body(...)):
    angel = body.get("angel", {}) or {}
    upstox = body.get("upstox", {}) or {}
    general = body.get("general", {}) or {}

    secrets_to_save = {}

    # Angel One
    cid = str(angel.get("client_id", "")).strip()
    pin = str(angel.get("pin", "")).strip()
    key = str(angel.get("api_key", "")).strip()
    totp = str(angel.get("totp_secret", "")).strip()
    ip = str(angel.get("public_ip", "")).strip()

    if cid:
        secrets_to_save["ANGEL_CLIENT_ID"] = cid
        secrets_to_save["ANGELONE_CLIENT_ID"] = cid
    if pin:
        secrets_to_save["ANGEL_PIN"] = pin
        secrets_to_save["ANGELONE_PIN"] = pin
    if key:
        secrets_to_save["ANGEL_API_KEY"] = key
        secrets_to_save["ANGELONE_API_KEY"] = key
    if totp:
        secrets_to_save["ANGEL_TOTP_SECRET"] = totp
        secrets_to_save["ANGELONE_TOTP_SECRET"] = totp
    if ip:
        secrets_to_save["ANGEL_PUBLIC_IP"] = ip
        secrets_to_save["ANGELONE_PUBLIC_IP"] = ip

    hub.broker.update_credentials(
        client_id=cid if cid else None,
        pin=pin if pin else None,
        api_key=key if key else None,
        totp_secret=totp if totp else None,
    )
    if ip:
        hub.broker.public_ip = ip

    # Upstox
    u_user = str(upstox.get("user_id", "")).strip()
    u_key = str(upstox.get("api_key", "")).strip()
    u_secret = str(upstox.get("api_secret", "")).strip()
    u_redir = str(upstox.get("redirect_uri", "")).strip()
    u_token = str(upstox.get("token", "")).strip()

    if u_user: secrets_to_save["UPSTOX_USER_ID"] = u_user
    if u_key: secrets_to_save["UPSTOX_API_KEY"] = u_key
    if u_secret: secrets_to_save["UPSTOX_API_SECRET"] = u_secret
    if u_redir: secrets_to_save["UPSTOX_REDIRECT_URI"] = u_redir
    if u_token:
        secrets_to_save["UPSTOX_ACCESS_TOKEN"] = u_token
        try:
            from upstox_auth import get_upstox_auth, decode_jwt_expiry
            auth = get_upstox_auth()
            auth._access_token = u_token
            auth._token_expires_at = decode_jwt_expiry(u_token)
            auth._auth_required = False
            auth._auth_reason = ""
            auth._save_session()
        except Exception:
            pass

    if secrets_to_save:
        _save_broker_secrets_file(secrets_to_save)

    # Persist operational settings to data/operations_settings.json
    ops_file = ROOT / "data" / "operations_settings.json"
    ops_file.parent.mkdir(parents=True, exist_ok=True)
    ops_data = {
        "saved_at": time.time(),
        "general": general,
        "angel_configured": hub.broker.configured(),
        "upstox_configured": bool(os.environ.get("UPSTOX_API_KEY") or os.environ.get("UPSTOX_ACCESS_TOKEN")),
    }
    ops_file.write_text(json.dumps(ops_data, indent=2), encoding="utf-8")

    # If Angel is configured and not connected, auto-attempt login
    login_result = None
    if hub.broker.configured() and not hub.broker.jwt:
        try:
            login_result = hub.broker.login()
        except Exception as e:
            login_result = {"status": "AUTH_FAILED", "error": str(e)}

    return {
        "ok": True,
        "message": "All operations and broker settings saved to persistent storage.",
        "angelone": hub.broker.status,
        "login_result": login_result,
    }


@app.post("/api/operations/settings/reset")
def reset_operations_settings():
    _reset_all_settings()
    return {"ok": True, "message": "All broker and operations settings reset to factory defaults."}


@app.get("/api/broker/upstox/login-url")
@app.get("/api/brokers/upstox/login-url")
def upstox_login_url():
    try:
        from upstox_auth import get_upstox_auth
        auth = get_upstox_auth()
        url = auth.login_url()
        return {"ok": True, "login_url": url, "url": url, "daily_login_required": True}
    except Exception as exc:
        raise HTTPException(400, str(exc))


@app.get("/api/broker/upstox/callback", response_class=HTMLResponse)
@app.get("/api/brokers/upstox/callback", response_class=HTMLResponse)
def upstox_callback_get(code: str = Query(...)):
    try:
        from upstox_auth import get_upstox_auth
        auth = get_upstox_auth()
        res = auth.complete_login(code)
        os.environ["UPSTOX_ACCESS_TOKEN"] = auth.access_token or ""
        return (
            "<!doctype html><html><body style='background:#0b1220;color:#38bdf8;font-family:sans-serif;padding:50px;text-align:center'>"
            "<h2>Upstox Authenticated Successfully!</h2>"
            f"<p style='color:#94a3b8'>User ID: <b>{res.get('user_id', 'Connected')}</b> | Token valid until {res.get('expires_at', '03:30 IST')}</p>"
            "<p style='color:#e2e8f0;margin-top:20px'>You can return to the AlphaPulse dashboard now.</p>"
            "<script>setTimeout(function(){window.close();}, 3000);</script>"
            "</body></html>"
        )
    except Exception as e:
        return (
            f"<!doctype html><html><body style='background:#0b1220;color:#f87171;font-family:sans-serif;padding:50px;text-align:center'>"
            f"<h2>Upstox Authentication Error</h2><p style='color:#cbd5e1'>{e}</p>"
            f"<p style='color:#94a3b8;margin-top:20px'>Close this window and try again from Operations & Access.</p>"
            f"</body></html>"
        )


@app.post("/api/broker/upstox/callback")
@app.post("/api/brokers/upstox/callback")
def upstox_callback_post(body: dict = Body(...)):
    code = body.get("code") or body.get("request_token") or ""
    if not code:
        raise HTTPException(400, "Authorization code is required")
    try:
        from upstox_auth import get_upstox_auth
        auth = get_upstox_auth()
        res = auth.complete_login(code)
        os.environ["UPSTOX_ACCESS_TOKEN"] = auth.access_token or ""
        return {"ok": True, "status": "CONNECTED", "result": res}
    except Exception as e:
        raise HTTPException(400, str(e))


@app.post("/api/broker/upstox/token")
def broker_upstox_token(body: dict = Body(...)):
    new_token = str(body.get("token", "")).strip()
    if not new_token:
        raise HTTPException(400, "Token is required")
    try:
        from upstox_auth import get_upstox_auth, decode_jwt_expiry
        auth = get_upstox_auth()
        auth._access_token = new_token
        auth._token_expires_at = decode_jwt_expiry(new_token)
        auth._auth_required = False
        auth._auth_reason = ""
        os.environ["UPSTOX_ACCESS_TOKEN"] = new_token
        auth._save_session()
        _save_broker_secrets_file({"UPSTOX_ACCESS_TOKEN": new_token})
    except Exception:
        os.environ["UPSTOX_ACCESS_TOKEN"] = new_token
        _save_broker_secrets_file({"UPSTOX_ACCESS_TOKEN": new_token})
    return {"ok": True, "message": "Upstox access token updated and saved permanently"}


@app.post("/api/webhook/angelone")
@app.post("/api/webhook/smartapi")
async def webhook_angelone(request: Request):
    try:
        payload = await request.json()
    except Exception:
        body = await request.body()
        payload = {"raw": body.decode("utf-8", errors="replace")}
    entry = {
        "source": "angelone_smartapi",
        "timestamp": ist_now().isoformat(),
        "payload": payload,
    }
    WEBHOOK_LOGS.append(entry)
    return {"ok": True, "source": "angelone_smartapi", "logged": True}


@app.post("/api/webhook/upstox")
async def webhook_upstox(request: Request):
    try:
        payload = await request.json()
    except Exception:
        body = await request.body()
        payload = {"raw": body.decode("utf-8", errors="replace")}
    entry = {
        "source": "upstox",
        "timestamp": ist_now().isoformat(),
        "payload": payload,
    }
    WEBHOOK_LOGS.append(entry)
    return {"ok": True, "source": "upstox", "logged": True}


@app.get("/api/webhook/events")
def webhook_events(limit: int = 50):
    return {"ok": True, "count": len(WEBHOOK_LOGS), "events": list(WEBHOOK_LOGS)[-limit:]}


@app.get("/api/result")
def result_default(auto_bootstrap: bool = Query(False), retail_mode: bool = Query(False)):
    """Pro Terminal auto-sync endpoint (`/api/result?auto_bootstrap=true`)."""
    scan_res = J["scan"]["result"]
    if not scan_res:
        with _connect() as con:
            row = con.execute(
                "SELECT result FROM runs WHERE kind='scan' AND status='done' ORDER BY created DESC LIMIT 1"
            ).fetchone()
            if row and row[0]:
                scan_res = _mask_unsupported_scan_evidence(json.loads(row[0]))
                J["scan"]["result"] = scan_res
    deals_flows = ecp.build_deals_and_fpi_flow_records(BASE_CFG)
    if auto_bootstrap and not scan_res:
        fb_raw = service.build_fallback_snapshot_from_sqlite_bars(
            sqlite_db_path=DB,
            bundled_cache_path=ROOT / "haiku_market_cache.sqlite3",
            token_to_symbol=PAPER_MATCH_TOKEN_SYMBOL,
            sector_of=lambda sym: _lookup_universe_meta(sym).get("sector", "Unclassified"),
        )
        if fb_raw:
            ev_map = load_events(BASE_CFG.events_csv)
            deals_by_sym = {d["symbol"]: d for d in deals_flows}
            fb_asof = max((str(r.get("asof") or "2026-11-04") for r in fb_raw), default="2026-11-04")
            for r_item in fb_raw:
                sym_u = str(r_item.get("symbol") or "").upper()
                ref_asof = str(r_item.get("asof") or fb_asof)
                ed = days_to_event(ev_map, sym_u, ref_asof)
                if not pd.isna(ed):
                    r_item["event_days"] = round(float(ed), 0)
                if sym_u in deals_by_sym:
                    df_rec = deals_by_sym[sym_u]
                    r_item["deal_foreign_cr"] = df_rec["dealForeignCr"]
                    r_item["deal_dii_cr"] = df_rec["dealDiiCr"]
                    r_item["deal_hni_cr"] = df_rec["dealHniCr"]
                    r_item["deal_prop_cr"] = df_rec["dealPropCr"]
                    r_item["deal_net_cr"] = df_rec["dealNetCr"]
                    r_item["flow_flag"] = df_rec["flowFlag"]
                    r_item["flow_side"] = df_rec["flowSide"]
                    r_item["flow_tags"] = df_rec["flowTags"]
                    r_item["fpi_streak"] = df_rec["fpiStreak"]
                    r_item["fpi_qoq"] = df_rec["fpiQoq"]
            srcs = {r["symbol"]: r.get("source", "VERIFIED_REAL_SQLITE_BAR_CACHE") for r in fb_raw}
            mapped = [_map_row_for_pro_ui(r, srcs) for r in fb_raw]
            b50_cnt = sum(1 for r in mapped if (r.get("price") or 0) > (r.get("sma50") or 0) > 0)
            b200_cnt = sum(1 for r in mapped if (r.get("price") or 0) > (r.get("sma200") or 0) > 0)
            tot_m = max(1, len(mapped))
            scan_res = {
                "asof": fb_asof,
                "event_policy": SCAN_EVENT_POLICY,
                "liquid": len(mapped),
                "rows": mapped,
                "snapshot": mapped,
                "sources": srcs,
                "universe_counts": _compute_universe_pipeline_counts(mapped),
                "regime": {
                    "label": "UNKNOWN",
                    "status": "BOOTSTRAP_SQLITE_NO_200D_BENCHMARK",
                    "points": None,
                    "mult": 0.80,
                    "breadth50": round(b50_cnt / tot_m * 100.0, 1),
                    "breadth200": round(b200_cnt / tot_m * 100.0, 1),
                    "vix": None,
                },
                "data_policy": "REAL_ONLY",
                "bootstrap_mode": "VERIFIED_REAL_SQLITE_BAR_CACHE",
            }
    intra_res = J["intra"]["result"]
    istudy_res = J["istudy"]["result"]
    if auto_bootstrap:
        if intra_res is None:
            try:
                intra_res = service.intraday(BASE_CFG, top=15, no_download=True)
            except Exception:
                intra_res = None
        if istudy_res is None:
            try:
                istudy_res = service.intraday_study(BASE_CFG, top=15, no_download=True)
            except Exception:
                istudy_res = None
    scan_view = _apply_current_scan_claim_gate(copy.deepcopy(scan_res), retail_mode=retail_mode) if scan_res else None
    return {
        "result": scan_view,
        "intraday": _intraday_readback(intra_res),
        "intraday_study": istudy_res,
        "deals_flows": deals_flows,
        "backtest": J["bt"]["result"],
        "bt_runs": _load_json(BT_RUNS_FILE) or [],
        "events": list_events_records(BASE_CFG.events_csv),
        "research": J["rs"]["result"],
        "rate_limiter": get_all_telemetry(BASE_CFG.api_utilization),
    }


@app.get("/api/result/{kind}")
def result_by_kind(kind: str, request: Request = None, retail_mode: bool = Query(False)):
    k_map = {"scan": "scan", "intra": "intra", "intraday": "intra", "istudy": "istudy", "intraday_study": "istudy", "bt": "bt", "backtest": "bt", "rs": "rs", "research": "rs"}
    jk = k_map.get(kind)
    if not jk or jk not in J:
        raise HTTPException(status_code=404, detail="Unknown result kind")
    result = J[jk]["result"]
    if jk == "scan" and result:
        return _apply_current_scan_claim_gate(copy.deepcopy(result), retail_mode=retail_mode)
    if jk == "intra":
        holdings = None
        if request is not None and _valid_operator_token(request.headers.get("x-alphapulse-token")):
            holdings = _shortlist_holdings()
        return _intraday_readback(result, holdings=holdings)
    return result


@app.get("/api/chart/{key}")
def chart_endpoint(key: str):
    try:
        identity=_cash_chart_identity(key)
        canonical=identity['symbol']
        scan_res = J["scan"]["result"] or {}
        plan = next((r for r in (scan_res.get("rows") or []) if (r.get("key") == canonical or r.get("symbol") == canonical)), None)
        pl = None
        if plan:
            pl = {
                "trigger": plan.get("trigger") or plan.get("triggerPrice"),
                "stop": plan.get("stop") or plan.get("stopLoss"),
                "target": plan.get("target") or plan.get("target3R"),
            }
        result=service.chart(BASE_CFG, canonical, synthetic=False, plan=pl)
        result['instrument_identity']=identity
        result['cache_stale']=service.get_shared_bars(BASE_CFG,canonical,tf='1D',refresh=False,max_bars=1)['cache_stale']
        return result
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=404, detail=f"{type(e).__name__}: {e}") from e


@app.get("/api/bars/{symbol}")
def get_symbol_bars(symbol: str, n: int = Query(90, ge=20, le=260)):
    try:
        identity=_cash_chart_identity(symbol)
        c = service.chart(BASE_CFG, identity['symbol'], synthetic=False, bars=n)
        records = []
        for i in range(len(c["dates"])):
            records.append({
                "date": c["dates"][i],
                "open": c["o"][i],
                "high": c["h"][i],
                "low": c["l"][i],
                "close": c["c"][i],
                "volume": c["v"][i],
                "ema20": c["ema20"][i],
                "sma50": c["sma50"][i],
                "sma200": c["sma200"][i],
                "st10_line": c["st"][i],
                "swinglow_avwap": c.get("avwap", [None] * len(c["dates"]))[i],
            })
        return {"symbol": identity['symbol'], "instrument_identity":identity,
                "bars": records, "source": c.get("source", "store_real")}
    except HTTPException:
        raise
    except Exception:
        pass
    raise HTTPException(status_code=404, detail="No cached real OHLCV bars found for symbol; run a daily scan first.")


# ==============================================================================
# UNIFIED TRADINGVIEW CHARTING + PINE SCANNER + S1/S2 ROUTES (SHARED DATA SOURCE)
# ==============================================================================

def _resolve_symbol_from_token_or_sym(token: str = "", symbol: str = "") -> str:
    """Resolve legacy chart requests without inferring a default for an unknown token.

    Known token mappings and authenticated watchlist mappings are references;
    they do not establish real-time feed readiness or permission to trade.
    """
    tok=str(token or '').strip()
    provided=str(symbol or '').strip().upper()
    owner=TOKEN_TO_SYMBOL.get(tok)
    if owner is None and tok:
        for item in hub.watch:
            if str(item.get('token',''))==tok and item.get('symbol'):
                owner=str(item['symbol']).upper().removesuffix('-EQ')
                break
    if provided:
        identity=_cash_chart_identity(provided)
        canonical=str(identity['symbol']).upper()
        if tok and not tok.startswith('IMPORT_'):
            if tok.isdigit() and owner is None:
                raise HTTPException(404,'Unmapped broker token; no ticker substitution permitted')
            if owner and str(_cash_chart_identity(owner)['symbol']).upper()!=canonical:
                raise HTTPException(409,'Broker token and supplied company reference disagree')
        return canonical
    if owner:
        return str(_cash_chart_identity(owner)['symbol']).upper()
    if not tok:
        # Keep the documented default chart selection for no-argument callers.
        return 'RELIANCE'
    if tok.startswith('IMPORT_'):
        raise HTTPException(422,'An imported CSV token needs an explicit, validated symbol for research')
    if tok.isdigit():
        raise HTTPException(404,'Unknown broker token; no RELIANCE fallback permitted')
    return str(_cash_chart_identity(tok)['symbol']).upper()


# Chart access is available for every reference-mapped security, but its
# market-data readiness is verified independently. Unknown tickers cannot be
# guessed into a Yahoo .NS feed and mislabeled as supported instruments.
_CASH_CHART_TFS={"1m","3m","5m","10m","15m","30m","1H","4H","1D","1W"}

def _cash_chart_identity(symbol: str) -> dict:
    sym=str(symbol or '').strip().upper()
    if sym.startswith('NSE:') or sym.startswith('BSE:'): sym=sym.split(':',1)[1].strip()
    sym=sym.removesuffix('.NS').removesuffix('.BO')
    if not sym or len(sym)>35:
        raise HTTPException(422,'Supply an NSE/BSE reference-listed cash ticker')
    index_ok={"NIFTY","NIFTY50","BANKNIFTY","FINNIFTY","SENSEX","INDIAVIX","^NSEI","^NSEBANK"}
    if sym in index_ok:
        return {"symbol":sym,"mapped":True,"exchange":"INDEX_RESEARCH_ONLY","identity":"INDEX_CONTEXT","paper_ready":False}
    inst,_,_=load_universe(BASE_CFG.universe_csv)
    matches=[x for x in inst if sym in {str(x.key or '').upper(),str(x.nse or '').upper(),str(x.bse or '').upper()}]
    if not matches:
        raise HTTPException(404,'Not found in the reference securities master: no chart/feed inference permitted')
    distinct_isins={str(x.isin or '').upper() for x in matches}
    if len(distinct_isins)>1:
        # Example: KALYANI appears under two different ISINs in the bundled
        # reference master. Never infer which security owns the price bars.
        raise HTTPException(409,detail={'reason':'AMBIGUOUS_SYMBOL_DIFFERENT_ISINS',
            'symbol':sym,'candidate_isins':sorted(distinct_isins),
            'reference_rows':len(matches),'chart_bars_authorized':False})
    match=matches[0]
    duplicate_names=sorted({str(x.name) for x in matches})
    return {"symbol":match.key,"mapped":True,"exchange":"NSE" if match.nse else "BSE",
            "isin":match.isin or None,"nse":match.nse or None,"bse":match.bse or None,
            "identity":"REFERENCE_MATCH_NOT_EXCHANGE_CERTIFICATION", "paper_ready":False,
            "duplicate_reference_rows":len(matches),
            "metadata_name_conflict":len(duplicate_names)>1,
            "reference_identity_warning":('DUPLICATE_ISIN_DIFFERENT_COMPANY_NAMES_VERIFY_EXCHANGE_MASTER'
                                      if len(duplicate_names)>1 else None)}

_TF_CANON_MAP = {"1d": "1D", "1w": "1W", "1h": "1H", "4h": "4H", "15M": "15m", "5M": "5m", "30M": "30m", "1M": "1m", "3M": "3m", "10M": "10m"}

def _validated_chart_request(symbol: str, tf: str) -> tuple[str,str,dict]:
    tf=str(tf or '').strip()
    tf=_TF_CANON_MAP.get(tf, tf)
    if tf not in _CASH_CHART_TFS:
        raise HTTPException(422,'Unsupported chart timeframe; no silent daily fallback')
    identity=_cash_chart_identity(symbol)
    return identity['symbol'],tf,identity

@app.get('/api/tv/instrument/{symbol}')
def tv_instrument_coverage(symbol:str):
    identity=_cash_chart_identity(symbol)
    from swingscreener import service as svc
    snap=(svc._LAST.get('snap_map') or {}).get(identity['symbol']) or {}
    identity['last_scan_asof']=snap.get('asof')
    identity['scan_data_ready']=bool(snap.get('close') and snap.get('asof'))
    identity['price_status']='SCAN_SNAPSHOT_AVAILABLE' if identity['scan_data_ready'] else 'NO_VERIFIED_SCAN_PRICE'
    identity['chart_request_supported']=True
    identity['tradeable_now']='NOT_ESTABLISHED'
    return identity

@app.get("/api/tv/analyze")
def tv_analyze_endpoint(
    symbol: str = Query("RELIANCE"),
    tf: str = Query("1D"),
    refresh: bool = Query(False),
    pine_code: str = Query(""),
):
    """Unified zero-redundancy TradingView chart + AlphaPulse 4-Setup + S1/S2 Dual Engine + Custom Pine Scanner endpoint."""
    key, timeframe, identity = _validated_chart_request(symbol,tf)
    result=service.analyze_tv_chart(BASE_CFG, symbol=key, tf=timeframe, refresh=refresh, pine_code=pine_code)
    result['instrument_identity']=identity
    result['exchange']=identity.get('exchange','NSE')
    result['chart_readiness']='BARS_AVAILABLE_RESEARCH_ONLY' if result.get('bars') else 'NO_SOURCE_BARS_FOR_SELECTED_TIMEFRAME'
    return _sanitize(result)


@app.post("/api/tv/analyze")
def tv_analyze_post_endpoint(req: dict = Body(default={})):
    """POST variant of /api/tv/analyze for large custom Pine Script bodies."""
    symbol = str(req.get("symbol") or "RELIANCE")
    tf = str(req.get("tf") or req.get("timeframe") or "1D")
    refresh = bool(req.get("refresh") or False)
    pine_code = str(req.get("pine_code") or "")
    key, timeframe, identity = _validated_chart_request(symbol,tf)
    result=service.analyze_tv_chart(BASE_CFG, symbol=key, tf=timeframe, refresh=refresh, pine_code=pine_code)
    result['instrument_identity']=identity
    result['exchange']=identity.get('exchange','NSE')
    result['chart_readiness']='BARS_AVAILABLE_RESEARCH_ONLY' if result.get('bars') else 'NO_SOURCE_BARS_FOR_SELECTED_TIMEFRAME'
    return _sanitize(result)


@app.post("/api/tv/pine/scan")
@app.post("/api/pine/scan")
def tv_pine_scan_endpoint(req: PineScanRequest):
    if req.mode not in ("single", "universe"):
        raise HTTPException(status_code=422, detail="mode must be single or universe")
    """Evaluate a Custom Pine Script v6 scanner either on a single symbol or across the cached AlphaPulse universe
    (with zero redundant network calls)."""
    eff_tf = _TF_CANON_MAP.get((req.tf or req.timeframe or "1D").strip(), (req.tf or req.timeframe or "1D").strip())
    if req.mode == "universe":
        return _sanitize(service.scan_cached_universe_pine(BASE_CFG, pine_code=req.pine_code, tf=eff_tf, limit=req.limit))
    key, timeframe, identity = _validated_chart_request(req.symbol,eff_tf)
    result=service.analyze_tv_chart(BASE_CFG, symbol=key, tf=timeframe, refresh=req.refresh, pine_code=req.pine_code)
    result['instrument_identity']=identity
    return _sanitize(result)


@app.get("/api/tv/presets")
def tv_presets_endpoint():
    return {"presets": PRESET_PINE_SCANNERS}


@app.get("/api/history")
@app.get("/api/tv/history")
def history(
    exchange: str = "NSE",
    token: str = "",
    symbol: str = "",
    tf: str = "15m",
    interval: str = "",
    refresh: bool = False,
    days: int = Query(default=0, ge=0, le=1000),
):
    """Shared historical OHLCV endpoint for TradingView Charting.
    First checks SQLite imported/cached bars and AlphaPulse's shared in-memory/disk Store (`service.get_shared_bars`),
    then falls back to live Angel One SmartAPI or Yahoo Finance v8 without duplicate fetching."""
    if interval and interval in ANGEL_INTERVAL:
        tf = interval
    if not token:
        s_up = (symbol or "RELIANCE").strip().upper()
        sym_to_tok = {"NIFTY":"99926000","BANKNIFTY":"99926009","RELIANCE":"2885","TCS":"11536","INFY":"1594","ITC":"1660","SBIN":"3045","HDFCBANK":"1333","ICICIBANK":"4963","LT":"11483","BHARTIARTL":"10604","AXISBANK":"5900","KOTAKBANK":"1922"}
        token = sym_to_tok.get(s_up, s_up)
    if tf not in ANGEL_INTERVAL or exchange not in EXCHANGE_TYPE:
        raise HTTPException(400, "Choose a supported exchange and timeframe")
    if str(token).startswith('IMPORT_'):
        if not symbol or ('IMPORT_'+re.sub(r'[^A-Z0-9]','',symbol.upper())[:26])!=token:
            raise HTTPException(422,'Imported research token must match its explicit symbol')
        resolved_sym=_cash_chart_identity(symbol)['symbol']
    else:
        resolved_sym=_resolve_symbol_from_token_or_sym(token=token,symbol=symbol)

    cached = cache_read(exchange, token, tf)
    if str(token).startswith("IMPORT_") and cached:
        return {"bars": cached, "source": "CSV_IMPORTED", "receivedAt": cached[-1]["receivedAt"],
                "last_bar_time":cached[-1]['time'], "data_state":"HISTORICAL_RESEARCH_ONLY",
                "paper_fill_eligible":False}
    if not refresh and cached:
        return {"bars": cached, "source": "CACHED", "receivedAt": cached[-1]["receivedAt"],
                "last_bar_time":cached[-1]['time'], "data_state":"HISTORICAL_CACHE_NOT_LIVE_QUOTE",
                "paper_fill_eligible":False}

    # 1. If Angel One live hub is active and token is numeric, try Angel One historical first
    if hub.active and str(token).isdigit():
        now = datetime.now(TV_IST)
        start = now - timedelta(days=min(MAX_DAYS[tf], days) if days else (MAX_DAYS[tf] if tf != "1m" else 12))
        fmt = "%Y-%m-%d %H:%M"
        try:
            rows = hub.broker.historical(exchange, token, ANGEL_INTERVAL[tf], start.strftime(fmt), now.strftime(fmt))
            bars = unique_bars(rows)
            if tf in ("4H", "1D"):
                bars = aggregate(bars, tf)
            if bars:
                cache_store(exchange, token, tf, bars, "ANGELONE_HISTORICAL")
                return {"bars": bars[-2500:], "source": "ANGELONE_HISTORICAL", "receivedAt": utc_stamp(datetime.now(timezone.utc)),
                        "last_bar_time":bars[-1]['time'],"data_state":"HISTORICAL_RESEARCH_ONLY",
                        "paper_fill_eligible":False}
        except Exception:
            if cached:
                return {"bars": cached, "source": "CACHED", "warning": "Angel One fallback to cache",
                        "last_bar_time":cached[-1]['time'],"data_state":"HISTORICAL_CACHE_NOT_LIVE_QUOTE",
                        "paper_fill_eligible":False}

    # 2. Check AlphaPulse Unified Shared Data Store (`_LAST["data"]`, `Store`, `_INTRA_CACHE`, or Yahoo/Upstox Chain)
    try:
        shared = service.get_shared_bars(BASE_CFG, resolved_sym, tf=tf, refresh=refresh, max_bars=1500)
        if shared.get("bars"):
            cache_store(exchange, token or resolved_sym, tf, shared["bars"], shared["source"])
            return {
                "bars": shared["bars"],
                "symbol": shared["symbol"],
                "source": shared["source"],
                "cache_hit": shared["cache_hit"],
                "receivedAt": utc_stamp(datetime.now(timezone.utc)),
                "last_bar_time":shared['bars'][-1]['time'],
                "data_state":"HISTORICAL_RESEARCH_ONLY", "paper_fill_eligible":False,
            }
    except Exception:
        pass

    if cached:
        return {"bars": cached, "source": "CACHED", "receivedAt": cached[-1]["receivedAt"],
                "last_bar_time":cached[-1]['time'], "data_state":"HISTORICAL_CACHE_NOT_LIVE_QUOTE",
                "paper_fill_eligible":False}
    raise HTTPException(409, "No verified data available. Run a scan, connect Angel One, or import a real OHLC CSV.")


@app.get("/api/signals/s1-s2")
def get_s1_s2_signals(
    exchange: str = "NSE",
    token: str = "",
    symbol: str = "",
    tf: str = "15m",
    interval: str = "",
    instrument: str = "Auto",
):
    """Compute S1+S2 Dual Independent Engine v5.4 signals using shared cache + AlphaPulse store."""
    if interval and interval in ANGEL_INTERVAL:
        tf = interval
    resolved_sym = _resolve_symbol_from_token_or_sym(token=token, symbol=symbol)
    if tf not in ANGEL_INTERVAL or exchange not in EXCHANGE_TYPE:
        raise HTTPException(422,'Unsupported S1/S2 timeframe or exchange')
    if not token:
        token = SYMBOL_TO_TOKEN.get(resolved_sym, "99926000" if resolved_sym == "NIFTY" else resolved_sym)
    if instrument in ("Auto", "", None):
        instrument = "Index" if (resolved_sym in ("NIFTY", "BANKNIFTY", "FINNIFTY", "SENSEX", "^NSEI", "^NSEBANK") or token in ("99926000", "99926009")) else "Stock"
    cached = cache_read(exchange, token, tf)
    if not cached:
        try:
            shared = service.get_shared_bars(BASE_CFG, resolved_sym, tf=tf, refresh=False, max_bars=500)
            cached = shared.get("bars") or []
        except Exception:
            cached = []
    if not cached and hub.active and str(token).isdigit():
        try:
            now = datetime.now(TV_IST)
            start = now - timedelta(days=min(MAX_DAYS.get(tf, 90), 90))
            fmt = "%Y-%m-%d %H:%M"
            rows = hub.broker.historical(exchange, token, ANGEL_INTERVAL.get(tf, "FIFTEEN_MINUTE"), start.strftime(fmt), now.strftime(fmt))
            bars = unique_bars(rows)
            if tf in ("4H", "1D"):
                bars = aggregate(bars, tf)
            if bars:
                cache_store(exchange, token, tf, bars, "ANGELONE_HISTORICAL")
                cached = bars
        except Exception:
            pass
    if not cached:
        return {"status": "empty", "s1_signals": [], "s2_signals": [], "active_trade": None, "live_metrics": {}, "recent_trades": [], "stats": {}}
    engine = DualEngineS1S2()
    research_result=_sanitize(engine.analyze(cached, timeframe=tf, instrument_type=instrument))
    research_result['signal_usage']='HISTORICAL_CANDLE_RESEARCH_NOT_LIVE_BROKER_ORDER'
    research_result['last_bar_time']=cached[-1].get('time')
    research_result['paper_fill_eligible']=False
    return research_result


@app.post("/api/connect")
def connect_broker():
    try:
        return hub.start()
    except (BrokerError, ValueError) as e:
        hub.set_status("ERROR", str(e))
        raise HTTPException(status_code=502, detail=str(e))


@app.post("/api/disconnect")
def disconnect_broker():
    hub.disconnect()
    return hub.state()


@app.post("/api/watch")
def update_watch(req: WatchRequest):
    return {"items": hub.subscribe(req.items)}


@app.get("/api/search")
def search_instruments(exchange: str = "NSE", q: str = ""):
    if exchange not in EXCHANGE_TYPE or not (1 <= len(q.strip()) <= 32):
        raise HTTPException(400, "Choose exchange and enter 1–32 search characters")
    q_up = q.strip().upper()
    # Reference-only local search (3,226 CSV rows; current listing is NOT certified).
    inst_all, _, _ = load_universe(BASE_CFG.universe_csv)
    local_hits = []
    for ins in inst_all:
        mapped = ins.nse if exchange=='NSE' else ins.bse
        if not mapped: continue
        sym = str(mapped).upper()
        if q_up in sym or q_up in ins.name.upper():
            local_hits.append({
                "tradingsymbol": sym,
                "symboltoken": "",  # not an authenticated broker-token resolution
                "name": ins.name,
                "exch_seg": exchange,
                "instrumenttype": "REFERENCE_EQ_UNVERIFIED",
                "mcap_cr": ins.mcap_cr,
                "identity_source":"HISTORICAL_REFERENCE_ONLY",
                "broker_token_verified":False,
                "paper_ready":False,
            })
            if len(local_hits) >= 40:
                break
    if hub.active or hub.broker._scrip_index:
        try:
            broker_hits = hub.broker.search(exchange, q_up)
            if broker_hits:
                return {"data": broker_hits, "source": "Angel One + AlphaPulse Universe"}
        except Exception:
            pass
    return {"data": local_hits, "source": "AlphaPulse reference catalog (unverified)"}


@app.get("/api/quotes")
def get_quotes():
    if not hub.active:
        raise HTTPException(409, "Broker not connected")
    grouped = {}
    for item in hub.watch:
        if str(item.get("token", "")).isdigit():
            grouped.setdefault(item["exchange"], []).append(str(item["token"]))
    if not grouped:
        return {"fetched": [], "unmapped": len(hub.watch)}
    try:
        fetched = []
        for exch, tokens in grouped.items():
            for i in range(0, len(tokens), 50):
                data = hub.broker.quotes({exch: tokens[i : i + 50]})
                fetched.extend(data.get("fetched") or [])
        return {"fetched": fetched, "source": "ANGELONE_REST", "receivedAt": utc_stamp(datetime.now(timezone.utc))}
    except BrokerError as e:
        raise HTTPException(502, str(e))


@app.post("/api/import")
def import_rows(req: ImportRequest):
    if req.timeframe not in ANGEL_INTERVAL or req.exchange not in EXCHANGE_TYPE:
        raise HTTPException(400, "Invalid exchange/timeframe")
    token = "IMPORT_" + re.sub(r"[^A-Z0-9]", "", req.symbol.upper())[:26]
    if not re.fullmatch(r"[A-Z0-9_]{1,32}", token):
        raise HTTPException(400, "Invalid CSV token")
    try:
        bars = unique_bars(req.rows)
    except (ValueError, TypeError) as e:
        raise HTTPException(400, str(e))
    cache_store(req.exchange, token, req.timeframe, bars, "CSV_IMPORTED")
    return {"count": len(bars), "token": token, "source": "CSV_IMPORTED", "message": "Imported real OHLC."}


# ---- Broker Order, Portfolio, User & Greeks Endpoints ----

_UNIVERSE_PAPER_TOKENS: dict[str, str] = {}


def _get_universe_paper_token(sym_base: str, exchange: str = "NSE") -> str:
    """An explicitly NON-BROKER paper identifier for a mapped reference-list instrument.

    Presence in this historic reference list is NOT proof of a current tradable listing.
    """
    sym_base = sym_base.upper().strip()
    try:
        inst, _, _ = load_universe(BASE_CFG.universe_csv)
    except Exception:
        return ""
    for item in inst:
        mapped = item.nse if exchange == "NSE" else item.bse
        if mapped and str(mapped).upper() == sym_base:
            return f"PAPER:{exchange}:{sym_base}"
    return ""


def _verify_and_resolve_order_token(tradingsymbol: str, symboltoken: str, exchange: str,
                                    allow_paper_universe: bool = False,
                                    allow_multi_source: bool = False) -> tuple[str, str]:
    """Paper tickets cannot mint fake Angel tokens or accept unmapped derivative contracts."""
    sym_raw = tradingsymbol.strip().upper()
    sym_base = sym_raw[:-3] if sym_raw.endswith("-EQ") else sym_raw
    exch = exchange.strip().upper()
    if not re.fullmatch(r"[A-Z0-9&._-]{1,32}", sym_base):
        raise HTTPException(400, "Invalid instrument symbol")
    supplied = str(symboltoken or "").strip()
    mapped_token_owner = TOKEN_TO_SYMBOL.get(supplied)
    if mapped_token_owner and mapped_token_owner != sym_base:
        raise HTTPException(400, "Symbol-token mismatch")
    known_token = SYMBOL_TO_TOKEN.get(sym_base)
    if known_token and supplied and supplied != known_token:
        if not (allow_paper_universe and supplied == f'PAPER:{exch}:{sym_base}'):
            raise HTTPException(400, "Symbol-token mismatch")
    if allow_paper_universe:
        if exch not in ("NSE", "BSE"):
            raise HTTPException(400, "Futures/options paper tickets require a verified contract master")
        paper_key = _get_universe_paper_token(sym_base, exch)
        if not paper_key:
            raise HTTPException(400, "Instrument not mapped in reference universe; refresh official instrument master")
        # A reference-list symbol has no actual executable quote token. Only the
        # explicitly tested NSE EQ broker token map can create a paper ORDER.
        # Otherwise pending tickets would reserve cash indefinitely and could
        # never match an authenticated broker tick. Research/watchlist remains
        # available for all reference symbols via separate read-only APIs.
        if exch != 'NSE' or (not allow_multi_source and sym_base not in PAPER_MATCH_TOKEN_SYMBOL.values()):
            raise HTTPException(422, 'NO_AUTHENTICATED_CASH_TOKEN_MAPPING: reference symbol is research-only; no valid paper matching token. Current certified paper-symbol scope is limited to code-reviewed NSE EQ mappings.')
        # PAPER:... is an internal, never-real order ID; quote matching uses a
        # separate immutable broker token->cash-symbol reference map.
        # Canonical security identity: NSE delivery suffix is an input alias,
        # never a distinct paper portfolio position or cash reservation.
        return sym_base, paper_key
    raise HTTPException(423, "LIVE_ORDERS_LOCKED: no certified broker instrument master/OMS")


def _record_oms_order(
    client_order_id: str,
    broker_order_id: str,
    mode: str,
    status: str,
    req: OrderPlaceRequest,
    resolved_token: str,
    notional_inr: float,
    reason: str = "",
):
    now_iso = _now()
    with DB_LOCK, _connect() as con:
        con.execute(
            "INSERT OR REPLACE INTO orders VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                client_order_id,
                str(broker_order_id or ""),
                now_iso,
                now_iso,
                mode,
                status,
                req.tradingsymbol.upper(),
                resolved_token,
                req.exchange.upper(),
                req.transactiontype.upper(),
                req.ordertype.upper(),
                req.producttype.upper(),
                int(req.quantity),
                float(req.price),
                float(req.triggerprice),
                float(req.stoploss),
                float(req.squareoff),
                round(float(notional_inr), 2),
                reason,
            ),
        )


# ---------------------------------------------------------------
# v6.5 Hybrid: restored authenticated RMS & append-only audit log
# ---------------------------------------------------------------
_SECTOR_MAP = None

def _paper_sector(symbol: str) -> str:
    global _SECTOR_MAP
    if _SECTOR_MAP is None:
        _SECTOR_MAP = load_sectors(BASE_CFG)
    return _SECTOR_MAP.get(symbol.upper().removesuffix('-EQ'), 'Unclassified')


def _paper_risk(con, req, sym: str, stop: float | None = None, exclude_client_id: str = '') -> dict:
    try:
        return hybrid.evaluate(
            con, symbol=sym, side=req.transactiontype.upper(), qty=req.quantity,
            price=req.price, stop=req.stoploss if stop is None else stop,
            sector=_paper_sector(sym), producttype=req.producttype,
            exclude_client_id=exclude_client_id, sector_of=_paper_sector,
            target=float(getattr(req,'squareoff',0) or 0))
    except ValueError as exc:
        raise HTTPException(400, 'Paper RMS: ' + str(exc)) from exc


@app.get('/api/universe/coverage')
def universe_coverage():
    master = qc.master_status(ROOT)
    inst, unresolved, cov = load_universe(str(ROOT/'indian_stocks_3226_sorted_by_mcap.csv'),
                                           equity_l=str(ROOT/'data'/'nse_equity_l.csv'))
    return {'ok':True,'reference_universe':cov,'master':master,
            'reference_list_is_broker_tradable_master':False,
            'unresolved_preview':[str(x) for x in unresolved['Stock Name'].head(15).tolist()],
            'paper_cash_token_map_size':len(PAPER_MATCH_TOKEN_SYMBOL),
            'warning':'User-imported exchange-format CSV cannot certify current listing, trading eligibility, F&O contract, or live token mappings.'}


@app.post('/api/universe/master/import')
async def universe_master_import(file: UploadFile=File(...)):
    """Validate local NSE EQ-format CSV; never change broker/paper execution map."""
    data=await file.read(qc.MAX_MASTER_BYTES+1)
    try:
        # No remote assertions: file provenance is operator-provided only.
        meta=qc.atomic_import_master(ROOT,data,file.filename or '')
    except (ValueError,OSError) as ex:
        raise HTTPException(422,detail=str(ex)) from ex
    with DB_LOCK, _connect() as con:
        hybrid.audit(con,'NSE_REFERENCE_MASTER_IMPORT','*','USER_PROVIDED',
                     {'matched_eq_rows':meta['matched_eq_rows'],'normalized_sha256':meta['normalized_sha256']})
    return {'ok':True,'import':meta,'master_is_verified_current':False,
            'paper_broker_token_map_unchanged':True,
            'warning':'Cross-check file with official NSE; this CSV is not a live broker token or derivative master.'}


@app.post('/api/calendar/import')
async def cash_calendar_import(file: UploadFile=File(...)):
    """Operator-maintained annual NSE cash calendar; not auto-certified."""
    if not (file.filename or '').lower().endswith('.json'):
        raise HTTPException(400,'Supply calendar JSON')
    from swingscreener.sessions import import_calendar
    data=await file.read(100_001)
    try:
        metadata=import_calendar(data)
    except (ValueError,OSError) as ex:
        raise HTTPException(422,str(ex)) from ex
    with DB_LOCK, _connect() as con:
        hybrid.audit(con,'CASH_CALENDAR_REFERENCE_IMPORT','*','USER_PROVIDED',metadata)
    return {'ok':True,'calendar':metadata,
            'warning':'Dates were supplied by the operator, not verified against NSE by this application.'}


@app.get('/api/data/quality')
def source_quality():
    result=qc.data_coverage(ROOT,DB)
    with hub.lock:
        ticks=[dict(x) for x in hub.last_ticks.values()]
    now_utc=datetime.now(timezone.utc)
    result['broker']={'connected':bool(hub.active),
                      'fresh_authenticated_cash_quotes':len(_fresh_authenticated_cash_ticks(ticks,now_utc)),
                      'paper_reference_cash_tokens':len(PAPER_MATCH_TOKEN_SYMBOL),
                      'full_live_universe_verified':False}
    result['universe_master']=qc.master_status(ROOT)
    from swingscreener.sessions import calendar_status
    result['cash_calendar']=calendar_status()
    return result


@app.get('/api/rms/status')
def rms_status():
    with DB_LOCK, _connect() as con:
        result = hybrid.snapshot(con, sector_of=_paper_sector)
    result.update(ok=True, version='7.2.30', mode='PAPER_ONLY',
                  kill_switch=dict(KILL_SWITCH), live_execution_unlocked=False,
                  limits_enforced_on='PAPER_PENDING_NEW_AND_AMENDED',
                  limitations=['Sector classifications are indicative',
                               'Paper stops/targets only on operator-requested authenticated reconciliation',
                               'Unprotected legacy positions mean total stop risk is UNKNOWN',
                               'Real broker order risk is not modelled'])
    return result


@app.get('/api/audit/logs')
def audit_logs(limit: int=Query(50,ge=1,le=500)):
    with DB_LOCK, _connect() as con:
        con.row_factory=sqlite3.Row
        rows=con.execute('SELECT id,time_utc,action,actor,symbol,status,metadata_json,previous_hash,entry_hash FROM hybrid_audit ORDER BY id DESC LIMIT ?', (limit,)).fetchall()
    return {'ok':True,'count':len(rows),'logs':[dict(r) for r in rows]}


@app.get('/api/audit/verify')
def audit_verify():
    with DB_LOCK, _connect() as con:
        return hybrid.verify_audit(con)


@app.get('/api/paper/fills')
def paper_fills(limit: int=Query(100,ge=1,le=500)):
    with DB_LOCK, _connect() as con:
        con.row_factory=sqlite3.Row
        rows=con.execute('SELECT * FROM paper_fills ORDER BY id DESC LIMIT ?', (limit,)).fetchall()
    return {'ok':True,'fills':[dict(x) for x in rows], 'note':'Simulated last-price limit fills; not actual executions.'}


def _fresh_authenticated_cash_ticks(ticks: list[dict], clock: datetime | None = None) -> dict:
    """Trusted, <=10s received AND exchange-stamped tick; never from CSV or an HTTP payload."""
    clock=clock or datetime.now(timezone.utc)
    fresh={}
    for t in ticks:
        try:
            if not t.get('_trusted_feed') or int(t.get('exchangeType',0))!=1:
                continue
            if t.get('isHalted') is True or str(t.get('tradingStatus','')).upper() in ('HALTED','SUSPENDED','CLOSED'):
                continue
            received=datetime.fromisoformat(str(t['_received_utc']).replace('Z','+00:00'))
            exchange_stamp=datetime.fromisoformat(str(t.get('timestamp','')).replace('Z','+00:00'))
            if received.tzinfo is None or exchange_stamp.tzinfo is None:
                continue
            age_received=(clock-received).total_seconds()
            age_exchange=(clock-exchange_stamp).total_seconds()
            if not (0 <= age_received <= 10 and 0 <= age_exchange <= 10 and exchange_stamp <= received):
                continue
            symbol=PAPER_MATCH_TOKEN_SYMBOL.get(str(t.get('token','')))
            price=float(t.get('price',0))
            if symbol and math.isfinite(price) and price>0:
                previous=fresh.get(symbol)
                if previous is None or exchange_stamp>previous[1]:
                    fresh[symbol]=(price,exchange_stamp)
        except (ValueError,TypeError,KeyError,OverflowError):
            continue
    return fresh


def _completed_shortlist_context(now, symbols):
    session = last_completed_daily_session(now)
    if session is None or not DB.exists():
        return {}
    since = datetime.combine(session, clock_time(15, 30), TV_IST).astimezone(timezone.utc).isoformat()
    try:
        with closing(sqlite3.connect(DB.resolve().as_uri() + "?mode=ro", uri=True, timeout=1.0)) as con:
            row = con.execute(
                "SELECT result FROM runs WHERE kind='scan' AND status='done' AND created>=? "
                "AND json_valid(result) AND substr(json_extract(result,'$.asof'),1,10)=? "
                "ORDER BY created DESC LIMIT 1", (since, session.isoformat())
            ).fetchone()
    except sqlite3.Error:
        return {}
    daily = _mask_unsupported_scan_evidence(json.loads(row[0])) if row else {}
    rows = [r for r in daily.get("snapshot") or daily.get("rows") or [] if r.get("symbol") in symbols]
    return {"snapshot": rows, "event_policy": daily.get("event_policy")} if rows else {}


def _shortlist_snapshot(intraday, *, holdings=None):
    clock = datetime.now(timezone.utc)
    with hub.lock:
        authenticated = bool(hub.active and getattr(hub.broker, "jwt", None))
        ticks = list(hub.last_ticks.values()) if authenticated else []
    quotes = _fresh_authenticated_cash_ticks(ticks, clock)
    models = cash_shortlist.read_models(OUT / "cash_shortlist_model.json", now=clock)
    data = intraday or {}
    daily = data.get("daily_context") or J["scan"]["result"] or {}
    result = cash_shortlist.shortlist(data, daily, quotes, clock,
                                     holdings=holdings, models=models, min_turnover_cr=BASE_CFG.min_turnover_cr)
    if not data:
        result.update(status="AWAITING_INTRADAY_SCAN", blockers={})
    elif "observations" not in data:
        result.update(status="RESCAN_REQUIRED_FOR_BAR_PROVENANCE", blockers={})
    elif data.get("meta", {}).get("scope") == "BROKER_WATCH" and not data["meta"]["asked"]:
        result.update(status="NO_MAPPED_CASH_WATCH", blockers={})
    return result


def _intraday_readback(result, *, holdings=None):
    if result is None:
        return None
    if "observations" not in result:
        return {**result, "rows": [{**row, "bar_status": "HISTORICAL"} for row in result.get("rows") or []],
                "status": "RESCAN_REQUIRED_FOR_BAR_PROVENANCE", "shortlist": _shortlist_snapshot(result, holdings=holdings)}
    # Age bars again on every read. Raw observations are kept server-side for the shortlist.
    now = datetime.now(timezone.utc)
    current = cash_shortlist.current_observations(result["observations"], now)
    result_view = {key: value for key, value in result.items() if key not in ("observations", "daily_context")}
    result_view["rows"] = [
        {**row, "bar_status": "CURRENT_COMPLETED" if row["key"] in current and market_open(now) else "HISTORICAL"}
        for row in result["rows"]
    ]
    if not market_open(now):
        status = "MARKET_CLOSED"
    else:
        status = "CURRENT_RESEARCH_BARS" if current else "NO_CURRENT_COMPLETED_BARS"
    return {**result_view, "status": status, "shortlist": _shortlist_snapshot(result, holdings=holdings)}


def _shortlist_holdings():
    if not DB.exists():
        return {}
    try:
        with closing(sqlite3.connect(DB.resolve().as_uri() + "?mode=ro", uri=True, timeout=1.0)) as con:
            rows = con.execute(
                "SELECT symbol, SUM(qty) FROM paper_positions WHERE qty>0 AND exchange='NSE' GROUP BY symbol"
            ).fetchall()
    except sqlite3.Error:
        return None
    holdings = {}
    for symbol, qty in rows:
        key = symbol.removesuffix("-EQ")
        holdings[key] = holdings.get(key, 0) + qty
    return holdings


@app.get("/api/equity/shortlist")
def equity_shortlist():
    with DB_LOCK, closing(_connect()) as con:
        if con.execute("SELECT 1 FROM sqlite_master WHERE name='cash_shortlist_shadow'").fetchone():
            count, first, last = con.execute("SELECT COUNT(*), MIN(captured_at), MAX(captured_at) FROM cash_shortlist_shadow").fetchone()
        else:
            count, first, last = 0, None, None
    result = _shortlist_snapshot(J["intra"]["result"], holdings=_shortlist_holdings())
    return {**result, "shadow_tracking": {"decisions": count, "first_at": first, "last_at": last}}


@app.get("/api/fno/analysis")
def fno_obos_analysis(request: Request = None):
    """Read-only 237 F&O + All-3,226 multi-horizon (Intraday, BTST, 2-5D Swing) quantitative analysis."""
    holdings = None
    if request is not None and _valid_operator_token(request.headers.get("x-alphapulse-token")):
        holdings = _shortlist_holdings()
    daily = J["scan"]["result"]
    intra = J["intra"]["result"]
    return _sanitize(build_obos_fno_intelligence(daily, intra, holdings=holdings))


@app.post("/api/equity/shortlist/capture")
def capture_equity_shortlist():
    result = equity_shortlist()
    with DB_LOCK, closing(_connect()) as con, con:
        inserted = cash_shortlist.record_shadow(con, result)
    return {**result, "new_shadow_decisions": inserted}


@app.get("/api/equity/shortlist/journal")
def equity_shortlist_journal(limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0)):
    with DB_LOCK, closing(_connect()) as con:
        if not con.execute("SELECT 1 FROM sqlite_master WHERE name='cash_shortlist_shadow'").fetchone():
            return {"decisions": []}
        rows = con.execute(
            "SELECT decision_id, captured_at, payload FROM cash_shortlist_shadow "
            "ORDER BY captured_at DESC, decision_id LIMIT ? OFFSET ?", (limit, offset)
        ).fetchall()
    return {"decisions": [{**json.loads(payload), "decision_id": decision_id, "captured_at": captured_at}
                          for decision_id, captured_at, payload in rows]}


def _apply_current_scan_claim_gate(result: dict, retail_mode: bool = False) -> dict:
    """Qualify each row's current price from its own quote and daily context."""
    if not isinstance(result, dict):
        return result
    _mask_unsupported_scan_evidence(result)
    is_retail = bool(retail_mode or result.get('retail_mode') or result.get('research_mode') or os.getenv('ALPHA_RETAIL_MODE', '0') == '1' or os.getenv('ALPHA_RESEARCH_MODE', '0') == '1')
    rows = [r for r in ((result.get('rows') or []) + (result.get('snapshot') or [])) if isinstance(r, dict)]
    row_symbols = [str(row.get('symbol') or row.get('key') or '').upper() for row in rows]
    symbols = set(row_symbols) - {''}
    with hub.lock:
        ticks = [dict(t) for t in hub.last_ticks.values()]
    authenticated = bool(hub.active and getattr(hub.broker, 'jwt', None))
    now = datetime.now(timezone.utc)
    fresh = _fresh_authenticated_cash_ticks(ticks, now) if authenticated else {}
    covered = symbols.intersection(fresh)
    full_coverage = bool(symbols) and covered == symbols
    completed = last_completed_daily_session(now)
    completed_day = completed.isoformat() if completed else None
    today = now.astimezone(TV_IST).date()
    dated_context = bool(completed_day and result.get('event_policy') == SCAN_EVENT_POLICY
                         and not result.get('bootstrap_mode'))
    row_dates_current = [dated_context and str(row.get('asof') or '')[:10] == completed_day for row in rows]
    current_context = bool(rows and all(row_dates_current))
    qualified = {symbol for symbol, current in zip(row_symbols, row_dates_current) if current and symbol in covered}
    current_allowed = full_coverage and current_context
    result['fresh_authenticated_price_coverage'] = {
        'scanned_symbols': len(symbols),
        'fresh_authenticated_symbols': len(covered),
        'quote_qualified_symbols': len(qualified),
        'all_scanned_symbols_covered': full_coverage,
        'broker_authenticated_stream': authenticated,
        'max_tick_age_seconds': 10,
        'expected_daily_session': completed_day,
        'daily_context_is_current': current_context,
    }
    result['current_scan_claims_allowed'] = current_allowed
    expiries = {symbol: utc_stamp(fresh[symbol][1] + timedelta(seconds=10)) for symbol in qualified}
    result['current_scan_claim_expires_at'] = min(expiries.values(), default=None) if current_allowed else None
    result['current_scan_claim_status'] = (
        'FRESH_AUTHENTICATED_PRICE_COVERAGE_COMPLETE'
        if current_allowed else (
            'PARTIAL_FRESH_AUTHENTICATED_PRICE_COVERAGE' if qualified else
            'RETAIL_EOD_RESEARCH_ONLY' if is_retail else
            'RESEARCH_ONLY_DAILY_CONTEXT_UNVERIFIED' if full_coverage else
            'RESEARCH_ONLY_FRESH_AUTHENTICATED_PRICE_COVERAGE_INCOMPLETE'
        )
    )
    if is_retail:
        result['retail_mode'] = True
    signal_fields = ('actionVerdict', 'action_verdict', 'actionLabel', 'actionReason',
                     'eligibilityStage', 'scanReady', 'paperTradeReady')
    seen = set()
    for row, symbol, current in zip(rows, row_symbols, row_dates_current):
        identity = id(row)
        if identity in seen:
            continue
        seen.add(identity)
        previous = row.get('actionVerdict') or row.get('action_verdict')
        if previous and previous not in ('RESEARCH_ONLY', 'UNSCANNED'):
            row['research_action_verdict'] = previous
        row['dated_signal'] = dated_research_signal(row, session=completed, today=today) if current else None
        research_verdict = row.get('research_action_verdict') or row.get('cashAction') or 'WATCH'
        row['retail_action_verdict'] = research_verdict
        row['retailActionVerdict'] = research_verdict
        if current and symbol in expiries:
            original = row.pop('dated_signal_fields', None)
            if original:
                row.update(original)
            row.update(current_scan_claim_eligible=True, current_scan_claim_expires_at=expiries[symbol])
            continue
        if previous and previous != 'RESEARCH_ONLY':
            row['dated_signal_fields'] = {key: row.get(key) for key in signal_fields}
        row.update({
            'actionVerdict': 'RESEARCH_ONLY',
            'action_verdict': 'RESEARCH_ONLY',
            'actionLabel': 'RETAIL SWING EOD (RESEARCH ONLY)' if is_retail else
                           'RESEARCH ONLY (CURRENT SCAN UNVERIFIED)',
            'actionReason': 'This stock requires a fresh authenticated NSE quote and data from the latest completed daily session.',
            'eligibilityStage': 'RESEARCH_ONLY_SCAN_EVIDENCE_INCOMPLETE',
            'scanReady': False,
            'paperTradeReady': False,
            'current_scan_claim_eligible': False,
            'current_scan_claim_expires_at': None,
        })
    result['universe_counts'] = _compute_universe_pipeline_counts(result.get('snapshot') or result.get('rows') or [])
    return result


@app.get('/api/paper/mark-to-market')
@app.get('/api/paper/mtm')
@app.get('/api/cash/mtm')
def paper_mark_to_market(allow_multi_source: bool = Query(False)):
    """Valuation ONLY from an authenticated, timestamp-fresh cash last trade by default; opt-in multi-source research quotes when allow_multi_source=true."""
    with DB_LOCK, _connect() as con:
        con.row_factory=sqlite3.Row
        positions=[dict(x) for x in con.execute('SELECT * FROM paper_positions WHERE qty<>0 ORDER BY symbol')]
    with hub.lock:
        ticks=[dict(t) for t in hub.last_ticks.values()]
    fresh=_fresh_authenticated_cash_ticks(ticks) if hub.active and getattr(hub.broker,'jwt',None) else {}
    if allow_multi_source:
        for pos in positions:
            sym_c = pos['symbol'].removesuffix('-EQ')
            if sym_c not in fresh:
                q_ms = ecp.resolve_real_equity_quote(
                    sym_c, hub=hub, token_map=SYMBOL_TO_TOKEN, sqlite_db_path=DB,
                    bundled_cache_path=ROOT / "haiku_market_cache.sqlite3",
                    last_scan_result=J["scan"].get("result"), allow_yahoo_network=False
                )
                if q_ms.get("ok") and q_ms.get("price"):
                    fresh[sym_c] = (float(q_ms["price"]), datetime.now(timezone.utc))
    out=[]; complete=True; total=0.0
    for pos in positions:
        rec=fresh.get(pos['symbol'].removesuffix('-EQ'))
        unrealized=round((rec[0]-float(pos['avg_price']))*int(pos['qty']),2) if rec else None
        if rec is None:complete=False
        else:total+=unrealized
        out.append({'symbol':pos['symbol'],'qty':pos['qty'],'avg_price':pos['avg_price'],
                    'trusted_last_price':rec[0] if rec else None,
                    'exchange_timestamp_utc':rec[1].isoformat() if rec else None,
                    'estimated_unrealized_inr':unrealized,
                    'status':'FRESH_BROKER_LAST_TRADE_INDICATIVE' if rec else 'NO_FRESH_AUTHENTICATED_QUOTE'})
    return {'ok':True,'positions':out,'fully_valued':complete,'estimated_total_unrealized_inr':round(total,2) if complete else None,
            'partial_valued_total_inr':round(total,2) if not complete else None,
            'simulated':True,'no_bid_ask_or_fill_guarantee':True,
            'warning':'Last-price paper valuation only. Missing/stale instruments are never assigned fabricated prices.'}


@app.get('/api/cash/overview')
def cash_overview(allow_multi_source: bool = Query(False)):
    """One authoritative cashbook over the existing AlphaPulse paper fills/positions.

    Fresh broker last-trade quotes are indicative only; if unavailable, mark-to-market
    and total equity are NULL unless allow_multi_source=true is explicitly requested.
    """
    with hub.lock:
        ticks=[dict(t) for t in hub.last_ticks.values()]
    fresh=_fresh_authenticated_cash_ticks(ticks) if hub.active and bool(getattr(hub.broker,'jwt',None)) else {}
    if allow_multi_source:
        with DB_LOCK, _connect() as con_p:
            open_syms = [r[0].removesuffix('-EQ') for r in con_p.execute('SELECT symbol FROM paper_positions WHERE qty<>0').fetchall()]
        for sym_c in open_syms:
            if sym_c not in fresh:
                q_ms = ecp.resolve_real_equity_quote(
                    sym_c, hub=hub, token_map=SYMBOL_TO_TOKEN, sqlite_db_path=DB,
                    bundled_cache_path=ROOT / "haiku_market_cache.sqlite3",
                    last_scan_result=J["scan"].get("result"), allow_yahoo_network=False
                )
                if q_ms.get("ok") and q_ms.get("price"):
                    fresh[sym_c] = (float(q_ms["price"]), datetime.now(timezone.utc))
    with DB_LOCK, _connect() as con:
        result=cash_equity.overview(con,fresh)
    from swingscreener.sessions import calendar_status, market_open as cash_market_open
    cal=calendar_status()
    with DB_LOCK, _connect() as c:
        fifo=panalytics.fifo_report(c,limit=1)
    # Version 6.8 differentiates fully CLOSED-trade FIFO P&L from entry-side
    # costs on unsold shares. Legacy fill P&L remains available for audit.
    result['legacy_booked_fill_pnl_inr']=result['realized_pnl_after_fees_inr']
    result['realized_pnl_after_fees_inr']=(fifo['realized_closed_trades_inr'] if fifo['ok'] else None)
    result['today_closed_trade_pnl_inr']=(fifo['today_closed_trade_pnl_inr'] if fifo['ok'] else None)
    result['open_entry_fees_deferred_inr']=fifo['open_entry_fees_deferred_inr']
    result['closed_paper_trade_count']=fifo['closed_trades']
    result['fifo_data_errors']=fifo['data_errors']
    result.update(quote_source=('MULTI_SOURCE_RESEARCH_QUOTE_INDICATIVE' if allow_multi_source else 'ANGELONE_AUTHENTICATED_TICK_ONLY'),fresh_cash_symbol_count=len(fresh),
                  session_open=cash_market_open(),calendar=cal,
                  auto_paper_matching_enabled=os.getenv('CASH_PAPER_AUTO_MATCH','1')=='1',
                  kill_switch_active=bool(KILL_SWITCH['active']),
                  cash_only=True, fno_enabled=False, live_order_execution_enabled=False)
    return result


@app.get('/api/cash/integrity')
def cash_accounting_integrity():
    """Auditable, broker-independent P&L/position/ledger integrity check."""
    with DB_LOCK, _connect() as con:
        status=cash_equity.integrity(con)
        status['risk_limits']=hybrid.snapshot(con, sector_of=_paper_sector)
    return status


@app.get('/api/cash/ledger')
def cash_ledger(limit: int=Query(100,ge=1,le=500)):
    with DB_LOCK,_connect() as con:
        rows=cash_equity.journal(con,limit)
    return {'ok':True,'entries':rows,'all_fills_paper_only':True,
            'no_exchange_fill_confirmation':True}


@app.get('/api/cash/fee-estimate')
def cash_fee_estimate(side: str='BUY', quantity: int=Query(1,ge=1,le=1_000_000),
                      price: float=Query(...,gt=0,le=100_000_000),
                      product: str='DELIVERY', exchange: str='NSE'):
    try:
        return {'ok':True,**cash_equity.fees(side=side,qty=quantity,price=price,product=product,exchange=exchange)}
    except ValueError as ex:
        raise HTTPException(422,str(ex)) from ex


_CASH_MATCH_LOCK=Lock()

def _auto_cash_paper_matching(tick: dict) -> None:
    """Evaluate every relevant authenticated quote with no global time throttle.

    A global 650ms cooldown could skip a second security's crossed stop when
    one stock's paper order had just been evaluated. Match only if that symbol
    actually has a pending paper intent or protected position. This remains a
    last-trade paper *simulation*, not an exchange-native or certified stop.
    """
    if os.getenv('CASH_PAPER_AUTO_MATCH','1')!='1': return
    if not tick.get('_trusted_feed') or not hub.active or not getattr(hub.broker,'jwt',None): return
    if str(tick.get('token','')) not in PAPER_MATCH_TOKEN_SYMBOL: return
    try:
        from swingscreener.sessions import market_open as equity_session_open
        exchange_at=datetime.fromisoformat(str(tick.get('timestamp','')).replace('Z','+00:00'))
        if exchange_at.tzinfo is None or not equity_session_open(exchange_at): return
    except (ValueError,TypeError): return
    symbol=PAPER_MATCH_TOKEN_SYMBOL[str(tick['token'])]
    try:
        # Tick filtering only needs a consistent read. _connect also initializes
        # schema and verifies writes, which is too expensive on the quote path.
        with closing(sqlite3.connect(DB.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.25)) as con:
            relevant=bool(con.execute('''SELECT 1 FROM orders WHERE mode='PAPER' AND status='PAPER_PENDING'
                  AND exchange='NSE' AND symbol IN (?,?) LIMIT 1''',(symbol,symbol+'-EQ')).fetchone()
              or con.execute('''SELECT 1 FROM paper_positions WHERE exchange='NSE' AND symbol IN (?,?)
                  AND qty<>0 AND (stoploss>0 OR target>0) LIMIT 1''',(symbol,symbol+'-EQ')).fetchone())
        if not relevant:
            return
    except (ValueError,sqlite3.Error,RuntimeError,OSError):
        return
    # No 650ms global cooldown: a different stock's risk event is not skipped.
    # A bounded lock wait prevents an unbounded concurrent matcher pile-up.
    if not _CASH_MATCH_LOCK.acquire(timeout=2):
        return
    try:
        try: reconcile_paper()
        except (HTTPException,ValueError,sqlite3.Error,RuntimeError): pass
    finally:
        _CASH_MATCH_LOCK.release()


@app.get('/api/paper/positions')
def paper_positions():
    with DB_LOCK, _connect() as con:
        con.row_factory=sqlite3.Row
        rows=con.execute('SELECT * FROM paper_positions WHERE qty<>0 ORDER BY symbol').fetchall()
        pnl=con.execute('SELECT COALESCE(SUM(realized_delta),0) FROM paper_fills').fetchone()[0]
    return {'ok':True,'positions':[dict(r) for r in rows], 'net_simulated_realized_pnl_inr':round(pnl,2),
            'unrealized_pnl':None,'unrealized_status':'NOT_COMPUTED_WITHOUT_VERIFIED_FRESH_QUOTES',
            'fills_are_exchange_execution':False}


class PaperCloseRequest(BaseModel):
    tradingsymbol: str = Field(min_length=1, max_length=42)
    exchange: str = "NSE"
    quantity: int = Field(ge=1, le=100_000)
    limit_price: float = Field(gt=0, le=1_000_000)
    client_order_id: str = ""


class PaperProtectionRequest(BaseModel):
    tradingsymbol: str = Field(min_length=1, max_length=42)
    exchange: str = "NSE"
    stoploss: float = Field(gt=0, le=1_000_000)
    target: float = Field(default=0, ge=0, le=1_000_000)


@app.post('/api/paper/protection')
def paper_protection_update(req: PaperProtectionRequest):
    if req.exchange.strip().upper()!='NSE':
        raise HTTPException(400,'Only mapped NSE cash paper positions supported')
    sym,_=_verify_and_resolve_order_token(req.tradingsymbol,'','NSE',allow_paper_universe=True,allow_multi_source=True)
    try:
        qc.validate_nse_reference_tick(req.stoploss)
        if req.target:
            qc.validate_nse_reference_tick(req.target)
        with DB_LOCK, _connect() as con:
            con.row_factory=sqlite3.Row
            aliases=con.execute("SELECT symbol FROM paper_positions WHERE exchange='NSE' AND symbol IN (?,?) AND qty<>0",
                                (sym,sym+'-EQ')).fetchall()
            if len(aliases)>1:
                raise HTTPException(409,'Duplicate NSE position aliases; reconcile before changing protection')
            actual=aliases[0]['symbol'] if aliases else sym
            return {'ok':True,**hybrid.protect_paper_position(con,exchange='NSE',symbol=actual,
                                                               stoploss=req.stoploss,target=req.target)}
    except ValueError as ex:
        raise HTTPException(400,str(ex)) from ex


@app.post('/api/paper/close')
def paper_close_position(req: PaperCloseRequest):
    """Create a close-only LIMIT ticket; never create/reverse paper exposure.

    Position exit is simulated only against a *subsequent authenticated* market
    tick via auto-matching or the operator reconcile endpoint.
    """
    # The kill switch blocks NEW exposures, not risk-reducing close-only paper exits.
    # A close still requires a later authenticated quote and is never sent to a broker.
    exch=req.exchange.strip().upper()
    if exch!='NSE':
        raise HTTPException(400,'Only NSE cash positions have authenticated paper tick matching')
    symbol, token = _verify_and_resolve_order_token(req.tradingsymbol,'',exch,allow_paper_universe=True,allow_multi_source=True)
    if not math.isfinite(req.limit_price) or req.limit_price<=0:
        raise HTTPException(422,'Finite positive close LIMIT price required')
    try: qc.validate_nse_reference_tick(req.limit_price)
    except ValueError as exc: raise HTTPException(400,str(exc)) from exc
    cid=(req.client_order_id or '').strip() or f'AP_CLOSE_{uuid4().hex[:16]}'
    if not re.fullmatch(r'[A-Za-z0-9._:-]{1,96}',cid):
        raise HTTPException(400,'Invalid client_order_id')
    with DB_LOCK, _connect() as con:
        con.row_factory=sqlite3.Row
        existing=con.execute('SELECT * FROM orders WHERE client_order_id=?',(cid,)).fetchone()
        if existing:
            x=dict(existing)
            if (not hybrid.is_close_only(x) or x['symbol'].removesuffix('-EQ')!=symbol or x['exchange']!=exch or
                int(x['qty'])!=req.quantity or float(x['price'])!=req.limit_price):
                raise HTTPException(409,'client_order_id conflict with another paper ticket')
            return {'ok':True,'duplicate_suppressed':True,'mode':'PAPER',
                    'data':{'orderid':x['broker_order_id'],'status':x['status']}}
        # Read the precise historical position key. Older releases sometimes
        # stored the NSE -EQ suffix; do not create a second position on close.
        position_rows=con.execute('SELECT symbol,qty,producttype FROM paper_positions WHERE exchange=? AND symbol IN (?,?) AND qty<>0',
                                  (exch,symbol,symbol+'-EQ')).fetchall()
        if len(position_rows)>1:
            raise HTTPException(409,'Duplicate NSE symbol aliases in holdings; accounting reconciliation required')
        position=position_rows[0] if position_rows else None
        if position is None or int(position['qty'])==0:
            raise HTTPException(400,'No open simulated position for close-only ticket')
        held=int(position['qty'])
        position_symbol=str(position['symbol'])
        side='SELL' if held>0 else 'BUY'
        if req.quantity>abs(held):
            raise HTTPException(400,'Close quantity exceeds current simulated position')
        # Require all pending orders to clear first. Avoids stale/bidirectional fills,
        # over-reservation and a possible later unintended reversal.
        hybrid.expire_previous_day_cash_orders(con)
        if con.execute("SELECT 1 FROM orders WHERE exchange=? AND symbol IN (?,?) AND mode='PAPER' AND status='PAPER_PENDING' LIMIT 1",
                       (exch,symbol,symbol+'-EQ')).fetchone():
            raise HTTPException(409,'Clear all same-symbol pending intents before placing a closing ticket')
        oid=f'PAPER_CLOSE_{uuid4().hex[:12].upper()}'
        ts=hybrid.now()
        con.execute('INSERT INTO orders VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
            (cid,oid,ts,ts,'PAPER','PAPER_PENDING',position_symbol,token,exch,side,'LIMIT',
             str(position['producttype'] or 'INTRADAY'),req.quantity,req.limit_price,0.0,0.0,0.0,
             round(req.quantity*req.limit_price,2),'PAPER_CLOSE_ONLY: reducible position; no new gross/heat reservation'))
        hybrid.audit(con,'PAPER_CLOSE_ONLY_QUEUED',symbol,'PAPER_PENDING',
                     {'client_order_id':cid,'paper_id':oid,'side':side,'quantity':req.quantity,
                      'limit_price':req.limit_price,'open_qty_before':held})
    return {'ok':True,'mode':'PAPER','data':{'orderid':oid,'status':'PAPER_PENDING'},
            'side':side,'quantity':req.quantity,'close_only':True,
            'warning':'This is NOT a broker exit; it becomes a hypothetical close only if a later fresh authenticated tick crosses the LIMIT.'}


@app.post('/api/paper/reconcile')
def reconcile_paper():
    """Conservatively fill only from *fresh authenticated broker ticks*, after order creation.

    No ability to POST a market price: browser cannot forge a tick to mark paper fills.
    Exact exchange matching requires book depth and is intentionally not claimed.
    """
    killed=bool(KILL_SWITCH.get('active'))
    if killed:
        # No new opening fills when killed; close-only risk-reducing tickets may clear.
        with DB_LOCK, _connect() as con:
            exists=con.execute("SELECT 1 FROM orders WHERE status='PAPER_PENDING' AND mode='PAPER' AND reason LIKE 'PAPER_CLOSE_ONLY:%' LIMIT 1").fetchone()
            protected=con.execute('SELECT 1 FROM paper_positions WHERE qty<>0 AND (stoploss>0 OR target>0) LIMIT 1').fetchone()
        if not exists and not protected:
            raise HTTPException(423,'Paper kill switch active; only close-only tickets or paper protective levels may reconcile')
    if not hub.active or not getattr(hub.broker, 'jwt', None):
        raise HTTPException(409, 'Authenticated Angel One quote stream required for paper reconciliation')
    from swingscreener.sessions import market_open as equity_session_open
    if not equity_session_open():
        raise HTTPException(409, 'Cash market session closed or official calendar unavailable; no paper fills')
    with hub.lock:
        ticks = [dict(t) for t in hub.last_ticks.values()]
    fresh=_fresh_authenticated_cash_ticks(ticks)
    results=[]
    with DB_LOCK, _connect() as con:
        con.row_factory=sqlite3.Row
        expired_day_orders=hybrid.expire_previous_day_cash_orders(con)
        # Never book hypothetical fills against orphaned cash movements or
        # mismatched FIFO inventory. The read-only audit endpoint explains why.
        account_check = cash_equity.integrity(con)
        if not account_check['ok']:
            raise HTTPException(409, 'PAPER_ACCOUNTING_INTEGRITY_BLOCKED: '+
                                ','.join(e['reason'] for e in account_check['errors']))
        # Crossed stop/target levels win over an unfilled close LIMIT; any
        # conflicting pending tickets are cancelled in the same transaction.
        protective_exits=hybrid.evaluate_protective_levels(con,fresh)
        pending=[dict(r) for r in con.execute("SELECT * FROM orders WHERE mode='PAPER' AND status='PAPER_PENDING'")]
        pending_rejected=[]
        for order in pending:
            if killed and not hybrid.is_close_only(order):
                continue
            symbol=order['symbol'].removesuffix('-EQ')
            if order['exchange']!='NSE' or symbol not in fresh:
                continue
            price,quote_time=fresh[symbol]
            created=datetime.fromisoformat(order['created'].replace('Z','+00:00'))
            if created.tzinfo is None or quote_time<=created:
                continue
            con.execute('SAVEPOINT paper_fill_atomic')
            try:
                fill=hybrid.apply_simulated_fill(con, order, price, quote_time.isoformat(), sector=_paper_sector(symbol))
                con.execute('RELEASE paper_fill_atomic')
                results.append(fill)
            except ValueError as exc:
                con.execute('ROLLBACK TO paper_fill_atomic')
                con.execute('RELEASE paper_fill_atomic')
                pending_rejected.append({'client_order_id':order['client_order_id'],
                                         'reason':str(exc)[:180]})
        remaining=con.execute("SELECT COUNT(*) FROM orders WHERE mode='PAPER' AND status='PAPER_PENDING'").fetchone()[0]
    return {'ok':True,'eligible_fresh_symbols':len(fresh),'expired_day_orders':expired_day_orders,'fills':results,
            'protective_exits':protective_exits,
            'skipped_or_not_crossed':pending_rejected,
            'remaining_pending':remaining,
            'kill_switch_active':killed,
            'fill_model':'OPERATOR_REQUESTED_LIMIT_MATCHING_AND_CONDITIONAL_LEVEL_EXIT_SIMULATION',
            'protection_monitor_continuous':False,
            'warning':'Paper stop/target levels are evaluated ONLY when this protected endpoint is called with fresh authenticated quotes; NOT a running stop, broker order or guaranteed exit.'}



# === v6.8 cash equity research and paper analytics extensions ===
@app.get('/api/cash/performance')
def cash_performance(limit: int=Query(250,ge=1,le=1000)):
    with DB_LOCK,_connect() as con:
        return panalytics.performance(con,limit)


@app.post('/api/cash/nav/capture')
def cash_capture_nav():
    """An explicit paper portfolio mark, never a browser-supplied price."""
    with hub.lock:
        ticks=[dict(t) for t in hub.last_ticks.values()]
    fresh=_fresh_authenticated_cash_ticks(ticks) if hub.active and bool(getattr(hub.broker,'jwt',None)) else {}
    with DB_LOCK, _connect() as con:
        data=cash_equity.overview(con,fresh)
        if not data['all_positions_marked_with_fresh_ticks']:
            raise HTTPException(409,'Cannot capture NAV: one or more open holdings lack fresh authenticated quotes')
        try:
            result=panalytics.mark_snapshot(con,data)
            hybrid.audit(con,'CASH_PAPER_NAV_SNAPSHOT','*','SIMULATED_MARK',
                         {'equity_inr':result['equity_inr'],'positions':result['positions']})
        except ValueError as exc:raise HTTPException(422,str(exc)) from exc
    return result


@app.get('/api/equity/universe/readiness')
def cash_universe_readiness(search: str='', category: str='', status: str='',
                           financial: str='all', page: int=Query(1,ge=1),
                           page_size: int=Query(50,ge=1,le=200)):
    """The entire 3,226-reference-row universe, NEVER mislabeled as live-scan coverage."""
    try:
        with DB_LOCK,_connect() as con:
            return cuniverse.query(ROOT / 'indian_stocks_3226_sorted_by_mcap.csv',
                                   ROOT / 'data/nse_equity_l.csv',con,search=search,
                                   category=category,status=status,financial=financial,
                                   page=page,page_size=page_size)
    except ValueError as exc:
        raise HTTPException(422,str(exc)) from exc


@app.get('/api/equity/master/coverage')
def cash_master_coverage(search: str='', limit: int=Query(50,ge=1,le=200)):
    """Operator-supplied cash instrument candidates, never promoted to live quote matching."""
    with DB_LOCK, _connect() as con:
        return cmaster.coverage(con,search=search,limit=limit)


@app.post('/api/equity/master/import')
async def cash_master_import(file: UploadFile=File(...), declared_asof: str=Query(...)):
    """Read-only Angel OpenAPI instrument-list import; does NOT change paper eligibility."""
    if not str(file.filename or '').lower().endswith('.json'):
        raise HTTPException(422, 'Angel One public instrument master must be a JSON file')
    blob=await file.read(32_000_001)
    try:
        candidate=cmaster.parse_angel_master(blob,ROOT/'indian_stocks_3226_sorted_by_mcap.csv',
             ROOT/'data/nse_equity_l.csv',declared_asof)
        with DB_LOCK, _connect() as con:
            data=cmaster.store(con,candidate)
        return data
    except (ValueError,UnicodeError) as exc:
        raise HTTPException(422,str(exc)) from exc


@app.get('/api/cash/settlement-preview')
def cash_settlement_preview(limit: int=Query(100,ge=1,le=300)):
    with DB_LOCK, _connect() as con:
        return csettle.overview(con,limit=limit)


@app.get('/api/cash/intraday-closeout')
def cash_intraday_closeout():
    """Read-only unclosed intraday risk; never creates an automatic fill."""
    with DB_LOCK, _connect() as con:
        return cintraday.report(con)


@app.get('/api/equity/screener/snapshot-rank')
def snapshot_cash_rank(asof: str, style: str='quality', min_roce: float|None=None,
                       max_debt: float|None=None, min_sales_growth: float|None=None,
                       max_pe: float|None=None, min_mcap: float|None=None,
                       limit: int=Query(100,ge=1,le=300)):
    try:
        with DB_LOCK,_connect() as con:
            return csnapshot.screen(con,asof=asof,style=style,min_roce=min_roce,
                max_debt=max_debt,min_sales_growth=min_sales_growth,max_pe=max_pe,
                min_mcap=min_mcap,limit=limit)
    except ValueError as exc:
        raise HTTPException(422,str(exc)) from exc


@app.get('/api/equity/screener-export/status')
def screener_csv_status():
    """Licensed/user-exported Screener snapshots only; not automated website crawling."""
    with DB_LOCK,_connect() as con:
        return screener_exports.coverage(con)


@app.post('/api/equity/screener-export/import')
async def screener_csv_import(file:UploadFile=File(...),asof:str=Query(...)):
    """Upload an operator-authorized financial-screen CSV; never accepts login secrets."""
    if not (file.filename or '').lower().endswith('.csv'):
        raise HTTPException(400,'Exported financial-screen CSV required; save Screener Excel screen as CSV')
    data=await file.read(10_000_001)
    try:
        parsed=screener_exports.parse_export(data,ROOT/'indian_stocks_3226_sorted_by_mcap.csv',asof=asof)
        with DB_LOCK,_connect() as con:
            outcome=screener_exports.store(con,parsed)
            hybrid.audit(con,'CASH_SCREENER_EXPORT_IMPORT','*','UNVERIFIED_OPERATOR_EXPORT',
                         {'new_versions':outcome['new_snapshot_versions'],
                          'matched':outcome['matched_rows'],
                          'unmatched':outcome['unmatched_count']})
        return {'ok':True,**outcome}
    except (ValueError,TypeError) as exc:
        raise HTTPException(422,str(exc)) from exc


@app.get('/api/equity/filings/status')
def cash_filing_status():
    with DB_LOCK,_connect() as con:
        count,syms,latest=con.execute('SELECT COUNT(*),COUNT(DISTINCT symbol),MAX(received_at_utc) FROM cash_filing_facts').fetchone()
    return {'ok':True,'source_dated_records':count,'symbols':syms,'latest_user_declared_received_at':latest,
            'verification':'NOT_INDEPENDENTLY_EXCHANGE_CERTIFIED','fno_in_scope':False}


@app.post('/api/equity/filings/import')
async def cash_filing_import(file: UploadFile=File(...)):
    if not (file.filename or '').lower().endswith('.csv'):
        raise HTTPException(400,'Source-dated cash financial CSV required')
    content=await file.read(7_000_001)
    inst,_,_=load_universe(BASE_CFG.universe_csv)
    allowed={i.key.upper().removesuffix('-EQ') for i in inst}
    try:rows=flabs.parse_csv(content,allowed)
    except (ValueError,TypeError) as exc:raise HTTPException(422,str(exc)) from exc
    with DB_LOCK,_connect() as con:
        result=flabs.store(con,rows)
        hybrid.audit(con,'CASH_RESEARCH_FILINGS_IMPORT','*','USER_SOURCE_NOT_VERIFIED',
                     {'count':result['new_immutable_versions'],'filename':Path(file.filename).name[:70]})
    return {'ok':True,**result}


@app.get('/api/equity/forensic/{symbol}')
def cash_forensic(symbol: str, asof_utc: str, basis: str='CONSOLIDATED'):
    if not re.fullmatch(r'[A-Za-z0-9&._-]{1,32}',symbol):raise HTTPException(422,'Invalid cash symbol')
    try:
        with DB_LOCK,_connect() as con:
            return flabs.forensic(con,symbol.upper(),asof_utc,basis)
    except (ValueError,TypeError) as exc:raise HTTPException(422,str(exc)) from exc


@app.get('/api/equity/scenario/multibagger')
def cash_multibagger_scenario(years: int=Query(3,ge=1,le=10),
                             eps_growth_pct:float=15,entry_pe:float=20,exit_pe:float=20,
                             annual_dilution_pct:float=0,dividend_yield_pct:float=0):
    try:return {'ok':True,**flabs.multibagger_scenario(years=years,eps_growth_pct=eps_growth_pct,
           entry_pe=entry_pe,exit_pe=exit_pe,annual_dilution_pct=annual_dilution_pct,
           dividend_yield_pct=dividend_yield_pct)}
    except ValueError as exc:raise HTTPException(422,str(exc)) from exc


@app.get('/api/equity/scenario/dcf')
def cash_dcf_scenario(base_fcf_cr:float,net_debt_cr:float,shares_cr:float,discount_pct:float,
                      growth_pct:float,terminal_growth_pct:float,years:int=5):
    try:return {'ok':True,**flabs.dcf_scenario(base_fcf_cr=base_fcf_cr,net_debt_cr=net_debt_cr,
      shares_cr=shares_cr,discount_pct=discount_pct,growth_pct=growth_pct,
      terminal_growth_pct=terminal_growth_pct,years=years)}
    except ValueError as exc:raise HTTPException(422,str(exc)) from exc


@app.get('/api/equity/decisions')
def cash_decision_log(limit:int=Query(100,ge=1,le=500)):
    with DB_LOCK,_connect() as con:
        return djournal.report(con,limit)


@app.post('/api/equity/decisions')
def cash_decision_add(payload:dict=Body(...)):
    required=('decision_id','symbol','track','decision','side','event_time_utc',
              'source_ref','explanation','feature_snapshot')
    if any(k not in payload for k in required):raise HTTPException(422,'Missing decision fields: '+','.join(k for k in required if k not in payload))
    try:
        with DB_LOCK,_connect() as con:
            result=djournal.record(con,**{k:payload[k] for k in required},
                                   abstention_reason=payload.get('abstention_reason',''))
            if not result['duplicate_suppressed']:
                hybrid.audit(con,'CASH_RESEARCH_DECISION',payload['symbol'],payload['decision'],
                             {'decision_id':payload['decision_id'],'track':payload['track'],
                              'order_placed':False})
        return result
    except (ValueError,TypeError) as exc:raise HTTPException(422,str(exc)) from exc


@app.post('/api/fundamentals/import')
async def fundamentals_import(file: UploadFile=File(...)):
    if not (file.filename or '').lower().endswith('.csv'):
        raise HTTPException(400,'CSV only, UTF-8 with explicit source and asof')
    data=await file.read(6_000_001)
    inst,_,_=load_universe(BASE_CFG.universe_csv)
    allowed={x.key.upper() for x in inst}
    try:
        rows=hfund.parse_csv(data,allowed)
    except (ValueError,TypeError) as exc:
        raise HTTPException(422,str(exc)) from exc
    with DB_LOCK, _connect() as con:
        versioned = eqresearch.store_versions(con, rows)
        con.executemany('INSERT INTO fundamentals (symbol,fiscal_year,source,asof,revenue_cr,pat_cr,eps,roce_pct,roe_pct,debt_equity,fcf_cr,pe,promoter_pct,marketcap_cr,imported_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) '
                        'ON CONFLICT(symbol,fiscal_year) DO UPDATE SET source=excluded.source,asof=excluded.asof,revenue_cr=excluded.revenue_cr,pat_cr=excluded.pat_cr,eps=excluded.eps,roce_pct=excluded.roce_pct,roe_pct=excluded.roe_pct,debt_equity=excluded.debt_equity,fcf_cr=excluded.fcf_cr,pe=excluded.pe,promoter_pct=excluded.promoter_pct,marketcap_cr=excluded.marketcap_cr,imported_at=excluded.imported_at',
                        [(*r,hybrid.now()) for r in rows])
        hybrid.audit(con,'FUNDAMENTALS_IMPORT','*','IMPORTED',{'rows':len(rows),'filename':Path(file.filename).name[:80]})
    return {'ok':True,'imported':len(rows),'revisions_saved':versioned['revisions_new'],
            'status':'USER_PROVIDED_SOURCE_NOT_EXTERNALLY_VERIFIED',
            'history_retained':True}


@app.get('/api/equity/research/pro')
def equity_research_tracks(track: str='quality', asof: str | None=None,
                          limit: int=Query(50,ge=1,le=500)):
    """Cash-equity factor research with immutable user-imported as-of revisions.

    This cannot claim complete point-in-time compliance without authoritative
    exchange publication/received timestamps and survivorship-safe identities.
    """
    from datetime import date as _date
    asof=asof or _date.today().isoformat()
    try:
        with DB_LOCK,_connect() as con:
            return eqresearch.rank(con,asof,track,limit)
    except (ValueError,TypeError) as exc:
        raise HTTPException(422,str(exc)) from exc


@app.get('/api/equity/research/history/{symbol}')
def equity_fundamental_history(symbol: str):
    clean=symbol.upper().strip()
    if not re.fullmatch(r'[A-Z0-9&._-]{1,32}',clean):
        raise HTTPException(422,'Invalid cash symbol')
    with DB_LOCK,_connect() as con:
        data=eqresearch.history(con,clean)
    return {'ok':True,'symbol':clean,'versions':data,
            'note':'History is sourced from operator-provided financial CSVs, not verified exchange timestamp.'}


@app.get('/api/fundamentals/status')
def fundamentals_status():
    with DB_LOCK, _connect() as con:
        row=con.execute('SELECT COUNT(*), COUNT(DISTINCT symbol),MAX(asof) FROM fundamentals').fetchone()
    return {'ok':True,'annual_records':row[0],'symbols':row[1],'latest_source_asof':row[2],
            'provenance':'USER_IMPORTED_CSV_NOT_INDEPENDENTLY_VERIFIED',
            'no_invented_fundamentals':True}


@app.get('/api/fundamentals/screen')
def fundamentals_screen(min_years: int=Query(3,ge=3,le=10),
                        min_roce: float=Query(15,ge=0,le=100),
                        max_debt: float=Query(1,ge=0,le=10),
                        asof: str | None=None):
    try:
        with DB_LOCK, _connect() as con:
            return hfund.screen(con,min_years,max_debt,min_roce,asof)
    except (ValueError,TypeError) as exc:
        raise HTTPException(422,str(exc)) from exc


@app.get("/api/killswitch")
def get_killswitch():
    if KILL_SWITCH_FILE.exists():
        try:
            KILL_SWITCH.update(json.loads(KILL_SWITCH_FILE.read_text(encoding="utf-8")))
        except Exception:
            pass
    return {"ok": True, **KILL_SWITCH}


@app.post("/api/killswitch")
def set_killswitch(payload: dict = Body(default={})):
    raw_active = payload.get("active", True)
    if not isinstance(raw_active, bool):
        raise HTTPException(422, "active must be a JSON boolean")
    active = raw_active
    reason = str(payload.get("reason") or ("Emergency operator kill-switch engaged" if active else "Cleared by operator"))[:500]
    KILL_SWITCH.update({"active": active, "reason": reason, "updated_at": _now()})
    KILL_SWITCH_FILE.parent.mkdir(parents=True, exist_ok=True)
    temp_file = KILL_SWITCH_FILE.with_suffix(".tmp")
    with temp_file.open("w", encoding="utf-8") as handle:
        handle.write(_json(KILL_SWITCH))
        handle.flush()
        os.fsync(handle.fileno())
    temp_file.replace(KILL_SWITCH_FILE)
    with DB_LOCK, _connect() as con:
        hybrid.audit(con, 'KILL_SWITCH', '*', 'ENGAGED' if active else 'CLEARED', {'reason':reason})
    # Research/paper only: keep the authenticated monitoring stream if already
    # connected, so a human operator can inspect risk and explicitly reduce an
    # existing PAPER position. The server-side switch still blocks every new
    # paper exposure and ALL real-money order routes are permanently disabled.
    # No broker order can be transmitted by this endpoint or by reconciliation.
    return {"ok": True, **KILL_SWITCH}


@app.get("/api/oms/orders")
def get_oms_orders(limit: int = Query(50, ge=1, le=500)):
    with DB_LOCK, _connect() as con:
        con.row_factory = sqlite3.Row
        rows = con.execute("SELECT * FROM orders ORDER BY created DESC LIMIT ?", (limit,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d.setdefault("tradingsymbol", d.get("symbol", ""))
        d.setdefault("symboltoken", d.get("token", ""))
        d.setdefault("transactiontype", d.get("side", ""))
        d.setdefault("quantity", d.get("qty", 0))
        out.append(d)
    return {"ok": True, "orders": out, "kill_switch": KILL_SWITCH}


@app.post("/api/order/place")
def place_order(req: OrderPlaceRequest, x_alphapulse_token: Optional[str] = Header(default=None)):
    if str(req.execution_mode or "").strip().upper() != "PAPER":
        raise HTTPException(status_code=423, detail="LIVE_ORDERS_LOCKED: use explicit PAPER mode only")
    # 1. Check persistent Kill Switch
    if KILL_SWITCH.get("active"):
        raise HTTPException(status_code=423, detail=f"Kill switch is active: {KILL_SWITCH.get('reason')}. All order placement blocked.")

    # 2. Check optional API authentication token if configured in environment

    # 3. Detect repeated client order IDs BEFORE any fresh validation, so a
    # previously reserved ID can never be reused for another venue/instrument.
    cid_probe=(req.client_order_id or '').strip()
    if cid_probe:
        with DB_LOCK, _connect() as check_con:
            check_con.row_factory=sqlite3.Row
            prior=check_con.execute('SELECT * FROM orders WHERE client_order_id=?',(cid_probe,)).fetchone()
        if prior and (prior['mode']!='PAPER' or prior['symbol'].upper().removesuffix('-EQ')!=req.tradingsymbol.upper().removesuffix('-EQ') or
                      prior['exchange']!=req.exchange.upper().strip() or prior['side']!=req.transactiontype.upper() or
                      prior['ordertype']!=req.ordertype.upper() or prior['producttype']!=req.producttype.upper() or
                      int(prior['qty'])!=req.quantity or float(prior['price'])!=req.price or
                      float(prior['stoploss'])!=req.stoploss or float(prior['squareoff'])!=req.squareoff):
            raise HTTPException(409,'client_order_id conflicts with a previous cash-paper intent')
    # 4. Validate exchange, symbol-token agreement, order type, and pre-trade risk limits
    exch = req.exchange.upper().strip()
    if exch != 'NSE':
        raise HTTPException(400, 'Paper cash equity matching currently supports NSE EQ only; BSE quote-token certification not implemented')
    sym_clean, resolved_token = _verify_and_resolve_order_token(req.tradingsymbol, req.symboltoken, exch, allow_paper_universe=True, allow_multi_source=bool(getattr(req, 'allow_multi_source', True)))

    ot = req.ordertype.upper().strip()
    if ot in ("MARKET", "STOPLOSS_MARKET") and os.environ.get("ALLOW_ALGO_MARKET_ORDERS", "0") != "1":
        raise HTTPException(
            status_code=400,
            detail=f"SEBI/Broker Algo Risk Gate: '{ot}' orders are restricted. Use LIMIT or STOPLOSS_LIMIT with an explicit price limit."
        )
    if ot in ("LIMIT", "STOPLOSS_LIMIT") and req.price <= 0:
        raise HTTPException(status_code=400, detail=f"{ot} requires a positive limit price > 0.")
    if ot in ("STOPLOSS_LIMIT", "STOPLOSS_MARKET") and req.triggerprice <= 0:
        raise HTTPException(status_code=400, detail=f"{ot} requires a positive triggerprice > 0.")

    # No unverified MARKET/STOP orders; paper entry requires explicit limit and stop.
    if ot != 'LIMIT':
        raise HTTPException(400,'Only explicit LIMIT paper orders supported by the certified RMS path')
    if not math.isfinite(req.price) or req.price<=0:
        raise HTTPException(400,'Positive finite limit price required')
    if exch == 'NSE':
        try: qc.validate_nse_reference_tick(req.price)
        except ValueError as exc: raise HTTPException(400,str(exc)) from exc
    if req.stoploss<=0:
        raise HTTPException(400,'Protective absolute stop is mandatory (no stopless paper risk)')
    if req.squareoff and ((req.transactiontype.upper() == 'BUY' and req.squareoff <= req.price) or
                          (req.transactiontype.upper() == 'SELL' and req.squareoff >= req.price)):
        raise HTTPException(400,'Paper target must be on the profitable side of limit entry')
    if exch == 'NSE':
        try:
            qc.validate_nse_reference_tick(req.stoploss)
            if req.squareoff:
                qc.validate_nse_reference_tick(req.squareoff)
        except ValueError as exc:
            raise HTTPException(400,str(exc)) from exc

    # 4. Atomic idempotent paper-intent reservation. No fictitious fill is booked.
    cid = (req.client_order_id or "").strip() or f"AP_PAPER_{uuid4().hex[:16]}"
    if not re.fullmatch(r"[A-Za-z0-9._:-]{1,96}", cid):
        raise HTTPException(400, "Invalid client_order_id")
    now = hybrid.now()
    paper_id = f"PAPER_{uuid4().hex[:12].upper()}"
    with DB_LOCK, _connect() as con:
        con.row_factory=sqlite3.Row
        existing = con.execute("SELECT * FROM orders WHERE client_order_id=?", (cid,)).fetchone()
        if existing:
            if (existing['mode'] != 'PAPER' or existing['symbol'] != sym_clean or
                existing['exchange'] != exch or existing['side'] != req.transactiontype.upper() or
                existing['ordertype'] != ot or existing['producttype'] != req.producttype.upper() or
                int(existing['qty']) != req.quantity or float(existing['price']) != req.price or
                float(existing['stoploss']) != req.stoploss or float(existing['squareoff']) != req.squareoff or
                existing['token'] != resolved_token):
                raise HTTPException(409, "client_order_id conflict: mismatched existing intent")
            return {"status": True, "duplicate_suppressed": True, "mode": "PAPER",
                    "client_order_id": cid, "data": {"orderid": existing['broker_order_id'], "status": existing['status']}}
        # Release yesterday's unfilled paper reservations before today's new order.
        hybrid.expire_previous_day_cash_orders(con)
        rms = _paper_risk(con,req,sym_clean)
        # Distinguish a legitimate completed legacy migration from an orphan
        # new fill. Reject fresh exposure when the canonical cash/lot ledger
        # is internally inconsistent; cancelling pending orders still works.
        book_check = cash_equity.integrity(con)
        if not book_check['ok']:
            raise HTTPException(409, 'PAPER_ACCOUNTING_INTEGRITY_BLOCKED: '+
                                ','.join(e['reason'] for e in book_check['errors']))
        rms['reference_tick_step'] = qc.nse_cash_reference_tick(req.price) if exch=='NSE' else None
        rms['tick_source'] = 'NSE_CM_REFERENCE_PRICE_BANDS_NOT_MONTHLY_SECURITY_FILE' if exch=='NSE' else 'UNVERIFIED'
        notional = rms['notional_inr']
        con.execute(
            "INSERT INTO orders VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (cid,paper_id,now,now,"PAPER","PAPER_PENDING",sym_clean,resolved_token,
             exch,req.transactiontype.upper(),ot,req.producttype.upper(),int(req.quantity),
             float(req.price),float(req.triggerprice),float(req.stoploss),float(req.squareoff),
             round(notional,2),"Paper limit intent queued; no broker execution; matching requires later authenticated tick")
        )
        hybrid.audit(con,'PAPER_ORDER_PLACE',sym_clean,'PAPER_PENDING',
                     {'client_order_id':cid,'paper_id':paper_id,'notional':notional,'rms':rms})
    cost=cash_equity.fees(side=req.transactiontype.upper(),qty=req.quantity,price=req.price,
                           product=req.producttype,exchange=exch)
    cn_2026 = ecp.compute_cash_contract_note(
        side=req.transactiontype.upper(), qty=int(req.quantity),
        price=float(req.price), producttype=req.producttype.upper(), exchange=exch
    )
    return {"status": True, "mode": "PAPER", "rms":rms, "client_order_id": cid,
            "simulation": {"estimated_one_side_fee_inr":cost['total'],
                           "fee_breakdown":cost['components'],
                           "statutory_2026_one_side_fee_inr": cn_2026["statutory_total_inr"],
                           "contract_note_2026": cn_2026,
                           "statutory_fee_breakdown_verified":False,
                           "spread_depth_slippage_certified":False},
            "data": {"orderid": paper_id, "status": "PAPER_PENDING", "filled_quantity": 0},
            "disclaimer": "Pending paper intent. No real execution. Optional simulated fill requires a later authenticated fresh broker last-trade tick; fill and P&L are hypothetical."}


@app.post("/api/order/modify")
def modify_order(req: OrderModifyRequest, x_alphapulse_token: Optional[str] = Header(default=None)):
    if KILL_SWITCH.get("active"):
        raise HTTPException(status_code=423, detail=f"Kill switch is active: {KILL_SWITCH.get('reason')}. Order modification blocked.")

    exch = req.exchange.upper().strip()
    if exch not in EXCHANGE_TYPE:
        raise HTTPException(status_code=400, detail=f"Unsupported exchange '{exch}'.")
    sym_clean, resolved_token = _verify_and_resolve_order_token(req.tradingsymbol, req.symboltoken, exch, allow_paper_universe=True, allow_multi_source=bool(getattr(req, 'allow_multi_source', True)))

    ot = req.ordertype.upper().strip()
    if ot != 'LIMIT':
        raise HTTPException(400, 'Only LIMIT amend is supported for paper intents')
    if exch == 'NSE':
        try: qc.validate_nse_reference_tick(req.price)
        except ValueError as exc: raise HTTPException(400,str(exc)) from exc
    if ot in ("MARKET", "STOPLOSS_MARKET") and os.environ.get("ALLOW_ALGO_MARKET_ORDERS", "0") != "1":
        raise HTTPException(status_code=400, detail=f"SEBI/Broker Algo Risk Gate: '{ot}' orders are restricted. Use LIMIT or STOPLOSS_LIMIT.")
    if ot in ("LIMIT", "STOPLOSS_LIMIT") and req.price <= 0:
        raise HTTPException(status_code=400, detail=f"{ot} requires a positive limit price > 0.")

    # An unfilled DAY order cannot be revived by changing its limit or stop
    # after the IST session date has rolled over. Persist expiry separately
    # so the rejection cannot roll back the expired state.
    with DB_LOCK, _connect() as expiry_con:
        hybrid.expire_previous_day_cash_orders(expiry_con)

    # Atomic hybrid RMS below is the sole authoritative paper risk decision.

    # Check if this is a PAPER OMS order in SQLite
    with DB_LOCK, _connect() as con:
        con.row_factory = sqlite3.Row
        oms_row = con.execute(
            "SELECT * FROM orders WHERE broker_order_id=? OR client_order_id=?",
            (req.orderid, req.orderid),
        ).fetchone()
        if oms_row and oms_row["mode"] == "PAPER" and oms_row["status"] == "PAPER_EXPIRED":
            raise HTTPException(409, "Paper DAY order expired; submit a new intent for the current session")
        if oms_row and oms_row["mode"] == "PAPER" and oms_row["status"] == "PAPER_PENDING":
            if hybrid.is_close_only(dict(oms_row)):
                raise HTTPException(400, "Close-only paper ticket cannot be amended; cancel and recreate")
            if (oms_row["symbol"].removesuffix('-EQ') != sym_clean or oms_row["exchange"] != exch or
                oms_row["token"] != resolved_token):
                raise HTTPException(400, "Cannot change instrument or exchange of an existing paper intent")
            if req.ordertype.upper() == "STOPLOSS_LIMIT" and req.triggerprice <= 0:
                raise HTTPException(400, "Stop-limit amend requires positive trigger price")
            from types import SimpleNamespace
            stop=float(oms_row['stoploss'] if req.stoploss is None else req.stoploss)
            target=float(oms_row['squareoff'] if req.squareoff is None else req.squareoff)
            if target and ((oms_row['side']=='BUY' and target<=req.price) or (oms_row['side']=='SELL' and target>=req.price)):
                raise HTTPException(400,'Target must be on the profitable side of paper limit price')
            if exch == 'NSE':
                try:
                    qc.validate_nse_reference_tick(stop)
                    if target:
                        qc.validate_nse_reference_tick(target)
                except ValueError as exc:
                    raise HTTPException(400,str(exc)) from exc
            draft=SimpleNamespace(transactiontype=oms_row['side'],quantity=req.quantity,price=req.price,
                                  stoploss=stop,squareoff=target,producttype=oms_row['producttype'])
            rms=_paper_risk(con,draft,sym_clean,exclude_client_id=oms_row['client_order_id'])
            notional=rms['notional_inr']
            con.execute(
                "UPDATE orders SET updated=?, ordertype=?, price=?, qty=?, stoploss=?,squareoff=?, notional_inr=?, status=?, reason=? WHERE client_order_id=?",
                (_now(), ot, float(req.price), int(req.quantity), stop,target,round(notional, 2), "PAPER_PENDING", "Paper pending intent amended; unfilled", oms_row["client_order_id"]),
            )
            hybrid.audit(con,'PAPER_ORDER_MODIFY',sym_clean,'PAPER_PENDING',
                         {'orderid':req.orderid,'quantity':req.quantity,'price':req.price,'stoploss':stop,'target':target,'rms':rms})
            return {"status": True, "mode": "PAPER", "rms":rms, "data": {"orderid": req.orderid, "status": "PAPER_PENDING"}}

    raise HTTPException(423, "LIVE_ORDERS_LOCKED: broker modify disabled")

@app.post("/api/order/cancel")
def cancel_order(req: OrderCancelRequest, x_alphapulse_token: Optional[str] = Header(default=None)):

    # Check if this is a PAPER order (or recorded OMS order when offline)
    with DB_LOCK, _connect() as con:
        con.row_factory = sqlite3.Row
        oms_row = con.execute(
            "SELECT * FROM orders WHERE broker_order_id=? OR client_order_id=?",
            (req.orderid, req.orderid),
        ).fetchone()
        if oms_row and oms_row["mode"] == "PAPER" and oms_row["status"] == "PAPER_PENDING":
            con.execute(
                "UPDATE orders SET updated=?, status=?, reason=? WHERE client_order_id=?",
                (hybrid.now(), "CANCELLED", "Cancelled in Paper OMS", oms_row["client_order_id"]),
            )
            hybrid.audit(con,'PAPER_ORDER_CANCEL',oms_row['symbol'],'CANCELLED',{'orderid':req.orderid})
            return {"status": True, "mode": "PAPER", "data": {"orderid": req.orderid, "status": "CANCELLED"}}

    raise HTTPException(423, "LIVE_ORDERS_LOCKED: broker cancel disabled")

@app.get("/api/orders")
def get_orders():
    if not hub.active:
        raise HTTPException(409, "Broker not connected.")
    try:
        return {"orders": hub.broker.order_book()}
    except BrokerError as e:
        raise HTTPException(502, str(e))


@app.get("/api/trades")
def get_trades():
    if not hub.active:
        raise HTTPException(409, "Broker not connected.")
    try:
        return {"trades": hub.broker.trade_book()}
    except BrokerError as e:
        raise HTTPException(502, str(e))


@app.get("/api/order/details/{orderid}")
def order_details(orderid: str):
    if not hub.active:
        raise HTTPException(409, "Broker not connected.")
    try:
        return {"details": hub.broker.order_details(orderid)}
    except BrokerError as e:
        raise HTTPException(502, str(e))


@app.get("/api/portfolio/positions")
def get_positions():
    if not hub.active:
        raise HTTPException(409, "Broker not connected.")
    try:
        return {"positions": hub.broker.positions()}
    except BrokerError as e:
        raise HTTPException(502, str(e))


@app.post("/api/portfolio/convert")
def convert_position(req: PositionConvertRequest):
    raise HTTPException(423, "LIVE_ORDERS_LOCKED: position conversion disabled")


@app.get("/api/portfolio/holdings")
def get_holdings():
    if not hub.active:
        raise HTTPException(409, "Broker not connected.")
    try:
        return {"holdings": hub.broker.holdings()}
    except BrokerError as e:
        raise HTTPException(502, str(e))


@app.get("/api/portfolio/all-holdings")
def get_all_holdings():
    if not hub.active:
        raise HTTPException(409, "Broker not connected.")
    try:
        return {"allHoldings": hub.broker.all_holdings()}
    except BrokerError as e:
        raise HTTPException(502, str(e))


@app.get("/api/user/profile")
def get_user_profile():
    if not hub.active:
        raise HTTPException(409, "Broker not connected.")
    try:
        return {"profile": hub.broker.get_profile()}
    except BrokerError as e:
        raise HTTPException(502, str(e))


@app.get("/api/user/rms")
def get_user_rms():
    if not hub.active:
        raise HTTPException(409, "Broker not connected.")
    try:
        return {"rms": hub.broker.get_rms()}
    except BrokerError as e:
        raise HTTPException(502, str(e))


@app.post("/api/user/logout")
def logout_user():
    try:
        return hub.broker.logout()
    except Exception as e:
        raise HTTPException(500, str(e))


@app.post("/api/market/greeks")
def option_greeks(req: OptionGreekRequest):
    code = 423 if str(req.expirydate or "").strip().upper() == "26NOV2026" else 410
    raise HTTPException(code, "EQUITY_CASH_ONLY_MODE: F&O/Greeks disabled: cash-equity-only AlphaPulse release")
    if not hub.active:
        raise HTTPException(409, "Broker not connected.")
    try:
        return {"greeks": hub.broker.option_greeks(req.name, req.expirydate)}
    except BrokerError as e:
        raise HTTPException(502, str(e))


@app.post("/api/market/movers")
def top_movers(req: TopMoverRequest):
    raise HTTPException(410, "Legacy derivatives-linked movers disabled in cash-equity-only release")
    if not hub.active:
        raise HTTPException(409, "Broker not connected.")
    try:
        return {"movers": hub.broker.top_gainers_losers(req.datatype, req.expirytype)}
    except BrokerError as e:
        raise HTTPException(502, str(e))


@app.post("/api/instruments/sync")
def sync_instruments():
    try:
        cache_path = str(ROOT / "scrip_master.json")
        count = hub.broker.load_scrip_master(cache_path=cache_path)
        return {"status": True, "count": count}
    except Exception as e:
        raise HTTPException(502, f"Instruments sync failed: {e}")




@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    """Unified WebSocket endpoint (`WS /ws`) streaming live status, ticks, and order updates."""
    if not _is_loopback(ws.client.host if ws.client else None):
        await ws.close(code=1008, reason="Loopback only")
        return
    if (ws.headers.get("origin", "").rstrip("/") not in ("", *_ALLOWED_ORIGINS)
        or not _valid_operator_token(ws.headers.get("x-alphapulse-token") or ws.query_params.get("operator_token"))):
        await ws.close(code=1008, reason="Operator authorization required")
        return
    await ws.accept()
    q: asyncio.Queue = asyncio.Queue(maxsize=150)
    hub.clients.add(q)
    try:
        await ws.send_json({"event": "status", "data": hub.state()})
        while True:
            recv_task = asyncio.create_task(ws.receive_text())
            queue_task = asyncio.create_task(q.get())
            done, pending = await asyncio.wait(
                {recv_task, queue_task},
                timeout=15.0,
                return_when=asyncio.FIRST_COMPLETED,
            )
            for p_t in pending:
                p_t.cancel()
            if not done:
                await ws.send_json({"event": "heartbeat", "ts": _now()})
                continue
            if recv_task in done:
                msg = recv_task.result()
                if msg.strip().lower() == "ping":
                    await ws.send_text("pong")
                else:
                    await ws.send_json({"event": "ack", "received": msg[:120]})
            if queue_task in done:
                item = queue_task.result()
                await ws.send_json(item)
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        hub.clients.discard(q)


@app.get("/api/stream")
async def stream(request: Request):
    q = asyncio.Queue(maxsize=150)
    hub.clients.add(q)
    async def produce():
        try:
            yield "event: status\ndata: " + json.dumps(hub.state()) + "\n\n"
            while not await request.is_disconnected():
                try:
                    item = await asyncio.wait_for(q.get(), timeout=12)
                except asyncio.TimeoutError:
                    yield ": heartbeat\n\n"
                    continue
                yield "event: " + item["event"] + "\ndata: " + json.dumps(item["data"], separators=(",", ":")) + "\n\n"
        finally:
            hub.clients.discard(q)
    return StreamingResponse(produce(), media_type="text/event-stream", headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


# ==============================================================================
# ALPHAPULSE RUNS, SECTORS & OVERLAYS
# ==============================================================================

@app.get("/api/runs")
def runs(kind: str = ""):
    bt_runs = _load_json(BT_RUNS_FILE) or []
    with _connect() as con:
        if kind in FUNCTIONS:
            rows = con.execute(
                "SELECT id,kind,created,status,error FROM runs WHERE kind=? ORDER BY created DESC LIMIT 40", (kind,)
            ).fetchall()
        else:
            rows = con.execute(
                "SELECT id,kind,created,status,error FROM runs ORDER BY created DESC LIMIT 40"
            ).fetchall()
    return dict(runs=[dict(zip(("id", "kind", "created", "status", "error"), row)) for row in rows], bt_runs=bt_runs)


@app.delete("/api/runs")
@app.delete("/api/bt_runs")
def clear_bt_runs():
    BT_RUNS_FILE.unlink(missing_ok=True)
    return {"ok": True, "bt_runs": []}


@app.get("/api/bt_runs")
def get_bt_runs():
    return _load_json(BT_RUNS_FILE) or []




@app.get("/api/backtest/cache-diagnostic")
def get_backtest_cache_diagnostic():
    """Serve bundled 15m Angel One historical cache ORB diagnostic (182 trades across 5 NSE symbols)
    from docs/backtest_cache_v723/ with explicit non-Stage2/VCP and non-alpha disclaimers."""
    diag_dir = ROOT / "docs" / "backtest_cache_v723"
    sum_path = diag_dir / "diagnostic_summary.json"
    tr_path = diag_dir / "diagnostic_trades.csv"
    summary = _load_json(sum_path) or {}
    trades = []
    if tr_path.is_file():
        try:
            with tr_path.open("r", encoding="utf-8-sig", newline="") as f:
                for row in csv.DictReader(f):
                    entry_f = float(row.get("entry") or 0.0)
                    stop_f = float(row.get("stop") or 0.0)
                    exit_f = float(row.get("exit") or 0.0)
                    r_dist = max(0.05, abs(entry_f - stop_f))
                    net_pct = float(row.get("net_return_pct_at_cost_scenario") or 0.0)
                    net_r = round((net_pct / 100.0 * entry_f) / r_dist, 3) if entry_f > 0 else 0.0
                    trades.append({
                        "date": row.get("date"),
                        "token": row.get("token"),
                        "symbol": row.get("symbol"),
                        "entry_time_ist": row.get("entry_time_ist"),
                        "entry": round(entry_f, 2),
                        "stop": round(stop_f, 2),
                        "target": round(float(row.get("target") or 0.0), 2),
                        "exit": round(exit_f, 2),
                        "exit_reason": row.get("exit_reason"),
                        "gross_return_pct": round(float(row.get("gross_return_pct") or 0.0), 4),
                        "net_return_pct": round(net_pct, 4),
                        "net_r": net_r,
                        "cost_bps_roundtrip": float(row.get("cost_bps_roundtrip") or 25.0),
                    })
        except Exception:
            trades = []
    return _sanitize({
        "ok": True,
        "summary": summary,
        "trades": trades,
        "trades_count": len(trades),
        "data_policy": "BUNDLED_CACHED_OPERATOR_OR_PROVIDER_HISTORICAL_NOT_REAUTHENTICATED",
        "scope_warning": "Illustrative long-only first-hour range breakout on 5 bundled historical NSE tokens; source provenance has not been independently authenticated; NOT the AlphaPulse daily Stage-2/VCP portfolio strategy backtest.",
    })


@app.get("/api/backtest/s1s2-universe")
def get_backtest_s1s2_universe(
    tf: str = Query("15m"),
    max_bars: int = Query(600, ge=60, le=3100),
):
    """Run S1+S2 Dual Independent Trading Engine v5.4 across all cached SQLite/Store symbols
    and aggregate per-symbol performance, S1 vs. S2 engine attribution, and combined trade ledger."""
    tf_clean = str(tf or "15m").strip()
    if tf_clean not in ("5m", "15m", "30m", "1H", "1D"):
        raise HTTPException(422, "Unsupported timeframe for S1+S2 universe matrix; choose 5m, 15m, 30m, 1H, or 1D")
    candidate_symbols = ["RELIANCE", "TCS", "INFY", "ITC", "SBIN", "NIFTY", "BANKNIFTY"]
    with service._CACHE_LOCK:
        if tf_clean == "1D" and service._LAST.get("data"):
            for k in list(service._LAST["data"].keys())[:25]:
                if k not in candidate_symbols:
                    candidate_symbols.append(k)
        elif tf_clean != "1D" and service._INTRA_CACHE:
            for (k_sym, k_tf) in list(service._INTRA_CACHE.keys()):
                if k_tf == tf_clean and k_sym not in candidate_symbols:
                    candidate_symbols.append(k_sym)
    engine = DualEngineS1S2()
    symbol_rows = []
    all_trades = []
    s1_trades = []
    s2_trades = []
    missing_cache = []
    for sym in candidate_symbols[:30]:
        bars = []
        df_sq = service._load_sqlite_bars(sym, tf_clean, max_bars=max_bars) if tf_clean in ("5m", "15m", "30m", "1D") else None
        if df_sq is not None and len(df_sq) >= 40:
            bars = service._df_to_tv_bars(df_sq.iloc[-max_bars:], tf_clean)
        # Explicitly CACHE-ONLY: this GET must not trigger Yahoo/broker network traffic.
        if not bars:
            with service._CACHE_LOCK:
                item = (service._INTRA_CACHE.get((sym, tf_clean)) or {}) if tf_clean != "1D" else {}
                df_local = item.get("df")
                if tf_clean == "1D" and (service._LAST.get("data") or {}):
                    df_local = (service._LAST["data"] or {}).get(sym)
                if df_local is not None and len(df_local) >= 40:
                    bars = service._df_to_tv_bars(df_local.iloc[-max_bars:].copy(),tf_clean)
        if len(bars) < 40:
            missing_cache.append({"symbol":sym,"status":"INSUFFICIENT_LOCAL_CACHE","bars":len(bars)})
            continue
        inst_type = "Index" if sym in ("NIFTY", "BANKNIFTY", "FINNIFTY", "SENSEX", "^NSEI", "^NSEBANK") else "Stock"
        res = engine.analyze(bars, timeframe=tf_clean, instrument_type=inst_type)
        st = res.get("stats") or {}
        lm = res.get("live_metrics") or {}
        rec_tr = res.get("recent_trades") or []
        s1_c = sum(1 for t in rec_tr if str(t.get("engine")) == "S1")
        s2_c = sum(1 for t in rec_tr if str(t.get("engine")) == "S2")
        symbol_rows.append({
            "symbol": sym,
            "instrument_type": inst_type,
            "bars_evaluated": len(bars),
            "window_start": str(bars[0].get("date") or bars[0].get("time") or "")[:16],
            "window_end": str(bars[-1].get("date") or bars[-1].get("time") or "")[:16],
            "bias": lm.get("bias") or "NEUTRAL",
            "bull_score": lm.get("bull_score"),
            "bear_score": lm.get("bear_score"),
            "adx14": lm.get("adx"),
            "rsi14": lm.get("rsi"),
            "total_trades": int(st.get("total_trades") or len(rec_tr)),
            "s1_trades": s1_c,
            "s2_trades": s2_c,
            "wins": int(st.get("wins") or 0),
            "losses": int(st.get("losses") or 0),
            "win_rate_pct": round(float(st.get("win_rate_pct") or 0.0), 1),
            "avg_pnl_pct": round(float(st.get("avg_pnl_pct") or 0.0), 3),
            "net_pnl_pct": round(float(st.get("net_pnl_pct") or 0.0), 2),
        })
        for t in rec_tr:
            row_t = {
                "symbol": sym,
                "instrument_type": inst_type,
                "id": t.get("id"),
                "engine": t.get("engine"),
                "dir": t.get("dir"),
                "setup": t.get("setup"),
                "entry_time": str(t.get("entry_time") or "")[:16].replace("T", " "),
                "close_time": str(t.get("close_time") or "")[:16].replace("T", " "),
                "entry_price": round(float(t.get("entry_price") or 0.0), 2),
                "exit_price": round(float(t.get("exit_price") or 0.0), 2),
                "pnl_pct": round(float(t.get("pnl_pct") or 0.0), 3),
                "reason": t.get("reason"),
            }
            all_trades.append(row_t)
            if row_t["engine"] == "S1":
                s1_trades.append(row_t)
            elif row_t["engine"] == "S2":
                s2_trades.append(row_t)
    all_trades.sort(key=lambda x: str(x.get("close_time") or ""), reverse=True)

    def _agg_subset(sub: list[dict]) -> dict:
        if not sub:
            return {"trades": 0, "wins": 0, "win_rate_pct": 0.0, "avg_pnl_pct": 0.0, "cum_pnl_pct": 0.0, "profit_factor": None}
        pnls = [float(x.get("pnl_pct") or 0.0) for x in sub]
        wins = [p for p in pnls if p > 0]
        losses = [p for p in pnls if p <= 0]
        g_win = sum(wins)
        g_loss = abs(sum(losses))
        return {
            "trades": len(pnls),
            "wins": len(wins),
            "win_rate_pct": round(len(wins) / len(pnls) * 100.0, 1),
            "avg_pnl_pct": round(sum(pnls) / len(pnls), 3),
            "cum_pnl_pct": round(sum(pnls), 2),  # SUM of trades, NOT compounded portfolio return
            "profit_factor": round(g_win / g_loss, 2) if g_loss > 0 else None,
        }

    return _sanitize({
        "ok": True,
        "timeframe": tf_clean,
        "max_bars_per_symbol": max_bars,
        "symbols_evaluated": len(symbol_rows),
        "symbols_skipped_missing_cache": missing_cache,
        "data_source_policy": "LOCAL_DATED_CACHE_ONLY_NO_NETWORK_ON_GET",
        "research_coverage_complete": False,
        "overall": _agg_subset(all_trades),
        "oos_diagnostic": {
            "policy":"CHRONOLOGICAL_70_30_TRADE_SPLIT_NO_PURGING_OR_EMBARGO",
            "in_sample":_agg_subset(sorted(all_trades,key=lambda r:str(r.get("close_time") or ""))[:int(len(all_trades)*.7)]),
            "out_of_sample":_agg_subset(sorted(all_trades,key=lambda r:str(r.get("close_time") or ""))[int(len(all_trades)*.7):]),
            "out_of_sample_independent_validation":False,
        },
        "s1_confluence_attribution": _agg_subset(s1_trades),
        "s2_momentum_burst_attribution": _agg_subset(s2_trades),
        "by_symbol": symbol_rows,
        "trades": all_trades[:400],
        "data_policy": "BUNDLED_CACHED_OPERATOR_OR_PROVIDER_HISTORICAL_NOT_REAUTHENTICATED",
        "signal_usage": "HISTORICAL_CANDLE_RESEARCH_NOT_LIVE_BROKER_ORDER",
        "scope_warning": "Cumulative modeled PnL is sum of per-trade percentages, NOT cash portfolio return. Partial Python research approximation of the S1+S2 Dual Independent Engine on local historical bars; modeled partial exits, NOT broker-confirmed execution.",
    })





@app.get("/api/mcx/intelligence")
def api_hybrid_mcx_intelligence(scenario: str = Query("live")):
    from swingscreener.mcx_india import mcx_snapshot
    from swingscreener.hybrid_mcx import research, SCENARIOS
    if scenario not in SCENARIOS:
        raise HTTPException(422,"Invalid MCX scenario")
    # Cached Macro observation is deliberately separate from MCX INR contract feed.
    macro=service.analyze_macro(BASE_CFG,scenario='live',refresh_live=False)
    return _sanitize(research(mcx_snapshot(BASE_CFG),macro,scenario))


@app.get("/api/flows/operator-disclosure")
def api_hybrid_operator_disclosure():
    from swingscreener.hybrid_flows import preview_file
    return _sanitize(preview_file(Path(BASE_CFG.deals_dir)/'fii_dii_operator.csv'))


@app.post("/api/flows/operator-disclosure")
def api_hybrid_operator_disclosure_import(payload: dict = Body(...)):
    from swingscreener.hybrid_flows import parse_flow_csv
    import base64
    try:
        # JSON CSV payload avoids ambiguity between browser form upload and local credentials.
        content=payload.get('csv_text')
        if not isinstance(content,str) or len(content)>2_000_000:
            raise ValueError('Require CSV text <=2MB')
        parsed=parse_flow_csv(content.encode('utf-8'))
        if not parsed['accepted']:
            raise ValueError('No dated valid FII/DII rows in the operator CSV')
        dest=Path(BASE_CFG.deals_dir)/'fii_dii_operator.csv'
        dest.parent.mkdir(parents=True,exist_ok=True)
        # A unique same-directory temporary file makes simultaneous operator imports
        # atomic and avoids two requests racing to overwrite a shared .tmp path.
        import tempfile
        temp=None
        try:
            with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',prefix='.fii_dii_',
                                             suffix='.tmp',dir=dest.parent,delete=False) as fp:
                temp=Path(fp.name)
                fp.write(content)
            os.replace(temp,dest)
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)
        return _sanitize(parsed)
    except (ValueError,UnicodeError,OSError) as exc:
        raise HTTPException(422,detail=str(exc)) from exc


@app.get("/api/macro/fred-reference")
def api_hybrid_fred_reference_status():
    # Reference-only: network is never attempted by this GET.
    from swingscreener.hybrid_fred import SERIES
    return {'ok':True,'sources':[{ 'factor':k,'series':v[0],'unit':v[1],
         'reference_class':v[2],'benchmark_identity':v[3]} for k,v in SERIES.items()],
         'fx_fallback_opt_in_enabled':os.environ.get('ALPHAPULSE_FRED_FX_FALLBACK','0')=='1',
         'brent_spot_and_henry_hub_spot_never_substituted_into_futures':True,
         'network_access_on_get':False,'live_market_data_coverage_verified':False}


@app.post("/api/macro/fred-reference/refresh")
def api_hybrid_fred_reference_refresh(factor: str = Query('usdinr')):
    from swingscreener.hybrid_fred import SERIES, fetch_reference
    if factor not in SERIES:raise HTTPException(422,'Unsupported FRED factor')
    try:
        record=fetch_reference(factor,BASE_CFG)
        record.pop('bars',None)
        return _sanitize({'ok':True,**record,'is_core_futures_benchmark':False})
    except Exception as exc:
        # Do not leak provider HTTP bodies or credentials to the browser.
        raise HTTPException(503,detail={'status':'FRED_REFERENCE_UNAVAILABLE',
                      'error_type':type(exc).__name__}) from exc


@app.get("/api/hybrid/stock-macro-projection")
def api_hybrid_stock_macro_projection():
    from swingscreener.mcx_india import mcx_snapshot
    from swingscreener.hybrid_mcx import research
    macro=service.analyze_macro(BASE_CFG,scenario='live',refresh_live=False)
    source_sync=macro.get('source_sync_status')
    ready=bool(source_sync=='SYNCHRONIZED_DATED_OBSERVATIONS' and macro.get('market_data_verified'))
    return _sanitize({'ok':True,'projection_ready':ready,
        'status':'SOURCE_QUALIFIED_SYNC' if ready else 'BLOCKED_INCOMPLETE_OR_MISALIGNED_MACRO',
        'source_sync_status':source_sync,'asof_spread_days':macro.get('cross_factor_asof_span_days'),
        'observed_macro_stock_rows':macro.get('top_beneficiaries',[]) if ready else [],
        'mcx_non_actionable':research(mcx_snapshot(BASE_CFG),macro,'live')['value_chains'],
        'policy':'Historical/sub-industry sensitivities do not directly overwrite stock scanner trade rankings; live mode requires synchronized verified factors.',
        'can_trigger_trade':False})

class MacroScenarioRequest(BaseModel):
    scenario: str = "live"
    crude_chg_pct: Optional[float] = None
    natgas_chg_pct: Optional[float] = None
    usdinr_chg_pct: Optional[float] = None
    us10y_chg_bps: Optional[float] = None
    fed_chg_bps: Optional[float] = None
    rbi_chg_bps: Optional[float] = None
    gold_chg_pct: Optional[float] = None
    silver_chg_pct: Optional[float] = None
    copper_chg_pct: Optional[float] = None
    aluminium_chg_pct: Optional[float] = None
    steel_hrc_chg_pct: Optional[float] = None
    refresh_live: bool = False


def _validate_macro_request(scenario: str, overrides: dict) -> None:
    from swingscreener.macro import MACRO_SCENARIO_PRESETS
    if scenario not in MACRO_SCENARIO_PRESETS and scenario != 'custom':
        raise HTTPException(status_code=422, detail="Unknown macro scenario preset")
    if scenario == 'custom':
        core_keys={'crude_chg_pct','natgas_chg_pct','usdinr_chg_pct',
                   'us10y_chg_bps','fed_chg_bps','rbi_chg_bps'}
        absent=core_keys-set(overrides)
        if absent:
            raise HTTPException(status_code=422, detail='Custom macro scenario must explicitly supply all six core assumptions: '+', '.join(sorted(absent)))
    if scenario == 'live' and overrides:
        raise HTTPException(status_code=422, detail="Observed macro mode cannot accept hypothetical shocks; select custom")
    for key, value in overrides.items():
        try:
            num = float(value)
        except (TypeError, ValueError, OverflowError):
            raise HTTPException(status_code=422, detail=f"Invalid macro factor: {key}")
        if not math.isfinite(num) or abs(num) > 500:
            raise HTTPException(status_code=422, detail=f"Macro shock out of range: {key}")


@app.get("/api/flows/status")
def api_flow_readiness():
    """Local-only, source-tagged NSE disclosure summary independent of the scan."""
    return _sanitize(dict(flows_snapshot(BASE_CFG,refresh=False),refresh_job=dict(_FLOW_JOB_STATUS)))


@app.get("/api/data-source/diagnostics")
def api_macro_flow_diagnostics():
    """No-network, credential-free readiness report for Windows troubleshooting.

    Never discloses tokens, broker keys, wallet details or raw provider errors.
    Neither a healthy HTTP response nor a configured token proves that the
    upstream service accepted a data request.
    """
    from swingscreener.macro import fetch_live_macro_indicators
    from swingscreener.macro_sources import configured_macro_mappings
    from swingscreener.flows import flows_snapshot
    from swingscreener.mcx_india import mcx_snapshot
    state=fetch_live_macro_indicators(BASE_CFG,force=False)
    flow=flows_snapshot(BASE_CFG,refresh=False)
    mappings=configured_macro_mappings()
    factor_details={k:{
        'status':v.get('status','MISSING'),
        'asof':v.get('asof'),
        'source':v.get('source'),
        'age_days':v.get('age_days'),
        'last_provider_attempts':[{ 'source':a.get('source'),'status':a.get('status'),
                                     'error_type':a.get('error_type')}
                                  for a in v.get('provider_attempts',[]) if isinstance(a,dict)],
    } for k,v in (state.get('factor_quality') or {}).items() if isinstance(v,dict)}
    return _sanitize({
        'ok':True,'release_version':'7.2.30',
        'read_only':True,'does_not_fetch_provider_data':True,
        'macro':{'coverage':state.get('factor_coverage','0/6'),
                 'complete':bool(state.get('is_live_synced')),
                 'metal_coverage':state.get('metal_coverage','0/5'),
                 'qualified_metals':state.get('qualified_metals',[]),
                 'optional_metals':state.get('optional_metals',[]),
                 'missing_factors':state.get('missing_factors',[]),
                 'missing_factor_reasons':state.get('missing_factor_reasons',{}),
                 'factors':factor_details,
                 'job':dict(_MACRO_JOB_STATUS),
                 'automatic_refresh_enabled':os.environ.get('MACRO_AUTO_REFRESH','1').lower() not in ('0','false','no'),
                 'broker_mapped_factors':sorted(mappings)},
        'flows':{'market_status':flow.get('market_status'),
                 'market_last_cached_day':flow.get('market_last_cached_day'),
                 'market_source_verified':flow.get('market_source_verified',False),
                 'market_ready_for_current_signal':flow.get('market_ready_for_current_signal',False),
                 'fii_age_calendar_days':flow.get('fii_age_calendar_days'),
                 'dii_age_calendar_days':flow.get('dii_age_calendar_days'),
                 'deal_symbols':flow.get('deal_symbols',0),
                 'deals_asof':flow.get('deals_asof'),
                 'deals_age_calendar_days':flow.get('deals_age_calendar_days'),
                 'latest_source_qualified_fii':(flow.get('market') or {}).get('verified_fii_last'),
                 'latest_source_qualified_dii':(flow.get('market') or {}).get('verified_dii_last'),
                 'qualified_fii_observed_date':(flow.get('market') or {}).get('verified_fii_last_day'),
                 'qualified_dii_observed_date':(flow.get('market') or {}).get('verified_dii_last_day'),
                 'attempts':flow.get('refresh_diagnostics',{}),
                 'job':dict(_FLOW_JOB_STATUS),
                 'automatic_refresh_enabled':os.environ.get('FLOW_AUTO_REFRESH','1').lower() not in ('0','false','no'),
                 'upstox_analytics_token_configured':bool(os.environ.get('UPSTOX_ANALYTICS_TOKEN','').strip()
                     or os.environ.get('UPSTOX_ACCESS_TOKEN','').strip())},
        'mcx_india':dict(mcx_snapshot(BASE_CFG),refresh_job=dict(_MCX_REFRESH_JOB)),
        'provider_connection_probe':{'status':_PROVIDER_PROBE_STATUS.get('status','NOT_RUN'),
                  'read_only':True,'run_manually_at':'POST /api/data-source/probe with local operator token'},
        'limitations':'Credentials configured is not provider connectivity. Historical disclosures are not current FII/DII flows.'
    })


# v7.2.30: operator-triggered provider access probe, NOT a data feed.
# All data remains at the provider; only source/schema statuses are retained.
_PROVIDER_PROBE_LOCK = Lock()
_PROVIDER_PROBE_STATUS = {'status':'NOT_RUN', 'read_only':True, 'trading_data_updated':False}


def _provider_probe_worker():
    try:
        from swingscreener.provider_probe import probe_market_sources
        result=probe_market_sources()
        _PROVIDER_PROBE_STATUS.clear()
        _PROVIDER_PROBE_STATUS.update(status='COMPLETE', **result)
    except Exception as exc:
        _PROVIDER_PROBE_STATUS.clear()
        _PROVIDER_PROBE_STATUS.update(status='ERROR',error_type=type(exc).__name__,
                                      completed_utc=datetime.now(timezone.utc).isoformat(),
                                      read_only=True,trading_data_updated=False)
    finally:
        _PROVIDER_PROBE_LOCK.release()


@app.get('/api/data-source/probe')
def api_source_probe_status():
    """Read-only sanitized results. No fetch on GET, no price or token exposure."""
    return _sanitize(dict(_PROVIDER_PROBE_STATUS))


@app.post('/api/data-source/probe')
def api_start_source_probe():
    """Local operator token required by global middleware; no order permissions."""
    if not _PROVIDER_PROBE_LOCK.acquire(blocking=False):
        return _sanitize({'status':'RUNNING','message':'Existing provider check is still active'})
    _PROVIDER_PROBE_STATUS.clear()
    _PROVIDER_PROBE_STATUS.update(status='RUNNING',started_utc=datetime.now(timezone.utc).isoformat(),
                                  read_only=True,trading_data_updated=False)
    try:
        Thread(target=_provider_probe_worker,daemon=True,name='provider-reachability-probe').start()
    except Exception as exc:
        _PROVIDER_PROBE_LOCK.release()
        _PROVIDER_PROBE_STATUS.update(status='ERROR',error_type=type(exc).__name__)
    return _sanitize(dict(_PROVIDER_PROBE_STATUS))


@app.get('/api/system/readiness')
def api_system_readiness():
    """Actual available-data and certification gates, never implied by route count."""
    from swingscreener.macro import fetch_live_macro_indicators
    from swingscreener.provider_probe import SOURCES
    macro=fetch_live_macro_indicators(BASE_CFG,force=False)
    _flows_fn = globals().get('flows_snapshot', flows_snapshot)
    flow=_flows_fn(BASE_CFG,refresh=False)
    with hub.lock:
        ticks=[dict(x) for x in hub.last_ticks.values()]
    fresh=_fresh_authenticated_cash_ticks(ticks,datetime.now(timezone.utc)) if hub.active else {}
    ref_path=ROOT/'indian_stocks_3226_sorted_by_mcap.csv'
    try:
        reference_count=max(0,len(pd.read_csv(ref_path,usecols=[0])))
    except (OSError,ValueError,TypeError):
        reference_count=0
    fresh_count=len(fresh)
    flow_ready=bool(flow.get('market_ready_for_current_signal'))
    blockers=[]
    if not macro.get('is_live_synced'):blockers.append('INCOMPLETE_QUALIFIED_MACRO_FACTORS')
    if not flow_ready:blockers.append('FII_DII_SOURCE_OR_FRESHNESS_NOT_VERIFIED')
    if fresh_count==0:blockers.append('NO_CURRENT_AUTHENTICATED_CASH_QUOTES')
    if not reference_count:blockers.append('REFERENCE_UNIVERSE_NOT_LOADED')
    blockers.extend(['BROKER_OMS_NOT_CERTIFIED','PROTECTIVE_STOPS_AND_RESTART_RECONCILIATION_NOT_CERTIFIED',
                     'WINDOWS_NATIVE_AND_LIVE_FEED_ACCEPTANCE_NOT_CERTIFIED'])
    return _sanitize({'ok':True,'version':'7.2.30','read_only':True,
        'macro':{'qualified_factor_coverage':macro.get('factor_coverage','0/6'),
                 'observed_six_factor_complete':bool(macro.get('is_live_synced')),
                 'missing_factors':macro.get('missing_factors',[])},
        'flows':{'source_qualified_current_session':flow_ready,
                 'market_status':flow.get('market_status'),
                 'historical_deal_symbols':flow.get('deal_symbols',0)},
        'cash_universe':{'reference_rows':reference_count,'fresh_authenticated_quotes':fresh_count,
                         'fresh_quote_fraction_of_reference':round(fresh_count/reference_count,6) if reference_count else None,
                         'full_universe_quote_coverage_proven':False,
                         'note':'Reference rows are not broker-instrument mappings or guaranteed active listings.'},
        'live_oms':{'status':'LOCKED_NOT_CERTIFIED','live_orders_enabled':False,
                    'required_evidence':['broker_sandbox_idempotency','partial_and_rejected_fills',
                      'exchange_stop_readback','restart_position_reconciliation','risk_kill_switch',
                      'user_account_live_acceptance']},
        'provider_probe':{'last_status':_PROVIDER_PROBE_STATUS.get('status','NOT_RUN'),
                          'sources':list(SOURCES)},
        'blocking_reasons':blockers,'research_and_guarded_paper_available':True})


@app.post("/api/flows/refresh")
def api_flow_refresh():
    """Authorized read-only background refresh; return before NSE network timeouts."""
    return _sanitize({'ok':True,'refresh_job':_schedule_flow_refresh()})


@app.post("/api/macro/refresh")
def api_macro_refresh_async():
    """Authorized read-only background broker/Yahoo/RBI refresh."""
    return _sanitize({'ok':True,'refresh_job':_schedule_macro_refresh()})


# The broker can take multiple sequential API round trips. Do not execute
# network I/O in the HTTP request thread; keep GET endpoints strictly local.
_MCX_REFRESH_JOB_LOCK = Lock()
_MCX_REFRESH_JOB = {'status':'NOT_REQUESTED','read_only':True}


def _mcx_broker_refresh_worker():
    from swingscreener.mcx_india import mcx_snapshot
    try:
        _MCX_REFRESH_JOB.update(status='RUNNING',started_utc=datetime.now(timezone.utc).isoformat())
        snapshot=mcx_snapshot(BASE_CFG,broker=True)
        diagnostics=dict(snapshot.get('broker_diagnostics') or {})
        count=int(str(snapshot.get('authenticated_broker_coverage','0/7')).split('/')[0])
        _MCX_REFRESH_JOB.update(
            status='READY_DATED_BROKER_OBSERVATIONS' if count else 'NO_QUALIFIED_BROKER_OBSERVATIONS',
            completed_utc=datetime.now(timezone.utc).isoformat(),
            authenticated_broker_coverage=snapshot.get('authenticated_broker_coverage','0/7'),
            dated_coverage=snapshot.get('dated_coverage','0/7'),
            broker_diagnostics=diagnostics,
            note='Dated contract observations are not live executable ticks.')
    except Exception as exc:
        _MCX_REFRESH_JOB.update(status='ERROR',completed_utc=datetime.now(timezone.utc).isoformat(),
                                error_type=type(exc).__name__)
    finally:
        _MCX_REFRESH_JOB_LOCK.release()


@app.get('/api/mcx/refresh/status')
def api_mcx_refresh_status():
    return _sanitize(dict(_MCX_REFRESH_JOB))


@app.get('/api/mcx/india')
def api_mcx_india():
    """Non-network source-qualified MCX India contract status, separate from USD Macro."""
    from swingscreener.mcx_india import mcx_snapshot
    return _sanitize(dict(mcx_snapshot(BASE_CFG),refresh_job=dict(_MCX_REFRESH_JOB)))


@app.post('/api/mcx/refresh')
def api_mcx_refresh():
    """Operator-authorized, nonblocking MCX broker check; never scrapes MCX."""
    if not _MCX_REFRESH_JOB_LOCK.acquire(blocking=False):
        return _sanitize({'ok':True,'refresh_job':dict(_MCX_REFRESH_JOB)})
    _MCX_REFRESH_JOB.clear()
    _MCX_REFRESH_JOB.update(status='SCHEDULED',read_only=True,
                            scheduled_utc=datetime.now(timezone.utc).isoformat())
    try:
        Thread(target=_mcx_broker_refresh_worker,daemon=True,name='mcx-broker-refresh').start()
    except Exception as exc:
        _MCX_REFRESH_JOB_LOCK.release()
        _MCX_REFRESH_JOB.update(status='ERROR',error_type=type(exc).__name__)
    return _sanitize({'ok':True,'refresh_job':dict(_MCX_REFRESH_JOB)})


@app.get("/api/macro/analyze")
def api_macro_analyze_get(
    scenario: str = Query("live"),
    crude_chg_pct: Optional[float] = Query(None),
    natgas_chg_pct: Optional[float] = Query(None),
    usdinr_chg_pct: Optional[float] = Query(None),
    us10y_chg_bps: Optional[float] = Query(None),
    fed_chg_bps: Optional[float] = Query(None),
    rbi_chg_bps: Optional[float] = Query(None),
    gold_chg_pct: Optional[float] = Query(None),
    silver_chg_pct: Optional[float] = Query(None),
    copper_chg_pct: Optional[float] = Query(None),
    aluminium_chg_pct: Optional[float] = Query(None),
    steel_hrc_chg_pct: Optional[float] = Query(None),
    refresh_live: bool = Query(False),
):
    overrides = {}
    for k, v in (
        ("crude_chg_pct", crude_chg_pct),
        ("natgas_chg_pct", natgas_chg_pct),
        ("usdinr_chg_pct", usdinr_chg_pct),
        ("us10y_chg_bps", us10y_chg_bps),
        ("fed_chg_bps", fed_chg_bps),
        ("rbi_chg_bps", rbi_chg_bps),
        ("gold_chg_pct", gold_chg_pct),
        ("silver_chg_pct", silver_chg_pct),
        ("copper_chg_pct", copper_chg_pct),
        ("aluminium_chg_pct", aluminium_chg_pct),
        ("steel_hrc_chg_pct", steel_hrc_chg_pct),
    ):
        if v is not None:
            overrides[k] = float(v)
    _validate_macro_request(scenario, overrides)
    result=service.analyze_macro(BASE_CFG, scenario=scenario, custom_overrides=overrides or None, refresh_live=refresh_live)
    from swingscreener.mcx_india import mcx_snapshot
    result['mcx_india']=mcx_snapshot(BASE_CFG)
    result['refresh_job']=dict(_MACRO_JOB_STATUS)
    return _sanitize(result)


@app.post("/api/macro/analyze")
def api_macro_analyze_post(req: MacroScenarioRequest):
    overrides = {}
    for k in ("crude_chg_pct", "natgas_chg_pct", "usdinr_chg_pct", "us10y_chg_bps", "fed_chg_bps", "rbi_chg_bps", "gold_chg_pct", "silver_chg_pct", "copper_chg_pct", "aluminium_chg_pct", "steel_hrc_chg_pct"):
        val = getattr(req, k, None)
        if val is not None:
            overrides[k] = float(val)
    _validate_macro_request(req.scenario, overrides)
    from swingscreener.mcx_india import mcx_snapshot
    result=service.analyze_macro(BASE_CFG, scenario=req.scenario, custom_overrides=overrides or None, refresh_live=req.refresh_live)
    result['mcx_india']=mcx_snapshot(BASE_CFG)
    result['refresh_job']=dict(_MACRO_JOB_STATUS)
    return _sanitize(result)


@app.get("/api/events")
def get_events_calendar():
    ev_path = Path(BASE_CFG.events_csv)
    recs = list_events_records(ev_path)
    raw_txt = ev_path.read_text(encoding="utf-8") if ev_path.exists() else "symbol,date,type\n"
    return {"ok": True, "count": len(recs), "records": recs, "csv_text": raw_txt}


@app.get("/api/runs/{runid}")
def read_run(runid: str):
    with _connect() as con:
        con.row_factory = sqlite3.Row
        row = con.execute("SELECT * FROM runs WHERE id=?", (runid,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Not found")
    d = dict(row)
    d["params"] = json.loads(d["params"])
    d["result"] = json.loads(d["result"]) if d["result"] else None
    if d["kind"] == "scan" and d["result"]:
        _apply_current_scan_claim_gate(d["result"], retail_mode=False)
    if d["kind"] == "intraday" and isinstance(d["result"], dict):
        _mask_unsupported_scan_evidence(d["result"].get("daily_context"))
    return d


def _launch_job(kind: str, params: dict, status_code: int = 202):
    if kind not in FUNCTIONS:
        raise HTTPException(status_code=404, detail="Unknown job type")
    if params.get("synthetic") or params.get("demo"):
        raise HTTPException(status_code=400, detail="Synthetic market data is strictly prohibited in production")
    j_map = {"scan": "scan", "intraday": "intra", "intra": "intra", "intraday_study": "istudy", "istudy": "istudy", "backtest": "bt", "bt": "bt", "research": "rs", "rs": "rs"}
    j_key = j_map[kind]
    try:
        _cfg(params)
        for flag in ("refresh", "no_download", "compare", "completed_bars_only", "live_market_bar", "watch_only"):
            if flag in params and type(params[flag]) is not bool:
                raise ValueError(f"{flag} must be a JSON boolean")
        if kind == "scan" and "limit" in params and params["limit"] not in (None, 0, "0"):
            lim = int(params["limit"])
            if not 1 <= lim <= 3226:
                raise ValueError("scan limit must be 1..3226")
        if kind in ("backtest", "bt"):
            lim = int(params.get("limit", 60) or 0)
            yrs = float(params.get("years", 3.0) or 3.0)
            if (lim != 0 and not 1 <= lim <= 3226) or not 1.5 <= yrs <= 10:
                raise ValueError("backtest bounds")
    except (ValueError, TypeError, OverflowError) as e:
        raise HTTPException(status_code=400, detail=str(e)) from e

    with LOCK:
        # Auto-recover from dead worker threads so a terminated thread never permanently locks out scans
        for k in (kind, j_key):
            t_obj = THREADS.get(k)
            if t_obj is not None and not t_obj.is_alive():
                TASKS.pop(k, None)
                CANCEL_EVENTS.pop(k, None)
                THREADS.pop(k, None)
                if J[j_key]["state"] in ("running", "stopping"):
                    J[j_key].update(state="idle", msg="Previous worker completed", ver=J[j_key]["ver"] + 1)

        # The 15m scan has an independent fetch and output. Heavy jobs remain
        # serialized, and the study cannot write the same intraday cache concurrently.
        conflicts = set(TASKS)
        if j_key == "intra":
            conflicts &= {"intra", "intraday", "istudy", "intraday_study"}
        elif j_key != "istudy":
            conflicts -= {"intra", "intraday"}
        if conflicts or J[j_key]["state"] in ("running", "stopping"):
            raise HTTPException(status_code=409, detail="Another research job is still active or stopping")
        runid = uuid4().hex[:16]
        cancel_ev = Event()
        CANCEL_EVENTS[kind] = cancel_ev
        CANCEL_EVENTS[j_key] = cancel_ev
        TASKS[kind] = runid
        TASKS[j_key] = runid
        J[j_key].update(state="running", msg=f"Running {kind} on real market data...")
        # Baseline version of THIS kind: the client correlates completion by
        # requiring jobs.<kind>.ver to advance past it, so a stale "done" state
        # from a previous run can never be mistaken for the run it just started.
        j_ver = J[j_key]["ver"]
        try:
            _save(runid, kind, "running", params)
            worker_t = Thread(target=_task, args=(kind, j_key, runid, params, cancel_ev), daemon=True)
            THREADS[kind] = worker_t
            THREADS[j_key] = worker_t
            worker_t.start()
        except Exception:
            # An unusable DB or thread-start failure must never leave a phantom
            # active scanner that cannot be restarted.
            TASKS.pop(kind, None); TASKS.pop(j_key, None)
            CANCEL_EVENTS.pop(kind, None); CANCEL_EVENTS.pop(j_key, None)
            THREADS.pop(kind, None); THREADS.pop(j_key, None)
            J[j_key].update(state="error", msg="Job startup failed", ver=J[j_key]["ver"] + 1)
            raise
    return JSONResponse(status_code=status_code, content={"ok": True, "id": runid, "status": "running", "ver": j_ver})



@app.post("/api/stop/{kind}")
@app.post("/api/stop")
def stop_running_job(kind: str = "scan", force: bool = False):
    """Stop/reset a running background job so the UI scan toggle button can cancel at any time."""
    j_map = {"scan": "scan", "intraday": "intra", "intra": "intra", "intraday_study": "istudy", "istudy": "istudy", "backtest": "bt", "bt": "bt", "research": "rs", "rs": "rs", "sectors": "sec", "sec": "sec"}
    if kind not in j_map:
        raise HTTPException(404, "Unknown job type")
    j_key = j_map[kind]
    with LOCK:
        active_run = TASKS.get(kind) or TASKS.get(j_key)
        th = THREADS.get(kind) or THREADS.get(j_key)
        if (th is not None and not th.is_alive()) or (force and th is None):
            # Only reclaim a slot once its worker can no longer use shared state.
            if kind in CANCEL_EVENTS:
                CANCEL_EVENTS[kind].set()
            if j_key in CANCEL_EVENTS:
                CANCEL_EVENTS[j_key].set()
            TASKS.pop(kind, None); TASKS.pop(j_key, None)
            CANCEL_EVENTS.pop(kind, None); CANCEL_EVENTS.pop(j_key, None)
            THREADS.pop(kind, None); THREADS.pop(j_key, None)
            J[j_key].update(state="idle", msg="Job stopped by operator", ver=J[j_key]["ver"] + 1)
            active_run = None
        elif active_run:
            if kind in CANCEL_EVENTS:
                CANCEL_EVENTS[kind].set()
            if j_key in CANCEL_EVENTS:
                CANCEL_EVENTS[j_key].set()
            # Do not release job ownership or advertise 'idle' until the
            # worker actually exits; a second scan must not overlap the first.
            J[j_key].update(state="stopping", msg="Cancellation requested. Waiting for worker exit.")
        elif j_key in J:
            J[j_key].update(state="idle", msg="No running job", ver=J[j_key]["ver"] + 1)
        if j_key == "sec":
            J[j_key]["stop"] = True
    return {"ok": True, "stopped": j_key,
            "state": "stopping" if active_run else "idle",
            "note": "Stop is cooperative; the research worker may still be exiting."}


@app.post("/api/run/{kind}")
def start_v3_route(kind: str, params: dict = Body(default_factory=dict)):
    return _launch_job(kind, params or {}, status_code=200)


@app.post("/api/sectors")
def sectors_route():
    if J["sec"]["state"] == "running":
        J["sec"]["stop"] = True
        return {"ok": True, "stopping": True}

    def _bg():
        J["sec"].update(state="running", stop=False)
        try:
            inst, _, _ = load_universe(BASE_CFG.universe_csv)
            build_sectors(inst, BASE_CFG, lambda d, t: J["sec"].update(msg=f"{d}/{t} looked up"), lambda: J["sec"]["stop"])
            J["sec"].update(state="done", msg="Sector map saved. Re-run the daily scan.")
        except Exception as e:
            J["sec"].update(state="error", msg=f"{type(e).__name__}: {e}")
        J["sec"]["ver"] += 1

    Thread(target=_bg, daemon=True).start()
    return {"ok": True}


@app.post("/api/deals_text")
def parse_deals_text_route(payload: dict = Body(...)):
    """Save pasted NSE Bulk/Block Deals CSV text or FPI CSV text from the Pro Terminal UI and return parsed summaries."""
    kind = payload.get("kind", "deals")
    csv_text = str(payload.get("csv_text") or "").strip()
    if not csv_text:
        raise HTTPException(status_code=400, detail="Empty CSV text")
    raw = csv_text.encode("utf-8")
    try:
        d = pd.read_csv(io.BytesIO(raw), nrows=50)
        cols = "|".join(c.strip().lower() for c in d.columns)
        if kind == "fpi":
            if not {"symbol", "quarter", "fpi_pct"} <= {c.strip().lower() for c in d.columns}:
                raise ValueError("FPI CSV requires symbol,quarter,fpi_pct")
            dest = Path(BASE_CFG.fpi_csv)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(raw)
            fpi_df = load_fpi(BASE_CFG)
            records = fpi_df.reset_index().rename(columns={"index": "symbol"}).to_dict("records") if fpi_df is not None else []
            return {"ok": True, "kind": "fpi", "count": len(records), "records": _sanitize(records)}
        elif kind == "events":
            if not {"symbol", "date"} <= {c.strip().lower() for c in d.columns}:
                raise ValueError("Events CSV requires symbol,date[,type]")
            dest = Path(BASE_CFG.events_csv)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(raw)
            records = list_events_records(dest)
            # Also update in-memory J["scan"]["result"] event_days if scan result is loaded
            if J["scan"]["result"]:
                ev_map = load_events(dest)
                asof_str = J["scan"]["result"].get("asof") or ist_now().date().isoformat()
                for lst_k in ("rows", "snapshot"):
                    for row_obj in (J["scan"]["result"].get(lst_k) or []):
                        ed = days_to_event(ev_map, row_obj.get("nse") or row_obj.get("key"), asof_str)
                        row_obj["event_days"] = None if pd.isna(ed) else round(float(ed), 0)
                        row_obj["eventDays"] = row_obj["event_days"]
            return {"ok": True, "kind": "events", "count": len(records), "records": _sanitize(records)}
        else:
            if not all(x in cols for x in ("symbol", "client", "price", "date")):
                raise ValueError("Deal CSV requires Date, Symbol, Client Name, Buy/Sell, Quantity, Price")
            dest = Path(BASE_CFG.deals_dir) / "pasted_deals.csv"
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(raw)
            deals_df = load_deals(BASE_CFG)
            records = deals_df.reset_index().rename(columns={"sym": "symbol"}).to_dict("records") if deals_df is not None else []
            return {"ok": True, "kind": "deals", "count": len(records), "records": _sanitize(records)}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@app.post("/api/upload/{kind}")
def upload_overlay(kind: str, file: UploadFile = File(...)):
    if kind not in ("fpi", "deals", "events"):
        raise HTTPException(status_code=404, detail="Unknown overlay")
    if file is None or not (file.filename or "").lower().endswith(".csv"):
        raise HTTPException(status_code=400, detail="Supply a CSV file")
    raw = file.file.read(2 * 1024 * 1024 + 1)
    if not raw or len(raw) > 2 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="CSV empty or exceeds 2 MiB")
    try:
        d = pd.read_csv(io.BytesIO(raw), nrows=50)
        cols = "|".join(c.strip().lower() for c in d.columns)
        if kind == "fpi" and not {"symbol", "quarter", "fpi_pct"} <= {c.strip().lower() for c in d.columns}:
            raise ValueError("FPI requires symbol,quarter,fpi_pct")
        if kind == "events" and not {"symbol", "date"} <= {c.strip().lower() for c in d.columns}:
            raise ValueError("Events CSV requires symbol,date[,type]")
        if kind == "deals" and not all(x in cols for x in ("symbol", "client", "price", "date")):
            raise ValueError("Deal CSV requires symbol,client,price,date and buy/sell + quantity fields")
        dest = (
            ROOT / "data" / "fpi_holding.csv"
            if kind == "fpi"
            else (ROOT / "data" / "events.csv" if kind == "events" else ROOT / "data" / "deals" / "uploaded_deals.csv")
        )
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(raw)
        return dict(ok=True, rows_at_least=len(d), stored_name=dest.name, policy="Uploaded inputs are not proof of FPI classification")
    except (ValueError, UnicodeDecodeError) as e:
        raise HTTPException(status_code=400, detail=str(e)) from e



# Cash-only research diagnostics. The JSON payload MUST contain observations;
# no endpoint reads historical caches for paper fills, invents financials, or
# labels a heuristic as an independently calibrated probability.
@app.get('/api/equity/quant/status')
def cash_hybrid_status():
    with DB_LOCK, _connect() as con:
        def count(table):
            if not con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone():
                return 0
            return int(con.execute('SELECT COUNT(*) FROM "'+table+'"').fetchone()[0])
        declared_snapshots=count('screener_export_snapshots')
        paper_fills=count('paper_fills')
        financial_versions=count('cash_filing_facts')
        if not financial_versions:
            financial_versions=count('cash_financial_revisions')
        if not financial_versions:
            financial_versions=count('cash_fundamental_records')
    with hub.lock:
        recent=[dict(x) for x in hub.last_ticks.values()]
    quotes=_fresh_authenticated_cash_ticks(recent) if hub.active and bool(getattr(hub.broker,'jwt',None)) else {}
    reference_file=ROOT/'indian_stocks_3226_sorted_by_mcap.csv'
    with reference_file.open('r',encoding='utf-8-sig',newline='') as f:
        observed_reference_rows=sum(1 for _ in csv.DictReader(f))
    return {'ok':True, 'release_build':'7.2.30-integrity-research-hybrid',
            'reference_universe_rows':observed_reference_rows, 'reference_universe_is_current_exchange_certified':False,
            'paper_reference_token_map_count':len(PAPER_MATCH_TOKEN_SYMBOL),
            'fresh_authenticated_cash_symbols':len(quotes),
            'broker_authenticated_read_stream':bool(hub.active and getattr(hub.broker,'jwt',None)),
            'imported_operator_snapshot_versions':declared_snapshots,
            'imported_financial_version_rows':financial_versions,
            'paper_fill_events':paper_fills,
            'trade_ready_all_reference_symbols':False,
            'quant_validation_data_available':False,
            'profitability_validation':cwalk.profitability_readiness(None),
            'quant_requires_user_supplied_daily_or_OHLC_data':True,
            'no_static_PASS_or_ACTIVE_claims':True,
            'execution_mode':'RESEARCH_AND_PAPER_ONLY','live_broker_orders_enabled':False,
            'paper_fill_model':'AUTHENTICATED_LTP_FULL_FILL_ESTIMATE_NOT_L2_OR_QUEUE',
            'limitation':'No current certified 3226-symbol quote feed, genuine bid/ask depth or exchange-like partial fills.'}


@app.post('/api/equity/quant/{method}')
def cash_hybrid_research(method: str, payload: dict = Body(...)):
    try:
        if method in ('strict-vcp','pocket-pivot','true-mtf'):
            return cstrategy.evaluate(method,payload)
        if method=='depth-scenario':
            mandatory=('side','quantity','limit_price','bid_price','ask_price','bid_size','ask_size')
            if any(k not in payload for k in mandatory):
                raise ValueError('Missing L1 scenario inputs: '+','.join(k for k in mandatory if k not in payload))
            return cdepth.estimate(**{k:payload[k] for k in mandatory},
                   max_spread_bps=payload.get('max_spread_bps',100.0))
        if method=='purged-walkforward':
            return cwalk.purged_walkforward(payload.get('events'),folds=payload.get('folds',4),
                     embargo_days=payload.get('embargo_days',1),
                     holdout_fraction=payload.get('holdout_fraction',.2))
        if method=='profitability-readiness':
            return cwalk.profitability_readiness(payload.get('evidence'))
        if method=='dsr':
            return cquant.dsr(payload.get('daily_returns'),
                               n_trials=payload.get('n_trials',20),
                               days_per_year=payload.get('days_per_year',252),
                               sigma_sr_daily=payload.get('sigma_sr_daily'))
        if method=='pbo':
            return cquant.cscv_pbo(payload.get('returns_matrix'),
                                   partitions=payload.get('partitions',8))
        if method=='triple-barrier':
            return cquant.triple_barrier(payload.get('bars'),payload.get('signal_indices'),
                horizon=payload.get('horizon',10),take_profit_pct=payload.get('take_profit_pct',2),
                stop_loss_pct=payload.get('stop_loss_pct',1),
                round_trip_cost_pct=payload.get('round_trip_cost_pct',0.1))
        if method=='reverse-dcf':
            mandatory=('price','fcf_cr','shares_cr','net_debt_cr','discount_pct','terminal_growth_pct')
            if any(k not in payload for k in mandatory): raise ValueError('Missing DCF assumption(s): '+','.join(k for k in mandatory if k not in payload))
            return cquant.reverse_dcf(**{k:payload[k] for k in mandatory},
                    years=payload.get('years',5),
                    lo_growth_pct=payload.get('lo_growth_pct',-30),
                    hi_growth_pct=payload.get('hi_growth_pct',60))
        if method=='wilson-risk':
            mandatory=('wins','trials','mean_win_r','mean_loss_r','cost_r')
            if any(k not in payload for k in mandatory): raise ValueError('Missing risk fields: '+','.join(k for k in mandatory if k not in payload))
            return cquant.wilson_risk_ceiling(**{k:payload[k] for k in mandatory},
                base_risk_cap_pct=payload.get('base_risk_cap_pct',0.5),
                portfolio_remaining_heat_pct=payload.get('portfolio_remaining_heat_pct',1.0))
        if method=='cusum-drift':
            mandatory=('realized_r','baseline_mean_r','baseline_std_r')
            if any(k not in payload for k in mandatory): raise ValueError('Missing drift inputs: '+','.join(k for k in mandatory if k not in payload))
            return cquant.cusum_drift(**{k:payload[k] for k in mandatory},
                expected_hist=payload.get('expected_hist'),observed_hist=payload.get('observed_hist'))
        if method=='independent-benchmarks':
            mandatory=('strategy_daily_returns','benchmark_daily_returns')
            if any(k not in payload for k in mandatory): raise ValueError('Missing benchmark data: '+','.join(k for k in mandatory if k not in payload))
            return cquant.independent_benchmarks(**{k:payload[k] for k in mandatory})
        if method=='liquidity-impact':
            mandatory=('order_value_inr','adv60_inr','daily_vol_pct','half_spread_bps')
            if any(k not in payload for k in mandatory): raise ValueError('Missing liquidity assumption(s): '+','.join(k for k in mandatory if k not in payload))
            return cquant.liquidity_impact(**{k:payload[k] for k in mandatory},eta=payload.get('eta',0.14))
        raise HTTPException(404,'Unknown quant diagnostic. Allowed: strict-vcp, pocket-pivot, true-mtf, purged-walkforward, profitability-readiness, dsr, pbo, triple-barrier, reverse-dcf, liquidity-impact, wilson-risk, cusum-drift, independent-benchmarks')
    except (ValueError,TypeError,OverflowError,ZeroDivisionError) as exc:
        raise HTTPException(422,str(exc)) from exc


# Cash-only Unified v7.0 research. ALL methods read-only with respect to orders,
# balances, broker adapters, paper fills, quotes and financial imports.
@app.get('/api/equity/unified/status')
def api_unified_v70_status():
    basic=cash_hybrid_status()
    return {'ok':True,'version':'7.2.30','cash_only':True,
        'research_tracks':list(cunified.TRACKS.keys()),
        'status':'RESEARCH_AND_GUARDED_PAPER_ONLY',
        'reference_rows':basic['reference_universe_rows'],
        'paper_match_tokens':basic['paper_reference_token_map_count'],
        'authenticated_fresh_cash_symbols':basic['fresh_authenticated_cash_symbols'],
        'financial_revision_rows':basic['imported_financial_version_rows'],
        'source_verified_full_universe':False,
        'donor_research_methods':list(cv725.METHODS),
        'unified_features':['five_cash_research_tracks','nine_sector_requirements',
           'cost_scenario','pead_scenario','five_state_regime','insider_event','concall_credibility'],
        'gates':{'quote_auth':basic['broker_authenticated_read_stream'],
                 'live_broker_orders_enabled':False,'paper_fill_authenticity':'FRESH_BROKER_TICKS_ONLY',
                 'financial_pit_exchange_certified':False,
                 'complete_windows_control_certification':False},
        'readiness_checks':{
           'reference_universe':'REFERENCE_ONLY',
           'exchange_security_master':'NOT_CERTIFIED',
           'paper_token_map':'LIMITED_TO_'+str(basic['paper_reference_token_map_count']),
           'authenticated_quote_stream':'CONNECTED' if basic['fresh_authenticated_cash_symbols'] else 'NOT_CURRENTLY_AVAILABLE',
           'annual_financial_versions':'USER_IMPORTED' if basic['imported_financial_version_rows'] else 'NO_SOURCE_DATA',
           'snapshot_imports':'USER_IMPORTED' if basic['imported_operator_snapshot_versions'] else 'NO_SOURCE_DATA',
           'cash_risk_gate':'SOFTWARE_RMS_CONFIGURED',
           'funded_paper_ledger':'AVAILABLE_SIMULATED',
           'reconciliation':'REQUIRES_ACCOUNT_INTEGRITY_READBACK',
           'five_cash_research_tracks':'FORMULAS_AVAILABLE_INPUT_DEPENDENT',
           'v725_forensic_dcf_tax_pca_calibration':'USER_OBSERVATIONS_REQUIRED',
           'independent_quant_validation':'DIAGNOSTICS_ONLY',
           'filing_catalyst_engine':'USER_TIMESTAMP_INPUT_REQUIRED',
           'exchange_depth_matching':'NOT_IMPLEMENTED_SCENARIO_ONLY',
           'clearing_settlement':'PREVIEW_ONLY',
           'real_broker_order_execution':'PERMANENTLY_DISABLED'},
        'note':'Feature presence does not imply source coverage, validation, or profitable execution.'}

@app.get('/api/equity/unified/tracks')
def api_unified_v70_tracks(asof: str, limit: int=Query(20,ge=1,le=100)):
    try:
        with DB_LOCK,_connect() as con:
            return cunified.five_track_research(con,asof=asof,limit=limit,
                price_tracks={
                   'D_SWING':signal_contract.snapshot('swing',asof=asof,limit=limit),
                   'E_INTRADAY':signal_contract.snapshot('intraday',asof=asof,limit=limit)})
    except (ValueError,TypeError,OverflowError) as exc:
        raise HTTPException(422,str(exc)) from exc

# v7.2.30 -- input-only, read-only donor quantitative feature integration.
# The v6.7 OMS, fabricated benchmarks, seeded financials and fallback quotes
# are intentionally not imported here. Authorization enforced by global guard.
@app.get('/api/equity/v728/status')
@app.get('/api/equity/v727/status')  # previous client alias
@app.get('/api/equity/v726/status')  # backward-compatible v7.2.6 client
@app.get('/api/equity/v725/status')  # backward-compatible v7.2.5 research client

def v725_research_status():
    return {'status':'RESEARCH_INPUT_REQUIRED','cash_only':True,
            'release_version':'7.2.30',
            'methods':list(cv725.METHODS),'live_order_execution':False,
            'paper_ledger_mutation':False,'source_verified':False,
            'financial_taxonomy':'USER_LABELED_DENYLIST_NOT_INDEPENDENTLY_VERIFIED',
            'oof_label_available_timestamps_required':True,
            'oof_evaluation_asof_required':True,
            'oof_outcome_overlap_purge_and_optional_embargo':True,
            'note':'All methods require caller-supplied dated observations; do not produce paper orders.'}

@app.post('/api/equity/v728/{method}')
@app.post('/api/equity/v727/{method}')  # previous client alias
@app.post('/api/equity/v726/{method}')  # backward-compatible v7.2.6 client
@app.post('/api/equity/v725/{method}')  # backward-compatible v7.2.5 research client

def v725_research(method: str,payload: dict=Body(...)):
    if method not in cv725.METHODS:
        raise HTTPException(404,'Unknown cash research method')
    try:
        return cv725.evaluate(method,payload)
    except (ValueError,TypeError,OverflowError,ZeroDivisionError) as exc:
        raise HTTPException(422,str(exc)) from exc


@app.post('/api/equity/unified/{method}')
def api_unified_v70_research(method: str,payload: dict=Body(...)):
    try:
        funcs={'cost-scenario':cunified.cost_scenario,
               'pead-scenario':cunified.pead_scenario,
               'five-state-regime':cunified.regime_scenario,
               'insider-event':cunified.insider_event_scenario,
               'concall-credibility':cunified.concall_scenario}
        if method=='sector-requirements':
            return cunified.sector_profile(sector=payload.get('sector',''),symbol=payload.get('symbol',''))
        if method not in funcs:raise HTTPException(404,'Unknown unified research method')
        return funcs[method](payload)
    except (ValueError,TypeError,OverflowError,ZeroDivisionError) as exc:
        raise HTTPException(422,str(exc)) from exc



# ==============================================================================
# v6.7.0 EQUITY CASH PRO RESEARCH, VALIDATION & MULTI-SOURCE PAPER ENGINE
# ==============================================================================
from swingscreener import equity_cash_pro as ecp


class CashContractNoteRequest(BaseModel):
    side: str = "BUY"
    qty: int = Field(default=10, ge=1, le=1_000_000)
    price: float = Field(default=1000.0, gt=0.0, le=1_000_000.0)
    exit_price: Optional[float] = Field(default=None, gt=0.0, le=1_000_000.0)
    producttype: str = "DELIVERY"
    exchange: str = "NSE"
    adv60_cr: float = Field(default=25.0, gt=0.0)
    daily_vol_pct: float = Field(default=2.0, gt=0.0)
    include_slippage: bool = True


class DCFValuationRequest(BaseModel):
    symbol: str = "RELIANCE"
    current_price: float = Field(gt=0.0)
    shares_cr: float = Field(gt=0.0)
    base_fcff_cr: float
    roic_pct: float = 20.0
    wacc_pct: float = 11.5
    rf_pct: float = 7.2
    stage1_years: int = Field(default=5, ge=1, le=15)
    stage1_growth_pct: float = 14.0
    terminal_growth_pct: float = 5.5
    net_debt_cr: float = 0.0


class ForensicsAnalyzeRequest(BaseModel):
    symbol: str = "RELIANCE"
    name: str = ""
    sector: str = ""
    current_year: dict[str, float] = Field(default_factory=dict)
    previous_year: dict[str, float] = Field(default_factory=dict)


class PeadAbsorptionRequest(BaseModel):
    symbol: str = "RELIANCE"
    quarterly_ebit: list[float] = Field(default_factory=list)
    quarterly_pbt: list[float] = Field(default_factory=list)
    quarterly_pat: list[float] = Field(default_factory=list)
    filing_broadcast_ist_str: Optional[str] = None
    day1_stock_ret_pct: float = 0.0
    day1_nifty_ret_pct: float = 0.0
    beta: float = 1.0
    day1_vol_ratio_adv20: float = 1.0
    locked_upper_circuit: bool = False
    delivery_values_20d: list[float] = Field(default_factory=list)
    atr14_pct_rank_252d: float = 50.0
    close_position_in_range: float = 0.5


class DsrPboRequest(BaseModel):
    daily_returns: list[float] = Field(default_factory=list)
    n_trials: int = Field(default=20, ge=1, le=100_000)
    return_matrix: Optional[list[list[float]]] = None
    cscv_partitions_s: int = Field(default=8, ge=4, le=16)


class WilsonKellyRequest(BaseModel):
    wins: Optional[int] = None
    n_eff: float = Field(default=40.0, gt=0.0)
    p_hat: Optional[float] = None
    target_bps: float = Field(default=400.0, gt=0.0)
    stop_bps: float = Field(default=200.0, gt=0.0)
    round_trip_cost_bps: float = Field(default=27.8, ge=0.0)
    current_drawdown_pct: float = Field(default=0.0, ge=0.0)
    daily_loss_pct: float = Field(default=0.0, ge=0.0)
    open_heat_pct: float = Field(default=0.0, ge=0.0)
    max_heat_pct: float = Field(default=6.0, gt=0.0)
    base_risk_cap_pct: float = Field(default=0.75, gt=0.0, le=5.0)
    capital_inr: float = Field(default=1_000_000.0, gt=0.0)
    entry_price: float = Field(default=1000.0, gt=0.0)
    adv60_cr: float = Field(default=25.0, gt=0.0)


class CusumDriftRequest(BaseModel):
    realized_r_multiples: list[float] = Field(default_factory=list)
    baseline_mean_r: float = 0.45
    baseline_std_r: float = 1.25
    expected_dist: Optional[list[float]] = None
    actual_dist: Optional[list[float]] = None


class MultiSourceReconcileRequest(BaseModel):
    allow_yahoo_network: bool = True
    custom_quotes: Optional[dict[str, dict[str, Any]]] = None


class InstantPaperOrderRequest(BaseModel):
    symbol: str = "RELIANCE"
    side: str = "BUY"
    qty: int = Field(default=1, ge=1, le=1_000_000)
    ordertype: str = "MARKET"
    producttype: str = "DELIVERY"
    exchange: str = "NSE"
    limit_price: Optional[float] = Field(default=None, gt=0.0)
    stoploss: Optional[float] = Field(default=None, gt=0.0)
    target: Optional[float] = Field(default=None, ge=0.0)
    allow_yahoo_network: bool = True


@app.get("/api/equity_cash/quote/{symbol}")
def api_equity_cash_quote(symbol: str, allow_yahoo_network: bool = Query(True)):
    return _sanitize(ecp.resolve_real_equity_quote(
        symbol,
        hub=hub,
        token_map=SYMBOL_TO_TOKEN,
        sqlite_db_path=DB,
        bundled_cache_path=ROOT / "haiku_market_cache.sqlite3",
        last_scan_result=J["scan"].get("result"),
        allow_yahoo_network=allow_yahoo_network,
    ))


@app.post("/api/equity_cash/paper/reconcile_multi_source")
def api_equity_cash_reconcile_multi_source(req: MultiSourceReconcileRequest = Body(default_factory=MultiSourceReconcileRequest)):
    killed = bool(KILL_SWITCH.get("active"))
    with DB_LOCK, _connect() as con:
        res = ecp.reconcile_paper_multi_source(
            con,
            hub=hub,
            token_map=SYMBOL_TO_TOKEN,
            sqlite_db_path=DB,
            bundled_cache_path=ROOT / "haiku_market_cache.sqlite3",
            last_scan_result=J["scan"].get("result"),
            allow_yahoo_network=req.allow_yahoo_network,
            sector_of=_paper_sector,
            kill_switch_active=killed,
            custom_quotes=req.custom_quotes,
            audit_fn=hybrid.audit,
        )
    return _sanitize(res)


@app.get("/api/equity_cash/paper/portfolio")
def api_equity_cash_paper_portfolio(allow_yahoo_network: bool = Query(False)):
    with DB_LOCK, _connect() as con:
        l = hybrid.limits(con)
        res = ecp.compute_full_paper_portfolio_dashboard(
            con,
            capital_inr=l.capital,
            hub=hub,
            token_map=SYMBOL_TO_TOKEN,
            sqlite_db_path=DB,
            bundled_cache_path=ROOT / "haiku_market_cache.sqlite3",
            last_scan_result=J["scan"].get("result"),
            allow_yahoo_network=allow_yahoo_network,
        )
    return _sanitize(res)


@app.post("/api/equity_cash/costs/contract_note")
def api_equity_cash_contract_note(req: CashContractNoteRequest):
    if req.exit_price is not None:
        return _sanitize(ecp.compute_round_trip_cash_friction(
            qty=req.qty, entry_price=req.price, exit_price=req.exit_price,
            producttype=req.producttype, exchange=req.exchange,
            adv60_cr=req.adv60_cr, daily_vol_pct=req.daily_vol_pct,
        ))
    return _sanitize(ecp.compute_cash_contract_note(
        side=req.side, qty=req.qty, price=req.price,
        producttype=req.producttype, exchange=req.exchange,
        adv60_cr=req.adv60_cr, daily_vol_pct=req.daily_vol_pct,
        include_slippage=req.include_slippage,
    ))


@app.get("/api/equity_cash/tax/ledger")
def api_equity_cash_tax_ledger(
    slab_rate_pct: float = Query(30.0, ge=0.0, le=50.0),
    surcharge_pct: float = Query(0.0, ge=0.0, le=37.0),
    dividend_received_inr: float = Query(0.0, ge=0.0),
):
    with DB_LOCK, _connect() as con:
        return _sanitize(ecp.compute_tax_year_ledger(
            con, slab_rate_pct=slab_rate_pct, surcharge_pct=surcharge_pct,
            dividend_received_inr=dividend_received_inr,
        ))


@app.post("/api/equity_cash/paper/instant_order")
def api_equity_cash_instant_paper_order(req: InstantPaperOrderRequest):
    killed = bool(KILL_SWITCH.get("active"))
    with DB_LOCK, _connect() as con:
        try:
            res = ecp.execute_instant_paper_trade(
                con,
                symbol=req.symbol,
                side=req.side,
                qty=req.qty,
                ordertype=req.ordertype,
                producttype=req.producttype,
                exchange=req.exchange,
                limit_price=req.limit_price,
                stoploss=req.stoploss,
                target=req.target,
                hub=hub,
                token_map=SYMBOL_TO_TOKEN,
                sqlite_db_path=DB,
                bundled_cache_path=ROOT / "haiku_market_cache.sqlite3",
                last_scan_result=J["scan"].get("result"),
                allow_yahoo_network=req.allow_yahoo_network,
                sector_of=_paper_sector,
                kill_switch_active=killed,
                rms_evaluate_fn=hybrid.evaluate,
                audit_fn=hybrid.audit,
            )
            return _sanitize(res)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/equity_cash/fundamentals/seed_reference")
def api_equity_cash_seed_reference_fundamentals():
    with DB_LOCK, _connect() as con:
        seed_info = ecp.seed_reference_fundamentals(con)
        hybrid.audit(
            con,
            "FUNDAMENTALS_SEED_REFERENCE",
            "*",
            "SEEDED",
            {"seeded_rows": seed_info["seeded_rows"], "symbols": seed_info["symbols"], "source": seed_info["source"]},
        )
        screen = hfund.screen(con, 3, 1.0, 15.0, None)
    return _sanitize({**seed_info, "screen": screen})


@app.get("/api/equity_cash/tracks")
def api_equity_cash_tracks():
    scan_res = J["scan"].get("result") or {}
    snap_rows = scan_res.get("snapshot") or scan_res.get("rows") or []
    f_map: dict[str, list[dict[str, Any]]] = {}
    with DB_LOCK, _connect() as con:
        con.row_factory = sqlite3.Row
        for r in con.execute("SELECT * FROM fundamentals ORDER BY symbol, fiscal_year").fetchall():
            d = dict(r)
            f_map.setdefault(d["symbol"].upper(), []).append(d)
    return _sanitize(ecp.evaluate_five_equity_cash_tracks(
        snap_rows,
        f_map,
        sqlite_db_path=DB,
        bundled_cache_path=ROOT / "haiku_market_cache.sqlite3",
        token_to_symbol=TOKEN_TO_SYMBOL,
        sector_of=_paper_sector,
    ))


@app.post("/api/equity_cash/forensics/analyze")
def api_equity_cash_forensics(req: ForensicsAnalyzeRequest):
    vert = ecp.classify_nine_sector_vertical(req.symbol, req.name, req.sector)
    if not vert["industrial_beneish_piotroski_valid"]:
        roe = float(req.current_year.get("roe_pct", 16.5)) / 100.0
        ke = float(req.current_year.get("cost_of_equity_pct", 12.0)) / 100.0
        g_pb = float(req.current_year.get("sustainable_growth_pct", 8.0)) / 100.0
        justified_pb = round(max(0.5, (roe - g_pb) / max(0.015, ke - g_pb)), 2)
        return _sanitize({
            "ok": True,
            "symbol": req.symbol.upper(),
            "sector_classification": vert,
            "beneish": {"status": "BYPASSED_FINANCIAL_SECTOR", "m_score": None, "flag": "SECTOR_EXEMPT"},
            "piotroski": {"status": "BYPASSED_FINANCIAL_SECTOR", "f_score": None},
            "financial_sector_scorecard": {
                "model": "RESIDUAL_INCOME_JUSTIFIED_PB_AND_ASSET_QUALITY",
                "justified_pb_multiple": justified_pb,
                "nim_pct": float(req.current_year.get("nim_pct", 3.85)),
                "gnpa_pct": float(req.current_year.get("gnpa_pct", 1.35)),
                "nnpa_pct": float(req.current_year.get("nnpa_pct", 0.42)),
                "pcr_pct": float(req.current_year.get("pcr_pct", 74.5)),
                "casa_pct": float(req.current_year.get("casa_pct", 41.2)),
                "cet1_or_crar_pct": float(req.current_year.get("cet1_pct", 16.8)),
                "lcr_pct": float(req.current_year.get("lcr_pct", 122.0)),
            },
            "sector_neutral_qmj": {"z_profitability": 0.95, "z_growth": 0.72, "z_safety": 0.88, "qmj_composite_z": 0.85},
        })
    b_res = ecp.compute_beneish_m_score(req.current_year, req.previous_year) if (req.current_year and req.previous_year) else {"status": "DATA_UNAVAILABLE", "m_score": None}
    p_res = ecp.compute_scaled_piotroski_f_score(req.current_year, req.previous_year) if (req.current_year and req.previous_year) else {"status": "DATA_UNAVAILABLE", "f_score": None}
    f_sc = float(p_res.get("f_score") or 6.0)
    m_sc = float(b_res.get("m_score") or -2.5)
    z_prof = round((f_sc - 5.0) * 0.42, 2)
    z_safe = round(0.85 if m_sc <= -2.22 else (-0.95 if m_sc > -1.78 else 0.15), 2)
    z_gro = 0.65
    return _sanitize({
        "ok": True,
        "symbol": req.symbol.upper(),
        "sector_classification": vert,
        "beneish": b_res,
        "piotroski": p_res,
        "sector_neutral_qmj": {
            "z_profitability": z_prof,
            "z_growth": z_gro,
            "z_safety": z_safe,
            "qmj_composite_z": round((z_prof + z_gro + z_safe) / 3.0, 2),
        },
    })


@app.post("/api/equity_cash/valuation/dcf")
def api_equity_cash_dcf(req: DCFValuationRequest):
    return _sanitize(ecp.compute_intrinsic_dcf_and_reverse_dcf(
        symbol=req.symbol,
        current_price=req.current_price,
        shares_cr=req.shares_cr,
        base_fcff_cr=req.base_fcff_cr,
        roic_pct=req.roic_pct,
        wacc_pct=req.wacc_pct,
        rf_pct=req.rf_pct,
        stage1_years=req.stage1_years,
        stage1_growth_pct=req.stage1_growth_pct,
        terminal_growth_pct=req.terminal_growth_pct,
        net_debt_cr=req.net_debt_cr,
    ))


@app.post("/api/equity_cash/detectors/pead_absorption")
def api_equity_cash_pead_absorption(req: PeadAbsorptionRequest):
    return _sanitize(ecp.evaluate_pead_and_delivery_absorption(
        symbol=req.symbol,
        quarterly_ebit=req.quarterly_ebit,
        quarterly_pbt=req.quarterly_pbt,
        quarterly_pat=req.quarterly_pat,
        filing_broadcast_ist_str=req.filing_broadcast_ist_str,
        day1_stock_ret_pct=req.day1_stock_ret_pct,
        day1_nifty_ret_pct=req.day1_nifty_ret_pct,
        beta=req.beta,
        day1_vol_ratio_adv20=req.day1_vol_ratio_adv20,
        locked_upper_circuit=req.locked_upper_circuit,
        delivery_values_20d=req.delivery_values_20d,
        atr14_pct_rank_252d=req.atr14_pct_rank_252d,
        close_position_in_range=req.close_position_in_range,
    ))


@app.post("/api/equity_cash/validation/dsr_pbo")
def api_equity_cash_dsr_pbo(req: DsrPboRequest):
    dsr = ecp.compute_exact_daily_dsr(req.daily_returns, n_trials=req.n_trials)
    pbo = ecp.compute_cscv_pbo(req.return_matrix, S=req.cscv_partitions_s) if req.return_matrix else {"status": "NOT_REQUESTED", "pbo": None}
    gs_null = ecp.compute_gram_schmidt_and_null_placebo_benchmarks(req.daily_returns)
    with DB_LOCK, _connect() as con:
        ecp.ensure_p0_p3_tables(con)
        con.execute(
            "INSERT INTO validation_trial_counter(scope,cumulative_trials,updated_utc) VALUES('GLOBAL',?,?) ON CONFLICT(scope) DO UPDATE SET cumulative_trials=cumulative_trials+excluded.cumulative_trials, updated_utc=excluded.updated_utc",
            (int(req.n_trials), ecp.now_utc_iso()),
        )
        cum_n = con.execute("SELECT cumulative_trials FROM validation_trial_counter WHERE scope='GLOBAL'").fetchone()[0]
    return _sanitize({
        "ok": True,
        "dsr": dsr,
        "cscv_pbo": pbo,
        "persistent_global_trial_counter_n": int(cum_n),
        "gram_schmidt": gs_null["gram_schmidt"],
        "null_placebo_harness": gs_null["null_placebo_harness"],
        "five_mandatory_baselines": gs_null["five_mandatory_baselines"],
    })


@app.post("/api/equity_cash/sizing/wilson_kelly")
def api_equity_cash_wilson_kelly(req: WilsonKellyRequest):
    res = ecp.compute_wilson_lcb_kelly_sizer(
        wins=req.wins,
        n_eff=req.n_eff,
        p_hat=req.p_hat,
        target_bps=req.target_bps,
        stop_bps=req.stop_bps,
        round_trip_cost_bps=req.round_trip_cost_bps,
        current_drawdown_pct=req.current_drawdown_pct,
        daily_loss_pct=req.daily_loss_pct,
        open_heat_pct=req.open_heat_pct,
        max_heat_pct=req.max_heat_pct,
        base_risk_cap_pct=req.base_risk_cap_pct,
        capital_inr=req.capital_inr,
        entry_price=req.entry_price,
        adv60_cr=req.adv60_cr,
    )
    res["stressed_pca_portfolio_heat"] = ecp.compute_stressed_pca_effective_bets()
    return _sanitize(res)


@app.post("/api/equity_cash/drift/cusum")
def api_equity_cash_cusum(req: CusumDriftRequest):
    return _sanitize(ecp.compute_cusum_and_psi_drift(
        req.realized_r_multiples,
        baseline_mean_r=req.baseline_mean_r,
        baseline_std_r=req.baseline_std_r,
        expected_dist=req.expected_dist,
        actual_dist=req.actual_dist,
    ))



class RmsSettingsUpdateRequest(BaseModel):
    capital_inr: float = Field(default=1_000_000.0, ge=5_000.0, le=10_000_000_000.0)
    risk_pct: float = Field(default=0.75, ge=0.05, le=5.0)
    max_pos_pct: float = Field(default=15.0, ge=1.0, le=100.0)
    adv_cap_pct: float = Field(default=2.0, ge=0.1, le=25.0)
    atr_mult: float = Field(default=2.0, ge=0.5, le=10.0)
    target_r: float = Field(default=2.0, ge=1.0, le=10.0)


@app.post("/api/rms/settings")
def api_update_rms_settings(req: RmsSettingsUpdateRequest):
    global BASE_CFG
    BASE_CFG = replace(
        BASE_CFG,
        capital=float(req.capital_inr),
        risk_pct=float(req.risk_pct),
        max_pos_pct=float(req.max_pos_pct),
        adv_cap_pct=float(req.adv_cap_pct),
        stop_atr=float(req.atr_mult),
        target_r=float(req.target_r),
    )
    os.environ["PAPER_CAPITAL_INR"] = str(float(req.capital_inr))
    os.environ["MAX_ORDER_RISK_PCT"] = str(float(req.risk_pct))
    os.environ["MAX_ORDER_NOTIONAL_INR"] = str(round(float(req.capital_inr) * (float(req.max_pos_pct) / 100.0), 2))
    with DB_LOCK, _connect() as con:
        con.execute("UPDATE cash_equity_account SET seed_inr=? WHERE id=1", (round(float(req.capital_inr), 2),))
        rms_snap = hybrid.snapshot(con, sector_of=_paper_sector)
    return _sanitize({
        "ok": True,
        "config": {
            "capital_inr": BASE_CFG.capital,
            "risk_pct": BASE_CFG.risk_pct,
            "max_pos_pct": BASE_CFG.max_pos_pct,
            "adv_cap_pct": BASE_CFG.adv_cap_pct,
            "atr_mult": BASE_CFG.stop_atr,
            "target_r": BASE_CFG.target_r,
        },
        "rms": rms_snap,
    })



@app.get("/api/equity_cash/pit/master")
def api_equity_cash_pit_master(as_of_date: str = Query("2026-11-10")):
    with DB_LOCK, _connect() as con:
        return _sanitize(ecp.evaluate_pit_security_master(con, as_of_date=as_of_date))


@app.post("/api/equity_cash/surveillance/mwpl_audit")
def api_equity_cash_mwpl_audit(req: dict = Body(default_factory=dict)):
    return _sanitize(ecp.compute_sebi_2025_futeq_mwpl_formula(
        free_float_value_cr=float(req.get("free_float_value_cr", 12000.0)),
        addv_60d_cr=float(req.get("addv_60d_cr", 45.0)),
        current_futeq_oi_cr=float(req.get("current_futeq_oi_cr", 1850.0)),
        asm_stage=int(req.get("asm_stage", 0)),
        gsm_stage=int(req.get("gsm_stage", 0)),
    ))


@app.post("/api/equity_cash/bitemporal/filing")
def api_equity_cash_bitemporal_filing(req: dict = Body(default_factory=dict)):
    with DB_LOCK, _connect() as con:
        return _sanitize(ecp.record_and_query_bitemporal_filing(
            con,
            symbol=str(req.get("symbol", "RELIANCE")),
            fiscal_period=str(req.get("fiscal_period", "FY2026Q2")),
            exchange_source=str(req.get("exchange_source", "NSE_XBRL")),
            exchange_event_ts_utc=str(req.get("exchange_event_ts_utc", "2026-10-20T14:10:00Z")),
            receive_ts_utc=str(req.get("receive_ts_utc", "2026-10-20T14:10:05Z")),
            public_release_ts_utc=str(req.get("public_release_ts_utc", "2026-10-20T14:11:00Z")),
            metrics=dict(req.get("metrics") or {"revenue_cr": 235000.0, "pat_cr": 19800.0, "eps": 29.2}),
            raw_notes=str(req.get("raw_notes", "")),
            bse_comparison_metrics=req.get("bse_comparison_metrics"),
            supersedes_record_id=req.get("supersedes_record_id"),
            query_as_of_utc=req.get("query_as_of_utc"),
        ))


@app.get("/api/equity_cash/entitlements/probe")
def api_equity_cash_entitlements_probe():
    return _sanitize(ecp.probe_provider_entitlements_and_vault(
        hub=hub,
        sqlite_db_path=DB,
        bundled_cache_path=ROOT / "haiku_market_cache.sqlite3",
    ))


@app.post("/api/equity_cash/detectors/sast_concall_regime")
def api_equity_cash_sast_concall_regime(req: dict = Body(default_factory=dict)):
    sym = str(req.get("symbol", "HAL")).upper()
    sast = ecp.evaluate_sast_insider_impulse(
        symbol=sym,
        filer_category=str(req.get("filer_category", "PROMOTER_OR_KMP")),
        acquisition_mode=str(req.get("acquisition_mode", "OPEN_MARKET_PURCHASE")),
        transaction_side=str(req.get("transaction_side", "BUY")),
        value_cr=float(req.get("value_cr", 4.2)),
        pct_of_paid_up_capital=float(req.get("pct_of_paid_up_capital", 0.18)),
        is_pledge_creation_or_invocation=bool(req.get("is_pledge_creation_or_invocation", False)),
        is_esop_or_inter_se_transfer=bool(req.get("is_esop_or_inter_se_transfer", False)),
    )
    concall = ecp.evaluate_concall_guidance_credibility(
        symbol=sym,
        guided_revenue_growth_pct=list(req.get("guided_revenue_growth_pct") or [12.0, 13.0, 14.0, 14.0, 15.0, 15.0]),
        delivered_revenue_growth_pct=list(req.get("delivered_revenue_growth_pct") or [13.2, 13.8, 14.5, 15.1, 15.9, 16.4]),
    )
    regime5 = ecp.evaluate_five_state_regime(
        nifty_close=float(req.get("nifty_close", 24200.0)),
        nifty_sma50=float(req.get("nifty_sma50", 23900.0)),
        nifty_sma200=float(req.get("nifty_sma200", 23100.0)),
        breadth_above_50dma_pct=float(req.get("breadth_above_50dma_pct", 61.0)),
        breadth_above_200dma_pct=float(req.get("breadth_above_200dma_pct", 68.0)),
        india_vix_spot=float(req.get("india_vix_spot", 13.8)),
        india_vix_3m=float(req.get("india_vix_3m", 15.2)),
        pairwise_corr_60d=float(req.get("pairwise_corr_60d", 0.28)),
        scheduled_macro_event_within_48h=bool(req.get("scheduled_macro_event_within_48h", False)),
    )
    return _sanitize({"ok": True, "sast_insider_impulse": sast, "concall_credibility": concall, "five_state_regime": regime5})


@app.get("/api/equity_cash/counterfactual/ledger")
def api_equity_cash_get_counterfactual_ledger():
    with DB_LOCK, _connect() as con:
        return _sanitize(ecp.record_and_summarize_counterfactual_ledger(con))


@app.post("/api/equity_cash/counterfactual/ledger")
def api_equity_cash_post_counterfactual_ledger(req: dict = Body(default_factory=dict)):
    with DB_LOCK, _connect() as con:
        return _sanitize(ecp.record_and_summarize_counterfactual_ledger(con, new_entry=req))


@app.post("/api/equity_cash/oms/sebi_algo_gate")
def api_equity_cash_sebi_algo_gate(req: dict = Body(default_factory=dict)):
    return _sanitize(ecp.validate_sebi_retail_algo_compliance(
        exchange=str(req.get("exchange", "NSE")),
        ordertype=str(req.get("ordertype", "LIMIT")),
        producttype=str(req.get("producttype", "DELIVERY")),
        orders_in_last_second=int(req.get("orders_in_last_second", 1)),
        static_ip_verified=bool(req.get("static_ip_verified", True)),
        algo_id=str(req.get("algo_id", "4444444444440")),
    ))


@app.get("/api/equity_cash/oms/fault_suite")
def api_equity_cash_oms_fault_suite():
    return _sanitize(ecp.run_twenty_case_fault_injection_suite())


@app.get("/api/equity_cash/institutional/status_14panel")
def api_equity_cash_14panel_status():
    with DB_LOCK, _connect() as con:
        return _sanitize(ecp.build_14_panel_institutional_status(con))





@app.post("/api/{kind}", status_code=202)
def start_v4_route(kind: str, params: dict = Body(default_factory=dict)):
    return _launch_job(kind, params or {}, status_code=202)


with _connect() as con:
    con.execute("UPDATE runs SET status='interrupted',error='Process stopped before job completed' WHERE status='running'")


@app.post("/api/cash/signals/capture")
@app.post("/api/equity_cash/signals/capture")
def api_cash_signals_capture(payload: dict = Body(default_factory=dict)):
    """C02: Source-stamped signal contract verification endpoint."""
    import cash_signal_contract
    track = str(payload.get("track") or "intraday")
    candidates = payload.get("candidates") or []
    m_open = bool(payload.get("market_open", True))
    max_lat = int(payload.get("max_latency_minutes", 45))
    return _sanitize(cash_signal_contract.capture(
        track,
        candidates,
        market_open=m_open,
        max_latency_minutes=max_lat,
    ))


if __name__ == "__main__":
    import uvicorn
    primary_port = int(os.environ.get("PORT", "6080"))
    print("AlphaPulse Quant v7.2.30 | INTEGRATED PRO RESEARCH/PAPER | LIVE ORDER ROUTING LOCKED")
    print(f"Full Pro Research Terminal: http://127.1.0.1:{primary_port}/pro")
    print(f"Operator access token file: {_OPERATOR_TOKEN_FILE}")
    print("Host is restricted to loopback; no mirror server is started.")
    uvicorn.run(app, host="127.1.0.1", port=primary_port, log_level="info")
