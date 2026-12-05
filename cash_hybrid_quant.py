"""Cash-only, research-only quantitative diagnostics adapted from the Gemini v6.7
mathematical ideas, independently hardened for AlphaPulse. Never executes orders.

All computations require caller-supplied numerical observations. They do not
retrieve or fabricate benchmark returns, financial facts, market depth, or ticks.
No diagnostic is an independently calibrated win probability or release gate.
"""
from __future__ import annotations
from itertools import combinations
import math
from statistics import NormalDist
from typing import Any
import numpy as np

DISCLAIMER = ('RESEARCH_DIAGNOSTIC_ONLY: supplied observations not independently source-verified; '
              'not calibrated trade probabilities, broker fills or proven alpha')


def _finite_vector(values: Any, *, min_len: int, max_len: int, name: str) -> np.ndarray:
    if not isinstance(values, (list, tuple)) or not min_len <= len(values) <= max_len:
        raise ValueError(f'{name} must contain {min_len}..{max_len} numeric observations')
    if any(isinstance(v, bool) for v in values):
        raise ValueError(f'{name}: boolean observations are not allowed')
    try: arr = np.array(values, dtype=float)
    except (TypeError, ValueError, OverflowError) as e: raise ValueError(f'{name}: nonnumeric input') from e
    if not np.all(np.isfinite(arr)):
        raise ValueError(f'{name}: missing/non-finite input; no silent imputation')
    return arr


def dsr(daily_returns: list[float], n_trials: int = 20, days_per_year: int = 252,
        sigma_sr_daily: float | None = None) -> dict:
    """Bailey/Lopez de Prado style DSR; all Sharpe quantities stay in daily units.

    Assumes independent daily observations for its analytic approximation.
    It cannot establish a strategy's deployability; use untouched forward samples.
    """
    r = _finite_vector(daily_returns, min_len=30, max_len=10000, name='daily_returns')
    if isinstance(n_trials, bool) or not isinstance(n_trials, int) or not 1 <= n_trials <= 100000:
        raise ValueError('n_trials must be integer 1..100000')
    if days_per_year not in (250, 252): raise ValueError('days_per_year must be 250 or 252')
    sd = float(np.std(r, ddof=1))
    if sd < 1e-12:
        return dict(status='ZERO_VARIANCE', dsr=None, pbo=None, n=len(r), evidence='INVALID', warning=DISCLAIMER)
    T = len(r); sr = float(np.mean(r)) / sd
    centered=(r-float(np.mean(r)))/sd
    skew=float(np.mean(centered**3)); kurt=float(np.mean(centered**4))
    if sigma_sr_daily is None:
        sigma_sr_daily=1/math.sqrt(T)
        assumption='HEURISTIC_ONE_OVER_SQRT_T; use empirical cross-strategy spread for better estimate'
    else:
        if isinstance(sigma_sr_daily, bool) or not math.isfinite(float(sigma_sr_daily)) or float(sigma_sr_daily)<=0:
            raise ValueError('sigma_sr_daily must be positive finite')
        assumption='USER_SUPPLIED_NOT_INDEPENDENTLY_VERIFIED'
    sig=float(sigma_sr_daily)
    norm=NormalDist()
    euler=0.5772156649015329
    null_sr=(0.0 if n_trials==1 else sig*((1-euler)*norm.inv_cdf(1-1/n_trials) +
                                         euler*norm.inv_cdf(1-1/(n_trials*math.e))))
    var=max(1e-12,1-skew*sr+((kurt-1)/4)*sr**2)
    z=((sr-null_sr)*math.sqrt(T-1))/math.sqrt(var)
    return {'status':'COMPUTED','n':T,'n_trials_declared':n_trials,
            'sharpe_daily':round(sr,6), 'sharpe_annualized':round(sr*math.sqrt(days_per_year),4),
            'null_max_sharpe_daily':round(null_sr,6), 'dsr':round(norm.cdf(z),6),
            'skew':round(skew,4), 'kurtosis':round(kurt,4),'sigma_sr_assumption':assumption,
            'daily_unit_consistency':True,'release_certified':False,'warning':DISCLAIMER}


def cscv_pbo(returns_matrix: list[list[float]], partitions: int = 8) -> dict:
    """CSCV PBO across variants; not a chronological untouched holdout."""
    if isinstance(partitions,bool) or not isinstance(partitions,int) or partitions not in (4,6,8,10):
        raise ValueError('partitions must be one of 4, 6, 8, 10 (bounded work)')
    if not isinstance(returns_matrix,list) or not 40 <= len(returns_matrix) <= 3000:
        raise ValueError('returns_matrix must have 40..3000 chronological rows')
    ncols=len(returns_matrix[0]) if isinstance(returns_matrix[0],list) else 0
    if not 2 <= ncols <= 40 or any(not isinstance(r,list) or len(r)!=ncols for r in returns_matrix):
        raise ValueError('returns_matrix must be rectangular, with 2..40 strategy columns')
    m=np.asarray(returns_matrix,dtype=float)
    if not np.all(np.isfinite(m)): raise ValueError('missing/non-finite return; no imputation')
    chunks=np.array_split(m,partitions)
    if any(len(c)<5 for c in chunks): raise ValueError('Each partition must have >=5 periods')
    ranks=[]; allparts=set(range(partitions))
    for inds in combinations(range(partitions),partitions//2):
        train=np.vstack([chunks[i] for i in inds]);test=np.vstack([chunks[i] for i in sorted(allparts-set(inds))])
        sd_tr=np.std(train,axis=0,ddof=1)
        sr_tr=np.divide(np.mean(train,axis=0),sd_tr,out=np.zeros(ncols),where=sd_tr>1e-12)
        best=int(np.argmax(sr_tr))
        sd_te=np.std(test,axis=0,ddof=1)
        sr_te=np.divide(np.mean(test,axis=0),sd_te,out=np.zeros(ncols),where=sd_te>1e-12)
        # Handle all-equal/constant strategy test performance as uninformative.
        if np.allclose(sr_te,sr_te[0],atol=1e-12):
            return {'status':'UNINFORMATIVE_EQUAL_OOS_RANKS','pbo':None,
                    'release_certified':False,'warning':DISCLAIMER}
        rank=(np.sum(sr_te < sr_te[best]) + .5*np.sum(sr_te == sr_te[best]))/ncols
        rank=float(np.clip(rank,1/(2*ncols),1-1/(2*ncols)))
        ranks.append(math.log(rank/(1-rank)))
    return {'status':'COMPUTED','pbo':round(sum(x<0 for x in ranks)/len(ranks),6),
            'n_variants':ncols,'partitions':partitions,'comparisons':len(ranks),
            'median_logit':round(float(np.median(ranks)),5), 'chronological_holdout_done':False,
            'release_certified':False,'warning':DISCLAIMER}


def triple_barrier(bars: list[dict], signal_indices: list[int], *, horizon: int = 10,
                   take_profit_pct: float = 2.0, stop_loss_pct: float = 1.0,
                   round_trip_cost_pct: float = 0.1) -> dict:
    """Long-only triple barrier. Signal closes at i; entry is NEXT bar open.

    Intrabar target+stop ties become AMBIGUOUS_STOP_FIRST and must not be
    counted as profitable. No OOF/cross-validated probability is computed.
    """
    if not isinstance(bars,list) or not 5 <= len(bars) <= 10000:
        raise ValueError('bars must contain 5..10000 genuine historical OHLC records')
    if not isinstance(signal_indices,list) or len(signal_indices)>2000 or not all(
        isinstance(i,int) and not isinstance(i,bool) for i in signal_indices):
        raise ValueError('signal_indices must be a list of integer historical bar indices')
    if not isinstance(horizon,int) or not 1<=horizon<=252: raise ValueError('horizon must be 1..252 bars')
    for name,val,low,high in [('take_profit_pct',take_profit_pct,.001,200),
                               ('stop_loss_pct',stop_loss_pct,.001,99),
                               ('round_trip_cost_pct',round_trip_cost_pct,0,20)]:
        if isinstance(val,bool) or not math.isfinite(float(val)) or not low<=float(val)<=high:
            raise ValueError(name+' outside supported range')
    clean=[]
    for b in bars:
        if not isinstance(b,dict): raise ValueError('Each bar must be an object')
        raw=[b.get(x) for x in ('open','high','low','close')]
        if any(v is None or isinstance(v,bool) for v in raw): raise ValueError('Missing OHLC')
        try: o,h,l,c=map(float,raw)
        except (ValueError,TypeError,OverflowError) as e: raise ValueError('Invalid OHLC') from e
        if not all(math.isfinite(v) and v>0 for v in (o,h,l,c)) or l>min(o,c,h) or h<max(o,c,l):
            raise ValueError('Inconsistent/non-finite OHLC')
        clean.append((o,h,l,c))
    if len(set(signal_indices)) != len(signal_indices): raise ValueError('Duplicate signal indices')
    events=[]
    for ix in sorted(signal_indices):
        if not 0<=ix<len(clean)-1: raise ValueError('Signal must precede at least one executable future bar')
        entry_i=ix+1; entry=clean[entry_i][0];tp=entry*(1+take_profit_pct/100);sl=entry*(1-stop_loss_pct/100)
        stop_risk=entry-sl
        end_i=min(len(clean)-1,entry_i+horizon-1)
        px=clean[end_i][3];exit_i=end_i;reason='TIMEOUT';ambiguous=False
        for j in range(entry_i,end_i+1):
            op,hi,lo,close=clean[j]
            # On the entry bar the open is the entry, not an exit; otherwise
            # gaps through the stop/target execute at the first available open.
            if j>entry_i and op<=sl:
                px=op;exit_i=j;reason='STOP_GAP';break
            if j>entry_i and op>=tp:
                px=op;exit_i=j;reason='TARGET_GAP';break
            hitstop=lo<=sl;hittarget=hi>=tp
            if hitstop and hittarget:
                px=sl;exit_i=j;reason='AMBIGUOUS_STOP_FIRST';ambiguous=True;break
            if hitstop:
                px=sl;exit_i=j;reason='STOP';break
            if hittarget:
                px=tp;exit_i=j;reason='TARGET';break
        net_r=((px-entry) - entry*round_trip_cost_pct/100)/stop_risk
        events.append({'signal_index':ix,'entry_index':entry_i,'exit_index':exit_i,
                       'entry':round(entry,5),'exit':round(px,5),'reason':reason,
                       'ambiguous':ambiguous,'net_r':round(net_r,5),
                       'net_win':net_r>0,'time_out_is_loss':False})
    return {'status':'COMPUTED' if events else 'NO_SIGNALS','n_events':len(events),
            'events':events,'observed_mean_net_r':round(sum(e['net_r'] for e in events)/len(events),5) if events else None,
            'calibrated_probability':None,'no_quote_path_intrabar_order_certification':True,
            'historical_only':True,'release_certified':False,'warning':DISCLAIMER}


def reverse_dcf(*, price:float, fcf_cr:float, shares_cr:float, net_debt_cr:float,
                discount_pct:float, terminal_growth_pct:float, years:int=5,
                lo_growth_pct:float=-30, hi_growth_pct:float=60) -> dict:
    """Bounded reverse DCF. Assumptions must be explicit; no default 'current rate'."""
    values=(price,fcf_cr,shares_cr,net_debt_cr,discount_pct,terminal_growth_pct,lo_growth_pct,hi_growth_pct)
    if any(isinstance(v,bool) or not math.isfinite(float(v)) for v in values):
        raise ValueError('All DCF assumptions must be finite numerical values')
    if price<=0 or fcf_cr<=0 or shares_cr<=0 or not 1<=years<=15:
        raise ValueError('Positive price, FCF and shares; years 1..15 required')
    w=discount_pct/100;g=terminal_growth_pct/100
    if not 0<w<1 or not -0.2<=g<w-0.01: raise ValueError('Terminal growth must be below WACC by at least 1%')
    if not -99<lo_growth_pct<hi_growth_pct<500: raise ValueError('Invalid growth bracket')
    def value(gr):
        f=float(fcf_cr);pv=0
        for yr in range(1,years+1):
            f*=1+gr
            pv+=f/(1+w)**yr
        pv+=f*(1+g)/(w-g)/(1+w)**years
        return (pv-net_debt_cr)/shares_cr
    low=lo_growth_pct/100;high=hi_growth_pct/100
    if not value(low)<=price<=value(high):
        return {'status':'OUTSIDE_GROWTH_BRACKET','implied_stage1_growth_pct':None,
                'lower_implied_value':round(value(low),4),'upper_implied_value':round(value(high),4),
                'release_certified':False,'warning':DISCLAIMER}
    for _ in range(75):
        mid=(low+high)/2
        if value(mid)<price:low=mid
        else:high=mid
    implied=(low+high)/2
    return {'status':'COMPUTED','implied_stage1_growth_pct':round(implied*100,4),
            'input_price':price,'years':years,'base_fcf_cr':fcf_cr,'shares_cr':shares_cr,
            'discount_pct':discount_pct,'terminal_growth_pct':terminal_growth_pct,
            'source_verified':False,'release_certified':False,'warning':DISCLAIMER}


def liquidity_impact(*,order_value_inr:float, adv60_inr:float,daily_vol_pct:float,
                     half_spread_bps:float,eta:float=0.14) -> dict:
    """Scenario cost, not a live market impact measurement or paper fill."""
    vals=(order_value_inr,adv60_inr,daily_vol_pct,half_spread_bps,eta)
    if any(isinstance(v,bool) or not math.isfinite(float(v)) for v in vals): raise ValueError('All liquidity inputs must be finite')
    if order_value_inr<=0 or adv60_inr<=0 or daily_vol_pct<0 or half_spread_bps<0 or not 0<=eta<=2:
        raise ValueError('Invalid ADV/volatility/spread inputs')
    frac=order_value_inr/adv60_inr
    impact_bps=eta*daily_vol_pct*100*math.sqrt(frac)
    total_bps=impact_bps+half_spread_bps
    return {'status':'SCENARIO_ONLY','participation_pct_adv':round(frac*100,4),
            'sqrt_impact_bps':round(impact_bps,4),'total_half_spread_plus_impact_bps':round(total_bps,4),
            'estimated_impact_inr':round(order_value_inr*total_bps/10000,2),
            'paper_fill_authorized':False,'source_verified':False,'warning':DISCLAIMER}


def wilson_risk_ceiling(*,wins:int,trials:int,mean_win_r:float,mean_loss_r:float,
                        cost_r:float, base_risk_cap_pct:float=0.5,
                        portfolio_remaining_heat_pct:float=1.0) -> dict:
    """Net-payoff Wilson LCB + fractional Kelly as a RISK CEILING, not sizing advice.

    Clustered trades violate binomial independence; no automatic OMS permission.
    """
    if any(isinstance(v,bool) or not isinstance(v,int) for v in (wins,trials)):
        raise ValueError('wins/trials must be integer counts')
    if not 30<=trials<=100000 or not 0<=wins<=trials:
        raise ValueError('At least 30 valid independent-outcome observations required')
    numeric=(mean_win_r,mean_loss_r,cost_r,base_risk_cap_pct,portfolio_remaining_heat_pct)
    if any(isinstance(v,bool) or not math.isfinite(float(v)) for v in numeric):raise ValueError('Finite numerical payoff/cap inputs required')
    if mean_win_r<=0 or mean_loss_r<=0 or cost_r<0 or mean_win_r<=cost_r or not 0<=base_risk_cap_pct<=2 or not 0<=portfolio_remaining_heat_pct<=100:
        raise ValueError('Invalid net payoff or conservative cap')
    p=wins/trials;z=NormalDist().inv_cdf(.975)
    denom=1+z*z/trials
    lower=(p+z*z/(2*trials)-z*math.sqrt(p*(1-p)/trials+z*z/(4*trials*trials)))/denom
    bnet=(mean_win_r-cost_r)/(mean_loss_r+cost_r)
    break_even=1/(1+bnet)
    kelly=max(0.0,lower-(1-lower)/bnet)
    cap=min(base_risk_cap_pct,kelly*100*.5,portfolio_remaining_heat_pct)
    return {'status':'SCENARIO_ONLY','trials':trials,'observed_win_fraction':round(p,6),
            'wilson_lcb_95':round(lower,6),'net_payoff_ratio':round(bnet,5),
            'break_even_fraction':round(break_even,6),
            'risk_ceiling_pct_of_capital':round(cap,5),
            'not_a_probability_of_next_trade':True,'trade_cluster_uncertainty_not_modeled':True,
            'paper_order_authorized':False,'warning':DISCLAIMER}


def cusum_drift(realized_r:list[float],*,baseline_mean_r:float,baseline_std_r:float,
                expected_hist:list[float]|None=None,observed_hist:list[float]|None=None) -> dict:
    """Lower-sided CUSUM and optional PSI with explicit user-supplied baseline."""
    r=_finite_vector(realized_r,min_len=10,max_len=5000,name='realized_r')
    if not math.isfinite(float(baseline_mean_r)) or not math.isfinite(float(baseline_std_r)) or baseline_std_r<=0:
        raise ValueError('Valid sourced baseline mean/std in R units required')
    k=.25*baseline_std_r;limit=4*baseline_std_r;state=0.0;path=[]
    for value in r:
        state=max(0.0,state+baseline_mean_r-float(value)-k)
        path.append(round(state,5))
    psi=None
    if (expected_hist is None)!=(observed_hist is None):
        raise ValueError('Both expected and observed empirical histograms required')
    if expected_hist is not None:
        a=_finite_vector(expected_hist,min_len=2,max_len=100,name='expected_hist')
        b=_finite_vector(observed_hist,min_len=2,max_len=100,name='observed_hist')
        if len(a)!=len(b) or min(a)<=0 or min(b)<=0:raise ValueError('Matching positive histogram bin masses required')
        a=a/a.sum();b=b/b.sum();psi=float(np.sum((b-a)*np.log(b/a)))
    return {'status':'DESCRIPTIVE_MONITOR','sample_count':len(r),
            'cusum_value':round(state,5),'cusum_threshold':round(limit,5),
            'sample_breached':any(v>limit for v in path),
            'psi':None if psi is None else round(psi,5),
            'psi_over_0_25':None if psi is None else psi>.25,
            'independent_baseline_source_verified':False,'OMS_permission_changed':False,
            'warning':DISCLAIMER}


def independent_benchmarks(*,strategy_daily_returns:list[float],
                           benchmark_daily_returns:dict[str,list[float]]) -> dict:
    """Comparable supplied *independent* daily series, never strategy-return multipliers.

    Caller is responsible for as-of aligned observations, costs, and constituents.
    """
    r=_finite_vector(strategy_daily_returns,min_len=30,max_len=3000,name='strategy_daily_returns')
    if not isinstance(benchmark_daily_returns,dict) or not 1<=len(benchmark_daily_returns)<=5:
        raise ValueError('Provide 1..5 real independent benchmark daily-return vectors')
    if any(x<=-1 for x in r):raise ValueError('Return below -100% invalid for long-only cash equity')
    def summary(x):
        nav=np.cumprod(1+x)
        peak=np.maximum.accumulate(np.concatenate(([1.0],nav)))
        dd=(peak[1:]-nav)/peak[1:]
        return dict(total_return_pct=round((float(nav[-1])-1)*100,4),
                    max_drawdown_pct=round(float(np.max(dd))*100,4),
                    sample_days=len(x))
    out={}
    for name,series in benchmark_daily_returns.items():
        if not isinstance(name,str) or not 1<=len(name)<=64 or not all(c.isalnum() or c in ' ._-/' for c in name):
            raise ValueError('Invalid benchmark label')
        x=_finite_vector(series,min_len=len(r),max_len=len(r),name='benchmark '+name)
        if any(x<=-1):raise ValueError('Invalid total-loss benchmark return')
        out[name]=summary(x)
        out[name]['strategy_excess_total_return_pct_vs_benchmark']=round(summary(r)['total_return_pct']-out[name]['total_return_pct'],4)
    return {'status':'SUPPLIED_SERIES_COMPARISON','strategy':summary(r),'benchmarks':out,
            'independent_benchmark_series_were_supplied':True,
            'source_and_date_alignment_verified_by_system':False,
            'data_source_certified':False,'warning':DISCLAIMER}
