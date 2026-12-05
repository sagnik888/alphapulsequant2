"""v7.0 safely merged cash-equity research: no prices, fills, or broker writes.

Features adapted from the supplied Unified Cash Equity Pro mathematical and
five-track concept. All outputs are descriptive/scenario results. This module
NEVER reads bundled historical price caches, writes financials, or places orders.
"""
from __future__ import annotations
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo
import math
from typing import Any
import equity_research_pro as fundamental
import cash_fundamental_labs as filing_facts
import cash_fee_schedule as fee_schedule

IST = ZoneInfo('Asia/Kolkata')
TRACKS = {
 'A_QUALITY':('quality','Quality Compounders','1–5 years'),
 'B_EARLY_GROWTH':('early_growth','Early Growth / Multibagger Research','2–5 years'),
 'C_VALUE_TURNAROUND':('value','Value / Cyclical Turnaround Research','3–24 months'),
 'D_SWING':(None,'Swing / Event-Driven Research','1–40 sessions'),
 'E_INTRADAY':(None,'Intraday Cash Research','Same cash-market session'),
}
SECTOR_PROFILES={
 'BANKS':('RESIDUAL_INCOME_PB',('GNPA','NNPA','CET1','credit_cost','deposit_growth')),
 'NBFC_HFC':('RESIDUAL_INCOME_PB',('AUM','CRAR','stage3_ECL','funding_cost','ALM_gap')),
 'INSURANCE':('EMBEDDED_VALUE',('VNB_margin','persistency','solvency_ratio')),
 'REIT_INVIT':('NDCF_DISTRIBUTION',('NDCF_yield','WALE','occupancy','net_debt_GAV')),
 'IT_SOFTWARE':('FCFF_DCF',('CC_revenue_growth','DSO','cash_conversion')),
 'CONSUMER_RETAIL':('FCFF_DCF',('volume_growth','same_store_sales','inventory_days')),
 'INDUSTRIALS_INFRA':('FCFF_DCF',('order_conversion','ROIC','CWIP','working_capital')),
 'PHARMA_HEALTHCARE':('PIPELINE_ADJUSTED_DCF',('regulatory_actions','RND_cash','launch_concentration')),
 'CYCLICALS_REAL_ESTATE':('MID_CYCLE_NORMALIZED',('midcycle_EBITDA','utilization','net_debt','collections')),
}
FINANCIAL_SECTORS=frozenset(('BANKS','NBFC_HFC','INSURANCE','REIT_INVIT'))

def _num(v,name, minimum=None, maximum=None):
    if isinstance(v,bool) or v is None: raise ValueError(f'{name} requires a supplied finite numeric observation')
    try: value=float(v)
    except (TypeError,ValueError,OverflowError): raise ValueError(f'{name} must be numeric') from None
    if not math.isfinite(value) or (minimum is not None and value<minimum) or (maximum is not None and value>maximum):
        raise ValueError(f'{name} outside permitted finite bounds')
    return value

def _timestamp(v, field):
    if not isinstance(v,str) or not v: raise ValueError(f'{field} requires timestamp with UTC offset')
    try: dt=datetime.fromisoformat(v.replace('Z','+00:00'))
    except ValueError: raise ValueError(f'{field} must be ISO 8601') from None
    if dt.tzinfo is None or dt.utcoffset() is None:raise ValueError(f'{field} needs a time-zone offset')
    return dt.astimezone(timezone.utc)

def sector_profile(*, sector: str, symbol: str='') ->dict:
    raw=' '.join(str(sector or '').upper().replace('&',' ').split())
    if not raw or raw in ('UNKNOWN','UNCLASSIFIED'):
        return {'symbol':symbol,'vertical':'UNCLASSIFIED','sector_verified':False,
                'industrial_forensic_supported':False,'required_fields':[], 'status':'SOURCE_SECTOR_REQUIRED'}
    tests=(('REIT_INVIT',('REIT','INVIT','INVESTMENT TRUST')),
           ('INSURANCE',('INSURANCE','INSURER','LIFE INSUR')),
           ('BANKS',('BANK','BANKING')),
           ('NBFC_HFC',('NBFC','HOUSING FINANCE','LENDING','FINANCE','CREDIT SERVICES')),
           ('IT_SOFTWARE',('SOFTWARE','INFORMATION TECHNOLOGY','IT SERVICES','SaaS')),
           ('PHARMA_HEALTHCARE',('PHARMA','HEALTH','DIAGNOSTIC','HOSPITAL','BIOTECH')),
           ('CONSUMER_RETAIL',('CONSUMER','FMCG','RETAIL','FOOD','BEVERAGES')),
           ('CYCLICALS_REAL_ESTATE',('METALS','STEEL','CEMENT','CHEMICAL','REAL ESTATE','REALTY','MINING')),
           ('INDUSTRIALS_INFRA',('CAPITAL GOODS','INDUSTRIAL','INFRA','ENGINEERING','EQUIPMENT','AUTO')))
    matched=next((kind for kind,terms in tests if any(t.upper() in raw for t in terms)),None)
    if matched is None: return {'symbol':symbol,'vertical':'UNCLASSIFIED','sector_verified':False,
                        'industrial_forensic_supported':False,'required_fields':[], 'status':'SECTOR_MAPPING_NEEDS_REVIEW'}
    model,required=SECTOR_PROFILES[matched]
    return {'symbol':str(symbol).upper(),'vertical':matched,'sector_verified':False,
            'industrial_forensic_supported':matched not in FINANCIAL_SECTORS,
            'valuation_model':model,'required_fields':list(required),
            'status':'HEURISTIC_FROM_USER_PROVIDED_SECTOR','not_a_fraud_verdict':True}

def _eligible_nonfinancial(conn, symbol: str, asof: str) -> tuple[bool, dict]:
    """Requires a separately imported, timestamped, sector-classified filing.

    A sector guessed from a ticker or a financial ratios table does NOT satisfy
    model suitability. The filing itself is still operator-declared, not certified.
    """
    cutoff = asof + 'T00:00:00+00:00'
    facts = filing_facts.select_asof(conn, symbol, cutoff)
    versions = facts['financials']
    if facts['conflicts']:
        return False, {'symbol':symbol,'reason':'SECTOR_SOURCE_CONFLICT', 'conflicts':facts['conflicts'][:3]}
    if not versions:
        return False, {'symbol':symbol,'reason':'INSUFFICIENT_SECTOR_DATA',
                       'needed':'Timestamped sector_group in imported source-linked company filing'}
    sectors={r['sector_group'] for r in versions[:3]}
    if len(sectors)!=1:
        return False,{'symbol':symbol,'reason':'SECTOR_CLASSIFICATION_CHANGED_REQUIRES_REVIEW','sectors':sorted(sectors)}
    sector=next(iter(sectors))
    if sector in filing_facts.FINANCIAL:
        return False,{'symbol':symbol,'reason':'FINANCIAL_SECTOR_SPECIALIST_REQUIRED',
                      'sector_group':sector,'required':'Bank/NBFC/insurance/REIT-specific accounting and valuation fields'}
    if sector not in filing_facts.NONFIN:
        return False,{'symbol':symbol,'reason':'UNRECOGNIZED_SECTOR', 'sector_group':sector}
    return True,{'symbol':symbol,'sector_group':sector,'sector_source':'DATED_USER_DECLARED_FILING_NOT_EXCHANGE_CERTIFIED',
                 'sector_source_hash':versions[0]['record_hash']}


def five_track_research(conn,*,asof: str,limit:int=25, price_tracks: dict | None=None)->dict:
    """Read-only cash research: independently source-gate A/B/C and D/E."""
    dt=date.fromisoformat(asof)
    if dt>datetime.now(IST).date():raise ValueError('asof must not be in the future (IST)')
    if not 1<=int(limit)<=100:raise ValueError('limit 1–100')
    out={}
    for key,(base_track,label,horizon) in TRACKS.items():
        if key in ('D_SWING','E_INTRADAY'):
            contract=(price_tracks or {}).get(key) or {}
            out[key]={'label':label,'horizon':horizon,
                'status':contract.get('status','MISSING_AUTHENTICATED_PRICE_EVENT_DATA'),
                'candidates':contract.get('candidates',[])[:limit],
                'requirements':contract.get('requirements','Run a source-timestamped completed-bar scanner; do not substitute a historical price cache'),
                'source_readiness':contract.get('source_readiness','NO_CURRENT_VALIDATED_PRICE_EVENT'),
                'not_order_eligible':True}
            continue
        styles=('value','turnaround') if key=='C_VALUE_TURNAROUND' else (base_track,)
        combined={}; conflicts=[]; missing=[]
        for style in styles:
            # Filter *after* examining a wider independent research pool; never
            # let an ineligible top-k sector crowd out eligible issuers.
            data=fundamental.rank(conn,asof,style,3226)
            conflicts.extend(data['source_conflicts']);missing.extend(data['insufficient'])
            for candidate in data['results']:
                symbol=candidate['symbol'];passed,sector=_eligible_nonfinancial(conn,symbol,asof)
                if not passed:
                    missing.append(sector);continue
                if symbol in combined:
                    prior=combined[symbol]
                    prior['research_styles'].append(style)
                    prior['heuristic_score_0_100']=max(prior['heuristic_score_0_100'],candidate['heuristic_score_0_100'])
                else:
                    combined[symbol]={**candidate,**sector,'research_styles':[style],
                                      'sector_appropriate_score':True}
        rows=sorted(combined.values(),key=lambda x:(-x['heuristic_score_0_100'],x['symbol']))[:limit]
        out[key]={'label':label,'horizon':horizon,
                  'status':'SECTOR_GATED_USER_DECLARED_FINANCIAL_RESEARCH' if rows else 'NO_SECTOR_ELIGIBLE_DATED_FINANCIALS',
                  'candidates':rows,'conflicts':len(conflicts),
                  'excluded_count':len({(x.get('symbol'),x.get('reason')) for x in missing if x.get('reason')}),
                  'excluded_preview':missing[:15]}
    return {'ok':True,'release':'7.1.0','architecture':'CASH_EQUITY_FIVE_TRACK_RESEARCH_NO_DERIVATIVES',
            'asof_exclusive':asof,'tracks':out,'data_provenance':'OPERATOR_IMPORTED_DATE_DECLARED_NOT_EXCHANGE_CERTIFIED',
            'live_quotes_attested':False,'paper_orders_changed':False,
            'calibrated_win_rate':None,'multibagger_probability':None,
            'limitations':['Sector suitability is required for A/B/C; financial-sector factors need separate specialist engines',
                           'D/E price-event provenance is independent of paper execution and never authorizes an order',
                           'Financial asof is user-declared; not exchange-broadcast certified',
                           'Heuristic scores are not calibrated success probabilities']}

# Exactly the same effective-dated charge calculation is used for cash-paper
# fees and research scenarios. Custom scenario rates never mutate the account.
DEFAULT_RATES = fee_schedule.default_rates()

def cost_scenario(p:dict)->dict:
    if not isinstance(p,dict):raise ValueError('Expected cash scenario JSON object')
    allowed={'qty','entry_price','exit_price','producttype','exchange','rates','half_spread_bps','impact_bps'}
    if set(p)-allowed:raise ValueError('Unsupported cost fields: '+','.join(sorted(set(p)-allowed)))
    qty=_num(p.get('qty'),'qty',1,1_000_000)
    if qty!=int(qty):raise ValueError('qty must be whole shares')
    entry=_num(p.get('entry_price'),'entry_price',0.01,1e9)
    exit_price=_num(p.get('exit_price'),'exit_price',0.01,1e9)
    product=str(p.get('producttype','DELIVERY')).upper()
    exchange=str(p.get('exchange','NSE')).upper()
    if product not in ('DELIVERY','CNC','INTRADAY','MIS') or exchange not in ('NSE','BSE'):
        raise ValueError('Only NSE/BSE cash DELIVERY/CNC/INTRADAY/MIS scenarios supported')
    supplied=p.get('rates') or {}
    if not isinstance(supplied,dict) or set(supplied)-set(fee_schedule.default_rates()):
        raise ValueError('Unknown cost schedule field')
    rates=fee_schedule.default_rates()
    rates.update({k:_num(v,k,0,100 if 'pct' in k else 1e6) for k,v in supplied.items()})
    spread=_num(p.get('half_spread_bps',0),'half_spread_bps',0,5000)
    impact=_num(p.get('impact_bps',0),'impact_bps',0,5000)
    buy=fee_schedule.calculate_leg('BUY',int(qty),entry,product,exchange,rates)
    sell=fee_schedule.calculate_leg('SELL',int(qty),exit_price,product,exchange,rates)
    def present(item):
        c=item['components']
        return {'turnover_inr':item['turnover'],'stt_inr':c['stt'],'stamp_inr':c['stamp'],
            'exchange_inr':c['exchange'],'sebi_inr':c['sebi'],'brokerage_inr':c['brokerage'],
            'dp_inr':c['dp'],'gst_inr':c['gst'],'estimated_fees_inr':item['total']}
    fee=buy['total']+sell['total']
    friction=(entry+exit_price)*qty*(spread+impact)/10000
    gross=(exit_price-entry)*qty
    return {'ok':True,'instrument':'INDIAN_CASH_EQUITY_ONLY','producttype':'MIS' if product in ('MIS','INTRADAY') else 'DELIVERY',
        'exchange':exchange,'quantity':int(qty),'entry':present(buy),'exit':present(sell),
        'gross_pnl_inr':round(gross,2),'estimated_fees_inr':round(fee,2),
        'modeled_spread_and_impact_inr':round(friction,2),
        'net_pnl_scenario_inr':round(gross-fee-friction,2),
        'schedule_id':buy['schedule_id'],'schedule_effective_from':buy['schedule_effective_from'],
        'rates_pct_or_inr':rates,'source':'SHARED_EFFECTIVE_DATED_PAPER_ESTIMATE_NOT_CONTRACT_NOTE',
        'is_actual_contract_note':False,'includes_exchange_fill_or_clearing_confirmation':False,
        'paper_ledger_unchanged':True,'note':'Same calculator as paper OMS, with optional scenario overrides; not a broker contract note. No order or quote created.'}

def pead_scenario(p:dict)->dict:
    """Earnings drift from user-supplied evidence only. No historical lookahead, no auto trade."""
    if not isinstance(p,dict):raise ValueError('Expected JSON object')
    sym=str(p.get('symbol') or '').upper().strip()
    if not sym or len(sym)>32 or not all(c.isalnum() or c in '&_-' for c in sym):raise ValueError('Valid cash symbol required')
    pub=_timestamp(p.get('public_at'), 'public_at')
    decision=_timestamp(p.get('decision_at'), 'decision_at')
    if pub>datetime.now(timezone.utc)+timedelta(minutes=1):raise ValueError('Cannot use future filings')
    if decision<pub:raise ValueError('Decision predates filing publication (lookahead)')
    actual=_num(p.get('actual_operating_earnings'),'actual_operating_earnings',-1e12,1e12)
    expected=_num(p.get('expected_operating_earnings'),'expected_operating_earnings',-1e12,1e12)
    sigma=_num(p.get('surprise_std'),'surprise_std',0.00000001,1e12)
    stock_ret=_num(p.get('day1_stock_return_pct'),'day1_stock_return_pct',-100,1000)
    bench_ret=_num(p.get('day1_benchmark_return_pct'),'day1_benchmark_return_pct',-100,1000)
    beta=_num(p.get('beta'),'beta',-10,10)
    volume=_num(p.get('day1_volume_ratio'),'day1_volume_ratio',0,1e6)
    sue=(actual-expected)/sigma
    abnormal=stock_ret-beta*bench_ret
    # Same-day filing after exchange close cannot be processed before next session;
    # this is only a session-eligibility *warning*, NOT an exchange calendar.
    local=pub.astimezone(IST)
    after_close=local.weekday()>=5 or (local.hour,local.minute)>=(15,30) or (local.hour,local.minute)<(9,15)
    candidate=sue>=1.5 and abnormal>=2 and volume>=2.5
    return {'ok':True,'symbol':sym,'public_at_utc':pub.isoformat(),'decision_at_utc':decision.isoformat(),
            'standardized_operating_surprise':round(sue,4),'abnormal_day1_return_pct':round(abnormal,4),
            'volume_ratio_adv20':round(volume,3),'threshold_candidate':candidate,
            'release_in_closed_session':after_close,'availability':'USER_SUPPLIED_PUBLICATION_TIME_NOT_EXCHANGE_VERIFIED',
            'signal_is_executable':False,'trade_triggered':False,'no_same_bar_lookahead_claim':True,
            'requires_exchange_holiday_calendar':True,
            'note':'Research hypothesis only. A day-1 return observed after announcement cannot be used at announcement-time entry.'}

def regime_scenario(p:dict)->dict:
    if not isinstance(p,dict):raise ValueError('Expected JSON object')
    required=('index_close','sma50','sma200','breadth50_pct','breadth200_pct','vix_spot','vix_3m','pairwise_corr60')
    missing=[k for k in required if k not in p]
    if missing:raise ValueError('All observed regime inputs required: '+','.join(missing))
    timestamp=_timestamp(p.get('observed_at'),'observed_at')
    purpose=str(p.get('purpose','CURRENT')).upper()
    if purpose not in ('CURRENT','HISTORICAL_REPLAY'):
        raise ValueError('purpose must be CURRENT or HISTORICAL_REPLAY')
    max_age=_num(p.get('max_age_minutes',60),'max_age_minutes',1,1440)
    age_minutes=(datetime.now(timezone.utc)-timestamp).total_seconds()/60

    if timestamp>datetime.now(timezone.utc)+timedelta(minutes=1):raise ValueError('Regime time is in the future')
    vals={k:_num(p[k],k,0 if k not in ('pairwise_corr60',) else -1,
                    100 if 'pct' in k or k.startswith('vix') else (1 if k=='pairwise_corr60' else 1e8)) for k in required}
    close=vals['index_close']; s50=vals['sma50'];s200=vals['sma200'];br50=vals['breadth50_pct'];vix=vals['vix_spot']
    if min(close,s50,s200,vals['vix_3m'])<=0:raise ValueError('Positive index, SMA and VIX term observations required')
    backwardation=vix/vals['vix_3m']>1.05
    shock=bool(p.get('macro_event_48h',False))
    if not isinstance(p.get('macro_event_48h',False),bool):raise ValueError('macro_event_48h must be boolean')
    if vix>=23 or (backwardation and vals['pairwise_corr60']>=0.55):state,mult='HIGH_VOL_STRESS',0.25
    elif shock and vix>=17.5:state,mult='UNCERTAIN',0.5
    elif close>s50>s200 and br50>=52:state,mult='TREND_UP',1.0
    elif close<s200 and br50<40:state,mult='TREND_DOWN',0.4
    else:state,mult='RANGE',0.75
    stale=age_minutes>max_age
    status='HISTORICAL_REPLAY' if purpose=='HISTORICAL_REPLAY' else ('STALE_FOR_CURRENT_DECISION' if stale else 'CURRENT_RESEARCH_OBSERVATION')
    return {'ok':True,'status':status,'purpose':purpose,'age_minutes':round(age_minutes,1),
            'max_age_minutes':max_age,'stale_for_current_decision':stale,
            'current_decision_eligible':purpose=='CURRENT' and not stale,
            'state':state if purpose=='HISTORICAL_REPLAY' or not stale else None,'illustrative_risk_multiplier':mult if purpose=='HISTORICAL_REPLAY' or not stale else None,'observed_at':timestamp.isoformat(),
            'inputs':vals,'vix_backwardation':backwardation,'source':'USER_SUPPLIED_NOT_INDEPENDENTLY_ATTESTED',
            'model_is_calibrated':False,'automatically_changes_paper_rms':False,
            'trade_permissions_unchanged':True,'confidence_probability':None}

def insider_event_scenario(p:dict)->dict:
    """Adapted from Unified SAST prompt: a dated, USER-declared event hypothesis."""
    if not isinstance(p,dict):raise ValueError('Event requires JSON object')
    sym=str(p.get('symbol') or '').upper().strip()
    if not sym or len(sym)>32 or not all(c.isalnum() or c in '&_-' for c in sym):raise ValueError('Cash equity symbol required')
    ref=str(p.get('source_reference') or '').strip()
    if not ref or len(ref)>512:raise ValueError('Dated filing reference required, without a fabricated URL')
    published=_timestamp(p.get('published_at'),'published_at')
    if published>datetime.now(timezone.utc)+timedelta(minutes=1):raise ValueError('Future publication cannot trigger event')
    side=str(p.get('transaction_side') or '').upper()
    mode=str(p.get('acquisition_mode') or '').upper()
    category=str(p.get('filer_category') or '').upper()
    if side not in ('BUY','SELL'):raise ValueError('BUY/SELL required')
    value=_num(p.get('value_cr'),'value_cr',0,1e6)
    share_pct=_num(p.get('paid_up_capital_pct'),'paid_up_capital_pct',0,100)
    excluded=(side!='BUY' or mode!='OPEN_MARKET_PURCHASE'
              or category not in ('PROMOTER','KMP','DIRECTOR','CEO','CFO'))
    triggered=not excluded and value>=0.5 and share_pct>0
    return {'ok':True,'symbol':sym,'published_at_utc':published.isoformat(),
            'source_reference':ref,'source_verified_by_exchange':False,
            'event_category':'PROMOTER_KMP_OPEN_MARKET_BUY_RESEARCH',
            'heuristic_candidate':triggered,'capital_percentage':share_pct,
            'transaction_value_cr':value,'not_an_executable_signal':True,
            'no_paper_ledger_change':True,
            'reason':'Eligible buy hypothesis' if triggered else 'Not a qualifying open-market insider cash purchase'}


def concall_scenario(p:dict)->dict:
    """Compare explicitly dated past management forecasts against results, not a prediction."""
    if not isinstance(p,dict):raise ValueError('Concall requires JSON object')
    sym=str(p.get('symbol') or '').upper().strip()
    if not sym or len(sym)>32 or not all(c.isalnum() or c in '&_-' for c in sym):raise ValueError('Cash symbol required')
    source=str(p.get('source_reference') or '').strip()
    if not source or len(source)>512:raise ValueError('Statement source reference required')
    announced=_timestamp(p.get('latest_published_at'),'latest_published_at')
    if announced>datetime.now(timezone.utc)+timedelta(minutes=1):raise ValueError('Future result cannot be scored')
    planned=p.get('guidance_growth_pct');realized=p.get('actual_growth_pct')
    if not isinstance(planned,list) or not isinstance(realized,list) or len(planned)!=len(realized) or not 6<=len(planned)<=40:
        raise ValueError('Six or more matched prior-forecast/actual quarters required')
    g=[_num(v,'guidance_growth_pct',-100,1000) for v in planned]
    a=[_num(v,'actual_growth_pct',-100,1000) for v in realized]
    surprises=[x-y for x,y in zip(a,g)]
    beat=sum(x>=-.5 for x in surprises)/len(surprises)
    mae=sum(abs(x) for x in surprises)/len(surprises)
    bias=sum(surprises)/len(surprises)
    score=max(0,min(100,70*beat+30*max(0,1-mae/8)+(5 if bias>=0 else -10)))
    return {'ok':True,'symbol':sym,'quarters':len(planned),'source_reference':source,
            'source_verified_by_exchange':False,'hit_rate_pct':round(100*beat,1),
            'mean_abs_error_pct':round(mae,2),'guidance_bias_pct':round(bias,2),
            'heuristic_consistency_score':round(score,1),
            'future_growth_probability':None,'paper_orders_changed':False,
            'note':'Descriptive operator-declared prior guidance vs outcome, not verified against transcripts or filing timestamps.'}
