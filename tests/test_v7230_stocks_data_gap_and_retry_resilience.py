"""v7.2.30 Stocks Data Gap, SME Recovery, and Negative Cache Retry Resilience Tests."""
from types import SimpleNamespace
import datetime as dt
import pandas as pd
import pytest
from swingscreener.data import YahooProvider, UpstoxProvider, Chain, _norm
from swingscreener.store import Store
from swingscreener.universe import Instrument


def test_unindexed_delisted_tickers_prevent_chunk_halving_and_retry_cascade(monkeypatch):
    """Verify that YahooProvider captures delisted/missing tickers without triggering 429 backoff."""
    p = YahooProvider(SimpleNamespace(api_utilization=0.95))
    penalized = []
    monkeypatch.setattr(p.batch_limiter, "penalize_429", lambda *a, **kw: penalized.append(kw))

    # Mock _download to simulate 2 delisted tickers and 1 good ticker
    def fake_download(tickers, start, end):
        for t in tickers:
            if "DELIST" in t:
                p._unindexed.add(t)
        return pd.DataFrame(
            [[100.0, 105.0, 98.0, 102.0, 1000.0]],
            columns=pd.MultiIndex.from_product([["GOOD.NS"], ["open", "high", "low", "close", "volume"]]),
            index=pd.DatetimeIndex(["2026-11-13"])
        )

    monkeypatch.setattr(p, "_download", fake_download)
    res = p._get_chunk(["GOOD.NS", "DELIST1.NS", "DELIST2.NS"], "2026-01-01", "2026-11-14")

    # Only 1 symbol was valid; the 2 delisted symbols should not have triggered 429 penalty
    assert "GOOD.NS" in res
    assert "DELIST1.NS" in p._unindexed
    assert "DELIST2.NS" in p._unindexed
    assert len(penalized) == 0


def test_upstox_provider_instrument_mapping_and_sme_recovery(monkeypatch):
    """Verify UpstoxProvider loads instrument keys and catches 400/404 without crashing."""
    p = UpstoxProvider(SimpleNamespace(api_utilization=0.95))
    assert hasattr(p, "_key_map")
    assert p._key_map is not None
    # Check that key map contains active SME / BSE symbols
    assert "ABHAPOWER" in p._key_map or "INE0UYG01015" in p._key_map
    assert "ETL" in p._key_map or "INE0PXC01024" in p._key_map

    # Mock _get to return empty on 400/404
    class MockResp:
        status_code = 400
        headers = {}
        def json(self): return {"status": "error"}

    monkeypatch.setattr("requests.get", lambda *a, **kw: MockResp())
    assert p._get("NSE_EQ%7CINVALID", "days", "1", "2026-11-14", "2024-01-01") == []


def test_store_sync_unresolved_registry_prevents_infinite_rescan_loop(tmp_path):
    """Verify Store records unresolvable symbols and bypasses them on subsequent scans."""
    cfg = SimpleNamespace(
        cache_dir=str(tmp_path),
        cache_min_coverage=0.1,
        max_years=1.6,
    )
    st = Store(cfg, "test_resilience")
    inst = [
        Instrument(key="GOOD", name="Good Corp", nse="GOOD", bse=None, isin="INE001", category="Mid Cap", mcap_cr=1000),
        Instrument(key="BAD", name="Defunct Corp", nse="BAD", bse=None, isin=None, category="Micro Cap", mcap_cr=10),
    ]

    sample_df = pd.DataFrame(
        {"open": [10.0], "high": [11.0], "low": [9.0], "close": [10.5], "volume": [500.0]},
        index=pd.DatetimeIndex(["2026-11-13"])
    )

    class MockChain:
        providers = [SimpleNamespace(name="mock")]
        def fetch(self, instruments, start, end):
            # Only return for GOOD
            return {i.key: sample_df for i in instruments if i.key == "GOOD"}

    chain = MockChain()

    # First sync: BAD fails and gets added to unresolved
    cov1 = st.sync(inst, chain, 1.6, force_full=True)
    assert cov1["full"] == 1
    assert "BAD" in st.meta["unresolved"]
    assert "GOOD" not in st.meta["unresolved"]

    # Second sync: with force_full=False, BAD must be skipped
    cov2 = st.sync(inst, chain, 1.6, force_full=False)
    assert cov2["full"] == 0
    assert cov2["updated"] == 1  # incremental update for GOOD only


def test_yahoo_upstox_fallback_recovers_missing_sme_symbols(monkeypatch):
    """Verify YahooProvider calls UpstoxProvider fallback for tickers missing in Yahoo."""
    p = YahooProvider(SimpleNamespace(api_utilization=0.95, chunk_size=100))
    inst = [
        Instrument(key="SME_TEST", name="SME Test Ltd", nse="SME_TEST", bse=None, isin="INE_SME", category="SME", mcap_cr=50),
    ]
    sample_df = pd.DataFrame(
        {"open": [50.0], "high": [52.0], "low": [49.0], "close": [51.0], "volume": [100.0]},
        index=pd.DatetimeIndex(["2026-11-13"])
    )

    # Mock Yahoo batch to fail on SME_TEST
    monkeypatch.setattr(p, "_get_chunk", lambda chunk, s, e: {})

    # Mock Upstox fallback
    class MockUpstox:
        def __init__(self, cfg): pass
        def fetch(self, instruments, start, end):
            return {"SME_TEST": sample_df}

    monkeypatch.setattr("swingscreener.data.UpstoxProvider", MockUpstox)
    res = p.fetch(inst, "2026-01-01", "2026-11-14")
    assert "SME_TEST" in res
    assert len(res["SME_TEST"]) == 1
