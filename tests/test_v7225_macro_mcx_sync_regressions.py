"""v7.2.30: reproducible repair regressions, test fixtures ONLY (not live data)."""
from datetime import date, timedelta
from pathlib import Path
import pandas as pd
import pytest
from swingscreener import macro
from swingscreener.mcx_india import mcx_snapshot

TODAY=date(2026,11,13)
HEADER='Date,Instrument,Commodity,Expiry Date,Option Type,Strike Price,Close,PCP,Vol (Lots),OI (Lots)\n'


def imported(root, lines, name='latest.csv'):
    root.mkdir(parents=True,exist_ok=True)
    (root/name).write_text(HEADER+lines,encoding='utf-8')


def test_mcx_recent_expired_contract_is_not_counted_as_fresh(tmp_path):
    imported(tmp_path,'12 Nov 2026,FUTCOM,GOLD,12NOV2026,-,-,140000,139000,100,50\n')
    snap=mcx_snapshot(root=tmp_path,today=TODAY)
    quote=snap['commodities']['gold']
    assert snap['dated_coverage']=='0/7'
    assert quote['contract_expired'] is True
    assert quote['qualifies_for_dated_coverage'] is False
    assert 'EXPIRED' in quote['status']
    assert snap['india_value_chain_research'][0]['observed_1d_direction']=='UNAVAILABLE'


def test_mcx_no_trades_is_not_marked_as_qualified(tmp_path):
    imported(tmp_path,'12 Nov 2026,FUTCOM,GOLD,04DEC2026,-,-,140000,139000,0,50\n')
    snap=mcx_snapshot(root=tmp_path,today=TODAY)
    quote=snap['commodities']['gold']
    assert quote['price']==140000
    assert quote['status'].startswith('NO_TRADES_')
    assert snap['dated_coverage']=='0/7'
    assert snap['india_value_chain_research'][0]['observed_1d_pct'] is None


def test_mcx_prefers_open_contract_to_fresher_expired_settlement(tmp_path):
    imported(tmp_path,'12 Nov 2026,FUTCOM,COPPER,12NOV2026,-,-,1200,1180,500,60\n'
                      '11 Nov 2026,FUTCOM,COPPER,30NOV2026,-,-,1100,1090,100,40\n')
    quote=mcx_snapshot(root=tmp_path,today=TODAY)['commodities']['copper']
    assert quote['expiry']=='2026-11-30'
    assert quote['price']==1100
    assert quote['contract_expired'] is False


def test_mcx_recent_operator_files_do_not_get_hidden_by_old_sorted_filenames(tmp_path):
    import os
    for n in range(16):
        path=tmp_path/f'{n:02d}_old.csv'
        path.write_text(HEADER,encoding='utf-8')
        os.utime(path,(1000+n,1000+n))
    imported(tmp_path,'12 Nov 2026,FUTCOM,GOLD,04DEC2026,-,-,140000,139000,100,50\n','z_latest.csv')
    snap=mcx_snapshot(root=tmp_path,today=TODAY)
    assert snap['commodities']['gold']['price']==140000
    assert snap['files_scanned']==15
    assert any(x['reason']=='IMPORT_FILE_LIMIT_EXCEEDED_NEWEST_ONLY' for x in snap['errors'])


def test_expired_macro_cache_clears_old_shock_fields(monkeypatch):
    monkeypatch.setattr(macro,'_policy_reference',lambda *args,**kwargs:{'status':'MISSING','value':None,'change_bps':None})
    state={'factor_quality':{'brent_crude':{'status':'VALID_DELAYED_DAILY',
            'asof':(TODAY-timedelta(days=12)).isoformat(),'value':82.}},
            'brent_usd':82.,'crude_chg_1d_pct':2.0,
            'crude_chg_5d_pct':5.0,'crude_chg_20d_pct':11.0}
    macro._macro_state_validity(state,TODAY)
    assert state['brent_usd'] is None
    assert state['factor_quality']['brent_crude']['value'] is None
    assert all(x not in state for x in ('crude_chg_1d_pct','crude_chg_5d_pct','crude_chg_20d_pct'))
    assert 'brent_crude' in state['missing_factors']


def test_bad_quote_bounds_clear_shocks_but_preserve_other_valid_factor(monkeypatch):
    monkeypatch.setattr(macro,'_policy_reference',lambda *args,**kwargs:{'status':'MISSING','value':None,'change_bps':None})
    q={'status':'VALID_DELAYED_DAILY','asof':TODAY.isoformat(),'source':'YAHOO_FINANCE_V8_DAILY'}
    state={'factor_quality':{'brent_crude':dict(q), 'usdinr':dict(q)},
           'brent_usd':6000.,'crude_chg_5d_pct':3.0,
           'usdinr':87.0,'usdinr_chg_5d_pct':0.5}
    macro._macro_state_validity(state,TODAY)
    assert state['brent_usd'] is None and 'crude_chg_5d_pct' not in state
    assert state['usdinr']==87. and state['usdinr_chg_5d_pct']==0.5


def test_mcx_refresh_button_reaches_authenticated_broker_endpoint_and_preserves_csv_reload():
    html=(Path(__file__).resolve().parents[1]/'webapp'/'index.html').read_text(encoding='utf-8')
    assert 'id="btnMcxIndiaRefresh"' in html
    assert 'id="btnMcxBrokerRefresh"' in html
    assert "authorized(apiEndpoint('mcx/refresh'),{method:'POST'" in html
    assert "apiEndpoint('mcx/india')" in html
    assert "requestId===STATE.macroRequestId" in html
    assert "?.value||'live')===scenario" in html
