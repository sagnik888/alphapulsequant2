"""Read-only intraday cash-equity closeout risk report.

This is NOT an order executor: paper close requires future authenticated quote,
market session and explicit paper-order matching. No synthetic forced fills.
"""
from __future__ import annotations
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo
import sqlite3

IST = ZoneInfo('Asia/Kolkata')


def _timestamp_ist(raw):
    try:
        d=datetime.fromisoformat(str(raw).replace('Z','+00:00'))
        return d.astimezone(IST) if d.tzinfo is not None else None
    except (TypeError,ValueError,OverflowError):return None


def _oldest_open_mis_buy(con):
    """FIFO reconstruction of remaining intraday buy fills, not position.updated.

    STOP edits and subsequent same-day additions may change position.updated
    without changing the earliest carried overnight exposure.
    """
    from collections import defaultdict,deque
    lots=defaultdict(deque)
    try:
        rows=con.execute("SELECT exchange,symbol,side,qty,filled_at FROM cash_equity_movements WHERE UPPER(product) IN ('MIS','INTRADAY') ORDER BY id").fetchall()
    except sqlite3.OperationalError:return {}
    for exchange,symbol,side,quantity,filled_at in rows:
        key=(str(exchange).upper(),str(symbol).upper().removesuffix('-EQ'))
        try:quantity=int(quantity)
        except (ValueError,TypeError):continue
        if quantity<=0:continue
        if str(side).upper()=='BUY':lots[key].append([quantity,filled_at])
        elif str(side).upper()=='SELL':
            left=quantity
            while left>0 and lots[key]:
                q=lots[key][0];use=min(q[0],left);q[0]-=use;left-=use
                if q[0]==0:lots[key].popleft()
    return {key:val[0][1] for key,val in lots.items() if val}


def report(con: sqlite3.Connection, *, clock: datetime | None = None) -> dict:
    now = clock or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError('The surveillance clock requires a timezone')
    ist = now.astimezone(IST)
    minute = 60*ist.hour + ist.minute
    closing = minute >= (15*60+15)
    warning = minute >= (15*60)
    try:
        from swingscreener.sessions import market_open
        session_verified_open = bool(market_open(now))
    except (ValueError, TypeError, ImportError):
        session_verified_open = False
    if not session_verified_open:
        phase = 'CASH_MARKET_CLOSED_OR_UNVERIFIED'
    elif minute < 9*60+15 or minute >= 15*60+30:
        phase = 'OUTSIDE_CASH_TRADING_HOURS'
    elif closing:
        phase = 'CLOSEOUT_DANGER_WINDOW'
    elif warning:
        phase = 'CLOSEOUT_WARNING_WINDOW'
    else:
        phase = 'REGULAR_CASH_SESSION_CLOCK'
    con.row_factory = sqlite3.Row
    holdings = [dict(r) for r in con.execute('''SELECT exchange,symbol,qty,producttype,stoploss,target,updated
        FROM paper_positions WHERE qty<>0 AND UPPER(producttype) IN ('MIS','INTRADAY') ORDER BY exchange,symbol''')]
    pending = [dict(r) for r in con.execute('''SELECT client_order_id,symbol,side,qty,producttype,created
        FROM orders WHERE mode='PAPER' AND status='PAPER_PENDING'
        AND UPPER(producttype) IN ('MIS','INTRADAY') ORDER BY created LIMIT 500''')]
    earliest=_oldest_open_mis_buy(con)
    breaches=[]
    for hold in holdings:
        key=(str(hold['exchange']).upper(),str(hold['symbol']).upper().removesuffix('-EQ'))
        source_date=earliest.get(key)
        # Conservative fallback when no authoritative surviving FIFO lot exists.
        started=_timestamp_ist(source_date or hold.get('updated'))
        age_status='OPEN_FIFO_FILL' if source_date else 'POSITION_UPDATED_FALLBACK'
        is_overnight=started is None or started.date()<ist.date()
        if is_overnight:
            breaches.append({'symbol':hold['symbol'],'exchange':hold['exchange'],
                'opened_ist':started.isoformat() if started else None,
                'reason':'MIS_OVERNIGHT_BREACH' if started else 'MIS_OPEN_DATE_UNKNOWN',
                'age_source':age_status})
    prior_pending=[]
    for item in pending:
        d=_timestamp_ist(item.get('created'))
        if d is None or d.date()<ist.date():
            prior_pending.append({'client_order_id':item['client_order_id'],
                                  'reason':'PREVIOUS_SESSION_PENDING_MIS_ORDER'})
    overdue=bool(breaches) or bool(holdings) and closing
    # No fabricated closeout fills. Outstanding positions remain operator-visible
    # regardless of the current morning/afternoon surveillance window.
    if breaches: phase='MIS_OVERNIGHT_BREACH'
    return {'ok':True,'now_ist':ist.isoformat(),'phase':phase,
            'market_session_open':session_verified_open,
            'intraday_open_positions':len(holdings),'intraday_pending_orders':len(pending),
            'positions':holdings,'pending':pending,'overnight_breaches':breaches,
            'previous_session_pending_orders':prior_pending,
            'requires_operator_closeout':bool(holdings) and (warning or bool(breaches)),
            'overdue_risk':overdue,
            'auto_closeout_executed':False,'real_broker_orders_sent':0,
            'forced_close_without_authenticated_quote':False,
            'warning':'MIS overnight detection is surveillance only. No automated simulated or real broker fill; independent scheduling and clearing reconciliation are not yet certified.'}
