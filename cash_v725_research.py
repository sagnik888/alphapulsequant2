"""AlphaPulse v7.2.7: independently verified, input-only v6.7 research adaptations.

No database, network, broker, quotes, fabricated financial statements, or orders.
All research outputs are hypotheses, not calibrated probabilities or tax advice.
Data dates are required for financial calculations; user controls assumptions.
"""
from __future__ import annotations
import math
import re
from datetime import datetime, timezone, timedelta
from typing import Any
import numpy as np

WARNING = ('RESEARCH_SCENARIO_ONLY: inputs and sources are user-supplied and not '
           'independently verified; not accounting/tax advice, trade approval, broker fills or proven alpha')
# A conservative issuer/industry guard. Input classifications are user supplied,
# not independent NSE/SEBI reference-master verification. Do not treat a string
# which merely contains BANK/FINANCE as the entire financial-sector taxonomy.
_FINANCIAL_PHRASES = (
    r"\bBANK(?:ING|S)?\b", r"\bNBFC\b", r"\bNBFCS\b",
    r"\bFINANC(?:E|ES|IAL|ING)\b", r"\bFINTECH\b",
    r"\bINSUR(?:ANCE|ER|ERS|ING)\b", r"\bREITS?\b", r"\bINVITS?\b",
    r"\bLEND(?:ING|ER|ERS)\b", r"\bCREDIT\b", r"\bMORTGAGE\b",
    r"\bMICRO[ -]?FINANCE\b", r"\bMICRO[ -]?CREDIT\b",
    r"\bBROK(?:ER(?:AGE|S|ING)?|ING)\b", r"\bCAPITAL MARKETS?\b",
    r"\bASSET MANAG(?:EMENT|ER|ERS)\b", r"\bWEALTH MANAG(?:EMENT|ER|ERS)\b",
    r"\bMUTUAL FUNDS?\b", r"\bINVESTMENT (?:TRUST|MANAGEMENT|COMPANY|HOLDINGS?)\b",
    r"\bSTOCK EXCHANGES?\b", r"\bDEPOSITOR(?:Y|IES)\b",
    r"\bPAYMENT (?:SERVICES?|BANKS?)\b", r"\bHOUSING FINANC(?:E|ING)\b",
    r"\bFACTORING\b", r"\bLEASING\b", r"\bHIRE PURCHASE\b",
)
_FINANCIAL_SECTOR_RE = tuple(re.compile(pattern) for pattern in _FINANCIAL_PHRASES)
_UNCLASSIFIED = frozenset({'', 'UNKNOWN', 'N/A', 'NA', 'OTHER', 'OTHERS', 'GENERAL',
                            'UNCLASSIFIED', 'MISC', 'MISCELLANEOUS', 'NOT AVAILABLE'})


def ensure_nonfinancial_industrial(p: dict) -> str:
    """Reject financial and unclassified *operator-labelled* issuers in FCFF/F-score.

    False negatives remain possible when an issuer is falsely described as
    industrial. Production requires an independently dated issuer master.
    """
    sector = p.get('sector')
    if not isinstance(sector, str):
        raise ValueError('classified nonfinancial sector string required')
    sector = sector.strip()
    normalized = re.sub(r'[^A-Z0-9]+', ' ', sector.upper()).strip()
    if normalized in _UNCLASSIFIED or len(normalized) < 3:
        raise ValueError('classified nonfinancial sector required, not unknown/unclassified')
    issuer = str(p.get('issuer_type', '') or '').strip()
    labels = (normalized, re.sub(r'[^A-Z0-9]+', ' ', issuer.upper()).strip())
    if any(pattern.search(label) for label in labels for pattern in _FINANCIAL_SECTOR_RE):
        raise ValueError('Industrial Beneish/Piotroski/FCFF models not applicable to financial issuer/sector')
    if issuer.upper() in ('UNKNOWN', 'UNCLASSIFIED'):
        raise ValueError('Issuer classification unverified; cannot assume industrial issuer')
    return sector


def num(x: Any, name: str, lo: float | None = None, hi: float | None = None) -> float:
    if isinstance(x, bool) or x is None:
        raise ValueError(f'{name} requires a finite numeric observation')
    try: v = float(x)
    except (TypeError, ValueError, OverflowError) as e:
        raise ValueError(f'{name} requires a finite numeric observation') from e
    if not math.isfinite(v) or lo is not None and v < lo or hi is not None and v > hi:
        raise ValueError(f'{name} is nonfinite or outside the accepted bounds')
    return v


def stamp(x: Any, name: str) -> datetime:
    if not isinstance(x,str) or not x.strip():
        raise ValueError(f'{name} requires a timezone-aware ISO 8601 timestamp')
    try: t = datetime.fromisoformat(x.strip().replace('Z','+00:00'))
    except ValueError as e: raise ValueError(f'{name}: invalid ISO 8601 timestamp') from e
    if t.tzinfo is None or t.utcoffset() is None:
        raise ValueError(f'{name}: timezone offset required')
    return t.astimezone(timezone.utc)


def financial_periods(payload: dict) -> tuple[dict,dict,dict]:
    sector=ensure_nonfinancial_industrial(payload)
    source=str(payload.get('source_document','')).strip()
    if len(source)<8: raise ValueError('source_document must identify a dated filing/financial document')
    asof=stamp(payload.get('asof'),'asof')
    curr=payload.get('current'); prev=payload.get('previous')
    if not isinstance(curr,dict) or not isinstance(prev,dict):
        raise ValueError('current and previous must be complete financial observation objects')
    # Never rewrite caller's dictionaries while normalizing numeric observations.
    curr, prev = dict(curr), dict(prev)
    t0=stamp(prev.get('published_at'),'previous.published_at')
    t1=stamp(curr.get('published_at'),'current.published_at')
    if not t0 < t1 <= asof: raise ValueError('Financial publication chronology violates as-of boundary')
    if not (stamp(prev.get('period_end'),'previous.period_end') < stamp(curr.get('period_end'),'current.period_end') <= t1):
        raise ValueError('Financial period-end chronology invalid')
    if stamp(prev.get('period_end'),'previous.period_end') > t0:
        raise ValueError('Previous filing published before its period ended')
    fiscal_spacing=(stamp(curr.get('period_end'),'current.period_end')-stamp(prev.get('period_end'),'previous.period_end')).days
    if not 300 <= fiscal_spacing <= 430:
        raise ValueError('Beneish/Piotroski annual comparables must represent adjacent annual fiscal periods')
    return curr,prev,dict(sector=sector,source_document=source,asof=asof.isoformat(),
                          issuer_classification_verified=False,
                          current_available_at=t1.isoformat(),previous_available_at=t0.isoformat())


def forensic_scenario(p: dict) -> dict:
    """Beneish 8-factor / Piotroski 9-factor (industrial) with missing-data abstention."""
    cur,pr,metadata=financial_periods(p)
    bkeys=('revenue','receivables','gross_profit','current_assets','ppe','total_assets',
           'depreciation','sga','net_income','cfo','total_debt')
    fkeys=('long_term_debt','current_liabilities','shares_out')
    for k in set(bkeys+fkeys):
        for name,d in (('current',cur),('previous',pr)):
            if k not in d: raise ValueError(f'{name}.{k}: financial observation missing')
            d[k]=num(d[k],f'{name}.{k}')
    for name,d in (('current',cur),('previous',pr)):
        for k in ('revenue','total_assets','gross_profit','ppe','current_liabilities','shares_out','depreciation'):
            if d[k]<=0: raise ValueError(f'{name}.{k}: expected positive accounting denominator')
        if d['receivables']<=0 or d['total_debt']<=0 or d['sga']<=0:
            raise ValueError(f'{name}: required Beneish ratio denominator must be positive; abstain')
        if (d['gross_profit'] > d['revenue'] or d['receivables'] > d['current_assets']
                or d['current_assets'] > d['total_assets'] or d['ppe'] > d['total_assets']
                or d['long_term_debt'] < 0 or d['long_term_debt'] > d['total_debt']):
            raise ValueError(f'{name}: incompatible financial units / economic identity')
    a0=pr['total_assets']; a1=cur['total_assets']
    prev_begin=pr.get('beginning_total_assets')
    if prev_begin is None: raise ValueError('previous.beginning_total_assets required for comparable ROA/turnover')
    prev_begin=num(prev_begin,'previous.beginning_total_assets',lo=1e-12)
    gm0=pr['gross_profit']/pr['revenue']; gm1=cur['gross_profit']/cur['revenue']
    aq0=1-(pr['current_assets']+pr['ppe'])/a0; aq1=1-(cur['current_assets']+cur['ppe'])/a1
    if aq0<=0 or aq1<=0: raise ValueError('AQI denominator / residual asset fraction invalid; no substitute 1.0')
    dsri=(cur['receivables']/cur['revenue'])/(pr['receivables']/pr['revenue'])
    gmi=gm0/gm1; aqi=aq1/aq0; sgi=cur['revenue']/pr['revenue']
    dr0=pr['depreciation']/(pr['depreciation']+pr['ppe']);dr1=cur['depreciation']/(cur['depreciation']+cur['ppe'])
    depi=dr0/dr1;sgai=(cur['sga']/cur['revenue'])/(pr['sga']/pr['revenue'])
    tata=(cur['net_income']-cur['cfo'])/a1
    levi=(cur['total_debt']/a1)/(pr['total_debt']/a0)
    m=-4.84+.92*dsri+.528*gmi+.404*aqi+.892*sgi+.115*depi-.172*sgai+4.679*tata-.327*levi
    roa1=cur['net_income']/a0; roa0=pr['net_income']/prev_begin
    cfoa=cur['cfo']/a0
    signals={
      'positive_roa':roa1>0,'positive_cfo':cfoa>0,'increasing_roa':roa1>roa0,
      'cfo_over_assets_gt_roa':cfoa>roa1,
      'decreasing_long_term_leverage':cur['long_term_debt']/a1<=pr['long_term_debt']/a0,
      'increasing_current_ratio':cur['current_assets']/cur['current_liabilities']>pr['current_assets']/pr['current_liabilities'],
      'non_diluting_share_count':cur['shares_out']<=pr['shares_out'],
      'increasing_gross_margin':gm1>gm0,
      'increasing_asset_turnover':cur['revenue']/a0>pr['revenue']/prev_begin,
    }
    return dict(status='COMPUTED',**metadata,
                beneish_m_score=round(m,5),
                beneish_screen_flag=('ELEVATED_REVIEW' if m >-1.78 else 'REVIEW' if m >-2.22 else 'LOWER_MODEL_FLAG'),
                beneish_ratios={k:round(v,5) for k,v in dict(DSRI=dsri,GMI=gmi,AQI=aqi,SGI=sgi,DEPI=depi,SGAI=sgai,TATA=tata,LEVI=levi).items()},
                piotroski_f_score=sum(signals.values()),piotroski_signals={k:int(v) for k,v in signals.items()},
                warning=WARNING, model_scope='NONFINANCIAL_COMPANIES_ONLY',release_certified=False)


def forward_dcf_scenario(p: dict) -> dict:
    """Forward FCFF model + rate grid; no inferred observations, no value forecasts as signals."""
    sector=ensure_nonfinancial_industrial(p)
    for k in ('source_document','valuation_asof'):
        if not p.get(k): raise ValueError(f'{k} required')
    stamp(p['valuation_asof'],'valuation_asof')
    if not isinstance(p['source_document'],str) or len(p['source_document'].strip())<8:
        raise ValueError('source_document must identify the financial observation')
    if stamp(p.get('fcff_available_at'),'fcff_available_at')>stamp(p['valuation_asof'],'valuation_asof'):
        raise ValueError('FCFF information published after valuation as-of')
    fcf=num(p.get('fcff_cr'),'fcff_cr',lo=1e-9)
    shares=num(p.get('shares_cr'),'shares_cr',lo=1e-9)
    net_debt=num(p.get('net_debt_cr'),'net_debt_cr')
    wacc=num(p.get('wacc_pct'),'wacc_pct',lo=5,hi=40)/100
    growth=num(p.get('growth_pct'),'growth_pct',lo=-50,hi=60)/100
    terminal=num(p.get('terminal_growth_pct'),'terminal_growth_pct',lo=-2,hi=10)/100
    years=p.get('years',5)
    if isinstance(years,bool) or not isinstance(years,int) or not 3<=years<=15: raise ValueError('years must be integer 3..15')
    if wacc-terminal<.02: raise ValueError('WACC must exceed terminal growth by >=2 percentage points')
    def calc(w,g,gt):
        f=fcf;pv=0.0
        for y in range(1,years+1):
            f*=1+g;pv+=f/(1+w)**y
        tv=(f*(1+gt)/(w-gt))/(1+w)**years
        return (pv+tv-net_debt)/shares,(tv/(pv+tv) if pv+tv else 0)
    val,tv=calc(wacc,growth,terminal)
    grid=[]
    for d in (-.01,0,.01):
        wg=wacc+d
        row={'wacc_pct':round(wg*100,2),'values':[]}
        for td in (-.005,0,.005):
            tg=terminal+td
            if wg-tg<.02: row['values'].append(dict(terminal_growth_pct=round(tg*100,2),value_per_share=None))
            else: row['values'].append(dict(terminal_growth_pct=round(tg*100,2),value_per_share=round(calc(wg,growth,tg)[0],3)))
        grid.append(row)
    return dict(status='COMPUTED',intrinsic_per_share_scenario=round(val,3),
                terminal_value_fraction=round(tv,4),terminal_dominance_warning=tv>.75,
                sensitivity=grid,source_document=p['source_document'],valuation_asof=p['valuation_asof'],
                model_scope='USER_ASSUMPTION_FCFF_NONFINANCIAL',
                issuer_classification_verified=False,nonpositive_equity_warning=val<=0,
                release_certified=False,warning=WARNING)


def annual_tax_scenario(p:dict) -> dict:
    """Itemized tax WHAT-IF, no reading broker/OMS ledger and no legislation claims.

    All tax rates and deductions are explicit caller assumptions, not embedded legal defaults.
    Negative same-bucket profits offset only within bucket, cross-bucket rules not guessed.
    """
    required=('stcg_net_inr','ltcg_net_inr','intraday_net_inr','dividends_inr',
              'stcg_tax_pct','ltcg_tax_pct','speculative_tax_pct','dividend_tax_pct',
              'ltcg_exemption_inr','tax_year','assumption_source')
    if any(x not in p for x in required): raise ValueError('Missing explicit annual tax assumptions: '+','.join(x for x in required if x not in p))
    year=p['tax_year']
    if isinstance(year,bool) or not isinstance(year,int) or not 2000<=year<=2100: raise ValueError('tax_year must be calendar/reporting year 2000..2100')
    if not isinstance(p['assumption_source'],str) or len(p['assumption_source'].strip())<8:
        raise ValueError('assumption_source required; rates are not independently verified')
    vals={k:num(p[k],k) for k in ('stcg_net_inr','ltcg_net_inr','intraday_net_inr','dividends_inr')}
    rates={k:num(p[k],k,lo=0,hi=100)/100 for k in ('stcg_tax_pct','ltcg_tax_pct','speculative_tax_pct','dividend_tax_pct')}
    exempt=num(p['ltcg_exemption_inr'],'ltcg_exemption_inr',lo=0)
    if vals['dividends_inr']<0: raise ValueError('dividends cannot be negative')
    taxable={'stcg':max(0,vals['stcg_net_inr']),
             'ltcg':max(0,vals['ltcg_net_inr']-exempt),
             'intraday':max(0,vals['intraday_net_inr']),
             'dividends':vals['dividends_inr']}
    tax={k:round(v*rates[{'stcg':'stcg_tax_pct','ltcg':'ltcg_tax_pct','intraday':'speculative_tax_pct','dividends':'dividend_tax_pct'}[k]],2) for k,v in taxable.items()}
    total=round(sum(tax.values()),2)
    pre=sum(vals.values())
    return dict(status='SCENARIO_ONLY',tax_year=year,assumption_source=p['assumption_source'],
                assumed_tax_rates_pct={k:round(v*100,4) for k,v in rates.items()},
                taxable_inr={k:round(v,2) for k,v in taxable.items()},estimated_tax_inr=tax,
                total_estimated_tax_inr=total,after_tax_cash_delta_inr=round(pre-total,2),
                unnetted_losses_inr={k:round(max(0,-v),2) for k,v in vals.items()},
                losses_not_cross_offset=True,does_not_reclassify_fifo_holding_periods=True,
                excludes_surcharge_cess_and_tds_unless_rates_include_them=True,
                disclaimer=WARNING)


def stressed_pca_scenario(p:dict) ->dict:
    """True Nifty-stress-day correlation / PCA effective independent bets.
    No surrogate index returns, no synthetic matrix and no missing-data imputation.
    rows are chronological dates, columns securities; index returns aligned to rows.
    """
    mat=p.get('returns_matrix'); bm=p.get('nifty_daily_returns'); dates=p.get('dates')
    if not isinstance(mat,list) or not 100<=len(mat)<=3000:
        raise ValueError('returns_matrix requires 100..3000 chronological daily rows')
    n=len(mat[0]) if isinstance(mat[0],list) else 0
    if not 2<=n<=40 or any(not isinstance(row,list) or len(row)!=n for row in mat):
        raise ValueError('returns_matrix must have 2..40 aligned security columns')
    if not isinstance(bm,list) or len(bm)!=len(mat): raise ValueError('nifty_daily_returns must align with security returns rows')
    if not isinstance(dates,list) or len(dates)!=len(mat): raise ValueError('dates must align with returns_matrix rows')
    times=[stamp(s,'dates[]') for s in dates]
    if any(b<=a for a,b in zip(times,times[1:])):raise ValueError('dates must be strictly chronological with no duplicates')
    for field,val in (('security_returns',mat),('nifty_returns',bm)):
        if any(isinstance(x,bool) for row in (val if field=='security_returns' else [val]) for x in row):raise ValueError(f'{field}: bool is not an observed return')
    R=np.asarray(mat,dtype=float);B=np.asarray(bm,dtype=float)
    if not np.isfinite(R).all() or not np.isfinite(B).all():raise ValueError('Incomplete/non-finite returns; no imputations')
    if np.any(R<=-1) or np.any(B<=-1):raise ValueError('Daily returns <=-100% invalid')
    if np.any(np.std(R,axis=0)<1e-10):raise ValueError('Constant security return series cannot be correlated')
    count=int(math.ceil(len(B)*.1))
    chosen=np.argsort(B,kind='stable')[:count]
    S=R[chosen]
    if np.any(np.std(S,axis=0)<1e-10):raise ValueError('Insufficient variation during Nifty stress days')
    corr=np.corrcoef(R,rowvar=False);scorr=np.corrcoef(S,rowvar=False)
    eigen=np.clip(np.linalg.eigvalsh(scorr),0,None)
    eff=float(eigen.sum()**2/np.square(eigen).sum())
    ii=np.triu_indices(n,1)
    return dict(status='COMPUTED',n_days=len(B),n_assets=n,stress_days=count,
                stressed_day_rule='WORST_10_PERCENT_OBSERVED_NIFTY_RETURNS',
                average_pairwise_correlation_normal=round(float(np.mean(corr[ii])),5),
                average_pairwise_correlation_stress=round(float(np.mean(scorr[ii])),5),
                effective_pca_bets=round(eff,4),diversification_ratio=round(eff/n,4),
                stress_period_start=times[min(chosen)].date().isoformat(),
                release_certified=False,warning=WARNING)


def oof_calibration_scenario(p: dict) -> dict:
    """Chronological held-out isotonic test with observed-label realization purge.

    An OOF classification remains *user asserted*, not independently established.
    The calibration fit sees only labels that were available strictly before the
    first holdout signal, minus the optional embargo. Validation labels must
    also have become observable by the declared evaluation cutoff.
    """
    probs=p.get('oof_probabilities');outcomes=p.get('observed_labels');times=p.get('signal_times')
    if not isinstance(probs,list) or not 80<=len(probs)<=5000 or not isinstance(outcomes,list) or len(outcomes)!=len(probs):
        raise ValueError('80..5000 aligned out-of-fold probability and outcome observations required')
    if not isinstance(times,list) or len(times)!=len(probs):
        raise ValueError('signal_times required')
    ts=[stamp(t,'signal_times[]') for t in times]
    if any(b<=a for a,b in zip(ts,ts[1:])):
        raise ValueError('Strictly increasing signal_times required')
    available=p.get('outcome_available_at',p.get('outcome_available_times'))
    if not isinstance(available,list) or len(available)!=len(ts):
        raise ValueError('outcome_available_at must be a list of one timestamp per signal; reject unverifiable label timing')
    known=[stamp(t,'outcome_available_at[]') for t in available]
    if any(resolved<signal for resolved,signal in zip(known,ts)):
        raise ValueError('Observed outcome cannot be available before its signal')
    eval_at=stamp(p.get('evaluation_asof'),'evaluation_asof')
    if any(resolved>eval_at for resolved in known):
        raise ValueError('Observed outcome unavailable as of claimed evaluation time')
    embargo=num(p.get('embargo_minutes',0),'embargo_minutes',lo=0,hi=525600)
    if any(isinstance(x,bool) for x in probs):
        raise ValueError('probabilities must be numeric, not bool')
    try: pr=np.asarray(probs,dtype=float)
    except (TypeError,ValueError,OverflowError) as exc:raise ValueError('Probabilities must be numeric') from exc
    if not np.isfinite(pr).all() or np.any((pr<0)|(pr>1)):
        raise ValueError('Probabilities must lie in [0,1]')
    if any((type(v) is not int or v not in (0,1)) for v in outcomes):
        raise ValueError('labels must be literal integers 0 or 1')
    ys=np.asarray(outcomes,dtype=float)
    split=int(len(pr)*.7)
    holdout_start=ts[split]
    eligible_cutoff=holdout_start-timedelta(minutes=embargo)
    # Purge, do NOT merely flag, every label that resolved too late.
    eligible=[i for i in range(split) if known[i]<eligible_cutoff]
    if len(eligible)<30:
        raise ValueError('Too few pre-holdout, known training outcomes after leakage purge/embargo')
    if len(set(outcomes[i] for i in eligible))<2 or len(set(outcomes[split:]))<2:
        raise ValueError('Calibration and holdout each require both observed outcome classes')
    # Weighted PAV (pool-adjacent-violators); pool identical scores before merges.
    x=pr[eligible];y=ys[eligible];ix=np.argsort(x,kind='stable')
    blocks=[]
    for xv,yv in zip(x[ix],y[ix]):
        if blocks and float(xv)==blocks[-1]['hi']:
            blocks[-1]['sum']+=float(yv);blocks[-1]['n']+=1
        else:blocks.append(dict(lo=float(xv),hi=float(xv),sum=float(yv),n=1))
        while len(blocks)>=2 and blocks[-2]['sum']/blocks[-2]['n'] > blocks[-1]['sum']/blocks[-1]['n']:
            z=blocks.pop();a=blocks[-1];a['sum']+=z['sum'];a['n']+=z['n'];a['hi']=z['hi']
    import bisect
    xs=[b['hi'] for b in blocks];outs=[b['sum']/b['n'] for b in blocks]
    calibrated=np.array([outs[min(len(outs)-1,bisect.bisect_left(xs,float(q)))] for q in pr[split:]])
    raw=float(np.mean((pr[split:]-ys[split:])**2));post=float(np.mean((calibrated-ys[split:])**2))
    return dict(status='COMPUTED',fit_count=len(eligible),purged_overlap_count=split-len(eligible),
                untouched_holdout_count=len(pr)-split,embargo_minutes=embargo,
                raw_holdout_brier=round(raw,6),isotonic_holdout_brier=round(post,6),
                holdout_brier_improvement=round(raw-post,6),
                calibration_outperformed_raw_brier=post<raw,
                calibrated_holdout_probabilities=[round(float(v),6) for v in calibrated],
                fit_end_time=ts[eligible[-1]].isoformat(),
                latest_fit_label_available_at=max(known[i] for i in eligible).isoformat(),
                holdout_start_time=holdout_start.isoformat(),evaluation_asof=eval_at.isoformat(),
                chronological_no_overlap=True,outcome_times_user_asserted_not_verified=True,
                user_asserted_oof_not_verified=True,probabilistic_edge_certified=False,warning=WARNING)

METHODS={
 'forensic-financials':forensic_scenario,
 'forward-dcf':forward_dcf_scenario,
 'annual-tax':annual_tax_scenario,
 'stressed-pca':stressed_pca_scenario,
 'oof-calibration':oof_calibration_scenario,
}


def evaluate(method:str,payload:dict)->dict:
    if method not in METHODS:raise ValueError('Unknown research-only analytic method')
    if not isinstance(payload,dict):raise ValueError('JSON object required')
    return METHODS[method](payload)
