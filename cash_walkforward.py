"""Chronological, purged research-event evaluation for Indian cash equities.
Input outcomes require external point-in-time verification; no market data,
trades or prices are invented. Never authorizes any trading action.
"""
from __future__ import annotations
from bisect import bisect_left
from datetime import datetime, timezone, timedelta
import math
from statistics import mean
import hashlib
import json

DISCLAIMER = ('RESEARCH_ONLY_USER_SUPPLIED_EVENTS_NOT_INDEPENDENTLY_VALIDATED; '
              'no calibrated success probability or deployability certification')

# This is deliberately an evidence gate, not a performance calculator.  A
# caller can demonstrate that a research packet is complete, but the service
# never converts supplied numbers into a profitability or deployment claim.
PROFITABILITY_EVIDENCE_REQUIREMENTS = (
    'point_in_time_prices_and_corporate_actions',
    'purged_walkforward_and_sealed_holdout',
    'selection_bias_correction',
    'stressed_costs_and_slippage',
    'portfolio_nav_reconciliation',
    'long_forward_shadow_paper_track',
)


def _evidence_truth(section: object, *keys: str) -> bool:
    return isinstance(section, dict) and all(section.get(key) is True for key in keys)


def _evidence_number(section: object, key: str, minimum: float = 0.0) -> bool:
    try:
        value = float(section[key])  # type: ignore[index]
    except (KeyError, TypeError, ValueError, OverflowError):
        return False
    return math.isfinite(value) and value >= minimum


def profitability_readiness(evidence: dict | None) -> dict:
    """Assess required validation evidence without asserting profitability.

    Evidence is intentionally supplied by the operator because this process
    does not have a licensed point-in-time corporate-action or broker
    contract-note data feed.  Passing every mechanical check still requires
    independent review; no API result enables trading.
    """
    evidence = evidence if isinstance(evidence, dict) else {}
    pit = evidence.get('point_in_time_data')
    walk = evidence.get('purged_walkforward')
    selection = evidence.get('selection_correction')
    stress = evidence.get('stressed_execution')
    nav = evidence.get('portfolio_nav')
    shadow = evidence.get('shadow_paper')

    checks = {
        'point_in_time_prices_and_corporate_actions': _evidence_truth(
            pit, 'source_authenticated', 'corporate_actions_adjusted', 'as_of_timestamp_enforced'
        ),
        'purged_walkforward_and_sealed_holdout': _evidence_truth(
            walk, 'computed', 'embargo_applied', 'holdout_sealed', 'outcomes_source_authenticated'
        ),
        'selection_bias_correction': (
            _evidence_truth(selection, 'passed')
            and str(selection.get('method', '')).upper() in {
                'SPA', 'WHITE_REALITY_CHECK', 'DEFLECTED_SHARPE', 'FDR'
            }
            and _evidence_number(selection, 'variants_tested', 2)
        ) if isinstance(selection, dict) else False,
        'stressed_costs_and_slippage': (
            _evidence_truth(stress, 'broker_contract_note_reconciled', 'net_positive_after_stress')
            and _evidence_number(stress, 'cost_stress_bps', 0.01)
            and _evidence_number(stress, 'slippage_stress_bps', 0.01)
        ),
        'portfolio_nav_reconciliation': _evidence_truth(
            nav, 'cash_reconciled', 'all_positions_marked', 'corporate_actions_reconciled'
        ),
        'long_forward_shadow_paper_track': (
            _evidence_truth(shadow, 'contract_notes_reconciled', 'no_unresolved_positions')
            and _evidence_number(shadow, 'elapsed_days', 180)
            and _evidence_number(shadow, 'closed_fills', 100)
        ),
    }
    missing = [name for name in PROFITABILITY_EVIDENCE_REQUIREMENTS if not checks[name]]
    return {
        'status': 'EVIDENCE_INCOMPLETE' if missing else 'EVIDENCE_COMPLETE_INDEPENDENT_REVIEW_REQUIRED',
        'checks': checks,
        'missing_requirements': missing,
        'profitability_validated': False,
        'release_certified': False,
        'live_execution_authorized': False,
        'warning': DISCLAIMER,
    }


def _timestamp(value: str) -> datetime:
    try:
        d=datetime.fromisoformat(str(value).replace('Z','+00:00'))
    except (ValueError,TypeError) as exc:
        raise ValueError('Use offset-aware ISO 8601 event timestamps') from exc
    if d.tzinfo is None:
        raise ValueError('Event timestamps require UTC offsets')
    return d.astimezone(timezone.utc)


def purged_walkforward(events:list[dict], *, folds:int=4, embargo_days:int=1,
                       holdout_fraction:float=.2) -> dict:
    if not isinstance(events,list) or not 60<=len(events)<=10000:
        raise ValueError('Supply 60..10000 genuine dated research events')
    if isinstance(folds,bool) or type(folds) is not int or not 2<=folds<=8:
        raise ValueError('folds must be integer 2..8')
    if isinstance(embargo_days,bool) or type(embargo_days) is not int or not 0<=embargo_days<=30:
        raise ValueError('embargo_days must be integer 0..30')
    if isinstance(holdout_fraction,bool) or not isinstance(holdout_fraction,(float,int)) or not .1<=holdout_fraction<=.3:
        raise ValueError('holdout_fraction must be 0.1..0.3')
    clean=[]; ids=set()
    for i,e in enumerate(events):
        if not isinstance(e,dict):raise ValueError('Every event must be an object')
        if not {'event_id','signal_at_utc','entry_at_utc','exit_at_utc','net_result_r'}.issubset(e):
            raise ValueError('Missing event_id, signal/entry/exit timestamps or net_result_r')
        eid=str(e['event_id'])
        if not eid or len(eid)>100 or eid in ids:raise ValueError('Event IDs must be unique, nonblank and <=100 chars')
        ids.add(eid)
        signal,entry,exit_at=(_timestamp(e[k]) for k in ('signal_at_utc','entry_at_utc','exit_at_utc'))
        if not signal<entry<exit_at:raise ValueError('Every signal precedes its execution entry and exit')
        x=e['net_result_r']
        if isinstance(x,bool):raise ValueError('Invalid R-multiple')
        try:x=float(x)
        except (ValueError,TypeError,OverflowError) as exc:raise ValueError('Invalid net_result_r') from exc
        if not math.isfinite(x) or not -100<=x<=100:raise ValueError('Nonfinite or extreme net R')
        clean.append((eid,signal,entry,exit_at,x))
    clean.sort(key=lambda x:(x[1],x[0]))
    signal_times = [row[1] for row in clean]
    split = len(clean) - int(len(clean)*holdout_fraction)
    holdout_signal = signal_times[split]
    holdout_start = bisect_left(signal_times, holdout_signal)
    holdout = clean[holdout_start:]
    train_val = clean[:holdout_start]
    embargo = timedelta(days=embargo_days)
    holdout_cutoff = holdout_signal - embargo
    if len(train_val)<folds*10:raise ValueError('Insufficient non-holdout observations for folds')
    # Explicitly keep the last chronological section untouched by earlier folds.
    start=max(10,int(len(train_val)*.35))
    step=max(1,(len(train_val)-start)//folds)
    sections=[]
    for f in range(folds):
        b = bisect_left(signal_times, signal_times[start+f*step])
        e = bisect_left(signal_times, signal_times[start+(f+1)*step]) if f<folds-1 else holdout_start
        if b >= e:
            raise ValueError('Too few distinct signal times for chronological folds')
        beginning = signal_times[b]
        eligible=[r for r in train_val[:b] if r[3]<beginning-embargo]
        if len(eligible)<10:raise ValueError('Fold has too few matured non-overlapping training outcomes')
        test = [r for r in train_val[b:e] if r[3] < holdout_cutoff]
        if not test:
            raise ValueError('Fold has too few matured validation outcomes before holdout')
        sections.append({'fold':f+1,'train_events_matured':len(eligible),'test_events':len(test),
                         'purged_or_embargoed':b-len(eligible),'test_signal_first':beginning.isoformat(),
                         'test_entry_first':min(x[2] for x in test).isoformat(),
                         'validation_outcomes_purged':e-b-len(test),
                         'train_exit_last':max(x[3] for x in eligible).isoformat(),
                         'train_net_mean_r':round(mean(x[4] for x in eligible),6),
                         'test_net_mean_r':round(mean(x[4] for x in test),6),
                         'test_win_rate_pct':round(sum(x[4]>0 for x in test)/len(test)*100,3)})
    eligible_train = [r for r in train_val if r[3] < holdout_cutoff]
    sealed_payload = [(eid, signal.isoformat(), entry.isoformat(), exit_at.isoformat(), value)
                      for eid, signal, entry, exit_at, value in holdout]
    return {'status':'COMPUTED','events_supplied':len(clean),'folds':sections,
            'locked_chronological_holdout_events':len(holdout),
            'holdout_first_signal':holdout_signal.isoformat(),
            'holdout_first_entry':min(r[2] for r in holdout).isoformat(),
            'holdout_not_used_for_model_selection':True,
            'sealed_holdout_digest':hashlib.sha256(json.dumps(sealed_payload,separators=(',',':')).encode()).hexdigest(),
            'holdout_result_not_opened':True,
            'matured_training_events_before_holdout':len(eligible_train),
            'purged_from_pre_holdout':len(train_val)-len(eligible_train),
            'no_source_authentication':True,'no_independent_forward_paper_evidence':True,
            'release_certified':False,'warning':DISCLAIMER}
