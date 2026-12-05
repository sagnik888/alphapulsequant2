"""Source-aware diagnostics and local NSE equity-reference reconciliation.

A user-uploaded CSV is NEVER promoted to a broker-verified token/contract master.
All reported cash/market bars remain historical unless separately supplied by a
fresh authenticated broker feed. The import neither opens network connections nor
alters immutable paper-fill token identity.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import os
import re
import sqlite3
import tempfile
from datetime import datetime, timezone
from pathlib import Path

MAX_MASTER_BYTES = 8_000_000
SYMBOL_RE = re.compile(r'^[A-Z0-9][A-Z0-9._&-]{0,29}$')
ISIN_RE = re.compile(r'^IN[A-Z0-9]{10}$')


def _col(name: str) -> str:
    return re.sub(r'[^A-Z0-9]', '', str(name).upper())


def parse_nse_equity_master(data: bytes) -> tuple[bytes, dict]:
    if not data or len(data) > MAX_MASTER_BYTES or b'\x00' in data:
        raise ValueError('NSE equity-master CSV missing, too large, or contains NUL bytes')
    try:
        content = data.decode('utf-8-sig')
    except UnicodeDecodeError as ex:
        raise ValueError('Import must use UTF-8 CSV encoding') from ex
    if not content.strip():
        raise ValueError('Empty NSE equity master')
    reader = csv.DictReader(io.StringIO(content, newline=''))
    if not reader.fieldnames:
        raise ValueError('CSV has no header')
    headers = {_col(k):k for k in reader.fieldnames if k is not None}
    sym_name = headers.get('SYMBOL')
    isin_name = headers.get('ISINNUMBER') or headers.get('ISIN')
    series_name = headers.get('SERIES')
    if not sym_name or not isin_name:
        raise ValueError('NSE reference CSV requires SYMBOL and ISIN NUMBER/ISIN columns')
    by_symbol: dict[str,str] = {}
    by_isin: dict[str,str] = {}
    skipped = 0
    for index,row in enumerate(reader, start=2):
        if index > 100_002:
            raise ValueError('Unreasonably large NSE reference master')
        sym=(row.get(sym_name) or '').strip().upper()
        isin=(row.get(isin_name) or '').strip().upper()
        series=(row.get(series_name) or 'EQ').strip().upper() if series_name else 'EQ'
        if series != 'EQ':
            skipped += 1
            continue
        if not SYMBOL_RE.fullmatch(sym) or not ISIN_RE.fullmatch(isin):
            raise ValueError(f'Invalid NSE symbol or ISIN at CSV row {index}')
        if sym in by_symbol and by_symbol[sym] != isin:
            raise ValueError(f'Conflicting ISIN for {sym} at row {index}')
        if isin in by_isin and by_isin[isin] != sym:
            raise ValueError(f'Conflicting NSE symbol for ISIN at row {index}')
        by_symbol[sym] = isin
        by_isin[isin] = sym
    if not by_symbol:
        raise ValueError('No EQ-series symbol/ISIN rows found')
    buffer=io.StringIO(newline='')
    writer=csv.writer(buffer,lineterminator='\n')
    writer.writerow(['SYMBOL','ISIN NUMBER','SERIES'])
    for sym,isin in sorted(by_symbol.items()):
        writer.writerow([sym,isin,'EQ'])
    normalized=buffer.getvalue().encode('utf-8')
    meta={'source_kind':'USER_IMPORTED_NSE_FORMAT_REFERENCE_NOT_EXTERNALLY_VERIFIED',
          'input_sha256':hashlib.sha256(data).hexdigest(),
          'normalized_sha256':hashlib.sha256(normalized).hexdigest(),
          'matched_eq_rows':len(by_symbol),'excluded_non_eq_rows':skipped,
          'imported_at_utc':datetime.now(timezone.utc).isoformat()}
    return normalized,meta


def atomic_import_master(root: Path, data: bytes, filename: str) -> dict:
    normalized,meta=parse_nse_equity_master(data)
    folder=root/'data'
    folder.mkdir(parents=True,exist_ok=True)
    dest=folder/'nse_equity_l.csv'
    info=folder/'nse_equity_l.meta.json'
    # Preserve an old valid master until both inputs are validated and staged.
    with tempfile.NamedTemporaryFile(mode='wb',prefix='.nse-master-',suffix='.tmp',dir=folder,delete=False) as f:
        tmp=Path(f.name)
        f.write(normalized)
    meta['source_filename']=Path(filename or 'import.csv').name[:100]
    try:
        os.replace(tmp,dest)
        info.write_text(json.dumps(meta,indent=2,sort_keys=True)+'\n',encoding='utf-8')
    finally:
        tmp.unlink(missing_ok=True)
    return meta


def master_status(root: Path) -> dict:
    path=root/'data'/'nse_equity_l.csv'
    info=root/'data'/'nse_equity_l.meta.json'
    if not path.is_file():
        return {'imported':False,'source_kind':'NONE','matched_eq_rows':0,
                'is_broker_verified':False,'is_current_verified':False}
    try:
        meta=json.loads(info.read_text(encoding='utf-8')) if info.exists() else {}
        digest=hashlib.sha256(path.read_bytes()).hexdigest()
        return {'imported':True, 'source_kind':meta.get('source_kind','LOCAL_FILE_UNVERIFIED'),
                'matched_eq_rows':meta.get('matched_eq_rows'), 'imported_at_utc':meta.get('imported_at_utc'),
                'sha256_matches_record':digest==meta.get('normalized_sha256'),
                'is_broker_verified':False,'is_current_verified':False}
    except (OSError,ValueError):
        return {'imported':True,'source_kind':'DAMAGED_LOCAL_REFERENCE','matched_eq_rows':None,
                'sha256_matches_record':False,'is_broker_verified':False,'is_current_verified':False}


def _bars_summary(path: Path, label: str) -> dict:
    if not path.is_file():
        return {'label':label,'present':False,'bars':0,'tokens':0,'timeframes':[], 'latest_bar_utc':None}
    try:
        # Read-only prevents accidental creation, WAL write and fixture mutations.
        con=sqlite3.connect(f'file:{path.as_posix()}?mode=ro',uri=True,timeout=2)
        try:
            count, tokens, first, latest = con.execute(
                'SELECT COUNT(*),COUNT(DISTINCT exchange||":"||token),MIN(time),MAX(time) FROM bars').fetchone()
            tf=con.execute('SELECT timeframe,COUNT(*) FROM bars GROUP BY timeframe ORDER BY timeframe').fetchall()
            current=datetime.now(timezone.utc)
            age=None
            if latest:
                try:
                    dt=datetime.fromisoformat(str(latest).replace('Z','+00:00'))
                    if dt.tzinfo:age=max(0,int((current-dt.astimezone(timezone.utc)).total_seconds()))
                except ValueError:
                    pass
            return {'label':label,'present':True,'bars':count,'tokens':tokens,
                    'timeframes':[{'timeframe':x,'bars':y} for x,y in tf],
                    'oldest_bar_utc':first,'latest_bar_utc':latest,
                    'latest_age_seconds':age,'historical_only':True,
                    'fresh_live_subscription_proven':False}
        finally:
            con.close()
    except (sqlite3.DatabaseError, OSError) as ex:
        return {'label':label,'present':True,'error':type(ex).__name__,
                'bars':0,'tokens':0,'timeframes':[],'historical_only':True}


def data_coverage(root: Path, operational_db: Path) -> dict:
    return {'ok':True,'asof_utc':datetime.now(timezone.utc).isoformat(),
            'bundled_historical_cache':_bars_summary(root/'haiku_market_cache.sqlite3','BUNDLED_HISTORY'),
            'runtime_cache':_bars_summary(operational_db,'RUNTIME_CACHE'),
            'full_live_market_coverage_verified':False,
            'synthetic_market_quotes_provided':False,
            'warning':'Catalog membership and historical bars do NOT imply a current market subscription or fresh quotes.'}


def nse_cash_reference_tick(price: float) -> float:
    """2025/2026 NSE CM published reference bands, NOT a current security-file tick.

    NSE may use last month's closing value and special corporate-action rules;
    never rely on this function for live broker/exchange order authorization.
    """
    if not isinstance(price,(float,int)) or not math.isfinite(price) or price<=0:
        raise ValueError('Finite positive NSE reference price required')
    if price<250:return .01
    if price<=1000:return .05
    if price<=5000:return .1
    if price<=10000:return .5
    if price<=20000:return 1.0
    return 5.0


def validate_nse_reference_tick(price: float) -> float:
    """Reject obvious reference-band misalignment for paper cash orders only."""
    from decimal import Decimal
    step=nse_cash_reference_tick(price)
    # Quantization is Decimal to avoid float modulo errors around 0.05 / 0.10.
    if Decimal(str(price)) % Decimal(str(step)) != 0:
        raise ValueError(f'NSE cash indicative price tick ₹{step:.2f} required for ₹{price}; reference-based PAPER safeguard, not monthly broker security-file verification')
    return step
