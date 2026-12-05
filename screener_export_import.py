"""Screener.in operator-exported CSV ingestion: no scraping, login, or automated retrieval.

This table holds user-declared *snapshot* data and never enters the paper quote
engine, price bars, or historical fundamental versions. It is not an exchange
filing, current official security master, or multi-year valuation series.
"""
from __future__ import annotations
import csv
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo
import hashlib
import io
import json
import math
import re
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path

METRICS = {
 'market_cap_cr':('mar cap rs cr','market cap rs cr','market cap','market capitalization'),
 'cmp_inr':('cmp rs','cmp','current price','price rs'),
 'pe':('p e','stock p e','pe','price to earning','price to earnings'),
 'roe_pct':('roe','roe pct','return on equity'),
 'roce_pct':('roce','roce pct','return on capital employed'),
 'debt_equity':('debt to equity','debt equity','debt / equity','debt/equity'),
 'sales_growth_3y_pct':('sales growth 3years','sales growth 3yrs','sales growth 3years pct'),
 'profit_growth_3y_pct':('profit growth 3years','profit growth 3yrs','profit growth 3years pct'),
 'promoter_holding_pct':('promoter holding','promoter holding pct','promoter holding percentage'),
 'dividend_yield_pct':('div yld','dividend yield','dividend yield pct'),
}

def norm_header(s):
    return re.sub(r'[^a-z0-9]+',' ',str(s or '').casefold()).strip()

def norm_name(s):
    return re.sub(r'[^A-Z0-9]','',str(s or '').upper().replace('LIMITED','').replace('LTD',''))

def _date(value):
    dt=date.fromisoformat(value)
    if dt>datetime.now(ZoneInfo('Asia/Kolkata')).date():
        raise ValueError('Export as-of date cannot be in the future (Asia/Kolkata)')
    return dt.isoformat()

def _num(value):
    val=str(value or '').strip().replace(',','').replace('₹','').replace('%','')
    if not val or val.casefold() in ('-','—','na','n/a','null','none'):
        return None
    if val.startswith('(') and val.endswith(')'):val='-'+val[1:-1]
    try:x=float(val)
    except (TypeError,ValueError):return None
    return x if math.isfinite(x) and abs(x)<=1e15 else None

def master_maps(master:Path):
    by_symbol=defaultdict(set);by_isin=defaultdict(set);by_name=defaultdict(set)
    with Path(master).open(encoding='utf-8-sig',newline='') as f:
        for r in csv.DictReader(f):
            nse=str(r.get('NSE Symbol') or '').upper().strip()
            bse=str(r.get('BSE Symbol') or '').upper().strip()
            sym=nse or bse
            isin=str(r.get('ISIN') or '').upper().strip()
            name=str(r.get('Stock Name') or '').strip()
            for code in (nse,bse):
                if code:by_symbol[code].add(sym)
            if isin and sym:by_isin[isin].add(sym)
            if name and sym:by_name[norm_name(name)].add(sym)
    return by_symbol,by_isin,by_name

def parse_export(content:bytes, master:Path, *,asof:str, max_rows=6000)->dict:
    asof=_date(asof)
    if len(content)>10_000_000:raise ValueError('Maximum CSV size is 10 MB')
    try:s=content.decode('utf-8-sig')
    except UnicodeDecodeError as exc:raise ValueError('CSV must use UTF-8 encoding') from exc
    rd=csv.DictReader(io.StringIO(s,newline=''))
    if not rd.fieldnames:raise ValueError('Missing Screener CSV headers')
    fmap={norm_header(x):x for x in rd.fieldnames if x}
    def col(*variants):
        return next((fmap[norm_header(v)] for v in variants if norm_header(v) in fmap),None)
    symcol=col('NSE Code','NSE Symbol','Symbol','Ticker')
    isincol=col('ISIN','ISIN Number')
    namecol=col('Name','Company','Company Name','Stock Name')
    if not (symcol or isincol or namecol):
        raise ValueError('Screener CSV needs NSE Code/Symbol, ISIN, or Company Name')
    metric_cols={key:col(*opts) for key,opts in METRICS.items()}
    if not any(metric_cols.values()):raise ValueError('No supported financial metrics in CSV; check exported screen columns')
    by_symbol,by_isin,by_name=master_maps(master)
    rows=[];issues=[];reason=Counter();seen=set()
    for n,row in enumerate(rd,1):
        if n>max_rows:raise ValueError(f'At most {max_rows} CSV records per import')
        rawsym=str(row.get(symcol) or '').strip().upper() if symcol else ''
        rawisin=str(row.get(isincol) or '').strip().upper() if isincol else ''
        rawname=str(row.get(namecol) or '').strip() if namecol else ''
        # One unambiguous match. Never overwrite identities on fuzzy similarities.
        ss=by_symbol.get(rawsym,set()) if rawsym else set()
        ii=by_isin.get(rawisin,set()) if rawisin else set()
        nn=by_name.get(norm_name(rawname),set()) if rawname else set()
        # All identifiers PRESENT in the CSV must be resolvable. Previous code
        # silently ignored an unknown/conflicting source symbol if a known ISIN
        # happened to match (or vice versa), misattributing financial records.
        # Company names can change; explicit exchange symbol and ISIN cannot
        # silently disappear from the identity intersection.
        if (rawsym and not ss) or (rawisin and not ii):
            reason['UNRECOGNIZED_EXPLICIT_IDENTIFIER']+=1
            issues.append({'line':n+1,'source_symbol':rawsym,'source_isin':rawisin,
                           'name':rawname[:80], 'reason':'UNRECOGNIZED_EXPLICIT_IDENTIFIER'})
            continue
        available=[s for s in (ss,ii,nn) if s]
        matches=set.intersection(*available) if available else set()
        if len(matches)!=1:
            why='AMBIGUOUS_OR_CONFLICTING' if len(matches)>1 or (available and not matches) else 'NOT_IN_REFERENCE'
            reason[why]+=1
            issues.append({'line':n+1,'source_symbol':rawsym,'source_isin':rawisin,'name':rawname[:80],'reason':why})
            continue
        sym=next(iter(matches))
        metrics={key:_num(row.get(c)) if c else None for key,c in metric_cols.items()}
        if not any(v is not None for v in metrics.values()):
            reason['NO_NUMERIC_METRICS']+=1;continue
        fingerprint=hashlib.sha256(json.dumps({'symbol':sym,'asof':asof,'metrics':metrics},sort_keys=True).encode()).hexdigest()
        if fingerprint in seen:reason['DUPLICATE_ROWS']+=1;continue
        seen.add(fingerprint)
        rows.append({'revision_hash':fingerprint,'symbol':sym,'asof':asof,'source_name':rawname,'metrics':metrics,
                     'raw_isin':rawisin,'raw_symbol':rawsym})
    return {'rows':rows,'source_rows':n if 'n' in locals() else 0,'unmatched':issues[:100],
            'unmatched_count':sum(reason.values()),'issues_by_reason':dict(reason),
            'included_columns':{k:v for k,v in metric_cols.items() if v},'asof':asof}

def initialize(con:sqlite3.Connection):
    con.execute('''CREATE TABLE IF NOT EXISTS screener_export_snapshots (
       revision_hash TEXT PRIMARY KEY, symbol TEXT NOT NULL, asof_date TEXT NOT NULL,
       imported_utc TEXT NOT NULL, source_name TEXT, source_type TEXT NOT NULL,
       raw_symbol TEXT, raw_isin TEXT, metrics_json TEXT NOT NULL)''')
    con.execute('CREATE INDEX IF NOT EXISTS ix_screener_export_sym_date ON screener_export_snapshots(symbol,asof_date)')

def store(con:sqlite3.Connection,parsed:dict)->dict:
    initialize(con)
    count=0
    now=datetime.now(timezone.utc).isoformat()
    for r in parsed['rows']:
        c=con.execute('''INSERT OR IGNORE INTO screener_export_snapshots
          (revision_hash,symbol,asof_date,imported_utc,source_name,source_type,raw_symbol,raw_isin,metrics_json)
          VALUES (?,?,?,?,?,?,?,?,?)''',(
          r['revision_hash'],r['symbol'],r['asof'],now,r['source_name'],
          'OPERATOR_EXPORTED_SCREENER_CSV_NOT_EXCHANGE_VERIFIED',r['raw_symbol'],r['raw_isin'],json.dumps(r['metrics'],sort_keys=True)))
        count+=c.rowcount
    return {'new_snapshot_versions':count,'matched_rows':len(parsed['rows']),
            'source_rows':parsed['source_rows'],'unmatched_count':parsed['unmatched_count'],
            'issues_by_reason':parsed['issues_by_reason'],'included_columns':parsed['included_columns'],
            'unmatched_examples':parsed['unmatched'][:25],
            'source_status':'OPERATOR_EXPORTED_SCREENER_CSV_UNVERIFIED_SNAPSHOT',
            'historical_pit_ready':False,'live_quote_ready':False,'paper_execution_ready':False}

def coverage(con:sqlite3.Connection)->dict:
    initialize(con)
    row=con.execute('SELECT COUNT(*),COUNT(DISTINCT symbol),MAX(asof_date) FROM screener_export_snapshots').fetchone()
    return {'ok':True,'rows':row[0],'symbols':row[1],'latest_user_declared_snapshot_date':row[2],
            'source_status':'UNVERIFIED_OPERATOR_EXPORT','credentials_stored':False}
