/* AlphaPulse Quant cash issuer identity/readiness explorer.
   Facts from reference files only: do not promote a snapshot identity to live availability. */
(() => {
  'use strict';
  const el=(id)=>document.getElementById(id);
  const esc=(v)=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  let page=1, loaded=false, timer=null;
  async function load(){
    const state=el('cashuniv-message');
    if(state)state.textContent='Checking the historical reference list against the bundled NSE snapshot…';
    const qs=new URLSearchParams({search:el('cashuniv-search')?.value||'',
      status:el('cashuniv-status')?.value||'',category:el('cashuniv-category')?.value||'',
      financial:el('cashuniv-financial')?.value||'all',page:String(page),page_size:'50'});
    try {
      const fn=window.ap64AuthorizedFetch||fetch;
      const resp=await fn('/api/equity/universe/readiness?'+qs.toString(),{cache:'no-store'});
      if(!resp.ok)throw Error('HTTP '+resp.status);
      const data=await resp.json();
      if(!loaded){
        const select=el('cashuniv-category');
        if(select)for(const c of data.categories||[]){const opt=document.createElement('option');opt.value=c;opt.textContent=c;select.appendChild(opt)}
        loaded=true;
      }
      const counts=data.snapshot_counts||{};
      if(el('cashuniv-metrics'))el('cashuniv-metrics').innerHTML=[
        ['Reference companies',data.reference_total],['NSE EQ snapshot matches',counts.BUNDLED_NSE_EQ_MATCH||0],
        ['Non-EQ series', (counts.BUNDLED_NSE_OTHER_SERIES||0)+(counts.BUNDLED_ISIN_NON_EQ||0)],
        ['Symbol/ISIN review', (counts.ISIN_MATCH_SYMBOL_CHANGED||0)+(counts.SYMBOL_ISIN_CONFLICT||0)],
        ['No NSE snapshot match',counts.NO_BUNDLED_NSE_MATCH||0],
        ['Financial imports',data.research_financial_coverage],
        ['Screener export snapshots',data.screener_snapshot_coverage||0]].map(([k,v])=>`<div class="cashpro-kpi"><small>${esc(k)}</small><b>${esc(Number(v).toLocaleString('en-IN'))}</b></div>`).join('');
      if(el('cashuniv-rows'))el('cashuniv-rows').innerHTML=(data.rows||[]).map(r=>`<tr>
          <td>${esc(r.rank)}</td><td><b>${esc(r.name)}</b><div class="ap64-muted">${esc(r.category)}</div></td>
          <td>${esc(r.nse_symbol||'—')}<div class="ap64-muted">${esc(r.bse_symbol||'')}</div></td>
          <td class="mono">${esc(r.isin)}</td><td>${esc(r.snapshot_status.replaceAll('_',' '))}</td>
          <td>${esc(r.candidate_nse_symbol||'—')}</td>
          <td>${esc(r.annual_revisions)} annual · ${esc(r.filing_facts)} facts · ${esc(r.screener_snapshots)} snapshots</td>
          <td><button type="button" class="ap64-cta secondary" data-cashuniv-inspect="${esc(r.nse_symbol||r.symbol)}">Inspect</button></td>
        </tr>`).join('')||'<tr><td colspan="8" class="ap64-empty">No reference companies match these filters.</td></tr>';
      if(state)state.textContent=`${data.matched_filters} matching of ${data.reference_total} historical company rows · page ${data.page} / ${data.pages}. No current NSE/BSE eligibility, live feed, indicator warmup or paper readiness is implied.`;
      if(el('cashuniv-page'))el('cashuniv-page').textContent=`${page} / ${data.pages}`;
      if(el('cashuniv-prev'))el('cashuniv-prev').disabled=page<=1;
      if(el('cashuniv-next'))el('cashuniv-next').disabled=page>=data.pages;
    }catch(e){if(state)state.textContent='Readiness check unavailable: '+e.message+'; no verified market claims.'}
  }
  function init(){
    const refresh=()=>{page=1;load()};
    for(const id of ['cashuniv-status','cashuniv-financial','cashuniv-category'])el(id)?.addEventListener('change',refresh);
    el('cashuniv-search')?.addEventListener('input',()=>{clearTimeout(timer);timer=setTimeout(refresh,250)});
    el('cashuniv-refresh')?.addEventListener('click',refresh);
    el('cashuniv-prev')?.addEventListener('click',()=>{if(page>1){page--;load()}});
    el('cashuniv-next')?.addEventListener('click',()=>{page++;load()});
    el('cashuniv-rows')?.addEventListener('click',e=>{
      const b=e.target.closest('[data-cashuniv-inspect]');if(!b)return;
      const symbol=b.dataset.cashunivInspect;
      for(const id of ['cashlab-symbol','cashlab-decision-symbol'])if(el(id))el(id).value=symbol;
      const note=el('cashuniv-message');if(note)note.textContent=`${symbol}: filled research symbol. Import verified financial data before making an investment assessment.`;
    });
    load();
  }
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',init,{once:true});else init();
})();
