/* Pure read-only snapshot rank of authorized, source-dated CSV metrics.
   No price or trade authority, no third-party credentials, no invented fundamentals. */
(() => {
  'use strict';
  const el=id=>document.getElementById(id);
  const esc=x=>String(x==null?'':x).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const fmt=(v,d=2)=>v==null || !Number.isFinite(Number(v))?'—':Number(v).toLocaleString('en-IN',{maximumFractionDigits:d});
  const setStatus=s=>{const n=el('cashsnapshot-status');if(n)n.textContent=s;};
  const optionalNumber=(id,key,p)=>{
    const raw=(el(id)?.value||'').trim();
    if(raw){const v=Number(raw);if(!Number.isFinite(v))throw Error('Invalid '+key);p.set(key,String(v));}
  };
  let running=false;
  async function run(){
    if(running)return;
    running=true;const button=el('cashsnapshot-run');if(button)button.disabled=true;
    setStatus('Researching imported snapshot values…');
    try {
      const asof=el('cashsnapshot-asof')?.value;
      if(!asof)throw Error('Choose the user-declared snapshot date.');
      const p=new URLSearchParams({asof,style:el('cashsnapshot-style')?.value||'quality',limit:'100'});
      optionalNumber('cashsnapshot-min-roce','min_roce',p);
      optionalNumber('cashsnapshot-max-debt','max_debt',p);
      optionalNumber('cashsnapshot-min-sales','min_sales_growth',p);
      optionalNumber('cashsnapshot-max-pe','max_pe',p);
      optionalNumber('cashsnapshot-min-mcap','min_mcap',p);
      const request=window.ap64AuthorizedFetch;
      if(typeof request!=='function')throw Error('Cash research API authorization has not initialized');
      const response=await request('/api/equity/screener/snapshot-rank?'+p.toString(),{cache:'no-store'});
      const data=await response.json();
      if(!response.ok)throw Error(typeof data.detail==='string'?data.detail:'HTTP '+response.status);
      const body=el('cashsnapshot-rows');
      if(body)body.innerHTML=(data.results||[]).map(row=>{
        const m=row.metrics||{};
        return `<tr><td><b>${esc(row.symbol)}</b></td><td>${fmt(row.heuristic_score_0_100,0)}</td>`+
        `<td>${esc(row.snapshot_date)}</td><td>${fmt(m.roce_pct)}</td><td>${fmt(m.sales_growth_3y_pct)}</td>`+
        `<td>${fmt(m.debt_equity)}</td><td>${fmt(m.pe)}</td><td>${fmt(m.market_cap_cr)}</td>`+
        `<td title="${esc((row.missing_metrics||[]).join(', '))}">${(row.missing_metrics||[]).length}</td></tr>`;
      }).join('') || '<tr><td colspan="9" class="ap64-empty">No eligible snapshots with these strict filters. Import a file or relax the thresholds.</td></tr>';
      setStatus(`${data.screened_candidates||0} qualified of ${data.snapshot_symbols_evaluated||0} imported symbols · ${data.excluded_symbols||0} excluded · ${(data.quarantined_conflicts||[]).length} source-date conflicts · displayed ${(data.results||[]).length} · NOT LIVE-TRADEABLE`);
      if(el('cashsnapshot-caveat'))el('cashsnapshot-caveat').textContent=data.warning||'Not point-in-time market data';
    }catch(e){setStatus('Snapshot screening unavailable: '+e.message);}
    finally{running=false;if(button)button.disabled=false;}
  }
  function init(){
    if(el('cashsnapshot-asof')) el('cashsnapshot-asof').value=new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Kolkata',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date());
    el('cashsnapshot-run')?.addEventListener('click',run);
    el('cashscreener-import-form')?.addEventListener('submit',()=>setStatus('Once the import completes, run Snapshot Shortlist to refresh scores.'));
  }
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',init,{once:true});else init();
})();
