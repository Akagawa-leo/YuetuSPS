'use strict';
const fs=require('node:fs'),path=require('node:path');
const {createTunnel}=require('../tunnel42/tunnel.cjs');
const {solveStructure}=require('../tunnel42/structure.cjs');
const {wallStress}=require('../tunnel42/wall.cjs');
const {CrackLabV4}=require('../v4-core.js');
const HOUR=3600,HOURS=24;
const rates={creepRate:2e-8,degradationRate:2e-6};
const grid={length:6,ringSpacing:.5,sectors:24,grade:.008};
const events=[
 {id:'settlement',type:'settlement',unit:'m',start:0,end:86400,rise:3600,fall:3600,z:4,theta:3.5,axialScale:1.2,arcScale:4,amplitude:.045},
 {id:'water-rise',type:'waterRise',unit:'m',start:7200,end:60000,rise:3600,fall:3600,z:2,theta:2.2,axialScale:1.5,arcScale:3,amplitude:5}
];
const environment={seed:17,heterogeneity:.9,rockPressurePa:70000,rockAnisotropy:.5,rockAngleRad:.5,supportPaPerM:2e8,externalHeadM:3,sourcePerArea:2e-5,layerConductivity:1e-4};
const tunnelConfig={grid,environment,events,water:{initial:{kind:'head',headM:4}},structure:{precompressionM:.01},stepSeconds:900,physicalSecondsPerVirtualSecond:1,
 globalDamage:{seed:42,damageSeconds:1,hazardRatePerSecond:1,strengthMPa:2.5}};
const wallLocations=[
 {id:'W1',z:4,theta:3.7},
 {id:'W2',z:1,theta:2.4},
 {id:'W3',z:1.5,theta:4.2},
 {id:'W4',z:2.5,theta:4.5}
];
const principal=sig=>{const [sx,sy,xy]=sig,d=(sx-sy)/2,r=Math.hypot(d,xy),s1=(sx+sy)/2+r,s2=(sx+sy)/2-r;return {s1,s2,normalDeg:.5*Math.atan2(2*xy,sx-sy)*180/Math.PI};};
const meanTurn=(dir,len)=>{const vx=dir.reduce((s,a,i)=>s+Math.cos(a*Math.PI/180)*len[i],0),vy=dir.reduce((s,a,i)=>s+Math.sin(a*Math.PI/180)*len[i],0);return Math.atan2(vy,vx)*180/Math.PI;};
function summarize(solver,sig){
 const s=solver.snapshot();const dirs=[],lens=[];let length=0;for(const e of s.edges){const dx=e.to[0]-e.from[0],dy=e.to[1]-e.from[1],l=Math.hypot(dx,dy);length+=l;dirs.push(((Math.atan2(dy,dx)*180/Math.PI+180)%180));lens.push(l);}
 const expected=((principal(sig).normalDeg+90)%180+180)%180;let err=0;for(let i=0;i<dirs.length;i++){let delta=Math.abs(dirs[i]-expected);delta=Math.min(delta,180-delta);err+=delta*lens[i];}
 const unique=new Set(dirs.map(x=>Math.round(x/5)*5));
 return {edges:s.edges.length,roots:s.stats.roots,branches:s.stats.branches,lengthMm:length,meanDamage:s.stats.meanDamage,degradation:s.stats.degradation,creepMaxStrain:s.stats.creepMaxStrain,
  meanTangentDeg:dirs.length?meanTurn(dirs,lens):null,expectedTangentDeg:expected,lengthWeightedErrorDeg:length?err/length:null,uniqueDirections5Deg:unique.size,converged:s.convergence.converged,relativeResidual:s.convergence.relativeResidual};
}
function local(initialSig,pathPolicy='energy'){
 return new CrackLabV4({seed:42,farField:initialSig,pathPolicy,maxSeeds:3,branch:true,nonlocal:true,maxSubstep:HOUR,longTerm:{creep:true,degradation:true,...rates}});
}
function run(){
 const start=performance.now(),tunnel=createTunnel(tunnelConfig,solveStructure);
 const tunnels=[];let current=tunnel.capture();tunnels.push(current);
 for(let hour=1;hour<=HOURS;hour++){current=tunnel.advanceTo(hour*HOUR);tunnels.push(current);}
 const peak=tunnels.find(x=>x.time===10800)||current;
 const wallStressAt=(snap,w)=>wallStress(tunnel.grid,snap.structure,w.z,w.theta);
 const peakStress=wallLocations.map(w=>wallStressAt(peak,w));
 const finalStress=wallLocations.map(w=>wallStressAt(current,w));
 // B: fixed non-uniform stress sampled at peak, all walls see different tensors, held constant for 24 h.
 const B=wallLocations.map((w,i)=>{const sol=local(peakStress[i]);for(let h=0;h<HOURS;h++)sol.step(HOUR);return {id:w.id,sig:peakStress[i],...summarize(sol,peakStress[i])};});
 // C: hourly structural tensor update, preserving crack state and re-solving at each new load.
 const C=wallLocations.map((w,i)=>{
  const sol=local(wallStressAt(tunnels[0],w));const timeline=[];
  for(let h=1;h<=HOURS;h++){
   const next=wallStressAt(tunnels[h],w);sol.step(HOUR);sol.setLoad({farField:next});
   const frame=sol.snapshot();
   timeline.push({hour:h,edges:frame.edges.map(e=>[e.from,e.to]),edgeCount:frame.edges.length,lengthMm:frame.stats.lengthMm,stress:next,meanDamage:frame.stats.meanDamage});
  }
  return {id:w.id,peakSig:peakStress[i],finalSig:wallStressAt(tunnels[HOURS],w),timeline,...summarize(sol,peakStress[i])};
 });
 // A: original uniform V4.0 macro pressure, same long-term controls and upgraded beam solver.
 const aSolver=local([0,0,0]);aSolver.setLoad({pressure:.12,farField:null});for(let h=0;h<HOURS;h++)aSolver.step(HOUR);
 const A={sig:[.12,-.12,0],...summarize(aSolver,[16.10293,3.018929,-.312994])};
 // D: A/B/C full tunnel field: autonomous coarse damage/cracks driven by spatially varying structure.
 const D={coarseFieldAtHours:[1,3,6,12,24].map(h=>{const f=tunnels[h].field;return {hour:h,cracks:f.cracks.length,segments:f.cracks.reduce((n,c)=>n+c.segments.length,0),meanDamage:f.damage.reduce((a,b)=>a+b,0)/f.damage.length,stressMPa:Math.max(...f.stressMPa)};}),waterBalance:current.water.balance,structureFinal:{maxRadialM:Math.max(...current.structure.radialM.map(Math.abs)),converged:current.structure.converged},retries:current.retries};
 const wallTable=wallLocations.map((w,i)=>{const p=principal(peakStress[i]),pf=principal(finalStress[i]);return {id:w.id,z:w.z,theta:w.theta,peakStressMPa:peakStress[i],peakDiameterDeg:p.normalDeg,peakPrincipalMPa:[p.s1,p.s2],finalStressMPa:finalStress[i],finalNormalDeg:pf.normalDeg};});
 const fieldDirs=new Set();let fieldLen=0;for(const crack of current.field.cracks)for(const e of crack.segments){const dz=e.to[0]-e.from[0],ds=(e.to[1]-e.from[1])*tunnel.grid.outerRadius;fieldDirs.add(Math.round((Math.atan2(ds,dz)*180/Math.PI+180)%180/5)*5);fieldLen+=Math.hypot(ds,dz);}
 D.finalFieldDirections={uniqueDirections5Deg:fieldDirs.size,lengthM:fieldLen,edges:current.field.cracks.reduce((n,c)=>n+c.segments.length,0)};
 const fieldMap={time:peak.time,thetaDeg:Array.from(tunnel.grid.theta,x=>x*180/Math.PI),zM:Array.from(tunnel.grid.z),innerHoopPa:peak.structure.innerHoopPa,innerAxialPa:peak.structure.innerAxialPa,innerShearPa:peak.structure.innerShearPa};
 const report={version:1,scenario:{grid,environment,events,wallLocations,durationHours:HOURS,macroStepSeconds:HOUR,hazardRate:rates},wallTable,fieldMap,A,B,C,D,performance:{elapsedMs:performance.now()-start,rssBytes:process.memoryUsage().rss}};
 return report;
}
if(require.main===module){const r=run();fs.writeFileSync(path.join(__dirname,'coupled-results.json'),JSON.stringify(r,null,2));console.log(JSON.stringify({wallTable:r.wallTable,A:{edges:r.A.edges,length:r.A.lengthMm,error:r.A.lengthWeightedErrorDeg},B:r.B.map(x=>({id:x.id,edges:x.edges,length:x.lengthMm,error:x.lengthWeightedErrorDeg,dir:x.meanTangentDeg,unique:x.uniqueDirections5Deg})),C:r.C.map(x=>({id:x.id,edges:x.edges,length:x.lengthMm,error:x.lengthWeightedErrorDeg,dir:x.meanTangentDeg,unique:x.uniqueDirections5Deg})),D:r.D,performance:r.performance},null,2));}
module.exports={run,HOURS,HOUR};
