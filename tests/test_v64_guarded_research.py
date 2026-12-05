"""Regressions against original v6.2's reproduced live-order and false-fill defects.
All broker interactions mocked; no external exchange or broker APIs are called.
"""
from __future__ import annotations
from uuid import uuid4
from unittest.mock import MagicMock
from datetime import datetime
from zoneinfo import ZoneInfo
from fastapi.testclient import TestClient
import pytest
import api
from swingscreener.data import market_open, is_trading_day
from swingscreener.sessions import is_regular_session

TOKEN = {"X-AlphaPulse-Token": api._ADMIN_TOKEN}

@pytest.fixture
def client():
    previous = dict(api.KILL_SWITCH)
    broker, connected = api.hub.broker, api.hub.active
    with TestClient(api.app) as c:
        yield c
    api.KILL_SWITCH.clear();api.KILL_SWITCH.update(previous)
    api.hub.active=connected;api.hub.broker=broker

@pytest.fixture
def mocked_connected_broker(client):
    original = api.hub.broker
    mock = MagicMock()
    mock.place_order.return_value = {"orderid": "should_never_submit"}
    mock.modify_order.return_value = {}
    mock.cancel_order.return_value = {}
    mock.convert_position.return_value = {}
    api.hub.broker=mock
    api.hub.active=True
    yield mock
    api.hub.broker=original


def order(**overrides):
    data={"tradingsymbol":"RELIANCE","symboltoken":"2885","exchange":"NSE","transactiontype":"BUY","ordertype":"LIMIT","producttype":"INTRADAY","price":1300.0,"quantity":1,"stoploss":1200.0,"execution_mode":"PAPER","client_order_id":"T63_"+uuid4().hex}
    data.update(overrides)
    return data


def test_health_research_ui_and_safety(client):
    assert client.get('/').status_code==200
    assert 'pro-unified.css' in client.get('/').text
    assert 'Full Pro Research Terminal' in client.get('/pro').text
    assert client.get('/pro').status_code==200
    assert client.get('/tv').status_code==200
    assert client.get('/api/health').json()['execution']=='LIVE_LOCKED_PAPER_PENDING'
    s=client.get('/api/safety').json()
    assert s['live_order_execution_enabled'] is False and s['pine_trade_eligible'] is False
    assert 'SERVER_AUTHORITATIVE_ONLY' in s['data_policy']


def test_origin_host_and_operator_auth(client):
    assert client.get('/api/universe',headers={'Origin':'https://evil.site'}).status_code==403
    assert client.get('/api/universe',headers={'Host':'evil.site'}).status_code==403
    assert client.get('/api/universe').status_code==200
    for path in ('/api/oms/orders','/api/user/profile','/api/portfolio/positions','/api/stream'):
        assert client.get(path).status_code==401,path
    assert client.post('/api/killswitch',json={'active':True}).status_code==401
    assert client.post('/api/connect').status_code==401
    assert client.post('/api/order/place',json=order()).status_code==401


def test_all_live_mutations_fail_closed_even_authenticated(client,mocked_connected_broker):
    api.KILL_SWITCH['active']=False
    request=order(execution_mode='LIVE')
    r=client.post('/api/order/place',json=request,headers=TOKEN)
    assert r.status_code==423,r.text
    for val in ('AUTO','LIVE','live',''):
        r=client.post('/api/order/place',json=order(execution_mode=val),headers=TOKEN)
        assert r.status_code==423,(val,r.text)
    assert client.post('/api/order/modify',json={'orderid':'brokerOID','tradingsymbol':'RELIANCE','symboltoken':'2885','exchange':'NSE','price':1300,'quantity':1},headers=TOKEN).status_code==423
    assert client.post('/api/order/cancel',json={'orderid':'brokerOID'},headers=TOKEN).status_code==423
    assert client.post('/api/portfolio/convert',json={'exchange':'NSE','oldproducttype':'INTRADAY','newproducttype':'DELIVERY','tradingsymbol':'RELIANCE','symboltoken':'2885','transactiontype':'BUY','quantity':1},headers=TOKEN).status_code==423
    mocked_connected_broker.place_order.assert_not_called()
    mocked_connected_broker.modify_order.assert_not_called()
    mocked_connected_broker.cancel_order.assert_not_called()
    mocked_connected_broker.convert_position.assert_not_called()


def test_paper_intent_not_filled_and_idempotent(client,mocked_connected_broker):
    api.KILL_SWITCH['active']=False
    request=order()
    first=client.post('/api/order/place',json=request,headers=TOKEN)
    assert first.status_code==200,first.text
    d=first.json()
    assert d['mode']=='PAPER' and d['data']['status']=='PAPER_PENDING' and d['data']['filled_quantity']==0
    again=client.post('/api/order/place',json=request,headers=TOKEN)
    assert again.status_code==200 and again.json().get('duplicate_suppressed') is True
    different=client.post('/api/order/place',json={**request,'quantity':2},headers=TOKEN)
    assert different.status_code==409
    l=client.get('/api/oms/orders?limit=500',headers=TOKEN)
    row=next(x for x in l.json()['orders'] if x['client_order_id']==request['client_order_id'])
    assert row['status']=='PAPER_PENDING' and row['token'].startswith('PAPER:')
    mocked_connected_broker.place_order.assert_not_called()


def test_unknown_contracts_rejected_not_minted_pseudo_tokens(client):
    api.KILL_SWITCH['active']=False
    for data in [order(tradingsymbol='UNLISTED99999',symboltoken=''),
                 order(tradingsymbol='NIFTY26000CE',exchange='NFO',symboltoken='1234567'),
                 order(tradingsymbol='SBIN',symboltoken='2885')]:
        r=client.post('/api/order/place',json=data,headers=TOKEN)
        assert r.status_code==400,(data,r.text)


def test_paper_modify_cancel_and_kill(client):
    api.KILL_SWITCH['active']=False
    d=client.post('/api/order/place',json=order(),headers=TOKEN).json()
    oid=d['data']['orderid']
    m=client.post('/api/order/modify',json={'orderid':oid,'ordertype':'LIMIT','price':1280.0,'quantity':2,'tradingsymbol':'RELIANCE','symboltoken':'2885','exchange':'NSE'},headers=TOKEN)
    assert m.status_code==200,m.text
    assert m.json()['data']['status']=='PAPER_PENDING'
    kill=client.post('/api/killswitch',json={'active':True,'reason':'test kill'},headers=TOKEN)
    assert kill.status_code==200 and kill.json()['active'] is True
    assert client.post('/api/order/place',json=order(),headers=TOKEN).status_code==423
    # Permit cancelling a pending paper intent even while kill is engaged.
    c=client.post('/api/order/cancel',json={'orderid':oid},headers=TOKEN)
    assert c.status_code==200 and c.json()['data']['status']=='CANCELLED'
    assert client.post('/api/order/cancel',json={'orderid':oid},headers=TOKEN).status_code==423
    assert client.post('/api/killswitch',json={'active':'false'},headers=TOKEN).status_code==422
    assert client.post('/api/killswitch',json={'active':False,'reason':'test complete'},headers=TOKEN).status_code==200


def test_websocket_is_not_public(client):
    from starlette.websockets import WebSocketDisconnect
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect('/ws') as ws:
            ws.receive_json()
    with client.websocket_connect('/ws?operator_token='+api._ADMIN_TOKEN) as ws:
        assert ws.receive_json()['event']=='status'
        ws.send_text('ping')
        assert ws.receive_text()=='pong'


def test_market_hours_consistent_and_postclose_not_tradable():
    ist=ZoneInfo('Asia/Kolkata')
    good=datetime(2026,11,6,14,15,tzinfo=ist)
    late=datetime(2026,11,6,15,45,tzinfo=ist)
    holiday=datetime(2026,11,10,10,0,tzinfo=ist)
    assert is_regular_session(good.date()) and is_trading_day(good)
    assert market_open(good) is True
    assert market_open(late) is False and market_open(late,strict_cash_session=False) is False
    assert market_open(holiday) is False


def test_browser_does_not_synthesize_or_use_untrusted_cors_proxies():
    js=(api.ROOT/'webapp/index.html').read_text(encoding='utf-8')
    assert 'Math.sin(i * 0.27' not in js
    assert 'corsproxy.io' not in js and 'api.allorigins.win' not in js
    assert 'computeLocalTvAnalyses(TV.bars' not in js
    assert js.count('async function loadTvChartSymbol')==1
    assert all(not (api.ROOT/f).exists() for f in (
        'alphapulse_quant_v6_0_full_interactive_ui_pro_terminal.html',
        'indian_swing_screener_pro.html', 'static/index.html', 'webapp/classic.html'))


def test_no_heuristic_win_probabilities_in_score_and_api():
    import numpy as np
    import pandas as pd
    from swingscreener.scoring import score_events
    sample=pd.DataFrame([{
        'setup':'BREAKOUT','stage2':True,'lite':False,'above50':True,'extended':False,
        'rs_pct':87.,'rs_mom':90.,'sma200_up':1.,'from_high':-0.04,
        'atr10':10.,'atr50':14.,'rvol':2.1,'close_pos':0.9,'adx':32.,
        'cmf20':0.12,'obv_slope':0.15,'updown50':1.6,'acc_days':4.,'dist_days':1.,
        'rr':2.8,'atr_pct':2.4,'turnover_cr':75.,'risk_pct_px':3.5
    }])
    scored=score_events(sample)
    assert np.isfinite(scored.iloc[0]['score'])
    assert np.isnan(scored.iloc[0]['est_win_prob'])
    assert np.isnan(scored.iloc[0]['kelly_half_pct'])
    assert scored.iloc[0]['win_prob_model']=='UNAVAILABLE_NOT_OOS_CALIBRATED'
    from pathlib import Path
    api_py=(api.ROOT/'api.py').read_text(encoding='utf-8')
    assert '0.30 * score_val' not in api_py
    assert '"estWinProbPct": None' in api_py


def test_local_screener_has_no_price_or_rsi_symbol_hash_fixtures():
    src=(api.ROOT/'webapp/index.html').read_text(encoding='utf-8')
    assert '_hashSym(' not in src
    assert 'REAL_PRICE_ANCHORS' not in src
    assert 'const basePx =' not in src
    assert 'const regimeBucket = h % 20;' not in src
    assert 'no authenticated scan has been loaded.' in src
    assert 'REFERENCE_CATALOG_ONLY / NO VERIFIED PRICE' in src
    assert 'winP *' not in src
    assert 'sharpe: 1.48' not in src
    assert 'max_dd_pct: -4.2' not in src
    assert 'Browser fallback: simulate next-bar' not in src
    assert 'browser-derived signals are permitted' in src


def test_no_browser_parallel_pine_or_live_yahoo():
    source=(api.ROOT/'webapp/index.html').read_text(encoding='utf-8')
    assert 'function evaluatePineInBrowser(_bars, _code)' in source
    assert 'unsupported_browser_runtime' in source
    assert 'function computeLocalTvAnalyses(' not in source
    assert 'function computeRealIndicatorsFromBars(' not in source
    assert 'Concurrent Browser-Direct' not in source
    assert 'Server scan requested.' in source


def test_sensitive_csv_import_and_deals_require_auth(client):
    assert client.post('/api/import', json={}).status_code==401
    assert client.post('/api/deals_text',json={}).status_code==401
    assert client.post('/api/import',json={},headers={'Origin':'https://hostile.site',**TOKEN}).status_code==403


def test_paper_amend_fails_for_wrong_instrument(client):
    api.KILL_SWITCH['active']=False
    data=client.post('/api/order/place',json=order(),headers=TOKEN)
    assert data.status_code==200
    oid=data.json()['data']['orderid']
    change={'orderid':oid,'ordertype':'LIMIT','price':550.0,'quantity':1,
            'tradingsymbol':'SBIN','symboltoken':'3045','exchange':'NSE'}
    assert client.post('/api/order/modify',json=change,headers=TOKEN).status_code==400
    cancelled=client.post('/api/order/cancel',json={'orderid':oid},headers=TOKEN)
    assert cancelled.status_code==200


def test_quota_limits_and_no_unsafe_live_order_rate():
    from swingscreener.ratelimit import get_limiter, TokenBucketLimiter
    l=get_limiter('upstox')
    assert l.max_rate_per_sec<=10.0
    assert l.max_per_min<=500 and l.max_per_30min<=2000
    assert l.effective_per_min<=l.max_per_min
    assert l.effective_per_30min<=l.max_per_30min
    t=TokenBucketLimiter('test',10.0,utilization=0.925,jitter_sec=0,burst_capacity=1,max_per_min=3,max_per_30min=4)
    assert t.telemetry()['requests_1m']==0
    t.acquire(simulate_only=True)
    d=t.telemetry()
    assert d['total_requests']==1 and d['requests_30m']==1


def test_operator_token_is_not_server_exposed(client):
    for resource in ('/api/health','/api/safety','/api/state','/api/universe'):
        r=client.get(resource)
        assert r.status_code==200
        assert api._ADMIN_TOKEN not in r.text
    assert api._ADMIN_TOKEN not in (api.ROOT/'webapp/index.html').read_text(encoding='utf-8')


def test_content_compilation_and_one_canonical_pro_entrypoint():
    import subprocess, sys
    from html.parser import HTMLParser
    from pathlib import Path
    import shutil
    assert subprocess.run([sys.executable,'-m','compileall','-q',str(api.ROOT/'swingscreener'),str(api.ROOT/'api.py')]).returncode==0
    h=(api.ROOT/'webapp/index.html').read_text(encoding='utf-8')
    assert 'id="viewOverview"' in h and 'id="viewSignalsPaper"' in h
    assert not (api.ROOT/'indian_swing_screener_pro.html').exists()
    class ExtractScripts(HTMLParser):
        def __init__(self):
            super().__init__(); self.active=False; self.scripts=[]
        def handle_starttag(self,tag,attrs):
            if tag=='script':
                self.active=not dict(attrs).get('src')
                if self.active:self.scripts.append('')
        def handle_data(self,data):
            if self.active and self.scripts:self.scripts[-1]+=data
        def handle_endtag(self,tag):
            if tag=='script':self.active=False
    parser=ExtractScripts();parser.feed(h)
    assert len(parser.scripts)>=1 and any(len(x)>1000 for x in parser.scripts)
    # Node is optional on Windows for runtime, but used for JS syntax validation when available.
    if shutil.which('node'):
        for x in parser.scripts:
            assert subprocess.run(['node','--check','-'],input=x,text=True,capture_output=True).returncode==0
    if shutil.which('node'):
        assert subprocess.run(['node','--check',str(api.ROOT/'static/pro-unified.js')],capture_output=True).returncode==0
