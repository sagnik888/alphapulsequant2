/* AlphaPulse Quant v6.8: cash-only evidence, FIFO paper P&L & assumption scenarios.
 * Uses the existing server ledger, token-authenticated API and canonical Pro Terminal.
 * NEVER sends a real broker order, browser quote or unverified price to the OMS.
 */
(() => {
  'use strict';
  const el=id=>document.getElementById(id);
  const e=x=>String(x===null||x===undefined?'':x).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const n=(x,d=2)=>x===null||x===undefined||!Number.isFinite(Number(x))?'—':Number(x).toLocaleString('en-IN',{maximumFractionDigits:d,minimumFractionDigits:d});
  const money=x=>x===null||x===undefined?'—':'₹'+n(x);
  const val=id=>el(id)?.value?.trim()||'';
  const output=(id,s)=>{if(el(id))el(id).textContent=s};
  async function request(endpoint,options={}){
    if(typeof window.ap64AuthorizedFetch!=='function')throw Error('Operator access interface unavailable');
    const r=await window.ap64AuthorizedFetch('/api/'+endpoint,{cache:'no-store',...options});
    let data={};try{data=await r.json()}catch(_){}
    if(!r.ok)throw Error(typeof data.detail==='string'?data.detail:'API HTTP '+r.status);
    return data;
  }
  function safeRun(fn,id){return async()=>{try{await fn()}catch(ex){output(id,'Cannot complete request: '+ex.message)}}}
  async function performance(){
    output('cashlab-perf-status','Loading immutable cash movements and full NAV snapshots…');
    const d=await request('cash/performance?limit=160');
    const cards=[['Closed-trade net P&L',money(d.realized_closed_trades_inr)],['Open-lot buy fees',money(d.open_entry_fees_deferred_inr)],
      ['Closed trades',n(d.closed_trades,0)],['Winning closes',n(d.winners,0)],['Losing closes',n(d.losers,0)],
      ['Observed win rate',d.win_rate_pct===null?'—':n(d.win_rate_pct)+'%'],
      ['Observed maximum DD',d.observed_max_drawdown_pct===null?'—':n(d.observed_max_drawdown_pct)+'%'],
      ['NAV marks',n(d.nav_marks_count,0)]];
    if(el('cashlab-performance-kpis'))el('cashlab-performance-kpis').innerHTML=cards.map(([key,v])=>`<div class="cashpro-kpi"><small>${e(key)}</small><b>${e(v)}</b></div>`).join('');
    const trades=el('cashlab-closed-trades');
    if(trades)trades.innerHTML=(d.recent_closed_trades||[]).map(x=>`<tr><td>${e(x.sold_at_utc)}</td><td>${e(x.symbol)}</td><td>${e(x.qty)}</td><td>${e(n(x.avg_cost_inr))}</td><td>${e(n(x.exit_price_inr))}</td><td>${e(money(x.gross_pnl_inr))}</td><td>${e(money(x.buy_fees_allocated_inr+x.sell_fees_inr))}</td><td>${e(money(x.net_pnl_inr))}</td><td>${e(n(x.return_pct))}</td></tr>`).join('')||'<tr><td colspan="9" class="ap64-empty">No closed simulated cash trades.</td></tr>';
    const nav=el('cashlab-nav-marks');
    if(nav)nav.innerHTML=(d.nav_marks||[]).slice().reverse().map(x=>`<tr><td>${e(x.captured_at_utc)}</td><td>${e(money(x.equity_inr))}</td><td>${e(money(x.cash_balance_inr))}</td><td>${e(money(x.market_value_inr))}</td><td>${e(x.position_count)}</td><td>${e(n(x.drawdown_pct))}</td></tr>`).join('')||'<tr><td colspan="6" class="ap64-empty">No full-source authenticated portfolio marks. Capture requires current quotes.</td></tr>';
    output('cashlab-perf-status',`${d.closed_trades} closed paper sells · ${d.nav_marks_count} stored full-source NAV marks · ${d.data_errors?.length||0} lot issues · No real fills, market depth, partial fills or forward track record.`);
  }
  async function capture(){
    output('cashlab-perf-status','Requesting full-source portfolio mark…');
    const d=await request('cash/nav/capture',{method:'POST'});
    output('cashlab-perf-status',`Captured ${d.captured_at_utc}, verified price coverage for ${d.positions} positions; paper NAV ${money(d.equity_inr)} (simulated fills and estimated costs).`);
    await performance();
  }
  async function importFacts(){
    const f=el('cashlab-upload-file')?.files?.[0];if(!f)throw Error('Choose a source-dated CSV file.');
    const form=new FormData();form.append('file',f,f.name);
    const d=await request('equity/filings/import',{method:'POST',body:form});
    output('cashlab-upload-status',`${d.new_immutable_versions} new immutable financial versions stored from ${d.received} operator-declared records; timestamps not exchange certified.`);
  }
  function istLocalNow(){
    // Native datetime-local control carries no timezone, so explicitly treat it as IST.
    const fields=new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Kolkata',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hourCycle:'h23'}).format(new Date());
    return fields.replace(' ','T');
  }
  function asofUtc(){
    const source=val('cashlab-asof')||istLocalNow();
    const parsed=new Date(source+':00+05:30');
    if(!Number.isFinite(parsed.valueOf()))throw Error('Valid IST as-of time required');
    return parsed.toISOString();
  }
  async function forensic(){
    const symbol=val('cashlab-symbol').toUpperCase();if(!/^[A-Z0-9&._-]{1,32}$/.test(symbol))throw Error('Valid cash equity symbol required');
    const d=await request(`equity/forensic/${encodeURIComponent(symbol)}?asof_utc=${encodeURIComponent(asofUtc())}&basis=${encodeURIComponent(val('cashlab-basis'))}`);
    const a=[`${d.symbol} · ${d.status} · FY ${d.latest_fiscal_year??'—'}`,`Data class: ${d.research_certification}`,
      `Sector: ${d.sector_group||'No supplied sector'} | Statement basis: ${d.statement_basis}`,
      `Source: ${d.latest_source_url||'Unavailable'}`,`Piotroski: ${d.piotroski?.score??'INCOMPLETE'}/9`,
      `Beneish: ${d.beneish?.m_score??'INCOMPLETE'} (NOT a fraud verdict)`,
      `CFO / net income: ${d.cash_conversion===null?'—':n(d.cash_conversion,3)}`,
      `Financial caveats: ${(d.forensic_warnings||[]).join(', ')||'No verified flags'}`,
      `Missing Piotroski inputs: ${(d.piotroski?.missing||[]).join(', ')||'—'}`,
      `Missing Beneish inputs: ${(d.beneish?.missing||[]).join(', ')||'—'}`,
      `Revision conflicts: ${(d.conflicts||[]).length}`,`Research-only. User-declared filing values; verify official exchange PDFs.`];
    output('cashlab-forensic-report',a.join('\n'));
  }
  async function multi(){
    const q=new URLSearchParams({years:val('cashlab-mb-years'),eps_growth_pct:val('cashlab-mb-growth'),
      entry_pe:val('cashlab-mb-entry'),exit_pe:val('cashlab-mb-exit'),annual_dilution_pct:val('cashlab-mb-dilution')});
    const d=await request('equity/scenario/multibagger?'+q);
    output('cashlab-mb-output',`Arithmetic scenario only · ${d.years} years\nEarnings growth factor ${n(d.earnings_factor,4)} × valuation multiple factor ${n(d.valuation_multiple_factor,4)} × share dilution factor ${n(d.share_dilution_factor,4)}\nTerminal price multiple ${n(d.terminal_price_multiple,4)}x · illustrative total ${n(d.illustrative_total_multiple,4)}x · annualized ${n(d.annualized_total_return_pct,2)}%\n2x/3x/5x threshold: ${[d.reaches_2x,d.reaches_3x,d.reaches_5x].map((b,i)=>[2,3,5][i]+'x '+(b?'YES':'NO')).join(' | ')}\nProbability: NOT CALIBRATED. No future-market forecast.`);
  }
  async function dcf(){
    const mapping={base_fcf_cr:'cashlab-dcf-fcf',net_debt_cr:'cashlab-dcf-debt',shares_cr:'cashlab-dcf-shares',discount_pct:'cashlab-dcf-discount',growth_pct:'cashlab-dcf-growth',terminal_growth_pct:'cashlab-dcf-terminal'};
    const q=new URLSearchParams();for(const [key,id] of Object.entries(mapping)){if(val(id)==='')throw Error('DCF field required: '+key);q.set(key,val(id))}
    const d=await request('equity/scenario/dcf?'+q);
    output('cashlab-dcf-output',`Hypothetical FCF-based DCF from YOUR supplied inputs\nIllustrative equity value: ${money(d.illustrative_equity_value_cr)} crore\nPer-share estimate: ${money(d.illustrative_value_per_share_inr)}\nPV projected FCF: ₹${n(d.pv_explicit_fcf_cr)}cr · PV terminal: ₹${n(d.pv_terminal_cr)}cr · Terminal contribution ${n(d.terminal_value_share_pct)}%\nProbability: NOT CALIBRATED · Not a current live-market price, buy recommendation or earnings forecast.`);
  }
  async function decisions(){
    const d=await request('equity/decisions?limit=70');
    const t=el('cashlab-decisions');
    if(t)t.innerHTML=(d.decisions||[]).map(x=>`<tr><td>${e(x.logged_utc)}</td><td>${e(x.symbol)}</td><td>${e(x.track)}</td><td>${e(x.decision)}</td><td>${e(x.side)}</td><td title="${e(x.source_ref)}">${e(x.source_ref.slice(0,45))}</td><td>${e(x.explanation)}</td></tr>`).join('')||'<tr><td colspan="7" class="ap64-empty">No research decisions recorded yet.</td></tr>';
    output('cashlab-decision-status',`Decision records: ${Object.entries(d.counts||{}).map(([k,v])=>k+': '+v).join(' · ')||'0'} · NO real orders placed · No observed outcome labels.`);
  }
  async function addDecision(){
    const today=new Date().toISOString();const id='CASH_'+Date.now().toString(36)+'_'+Math.random().toString(36).slice(2,10);
    const state=val('cashlab-decision-state');
    const explanation=val('cashlab-decision-explain');
    if(explanation.length<8)throw Error('Give a substantive, sourced explanation.');
    const body={decision_id:id,symbol:val('cashlab-decision-symbol'),track:val('cashlab-decision-track'),
      decision:state,side:val('cashlab-decision-side'),event_time_utc:today,source_ref:val('cashlab-decision-source'),
      explanation,feature_snapshot:{provenance:'MANUAL_OPERATOR_NOTE_ONLY',recorded_at_utc:today},
      abstention_reason:state==='ABSTAINED'?explanation:''};
    const d=await request('equity/decisions',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
    output('cashlab-decision-status',`Research decision ${d.decision_id} stored. No order was sent.`);
    await decisions();
  }
  function init(){
    if(el('cashlab-asof'))el('cashlab-asof').value=istLocalNow();
    for(const [id,fn,out] of [
      ['cashlab-refresh-performance',performance,'cashlab-perf-status'],['cashlab-capture-nav',capture,'cashlab-perf-status'],
      ['cashlab-upload',importFacts,'cashlab-upload-status'],['cashlab-forensic-run',forensic,'cashlab-forensic-report'],
      ['cashlab-mb-run',multi,'cashlab-mb-output'],['cashlab-dcf-run',dcf,'cashlab-dcf-output'],
      ['cashlab-decision-refresh',decisions,'cashlab-decision-status'],['cashlab-decision-add',addDecision,'cashlab-decision-status']]){
      el(id)?.addEventListener('click',safeRun(fn,out));
    }
  }
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',init,{once:true});else init();
})();
