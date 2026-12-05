"""Additional *cash equity only* point-in-time filing facts and forensic research.

User-imported source metadata is NOT independently authenticated. Exact timestamps,
statement basis, lineage and immutable revisions are retained so that an analyst
can reconcile later. No synthetic fundamental records, inferred fraud diagnosis,
return probabilities, investment advice or automatic orders are produced.
"""
from __future__ import annotations
import csv
from datetime import datetime, timezone
from hashlib import sha256
import io
import json
import math
import re
import sqlite3

FIELD_NAMES=(
 'revenue_cr','net_income_cr','cfo_cr','total_assets_cr','total_debt_cr','current_assets_cr',
 'current_liabilities_cr','receivables_cr','gross_profit_cr','ppe_cr','depreciation_cr',
 'sga_cr','shares_cr','free_cash_flow_cr','cash_cr','eps_inr','roce_pct','roe_pct',
 'market_cap_cr','pe','promoter_pledge_pct','contingent_liabilities_cr',
 'inventory_cr','ebitda_cr','interest_expense_cr','operating_profit_cr',
 'book_value_cr','gnpa_pct','nnpa_pct','capital_adequacy_pct','nim_pct'
)
META=('symbol','fiscal_year','sector_group','statement_basis','published_at_utc','received_at_utc','source_url','revision_id')
NONFIN={'INDUSTRIAL','NON_FINANCIAL','IT','CONSUMER','ENERGY','HEALTHCARE','UTILITIES','CYCLICAL','REAL_ESTATE','OTHER'}
FINANCIAL={'BANK','NBFC','INSURER','REIT','INVIT'}


def initialize(con:sqlite3.Connection)->None:
    con.execute('''CREATE TABLE IF NOT EXISTS cash_filing_facts (
      record_hash TEXT PRIMARY KEY, symbol TEXT NOT NULL, fiscal_year INTEGER NOT NULL,
      sector_group TEXT NOT NULL, statement_basis TEXT NOT NULL,
      published_at_utc TEXT NOT NULL, received_at_utc TEXT NOT NULL,
      source_url TEXT NOT NULL, revision_id TEXT NOT NULL,
      imported_at_utc TEXT NOT NULL, data_json TEXT NOT NULL,
      availability_class TEXT NOT NULL DEFAULT 'USER_DECLARED_NOT_VERIFIED')''')
    con.execute('CREATE INDEX IF NOT EXISTS ix_cash_filing_eligible ON cash_filing_facts(symbol,statement_basis,fiscal_year,received_at_utc)')


def _ts(value:str)->datetime:
    try:
        dt=datetime.fromisoformat(str(value).strip().replace('Z','+00:00'))
    except (TypeError,ValueError) as e:raise ValueError('Timestamps must be offset-aware ISO 8601') from e
    if dt.tzinfo is None:raise ValueError('Financial disclosure timestamps require timezone offsets')
    return dt.astimezone(timezone.utc)


def _number(raw,key):
    s=str(raw.get(key,'') or '').strip()
    if not s:return None
    try:value=float(s)
    except (ValueError,TypeError) as e:raise ValueError(f'Invalid numeric filing field {key}') from e
    if not math.isfinite(value) or abs(value)>1e13:raise ValueError(f'Out of range filing field {key}')
    return value


def parse_csv(blob:bytes, allowed_symbols:set[str], *, imported_at:datetime|None=None)->list[dict]:
    if len(blob)>7_000_000:raise ValueError('Filing CSV exceeds 7MB')
    try:content=blob.decode('utf-8-sig')
    except UnicodeDecodeError as exc:raise ValueError('UTF-8 CSV required') from exc
    reader=csv.DictReader(io.StringIO(content))
    if not reader.fieldnames or any(field not in reader.fieldnames for field in META):
        raise ValueError('Missing required columns: '+', '.join(META))
    ingested=imported_at or datetime.now(timezone.utc)
    out=[];seen=set()
    for n,row in enumerate(reader,2):
        if n>15002:raise ValueError('Maximum 15000 records per CSV')
        symbol=str(row['symbol'] or '').strip().upper().removesuffix('-EQ')
        if not re.fullmatch(r'[A-Z0-9&._-]{1,30}',symbol) or symbol not in allowed_symbols:
            raise ValueError(f'Row {n}: symbol not in approved cash research universe')
        try:fy=int(row['fiscal_year'])
        except (TypeError,ValueError):raise ValueError(f'Row {n}: invalid fiscal_year')
        if fy<2000 or fy>ingested.year+1:raise ValueError(f'Row {n}: implausible fiscal_year')
        sector=str(row['sector_group'] or '').strip().upper()
        if sector not in NONFIN|FINANCIAL:raise ValueError(f'Row {n}: specify sector_group from supported groups')
        basis=str(row['statement_basis'] or '').strip().upper()
        if basis not in ('CONSOLIDATED','STANDALONE'):raise ValueError(f'Row {n}: basis must be CONSOLIDATED/STANDALONE')
        pub=_ts(row['published_at_utc']);rcv=_ts(row['received_at_utc'])
        if pub>rcv:raise ValueError(f'Row {n}: publication later than recorded receipt')
        if pub.year<fy or rcv>ingested:raise ValueError(f'Row {n}: future publication or fiscal year mismatch')
        url=str(row['source_url'] or '').strip()
        if not re.fullmatch(r'https://[^\s]{8,500}',url):raise ValueError(f'Row {n}: source must be an explicit HTTPS link')
        rev=str(row['revision_id'] or '').strip()
        if not rev or len(rev)>100:raise ValueError(f'Row {n}: revision identifier required')
        values={k:_number(row,k) for k in FIELD_NAMES}
        if not any(x is not None for x in values.values()):raise ValueError(f'Row {n}: no actual financial metrics supplied')
        if values.get('total_assets_cr') is not None and values['total_assets_cr']<=0:raise ValueError('Assets must be positive')
        if values.get('shares_cr') is not None and values['shares_cr']<=0:raise ValueError('Shares must be positive')
        for field in ('promoter_pledge_pct','gnpa_pct','nnpa_pct','capital_adequacy_pct'):
            if values[field] is not None and not 0<=values[field]<=100:raise ValueError(f'Invalid percent {field}')
        canonical={'symbol':symbol,'fiscal_year':fy,'sector_group':sector,'statement_basis':basis,
                   'published_at_utc':pub.isoformat(),'received_at_utc':rcv.isoformat(),
                   'source_url':url,'revision_id':rev,'financial':values}
        digest=sha256(json.dumps(canonical,sort_keys=True,separators=(',',':')).encode()).hexdigest()
        if digest in seen:raise ValueError(f'Row {n}: duplicated filing revision')
        seen.add(digest)
        out.append({**canonical,'record_hash':digest,'imported_at_utc':ingested.isoformat()})
    if not out:raise ValueError('No filing records supplied')
    return out


def store(con:sqlite3.Connection,rows:list[dict])->dict:
    initialize(con);new=0
    for x in rows:
        cur=con.execute('''INSERT OR IGNORE INTO cash_filing_facts
          (record_hash,symbol,fiscal_year,sector_group,statement_basis,published_at_utc,
           received_at_utc,source_url,revision_id,imported_at_utc,data_json)
          VALUES(?,?,?,?,?,?,?,?,?,?,?)''',
          (x['record_hash'],x['symbol'],x['fiscal_year'],x['sector_group'],x['statement_basis'],
           x['published_at_utc'],x['received_at_utc'],x['source_url'],x['revision_id'],
           x['imported_at_utc'],json.dumps(x['financial'],sort_keys=True)))
        new+=cur.rowcount
    return {'received':len(rows),'new_immutable_versions':new,
            'availability':'USER_DECLARED_TIMESTAMPS_NOT_EXCHANGE_VERIFIED'}


def select_asof(con:sqlite3.Connection,symbol:str,decision_at_utc:str,basis:str='CONSOLIDATED')->dict:
    initialize(con);cutoff=_ts(decision_at_utc).isoformat()
    basis=basis.strip().upper()
    if basis not in ('CONSOLIDATED','STANDALONE'):raise ValueError('Unsupported financial statement basis')
    con.row_factory=sqlite3.Row
    rows=[dict(r) for r in con.execute('''SELECT * FROM cash_filing_facts
       WHERE symbol=? AND statement_basis=? AND published_at_utc<? AND received_at_utc<?
       ORDER BY fiscal_year DESC,received_at_utc DESC,published_at_utc DESC''',
       (symbol.upper().removesuffix('-EQ'),basis,cutoff,cutoff))]
    grouped={};conflicts=[]
    for x in rows:
        fy=x['fiscal_year'];key=(x['received_at_utc'],x['published_at_utc'])
        if fy not in grouped:grouped[fy]=[x]
        elif key==(grouped[fy][0]['received_at_utc'],grouped[fy][0]['published_at_utc']):grouped[fy].append(x)
    selected=[]
    for fy,group in sorted(grouped.items(),reverse=True):
        if len({r['record_hash'] for r in group})>1:
            conflicts.append({'fiscal_year':fy,'reason':'SAME_TIMESTAMP_DIFFERENT_FINANCIAL_REVISIONS','hashes':[r['record_hash'] for r in group]})
        else:
            x=group[0];x['financial']=json.loads(x.pop('data_json'));selected.append(x)
    return {'symbol':symbol,'decision_at_utc':cutoff,'statement_basis':basis,
            'financials':selected,'conflicts':conflicts,
            'research_certification':'PROVISIONAL_USER_SOURCE_NOT_EXCHANGE_VERIFIED',
            'unavailable_years':[c['fiscal_year'] for c in conflicts]}


def _ratio(num,den):
    if num is None or den is None or not math.isfinite(num) or not math.isfinite(den) or den==0:return None
    return num/den


def _compare(a,b):
    return int(a>b) if a is not None and b is not None else None


def _piotroski(current:dict,prior:dict)->dict:
    c=current;p=prior
    ca=c.get('total_assets_cr');pa=p.get('total_assets_cr')
    beg_a=pa if (pa is not None and math.isfinite(pa) and pa>0) else ca
    croa=_ratio(c.get('net_income_cr'),beg_a);proa=_ratio(p.get('net_income_cr'),pa)
    ccfo=c.get('cfo_cr');pcfo=p.get('cfo_cr')
    lever=_ratio(c.get('total_debt_cr'),ca);plever=_ratio(p.get('total_debt_cr'),pa)
    ccr=_ratio(c.get('current_assets_cr'),c.get('current_liabilities_cr'))
    pcr=_ratio(p.get('current_assets_cr'),p.get('current_liabilities_cr'))
    cgm=_ratio(c.get('gross_profit_cr'),c.get('revenue_cr'))
    pgm=_ratio(p.get('gross_profit_cr'),p.get('revenue_cr'))
    cat=_ratio(c.get('revenue_cr'),ca);pat=_ratio(p.get('revenue_cr'),pa)
    scores={
     'positive_roa': _compare(croa,0),
     'positive_cfo': _compare(ccfo,0),
     'improving_roa': _compare(croa,proa),
     'cfo_assets_gt_roa': _compare(_ratio(ccfo,beg_a),croa),
     'falling_debt_assets': _compare(plever,lever),
     'improving_current_ratio': _compare(ccr,pcr),
     'no_share_dilution':_compare(p.get('shares_cr'),c.get('shares_cr')) if c.get('shares_cr') is not None and p.get('shares_cr') is not None and c.get('shares_cr')!=p.get('shares_cr') else (1 if c.get('shares_cr') is not None and p.get('shares_cr') is not None else None),
     'improving_gross_margin': _compare(cgm,pgm),
     'improving_asset_turnover': _compare(cat,pat),
    }
    missing=[x for x,v in scores.items() if v is None]
    return {'score':sum(scores.values()) if not missing else None,'max_score':9,'signals':scores,
            'missing':missing,'warning':'Nonfinancial firms only. No use as a fraud verdict.'}


def _beneish(c:dict,p:dict)->dict:
    def div(a,b):return _ratio(a,b)
    rev=c.get('revenue_cr');oldrev=p.get('revenue_cr')
    def change_frac(key):return div(div(c.get(key),rev),div(p.get(key),oldrev))
    dsri=change_frac('receivables_cr')
    gmi=div(div(p.get('gross_profit_cr'),oldrev),div(c.get('gross_profit_cr'),rev))
    def quality(x):
        assets=x.get('total_assets_cr');ca=x.get('current_assets_cr');ppe=x.get('ppe_cr')
        return 1-(ca+ppe)/assets if assets and ca is not None and ppe is not None else None
    aqi=div(quality(c),quality(p))
    sgi=div(rev,oldrev)
    def depr(x):
        d=x.get('depreciation_cr');ppe=x.get('ppe_cr')
        return div(d,d+ppe) if d is not None and ppe is not None else None
    depi=div(depr(p),depr(c))
    sgai=change_frac('sga_cr')
    c_liab=(c.get('total_debt_cr') or 0)+(c.get('current_liabilities_cr') or 0) if (c.get('total_debt_cr') is not None and c.get('current_liabilities_cr') is not None) else c.get('total_debt_cr')
    p_liab=(p.get('total_debt_cr') or 0)+(p.get('current_liabilities_cr') or 0) if (p.get('total_debt_cr') is not None and p.get('current_liabilities_cr') is not None) else p.get('total_debt_cr')
    lvgi=div(div(c_liab,c.get('total_assets_cr')),
             div(p_liab,p.get('total_assets_cr')))
    tata=div(c.get('net_income_cr')-c.get('cfo_cr'),c.get('total_assets_cr')) if c.get('net_income_cr') is not None and c.get('cfo_cr') is not None else None
    vals={'DSRI':dsri,'GMI':gmi,'AQI':aqi,'SGI':sgi,'DEPI':depi,'SGAI':sgai,'LVGI':lvgi,'TATA':tata}
    missing=[k for k,v in vals.items() if v is None or not math.isfinite(v)]
    if missing:return {'m_score':None,'components':vals,'missing':missing,'warning':'Incomplete Beneish inputs; not a fraud classification'}
    score=-4.84+.920*dsri+.528*gmi+.404*aqi+.892*sgi+.115*depi-.172*sgai-.327*lvgi+4.679*tata
    return {'m_score':round(score,5),'components':{k:round(v,6) for k,v in vals.items()},'missing':[],
            'warning':'Beneish heuristic; sector/period limitations. A high M-score is NOT proof of manipulation.'}


def forensic(con:sqlite3.Connection,symbol:str,decision_at_utc:str,basis:str='CONSOLIDATED')->dict:
    snapshot=select_asof(con,symbol,decision_at_utc,basis)
    entries=snapshot['financials']
    out={**snapshot,'status':'INSUFFICIENT', 'sector_group':None,
         'piotroski':None,'beneish':None,'cash_conversion':None,'data_confidence':'USER_IMPORTED_NOT_VERIFIED',
         'qmj':None,'valuation_status':'NOT_COMPUTED'}
    if not entries:return out
    first=entries[0];out['sector_group']=first['sector_group']
    out['latest_fiscal_year']=first['fiscal_year'];out['latest_source_url']=first['source_url']
    out['latest_record_hash']=first['record_hash']
    if snapshot['conflicts'] and first['fiscal_year']<max(x['fiscal_year'] for x in snapshot['conflicts']):
        out['status']='QUARANTINED_CONFLICT';return out
    if len(entries)<2 or entries[0]['fiscal_year']-entries[1]['fiscal_year']!=1:
        out['status']='NEED_TWO_CONSECUTIVE_YEARS';return out
    c=entries[0]['financial'];p=entries[1]['financial']
    if first['sector_group'] in FINANCIAL:
        out['status']='FINANCIAL_SECTOR_SPECIALIST_REQUIRED'
        out['sector_metrics_present']={k:c.get(k) for k in ('gnpa_pct','nnpa_pct','capital_adequacy_pct','nim_pct')}
        out['sector_missing']=[k for k,v in out['sector_metrics_present'].items() if v is None]
        return out
    pi=_piotroski(c,p);m=_beneish(c,p)
    out['piotroski']=pi;out['beneish']=m
    out['cash_conversion']=_ratio(c.get('cfo_cr'),c.get('net_income_cr'))
    out['forensic_warnings']=[x for x in (
       'CFO_BELOW_REPORTED_PROFIT' if c.get('cfo_cr') is not None and c.get('net_income_cr') is not None and c['net_income_cr']>0 and c['cfo_cr']<c['net_income_cr'] else None,
       'M_SCORE_SCREEN_WARNING_NOT_FRAUD' if m.get('m_score') is not None and m['m_score']>-2.22 else None,
       'DILUTION_YEAR_OVER_YEAR' if c.get('shares_cr') is not None and p.get('shares_cr') is not None and c['shares_cr']>p['shares_cr'] else None,
       'PROMOTER_PLEDGE_REQUIRES_REVIEW' if c.get('promoter_pledge_pct') is not None and c['promoter_pledge_pct']>0 else None,
       'CONTINGENT_LIABILITY_REQUIRES_REVIEW' if c.get('contingent_liabilities_cr') is not None and c['contingent_liabilities_cr']>0 else None,
    ) if x]
    out['status']='RESEARCH_INDICATORS_AVAILABLE' if pi['score'] is not None and m['m_score'] is not None else 'PARTIAL_INDICATORS'
    return out


def multibagger_scenario(*, years:int, eps_growth_pct:float, entry_pe:float, exit_pe:float,
                        annual_dilution_pct:float=0.0, dividend_yield_pct:float=0.0)->dict:
    """Deterministic earnings/multiple/dilution scenario, NOT probability of a 2x/3x/5x."""
    for x in (eps_growth_pct,entry_pe,exit_pe,annual_dilution_pct,dividend_yield_pct):
        if not math.isfinite(x):raise ValueError('Scenario inputs must be finite')
    if not 1<=years<=10 or not -90<eps_growth_pct<=150 or not 0<entry_pe<=250 or not 0<exit_pe<=250 or not -20<annual_dilution_pct<=100 or not 0<=dividend_yield_pct<=25:
        raise ValueError('Scenario years, growth, multiples or dilution out of supported research range')
    business=(1+eps_growth_pct/100)**years
    dilution=(1+annual_dilution_pct/100)**years
    multiple=exit_pe/entry_pe
    terminal=business*multiple/dilution
    # Simplified cumulative cash dividend approximation, not reinvested or discounted.
    dividend_cash=years*dividend_yield_pct/100
    total=terminal+dividend_cash
    return {'years':years,'earnings_factor':round(business,5),'valuation_multiple_factor':round(multiple,5),
            'share_dilution_factor':round(1/dilution,5),'terminal_price_multiple':round(terminal,5),
            'assumed_dividend_cash_multiple':round(dividend_cash,5),
            'illustrative_total_multiple':round(total,5),
            'annualized_total_return_pct':round((total**(1/years)-1)*100,3) if total>0 else None,
            'reaches_2x':total>=2,'reaches_3x':total>=3,'reaches_5x':total>=5,
            'event_probability':None,'source':'OPERATOR_ASSUMPTIONS_NOT_MARKET_FORECAST',
            'limitations':['Scenario arithmetic only, not an empirical multibagger likelihood',
                           'Ignores path risk, dividends timing, corporate actions and liquidity',
                           'Stock splits and primary issuance require adjusted share counts and price history']}


def dcf_scenario(*, base_fcf_cr:float, net_debt_cr:float, shares_cr:float, discount_pct:float,
                 growth_pct:float, terminal_growth_pct:float, years:int=5)->dict:
    values=(base_fcf_cr,net_debt_cr,shares_cr,discount_pct,growth_pct,terminal_growth_pct)
    if not all(math.isfinite(x) for x in values):raise ValueError('DCF inputs must be finite')
    if not (base_fcf_cr>0 and shares_cr>0 and 1<=years<=15 and
            3<=discount_pct<=40 and -50<=growth_pct<=60 and -5<=terminal_growth_pct<discount_pct-0.5):
        raise ValueError('DCF requires positive FCF/shares, WACC above terminal growth, and bounded assumptions')
    r=discount_pct/100;g=growth_pct/100;t=terminal_growth_pct/100
    fcfs=[base_fcf_cr*(1+g)**i for i in range(1,years+1)]
    pv=sum(cf/(1+r)**i for i,cf in enumerate(fcfs,1))
    tv=fcfs[-1]*(1+t)/(r-t)
    pv_terminal=tv/(1+r)**years
    equity=pv+pv_terminal-net_debt_cr
    fair=max(0,equity/shares_cr)
    return {'illustrative_equity_value_cr':round(equity,4),'illustrative_value_per_share_inr':round(fair,4),
            'pv_explicit_fcf_cr':round(pv,4),'pv_terminal_cr':round(pv_terminal,4),
            'terminal_value_share_pct':round(100*pv_terminal/(pv+pv_terminal),3) if pv+pv_terminal else None,
            'future_fcf_cr':[round(x,4) for x in fcfs], 'probability':None,
            'classification':'OPERATOR_ASSUMPTION_DCF_NOT_PRICE_TARGET',
            'warning':'FCF normalization, cyclicality, CAPEX, dilution and sector methods require analyst verification'}
