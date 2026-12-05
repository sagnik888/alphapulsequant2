"""Read-only reconciliation of user-supplied Angel One instrument master with
NSE EQ identity evidence. This module NEVER authorizes paper orders or quotes.
An uploaded file and its declared as-of date are not an authenticated broker
subscription, an exchange signature, or proof of live tradability.
"""
from __future__ import annotations
import csv
import hashlib
import io
import json
import re
import sqlite3
from datetime import datetime, timezone, timedelta, date
from pathlib import Path

IST = timezone(timedelta(hours=5, minutes=30))
SOURCE = 'ANGELONE_OPENAPI_SCRIP_MASTER_OPERATOR_SUPPLIED_UNAUTHENTICATED'


def initialize(con: sqlite3.Connection) -> None:
    con.execute('''CREATE TABLE IF NOT EXISTS cash_master_imports (
       id INTEGER PRIMARY KEY AUTOINCREMENT, imported_utc TEXT NOT NULL,
       declared_asof TEXT NOT NULL, sha256 TEXT NOT NULL UNIQUE,
       candidates INTEGER NOT NULL, reference_matches INTEGER NOT NULL,
       conflicts INTEGER NOT NULL, provenance TEXT NOT NULL)''')
    con.execute('''CREATE TABLE IF NOT EXISTS cash_master_candidates (
       import_id INTEGER NOT NULL, symbol TEXT NOT NULL, isin TEXT NOT NULL,
       broker_token TEXT NOT NULL, source_segment TEXT NOT NULL,
       match_status TEXT NOT NULL, PRIMARY KEY(import_id,symbol),
       FOREIGN KEY(import_id) REFERENCES cash_master_imports(id))''')


def parse_angel_master(blob: bytes, reference_csv: Path, nse_csv: Path,
                       declared_asof: str, *, clock: datetime | None = None) -> dict:
    if not 1 <= len(blob) <= 32_000_000:
        raise ValueError('Angel instrument JSON must be 1..32MB')
    try:
        asof = date.fromisoformat(declared_asof)
    except (TypeError, ValueError) as exc:
        raise ValueError('Master declared-asof must be YYYY-MM-DD') from exc
    now = (clock or datetime.now(timezone.utc)).astimezone(IST)
    if asof > now.date() or asof < date(2024,1,1):
        raise ValueError('Future or unsupported declared instrument-master date')
    try:
        parsed = json.loads(blob.decode('utf-8-sig'))
    except (ValueError, UnicodeError) as exc:
        raise ValueError('Angel instrument master must be UTF-8 JSON') from exc
    if not isinstance(parsed, list) or len(parsed) > 150_000:
        raise ValueError('Instrument master must be a JSON array of at most 150000 records')
    with Path(reference_csv).open(newline='',encoding='utf-8-sig') as f:
        reference = list(csv.DictReader(f))
    with Path(nse_csv).open(newline='',encoding='utf-8-sig') as f:
        nse = list(csv.DictReader(f))
    reference_isins = {}
    for r in reference:
        s = str(r.get('NSE Symbol','')).strip().upper()
        i = str(r.get('ISIN','')).strip().upper()
        if s and i:
            reference_isins.setdefault(s,set()).add(i)
    eq_isins = {}
    for r in nse:
        s = str(r.get('SYMBOL','')).strip().upper()
        i = str(r.get('ISIN NUMBER','')).strip().upper()
        if s and i and str(r.get('SERIES','')).strip().upper() == 'EQ':
            eq_isins.setdefault(s,set()).add(i)
    by_symbol = {}
    conflicted = set()
    malformed = 0
    for r in parsed:
        if not isinstance(r, dict):
            malformed += 1
            continue
        if str(r.get('exch_seg','')).upper() != 'NSE':
            continue
        raw = str(r.get('symbol','')).strip().upper()
        token = str(r.get('token','')).strip()
        # Excludes indices, derivatives, ETFs without an actual EQ series name.
        if not raw.endswith('-EQ') or not re.fullmatch(r'[0-9]{1,16}',token):
            continue
        sym=raw[:-3]
        if not re.fullmatch(r'[A-Z0-9&._-]{1,32}',sym):
            malformed += 1
            continue
        ins=str(r.get('instrumenttype','')).strip().upper()
        if ins not in ('','EQ','EQUITY'):
            continue
        if sym in by_symbol and by_symbol[sym]!=token:
            conflicted.add(sym)
        else:
            by_symbol[sym]=token
    if not by_symbol and not conflicted:
        raise ValueError('No usable NSE EQ symbol/token records in this instrument master')
    # A conflicting token is not silently resolved by choosing the first row.
    for sym in conflicted:by_symbol.pop(sym,None)
    rows=[]
    for sym,token in sorted(by_symbol.items()):
        match = (sym in reference_isins and sym in eq_isins and
                 bool(reference_isins[sym] & eq_isins[sym]) and
                 len(reference_isins[sym])==1 and len(eq_isins[sym])==1)
        status='MATCHES_BUNDLED_EQ_AND_REFERENCE_IDENTITIES' if match else 'UNVERIFIED_EQ_ISIN_REFERENCE'
        rows.append({'symbol':sym,'broker_token':token,'isin':next(iter(reference_isins[sym] & eq_isins[sym])) if match else '',
                     'match_status':status,'source_segment':'NSE'})
    matched=sum(r['match_status'].startswith('MATCHES_') for r in rows)
    return {'sha256':hashlib.sha256(blob).hexdigest(),'declared_asof':asof.isoformat(),
            'rows':rows,'count':len(rows),'reference_matches':matched,
            'conflicts':len(conflicted),'malformed':malformed,
            'age_days':(now.date()-asof).days,
            'provenance':SOURCE,
            'paper_matching_authorized':False,
            'note':'Read-only candidate reconciliation. Operator-supplied broker JSON and bundled NSE snapshot are not authenticated live market entitlement; no paper token map changed.'}


def store(con:sqlite3.Connection, record:dict) -> dict:
    initialize(con)
    existing=con.execute('SELECT id FROM cash_master_imports WHERE sha256=?',(record['sha256'],)).fetchone()
    if existing:
        return {'ok':True,'duplicate':True,'import_id':int(existing[0]),'candidates':record['count'],
                'reference_matches':record['reference_matches'],'paper_matching_authorized':False}
    cur=con.execute('''INSERT INTO cash_master_imports(imported_utc,declared_asof,sha256,candidates,reference_matches,conflicts,provenance)
                     VALUES(?,?,?,?,?,?,?)''',(datetime.now(timezone.utc).isoformat(),record['declared_asof'],
                     record['sha256'],record['count'],record['reference_matches'],record['conflicts'],SOURCE))
    import_id=cur.lastrowid
    con.executemany('''INSERT INTO cash_master_candidates (import_id,symbol,isin,broker_token,source_segment,match_status)
                    VALUES(?,?,?,?,?,?)''',[(import_id,r['symbol'],r['isin'],r['broker_token'],r['source_segment'],r['match_status'])
                    for r in record['rows']])
    return {'ok':True,'duplicate':False,'import_id':import_id,'candidates':record['count'],
            'reference_matches':record['reference_matches'],'conflicts':record['conflicts'],
            'declared_asof':record['declared_asof'],'age_days_at_import':record['age_days'],
            'paper_matching_authorized':False,'note':record['note']}


def coverage(con:sqlite3.Connection, search:str='', limit:int=50) -> dict:
    initialize(con)
    recent=con.execute('''SELECT id,imported_utc,declared_asof,sha256,candidates,reference_matches,conflicts,provenance
                          FROM cash_master_imports ORDER BY id DESC LIMIT 1''').fetchone()
    if not recent:
        return {'ok':True,'status':'NO_MASTER_IMPORTED','candidates':0,'reference_matches':0,
                'paper_matching_authorized':False,'rows':[]}
    (id_,imported,asof,sha,count,matches,conflicts,source)=recent
    data=[dict(zip(('symbol','isin','broker_token','match_status'),r)) for r in con.execute('''
        SELECT symbol,isin,broker_token,match_status FROM cash_master_candidates
        WHERE import_id=? AND symbol LIKE ? ORDER BY symbol LIMIT ?''',(id_,f'%{search.strip().upper()}%',min(limit,200)))]
    age=(datetime.now(IST).date()-date.fromisoformat(asof)).days
    return {'ok':True,'status':'OPERATOR_SUPPLIED_UNVERIFIED','declared_asof':asof,'age_days':age,
            'sha256':sha,'import_id':id_,'imported_utc':imported,'candidates':count,
            'reference_matches':matches,'conflicts':conflicts,'rows':data,
            'paper_matching_authorized':False,'live_quotes_verified':False,
            'provenance':source,'note':'A broker public instrument dump is neither an authenticated entitlement nor a live quote. Imported tokens are never added to the paper matcher.'}
