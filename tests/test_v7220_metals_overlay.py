"""v7.2.30 failure-first behavioural and preservation checks for optional metals."""
from datetime import date
from pathlib import Path
import math
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from swingscreener import macro, macro_sources
from swingscreener.metal_macro import METALS, VALUE_CHAINS, SYMBOL_VALUE_CHAINS, build_metal_impact
import api


def _daily_history(value=1000, days=88):
    today=pd.Timestamp.now(tz='Asia/Kolkata').date()
    end=pd.Timestamp(today)-pd.Timedelta(days=1)
    ix=pd.bdate_range(end=end,periods=days)
    return pd.DataFrame({'close':[value*(.999+i*.00004) for i in range(days)]},index=ix)


def test_existing_six_core_are_not_made_dependent_on_metals():
    state={'factor_quality':{},'india_rbi_repo_pct':None}
    macro._macro_state_validity(state,date.today())
    assert len(state['required_factors'])==6
    assert set(state['optional_metals'])==set(METALS)
    assert state['metal_coverage']=='0/5'
    assert not state['is_live_synced']


def test_optional_metals_do_not_fake_zero_observations():
    output=build_metal_impact(scenario='live')
    assert all(v['price'] is None and v['change_5d_pct'] is None for v in output['factors'].values())
    assert all(v['impact_points'] is None for v in output['value_chains'])
    assert output['can_trigger_trade'] is False


def test_gold_scenario_opposes_gold_jewellery_and_lenders():
    output=build_metal_impact(scenario='gold_rally')
    rows={x['role']:x for x in output['value_chains']}
    assert rows['Jewellery retailers']['impact_points']<0
    assert rows['Gold-backed lenders']['impact_points']>0
    assert all(v['change_5d_pct'] is None for k,v in output['factors'].items() if k!='gold')
    assert output['mode']=='HYPOTHETICAL_NOT_LIVE'


def test_industrial_boom_differentiates_producer_from_consumer():
    x=build_metal_impact(scenario='industrial_metals_boom')
    roles={r['role']:r for r in x['value_chains']}
    assert roles['Aluminium producers']['impact_points']>0
    assert roles['Copper producers']['impact_points']>0
    assert roles['Wires, cables and transformers']['impact_points']<0
    assert roles['Automobile and EV OEMs']['impact_points']<0
    assert x['factors']['gold']['price'] is None


def test_verified_observed_gold_is_independent_of_unavailable_core():
    today=pd.Timestamp.now(tz='Asia/Kolkata').date().isoformat()
    state={'qualified_metals':['gold'], 'factor_quality':{'gold':{'status':'VALID_DELAYED_DAILY','asof':today,'source':'YAHOO_FINANCE_V8_DAILY'}},
        'gold_usd_oz':4050,'gold_chg_1d_pct':1.0,'gold_chg_5d_pct':4.0,'gold_chg_20d_pct':8.0}
    x=build_metal_impact(state,'live')
    assert x['metal_coverage']=='1/5'
    assert x['factors']['gold']['price']==4050
    assert x['factors']['gold']['verified_change']
    assert x['factors']['silver']['change_5d_pct'] is None
    assert x['can_trigger_trade'] is False


def test_invalid_observed_change_not_promoted(monkeypatch):
    today=pd.Timestamp.now(tz='Asia/Kolkata').date()
    monkeypatch.setattr(macro,'_policy_reference',lambda *a,**k:{'status':'MISSING','value':None,'change_bps':None})
    state={'factor_quality':{'silver':{'status':'VALID_DELAYED_DAILY','asof':today.isoformat()}},
           'silver_usd_oz':57,'silver_chg_5d_pct':None}
    macro._macro_state_validity(state,today)
    assert 'silver' not in state['qualified_metals']


@pytest.mark.parametrize('key',list(METALS))
def test_all_five_metals_parse_valid_broker_or_yahoo_daily_history(key):
    state={}; q={'status':'MISSING','source':'YAHOO_FINANCE_V8_DAILY'}
    assert macro._extract_macro_close_series(_daily_history({'gold':4000,'silver':60,'copper':6,'aluminium':3000,'steel_hrc':1250}[key]),pd.Timestamp.now(tz='Asia/Kolkata').date(),key,state,q)
    assert f'{key}_chg_5d_pct' in state
    assert state[METALS[key]['field']] > 0
    assert q['status']=='VALID_DELAYED_DAILY'


def test_discontinuous_metal_daily_bar_rejected():
    df=_daily_history(2000)
    df.iloc[-1,0]=df.iloc[-2,0]*2
    state={};q={'source':'YAHOO_FINANCE_V8_DAILY'}
    assert not macro._extract_macro_close_series(df,pd.Timestamp.now(tz='Asia/Kolkata').date(),'gold',state,q)
    assert q['status']=='POSSIBLE_CONTRACT_ROLL_OR_BAD_CLOSE'
    assert 'gold_usd_oz' not in state


def test_wrong_currency_broker_metals_mapping_fails_closed(monkeypatch):
    import json
    monkeypatch.setenv('MACRO_BROKER_MAP',json.dumps({'gold':{'upstox':{
        'benchmark':'gold','kind':'futures','unit':'INR/10g','instrument_key':'MCX_FO|123456'}}}))
    assert macro_sources.configured_macro_mappings()=={}
    monkeypatch.setenv('MACRO_BROKER_MAP',json.dumps({'gold':{'upstox':{
        'benchmark':'gold','kind':'futures','unit':'USD/troy_oz','instrument_key':'TEST_FO|123456'}}}))
    assert 'gold' in macro_sources.configured_macro_mappings()  # asserted identity, not exchange-certified
    monkeypatch.setenv('MACRO_BROKER_MAP',json.dumps({'gold':{'upstox':{
        'benchmark':'gold','kind':'futures','unit':'USD/troy_oz','instrument_key':'MCX_FO|123456'}}}))
    assert macro_sources.configured_macro_mappings()=={}


def test_live_api_rejects_manual_metals_shocks():
    with TestClient(api.app) as client:
        response=client.get('/api/macro/analyze',params={'scenario':'live','gold_chg_pct':10})
        assert response.status_code==422


def test_custom_metal_scenario_get_post_agree():
    with TestClient(api.app) as client:
        params={'scenario':'custom','crude_chg_pct':0,'natgas_chg_pct':0,'usdinr_chg_pct':0,
                'us10y_chg_bps':0,'fed_chg_bps':0,'rbi_chg_bps':0,'gold_chg_pct':9.0,'silver_chg_pct':16.0}
        get=client.get('/api/macro/analyze',params=params)
        post=client.post('/api/macro/analyze',headers={'X-AlphaPulse-Token':api._ADMIN_TOKEN},json=params)
        assert get.status_code==post.status_code==200,(get.text,post.text)
        a=get.json()['metal_impact'];b=post.json()['metal_impact']
        assert a['factors']['gold']['change_5d_pct']==9
        assert a['factors']['silver']['change_5d_pct']==16
        assert a['factors']['copper']['change_5d_pct'] is None
        assert a['value_chains']==b['value_chains']


def test_hypothetical_scenario_never_uses_market_data():
    observed=macro.analyze_macro_impact(scenario='gold_rally')
    assert observed['market_data_verified'] is False
    assert observed['metal_impact']['mode']=='HYPOTHETICAL_NOT_LIVE'
    assert observed['metal_impact']['can_trigger_trade'] is False


def test_frontend_has_all_five_factors_and_no_duplicate_ids():
    from html.parser import HTMLParser
    class IDs(HTMLParser):
        def __init__(self):super().__init__();self.ids=[]
        def handle_starttag(self,tag,attrs):
            for k,v in attrs:
                if k=='id':self.ids.append(v)
    page=(Path(__file__).resolve().parents[1]/'webapp/index.html').read_text(encoding='utf-8')
    p=IDs();p.feed(page)
    assert len(p.ids)==len(set(p.ids)), 'Duplicate IDs break dashboard event targeting'
    for node in ['metalMacroPanel','metalQuoteGold','metalQuoteSilver','metalQuoteCopper',
                 'metalQuoteAluminium','metalQuoteSteel','metalChainTableBody','metalSourceNotes']:
        assert node in p.ids


def test_original_value_chains_untouched():
    assert len(macro.SUB_INDUSTRY_PROFILES)==28
    assert len(VALUE_CHAINS)==12
    assert SYMBOL_VALUE_CHAINS['TATASTEEL']=='Steel mills'


def test_metal_only_custom_scenario_never_assumes_unmentioned_core_zero():
    with TestClient(api.app) as c:
        assert c.get('/api/macro/analyze',params={'scenario':'custom','gold_chg_pct':9}).status_code==422
    with pytest.raises(ValueError,match='six explicit core'):
        macro.analyze_macro_impact(scenario='custom',custom_overrides={'gold_chg_pct':9})


def test_broker_first_metals_and_yahoo_per_factor_fallback(monkeypatch,tmp_path):
    from swingscreener.config import Config
    from swingscreener import data
    cfg=Config(); cfg.cache_dir=str(tmp_path)
    monkeypatch.setattr(macro_sources,'configured_macro_mappings',lambda:{
        'gold':{'upstox':{'benchmark':'gold','unit':'USD/troy_oz','kind':'futures','instrument_key':'TEST_FO|11111'}}})
    called=[]
    monkeypatch.setattr(macro_sources,'broker_daily_history',lambda factor,provider,rec,cfg:
        (called.append(('broker',factor,provider)) or _daily_history(4000)))
    prices={'BZ=F':80,'CL=F':78,'NG=F':4,'INR=X':85,'^TNX':4.3,'^IRX':3.5,
            'GC=F':4000,'SI=F':55,'HG=F':6,'ALI=F':3100,'HRC=F':1200}
    def yahoo(self,ticker,**kw):
        called.append(('yahoo',ticker))
        return _daily_history(prices[ticker])
    monkeypatch.setattr(data.YahooProvider,'_download_v8_single',yahoo)
    macro._MACRO_CACHE.update(ts=0,state={},series={})
    result=macro.fetch_live_macro_indicators(cfg,force=True)
    assert ('broker','gold','upstox') in called
    assert ('yahoo','GC=F') not in called
    assert ('yahoo','SI=F') in called
    assert result['factor_quality']['gold']['status']=='VALID_BROKER_DAILY_MAPPED'
    assert result['factor_quality']['silver']['status']=='VALID_DELAYED_DAILY'
    assert set(result['qualified_metals'])==set(METALS)
    assert len(result['required_factors'])==6


def test_unavailable_silver_does_not_block_other_qualified_metal(monkeypatch,tmp_path):
    from swingscreener import data
    from swingscreener.config import Config
    cfg=Config();cfg.cache_dir=str(tmp_path)
    monkeypatch.setattr(macro_sources,'configured_macro_mappings',lambda:{})
    def yahoo(self,ticker,**kw):
        if ticker=='SI=F':return pd.DataFrame(columns=['close'])
        return _daily_history({'GC=F':4000,'HG=F':6,'ALI=F':3000,'HRC=F':1200,
            'BZ=F':80,'CL=F':77,'NG=F':4,'INR=X':85,'^TNX':4,'^IRX':3}[ticker])
    monkeypatch.setattr(data.YahooProvider,'_download_v8_single',yahoo)
    monkeypatch.setattr(macro_sources,'yfinance_macro_history',lambda *a,**kw:pd.DataFrame(columns=['close']))
    macro._MACRO_CACHE.update(ts=0,state={},series={})
    result=macro.fetch_live_macro_indicators(cfg,force=True)
    assert 'gold' in result['qualified_metals']
    assert 'silver' not in result['qualified_metals']
    overlay=build_metal_impact(result,'live')
    assert overlay['factors']['gold']['price'] is not None
    assert overlay['factors']['silver']['price'] is None
    assert overlay['can_trigger_trade'] is False
