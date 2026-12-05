"""Independent, evidence-gated metal-value-chain sensitivity overlay.

Metal futures are USD benchmarks, not MCX INR prices or verified issuer earnings.
No unavailable metal is silently assigned a zero shock. Overlay never changes
core macro confidence, market trade signals, cash paper fills or risk limits.
All numerical sensitivities are bounded illustrative assumptions, not betas.
"""
from __future__ import annotations
import math

METALS = {
    'gold':       {'ticker':'GC=F','unit':'USD/troy_oz','field':'gold_usd_oz','shock_scale_pct':7.0,'label':'COMEX gold futures'},
    'silver':     {'ticker':'SI=F','unit':'USD/troy_oz','field':'silver_usd_oz','shock_scale_pct':12.0,'label':'COMEX silver futures'},
    'copper':     {'ticker':'HG=F','unit':'USD/lb','field':'copper_usd_lb','shock_scale_pct':10.0,'label':'COMEX copper futures'},
    'aluminium':  {'ticker':'ALI=F','unit':'USD/metric_ton','field':'aluminium_usd_t','shock_scale_pct':9.0,'label':'COMEX aluminium futures'},
    'steel_hrc':  {'ticker':'HRC=F','unit':'USD/short_ton','field':'steel_hrc_usd_short_ton','shock_scale_pct':12.0,'label':'US Midwest HRC steel futures (regional proxy, not Indian steel)'},
}

# Dimensionless directional exposures to an increase in the USD metal benchmark.
# These are provisional causal scenarios, NOT a fitted statistical factor model.
VALUE_CHAINS = {
    'Jewellery retailers': ({'gold':-.65,'silver':-.20}, 'Affordability, inventory hedging and pass-through are issuer-dependent'),
    'Gold-backed lenders': ({'gold':+.22}, 'Collateral value can improve; demand, regulation and loan-to-value limits matter'),
    'Silver-consuming solar manufacturers': ({'silver':-.85}, 'Silver paste input costs and substitution/contract hedges determine earnings'),
    'Electronics / EMS manufacturers': ({'silver':-.25,'copper':-.40,'aluminium':-.20}, 'Conductors and electronics input costs; customer pass-through may offset'),
    'Copper producers': ({'copper':+.85}, 'Metal sales realization improves if volumes and treatment charges hold'),
    'Wires, cables and transformers': ({'copper':-.70,'aluminium':-.25}, 'Copper/aluminium input-price pressure unless contracts fully pass through'),
    'Aluminium producers': ({'aluminium':+.85}, 'Primary aluminium price realization; power/alumina costs remain material'),
    'Automobile and EV OEMs': ({'aluminium':-.45,'steel_hrc':-.42,'copper':-.25}, 'Metal-intensive bill of materials; discounts and hedging matter'),
    'Steel mills': ({'steel_hrc':+.70}, 'US HRC is a foreign regional reference, not direct Indian steel net realization'),
    'Steel downstream fabricators': ({'steel_hrc':-.72,'copper':-.16}, 'Input cost and order pass-through conditions determine margins'),
    'Infrastructure and EPC contractors': ({'steel_hrc':-.40,'copper':-.38,'aluminium':-.22}, 'Contract escalation clauses and fixed-price order books matter'),
    'Metal and mining diversified': ({'copper':+.30,'aluminium':+.30,'steel_hrc':+.22}, 'Company-specific metal mix must be confirmed before decision use'),
}

# Explicit symbols are examples of economic activity, not verified current universe,
# issuer metal revenue mix, live holdings, or investable recommendations.
SYMBOL_VALUE_CHAINS = {
    'TITAN':'Jewellery retailers','KALYANKJIL':'Jewellery retailers','SENCO':'Jewellery retailers',
    'MUTHOOTFIN':'Gold-backed lenders','MANAPPURAM':'Gold-backed lenders',
    'PREMIERENE':'Silver-consuming solar manufacturers','WAAREEENER':'Silver-consuming solar manufacturers',
    'DIXON':'Electronics / EMS manufacturers','KAYNES':'Electronics / EMS manufacturers',
    'HINDCOPPER':'Copper producers', 'POLYCAB':'Wires, cables and transformers',
    'KEI':'Wires, cables and transformers','RRKABEL':'Wires, cables and transformers',
    'HINDALCO':'Aluminium producers','NATIONALUM':'Aluminium producers',
    'MARUTI':'Automobile and EV OEMs','M&M':'Automobile and EV OEMs','TATAMOTORS':'Automobile and EV OEMs',
    'TATASTEEL':'Steel mills','JSWSTEEL':'Steel mills','SAIL':'Steel mills','JINDALSTEL':'Steel mills',
    'APLAPOLLO':'Steel downstream fabricators','KIRLOSBROS':'Steel downstream fabricators',
    'LT':'Infrastructure and EPC contractors','KALPATPOWR':'Infrastructure and EPC contractors',
    'VEDL':'Metal and mining diversified',
}

METAL_SCENARIO_OVERRIDES = {
    'gold_rally': {'gold_chg_pct':+9.0},
    'silver_surge': {'silver_chg_pct':+18.0},
    'industrial_metals_boom': {'copper_chg_pct':+12.0,'aluminium_chg_pct':+10.0,'steel_hrc_chg_pct':+10.0},
    'metals_correction': {'gold_chg_pct':-7.0,'silver_chg_pct':-14.0,'copper_chg_pct':-11.0,'aluminium_chg_pct':-9.0,'steel_hrc_chg_pct':-10.0},
}


def _number(v):
    try:
        value=float(v)
        return value if math.isfinite(value) else None
    except (ValueError,TypeError,OverflowError):
        return None


def build_metal_impact(state=None, scenario='live', overrides=None, stocks_rows=None):
    """Return separately bounded source-qualified metal effects; never a trade signal."""
    state=state or {}
    overrides={**METAL_SCENARIO_OVERRIDES.get(scenario,{}), **(overrides or {})}
    is_observed=scenario=='live'
    quality=state.get('factor_quality') or {}
    observed=set(state.get('qualified_metals') or [])
    factors={}; shocks={}
    for key, spec in METALS.items():
        q=quality.get(key) or {}
        pct_field=f'{key}_chg_5d_pct'
        pct=_number(state.get(pct_field)) if (is_observed and key in observed) else (
            _number(overrides.get(f'{key}_chg_pct')) if not is_observed else None)
        price=_number(state.get(spec['field'])) if (is_observed and key in observed) else None
        shocks[key]=None if pct is None else max(-2.0,min(2.0,pct/spec['shock_scale_pct']))
        factors[key]={
            'ticker':spec['ticker'],'unit':spec['unit'],'label':spec['label'],
            'price':price,'change_1d_pct':_number(state.get(f'{key}_chg_1d_pct')) if price is not None else None,
            'change_5d_pct':pct,'change_20d_pct':_number(state.get(f'{key}_chg_20d_pct')) if price is not None else None,
            'change_60d_pct':_number(state.get(f'{key}_chg_60d_pct')) if price is not None else None,
            'asof':q.get('asof') if price is not None else None,
            'source':q.get('source') if price is not None else None,
            'status':q.get('status','NOT_FETCHED') if is_observed else ('ASSUMED_SCENARIO' if pct is not None else 'NOT_MODELED'),
            'verified_change':bool(is_observed and key in observed),
        }
    scored=[]
    for role,(weights,mechanism) in VALUE_CHAINS.items():
        channels={}
        for metal,weight in weights.items():
            shock=shocks[metal]
            channels[metal]=round(weight*shock*2.4,2) if shock is not None else None
        available=[v for v in channels.values() if v is not None]
        score=round(max(-4.0,min(4.0,sum(available))),2) if available else None
        scored.append({'role':role,'channels':channels,'impact_points':score,'assumed_exposures':weights,
            'mechanism':mechanism,'coverage':f'{len(available)}/{len(weights)}',
            'status':'SCENARIO_ONLY' if not is_observed else ('PARTIAL_OBSERVED' if len(available)<len(weights) and available else 'OBSERVED' if available else 'UNAVAILABLE'),
            'actionable':False})
    by_role={row['role']:row for row in scored}
    symbols=[]
    if stocks_rows:
        for stock in stocks_rows:
            sym=str(stock.get('symbol') or stock.get('key') or '').upper()
            if sym in SYMBOL_VALUE_CHAINS:
                symbols.append(sym)
    else:
        symbols=list(SYMBOL_VALUE_CHAINS)
    stock_rows=[{'symbol':sym,**by_role[SYMBOL_VALUE_CHAINS[sym]]} for sym in list(dict.fromkeys(symbols))[:50]]
    count=sum(f['verified_change'] for f in factors.values())
    return {'mode':'OBSERVED_DATED' if is_observed else 'HYPOTHETICAL_NOT_LIVE',
        'metal_coverage':f'{count}/{len(METALS)}' if is_observed else f'{sum(v is not None for v in shocks.values())}/{len(METALS)} SCENARIO',
        'factors':factors,'value_chains':scored,'stock_examples':stock_rows,
        'benchmark_warning':'USD international futures/US Midwest HRC only; not MCX INR contracts or Indian steel prices. USD/INR modeled separately; no duplicate FX uplift.',
        'evidence_warning':'Illustrative structural exposures, not fitted betas, earnings forecasts, trading probabilities or order authorization.',
        'core_macro_independent':True,'can_trigger_trade':False}
