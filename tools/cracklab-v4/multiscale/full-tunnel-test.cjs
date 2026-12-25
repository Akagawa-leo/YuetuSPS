'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto');
const {createFullTunnel}=require('./full-tunnel.cjs');
const PREFERRED_CORE_SHA256='789f99b53e6ead08ee3cfc3f6dce2eac437197606434e52e599eda16a506bdc4';
const config={grid:{length:20,ringSpacing:1,sectors:24,grade:.008},
 environment:{seed:17,heterogeneity:.9,rockPressurePa:70000,rockAnisotropy:.5,rockAngleRad:.5,supportPaPerM:2e8,externalHeadM:4,sourcePerArea:1e-5,layerConductivity:1e-4},
 events:[{id:'settle',type:'settlement',unit:'m',start:0,end:21600,rise:1800,fall:1800,z:8,theta:3.5,axialScale:2.5,arcScale:4,amplitude:.045}],
 water:{initial:{kind:'head',headM:4}},structure:{precompressionM:.01},stepSeconds:900,
 globalDamage:{seed:42,damageSeconds:1,hazardRatePerSecond:2,strengthMPa:4}};
(async()=>{
 const core=fs.readFileSync(path.join(__dirname,'..','v4-core.js'));
 const hash=crypto.createHash('sha256').update(core).digest('hex');
 assert.equal(hash,PREFERRED_CORE_SHA256,'the preferred v4-core.js must stay byte-identical');
 const t0=performance.now(),lod=createFullTunnel(config,{seed:42,localSteps:3,seedAttempts:4,demoAnchor:true}),off=createFullTunnel(config,{seed:42,demoAnchor:true});
 let scanResult=null;
 for(let t=1800;t<=21600;t+=1800){lod.advanceTo(t);off.advanceTo(t);scanResult=await lod.observe({z:(t/3600)*3,theta:.8,rangeM:2.8,halfAngleRad:.9,lookaheadM:2.5});}
 assert.deepEqual(lod.capture().field,off.capture().field,'camera must not alter coarse state');
 const coarse=lod.coarseState();assert.equal(coarse.cells,480);assert(coarse.cracks>0);
 const candidates=lod.detectCandidates();assert(candidates.length>0&&candidates.every(x=>x.probability>=.05));
 const demos=lod.capture().field.cracks.filter(c=>c.demoAnchor);assert.equal(demos.length,1);
 let target=null,r0=null;
 for(const c of lod.capture().field.cracks){
  const meta=lod.registry.find(x=>x.id===c.id),r=require('./full-tunnel.cjs').refinePreferred(c,meta,{seed:42,localSteps:3,seedAttempts:4});
  if(r.edges.length){target=c;r0=r;break;}
 }
 assert(target&&r0&&r0.edges.length>0,'at least one coarse crack should materialize with preferred core');
 const seg=target.segments[0],cam={z:(seg.from[0]+seg.to[0])/2,theta:seg.from[1],rangeM:3,halfAngleRad:1.1};
 await lod.observe(null);assert.equal(lod.cacheSize,0);
 const first=await lod.observe(cam),f1=first.refined.find(x=>x.id===target.id);assert(f1&&f1.edges.length>0);assert.equal(f1.localStatus,'preferred-energy-refined');
 const second=await lod.observe(cam),f2=second.refined.find(x=>x.id===target.id);assert.deepEqual(f2.edges,f1.edges);
 await lod.observe(null);assert.equal(lod.cacheSize,0);
 const revisit=await lod.observe(cam),f3=revisit.refined.find(x=>x.id===target.id);assert.deepEqual(f3.edges,f1.edges);
 assert.equal(f3.id,f1.id);assert.equal(f3.localSeed,f1.localSeed);
 const restored=createFullTunnel(config,{seed:42,localSteps:3,seedAttempts:4,demoAnchor:true});restored.restore(JSON.parse(JSON.stringify(lod.capture())));
 assert.deepEqual(restored.coarseState(),lod.coarseState());const rr=await restored.observe(cam);assert.deepEqual(rr.refined.find(x=>x.id===target.id).edges,f1.edges);
 const jumped=await lod.jumpTo((seg.from[0]+seg.to[0])/2,seg.from[1],3,1.1);assert(jumped.refined.some(x=>x.id===target.id));
 const data={demoAnchor:{id:demos[0].id,sourceCell:demos[0].sourceCell},candidateCount:candidates.length,topCandidates:candidates.slice(0,3),
  preferredCore:{commit:'1ea8f3e',fileSha256:hash,pathPolicy:'energy',unchanged:true},
  timeS:21600,gridCells:480,coarseCracks:coarse.cracks,potentialCells:coarse.potentialCells,
  maxModelProbability:coarse.maxModelProbability,meanModelProbability:coarse.meanModelProbability,
  testedCrack:{id:target.id,coarseBornS:r0.coarseBornS,localSeed:r0.localSeed,seedAttempt:r0.seedAttempt,
   localEdges:r0.edgeCount,localLengthMm:r0.lengthMm,localTimeS:r0.localTimeS,sourceStressMPa:r0.sourceStressMPa,crackCenter:r0.crackCenter,centerDistMm:r0.centerDistMm,
   coarseTangentialDeg:(r0.coarseDirectionRad*180/Math.PI+360)%180,
   edges:r0.edges.map(e=>({from:e.from,to:e.to})),coarseSegments:target.segments.map(e=>({from:e.from,to:e.to,cell:e.cell}))},
  coarseProbability:Array.from(lod.capture().field.hazard,h=>+((1-Math.exp(-Math.max(0,h)))).toFixed(4)),
  coarseCracksList:lod.capture().field.cracks.map(c=>({id:c.id,segments:c.segments.map(s=>({from:s.from,to:s.to}))})),
  cameraIndependence:true,releaseAndRevisitConsistent:true,snapshotRestore:true,
  stats:lod.stats,elapsedMs:performance.now()-t0};
 fs.writeFileSync(path.join(__dirname,'full-tunnel-validation.json'),JSON.stringify(data,null,2));
 console.log(JSON.stringify({coreUnchanged:true,hash,coarse:data.coarseCracks,target:data.testedCrack.id,
  localEdges:data.testedCrack.localEdges,lengthMm:data.testedCrack.localLengthMm,seed:data.testedCrack.localSeed,
  cameraIndependent:true,revisit:true,restore:true,stats:data.stats,elapsedMs:data.elapsedMs},null,2));
})().catch(e=>{console.error(e);process.exitCode=1;});
