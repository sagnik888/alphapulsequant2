"""6.6.5 operator authorization and scan browser contract (offline only)."""
from pathlib import Path
from fastapi.testclient import TestClient
import api

ROOT=Path(api.__file__).resolve().parent
AUTH={'X-AlphaPulse-Token':api._ADMIN_TOKEN}


def test_operator_probe_requires_valid_secret_and_never_reflects_it():
    with TestClient(api.app) as c:
        assert c.get('/api/operator/check').status_code==401
        assert c.get('/api/operator/check',headers={'X-AlphaPulse-Token':'not-a-valid-token'}).status_code==401
        r=c.get('/api/operator/check',headers=AUTH)
        assert r.status_code==200 and r.json()=={'authorized':True,'scope':'LOCAL_OPERATOR','version':'7.2.30'}
        assert api._ADMIN_TOKEN not in r.text
        assert r.headers.get('cache-control')=='no-store'


def test_scan_requires_server_operator_token(monkeypatch):
    with TestClient(api.app) as c:
        called=[]
        monkeypatch.setattr(api,'_launch_job',lambda kind,p,status_code=200: called.append(kind) or {'ok':True})
        assert c.post('/api/run/scan',json={'completed_bars_only':True}).status_code==401
        assert c.post('/api/stop/scan').status_code==401
        assert called==[]
        assert c.post('/api/run/scan',headers=AUTH,json={'completed_bars_only':True}).status_code==200
        assert called==['scan']
        assert c.post('/api/stop/scan',headers=AUTH).status_code in (200,202)


def test_frontend_requires_operator_dialog():
    html=(ROOT/'webapp/index.html').read_text(encoding='utf-8')
    js=(ROOT/'static/pro-unified.js').read_text(encoding='utf-8')
    assert 'id="ap663-auth-dialog"' in html
    assert 'window.ap64EnsureOperator=' in js
    assert 'return requestOperatorToken(action)' in js
    assert 'const isScan = url.includes(' not in js


def test_broker_gateways_and_95_percent_rate_limits():
    with TestClient(api.app) as c:
        assert c.get('/api/broker/status').status_code == 401
        r = c.get('/api/broker/status',headers=AUTH)
        assert r.status_code == 200
        d = r.json()
        assert d['ok'] is True
        assert d['angelone']['target_utilization_pct'] == 95.0
        assert d['angelone']['effective_rate_per_sec'] == 2.85
        assert d['upstox']['target_utilization_pct'] == 95.0
        assert d['upstox']['effective_rate_per_sec'] == 9.5
        assert d['yahoo']['target_utilization_pct'] == 95.0


def test_webhooks_log_without_operator_token():
    with TestClient(api.app) as c:
        assert c.post('/api/webhook/angelone',json={'unauthorized':True}).status_code==401
        r1 = c.post('/api/webhook/angelone', headers=AUTH, json={'event': 'order_update', 'status': 'COMPLETE'})
        assert r1.status_code == 200 and r1.json()['ok'] is True
        r2 = c.post('/api/webhook/upstox', headers=AUTH, json={'event': 'trade', 'trade_id': 'T123'})
        assert r2.status_code == 200 and r2.json()['ok'] is True
        evs = c.get('/api/webhook/events',headers=AUTH).json()
        assert evs['count'] >= 2


def test_release_identity_no_live_execution():
    with TestClient(api.app) as c:
        assert c.get('/api/safety').json()['version']=='7.2.30'
        assert c.get('/api/safety').json()['live_order_execution_enabled'] is False
        assert c.get('/api/health').json()['version'].startswith('7.2.30')


def test_scan_rows_tolerate_duplicate_column_lists():
    """Regression: the scan 'rows' payload is built from SHOW + overlapping extras
    (os_score/ob_score/adx/event_days/...). A duplicated label makes df[c] non-unique
    and previously crashed pandas to_json(orient='records'), failing every scan that
    produced at least one triggered setup."""
    import pandas as pd
    from swingscreener.service import _rows
    from swingscreener.screen import SHOW
    df = pd.DataFrame([{"key": "AAA", "os_score": 1.0, "adx": 20.0, "event_days": 3.0}])
    overlapping = ["sector_rs", "mcap_cr", "os_score", "ob_score", "er20",
                   "rs_resid", "beta252", "adx", "event_days"]
    rows = _rows(df, SHOW + overlapping, 10)   # must not raise
    assert len(rows) == 1 and rows[0]["key"] == "AAA"


def test_angelone_credentials_endpoint_and_lockout_guard(tmp_path, monkeypatch):
    monkeypatch.setattr(api, 'ROOT', tmp_path)
    (tmp_path / '.env').write_text('ANGEL_CLIENT_ID=ORIG\n', encoding='utf-8')
    with TestClient(api.app) as c:
        assert c.post('/api/broker/angelone/credentials',json={'pin':'1234'}).status_code==401
        r = c.post('/api/broker/angelone/credentials', headers=AUTH, json={
            'client_id': 'TESTCLIENT1',
            'pin': '1234',
            'api_key': 'testapikey',
            'totp_secret': 'TESTTOTPSECRET'
        })
        assert r.status_code == 200 and r.json()['ok'] is True
        assert api.hub.broker.client_id == 'TESTCLIENT1'
        assert api.hub.broker.pin == '1234'
        # Verify lockout detection prevents account hammering
        from angel import _is_pin_lockout
        assert _is_pin_lockout("INVALID MPIN. Attempt 2/5. Please try again.") is True
        assert _is_pin_lockout("MPIN attempts exceeded limit. Please try again after 30 mins") is True

