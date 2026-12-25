'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const {CrackLabV4}=require('../v4-core.js');
const angles=Array.from({length:13},(_,i)=>i*15),homogeneous=new Uint8Array(251*251);
function orientation(policy,degrees){
 const r=degrees*Math.PI/180,x=Math.cos(r),y=Math.sin(r);
 const s=new CrackLabV4({farField:[28*x*x,28*y*y,28*x*y],seed:42,materialGrid:homogeneous,crackDamage:.55,
  maxSeeds:1,branch:false,pathPolicy:policy,turnPenalty:.08});s.step(1);
 let error=0,len=0;for(const e of s.snapshot().edges){const dx=e.to[0]-e.from[0],dy=e.to[1]-e.from[1],l=Math.hypot(dx,dy);
  const d=(Math.atan2(dy,dx)*180/Math.PI+180)%180;let delta=Math.abs(d-(degrees+90)%180);error+=Math.min(delta,180-delta)*l;len+=l;}
 return error/len;
}
function shear(load){const s=new CrackLabV4({farField:[0,0,load],seed:42,materialGrid:homogeneous,crackDamage:.55,
 maxSeeds:1,branch:false,pathPolicy:'energy'});s.step(1);let sum=0,len=0;
 for(const e of s.snapshot().edges){const dx=e.to[0]-e.from[0],dy=e.to[1]-e.from[1],l=Math.hypot(dx,dy);
  let a=(Math.atan2(dy,dx)*180/Math.PI+180)%180;sum+=a*l;len+=l;}return sum/len;}
const report={angles:[]};
for(const a of angles){const legacy=orientation('legacy',a),energy=orientation('energy',a);report.angles.push({degrees:a,legacyErrorDeg:legacy,energyErrorDeg:energy});}
const mean=k=>report.angles.reduce((s,x)=>s+x[k],0)/angles.length;
report.direction={legacyMeanErrorDeg:mean('legacyErrorDeg'),energyMeanErrorDeg:mean('energyErrorDeg'),
 legacyMaxErrorDeg:Math.max(...report.angles.map(x=>x.legacyErrorDeg)),energyMaxErrorDeg:Math.max(...report.angles.map(x=>x.energyErrorDeg))};
assert(report.direction.energyMeanErrorDeg<report.direction.legacyMeanErrorDeg*.7);
assert(report.direction.energyMaxErrorDeg<report.direction.legacyMaxErrorDeg*.8);
const plus=shear(12),minus=shear(-12);report.mixedShear={positiveTangentDeg:plus,negativeTangentDeg:minus};
assert(Math.abs(plus-135)<8 && Math.abs(minus-45)<8);
function morphology(policy){const s=new CrackLabV4({seed:42,pressure:.15,pathPolicy:policy});const before=performance.now();s.step(3);
 const x=s.snapshot(),directions=new Set();let aggregateEnds=0;for(const e of x.edges){const dx=e.to[0]-e.from[0],dy=e.to[1]-e.from[1];
  directions.add(Math.round((Math.atan2(dy,dx)*180/Math.PI+180)%180));for(const p of [e.from,e.to])if(s.mat[p[1]*251+p[0]]===2)aggregateEnds++;}
 return {ms:performance.now()-before,edges:x.edges.length,lengthMm:x.stats.lengthMm,uniqueDirections:directions.size,aggregateEnds,damageMean:x.stats.meanDamage,stress:x.stress};}
const legacy=morphology('legacy'),energy=morphology('energy');
assert(energy.uniqueDirections>legacy.uniqueDirections&&energy.aggregateEnds>0);
let stressDelta=0;const initial=new CrackLabV4({seed:42,pressure:.15,pathPolicy:'energy'}).snapshot().stress;
for(let i=0;i<initial.length;i++)stressDelta=Math.max(stressDelta,Math.abs(energy.stress[i]-initial[i]));
assert(stressDelta>1e-4);
report.morphology={legacy:{...legacy,stress:undefined},energy:{...energy,stress:undefined},maxStressDifferenceMPa:stressDelta};
const a=new CrackLabV4({seed:42,pressure:.15,pathPolicy:'energy'}),b=new CrackLabV4({seed:42,pressure:.15,pathPolicy:'energy'});a.step(1.5);b.step(1.5);
assert.deepEqual(a.snapshot().edges,b.snapshot().edges);
const restored=CrackLabV4.restore(JSON.parse(JSON.stringify(a.snapshot())));a.step(.5);restored.step(.5);
assert.deepEqual(a.snapshot().edges,restored.snapshot().edges);
report.reproducibleAndRestored=true;report.performance={legacyMs:legacy.ms,energyMs:energy.ms,relativeTime:energy.ms/legacy.ms,config:{beamDepth:3,beamWidth:6,directions:0,note:'Directions are primitive integer vectors in [-5,5]'}};
const count=[];for(let y=-5;y<=5;y++)for(let x=-5;x<=5;x++)if((x||y)&&Math.max(Math.abs(x),Math.abs(y))<=5&&gcd(Math.abs(x),Math.abs(y))===1)count.push([x,y]);
function gcd(x,y){return y?gcd(y,x%y):x;}report.performance.config.directions=count.length;
fs.writeFileSync(path.join(__dirname,'..','validation','fracture-upgrade.json'),JSON.stringify(report,null,2));
console.log(JSON.stringify({direction:report.direction,shear:report.mixedShear,morphology:report.morphology,performance:report.performance},null,2));
