"""Source-tagged annual CSV financial-statement research; no synthetic fundamentals.

Scores are *filters*, not probabilities, forecasts, broker trading advice or buy signals.
Each FY record must come from a user-supplied, identified source; immutable audit
records are appended by API in the same SQLite transaction as the import.
"""
from __future__ import annotations
import csv
import io
import math
from datetime import date
from statistics import median

REQUIRED=('symbol','fiscal_year','source','asof','revenue_cr','pat_cr','eps')
OPTIONAL=('roce_pct','roe_pct','debt_equity','fcf_cr','pe','promoter_pct','marketcap_cr')
MAX_ROWS=30_000

def _value(raw, name, allow_none=False):
    val=str(raw.get(name,'') or '').strip()
    if not val and allow_none:return None
    try: num=float(val)
    except (ValueError,TypeError) as exc:raise ValueError(f'Invalid {name}: {val!r}') from exc
    if not math.isfinite(num) or abs(num)>1e12:raise ValueError(f'Non-finite/out-of-bounds {name}')
    return num

def parse_csv(data: bytes, allowed_symbols: set[str]):
    if len(data)>6_000_000:raise ValueError('CSV is larger than 6MB')
    try: decoded=data.decode('utf-8-sig')
    except UnicodeDecodeError as exc: raise ValueError('CSV must be UTF-8') from exc
    rdr=csv.DictReader(io.StringIO(decoded))
    if not rdr.fieldnames or any(x not in rdr.fieldnames for x in REQUIRED):
        raise ValueError('Required columns: '+', '.join(REQUIRED))
    seen=set(); parsed=[]
    for i,row in enumerate(rdr,2):
        if i>MAX_ROWS+1:raise ValueError('Too many CSV records')
        symbol=str(row.get('symbol') or '').strip().upper()
        if symbol not in allowed_symbols:raise ValueError(f'Line {i}: instrument {symbol!r} not in mapped reference universe')
        source=str(row.get('source') or '').strip()
        if len(source)<5 or len(source)>220 or source.lower() in ('unknown','demo','synthetic','test','sample','n/a'):
            raise ValueError(f'Line {i}: explicit identifiable source is mandatory')
        fiscal=int(str(row.get('fiscal_year','') or '0'))
        if fiscal<2000 or fiscal>date.today().year+1:raise ValueError(f'Line {i}: invalid fiscal year')
        asof=date.fromisoformat(str(row.get('asof','')).strip())
        if asof>date.today():raise ValueError(f'Line {i}: future asof date')
        if fiscal>asof.year:raise ValueError(f'Line {i}: future fiscal year relative to reported asof')
        unique=(symbol,fiscal)
        if unique in seen: raise ValueError(f'Line {i}: duplicate symbol/fiscal_year')
        seen.add(unique)
        measures=[_value(row,x) for x in ('revenue_cr','pat_cr','eps')]
        if measures[0]<=0:raise ValueError(f'Line {i}: nonpositive revenue')
        others=[_value(row,x,True) for x in OPTIONAL]
        if others[2] is not None and others[2]<0:raise ValueError(f'Line {i}: negative debt_equity')
        if others[5] is not None and not 0<=others[5]<=100:raise ValueError(f'Line {i}: promoter_pct out of range')
        parsed.append((symbol,fiscal,source,asof.isoformat(),*measures,*others))
    if not parsed:raise ValueError('No rows to import')
    return parsed


def _cagr(first,latest,years):
    if first is None or latest is None or first<=0 or latest<=0 or years<2:return None
    return round(((latest/first)**(1/years)-1)*100,3)


def screen(conn, min_years=3, max_debt=1.0, min_roce=15.0, asof=None):
    if not 3<=min_years<=10:raise ValueError('min_years must be 3-10')
    if not 0<=max_debt<=10 or not 0<=min_roce<=100:raise ValueError('Invalid filter bounds')
    selected_columns=('symbol','fiscal_year','source','asof','revenue_cr','pat_cr','eps','roce_pct',
                      'roe_pct','debt_equity','fcf_cr','pe','promoter_pct','marketcap_cr')
    quarantined=[]
    if asof:
        # Explicit historical as-of MUST read immutable revisions; the original
        # latest-year `fundamentals` table overwrites amendments. Date-only
        # sources are never eligible at same-day close in a PIT research query.
        date.fromisoformat(asof)
        conn.row_factory = __import__('sqlite3').Row
        revisions=[dict(r) for r in conn.execute('SELECT symbol,fiscal_year,source,asof, '
          'revenue_cr,pat_cr,eps,roce_pct,roe_pct,debt_equity,fcf_cr,pe,promoter_pct, '
          'marketcap_cr,revision_hash FROM equity_fundamental_versions '
          'WHERE asof<? ORDER BY symbol,fiscal_year,asof DESC,imported_utc DESC',(asof,))]
        best={};ambiguous=set()
        for rev in revisions:
            key=(rev['symbol'],int(rev['fiscal_year']))
            previous=best.get(key)
            if previous is None:
                best[key]=rev
            elif previous['asof']==rev['asof'] and previous['revision_hash']!=rev['revision_hash']:
                ambiguous.add(key)
        bad_symbols={key[0] for key in ambiguous}
        quarantined=sorted(bad_symbols)
        rows=[tuple(row[name] for name in selected_columns) for key,row in best.items()
              if key[0] not in bad_symbols]
        rows.sort(key=lambda r:(r[0],r[1]))
    else:
        rows=conn.execute('SELECT '+','.join(selected_columns)+' FROM fundamentals ORDER BY symbol,fiscal_year').fetchall()
    bysym={}
    for r in rows:
        bysym.setdefault(r[0],[]).append(dict(zip(selected_columns,r)))
    result=[]; insufficient=0
    for sym,records in bysym.items():
        recs=records[-max(min_years, 4):]  # retain at least four annual observations for 3-year CAGR
        if len(recs)<min_years or (recs[-1]['fiscal_year']-recs[0]['fiscal_year'])<2 or \
                any(b['fiscal_year']-a['fiscal_year']!=1 for a,b in zip(recs,recs[1:])):
            insufficient+=1; continue
        start,end=recs[0],recs[-1]
        span=end['fiscal_year']-start['fiscal_year']
        rev=_cagr(start['revenue_cr'],end['revenue_cr'],span)
        pat=_cagr(start['pat_cr'],end['pat_cr'],span)
        eps=_cagr(start['eps'],end['eps'],span)
        roce_list=[x['roce_pct'] for x in recs if x['roce_pct'] is not None]
        roe_list=[x['roe_pct'] for x in recs if x['roe_pct'] is not None]
        fcf_list=[x['fcf_cr'] for x in recs if x['fcf_cr'] is not None]
        debt=end['debt_equity']
        roce=round(median(roce_list),2) if len(roce_list)>=min_years else None
        roe=round(median(roe_list),2) if len(roe_list)>=min_years else None
        # FCF/PAT is meaningful only for a fully aligned fiscal-year window
        # and strictly positive aggregate PAT (not a denominator assembled
        # from a different subset of years).
        fcf_conv=(round(sum(x['fcf_cr'] for x in recs)/sum(x['pat_cr'] for x in recs)*100,2)
                  if all(x['fcf_cr'] is not None and x['pat_cr'] is not None for x in recs)
                     and sum(x['pat_cr'] for x in recs)>0 else None)
        # Absent data is not considered as passing the quality filters.
        filters={
            'revenue_cagr': rev is not None and rev>=12,
            'pat_cagr': pat is not None and pat>=12,
            'eps_cagr': eps is not None and eps>=10,
            'roce': roce is not None and roce>=min_roce,
            'leverage': debt is not None and debt<=max_debt,
            'free_cash_flow': len(fcf_list)>=min_years and sum(1 for x in fcf_list if x>0)>=min_years-1,
            'valuation':end['pe'] is not None and 0<end['pe']<=35,
            'shareholding': end['promoter_pct'] is not None and end['promoter_pct']>=30,
        }
        measured=sum(bool(f) for f in filters.values())
        result.append({
            'symbol':sym,'fiscal_year_latest':end['fiscal_year'],'asof':end['asof'],
            'source':end['source'], 'years':len(recs),
            'revenue_cagr_pct':rev,'pat_cagr_pct':pat,'eps_cagr_pct':eps,
            'roce_median_pct':roce,'roe_median_pct':roe,'fcf_conversion_pct':fcf_conv,'debt_equity':debt,'fcf_positive_years':sum(x>0 for x in fcf_list),
            'pe':end['pe'],'promoter_pct':end['promoter_pct'],'marketcap_cr':end['marketcap_cr'],
            'quality_score_0_100':int(measured*100/len(filters)),
            'passes_all_filters':all(filters.values()),'filters':filters,
            'caveat':'Screening only; no calibrated return prediction. Annual statements must be independently verified.'
        })
    result.sort(key=lambda r:(-r['quality_score_0_100'], -(r['revenue_cagr_pct'] if r['revenue_cagr_pct'] is not None else -1e6),r['symbol']))
    return {'ok':True,'screening':'RULE_BASED_NOT_PREDICTIVE','stocks_scored':len(result),
            'stocks_insufficient_years':insufficient,'total_symbols_imported':len(bysym),
            'rows':result[:500],
            'asof_exclusive':asof if asof else None,
            'version_conflicts_quarantined':quarantined,
            'provenance_class':'USER_DECLARED_DATE_VERSIONED_NOT_EXCHANGE_VERIFIED' if asof else 'LATEST_MUTABLE_FUNDAMENTALS_RESEARCH_ONLY'}
