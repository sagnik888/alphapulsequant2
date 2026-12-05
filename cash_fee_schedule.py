"""One effective-dated cash-cost schedule shared by paper OMS and research.

The schedule remains an estimate until the operator records a matching broker
contract note.  A rate override is scenario-local and cannot rewrite history.
"""
from __future__ import annotations
import hashlib
import json
import math
import os

EFFECTIVE_FROM='2026-04-01'
SCHEDULE_STATUS='PENDING_BROKER_CONTRACT_NOTE_RECONCILIATION'
BASE={
 'delivery_stt_buy_pct':0.10,'delivery_stt_sell_pct':0.10,
 'intraday_stt_sell_pct':0.025,'delivery_stamp_buy_pct':0.015,'intraday_stamp_buy_pct':0.003,
 'nse_txn_pct':0.00307,'bse_txn_pct':0.00375,'sebi_pct':0.0001,'gst_pct':18.0,
 'delivery_dp_charge_inr':15.34,'intraday_brokerage_pct':0.03,
 'intraday_brokerage_cap_inr':20.0,'delivery_brokerage_flat_inr':0.0,
}
def _env(name,default,hi):
    x=float(os.environ.get(name,default))
    if not math.isfinite(x) or not 0<=x<=hi: raise ValueError(name+' out of bounds')
    return x

def default_rates():
    r=dict(BASE)
    r['nse_txn_pct']=100*_env('CASH_NSE_TRANSACTION_RATE',.0000307,.01)
    r['bse_txn_pct']=100*_env('CASH_BSE_TRANSACTION_RATE',.0000375,.01)
    r['intraday_brokerage_pct']=100*_env('CASH_INTRADAY_BROKERAGE_RATE',.0003,.01)
    r['delivery_dp_charge_inr']=_env('CASH_DELIVERY_SELL_DP_CHARGE',15.34,100)
    return r

def _money(x):return round(float(x)+1e-9,2)

def calculate_leg(side,qty,price,product='INTRADAY',exchange='NSE',rates=None):
    side=str(side).upper();product=str(product).upper();exchange=str(exchange).upper()
    if side not in ('BUY','SELL') or product not in ('INTRADAY','MIS','DELIVERY','CNC') or exchange not in ('NSE','BSE'):
        raise ValueError('Only NSE/BSE cash-equity delivery and intraday supported')
    if type(qty) is not int or qty<1 or isinstance(price,bool):raise ValueError('Invalid cash-equity quantity or price')
    try: px=float(price)
    except (ValueError,TypeError,OverflowError):raise ValueError('Invalid cash-equity price') from None
    if not math.isfinite(px) or not 0<px<100_000_000:raise ValueError('Invalid cash-equity price')
    r=dict(default_rates() if rates is None else rates)
    if set(r)!=set(BASE):raise ValueError('Unknown or missing rate fields')
    for k,v in r.items():
        if isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) or not 0<=v<= (100 if 'pct' in k else 1e6):
            raise ValueError('Invalid schedule rate '+k)
    delivery=product in ('DELIVERY','CNC');turnover=qty*px
    broker=r['delivery_brokerage_flat_inr'] if delivery else min(r['intraday_brokerage_cap_inr'],turnover*r['intraday_brokerage_pct']/100)
    txn=turnover*r[f'{exchange.lower()}_txn_pct']/100
    sebi=turnover*r['sebi_pct']/100
    stt=turnover*(r[f'delivery_stt_{side.lower()}_pct'] if delivery else (r['intraday_stt_sell_pct'] if side=='SELL' else 0))/100
    stamp=turnover*(r['delivery_stamp_buy_pct'] if delivery else r['intraday_stamp_buy_pct'])/100 if side=='BUY' else 0
    gst=(broker+txn+sebi)*r['gst_pct']/100
    dp=r['delivery_dp_charge_inr'] if delivery and side=='SELL' else 0
    components={k:_money(v) for k,v in {'brokerage':broker,'stt':stt,'exchange':txn,'sebi':sebi,'stamp':stamp,'gst':gst,'dp':dp}.items()}
    identity=hashlib.sha256(json.dumps({'from':EFFECTIVE_FROM,'rates':r},sort_keys=True).encode()).hexdigest()[:16]
    return {'total':_money(sum(components.values())),'components':components,'turnover':_money(turnover),
            'side':side,'exchange':exchange,'product':'DELIVERY' if delivery else 'INTRADAY',
            'model':'PUBLIC_SCHEDULE_ESTIMATE_NOT_BROKER_CONTRACT_NOTE',
            'source':'SHARED_CASH_FEE_ESTIMATE_NOT_CONTRACT_NOTE','schedule_effective_from':EFFECTIVE_FROM,
            'schedule_id':'CASH_ESTIMATE_'+identity,'rates':r,
            'contract_note_reconciled':False,
            'schedule_status':SCHEDULE_STATUS}
