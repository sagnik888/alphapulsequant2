import sys
"""AlphaPulse Quant v6.5: canonical UI routing, local assets and safety integration.
These offline checks use TestClient and Node only; no real broker or market API.
"""
from pathlib import Path
from html.parser import HTMLParser
import shutil
import subprocess
from fastapi.testclient import TestClient
import api

ROOT=api.ROOT
HTML=(ROOT/'webapp/index.html').read_text(encoding='utf8')

class Parse(HTMLParser):
    def __init__(self):
        super().__init__();self.ids=[];self.tabs=[];self.links=[];self.external_scripts=[]
    def handle_starttag(self,tag,attrs):
        d=dict(attrs)
        if d.get('id'):self.ids.append(d['id'])
        if tag=='button' and d.get('class') and 'ap64-tab' in d['class']:
            self.tabs.append(d.get('id'))
        if tag=='script' and d.get('src'):self.external_scripts.append(d['src'])
        if tag=='link' and d.get('href'):self.links.append(d['href'])
P=Parse();P.feed(HTML)

def test_redirects_point_to_native_pro_views():
    with TestClient(api.app) as client:
        for url,dest in [('/','/pro'),('/tv','/pro?view=tvchart'),('/classic','/pro?view=screener')]:
            response=client.get(url,follow_redirects=False)
            assert response.status_code==307
            assert response.headers['location']==dest
            assert client.get(url).status_code==200

def test_only_canonical_frontend_and_no_duplicate_runtimes():
    assert (ROOT/'webapp/index.html').is_file()
    for file in ['static/index.html','static/cockpit.html','webapp/classic.html',
                 'alphapulse_quant_v6_0_full_interactive_ui_pro_terminal.html',
                 'indian_swing_screener_pro.html','static/app.js','static/cockpit.js','webapp/app.js']:
        assert not (ROOT/file).exists(), file
    assert HTML.count('async function loadTvChartSymbol')==1

def test_all_tab_buttons_have_one_native_view_and_unique_ids():
    assert len(P.tabs)==11 and len(set(P.ids))==len(P.ids)
    keys=['Overview','Screener','TvChart','SignalsPaper','Backtest','Research','Flows','Obos','Api','Risk','Operations']
    for name in keys:
        assert 'tabBtn'+name in P.tabs
        assert 'view'+name in P.ids
    assert 'function onTvTabActivated(' in HTML
    assert 'function openSymbolInTvChart(' in HTML

def test_no_external_style_script_or_browser_market_proxy():
    assert all(src.startswith('/static/') for src in P.external_scripts)
    assert all(not href.startswith('https://') for href in P.links)
    for bad in ('corsproxy.io','api.allorigins.win','cdn.tailwindcss.com','cdn.jsdelivr.net',
                'option value="LIVE"','function ensureSyntheticBars','PAPER_FILLED'):
        assert bad not in HTML
    assert '<script src="/static/pro-chart-lite.js"></script>' in HTML

def test_local_static_assets_respond_and_are_real_content():
    with TestClient(api.app) as c:
        for path,needle in [('/static/pro-unified.css','ap64-workspace'),
                            ('/static/pro-unified.js','AlphaPulseV64'),
                            ('/static/pro-tailwind-compiled.css','.flex'),
                            ('/static/pro-chart-lite.js','LocalLineChart')]:
            response=c.get(path)
            assert response.status_code==200,(path,response.text[:200])
            assert needle in response.text

def test_single_origin_data_bridge_and_no_duplicate_scanner_loop():
    js=(ROOT/'static/pro-unified.js').read_text(encoding='utf-8')
    assert "api('/api/health')" in js and "api('/api/result/scan')" in js
    assert "api('/api/oms/orders?limit=100')" in js
    assert "api('/api/order/place'" in js
    assert 'function scoreAndPlanStock' not in js
    assert 'function computeRealIndicatorsFromBars' not in js
    assert 'window.ap64AuthFetch' in js
    assert 'setInterval' in js
    assert 'candidateBases = window.location.protocol.startsWith("http") ? [window.location.origin] : []' in HTML

def test_paper_and_live_policy_is_still_guarded_by_backend():
    with TestClient(api.app) as c:
        s=c.get('/api/safety').json()
        assert s['live_order_execution_enabled'] is False
        assert s['operator_token_required'] is True
        assert s['pine_trade_eligible'] is False
        assert c.get('/api/oms/orders').status_code==401
        assert c.post('/api/killswitch',json={'active':True}).status_code==401

def test_version_info_and_v65_launcher():
    with TestClient(api.app) as c:
        assert c.get('/api/health').json()['version'].startswith('7.2.30')
        assert c.get('/api/safety').json()['version']=='7.2.30'
        assert c.get('/openapi.json').json()['info']['version']=='7.2.30'
    bat=(ROOT/'start.bat').read_text(encoding='utf-8')
    assert 'AlphaPulse Quant v7.2.30' in bat
    assert 'http://127.1.0.1:6080/pro' in bat
    assert 'http://127.1.0.1:6080/"' not in bat

def test_offline_css_compiled_for_existing_original_components():
    css=(ROOT/'static/pro-tailwind-compiled.css').read_text(encoding='utf-8')
    for utility in ('.flex','.hidden','.grid','.text-white','.rounded-xl','.border'):
        assert utility in css
    assert len(css)>30_000

def test_js_syntax_and_package_python_compile():
    assert subprocess.run([sys.executable,'-m','compileall','-q',str(ROOT/'swingscreener'),str(ROOT/'api.py')],capture_output=True).returncode==0
    if shutil.which('node'):
        for f in ['static/pro-unified.js','static/pro-chart-lite.js']:
            assert subprocess.run(['node','--check',str(ROOT/f)],capture_output=True).returncode==0
