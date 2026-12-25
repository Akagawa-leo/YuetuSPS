'use strict';
const fs=require('node:fs'),path=require('node:path');
const {createTunnel}=require('./tunnel.cjs');
const {example}=require('./examples.cjs');
const end=1800, outputStep=60;
function peak(a){return a.reduce((p,v)=>Math.max(p,v),0);}
function sweep(config,solver){
 const sim=createTunnel(config,solver),frames=[];
 let selected;
 for(let t=0;t<=end;t+=outputStep){
  const s=t?sim.advanceTo(t):sim.capture(), b=s.water.balance;
  frames.push([t,b.storage,peak(s.water.pressurePa)/1000,b.source,b.drain,b.boundaryIn-b.boundaryOut,b.error]);
  if(t===1200)selected=s;
 }
 return {frames,selected,final:sim.capture(),g:sim.grid};
}
function charts(normal,blocked){
 const scale=Math.max(1,peak(normal.selected.water.pressurePa),peak(blocked.selected.water.pressurePa))/1000;
 const title=(x,y,s,extra='')=>`<text x="${x}" y="${y}" ${extra}>${s}</text>`;
 const gradient=(ratio)=>`hsl(${Math.round(225-220*ratio)} 75% ${Math.round(87-45*ratio)}%)`;
 let f=`<svg xmlns="http://www.w3.org/2000/svg" width="1040" height="680" font-family="sans-serif" font-size="14"><rect width="1040" height="680" fill="white"/>${title(35,27,'衬砌背后水压 · 同一色标 · 1200 s（疏通前的积水状态）','font-size="20"')}`;
 for(const [k,sim] of [normal,blocked].entries()){
  const g=sim.g,x0=55+k*500,y0=85,w=435,h=175;
  f+=title(x0,65,k?'局部堵塞':'正常排水');
  for(const c of g.cells){const p=sim.selected.water.pressurePa[c.id]/1000;f+=`<rect x="${x0+c.r*w/g.spans}" y="${y0+c.j*h/g.sectors}" width="${w/g.spans+.1}" height="${h/g.sectors+.1}" fill="${gradient(p/scale)}"/>`;}
  f+=title(x0,y0-2,'拱顶 0°')+title(x0,y0+h+17,`0 — ${g.length} m（向右为里程增加）`)+title(x0,y0+h+35,'向下顺时针：中部 180° 为拱底');
 }
 for(let i=0;i<100;i++)f+=`<rect x="${57+i*4}" y="307" width="4" height="14" fill="${gradient(i/99)}"/>`;
 f+=title(55,343,'0 kPa')+title(387,343,`${scale.toFixed(2)} kPa`);
 for(const [k,[col,name]] of [[1,'总储水量 (m³)'],[2,'峰值表压 (kPa)']].entries()){
  const x0=55+k*500,y0=405,w=435,h=185;
  const hi=Math.max(.001,...normal.frames.map(a=>a[col]),...blocked.frames.map(a=>a[col]));
  f+=title(x0,y0-24,name)+title(x0,y0-5,hi.toFixed(2))+`<path d="M${x0},${y0}v${h}h${w}" fill="none" stroke="#293047"/>`;
  for(const [i,sim] of [normal,blocked].entries()){
   const points=sim.frames.map(a=>`${x0+a[0]*w/end},${y0+h-a[col]*h/hi}`).join(' ');
   f+=`<polyline points="${points}" fill="none" stroke="${i?'#bc4838':'#345eb1'}" stroke-width="2" ${i?'stroke-dasharray="7 3"':''}/>`;
  }
  f+=title(x0,y0+h+18,'0')+title(x0+w-52,y0+h+18,'1800 s');
 }
 return f+title(55,645,'蓝实线：正常排水　红虚线：局部堵塞（300–1200 s）')+'</svg>';
}
function main(){
 const args=process.argv.slice(2);if(args.some(s=>!['--100m','--water-only'].includes(s)))throw Error('usage: node tunnel42/run.cjs [--100m] [--water-only]');
 const length=args.includes('--100m')?100:20;
 const solver=args.includes('--water-only')?undefined:require('./structure.cjs').solveStructure;
 const normalConfig=example(length,false),blockedConfig=example(length,true),t0=performance.now();
 const normal=sweep(normalConfig,solver),blocked=sweep(blockedConfig,solver);
 const out=path.join(__dirname,'output');fs.mkdirSync(out,{recursive:true});
 const prefix=path.join(out,`${length}m-${solver?'coupled':'water'}`);
 for(const [name,sim] of [['normal',normal],['blocked',blocked]]){
  fs.writeFileSync(`${prefix}-${name}.csv`,'time_s,storage_m3,peak_kpa,inflow_m3,drained_m3,net_end_exchange_m3,mass_error_m3\n'+sim.frames.map(a=>a.join(',')).join('\n')+'\n');
  fs.writeFileSync(`${prefix}-${name}.json`,JSON.stringify(sim.final));
 }
 fs.writeFileSync(`${prefix}-comparison.svg`,charts(normal,blocked));
 console.log(JSON.stringify({prefix,length,mode:solver?'coupled approximation':'water-only',elapsedMs:performance.now()-t0,rssBytes:process.memoryUsage().rss,
  nodes:normal.g.nodeCount,cells:normal.g.cells.length,normalAt1200:normal.selected.water.balance,blockedAt1200:blocked.selected.water.balance,
  blockedPeakKPaAt1200:peak(blocked.selected.water.pressurePa)/1000,normalPeakKPaAt1200:peak(normal.selected.water.pressurePa)/1000},null,2));
}
if(require.main===module)main();
module.exports={sweep,charts};
