'use strict';
// Stateful JSON-lines process for Unity. Local fine states are advanced by the unchanged preferred v4-core.js.
const readline=require('readline');
const {createFullTunnel}=require('./full-tunnel.cjs');
const {CrackLabV4}=require('../v4-core.js');
function configFor(length){return {grid:{length,ringSpacing:Math.max(1,length/640),sectors:24,grade:.008},
 environment:{seed:17,heterogeneity:.9,rockPressurePa:70000,rockAnisotropy:.5,rockAngleRad:.5,supportPaPerM:2e8,externalHeadM:4,sourcePerArea:1e-5,layerConductivity:1e-4},
 // Uncalibrated demo: three localized ground-settlement loads, not preset crack positions.
 events:[[3,2.6],[10,3.5],[17,3]].map(([z,theta],i)=>({id:`settlement-${i}`,type:'settlement',unit:'m',start:0,end:21600,rise:1800,fall:1800,z:z*length/20,theta,axialScale:1.35,arcScale:2.3,amplitude:.045})),
 water:{initial:{kind:'head',headM:4}},structure:{precompressionM:.01},stepSeconds:900,
 globalDamage:{seed:42,damageSeconds:300,hazardRatePerSecond:.005,strengthMPa:12,damageThreshold:.55}};}
let lod=null,time=0;
const active=new Map();
const STEP_SECONDS=630, END_SECONDS=86400;
function reply(obj){process.stdout.write(JSON.stringify(obj)+'\n');}
function payloadFor(snap){
 const {length,spans,sectors,outerRadius}=lod.grid;
 const f=snap.field,camP=Array.from(f.hazard,h=>1-Math.exp(-Math.max(0,h||0)));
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
   // Search lighter heights at the true source mileage, never move along the tunnel.
   if(slot.z!==origin.z||used.has(slot.cell))continue;
   const d=Math.abs(slot.y-y);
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
  grid:{length,spans,sectors,outerRadius},
  probability:camP.map(p=>+p.toFixed(4)),candidates,demoAnchor:f.cracks.some(c=>c.demoAnchor),coreHash:'preferred-1ea8f3e',
  finished:time>=END_SECONDS};
}
function makeSeed(id){const code=(String(id).match(/\d+/)||['0'])[0];const raw=(42^Math.imul(Number(code)+1,2654435761))>>>0;return raw>2147483647?raw-4294967296:raw;}
function makeSolver(stress,seed){
 return new CrackLabV4({seed,frac:34,pressure:0,farField:stress,pathPolicy:'energy',maxSeeds:3,branch:true,nonlocal:true,maxSubstep:450,longTerm:{creep:true,degradation:true,creepRate:2e-8,degradationRate:2e-6}});
}
function edgeList(solver){
 let len=0;const edges=solver.edges.map(e=>{const l=e.length||Math.hypot(e.to[0]-e.from[0],e.to[1]-e.from[1]);len+=l;return {from:e.from.slice(),to:e.to.slice(),lengthMm:l};});
 return {edges,lengthMm:len};
}
// Shell order [hoop, axial, shear] -> fine grid [x=axial, y=hoop, xy].
// Unity already flips grid y to wall up; no additional shear sign flip here.
function toFineStress([hoop,axial,shear]){return [axial,hoop,shear];}
// Each local solver advances on the tunnel clock, starting at coarse birth (not at discovery by a camera).
function advanceFine(field){
 for(const crack of field.cracks){
  const stress=toFineStress(lod.currentStress(crack));
  let ent=active.get(crack.id);
  if(!ent){
   const seed=makeSeed(crack.id);
   ent={seed,solver:makeSolver(stress,seed),through:crack.bornS};
   active.set(crack.id,ent);
  }
  const dt=time-ent.through;
  if(dt>0){ent.solver.setLoad({farField:stress});ent.solver.step(dt);ent.through=time;}
 }
}
function advanceTo(target){
 while(time<target){
  const next=Math.min(target,time+STEP_SECONDS);
  const snap=lod.advanceTo(next);
  time=next;
  advanceFine(snap.field);
 }
}
function snapshot(){
 const out=payloadFor(lod.capture());
 const fineStates=[],refined=[];
 const displayIds=new Set(out.candidates.map(c=>c.crackId));
 for(const [id,ent] of active){
  const state={id,localSeed:ent.seed,edgeCount:ent.solver.edges.length,through:ent.through};
  fineStates.push(state);
  if(displayIds.has(id)&&state.edgeCount>0)refined.push({...state,...edgeList(ent.solver)});
 }
 return {...out,refined,fineStates,cacheSize:active.size};
}
async function handle(msg){
 if(!msg||typeof msg.cmd!=='string')throw Error('missing cmd');
 if(msg.cmd==='init'){
  const length=Number(msg.lengthM??20);
  if(!Number.isFinite(length)||length<16||length>16000)throw Error('invalid tunnel length');
  lod=createFullTunnel(configFor(length),{seed:42,localSteps:3,seedAttempts:4,demoAnchor:true});time=0;active.clear();
  const start=Number(msg.startSeconds??0);
  if(!Number.isFinite(start)||start<0)throw Error('invalid start');
  advanceFine(lod.capture().field);
  advanceTo(Math.min(END_SECONDS,start));
  return snapshot();
 }
 if(!lod)throw Error('not initialized');
 if(msg.cmd==='tick'){
  const dt=Number(msg.seconds??STEP_SECONDS);if(!Number.isFinite(dt)||dt<0)throw Error('invalid tick');
  advanceTo(Math.min(END_SECONDS,time+dt));
  return snapshot();
 }
 if(msg.cmd==='observe')return snapshot();
 if(msg.cmd==='stats')return {ok:true,time,cacheSize:active.size};
 throw Error('unknown cmd '+msg.cmd);
}
if(require.main===module){
 let queue=Promise.resolve();
 const rl=readline.createInterface({input:process.stdin,terminal:false});
 rl.on('line',line=>{queue=queue.then(async()=>{
  try{const msg=JSON.parse(line);const out=await handle(msg);if(msg.req)out.req=msg.req;reply(out);}
  catch(e){const out={ok:false,error:String(e.message||e)};try{const m=JSON.parse(line);if(m.req)out.req=m.req;}catch{}reply(out);}
 });});
}
module.exports={toFineStress};
