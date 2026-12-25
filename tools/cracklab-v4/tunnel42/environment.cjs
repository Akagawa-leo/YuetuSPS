'use strict';
const {arc,number}=require('./grid.cjs');
const kinds={surcharge:'Pa',softening:'fraction',void:'m',settlement:'m',waterRise:'m',clog:'fraction'};
function smooth(q){q=Math.min(1,Math.max(0,q));return q*q*(3-2*q);}
function timing(e,t){if(t<e.start||t>=e.end)return 0;return Math.min(e.rise?smooth((t-e.start)/e.rise):1,e.fall?smooth((e.end-t)/e.fall):1);}
function generator(seed){let v=seed>>>0;return ()=>((v=(Math.imul(1664525,v)+1013904223)>>>0)/4294967296);}
function waves(seed){let r=generator(seed);return Array.from({length:5},()=>[r()*2*Math.PI,r()*2*Math.PI]);}
function wave(w,z,a,L){return w.reduce((s,q,k)=>s+Math.sin(Math.PI*(k+1)*z/L+q[0])*Math.cos((k%3+1)*a+q[1])/(k+1),0)/2.3;}
function makeEnvironment(g,options={},events=[]){
 const seed=number(options.seed??42,-2147483648,2147483647,'seed');if(!Number.isInteger(seed))throw Error('seed must be integer');
 const hetero=number(options.heterogeneity??.55,0,1,'heterogeneity');
 const rock=number(options.rockPressurePa??70000,0,1e8,'effective rock pressure');
 const aRock=number(options.rockAnisotropy??.1,0,1,'rockAnisotropy');
 const support=number(options.supportPaPerM??2e7,0,1e11,'support');
 const head0=number(options.externalHeadM??4,-1e6,1e6,'external head');
 const headGrade=number(options.headGrade??0,-10,10,'head grade');
 const source=number(options.sourcePerArea??3e-6,0,1,'sourcePerArea');
 const conductivity=number(options.layerConductivity??2e-5,0,1,'layerConductivity');
 const geology=waves(seed^0x1423ab), hydrology=waves(seed^0x6d23ab), flow=waves(seed^0x19a8cb);
 const unique=new Set();
 const prepared=events.map((entry,i)=>{
  const e={rise:0,fall:0,theta:0,...entry};
  if(!Object.hasOwn(kinds,e.type)||typeof e.id!=='string'||!e.id||unique.has(e.id))throw Error(`invalid event at index ${i}`);
  unique.add(e.id); if(e.unit!==kinds[e.type])throw Error(`${e.id}: expected ${kinds[e.type]}`);
  number(e.start,0,1e12,`${e.id}.start`);number(e.end,e.start+1e-8,1e12,`${e.id}.end`);
  number(e.rise,0,e.end-e.start,`${e.id}.rise`);number(e.fall,0,e.end-e.start,`${e.id}.fall`);
  if(e.rise+e.fall>e.end-e.start)throw Error(`${e.id}: rise and fall overlap`);
  number(e.z,0,g.length,`${e.id}.z`);number(e.theta,-1e6,1e6,`${e.id}.theta`);
  number(e.axialScale,1e-6,1e5,`${e.id}.axialScale`);number(e.arcScale,1e-6,1e5,`${e.id}.arcScale`);
  number(e.amplitude,0,e.unit==='fraction'?1:1e8,`${e.id}.amplitude`);
  return e;
 });
 function at(t){
   const active=prepared.map(e=>[e,timing(e,t)]).filter(([,h])=>h>0);
   const out={};
   for(const key of ['rockPressurePa','supportPaPerM','groundVerticalM','gapM'])out[key]=new Float64Array(g.nodeCount);
   for(const key of ['externalHeadM','sourceG','conductivity','drainFactor'])out[key]=new Float64Array(g.cells.length);
   const change=(z,a)=>{
     let over=0,soft=1,gap=0,settlement=0,water=0,drain=1;
     for(const [e,h] of active){
       const w=h*Math.exp(-.5*(((z-e.z)/e.axialScale)**2+((arc(a,e.theta)*g.outerRadius)/e.arcScale)**2));
       const v=e.amplitude*w;
       if(e.type==='surcharge')over+=v;
       else if(e.type==='softening')soft*=1-v;
       else if(e.type==='void')gap+=v;
       else if(e.type==='settlement')settlement-=v;
       else if(e.type==='waterRise')water+=v;
       else if(e.type==='clog')drain*=1-v;
     }return {over,soft,gap,settlement,water,drain};
   };
   for(let i=0;i<g.nodeCount;i++){
     const z=g.z[i],a=g.theta[i],v=change(z,a),u=wave(geology,z,a,g.length);
     out.rockPressurePa[i]=rock*(1+aRock*Math.cos(2*(a-(options.rockAngleRad??0))))+v.over;
     out.supportPaPerM[i]=support*Math.exp(hetero*u)*v.soft;
     out.groundVerticalM[i]=v.settlement;out.gapM[i]=v.gap;
   }
   for(const c of g.cells){
     const v=change(c.z,c.theta),u=wave(geology,c.z,c.theta,g.length),h=wave(hydrology,c.z,c.theta,g.length),f=wave(flow,c.z,c.theta,g.length);
     out.externalHeadM[c.id]=head0+headGrade*c.z+v.water;
     out.sourceG[c.id]=source*c.area*Math.exp(hetero*(.35*u+.65*h));
     out.conductivity[c.id]=conductivity*Math.exp(hetero*(.2*u+.8*f));
     out.drainFactor[c.id]=v.drain;
   }return out;
 }
 return {at,events:prepared,boundaries:[...new Set(prepared.flatMap(e=>[e.start,e.end,e.start+e.rise,e.end-e.fall]))].sort((a,b)=>a-b)};
}
module.exports={makeEnvironment};
