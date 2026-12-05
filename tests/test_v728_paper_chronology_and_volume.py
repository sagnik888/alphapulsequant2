"""v7.2.12 new failure-path regressions: all prices/times are controlled fixtures.
No test values are used by the shipped scanner as market observations.
"""
from datetime import datetime, timezone, timedelta
from types import SimpleNamespace
from threading import RLock
from uuid import uuid4
import pandas as pd
import pytest

import api
import hybrid_core as hybrid
import cash_equity
from swingscreener import service


def _new_order(con, symbol='RELIANCE', stop=900):
    created=(datetime.now(timezone.utc)-timedelta(seconds=10)).isoformat()
    cid='V728_'+uuid4().hex
    row={'client_order_id':cid, 'symbol':symbol,'exchange':'NSE','side':'BUY',
         'mode':'PAPER','status':'PAPER_PENDING','qty':2,'price':1000.,
         'producttype':'DELIVERY','stoploss':stop,'squareoff':1100.,
         'ordertype':'LIMIT','token':'PAPER:NSE:'+symbol,'created':created}
    con.execute('''INSERT INTO orders (client_order_id,created,updated,mode,status,
        symbol,token,exchange,side,ordertype,producttype,qty,price,triggerprice,
        stoploss,squareoff,notional_inr,reason,broker_order_id)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
        (cid,created,created,'PAPER','PAPER_PENDING',symbol,row['token'],'NSE','BUY','LIMIT',
        'DELIVERY',2,1000,0,stop,1100,2000,'PAPER_OPEN','PAPER_'+cid))
    return row


def test_broker_quote_time_is_authoritative_for_protection_after_lag(tmp_path,monkeypatch):
    monkeypatch.setattr(api,'DB',tmp_path/'chronology.db')
    t=datetime.now(timezone.utc)
    fill_exchange=t-timedelta(seconds=3)
    next_exchange=t-timedelta(seconds=1)
    with api._connect() as con:
        order=_new_order(con)
        hybrid.apply_simulated_fill(con,order,995,fill_exchange.isoformat())
        pos=con.execute("SELECT updated FROM paper_positions WHERE symbol='RELIANCE'").fetchone()
        processed=datetime.fromisoformat(pos[0])
        assert fill_exchange<next_exchange<processed, 'Fixture must reproduce network-latency clock inversion'
        result=hybrid.evaluate_protective_levels(con,{'RELIANCE':(890.,next_exchange)})
        assert len(result)==1 and result[0]['trigger_type']=='STOP'
        assert result[0]['assumed_price']==890
        assert con.execute("SELECT qty FROM paper_positions WHERE symbol='RELIANCE'").fetchone()[0]==0
        assert con.execute("SELECT count(*) FROM paper_position_exchange_clock").fetchone()[0]==0
        assert cash_equity.integrity(con)['ok']
        assert hybrid.verify_audit(con)['ok']


def test_broker_clock_prevents_replaying_opening_quote(tmp_path,monkeypatch):
    monkeypatch.setattr(api,'DB',tmp_path/'replay.db')
    t=datetime.now(timezone.utc)
    with api._connect() as con:
        order=_new_order(con)
        hybrid.apply_simulated_fill(con,order,1000,(t-timedelta(seconds=3)).isoformat())
        replay=hybrid.evaluate_protective_levels(con,{'RELIANCE':(890.,t-timedelta(seconds=3))})
        assert replay==[]
        assert con.execute("SELECT qty FROM paper_positions WHERE symbol='RELIANCE'").fetchone()[0]==2


def test_edited_protection_not_triggered_by_earlier_exchange_quote(tmp_path,monkeypatch):
    monkeypatch.setattr(api,'DB',tmp_path/'edited.db')
    t=datetime.now(timezone.utc)
    with api._connect() as con:
        order=_new_order(con)
        hybrid.apply_simulated_fill(con,order,1000,(t-timedelta(seconds=3)).isoformat())
        hybrid.protect_paper_position(con,exchange='NSE',symbol='RELIANCE',stoploss=950,target=1100)
        replay=hybrid.evaluate_protective_levels(con,{'RELIANCE':(945.,t-timedelta(seconds=1))})
        assert replay==[]
        # This is an isolated future-exchange-clock mathematics fixture, NOT
        # a market feed or a fake actual future trade.
        after=datetime.now(timezone.utc)+timedelta(seconds=1)
        expected=hybrid.evaluate_protective_levels(con,{'RELIANCE':(945.,after)})
        assert len(expected)==1 and expected[0]['trigger_type']=='STOP'


def test_two_different_symbols_no_global_automatch_suppression(tmp_path,monkeypatch):
    monkeypatch.setattr(api,'DB',tmp_path/'two_symbols.db')
    with api._connect() as con:
        _new_order(con,'RELIANCE')
        _new_order(con,'HDFCBANK')
    old_active=api.hub.active
    old_broker=api.hub.broker
    api.hub.active=True
    api.hub.broker=SimpleNamespace(jwt='controlled-test-session')
    from swingscreener import sessions
    monkeypatch.setattr(sessions,'market_open',lambda *a,**kw:True)
    calls=[]
    monkeypatch.setattr(api,'reconcile_paper',lambda:calls.append(True))
    try:
        t=datetime.now(timezone.utc).isoformat()
        api._auto_cash_paper_matching({'_trusted_feed':True,'token':'2885','timestamp':t})
        api._auto_cash_paper_matching({'_trusted_feed':True,'token':'1333','timestamp':t})
        assert len(calls)==2
    finally:
        api.hub.active=old_active
        api.hub.broker=old_broker


def test_irrelevant_tick_does_not_start_paper_reconcile(tmp_path,monkeypatch):
    monkeypatch.setattr(api,'DB',tmp_path/'idle.db')
    with api._connect() as con:pass
    old_active=api.hub.active
    old_broker=api.hub.broker
    api.hub.active=True
    api.hub.broker=SimpleNamespace(jwt='controlled-test-session')
    from swingscreener import sessions
    monkeypatch.setattr(sessions,'market_open',lambda *a,**kw:True)
    calls=[]
    monkeypatch.setattr(api,'reconcile_paper',lambda:calls.append(True))
    try:
        api._auto_cash_paper_matching({'_trusted_feed':True,'token':'2885',
            'timestamp':datetime.now(timezone.utc).isoformat()})
        assert calls==[]
    finally:
        api.hub.active=old_active
        api.hub.broker=old_broker


def test_existing_provider_bar_volume_is_not_doubled_and_tick_bar_is_partial(monkeypatch):
    fixed=[datetime(2026,11,12,4,40,31,tzinfo=timezone.utc)]
    class FixedDatetime(datetime):
        @classmethod
        def now(cls,tz=None):
            return fixed[0] if tz is None else fixed[0].astimezone(tz)
    monkeypatch.setattr(api,'datetime',FixedDatetime)
    from swingscreener import sessions
    monkeypatch.setattr(sessions,'market_open',lambda *a,**kw:True)
    monkeypatch.setattr(api,'_auto_cash_paper_matching',lambda tick:None)
    old=pd.DataFrame({'open':[100.],'high':[100.],'low':[100.],
         'close':[100.],'volume':[150.]},index=[pd.Timestamp('2026-11-12 10:10:00')])
    entry={'df':old.copy(),'ts':0}
    monkeypatch.setattr(service,'_INTRA_CACHE',{('RELIANCE','1m'):entry})
    hub=api.Hub.__new__(api.Hub)
    hub.lock=RLock();hub.active=True;hub.broker=SimpleNamespace(jwt='local-test')
    hub.last_ticks={};hub.last_tick_time=None;hub.broadcast=lambda *args:None
    def tick(t,price,dayvol,seq):
        hub.on_tick({'exchangeType':1,'token':'2885','timestamp':t.isoformat(),
                     'price':price,'dayVolume':dayvol,'sequence':seq})
    tick(fixed[0]-timedelta(milliseconds=200),101,200,1)
    fixed[0]=fixed[0]+timedelta(seconds=1)
    tick(fixed[0]-timedelta(milliseconds=200),102,210,2)
    assert entry['df'].iloc[-1]['volume']==150
    assert entry['df'].iloc[-1]['close']==102
    assert entry['volume_completeness']=='PROVIDER_CANDLE_VOLUME_UNCHANGED'
    fixed[0]=datetime(2026,11,12,4,41,0,300000,tzinfo=timezone.utc)
    tick(fixed[0]-timedelta(milliseconds=200),103,220,3)
    assert entry['df'].iloc[-1]['volume']==0
    fixed[0]=fixed[0]+timedelta(milliseconds=400)
    tick(fixed[0]-timedelta(milliseconds=200),104,225,4)
    assert entry['df'].iloc[-1]['volume']==5
    assert entry['volume_completeness']=='PARTIAL_TICK_ONLY'
    assert entry['ts'] == 0  # Stream updates do not reset provider candle freshness.
    assert entry['df'].iloc[0]['volume'] == 150
