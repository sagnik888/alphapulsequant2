"""v6.6.5 clean-release integration regressions (offline fixtures only, never market orders)."""
from __future__ import annotations
import json
import sqlite3
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
from threading import Event
from html.parser import HTMLParser
import pytest
import api
import hybrid_core as core
from test_v661_corrected_integration import client, paper, quote, AUTH


def test_correct_release_identity_health_launcher_open_when_ready(client):
    h=client.get('/api/health').json()
    assert h['version']=='7.2.30-cash-equity-pro'
    assert client.get('/api/safety').json()['version']=='7.2.30'
    assert client.get('/openapi.json').json()['info']['version']=='7.2.30'
    html=client.get('/pro').text
    # UI release label changed; wire/API schema stays pinned to 6.8.0 for compatibility.
    assert 'AlphaPulse Quant 7.2.30 | Full Pro Research Terminal' in html
    assert h['release_build']=='7.2.30-integrity-research-hybrid'
    root=Path(api.__file__).resolve().parent
    assert '7.2.30' in (root/'start.bat').read_text(encoding='utf-8')
    assert "health.get('release_build') == '7.2.30-integrity-research-hybrid'" in (root/'tools/open_when_ready.py').read_text(encoding='utf-8')
    assert client.get('/api/safety').json()['live_order_execution_enabled'] is False


@pytest.mark.parametrize('settings',[{'completed_bars_only':'false'}, {'live_market_bar':'true'}, {'completed_bars_only':0}, {'refresh':'false'}, {'compare':'true'}, {'no_download':'false'}])
def test_scan_rejects_nonboolean_toggle_values(client,settings):
    r=client.post('/api/run/scan',headers=AUTH,json=settings)
    assert r.status_code==400,(settings,r.text)
    assert 'boolean' in r.text.lower()


def test_config_accepts_real_boolean_false():
    assert api._cfg({'completed_bars_only':False}).completed_bars_only is False
    assert api._cfg({'live_market_bar':False}).completed_bars_only is True


@pytest.mark.parametrize('mode,stop,target',[('BUY',1200,1250),('SELL',1400,1350)])
def test_paper_rejects_nonprofitable_target(client,mode,stop,target):
    r=client.post('/api/order/place',headers=AUTH,json=paper(transactiontype=mode,stoploss=stop,squareoff=target))
    assert r.status_code==400,r.text
    assert not client.get('/api/oms/orders',headers=AUTH).json()['orders']


def test_paper_idempotency_rejects_changed_target(client):
    a=client.post('/api/order/place',headers=AUTH,json=paper())
    assert a.status_code==200,a.text
    dup=client.post('/api/order/place',headers=AUTH,json=paper())
    assert dup.status_code==200 and dup.json()['duplicate_suppressed'] is True
    changed=client.post('/api/order/place',headers=AUTH,json=paper(squareoff=1600))
    assert changed.status_code==409,changed.text


def test_combined_scale_in_single_position_risk_cap(tmp_path,monkeypatch):
    monkeypatch.setattr(api,'DB',tmp_path/'p.sqlite3')
    with api._connect() as con:
        # Existing 9 shares * (1300-1200) = 900 risk; added 2 * 100 = 200;
        # set cap to 1000 so each ticket fits but the merged position does not.
        con.execute("INSERT INTO paper_positions (exchange,symbol,qty,avg_price,realized_pnl,fees_paid,sector,updated,risk_inr,stoploss,target) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    ('NSE','RELIANCE',9,1300.,0.,0.,'Energy',core.now(),900.,1200.,1500.))
        monkeypatch.setenv('MAX_ORDER_RISK_PCT','0.1')  # 1000 / 1,000,000
        with pytest.raises(ValueError,match='Consolidated paper position'):
            core.evaluate(con,symbol='RELIANCE',side='BUY',qty=2,price=1300,stop=1200,target=1500,sector='Energy',producttype='INTRADAY')
        assert con.execute("SELECT qty FROM paper_positions WHERE symbol='RELIANCE'").fetchone()[0]==9


def test_protection_priority_cancels_pending_close_ticket(client):
    a=client.post('/api/order/place',headers=AUTH,json=paper())
    assert a.status_code==200,a.text
    time.sleep(.02);quote(1290)
    a=client.post('/api/paper/reconcile',headers=AUTH)
    assert a.status_code==200 and len(a.json()['fills'])==1,a.text
    close=client.post('/api/paper/close',headers=AUTH,json={'tradingsymbol':'RELIANCE','quantity':2,'limit_price':1550})
    # Contract supports operator order close; if path changes, use current route shown in OpenAPI.
    assert close.status_code==200,close.text
    with api._connect() as con:
        assert con.execute("SELECT COUNT(*) FROM orders WHERE status='PAPER_PENDING'").fetchone()[0]==1
    time.sleep(.02);quote(1150)
    result=client.post('/api/paper/reconcile',headers=AUTH)
    assert result.status_code==200,result.text
    assert len(result.json()['protective_exits'])==1
    assert result.json()['protective_exits'][0]['assumed_price']==1150
    assert result.json()['remaining_pending']==0
    assert client.get('/api/paper/positions',headers=AUTH).json()['positions']==[]
    with api._connect() as con:
        assert con.execute("SELECT COUNT(*) FROM orders WHERE status='CANCELLED'").fetchone()[0]==1
    assert client.get('/api/audit/verify',headers=AUTH).json()['ok']


def test_scanner_cancellation_retains_job_slot_and_no_stale_publication(client,tmp_path,monkeypatch):
    started=Event();release=Event()
    def fake_scan(_):
        started.set()
        if not release.wait(timeout=5):
            raise RuntimeError('test worker timeout')
        return {'success':'should NEVER publish canceled payload'}
    monkeypatch.setitem(api.FUNCTIONS,'scan',fake_scan)
    output=tmp_path/'last_scan.json'
    output.write_text('{"untouched":true}',encoding='utf-8')
    monkeypatch.setitem(api.FILES,'scan',output)
    old=dict(api.J['scan'])
    try:
        r=client.post('/api/run/scan',headers=AUTH,json={'completed_bars_only':True})
        assert r.status_code==200,r.text
        rid=r.json()['id']
        assert started.wait(timeout=2)
        stop=client.post('/api/stop/scan',headers=AUTH)
        assert stop.status_code==200 and stop.json()['state']=='stopping',stop.text
        assert client.post('/api/run/bt',headers=AUTH,json={}).status_code==409
        assert api.TASKS.get('scan')==rid
        release.set()
        for _ in range(300):
            if 'scan' not in api.TASKS:break
            time.sleep(.01)
        assert 'scan' not in api.TASKS
        assert client.get(f'/api/runs/{rid}').json()['status']=='cancelled'
        assert json.loads(output.read_text(encoding='utf-8'))=={'untouched':True}
    finally:
        release.set()
        api.J['scan'].clear();api.J['scan'].update(old)


def test_paper_unprotected_legacy_exposure_unknown_until_protected(client):
    with api._connect() as con:
        con.execute('INSERT INTO paper_positions (exchange,symbol,qty,avg_price,realized_pnl,fees_paid,sector,updated,risk_inr,stoploss,target) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                    ('NSE','RELIANCE',2,1300.,0.,0.,'Energy',core.now(),0.,0.,0.))
    snap=client.get('/api/rms/status',headers=AUTH).json()
    assert snap['risk_complete'] is False and snap['open_heat_pct'] is None
    assert snap['unprotected_position_count']==1
    assert client.post('/api/order/place',headers=AUTH,json=paper(client_order_id='UNPROTECTED')).status_code==400


def test_restricted_pine_request_limits_apply_before_processing(client):
    for body in ({'symbol':'RELIANCE','mode':'invalid'}, {'pine_code':'x'*40001}, {'limit':501}):
        r=client.post('/api/tv/pine/scan',headers=AUTH,json=body)
        assert r.status_code==422,r.text


def test_dashboard_html_id_uniqueness_and_js_references(client):
    html=client.get('/pro').text
    ids=[]
    class Extract(HTMLParser):
        def handle_starttag(self,tag,attrs):
            v=dict(attrs).get('id')
            if v:ids.append(v)
    Extract().feed(html)
    assert len(ids)==len(set(ids)),[x for x in ids if ids.count(x)>1][:8]
    assert all(text in html for text in ('ap65-positions','ap64-orders','ap64-operator-token'))


def test_hypothetical_macro_does_not_call_network_or_show_pseudo_market_levels(client,monkeypatch):
    from swingscreener import macro,service
    def forbid(*args,**kw):
        raise AssertionError('Hypothetical scenario must never access live Yahoo network')
    monkeypatch.setattr(macro,'fetch_live_macro_indicators',forbid)
    import time
    before=time.monotonic()
    scenario=client.get('/api/macro/analyze?scenario=crude_spike')
    assert scenario.status_code==200,scenario.text
    result=scenario.json()
    assert time.monotonic()-before < 5
    assert result['scenario_mode']=='HYPOTHETICAL_NOT_LIVE'
    assert result['market_data_verified'] is False
    assert result['inputs']['brent_usd'] is None
    assert result['inputs']['source']=='HYPOTHETICAL_SCENARIO_USER_OR_PRESET_ASSUMPTIONS'


def test_unverified_live_macro_never_injects_scores_into_scans(monkeypatch):
    from swingscreener import macro
    monkeypatch.setattr(macro,'fetch_live_macro_indicators',lambda *a,**k:{'is_live_synced':False,'source':'UNVERIFIED_TEST'})
    result=macro.analyze_macro_impact(scenario='live')
    assert result['status']=='unavailable'
    assert result['sub_industries']==[] and result['top_beneficiaries']==[]
    assert result['market_data_verified'] is False
