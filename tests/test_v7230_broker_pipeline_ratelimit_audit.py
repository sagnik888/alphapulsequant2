"""Comprehensive Test & Audit Suite for Broker API Data Pipelines, Rate Limiting, and 95% Ping Ceiling Tuning.

Validates:
1. Mathematical 95% max ping utilization ceiling (0.90..0.95 clamp).
2. Angel One SmartAPI 3.0 req/s ceiling -> 2.85 req/s effective (95% max).
3. Upstox V3 API 10.0 req/s ceiling -> 9.50 req/s effective (95% max).
4. Multi-window 1-minute and 30-minute quotas strictly clamped to <= 95%.
5. Thread-safe TokenBucketLimiter pacing and HTTP 429 penalty cooldown.
6. Angel One adapter (_wait_rate_limit) integration with ratelimit.
7. UpstoxProvider historical & intraday integration with ratelimit.
8. UpstoxAuth OAuth exchange integration with ratelimit.
9. Pro Terminal /api/brokers/status and /api/result rate_limiter telemetry exposure.
"""
from __future__ import annotations

import time
import threading
from unittest.mock import MagicMock
from fastapi.testclient import TestClient
import pytest

import api
from angel import Angel
from upstox_auth import UpstoxAuth
from swingscreener.ratelimit import (
    clamp_utilization,
    get_limiter,
    get_all_telemetry,
    TokenBucketLimiter,
    LIMITERS,
)
from swingscreener.data import UpstoxProvider, AngelOneProvider

AUTH = {"X-AlphaPulse-Token": api._ADMIN_TOKEN}


def test_ratelimit_utilization_clamped_to_95_percent_max():
    """Verify clamp_utilization strictly enforces the 90% - 95% band and never exceeds 95%."""
    assert clamp_utilization(0.95) == 0.95
    assert clamp_utilization(0.925) == 0.925
    assert clamp_utilization(0.90) == 0.90

    # Over 95% MUST clamp down to 0.95 max
    assert clamp_utilization(0.951) == 0.95
    assert clamp_utilization(0.99) == 0.95
    assert clamp_utilization(1.0) == 0.95
    assert clamp_utilization(1.5) == 0.95
    assert clamp_utilization(999.0) == 0.95

    # Under 90% MUST clamp up to 0.90 min
    assert clamp_utilization(0.89) == 0.90
    assert clamp_utilization(0.50) == 0.90
    assert clamp_utilization(0.0) == 0.90
    assert clamp_utilization(-1.0) == 0.90

    # TokenBucketLimiter instantiation clamping
    tb = TokenBucketLimiter("test_clamp", max_rate_per_sec=10.0, utilization=1.0)
    assert tb.utilization == 0.95
    assert tb.effective_rate == 9.50


def test_both_brokers_rate_ceilings_and_effective_rates_at_95_max():
    """Verify both Angel One and Upstox rate ceilings, effective rates, and rolling multi-windows."""
    angel_lim = get_limiter("angelone", 0.95)
    upstox_lim = get_limiter("upstox", 0.95)

    # Angel One SmartAPI: 3.0 req/s ceiling -> 2.85 req/s (95%)
    assert angel_lim.max_rate_per_sec == 3.0
    assert angel_lim.utilization == 0.95
    assert abs(angel_lim.effective_rate - 2.85) < 1e-6
    assert angel_lim.max_per_min == 180
    assert angel_lim.effective_per_min == int(180 * 0.95)  # 171
    assert angel_lim.max_per_30min == 3000
    assert angel_lim.effective_per_30min == int(3000 * 0.95)  # 2850

    # Upstox V3 API: 10.0 req/s ceiling -> 9.50 req/s (95%)
    assert upstox_lim.max_rate_per_sec == 10.0
    assert upstox_lim.utilization == 0.95
    assert abs(upstox_lim.effective_rate - 9.50) < 1e-6
    assert upstox_lim.max_per_min == 500
    assert upstox_lim.effective_per_min == int(500 * 0.95)  # 475
    assert upstox_lim.max_per_30min == 2000
    assert upstox_lim.effective_per_30min == int(2000 * 0.95)  # 1900

    # Effective rate must NEVER exceed 95% of ceiling
    assert angel_lim.effective_rate <= 0.95 * angel_lim.max_rate_per_sec
    assert upstox_lim.effective_rate <= 0.95 * upstox_lim.max_rate_per_sec


def test_angel_data_pipeline_tuning_and_limiter_integration(monkeypatch):
    """Verify Angel One client invokes TokenBucketLimiter(angelone) at 95% utilization."""
    b = Angel()
    b.client_id = "AUDIT_ANGEL_CLIENT"
    b.pin = "1111"
    b.api_key = "audit_key"
    b.totp_secret = "JBSWY3DPEHPK3PXP"

    limiter = get_limiter("angelone", 0.95)
    orig_acquire = limiter.acquire
    acquire_called = []

    def mock_acquire(*args, **kwargs):
        acquire_called.append(True)
        return orig_acquire(*args, simulate_only=True)

    monkeypatch.setattr(limiter, "acquire", mock_acquire)

    # Calling _wait_rate_limit directly
    delay = b._wait_rate_limit("historical", min_interval=0.1)
    assert len(acquire_called) >= 1
    assert delay >= 0.0

    # Verify 429 penalty integration
    orig_penalize = limiter.penalize_429
    penalize_called = []

    def mock_penalize(*args, **kwargs):
        penalize_called.append(kwargs)
        return orig_penalize(*args, **kwargs)

    monkeypatch.setattr(limiter, "penalize_429", mock_penalize)

    # Simulate HTTP 429 in _request
    import urllib.error
    import io

    def fake_urlopen(*args, **kwargs):
        fp = io.BytesIO(b'{"message": "access rate exceeded"}')
        raise urllib.error.HTTPError(
            url="https://apiconnect.angelone.in/test",
            code=429,
            msg="Too Many Requests",
            hdrs={},
            fp=fp,
        )

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    b.jwt = "test_jwt"
    b.expires = time.time() + 3600

    with pytest.raises(Exception):
        b._request("/rest/secure/angelbroking/user/v1/getProfile", authenticated=True, max_retries=2)

    assert len(penalize_called) >= 1


def test_upstox_data_pipeline_tuning_and_limiter_integration(monkeypatch):
    """Verify UpstoxProvider and UpstoxAuth invoke TokenBucketLimiter(upstox) at 95% utilization."""
    from swingscreener.config import Config
    cfg = Config()
    cfg.api_utilization = 0.95

    up = UpstoxProvider(cfg)
    assert up.limiter.name == "upstox"
    assert up.limiter.utilization == 0.95
    assert up.limiter.effective_rate == 9.50

    limiter = get_limiter("upstox", 0.95)
    orig_acquire = limiter.acquire
    acquire_count = []

    def mock_acquire(*args, **kwargs):
        acquire_count.append(True)
        return orig_acquire(*args, simulate_only=True)

    monkeypatch.setattr(up.limiter, "acquire", mock_acquire)

    # Mock requests.get for historical candle
    class FakeResponse:
        status_code = 200
        headers = {}
        def json(self):
            return {"data": {"candles": [["2026-11-14T09:15:00+05:30", 100, 105, 99, 102, 1000]]}}
        def raise_for_status(self):
            pass

    monkeypatch.setattr("requests.get", lambda *a, **kw: FakeResponse())

    candles = up._get("NSE_EQ|INE002A01018", "day", "1", "2026-11-14", "2026-11-01")
    assert len(candles) == 1
    assert len(acquire_count) == 1

    # UpstoxAuth token exchange rate limiter integration
    auth_acquire = []
    monkeypatch.setattr(limiter, "acquire", lambda *a, **k: auth_acquire.append(True))
    monkeypatch.setattr("requests.post", lambda *a, **kw: FakeResponse())
    monkeypatch.setenv("UPSTOX_API_KEY", "test_key")
    monkeypatch.setenv("UPSTOX_API_SECRET", "test_secret")
    monkeypatch.setenv("UPSTOX_REDIRECT_URI", "http://127.0.0.1:6080/api/broker/upstox/callback")

    ua = UpstoxAuth()
    try:
        ua.complete_login("mock_code")
    except Exception:
        pass
    assert len(auth_acquire) >= 1


def test_brokers_status_endpoint_reports_95_percent_limit_and_telemetry():
    """Verify /api/brokers/status and /api/broker/status report 95.0% target utilization and active telemetry."""
    with TestClient(api.app) as client:
        client.headers.update(AUTH)
        res = client.get("/api/brokers/status")
        assert res.status_code == 200
        data = res.json()

        # Angel One limits
        angel_sec = data["angelone"]
        assert angel_sec["rate_ceiling_per_sec"] == 3.0
        assert angel_sec["target_utilization_pct"] == 95.0
        assert angel_sec["effective_rate_per_sec"] == 2.85

        # Upstox limits
        upstox_sec = data["upstox"]
        assert upstox_sec["rate_ceiling_per_sec"] == 10.0
        assert upstox_sec["target_utilization_pct"] == 95.0
        assert upstox_sec["effective_rate_per_sec"] == 9.50

        # Yahoo limits
        yahoo_sec = data["yahoo"]
        assert yahoo_sec["target_utilization_pct"] == 95.0
        assert yahoo_sec["v8_ceiling_per_sec"] == 8.0
        assert yahoo_sec["v8_effective_per_sec"] == 7.60

        # Rate limiter telemetry dictionary
        rl = data["rate_limiter"]
        assert "angelone" in rl
        assert "upstox" in rl
        assert "yahoo_v8" in rl
        assert rl["angelone"]["utilization_pct"] == 95.0
        assert rl["upstox"]["utilization_pct"] == 95.0
        assert rl["angelone"]["effective_rate_per_sec"] == 2.85
        assert rl["upstox"]["effective_rate_per_sec"] == 9.50


def test_multi_thread_burst_safety_and_no_quota_exceeded():
    """Verify concurrent burst requests respect the 95% rate limit and multi-window counters."""
    tb = TokenBucketLimiter("burst_test", max_rate_per_sec=10.0, utilization=0.95, burst_capacity=2.0, jitter_sec=0.0)
    assert tb.effective_rate == 9.50

    completed = []
    threads = []

    def worker():
        w = tb.acquire(simulate_only=True)
        completed.append(w)

    for _ in range(10):
        t = threading.Thread(target=worker)
        threads.append(t)
        t.start()

    for t in threads:
        t.join()

    assert len(completed) == 10
    telemetry = tb.telemetry()
    assert telemetry["total_requests"] == 10
    assert telemetry["requests_1m"] == 10
    assert telemetry["requests_30m"] == 10
    assert telemetry["utilization_pct"] == 95.0
