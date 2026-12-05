"""Test persistent operations settings, Angel One credentials preservation across restarts, and reset handling."""
import os
import sys
import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest
from fastapi.testclient import TestClient

import api
import angel
from angel import Angel


@pytest.fixture(autouse=True)
def clean_test_secrets(tmp_path, monkeypatch):
    """Ensure tests run against temporary clean session and secret files."""
    test_session = tmp_path / "angel_session.json"
    test_secrets = tmp_path / "broker_secrets.env"
    test_ops = tmp_path / "operations_settings.json"

    monkeypatch.setattr(angel, "SESSION_FILE", str(test_session))
    monkeypatch.setattr(angel, "SECRETS_FILE", str(test_secrets))
    monkeypatch.setattr(api, "ROOT", tmp_path)

    yield {
        "session": test_session,
        "secrets": test_secrets,
        "ops": test_ops,
    }

    # Cleanup
    for p in (test_session, test_secrets, test_ops):
        if p.exists():
            try:
                p.unlink()
            except Exception:
                pass


def test_angel_credentials_persistence_and_restore(clean_test_secrets):
    b1 = Angel()
    b1.update_credentials(
        client_id="TEST_CLIENT_99",
        pin="4321",
        api_key="TEST_API_KEY_99",
        totp_secret="JBSWY3DPEHPK3PXP",
    )
    assert b1.configured() is True
    assert clean_test_secrets["session"].exists()

    with open(clean_test_secrets["session"], "r", encoding="utf-8") as f:
        data = json.load(f)
    assert data["client_id"] == "TEST_CLIENT_99"
    assert data["api_key"] == "TEST_API_KEY_99"
    assert data["pin"] == "4321"
    assert data["totp_secret"] == "JBSWY3DPEHPK3PXP"

    # Simulate restart with new instance
    for k in ("ANGEL_CLIENT_ID", "ANGELONE_CLIENT_ID", "ANGEL_PIN", "ANGELONE_PIN",
              "ANGEL_API_KEY", "ANGELONE_API_KEY", "ANGEL_TOTP_SECRET", "ANGELONE_TOTP_SECRET"):
        os.environ.pop(k, None)

    b2 = Angel()
    assert b2.configured() is True
    assert b2.client_id == "TEST_CLIENT_99"
    assert b2.api_key == "TEST_API_KEY_99"
    assert b2.pin == "4321"
    assert b2.totp_secret == "JBSWY3DPEHPK3PXP"


def test_operations_settings_save_and_get_endpoints(clean_test_secrets):
    client = TestClient(api.app)
    headers = {"X-AlphaPulse-Token": api._ADMIN_TOKEN}

    payload = {
        "angel": {
            "client_id": "OP_ANGEL_101",
            "pin": "9876",
            "api_key": "OP_KEY_101",
            "totp_secret": "LL6DDUY67MHDJIGYJCAYP6VRXU",
            "public_ip": "106.0.0.1",
        },
        "upstox": {
            "user_id": "USER_UP_1",
            "api_key": "UP_KEY_1",
            "api_secret": "UP_SECRET_1",
            "redirect_uri": "http://127.0.0.1:6080/api/broker/upstox/callback",
            "token": "MOCK_UPSTOX_JWT",
        },
        "general": {"dark_mode": True}
    }

    res = client.post("/api/operations/settings/save", json=payload, headers=headers)
    assert res.status_code == 200
    data = res.json()
    assert data["ok"] is True

    # Check GET /api/operations/settings
    get_res = client.get("/api/operations/settings", headers=headers)
    assert get_res.status_code == 200
    s = get_res.json()
    assert s["ok"] is True
    assert s["angelone"]["client_id"] == "OP_ANGEL_101"
    assert s["angelone"]["has_pin"] is True
    assert s["angelone"]["has_totp"] is True
    assert s["upstox"]["user_id"] == "USER_UP_1"
    assert s["upstox"]["has_api_secret"] is True


def test_system_restart_simulation_retains_settings(clean_test_secrets):
    client = TestClient(api.app)
    headers = {"X-AlphaPulse-Token": api._ADMIN_TOKEN}

    # Save settings
    client.post("/api/operations/settings/save", json={
        "angel": {
            "client_id": "RESTART_CLIENT_88",
            "pin": "1234",
            "api_key": "RESTART_KEY_88",
            "totp_secret": "JBSWY3DPEHPK3PXP",
        }
    }, headers=headers)

    # Clear environment variables
    for k in ("ANGEL_CLIENT_ID", "ANGELONE_CLIENT_ID", "ANGEL_PIN", "ANGELONE_PIN",
              "ANGEL_API_KEY", "ANGELONE_API_KEY", "ANGEL_TOTP_SECRET", "ANGELONE_TOTP_SECRET"):
        os.environ.pop(k, None)

    # Re-run environment load
    api._load_env()

    # Re-check via status endpoint
    st_res = client.get("/api/broker/status", headers=headers)
    assert st_res.status_code == 200
    b_st = st_res.json()
    assert b_st["angelone"]["client_id"] == "RESTART_CLIENT_88"
    assert b_st["angelone"]["configured"] is True


def test_operations_settings_reset_endpoint(clean_test_secrets):
    client = TestClient(api.app)
    headers = {"X-AlphaPulse-Token": api._ADMIN_TOKEN}

    # Save first
    client.post("/api/operations/settings/save", json={
        "angel": {
            "client_id": "TO_BE_RESET_00",
            "pin": "1111",
            "api_key": "KEY_00",
            "totp_secret": "JBSWY3DPEHPK3PXP",
        }
    }, headers=headers)
    assert api.hub.broker.configured() is True

    # Reset
    reset_res = client.post("/api/operations/settings/reset", headers=headers)
    assert reset_res.status_code == 200
    assert reset_res.json()["ok"] is True

    # Verify reset
    assert api.hub.broker.configured() is False
    assert api.hub.broker.client_id == ""
    assert api.hub.broker.jwt is None
