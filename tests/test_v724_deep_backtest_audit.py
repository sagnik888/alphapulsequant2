"""v7.2.12 independent behavioral regressions: artificial test fixtures, NOT alpha evidence."""
import numpy as np
import pandas as pd
from swingscreener import engine, stats
from swingscreener.backtest import _sim
from swingscreener.intraday import next_open_same_session_returns


def _engine_fixture(n=42):
    dates = pd.bdate_range('2026-07-01', periods=n)
    def make(value): return pd.DataFrame({'TEST': np.full(n, float(value))}, index=dates)
    F = {'open':make(10), 'high':make(11), 'low':make(9), 'close':make(10.5),
         'atr14':make(1), 'turnover_cr':make(100),
         'traded':pd.DataFrame({'TEST': np.ones(n, dtype=bool)}, index=dates)}
    E = pd.DataFrame([{'i':1, 'j':0, 'setup':'BREAKOUT', 'score':88, 'grade':'A',
                       'trig':10, 'stop':8, 'target':12, 'mult':1.0, 'regime':'RISK-ON'}])
    return F, E


def test_intraday_next_open_not_same_bar_close_and_no_overnight_fills():
    idx = pd.DatetimeIndex(['2026-11-09 09:15','2026-11-09 09:30','2026-11-09 09:45',
                            '2026-11-11 09:15','2026-11-11 09:30','2026-11-11 09:45'])
    f = pd.DataFrame({'day':idx.normalize(), 'o':[100,102,104,200,202,204],
                      'c':[150,105,109,250,205,209]},index=idx)
    h = next_open_same_session_returns(f, horizons=(1,2))
    assert h[1].iloc[0] == (105/102 - 1)
    assert h[1].iloc[0] != (105/150 - 1)
    assert np.isnan(h[1].iloc[2])  # must NOT enter next session at 09:15
    assert h[2].iloc[0] == (109/102 - 1)
    assert np.isnan(h[2].iloc[1])


def test_intraday_refuses_unsorted_or_repeated_bars():
    dates=pd.DatetimeIndex(['2026-11-11 09:30','2026-11-11 09:15'])
    f=pd.DataFrame({'day':dates.normalize(),'o':[1,2], 'c':[1.2,2.2]},index=dates)
    import pytest
    with pytest.raises(ValueError,match='chronological'):
        next_open_same_session_returns(f)


def test_target_crossed_at_open_precedes_intrabar_stop_for_held_position():
    F,E=_engine_fixture()
    F['open'].iloc[3,0]=13
    F['high'].iloc[3,0]=14
    F['low'].iloc[3,0]=7  # both target and stop touched in OHLC; OPEN was already above target
    F['close'].iloc[3,0]=11
    r=engine.run(F,E,None,engine.BT())
    assert len(r['trades']) >= 1
    assert r['trades'].iloc[0]['reason']=='gap_target_open'
    assert r['trades'].iloc[0]['pnl']>0


def test_ambiguous_intrabar_trigger_before_stop_is_never_assumed():
    F,E=_engine_fixture()
    F['open'].iloc[2,0]=9
    F['high'].iloc[2,0]=12
    F['low'].iloc[2,0]=7
    r=engine.run(F,E,None,engine.BT())
    assert len(r['trades'])==0
    assert r['skipped_ambiguous_entries'][0]['reason']=='UNKNOWN_INTRABAR_TRIGGER_STOP_ORDER'
    dates=pd.bdate_range('2026-07-01',periods=4)
    d=pd.DataFrame({'open':[9,9,9,9],'high':[9,11,9,9],
                    'low':[9,7,9,9],'close':[9,9,9,9]},index=dates)
    plan=pd.DataFrame({'trigger':[10]*4,'stop':[8]*4,'target':[12]*4},index=dates)
    from types import SimpleNamespace
    trades,fired=_sim(d,[0],plan,SimpleNamespace(max_hold=4,cost_pct=0.3))
    assert not trades and fired==0


def test_unobserved_middle_position_candle_is_exposed_in_portfolio_nav():
    F,E=_engine_fixture()
    F['traded'].iloc[4,0]=False
    r=engine.run(F,E,None,engine.BT())
    assert r['nav_mark_coverage_complete'] is False
    assert r['unverified_nav_count']>0
    s=stats.summarize(r)
    assert s['performance_data_quality']=='PARTIAL_LAST_OBSERVED_PRICE_CARRY_FORWARD'
    assert 'may be biased' in s['performance_warning']


def test_no_uncorrected_bootstrap_claims_certified_alpha_or_benchmark_fills():
    F,E=_engine_fixture(n=45)
    # one position closes on target on day 3, all remaining days flat
    F['high'].iloc[3,0]=13
    F['low'].iloc[3,0]=9
    r=engine.run(F,E,None,engine.BT())
    s=stats.summarize(r)
    assert s['performance_data_quality']=='OBSERVED_POSITION_MARKS_OR_FLAT'
    # The sole IID bootstrap test cannot confer a certified alpha status.
    # A synthetic trade report is used only to exercise its statistics.
    t = r['trades'].iloc[0].to_dict()
    r['trades'] = pd.DataFrame([{**t,'entry_date':r['equity'].index[2],
                                 'exit_date':r['equity'].index[3]}]*11)
    s=stats.summarize(r)
    assert s['edge_significant'] is None
    assert isinstance(s['iid_bootstrap_lower_positive'],bool)
    incomplete=pd.Series(100.0,index=r['equity'].index)
    incomplete.iloc[5]=np.nan
    bs=stats.summarize(r,bench=incomplete)
    assert bs['benchmark_status'].startswith('INCOMPLETE')
    assert 'bench' not in bs
    assert stats.curves(r,bench=incomplete)['bench']==[]


def test_intraday_study_excludes_incomplete_last_candle(monkeypatch):
    from swingscreener import intraday
    ix = pd.date_range('2026-11-11 09:15', periods=130, freq='15min')
    d = pd.DataFrame({'open':np.full(130,100.0),'high':np.full(130,101.0),
                      'low':np.full(130,99.0),'close':np.full(130,100.0),
                      'volume':np.full(130,4000.)},index=ix)
    seen=[]
    original=intraday.next_open_same_session_returns
    def tracking(f,horizons):
        seen.append((len(f),f.index[-1]))
        return original(f,horizons)
    monkeypatch.setattr(intraday,'next_open_same_session_returns',tracking)
    # Last bar started 15:30, evaluation at 15:35; bar will end at 15:45.
    now=ix[-1] + pd.Timedelta(minutes=5)
    intraday.study({'TEST':d}, {'TEST':'up'}, asof=now)
    assert seen and seen[0][0]==129 and seen[0][1]==ix[-2]


def test_negative_or_nonfinite_slippage_and_impossible_capital_are_rejected():
    import pytest
    from swingscreener import service
    from types import SimpleNamespace
    F,E=_engine_fixture()
    bt=engine.BT()
    bt.costs.slip_base_bps=-25
    with pytest.raises(ValueError,match='slip_base_bps'):
        engine.run(F,E,None,bt)
    bt=engine.BT(initial=float('nan'))
    with pytest.raises(ValueError,match='initial'):
        engine.run(F,E,None,bt)
    cfg=SimpleNamespace(capital=1_000_000,risk_pct=.75,max_positions=10,
                        max_pos_pct=15,adv_cap_pct=2,max_heat_pct=6,max_per_sector=3,max_hold=15)
    with pytest.raises(ValueError,match='risk_pct'):
        service._bt_from(cfg,{'risk_pct':0})  # zero is not silently replaced with .75%
    with pytest.raises(ValueError,match='slip_base_bps'):
        service._bt_from(cfg,{'slip_bps':-5})
    with pytest.raises(ValueError,match='max_hold'):
        service._bt_from(cfg,{'max_hold':0})
