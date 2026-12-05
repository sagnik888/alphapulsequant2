"""v7.2.30: adversarial synthetic TEST FIXTURES only, not market quotes."""
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
import json
import pandas as pd
import pytest

from swingscreener.mcx_india import mcx_snapshot, _broker_mappings
from swingscreener.us_treasury import parse_treasury_xml, official_treasury_history

TODAY=date(2026,11,13)


def make_file(folder, lines, filename='mcx_operator.csv'):
    folder.mkdir(parents=True,exist_ok=True)
    (folder/filename).write_text('Date,Instrument,Commodity,Expiry Date,Option Type,Strike Price,Close,PCP,Vol (Lots),OI (Lots)\n'+lines,encoding='utf-8')


def test_mcx_prices_inr_separated_from_five_usd_metals(tmp_path):
    make_file(tmp_path,'12 Nov 2026,FUTCOM,GOLD,04DEC2026,-,-,140000,139000,200,1000\n'
                      '12 Nov 2026,FUTCOM,COPPER,30NOV2026,-,-,1400,1380,600,2300\n'
                      '12 Nov 2026,FUTCOM,CRUDEOIL,19NOV2026,-,-,8000,8050,4500,500\n'
                      '12 Nov 2026,FUTCOM,STEELREBAR,30NOV2026,-,-,51500,51000,40,80\n')
    s=mcx_snapshot(root=tmp_path,today=TODAY)
    assert s['dated_coverage']=='4/7'
    assert s['commodities']['gold']['price']==140000
    assert s['commodities']['gold']['quote_unit']=='INR/10g'
    assert s['commodities']['gold']['change_1d_pct']==round((140000/139000-1)*100,3)
    assert s['commodities']['crude_oil']['quote_unit']=='INR/barrel'
    assert s['commodities']['steel_rebar']['symbol']=='STEELREBAR'
    assert all(not r['trusted_live'] for r in s['commodities'].values())
    assert s['commodities']['gold']['provenance_verified'] is False
    assert s['trading_signal_eligible'] is False


def test_mcx_ignores_options_and_mini_contract_and_future_observations(tmp_path):
    make_file(tmp_path,'12 Nov 2026,OPTFUT,GOLD,04DEC2026,CE,140000,100,90,100000,999\n'
                      '12 Nov 2026,FUTCOM,GOLDM,04DEC2026,-,-,10000,9900,80000,20\n'
                      '14 Nov 2026,FUTCOM,GOLD,04DEC2026,-,-,900000,800000,1000,50\n')
    s=mcx_snapshot(root=tmp_path,today=TODAY)
    assert s['commodities']['gold']['price'] is None


def test_mcx_selects_active_expiry_within_nearest_three_and_no_roll_splice(tmp_path):
    make_file(tmp_path,'12 Nov 2026,FUTCOM,SILVER,30NOV2026,-,-,190000,180000,10,100\n'
                      '12 Nov 2026,FUTCOM,SILVER,31DEC2026,-,-,195000,,300,300\n'
                      '11 Nov 2026,FUTCOM,SILVER,30NOV2026,-,-,180000,175000,90,200\n')
    s=mcx_snapshot(root=tmp_path,today=TODAY)['commodities']['silver']
    assert s['expiry']=='2026-12-31' and s['price']==195000
    assert s['change_1d_pct'] is None # DO NOT compare with Nov expiry
    assert s['roll_adjusted'] is False


def test_mcx_returns_expired_or_old_as_stale_not_live(tmp_path):
    make_file(tmp_path,'01 Oct 2026,FUTCOM,ALUMINIUM,30OCT2026,-,-,400,395,100,50\n')
    s=mcx_snapshot(root=tmp_path,today=TODAY)
    assert s['commodities']['aluminium']['status'].startswith('STALE_')
    assert s['dated_coverage']=='0/7'


def test_mcx_never_accepts_missing_close_as_quote(tmp_path):
    make_file(tmp_path,'12 Nov 2026,FUTCOM,ALUMINIUM,30NOV2026,-,-,,400,200,300\n')
    assert mcx_snapshot(root=tmp_path,today=TODAY)['commodities']['aluminium']['price'] is None


def test_mcx_wrong_csv_schema_rejected_with_diagnostic(tmp_path):
    tmp_path.joinpath('bad.csv').write_text('symbol,price\nGOLD,500\n')
    snap=mcx_snapshot(root=tmp_path,today=TODAY)
    assert snap['quote_count']==0 and snap['errors'][0]['reason']=='UNRECOGNIZED_MCX_FUTURES_BHAVCOPY_COLUMNS'


def test_mcx_broker_mapping_exact_contract_quote_units(monkeypatch):
    monkeypatch.setenv('MCX_BROKER_MAP',json.dumps({
        'gold':{'provider':'upstox','instrument_key':'MCX_FO|123','commodity':'GOLD','expiry':'2026-12-04','unit':'USD/oz'},
        'silver':{'provider':'angelone','exchange':'MCX','symboltoken':'4433','commodity':'SILVER','expiry':'2026-12-31','unit':'INR/kg'},
    }))
    maps=_broker_mappings()
    assert 'gold' not in maps
    assert maps['silver']['exchange']=='MCX'


def xml_fixture():
    items=[]
    for i in range(28):
        day=(date(2026,10,1)+timedelta(days=i)).isoformat()
        items.append(f'<entry><content><m:properties><d:NEW_DATE>{day}T00:00:00</d:NEW_DATE><d:BC_10YEAR>{4.25+i/100:.2f}</d:BC_10YEAR><d:BC_3MONTH>{3.60+i/100:.2f}</d:BC_3MONTH></m:properties></content></entry>')
    return ('<?xml version="1.0"?><feed xmlns:m="urn:properties" xmlns:d="urn:data">'+''.join(items)+'</feed>').encode()


def test_official_treasury_par_yield_history_is_percent_not_tenths():
    ten=parse_treasury_xml(xml_fixture(),'us10y')
    three=parse_treasury_xml(xml_fixture(),'us_fed_irx')
    assert len(ten)==len(three)==28
    assert ten['close'].iloc[-1]==4.52
    assert three['close'].iloc[-1]==3.87
    assert len(ten.index.unique())==28


def test_treasury_rejects_unrelated_or_oversize_xml():
    with pytest.raises(ValueError):parse_treasury_xml(b'X'*3_000_001,'us10y')
    with pytest.raises(ValueError):parse_treasury_xml(xml_fixture(),'gold')


def test_treasury_fetch_uses_documented_endpoint_and_propagates_403(monkeypatch):
    calls=[]
    def fake_get(url,**kw):
        calls.append((url,kw['params']))
        return SimpleNamespace(status_code=200,content=xml_fixture())
    monkeypatch.setattr('requests.get',fake_get)
    df=official_treasury_history('us10y',date(2026,11,13))
    assert len(df)==28 and 'field_tdr_date_value' in calls[0][1]
    assert calls[0][1]['data']=='daily_treasury_yield_curve'
    monkeypatch.setattr('requests.get',lambda *args,**kw:SimpleNamespace(status_code=403,content=b''))
    with pytest.raises(RuntimeError):official_treasury_history('us10y',date(2026,11,13))


def test_api_mcx_readonly_and_in_diagnostics(tmp_path,monkeypatch):
    import api
    from fastapi.testclient import TestClient
    monkeypatch.setattr(api,'BASE_CFG',SimpleNamespace(cache_dir=str(tmp_path),deals_dir=str(tmp_path)))
    make_file(tmp_path,'12 Nov 2026,FUTCOM,GOLD,04DEC2026,-,-,140000,139000,200,1000\n')
    # API uses only the local install's fixed safe folder, not URL path injection.
    client=TestClient(api.app,base_url='http://testserver')
    result=client.get('/api/mcx/india')
    assert result.status_code==200
    assert result.json()['read_only'] is True
    assert result.json()['website_scraping_used'] is False
    assert client.post('/api/mcx/refresh').status_code==401
