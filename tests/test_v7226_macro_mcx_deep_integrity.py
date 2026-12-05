"""v7.2.30 failure-first adversarial tests. All commodity rows are fabricated fixtures."""
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
import time

from fastapi.testclient import TestClient
from swingscreener import macro, mcx_india

TODAY=date(2026,11,13)
HEADER='Date,Instrument,Commodity,Expiry Date,Close,PCP,Vol (Lots),OI (Lots)\n'


def snap(tmp_path, lines):
    (tmp_path/'operator.csv').write_text(HEADER+lines,encoding='utf-8')
    return mcx_india.mcx_snapshot(root=tmp_path,today=TODAY)


def test_missing_volume_is_diagnostic_not_qualified(tmp_path):
    data=snap(tmp_path,'12 Nov 2026,FUTCOM,GOLD,04DEC2026,140000,139000,,50\n')
    row=data['commodities']['gold']
    assert data['dated_coverage']=='0/7'
    assert row['price']==140000 and row['volume_verified_positive'] is False
    assert row['change_1d_pct'] is not None # numerical PCP can still be inspected
    assert 'UNVERIFIED_VOLUME' in row['status']
    assert data['india_value_chain_research'][0]['observed_1d_direction']=='UNAVAILABLE'


def test_futidx_row_named_like_commodity_is_not_accepted(tmp_path):
    data=snap(tmp_path,'12 Nov 2026,FUTIDX,GOLD,04DEC2026,140000,139000,100,50\n')
    assert data['quote_count']==0 and data['dated_coverage']=='0/7'


def test_duplicate_same_contract_conflicting_settlement_fails_closed(tmp_path):
    (tmp_path/'a.csv').write_text(HEADER+'12 Nov 2026,FUTCOM,GOLD,04DEC2026,140000,139000,100,50\n')
    (tmp_path/'b.csv').write_text(HEADER+'12 Nov 2026,FUTCOM,GOLD,04DEC2026,150000,149000,120,60\n')
    data=mcx_india.mcx_snapshot(root=tmp_path,today=TODAY)
    row=data['commodities']['gold']
    assert data['dated_coverage']=='0/7'
    assert row['close_conflict'] is True and row['change_1d_pct'] is None
    assert 'CONFLICTING_CLOSE' in row['status']


def test_duplicate_identical_close_not_false_conflict(tmp_path):
    (tmp_path/'a.csv').write_text(HEADER+'12 Nov 2026,FUTCOM,GOLD,04DEC2026,140000,139000,100,50\n')
    (tmp_path/'b.csv').write_text(HEADER+'12 Nov 2026,FUTCOM,GOLD,04DEC2026,140000,139000,120,60\n')
    row=mcx_india.mcx_snapshot(root=tmp_path,today=TODAY)['commodities']['gold']
    assert row['close_conflict'] is False and row['qualifies_for_dated_coverage'] is True


def test_outlier_previous_close_suppresses_false_direction(tmp_path):
    data=snap(tmp_path,'12 Nov 2026,FUTCOM,GOLD,04DEC2026,140000,100,100,50\n')
    row=data['commodities']['gold']
    assert data['dated_coverage']=='0/7'
    assert row['abnormal_daily_change'] is True and row['change_1d_pct'] is None
    assert 'ABNORMAL_DAILY_CHANGE' in row['status']


def test_no_previous_close_from_different_source(tmp_path,monkeypatch):
    day=TODAY-timedelta(days=1)
    old=TODAY-timedelta(days=2)
    monkeypatch.setattr(mcx_india,'_cached_broker_rows',lambda cfg,today:[
        {'key':'gold','symbol':'GOLD','date':day,'expiry':date(2026,12,4),
         'price':140000.,'previous_close':None,'volume_lots':None,
         'open_interest_lots':None,'file':None,
         'source':'AUTHENTICATED_MCX_BROKER_MAPPED_NOT_EXCHANGE_CERTIFIED'}])
    (tmp_path/'operator.csv').write_text(HEADER+f'{old:%d %b %Y},FUTCOM,GOLD,04DEC2026,120000,,100,50\n')
    row=mcx_india.mcx_snapshot(SimpleNamespace(cache_dir=str(tmp_path)),root=tmp_path,today=TODAY)['commodities']['gold']
    # v7.2.30: an unmapped historical broker cache cannot outrank an operator file.
    assert row['price']==120000 and row['change_1d_pct'] is None


def test_broker_rolling_cache_does_not_erase_prior_exact_contract(tmp_path,monkeypatch):
    monkeypatch.setattr(mcx_india,'ist_now',lambda:SimpleNamespace(date=lambda:TODAY))
    cfg=SimpleNamespace(cache_dir=str(tmp_path))
    base={'key':'gold','symbol':'GOLD','expiry':date(2026,12,4),'price':140000.,
          'previous_close':None,'volume_lots':None,'open_interest_lots':None,'file':None,
          'source':'AUTHENTICATED_MCX_BROKER_MAPPED_NOT_EXCHANGE_CERTIFIED'}
    mcx_india._save_broker_rows(cfg,[{**base,'date':date(2026,11,11)}])
    mcx_india._save_broker_rows(cfg,[{**base,'date':date(2026,11,12),'price':141000.}])
    out=mcx_india._cached_broker_rows(cfg,TODAY)
    assert {x['date'] for x in out}=={date(2026,11,11),date(2026,11,12)}


def test_macro_cache_isolation_by_operator_configuration(monkeypatch,tmp_path):
    one=SimpleNamespace(cache_dir=str(tmp_path/'one'))
    two=SimpleNamespace(cache_dir=str(tmp_path/'two'))
    monkeypatch.setattr(macro,'_MACRO_CACHE',{'ts':time.time(),'series':{},
      'owner':macro._macro_cache_identity(one),
      'state':{'factor_quality':{'brent_crude':{'status':'VALID_DELAYED_DAILY','asof':TODAY.isoformat(),'source':'YAHOO_FINANCE_V8_DAILY'}},
               'brent_usd':82.,'crude_chg_5d_pct':2.}})
    out=macro.fetch_live_macro_indicators(two,force=False)
    assert out.get('brent_usd') is None
    assert out.get('factor_quality',{}).get('brent_crude',{}).get('status')!='VALID_DELAYED_DAILY'


def test_macro_cache_response_is_defensive_copy(monkeypatch,tmp_path):
    cfg=SimpleNamespace(cache_dir=str(tmp_path))
    monkeypatch.setattr(macro,'_MACRO_CACHE',{'ts':time.time(),'series':{},
      'owner':macro._macro_cache_identity(cfg),
      'state':{'factor_quality':{'brent_crude':{'status':'VALID_DELAYED_DAILY','asof':TODAY.isoformat(),
              'source':'YAHOO_FINANCE_V8_DAILY'}},'brent_usd':82.,'crude_chg_5d_pct':2.}})
    monkeypatch.setattr(macro,'ist_now',lambda:SimpleNamespace(date=lambda:TODAY))
    monkeypatch.setattr(macro,'_policy_reference',lambda *a,**k:{'value':None,'change_bps':None,'status':'MISSING'})
    first=macro.fetch_live_macro_indicators(cfg,force=False)
    first['factor_quality']['brent_crude']['status']='CORRUPTED_BY_CALLER'
    again=macro.fetch_live_macro_indicators(cfg,force=False)
    assert again['factor_quality']['brent_crude']['status']=='VALID_DELAYED_DAILY'


def test_macro_cache_reages_even_inside_60_second_ttl(monkeypatch,tmp_path):
    cfg=SimpleNamespace(cache_dir=str(tmp_path))
    monkeypatch.setattr(macro,'_MACRO_CACHE',{'ts':time.time(),'series':{},
      'owner':macro._macro_cache_identity(cfg),
      'state':{'factor_quality':{'brent_crude':{'status':'VALID_DELAYED_DAILY',
        'asof':'2026-10-31','source':'YAHOO_FINANCE_V8_DAILY'}},
        'brent_usd':82.,'crude_chg_5d_pct':2.,'factor_coverage':'6/6','is_live_synced':True}})
    monkeypatch.setattr(macro,'ist_now',lambda:SimpleNamespace(date=lambda:TODAY))
    monkeypatch.setattr(macro,'_policy_reference',lambda *a,**k:{'value':None,'change_bps':None,'status':'MISSING'})
    result=macro.fetch_live_macro_indicators(cfg,force=False)
    assert result['brent_usd'] is None
    assert 'crude_chg_5d_pct' not in result and result['is_live_synced'] is False


def test_mcx_refresh_is_nonblocking_and_authorized(monkeypatch):
    import api
    calls=[]
    def fake_snapshot(cfg,*,broker=False,**kwargs):
        calls.append(broker)
        return {'authenticated_broker_coverage':'0/7','dated_coverage':'0/7',
                'broker_diagnostics':{'configuration':'DISABLED_SET_MCX_BROKER_AUTO_1'},
                'read_only':True,'commodities':{}}
    monkeypatch.setattr(mcx_india,'mcx_snapshot',fake_snapshot)
    with TestClient(api.app) as client:
        assert client.post('/api/mcx/refresh').status_code==401
        accepted=client.post('/api/mcx/refresh',headers={'X-AlphaPulse-Token':api._ADMIN_TOKEN})
        assert accepted.status_code==200 and accepted.json()['refresh_job']['status'] in (
            'SCHEDULED','RUNNING','NO_QUALIFIED_BROKER_OBSERVATIONS')
        for _ in range(100):
            result=client.get('/api/mcx/refresh/status')
            assert result.status_code==200
            if result.json()['status'] not in ('SCHEDULED','RUNNING'):
                break
            time.sleep(.01)
        assert result.json()['status']=='NO_QUALIFIED_BROKER_OBSERVATIONS'
        assert result.json()['broker_diagnostics']['configuration']=='DISABLED_SET_MCX_BROKER_AUTO_1'
        assert True in calls


def test_frontend_polls_mcx_refresh_and_ignores_old_snapshots():
    html=(Path(__file__).resolve().parents[1]/'webapp'/'index.html').read_text(encoding='utf-8')
    assert "apiEndpoint('mcx/refresh/status')" in html
    assert 'requestId!==STATE.mcxReadRequestId' in html
    assert 'Refresh mapped MCX broker' in html


def test_yahoo_cross_asset_preserves_unadjusted_contract_close(monkeypatch):
    import pandas as pd
    from swingscreener.data import YahooProvider
    from swingscreener.config import Config
    close=[100.,101.]
    days=[pd.Timestamp('2026-11-11 16:00',tz='America/New_York'),
          pd.Timestamp('2026-11-12 16:00',tz='America/New_York')]
    chart={'chart':{'result':[{'timestamp':[int(x.timestamp()) for x in days],
           'meta':{'exchangeTimezoneName':'America/New_York'},
           'indicators':{'quote':[{'open':close,'high':[p+1 for p in close],
                                  'low':[p-1 for p in close],'close':close,'volume':[1,1]}],
                         'adjclose':[{'adjclose':[50.,50.5]}]}}]}}
    monkeypatch.setattr('requests.get',lambda *a,**k:SimpleNamespace(status_code=200,
        headers={},json=lambda:chart))
    provider=YahooProvider(Config())
    monkeypatch.setattr(provider.v8_limiter,'acquire',lambda *a,**k:None)
    macro_bars=provider._download_v8_single('BZ=F',period='5d',market_session_date=True)
    equity_bars=provider._download_v8_single('EQTEST',period='5d',market_session_date=False)
    assert macro_bars['close'].iloc[-1]==101.0  # market/raw quoted futures settlement
    assert equity_bars['close'].iloc[-1]==50.5  # existing adjusted-equity path retained
