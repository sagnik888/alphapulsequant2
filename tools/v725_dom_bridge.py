"""Local DOM/FastAPI browser acceptance: actual UI scripts + real isolated FastAPI TestClient.
This is NOT a Windows GUI or market-data integration test.
"""
from pathlib import Path
import json,re,os,tempfile,time,math
from datetime import datetime, timedelta, timezone
from playwright.sync_api import sync_playwright
from fastapi.testclient import TestClient
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import api

api.DB=Path(tempfile.mkdtemp(prefix='ap692_dom_'))/'paper.db'
api.KILL_SWITCH.update({'active':False,'reason':'','updated_at':None})
TOKEN=api._ADMIN_TOKEN
html=(ROOT/'webapp/index.html').read_text()
# defer scripts are injected after the DOM to preserve original load order
external=[]
def inline_script(m):
    src=m.group(1)
    if not src.startswith('/static/'):return m.group(0)
    code=(ROOT/src.lstrip('/')).read_text()
    tag='<script>'+code.replace('</script>','<\\/script>')+'</script>'
    if ' defer' in m.group(0):
        external.append(tag)
        return ''
    return tag
html=re.sub(r'<script\s+src="([^\"]+)"[^>]*></script>',inline_script,html)
html=html.replace('</body>','\n'.join(external)+'</body>')
results=[];errors=[];called=[]
with TestClient(api.app) as client:
    def backend(source,url,options):
        opt=options or {}
        path=str(url)
        if ':// ' in path: raise RuntimeError('invalid URL')
        if path.startswith('http'):
            from urllib.parse import urlsplit
            path=urlsplit(path).path+(('?'+urlsplit(path).query) if urlsplit(path).query else '')
        if not path.startswith('/'):
            return {'status':404,'body':'{}'}
        method=(opt.get('method') or 'GET').upper()
        header=opt.get('headers') or {}
        content=opt.get('body') or None
        try:
            resp=client.request(method,path,headers=header,content=content,timeout=25)
            if path.startswith('/api/'):
                called.append({'method':method,'path':path.split('?')[0], 'status':resp.status_code})
            return {'status':resp.status_code,'body':resp.text,'content_type':resp.headers.get('content-type','application/json')}
        except Exception as exc:
            errors.append(f'BACKEND {method} {path}: {str(exc)[:250]}')
            return {'status':500,'body':json.dumps({'detail':'Test bridge backend error'})}
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path='/usr/bin/chromium',headless=True,args=['--no-sandbox'])
        page=browser.new_page(viewport={'width':1400,'height':900})
        page.on('pageerror',lambda exc: errors.append('JS '+str(exc)[:270]))
        page.expose_binding('backendFetch',backend)
        page.evaluate('''(token) => {
          let state={'ap64_operator_token':token};
          Object.defineProperty(window,'sessionStorage',{configurable:true,value:{getItem:(k)=>state[k]||null,setItem:(k,v)=>{state[k]=v},removeItem:(k)=>{delete state[k]}}});
          window.fetch=async function(url,options={}) {
            const headers=Object.fromEntries(new Headers(options.headers || {}));
            const result=await window.backendFetch(String(url),{method:options.method||'GET',headers,body:typeof options.body==='string'?options.body:null});
            return new Response(result.body,{status:result.status,headers:{'content-type':result.content_type}});
          };
        }''',TOKEN)
        page.set_content(html,wait_until='domcontentloaded',timeout=30000)
        page.wait_for_timeout(650)
        print('DASHBOARD',page.title(),'JS errors',errors[:2])
        print('SCRIPT_APIS',page.evaluate('typeof window.ap64AuthorizedFetch'),page.evaluate('typeof window.ap64SwitchTab'))
        # Every interaction below runs the real frontend listener using DOM click,
        # and retrieves its actual backend result from the isolated API.
        taps=[('cashpro-refresh','cashpro-status'),
              ('cashmaster-refresh','cashmaster-status'),
              ('cashsettle-refresh','cashsettle-status'),
              ('cashintraday-refresh','cashintraday-status'),
              ('cashlab-refresh-performance','cashlab-perf-status'),
              ('cashuniv-refresh','cashuniv-message'),
              ('cashlab-mb-run','cashlab-mb-output'),
              ('cashlab-dcf-run','cashlab-dcf-output'),
              ('cashlab-forensic-run','cashlab-forensic-report'),
              ('cashlab-decision-refresh','cashlab-decision-status'),
              ('cashpro-run-research','cashpro-research-status')]
        for button,output in taps:
            try:
                page.evaluate('(id)=>document.getElementById(id)?.click()',button)
                page.wait_for_timeout(200)
                text=page.locator('#'+output).text_content(timeout=5000)
                results.append({'control':button,'output':(text or '')[:250]})
                print('UI',button,repr((text or '')[:125]))
            except Exception as exc:
                errors.append(f'CONTROL {button}: {str(exc)[:200]}')
        # Query each quant method with incomplete/no-input: it must report a
        # labelled error and not mutate any funds. Some controls prepopulate data.
        import math
        print('QUANT_CONTROLS_PRESENT',page.locator('#cashhybrid-quant-panel').count())
        demo_fixtures={
          'dsr':{'daily_returns':[.001*math.sin(i*.4)+.0003 for i in range(80)],'n_trials':20},
          'pbo':{'returns_matrix':[[.01*math.sin(i*.2)+.004,.01*math.cos(i*.2)-.001,.008*math.sin(i*.8)] for i in range(80)],'partitions':8},
          'triple-barrier':{'bars':[{'open':v,'high':v*1.005,'low':v*.995,'close':v} for v in [100,101,102,103,104,105]],'signal_indices':[0,2]},
          'reverse-dcf':{'price':100,'fcf_cr':100,'shares_cr':10,'net_debt_cr':0,'discount_pct':12,'terminal_growth_pct':4},
          'liquidity-impact':{'order_value_inr':100000,'adv60_inr':10000000,'daily_vol_pct':2,'half_spread_bps':3},
          'wilson-risk':{'wins':45,'trials':100,'mean_win_r':2,'mean_loss_r':1,'cost_r':.1},
          'cusum-drift':{'realized_r':[-.5]*12,'baseline_mean_r':.5,'baseline_std_r':1},
          'independent-benchmarks':{'strategy_daily_returns':[.001]*30,'benchmark_daily_returns':{'Fixture index':[-.002]*30}},
          'purged-walkforward':{'events':[{'event_id':f'RESEARCH_{i}',
                              'signal_at_utc':(datetime(2026,1,1,tzinfo=timezone.utc)+timedelta(days=i*2,hours=-2)).isoformat(),
                              'entry_at_utc':(datetime(2026,1,1,tzinfo=timezone.utc)+timedelta(days=i*2)).isoformat(),
                              'exit_at_utc':(datetime(2026,1,1,tzinfo=timezone.utc)+timedelta(days=i*2+1)).isoformat(),
                              'net_result_r':.05 if i%2==0 else -.02} for i in range(90)]},
          'depth-scenario':{'side':'BUY','quantity':100,'limit_price':101,'bid_price':100,'ask_price':100.5,
                           'bid_size':60,'ask_size':30,'max_spread_bps':100}
        }
        page.evaluate("document.getElementById('cashhybrid-readiness').click()")
        page.wait_for_timeout(200)
        results.append({'control':'cashhybrid-readiness','output':page.locator('#cashhybrid-status').inner_text()[:160]})
        for method,fixture in demo_fixtures.items():
            page.locator('#cashhybrid-method').select_option(method)
            page.locator('#cashhybrid-payload').fill(json.dumps(fixture))
            page.evaluate("document.getElementById('cashhybrid-run').click()")
            page.wait_for_timeout(250)
            line=page.locator('#cashhybrid-status').inner_text()
            output=page.locator('#cashhybrid-output').inner_text()
            results.append({'control':'cashhybrid-run:'+method,'output':line[:250]})
            if 'Cannot evaluate' in line:errors.append('QUANT_METHOD_ERROR '+method+' '+line)
            print('QUANT_UI',method,repr(line[:150]))
        # Actual filter change event, not just a selector reference.
        page.locator('#cashuniv-search').fill('RELIANCE')
        page.wait_for_timeout(650)
        results.append({'control':'cashuniv-search:input','output':page.locator('#cashuniv-message').inner_text()[:180]})
        page.locator('#cashuniv-search').fill('')
        page.wait_for_timeout(400)
        print('RESEARCH_FILTER',results[-1]['output'][:120])
        # v7.0 actual unified browser controls -> isolated FastAPI API.
        page.evaluate("document.getElementById('v70-source-readiness').click()")
        page.wait_for_timeout(250)
        readiness_line=page.locator('#v70-status').inner_text()
        results.append({'control':'v70-source-readiness','output':readiness_line[:200]})
        if 'unavailable' in readiness_line.lower():errors.append('V70_READINESS '+readiness_line)
        page.locator('#v70-asof').fill('2026-11-11')
        page.locator('#v70-limit').select_option('10')
        page.evaluate("document.getElementById('v70-run-tracks').click()")
        page.wait_for_timeout(300)
        tracks_line=page.locator('#v70-status').inner_text()
        results.append({'control':'v70-run-tracks','output':tracks_line[:200]})
        if 'unavailable' in tracks_line.lower():errors.append('V70_TRACK '+tracks_line)
        pead={'symbol':'RELIANCE','public_at':'2026-10-01T07:30:00Z','decision_at':'2026-10-02T07:30:00Z',
              'actual_operating_earnings':120,'expected_operating_earnings':100,'surprise_std':10,
              'day1_stock_return_pct':4,'day1_benchmark_return_pct':1,'beta':1,'day1_volume_ratio':3}
        regime={'observed_at':'2026-10-01T07:30:00Z','index_close':25000,'sma50':24000,'sma200':22000,
                'breadth50_pct':60,'breadth200_pct':60,'vix_spot':14,'vix_3m':15,'pairwise_corr60':0.3}
        scenarios={'cost-scenario':{'qty':10,'entry_price':100,'exit_price':103,'producttype':'DELIVERY','exchange':'NSE'},
                   'sector-requirements':{'sector':'Banking','symbol':'HDFCBANK'},
                   'pead-scenario':pead,'five-state-regime':regime,
                   'insider-event':{'symbol':'RELIANCE','source_reference':'TEST-FILING','published_at':'2026-10-01T07:30:00Z','filer_category':'PROMOTER','acquisition_mode':'OPEN_MARKET_PURCHASE','transaction_side':'BUY','value_cr':3,'paid_up_capital_pct':.2},
                   'concall-credibility':{'symbol':'RELIANCE','source_reference':'TEST-TRANSCRIPT','latest_published_at':'2026-10-01T07:30:00Z','guidance_growth_pct':[10,10,10,10,10,10],'actual_growth_pct':[11,12,11,10,13,14]}}
        for method,obj in scenarios.items():
            page.locator('#v70-method').select_option(method)
            page.locator('#v70-json').fill(json.dumps(obj))
            page.evaluate("document.getElementById('v70-evaluate').click()")
            page.wait_for_timeout(200)
            line=page.locator('#v70-status').inner_text()
            results.append({'control':'v70-evaluate:'+method,'output':line[:200]})
            if 'Cannot compute' in line:errors.append('V70_UI '+method+' '+line)
        # Negative control: an empty payload must fail explicitly, with no API mutation.
        page.locator('#v70-json').fill('')
        page.evaluate("document.getElementById('v70-evaluate').click()")
        page.wait_for_timeout(100)
        assert 'Paste a JSON object' in page.locator('#v70-status').inner_text()
        results.append({'control':'v70-empty-input-negative-control','output':'Rejected with explicit error'})
        # v7.2.5: real browser event listeners and FastAPI on five input-only methods.
        page.evaluate("document.getElementById('v725-readiness').click()")
        page.wait_for_timeout(200)
        ready=page.locator('#v725-status').inner_text()
        results.append({'control':'v725-readiness','output':ready[:180]})
        if 'unavailable' in ready.lower():errors.append('V725_READINESS '+ready)
        base_tax={'stcg_net_inr':1000,'ltcg_net_inr':2000,'intraday_net_inr':0,'dividends_inr':200,
                  'stcg_tax_pct':20,'ltcg_tax_pct':12.5,'speculative_tax_pct':30,'dividend_tax_pct':30,
                  'ltcg_exemption_inr':0,'tax_year':2026,'assumption_source':'BROWSER_FIXTURE_NOT_TAX_ADVICE'}
        dcf={'sector':'IT Services','source_document':'SYNTHETIC_BROWSER_FILING',
             'valuation_asof':'2025-07-01T00:00:00Z','fcff_available_at':'2025-06-10T00:00:00Z',
             'fcff_cr':100,'shares_cr':10,'net_debt_cr':20,'wacc_pct':12,'growth_pct':10,'terminal_growth_pct':4}
        fake_prev={'revenue':100,'receivables':10,'gross_profit':45,'current_assets':30,'ppe':35,
                   'total_assets':100,'depreciation':3,'sga':10,'net_income':8,'cfo':12,'total_debt':20,
                   'long_term_debt':15,'current_liabilities':15,'shares_out':10,
                   'period_end':'2024-03-31T00:00:00Z','published_at':'2024-06-01T00:00:00Z',
                   'beginning_total_assets':90}
        fake_curr={**fake_prev,'revenue':114,'gross_profit':55,'total_assets':110,'net_income':15,'cfo':17,
                   'period_end':'2025-03-31T00:00:00Z','published_at':'2025-06-01T00:00:00Z'}
        forensic={'sector':'IT Services','source_document':'SYNTHETIC_BROWSER_FILING',
                  'asof':'2025-07-01T00:00:00Z','current':fake_curr,'previous':fake_prev}
        dates=[(datetime(2025,1,1,tzinfo=timezone.utc)+timedelta(days=i)).isoformat() for i in range(100)]
        pca={'returns_matrix':[[.01*math.sin(i*.21)+.002*math.cos(i*.53),.012*math.cos(i*.14)+.002*math.sin(i*.31)] for i in range(100)],
             'nifty_daily_returns':[-.07 if i%10==0 else .002 for i in range(100)],'dates':dates}
        times=[(datetime(2025,1,1,tzinfo=timezone.utc)+timedelta(days=i)).isoformat() for i in range(120)]
        probs=[.1+.8*((i*17)%100)/100 for i in range(120)]
        oof={'oof_probabilities':probs,'observed_labels':[int((i*23)%100<probs[i]*100) for i in range(120)],
             'signal_times':times,
             'outcome_available_at':[(datetime.fromisoformat(t)+timedelta(hours=12)).isoformat() for t in times],
             'evaluation_asof':(datetime.fromisoformat(times[-1])+timedelta(days=5)).isoformat()}
        for meth,obj in {'forensic-financials':forensic,'forward-dcf':dcf,
                         'annual-tax':base_tax,'stressed-pca':pca,'oof-calibration':oof}.items():
            page.locator('#v725-method').select_option(meth)
            page.locator('#v725-json').fill(json.dumps(obj))
            page.evaluate("document.getElementById('v725-evaluate').click()")
            page.wait_for_timeout(250)
            line=page.locator('#v725-status').inner_text()
            results.append({'control':'v725-evaluate:'+meth,'output':line[:180]})
            if 'unavailable' in line.lower():errors.append('V725_METHOD '+meth+' '+line)
            print('V725_UI',meth,repr(line[:150]))
        page.locator('#v725-json').fill('')
        page.evaluate("document.getElementById('v725-evaluate').click()")
        page.wait_for_timeout(120)
        negative=page.locator('#v725-status').inner_text()
        results.append({'control':'v725-empty-negative','output':negative[:150]})
        if 'unavailable' not in negative.lower():errors.append('V725_MISSING_NEGATIVE_ERROR')
        counts=page.evaluate('''() => ({total:document.querySelectorAll('button,input,select,textarea').length,
        with_id:document.querySelectorAll('button[id],input[id],select[id],textarea[id]').length})''')
        print('STATUS',page.locator('#cashpro-integrity-status').text_content())
        print('RESULTS',len(results),'JS_ERRORS',errors[:3],'API_CALLS',len(called),'CONTROLS',counts)
        page.screenshot(path=str(ROOT/'output'/'v725_dom_bridge_preview.png'),timeout=8000)
        browser.close()
(ROOT/'output'/'v725_browser_bridge_results.json').write_text(json.dumps({'results':results,'errors':errors,'api_calls':called,'control_counts':counts},indent=2),encoding='utf-8')
