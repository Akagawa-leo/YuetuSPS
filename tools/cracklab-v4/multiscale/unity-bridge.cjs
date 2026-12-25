'use strict';
// Stateful JSON-lines process for Unity. Local fine states are advanced by the unchanged preferred v4-core.js.
const readline=require('readline');
const {createFullTunnel}=require('./full-tunnel.cjs');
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
 const f=snap.field,spans=20,sectors=24,camP=Array.from(f.hazard,h=>1-Math.exp(-Math.max(0,h||0)));
 const candidates=[],used=new Set();
 // Right-side sectors map to separate heights on the scene's flat decal plane.
 const slots=lod.grid.cells.map((c,i)=>({cell:i,z:c.z,theta:c.theta,y:4.25-(i%sectors-5)*.85,probability:camP[i]}))
  .filter(c=>c.cell%sectors>=4&&c.cell%sectors<=7&&c.probability<=.82);
 for(const crack of f.cracks){
  const first=crack.segments[0],src=first.cell,origin=lod.grid.cells[src];
  const theta=Math.atan2(Math.sin(origin.theta-Math.PI/2),Math.cos(origin.theta-Math.PI/2));
  const y=4.25-Math.max(-1,Math.min(2,theta*4))*.85;
  let best=null,distance=Infinity;
  for(const slot of slots){
   if(used.has(slot.cell))continue;
   const d=Math.hypot(slot.z-origin.z,slot.y-y);
   if(d<distance){best=slot;distance=d;}
  }
  if(!best)continue; // Keep the coarse crack but do not display it in a dark slot.
  used.add(best.cell);
  // Translate the real coarse initiation segment to this display slot. No fine solver is needed.
  const dz=first.to[0]-first.from[0],dtheta=first.to[1]-first.from[1];
  const dy=-Math.atan2(Math.sin(dtheta),Math.cos(dtheta))*lod.grid.outerRadius;
  candidates.push({...best,crackId:crack.id,sourceCell:src,shifted:best.cell!==src,
   coarseEdges:[{from:[-dz/2,-dy/2],to:[dz/2,dy/2]}]});
 }
 const s=lod.coarseState();
 return {ok:true,time,coarseCells:s.cells,coarseCracks:s.cracks,potentialCells:s.potentialCells,
  meanModelProbability:s.meanModelProbability,maxModelProbability:s.maxModelProbability,
  grid:{length:20,spans:20,sectors:24,outerRadius:lod.grid.outerRadius},
  probability:camP.map(p=>+p.toFixed(4)),candidates,demoAnchor:f.cracks.some(c=>c.demoAnchor),coreHash:'preferred-1ea8f3e',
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
function updateFine(camera,dt,field,candidates=[]){
 if(!camera){for(const id of Array.from(active.keys()))parkActive(id);return {visibleIds:[],prefetchIds:[],refined:[],fineStates:[],cacheSize:0};}
 const anchors=new Map(candidates.map(c=>[c.crackId,c]));
 const focus=anchors.get(camera.focusId),z=focus?focus.z:camera.z;
 const visible=new Set(),prefetch=new Set();
 for(const c of candidates){
  const distance=Math.abs(c.z-z);
  if(distance<=camera.rangeM)visible.add(c.crackId);
  if(distance<=camera.rangeM+camera.lookaheadM)prefetch.add(c.crackId);
 }
 for(const id of Array.from(active.keys()))if(!prefetch.has(id))parkActive(id);
 for(const crack of field.cracks){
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
  fineStates.push({id,anchor:anchors.get(id),localSeed:ent.seed,edgeCount:edges.length,lengthMm,centerDistMm:0,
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
  const snap=lod.capture(),out=payloadFor(snap),update=updateFine(msg.camera||null,dt,snap.field,out.candidates);
  out.visibleIds=update.visibleIds;out.prefetchIds=update.prefetchIds;out.refined=update.refined;out.fineStates=update.fineStates;
  out.cacheSize=update.cacheSize;out.parkedSize=parked.size;out.visibleCount=update.visibleIds.length;
  return out;
 }
 if(msg.cmd==='observe'){ // compatibility: tick=0 window update only
  const snap=lod.capture(),out=payloadFor(snap),update=updateFine(msg.camera||null,0,snap.field,out.candidates);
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
