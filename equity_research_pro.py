"""Point-in-time *declared-date* annual research and cash-equity factor tracks.

No claims of verified publication timestamps, calibrated probabilities, DCF
values, future multibagger outcomes or accounting fraud detection. These features
need extra fields not in the existing AlphaPulse annual CSV schema.
"""
from __future__ import annotations
import hashlib
import json
import math
import sqlite3
from datetime import datetime, timezone, date
from collections import defaultdict

KEYS=('symbol','fiscal_year','source','asof','revenue_cr','pat_cr','eps','roce_pct','roe_pct','debt_equity',
      'fcf_cr','pe','promoter_pct','marketcap_cr')


def initialize(conn: sqlite3.Connection) -> None:
    conn.execute('''CREATE TABLE IF NOT EXISTS equity_fundamental_versions (
       revision_hash TEXT PRIMARY KEY, symbol TEXT NOT NULL, fiscal_year INTEGER NOT NULL,
       source TEXT NOT NULL, asof TEXT NOT NULL, imported_utc TEXT NOT NULL,
       revenue_cr REAL NOT NULL,pat_cr REAL NOT NULL,eps REAL NOT NULL,
       roce_pct REAL,roe_pct REAL,debt_equity REAL,fcf_cr REAL,
       pe REAL,promoter_pct REAL,marketcap_cr REAL,
       availability_type TEXT NOT NULL DEFAULT 'USER_DECLARED_ASOF_DATE')''')
    conn.execute('CREATE INDEX IF NOT EXISTS ix_equity_pit ON equity_fundamental_versions(symbol,fiscal_year,asof)')


def store_versions(conn: sqlite3.Connection, rows: list[tuple]) -> dict:
    """Immutable revisions: revised financials cannot erase pre-revision snapshots."""
    initialize(conn)
    count=0
    for row in rows:
        if len(row)!=len(KEYS): raise ValueError('Source CSV annual data has unexpected schema')
        content=dict(zip(KEYS,row))
        fingerprint=hashlib.sha256(json.dumps(content,sort_keys=True,default=str).encode()).hexdigest()
        when=datetime.now(timezone.utc).isoformat()
        cursor=conn.execute('''INSERT OR IGNORE INTO equity_fundamental_versions
          (revision_hash,symbol,fiscal_year,source,asof,imported_utc,revenue_cr,pat_cr,eps,roce_pct,
           roe_pct,debt_equity,fcf_cr,pe,promoter_pct,marketcap_cr) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
           (fingerprint,row[0],row[1],row[2],row[3],when,*row[4:]))
        count+=cursor.rowcount
    return {'revisions_new':count,'revisions_supplied':len(rows)}


def history(conn: sqlite3.Connection, symbol: str) -> list[dict]:
    conn.row_factory=sqlite3.Row
    return [dict(r) for r in conn.execute('''SELECT symbol,fiscal_year,source,asof,imported_utc,
      revenue_cr,pat_cr,eps,roce_pct,roe_pct,debt_equity,fcf_cr,pe,promoter_pct,
      marketcap_cr,revision_hash FROM equity_fundamental_versions
      WHERE symbol=? ORDER BY fiscal_year,asof,imported_utc''',(symbol.upper(),))]


def _cagr(a:float,b:float,periods:int):
    return round((pow(b/a,1/periods)-1)*100,2) if periods>=2 and a>0 and b>0 else None


def rank(conn: sqlite3.Connection, asof: str, track: str='quality', limit: int=50) -> dict:
    """Multi-horizon factor ranks: never return an estimated win probability.

    `asof` is USER-DECLARED DATE, NOT verified exchange broadcast time.
    In a real PIT backtest, the earliest actionable date must be at least the
    next trading session after data disclosure.
    """
    date.fromisoformat(asof)
    track=track.lower().strip()
    if track not in ('quality','early_growth','turnaround','value'):
        raise ValueError('Research track must be quality, early_growth, turnaround or value')
    if not 1<=limit<=3226:raise ValueError('limit must be 1..3226')
    initialize(conn)
    conn.row_factory=sqlite3.Row
    sources=[dict(r) for r in conn.execute('''SELECT symbol,fiscal_year,source,asof,imported_utc,
      revenue_cr,pat_cr,eps,roce_pct,roe_pct,debt_equity,fcf_cr,pe,promoter_pct,
      marketcap_cr,revision_hash FROM equity_fundamental_versions
      WHERE asof<? ORDER BY symbol,fiscal_year,asof DESC,imported_utc DESC''',(asof,))]
    # Strict less than asof: do not trade on same-day only date-resolved filing.
    by_symbol=defaultdict(lambda:defaultdict(list))
    for x in sources:by_symbol[x['symbol']][int(x['fiscal_year'])].append(x)
    results=[];conflicts=[];missing=[]
    for sym,fys in by_symbol.items():
        observations=[];ambiguous=False
        for fy,versions in sorted(fys.items()):
            latest_asof=versions[0]['asof']
            latest=[v for v in versions if v['asof']==latest_asof]
            if len({v['revision_hash'] for v in latest})>1:
                conflicts.append({'symbol':sym,'fiscal_year':fy,'asof':latest_asof,'reason':'Conflicting version on same declared date'})
                ambiguous=True;break
            observations.append(latest[0])
        if ambiguous or len(observations)<3:
            missing.append({'symbol':sym,'reason':'conflicting_versions' if ambiguous else 'fewer_than_3_years'});continue
        recent=observations[-1]
        start=observations[-4] if len(observations)>=4 else observations[0]
        span=recent['fiscal_year']-start['fiscal_year']
        last_window=observations[-4:]
        if span<2 or any(b['fiscal_year']-a['fiscal_year']!=1 for a,b in zip(last_window,last_window[1:])):
            missing.append({'symbol':sym,'reason':'nonconsecutive_financial_history'});continue
        rev=_cagr(start['revenue_cr'],recent['revenue_cr'],span)
        pat=_cagr(start['pat_cr'],recent['pat_cr'],span)
        eps=_cagr(start['eps'],recent['eps'],span)
        roce=recent['roce_pct']; debt=recent['debt_equity'];pe=recent['pe']; fcf=recent['fcf_cr']
        prev=observations[-2]
        # Components are explicit heuristics, NOT probabilities or investment advice.
        quality = (25 if roce is not None and roce>=18 else 0) + (20 if rev is not None and rev>=12 else 0) + \
                  (15 if eps is not None and eps>=12 else 0) + (15 if debt is not None and debt<=.5 else 0) + \
                  (15 if fcf is not None and fcf>0 else 0) + (10 if recent['promoter_pct'] is not None and recent['promoter_pct']>=30 else 0)
        growth = (30 if rev is not None and rev>=20 else 0)+(25 if eps is not None and eps>=20 else 0)+ \
                 (15 if roce is not None and roce>=15 else 0)+(15 if debt is not None and debt<=.7 else 0)+ \
                 (15 if fcf is not None and fcf>0 else 0)
        turnaround=(35 if prev['pat_cr']<0<recent['pat_cr'] else 0)+ \
                   (20 if prev['eps']<0<recent['eps'] else 0)+ \
                   (20 if debt is not None and prev['debt_equity'] is not None and debt<prev['debt_equity'] else 0)+ \
                   (15 if recent['pat_cr']>prev['pat_cr'] else 0)+ \
                   (10 if fcf is not None and fcf>0 else 0)
        value=(40 if pe is not None and 0<pe<=15 else (20 if pe is not None and 15<pe<=25 else 0))+ \
              (25 if roce is not None and roce>=15 else 0)+ \
              (20 if debt is not None and debt<=.5 else 0)+ \
              (15 if fcf is not None and fcf>0 else 0)
        scores={'quality':quality,'early_growth':growth,'turnaround':turnaround,'value':value}
        missing_fields=[name for name in ('roce_pct','debt_equity','fcf_cr','pe','promoter_pct') if recent.get(name) is None]
        results.append({'symbol':sym,'track':track,'heuristic_score_0_100':scores[track],
                        'score_is_probability':False,'asof':recent['asof'],'fiscal_year':recent['fiscal_year'],
                        'sources':list(dict.fromkeys(r['source'] for r in observations[-4:])),
                        'source_revision_hash':recent['revision_hash'],
                        'revenue_cagr_pct':rev,'eps_cagr_pct':eps,'pat_cagr_pct':pat,
                        'roce_pct':roce,'debt_equity':debt,'pe':pe,'fcf_cr':fcf,
                        'turnaround_positive_pat_reversal':prev['pat_cr']<0<recent['pat_cr'],
                        'missing_fields':missing_fields,
                        'insufficient_for_forensic_grade':True})
    results.sort(key=lambda x:(-x['heuristic_score_0_100'],x['symbol']))
    return {'ok':True,'track':track,'asof_date_exclusive':asof,'ranked':len(results),
            'source_conflicts':conflicts[:100],'insufficient':missing[:100],
            'results':results[:limit],
            'limitations':['User-declared asof not independently verified against exchange broadcasts',
                           'No Beneish/Piotroski/QMJ without required statement fields',
                           'No calibrated 2x/3x/5x multibagger probability',
                           'Sector-specific financial-company metrics not supplied by source CSV',
                           'Research factor ranks only: no empirical market returns, current valuation or trading signal']}
