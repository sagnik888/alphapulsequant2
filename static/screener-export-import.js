/* No credentials. Only the explicitly selected operator-exported CSV goes to loopback. */
(() => {
 'use strict';
 const el=id=>document.getElementById(id);
 const req=(path,opts={})=>(window.ap64AuthorizedFetch||fetch)('/api/'+path,opts);
 const show=(s)=>{if(el('cashscreener-import-status'))el('cashscreener-import-status').textContent=s;};
 async function coverage(){
   try{const r=await req('equity/screener-export/status',{cache:'no-store'});
       if(!r.ok)throw Error('HTTP '+r.status);
       const d=await r.json();show(`${d.symbols||0} reference symbols represented by ${d.rows||0} user-exported Screener snapshot versions. No price or filing certification.`);
   }catch(e){show('Import coverage unavailable: '+e.message)}
 }
 async function submit(ev){
   ev.preventDefault();const file=el('cashscreener-file')?.files?.[0],asof=el('cashscreener-asof')?.value;
   if(!file||!asof){show('Select an exported CSV and the date of its underlying data.');return;}
   const button=el('cashscreener-import-form')?.querySelector('[type="submit"]');if(button)button.disabled=true;
   show('Validating identifiers and source columns locally…');
   try{const body=new FormData();body.append('file',file);
       const r=await req('equity/screener-export/import?asof='+encodeURIComponent(asof),{method:'POST',body});
       const d=await r.json();if(!r.ok)throw Error(d.detail||'HTTP '+r.status);
       show(`Imported ${d.new_snapshot_versions} immutable snapshots for ${d.matched_rows} matched rows; ${d.unmatched_count} unlinked/invalid rows. ${Object.entries(d.issues_by_reason||{}).map(([k,v])=>k+': '+v).join(' · ')} Research-only; not tradeable feed.`);
       el('cashuniv-refresh')?.click();
   }catch(e){show('Import rejected: '+e.message)}finally{if(button)button.disabled=false;}
 }
 function init(){
   el('cashscreener-asof') && (el('cashscreener-asof').value=new Date().toISOString().slice(0,10));
   el('cashscreener-import-form')?.addEventListener('submit',submit);
   el('cashscreener-coverage-refresh')?.addEventListener('click',coverage);
   coverage();
 }
 if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',init,{once:true});else init();
})();
