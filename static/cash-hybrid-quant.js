/* v6.9 cash-only research, never broker OMS. All controls have live handlers. */
(() => {
  'use strict';
  const $=id=>document.getElementById(id);
  const schemas={
    'strict-vcp':'{"daily_bars":[{"time":"2026-01-01T10:00:00+00:00","open":100,"high":101,"low":99,"close":100,"volume":10000}, ... 70+ observed days],"pivot_window":2}',
    'pocket-pivot':'{"daily_bars":[{"time":"2026-01-01T10:00:00+00:00","open":100,"high":101,"low":99,"close":100,"volume":10000}, ... 45+ observed days]}',
    'true-mtf':'{"weekly_bars":[... 45+],"daily_bars":[... 220+],"intraday_15m_bars":[... 60+],"asof_utc":"2026-11-12T05:30:00+00:00"}',
    'depth-scenario':'{"side":"BUY","quantity":100,"limit_price":150,"bid_price":149.95,"ask_price":150,"bid_size":200,"ask_size":25,"max_spread_bps":20}',
    'purged-walkforward':'{"events":[{"event_id":"A","signal_at_utc":"...+00:00","entry_at_utc":"...+00:00","exit_at_utc":"...+00:00","net_result_r":0.5}, ... 60+],"folds":4,"embargo_days":1,"holdout_fraction":0.2}',
    dsr:'{"daily_returns":[30 or more genuine daily numeric returns],"n_trials":20,"days_per_year":252}',
    pbo:'{"returns_matrix":[[strategy1_daily, strategy2_daily], ... 40+ days],"partitions":8}',
    'triple-barrier':'{"bars":[{"open":0,"high":0,"low":0,"close":0},...],"signal_indices":[...],"horizon":10,"take_profit_pct":2,"stop_loss_pct":1,"round_trip_cost_pct":0.1}',
    'reverse-dcf':'{"price":...,"fcf_cr":...,"shares_cr":...,"net_debt_cr":...,"discount_pct":...,"terminal_growth_pct":...,"years":5}',
    'liquidity-impact':'{"order_value_inr":...,"adv60_inr":...,"daily_vol_pct":...,"half_spread_bps":...,"eta":0.14}',
    'wilson-risk':'{"wins":...,"trials":...,"mean_win_r":...,"mean_loss_r":...,"cost_r":...,"base_risk_cap_pct":0.5}',
    'cusum-drift':'{"realized_r":[...],"baseline_mean_r":...,"baseline_std_r":...,"expected_hist":[...],"observed_hist":[...]}',
    'independent-benchmarks':'{"strategy_daily_returns":[...],"benchmark_daily_returns":{"Independent index benchmark":[...]}}'
  };
  async function request(endpoint, method, payload){
    if(typeof window.ap64AuthorizedFetch !== 'function') throw Error('Local operator access is not available.');
    const opts={method,cache:'no-store'};
    if(payload!==undefined){opts.headers={'Content-Type':'application/json'};opts.body=JSON.stringify(payload);}
    const r=await window.ap64AuthorizedFetch('/api/'+endpoint,opts);
    let data={};try{data=await r.json()}catch(_){}
    if(!r.ok)throw Error(typeof data.detail==='string'?data.detail:'Backend HTTP '+r.status);
    return data;
  }
  function status(message){const x=$('cashhybrid-status');if(x)x.textContent=message;}
  function show(data){const x=$('cashhybrid-output');if(x)x.textContent=JSON.stringify(data,null,2);}
  function updateSchema(){const x=$('cashhybrid-schema');const method=$('cashhybrid-method')?.value||'dsr';if(x)x.textContent=schemas[method]||'';}
  async function run(){
    const button=$('cashhybrid-run');if(button)button.disabled=true;
    status('Computing supplied-observation research diagnostic…');
    try{
      const method=$('cashhybrid-method')?.value||'dsr';
      const raw=$('cashhybrid-payload')?.value?.trim()||'';
      if(!raw)throw Error('Paste genuine numeric observations/assumptions as JSON first. No sample market data is generated.');
      let payload;try{payload=JSON.parse(raw)}catch(_){throw Error('Invalid JSON; please check the data format.')}
      if(!payload||Array.isArray(payload)||typeof payload!=='object')throw Error('Expected one JSON object containing the required fields.');
      const d=await request('equity/quant/'+method,'POST',payload);show(d);
      status((d.status||'RESULT')+' · Research-only; values are not independently data-source certified.');
    }catch(err){status('Cannot evaluate: '+err.message);show({status:'ERROR',detail:err.message,position_or_trade_changed:false})}
    finally{if(button)button.disabled=false;}
  }
  async function readiness(){
    const button=$('cashhybrid-readiness');if(button)button.disabled=true;
    status('Checking actual source coverage, imported facts and broker stream status…');
    try{const d=await request('equity/quant/status','GET');show(d);status('Coverage read from backend; UNVERIFIED gaps remain explicit.');}
    catch(err){status('Coverage unavailable: '+err.message);show({status:'ERROR',detail:err.message})}
    finally{if(button)button.disabled=false;}
  }
  function init(){
    if(!$('cashhybrid-quant-panel'))return;
    $('cashhybrid-method')?.addEventListener('change',updateSchema);
    $('cashhybrid-run')?.addEventListener('click',run);
    $('cashhybrid-readiness')?.addEventListener('click',readiness);
    updateSchema();
  }
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',init,{once:true});else init();
})();
