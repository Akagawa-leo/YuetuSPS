'use strict';
// Stateful JSON-lines process for Unity. Local fine states are advanced by the unchanged preferred v4-core.js.
const readline=require('readline');
const {createFullTunnel,cameraView}=require('./full-tunnel.cjs');
const {CrackLabV4}=require('../v4-core.js');
const config={grid:{length:20,ringSpacing:1,sectors:24,grade:.008},
 environment:{seed:17,heterogeneity:.9,rockPressurePa:70000,rockAnisotropy:.5,rockAngleRad:.5,supportPaPerM:2e8,externalHeadM:4,sourcePerArea:1e-5,layerConductivity:1e-4},
 events:[{id:'settle',type:'settlement',unit:'m',start:0,end:21600,rise:1800,fall:1800,z:10,theta:3.5,axialScale:6,arcScale:8,amplitude:.07}],
 water:{initial:{kind:'head',headM:4}},structure:{precompressionM:.01},stepSeconds:900,
 globalDamage:{seed:42,damageSeconds:1,hazardRatePerSecond:4,strengthMPa:4,damageThreshold:.55}};
let lod=null,time=0;
const active=new Map(),parked=new Map();
function reply(obj){process.stdout.write(JSON.stringify(obj)+'\n');}
function payloadFor(snap){
 const f=snap.field,cellsCount=f.damage.length,spans=20,sectors=24,camP=Array.from(f.hazard,h=>1-Math.exp(-Math.max(0,h||0)));
 const pAt=cell=>camP[cell]||0, minLight=0, maxDark=.82;
 function shiftToLighter(cell,usedLight=new Set(),rz=4){
  const r0=Math.floor(cell/sectors),j0=cell%sectors;
  let best=-1,bestD=Infinity,bestP=0;
  for(let rr=Math.max(0,r0-rz);rr<=Math.min(spans-1,r0+rz);rr++)for(let d=-rz;d<=rz;d++){
   const jj=((j0+d)%sectors+sectors)%sectors,ii=rr*sectors+jj,pp=pAt(ii);if(pp<minLight||pp>maxDark||usedLight.has(ii))continue;
   const dd=Math.hypot(rr-r0,d);if(dd<bestD){bestD=dd;best=ii;bestP=pp;}
  }
  if(best>=0)return best;
  // The hot patch can be saturated everywhere nearby; find the closest genuinely lighter cell.
  for(let rr=0;rr<spans;rr++)for(let jj=0;jj<sectors;jj++){
   const ii=rr*sectors+jj,pp=pAt(ii);if(pp>maxDark||usedLight.has(ii))continue;
   const dz=Math.abs(lod.grid.cells[ii].z-lod.grid.cells[cell].z);
   const da=Math.abs(Math.atan2(Math.sin(lod.grid.cells[ii].theta-lod.grid.cells[cell].theta),Math.cos(lod.grid.cells[ii].theta-lod.grid.cells[cell].theta)));
   const dd=Math.hypot(dz,da);if(dd<bestD){bestD=dd;best=ii;bestP=pp;}
  }
  return best>=0?best:cell;
 }
 const unique=new Map(),usedLight=new Set();
 for(const crack of f.cracks){
  if(unique.has(crack.id))continue;
  const seg=crack.segments[0],src=seg.cell,srcP=pAt(src),target=srcP>maxDark?shiftToLighter(src):src;
  const targetCell=target===src?{z:(seg.from[0]+seg.to[0])/2,theta:(seg.from[1]+seg.to[1])/2}:{z:lod.grid.cells[target].z,theta:lod.grid.cells[target].theta};
  unique.set(crack.id,{cell:target,z:targetCell.z,theta:targetCell.theta,probability:pAt(target),crackId:crack.id,sourceCell:src,shifted:target!==src});
 }
 const candidates=Array.from(unique.values()).sort((a,b)=>b.probability-a.probability||String(a.crackId).localeCompare(String(b.crackId)));
 const s=lod.coarseState();
 return {ok:true,time,coarseCells:s.cells,coarseCracks:s.cracks,potentialCells:s.potentialCells,
  meanModelProbability:s.meanModelProbability,maxModelProbability:s.maxModelProbability,
  grid:{length:20,spans:20,sectors:24,outerRadius:lod.grid.outerRadius},
  probability:camP.map(p=>+p.toFixed(4)),candidates:candidates.slice(0,12),demoAnchor:f.cracks.some(c=>c.demoAnchor),coreHash:'preferred-1ea8f3e',
  visibleCount:0,refined:[],fineStates:[],cacheSize:active.size,parkedSize:parked.size};
}
function makeSeed(id){const code=(String(id).match(/\d+/)||['0'])[0];const raw=(42^Math.imul(Number(code)+1,2654435761))>>>0;return raw>2147483647?raw-4294967296:raw;}
function makeSolver(crack,stress,seed){
 return new CrackLabV4({seed,frac:34,pressure:0,farField:stress,pathPolicy:'energy',maxSeeds:3,branch:true,nonlocal:true,maxSubstep:450,longTerm:{creep:true,degradation:true,creepRate:2e-8,degradationRate:2e-6}});
}
function edgeList(solver){
 let len=0;const edges=solver.edges.map(e=>{const l=e.length||Math.hypot(e.to[0]-e.from[0],e.to[1]-e.from[1]);len+=l;return {from:e.from.slice(),to:e.to.slice(),lengthMm:l};});
 return {edges,lengthMm:len};
}
function parkActive(id){const ent=active.get(id);if(!ent)return;parked.set(id,{seed:ent.seed,snapshot:JSON.stringify(ent.solver.snapshot())});active.delete(id);}
function updateFine(camera,dt){
 const f=lod.capture().field;
 if(!camera){for(const id of Array.from(active.keys()))parkActive(id);return {visibleIds:[],prefetchIds:[],refined:[],cacheSize:0};}
 const {visible,prefetch}=cameraView(camera,f);
 for(const id of Array.from(active.keys()))if(!prefetch.has(id))parkActive(id);
 for(const crack of f.cracks){
  if(!prefetch.has(crack.id))continue;
  let ent=active.get(crack.id);
  if(!ent){
   const stress=lod.currentStress(crack);
   if(parked.has(crack.id)){const p=parked.get(crack.id);parked.delete(crack.id);ent={seed:p.seed,solver:CrackLabV4.restore(JSON.parse(p.snapshot))};}
   else ent={seed:makeSeed(crack.id),solver:makeSolver(crack,stress,makeSeed(crack.id))};
   active.set(crack.id,ent);
  }
  const stress=lod.currentStress(crack);
  ent.solver.setLoad({farField:stress});
  if(dt>0)ent.solver.step(dt);
 }
 const fineStates=[];
 for(const [id,ent] of active){
  const {edges,lengthMm}=edgeList(ent.solver);
  fineStates.push({id,localSeed:ent.seed,edgeCount:edges.length,lengthMm,centerDistMm:0,
   localStatus:edges.length?'preferred-energy-evolving':'preferred-waiting-damage',visible:visible.has(id),edges});
 }
 const refined=fineStates.filter(x=>x.visible);
 return {visibleIds:Array.from(visible),prefetchIds:Array.from(prefetch),refined,fineStates,cacheSize:active.size};
}
async function handle(msg){
 if(!msg||typeof msg.cmd!=='string')throw Error('missing cmd');
 if(msg.cmd==='init'){
  lod=createFullTunnel(config,{seed:42,localSteps:3,seedAttempts:4,demoAnchor:true});time=0;active.clear();parked.clear();
  const start=Number(msg.startSeconds||0);if(start>0){lod.advanceTo(start);time=start;}
  return payloadFor(lod.capture());
 }
 if(!lod)throw Error('not initialized');
 if(msg.cmd==='tick'){
  const dt=Number(msg.seconds||0);if(!Number.isFinite(dt)||dt<0)throw Error('invalid tick');
  if(dt>0){const target=Math.min(86400,time+dt);if(target>time){lod.advanceTo(target);time=target;}}
  const update=updateFine(msg.camera||null,dt),out=payloadFor(lod.capture());
  out.visibleIds=update.visibleIds;out.prefetchIds=update.prefetchIds;out.refined=update.refined;out.fineStates=update.fineStates;
  out.cacheSize=update.cacheSize;out.parkedSize=parked.size;out.visibleCount=update.visibleIds.length;
  return out;
 }
 if(msg.cmd==='observe'){ // compatibility: tick=0 window update only
  const update=updateFine(msg.camera||null,0),out=payloadFor(lod.capture());
  out.visibleIds=update.visibleIds;out.prefetchIds=update.prefetchIds;out.refined=update.refined;out.fineStates=update.fineStates;out.cacheSize=update.cacheSize;return out;
 }
 if(msg.cmd==='release'){updateFine(null,0);return {ok:true,time,cacheSize:0,parkedSize:parked.size};}
 if(msg.cmd==='stats')return {ok:true,time,cacheSize:active.size,parkedSize:parked.size};
 throw Error('unknown cmd '+msg.cmd);
}
let queue=Promise.resolve();
const rl=readline.createInterface({input:process.stdin,terminal:false});
rl.on('line',line=>{queue=queue.then(async()=>{
 try{const msg=JSON.parse(line);const out=await handle(msg);if(msg.req)out.req=msg.req;reply(out);}
 catch(e){const out={ok:false,error:String(e.message||e)};try{const m=JSON.parse(line);if(m.req)out.req=m.req;}catch{}reply(out);}
});});
