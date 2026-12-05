"""Cash-equity paper performance analytics. No broker orders or synthetic market prices.

FIFO trade matching is computed solely from the authoritative cash movement ledger.
An open lot's entry fee is deferred until its shares are sold; this distinguishes
closed-trade realized P&L from acquisition fees booked on entry. All prices and
fees in this module are *modeled* paper executions and cost estimates.
"""
from __future__ import annotations

from collections import defaultdict, deque
from datetime import datetime, timezone, timedelta
import hashlib
import json
import math
import sqlite3

IST=timezone(timedelta(hours=5,minutes=30))


def initialize(conn: sqlite3.Connection) -> None:
    conn.execute('''CREATE TABLE IF NOT EXISTS cash_paper_nav_marks (
      id INTEGER PRIMARY KEY AUTOINCREMENT, minute_utc TEXT NOT NULL UNIQUE,
      captured_at_utc TEXT NOT NULL, session_date_ist TEXT NOT NULL,
      initial_capital_inr REAL NOT NULL, cash_balance_inr REAL NOT NULL,
      market_value_inr REAL NOT NULL, equity_inr REAL NOT NULL,
      realized_closed_inr REAL NOT NULL, unrealized_mark_inr REAL NOT NULL,
      position_count INTEGER NOT NULL, source TEXT NOT NULL,
      marks_sha256 TEXT NOT NULL, provenance TEXT NOT NULL)''')
    conn.execute('CREATE INDEX IF NOT EXISTS ix_cash_paper_nav_day ON cash_paper_nav_marks(session_date_ist)')


def _ist_date(raw: str) -> str:
    d=datetime.fromisoformat(str(raw).replace('Z','+00:00'))
    if d.tzinfo is None: raise ValueError('Fill timestamp has no UTC offset')
    return d.astimezone(IST).date().isoformat()


def fifo_report(conn: sqlite3.Connection, limit: int=300) -> dict:
    """FIFO shares/charges matching for delivery and intraday long-only cash paper.

    SELL fee is assigned pro rata to the matched shares; BUY fee is carried with
    each open lot until an actual simulated SELL. No tax is deducted here.
    """
    conn.row_factory=sqlite3.Row
    ledger=[dict(r) for r in conn.execute('''SELECT id,fill_id,filled_at,exchange,symbol,side,product,
        qty,price,gross_inr,fee_inr,cash_delta_inr,origin FROM cash_equity_movements ORDER BY id''')]
    lots=defaultdict(deque)
    short_lots=defaultdict(deque)
    closed=[]; data_errors=[];sum_buys=0;sum_sells=0
    for f in ledger:
        symbol=f'{f["exchange"]}:{f["symbol"]}'
        qty=int(f['qty']);fee=float(f['fee_inr']);px=float(f['price'])
        prod_u=str(f.get('product') or '').upper()
        if qty<=0 or not math.isfinite(px) or px<=0 or not math.isfinite(fee) or fee<0:
            data_errors.append({'fill_id':f['fill_id'],'reason':'INVALID_QTY_PRICE_FEE'});continue
        if f['side']=='BUY':
            sum_buys+=qty
            left=qty;proceeds=0.;short_entry_fee=0.;pieces=[]
            while left and short_lots[symbol]:
                slot=short_lots[symbol][0];n=min(left,int(slot['remaining']))
                proceeds+=n*slot['entry_price'];short_entry_fee+=n*slot['entry_fee_per_share']
                pieces.append({'sell_fill_id':slot['fill_id'],'qty':n,'entry_price':slot['entry_price'],
                               'entry_time_utc':slot['date']})
                slot['remaining']-=n;left-=n
                if not slot['remaining']:short_lots[symbol].popleft()
            covered=qty-left
            if covered>0:
                cover_fee=fee*(covered/qty)
                gross=proceeds-covered*px
                net=gross-short_entry_fee-cover_fee
                closed.append({'sell_fill_id':f['fill_id'],'symbol':f['symbol'],'exchange':f['exchange'],
                               'sold_at_utc':f['filled_at'],'session_date_ist':_ist_date(f['filled_at']),
                               'qty':covered,'avg_cost_inr':round(proceeds/covered,6),'exit_price_inr':px,
                               'gross_pnl_inr':round(gross,2),'buy_fees_allocated_inr':round(cover_fee,2),
                               'sell_fees_inr':round(short_entry_fee,2),'net_pnl_inr':round(net,2),
                               'return_pct':round(100*net/(proceeds+short_entry_fee),4) if proceeds+short_entry_fee>0 else None,
                               'buy_lots':pieces,'short_cover':True,'paper_execution':True})
            if left>0:
                lots[symbol].append({'fill_id':f['fill_id'],'date':f['filled_at'],'remaining':left,
                                     'entry_price':px,'entry_fee_per_share':fee/qty,'product':f['product']})
        elif f['side']=='SELL':
            sum_sells+=qty
            left=qty;cost=0.;entry_fee=0.;pieces=[]
            while left and lots[symbol]:
                lot=lots[symbol][0];n=min(left,int(lot['remaining']))
                cost+=n*lot['entry_price'];entry_fee+=n*lot['entry_fee_per_share']
                pieces.append({'buy_fill_id':lot['fill_id'],'qty':n,'entry_price':lot['entry_price'],
                               'entry_time_utc':lot['date']})
                lot['remaining']-=n;left-=n
                if not lot['remaining']:lots[symbol].popleft()
            matched_long=qty-left
            if matched_long>0:
                sell_fee_long=fee*(matched_long/qty)
                gross=matched_long*px-cost
                net=gross-entry_fee-sell_fee_long
                closed.append({'sell_fill_id':f['fill_id'],'symbol':f['symbol'],'exchange':f['exchange'],
                               'sold_at_utc':f['filled_at'],'session_date_ist':_ist_date(f['filled_at']),
                               'qty':matched_long,'avg_cost_inr':round(cost/matched_long,6),'exit_price_inr':px,
                               'gross_pnl_inr':round(gross,2),'buy_fees_allocated_inr':round(entry_fee,2),
                               'sell_fees_inr':round(sell_fee_long,2),'net_pnl_inr':round(net,2),
                               'return_pct':round(100*net/(cost+entry_fee),4) if cost+entry_fee>0 else None,
                               'buy_lots':pieces,'paper_execution':True})
            if left>0:
                if prod_u in ('INTRADAY','MIS'):
                    short_lots[symbol].append({'fill_id':f['fill_id'],'date':f['filled_at'],'remaining':left,
                                               'entry_price':px,'entry_fee_per_share':fee/qty,'product':f['product']})
                else:
                    data_errors.append({'fill_id':f['fill_id'],'reason':'SELL_EXCEEDS_KNOWN_BUY_LOTS',
                                        'unmatched_qty':left})
                    continue
        else:data_errors.append({'fill_id':f['fill_id'],'reason':'UNKNOWN_SIDE'})
    open_lots=[{'symbol':symbol.split(':',1)[1],'exchange':symbol.split(':',1)[0],
                'qty':int(item['remaining']),'entry_price_inr':item['entry_price'],
                'entry_fee_remaining_inr':round(item['remaining']*item['entry_fee_per_share'],4),
                'buy_fill_id':item['fill_id']} for symbol, q in lots.items() for item in q] + [
               {'symbol':symbol.split(':',1)[1],'exchange':symbol.split(':',1)[0],
                'qty':-int(item['remaining']),'entry_price_inr':item['entry_price'],
                'entry_fee_remaining_inr':round(item['remaining']*item['entry_fee_per_share'],4),
                'buy_fill_id':item['fill_id'],'short_intraday':True} for symbol, q in short_lots.items() for item in q]
    open_lot_fee=sum(item['entry_fee_remaining_inr'] for item in open_lots)
    realized=sum(c['net_pnl_inr'] for c in closed)
    winners=sum(c['net_pnl_inr']>0 for c in closed)
    losers=sum(c['net_pnl_inr']<0 for c in closed)
    gains=sum(max(0,c['net_pnl_inr']) for c in closed)
    losses=-sum(min(0,c['net_pnl_inr']) for c in closed)
    today=datetime.now(IST).date().isoformat()
    closed_today=[c for c in closed if c['session_date_ist']==today]
    return {'ok':not bool(data_errors),'method':'FIFO_CASH_PAPER_ESTIMATED_FEES',
            'realized_closed_trades_inr':round(realized,2),
            'today_closed_trade_pnl_inr':round(sum(c['net_pnl_inr'] for c in closed_today),2),
            'closed_trades':len(closed),'winners':winners,'losers':losers,
            'win_rate_pct':round(winners*100/len(closed),2) if closed else None,
            'profit_factor':round(gains/losses,4) if losses else None,
            'open_entry_fees_deferred_inr':round(open_lot_fee,2),
            'open_lots':open_lots,'data_errors':data_errors,
            'recent_closed_trades':list(reversed(closed[-limit:])),
            'warning':'FIFO derived from simulated cash fills; buy fees allocated at closing. Not exchange fills, and not a calibrated trading-performance estimate.'}


def mark_snapshot(conn:sqlite3.Connection, overview:dict, *, captured_utc:datetime|None=None) -> dict:
    """Append one full-equity observation/minute, only with complete fresh trusted marks.

    The API must supply overview built from authenticated and fresh cash ticks;
    incoming quote prices are never accepted in this function as parameters.
    """
    initialize(conn)
    if overview.get('mode')!='EQUITY_CASH_PAPER' or not overview.get('all_positions_marked_with_fresh_ticks'):
        raise ValueError('Cannot record portfolio NAV with missing or unverified position marks')
    if overview.get('equity_inr') is None or overview.get('market_value_inr') is None:
        raise ValueError('Complete portfolio valuation required before NAV capture')
    captured=captured_utc or datetime.now(timezone.utc)
    if captured.tzinfo is None:raise ValueError('Timezone aware capture required')
    captured=captured.astimezone(timezone.utc)
    marks=overview.get('positions',[])
    for p in marks:
        if p.get('source')!='AUTHENTICATED_CASH_TICK' or not p.get('quote_asof_utc'):
            raise ValueError('No authenticated mark for a held position')
    trading=fifo_report(conn)
    if trading['data_errors']:raise ValueError('Cash-lot inconsistencies block NAV capture')
    minute=captured.isoformat(timespec='minutes')
    day=captured.astimezone(IST).date().isoformat()
    payload=json.dumps(marks,sort_keys=True,default=str)
    digest=hashlib.sha256(payload.encode()).hexdigest()
    cursor=conn.execute('''INSERT INTO cash_paper_nav_marks
      (minute_utc,captured_at_utc,session_date_ist,initial_capital_inr,cash_balance_inr,
       market_value_inr,equity_inr,realized_closed_inr,unrealized_mark_inr,position_count,
       source,marks_sha256,provenance)
      VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(minute_utc) DO NOTHING''',
      (minute,captured.isoformat(),day,overview['initial_capital_inr'],overview['cash_balance_inr'],
       overview['market_value_inr'],overview['equity_inr'],trading['realized_closed_trades_inr'],
       overview['unrealized_pnl_inr'],len(marks),'AUTHENTICATED_CASH_TICKS_OR_NO_HOLDINGS',
       digest,'SIMULATED_ACCOUNT_MARKS;NOT_EXCHANGE_EXECUTION'))
    if cursor.rowcount == 0:
        prior=conn.execute('SELECT captured_at_utc,equity_inr,position_count FROM cash_paper_nav_marks WHERE minute_utc=?',
                           (minute,)).fetchone()
        return {'ok':True,'persisted':False,'duplicate_minute':True,'captured_at_utc':prior[0],
                'equity_inr':prior[1],'positions':prior[2],
                'mark_source':'IMMUTABLE_FIRST_OBSERVATION_THIS_MINUTE'}
    return {'ok':True,'persisted':True,'duplicate_minute':False,'captured_at_utc':captured.isoformat(),
            'equity_inr':overview['equity_inr'],'positions':len(marks),
            'mark_source':'AUTHENTICATED_CASH_TICKS_OR_NO_HOLDINGS'}


def performance(conn:sqlite3.Connection, limit:int=250) -> dict:
    initialize(conn)
    paper=fifo_report(conn)
    conn.row_factory=sqlite3.Row
    marks=[dict(row) for row in conn.execute('''SELECT captured_at_utc,session_date_ist,equity_inr,
       cash_balance_inr,market_value_inr,position_count,marks_sha256
       FROM cash_paper_nav_marks ORDER BY minute_utc DESC LIMIT ?''',(limit,))]
    marks=list(reversed(marks))
    peak=None;mdd=0.0;prev=None
    for m in marks:
        val=float(m['equity_inr']);peak=max(peak or val,val)
        if peak>0:mdd=min(mdd,(val/peak-1)*100)
        m['drawdown_pct']=round((val/peak-1)*100,4) if peak>0 else None
    today=datetime.now(IST).date().isoformat()
    day_marks=[m for m in marks if m['session_date_ist']==today]
    day_mark_change=(day_marks[-1]['equity_inr']-day_marks[0]['equity_inr']) if len(day_marks)>=2 else None
    return {**paper,'nav_marks':marks,'nav_marks_count':len(marks),
            'observed_max_drawdown_pct':round(mdd,4) if marks else None,
            'today_observed_mark_change_inr':round(day_mark_change,2) if day_mark_change is not None else None,
            'nav_limitations':['Only complete fresh-trusted marks are stored; missing intervals are not interpolated',
                               'Mark-to-mark change is not full day P&L without authenticated opening mark',
                               'Partial fills, exchange queue priority and bid-ask microstructure not modeled']}
