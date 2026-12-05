"""Cash-equity-only paper accounting and conservative Indian cash transaction-cost scenarios.

No order is sent to a broker. Fill events are hypothetical and only admitted by
hybrid_core from a later verified/authenticated cash tick. This module's ledger
shares the SAME order/fill/position records as AlphaPulse, never a parallel OMS.

Fee model is an explicitly labelled Zerodha-style estimate (not a contract note),
using 2026 cash-market STT and NSE reference charges. Not a tax assessment.
"""
from __future__ import annotations
import json
import math
import os
import sqlite3
from datetime import datetime, timezone, timedelta

VERSION = '6.9.5-cash-equity-hybrid'
RATE_SOURCE = 'NSE cash STT 2026; Zerodha publicly published cash brokerage/levy schedule; editable scenario'


def _money(value: float) -> float:
    return round(float(value) + 1e-9, 2)


def _env_float(name: str, default: float, low: float, high: float) -> float:
    v = float(os.environ.get(name, default))
    if not math.isfinite(v) or not low <= v <= high:
        raise ValueError(f'{name} must be between {low} and {high}')
    return v


import cash_fee_schedule as shared_fee_schedule

def fees(*, side: str, qty: int, price: float, product: str='INTRADAY', exchange: str='NSE') -> dict:
    """Same effective-dated modeled charge schedule as unified research."""
    return shared_fee_schedule.calculate_leg(side,qty,price,product,exchange)


def initialize(con: sqlite3.Connection, capital: float) -> None:
    if not (math.isfinite(capital) and capital > 0):
        raise ValueError('Invalid initial paper capital')
    con.execute('''CREATE TABLE IF NOT EXISTS cash_equity_account (
      id INTEGER PRIMARY KEY CHECK (id=1), seed_inr REAL NOT NULL,
      created_utc TEXT NOT NULL, schema_version TEXT NOT NULL)''')
    first_cash_ledger_migration = con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='cash_equity_movements'").fetchone() is None
    con.execute('''CREATE TABLE IF NOT EXISTS cash_equity_movements (
      id INTEGER PRIMARY KEY AUTOINCREMENT, fill_id INTEGER NOT NULL UNIQUE,
      client_order_id TEXT NOT NULL, filled_at TEXT NOT NULL, exchange TEXT NOT NULL,
      symbol TEXT NOT NULL, side TEXT NOT NULL, product TEXT NOT NULL,
      qty INTEGER NOT NULL, price REAL NOT NULL, gross_inr REAL NOT NULL,
      fee_inr REAL NOT NULL, cash_delta_inr REAL NOT NULL,
      fee_breakdown_json TEXT NOT NULL, origin TEXT NOT NULL,
      FOREIGN KEY(fill_id) REFERENCES paper_fills(id))''')
    con.execute('INSERT OR IGNORE INTO cash_equity_account VALUES(1,?,?,?)',
                (_money(capital),datetime.now(timezone.utc).isoformat(),VERSION))
    # Historical accounts require a transparent replay of their *recorded* fees,
    # not silent retroactive conversion to today's scenario schedule.
    # Historical one-time migration ONLY. Replaying every new, unmatched fill
    # on connection would silently manufacture an authorized cash movement from
    # a stray/forged/partial DB row. After migration, only book_fill() inside
    # an authenticated paper matching transaction may insert a movement.
    if not first_cash_ledger_migration:
        return
    past = con.execute('''SELECT f.id,f.client_order_id,f.filled_at,f.exchange,f.symbol,f.side,
      f.qty,f.assumed_price,f.fee_estimate,o.producttype
      FROM paper_fills f JOIN orders o ON o.client_order_id=f.client_order_id
      WHERE NOT EXISTS (SELECT 1 FROM cash_equity_movements m WHERE m.fill_id=f.id)
      ORDER BY f.id''').fetchall()
    for f in past:
        fid,cid,when,exch,symbol,side,qty,price,fee,product=f
        gross=_money(qty*price); fee=float(fee)
        delta=-(gross+fee) if side=='BUY' else (gross-fee)
        con.execute('''INSERT INTO cash_equity_movements
           (fill_id,client_order_id,filled_at,exchange,symbol,side,product,qty,price,
            gross_inr,fee_inr,cash_delta_inr,fee_breakdown_json,origin)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
           (fid,cid,when,exch,symbol,side,str(product or 'UNKNOWN'),qty,price,gross,fee,
            _money(delta),json.dumps({'legacy_fee_estimate':fee}),'HISTORICAL_FILLS_RECONSTRUCTED'))


def totals(con: sqlite3.Connection) -> dict:
    seed = con.execute('SELECT seed_inr FROM cash_equity_account WHERE id=1').fetchone()
    if seed is None:
        raise ValueError('Paper cash account not initialized')
    initial = float(seed[0])
    total = float(con.execute('SELECT COALESCE(SUM(cash_delta_inr),0) FROM cash_equity_movements').fetchone()[0])
    buys = float(con.execute("SELECT COALESCE(SUM(gross_inr+fee_inr),0) FROM cash_equity_movements WHERE side='BUY'").fetchone()[0])
    sells = float(con.execute("SELECT COALESCE(SUM(gross_inr-fee_inr),0) FROM cash_equity_movements WHERE side='SELL'").fetchone()[0])
    cash = _money(initial+total)
    return {'initial_capital_inr':initial, 'cash_balance_inr':cash,
            'total_paper_buys_inr':_money(buys),'total_paper_sell_proceeds_inr':_money(sells),
            'cash_overdraft_legacy': cash < -0.01}


def reserve(con: sqlite3.Connection, *, side: str, qty: int, price: float, product: str, exchange: str,
            symbol: str, exclude_client_order_id: str = '', allow_intraday_short: bool = False) -> dict:
    """Atomic pre-trade affordability and sell-quantity reservation including pending orders."""
    con.row_factory = sqlite3.Row
    side=side.upper();sym=symbol.upper().removesuffix('-EQ')
    item=fees(side=side,qty=qty,price=price,product=product,exchange=exchange)
    balances=totals(con)
    pending=[dict(row) for row in con.execute(
      "SELECT * FROM orders WHERE mode='PAPER' AND status='PAPER_PENDING' AND client_order_id<>?",(exclude_client_order_id,))]
    pending_buy=sum(float(row['qty'])*float(row['price'])+
        fees(side='BUY',qty=int(row['qty']),price=float(row['price']),product=row['producttype'],exchange=row['exchange'])['total']
        for row in pending if row['side']=='BUY')
    if side=='BUY':
        available=balances['cash_balance_inr']-pending_buy
        required=qty*price+item['total']
        if required > available+0.001:
            raise ValueError(f'Insufficient simulated cash: required ₹{required:.2f}; free ₹{available:.2f}')
    elif side=='SELL':
        row=con.execute('SELECT qty FROM paper_positions WHERE exchange=? AND symbol IN (?,?)',
                        (exchange,symbol,sym)).fetchone()
        held=int(row['qty']) if row else 0
        reserved=sum(int(p['qty']) for p in pending if p['side']=='SELL' and p['exchange']==exchange
                      and p['symbol'].removesuffix('-EQ')==sym)
        if allow_intraday_short and str(product).upper() in ('INTRADAY','MIS') and held <= 0:
            available=balances['cash_balance_inr']-pending_buy
            required=qty*price+item['total']
            if required > available+0.001:
                raise ValueError(f'Insufficient simulated cash for intraday short: required ₹{required:.2f}; free ₹{available:.2f}')
        elif qty > held-reserved:
            raise ValueError(f'Cannot sell {qty} shares: free holdings {max(0,held-reserved)}; use close-only ticket against held quantity — cash-equity short selling blocked without verified holdings')
    else:
        raise ValueError('Unsupported side')
    return {'fee_estimate_inr':item['total'],'free_cash_inr':_money(balances['cash_balance_inr']-pending_buy),
            'cost_model':item['model'],'fee_breakdown':item['components']}


def book_fill(con: sqlite3.Connection, *, order: dict, qty: int, px: float, fee: dict, fill_id: int,
              filled_at: str, held_qty_before: int | None = None, origin: str = 'TRUSTED_TICK_SIMULATION') -> dict:
    """Must occur in the same DB transaction as positions/fills; never call on a guessed price."""
    if origin != 'TRUSTED_TICK_SIMULATION':
        raise ValueError('Only trusted quote simulated fills can touch cash ledger')
    side=order['side'];gross=_money(qty*px)
    if side=='BUY':
        b=totals(con)
        if gross+fee['total'] > b['cash_balance_inr']+.001:
            raise ValueError('Cash became insufficient before simulated fill: rejected')
    else:
        # Authoritative OMS passes the pre-mutation held quantity. The positions
        # table may already have been updated in the same transaction here.
        if held_qty_before is None or int(held_qty_before) < qty:
            raise ValueError('Sell quantity exceeds pre-fill cash holdings')
    delta=_money(-(gross+fee['total']) if side=='BUY' else gross-fee['total'])
    con.execute('''INSERT INTO cash_equity_movements
      (fill_id,client_order_id,filled_at,exchange,symbol,side,product,qty,price,gross_inr,
       fee_inr,cash_delta_inr,fee_breakdown_json,origin)
      VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
      (fill_id,order['client_order_id'],filled_at,order['exchange'],order['symbol'],side,order['producttype'],
       qty,px,gross,fee['total'],delta,json.dumps(fee,sort_keys=True),origin))
    return {'cash_delta_inr':delta,'fee_breakdown':fee['components'],'fee_estimate_inr':fee['total']}


def journal(con: sqlite3.Connection, limit: int=100) -> list[dict]:
    con.row_factory=sqlite3.Row
    return [dict(r) for r in con.execute('SELECT * FROM cash_equity_movements ORDER BY id DESC LIMIT ?', (limit,))]


def _fill_ist_date(raw: str, ist: timezone) -> str:
    try:
        parsed=datetime.fromisoformat(raw.replace('Z','+00:00'))
        if parsed.tzinfo is None:
            parsed=parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(ist).date().isoformat()
    except (TypeError,ValueError):
        return ''


def overview(con: sqlite3.Connection, quotes: dict) -> dict:
    """No artificial mark-to-market: total equity is NULL if any open symbol lacks a fresh source."""
    con.row_factory=sqlite3.Row
    base=totals(con)
    rows=[dict(x) for x in con.execute('SELECT * FROM paper_positions WHERE qty<>0 ORDER BY symbol')]
    marks=[];market_value=0.0;unreal=0.0;complete=True
    for p in rows:
        ticker=p['symbol'].removesuffix('-EQ'); q=quotes.get(ticker)
        price=float(q[0]) if q else None
        qty=int(p['qty']); avg=float(p['avg_price'])
        if qty < 0 and str(p.get('producttype') or '').upper() not in ('INTRADAY','MIS'):
            complete=False  # Legacy delivery short position cannot be represented as a delivery holding.
        if price is None:
            complete=False
        else:
            market_value+=qty*price;unreal+=(price-avg)*qty
        marks.append({'exchange':p['exchange'],'symbol':p['symbol'],'qty':qty,'avg_price':avg,'producttype':p.get('producttype','INTRADAY'),
                      'last_price':price,'quote_asof_utc':q[1].isoformat() if q else None,
                      'market_value_inr':_money(qty*price) if price is not None else None,
                      'unrealized_inr':_money((price-avg)*qty) if price is not None else None,
                      'stoploss':p['stoploss'],'target':p['target'],
                      'realized_net_inr':p['realized_pnl'],
                      'cost_basis_inr':_money(qty*avg),'source':'AUTHENTICATED_CASH_TICK' if q else 'NO_CURRENT_QUOTE'})
    pending=[dict(x) for x in con.execute("SELECT * FROM orders WHERE mode='PAPER' AND status='PAPER_PENDING'")]
    reserve_amount=0.0
    for o in pending:
        if o['side']=='BUY':
            reserve_amount+=o['qty']*o['price']+fees(side='BUY',qty=int(o['qty']),price=float(o['price']),
                    product=o['producttype'],exchange=o['exchange'])['total']
    settled_realized=float(con.execute('SELECT COALESCE(SUM(realized_delta),0) FROM paper_fills').fetchone()[0])
    ist=timezone(timedelta(hours=5,minutes=30))
    today=datetime.now(ist).date().isoformat()
    day_fills=[dict(f) for f in con.execute('SELECT filled_at,realized_delta,qty,assumed_price,fee_estimate,side FROM paper_fills')
               if _fill_ist_date(f['filled_at'],ist)==today]
    today_realized=_money(sum(float(f['realized_delta']) for f in day_fills))
    today_fees=_money(sum(float(f['fee_estimate']) for f in day_fills))
    today_turnover=_money(sum(float(f['qty'])*float(f['assumed_price']) for f in day_fills))
    report = {'ok':True,'mode':'EQUITY_CASH_PAPER','broker_orders_enabled':False,
            'simulated':True, 'fees_are_estimated':True, 'quotes_are_exchange_fills':False,
            **base,'pending_buy_reserve_inr':_money(reserve_amount),
            'available_to_buy_inr':_money(max(0,base['cash_balance_inr']-reserve_amount)),
            'market_value_inr':_money(market_value) if complete else None,
            'equity_inr':_money(base['cash_balance_inr']+market_value) if complete else None,
            'total_pnl_inr':_money(base['cash_balance_inr']+market_value-base['initial_capital_inr']) if complete else None,
            'unrealized_pnl_inr':_money(unreal) if complete else None,
            'realized_pnl_after_fees_inr':_money(settled_realized),
            'today_ist':today,'today_realized_fill_pnl_inr':today_realized,
            'today_fees_inr':today_fees,'today_traded_turnover_inr':today_turnover,
            'today_simulated_fills':len(day_fills),
            'all_positions_marked_with_fresh_ticks':complete,
            'positions':marks,'pending_orders_count':len(pending),
            'pending_orders':[{'client_order_id':x['client_order_id'],'symbol':x['symbol'],'side':x['side'],'qty':x['qty'],'price':x['price'],'status':x['status']} for x in pending],
            'account_note':'Portfolio value is unknown whenever a position lacks a fresh authenticated NSE cash quote; fees are scenario estimates, not brokerage contract-note charges.'}
    return reconcile_fifo_equity(con, report)


def reconcile_fifo_equity(con: sqlite3.Connection, report: dict) -> dict:
    """Attribute total NAV P&L to CLOSED FIFO trades and surviving FIFO lots.

    A weighted-average position price is *not* a valid FIFO basis after partial
    sales. Entry fees on open shares belong to unrealized NAV, not to closed
    trade P&L. This function fails attribution closed on corrupted/missing lots.
    """
    import paper_analytics  # Deferred import: no independent accounting store.
    fifo = paper_analytics.fifo_report(con, limit=1)
    report['pnl_accounting_method'] = 'CLOSED_FIFO_NET_PLUS_OPEN_FIFO_MARK_LESS_ENTRY_FEES'
    report['realized_closed_fifo_inr'] = (fifo['realized_closed_trades_inr'] if fifo['ok'] else None)
    report['fifo_open_buy_fees_inr'] = fifo['open_entry_fees_deferred_inr']
    report['pnl_reconciliation_ok'] = False
    report['pnl_reconciliation_difference_inr'] = None
    report['fifo_lot_consistency_errors'] = list(fifo['data_errors'])
    by_symbol = {}
    for item in fifo['open_lots']:
        key = (str(item['exchange']), str(item['symbol']).removesuffix('-EQ'))
        row = by_symbol.setdefault(key, {'qty': 0, 'cost': 0.0, 'fees': 0.0})
        n = int(item['qty']); row['qty'] += n
        row['cost'] += n * float(item['entry_price_inr'])
        row['fees'] += float(item['entry_fee_remaining_inr'])
    open_unreal = 0.0
    observed = set()
    marked = bool(report.get('all_positions_marked_with_fresh_ticks'))
    for p in report.get('positions', []):
        key = (str(p['exchange']), str(p['symbol']).removesuffix('-EQ'))
        observed.add(key)
        lot = by_symbol.get(key)
        if not lot or int(p['qty']) != lot['qty'] or lot['qty'] == 0 or (lot['qty'] < 0 and str(p.get('producttype') or '').upper() not in ('INTRADAY','MIS')):
            report['fifo_lot_consistency_errors'].append({'symbol':p['symbol'],'reason':'HOLDING_FIFO_QUANTITY_MISMATCH'})
            marked = False
            p['unrealized_net_fifo_inr'] = None
            continue
        p['fifo_open_cost_inr'] = _money(abs(lot['cost']))
        p['fifo_entry_fees_inr'] = _money(lot['fees'])
        p['fifo_average_entry_inr'] = round(lot['cost'] / lot['qty'], 6)
        price = p.get('last_price')
        if price is None:
            p['unrealized_net_fifo_inr'] = None
            marked = False
        else:
            net = float(price)*lot['qty'] - lot['cost'] - lot['fees']
            p['unrealized_net_fifo_inr'] = _money(net)
            p['unrealized_inr'] = _money(net)
            open_unreal += net
    for key,lot in by_symbol.items():
        if lot['qty'] and key not in observed:
            report['fifo_lot_consistency_errors'].append({'symbol':key[1],'reason':'OPEN_FIFO_WITHOUT_HOLDING'})
            marked = False
    if report['fifo_lot_consistency_errors'] or not fifo['ok']:
        marked = False
    report['all_positions_marked_with_fresh_ticks'] = marked
    if not marked:
        report['unrealized_pnl_inr'] = None
        # Do not falsely give a complete NAV for mismatched accounting.
        if report['fifo_lot_consistency_errors']:
            report['market_value_inr'] = None
            report['equity_inr'] = None
            report['total_pnl_inr'] = None
        return report
    report['unrealized_pnl_inr'] = _money(open_unreal)
    closed = float(fifo['realized_closed_trades_inr'])
    total = report.get('total_pnl_inr')
    if total is not None:
        difference = _money(float(total) - closed - open_unreal)
        report['pnl_reconciliation_difference_inr'] = difference
        report['pnl_reconciliation_ok'] = abs(difference) <= 0.11
        if not report['pnl_reconciliation_ok']:
            report['fifo_lot_consistency_errors'].append({'reason':'NAV_VS_FIFO_PNL_MISMATCH', 'difference_inr':difference})
            report['all_positions_marked_with_fresh_ticks'] = False
            report['unrealized_pnl_inr'] = None
            report['market_value_inr'] = None
            report['equity_inr'] = None
            report['total_pnl_inr'] = None
    return report



def integrity(conn: sqlite3.Connection) -> dict:
    """Read-only, source-grounded cash/lot/order reconciliation, no broker action.

    Different from NAV: this runs without any market feed, so it can detect
    accounting corruption even while the market is closed. It cannot certify
    a share was settled at the exchange or that a paper fill was executable.
    """
    import paper_analytics
    conn.row_factory=sqlite3.Row
    balances=totals(conn)
    fifo=paper_analytics.fifo_report(conn,limit=0)
    # NSE trade symbols such as RELIANCE and RELIANCE-EQ represent one
    # security. Never let two differently spelled position keys hide one lot
    # quantity, or allow two independently calculated risk budgets.
    held={}
    raw_keys={}
    for row in conn.execute('SELECT exchange,symbol,qty FROM paper_positions WHERE qty<>0'):
        key=(str(row['exchange']),str(row['symbol']).removesuffix('-EQ'))
        held[key]=held.get(key,0)+int(row['qty'])
        raw_keys.setdefault(key,set()).add(str(row['symbol']))
    duplicate_aliases=[{'exchange':key[0],'symbol':key[1], 'aliases':sorted(aliases)}
                       for key,aliases in raw_keys.items() if len(aliases)>1]
    open_by_key={}
    for lot in fifo['open_lots']:
        key=(str(lot['exchange']),str(lot['symbol']).removesuffix('-EQ'))
        open_by_key[key]=open_by_key.get(key,0)+int(lot['qty'])
    mismatches=[{'exchange':k[0],'symbol':k[1],'position_qty':held.get(k,0),
                 'fifo_open_qty':open_by_key.get(k,0)} for k in sorted(set(held)|set(open_by_key))
                 if held.get(k,0)!=open_by_key.get(k,0)]
    # A one-to-one foreign key alone is not an accounting reconciliation.
    # Re-derive economic amounts from the authoritative simulated fill record;
    # tampered movements must not silently create or remove buying power.
    movement_errors=[]
    for row in conn.execute('''SELECT m.id,m.fill_id,m.client_order_id,m.filled_at,
      m.exchange,m.symbol,m.side,m.product,m.qty,m.price,m.gross_inr,m.fee_inr,
      m.cash_delta_inr, f.client_order_id AS f_client, f.filled_at AS f_time,
      f.exchange AS f_exchange,f.symbol AS f_symbol,f.side AS f_side,
      f.qty AS f_qty,f.assumed_price AS f_price,f.fee_estimate AS f_fee
      FROM cash_equity_movements m LEFT JOIN paper_fills f ON f.id=m.fill_id'''):
        x=dict(row)
        if x['f_client'] is None:
            continue  # separately reported as an orphan foreign-key reference
        label=[]
        for mkey,fkey in (('client_order_id','f_client'),('exchange','f_exchange'),
                          ('symbol','f_symbol'),('side','f_side'),('qty','f_qty')):
            if str(x[mkey])!=str(x[fkey]):label.append(mkey.upper()+'_MISMATCH')
        try:
            qty=int(x['qty']);price=float(x['price']);fill_price=float(x['f_price'])
            fee=float(x['fee_inr']); fill_fee=float(x['f_fee']);gross=float(x['gross_inr'])
            delta=float(x['cash_delta_inr']);side=str(x['side'])
            if not all(math.isfinite(v) for v in (price,fill_price,fee,fill_fee,gross,delta)):
                label.append('NONFINITE_LEDGER_VALUE')
            else:
                if abs(price-fill_price)>0.000001:label.append('FILL_PRICE_MISMATCH')
                if abs(fee-fill_fee)>0.021:label.append('FILL_FEE_MISMATCH')
                if abs(gross-_money(qty*price))>0.021:label.append('GROSS_NOT_QTY_TIMES_PRICE')
                expected=(-gross-fee if side=='BUY' else gross-fee if side=='SELL' else None)
                if expected is None or abs(delta-_money(expected))>0.021:
                    label.append('CASH_DELTA_NOT_BALANCED')
                if qty<1 or price<=0 or fee<0:label.append('INVALID_MOVEMENT_VALUES')
        except (ValueError,TypeError,OverflowError):
            label.append('INVALID_MOVEMENT_VALUES')
        if label:movement_errors.append({'movement_id':x['id'],'fill_id':x['fill_id'],'checks':label})
    unbooked=conn.execute('SELECT COUNT(*) FROM paper_fills f LEFT JOIN cash_equity_movements m ON m.fill_id=f.id WHERE m.id IS NULL').fetchone()[0]
    orphan=conn.execute('SELECT COUNT(*) FROM cash_equity_movements m LEFT JOIN paper_fills f ON f.id=m.fill_id WHERE f.id IS NULL').fetchone()[0]
    invalid=conn.execute('SELECT COUNT(*) FROM cash_equity_movements WHERE qty<=0 OR price<=0 OR fee_inr<0 OR gross_inr<0').fetchone()[0]
    # Absolute cent ledger equation independent of UI formulas.
    seed=float(balances['initial_capital_inr'])
    movements=float(conn.execute('SELECT COALESCE(SUM(cash_delta_inr),0) FROM cash_equity_movements').fetchone()[0])
    cash_diff=_money(seed+movements-balances['cash_balance_inr'])
    errors=list(fifo['data_errors'])
    if mismatches:errors.append({'reason':'HOLDINGS_NOT_RECONCILED_WITH_FIFO','count':len(mismatches)})
    if duplicate_aliases:errors.append({'reason':'DUPLICATE_POSITION_IDENTITY_ALIASES','count':len(duplicate_aliases)})
    if movement_errors:errors.append({'reason':'FILL_CASH_ECONOMICS_MISMATCH','count':len(movement_errors)})
    if unbooked:errors.append({'reason':'FILLS_WITHOUT_CASH_MOVEMENT','count':unbooked})
    if orphan:errors.append({'reason':'CASH_MOVEMENT_WITHOUT_FILL','count':orphan})
    if invalid:errors.append({'reason':'INVALID_CASH_MOVEMENT_ROWS','count':invalid})
    if abs(cash_diff)>0.01:errors.append({'reason':'CASH_LEDGER_EQUATION_FAILED','difference_inr':cash_diff})
    if balances['cash_overdraft_legacy']:errors.append({'reason':'NEGATIVE_CASH_BALANCE'})
    pending=conn.execute("SELECT COUNT(*) FROM orders WHERE mode='PAPER' AND status='PAPER_PENDING'").fetchone()[0]
    historical_reconstructed=conn.execute("SELECT COUNT(*) FROM cash_equity_movements WHERE origin='HISTORICAL_FILLS_RECONSTRUCTED'").fetchone()[0]
    state=('BLOCKED_ACCOUNTING_INCONSISTENCY' if errors else
           'ACCOUNTING_RECONCILED_LEGACY_ESTIMATES' if historical_reconstructed else
           'ACCOUNTING_RECONCILED')
    return {'ok':not errors,'status':state,
            'risk_capital_basis_inr':seed,'cash_balance_inr':balances['cash_balance_inr'],
            'cash_ledger_equation_difference_inr':cash_diff,'paper_fill_events':conn.execute('SELECT COUNT(*) FROM paper_fills').fetchone()[0],
            'cash_movement_count':conn.execute('SELECT COUNT(*) FROM cash_equity_movements').fetchone()[0],
            'open_positions':len(held),'pending_orders':pending,
            'historical_legacy_reconstructed_fill_count':historical_reconstructed,
            'holding_fifo_mismatches':mismatches,'duplicate_symbol_aliases':duplicate_aliases,
            'movement_reconciliation_errors':movement_errors[:30],'errors':errors,
            'live_quote_coverage_certified':False,'exchange_fills_certified':False,
            'note':'Accounting integrity only. Does not verify market quotes, settlement, share availability or order-book execution.'}
