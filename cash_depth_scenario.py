"""Cash NSE equity L1 visible-quantity hypothetical fill model.
Inputs are supplied observations, not authenticated exchange depth. Never
submits/marks an order; requires external tick/depth entitlement to deploy.
"""
from __future__ import annotations
import math


def estimate(*, side:str, quantity:int, limit_price:float, bid_price:float,
             ask_price:float, bid_size:int, ask_size:int, max_spread_bps:float=100.0)->dict:
    if str(side).upper() not in ('BUY','SELL'):
        raise ValueError('Only cash BUY and sell-held SELL supported')
    if type(quantity) is not int or not 1<=quantity<=1_000_000:
        raise ValueError('Positive integer quantity required')
    if any(type(q) is not int or q<0 or q>10_000_000 for q in (bid_size,ask_size)):
        raise ValueError('Displayed size must be a nonnegative integer')
    vals=(limit_price,bid_price,ask_price,max_spread_bps)
    if any(type(v) not in (float,int) or not math.isfinite(v) for v in vals):
        raise ValueError('Missing/nonfinite quote parameter')
    if not (0<bid_price<ask_price<10_000_000 and 0<limit_price<10_000_000 and 0<max_spread_bps<=10000):
        raise ValueError('Invalid bid/ask spread, limit or spread cap')
    spread=10000*(ask_price-bid_price)/((ask_price+bid_price)/2)
    side=str(side).upper()
    quote_px=ask_price if side=='BUY' else bid_price
    visible=ask_size if side=='BUY' else bid_size
    crossed=ask_price<=limit_price if side=='BUY' else bid_price>=limit_price
    allowed=spread<=max_spread_bps and crossed
    hypothetical=min(quantity,visible) if allowed else 0
    return {'status':'L1_RESEARCH_SCENARIO','side':side,'requested_qty':quantity,
            'visible_qty':visible,'hypothetical_available_qty':hypothetical,
            'unfilled_qty':quantity-hypothetical,'visible_top_of_book_price':quote_px,
            'spread_bps':round(spread,5),'limit_crossed':crossed,'spread_within_gate':spread<=max_spread_bps,
            'partial_fill_scenario':bool(0<hypothetical<quantity),
            'provenance':'USER_SUPPLIED_UNAUTHENTICATED_L1',
            'fills_inserted':0,'broker_orders_sent':0,'paper_fill_authorized':False,
            'warning':'Displayed L1 size is not guaranteed executable: latency, queue, hidden liquidity, cancellations, VWAP and impact unmodeled. Does NOT change paper OMS.'}
