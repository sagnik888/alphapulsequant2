"""Non-executable domestic commodity value-chain research, built ONLY on hardened v7.2.27 snapshot.

Never mixes MCX INR contract changes with the six international Macro channels.
FX-converted comparisons are *not* landed import parity, basis arb or trade signals.
"""
from __future__ import annotations
from .mcx_india import MCX_CONTRACTS
from datetime import date

EXPOSURES={
 'Bullion retailers':({'gold':-.68,'silver':-.22},'Higher raw material prices can constrain jewellery demand; hedging matters.'),
 'Gold loan lenders':({'gold':.78},'Rising collateral marks may change collateral value, subject to lending rules.'),
 'Non-ferrous producers':({'aluminium':.82,'copper':.76},'Margins depend on spreads, supply terms and input hedges.'),
 'Cables and transformer manufacturers':({'copper':-.72,'aluminium':-.32},'Higher conductor cost can increase working capital and pressure fixed-price orders.'),
 'Oil-consuming industries':({'crude_oil':-.84},'Domestic oil-sensitive input prices may affect margins with a lag.'),
 'City gas and fertilizer':({'natural_gas':-.8},'Gas costs depend on contracts and regulated price formulas.'),
 'Steel producers':({'steel_rebar':.76},'Steel input/output spreads and relevant contract units must be verified.'),
 'Infrastructure EPC':({'steel_rebar':-.58,'copper':-.3,'aluminium':-.2},'Fixed-price execution is exposed to material cost inflation.'),
}
SCENARIOS={
 'live':{},
 'oil_spike':{'crude_oil':8,'natural_gas':5},
 'metals_rally':{'copper':7,'aluminium':5,'steel_rebar':7},
 'precious_spike':{'gold':6,'silver':9},
 'commodity_correction':{'gold':-5,'silver':-8,'copper':-7,'aluminium':-5,'crude_oil':-8,'natural_gas':-9,'steel_rebar':-6}
}
# Crude oil / natural gas / rebar / steel HRC must not be compared to unrelated global contracts.
# The remaining conversions are *unit conversion only*; quality, contract expiry,
# duties, shipping and exchange calendars remain unverified.
CONVERTIBLE={
 'gold':('gold_usd_oz',10/31.1034768,'USD/troy_oz'),
 'silver':('silver_usd_oz',1000/31.1034768,'USD/troy_oz'),
 'copper':('copper_usd_lb',2.20462262185,'USD/lb'),
 'aluminium':('aluminium_usd_t',.001,'USD/metric_ton'),
}

def _num(value):
 try:
  import math
  v=float(value)
  return v if math.isfinite(v) else None
 except (ValueError,TypeError,OverflowError):return None


def research(snapshot:dict, macro:dict|None=None, scenario:str='live')->dict:
 if scenario not in SCENARIOS:raise ValueError('Unknown MCX scenario')
 macro=macro or {}; domestic=(snapshot or {}).get('commodities') or {}
 observed=scenario=='live'; inputs=macro.get('inputs') or {}
 synced=bool(macro.get('source_sync_status')=='SYNCHRONIZED_DATED_OBSERVATIONS' and macro.get('market_data_verified'))
 overrides=SCENARIOS[scenario]
 changes={}
 for key in MCX_CONTRACTS:
  row=domestic.get(key) or {}
  changes[key]=(_num(row.get('change_1d_pct')) if row.get('qualifies_for_dated_coverage')
                else None) if observed else overrides.get(key)
 roles=[]
 for title,(weights,rationale) in EXPOSURES.items():
  impacts=[weight*changes[key]/8 for key,weight in weights.items() if changes.get(key) is not None]
  roles.append({'role':title,'coverage':f'{len(impacts)}/{len(weights)}',
                'sensitivity_points':round(sum(impacts),3) if impacts else None,
                'mode':'OBSERVED_NON_ACTIONABLE' if observed else 'HYPOTHETICAL_NON_ACTIONABLE',
                'description':rationale,'weights':weights})
 fx=_num(inputs.get('usdinr')) if synced else None
 converted=[]
 # The API does not expose fully qualified prices for all international metals.
 # Do not invent or substitute from heuristic score/impact fields.
 metal_raw=(macro.get('metal_impact') or {}).get('factors') or {}
 metal_factor_quality=(macro.get('factor_quality') or {})
 fx_asof=(metal_factor_quality.get('usdinr') or {}).get('asof')
 def comparable_days(*str_dates):
  try:
   ds=[date.fromisoformat(str(x)[:10]) for x in str_dates]
   return (max(ds)-min(ds)).days <= 3
  except (ValueError,TypeError):return False
 for key in MCX_CONTRACTS:
  row=domestic.get(key) or {}; spec=CONVERTIBLE.get(key)
  record={'commodity':key,'mcx_inr':row.get('price') if row.get('qualifies_for_dated_coverage') else None,
          'mcx_unit':row.get('quote_unit'), 'asof':row.get('asof'),'expiry':row.get('expiry'),
          'fx_converted_reference_inr':None,'fx_converted_deviation_pct':None,
          'reference_type':'NOT_CALCULABLE', 'actionable':False,
          'reason':'A dated, comparable international contract and MCX contract tenor cannot be established from the current API.'}
  if spec:
   metal_key,scale,foreign_unit=spec
   # The only accepted international quote is explicitly named in a verified inputs object;
   # plain metal impact scores or unrelated currency series cannot be substituted.
   foreign=metal_raw.get(key) or {}
   spot=_num(foreign.get('price')) if synced and foreign.get('verified_change') else None
   metal_asof=foreign.get('asof')
   expected_unit=foreign_unit
   local=_num(record['mcx_inr'])
   has_dates=comparable_days(row.get('asof'),fx_asof,metal_asof)
   if local and spot and fx and local>0 and spot>0 and fx>0 and foreign.get('unit')==expected_unit and has_dates:
    ref=spot*fx*scale
    record.update({'fx_converted_reference_inr':round(ref,2),
                   'fx_converted_deviation_pct':round(100*(local/ref-1),2),
                   'reference_type':'INDICATIVE_FX_CONVERTED_REFERENCE_NOT_LANDED_IMPORT_PARITY',
                   'reason':'No matched contract expiry/grade/delivery/location, duty, freight, GST or transaction costs; comparison is only an FX-adjusted reference.',
                   'international_unit':foreign_unit,
                   'asof_spread_days':(max(date.fromisoformat(str(z)[:10]) for z in (row.get('asof'),fx_asof,metal_asof)) - min(date.fromisoformat(str(z)[:10]) for z in (row.get('asof'),fx_asof,metal_asof))).days})
  converted.append(record)
 return {'scenario':scenario,'mode':'OBSERVED_DATED_EOD_NON_ACTIONABLE' if observed else 'HYPOTHETICAL_NON_ACTIONABLE',
         'macro_source_sync_status':macro.get('source_sync_status','INCOMPLETE_FACTORS'),
         'mcx_dated_coverage':snapshot.get('dated_coverage','0/7'),
         'value_chains':roles,'fx_converted_references':converted,
         'can_trigger_trade':False, 'currency_separation':True,
         'warnings':['MCX EOD contract observations are not live tick prices.',
                     'Operator MCX-formatted CSV is not independently proven exchange-origin.',
                     'Scores are sensitivities only and never calibrated win probabilities.',
                     'FX-converted prices are not landed import parity or executable spread.']}
