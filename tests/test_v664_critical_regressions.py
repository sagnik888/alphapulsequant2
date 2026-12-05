"""v6.6.5 deterministic, offline regression tests for defects documented by both audits.
No network access, simulated prices only in isolated tests (never runtime feeds).
"""
from __future__ import annotations
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
import datetime as dt
import numpy as np
import pandas as pd
from fastapi.testclient import TestClient
import api
from swingscreener import data as market_data
from swingscreener.pine_scanner import CustomPineScanner
from engine_s1_s2 import DualEngineS1S2

AUTH = {'X-AlphaPulse-Token':api._ADMIN_TOKEN}


def test_all_operator_mutations_reject_unauthenticated_clients():
    paths = ['/api/run/scan', '/api/run/bt', '/api/stop/scan', '/api/stop',
             '/api/sectors', '/api/broker/angelone/refresh', '/api/broker/angelone/connect',
             '/api/broker/angelone/credentials', '/api/broker/upstox/token',
             '/api/webhook/angelone', '/api/webhook/upstox',
             '/api/paper/reconcile', '/api/killswitch', '/api/macro/analyze']
    with TestClient(api.app) as client:
        for path in paths:
            assert client.post(path, json={}).status_code == 401, path
        for path in ['/api/operator/check','/api/webhook/events', '/api/rms/status', '/api/broker/status']:
            assert client.get(path).status_code == 401, path
        assert client.get('/api/operator/check',headers=AUTH).status_code == 200
        assert client.post('/api/run/scan',json={},headers={'X-AlphaPulse-Token':'wrong'}).status_code == 401


def test_ui_missing_fields_are_not_populated_with_estimates():
    row = api._map_row_for_pro_ui({'key':'TEST','close':100})
    for k in ['changePct','triggerPrice','stopLoss','target3R','rr','recQty',
              'posValueInr','adx14','avwap','rvol','rsRating','atrPct','swingRsi']:
        assert row[k] is None, (k,row[k])
    assert row['planQuality']=='MISSING' and row['tradePlanReady'] is False
    assert row['isTriggered'] is False
    sample=api._map_row_for_pro_ui({'key':'TEST','close':100,'trigger':102,'stop':96,'target':114,'qty':0,'is_triggered':True})
    assert sample['recQty']==0 and sample['isTriggered'] is False


def test_strict_absolute_freshness_not_peer_only():
    today=market_data.ist_now().date()
    def bars(days_ago):
        idx=pd.DatetimeIndex([pd.Timestamp(today - timedelta(days=days_ago))]);
        return pd.DataFrame({'open':[100],'high':[101],'low':[99],'close':[100],'volume':[100]},index=idx)
    c=market_data.Chain([],max_stale_days=5)
    assert not c._fresh({'x':bars(200)})
    assert not c._fresh({'x':bars(6)})
    assert 'x' in c._fresh({'x':bars(2)})
    assert not c._fresh({'x':bars(-2)})


def test_missing_ohlc_does_not_fake_open_or_high():
    t=pd.DatetimeIndex(['2026-10-10'])
    d=pd.DataFrame({'open':[np.nan],'high':[103],'low':[96],'close':[100],'volume':[2]},index=t)
    assert market_data._norm(d).empty
    d.loc[t[0],'open']=101
    assert float(market_data._norm(d)['open'].iloc[0]) == 101
    d.loc[t[0],'high']=99  # high cannot be below real close and open
    assert market_data._norm(d).empty


def test_yahoo_partial_batch_does_not_poison_symbol_retries(monkeypatch):
    p=market_data.YahooProvider(SimpleNamespace(api_utilization=.9))
    sample=pd.DataFrame({'open':[100.], 'high':[101.], 'low':[99.], 'close':[100.5], 'volume':[1000.]},
                        index=pd.DatetimeIndex(['2026-10-10']))
    seen=[]
    def partial(tickers,start,end):
        seen.append(tuple(tickers))
        return {'AAA.NS':sample} if 'AAA.NS' in tickers else {}
    monkeypatch.setattr(p,'_download',partial)
    monkeypatch.setattr(p,'_split',lambda raw,tickers:raw)
    monkeypatch.setattr(p,'_download_v8_single',lambda ticker,start,end:sample if ticker=='BBB.NS' else pd.DataFrame())
    monkeypatch.setattr(p.batch_limiter,'penalize_429',lambda **kw:None)
    result=p._get_chunk(['AAA.NS','BBB.NS'],'2026-01-01','2026-10-11')
    assert set(result)=={'AAA.NS','BBB.NS'} and 'BBB.NS' not in p._unindexed
    assert len(seen) >= 1


def test_upstox_current_day_uses_documented_v3_endpoint(monkeypatch):
    p=market_data.UpstoxProvider(SimpleNamespace(api_utilization=.9))
    called=[]
    class Resp:
        status_code=200
        headers={}
        def raise_for_status(self):pass
        def json(self):return {'data':{'candles':[['2026-11-10T09:15:00+05:30',100,101,99,100.5,1200,0]]}}
    def fake_get(url,headers,timeout):
        called.append((url,headers))
        return Resp()
    import requests
    monkeypatch.setenv('UPSTOX_ACCESS_TOKEN','fake-test-token')
    monkeypatch.setattr(requests,'get',fake_get)
    p._get_intraday_today('NSE_EQ%7CINE000A01001','minutes','15')
    assert called[0][0].endswith('/v3/historical-candle/intraday/NSE_EQ%7CINE000A01001/minutes/15')
    assert called[0][1]['Authorization'] == 'Bearer fake-test-token'


def _bars(n=90):
    t0=dt.datetime(2026,9,1,9,15)
    out=[]
    for i in range(n):
        price=100+i*.45
        out.append({'time':(t0+timedelta(minutes=15*i)).isoformat(),
                    'open':price-.1,'high':price+.8,'low':price-.8,
                    'close':price,'volume':10000+(i%5)*1500})
    return out


def test_s2_entries_fill_next_bar_open_not_signal_close():
    bars=_bars()
    result=DualEngineS1S2(min_adx=0,min_score=0,s2_confidence_floor=0).analyze(bars,'15m','Index')
    filled=[s for s in result['s2_signals'] if s['entry_status']=='FILLED_NEXT_BAR_OPEN_RESEARCH']
    assert filled
    for signal in filled:
        nxt=bars[signal['bar_index']+1]
        assert signal['entry_price']==round(nxt['open'],2)
        assert signal['entry_time']==nxt['time']
        assert signal['signal_price']==round(bars[signal['bar_index']]['close'],2)
    assert all(t['entry_price']==round(bars[t['entry_bar']]['open'],2)
               for t in result['recent_trades'] if t['engine']=='S2')


def test_s2_adverse_gap_exits_at_open_not_pre_gap_stop():
    bars=_bars(50)
    bars[7].update(open=90.0, high=91.0, low=89.0, close=90.5)
    result=DualEngineS1S2(min_adx=0,min_score=0,s2_confidence_floor=0).analyze(bars,'15m','Index')
    gap=[t for t in result['recent_trades'] if t['engine']=='S2' and t['reason']=='S2 STOP GAP']
    assert gap and gap[0]['exit_price']==90.0


def test_pine_nested_arguments_parse_without_comma_loss():
    res=CustomPineScanner().evaluate(_bars(55),"plot(max(open, close), title='Max OHLC')")
    assert res['status']=='ok' and len(res['plots'])==1 and not res['problems']


def test_dynamic_length_pine_does_not_use_future_value():
    r=CustomPineScanner().evaluate(_bars(55),'length=close\ne=ta.ema(close,length)\nplot(e)')
    assert r['problems'] and not r['plots']
    assert any('time-varying' in p or 'causal' in p for p in r['problems'])


def test_current_manifest_points_to_new_version():
    root=Path(api.__file__).resolve().parent
    assert (root/'docs/V664_RELEASE_SHA256.txt').exists()
    assert 'V7230_RELEASE_SHA256.txt' in (root/'tools/verify_release_manifest.py').read_text(encoding='utf-8')
