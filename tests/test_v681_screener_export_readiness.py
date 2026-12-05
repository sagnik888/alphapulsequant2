"""Genuine source-format boundaries; no site scraping or live trading."""
from datetime import datetime,timezone
import sqlite3
import io
import csv
from pathlib import Path
from fastapi.testclient import TestClient
import pytest
import screener_export_import as im
import cash_universe_readiness as u
import api

MASTER=api.ROOT/'indian_stocks_3226_sorted_by_mcap.csv'
NSE=api.ROOT/'data/nse_equity_l.csv'
AUTH={'X-AlphaPulse-Token':api._ADMIN_TOKEN}

def file_content(lines):
    return ('Name,NSE Code,ISIN,Mar Cap Rs.Cr.,P/E,ROCE %,ROE %\n'+'\n'.join(lines)+'\n').encode()

def test_match_by_symbol_isin_and_snapshot_provenance():
    p=im.parse_export(file_content(['Reliance Industries,RELIANCE,INE002A01018,"1,875,000",26.5,18.2,12.3',
                                     'State Bank of India,SBIN,INE062A01020,500000,11.0,12.5,16']),MASTER,asof='2026-11-10')
    assert len(p['rows'])==2
    assert p['rows'][0]['metrics']['market_cap_cr']==1875000.0
    with sqlite3.connect(':memory:') as con:
        a=im.store(con,p)
        assert a['new_snapshot_versions']==2
        assert im.store(con,p)['new_snapshot_versions']==0
        assert im.coverage(con)['symbols']==2
        assert im.coverage(con)['source_status']=='UNVERIFIED_OPERATOR_EXPORT'
        assert con.execute('SELECT COUNT(*) FROM sqlite_master WHERE name="bars"').fetchone()[0]==0

def test_conflict_unsupported_or_absent_metrics_fail_closed():
    p=im.parse_export(file_content(['Reliance Industries,RELIANCE,INE062A01020,100,12,18,16']),MASTER,asof='2026-11-10')
    assert p['rows']==[]
    assert p['issues_by_reason']['AMBIGUOUS_OR_CONFLICTING']==1
    with pytest.raises(ValueError,match='supported financial metrics'):
        im.parse_export(b'Name,NSE Code\nReliance Industries,RELIANCE\n',MASTER,asof='2026-11-10')
    with pytest.raises(ValueError):
        im.parse_export(file_content(['Test,TEST,,1,2,3,4']),MASTER,asof='2099-01-01')
    with pytest.raises(ValueError,match='UTF-8'):
        im.parse_export(b'Name,NSE Code,ROCE %\n\xff,RELIANCE,20',MASTER,asof='2026-11-10')

def test_two_versions_same_day_not_erased():
    with sqlite3.connect(':memory:') as con:
        p1=im.parse_export(file_content(['Reliance Industries,RELIANCE,INE002A01018,100,12,18,16']),MASTER,asof='2026-11-10')
        p2=im.parse_export(file_content(['Reliance Industries,RELIANCE,INE002A01018,100,12,17,16']),MASTER,asof='2026-11-10')
        assert im.store(con,p1)['new_snapshot_versions']==1
        assert im.store(con,p2)['new_snapshot_versions']==1
        assert im.coverage(con)['rows']==2

def test_universe_entire_reference_not_tradable_proxy():
    with sqlite3.connect(':memory:') as con:
        im.initialize(con)
        d=u.query(MASTER,NSE,con,page=1,page_size=30)
    assert d['reference_total']==3226
    assert sum(d['snapshot_counts'].values())==3226
    assert d['current_scannable_count'] is None
    assert d['broker_paper_eligible_count'] is None
    assert all(not x['paper_ready'] and not x['scan_ready'] for x in d['rows'])
    assert 'screener_snapshot_coverage' in d

def test_loopback_protected_upload_api_no_credentials():
    c=TestClient(api.app)
    a=c.get('/api/equity/screener-export/status')
    assert a.status_code==200
    a=c.get('/api/equity/screener-export/status',headers=AUTH)
    assert a.status_code==200
    resp=c.post('/api/equity/screener-export/import?asof=2026-11-10',
      headers=AUTH,files={'file':('screener_export.csv',file_content(['Reliance Industries,RELIANCE,INE002A01018,1000,12,18,16']),'text/csv')})
    assert resp.status_code==200,resp.text
    assert resp.json()['source_status']=='OPERATOR_EXPORTED_SCREENER_CSV_UNVERIFIED_SNAPSHOT'
    html=c.get('/pro').text
    assert 'cashscreener-import-form' in html
    assert '/static/screener-export-import.js' in html
    assert '/static/cash-universe-readiness.js' in html
    assert 'type="password" id="cashscreener' not in html
