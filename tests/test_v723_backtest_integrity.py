"""v7.2.12 failure-mode tests; only artificial data, no empirical alpha evidence."""
from datetime import datetime
import numpy as np
import pandas as pd
from swingscreener.panel import build_panel
from swingscreener import engine as EN, research as RS, stats as ST


def _base(n=8):
    idx=pd.bdate_range('2026-08-03',periods=n)
    def panel(x):return pd.DataFrame({'X':np.full(n,x,dtype=float)},index=idx)
    F={'open':panel(10), 'high':panel(11), 'low':panel(9.5),
       'close':panel(10.5),'atr14':panel(1), 'turnover_cr':panel(100),
       'traded':pd.DataFrame({'X':np.ones(n,dtype=bool)},index=idx)}
    E=pd.DataFrame([{'i':1,'j':0,'setup':'BREAKOUT','score':80,'grade':'A','trig':10,
                     'stop':8,'target':20,'mult':1,'regime':'RISK-ON'}])
    return F,E


def test_missing_current_bar_must_not_reuse_old_volume_or_trade():
    idx=pd.bdate_range('2026-08-03',periods=230)
    d=lambda n:pd.DataFrame({'open':np.full(n,10.), 'high':np.full(n,11.),
        'low':np.full(n,9.), 'close':np.full(n,10.5), 'volume':np.full(n,1000.)},index=idx[:n])
    P=build_panel({'CURRENT':d(230),'LAGGED':d(229)},max_ffill=3)
    assert not P['traded'].iloc[-1]['LAGGED']
    assert P['volume'].iloc[-1]['LAGGED']==0.0  # never repeat yesterday's volume
    F,E=_base()
    F['traded'].iloc[2,0]=False  # trigger is previous day's signal, fill needs today's bar
    res=EN.run(F,E,None,EN.BT())
    assert len(res['trades'])==0
    assert not res['unresolved_positions']


def test_missing_terminal_bar_does_not_fake_liquidation_or_performance():
    F,E=_base()
    F['traded'].iloc[-1,0]=False
    r=EN.run(F,E,None,EN.BT())
    assert len(r['trades'])==0
    assert r['unresolved_positions'][0]['key']=='X'
    assert r['terminal_equity_estimated']
    assert ST.summarize(r)['error']=='UNVERIFIED_TERMINAL_VALUATION'


def test_tournament_is_oos_windows_do_not_share_a_date(monkeypatch):
    idx=pd.bdate_range('2025-01-01',periods=110)
    F={'close':pd.DataFrame({'X':range(len(idx))},index=idx)}
    monkeypatch.setattr(RS,'VARIANTS',[('one',RS.ST.Params(),{})])
    monkeypatch.setattr(RS,'build_events',lambda *args,**kwargs: pd.DataFrame())
    windows=[]
    def run(f,e,reg,bt,sectors=None):
        windows.append((bt.start,bt.end));return {'trades':pd.DataFrame()}
    monkeypatch.setattr(RS.EN,'run',run)
    monkeypatch.setattr(RS,'_metrics',lambda *args,**kwargs: {'sharpe':0.0})
    out=RS.tournament(F,reg=None)
    assert len(windows)==2
    assert pd.Timestamp(windows[0][1])<pd.Timestamp(windows[1][0])
    assert out['temporal_overlap'] is False
    assert 'NOT purged' in out['validation_warning']


def test_frontend_never_invents_tournament_result_on_api_failure():
    from pathlib import Path
    html=(Path(__file__).resolve().parents[1]/'webapp'/'index.html').read_text(encoding='utf-8')
    start=html.index('async function runResearchTournament()')
    end=html.index('function renderResearchView(',start)
    runner=html[start:end]
    assert 'NO_VALIDATED_STUDY' in runner
    assert 'STATE.rsResult = null' in runner
    assert 'rsTournamentTableBody' in runner
    assert 'validatedStudy.data_policy === "REAL_ONLY"' in runner
    for fabricated in ('rank_corr: 0.74','IS_exp_R: Number','t_clustered: 3.12','nEv * 0.14', 'IS_sharpe: Number'):
        assert fabricated not in runner, f'Fabricated research metric found: {fabricated}'


def test_opening_range_historical_cache_script_does_not_pretend_to_be_stage2():
    from pathlib import Path
    src=(Path(__file__).resolve().parents[1]/'tools'/'cache_orb_diagnostic.py').read_text(encoding='utf-8')
    assert 'NOT the AlphaPulse swing strategy backtest' in src
    assert 'No intra-bar fill assumptions from same-bar signal close' in src
    assert 'gross_return_pct' in src and 'cost_bps_roundtrip' in src


def test_no_portfolio_statistics_from_unresolved_terminal_quote(monkeypatch):
    from swingscreener import service
    F,E=_base()
    F['traded'].iloc[-1,0]=False
    out=EN.run(F,E,None,EN.BT())
    prep={'E':E,'F':F,'reg':None,'sec':None,'arrays':None,'bench':None,
          'n':1,'asked':1,'coverage':{},'nse_of_key':{}}
    monkeypatch.setattr(service,'_prepare',lambda *args,**kwargs:prep)
    monkeypatch.setattr(service,'_bt_from',lambda *args,**kwargs: EN.BT())
    monkeypatch.setattr(service.EN,'run',lambda *args,**kwargs:out)
    monkeypatch.setattr(service,'load_events',lambda *args,**kwargs:{})
    result=service.backtest(cfg=object(),p={'years':2})
    assert result['error']=='UNVERIFIED_TERMINAL_VALUATION'
    assert 'summary' not in result  # frontend must not show Sharpe/PF/edge from an estimated NAV


def test_minimum_reward_risk_survives_tick_rounding():
    from swingscreener import setups, signals

    candles = pd.DataFrame({
        "high": [99.91, 249.74], "atr14": [1.01, 0.02],
        "low7": [98.771, 249.973], "swing_hi30": [110.0, 255.0],
        "atr_pct": [1.01, 0.008],
    })
    inputs = {name: candles[[name]].rename(columns={name: "X"}) for name in candles}
    code = pd.DataFrame({"X": [1, 1]})
    params = setups.Params()
    plan, valid = setups.plans(inputs, code, params)
    assert plan["trig"]["X"].tolist() == [100.01, 249.99]
    assert plan["stop"]["X"].tolist() == [98.67, 249.97]
    assert plan["target"]["X"].tolist() == [102.69, 250.05]
    assert valid["X"].tolist() == [True, True]

    setup = pd.Series(["BREAKOUT", "BREAKOUT"])
    single = signals.trade_plan(candles, setup, params)
    assert single["target"].tolist() == plan["target"]["X"].tolist()
    assert (single["rr"] >= params.min_rr).all()

    weak = setups.Params(target_r=1.8)
    assert not setups.plans(inputs, code, weak)[1]["X"].any()
    assert (signals.trade_plan(candles, setup, weak)["rr"] < weak.min_rr).all()

    capped = setups.Params(target_r=4.0, min_rr=4.0)
    capped_plan, capped_valid = setups.plans(inputs, code, capped)
    assert capped_plan["target"]["X"].iloc[1] == 250.05
    assert capped_valid["X"].tolist() == [True, False]


def test_portfolio_backtest_preserves_observation_mask(monkeypatch):
    from types import SimpleNamespace
    from swingscreener import service
    from swingscreener.config import Config

    dates = pd.bdate_range("2026-07-01", periods=35)
    candles = pd.DataFrame({
        "open": 100.0, "high": 103.0, "low": 98.0, "close": 102.0,
        "volume": 1_000_000.0,
    }, index=dates)
    pack = {"data": {"X": candles.iloc[:-1]}, "bench": candles, "vix": None}
    events = pd.DataFrame([{
        "i": len(dates) - 3, "j": 0, "setup": "BREAKOUT", "score": 80,
        "grade": "A", "trig": 101.0, "stop": 90.0, "target": 125.0,
        "mult": 1.0, "regime": "RISK-ON",
    }])
    monkeypatch.setattr(service, "_BT", {})
    monkeypatch.setattr(service, "_LAST", {"data": None})
    monkeypatch.setattr(service, "load_universe", lambda _: ([SimpleNamespace(key="X", nse="X")], {}, {}))
    monkeypatch.setattr(service, "load_sectors", lambda _: {})
    monkeypatch.setattr(service, "build_chain", lambda *_: None)
    monkeypatch.setattr(service, "get_prices", lambda *_: pack)
    monkeypatch.setattr(service.RS, "build_events", lambda *_, **__: events)
    monkeypatch.setattr(service, "load_events", lambda _: {})
    outcome = service.backtest(Config(), {"years": 2})

    assert outcome["error"] == "UNVERIFIED_TERMINAL_VALUATION"
    assert outcome["unresolved_positions"][0]["key"] == "X"


def test_forward_research_ignores_imputed_entry_and_exit_prices():
    data = {
        "open": pd.DataFrame({"X": [99.0, 100.0, 100.0, 104.0]}),
        "close": pd.DataFrame({"X": [99.0, 100.0, 100.0, 105.0]}),
        "traded": pd.DataFrame({"X": [True, True, False, True]}),
    }
    returns = RS.forward_returns(data, horizons=(1, 2))
    assert returns[1]["X"].iloc[0] == 0.0
    assert pd.isna(returns[2]["X"].iloc[0])  # imputed exit
    assert pd.isna(returns[2]["X"].iloc[1])  # imputed entry
    assert returns[1]["X"].iloc[2] == 105.0 / 104.0 - 1.0
