"""Read-only NSE cash T+1 *projection*, not a clearing/bank settlement feed.
The exact pay-in/out date needs NSE Clearing monthly schedule, bank holidays,
broker contract note and any auction/short-delivery adjustments. Does not
modify tradeable cash, legal holdings or hypothetical fill records.
"""
from __future__ import annotations
from datetime import datetime, time, timezone, timedelta
import sqlite3
from zoneinfo import ZoneInfo

IST=ZoneInfo('Asia/Kolkata')


def settlement_projection(fill_timestamp: str) -> dict:
    from swingscreener.sessions import market_open
    try:
        d=datetime.fromisoformat(str(fill_timestamp).replace('Z','+00:00'))
    except (ValueError,TypeError) as exc:
        raise ValueError('Trade timestamp must be ISO-8601') from exc
    if d.tzinfo is None:raise ValueError('Trade timestamp must contain a UTC offset')
    trade_day=d.astimezone(IST).date()
    if trade_day.year!=2026:
        return {'trade_date_ist':trade_day.isoformat(),'projected_settlement_date_ist':None,
                'status':'EXCHANGE_AND_BANK_CALENDAR_NOT_CERTIFIED_FOR_YEAR'}
    day=trade_day
    for _ in range(20):
        day+=timedelta(days=1)
        midday=datetime.combine(day,time(12),tzinfo=IST)
        if market_open(midday):
            return {'trade_date_ist':trade_day.isoformat(),
                    'projected_settlement_date_ist':day.isoformat(),
                    'status':'PROVISIONAL_T1_NSE_SESSION_CALENDAR_NOT_BANK_OR_CLEARING_CERTIFIED'}
    return {'trade_date_ist':trade_day.isoformat(),'projected_settlement_date_ist':None,
            'status':'NO_TRUSTED_SETTLEMENT_DATE'}


def overview(con:sqlite3.Connection, limit:int=100)->dict:
    con.row_factory=sqlite3.Row
    exists=con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='cash_equity_movements'").fetchone()
    if not exists:return {'ok':True,'count':0,'rows':[],'ready_for_cash_reuse':False}
    rows=[]
    for v in con.execute("SELECT filled_at,exchange,symbol,side,product,qty,gross_inr,fee_inr,cash_delta_inr FROM cash_equity_movements ORDER BY id DESC LIMIT ?",(min(limit,300),)):
        v=dict(v)
        if v['product'].upper() not in ('CNC','DELIVERY'):
            continue
        q=settlement_projection(v['filled_at'])
        rows.append({**v,**q,'settlement_confirmed':False})
    return {'ok':True,'count':len(rows),'rows':rows,
            'cash_balance_ledger_is_settlement_certified':False,
            'ready_for_cash_reuse':False,
            'warning':'Planning ledger only; does not prevent cash reuse or certify actual T+1 settlement. Imported monthly clearing/bank calendar and broker statement reconciliation are not connected.'}
