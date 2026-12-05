"""v7.2.30 failure-first data-integrity tests; all prices/records are synthetic fixtures."""
import json
from datetime import date, timedelta
from types import SimpleNamespace
import pandas as pd
from swingscreener import macro, mcx_india, us_treasury

TODAY = date(2026, 11, 13)


def test_mcx_cached_broker_quote_without_current_mapping_does_not_qualify(tmp_path, monkeypatch):
    monkeypatch.delenv('MCX_BROKER_AUTO', raising=False)
    monkeypatch.delenv('MCX_BROKER_MAP', raising=False)
    rows=[{'key':'gold', 'symbol':'GOLD','date':'2026-11-12', 'expiry':'2026-12-04',
           'price':140000.0,'source':'AUTHENTICATED_MCX_BROKER_MAPPED_NOT_EXCHANGE_CERTIFIED'}]
    (tmp_path/'mcx_authorized_broker_history.json').write_text(json.dumps(rows))
    state=mcx_india.mcx_snapshot(SimpleNamespace(cache_dir=str(tmp_path)), root=tmp_path, today=TODAY)
    row=state['commodities']['gold']
    assert row['price']==140000
    assert not row['qualifies_for_dated_coverage']
    assert state['dated_coverage']=='0/7' and state['authenticated_broker_coverage']=='0/7'
    assert not row['provenance_verified']


def test_mcx_expired_or_unmapped_broker_quote_cannot_hide_valid_operator_quote(tmp_path, monkeypatch):
    monkeypatch.delenv('MCX_BROKER_AUTO', raising=False)
    monkeypatch.delenv('MCX_BROKER_MAP', raising=False)
    rows=[{'key':'gold', 'symbol':'GOLD','date':'2026-11-12', 'expiry':'2026-12-04',
           'price':150000.0,'source':'AUTHENTICATED_MCX_BROKER_MAPPED_NOT_EXCHANGE_CERTIFIED'}]
    (tmp_path/'mcx_authorized_broker_history.json').write_text(json.dumps(rows))
    (tmp_path/'operator.csv').write_text('Date,Instrument,Commodity,Expiry Date,Close,PCP,Vol (Lots)\n'
                                        '12 Nov 2026,FUTCOM,GOLD,04DEC2026,140000,139000,100\n')
    state=mcx_india.mcx_snapshot(SimpleNamespace(cache_dir=str(tmp_path)), root=tmp_path, today=TODAY)
    assert state['commodities']['gold']['qualifies_for_dated_coverage']
    assert state['commodities']['gold']['price']==140000


def test_macro_rejects_conflicting_same_day_provider_candles():
    days=pd.bdate_range(end='2026-11-12',periods=25)
    df=pd.DataFrame({'close':[80.0+i*.1 for i in range(25)]},index=days)
    bad=pd.DataFrame({'close':[df['close'].iloc[-1]*1.50]}, index=[days[-1]])
    duplicated=pd.concat([df,bad])
    state={}; meta={'source':'YAHOO_FINANCE_V8_DAILY'}
    assert macro._extract_macro_close_series(duplicated,TODAY,'brent_crude',state,meta) is False
    assert meta['status']=='CONFLICTING_DAILY_CLOSE'
    assert 'brent_usd' not in state


def test_treasury_conflicting_duplicate_date_is_quarantined():
    xml=b'<feed><entry><properties><NEW_DATE>2026-11-12</NEW_DATE><BC_10YEAR>4.25</BC_10YEAR></properties></entry>' \
        b'<entry><properties><NEW_DATE>2026-11-12</NEW_DATE><BC_10YEAR>5.75</BC_10YEAR></properties></entry></feed>'
    df=us_treasury.parse_treasury_xml(xml,'us10y')
    assert df.empty


def test_treasury_february_bootstrap_loads_previous_year_for_20_day_shocks(monkeypatch):
    years=[]
    class R:
        status_code=200
        content=(b'<feed><entry><properties><NEW_DATE>2026-02-02</NEW_DATE>'
                 b'<BC_10YEAR>4.3</BC_10YEAR></properties></entry></feed>')
    def get(*args,**kwargs):
        years.append(kwargs['params']['field_tdr_date_value'])
        return R()
    monkeypatch.setattr(us_treasury.requests,'get',get)
    us_treasury.official_treasury_history('us10y',date(2026,2,2))
    assert years==['2025','2026']


def _complete_macro_state_for_sync(*, stale_usdinr=False):
    def q(asof, unit='unknown'):
        return {'status':'VALID_DELAYED_DAILY','asof':asof,
                'source':'YAHOO_FINANCE_V8_DAILY','unit':unit}
    return {
        'brent_usd':81., 'natgas_usd':3.5,'usdinr':86.,'us10y_pct':4.5,
        'us13w_tbill_pct':4.1,
        'crude_chg_5d_pct':2.,'natgas_chg_5d_pct':1.,
        'usdinr_chg_5d_pct':.4,'us10y_chg_5d_bps':3.,'fed_chg_20d_bps':4.,
        'factor_quality':{
            'brent_crude':q('2026-11-12'), 'natgas':q('2026-11-12'),
            'usdinr':q('2026-11-06' if stale_usdinr else '2026-11-11'),
            'us10y':q('2026-11-12'), 'us_fed_irx':q('2026-11-11'),
        }
    }


def test_macro_all_six_factors_present_but_asof_mismatch_is_not_synchronized(monkeypatch):
    monkeypatch.setattr(macro,'_policy_reference',lambda *a,**k:{
        'status':'VALID_REFERENCE','value':5.5,'change_bps':0.,'asof':'2026-11-12'})
    state=_complete_macro_state_for_sync(stale_usdinr=True)
    result=macro._macro_state_validity(state,TODAY)
    assert result['factor_coverage']=='6/6'
    assert result['source_sync_status']=='CROSS_FACTOR_DATE_MISMATCH'
    assert result['cross_factor_asof_span_days']>=6
    assert not result['is_live_synced']


def test_macro_small_asof_gap_is_allowed_and_reported(monkeypatch):
    monkeypatch.setattr(macro,'_policy_reference',lambda *a,**k:{
        'status':'VALID_REFERENCE','value':5.5,'change_bps':0.,'asof':'2026-11-12'})
    state=_complete_macro_state_for_sync()
    result=macro._macro_state_validity(state,TODAY)
    assert result['factor_coverage']=='6/6'
    assert result['source_sync_status']=='SYNCHRONIZED_DATED_OBSERVATIONS'
    assert result['cross_factor_asof_span_days']<=4
    assert result['is_live_synced']


def test_mcx_broker_cache_accepted_only_while_same_exact_mapping_active(tmp_path, monkeypatch):
    monkeypatch.setenv('MCX_BROKER_AUTO','1')
    mapping={'gold':{'provider':'upstox','commodity':'GOLD','unit':'INR/10g',
                     'expiry':'2026-12-04','instrument_key':'MCX_FO|GOLDX29'}}
    monkeypatch.setenv('MCX_BROKER_MAP',json.dumps(mapping))
    rec=mcx_india._broker_mappings()['gold']
    cached={'key':'gold','symbol':'GOLD','date':'2026-11-12','expiry':'2026-12-04',
            'price':140000.,'source':'AUTHENTICATED_MCX_BROKER_MAPPED_NOT_EXCHANGE_CERTIFIED',
            'mapping_fingerprint':mcx_india._mapping_fingerprint(rec)}
    (tmp_path/'mcx_authorized_broker_history.json').write_text(json.dumps([cached]))
    cfg=SimpleNamespace(cache_dir=str(tmp_path))
    first=mcx_india.mcx_snapshot(cfg,root=tmp_path,today=TODAY)
    assert first['authenticated_broker_coverage']=='1/7'
    assert first['commodities']['gold']['qualifies_for_dated_coverage']
    mapping['gold']['instrument_key']='MCX_FO|OTHERX30'
    monkeypatch.setenv('MCX_BROKER_MAP',json.dumps(mapping))
    changed=mcx_india.mcx_snapshot(cfg,root=tmp_path,today=TODAY)
    assert changed['authenticated_broker_coverage']=='0/7'
    assert not changed['commodities']['gold']['qualifies_for_dated_coverage']


def test_frontend_displays_cross_factor_date_sync_diagnostics():
    from pathlib import Path
    html=(Path(__file__).resolve().parents[1]/'webapp/index.html').read_text(encoding='utf-8')
    assert 'source_sync_status' in html and 'cross_factor_asof_span_days' in html
