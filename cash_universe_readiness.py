"""Auditable 3,226-reference-company readiness ledger; never a live security master.

Separates historical issuer existence from *verified current* NSE EQ eligibility,
financial history, market data, and paper matching. Bundled source files can be
stale; missing sources never turn into an inferred real-time quote or signal.
"""
from __future__ import annotations
import csv
from collections import Counter, defaultdict
from pathlib import Path
import sqlite3


STATUS = (
    'BUNDLED_NSE_EQ_MATCH', 'BUNDLED_NSE_OTHER_SERIES',
    'ISIN_MATCH_SYMBOL_CHANGED', 'BUNDLED_ISIN_NON_EQ',
    'SYMBOL_ISIN_CONFLICT', 'NO_BUNDLED_NSE_MATCH'
)


def read_master(master: Path, nse_snapshot: Path) -> list[dict]:
    """Classify every reference row, including BSE-only and unmatched securities."""
    with Path(master).open(newline='', encoding='utf-8-sig') as fh:
        reference=list(csv.DictReader(fh))
    with Path(nse_snapshot).open(newline='', encoding='utf-8-sig') as fh:
        nse=list(csv.DictReader(fh))
    by_isin=defaultdict(list)
    by_symbol=defaultdict(list)
    for entry in nse:
        row={k.strip():str(v or '').strip().upper() for k,v in entry.items()}
        sym=row.get('SYMBOL','');isin=row.get('ISIN NUMBER','')
        if sym and isin:
            by_isin[isin].append(row)
            by_symbol[sym].append(row)
    isin_counts=Counter(str(x.get('ISIN','')).strip() for x in reference)
    out=[]
    for x in reference:
        isin=str(x.get('ISIN','')).strip().upper()
        nse_symbol=str(x.get('NSE Symbol','')).strip().upper()
        bse_symbol=str(x.get('BSE Symbol','')).strip().upper()
        hits=by_isin.get(isin,[])
        if any(h['SYMBOL']==nse_symbol and h.get('SERIES')=='EQ' for h in hits) and nse_symbol:
            status='BUNDLED_NSE_EQ_MATCH'
        elif any(h['SYMBOL']==nse_symbol for h in hits) and nse_symbol:
            status='BUNDLED_NSE_OTHER_SERIES'
        elif any(h.get('SERIES')=='EQ' for h in hits):
            status='ISIN_MATCH_SYMBOL_CHANGED'
        elif hits:
            status='BUNDLED_ISIN_NON_EQ'
        elif nse_symbol in by_symbol and nse_symbol:
            status='SYMBOL_ISIN_CONFLICT'
        else:
            status='NO_BUNDLED_NSE_MATCH'
        suggested=next((h['SYMBOL'] for h in hits if h.get('SERIES')=='EQ'), '')
        rank=str(x.get('Rank','')).strip()
        try: rank_i=int(rank)
        except ValueError:rank_i=len(out)+1
        try:mcap=float(str(x.get('Market Cap (Rs. Cr.)','')).replace(',',''))
        except ValueError:mcap=None
        out.append({'rank':rank_i, 'name':str(x.get('Stock Name','')).strip(),
                    'symbol':nse_symbol or bse_symbol,'nse_symbol':nse_symbol,
                    'bse_symbol':bse_symbol,'isin':isin,'market_cap_cr':mcap,
                    'category':str(x.get('SEBI / Market Cap Category','')).strip(),
                    'snapshot_status':status,
                    'snapshot_nse_series':','.join(sorted({h.get('SERIES','') for h in hits})),
                    'candidate_nse_symbol':suggested if suggested != nse_symbol else '',
                    'duplicate_reference_isin':bool(isin and isin_counts[isin]>1),
                    'reference_period':str(x.get('Data Source / Period','')).strip(),
                    'has_bse_symbol':bool(bse_symbol)})
    return out


def _financial_counts(conn: sqlite3.Connection) -> dict:
    result={}
    for name in ('equity_fundamental_versions','cash_filing_facts','screener_export_snapshots'):
        exists=conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(name,)).fetchone()
        if exists:
            for symbol,count in conn.execute(f'SELECT UPPER(symbol),COUNT(*) FROM {name} GROUP BY UPPER(symbol)'):
                result.setdefault(symbol, {})[name]=count
    return result


def query(master: Path, nse_snapshot: Path, conn: sqlite3.Connection,
          *, search: str='', category: str='', status: str='',
          financial: str='all', page: int=1, page_size: int=50) -> dict:
    if not 1<=page_size<=200 or page<1:
        raise ValueError('Invalid pagination')
    if financial not in ('all','with_fundamentals','without_fundamentals'):
        raise ValueError('Invalid fundamental coverage filter')
    if status and status not in STATUS:
        raise ValueError('Invalid security snapshot status')
    all_rows=read_master(master,nse_snapshot)
    fin=_financial_counts(conn)
    summary=Counter(x['snapshot_status'] for x in all_rows)
    for x in all_rows:
        annual=fin.get(x['nse_symbol'] or x['bse_symbol'],{}).get('equity_fundamental_versions',0)
        forensic=fin.get(x['nse_symbol'] or x['bse_symbol'],{}).get('cash_filing_facts',0)
        x['annual_revisions']=annual
        x['filing_facts']=forensic
        x['screener_snapshots']=fin.get(x['nse_symbol'] or x['bse_symbol'],{}).get('screener_export_snapshots',0)
        x['financial_source']='USER_DECLARED_NOT_EXCHANGE_CERTIFIED' if annual or forensic else 'MISSING'
        x['current_exchange_eligibility']='NOT_CERTIFIED_BY_BUNDLED_SNAPSHOT'
        x['fresh_quote']='NOT_VERIFIED_BY_UNIVERSE_REGISTRY'
        x['scan_ready']=False  # Scanner must separately verify TF-specific OHLCV and indicator warmup.
        x['paper_ready']=False # Broker adapter must separately certify token and fresh authenticated ticks.
    s=search.strip().casefold()
    matches=[x for x in all_rows if
             (not s or any(s in str(x[k]).casefold() for k in ('name','symbol','nse_symbol','bse_symbol','isin'))) and
             (not category or x['category']==category) and
             (not status or x['snapshot_status']==status) and
             (financial=='all' or ((x['annual_revisions']>0 or x['filing_facts']>0)==(financial=='with_fundamentals')))]
    total=len(matches)
    results=matches[(page-1)*page_size:page*page_size]
    return {'ok':True,'reference_total':len(all_rows),'matched_filters':total,'page':page,
            'page_size':page_size,'pages':max(1,(total+page_size-1)//page_size),
            'snapshot_counts':dict(summary),'research_financial_coverage':sum(bool(x['annual_revisions'] or x['filing_facts']) for x in all_rows),
            'screener_snapshot_coverage':sum(x['screener_snapshots']>0 for x in all_rows),
            'current_verified_quote_count':None,'current_scannable_count':None,
            'broker_paper_eligible_count':None,
            'nse_snapshot_source':'BUNDLED_UNDATED_NSE_EQUITY_LIST_NOT_CURRENT_CERTIFICATION',
            'bse_snapshot_source':'BSE_VERIFICATION_NOT_INCLUDED',
            'marketcap_reference_source':'AMFI_H1_2026_HISTORICAL_CLASSIFICATION',
            'warning':'An ISIN/symbol match to an undated file is not evidence of current listing, tradeability, complete intraday/swing/positional bars, 2x/3x potential, or broker-entitled quotes.',
            'rows':results, 'categories':sorted({x['category'] for x in all_rows})}
