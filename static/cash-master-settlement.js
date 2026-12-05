/* Audited cash-only master identity & T+1 planning. Never adds a quote or executes. */
(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const request = (path, opt={}) => {
    if (typeof window.ap64AuthorizedFetch !== 'function') throw Error('Operator access not available');
    return window.ap64AuthorizedFetch('/api/'+path, {cache:'no-store',...opt});
  };
  const error = async r => { let j={};try{j=await r.json()}catch(_){}if(!r.ok) throw Error(j.detail || `HTTP ${r.status}`);return j; };
  async function master() {
    const msg=$('cashmaster-status');if(msg)msg.textContent='Loading imported broker-token candidate coverage…';
    try {
      const d=await request('equity/master/coverage').then(error);
      if(msg)msg.textContent = d.status==='NO_MASTER_IMPORTED' ? 'No master imported; current paper token scope remains unchanged.' :
        `${d.candidates} NSE EQ token candidates · ${d.reference_matches} matched to bundled EQ symbol+ISIN · declared ${d.declared_asof} · ${d.age_days} days old · ${d.conflicts} conflicting tokens. NO LIVE TRADING / PAPER ACTIVATION.`;
      if($('cashmaster-rows'))$('cashmaster-rows').innerHTML=(d.rows||[]).map(r=>`<tr><td>${esc(r.symbol)}</td><td>${esc(r.isin||'UNVERIFIED')}</td><td>${esc(r.broker_token)}</td><td>${esc(r.match_status)}</td></tr>`).join('') || '<tr><td colspan="4">No candidate instruments.</td></tr>';
    } catch(e) {if(msg)msg.textContent='Coverage unavailable: '+e.message;}
  }
  async function upload(ev) {
    ev.preventDefault();const msg=$('cashmaster-status');const file=$('cashmaster-file')?.files?.[0];const day=$('cashmaster-asof')?.value;
    if(!file||!day){if(msg)msg.textContent='Choose a source JSON and declared source date.';return;}
    if(file.size>32000000){if(msg)msg.textContent='Master larger than 32MB; refused.';return;}
    const btn=$('cashmaster-form')?.querySelector('[type=submit]');if(btn)btn.disabled=true;
    try {
      const body=new FormData();body.append('file',file);
      const d=await request('equity/master/import?declared_asof='+encodeURIComponent(day),{method:'POST',body}).then(error);
      if(msg)msg.textContent=`Imported ${d.candidates} candidates; ${d.reference_matches} reference EQ matches; ${d.conflicts||0} symbol-token conflicts. Tokens remain NON-EXECUTABLE.`;
      await master();
    }catch(e){if(msg)msg.textContent='Master rejected: '+e.message;}
    finally{if(btn)btn.disabled=false;}
  }
  async function settlement(){
    const msg=$('cashsettle-status');if(msg)msg.textContent='Loading provisional NSE cash delivery ledger…';
    try {
      const d=await request('cash/settlement-preview?limit=100').then(error);
      if(msg)msg.textContent=`${d.count} delivery movements in preview · ${d.warning}`;
      if($('cashsettle-rows'))$('cashsettle-rows').innerHTML=(d.rows||[]).map(r=>`<tr><td>${esc(r.symbol)}</td><td>${esc(r.side)}</td><td>${esc(r.trade_date_ist)}</td><td>${esc(r.projected_settlement_date_ist||'UNKNOWN')}</td><td>${esc(r.cash_delta_inr)}</td><td>${esc(r.status)}</td></tr>`).join('') || '<tr><td colspan="6">No cash delivery fills in ledger.</td></tr>';
    }catch(e){if(msg)msg.textContent='Settlement projection unavailable: '+e.message;}
  }
  async function intraday() {
    const msg=$('cashintraday-status');if(msg)msg.textContent='Checking account risk...';
    try {
      const d=await request('cash/intraday-closeout').then(error);
      if(msg)msg.textContent=`${d.phase} · ${d.intraday_open_positions} open MIS positions · ${d.intraday_pending_orders} pending · ${d.requires_operator_closeout ? 'OPERATOR CLOSEOUT REQUIRED' : 'No due closeout alert'} · No forced fills.`;
      if($('cashintraday-rows'))$('cashintraday-rows').innerHTML=(d.positions||[]).map(r=>`<tr><td>${esc(r.symbol)}</td><td>${esc(r.qty)}</td><td>${esc(r.producttype)}</td><td>${esc(r.stoploss)}</td><td>${esc(r.target)}</td><td>${esc(r.updated)}</td></tr>`).join('') || '<tr><td colspan="6">No open intraday paper positions.</td></tr>';
    } catch(e) {if(msg)msg.textContent='Intraday risk could not be verified: '+e.message;}
  }
  function init(){
    if($('cashmaster-asof'))$('cashmaster-asof').value=new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Kolkata',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date());
    $('cashmaster-form')?.addEventListener('submit',upload);
    $('cashmaster-refresh')?.addEventListener('click',master);
    $('cashsettle-refresh')?.addEventListener('click',settlement);
    $('cashintraday-refresh')?.addEventListener('click',intraday);
    if($('cashmaster-panel'))master();
  }
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',init,{once:true});else init();
})();
