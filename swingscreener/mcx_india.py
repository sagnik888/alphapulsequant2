"""MCX India commodity intelligence, independent from USD macro benchmarks.

Operator may place a genuine, downloaded MCX futures Bhavcopy CSV in
``data/mcx_import``. We DO NOT scrape MCX's website or claim file authenticity.
An explicitly configured authenticated MCX broker history can supersede an
operator file only for the same identified commodity AND expiry contract.
Prices are exchange contract quotations in INR, never substitutes for
BZ=F / NG=F / COMEX futures, nor spot or physical Indian import prices.
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
import os
import re
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

from .data import ist_now

# Contract quote units are intentionally NOT trading-lot denominations.
MCX_CONTRACTS = {
    'gold': {'symbol':'GOLD','unit':'INR/10g','label':'MCX Gold futures'},
    'silver': {'symbol':'SILVER','unit':'INR/kg','label':'MCX Silver futures'},
    'copper': {'symbol':'COPPER','unit':'INR/kg','label':'MCX Copper futures'},
    'aluminium': {'symbol':'ALUMINIUM','unit':'INR/kg','label':'MCX Aluminium futures'},
    'crude_oil': {'symbol':'CRUDEOIL','unit':'INR/barrel','label':'MCX Crude Oil futures (local INR quote)'},
    'natural_gas': {'symbol':'NATURALGAS','unit':'INR/MMBtu','label':'MCX Natural Gas futures (local INR quote)'},
    'steel_rebar': {'symbol':'STEELREBAR','unit':'INR/quoted unit (confirm current contract specification)',
                   'label':'MCX Steel Rebar futures (NOT US HRC)'},
}
BY_SYMBOL = {v['symbol']:k for k,v in MCX_CONTRACTS.items()}
MAX_IMPORT_FILES=15
MAX_CSV_BYTES=3_000_000
MAX_OBSERVATION_AGE=7   # calendar days; EOD data is NEVER a live tick


def _date(value):
    if isinstance(value,date): return value
    if not value: return None
    raw=str(value).strip().replace('/','-')
    for fmt in ('%Y-%m-%d','%d-%b-%Y','%d%b%Y','%d-%B-%Y','%d-%m-%Y','%d %b %Y','%Y%m%d'):
        try:
            from datetime import datetime
            return datetime.strptime(raw,fmt).date()
        except ValueError: continue
    return None


def _number(value):
    try:
        if value is None or str(value).strip() in ('','-','NA','N/A'):return None
        v=float(str(value).replace(',','').strip())
        return v if math.isfinite(v) else None
    except (ValueError,TypeError,OverflowError):return None


def _normalize_header(name):
    return re.sub('[^a-z0-9]','',str(name).lower().lstrip('\ufeff'))


def _row_value(rec,*aliases):
    for a in aliases:
        val=rec.get(_normalize_header(a))
        if val is not None:return val
    return None


def _read_bhavcopy_file(path: Path, today: date):
    try:
        if path.is_symlink() or path.stat().st_size > MAX_CSV_BYTES:
            return [],'UNSAFE_OR_OVERSIZE_FILE'
        with path.open(encoding='utf-8-sig',newline='',errors='replace') as fh:
            reader=csv.DictReader(fh)
            headers={_normalize_header(x) for x in (reader.fieldnames or [])}
            if not ({'date','traddt','tradedate'}&headers and {'commodity','tckrsymb','symbol'}&headers
                    and {'close','clspric','closeprice'}&headers
                    and {'expirydate','xprydt','fininstrmactlxprydt'}&headers):
                return [],'UNRECOGNIZED_MCX_FUTURES_BHAVCOPY_COLUMNS'
            result=[]
            for i,row in enumerate(reader):
                if i>=20_000: return [],'EXCESSIVE_CSV_ROWS'
                r={_normalize_header(k):v for k,v in row.items() if k}
                instr=str(_row_value(r,'Instrument','FinInstrmTp','Instrument Type') or '').upper().strip()
                if instr != 'FUTCOM':continue  # Commodity contracts only; never infer FUTIDX identity from its symbol
                symbol=str(_row_value(r,'Commodity','TckrSymb','Symbol') or '').upper().strip()
                key=BY_SYMBOL.get(symbol)
                if key is None:continue
                dt=_date(_row_value(r,'Date','TradDt','Trade Date'))
                expiry=_date(_row_value(r,'Expiry Date','XpryDt','FinInstrmActlXpryDt'))
                price=_number(_row_value(r,'Close','ClsPric','Close Price'))
                prior=_number(_row_value(r,'PCP','PrvsClsgPric','Previous Close','Previous Close Price'))
                volume=_number(_row_value(r,'Vol (Lots)','Vol Lots','TtlTradgVol','Number of Contracts'))
                oi=_number(_row_value(r,'OI (Lots)','OpnIntrst','Open Interest'))
                if (not dt or not expiry or dt>today or dt<today-timedelta(days=180)
                    or expiry<dt or expiry>dt+timedelta(days=550)
                    or price is None or not 0<price<10_000_000
                    or volume is not None and volume<0
                    or oi is not None and oi<0):continue
                # Expiry is part of the contract identity; never splice rolls into returns.
                result.append({'key':key,'symbol':symbol,'date':dt,'expiry':expiry,
                    'price':price,'previous_close':prior if prior is not None and prior>0 else None,
                    'volume_lots':volume,'open_interest_lots':oi,'file':path.name,
                    'source':'OPERATOR_IMPORTED_MCX_FORMAT_UNAUTHENTICATED'})
            return result,None
    except (OSError,UnicodeError,csv.Error) as e:
        return [],'READ_ERROR_'+type(e).__name__


def _broker_mappings():
    """Opt-in exact-expiry authenticated MCX instruments only (no guessed tokens)."""
    raw=os.environ.get('MCX_BROKER_MAP','').strip()
    if not raw:return {}
    try: data=json.loads(raw)
    except (ValueError,TypeError):return {}
    if not isinstance(data,dict):return {}
    clean={}
    for commodity,rec in data.items():
        if commodity not in MCX_CONTRACTS or not isinstance(rec,dict):continue
        provider=rec.get('provider')
        expiry=_date(rec.get('expiry'))
        unit=MCX_CONTRACTS[commodity]['unit']
        if provider not in ('upstox','angelone') or not expiry or rec.get('unit')!=unit:continue
        if rec.get('commodity') != MCX_CONTRACTS[commodity]['symbol']:continue
        if provider=='upstox':
            key=rec.get('instrument_key')
            if not isinstance(key,str) or not re.fullmatch(r'MCX_[A-Z0-9_]{1,20}\|[A-Za-z0-9._-]{2,90}',key):continue
            clean[commodity]={'provider':provider,'expiry':expiry,'unit':unit,'commodity':commodity,
                              'instrument_key':key}
        else:
            token=str(rec.get('symboltoken',''))
            if not re.fullmatch('[0-9]{1,15}',token):continue
            clean[commodity]={'provider':provider,'expiry':expiry,'unit':unit,'commodity':commodity,
                              'exchange':'MCX','symboltoken':token}
    return clean


def _mapping_fingerprint(rec):
    """Stable identity of a mapped broker contract, excluding secret credentials.

    A previous cache entry is diagnostic only if the operator disables or
    changes its exact broker contract mapping; source tags alone are not proof.
    """
    if not isinstance(rec, dict):
        return None
    fields=('provider','commodity','expiry','unit','instrument_key','exchange','symboltoken')
    canonical={key:(value.isoformat() if isinstance(value,date) else value)
               for key in fields if (value:=rec.get(key)) is not None}
    return hashlib.sha256(json.dumps(canonical,sort_keys=True).encode('utf-8')).hexdigest()


def _broker_mapping_active():
    return os.environ.get('MCX_BROKER_AUTO','0').lower() in ('1','true','yes')


def _broker_row_current(row):
    if not str(row.get('source','')).startswith('AUTHENTICATED_'):
        return False
    if not _broker_mapping_active():
        return False
    rec=_broker_mappings().get(row.get('key'))
    return bool(rec is not None and row.get('expiry')==rec.get('expiry')
                and row.get('mapping_fingerprint')==_mapping_fingerprint(rec))


def _read_broker_observations(cfg,today):
    if not _broker_mapping_active():
        return [],{'configuration':'DISABLED_SET_MCX_BROKER_AUTO_1'}
    mappings=_broker_mappings()
    if not mappings:return [],{'configuration':'NO_VALID_EXACT_MCX_BROKER_MAPPINGS'}
    from .macro_sources import broker_daily_history
    observations=[];diagnostics={}
    for key,rec in mappings.items():
        try:
            df=broker_daily_history(key,rec['provider'],rec,cfg)
            for day,close in df['close'].items():
                d=_date(str(day)[:10]);p=_number(close)
                if not d or not p or p<=0 or d>today or d<today-timedelta(days=180) or d>rec['expiry']:continue
                observations.append({'key':key,'symbol':MCX_CONTRACTS[key]['symbol'],'date':d,
                    'expiry':rec['expiry'],'price':p,'previous_close':None,
                    'volume_lots':None,'open_interest_lots':None,
                    'file':None,'source':'AUTHENTICATED_MCX_BROKER_MAPPED_NOT_EXCHANGE_CERTIFIED',
                    'mapping_fingerprint':_mapping_fingerprint(rec)})
            diagnostics[key]='BROKER_DAILY_RECEIVED' if not df.empty else 'NO_BROKER_HISTORY'
        except Exception as exc:
            diagnostics[key]='BROKER_'+type(exc).__name__
    return observations,diagnostics


def _cached_broker_rows(cfg, today):
    """Previously observed broker closes, always re-aged. Not proof of current ticks."""
    if cfg is None:return []
    path=Path(cfg.cache_dir)/'mcx_authorized_broker_history.json'
    try:
        if path.is_symlink() or path.stat().st_size>1_000_000:return []
        rows=json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(rows,list) or len(rows)>1600:return []
        valid=[]
        for r in rows:
            if not isinstance(r,dict):continue
            key=r.get('key');day=_date(r.get('date'));expiry=_date(r.get('expiry'))
            price=_number(r.get('price'))
            if (key not in MCX_CONTRACTS or not day or not expiry or
                not day<=today or day<today-timedelta(days=180) or
                expiry<day or expiry>day+timedelta(days=550) or
                price is None or not 0<price<10_000_000 or
                r.get('symbol')!=MCX_CONTRACTS[key]['symbol'] or
                r.get('source')!='AUTHENTICATED_MCX_BROKER_MAPPED_NOT_EXCHANGE_CERTIFIED'):
                continue
            valid.append({'key':key,'symbol':r['symbol'],'date':day,'expiry':expiry,
                  'price':price,'previous_close':None,'volume_lots':None,
                  'open_interest_lots':None,'file':None,'source':r['source'],
                  'mapping_fingerprint':r.get('mapping_fingerprint')})
        return valid
    except (ValueError,TypeError,OSError):return []


def _save_broker_rows(cfg, rows):
    if cfg is None or not rows:return
    path=Path(cfg.cache_dir)/'mcx_authorized_broker_history.json'
    path.parent.mkdir(parents=True,exist_ok=True)
    # Keep the rolling 180-day same-contract history. A short upstream
    # response must not erase yesterday's dated broker observations.
    merged={(r['key'],r['expiry'],r['date']):r
            for r in _cached_broker_rows(cfg,ist_now().date())}
    for row in rows:
        merged[(row['key'],row['expiry'],row['date'])]=row
    ordered=sorted(merged.values(),key=lambda r:(r['date'],r['key'],r['expiry']),reverse=True)[:1600]
    data=[{**r,'date':r['date'].isoformat(),'expiry':r['expiry'].isoformat()} for r in ordered]
    tmp=path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data,allow_nan=False),encoding='utf-8')
    tmp.replace(path)


INDIA_VALUE_CHAIN_NOTES={
    'gold':{'cost_exposed':['Jewellery manufacturers','Jewellery retail'],'producer_exposed':['Gold-linked financing and bullion holdings'],
            'caveat':'Jewellery stock margins depend on inventory method, hedging and pass-through.'},
    'silver':{'cost_exposed':['Solar cell and electronics manufacturers'],'producer_exposed':['Silver-linked holdings'],
              'caveat':'Physical silver sourcing, hedges and paste loading may differ from exchange contracts.'},
    'copper':{'cost_exposed':['Wires and cables','Transformers and electrical equipment'],'producer_exposed':['Copper mining/refining'],
              'caveat':'Commodity moves do not equal issuer profit changes; treatment charges and pass-through matter.'},
    'aluminium':{'cost_exposed':['Automotive and packaging','Electrical conductors'],'producer_exposed':['Primary aluminium producers'],
                 'caveat':'Alumina and power costs and domestic premiums are independent drivers.'},
    'crude_oil':{'cost_exposed':['Oil marketing companies','Aviation','Paints and petrochemicals'],
                 'producer_exposed':['Upstream oil exploration'],
                 'caveat':'MCX INR crude is NOT Brent USD or actual Indian landed/imported crude cost.'},
    'natural_gas':{'cost_exposed':['City gas distributors','Fertilizer manufacturers'],
                   'producer_exposed':['Domestic gas producers'],
                   'caveat':'MCX natural gas futures are NOT Indian APM gas or Asian LNG import contracts.'},
    'steel_rebar':{'cost_exposed':['Construction contractors','Fabrication and EPC'],
                   'producer_exposed':['Domestic steel mills'],
                   'caveat':'MCX steel rebar is NOT international/Indian HRC or verified steel-mill realisation.'},
}


def india_value_chain_annotations(commodities):
    """Source-tagged *qualitative* transmission notes, never USD factor shocks."""
    notes=[]
    for key,look in INDIA_VALUE_CHAIN_NOTES.items():
        row=commodities.get(key) or {}
        pct=row.get('change_1d_pct')
        recent=bool(row.get('qualifies_for_dated_coverage',False))
        direction=('UP' if pct>0 else 'DOWN' if pct<0 else 'FLAT') if pct is not None and recent else 'UNAVAILABLE'
        notes.append({'commodity':key,'observed_1d_direction':direction,
           'observed_1d_pct':pct if recent else None,
           'possible_input_cost_exposure':look['cost_exposed'],
           'possible_producer_exposure':look['producer_exposed'],
           'caveat':look['caveat'],'evidence':'DATED_OPERATOR_OR_BROKER_CONTRACT' if recent else 'UNAVAILABLE',
           'predictive_trade_signal':False})
    return notes


def mcx_snapshot(cfg=None, *, root: Path|None=None, today: date|None=None, broker: bool=False):
    """No network by default; status endpoint is safe to poll. No order permissions."""
    today=today or ist_now().date()
    root=Path(root) if root else Path(__file__).resolve().parents[1]/'data'/'mcx_import'
    observations=[];errors=[];read_files=0
    if root.is_dir() and not root.is_symlink():
        # A directory with many old archives must not hide the most recently
        # imported exchange file merely because its name sorts last.
        candidates=list(root.glob('*.csv'))
        def safe_import_mtime(path):
            try:
                return path.stat().st_mtime if not path.is_symlink() else -1
            except OSError:
                return -1  # Another process removed/unmounted a file mid-refresh.
        candidates.sort(key=lambda p: (safe_import_mtime(p),p.name),reverse=True)
        for p in candidates[:MAX_IMPORT_FILES]:
            read_files+=1
            rows,err=_read_bhavcopy_file(p,today)
            observations.extend(rows)
            if err:errors.append({'file':p.name,'reason':err})
        if len(candidates)>MAX_IMPORT_FILES:
            errors.append({'file':'*','reason':'IMPORT_FILE_LIMIT_EXCEEDED_NEWEST_ONLY',
                           'skipped':len(candidates)-MAX_IMPORT_FILES})
    observations.extend(_cached_broker_rows(cfg,today))
    broker_diag={}
    if broker:
        br,broker_diag=_read_broker_observations(cfg,today)
        if br:
            try:_save_broker_rows(cfg,br)
            except (OSError,TypeError,ValueError) as exc:
                broker_diag['_cache']='SAVE_'+type(exc).__name__
            observations.extend(br)
    grouped=defaultdict(list)
    for r in observations:grouped[r['key']].append(r)
    results={};fresh=0;authenticated=0
    for key,spec in MCX_CONTRACTS.items():
        group=grouped[key]
        selected=None
        if group:
            # Prefer a currently unexpired contract even if the imported file
            # contains a more recent settlement for a different, expired series.
            # An expired historical contract is displayed only as diagnostic EOD.
            active=[r for r in group if r['expiry']>=today]
            candidates=active if active else group
            # Previously authenticated cache rows are not automatically
            # qualified after the mapped contract has been disabled or changed.
            qualified=[r for r in candidates if
                       (_broker_row_current(r) if r['source'].startswith('AUTHENTICATED_')
                        else r.get('volume_lots') is not None and r['volume_lots']>0)]
            if qualified:
                candidates=qualified
            recent_date=max(r['date'] for r in candidates)
            choices=[r for r in candidates if r['date']==recent_date]
            # Prefer the broker-sourced close where mapped, then the most
            # liquid of the nearest three expiries; identity is exact expiry.
            expiries=sorted({r['expiry'] for r in choices})[:3]
            eligible=[r for r in choices if r['expiry'] in expiries]
            eligible.sort(key=lambda r:(
                r['source'].startswith('AUTHENTICATED_'),r['volume_lots'] or 0,
                -r['expiry'].toordinal(),str(r.get('file') or '')),reverse=True)
            selected=eligible[0]
        if not selected:
            results[key]={**spec,'status':'MISSING','price':None,'asof':None,'expiry':None,
                          'quote_unit':spec['unit'],'trusted_live':False,'change_1d_pct':None}
            continue
        days=(today-selected['date']).days
        # Only within same exact expiry contract can we calculate prior/session returns.
        # Same contract & session may be present in several imported CSVs.
        # Contradictory settlements are not silently arbitrated by file order.
        same_session=[r for r in group if r['expiry']==selected['expiry']
                      and r['date']==selected['date'] and
                      (not r['source'].startswith('AUTHENTICATED_') or _broker_row_current(r))]
        conflicting_close=any(
            abs(r['price']/selected['price']-1)>0.005 for r in same_session)
        # Only a same-source, same-expiry earlier observation may substitute
        # for missing PCP. Do not blend operator settlement with broker closes.
        prior=selected['previous_close']
        if prior is None:
            hist=[r for r in group if r['expiry']==selected['expiry']
                  and r['source']==selected['source'] and r['date']<selected['date']
                  and (not r['source'].startswith('AUTHENTICATED_') or
                       r.get('mapping_fingerprint')==selected.get('mapping_fingerprint'))]
            hist.sort(key=lambda r:(r['date'],r['volume_lots'] or 0,str(r.get('file') or '')),reverse=True)
            if hist and (selected['date']-hist[0]['date']).days<=5:
                prior=hist[0]['price']
        raw_pct=(selected['price']/prior-1)*100 if prior and prior>0 else None
        # A daily jump this large is more likely an erroneous PCP, unit or
        # contract mapping. Retain the quote for investigation, not the move.
        abnormal_change=bool(raw_pct is not None and abs(raw_pct)>40)
        change=(round(raw_pct,3) if raw_pct is not None
                and not abnormal_change and not conflicting_close else None)
        broker_source=selected['source'].startswith('AUTHENTICATED_')
        broker_mapping_current=_broker_row_current(selected) if broker_source else False
        status='BROKER_DATED' if broker_source else 'IMPORTED_EOD'
        expired=selected['expiry']<today
        no_trades=selected['volume_lots']==0
        missing_volume=selected['volume_lots'] is None and not broker_source
        if broker_source and not broker_mapping_current:status='UNVERIFIED_BROKER_MAPPING_'+status
        if no_trades:status='NO_TRADES_'+status
        if missing_volume:status='UNVERIFIED_VOLUME_'+status
        if conflicting_close:status='CONFLICTING_CLOSE_'+status
        if abnormal_change:status='ABNORMAL_DAILY_CHANGE_'+status
        if expired:status='EXPIRED_'+status
        if days>MAX_OBSERVATION_AGE:status='STALE_'+status
        eligible_fresh=(days<=MAX_OBSERVATION_AGE and not expired
                        and not no_trades and not missing_volume
                        and not conflicting_close and not abnormal_change
                        and (not broker_source or broker_mapping_current))
        if eligible_fresh:fresh+=1
        if selected['source'].startswith('AUTHENTICATED_') and eligible_fresh:authenticated+=1
        results[key]={**spec,'status':status,'price':round(selected['price'],4),
            'quote_unit':spec['unit'],'asof':selected['date'].isoformat(),
            'age_calendar_days':days,'expiry':selected['expiry'].isoformat(),
            'contract':selected['symbol']+' '+selected['expiry'].isoformat(),
            'source':selected['source'],'file':selected['file'],
            'volume_lots':selected['volume_lots'],'open_interest_lots':selected['open_interest_lots'],
            'change_1d_pct':change,'trusted_live':False,
            'provenance_verified':broker_mapping_current,
            'roll_adjusted':False,'contract_expired':expired,
            'close_conflict':conflicting_close,'abnormal_daily_change':abnormal_change,
            'volume_verified_positive':bool(selected['volume_lots'] is not None and selected['volume_lots']>0),
            'qualifies_for_dated_coverage':eligible_fresh,
            'warning':'Imported/broker daily contract quote; not an executable live tick or USD benchmark.'}
    return {'mode':'MCX_INDIA_CONTRACT_QUOTES_SEPARATE_FROM_INTERNATIONAL_MACRO',
        'read_only':True,'trading_signal_eligible':False,'website_scraping_used':False,
        'provider':'OPERATOR_BHAVCOPY_AND_OPTIONAL_AUTHENTICATED_BROKER',
        'quote_count':sum(v['price'] is not None for v in results.values()),
        'dated_coverage':f'{fresh}/{len(MCX_CONTRACTS)}',
        'authenticated_broker_coverage':f'{authenticated}/{len(MCX_CONTRACTS)}',
        'files_scanned':read_files,'rows_accepted':len(observations),
        'import_directory':str(root),'errors':errors,'broker_diagnostics':broker_diag,
        'commodities':results,
        'india_value_chain_research':india_value_chain_annotations(results),
        'limitations':'Operator-supplied MCX-format files are not authenticated as exchange-origin. No automated MCX website scraping, price conversion or substitution of USD/COMEX benchmarks.'}
