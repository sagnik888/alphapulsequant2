"""Regression checks for defects reproduced on the original v7.2.30 archive."""
from datetime import datetime
from zoneinfo import ZoneInfo
import numpy as np
import pandas as pd
from cash_stock_decision import classify
from swingscreener import signals, quant


def valid_row(**kwargs):
    row=dict(price=100,source='yahoo',asof=datetime.now(ZoneInfo('Asia/Kolkata')).date().isoformat(),
             isTriggered=True,grade='A',setupCode='BREAKOUT',stopLoss=95,
             triggerPrice=101,target3R=113,eventDays=30,isBigSelling=False)
    row.update(kwargs)
    return row


def test_false_string_does_not_trigger_buy():
    assert classify(valid_row(isTriggered='false'))['action']=='WAIT / WATCH'
    assert classify(valid_row(is_triggered='false',isTriggered=None))['action']=='WAIT / WATCH'


def test_nonfinite_plan_never_qualifies():
    for value in (float('inf'),float('nan'),-float('inf')):
        assert classify(valid_row(target3R=value))['action']!='BUY SETUP (RESEARCH)'
        assert classify(valid_row(triggerPrice=value))['action']!='BUY SETUP (RESEARCH)'
        assert classify(valid_row(stopLoss=value))['action']!='BUY SETUP (RESEARCH)'


def test_false_string_selling_flag_does_not_override_a_real_buy():
    assert classify(valid_row(isBigSelling='false'))['action']=='BUY SETUP (RESEARCH)'
    assert classify(valid_row(isBigSelling='true'))['action']=='AVOID'


def test_breakout_confirmation_flags_never_promote_nans():
    d=pd.DataFrame({'vcp_proxy':[np.nan, np.nan],'vol3_dry':[np.nan,np.nan],
        'squeeze_recent':[np.nan,np.nan],'rsl_new_high':[np.nan,np.nan],
        'sma200_up':[np.nan,np.nan]})
    for key in ('vcp_proxy','vol3_dry','squeeze_recent','rsl_new_high','sma200_up'):
        assert not signals._confirmed_flag(d,key).any(),key
    assert not signals._confirmed_flag(d,'vcp_proxy',lag=1).any()


def test_missing_low_prices_dont_crash_swing_anchored_vwap():
    n=55
    d=pd.DataFrame({'open':[100.0]*n,'high':[101.0]*n,'low':[np.nan]*n,
      'close':[100.0]*n,'volume':[1000.0]*n,'atr10':[2.0]*n,'atr50':[2.0]*n,
      'close_pos':[.5]*n,'rvol':[1.0]*n})
    out=quant.advanced_indicators(d)
    assert out['swinglow_avwap'].isna().all()


def test_vwap_does_not_count_missing_price_volume():
    n=55
    low=np.full(n,100.0);low[22]=np.nan
    close=np.full(n,110.0);close[22]=np.nan
    high=np.full(n,112.0);high[22]=np.nan
    d=pd.DataFrame({'open':[108.0]*n,'high':high,'low':low,'close':close,
       'volume':[1000.0]*n,'atr10':[2.0]*n,'atr50':[2.0]*n,'close_pos':[.8]*n,'rvol':[1.0]*n})
    out=quant.advanced_indicators(d)
    assert np.isfinite(out['swinglow_avwap'].iloc[-1])
    assert abs(out['swinglow_avwap'].iloc[-1]-(100+112+110)/3)<1e-8


def test_nan_and_false_strings_cannot_promote_swing_horizon():
    from swingscreener.service import classify_stock_horizon_tracks
    from swingscreener.equity_cash_pro import classify_stock_horizon_tracks as cash_track
    row={'symbol':'EXAMPLE','rank':600,'price':100,'score':25,'rs_pct':25,
         'rvol':0.8,'turnover_cr':0,'stage2':np.nan,'vcp_proxy':np.nan,'vcpProxy':'false'}
    for fn in (classify_stock_horizon_tracks, cash_track):
        base=fn(row)
        assert base['horizon_track'] != 'SWING 1-40D'
        positive=fn({**row,'vcp_proxy':True})
        assert positive['horizon_track']=='SWING 1-40D'


def test_dated_macro_cache_cannot_qualify_absurd_price_or_change(monkeypatch):
    from swingscreener import macro
    today=datetime.now(ZoneInfo('Asia/Kolkata')).date()
    monkeypatch.setattr(macro,'_policy_reference',lambda *args,**kwargs:{'status':'MISSING','value':None,'change_bps':None})
    base={'status':'VALID_DELAYED_DAILY','asof':today.isoformat(),'source':'YAHOO_FINANCE_V8_DAILY'}
    state={'factor_quality':{'gold':dict(base),'usdinr':dict(base)},
           'gold_usd_oz':9e8,'gold_chg_5d_pct':10,
           'usdinr':85,'usdinr_chg_5d_pct':1e9}
    macro._macro_state_validity(state,today)
    assert 'gold' not in state['qualified_metals']
    assert 'usdinr' not in state['qualified_factors']
    assert state['factor_quality']['gold']['status']=='INVALID_CACHED_UNIT_OR_PRICE'
    assert state['factor_quality']['usdinr']['status']=='INVALID_CACHED_CHANGE_OR_HISTORY'


def test_normal_dated_cached_metal_remains_independently_eligible(monkeypatch):
    from swingscreener import macro
    today=datetime.now(ZoneInfo('Asia/Kolkata')).date()
    monkeypatch.setattr(macro,'_policy_reference',lambda *args,**kwargs:{'status':'MISSING','value':None,'change_bps':None})
    state={'factor_quality':{'gold':{'status':'VALID_DELAYED_DAILY','asof':today.isoformat()}},
           'gold_usd_oz':4000,'gold_chg_5d_pct':4}
    macro._macro_state_validity(state,today)
    assert 'gold' in state['qualified_metals']


def test_nan_pine_condition_cannot_generate_false_buy_alert():
    from swingscreener.pine_scanner import CustomPineScanner
    bars=[dict(time=f'2026-11-{i+1:02d}',open=100,high=105,low=95,
               close=100 if i<5 else 101,volume=1000) for i in range(16)]
    for expr in ('where(close>100, na, false)', 'close>100 and na'):
        code=f'indicator("NA Guard")\nbuy_signal={expr}\nplotshape(buy_signal,title="Bad")'
        res=CustomPineScanner().evaluate(bars,code)
        assert res['status']=='ok',res.get('problems')
        assert res['summary']['buy_signals']==0,(expr,res['signals'])


def test_genuine_numpy_boolean_technical_confirmations_are_preserved():
    from swingscreener.boolean_guards import confirmed_true
    d=pd.DataFrame({'vcp_proxy':pd.Series([np.bool_(False),np.bool_(True)],dtype=bool),
      'vol3_dry':pd.Series([np.bool_(True),np.bool_(False)],dtype=bool)})
    assert confirmed_true(np.bool_(True)) and not confirmed_true(np.bool_(False))
    assert signals._confirmed_flag(d,'vcp_proxy').tolist()==[False,True]
    assert signals._confirmed_flag(d,'vol3_dry').tolist()==[True,False]
    assert classify(valid_row(isTriggered=np.bool_(True)))['action']=='BUY SETUP (RESEARCH)'
