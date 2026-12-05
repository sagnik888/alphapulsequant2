"""v7.2 source-integrity and chart tests; all market prices are artificial fixtures.

Tests establish software invariants, NEVER predictive alpha or real feed availability.
"""
from datetime import datetime, date, timezone, timedelta
from pathlib import Path
import math
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pytest
from fastapi import HTTPException

import api
from cash_stock_decision import classify
from cash_signal_contract import capture, reset_for_tests
from swingscreener.flows import flow_tags
from swingscreener.config import Config
from swingscreener.features import rank_pct, compute, regime

ROOT=Path(__file__).resolve().parents[1]
IST=ZoneInfo('Asia/Kolkata')


def test_no_fake_intraday_edge_rows_on_backend_failure():
    text=(ROOT/'webapp/index.html').read_text(encoding='utf8')
    section=text.split('async function runIntradayEdgeStudy()',1)[1].split('async function renderRateLimiterTelemetry()',1)[0]
    assert 'NO VALIDATED STUDY' in section
    assert 'renderIntradayStudyTable([])' in section
    assert 'mean_pct: 0.28' not in section and 't_clustered: 2.46' not in section


def test_release_uses_same_loopback_across_frontend_launcher_api():
    frontend=(ROOT/'webapp/index.html').read_text(encoding='utf8')
    helper=(ROOT/'tools/open_when_ready.py').read_text(encoding='utf8')
    api_text=(ROOT/'api.py').read_text(encoding='utf8')
    assert '127.2.2.1' not in frontend+helper
    assert "http://127.1.0.1:6080/api/" in frontend
    assert "HEALTH='http://127.1.0.1:6080/api/health'" in helper
    assert 'host="127.1.0.1"' in api_text


def test_no_positive_relative_strength_when_benchmark_missing():
    days=pd.bdate_range('2024-01-01',periods=270)
    a=np.linspace(100,250,len(days))
    df=pd.DataFrame({'TEST':a},index=days)
    P={'open':df*.999,'high':df*1.008,'low':df*.992,'close':df,'volume':df*0+500_000}
    f=compute(P,bench=None,cfg=Config())
    assert math.isnan(float(f['rs_excess']['TEST'].iloc[-1]))
    assert math.isnan(float(f['rs_mom']['TEST'].iloc[-1]))
    assert regime(f,bench=None)['label'].iloc[-1]=='UNKNOWN'
    assert not bool(f['stage2']['TEST'].iloc[-1]) if 'stage2' in f else True


def test_percentile_leadership_requires_multiple_companies():
    d=pd.DataFrame({'RELIANCE':[12.,15.]})
    assert rank_pct(d).isna().all().all()


def test_fpi_confirmation_requires_provenance_delivery_and_price_volume():
    base={'fpi_streak':2,'fpi_qoq':.2,'cmf20':.14,'updown50':1.6,'acc_days':5,
          'dist_days':1,'deliv_ratio':1.4,'fpi_available_verified':1,'atr_pct':2.0}
    cfg=Config()
    assert any('CONFIRMED' in x and 'FPI' in x for x in flow_tags(base,cfg))
    for bad in ({'deliv_ratio':.80},{'fpi_available_verified':0},{'deliv_ratio':None},
                {'cmf20':-.01}):
        tags=flow_tags({**base,**bad},cfg)
        assert not any('FPI SLOW ACCUMULATION CONFIRMED' in x for x in tags)


def test_intraday_event_must_contain_actual_exchange_local_completed_bar_date():
    now=datetime(2026,11,11,10,30,tzinfo=IST)
    raw={'key':'RELIANCE','score':90,'price':100,'label':'ORB MOMENTUM LONG','bar_time':'10:15'}
    payload={'synthetic':False,'data_policy':'REAL_ONLY','market_open':True,
             'sources':{'RELIANCE':'angelone'},'rows':[raw]}
    reset_for_tests()
    assert capture('intraday',payload,received_at=now)['accepted']==0
    assert capture('intraday',{**payload,'rows':[{**raw,'session_date_ist':'2026-11-10',
        'bar_start_utc':'2026-11-10T04:45:00+00:00','bar_end_utc':'2026-11-10T05:00:00+00:00'}]},received_at=now)['accepted']==0
    result=capture('intraday',{**payload,'rows':[{**raw,'session_date_ist':'2026-11-11',
        'bar_start_utc':'2026-11-11T04:45:00+00:00','bar_end_utc':'2026-11-11T05:00:00+00:00'}]},received_at=now)
    assert result['accepted']==1
    reset_for_tests()


def test_cash_only_actions_require_provenance_and_holdings():
    good={'price':120,'source':'angelone','asof':'2026-11-11','isTriggered':True,
       'grade':'A','setupCode':'BREAKOUT','triggerPrice':118,'stopLoss':110,
       'target3R':145,'eventDays':21,'trend':'up'}
    assert classify(good,today=date(2026,11,11))['action']=='BUY SETUP (RESEARCH)'
    assert classify({**good,'source':'REFERENCE_CATALOG_ONLY'},today=date(2026,11,11))['action']=='NO DATA'
    assert classify({**good,'asof':'2026-10-01'},today=date(2026,11,11))['action']=='NO DATA'
    assert classify({**good,'eventDays':None},today=date(2026,11,11))['action']=='WAIT / WATCH'
    assert classify({**good,'trend':'down'},today=date(2026,11,11))['action']=='AVOID'
    assert classify({**good,'trend':'down'},held_qty=5,today=date(2026,11,11))['action']=='SELL / EXIT REVIEW'
    assert classify(good,held_qty=5,today=date(2026,11,11))['action']=='HOLD / MONITOR'


def test_chart_request_refuses_unmapped_symbols_and_timeframe_spoofing():
    known=api._cash_chart_identity('RELIANCE')
    assert known['mapped'] and known['paper_ready'] is False
    assert known['identity']=='REFERENCE_MATCH_NOT_EXCHANGE_CERTIFICATION'
    with pytest.raises(HTTPException) as exc:api._cash_chart_identity('NOTASTOCK_MISSING_999')
    assert exc.value.status_code==404
    with pytest.raises(HTTPException) as exc:api._validated_chart_request('RELIANCE','random5ms')
    assert exc.value.status_code==422


def test_unified_table_contains_cash_action_and_chart_identity():
    html=(ROOT/'webapp/index.html').read_text(encoding='utf8')
    assert 'function cashActionForStock(s)' in html
    assert 'SELL / EXIT REVIEW' in html and 'HOLD / MONITOR' in html
    assert '/api/tv/instrument/' in (ROOT/'api.py').read_text(encoding='utf8')
    assert 'Cash Action' in html or 'Action / Reason' in html
    assert 's.er20 ?? 0.35' not in html.split('function applyFilters()',1)[-1].split('function cashActionForStock',1)[0]


def test_chart_rejects_conflicting_duplicate_ticker_and_flags_duplicate_names():
    with pytest.raises(HTTPException) as err:
        api._cash_chart_identity('KALYANI')
    assert err.value.status_code==409
    assert err.value.detail['reason']=='AMBIGUOUS_SYMBOL_DIFFERENT_ISINS'
    assert len(err.value.detail['candidate_isins'])==2
    cup=api._cash_chart_identity('CUPID')
    assert cup['duplicate_reference_rows']==2
    assert cup['metadata_name_conflict'] is True
    assert cup['reference_identity_warning']


def test_chart_api_wires_identity_timeframe_and_empty_feed_without_fabricating(monkeypatch,tmp_path):
    from fastapi.testclient import TestClient
    monkeypatch.setattr(api,'DB',tmp_path/'chart_test.sqlite3')
    seen=[]
    def no_data(cfg,*,symbol,tf,refresh,pine_code):
        seen.append((symbol,tf,refresh))
        return {'symbol':symbol,'timeframe':tf,'status':'empty','bars':[],
                'source':'EMPTY','stale':True,'cache_hit':False,
                'alphapulse':{'signals':[]},'s1s2':{'status':'insufficient_data'},
                'pine':{'status':'empty'}}
    monkeypatch.setattr(api.service,'analyze_tv_chart',no_data)
    with TestClient(api.app) as client:
        ok=client.get('/api/tv/instrument/RELIANCE')
        assert ok.status_code==200,ok.text
        assert ok.json()['identity']=='REFERENCE_MATCH_NOT_EXCHANGE_CERTIFICATION'
        chart=client.get('/api/tv/analyze?symbol=RELIANCE&tf=15m')
        assert chart.status_code==200,chart.text
        result=chart.json()
        assert seen==[('RELIANCE','15m',False)]
        assert result['chart_readiness']=='NO_SOURCE_BARS_FOR_SELECTED_TIMEFRAME'
        assert result['bars']==[] and result['status']=='empty'
        ambiguous=client.get('/api/tv/analyze?symbol=KALYANI&tf=1D')
        assert ambiguous.status_code==409
        invalid=client.get('/api/tv/analyze?symbol=RELIANCE&tf=2.3SECONDS')
        assert invalid.status_code==422
        missing=client.get('/api/tv/analyze?symbol=NOTASTOCK_MISSING_999&tf=1D')
        assert missing.status_code==404
        assert len(seen)==1
