"""Test end-to-end broker login system, OAuth 2.0 flow, and token refresh replication from MANTRA v5.12."""
import os
import json
import pytest
from pathlib import Path
from fastapi.testclient import TestClient

import api
import angel
from upstox_auth import UpstoxAuth, get_upstox_auth, reset_upstox_auth, decode_jwt_expiry, next_token_expiry


def test_upstox_auth_login_url_and_code_extraction():
    reset_upstox_auth()
    auth = get_upstox_auth()
    
    # Test extract_code
    assert auth.extract_code("test_code_123") == "test_code_123"
    assert auth.extract_code("http://127.0.0.1:6080/api/broker/upstox/callback?code=AUTH_CODE_XYZ") == "AUTH_CODE_XYZ"
    assert auth.extract_code("http://localhost:5100/?code=CODE_ABC&state=xyz") == "CODE_ABC"

    # Test login_url generation
    os.environ["UPSTOX_API_KEY"] = "test_upstox_key"
    os.environ["UPSTOX_REDIRECT_URI"] = "http://127.0.0.1:6080/api/broker/upstox/callback"
    url = auth.login_url()
    assert "https://api.upstox.com/v2/login/authorization/dialog" in url
    assert "client_id=test_upstox_key" in url
    assert "redirect_uri=http%3A%2F%2F127.0.0.1%3A6080%2Fapi%2Fbroker%2Fupstox%2Fcallback" in url


def test_upstox_auth_token_mock_exchange_and_status(tmp_path, monkeypatch):
    session_file = tmp_path / "upstox_session.json"
    auth = UpstoxAuth(token_file=session_file)

    os.environ["UPSTOX_API_KEY"] = "key123"
    os.environ["UPSTOX_API_SECRET"] = "secret123"
    os.environ["UPSTOX_REDIRECT_URI"] = "http://127.0.0.1:6080/api/broker/upstox/callback"

    # Mock requests.post to Upstox token URL
    class MockResp:
        status_code = 200
        text = '{"access_token": "mock_jwt_access_token", "user_id": "7JATYL"}'
        def json(self):
            return {"access_token": "mock_jwt_access_token", "user_id": "7JATYL"}

    import requests
    monkeypatch.setattr(requests, "post", lambda *a, **kw: MockResp())

    res = auth.complete_login("sample_code_123")
    assert res["user_id"] == "7JATYL"
    assert auth.access_token == "mock_jwt_access_token"
    assert session_file.exists()

    st = auth.status()
    assert st["broker"] == "UPSTOX"
    assert st["connected"] is True
    assert st["status"] == "CONNECTED"
    assert st["user_id"] == "7JATYL"
    assert st["hours_remaining"] >= 0


def test_angel_login_and_token_refresh(monkeypatch):
    b = angel.Angel()
    b.client_id = "TEST_ANGEL_CLIENT"
    b.pin = "1234"
    b.api_key = "test_api_key"
    b.totp_secret = "JBSWY3DPEHPK3PXP"  # Standard test base32 TOTP secret

    # Mock _request to Angel SmartAPI
    def mock_request(path, data=None, authenticated=True, min_interval=0.2, max_retries=3):
        if "loginByPassword" in path:
            return {"status": True, "data": {"jwtToken": "mock_angel_jwt", "feedToken": "mock_feed_token", "refreshToken": "mock_refresh_token"}}
        elif "generateTokens" in path:
            return {"status": True, "data": {"jwtToken": "mock_refreshed_jwt", "feedToken": "mock_refreshed_feed", "refreshToken": "mock_new_refresh"}}
        return {}

    monkeypatch.setattr(b, "_request", mock_request)

    res = b.login(pin="9999", force=True)
    assert res["status"] == "CONNECTED"
    assert b.jwt == "mock_angel_jwt"
    assert b.pin == "9999"

    # Test token refresh
    b.refresh_tokens()
    assert b.jwt == "mock_refreshed_jwt"
    assert b.feed == "mock_refreshed_feed"
    assert b.refresh == "mock_new_refresh"

    st = b.status
    assert st["broker"] == "ANGELONE"
    assert st["status"] == "CONNECTED"
    assert st["has_jwt"] is True


def test_api_broker_endpoints_end_to_end(monkeypatch):
    client = TestClient(api.app)
    auth_headers = {"X-AlphaPulse-Token": api._ADMIN_TOKEN}

    # Test /api/broker/status and /api/brokers/status (requires operator token)
    res = client.get("/api/broker/status", headers=auth_headers)
    assert res.status_code == 200
    data = res.json()
    assert data["ok"] is True
    assert "angelone" in data
    assert "upstox" in data
    assert "broker_details" in data
    assert "angel" in data["broker_details"]
    assert "upstox" in data["broker_details"]

    res_alias = client.get("/api/brokers/status", headers=auth_headers)
    assert res_alias.status_code == 200

    # Test /api/broker/upstox/login-url
    os.environ["UPSTOX_API_KEY"] = "dummy_upstox_key"
    os.environ["UPSTOX_REDIRECT_URI"] = "http://127.0.0.1:6080/api/broker/upstox/callback"
    url_res = client.get("/api/broker/upstox/login-url")
    assert url_res.status_code == 200
    assert "login_url" in url_res.json()

    # Test /api/broker/upstox/callback HTML GET redirect response
    html_res = client.get("/api/broker/upstox/callback?code=test_code_xyz")
    assert html_res.status_code == 200
    assert "text/html" in html_res.headers.get("content-type", "")

    # Test /api/broker/upstox/token direct update
    token_res = client.post("/api/broker/upstox/token", headers=auth_headers, json={"token": "test_direct_jwt_token"})
    assert token_res.status_code == 200
    assert token_res.json()["ok"] is True

    # Test /api/broker/angelone/login
    monkeypatch.setattr(api.hub.broker, "login", lambda pin=None, force=False: {"status": "CONNECTED", "client_id": "MOCK"})
    login_res = client.post("/api/broker/angelone/login", headers=auth_headers, json={"pin": "1234"})
    assert login_res.status_code == 200
    assert login_res.json()["status"] == "CONNECTED"

    # Test /api/brokers/angel/login alias
    login_alias = client.post("/api/brokers/angel/login", headers=auth_headers, json={"mpin": "1234"})
    assert login_alias.status_code == 200
    assert login_alias.json()["status"] == "CONNECTED"


def test_webapp_index_html_has_all_mantra_controls():
    html_path = Path(api.__file__).parent / "webapp" / "index.html"
    content = html_path.read_text(encoding="utf-8")

    # Angel One controls
    assert 'id="btnAngelLogin"' in content
    assert 'id="inputAngelPin"' in content
    assert 'id="btnSaveAngelCreds"' in content
    assert 'id="btnRefreshAngelToken"' in content
    assert 'id="ap64-angel-badge"' in content

    # Upstox controls
    assert 'id="btnAuthorizeUpstox"' in content
    assert 'id="inputUpstoxCode"' in content
    assert 'id="btnSubmitUpstoxCode"' in content
    assert 'id="inputUpstoxToken"' in content
    assert 'id="btnSaveUpstoxToken"' in content
    assert 'id="ap64-upstox-badge"' in content
    assert 'id="ap64-upstox-validity"' in content
    assert 'id="ap64-upstox-expires"' in content
