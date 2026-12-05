"""Deterministic test-suite policy: no unmocked network or implicit encodings."""
import socket
from ipaddress import ip_address

import pytest

try:
    from curl_cffi.requests import Session as CurlSession
except ImportError:
    CurlSession = None


@pytest.fixture(autouse=True)
def _disable_network_fallbacks(monkeypatch):
    def blocked(*_args, **_kwargs):
        raise AssertionError('NETWORK_DISABLED_BY_TEST_POLICY')

    def loopback_only(connect):
        def checked(sock, address):
            if sock.family in (socket.AF_INET, socket.AF_INET6):
                try:
                    loopback = ip_address(address[0]).is_loopback
                except ValueError:
                    loopback = False
                if not loopback:
                    blocked()
            return connect(sock, address)
        return checked

    monkeypatch.setenv('PYTHONUTF8', '1')
    monkeypatch.delenv('ALPHAPULSE_ENABLE_YFINANCE_IN_TESTS', raising=False)
    monkeypatch.setattr(socket, 'create_connection', blocked)
    # Windows asyncio uses a local socket pair even for in-process TestClient.
    monkeypatch.setattr(socket.socket, 'connect', loopback_only(socket.socket.connect))
    monkeypatch.setattr(socket.socket, 'connect_ex', loopback_only(socket.socket.connect_ex))
    if CurlSession is not None:
        monkeypatch.setattr(CurlSession, 'request', blocked)
