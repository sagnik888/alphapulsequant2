"""v6.6.2 end-to-end OFFLINE regression checks; synthetic prices appear ONLY in tests."""
from __future__ import annotations
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
import json
import math
import sqlite3
import time
from unittest.mock import MagicMock

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

import api
import hybrid_core as core
from swingscreener import sessions, service
from swingscreener.safe_expression import safe_expression

AUTH={'X-AlphaPulse-Token':api._ADMIN_TOKEN}

@pytest.fixture
def client(tmp_path,monkeypatch):
    # Existing legacy order fixtures model a verified open cash session, not the
    # present wall-clock date (which may be an NSE holiday). Separate session
    # tests verify fail-closed non-trading dates.
    monkeypatch.setattr('swingscreener.sessions.market_open',lambda *a,**k: True)
    monkeypatch.setattr(api,'DB',tmp_path/'research_paper.sqlite3')
    monkeypatch.setattr(api,'KILL_SWITCH_FILE',tmp_path/'kill.json')
    saved=dict(api.KILL_SWITCH)
    api.KILL_SWITCH.update(active=False,reason='',updated_at=None)
    original=(api.hub.active,api.hub.broker,api.hub.last_ticks)
    api.hub.active=False
    api.hub.last_ticks={}
    with TestClient(api.app) as c:
        yield c
    api.KILL_SWITCH.clear();api.KILL_SWITCH.update(saved)
    api.hub.active,api.hub.broker,api.hub.last_ticks=original


def paper(**updates):
    req={'tradingsymbol':'RELIANCE','symboltoken':'2885','exchange':'NSE',
         'transactiontype':'BUY','ordertype':'LIMIT','producttype':'INTRADAY',
         'execution_mode':'PAPER','price':1300,'quantity':2,'stoploss':1200,
         'squareoff':1500,'client_order_id':'V661_TEST_1'}
    req.update(updates)
    return req


def quote(price):
    now=datetime.now(timezone.utc).isoformat()
    api.hub.active=True
    api.hub.broker=MagicMock(jwt='test-only-no-network')
    api.hub.last_ticks={(1,'2885'):{'exchangeType':1,'token':'2885','price':price,
                         '_trusted_feed':True,'timestamp':now,'_received_utc':now}}


def test_all_job_mutators_reject_anonymous_before_job_lookup(client,monkeypatch):
    for url in ['/api/calendar/import', '/api/universe/master/import', '/api/order/place']:
        r=client.post(url)
        assert r.status_code==401,(url,r.text)
    calls=[]
    monkeypatch.setattr(api,'_launch_job',lambda kind,p,status_code=200: calls.append(kind) or {'ok':True})
    assert client.post('/api/run/scan',json={}).status_code==401
    assert client.post('/api/run/scan',headers=AUTH,json={}).status_code==200
    assert calls==['scan']


def test_fail_closed_database_error_never_creates_temp_fallback(tmp_path,monkeypatch):
    path=tmp_path/'nonexistent'/'not_writable.sqlite3'
    monkeypatch.setattr(api,'DB',path)
    with pytest.raises(RuntimeError,match='refusing temporary fallback'):
        api._connect()
    assert not path.exists()


@pytest.mark.parametrize('legacy_columns',[9,11])
def test_legacy_position_tables_migrate_without_loss(tmp_path,monkeypatch,legacy_columns):
    dest=tmp_path/'old.sqlite3'
    with sqlite3.connect(dest) as con:
        con.execute('CREATE TABLE paper_positions (exchange TEXT,symbol TEXT,qty INTEGER,avg_price REAL,realized_pnl REAL,fees_paid REAL,sector TEXT,updated TEXT,risk_inr REAL'+(',stoploss REAL,target REAL' if legacy_columns==11 else '')+',PRIMARY KEY(exchange,symbol))')
        values=('NSE','RELIANCE',3,1300.,42.,7.,'Energy',core.now(),300.)
        if legacy_columns==11: values+=(1200.,1500.)
        con.execute(f'INSERT INTO paper_positions VALUES({",".join("?" for _ in values)})',values)
    monkeypatch.setattr(api,'DB',dest)
    with api._connect() as con:
        con.row_factory=sqlite3.Row
        r=dict(con.execute("SELECT * FROM paper_positions WHERE symbol='RELIANCE'").fetchone())
        assert r['qty']==3 and r['realized_pnl']==42.0 and r['risk_inr']==300.0
        assert r['stoploss']==(1200 if legacy_columns==11 else 0)
        assert r['target']==(1500 if legacy_columns==11 else 0)
        assert con.execute('SELECT COUNT(*) FROM schema_migrations WHERE version=661').fetchone()[0]==1
        core.initialize(con)
        assert con.execute('SELECT COUNT(*) FROM schema_migrations WHERE version=661').fetchone()[0]==1


def test_legacy_eleven_column_table_accepts_new_paper_fill(tmp_path,monkeypatch):
    dest=tmp_path/'v652.sqlite3'
    with sqlite3.connect(dest) as con:
        con.execute('CREATE TABLE paper_positions (exchange TEXT,symbol TEXT,qty INTEGER,avg_price REAL,realized_pnl REAL,fees_paid REAL,sector TEXT,updated TEXT,risk_inr REAL,stoploss REAL,target REAL,PRIMARY KEY(exchange,symbol))')
    monkeypatch.setattr(api,'DB',dest)
    with api._connect() as con:
        order={'client_order_id':'LEGACY_FILL_TEST','mode':'PAPER','status':'PAPER_PENDING',
               'exchange':'NSE','symbol':'RELIANCE','side':'BUY','qty':2,'price':1300,
               'stoploss':1200,'squareoff':1500}
        con.execute('INSERT INTO orders (client_order_id,mode,status,symbol,exchange) VALUES(?,?,?,?,?)',
                    ('LEGACY_FILL_TEST','PAPER','PAPER_PENDING','RELIANCE','NSE'))
        fill=core.apply_simulated_fill(con,order,1290,datetime.now(timezone.utc).isoformat())
        assert fill['qty']==2
        assert con.execute('SELECT qty,stoploss,target,risk_inr FROM paper_positions').fetchone()==(2,1200,1500,200)


def test_operator_reconciliation_stop_gap_is_conservative_and_idempotent(client):
    r=client.post('/api/order/place',headers=AUTH,json=paper())
    assert r.status_code==200,r.text
    time.sleep(.018)
    quote(1295)
    r=client.post('/api/paper/reconcile',headers=AUTH)
    assert r.status_code==200 and len(r.json()['fills'])==1,r.text
    pos=client.get('/api/paper/positions',headers=AUTH).json()['positions'][0]
    assert pos['stoploss']==1200 and pos['target']==1500 and pos['risk_inr']==200
    # tighter protection persists in backend and is audit chained.
    r=client.post('/api/paper/protection',headers=AUTH,json={'tradingsymbol':'RELIANCE','stoploss':1210,'target':1500})
    assert r.status_code==200,r.text
    assert r.json()['risk_inr']==180
    # Cannot loosen a protective stop.
    assert client.post('/api/paper/protection',headers=AUTH,json={'tradingsymbol':'RELIANCE','stoploss':1200}).status_code==400
    assert client.post('/api/killswitch',headers=AUTH,json={'active':True}).status_code==200
    time.sleep(.018)
    quote(1180)  # gap below stop: price MUST be 1180 (worse than 1210)
    result=client.post('/api/paper/reconcile',headers=AUTH)
    assert result.status_code==200,result.text
    payload=result.json()
    assert payload['protection_monitor_continuous'] is False
    assert len(payload['protective_exits'])==1
    assert payload['protective_exits'][0]['trigger_type']=='STOP'
    assert payload['protective_exits'][0]['assumed_price']==1180
    assert client.get('/api/paper/positions',headers=AUTH).json()['positions']==[]
    assert client.post('/api/paper/reconcile',headers=AUTH).status_code==423
    with api._connect() as con:
        assert con.execute("SELECT COUNT(*) FROM paper_fills WHERE client_order_id LIKE 'AP_PAPER_STOP_%'").fetchone()[0]==1
    assert client.get('/api/audit/verify',headers=AUTH).json()['ok']


def test_operator_target_simulation_uses_target_price_not_optimistic_tick(client):
    assert client.post('/api/order/place',headers=AUTH,json=paper()).status_code==200
    time.sleep(.018);quote(1290)
    assert len(client.post('/api/paper/reconcile',headers=AUTH).json()['fills'])==1
    time.sleep(.018);quote(1550)
    payload=client.post('/api/paper/reconcile',headers=AUTH).json()
    assert len(payload['protective_exits'])==1
    exit=payload['protective_exits'][0]
    assert exit['trigger_type']=='TARGET' and exit['assumed_price']==1500
    assert client.get('/api/paper/positions',headers=AUTH).json()['positions']==[]


def test_operator_amend_changes_pending_limit_stop_target_with_risk_recheck(client):
    assert client.post('/api/order/place',headers=AUTH,json=paper()).status_code==200
    order=client.get('/api/oms/orders',headers=AUTH).json()['orders'][0]
    body={'orderid':order['broker_order_id'],'tradingsymbol':'RELIANCE',
          'symboltoken':order['token'],'exchange':'NSE','ordertype':'LIMIT',
          'price':1320,'quantity':2,'stoploss':1210,'squareoff':1540}
    r=client.post('/api/order/modify',headers=AUTH,json=body)
    assert r.status_code==200,r.text
    order=client.get('/api/oms/orders',headers=AUTH).json()['orders'][0]
    assert order['price']==1320 and order['stoploss']==1210 and order['squareoff']==1540
    assert client.post('/api/order/modify',headers=AUTH,json={**body,'stoploss':1330}).status_code==400
    assert client.get('/api/audit/verify',headers=AUTH).json()['ok']


def test_math_functions_and_undefined_values_are_not_fabricated():
    close=np.array([1.,4.,0.,-1.,np.nan])
    n=len(close)
    assert np.allclose(safe_expression('sqrt(abs(close))',{'close':close},n)[:4],[1,2,0,1])
    vals=safe_expression('close/0',{'close':close},n)
    assert np.isnan(vals).all() and not np.isinf(vals).any()
    assert np.isnan(safe_expression('close%0',{'close':close},n)).all()
    assert np.isnan(safe_expression('sqrt(close)',{'close':close},n)[3])
    assert np.isnan(safe_expression('log(close)',{'close':close},n)[2])
    assert np.allclose(safe_expression('nz(close)',{'close':close},n),[1,4,0,-1,0])
    assert np.allclose(safe_expression('floor(close/2)',{'close':close},n)[:4],[0,2,0,-1])
    with pytest.raises(ValueError):safe_expression('round(close,999)',{'close':close},n)


def test_calendar_unknown_year_fails_closed_and_curated_year_is_source_labelled(tmp_path,client,monkeypatch):
    monkeypatch.setattr(sessions,'CALENDAR_FOLDER',tmp_path/'calendars')
    sessions._extra_calendars.cache_clear()
    clock=datetime(2027,1,7,13,0,tzinfo=sessions.IST)
    assert not sessions.calendar_supported(clock.date())
    assert sessions.last_completed_daily_session(clock) is None
    bars=pd.DataFrame({'close':[100.0]},index=pd.DatetimeIndex(['2026-12-31']))
    q=service._cache_quality(bars,'1D',now=clock)
    assert q['stale'] and q['reason']=='EXCHANGE_CALENDAR_UNVERIFIED'
    cal={'year':2027,'source_document':'NSE official calendar - OFFLINE TEST FIXTURE, not real dates',
         'holidays':['2027-01-01'],'special_sessions':[]}
    r=client.post('/api/calendar/import',headers=AUTH,files={'file':('cal.json',json.dumps(cal),'application/json')})
    assert r.status_code==200,r.text
    assert r.json()['calendar']['broker_verified'] is False
    assert sessions.calendar_supported(clock.date())
    assert sessions.last_completed_daily_session(clock).isoformat()=='2027-01-06'
    assert service._cache_quality(bars,'1D',now=clock)['stale'] is True
    assert sessions.calendar_status(clock)['status']=='USER_IMPORTED_REFERENCE_NOT_INDEPENDENTLY_VERIFIED'
    sessions._extra_calendars.cache_clear()


def test_fundamental_roe_and_aligned_fcf_math(client):
    base='symbol,fiscal_year,source,asof,revenue_cr,pat_cr,eps,roce_pct,roe_pct,debt_equity,fcf_cr,pe,promoter_pct,marketcap_cr\n'
    lines=[]
    for i,year in enumerate(range(2022,2026)):
        lines.append(f'RELIANCE,{year},Audited Exchange Filing,2026-04-01,{100*(1.2**i):.3f},{10*(1.2**i):.3f},{1*(1.2**i):.3f},20,{12+i},0.3,{5+i},25,51,10000\n')
    csv=(base+''.join(lines)).encode()
    assert client.post('/api/fundamentals/import',headers=AUTH,files={'file':('e.csv',csv,'text/csv')}).status_code==200
    resp=client.get('/api/fundamentals/screen?min_years=3&min_roce=15&max_debt=1',headers=AUTH)
    assert resp.status_code==200,resp.text
    x=resp.json()['rows'][0]
    assert x['roe_median_pct']==13.5
    assert x['fcf_conversion_pct']==round(sum(range(5,9))/sum(10*(1.2**i) for i in range(4))*100,2)
    assert client.get('/api/fundamentals/screen?min_roce=101',headers=AUTH).status_code==422


def test_frontend_backend_contract_and_explicit_warning(client):
    content=client.get('/pro').text
    ids=[]
    class Parser(HTMLParser):
        def handle_starttag(self,tag,attrs):
            val=dict(attrs).get('id')
            if val:ids.append(val)
    Parser().feed(content)
    assert len(set(ids))==len(ids)
    for key in ['ap661-amend-form','ap661-protection-form','ap661-preview',
                'ap661-min-years','ap661-min-roce','ap661-max-debt','ap661-calendar-form',
                'ap66-mtm-rows','ap65-positions']:
        assert key in ids
    js=(api.ROOT/'static/hybrid-ui.js').read_text(encoding='utf-8')
    assert "api('/api/paper/protection'" in js
    assert 'api(`/api/fundamentals/screen?min_years=' in js
    assert "api('/api/paper/mark-to-market')" in js
    assert 'operator-requested' in content.lower()
    assert client.get('/api/safety').json()['live_order_execution_enabled'] is False
    assert client.post('/api/order/place',headers=AUTH,json=paper(execution_mode='LIVE')).status_code in [400,423]
