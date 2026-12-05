"""Evidence-labeled cash stock shortlist over authorized Screener CSV snapshot exports.

Never treats user-exported snapshots as point-in-time exchange filings or current
quotes, and never authorizes an order. Separate from the multi-year financial
track and from market execution eligibility.
"""
from __future__ import annotations
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo
import json
import math
import sqlite3

STYLES=('quality','early_growth','value')
METRICS=('market_cap_cr','pe','roe_pct','roce_pct','debt_equity','sales_growth_3y_pct',
         'profit_growth_3y_pct','promoter_holding_pct','dividend_yield_pct')


def _usable(x):
    try:
        if x is None or isinstance(x,bool):return None
        f=float(x)
        return f if math.isfinite(f) else None
    except (ValueError,TypeError):return None


def screen(conn:sqlite3.Connection,*,asof:str,style:str='quality',min_roce:float|None=None,
           max_debt:float|None=None,min_sales_growth:float|None=None,max_pe:float|None=None,
           min_mcap:float|None=None,limit:int=100)->dict:
    dt=date.fromisoformat(asof)
    if dt>datetime.now(ZoneInfo('Asia/Kolkata')).date():raise ValueError('Snapshot date cannot be in the future')
    if style not in STYLES: raise ValueError('Snapshot style must be quality, early_growth, value')
    if not 1<=limit<=300:raise ValueError('Limit must be 1..300')
    thresholds={'min_roce':min_roce,'max_debt':max_debt,'min_sales_growth':min_sales_growth,
                'max_pe':max_pe,'min_mcap':min_mcap}
    for k,v in thresholds.items():
        if v is not None and (not math.isfinite(float(v)) or abs(float(v))>1_000_000_000):
            raise ValueError('Invalid numeric screening threshold: '+k)
    # No import table: empty result, not an invented sample.
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE name='screener_export_snapshots'").fetchone():
        rows=[]
    else:
        conn.row_factory=sqlite3.Row
        rows=[dict(r) for r in conn.execute('''SELECT symbol,asof_date,imported_utc,revision_hash,source_name,
          metrics_json FROM screener_export_snapshots WHERE asof_date <= ? ORDER BY
          symbol,asof_date DESC, imported_utc DESC, revision_hash''',(asof,))]
    groups=defaultdict(list)
    for r in rows: groups[r['symbol']].append(r)
    screened=[];quarantined=[];reason=Counter()
    for symbol,revisions in groups.items():
        latest=revisions[0]['asof_date']
        choices=[r for r in revisions if r['asof_date']==latest]
        # If revisions disagree on the same declared date, there is no reliable
        # as-of ordering; quarantine rather than selecting the most convenient.
        if len({r['metrics_json'] for r in choices})>1:
            quarantined.append(symbol);reason['SAME_DATE_CONFLICT']+=1;continue
        r=choices[0]
        try: raw=json.loads(r['metrics_json'])
        except (ValueError,TypeError):reason['BAD_SNAPSHOT_JSON']+=1;continue
        m={k:_usable(raw.get(k)) for k in METRICS}
        failing=[]
        for threshold,field,lower in [('min_roce','roce_pct',True),('max_debt','debt_equity',False),
           ('min_sales_growth','sales_growth_3y_pct',True),('max_pe','pe',False),
           ('min_mcap','market_cap_cr',True)]:
            val=thresholds[threshold]
            if val is None:continue
            actual=m[field]
            if actual is None:failing.append('MISSING_'+field.upper())
            elif (actual<float(val) if lower else actual>float(val)):
                failing.append('FAILED_'+field.upper())
        if failing:
            reason.update(failing);continue
        score_components={}
        if style=='quality':
            rules=[('roce_ge_15','roce_pct',15,25,'>='),('roe_ge_15','roe_pct',15,20,'>='),
                   ('debt_le_0_5','debt_equity',.5,20,'<='),('sales_growth_ge_10','sales_growth_3y_pct',10,20,'>='),
                   ('promoter_ge_35','promoter_holding_pct',35,15,'>=')]
        elif style=='early_growth':
            rules=[('sales_growth_ge_20','sales_growth_3y_pct',20,30,'>='),
                   ('profit_growth_ge_20','profit_growth_3y_pct',20,30,'>='),
                   ('roce_ge_15','roce_pct',15,25,'>='),('debt_le_0_7','debt_equity',.7,15,'<=')]
        else:
            rules=[('pe_between_0_15','pe',15,35,'P/E'),('roce_ge_15','roce_pct',15,25,'>='),
                   ('debt_le_0_5','debt_equity',.5,20,'<='),('dividend_ge_1','dividend_yield_pct',1,20,'>=')]
        for name,field,bar,weight,op in rules:
            v=m[field]
            good=v is not None and ((v>=bar if op=='>=' else v<=bar) if op!='P/E' else 0<v<=bar)
            score_components[name]=weight if good else 0
        missing=[k for k,v in m.items() if v is None]
        score=sum(score_components.values())
        screened.append({'symbol':symbol,'snapshot_date':latest,'imported_at_utc':r['imported_utc'],
           'source_name':r['source_name'],'source_revision_hash':r['revision_hash'],
           'style':style,'heuristic_score_0_100':score,'score_is_probability':False,
           'metrics':m,'missing_metrics':missing,'score_components':score_components,
           'current_quote_verified':False,'eligible_for_live_paper_fill':False,
           'filing_publication_verified':False,'not_a_historical_pit_backtest':True})
    screened.sort(key=lambda x:(-x['heuristic_score_0_100'],len(x['missing_metrics']),x['symbol']))
    return {'ok':True,'style':style,'asof_declared_date':asof,'snapshot_symbols_evaluated':len(groups),
        'screened_candidates':len(screened),'excluded_symbols':len(groups)-len(screened),
        'quarantined_conflicts':sorted(quarantined)[:100], 'excluded_reasons':dict(reason),
        'results':screened[:limit], 'source':'OPERATOR_SCREENER_SNAPSHOT_NOT_EXCHANGE_CERTIFIED',
        'market_prices_or_execution_authorized':False,'calibrated_multibagger_probability':None,
        'warning':'Snapshot-only heuristic research across IMPORTED symbols, not all 3,226 by default. As-of dates are user declared; no historical PIT proof, no trade signal, no liquidity/sector certification, no current prices.'}
