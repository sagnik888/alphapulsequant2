"""Regression tests for broker -> validation -> candle/OMS data boundary.

Controlled artificial packets are used to prove rejection/ordering only; not
market-data or brokerage certification.
"""
from datetime import datetime, timedelta, timezone
from threading import RLock
from types import SimpleNamespace
import math
import pandas as pd
import pytest
import api
import market
from swingscreener import service


def make_hub(monkeypatch, jwt='test-session'):
    hub=api.Hub.__new__(api.Hub)
    hub.lock=RLock()
    hub.active=True
    hub.broker=SimpleNamespace(jwt=jwt)
    hub.last_ticks={}
    hub.last_tick_time=None
    hub.broadcast_log=[]
    hub.broadcast=lambda event, tick:hub.broadcast_log.append((event,tick))
    matches=[]
    monkeypatch.setattr(api,'_auto_cash_paper_matching',lambda tick:matches.append(tick))
    monkeypatch.setattr('swingscreener.sessions.market_open',lambda now=None: True)
    return hub,matches


def packet(now=None,**updates):
    dt=now or datetime.now(timezone.utc)-timedelta(seconds=.15)
    value={'exchangeType':1,'token':'2885','price':101.4,
           'timestamp':dt.isoformat(timespec='microseconds'),'sequence':10,'dayVolume':200}
    value.update(updates)
    return value


def test_valid_fresh_nse_tick_persists_exact_exchange_clock(monkeypatch):
    hub,matches=make_hub(monkeypatch)
    p=packet()
    hub.on_tick(p)
    assert len(matches)==1
    assert len(hub.broadcast_log)==1
    last=hub.last_ticks[(1,'2885')]
    assert last['_trusted_feed'] is True
    assert last['timestamp']==p['timestamp']
    assert last['_received_utc'] >= last['timestamp']
    assert api._fresh_authenticated_cash_ticks([last]).get('RELIANCE') is not None


@pytest.mark.parametrize('change',[
    {'timestamp':None},
    {'timestamp':'not-a-time'},
    {'timestamp':'2026-01-01T10:00:00Z'},
    {'timestamp':'2099-01-01T10:00:00Z'},
    {'timestamp':'2026-11-12T10:01:00'},
    {'exchangeType':2},
    {'exchangeType':3},
    {'price':0},
    {'price':float('nan')},
    {'price':float('inf')},
    {'token':'999999999'},
    {'isHalted':True},
    {'tradingStatus':'SUSPENDED'},
])
def test_invalid_tick_cannot_update_chart_or_paper_quotes(monkeypatch,change):
    hub,matches=make_hub(monkeypatch)
    hub.on_tick(packet(**change))
    assert hub.last_ticks == {}
    assert hub.broadcast_log == []
    assert matches == []


def test_disconnected_or_unauthed_socket_rejects_quotes(monkeypatch):
    hub,matches=make_hub(monkeypatch,jwt=None)
    hub.on_tick(packet())
    assert not hub.last_ticks
    hub.broker.jwt='valid'
    hub.active=False
    hub.on_tick(packet())
    assert not hub.last_ticks and not matches


def test_duplicate_and_earlier_tick_cannot_rewrite_closing_price(monkeypatch):
    hub,matches=make_hub(monkeypatch)
    t=datetime.now(timezone.utc)-timedelta(seconds=.4)
    hub.on_tick(packet(t,sequence=5,price=101))
    hub.on_tick(packet(t-timedelta(milliseconds=100),sequence=6,price=1))
    hub.on_tick(packet(t,sequence=5,price=500))
    hub.on_tick(packet(t,sequence=4,price=500))
    assert len(matches)==1
    assert hub.last_ticks[(1,'2885')]['price']==101
    hub.on_tick(packet(t+timedelta(milliseconds=80),sequence=6,price=102))
    assert len(matches)==2
    assert hub.last_ticks[(1,'2885')]['price']==102


def test_same_timestamp_without_sequence_is_not_replayed(monkeypatch):
    hub,matches=make_hub(monkeypatch)
    t=datetime.now(timezone.utc)-timedelta(seconds=.1)
    hub.on_tick(packet(t,sequence=1))
    hub.on_tick(packet(t,sequence=None,price=202))
    assert len(matches)==1
    assert hub.last_ticks[(1,'2885')]['price']!=202


def test_symbol_token_cannot_be_reclassified_by_exchange_collision(monkeypatch):
    hub,matches=make_hub(monkeypatch)
    for exchange in (2,3,4,5):
        hub.on_tick(packet(exchangeType=exchange,token='2885'))
    assert not hub.last_ticks and not matches


def test_aggregate_out_of_order_bars_uses_latest_exchange_close():
    d='2026-11-12'
    bars=[
      {'time':f'{d}T03:46:30Z','open':104,'high':104,'low':104,'close':104,'volume':2},
      {'time':f'{d}T03:46:10Z','open':101,'high':101,'low':101,'close':101,'volume':3},
      {'time':f'{d}T03:46:20Z','open':103,'high':103,'low':103,'close':103,'volume':4},
    ]
    out=market.aggregate(bars,'1m')
    assert len(out)==1
    assert out[0]['open']==101 and out[0]['close']==104
    assert out[0]['high']==104 and out[0]['low']==101
    assert out[0]['volume']==9


def test_price_validation_rejects_exchange_missing_without_local_timestamp(monkeypatch):
    hub,matches=make_hub(monkeypatch)
    monkeypatch.setattr(service,'_INTRA_CACHE',{('RELIANCE','1m'):{'df':pd.DataFrame({'open':[100.],'high':[100.],'low':[100.],'close':[100.],'volume':[0.]},index=[pd.Timestamp('2026-11-12 09:15:00')]),'ts':0}})
    last=service._INTRA_CACHE[('RELIANCE','1m')]['df'].copy()
    hub.on_tick(packet(timestamp=None))
    pd.testing.assert_frame_equal(service._INTRA_CACHE[('RELIANCE','1m')]['df'],last)
    assert not hub.broadcast_log and not matches


def test_read_only_research_and_live_order_routes_cannot_be_bypassed():
    from fastapi.testclient import TestClient
    with TestClient(api.app) as client:
        token={'X-AlphaPulse-Token':api._ADMIN_TOKEN}
        assert client.get('/api/equity/v726/status').status_code==401
        assert client.get('/api/equity/v726/status',headers=token).status_code==200
        assert client.post('/api/order/place',json={},headers=token).status_code==422
        assert client.get('/api/safety').json()['live_order_execution_enabled'] is False


def test_valid_tick_updates_cached_chart_only_from_exchange_time(monkeypatch):
    hub,matches=make_hub(monkeypatch)
    # Freeze the transport clock at a weekday NSE session time. This proves
    # chart ordering consistently even when the test runs at night/weekends.
    fixed=datetime(2026,11,12,4,40,20,tzinfo=timezone.utc)
    class FixedDatetime(datetime):
        @classmethod
        def now(cls,tz=None):
            return fixed if tz is None else fixed.astimezone(tz)
    monkeypatch.setattr(api,'datetime',FixedDatetime)
    t=fixed-timedelta(milliseconds=200)
    bucket=market.ist_bucket(t.isoformat(),'1m')
    index=pd.Timestamp(bucket).tz_convert('Asia/Kolkata').tz_localize(None)
    old=pd.DataFrame({'open':[100.],'high':[100.],'low':[100.],
                      'close':[100.],'volume':[10.]},index=[index])
    entry={'df':old.copy(),'ts':0}
    monkeypatch.setattr(service,'_INTRA_CACHE',{('RELIANCE','1m'):entry})
    hub.on_tick(packet(t,price=101,dayVolume=300,sequence=1))
    assert len(matches)==1
    assert entry['df'].iloc[-1]['close']==101
    assert entry['df'].iloc[-1]['high']==101
    hub.on_tick(packet(t-timedelta(milliseconds=100),price=999,sequence=0))
    assert entry['df'].iloc[-1]['close']==101


def test_release_manifest_excludes_mutable_inputs_but_fails_code_tampering(monkeypatch,tmp_path):
    import hashlib
    from tools import verify_release_manifest as verifier
    docs=tmp_path/'docs'; docs.mkdir()
    static=tmp_path/'static';static.mkdir()
    data=tmp_path/'data';data.mkdir()
    (data/'deals').mkdir()
    (data/'exchange_calendars').mkdir()
    main=tmp_path/'api.py';main.write_text('verified backend code')
    asset=static/'pro-unified.js';asset.write_text('verified ui')
    manifest=docs/'V727_RELEASE_SHA256.txt'
    included=[main,asset]
    manifest.write_text(''.join(hashlib.sha256(f.read_bytes()).hexdigest()+'  '+f.relative_to(tmp_path).as_posix()+'\n' for f in included))
    monkeypatch.setattr(verifier,'ROOT',tmp_path)
    monkeypatch.setattr(verifier,'MANIFEST',manifest)
    assert verifier.verify()['ok'] is True
    (data/'events.csv').write_text('symbol,date\nRELIANCE,2026-11-12')
    (data/'fpi_holding.csv').write_text('symbol,quarter,fpi_pct\nRELIANCE,2026Q2,3')
    (data/'nse_equity_l.csv').write_text('symbol\nRELIANCE')
    (data/'deals'/'auto_bulk_20261112.csv').write_text('sample')
    (data/'exchange_calendars'/'nse_cash_2027.json').write_text('{}')
    assert verifier.verify()['ok'] is True
    asset.write_text('malicious tampering')
    with pytest.raises(ValueError,match='MISMATCH'):
        verifier.verify()
    asset.write_text('verified ui')
    (tmp_path/'unknown_source.py').write_text('x=1')
    with pytest.raises(ValueError,match='UNLISTED_FILES'):
        verifier.verify()
