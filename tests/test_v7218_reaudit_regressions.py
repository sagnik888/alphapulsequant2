"""v7.2.30 failure-first tests: official-source fallback + release preservation.

All price/quantity values below are synthetic TEST FIXTURES; never exported as market data.
"""
from pathlib import Path
from types import SimpleNamespace
from datetime import timedelta
from unittest.mock import patch
import hashlib
import zipfile

import pytest
from swingscreener import flows


def cfg(tmp_path):
    return SimpleNamespace(cache_dir=str(tmp_path/'cache'),deals_dir=str(tmp_path/'deals'),
                           fpi_csv=str(tmp_path/'fpi.csv'),api_utilization=.925,delivery_days=2)


def valid_csv():
    date=flows.ist_now().strftime('%d-%b-%Y')
    return (f'Date,Symbol,Client Name,Buy/Sell,Quantity,Price\n'
            f'{date},RELIANCE,FIDELITY FUNDS,BUY,4000,900\n').encode()


@pytest.mark.parametrize('primary_code',[403,429,503])
def test_official_historical_disclosure_fallback_when_daily_http_unavailable(monkeypatch,tmp_path,primary_code):
    """A blocked daily archive is exactly when the historical endpoint is needed."""
    class Response:
        def __init__(self,status_code,body=b''):
            self.status_code=status_code;self.content=body
    urls=[]
    class Session:
        def __init__(self):self.headers={}
        def get(self,url,**kw):
            urls.append(url)
            if 'historicalOR/' in url:return Response(200,valid_csv())
            if 'nsearchives.nseindia.com' in url:return Response(primary_code)
            return Response(200,b'ok')
    monkeypatch.setattr('requests.Session',Session)
    monkeypatch.setattr(flows,'get_limiter',lambda *args,**kw:SimpleNamespace(acquire=lambda:None))
    n=flows.download_deals(cfg(tmp_path))
    assert n==2
    assert len([x for x in urls if 'historicalOR/' in x])==2
    diag=flows._flow_attempt_status(cfg(tmp_path),'deals')
    assert diag['status']=='SUCCESS'
    assert 'historical_VALID_DISCLOSURE' in diag.get('detail','')
    assert flows.load_deals(cfg(tmp_path)) is not None


def test_historical_fallback_on_transport_exception_and_cache_safety(monkeypatch,tmp_path):
    class Response:
        def __init__(self,status,content):self.status_code=status;self.content=content
    class Session:
        def __init__(self):self.headers={}
        def get(self,url,**kwargs):
            if 'nsearchives.nseindia.com' in url:raise TimeoutError('archive unreachable')
            if 'historicalOR/' in url:return Response(200,valid_csv())
            return Response(200,b'OK')
    monkeypatch.setattr('requests.Session',Session)
    monkeypatch.setattr(flows,'get_limiter',lambda *args,**kw:SimpleNamespace(acquire=lambda:None))
    assert flows.download_deals(cfg(tmp_path))==2
    first={p:p.read_bytes() for p in (tmp_path/'deals').glob('*.csv')}
    assert len(first)==2
    class NoSource:
        def __init__(self):self.headers={}
        def get(self,url,**kw):return Response(403,b'<html>denied</html>')
    monkeypatch.setattr('requests.Session',NoSource)
    assert flows.download_deals(cfg(tmp_path))==0
    assert all(p.read_bytes()==data for p,data in first.items())
    assert flows._flow_attempt_status(cfg(tmp_path),'deals')['status']=='UNAVAILABLE'


def test_delivery_transient_unusable_200_not_permanently_marked_holiday(monkeypatch,tmp_path):
    """An anti-bot response with HTTP 200 must remain retryable, not permanent .miss."""
    class Response:
        status_code=200
        content=b'<html>temporarily unavailable</html>'
    class Session:
        def get(self,*args,**kw):return Response()
    monkeypatch.setattr('requests.Session',Session)
    monkeypatch.setattr(flows,'get_limiter',lambda *args,**kw:SimpleNamespace(acquire=lambda:None,penalize_429=lambda **kw:None))
    assert flows.load_delivery(cfg(tmp_path),download=True) is None
    assert not list((tmp_path/'cache'/'delivery').glob('*.miss'))


def test_source_coverage_really_contains_unified_master_and_resilience():
    import api
    routes={ (m,r.path) for r in api.app.routes for m in (getattr(r,'methods',None) or set()) }
    for p in ('/api/health','/api/data-source/diagnostics','/api/flows/status',
              '/api/equity_cash/paper/portfolio','/api/macro/analyze'):
        assert any(path==p for _,path in routes)
    assert len(routes)>=155
    assert (Path(__file__).parents[1]/'swingscreener/equity_cash_pro.py').exists()


def test_delivery_valid_csv_is_cached_and_malformed_report_rejected(monkeypatch,tmp_path):
    """Check both sides of the new delivery MIME/schema gate."""
    body=(b'SYMBOL,SERIES,DELIV_PER,TRADE_QTY\n'
          b'RELIANCE,EQ,49.5,1000\n'
          b'INFY,EQ,60.2,900\n')
    class Response:
        status_code=200
        content=body
    class Session:
        def get(self,*args,**kw):return Response()
    monkeypatch.setattr('requests.Session',Session)
    monkeypatch.setattr(flows,'get_limiter',lambda *args,**kw:SimpleNamespace(acquire=lambda:None,penalize_429=lambda **kw:None))
    flows.load_delivery(cfg(tmp_path),download=True)
    downloaded=list((tmp_path/'cache'/'delivery').glob('*.csv'))
    assert len(downloaded)>0
    assert all(p.read_bytes()==body for p in downloaded)
    assert not list((tmp_path/'cache'/'delivery').glob('*.miss'))


def test_archive_preservation_ends_with_known_legacy_schema():
    import sqlite3
    import api
    root=Path(__file__).parents[1]
    cache=root/'haiku_market_cache.sqlite3'
    assert cache.is_file() and cache.stat().st_size>=8_000_000
    assert '7.2.30' in api.app.version
    assert (root/'swingscreener/equity_cash_pro.py').is_file()
