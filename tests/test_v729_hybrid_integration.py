"""v7.2.30 failure-first research-hybrid tests; all constructed prices/flows are TEST FIXTURES."""
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
import json
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from swingscreener.hybrid_flows import parse_flow_csv, preview_file
from swingscreener.hybrid_mcx import research
from swingscreener import hybrid_fred


def operator_csv(rows):
    return ('Category,Date,NetValue,Unit\n'+''.join(rows)).encode('utf-8')


def test_flow_operator_csv_valid_crore_but_not_authenticated():
    d=parse_flow_csv(operator_csv(['FII,2026-11-10,123.5,INR_CRORE\n','DII,2026-11-10,-12.25,INR_CRORE\n']),today=date(2026,11,13))
    assert d['accepted']==2 and not d['source_verified'] and not d['live_signal_ready']
    assert next(row['net_crore'] for row in d['records'] if row['category']=='fii')==123.5


def test_flow_duplicate_conflict_withheld():
    d=parse_flow_csv(operator_csv(['FII,2026-11-10,123,INR_CRORE\n','FII,2026-11-10,999,INR_CRORE\n','DII,2026-11-10,-2,INR_CRORE\n']),today=date(2026,11,13))
    assert d['accepted']==1 and d['conflicts']==1
    assert d['records'][0]['category']=='dii'


@pytest.mark.parametrize('row', ['FII,2026-11-10,100,INR\n','FII,2026-11-17,100,INR_CRORE\n',
                                  'FII,2026-01-01,100,INR_CRORE\n','FII,2026-11-10,nan,INR_CRORE\n'])
def test_flow_rejects_wrong_unit_future_stale_or_nonfinite(row):
    d=parse_flow_csv(operator_csv([row]),today=date(2026,11,13))
    assert d['accepted']==0 and d['rejected']==1


def test_flow_missing_unit_rejected():
    with pytest.raises(ValueError,match='unit'):
        parse_flow_csv(b'Category,Date,NetValue\nFII,2026-11-10,100\n',today=date(2026,11,13))


def test_flow_symlink_blocked(tmp_path):
    target=tmp_path/'actual.csv';target.write_bytes(operator_csv(['FII,2026-11-10,1,INR_CRORE\n']))
    link=tmp_path/'operator.csv'
    try: link.symlink_to(target)
    except (OSError,NotImplementedError):pytest.skip('Symlinks unavailable')
    assert preview_file(link)['status']=='NO_OPERATOR_FILE'


def _mcx_test_snapshot():
    rows={key:{'price':100.0,'quote_unit':meta['unit'],'asof':'2026-11-11','expiry':'2026-11-30',
               'change_1d_pct':2.0,'qualifies_for_dated_coverage':True}
          for key,meta in __import__('swingscreener.mcx_india',fromlist=['MCX_CONTRACTS']).MCX_CONTRACTS.items()}
    rows['gold']['price']=98000.0
    return {'dated_coverage':'7/7','commodities':rows}


def _qualified_macro():
    return {'market_data_verified':True,'source_sync_status':'SYNCHRONIZED_DATED_OBSERVATIONS',
            'inputs':{'usdinr':90.0},'factor_quality':{'usdinr':{'asof':'2026-11-10'}},
            'metal_impact':{'factors':{'gold':{'price':3000.0,'unit':'USD/troy_oz',
                'asof':'2026-11-10','verified_change':True}}}}


def test_mcx_reference_is_indicative_not_import_parity():
    obj=research(_mcx_test_snapshot(),_qualified_macro(),'live')
    r=next(x for x in obj['fx_converted_references'] if x['commodity']=='gold')
    assert r['fx_converted_reference_inr'] is not None
    assert r['reference_type']=='INDICATIVE_FX_CONVERTED_REFERENCE_NOT_LANDED_IMPORT_PARITY'
    assert r['actionable'] is False
    assert obj['can_trigger_trade'] is False


def test_mcx_reference_rejects_misaligned_date_and_incompatible_steel():
    macro=_qualified_macro();macro['metal_impact']['factors']['gold']['asof']='2026-10-25'
    obj=research(_mcx_test_snapshot(),macro,'live')
    gold=next(x for x in obj['fx_converted_references'] if x['commodity']=='gold')
    steel=next(x for x in obj['fx_converted_references'] if x['commodity']=='steel_rebar')
    assert gold['fx_converted_reference_inr'] is None
    assert steel['fx_converted_reference_inr'] is None


def test_mcx_scenarios_do_not_need_fake_live_quotes():
    obj=research({'dated_coverage':'0/7','commodities':{}},{},'metals_rally')
    assert obj['mode']=='HYPOTHETICAL_NON_ACTIONABLE'
    assert any(row['sensitivity_points'] is not None for row in obj['value_chains'])
    assert obj['can_trigger_trade'] is False


def test_fred_accepted_dated_reference_with_controlled_response(monkeypatch):
    monkeypatch.setattr(hybrid_fred,'ist_now',lambda:datetime(2026,11,13,12,0))
    monkeypatch.setattr(hybrid_fred,'get_limiter',lambda *a,**kw:SimpleNamespace(acquire=lambda:None))
    day=date(2026,10,1);lines=['DATE,DEXINUS']
    for i in range(43):
        d=day+timedelta(days=i)
        if d.weekday()<5:lines.append(f'{d.isoformat()},{90+i/100:.2f}')
    class Response:status_code=200;text='\n'.join(lines)
    result=hybrid_fred.fetch_reference('usdinr',http_get=lambda *a,**kw:Response())
    assert result['series']=='DEXINUS' and len(result['bars'])>=22
    assert result['reference_class']=='FX_REFERENCE_INDICATIVE' and not result['can_substitute_futures']


def test_fred_current_observation_date_header_accepted(monkeypatch):
    monkeypatch.setattr(hybrid_fred,'ist_now',lambda:datetime(2026,11,13,12,0))
    monkeypatch.setattr(hybrid_fred,'get_limiter',lambda *a,**kw:SimpleNamespace(acquire=lambda:None))
    day=date(2026,10,1);lines=['observation_date,DEXINUS']
    for i in range(43):
        d=day+timedelta(days=i)
        if d.weekday()<5:lines.append(f'{d.isoformat()},{90+i/100:.2f}')
    class Response:status_code=200;text='\n'.join(lines)
    result=hybrid_fred.fetch_reference('usdinr',http_get=lambda *a,**kw:Response())
    assert result['series']=='DEXINUS' and len(result['bars'])>=22


def test_fred_rejects_wrong_series_schema(monkeypatch):
    monkeypatch.setattr(hybrid_fred,'get_limiter',lambda *a,**kw:SimpleNamespace(acquire=lambda:None))
    class Response:status_code=200;text='DATE,WRONG_SERIES\n2026-11-12,90'
    with pytest.raises(ValueError,match='SERIES_ID'):
        hybrid_fred.fetch_reference('usdinr',http_get=lambda *a,**kw:Response())


def test_backtest_extended_stats_are_calculated_with_genuine_fixture_inputs():
    from swingscreener.stats import summarize
    idx=pd.bdate_range('2025-01-01',periods=80)
    equity=pd.Series([100000*(1+0.0007*i) + (100 if i%3 else -220) for i in range(len(idx))],index=idx)
    trades=pd.DataFrame([{'reason':'target' if i%2 else 'stop','pnl':500 if i%2 else -200,
       'R':1.5 if i%2 else -.7,'fees':10.,'eq_at_entry':100000.,'setup':'A',
       'grade':'A','regime':'up','exit_date':idx[10+i*8], 'bars':3+i,'score':80+i}
       for i in range(8)])
    out=summarize({'equity':equity,'trades':trades,'invested':pd.Series(0.5,index=idx)})
    for key in ('ulcer_index_pct','martin_ratio','omega_ratio','tail_ratio','cvar_95_daily_pct','sqn','monthly','max_win_streak','by_holding_bucket'):
        assert key in out, key
    assert out['ulcer_index_pct']>=0


def test_api_hybrid_routes_auth_version_and_existing_source_gate(monkeypatch):
    import api
    c=TestClient(api.app)
    assert c.get('/api/health').json()['version'].startswith('7.2.30')
    assert c.get('/api/mcx/intelligence?scenario=garbage').status_code==422
    assert c.get('/api/macro/fred-reference').json()['brent_spot_and_henry_hub_spot_never_substituted_into_futures']
    assert c.post('/api/flows/operator-disclosure',json={'csv_text':'x'}).status_code==401
    assert c.post('/api/macro/fred-reference/refresh').status_code==401
    projection=c.get('/api/hybrid/stock-macro-projection').json()
    assert projection['can_trigger_trade'] is False
    if not projection['projection_ready']:
        assert projection['observed_macro_stock_rows']==[]


def test_api_historical_cache_viewer_and_local_cache_only(monkeypatch):
    from swingscreener import service
    monkeypatch.setattr(service,'_get_shared_bars_raw',lambda *a,**kw:(_ for _ in ()).throw(AssertionError('Network-capable method called')))
    import api
    c=TestClient(api.app)
    diag=c.get('/api/backtest/cache-diagnostic').json()
    assert diag['trades_count']==182
    matrix=c.get('/api/backtest/s1s2-universe').json()
    assert matrix['data_source_policy']=='LOCAL_DATED_CACHE_ONLY_NO_NETWORK_ON_GET'
    assert matrix['research_coverage_complete'] is False
    assert not matrix['oos_diagnostic']['out_of_sample_independent_validation']
    assert 'NOT cash portfolio return' in matrix['scope_warning']


def test_hybrid_frontend_controls_are_present_and_script_linked():
    root=Path(__file__).resolve().parents[1]
    html=(root/'webapp/index.html').read_text(encoding='utf-8')
    js=(root/'static/hybrid_v730.js').read_text(encoding='utf-8')
    for value in ('hybridBtStats','hybridMonthlyRows','hybridBtFilter','hybridLoadCache',
                  'hybridRunS1S2','hybridMcxScenario','hybridFiiImport',
                  'hybridMacroStockRows','hybridFredRefresh'):
        assert f'id="{value}"' in html
        assert value in js
    assert '/static/hybrid_v730.js' in html
