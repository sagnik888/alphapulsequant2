"""AlphaPulse v6.6.3: independently testable paper-only RMS, ledger & tamper-evident audit.

Not a broker/clearing-system OMS. The RMS protects *paper* intents; real-money
order operations are intentionally absent. No generated, stale or imported OHLCV
is permitted to create a paper fill. A market tick is never proof of execution.
"""
from __future__ import annotations
import hashlib
import hmac
import json
import math
import os
import sqlite3
import cash_equity
from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
from typing import Any

UTC = timezone.utc

def now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


def setting(name: str, default: float, low: float, high: float) -> float:
    try:
        value = float(os.environ.get(name, default))
    except (ValueError, TypeError) as exc:
        raise ValueError(f"Invalid {name} configuration") from exc
    if not (math.isfinite(value) and low <= value <= high):
        raise ValueError(f"Unsafe {name}: allowed {low}-{high}")
    return value


@dataclass(frozen=True)
class Limits:
    capital: float
    order_notional: float
    gross_pct: float
    heat_pct: float
    single_risk_pct: float
    daily_loss_pct: float
    max_positions: int
    max_sector_positions: int


def limits(conn: sqlite3.Connection | None = None) -> Limits:
    """Risk denominator is the ACTUAL funded cash account, not a changed .env default.

    The account seed cannot be silently reset after trades. Passing conn on all
    admission/portfolio/protection paths makes the persisted seed authoritative.
    """
    capital = setting("PAPER_CAPITAL_INR", 1_000_000, 10_000, 1_000_000_000)
    if conn is not None:
        try:
            row = conn.execute('SELECT seed_inr FROM cash_equity_account WHERE id=1').fetchone()
        except sqlite3.OperationalError:
            row = None  # Only possible before first schema initialization.
        if row is not None:
            capital = float(row[0])
            if not math.isfinite(capital) or capital < 1:
                raise ValueError('Persisted paper account seed is invalid; risk admission blocked')
    # A leftover configuration from an older account must never increase the
    # current funded account's per-ticket cap.
    max_ticket = min(setting('MAX_ORDER_NOTIONAL_INR', capital*.15, 100, 1_000_000_000), capital)
    return Limits(
        capital=capital,
        order_notional=max_ticket,
        gross_pct=setting("MAX_GROSS_EXPOSURE_PCT", 20, 1, 100),
        heat_pct=setting("MAX_PORTFOLIO_HEAT_PCT", 6, .1, 20),
        single_risk_pct=setting("MAX_ORDER_RISK_PCT", 1, .05, 5),
        daily_loss_pct=setting("MAX_DAILY_LOSS_PCT", 3, .1, 20),
        max_positions=int(setting("MAX_OPEN_POSITIONS", 10, 1, 100)),
        max_sector_positions=int(setting("MAX_SECTOR_POSITIONS", 3, 1, 20)),
    )


def initialize(conn: sqlite3.Connection) -> None:
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS hybrid_audit (
      id INTEGER PRIMARY KEY AUTOINCREMENT, time_utc TEXT NOT NULL,
      action TEXT NOT NULL, actor TEXT NOT NULL, symbol TEXT NOT NULL,
      status TEXT NOT NULL, metadata_json TEXT NOT NULL,
      previous_hash TEXT NOT NULL, entry_hash TEXT NOT NULL UNIQUE
    );
    CREATE TRIGGER IF NOT EXISTS hybrid_audit_no_update BEFORE UPDATE ON hybrid_audit
    BEGIN SELECT RAISE(ABORT, 'Audit entries are immutable'); END;
    CREATE TRIGGER IF NOT EXISTS hybrid_audit_no_delete BEFORE DELETE ON hybrid_audit
    BEGIN SELECT RAISE(ABORT, 'Audit entries are immutable'); END;
    CREATE TABLE IF NOT EXISTS paper_positions (
      exchange TEXT NOT NULL, symbol TEXT NOT NULL, qty INTEGER NOT NULL,
      avg_price REAL NOT NULL, realized_pnl REAL NOT NULL,
      fees_paid REAL NOT NULL, sector TEXT NOT NULL, updated TEXT NOT NULL,
      risk_inr REAL NOT NULL DEFAULT 0,
      stoploss REAL NOT NULL DEFAULT 0,
      target REAL NOT NULL DEFAULT 0,
      PRIMARY KEY(exchange,symbol)
    );
    CREATE TABLE IF NOT EXISTS paper_fills (
      id INTEGER PRIMARY KEY AUTOINCREMENT, client_order_id TEXT NOT NULL UNIQUE,
      filled_at TEXT NOT NULL, exchange TEXT NOT NULL, symbol TEXT NOT NULL,
      side TEXT NOT NULL, qty INTEGER NOT NULL, assumed_price REAL NOT NULL,
      tick_price REAL NOT NULL, fee_estimate REAL NOT NULL,
      realized_delta REAL NOT NULL, source TEXT NOT NULL,
      FOREIGN KEY(client_order_id) REFERENCES orders(client_order_id)
    );
    CREATE INDEX IF NOT EXISTS ix_paper_fills_day ON paper_fills(filled_at);
    -- Broker exchange time must not be confused with local journal time.
    -- Kept in a sidecar table to preserve all historical position schemas.
    CREATE TABLE IF NOT EXISTS paper_position_exchange_clock (
      exchange TEXT NOT NULL, symbol TEXT NOT NULL,
      last_quote_exchange_utc TEXT NOT NULL,
      protection_amended_utc TEXT,
      PRIMARY KEY(exchange,symbol),
      FOREIGN KEY(exchange,symbol) REFERENCES paper_positions(exchange,symbol)
    );
    CREATE TABLE IF NOT EXISTS fundamentals (
      symbol TEXT NOT NULL, fiscal_year INTEGER NOT NULL,
      source TEXT NOT NULL, asof TEXT NOT NULL,
      revenue_cr REAL NOT NULL, pat_cr REAL NOT NULL, eps REAL NOT NULL,
      roce_pct REAL, roe_pct REAL, debt_equity REAL, fcf_cr REAL,
      pe REAL, promoter_pct REAL, marketcap_cr REAL,
      imported_at TEXT NOT NULL,
      PRIMARY KEY(symbol,fiscal_year)
    );
    """)
    # Versioned and idempotent migration: do not delete or rewrite existing orders,
    # fills, or legacy v6.5.2 11-column position records.
    cols = {r[1] for r in conn.execute("PRAGMA table_info(paper_positions)")}
    if not {"exchange", "symbol", "qty", "avg_price", "realized_pnl", "fees_paid",
            "sector", "updated", "risk_inr"}.issubset(cols):
        raise sqlite3.DatabaseError("Unsupported paper_positions schema; migration refused")
    for name in ("stoploss", "target"):
        if name not in cols:
            conn.execute(f"ALTER TABLE paper_positions ADD COLUMN {name} REAL NOT NULL DEFAULT 0")
    if "producttype" not in cols:
        conn.execute("ALTER TABLE paper_positions ADD COLUMN producttype TEXT NOT NULL DEFAULT 'INTRADAY'")
    cash_equity.initialize(conn, limits().capital)
    conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY, applied_utc TEXT NOT NULL, description TEXT NOT NULL)")
    conn.execute("INSERT OR IGNORE INTO schema_migrations (version,applied_utc,description) VALUES (661,?,?)",
                 (now(), "6.6.1 preserved paper_positions stoploss/target and named-column upsert"))


def audit(conn: sqlite3.Connection, action: str, symbol: str, status: str,
          metadata: dict | None = None, actor: str = "local_operator") -> str:
    """Append SHA256-linked record; caller's transaction must include its mutation."""
    prev = conn.execute("SELECT entry_hash FROM hybrid_audit ORDER BY id DESC LIMIT 1").fetchone()
    previous_hash = prev[0] if prev else "GENESIS"
    ts = now()
    # Caller must never supply secrets, auth tokens or broker credentials.
    payload = json.dumps(metadata or {}, sort_keys=True, separators=(",", ":"), default=str)
    body = json.dumps([ts, action, actor, symbol, status, payload, previous_hash], separators=(",", ":"))
    digest = hashlib.sha256(body.encode()).hexdigest()
    conn.execute("INSERT INTO hybrid_audit (time_utc,action,actor,symbol,status,metadata_json,previous_hash,entry_hash) VALUES(?,?,?,?,?,?,?,?)",
                 (ts, action, actor, symbol, status, payload, previous_hash, digest))
    return digest


def verify_audit(conn: sqlite3.Connection) -> dict:
    rows = conn.execute("SELECT id,time_utc,action,actor,symbol,status,metadata_json,previous_hash,entry_hash FROM hybrid_audit ORDER BY id").fetchall()
    previous = "GENESIS"
    for r in rows:
        (uid, ts, action, actor, symbol, status, payload, prior, digest) = r
        body = json.dumps([ts, action, actor, symbol, status, payload, prior], separators=(",", ":"))
        correct = hashlib.sha256(body.encode()).hexdigest()
        if not hmac.compare_digest(prior, previous) or not hmac.compare_digest(digest, correct):
            return {"ok": False, "count": len(rows), "invalid_id": uid, "chain_head": previous}
        previous = digest
    return {"ok": True, "count": len(rows), "chain_head": previous}


def _risk_for(price: float, stop: float, qty: int) -> float:
    if not (0 < price < 1e8 and 0 < stop < 1e8 and qty > 0):
        raise ValueError("An absolute protective stop is mandatory for every new paper order")
    return abs(price - stop) * qty


def _positions(conn: sqlite3.Connection) -> list[dict]:
    conn.row_factory = sqlite3.Row
    return [dict(r) for r in conn.execute("SELECT * FROM paper_positions WHERE qty<>0")]


def _pending(conn: sqlite3.Connection, exclude_client_id: str = "") -> list[dict]:
    conn.row_factory = sqlite3.Row
    return [dict(r) for r in conn.execute(
        "SELECT * FROM orders WHERE mode='PAPER' AND status='PAPER_PENDING' AND client_order_id<>?",
        (exclude_client_id,))]


def is_close_only(order: dict) -> bool:
    """Closing tickets reserve no new market exposure, and may NEVER reverse a position."""
    return str(order.get('reason') or '').startswith('PAPER_CLOSE_ONLY:')


def expire_previous_day_cash_orders(conn: sqlite3.Connection, asof_utc: datetime | None = None) -> dict:
    """Expire unfilled paper DAY intents at the *next* IST date boundary.

    Paper intents are explicitly DAY-only. Never carry unfilled quotes into a
    subsequent day. This mutates no positions or fills, and it cannot trigger a
    broker order. The opening/closing ticket expiry is purely an OMS state.
    """
    clock=asof_utc or datetime.now(UTC)
    if clock.tzinfo is None:
        raise ValueError('Timestamp must have UTC offset')
    now_utc=clock.astimezone(UTC)
    today_ist=(now_utc+timedelta(hours=5,minutes=30)).date()
    conn.row_factory=sqlite3.Row
    changed=[]
    for r in conn.execute("SELECT client_order_id,created,symbol,reason FROM orders "
                          "WHERE mode='PAPER' AND status='PAPER_PENDING' ORDER BY created"):
        reason='DAY_VALIDITY_EXPIRED'
        try:
            created=datetime.fromisoformat(str(r['created']).replace('Z','+00:00'))
            if created.tzinfo is None or created>now_utc+timedelta(seconds=60):
                reason='ORDER_TIMESTAMP_UNVERIFIED'
            elif (created.astimezone(UTC)+timedelta(hours=5,minutes=30)).date()>=today_ist:
                continue
        except (ValueError,TypeError):
            reason='ORDER_TIMESTAMP_UNVERIFIED'
        applied=conn.execute("UPDATE orders SET status='PAPER_EXPIRED', updated=?, reason=? "
                             "WHERE client_order_id=? AND status='PAPER_PENDING' AND mode='PAPER'",
                             (now_utc.isoformat(),reason,r['client_order_id']))
        if applied.rowcount:
            audit(conn,'PAPER_DAY_ORDER_EXPIRED',str(r['symbol']),'PAPER_EXPIRED',
                  {'client_order_id':r['client_order_id'],'original_created':r['created'],
                   'reason':reason,'IST_cutoff':str(today_ist)})
            changed.append(r['client_order_id'])
    return {'expired':len(changed),'client_order_ids':changed,
            'validity':'DAY_IST_NO_AMO' }


def _daily_realized_ist(conn: sqlite3.Connection) -> float:
    # Paper trading session is India-local, not the UTC calendar day.
    today=(datetime.now(UTC)+timedelta(hours=5, minutes=30)).date().isoformat()
    return float(conn.execute("SELECT COALESCE(SUM(realized_delta),0) FROM paper_fills "
                              "WHERE date(filled_at, '+330 minutes')=?", (today,)).fetchone()[0])


def snapshot(conn: sqlite3.Connection, sector_of=None) -> dict:
    l = limits(conn)
    positions, pending = _positions(conn), _pending(conn)
    pos_notional = sum(abs(x['qty']) * x['avg_price'] for x in positions)
    pending_notional = sum(float(x['notional_inr'] or 0) for x in pending if not is_close_only(x))
    unknown_stop_positions = sum(1 for x in positions if float(x.get('stoploss') or 0) <= 0)
    pos_heat = sum(float(x['risk_inr']) for x in positions)
    pend_heat = sum((_risk_for(float(x['price']), float(x['stoploss']), int(x['qty']))
                    if float(x['stoploss'] or 0) > 0 else float(x['notional_inr'] or 0) * .02)
                    for x in pending if not is_close_only(x))
    daily_realized = _daily_realized_ist(conn)
    sector_counts: dict[str, set[str]] = {}
    symbols = set()
    for x in positions + pending:
        sym = x['symbol'].removesuffix('-EQ')
        sec = x.get('sector') or (sector_of(sym) if sector_of else 'Unclassified')
        sector_counts.setdefault(sec, set()).add(sym)
        symbols.add(sym)
    return dict(
        capital_inr=l.capital,
        risk_capital_source='PERSISTED_CASH_ACCOUNT_SEED',
        gross_exposure_inr=round(pos_notional+pending_notional, 2),
        gross_exposure_pct=round((pos_notional+pending_notional)*100/l.capital, 4),
        open_heat_inr=round(pos_heat+pend_heat, 2),
        open_heat_pct=round((pos_heat+pend_heat)*100/l.capital, 4) if not unknown_stop_positions else None,
        risk_complete=not bool(unknown_stop_positions),
        unprotected_position_count=unknown_stop_positions,
        positions_count=len(positions),pending_orders_count=len(pending),
        distinct_symbols_count=len(symbols),
        daily_realized_pnl_inr=round(daily_realized, 2),
        max_heat_pct=l.heat_pct, max_gross_exposure_pct=l.gross_pct,
        max_order_notional_inr=l.order_notional,
        max_single_risk_pct=l.single_risk_pct,
        max_daily_loss_pct=l.daily_loss_pct,
        max_positions=l.max_positions,max_sector_positions=l.max_sector_positions,
        sector_exposure_counts={k:len(v) for k,v in sorted(sector_counts.items())},
        limits_status='PAPER_ONLY_UNVERIFIED_MARKET_LIQUIDITY',
    )


def evaluate(conn: sqlite3.Connection, *, symbol: str, side: str, qty: int,
             price: float, stop: float, sector: str, producttype: str,
             exclude_client_id: str = "", sector_of=None, target: float = 0.0, allow_intraday_short: bool = False) -> dict:
    """Evaluate against pending commitments AND filled paper exposure, not old fixture trades.

    Called *inside* the same SQLite write transaction used to insert/amend.
    """
    l = limits(conn)
    sym = symbol.upper().removesuffix('-EQ')
    side = side.upper()
    if producttype.upper() not in ('INTRADAY','DELIVERY','CNC','MIS'):
        raise ValueError('Unvalidated product type; F&O contract lifecycle not implemented')
    if side != 'BUY':
        if allow_intraday_short and producttype.upper() in ('DELIVERY','CNC'):
            raise ValueError('Cash-equity delivery short selling blocked without verified holdings; use close-only SELL against held quantity')
        if not (allow_intraday_short and producttype.upper() in ('INTRADAY','MIS')):
            raise ValueError('Cash-equity opening orders are BUY only. Use close-only SELL against held quantity; naked shorts disabled')
    if not (side in ('BUY','SELL') and isinstance(qty,int) and qty>0 and math.isfinite(price) and price>0 and
            math.isfinite(stop) and stop>0):
        raise ValueError('Invalid side, quantity, price or absolute stop')
    if (side=='BUY' and stop>=price) or (side=='SELL' and stop<=price):
        raise ValueError('Stop-loss must be below BUY entry or above SELL entry')
    if not math.isfinite(target) or target < 0 or (target and
        ((side == 'BUY' and target <= price) or (side == 'SELL' and target >= price))):
        raise ValueError('Optional target must be finite and on profitable side of entry')
    if not sector:
        raise ValueError('Sector classification required before paper order admission')
    notional = qty * price
    cash_cover = cash_equity.reserve(conn,side=side,qty=qty,price=price,product=producttype,exchange='NSE',symbol=sym,exclude_client_order_id=exclude_client_id,allow_intraday_short=allow_intraday_short)
    risk = _risk_for(price, stop, qty)
    if notional > l.order_notional + 1e-8:
        raise ValueError(f'Single-order notional {notional:.2f} exceeds {l.order_notional:.2f}')
    if risk > l.capital*l.single_risk_pct/100 + 1e-8:
        raise ValueError(f'Per-order stop risk {risk:.2f} exceeds {l.single_risk_pct}% of paper capital')
    pending = _pending(conn,exclude_client_id=exclude_client_id)
    positions = _positions(conn)
    if any(r['symbol'].removesuffix('-EQ')==sym and r['symbol']!=sym for r in positions+pending):
        raise ValueError('Legacy cash position/order has noncanonical NSE -EQ symbol; do not create duplicate exposure. Close or reconcile the legacy identity first')
    if any(int(p['qty']) and float(p.get('stoploss') or 0) <= 0 for p in positions):
        raise ValueError('An existing paper position has unknown stop risk; set its protection before new exposure')
    if any(is_close_only(r) and r['symbol'].removesuffix('-EQ') == sym for r in pending):
        raise ValueError('Pending close-only intent must settle or be cancelled before any new intent for this symbol')
    existing = next((r for r in positions if r['symbol'].removesuffix('-EQ') == sym), None)
    if existing and ((int(existing['qty']) > 0 and side == 'SELL') or
                     (int(existing['qty']) < 0 and side == 'BUY')):
        raise ValueError('Opposite-direction trade could reverse an existing paper position; use close-only ticket')
    if existing:
        old_stop = float(existing.get('stoploss') or 0)
        old_target = float(existing.get('target') or 0)
        if old_stop <= 0 or abs(old_stop - stop) > 1e-6:
            raise ValueError('Scale-in requires existing protection and identical protective stop')
        if old_target > 0 and target > 0 and abs(old_target - target) > 1e-6:
            raise ValueError('Scale-in requires identical target or absent target')
        # Per-ticket risk caps alone are insufficient for one combined position.
        # The combined stop-distance risk must also respect the per-position cap.
        combined_risk = float(existing['risk_inr']) + risk
        if combined_risk > l.capital*l.single_risk_pct/100 + 1e-8:
            raise ValueError('Consolidated paper position exceeds single-position stop-risk cap')
    if any(r['symbol'].removesuffix('-EQ') == sym and r['side'] != side for r in pending):
        raise ValueError('Conflicting opposing pending paper intent on the same symbol')
    gross = notional + sum(abs(r['qty'])*r['avg_price'] for r in positions) + sum(float(r['notional_inr']) for r in pending if not is_close_only(r))
    if gross > l.capital*l.gross_pct/100 + 1e-8:
        raise ValueError(f'Projected gross exposure {gross/l.capital*100:.2f}% exceeds {l.gross_pct}% cap')
    heat = risk + sum(float(r['risk_inr']) for r in positions)
    heat += sum((_risk_for(float(r['price']),float(r['stoploss']),int(r['qty'])) if float(r['stoploss'] or 0)>0 else float(r['notional_inr'])*.02) for r in pending if not is_close_only(r))
    if heat > l.capital*l.heat_pct/100 + 1e-8:
        raise ValueError(f'Projected portfolio stop risk {heat/l.capital*100:.2f}% exceeds {l.heat_pct}% cap')
    active_symbols = {r['symbol'].removesuffix('-EQ') for r in pending+positions}
    if sym not in active_symbols and len(active_symbols)>=l.max_positions:
        raise ValueError(f'Max distinct paper positions/intents {l.max_positions} reached')
    sector_symbols={r['symbol'].removesuffix('-EQ') for r in positions+pending
                    if (sector_of(r['symbol'].removesuffix('-EQ')) if sector_of else (r.get('sector') or 'Unclassified')) == sector}
    # Sector labels are explicitly indicative, derived from the shared research sector map.
    if sym not in sector_symbols and len(sector_symbols)>=l.max_sector_positions:
        raise ValueError(f'Sector concentration {l.max_sector_positions} reached for {sector}')
    realized=_daily_realized_ist(conn)
    if realized <= -l.capital*l.daily_loss_pct/100:
        raise ValueError(f'Daily realized paper loss limit {l.daily_loss_pct}% reached')
    return dict(sector=sector,notional_inr=round(notional,2),order_risk_inr=round(risk,2),
                projected_gross_pct=round(gross/l.capital*100,3),projected_heat_pct=round(heat/l.capital*100,3),
                source='RESEARCH_REFERENCE_UNIVERSE_NOT_BROKER_MASTER', live_eligible=False, cash_cover=cash_cover)


def apply_simulated_fill(conn: sqlite3.Connection, order: dict, tick_price: float, ts: str,
                         source: str = 'ANGELONE_AUTHENTICATED_TICK', sector: str = 'Unclassified') -> dict:
    """Paper-only, conservative single-fill LAST-PRICE simulation (not exchange execution).

    Caller must establish trusted, fresh, *later* broker tick. Does not support
    queue priority, L2 depth, partial fills, slippage/margin or broker fills.
    """
    if order['mode']!='PAPER' or order['status']!='PAPER_PENDING':
        raise ValueError('Only a pending paper intent can be marked simulated-filled')
    if not source=='ANGELONE_AUTHENTICATED_TICK':
        raise ValueError('Untrusted source cannot trigger paper fills')
    px=float(order['price']); tick_price=float(tick_price)
    if not (math.isfinite(tick_price) and tick_price>0):
        raise ValueError('Invalid trusted last price')
    side=order['side']; qty=int(order['qty'])
    if (side=='BUY' and tick_price>px) or (side=='SELL' and tick_price<px):
        raise ValueError('Limit not crossed by reported last price')
    # Conservative: simulate fill at limit, never better than the requested price.
    fill_px=px
    l = limits(conn)
    fee_detail=cash_equity.fees(side=side,qty=qty,price=fill_px,product=order.get('producttype','INTRADAY'),exchange=order['exchange'])
    fee=fee_detail['total']
    existing=conn.execute('SELECT qty,avg_price,realized_pnl,fees_paid,sector,risk_inr,stoploss,target FROM paper_positions WHERE exchange=? AND symbol=?',
                          (order['exchange'],order['symbol'])).fetchone()
    oldqty, avg, realized, fees, old_sector, old_risk, old_sl, old_target = existing if existing else (0,0.0,0.0,0.0,'Unclassified',0.0,0.0,0.0)
    product=order.get('producttype','INTRADAY').upper()
    old_product_row=conn.execute('SELECT producttype FROM paper_positions WHERE exchange=? AND symbol=?',(order['exchange'],order['symbol'])).fetchone()
    if oldqty and old_product_row and old_product_row[0] not in (product,'CNC' if product=='DELIVERY' else 'DELIVERY','MIS' if product=='INTRADAY' else 'INTRADAY'):
        raise ValueError('Cannot mix intraday and delivery products in one cash position')
    # Verify settled holdings/cash BEFORE any position mutations.
    balance=cash_equity.totals(conn)['cash_balance_inr']
    if side=='BUY' and qty*fill_px+fee>balance+.001: raise ValueError('Insufficient simulated funds at fill')
    if side=='SELL' and (oldqty < qty): raise ValueError('Sell exceeds available simulated holdings')
    is_close = is_close_only(order)
    if not is_close and oldqty != 0 and (oldqty > 0) == (side == 'BUY') and not old_sl:
        raise ValueError('Legacy paper position has no stop; set protection before scaling in')
    if not is_close and oldqty != 0 and (oldqty > 0) == (side == 'BUY'):
        # Consolidating two fills with different protective stops would invent one
        # common risk level; reject before modifying persisted positions.
        incoming_stop = float(order['stoploss'])
        if old_sl > 0 and abs(incoming_stop - old_sl) > 1e-6:
            raise ValueError('Scale-in requires identical protective stop for one consolidated paper position')
        old_target_val = float(old_target or 0)
        new_target_val = float(order.get('squareoff') or 0)
        if old_target_val > 0 and new_target_val > 0 and abs(old_target_val-new_target_val)>1e-6:
            raise ValueError('Scale-in requires identical paper target or absent target')
    signed=qty*(1 if side=='BUY' else -1)
    if is_close_only(order):
        if not oldqty or (oldqty > 0) == (signed > 0) or qty > abs(oldqty):
            raise ValueError('Closing paper ticket would open/reverse an exposure; rejected before fill')
    newqty=oldqty+signed
    realized_delta = -fee
    if oldqty == 0 or (oldqty>0)==(signed>0):
        newavg=(abs(oldqty)*avg + qty*fill_px)/abs(newqty)
    else:
        closing=min(abs(oldqty),qty)
        realized_delta += closing*(fill_px-avg)*(1 if oldqty>0 else -1)
        newavg=avg if abs(oldqty)>qty else (fill_px if abs(oldqty)<qty else 0.0)
    realized_delta=round(realized_delta,4)
    incoming_sl=float(order.get('stoploss') or 0)
    incoming_tgt=float(order.get('squareoff') or 0)
    if oldqty==0 or (oldqty>0)==(signed>0):
        new_sl=float(old_sl or incoming_sl)
        new_tgt=float(old_target or incoming_tgt)
    else:
        new_sl=float(old_sl or 0)
        new_tgt=float(old_target or 0)
    if newqty==0:
        newavg=0.0;new_sl=0.0;new_tgt=0.0
    # A consolidated position has exactly ONE stop; its risk is measured from
    # the position's CURRENT weighted-average cost, not summed from stale lots.
    new_risk=(max(0.0,(newavg-new_sl)*newqty) if newqty>0 else
              max(0.0,(new_sl-newavg)*abs(newqty)) if newqty<0 else 0.0) if new_sl else 0.0
    # The quote timestamp is a different clock from the local execution log.
    # Paper stops become eligible after the *quote that opened the position*,
    # even if broker packets arrive 1-3 seconds after exchange publication.
    try:
        quote_at=datetime.fromisoformat(str(ts).replace('Z','+00:00'))
        if quote_at.tzinfo is None:
            raise ValueError('Authenticated broker quote must be timezone-aware')
        quote_at=quote_at.astimezone(UTC)
    except (TypeError,ValueError,OverflowError) as exc:
        raise ValueError('Invalid broker exchange quote clock for paper simulation') from exc
    ts_now=now()
    sector=sector if oldqty==0 else sector
    conn.execute('INSERT INTO paper_positions (exchange,symbol,qty,avg_price,realized_pnl,fees_paid,sector,updated,risk_inr,stoploss,target) VALUES(?,?,?,?,?,?,?,?,?,?,?) '
                 'ON CONFLICT(exchange,symbol) DO UPDATE SET qty=excluded.qty,avg_price=excluded.avg_price,realized_pnl=excluded.realized_pnl,fees_paid=excluded.fees_paid,updated=excluded.updated,risk_inr=excluded.risk_inr,stoploss=excluded.stoploss,target=excluded.target',
                 (order['exchange'],order['symbol'],newqty,round(newavg,6),round(realized+realized_delta,4),round(fees+fee,4),sector,ts_now,round(new_risk,4),round(new_sl,6),round(new_tgt,6)))
    conn.execute('UPDATE paper_positions SET producttype=? WHERE exchange=? AND symbol=?', (product,order['exchange'],order['symbol']))
    if newqty:
        conn.execute('''INSERT INTO paper_position_exchange_clock
            (exchange,symbol,last_quote_exchange_utc,protection_amended_utc)
            VALUES (?,?,?,NULL)
            ON CONFLICT(exchange,symbol) DO UPDATE SET
              last_quote_exchange_utc=excluded.last_quote_exchange_utc''',
            (order['exchange'],order['symbol'],quote_at.isoformat()))
    else:
        conn.execute('DELETE FROM paper_position_exchange_clock WHERE exchange=? AND symbol=?',
                     (order['exchange'],order['symbol']))
    conn.execute("INSERT INTO paper_fills (client_order_id,filled_at,exchange,symbol,side,qty,assumed_price,tick_price,fee_estimate,realized_delta,source) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                 (order['client_order_id'],ts_now,order['exchange'],order['symbol'],side,qty,fill_px,tick_price,fee,realized_delta,source))
    fid=conn.execute('SELECT id FROM paper_fills WHERE client_order_id=?',(order['client_order_id'],)).fetchone()[0]
    movement=cash_equity.book_fill(conn,order={**order,'producttype':product},qty=qty,px=fill_px,fee=fee_detail,fill_id=fid,filled_at=ts_now,held_qty_before=oldqty)
    conn.execute("UPDATE orders SET status='PAPER_SIMULATED_FILL',updated=?,reason='Estimated fill from fresh authenticated last-trade tick; NO real broker execution' WHERE client_order_id=? AND status='PAPER_PENDING'",
                 (ts_now,order['client_order_id']))
    audit(conn,'PAPER_SIMULATED_FILL',order['symbol'],'SIMULATED',{'client_order_id':order['client_order_id'],'fill_px':fill_px,'tick_px':tick_price,'qty':qty,'fee_estimate':fee})
    return {'client_order_id':order['client_order_id'],'symbol':order['symbol'],'assumed_price':fill_px,
            'tick_price':tick_price,'qty':qty,'realized_delta':realized_delta,'cash_delta_inr':movement['cash_delta_inr'],'fee_breakdown':movement['fee_breakdown'],'status':'PAPER_SIMULATED_FILL'}


def protect_paper_position(conn: sqlite3.Connection, *, exchange: str, symbol: str,
                           stoploss: float, target: float = 0.0) -> dict:
    """Operator-selected paper protection, persisted atomically, never a broker stop.

    Handles older v6.6.0 positions whose stop was lost. Existing stops can
    tighten only; this endpoint cannot introduce exposure or change quantity.
    """
    conn.row_factory=sqlite3.Row
    pos_row=conn.execute("SELECT * FROM paper_positions WHERE exchange=? AND symbol=? AND qty<>0",
                         (exchange,symbol)).fetchone()
    if pos_row is None:
        raise ValueError('No open paper position')
    pos=dict(pos_row)
    qty=int(pos['qty']); avg=float(pos['avg_price']); old=float(pos['stoploss'] or 0.0)
    stop=float(stoploss);target=float(target)
    if not math.isfinite(stop) or not (0<stop<=1_000_000) or not math.isfinite(target) or not (0<=target<=1_000_000):
        raise ValueError('Finite positive stop and optional finite target required')
    if old and ((qty>0 and stop<old-1e-9) or (qty<0 and stop>old+1e-9)):
        raise ValueError('Protective stop may only tighten, never widen')
    if (qty>0 and target>0 and target<=avg) or (qty<0 and target>0 and target>=avg):
        raise ValueError('Paper target must be on the profitable side of average entry')
    if (qty>0 and target>0 and target<=stop) or (qty<0 and target>0 and target>=stop):
        raise ValueError('Paper stop and target levels conflict')
    l=limits(conn)
    risk=max(0,(avg-stop)*qty) if qty>0 else max(0,(stop-avg)*abs(qty))
    if risk>l.capital*l.single_risk_pct/100+1e-8:
        raise ValueError('Amended protective risk breaches single-position cap')
    heat=sum(float(row[0]) for row in conn.execute('SELECT risk_inr FROM paper_positions WHERE qty<>0 AND NOT(exchange=? AND symbol=?)',(exchange,symbol)))+risk
    if heat>l.capital*l.heat_pct/100+1e-8:
        raise ValueError('Amended protective risk breaches portfolio heat cap')
    con_pending=conn.execute("SELECT 1 FROM orders WHERE mode='PAPER' AND status='PAPER_PENDING' AND exchange=? AND symbol=? LIMIT 1",(exchange,symbol)).fetchone()
    if con_pending:
        raise ValueError('Cancel or reconcile pending same-symbol ticket before changing protection')
    conn.execute('UPDATE paper_positions SET stoploss=?,target=?,risk_inr=?,updated=? WHERE exchange=? AND symbol=? AND qty=?',
                 (stop,target,round(risk,4),now(),exchange,symbol,qty))
    # A newly edited stop/target cannot be triggered retroactively by an
    # exchange observation published BEFORE the operator's local amendment.
    conn.execute('UPDATE paper_position_exchange_clock SET protection_amended_utc=? WHERE exchange=? AND symbol=?',
                 (now(),exchange,symbol))
    audit(conn,'PAPER_PROTECTION_UPDATED',symbol,'PAPER_ONLY',
          {'old_stop':old,'new_stop':stop,'target':target,'new_risk_inr':risk,'qty':qty})
    return {'symbol':symbol,'qty':qty,'stoploss':stop,'target':target,
            'risk_inr':round(risk,4),'monitoring':'ON_OPERATOR_RECONCILIATION_ONLY',
            'broker_protection':False}


def evaluate_protective_levels(conn: sqlite3.Connection,
                               fresh_quotes: dict[str, tuple[float, datetime]],
                               source: str='ANGELONE_AUTHENTICATED_TICK') -> list[dict]:
    """Operator-triggered paper-only SL/TP simulation on later trusted ticks.

    Stop assumption: a crossed price gap is priced at the worse of tick and stop.
    Target assumption: exactly the target, not better than the requested level.
    This is neither a continuously running watcher nor a guaranteed market fill.
    """
    if source!='ANGELONE_AUTHENTICATED_TICK':
        return []
    from uuid import uuid4
    conn.row_factory=sqlite3.Row
    positions=[dict(r) for r in conn.execute('SELECT * FROM paper_positions WHERE qty<>0 AND (stoploss>0 OR target>0)')]
    exits=[]
    for pos in positions:
        symbol=pos['symbol'].removesuffix('-EQ')
        if pos['exchange']!='NSE' or symbol not in fresh_quotes:
            continue
        tick_px, quote_at=fresh_quotes[symbol]
        try:
            # A cash position's local updated time can be later than the
            # exchange timestamp of its opening quote due to broker latency.
            # Comparing across those two clocks suppresses legitimate future
            # stops. For newly matched positions use persisted exchange time.
            exchange_row=conn.execute('''SELECT last_quote_exchange_utc,protection_amended_utc
                FROM paper_position_exchange_clock WHERE exchange=? AND symbol=?''',
                (pos['exchange'],pos['symbol'])).fetchone()
            if exchange_row:
                last_quote=datetime.fromisoformat(str(exchange_row[0]).replace('Z','+00:00'))
                if last_quote.tzinfo is None or quote_at<=last_quote:
                    continue
                if exchange_row[1]:
                    amendment=datetime.fromisoformat(str(exchange_row[1]).replace('Z','+00:00'))
                    if amendment.tzinfo is None or quote_at<=amendment:
                        continue
            else:
                # Legacy positions have no provable opening exchange timestamp;
                # keep the earlier conservative fail-closed behavior.
                updated=datetime.fromisoformat(str(pos['updated']).replace('Z','+00:00'))
                if updated.tzinfo is None or quote_at<=updated:
                    continue
        except (ValueError,TypeError,OverflowError):
            continue
        qty=int(pos['qty']);stop=float(pos['stoploss']);target=float(pos['target'])
        if not (math.isfinite(tick_px) and tick_px>0 and math.isfinite(stop) and math.isfinite(target)):
            continue
        crossed_stop=stop>0 and ((qty>0 and tick_px<=stop) or (qty<0 and tick_px>=stop))
        crossed_target=target>0 and ((qty>0 and tick_px>=target) or (qty<0 and tick_px<=target))
        if not crossed_stop and not crossed_target:
            continue
        # A quote falling on an invalid dual threshold fails closed to the stop,
        # never assumes the more favorable target outcome.
        kind='STOP' if crossed_stop else 'TARGET'
        # An existing close-only LIMIT must not suppress a crossed protective
        # level, and may not remain pending after a protective flat exit.
        # Cancel every same-symbol pending PAPER ticket atomically first, so
        # no subsequent reconciliation can reverse the flattened position.
        pending_ids = [r[0] for r in conn.execute(
            "SELECT client_order_id FROM orders WHERE exchange=? AND symbol=? AND mode='PAPER' AND status='PAPER_PENDING'",
            (pos['exchange'],pos['symbol']))]
        for pending_id in pending_ids:
            conn.execute("UPDATE orders SET status='CANCELLED',updated=?,reason=? WHERE client_order_id=? AND status='PAPER_PENDING'",
                         (now(),f'Paper protective {kind} took precedence; stale pending intent cancelled',pending_id))
            audit(conn,'PAPER_PENDING_CANCELLED_BY_PROTECTION',pos['symbol'],'CANCELLED',
                  {'client_order_id':pending_id,'trigger_type':kind})
        exit_side='SELL' if qty>0 else 'BUY'
        fill_px=(min(stop,tick_px) if qty>0 else max(stop,tick_px)) if crossed_stop else target
        closing=abs(qty)
        product=pos.get('producttype','INTRADAY')
        fee_detail=cash_equity.fees(side=exit_side,qty=closing,price=fill_px,product=product,exchange=pos['exchange'])
        fee=fee_detail['total']
        realized_delta=round((fill_px-float(pos['avg_price']))*qty-fee,4)
        ts=now();cid=f'AP_PAPER_{kind}_{uuid4().hex[:16]}';oid=f'PAPER_{kind}_{uuid4().hex[:12].upper()}'
        conn.execute('INSERT INTO orders (client_order_id,broker_order_id,created,updated,mode,status,symbol,token,exchange,side,ordertype,producttype,qty,price,triggerprice,stoploss,squareoff,notional_inr,reason) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                     (cid,oid,ts,ts,'PAPER','PAPER_SIMULATED_FILL',pos['symbol'],f'PAPER:NSE:{symbol}',
                      pos['exchange'],exit_side,'PAPER_LEVEL',product,closing,fill_px,
                      stop if crossed_stop else target,stop,target,round(fill_px*closing,2),
                      f'PAPER_{kind}_LEVEL_EXIT: operator-triggered trusted tick simulation, no broker order'))
        conn.execute('INSERT INTO paper_fills (client_order_id,filled_at,exchange,symbol,side,qty,assumed_price,tick_price,fee_estimate,realized_delta,source) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                     (cid,ts,pos['exchange'],pos['symbol'],exit_side,closing,fill_px,tick_px,fee,realized_delta,source))
        fill_id=conn.execute('SELECT id FROM paper_fills WHERE client_order_id=?',(cid,)).fetchone()[0]
        movement=cash_equity.book_fill(conn,order={'client_order_id':cid,'exchange':pos['exchange'],'symbol':pos['symbol'],'side':exit_side,'producttype':product},qty=closing,px=fill_px,fee=fee_detail,fill_id=fill_id,filled_at=ts,held_qty_before=qty)
        conn.execute('UPDATE paper_positions SET qty=0,avg_price=0,realized_pnl=?,fees_paid=?,updated=?,risk_inr=0,stoploss=0,target=0 WHERE exchange=? AND symbol=?',
                     (round(float(pos['realized_pnl'])+realized_delta,4),round(float(pos['fees_paid'])+fee,4),ts,pos['exchange'],pos['symbol']))
        conn.execute('DELETE FROM paper_position_exchange_clock WHERE exchange=? AND symbol=?',
                     (pos['exchange'],pos['symbol']))
        audit(conn,f'PAPER_{kind}_LEVEL_TRIGGERED',pos['symbol'],'SIMULATED',
              {'client_order_id':cid,'qty':closing,'level':stop if crossed_stop else target,
               'fill_px':fill_px,'tick_px':tick_px,'realized_delta':realized_delta})
        exits.append({'client_order_id':cid,'symbol':pos['symbol'],'side':exit_side,'qty':closing,
                      'trigger_type':kind,'assumed_price':fill_px,'tick_price':tick_px,
                      'realized_delta':realized_delta,'cash_delta_inr':movement['cash_delta_inr'],'status':f'PAPER_{kind}_LEVEL_SIMULATED'})
    return exits
