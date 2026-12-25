'use strict';
const fs=require('node:fs'),path=require('node:path');
const {CrackLabV4}=require('../v4-core.js');
const rate={creepRate:2e-8,degradationRate:2e-6,fatigueRate:2e-3};
const base={pressure:.12,maxSeeds:0,nonlocal:true,longTerm:rate};
function point(s,seconds){const x=s.snapshot();return {seconds,meanDamage:x.stats.meanDamage,degradation:x.stats.degradation,
 creepStrain:x.stats.creepMaxStrain||0,cycles:x.stats.fatigueCycles||0,energy:x.energies.totalDissipationNmm,
 converged:x.convergence.converged,residual:x.convergence.relativeResidual,rollbacks:x.convergence.rollbacks};}
function day(longTerm,macro){
 const s=new CrackLabV4({...base,longTerm:{...rate,...longTerm},maxSubstep:macro}),frames=[point(s,0)];
 for(let elapsed=0;elapsed<86400;){
  const end=Math.min(86400,Math.ceil((elapsed+1)/3600)*3600);
  for(let t=elapsed;t<end;t+=macro)s.step(macro);
  elapsed=end;frames.push(point(s,elapsed));
 }return frames;
}
function cycles(enabled){
 const s=new CrackLabV4({pressure:.10,maxSeeds:0,nonlocal:true,maxSubstep:3600,longTerm:{...rate,fatigue:enabled}}),frames=[point(s,0)];
 for(let day=1;day<=7;day++){
  s.setLoad({pressure:.08});s.step(43200);if(enabled)s.setLoad({pressure:.12});else s.setLoad({pressure:.10});
  s.step(43200);frames.push(point(s,day*86400));
 }return frames;
}
const start=performance.now();
const curves={off:day({},3600),creep:day({creep:true},3600),degrade:day({degradation:true},3600),both:day({creep:true,degradation:true},3600)};
const convergence=[300,900,3600].map(h=>{const frames=day({creep:true,degradation:true},h);return {macroSeconds:h,last:frames.at(-1),frames};});
for(let i=0;i<curves.both.length;i++)curves.both[i]=convergence[2].frames[i];
// Short interval reference with explicit per-second steps versus macro skip; compare same endpoint.
function short(macro){const s=new CrackLabV4({...base,longTerm:{...rate,creep:true,degradation:true},maxSubstep:macro});for(let t=0;t<600;t+=macro)s.step(macro);return point(s,600);}
const shortFine=short(1),shortMacro=short(60);
const cycle={off:cycles(false),on:cycles(true)};
const data={model:'V4.0 local 250mm prototype, long-term uncalibrated controls',scenario:{pressureMPa:.12,seed:42,region:'250×250 mm',durationDays:1,creepRatePerSecond:rate.creepRate,degradationRatePerSecond:rate.degradationRate},curves,convergence:convergence.map(x=>({macroSeconds:x.macroSeconds,last:x.last})),short:{fine:shortFine,macro60:shortMacro},cycle,elapsedMs:performance.now()-start,rssBytes:process.memoryUsage().rss};
fs.writeFileSync(path.join(__dirname,'demo-data.js'),'window.YUETU_LONGTERM='+JSON.stringify(data)+';\n');
fs.writeFileSync(path.join(__dirname,'validation.json'),JSON.stringify(data,null,2));
console.log(JSON.stringify({elapsedMs:data.elapsedMs,day:curves.both.at(-1),off:curves.off.at(-1),convergence:data.convergence,short:{fine:shortFine,macro60:shortMacro},cycles:cycle},null,2));
