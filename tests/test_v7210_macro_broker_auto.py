"""Broker-first macro auto-fetch regressions. All feed values below are test fixtures."""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from fastapi.testclient import TestClient
import api
from swingscreener import macro, macro_sources, data
from swingscreener.config import Config


def daily(value, offset=0):
    dates=pd.bdate_range(end=datetime.now(timezone.utc).date()-timedelta(days=offset),periods=70)
    return pd.DataFrame({'close':np.linspace(value*.97,value,70)},index=dates)


def clean(monkeypatch):
    monkeypatch.setattr(macro, '_MACRO_CACHE', {'ts':0.,'state':{},'series':{}})
    monkeypatch.setattr(macro_sources,'configured_macro_mappings',lambda: {})


def test_reject_wrong_units_future_as_spot_and_unmapped_factor(monkeypatch):
    monkeypatch.setenv('MACRO_BROKER_MAP',json.dumps({
        'brent_crude':{'upstox':{'benchmark':'brent_crude','kind':'futures','unit':'INR/barrel','instrument_key':'MCX_FO|123456'}},
        'usdinr':{'upstox':{'benchmark':'usdinr','kind':'futures','unit':'INR/USD','instrument_key':'CDS_FO|12345'}},
        'natgas':{'upstox':{'benchmark':'wrong','kind':'futures','unit':'USD/MMBtu','instrument_key':'MCX_FO|12345'}},
    }))
    assert macro_sources.configured_macro_mappings()=={}


def test_accept_exact_benchmark_only(monkeypatch):
    monkeypatch.setenv('MACRO_BROKER_MAP',json.dumps({'brent_crude':{'upstox':{
        'benchmark':'brent_crude','kind':'futures','unit':'USD/barrel','instrument_key':'MCX_FO|98765'}}}))
    out=macro_sources.configured_macro_mappings()
    assert out['brent_crude']['upstox']['instrument_key']=='MCX_FO|98765'


def test_broker_first_and_skip_yahoo_only_on_success(monkeypatch):
    clean(monkeypatch)
    cfgmap={'brent_crude':{'upstox':{'instrument_key':'TEST_FO|12345','kind':'futures','unit':'USD/barrel'}}}
    monkeypatch.setattr(macro_sources,'configured_macro_mappings',lambda:cfgmap)
    called=[]
    def fake_broker(factor,provider,rec,cfg):
        called.append((factor,provider))
        return daily(81)
    def fake_yahoo(self,ticker,**kwargs):
        called.append(('yahoo',ticker))
        return daily({'CL=F':77,'NG=F':4,'INR=X':90,'^TNX':4.4,'^IRX':3.5,'GC=F':4000,'SI=F':60,'HG=F':6,'ALI=F':3000,'HRC=F':1200}[ticker])
    monkeypatch.setattr(macro_sources,'broker_daily_history',fake_broker)
    monkeypatch.setattr(data.YahooProvider,'_download_v8_single',fake_yahoo)
    out=macro.fetch_live_macro_indicators(force=True)
    assert ('brent_crude','upstox') in called
    assert ('yahoo','BZ=F') not in called
    assert out['factor_quality']['brent_crude']['source']=='BROKER_UPSTOX_HISTORICAL_DAILY'
    assert out['brent_usd']==81
    assert len([x for x in called if x[0]=='yahoo'])==len(macro.MACRO_TICKERS)-1
    assert out['factor_quality']['brent_crude']['status']=='VALID_BROKER_DAILY_MAPPED'


def test_fallback_to_yahoo_for_stale_mapped_broker(monkeypatch):
    clean(monkeypatch)
    monkeypatch.setattr(macro_sources,'configured_macro_mappings',lambda:{'usdinr':{'angelone':{
        'exchange':'CDS','symboltoken':'1234','unit':'INR/USD','kind':'spot'}}})
    called=[]
    def stale(factor,provider,rec,cfg):
        called.append(provider)
        return daily(92,offset=18)
    def yahoo(self,ticker,**kw):
        called.append(ticker)
        return daily(92 if ticker=='INR=X' else 4)
    monkeypatch.setattr(macro_sources,'broker_daily_history',stale)
    monkeypatch.setattr(data.YahooProvider,'_download_v8_single',yahoo)
    result=macro.fetch_live_macro_indicators(force=True)
    assert called.index('angelone')<called.index('INR=X')
    assert result['factor_quality']['usdinr']['source']=='YAHOO_FINANCE_V8_DAILY'
    assert result['factor_quality']['usdinr']['provider_attempts'][-1]['status']=='VALID_DELAYED_DAILY'


def test_partial_cached_observation_survives_failed_refresh_without_new_date(monkeypatch,tmp_path):
    clean(monkeypatch)
    cfg=Config(cache_dir=str(tmp_path/'cache'));Path(cfg.cache_dir).mkdir()
    today=datetime.now(timezone.utc).date().isoformat()
    existing={'factor_quality':{'brent_crude':{'status':'VALID_DELAYED_DAILY','asof':today,
        'source':'YAHOO_FINANCE_V8_DAILY'}},'brent_usd':81.2,'crude_chg_5d_pct':2.3}
    (Path(cfg.cache_dir)/'macro_factor_observations.json').write_text(json.dumps(existing))
    monkeypatch.setattr(data.YahooProvider,'_download_v8_single',lambda *a,**kw:pd.DataFrame())
    output=macro.fetch_live_macro_indicators(cfg,force=True)
    assert output['brent_usd']==81.2
    assert output['factor_quality']['brent_crude']['asof']==today
    assert output['factor_quality']['brent_crude']['recovery']=='STILL_FRESH_PREVIOUS_DATED_OBSERVATION'
    assert output['is_live_synced'] is False


def test_future_broker_candles_never_qualify(monkeypatch):
    clean(monkeypatch)
    monkeypatch.setattr(macro_sources,'configured_macro_mappings',lambda:{'brent_crude':{'upstox':{
        'instrument_key':'TEST_FO|12345','kind':'futures','unit':'USD/barrel'}}})
    monkeypatch.setattr(macro_sources,'broker_daily_history',lambda *a,**kw:daily(80,offset=-14))
    monkeypatch.setattr(data.YahooProvider,'_download_v8_single',lambda self,ticker,**kw:daily(81))
    output=macro.fetch_live_macro_indicators(force=True)
    assert output['factor_quality']['brent_crude']['source']=='YAHOO_FINANCE_V8_DAILY'
    assert output['factor_quality']['brent_crude']['provider_attempts'][0]['source']=='upstox'


def test_no_external_auto_fetch_in_read_only_macro_api_when_no_scheduler(monkeypatch):
    clean(monkeypatch)
    monkeypatch.setattr(macro_sources,'broker_daily_history',lambda *a,**kw: (_ for _ in ()).throw(AssertionError('outbound call')))
    with TestClient(api.app) as client:
        response=client.get('/api/macro/analyze?scenario=live')
    assert response.status_code==200
    assert response.json()['market_data_verified'] in (True, False)
    assert response.json()['refresh_in_progress'] is False


def test_browser_starts_without_hypothetical_auto_override():
    html=(Path(api.__file__).parent/'webapp/index.html').read_text(encoding='utf-8')
    assert 'macroAutomaticPollStarted' in html
    assert 'await requestMacroAnalysis({scenario:\'crude_spike\'})' not in html
    assert 'MACRO_PRESET_MAP' not in html  # no stale duplicated scenario values


def test_refresh_remains_operator_protected():
    with TestClient(api.app) as c:
        assert c.get('/api/macro/analyze?scenario=live&refresh_live=true').status_code==401
        assert c.get('/api/macro/analyze?scenario=crude_spike').status_code==200


def test_server_periodic_refresh_uses_internal_read_only_sources(monkeypatch):
    from swingscreener import macro as module
    calls=[]
    monkeypatch.setattr(module,'fetch_live_macro_indicators',lambda cfg,force=False:calls.append((cfg,force)))
    class StopAfterOne:
        def __init__(self):self.delays=[]
        def wait(self,seconds):
            self.delays.append(seconds)
            return len(self.delays)>1
        def is_set(self): return False
    stop=StopAfterOne()
    api._macro_background_refresh(stop)
    assert calls==[(api.BASE_CFG,True)]
    assert stop.delays==[2.0,900]


def test_yahoo_us_close_keeps_source_exchange_date_not_next_ist_date(monkeypatch):
    import requests
    from swingscreener.data import YahooProvider
    stamp=int(pd.Timestamp('2026-11-11T21:00:00Z').timestamp())
    class Response:
        status_code=200
        def json(self):
            return {'chart':{'result':[{'meta':{'exchangeTimezoneName':'America/New_York'},
                'timestamp':[stamp],
                'indicators':{'quote':[{'open':[4.5],'high':[4.5],'low':[4.5],
                                         'close':[4.5],'volume':[10]}]}}]}}
    monkeypatch.setattr(requests,'get',lambda *args,**kwargs: Response())
    provider=YahooProvider(Config())
    frame=provider._download_v8_single('^TNX',interval='1d',period='5d',market_session_date=True)
    assert len(frame)==1
    assert frame.index[-1].date().isoformat()=='2026-11-11'


def test_upstox_adapter_decodes_explicit_key_and_exchange_timestamp(monkeypatch):
    from swingscreener.data import UpstoxProvider
    captured=[]
    def fake_get(self,key,unit,interval,to_date,from_date):
        captured.append((key,unit,interval))
        return [['2026-11-11T00:00:00+05:30',79,82,78,81,12345,0]]
    monkeypatch.setenv('UPSTOX_ACCESS_TOKEN','TEST_ONLY_TOKEN')
    monkeypatch.setattr(UpstoxProvider,'_get',fake_get)
    df=macro_sources.broker_daily_history('brent_crude','upstox',{
        'instrument_key':'MCX_FO|98765','unit':'USD/barrel','kind':'futures'},Config())
    assert captured[0]==('MCX_FO%7C98765','days','1')
    assert len(df)==1 and df['close'].iloc[0]==81
    assert df.index[-1].date().isoformat()=='2026-11-11'


def test_angel_adapter_keeps_supplied_segment_and_timestamp(monkeypatch):
    from angel import Angel
    seen=[]
    monkeypatch.setattr(Angel,'configured',lambda self:True)
    def fake_hist(self,exchange,token,interval,frm,to):
        seen.append((exchange,token,interval))
        return [['2026-11-11T15:30:00+05:30',4,5,3,4.5,1000]]
    monkeypatch.setattr(Angel,'historical',fake_hist)
    df=macro_sources.broker_daily_history('natgas','angelone',{
        'exchange':'MCX','symboltoken':'987','unit':'USD/MMBtu','kind':'futures'},Config())
    assert seen==[('MCX','987','ONE_DAY')]
    assert len(df)==1 and df.close.iloc[0]==4.5
    assert df.index[-1].date().isoformat()=='2026-11-11'
