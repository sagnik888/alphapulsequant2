"""Canonical NSE cash-delivery cost adapter plus liquidity-scaled slippage.

Paper OMS and research scenarios own statutory-cost calculation in
``cash_fee_schedule``.  This adapter keeps the legacy backtest interface while
using that same effective-dated schedule.  It never represents a broker
contract note.
"""
from dataclasses import dataclass

import cash_fee_schedule as cash_fees


@dataclass
class CostModel:
    # Defaults match paper OMS delivery assumptions.  A caller may set a
    # delivery brokerage scenario, but it remains an explicit estimate.
    brokerage_flat: float = 0.0
    brokerage_pct_cap: float = 0.0003   # ...or 0.03% of value, whichever is lower
    stt: float = 0.001                  # 0.1% on both buy and sell (delivery)
    exch_txn: float = 0.0000307         # NSE transaction + IPFT estimate, effective 2026-04-01
    sebi: float = 0.000001              # Rs10 per crore
    stamp_buy: float = 0.00015          # 0.015% on buy
    gst: float = 0.18                   # on brokerage + exchange + SEBI
    dp_sell: float = 15.34              # depository charge per scrip on sell (approx incl. GST)
    slip_base_bps: float = 5.0          # adverse fill vs trigger/stop, basis points
    slip_impact_bps_per_pct_adv: float = 10.0   # extra bps per 1% of median daily turnover you trade
    slip_cap_bps: float = 60.0

    def fees(self, value, side):
        """Return one delivery-leg estimate from paper OMS canonical schedule.

        ``brokerage_flat`` retains legacy scenario support.  Default is zero,
        identical to the paper cash-delivery model.  All statutory components,
        GST rounding and effective-dated NSE rate ownership stay in one module.
        """
        try:
            turnover = float(value)
        except (TypeError, ValueError) as exc:
            raise ValueError("Trade value must be numeric") from exc
        if turnover <= 0:
            return 0.0
        rates = cash_fees.default_rates()
        rates.update({
            "delivery_stt_buy_pct": self.stt * 100.0,
            "delivery_stt_sell_pct": self.stt * 100.0,
            "delivery_stamp_buy_pct": self.stamp_buy * 100.0,
            "nse_txn_pct": self.exch_txn * 100.0,
            "sebi_pct": self.sebi * 100.0,
            "gst_pct": self.gst * 100.0,
            "delivery_dp_charge_inr": self.dp_sell,
            "delivery_brokerage_flat_inr": (
                min(self.brokerage_flat, self.brokerage_pct_cap * turnover)
                if self.brokerage_flat else 0.0
            ),
        })
        return cash_fees.calculate_leg(
            str(side).upper(), 1, turnover, product="DELIVERY", exchange="NSE", rates=rates
        )["total"]

    def slip_bps(self, value, turnover_cr):
        adv = max(turnover_cr, 0.05) * 1e7
        return min(self.slip_cap_bps, self.slip_base_bps + self.slip_impact_bps_per_pct_adv * 100.0 * value / adv)

    def round_trip_pct(self, value=100_000, turnover_cr=20.0):
        """Typical all-in round-trip cost as % of value (for the dashboard footnote)."""
        f = self.fees(value, "buy") + self.fees(value, "sell")
        return 100 * f / value + 2 * self.slip_bps(value, turnover_cr) / 100
