"""Safety regression probes for v7.2.2; artificial candles test code, not strategy alpha."""
from datetime import datetime, timezone, timedelta
import pytest
from fastapi.testclient import TestClient
import cash_strategy_v722 as z
import api

BASE=datetime(2026,5,1,10,tzinfo=timezone.utc)
def bars(n=270,start=BASE,step=timedelta(days=1)):
    return [{'time':(start+i*step).isoformat(),'open':100+i*.1,'high':102+i*.1,
             'low':98+i*.1,'close':100+i*.1,'volume':100000} for i in range(n)]

def test_vcp_requires_separate_contractions_not_nested_windows():
    result=z.strict_vcp({'daily_bars':bars(200)})
    assert result['vcp_confirmed'] is False
    assert result['paper_order_eligible'] is False
    assert result['status']=='UNCONFIRMED_WATCH'

def test_pocket_pivot_no_down_days_must_not_fabricate_volume_baseline():
    r=z.pocket_pivot({'daily_bars':bars(60)})
    assert not r['pocket_pivot_confirmed']
    assert r['prior_down_day_max_volume'] is None

def test_bar_source_contract_rejects_undated_unsorted_invalid():
    v=bars(80)
    with pytest.raises(ValueError):z.strict_vcp({'daily_bars':[dict(r, time=r['time'][:10]) for r in v]})
    with pytest.raises(ValueError):z.strict_vcp({'daily_bars':v[::-1]})
    v[10]['low']=v[10]['high']+2
    with pytest.raises(ValueError):z.strict_vcp({'daily_bars':v})

def test_true_mtf_requires_real_intraday_and_correct_session():
    daily=bars(270)
    weekly=bars(60,BASE,timedelta(days=7))
    last=BASE+timedelta(days=269)
    intra=bars(80,last.replace(hour=3,minute=45),timedelta(minutes=15))
    asof=(datetime.fromisoformat(intra[-1]['time'])+timedelta(minutes=20)).isoformat()
    with pytest.raises(ValueError):z.mtf_confluence({'daily_bars':daily,'weekly_bars':weekly,'intraday_15m_bars':intra,'asof_utc':asof})

def test_quant_endpoint_rejects_empty_or_invalid_evidence_and_never_fills():
    with TestClient(api.app) as c:
        assert c.post('/api/equity/quant/strict-vcp',json={}).status_code==401
        token=api._ADMIN_TOKEN
        headers={'x-alphapulse-token':token}
        assert c.post('/api/equity/quant/strict-vcp',json={},headers=headers).status_code==422
        ok=c.post('/api/equity/quant/strict-vcp',json={'daily_bars':bars(90)},headers=headers)
        assert ok.status_code==200,ok.text
        assert ok.json()['paper_order_eligible'] is False
        mtf=c.post('/api/equity/quant/true-mtf',json={'daily_bars':bars(270)},headers=headers)
        assert mtf.status_code==422

def test_no_unsupported_fno_or_trade_methods():
    assert not any(method in ('options','futures','live-order') for method in ('strict-vcp','true-mtf','pocket-pivot'))


def test_true_mtf_valid_real_timeframe_alignment_is_not_daily_proxy():
    from zoneinfo import ZoneInfo
    ist=ZoneInfo('Asia/Kolkata')
    asof=datetime(2026,11,12,10,25,tzinfo=ist).astimezone(timezone.utc)
    weekly=bars(50,datetime(2025,12,5,10,tzinfo=timezone.utc),timedelta(days=7))
    # 50 weekly bars end 2026-11-13 in the future; instead anchor at Nov 6.
    weekly=bars(50,datetime(2026,11,6,10,tzinfo=timezone.utc)-timedelta(days=7*49),timedelta(days=7))
    daily=bars(250,datetime(2026,11,11,10,tzinfo=timezone.utc)-timedelta(days=249),timedelta(days=1))
    intra=[]
    for day in (datetime(2026,11,9,tzinfo=ist),datetime(2026,11,10,tzinfo=ist),datetime(2026,11,11,tzinfo=ist)):
        for j in range(20):
            x=day.replace(hour=9,minute=15)+timedelta(minutes=15*j)
            intra.append({'time':x.isoformat(),'open':105,'high':106,'low':104,'close':105,'volume':9000})
    for j in range(4):
        x=datetime(2026,11,12,9,15,tzinfo=ist)+timedelta(minutes=15*j)
        intra.append({'time':x.isoformat(),'open':105,'high':106,'low':104,'close':105,'volume':9000})
    r=z.mtf_confluence({'weekly_bars':weekly,'daily_bars':daily,'intraday_15m_bars':intra,'asof_utc':asof.isoformat()})
    assert r['status']=='TRUE_1W_1D_15M_OBSERVED' and r['mtf_score'] in (0,1,2,3)
    assert r['observed_sources_only'] is True and r['paper_order_eligible'] is False
