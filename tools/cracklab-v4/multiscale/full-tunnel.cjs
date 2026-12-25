'use strict';
const {createTunnel}=require('../tunnel42/tunnel.cjs');
const {solveStructure}=require('../tunnel42/structure.cjs');
const {wallStress}=require('../tunnel42/wall.cjs');
const {arc}=require('../tunnel42/grid.cjs');
const {CrackLabV4}=require('../v4-core.js');
// The local fine solver above is the exact preferred v4-core.js at commit 1ea8f3e.
// Do not add fracture-path constraints here. Coarse crack data only gates and seeds which
// local blocks are materialized; local cracks keep their preferred deterministic morphology.

function cameraView(camera, field) {
 if (!camera) return {visible:new Set(),prefetch:new Set()};
 const z=Number(camera.z),theta=Number(camera.theta),range=Number(camera.rangeM??2),half=Number(camera.halfAngleRad??Math.PI/3),look=Number(camera.lookaheadM??0);
 if(![z,theta,range,half,look].every(Number.isFinite)||range<=0||half<=0||half>Math.PI)throw Error('invalid camera');
 const visible=new Set(),prefetch=new Set(),mx=range+Math.max(0,look),mh=half+Math.max(0,look)/Math.max(1,range)*.15;
 for(const crack of field.cracks)for(const seg of crack.segments)for(const [sz,st] of [seg.from,seg.to]){
  const dz=Math.abs(sz-z),da=Math.abs(arc(st,theta));if(dz<=range&&da<=half)visible.add(crack.id);if(dz<=mx&&da<=mh)prefetch.add(crack.id);
 }
 return {visible,prefetch};
}

function refinePreferred(crack,meta,opts={}) {
 const localSteps=opts.localSteps??3,stress=meta.stressMPa.slice();
 const code=(crack.id.match(/\d+/)||['0'])[0];
 const base=((opts.seed??42) ^ Math.imul(Number(code)+1,2654435761))>>>0;
 let last=null;
 for(let attempt=0;attempt<(opts.seedAttempts??8);attempt++){
  const raw=(base+attempt*101)>>>0,seed=raw>2147483647?raw-4294967296:raw;
  const local=new CrackLabV4({seed,frac:opts.frac??34,pressure:0,farField:stress,pathPolicy:'energy',maxSeeds:1,branch:true,nonlocal:true});
  for(let i=0;i<localSteps;i++)local.step(1);
  const snap=local.snapshot();
  last={id:crack.id,localSeed:seed,seedAttempt:attempt,coarseBornS:meta.bornS,sourceStressMPa:stress,
   coarseDirectionRad:crack.segments[0].directionRad,localTimeS:snap.time,edges:snap.edges,
   edgeCount:snap.edges.length,lengthMm:snap.stats.lengthMm,stats:snap.stats,
   localStatus:snap.edges.length?'preferred-energy-refined':'no-crack-from-preferred'};
  if(snap.edges.length)return last;
 }
 return last;
}

function createFullTunnel(config,opts={}) {
 const tunnel=createTunnel(config,solveStructure);
 let latest=tunnel.capture(),lastTime=latest.time;
 const registry=new Map(), cache=new Map();
 const stats={materializations:0,cacheHits:0,releases:0,noLocalCrack:0,localMs:0};
 function rememberNewCracks(snap){
  for(const crack of snap.field.cracks){
   if(registry.has(crack.id))continue;
   const seg=crack.segments[0],cell=tunnel.grid.cells[seg.cell];
   const stress=wallStress(tunnel.grid,snap.structure,cell.z,cell.theta);
   registry.set(crack.id,{id:crack.id,bornS:seg.bornS??crack.bornS,sourceCell:seg.cell,z:cell.z,theta:cell.theta,
    stressMPa:stress,directionRad:seg.directionRad});
  }
 }
 rememberNewCracks(latest);
 function advanceTo(seconds){
  const target=Number(seconds);if(!Number.isFinite(target)||target<=lastTime)throw Error('advanceTo needs a later time');
  // Step to the requested time; sample new cracks at their committed state so their
  // birth stress does not disappear when a later settlement/water event ends.
  const span=target-lastTime,steps=Math.max(1,Math.ceil(span/(opts.advanceChunkSeconds??1800)));
  for(let k=1;k<=steps;k++){latest=tunnel.advanceTo(lastTime+span*k/steps);rememberNewCracks(latest);}
  lastTime=target;return latest;
 }
 function coarseState(){
  const f=latest.field,n=f.damage.length;let max=0,sum=0,potential=0;
  for(let i=0;i<n;i++){const p=1-Math.exp(-Math.max(0,f.hazard[i]||0));max=Math.max(max,p);sum+=p;if(p>=.05)potential++;}
  return {time:f.time,cells:n,cracks:f.cracks.length,potentialCells:potential,maxModelProbability:max,meanModelProbability:sum/n,probabilityKind:'uncalibrated 1-exp(-hazard)'};
 }
 function release(){const n=cache.size;stats.releases+=n;cache.clear();return n;}
 function materialize(crack){
  const meta=registry.get(crack.id);if(!meta)throw Error('no registered birth stress for '+crack.id);
  const t0=performance.now();const result=refinePreferred(crack,meta,opts);stats.localMs+=performance.now()-t0;stats.materializations++;
  if(!result.edges.length)stats.noLocalCrack++;
  result.coarseRevision=crack.revision;result.coarseSignature=signature(crack);result.coarseSegments=crack.segments.map(s=>({from:s.from,to:s.to,cell:s.cell}));
  return result;
 }
 function signature(c){return c.segments.map(s=>s.from[0]+','+s.from[1]+';'+s.to[0]+','+s.to[1]).join('|');}
 function observeSync(camera){
  const f=latest.field;if(!camera){const released=release();return {time:f.time,coarseCracks:f.cracks.length,visibleIds:[],refined:[],released,cacheSize:0};}
  const {visible,prefetch}=cameraView(camera,f);
  for(const id of Array.from(cache.keys()))if(!prefetch.has(id)){cache.delete(id);stats.releases++;}
  const refined=[];
  for(const crack of f.cracks){
   if(!prefetch.has(crack.id))continue;
   let item=cache.get(crack.id);
   if(item&&item.coarseSignature===signature(crack)){stats.cacheHits++;if(visible.has(crack.id))refined.push(structuredClone(item));continue;}
   item=materialize(crack);cache.set(crack.id,item);if(visible.has(crack.id))refined.push(structuredClone(item));
  }
  return {time:f.time,coarseCracks:f.cracks.length,visibleIds:Array.from(visible),prefetchIds:Array.from(prefetch),refined,released:0,cacheSize:cache.size};
 }
 async function observe(camera){
  if(!camera)return observeSync(null);
  const f=latest.field,{visible,prefetch}=cameraView(camera,f),out={time:f.time,coarseCracks:f.cracks.length,visibleIds:Array.from(visible),prefetchIds:Array.from(prefetch),refined:[],released:0,cacheSize:0};
  for(const id of Array.from(cache.keys()))if(!prefetch.has(id)){cache.delete(id);stats.releases++;}
  for(const crack of f.cracks){
   if(!prefetch.has(crack.id))continue;
   let item=cache.get(crack.id);
   if(item&&item.coarseSignature===signature(crack)){stats.cacheHits++;if(visible.has(crack.id))out.refined.push(structuredClone(item));continue;}
   await new Promise(r=>setImmediate(r));item=materialize(crack);cache.set(crack.id,item);if(visible.has(crack.id))out.refined.push(structuredClone(item));
  }
  out.cacheSize=cache.size;return out;
 }
 function capture(){const snap=tunnel.capture();snap.lodRegistry=Array.from(registry.values()).map(x=>({...x,stressMPa:x.stressMPa.slice()}));return snap;}
 function restore(snap){const saved=snap.lodRegistry;tunnel.restore(snap);latest=tunnel.capture();lastTime=latest.time;registry.clear();cache.clear();
  if(Array.isArray(saved))for(const x of saved)registry.set(x.id,{...x,stressMPa:x.stressMPa.slice()});
  rememberNewCracks(latest);}
 return {grid:tunnel.grid,advanceTo,coarseState,observe,observeSync,capture,restore,get registry(){return Array.from(registry.values());},get cacheSize(){return cache.size;},get stats(){return {...stats};}};
}
module.exports={createFullTunnel,refinePreferred,cameraView};
