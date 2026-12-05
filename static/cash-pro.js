/* AlphaPulse Quant v6.7 Cash Equity Pro.
 * Read-only presentation over the SAME SQL paper OMS as all existing paper forms.
 * No browser-supplied quote/fill can touch the cashbook. All display values are
 * source-labelled, unverified quote rows remain NULL; no standalone account.
 */
(() => {
  'use strict';
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s === null || s === undefined ? '' : s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const num = (x, decimals = 2) => x === null || x === undefined || !Number.isFinite(Number(x)) ? '—' : Number(x).toLocaleString('en-IN',{minimumFractionDigits:decimals,maximumFractionDigits:decimals});
  const money = (x) => x === null || x === undefined ? '—' : '₹' + num(x);
  const ncell = (x) => esc(num(x));
  const api = (x) => '/api/' + x;
  let authorizedBefore = false;
  async function get(path) {
    const f = window.ap64AuthorizedFetch;
    if (typeof f !== 'function') throw Error('Operator authentication interface is still loading');
    const r = await f(api(path), {cache:'no-store'});
    let d = {};
    try { d = await r.json(); } catch (_) {}
    if (!r.ok) throw Error(d.detail || `Backend ${r.status}: ${path}`);
    authorizedBefore = true;
    return d;
  }
  const stat = (text) => { if ($('cashpro-status')) $('cashpro-status').textContent = text; };
  let busy = false;
  async function refresh() {
    if (busy) return;
    busy = true; stat('REFRESHING…');
    try {
      const [a, b, integrity] = await Promise.all([get('cash/overview'),get('cash/ledger?limit=70'),get('cash/integrity')]);
      const cards = [
        ['Paper capital',a.initial_capital_inr],
        ['Cash balance',a.cash_balance_inr],
        ['Available to buy',a.available_to_buy_inr],
        ['Portfolio equity',a.equity_inr],
        ['Total P&L',a.total_pnl_inr],
        ['Closed FIFO net P&L',a.realized_pnl_after_fees_inr],
        ['Fill-basis diagnostic (today)',a.today_realized_fill_pnl_inr],
        ['Closed trades today',a.today_closed_trade_pnl_inr],
        ['Today fees',a.today_fees_inr],
        ['Today turnover',a.today_traded_turnover_inr],
        ['Unrealized net FIFO P&L',a.unrealized_pnl_inr],
        ['BUY reservations',a.pending_buy_reserve_inr],
      ];
      const kpis = $('cashpro-kpis');
      if (kpis) kpis.innerHTML = cards.map(([label,value]) => `<div class="cashpro-kpi"><small>${esc(label)}</small><b class="${value !== null && value < 0 ? 'cashpro-loss': ['Total P&L','Unrealized net FIFO P&L','Closed FIFO net P&L'].includes(label) && value > 0 ? 'cashpro-gain' : ''}">${esc(money(value))}</b></div>`).join('');
      const positionBox = $('cashpro-positions');
      if (positionBox) positionBox.innerHTML = (a.positions || []).map(p => `<tr><td><b>${esc(p.symbol)}</b></td><td>${ncell(p.qty)}</td><td>${ncell(p.fifo_average_entry_inr)}</td><td>${esc(money(p.fifo_entry_fees_inr))}</td><td>${ncell(p.last_price)}</td><td>${esc(money(p.market_value_inr))}</td><td>${esc(money(p.unrealized_inr))}</td><td>${ncell(p.stoploss)}</td><td>${ncell(p.target)}</td><td>${esc(p.quote_asof_utc || 'NO FRESH QUOTE')}</td></tr>`).join('') || '<tr><td colspan="10" class="ap64-empty">No open simulated cash positions.</td></tr>';
      const ledgerBox = $('cashpro-ledger');
      if (ledgerBox) ledgerBox.innerHTML = (b.entries || []).map(e => `<tr><td>${esc(e.filled_at || '')}</td><td>${esc(e.symbol)}</td><td>${esc(e.side)}</td><td>${ncell(e.qty)}</td><td>${ncell(e.price)}</td><td>${esc(money(e.gross_inr))}</td><td title="${esc(e.fee_breakdown_json)}">${esc(money(e.fee_inr))}</td><td>${esc(money(e.cash_delta_inr))}</td><td>${esc(e.origin)}</td></tr>`).join('') || '<tr><td colspan="9" class="ap64-empty">No hypothetical fills recorded.</td></tr>';
      const holdings = (a.positions || []).length;
      const marks = holdings === 0 ? 'NO HOLDINGS TO MARK' : (a.all_positions_marked_with_fresh_ticks ? 'ALL POSITIONS MARKED' : 'UNMARKED OR FIFO INCONSISTENT — P&L NOT KNOWN');
      const feed = $('cashpro-feed-status');
      if (feed) feed.textContent = `Session: ${a.session_open ? 'OPEN' : 'CLOSED/UNVERIFIED'} · Cash quotes: ${a.fresh_cash_symbol_count} · ${marks} · Pending ${a.pending_orders_count} · Auto tick matching: ${a.auto_paper_matching_enabled ? 'ON' : 'OFF'} · Kill switch: ${a.kill_switch_active ? 'ACTIVE' : 'OFF'} · Fee model: scenario, not contract note`;
      if ($('cashpro-integrity-status')) $('cashpro-integrity-status').textContent = integrity.ok ? `CASH/LOTS RECONCILED · Risk basis ₹${num(integrity.risk_capital_basis_inr)} · ${integrity.paper_fill_events} simulated fills · ${integrity.pending_orders} pending` : `ACCOUNTING BLOCKED · ${integrity.errors.map(e=>e.reason).join(', ')} · Examine P&L ledger before any more orders`;
      const integrityDetails = $('cashpro-integrity-details');
      if (integrityDetails) {
        const problems = (integrity.movement_reconciliation_errors || []).slice(0, 5);
        const aliases = (integrity.duplicate_symbol_aliases || []).slice(0, 5);
        integrityDetails.hidden = Boolean(integrity.ok);
        integrityDetails.textContent = integrity.ok ? '' : [
          ...problems.map(p => `Movement ${p.movement_id}: ${(p.checks || []).join(', ')}`),
          ...aliases.map(p => `Duplicate ${p.exchange}:${p.symbol}: ${(p.aliases || []).join(' / ')}`),
          ...((integrity.holding_fifo_mismatches || []).slice(0,5).map(p => `Holdings mismatch ${p.exchange}:${p.symbol}: position ${p.position_qty}, FIFO ${p.fifo_open_qty}`))
        ].join(' · ') || 'Integrity check failed. See Cash Ledger and /api/cash/integrity for details.';
      }
      stat('PAPER CASH · ' + (holdings === 0 ? 'NO HOLDINGS' : (a.all_positions_marked_with_fresh_ticks ? 'POSITIONS MARKED' : 'POSITION MARKS INCOMPLETE')));
    } catch (err) {
      stat('CASHBOOK NOT LOADED');
      if ($('cashpro-integrity-status')) $('cashpro-integrity-status').textContent = 'ACCOUNTING INTEGRITY UNVERIFIED — connection/read failure';
      if ($('cashpro-integrity-details')) { $('cashpro-integrity-details').hidden = false; $('cashpro-integrity-details').textContent = 'Could not fetch the latest account verification; do not assume prior green status remains valid.'; }
      const feed = $('cashpro-feed-status');if (feed) feed.textContent = 'Data unavailable: ' + err.message;
    } finally { busy = false; }
  }
  async function runResearch() {
    const status = $('cashpro-research-status');
    if (status) status.textContent = 'Researching versioned imported annual records…';
    try {
      const track = $('cashpro-track')?.value || 'quality';
      const asof = $('cashpro-asof')?.value || new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Kolkata',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date());
      const d = await get(`equity/research/pro?track=${encodeURIComponent(track)}&asof=${encodeURIComponent(asof)}&limit=80`);
      const box = $('cashpro-research-rows');
      if (box) box.innerHTML=(d.results||[]).map(r=>`<tr><td><b>${esc(r.symbol)}</b></td><td>${ncell(r.heuristic_score_0_100)}</td><td>${ncell(r.revenue_cagr_pct)}</td><td>${ncell(r.eps_cagr_pct)}</td><td>${ncell(r.roce_pct)}</td><td>${ncell(r.debt_equity)}</td><td>${ncell(r.pe)}</td><td>${esc(r.asof)}</td><td title="${esc((r.sources||[]).join('; '))}">${esc((r.sources||[]).join('; ').slice(0,50))}</td></tr>`).join('') || '<tr><td colspan="9" class="ap64-empty">No eligible multi-year financial records. Import annual data first or choose a later as-of date.</td></tr>';
      if (status) status.textContent = `${d.ranked} ranked · ${d.source_conflicts?.length||0} financial-version conflicts · ${d.insufficient?.length||0} incomplete histories`;
      if ($('cashpro-research-caveat')) $('cashpro-research-caveat').textContent = (d.limitations||[]).join(' · ');
    } catch (err) { if (status) status.textContent = 'Research unavailable: ' + err.message; }
  }
  function ready() {
    $('cashpro-refresh')?.addEventListener('click',refresh);
    $('cashpro-run-research')?.addEventListener('click',runResearch);
    $('ap64-reload-orders')?.addEventListener('click',()=>{ if(authorizedBefore) refresh(); });
    $('ap65-refresh-paper')?.addEventListener('click',()=>{ if(authorizedBefore) refresh(); });
    $('ap65-reconcile')?.addEventListener('click',()=>{ if(authorizedBefore) setTimeout(refresh,800); });
    $('cashpro-asof') && ($('cashpro-asof').value = new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Kolkata',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date()));
    // Automatic *read-only UI* updates after operator has explicitly loaded the tab.
    setInterval(()=>{if(authorizedBefore && !$('viewSignalsPaper')?.classList.contains('hidden') && document.visibilityState==='visible') refresh();},5000);
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded',ready,{once:true});
  else ready();
})();
