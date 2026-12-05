/* AlphaPulse Quant v7.1 — unified cash research panel. No fills/orders/quotes. */
(() => {
  'use strict';
  const $ = (id) => document.getElementById(id);
  const schemas = {
    'cost-scenario': '{"qty":20,"entry_price":100,"exit_price":105,"producttype":"DELIVERY","exchange":"NSE","rates":{"delivery_brokerage_flat_inr":0},"half_spread_bps":0,"impact_bps":0}',
    'sector-requirements': '{"symbol":"[SYMBOL]","sector":"Banking / Pharma / IT / Industrials / ..."}',
    'pead-scenario': '{"symbol":"[SYMBOL]","public_at":"ISO-8601 UTC timestamp","decision_at":"later ISO-8601 UTC timestamp","actual_operating_earnings":null,"expected_operating_earnings":null,"surprise_std":null,"day1_stock_return_pct":null,"day1_benchmark_return_pct":null,"beta":null,"day1_volume_ratio":null}',
    'insider-event': '{"symbol":"[SYMBOL]","source_reference":"exchange filing ID","published_at":"ISO-8601 timestamp","filer_category":"PROMOTER","acquisition_mode":"OPEN_MARKET_PURCHASE","transaction_side":"BUY","value_cr":null,"paid_up_capital_pct":null}',
    'concall-credibility': '{"symbol":"[SYMBOL]","source_reference":"transcript reference","latest_published_at":"ISO-8601 timestamp","guidance_growth_pct":[...six or more],"actual_growth_pct":[...six or more]}',
    'five-state-regime': '{"observed_at":"ISO-8601 UTC timestamp","purpose":"CURRENT","max_age_minutes":60,"index_close":null,"sma50":null,"sma200":null,"breadth50_pct":null,"breadth200_pct":null,"vix_spot":null,"vix_3m":null,"pairwise_corr60":null,"macro_event_48h":false}'
  };
  async function req(path, method='GET', payload=undefined) {
    if(typeof window.ap64AuthorizedFetch !== 'function') throw Error('Local operator authorization is unavailable');
    const opts={method,cache:'no-store'};
    if(payload!==undefined) {opts.headers={'Content-Type':'application/json'};opts.body=JSON.stringify(payload);}
    const response=await window.ap64AuthorizedFetch('/api/'+path,opts);
    let data={};try{data=await response.json()}catch(_){ }
    if(!response.ok) throw Error(typeof data.detail==='string'?data.detail:'Backend HTTP '+response.status);
    return data;
  }
  function status(s){if($('v70-status'))$('v70-status').textContent=s;}
  function output(d){if($('v70-output'))$('v70-output').textContent=JSON.stringify(d,null,2);}
  function textCell(row,text){const c=document.createElement('td');c.textContent=String(text);row.appendChild(c);}
  function renderTracks(data){
    const target=$('v70-track-rows');if(!target)return;
    target.replaceChildren();
    Object.entries(data.tracks||{}).forEach(([key,track])=>{
      const r=document.createElement('tr');const sample=(track.candidates||[]).slice(0,5).map(x=>x.symbol).join(', ')||'No validated candidates';
      textCell(r,key+' — '+track.label);textCell(r,track.status+(track.excluded_count?' · '+track.excluded_count+' excluded':''));textCell(r,(track.candidates||[]).length);textCell(r,sample);target.appendChild(r);
    });
  }
  function showSchema(){const x=$('v70-schema');if(x)x.textContent='Required JSON fields: '+(schemas[$('v70-method')?.value]||'');}
  async function tracks(){
    const b=$('v70-run-tracks');if(b)b.disabled=true;status('Loading source-dated financial candidates…');
    try {
      const asof=$('v70-asof')?.value;if(!asof)throw Error('Select a financial as-of date');
      const lim=$('v70-limit')?.value||25;
      const d=await req('equity/unified/tracks?asof='+encodeURIComponent(asof)+'&limit='+encodeURIComponent(lim));
      renderTracks(d);output({asof_exclusive:d.asof_exclusive,provenance:d.data_provenance,
        sector_exclusions:Object.fromEntries(Object.entries(d.tracks||{}).map(([key,t])=>[key,t.excluded_preview||[]])),
        scanner_lineage:Object.fromEntries(Object.entries(d.tracks||{}).filter(([key])=>key.startsWith('D_')||key.startsWith('E_')).map(([key,t])=>[key,{readiness:t.source_readiness,status:t.status,not_order_eligible:t.not_order_eligible}])),limitations:d.limitations});
      status('Five tracks checked: sector-gated financial candidates and internally sourced price-event signals only; NOT executable recommendations.');
    }catch(e){status('Research unavailable: '+e.message);output({error:e.message,orders_changed:false});}
    finally{if(b)b.disabled=false;}
  }
  async function readiness(){
    const b=$('v70-source-readiness');if(b)b.disabled=true;status('Checking live backend readiness…');
    try{const d=await req('equity/unified/status');output(d);status('Readiness values fetched from backend — not fixed PASS badges.');}
    catch(e){status('Readiness unavailable: '+e.message);output({error:e.message});}
    finally{if(b)b.disabled=false;}
  }
  async function calculate(){
    const b=$('v70-evaluate');if(b)b.disabled=true;status('Evaluating supplied scenario…');
    try{
      const raw=$('v70-json')?.value?.trim();if(!raw)throw Error('Paste a JSON object with genuine source inputs');
      let obj;try{obj=JSON.parse(raw)}catch(_){throw Error('Invalid JSON')}
      if(!obj||Array.isArray(obj)||typeof obj!=='object')throw Error('JSON must be an object');
      const method=$('v70-method')?.value;
      const d=await req('equity/unified/'+method,'POST',obj);output(d);
      status('Research scenario computed. No paper fills, P&L or orders changed.');
    }catch(e){status('Cannot compute: '+e.message);output({error:e.message,orders_changed:false});}
    finally{if(b)b.disabled=false;}
  }
  function init(){if(!$('v70-unified-panel'))return;
    $('v70-method')?.addEventListener('change',showSchema);
    $('v70-run-tracks')?.addEventListener('click',tracks);
    $('v70-source-readiness')?.addEventListener('click',readiness);
    $('v70-evaluate')?.addEventListener('click',calculate);
    showSchema();
  }
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',init,{once:true});else init();
})();
