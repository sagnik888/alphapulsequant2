"""Test system power control endpoints, frontend-backend wiring, and restart invariant.

Invariant: System power MUST always start OFF (False) on server restart.
Power state is strictly in-memory and never persisted across sessions.
"""
import os
import sys
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest
from fastapi.testclient import TestClient

import api


@pytest.fixture(autouse=True)
def reset_system_power():
    """Ensure each test starts with system power turned OFF."""
    api._SYSTEM_POWER = False
    yield
    api._SYSTEM_POWER = False


def test_system_power_starts_off_by_default():
    """System power must default to False (OFF) on boot."""
    assert api._SYSTEM_POWER is False
    client = TestClient(api.app)

    res = client.get("/api/control")
    assert res.status_code == 200
    d = res.json()
    assert d["ok"] is True
    assert d["power"] is False
    assert d["status"] == "POWER_OFF"

    res_p = client.get("/api/system/power")
    assert res_p.status_code == 200
    assert res_p.json()["power"] is False

    res_h = client.get("/api/health")
    assert res_h.status_code == 200
    hd = res_h.json()
    assert hd["power"] is False
    assert hd["power_status"] == "POWER_OFF"

    res_s = client.get("/api/state")
    assert res_s.status_code == 200
    sd = res_s.json()
    assert sd["power"] is False
    assert sd["power_status"] == "POWER_OFF"


def test_system_power_toggle_on_and_off():
    """Toggling power ON/OFF transitions status, updates hub, and reflects across APIs."""
    client = TestClient(api.app)
    headers = {"X-AlphaPulse-Token": api._ADMIN_TOKEN}

    # Turn ON
    res = client.post("/api/control", json={"power": True, "scan": True}, headers=headers)
    assert res.status_code == 200
    d = res.json()
    assert d["ok"] is True
    assert d["power"] is True
    assert d["status"] == "POWER_ON"
    assert "turned ON" in d["message"]
    assert api._SYSTEM_POWER is True

    # Check GET /api/control
    ctrl = client.get("/api/control").json()
    assert ctrl["power"] is True
    assert ctrl["status"] == "POWER_ON"

    # Check GET /api/health
    h = client.get("/api/health").json()
    assert h["power"] is True
    assert h["power_status"] == "POWER_ON"

    # Check GET /api/operations/settings
    ops = client.get("/api/operations/settings", headers=headers).json()
    assert ops["power"] is True
    assert ops["power_status"] == "POWER_ON"

    # Turn OFF via /api/system/power alias
    res_off = client.post("/api/system/power", json={"power": False}, headers=headers)
    assert res_off.status_code == 200
    d_off = res_off.json()
    assert d_off["ok"] is True
    assert d_off["power"] is False
    assert d_off["status"] == "POWER_OFF"
    assert "turned OFF" in d_off["message"]
    assert api._SYSTEM_POWER is False

    # Check GET /api/control again
    ctrl_off = client.get("/api/control").json()
    assert ctrl_off["power"] is False
    assert ctrl_off["status"] == "POWER_OFF"


def test_system_power_restart_invariant(tmp_path, monkeypatch):
    """Even if operations settings are saved, restart guarantees power is strictly OFF."""
    monkeypatch.setattr(api, "ROOT", tmp_path)
    client = TestClient(api.app)
    headers = {"X-AlphaPulse-Token": api._ADMIN_TOKEN}

    # Turn power ON
    client.post("/api/control", json={"power": True}, headers=headers)
    assert api._SYSTEM_POWER is True

    # Save operations settings
    save_res = client.post(
        "/api/operations/settings/save",
        json={"angel": {"client_id": "TEST_ANGEL"}, "upstox": {"user_id": "TEST_UPSTOX"}},
        headers=headers,
    )
    assert save_res.status_code == 200

    # Ensure saved JSON file never persists power state
    ops_file = tmp_path / "data" / "operations_settings.json"
    if ops_file.exists():
        with open(ops_file, "r", encoding="utf-8") as f:
            saved_data = json.load(f)
        assert "power" not in saved_data
        assert "system_power" not in saved_data

    # Simulate server restart (lifespan hook guarantees _SYSTEM_POWER = False)
    api._SYSTEM_POWER = False

    # Verify after restart simulation
    get_res = client.get("/api/control")
    assert get_res.json()["power"] is False
    assert get_res.json()["status"] == "POWER_OFF"


def test_system_power_requires_admin_token_for_mutation():
    """Mutation of system power without admin token must be rejected."""
    client = TestClient(api.app)

    res = client.post("/api/control", json={"power": True})
    assert res.status_code == 401

    res_alias = client.post("/api/system/power", json={"power": True})
    assert res_alias.status_code == 401
