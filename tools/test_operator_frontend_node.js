// Optional offline frontend-authorization simulation, requires Node.js 18+.
const fs=require('fs');
const vm=require('vm');
const path=require('path');
const root=path.resolve(__dirname,'..');
const src=fs.readFileSync(path.join(root,'static/pro-unified.js'),'utf8');
const state=new Map();
const storage={getItem:k=>state.get(k)||null,setItem:(k,v)=>state.set(k,v),removeItem:k=>state.delete(k)};
const nodes=new Map();
function node(id){if(!nodes.has(id))nodes.set(id,{id,value:'',textContent:'',innerHTML:'',open:false,disabled:false,hidden:false,listeners:{},dataset:{},classList:{add(){},remove(){}},focus(){},addEventListener(ev,f){this.listeners[ev]=f},showModal(){this.open=true},close(){this.open=false;if(this.listeners.close)this.listeners.close()},querySelector(){return node('button')},getAttribute(){return null}});return nodes.get(id)}
let start;
let probes=[],commands=[];
async function mockFetch(url,opts={}) {
 const headers=new Headers(opts.headers||{});
 if(url==='/api/operator/check'){
  const token=headers.get('X-AlphaPulse-Token');probes.push(token);
  return new Response(JSON.stringify(token==='test-secret' ? {authorized:true}:{detail:'Operator token required'}),{status:token==='test-secret'?200:401,headers:{'Content-Type':'application/json'}});
 }
 if(url==='/api/run/scan'){
  commands.push({auth:headers.get('X-AlphaPulse-Token'),method:opts.method});
  return new Response(JSON.stringify({ok:true}),{status:202,headers:{'Content-Type':'application/json'}})
 }
 return new Response(JSON.stringify({orders:[],ok:true}),{status:200,headers:{'Content-Type':'application/json'}});
}
const window={ap64SwitchTab(){},location:{}};
const document={readyState:'loading',getElementById:node,addEventListener:(evt,f)=>{if(evt==='DOMContentLoaded')start=f},querySelectorAll:()=>[],hidden:false};
const sandbox={window,document,sessionStorage:storage,Headers,Response,fetch:mockFetch,setInterval:()=>{},URLSearchParams,location:{search:""},console,crypto:globalThis.crypto};
vm.runInNewContext(src,sandbox,{timeout:5000});
start();
(async()=>{
 const pending=window.ap64EnsureOperator('run Server Scan');
 if(!node('ap663-auth-dialog').open || commands.length)throw Error('Missing token did not block the scan and display auth');
 node('ap663-dialog-token').value='invalid-secret';
 await node('ap663-auth-form').listeners.submit({preventDefault(){}});
 if(!node('ap663-auth-dialog').open || commands.length)throw Error('Invalid token incorrectly authorized');
 node('ap663-dialog-token').value='test-secret';
 await node('ap663-auth-form').listeners.submit({preventDefault(){}});
 const ok=await pending;
 if(!ok || node('ap663-auth-dialog').open || storage.getItem('ap64_operator_token')!=='test-secret')throw Error('Token submit did not establish session');
 const result=await window.ap64AuthorizedFetch('/api/run/scan',{method:'POST'},'run Server Scan');
 if(result.status!==202 || commands.length!==1 || commands[0].auth!=='test-secret')throw Error('Authenticated command missing token');
 node('ap64-clear-token').listeners.click();
 const cancelled=window.ap64EnsureOperator('run Server Scan');
 if(!node('ap663-auth-dialog').open)throw Error('Login not prompted after clearing');
 node('ap663-auth-cancel').listeners.click();
 if(await cancelled)throw Error('Cancelled dialog authorized operation');
 if(commands.length!==1)throw Error('Unexpected command after cancellation');
 console.log('NODE_UI_PASS no-token dialog, wrong-token rejection, verified session, authenticated POST, clear and cancel');

 const html = fs.readFileSync(path.join(root, 'webapp/index.html'), 'utf8');
 const handlers = {
   document, window, STATE: {stocks: [{symbol: 'TEST', eventDays: 5, price: 100}]},
   apiEndpoint: name => '/api/' + name,
   showToast() {}, scoreAndPlanStock() {}, updateKpiCounts() {}, applyFiltersAndRender() {},
   selectStockForInspector() {}, renderScreenerTable() {}
 };
 const verdictCode = html.slice(html.indexOf('function computeJsActionVerdict('), html.indexOf('function assignHorizonTracks('));
 const eventsCode = html.slice(html.indexOf('async function parseAndApplyEventsCsv('), html.indexOf('// 2026 Indian Equity Cash Statutory Cost'));
 const signalCode = html.slice(html.indexOf('function datedResearchSignal('), html.indexOf('function renderScreenerTable('));
 vm.runInNewContext(verdictCode + eventsCode + signalCode, handlers);
 const setup = {price: 100, isTriggered: true, setupCode: 'BREAKOUT', grade: 'A', rr: 2, paperTradeReady: true};
 const guarded = handlers.computeJsActionVerdict({...setup, actionVerdict: 'RESEARCH_ONLY'});
 if (guarded.actionVerdict !== 'RESEARCH_ONLY' || guarded.paperTradeReady) throw Error('Research verdict was promoted');
 const verified = {...setup, current_scan_claim_eligible: true, current_scan_claim_expires_at: new Date(Date.now() + 10000).toISOString()};
 if (handlers.computeJsActionVerdict(verified).actionVerdict !== 'BUY') throw Error('Verified signal was suppressed');
 verified.current_scan_claim_expires_at = new Date(Date.now() - 1000).toISOString();
 if (handlers.computeJsActionVerdict(verified).actionVerdict !== 'RESEARCH_ONLY') throw Error('Expired signal remained current');
 const dated = {...guarded, asof: '2026-11-27T00:00:00', research_action_verdict: 'BUY',
                source: 'yahoo', action: 'WAIT / WATCH', cashActionReason: 'Event data missing',
                triggerPrice: 101, stopLoss: 97, target3R: 109, symbol:'BUYROW'};
 if (handlers.datedResearchSignal(dated)?.label !== 'Dated BUY setup') throw Error('Dated BUY setup is hidden');
 if (handlers.datedResearchSignal({...dated, research_action_verdict: 'SELL'})?.label !== 'Dated SELL review') throw Error('Dated SELL review is hidden');
 if (handlers.datedResearchSignal({...dated, asof: ''})) throw Error('Undated signal was presented as dated');
 if (handlers.cashActionForStock(dated).reason !== 'Event data missing') throw Error('Specific portfolio blocker was hidden');
 const sell = {...dated, symbol:'SELLROW', dated_signal:{side:'SELL',event_status:'UNVERIFIED'}};
 const stale = {...dated, symbol:'STALE', asof:'2026-11-26'};
 const veto = {...dated, symbol:'VETO', dated_signal:null};
 const snapshot = [...Array(270).fill({...dated, research_action_verdict:'WATCH'}), dated, sell, stale, veto];
 window.AlphaPulseV64.renderSignals({asof:'2026-11-27', snapshot});
 const table = node('ap64-signals').innerHTML;
 if (!table.includes('BUYROW') || !table.includes('SELLROW') || !table.includes('Earnings date unverified') ||
     table.includes('STALE') || table.includes('VETO')) throw Error('Dated setups lost or ineligible rows surfaced');
 node('ap64-signal-side').value = 'SELL';
 node('ap64-signal-side').listeners.change();
 if (!node('ap64-signals').innerHTML.includes('SELLROW') || node('ap64-signals').innerHTML.includes('BUYROW'))
   throw Error('SELL filter failed');
 window.ap64AuthFetch = async () => new Response('', {status:401});
 const holdingsRead = handlers.refreshPaperHoldingsForTable();
 await new Promise(resolve=>setImmediate(resolve));
 if (node('ap663-auth-dialog').open) throw Error('Background read interrupted the public research view');
 await holdingsRead;
 if (handlers.STATE.paperHoldingsStatus !== 'UNVERIFIED') throw Error('Unauthorized holdings were treated as verified');

 node('txtEventsCsvInput').value = 'symbol,date,type\nTEST,2099-01-01,estimated_results';
 window.ap64AuthorizedFetch = async () => new Response(JSON.stringify({ok: true, kind: 'events', records: []}));
 await handlers.parseAndApplyEventsCsv();
 if (handlers.STATE.stocks[0].eventDays !== null) throw Error('Client applied an event excluded by the server');
 const startupRequests = [];
 const hybrid = fs.readFileSync(path.join(root, 'static/hybrid-ui.js'), 'utf8');
 vm.runInNewContext(hybrid, {
   window:{ap64AuthFetch(){},async ap64AuthorizedFetch(url,options){
     startupRequests.push({url,method:options.method || 'GET'});
     return new Response('{}');
   }},
   document:{...document,readyState:'complete'}, location:{search:''}, sessionStorage:storage,
   URLSearchParams,setTimeout:callback=>callback()
 });
 if (!startupRequests.length || startupRequests.some(request=>request.method !== 'GET'))
   throw Error('A research page load submitted a lab calculation');
 console.log('NODE_UI_PASS research signals beyond the display cap, side filter, passive auth, expiry and earnings import');
})().catch(e=>{console.error(e);process.exitCode=1});
