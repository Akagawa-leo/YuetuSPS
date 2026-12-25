'use strict';
// Local JSON-lines process used by Unity. The preferred v4-core.js is imported unchanged.
const readline=require('readline');
const {createFullTunnel}=require('./full-tunnel.cjs');
const config={grid:{length:20,ringSpacing:1,sectors:24,grade:.008},
 environment:{seed:17,heterogeneity:.9,rockPressurePa:70000,rockAnisotropy:.5,rockAngleRad:.5,supportPaPerM:2e8,externalHeadM:4,sourcePerArea:1e-5,layerConductivity:1e-4},
 events:[{id:'settle',type:'settlement',unit:'m',start:0,end:21600,rise:1800,fall:1800,z:8,theta:3.5,axialScale:2.5,arcScale:4,amplitude:.045}],
 water:{initial:{kind:'head',headM:4}},structure:{precompressionM:.01},stepSeconds:900,
 globalDamage:{seed:42,damageSeconds:1,hazardRatePerSecond:2,strengthMPa:4}};
let lod=null,time=0;
function reply(obj){process.stdout.write(JSON.stringify(obj)+'\n');}
function coarsePayload(){
 const snap=lod.capture(),f=snap.field,cands=lod.detectCandidates(),s=lod.coarseState();
 return {ok:true,time,coarseCells:s.cells,coarseCracks:s.cracks,potentialCells:s.potentialCells,
  meanModelProbability:s.meanModelProbability,maxModelProbability:s.maxModelProbability,
  grid:{length:20,spans:20,sectors:24,outerRadius:lod.grid.outerRadius},
  probability:Array.from(f.hazard,h=>+((1-Math.exp(-Math.max(0,h||0)))).toFixed(4)),
  candidates:(()=>{const seen=new Set(),out=[];for(const c of cands){const id=c.crackId||'';if(!id||seen.has(id))continue;seen.add(id);const crack=f.cracks.find(x=>x.id===id),seg=crack&&crack.segments&&crack.segments[0];out.push({cell:c.cell,z:seg?(seg.from[0]+seg.to[0])/2:c.z,theta:seg?(seg.from[1]+seg.to[1])/2:c.theta,probability:c.probability,crackId:id});if(out.length>=12)break;}return out;})(),
  demoAnchor:f.cracks.some(c=>c.demoAnchor),coreHash:'preferred-1ea8f3e'};
}
async function handle(msg){
 if(!msg||typeof msg.cmd!=='string')throw Error('missing cmd');
 if(msg.cmd==='init'){
  lod=createFullTunnel(config,{seed:42,localSteps:3,seedAttempts:4,demoAnchor:true});time=0;lod.advanceTo(21600);time=21600;return coarsePayload();
 }
 if(!lod)throw Error('not initialized');
 if(msg.cmd==='advance'){
  const target=Math.min(86400,Number(msg.seconds));if(!Number.isFinite(target)||target<=time)throw Error('advance needs later seconds');
  lod.advanceTo(target);time=target;return coarsePayload();
 }
 if(msg.cmd==='observe'){
  const r=await lod.observe(msg.camera||null);
  return {ok:true,time,visibleIds:r.visibleIds||[],prefetchIds:r.prefetchIds||[],cacheSize:r.cacheSize||0,released:r.released||0,
   refined:(r.refined||[]).map(x=>({id:x.id,localSeed:x.localSeed,edgeCount:x.edgeCount,lengthMm:x.lengthMm,
    centerDistMm:x.centerDistMm||0,localStatus:x.localStatus,
    edges:x.edges.map(e=>({from:e.from.slice(),to:e.to.slice()}))}))};
 }
 if(msg.cmd==='stats')return {ok:true,time,cacheSize:lod.cacheSize,stats:lod.stats};
 throw Error('unknown cmd '+msg.cmd);
}
const rl=readline.createInterface({input:process.stdin,terminal:false});
let queue=Promise.resolve();
rl.on('line',line=>{queue=queue.then(async()=>{
 try{const msg=JSON.parse(line);const out=await handle(msg);if(msg.req)out.req=msg.req;reply(out);}
 catch(e){const out={ok:false,error:String(e.message||e)};try{const m=JSON.parse(line);if(m.req)out.req=m.req;}catch{}reply(out);}
});});
