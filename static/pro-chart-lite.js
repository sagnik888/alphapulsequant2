/* AlphaPulse v6.4 local line-chart renderer. Implements only the Chart.js line-chart
   contract used by the three Pro Terminal research plots. It does not invent data,
   calculate market signals, or request network resources. */
(function(){
 'use strict';
 class LocalLineChart{
  constructor(ctx, config){
   if(!ctx || typeof ctx.clearRect!=='function')throw Error('Expected a 2D canvas');
   if(!config || config.type!=='line')throw Error('Only historical line charts are supported by the offline renderer');
   this.ctx=ctx;this.canvas=ctx.canvas;this.config=config;this.lastHover=-1;
   this.resizeObserver=typeof ResizeObserver!=='undefined'?new ResizeObserver(()=>this.draw()):null;
   if(this.resizeObserver && this.canvas.parentElement)this.resizeObserver.observe(this.canvas.parentElement);
   this.onMouseMove=e=>this.handleHover(e);
   this.canvas.addEventListener('mousemove',this.onMouseMove);
   this.canvas.addEventListener('mouseleave',()=>{this.lastHover=-1;this.draw()});
   this.draw();
  }
  resize(){this.draw()}
  update(){this.draw()}
  destroy(){if(this.resizeObserver)this.resizeObserver.disconnect();this.canvas.removeEventListener('mousemove',this.onMouseMove);this.ctx.clearRect(0,0,this.canvas.width,this.canvas.height)}
  handleHover(e){let rect=this.canvas.getBoundingClientRect(),count=(this.config.data?.labels||[]).length;if(count<2)return;let idx=Math.max(0,Math.min(count-1,Math.round(((e.clientX-rect.left-56)/Math.max(1,rect.width-78))*(count-1))));if(idx!==this.lastHover){this.lastHover=idx;this.draw();}}
  draw(){
   const canvas=this.canvas,ctx=this.ctx,data=this.config.data||{},datasets=(data.datasets||[]).filter(d=>Array.isArray(d.data));
   const labels=Array.isArray(data.labels)?data.labels:[];
   let W=Math.max(210,Math.round(canvas.parentElement?.clientWidth||canvas.clientWidth||canvas.width||660));
   let H=Math.max(145,Math.round(canvas.parentElement?.clientHeight||canvas.clientHeight||canvas.height||260));
   let dpr=typeof window!=='undefined'?Math.min(2,window.devicePixelRatio||1):1;
   canvas.width=Math.round(W*dpr);canvas.height=Math.round(H*dpr);canvas.style.width='100%';canvas.style.height='100%';
   ctx.setTransform(dpr,0,0,dpr,0,0);ctx.clearRect(0,0,W,H);
   const top=28,left=57,right=W-22,bottom=H-42;
   const all=datasets.flatMap(d=>d.data.map(Number).filter(Number.isFinite));
   if(!labels.length || !all.length || !(right>left) || !(bottom>top)){
    ctx.fillStyle='#899bb1';ctx.font='12px system-ui';ctx.fillText('NO VERIFIED HISTORICAL SERIES',16,H/2);return;
   }
   let low=Math.min(...all),high=Math.max(...all);
   const spread=Math.max(high-low,Math.abs(high)*.002,1e-9);low-=spread*.08;high+=spread*.08;
   const x=i=>left+(right-left)*(i/Math.max(1,labels.length-1));
   const y=v=>bottom-(Number(v)-low)/(high-low)*(bottom-top);
   const nf=v=>Number(v).toLocaleString('en-IN',{maximumFractionDigits:2});
   ctx.font='10px ui-monospace,monospace';ctx.lineWidth=.7;
   for(let n=0;n<=4;n++){
    const yy=top+(bottom-top)*n/4,price=high-(high-low)*n/4;
    ctx.strokeStyle='#2b3a4d';ctx.beginPath();ctx.moveTo(left,yy);ctx.lineTo(right,yy);ctx.stroke();
    ctx.fillStyle='#91a4b8';ctx.textAlign='right';ctx.fillText(nf(price),left-8,yy+3);
   }
   const xStep=Math.max(1,Math.ceil(labels.length/7));ctx.textAlign='center';
   for(let i=0;i<labels.length;i+=xStep){ctx.fillStyle='#91a4b8';ctx.fillText(String(labels[i]||'').slice(0,11),x(i),H-23);}
   datasets.forEach((d,j)=>{
    const vals=d.data.map(v=>v==null?NaN:Number(v));
    const color=d.borderColor||['#5ae5d9','#f6b45e','#b9a2fe'][j%3];
    if(d.fill){ctx.beginPath();let initial=null,last=null;vals.forEach((v,i)=>{if(!Number.isFinite(v))return;let pt=[x(i),y(v)];if(initial===null){initial=pt;ctx.moveTo(...pt)}else ctx.lineTo(...pt);last=pt});if(initial&&last){ctx.lineTo(last[0],bottom);ctx.lineTo(initial[0],bottom);ctx.closePath();ctx.fillStyle=d.backgroundColor||'#27d7bd19';ctx.fill();}}
    ctx.beginPath();ctx.strokeStyle=color;ctx.lineWidth=d.borderWidth||2;
    if(Array.isArray(d.borderDash))ctx.setLineDash(d.borderDash);else ctx.setLineDash([]);
    let begun=false;vals.forEach((v,i)=>{if(!Number.isFinite(v)){begun=false;return}const p=[x(i),y(v)];if(!begun){ctx.moveTo(...p);begun=true}else ctx.lineTo(...p)});ctx.stroke();ctx.setLineDash([]);
   });
   let lx=left;ctx.textAlign='left';ctx.font='10px system-ui';
   for(const d of datasets){const name=String(d.label||'Series');if(lx+name.length*6>W-10)break;ctx.strokeStyle=d.borderColor||'#8ee4d7';ctx.lineWidth=2;ctx.beginPath();ctx.moveTo(lx,13);ctx.lineTo(lx+12,13);ctx.stroke();ctx.fillStyle='#a9bac8';ctx.fillText(name,lx+16,16);lx+=name.length*6+32;}
   if(this.lastHover>=0&&this.lastHover<labels.length){const i=this.lastHover,xx=x(i);ctx.strokeStyle='#66879c';ctx.setLineDash([3,4]);ctx.beginPath();ctx.moveTo(xx,top);ctx.lineTo(xx,bottom);ctx.stroke();ctx.setLineDash([]);
    let tooltip=datasets.map(d=>{const v=d.data[i];return Number.isFinite(Number(v))?`${d.label}: ${nf(v)}`:null}).filter(Boolean).slice(0,3);const str=String(labels[i]||'')+' | '+tooltip.join(' | ');ctx.font='10px system-ui';const w=Math.min(W-14,ctx.measureText(str).width+16),xx2=Math.min(W-w-7,Math.max(7,xx-w/2));ctx.fillStyle='#092334';ctx.fillRect(xx2,bottom-31,w,23);ctx.strokeStyle='#356579';ctx.strokeRect(xx2,bottom-31,w,23);ctx.fillStyle='#e1f6f6';ctx.fillText(str.slice(0,Math.max(10,Math.floor(w/6.5))),xx2+8,bottom-16);
   }
  }
 }
 window.Chart=LocalLineChart;
})();
