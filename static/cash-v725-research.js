/* Input-only v7.2.9 donor research. No simulated prices, financial values, orders or fills. */
(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const schemas={
    'forensic-financials':'Required: sector, source_document, asof (timezone-aware), current/previous annual records with period_end, published_at and 14 named line items; previous.beginning_total_assets. Financial Services, Credit Services, asset management, lenders, banks, NBFCs and insurers are excluded; sector classification is user supplied, not independently verified.',
    'forward-dcf':'Required: nonfinancial sector, source_document, valuation_asof, fcff_available_at, fcff_cr, shares_cr, net_debt_cr, wacc_pct, growth_pct, terminal_growth_pct. Optional years=5. Financial Services, Credit Services, banks, lenders, brokers and insurers excluded. No assumed default financial facts.',
    'annual-tax':'Required: stcg_net_inr, ltcg_net_inr, intraday_net_inr, dividends_inr, stcg_tax_pct, ltcg_tax_pct, speculative_tax_pct, dividend_tax_pct, ltcg_exemption_inr, tax_year, assumption_source. Rates are YOUR scenario, not verified current law.',
    'stressed-pca':'Required: returns_matrix (100+ chronological rows × 2..40 stocks), nifty_daily_returns (aligned rows), dates (ISO 8601 timezone-aware, ordered). Never constructs synthetic index/returns.',
    'oof-calibration':'Required: oof_probabilities (80+), observed_labels (0 or 1), signal_times and outcome_available_at (aligned timezone-aware ISO arrays), evaluation_asof (UTC-offset ISO timestamp); optional embargo_minutes. Purges training labels unresolved before holdout; last 30% untouched. Does not verify OOF provenance.'
  };
  function setStatus(s){if($('v725-status'))$('v725-status').textContent=s;}
  function setOutput(obj){if($('v725-output'))$('v725-output').textContent=JSON.stringify(obj,null,2);}
  function showSchema(){if($('v725-schema'))$('v725-schema').textContent=schemas[$('v725-method')?.value]||'';}
  async function req(path,options={}){
    if(typeof window.ap64AuthorizedFetch!=='function')throw Error('Local authorized API connector not ready');
    const response=await window.ap64AuthorizedFetch(path,{cache:'no-store',...options});
    let body={};try{body=await response.json()}catch(_){ }
    if(!response.ok)throw Error(typeof body.detail==='string'?body.detail:'HTTP '+response.status);
    return body;
  }
  async function evaluate(){
    const b=$('v725-evaluate');b.disabled=true;setStatus('Validating sourced research observations…');
    try{
      const raw=$('v725-json')?.value?.trim();if(!raw)throw Error('Paste an input JSON object with the required real observations');
      let p;try{p=JSON.parse(raw)}catch(_){throw Error('Invalid JSON syntax')}
      if(!p||typeof p!=='object'||Array.isArray(p))throw Error('JSON object required');
      const method=$('v725-method')?.value;
      const data=await req('/api/equity/v728/'+encodeURIComponent(method),{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(p)});
      setOutput(data);setStatus('Research scenario computed from supplied inputs; NO paper orders or balances updated.');
    }catch(e){setOutput({status:'NO_VALIDATED_RESULT',error:e.message});setStatus('Research unavailable: '+e.message)}
    finally{b.disabled=false}
  }
  async function readiness(){
    const b=$('v725-readiness');b.disabled=true;
    try{const data=await req('/api/equity/v728/status');setOutput(data);setStatus('Methods available; observations and certifications are not automatically available.');}
    catch(e){setOutput({error:e.message});setStatus('Readiness unavailable: '+e.message)}
    finally{b.disabled=false}
  }
  function init(){if(!$('v725-donor-research'))return;
    $('v725-method')?.addEventListener('change',showSchema);
    $('v725-evaluate')?.addEventListener('click',evaluate);
    $('v725-readiness')?.addEventListener('click',readiness);
    showSchema();
  }
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',init,{once:true});else init();
})();
