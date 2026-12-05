/* AlphaPulse Quant 6.6.5: one native Pro Terminal. This module is a VIEW of existing
   FastAPI research/OMS endpoints, never a second scanner or market-data engine. */
(() => {
  'use strict';
  const byId = id => document.getElementById(id);
  const esc = value => String(value == null ? '—' : value).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const fmt = value => Number.isFinite(Number(value)) && value !== null && value !== '' ? Number(value).toLocaleString('en-IN', {maximumFractionDigits:2}) : '—';
  const rup = value => value == null || value === '' || !Number.isFinite(Number(value)) ? '—' : '₹'+fmt(value);
  let token = '';
  let currentView = 'overview';
  let inflight = new Map();
  let cachedOrders = [];
  const authHeaders = opts => {
    const headers = new Headers(opts?.headers || {});
    if (token) headers.set('X-AlphaPulse-Token', token);
    return headers;
  };
  window.ap64AuthFetch = (url, options={}) => fetch(url, {...options, headers:authHeaders(options), cache:options.cache || 'no-store'});
  // 6.6.5 — local operator authentication is explicit and verified server-side.
  // Never fetch, print, embed or return the locally generated secret from the API.
  let pendingAuthResolve = null;
  let pendingAuthPromise = null;
  function refreshOperatorStatus(message) {
    const hasToken=Boolean(token);
    txt('ap64-token-status', message || (hasToken ? 'Operator token saved in this tab (verify on next action).' : 'Operator access not set.'));
    txt('ap663-scan-auth', hasToken ? 'Access saved · server-verifiable' : 'Operator authorization required for scan');
  }
  async function probeOperator(candidate) {
    try {
      const res=await fetch('/api/operator/check', {
        method:'GET', cache:'no-store', headers:{'X-AlphaPulse-Token':candidate,'Accept':'application/json'}
      });
      if (res.status===401) return {ok:false,invalid:true,message:'Token rejected by this server. Check output/operator_token.txt or configured ALPHAPULSE_API_TOKEN.'};
      if (!res.ok) return {ok:false,invalid:false,message:`Server authorization check unavailable (HTTP ${res.status}).`};
      const body=await res.json();
      return body?.authorized===true ? {ok:true} : {ok:false,invalid:true,message:'Operator verification failed.'};
    } catch (_) { return {ok:false,invalid:false,message:'Server unreachable. Check start.bat and port 6080.'}; }
  }
  function clearSavedToken() {
    token='';
    try {sessionStorage.removeItem('ap64_operator_token');}catch(_){}
    refreshOperatorStatus();
  }
  async function commitOperatorToken(candidate, statusId='ap64-token-status') {
    const proposed=String(candidate||'').trim();
    if (!proposed) { txt(statusId,'Paste your local operator token first.'); return false; }
    txt(statusId,'Verifying token against local server…');
    const result=await probeOperator(proposed);
    if (!result.ok) { txt(statusId,result.message); return false; }
    token=proposed;
    try {sessionStorage.setItem('ap64_operator_token',proposed);}catch(_){}
    refreshOperatorStatus('Operator authorized by backend. Token retained only in this browser tab.');
    txt(statusId,'Operator authorized. You may run the server scan.');
    return true;
  }
  function finishAuthDialog(authorized) {
    const resolve=pendingAuthResolve;
    pendingAuthResolve=null;
    pendingAuthPromise=null;
    const dialog=byId('ap663-auth-dialog');
    if (dialog?.open) dialog.close();
    const input=byId('ap663-dialog-token');
    if (input) input.value='';
    if (resolve) resolve(Boolean(authorized));
  }
  function requestOperatorToken(action='run a protected operation') {
    if (pendingAuthPromise) return pendingAuthPromise;
    const dialog=byId('ap663-auth-dialog');
    if (!dialog || typeof dialog.showModal!=='function') {
      window.ap64SwitchTab?.('operations');
      byId('ap64-operator-token')?.focus();
      refreshOperatorStatus('Paste and verify the operator token before running a protected operation.');
      return Promise.resolve(false);
    }
    txt('ap663-dialog-action',`Authorize to ${action}. The server requires your local operator token.`);
    txt('ap663-dialog-status','Find it in output/operator_token.txt (or your configured ALPHAPULSE_API_TOKEN).');
    pendingAuthPromise=new Promise(resolve=>{ pendingAuthResolve=resolve; });
    dialog.showModal();
    byId('ap663-dialog-token')?.focus();
    return pendingAuthPromise;
  }
  window.ap64EnsureOperator=async function(action='run a protected operation') {
    if (token) {
      const result=await probeOperator(token);
      if (result.ok) { refreshOperatorStatus('Operator authorized by backend.'); return true; }
    }
    clearSavedToken();
    return requestOperatorToken(action);
  };
  // Reads may run in the background. Show the operator dialog only for writes.
  window.ap64AuthorizedFetch=async function(url, options={}, action='access a protected endpoint') {
    const method=String(options.method||'GET').toUpperCase();
    const mutation=['POST','PUT','PATCH','DELETE'].includes(method);
    if (mutation && !(await window.ap64EnsureOperator(action)))
      throw new Error('Operator authorization is required. No command was submitted.');
    let response=await window.ap64AuthFetch(url,options);
    if (response.status===401 && mutation) {
      clearSavedToken();
      if (!(await window.ap64EnsureOperator(action)))
        throw new Error('Operator authorization cancelled. No command was submitted.');
      response=await window.ap64AuthFetch(url,options);
    }
    return response;
  };
  // De-duplicate identical simultaneous GET requests, but never retain stale application data.
  async function api(url,options={}) {
    const isGet = !options.method || String(options.method).toUpperCase() === 'GET';
    const key = isGet ? url+'::'+(token?'authenticated':'public') : null;
    if (key && inflight.has(key)) return inflight.get(key);
    const promise = (async() => {
      const response=await window.ap64AuthFetch(url,{...options,headers:{'Accept':'application/json',...(options.headers||{})}});
      let data;
      try {data=await response.json();} catch {data={};}
      if (!response.ok) throw new Error((typeof data.detail==='string' ? data.detail : null) || `HTTP ${response.status}`);
      return data;
    })();
    if (key) inflight.set(key,promise);
    try { return await promise; } finally { if(key && inflight.get(key)===promise) inflight.delete(key); }
  }
  function txt(id,text){const element=byId(id);if(element)element.textContent=text;}
  let lastSignalScan = null;
  function sRows(data){
    const scan = data?.result ?? data;
    return scan?.snapshot?.length ? scan.snapshot : scan?.rows || [];
  }
  function datedResearchSignal(row, expectedDay){
    const date = String(row.asof || '').slice(0,10);
    if (!/^\d{4}-\d{2}-\d{2}$/.test(date) || (expectedDay && date !== expectedDay)) return null;
    const source = String(row.source || '').toLowerCase();
    if (!['yahoo','yahoo_batch','yahoo_v8','angelone','upstox'].includes(source) || !(row.price > 0)) return null;
    const usesServerSignal = Object.hasOwn(row, 'dated_signal');
    const side = usesServerSignal ? row.dated_signal?.side : row.research_action_verdict;
    if (side !== 'BUY' && side !== 'SELL') return null;
    const days = row.eventDays ?? row.event_days;
    const hasEvent = typeof days === 'number' && Number.isFinite(days) && days >= 0;
    const eventStatus = usesServerSignal ? row.dated_signal.event_status :
      hasEvent ? (days <= 14 ? 'WITHIN_BUFFER' : 'OUTSIDE_BUFFER') : 'UNVERIFIED';
    if (!usesServerSignal && side === 'BUY') {
      const {triggerPrice, stopLoss, target3R} = row;
      if (row.isTriggered !== true || !['A','B'].includes(row.grade) || !(0 < stopLoss && stopLoss < triggerPrice && triggerPrice < target3R) ||
          ['AVOID','NO DATA'].includes(row.cashAction ?? row.action) || eventStatus === 'WITHIN_BUFFER') return null;
    }
    return {side,date,source,eventStatus,label:side==='BUY'?'Dated BUY setup':'Dated SELL review'};
  }
  function rowHtml({row,signal}){
    const setup=row.setupCode ?? row.setup ?? '—';
    const score=row.convictionScore ?? row.score;
    const entry=signal.side==='BUY' ? (row.triggerPrice ?? row.trigger) : null;
    const stop=signal.side==='BUY' ? (row.stopLoss ?? row.stop) : null;
    const target=signal.side==='BUY' ? (row.target3R ?? row.target) : null;
    const note=signal.eventStatus==='UNVERIFIED' ? 'Earnings date unverified' :
      signal.eventStatus==='WITHIN_BUFFER' ? 'Event inside buffer' : 'Dated event outside buffer';
    const caption=signal.side==='BUY' ? note : 'Bearish review of held shares';
    return `<tr><td><b>${esc(row.symbol||row.key||'—')}</b></td><td>${esc(setup)}</td><td>${esc(row.grade||'—')}</td><td>${score==null?'—':esc(fmt(score))}</td><td>${esc(rup(entry))}</td><td>${esc(rup(stop))}</td><td>${esc(rup(target))}</td><td><span class="ap64-pill ${signal.side==='BUY'?'':'amber'}">${esc(signal.label)}</span><div class="ap64-muted">${esc(signal.date)} · ${esc(signal.source)} · ${esc(caption)}</div></td></tr>`;
  }
  function renderSignals(data){
    lastSignalScan=data;
    const scan=data?.result ?? data;
    const rows=sRows(data);
    const expectedDay=String(scan?.fresh_authenticated_price_coverage?.expected_daily_session ||
      scan?.coverage?.expected_bar_date || scan?.asof || '').slice(0,10);
    const signals=rows.flatMap(row=>{
      const signal=datedResearchSignal(row, expectedDay);
      return signal ? [{row,signal}] : [];
    });
    signals.sort((a,b)=>(Number(b.row.convictionScore ?? b.row.score)||0)-(Number(a.row.convictionScore ?? a.row.score)||0));
    const buys=signals.filter(x=>x.signal.side==='BUY');
    const sells=signals.filter(x=>x.signal.side==='SELL');
    const selected=byId('ap64-signal-side')?.value;
    const shown=selected==='BUY'?buys:selected==='SELL'?sells:signals;
    const overview=buys.length && sells.length ? [...buys.slice(0,6),...sells.slice(0,6)] : signals.slice(0,12);
    const empty=rows.length?'No dated signals match the current scan and filter.':'No completed backend scan. Run a scan from the Screener tab.';
    byId('ap64-overview-signals').innerHTML=overview.map(rowHtml).join('') || `<tr><td colspan="8" class="ap64-empty">${esc(empty)}</td></tr>`;
    byId('ap64-signals').innerHTML=shown.slice(0,250).map(rowHtml).join('') || `<tr><td colspan="8" class="ap64-empty">${esc(empty)}</td></tr>`;
    txt('ap64-signal-count',rows.length?`${buys.length} BUY setups · ${sells.length} SELL reviews`:'NO COMPLETED SCAN');
    const qualified=scan?.fresh_authenticated_price_coverage?.quote_qualified_symbols;
    txt('ap64-scans-asof',rows.length?`Dated research · ${expectedDay || 'session unavailable'} · ${rows.length} scan rows${Number.isInteger(qualified)?` · ${qualified} quote-qualified`:''}`:'No completed server-side scan loaded.');
  }
  async function loadSignals(){
    try {
      let data=await api('/api/result/scan');
      if (!sRows(data).length) data=await api('/api/result?auto_bootstrap=true');
      renderSignals(data);
    } catch(error){
      const empty = `<tr><td colspan="8" class="ap64-empty">Server scan unavailable: ${esc(error.message)}</td></tr>`;
      byId('ap64-overview-signals').innerHTML=empty;
      byId('ap64-signals').innerHTML=empty;
      txt('ap64-signal-count','SERVER UNAVAILABLE');
    }
  }
  async function loadHealth(){
    try {
      const h=await api('/api/health');
      txt('ap64-universe',fmt(h.universe?.rows));
      txt('ap64-mapped',fmt(h.universe?.tradable));
      txt('ap64-unresolved',fmt(h.universe?.unresolved));
      const brokerConnected=Boolean(h.broker?.active || h.broker?.status==='CONNECTED');
      txt('ap64-broker',brokerConnected?'CONNECTED':'OFFLINE');
      txt('ap64-ops-broker',brokerConnected?'CONNECTED / EXECUTION LOCKED':'OFFLINE');
      txt('ap64-api-check',h.ok?'ONLINE':'NOT HEALTHY');
      txt('ap64-ops-api',h.ok?'ONLINE':'NOT HEALTHY');
      txt('ap64-market',h.market_open?'REGULAR SESSION':'CLOSED / UNKNOWN');
      txt('ap64-jobs',Object.keys(h.tasks||{}).length?Object.keys(h.tasks).join(', '):'IDLE');
      txt('ap64-runtime',h.version||'UNKNOWN');
      txt('ap64-diagnostics',JSON.stringify({version:h.version,clock_ist:h.clock_ist,execution:h.execution,broker:h.broker,market_open:h.market_open,provider_chain:h.active_provider_chain,universe:h.universe,rate_limiter:h.rate_limiter,active_tasks:h.tasks},null,2));
    } catch(error){
      txt('ap64-api-check','OFFLINE');txt('ap64-ops-api','OFFLINE');txt('ap64-broker','UNKNOWN');txt('ap64-ops-broker','UNKNOWN');
      txt('ap64-diagnostics',`Backend unavailable: ${error.message}`);
    }
  }
  async function loadSafety(){
    try {
      const state=await api('/api/safety');
      const engaged=Boolean(state.kill_switch?.active);
      txt('ap64-kill',engaged?'ENGAGED':'CLEAR');
      txt('ap64-kill-home',engaged?'ENGAGED':'CLEAR');
      txt('ap64-live-lock',state.live_order_execution_enabled?'POLICY ERROR':'LIVE LOCKED');
      if(state.live_order_execution_enabled) byId('ap64-live-lock').classList.add('ap64-critical');
    } catch(error){txt('ap64-kill',`UNAVAILABLE: ${error.message}`);txt('ap64-kill-home','UNAVAILABLE');}
  }
  async function loadOrders(){
    const table=byId('ap64-orders');
    if (!token) {table.innerHTML='<tr><td colspan="8" class="ap64-empty">Enter operator token in Operations &amp; Access to view paper orders.</td></tr>';return;}
    try{
      const d=await api('/api/oms/orders?limit=100');
      const rows=(Array.isArray(d.orders)?d.orders:[]).filter(row=>row.mode==='PAPER');
      cachedOrders=rows;
      table.innerHTML=rows.map(row=>{
        const id=String(row.broker_order_id||row.client_order_id||'');
        return `<tr><td title="${esc(id)}">${esc(id.slice(0,22))}</td><td><b>${esc(row.symbol||row.tradingsymbol)}</b></td><td>${esc(row.side||row.transactiontype)}</td><td>${esc(row.qty??row.quantity)}</td><td>${esc(rup(row.price))}</td><td>${esc(rup(row.stoploss))} / ${esc(rup(row.squareoff))}</td><td><span class="ap64-pill amber">${esc(row.status)}</span></td><td>${row.status==='PAPER_PENDING'?`<button type="button" class="ap64-cancel" data-ap661-amend="${esc(id)}">Amend</button> <button type="button" class="ap64-cancel" data-ap64-cancel="${esc(id)}">Cancel</button>`:'—'}</td></tr>`;
      }).join('') || '<tr><td colspan="8" class="ap64-empty">No paper intents queued.</td></tr>';
    }catch(error){table.innerHTML=`<tr><td colspan="7" class="ap64-empty">${esc(error.message)}</td></tr>`;}
  }
  async function queuePaper(e){
    e.preventDefault();
    const form=byId('ap64-paper-form');
    if(!form.reportValidity())return;
    if(!token){txt('ap64-paper-status','Operator access required. Open Operations & Access and paste the local token.');return;}
    const sym=byId('ap64-symbol').value.trim().toUpperCase();
    const side=byId('ap64-side').value;
    const qty=Number(byId('ap64-qty').value);
    const price=Number(byId('ap64-price').value);
    const stop=Number(byId('ap64-stop').value||0);
    const target=Number(byId('ap64-target').value||0);
    if(!/^[A-Z0-9&._-]{1,35}$/.test(sym)||!Number.isInteger(qty)||qty<1||!Number.isFinite(price)||price<=0||stop<0){txt('ap64-paper-status','Invalid symbol, quantity or price/stop.');return;}
    if(stop<=0 || !Number.isFinite(target) || target<0 || (target>0 && ((side==='BUY' && target<=price)||(side==='SELL' && target>=price))) || ((side==='BUY' && stop>=price)||(side==='SELL' && stop<=price))){txt('ap64-paper-status','Mandatory protective stop invalid for '+side);return;}
    const button=form.querySelector('button[type=submit]');button.disabled=true;
    try{
      const result=await api('/api/order/place',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({tradingsymbol:sym,exchange:'NSE',transactiontype:side,ordertype:'LIMIT',producttype:'INTRADAY',execution_mode:'PAPER',price,quantity:qty,stoploss:stop,squareoff:target,client_order_id:'AP65_'+crypto.randomUUID()})});
      txt('ap64-paper-status',`Queued ${result.data?.orderid||'paper intent'}: ${result.data?.status||'PAPER_PENDING'}. Projected gross ${fmt(result.rms?.projected_gross_pct)}%, heat ${fmt(result.rms?.projected_heat_pct)}%, estimated one-side fee ${rup(result.simulation?.estimated_one_side_fee_inr)} (not verified charges). Simulated fills require later authenticated ticks; NO broker execution.`);
      await loadOrders();
    }catch(error){txt('ap64-paper-status',`Paper intent REJECTED: ${error.message}`);}finally{button.disabled=false;}
  }
  async function cancelPaper(id){if(!token)return;try{const d=await api('/api/order/cancel',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({variety:'NORMAL',orderid:id})});txt('ap64-paper-status',`Intent ${id}: ${d.data?.status||'updated'}`);await loadOrders();}catch(error){txt('ap64-paper-status','Cancellation rejected: '+error.message)}}
  function previewPaper(){
    const qty=Number(byId('ap64-qty')?.value),price=Number(byId('ap64-price')?.value),stop=Number(byId('ap64-stop')?.value);
    const side=byId('ap64-side')?.value;
    if(!Number.isInteger(qty)||qty<=0||!Number.isFinite(price)||price<=0||!Number.isFinite(stop)||stop<=0){txt('ap661-preview','Enter a positive quantity, limit and absolute stop to preview.');return;}
    const valid=side==='BUY'?stop<price:stop>price;
    const exposure=qty*price,risk=qty*Math.abs(price-stop),fee=exposure*0.0012;
    txt('ap661-preview',valid?`Indicative notional ${rup(exposure)}, stop-distance risk ${rup(risk)}, one-side fee scenario ${rup(fee)} at assumed 0.12%. Backend RMS & actual fees may differ.`:'Stop must be below BUY or above SELL.');
  }
  function showAmend(id){
    const order=cachedOrders.find(r=>String(r.broker_order_id||r.client_order_id)===id);
    if(!order||order.status!=='PAPER_PENDING')return;
    byId('ap661-amend-id').value=id;
    byId('ap661-amend-symbol').value=order.symbol;
    byId('ap661-amend-token').value=order.token;
    byId('ap661-amend-qty').value=order.qty;
    byId('ap661-amend-price').value=order.price;
    byId('ap661-amend-stop').value=order.stoploss;
    byId('ap661-amend-target').value=order.squareoff||0;
    byId('ap661-amend-form').hidden=false;
    txt('ap661-amend-status','Only pending paper LIMIT intents can be amended. The backend rechecks risk and tick alignment.');
  }
  async function amendPaper(e){
    e.preventDefault();
    if(!token){txt('ap661-amend-status','Operator token required.');return;}
    const body={orderid:byId('ap661-amend-id').value,tradingsymbol:byId('ap661-amend-symbol').value,
      symboltoken:byId('ap661-amend-token').value,exchange:'NSE',ordertype:'LIMIT',
      quantity:Number(byId('ap661-amend-qty').value),price:Number(byId('ap661-amend-price').value),
      stoploss:Number(byId('ap661-amend-stop').value),squareoff:Number(byId('ap661-amend-target').value)};
    try{
      const d=await api('/api/order/modify',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
      txt('ap661-amend-status',`Amended pending paper intent. New modeled heat ${fmt(d.rms?.projected_heat_pct)}%. Still not executed.`);
      byId('ap661-amend-form').hidden=true;await loadOrders();
    }catch(e){txt('ap661-amend-status',`Amend rejected: ${e.message}`);}
  }
  async function setKill(active){if(!token){txt('ap64-kill-note','Operator token required.');return;}try{const d=await api('/api/killswitch',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({active,reason:'Operator action from unified Pro Terminal 6.6.5'})});txt('ap64-kill-note',d.active?'Paper intent queue disabled.':'Paper intent queue permitted; live trading STILL LOCKED.');await loadSafety();}catch(error){txt('ap64-kill-note',`Kill switch change REJECTED: ${error.message}`)}}
  function loadToken(){try{token=sessionStorage.getItem('ap64_operator_token')||'';}catch{token='';}refreshOperatorStatus();}
  async function saveToken(){
    const input=byId('ap64-operator-token');
    if(await commitOperatorToken(input.value,'ap64-token-status')){input.value='';await loadOrders();}
  }
  function clearToken(){clearSavedToken();byId('ap64-operator-token').value='';txt('ap64-token-status','Operator access cleared.');loadOrders();}

  function onTab(view){currentView=view;if(view==='overview')Promise.all([loadHealth(),loadSafety(),loadSignals()]);if(view==='signalsPaper')Promise.all([loadSignals(),loadOrders()]);if(view==='operations')Promise.all([loadHealth(),loadSafety()]);}
  window.AlphaPulseV64={onTab,datedResearchSignal,renderSignals};
  function initialize(){
    loadToken();
    byId('ap64-refresh').addEventListener('click',()=>Promise.all([loadHealth(),loadSafety(),loadSignals()]));
    byId('ap64-load-signals').addEventListener('click',loadSignals);
    byId('ap64-signal-side')?.addEventListener('change',()=>renderSignals(lastSignalScan));
    byId('ap64-reload-orders').addEventListener('click',loadOrders);
    byId('ap64-paper-form').addEventListener('submit',queuePaper);
    byId('ap661-amend-form')?.addEventListener('submit',amendPaper);
    byId('ap661-amend-cancel')?.addEventListener('click',()=>{byId('ap661-amend-form').hidden=true;});
    ['ap64-side','ap64-qty','ap64-price','ap64-stop','ap64-target'].forEach(id=>byId(id)?.addEventListener('input',previewPaper));
    previewPaper();
    byId('ap64-orders').addEventListener('click',e=>{const amend=e.target.closest('[data-ap661-amend]');if(amend)showAmend(amend.dataset.ap661Amend);const cancel=e.target.closest('[data-ap64-cancel]');if(cancel)cancelPaper(cancel.dataset.ap64Cancel);});
    byId('ap64-reload-ops').addEventListener('click',()=>Promise.all([loadHealth(),loadSafety()]));
    byId('ap64-save-token').addEventListener('click',saveToken);
    byId('ap64-clear-token').addEventListener('click',clearToken);
    byId('ap663-auth-form')?.addEventListener('submit',async event=>{
      event.preventDefault();
      const button=byId('ap663-auth-submit');
      if (button) button.disabled=true;
      try {
        const valid=await commitOperatorToken(byId('ap663-dialog-token')?.value,'ap663-dialog-status');
        if (valid) {finishAuthDialog(true);await loadOrders();}
      } finally { if(button)button.disabled=false; }
    });
    byId('ap663-auth-cancel')?.addEventListener('click',()=>finishAuthDialog(false));
    byId('ap663-auth-dialog')?.addEventListener('close',()=>{if(pendingAuthResolve)finishAuthDialog(false);});

    byId('ap64-kill-on').addEventListener('click',()=>setKill(true));
    byId('ap64-kill-off').addEventListener('click',()=>setKill(false));
    document.querySelectorAll('[data-ap64-go]').forEach(btn=>btn.addEventListener('click',()=>window.ap64SwitchTab(btn.dataset.ap64Go)));
    const valid=new Set(['overview','screener','tvchart','signalsPaper','backtest','research','flows','obos','api','risk','operations']);
    const hash=(new URLSearchParams(location.search)).get('view')||'overview';
    window.ap64SwitchTab(valid.has(hash)?hash:'overview');
    // No new OHLCV polling, API scanner, or timer for each tab: one read-only health pulse when visible.
    setInterval(()=>{if(!document.hidden && (currentView==='overview'||currentView==='operations'))Promise.all([loadHealth(),loadSafety()]);},45000);
  }
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',initialize,{once:true});else initialize();
})();
