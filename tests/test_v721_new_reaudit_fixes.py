"""Negative controls for v7.2.2 chart identity, signal freshness, event risk.
Fixtures are synthetic software probes; no claims of empirical alpha or live feed.
"""
import datetime as dt
import time
from zoneinfo import ZoneInfo
import pandas as pd
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import api
from cash_stock_decision import classify
from swingscreener import service


def test_unknown_numeric_token_never_falls_back_to_reliance():
    with pytest.raises(HTTPException) as e:
        api._resolve_symbol_from_token_or_sym(token='867530999')
    assert e.value.status_code==404
    with TestClient(api.app) as c:
        assert c.get('/api/history?token=867530999&tf=15m').status_code==404
        assert c.get('/api/signals/s1-s2?token=867530999&tf=15m').status_code==404


def test_token_symbol_mismatch_fails_closed():
    with pytest.raises(HTTPException) as e:
        api._resolve_symbol_from_token_or_sym(token='2885',symbol='TCS')
    assert e.value.status_code==409
    with TestClient(api.app) as c:
        assert c.get('/api/history?token=2885&symbol=TCS&tf=15m').status_code==409


def test_legacy_charts_apply_same_identity_checks_as_tv():
    with TestClient(api.app) as c:
        assert c.get('/api/chart/NOT_A_REAL_CASH_TICKER_987').status_code==404
        assert c.get('/api/bars/NOT_A_REAL_CASH_TICKER_987').status_code==404
        assert c.get('/api/chart/KALYANI').status_code==409
        assert c.get('/api/bars/KALYANI').status_code==409


def test_local_search_reference_results_are_not_broker_token_verified():
    r=api.search_instruments(exchange='NSE',q='RELIANCE')
    if r['source'].startswith('AlphaPulse reference'):
        assert r['data']
        assert all(x['broker_token_verified'] is False and not x['symboltoken'] and
                   x['instrumenttype']=='REFERENCE_EQ_UNVERIFIED' for x in r['data'])
    r2=api.search_instruments(exchange='BSE',q='RELIANCE')
    if r2['source'].startswith('AlphaPulse reference'):
        assert r2['data'] and all(x['exch_seg']=='BSE' for x in r2['data'])


def test_event_safety_prevents_buy_even_with_valid_setup():
    row={'price':140,'source':'angelone','asof':'2026-11-11','isTriggered':True,
         'grade':'A','setupCode':'BREAKOUT','triggerPrice':140,'stopLoss':130,
         'target3R':170,'eventDays':21,'trend':'up'}
    date=dt.date(2026,11,11)
    assert classify(row,today=date)['action']=='BUY SETUP (RESEARCH)'
    for days in [0,2,14,-1,float('nan'),'unknown',None]:
        assert classify({**row,'eventDays':days},today=date)['action']=='WAIT / WATCH'


def test_old_signal_on_last_cached_bar_does_not_count_as_fresh(monkeypatch):
    # A 15m signal on the newest bar of a *historical* recording is not a fresh signal.
    dates=pd.date_range('2026-11-04 09:15',periods=25,freq='15min')
    df=pd.DataFrame({'open':[100.]*25,'high':[101.]*25,'low':[99.]*25,
                     'close':[100.]*25,'volume':[1000.]*25},index=dates)
    monkeypatch.setattr(service,'_INTRA_CACHE',{('RELIANCE','15m'):{'ts':time.time(),'df':df,'source':'TEST_HISTORICAL'}})
    class Scanner:
        def evaluate(self,bars,code,timeframe,symbol):
            return {'signals':[{'bar_index':len(bars)-1,'type':'BUY','label':'TEST','setup':'TEST',
                    'time':bars[-1]['time'],'price':100,'trigger':101,'stop':98,'target':105}]}
    monkeypatch.setattr(service,'CustomPineScanner',Scanner)
    from swingscreener.config import Config
    from pathlib import Path
    cfg=Config(universe_csv=str(Path(api.ROOT)/'indian_stocks_3226_sorted_by_mcap.csv'))
    r=service.scan_cached_universe_pine(cfg,'some supported code',tf='15m',limit=1)
    assert r['matched_symbols']==1
    hit=r['hits'][0]
    assert hit['bars_ago']==0 and hit['is_fresh'] is False
    assert hit['bar_data_stale'] is True and hit['bar_data_asof']
    assert r['status']=='ok' and r['market_readiness']=='RESEARCH_CACHE_ONLY_NO_LIVE_CONFIRMATION'


def test_historical_cache_and_s1s2_explicitly_not_live_paper_quotes(monkeypatch):
    from swingscreener.data import YahooProvider
    monkeypatch.setattr(YahooProvider, "_download_v8_single", lambda *a, **kw: pd.DataFrame())
    with TestClient(api.app) as c:
        status=c.get('/api/data/quality',headers={'X-AlphaPulse-Token':api._ADMIN_TOKEN}).json()
        if not status['bundled_historical_cache']['present']:
            pytest.skip('Original v7.2.9 ZIP contains no historical bars; external provider unavailable here')
        hist=c.get('/api/history?symbol=RELIANCE&tf=15m')
        # The supplied v7.2.9 archive does not contain old SQLite bars. If
        # Yahoo is unavailable, 409 is correct: never manufacture a chart.
        assert hist.status_code in (200,409)
        if hist.status_code==200:
            h=hist.json()
            assert h['bars'] and h['paper_fill_eligible'] is False
            assert h['data_state']=='HISTORICAL_CACHE_NOT_LIVE_QUOTE'
            assert h['last_bar_time']
        signals=c.get('/api/signals/s1-s2?symbol=RELIANCE&tf=15m')
        assert signals.status_code in (200,409)
        if signals.status_code==200:
            sh=signals.json()
            assert sh['paper_fill_eligible'] is False
            assert sh['signal_usage']=='HISTORICAL_CANDLE_RESEARCH_NOT_LIVE_BROKER_ORDER'
