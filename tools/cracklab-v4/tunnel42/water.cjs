'use strict';
const {number}=require('./grid.cjs');
const sum=a=>a.reduce((s,x)=>s+x,0);
function makeWater(g,o={}){
 const n=g.cells.length,V=new Float64Array(n),rhoG=number(o.rhoG??9810,1,1e6,'rhoG');
 const V0=number(o.noPressureDepthM??.001,0,1,'noPressureDepthM')*g.cellArea;
 const C=number(o.storagePerArea??.003,1e-8,1,'storagePerArea')*g.cellArea;
 const mode=o.initial?.kind??'dry';
 if(mode==='volume'){
  if(!Array.isArray(o.initial.values)||o.initial.values.length!==n)throw Error('one initial volume per water cell is required');
  V.set(o.initial.values.map(x=>number(x,0,1e10,'initial volume')));
 }else if(mode==='head'){
  const head=number(o.initial.headM,-1e6,1e6,'initial total head');
  for(const c of g.cells)if(head>=c.y)V[c.id]=V0+C*(head-c.y);
 }else if(mode!=='dry')throw Error('initial.kind must be dry, volume or head');
 const drains=(o.drains??[]).map(d=>outlet(d,false));
 const ends=(o.ends??[]).flatMap(e=>{
  if(e.end!=='start'&&e.end!=='finish')throw Error('end boundary must be start or finish');
  return Array.from({length:g.sectors},(_,j)=>outlet({...e,cell:g.id(e.end==='start'?0:g.spans-1,j),conductance:e.conductance/g.sectors},true));
 });
 function outlet(d,boundary){
  const i=d.cell??g.cellAt(d.z,d.theta);
  if(!Number.isInteger(i)||i<0||i>=n)throw Error('invalid drain/boundary cell');
  return {i,head:number(d.headM,-1e6,1e6,'outlet head'),conductance:number(d.conductance,0,100,'outlet conductance'),
    capacity:number(d.capacity??1e9,0,1e9,'outlet capacity'),boundary};
 }
 const edge=[];
 for(const c of g.cells){
  edge.push([c.id,g.id(c.r,c.j+1),g.dz/g.ds]);
  if(c.r+1<g.spans)edge.push([c.id,g.id(c.r+1,c.j),g.ds/g.dz]);
 }
 const couplings=new Float64Array(edge.length),diagonal=new Float64Array(n),head=new Float64Array(n);
 const totals={source:0,drain:0,boundaryIn:0,boundaryOut:0,initial:sum(V),substeps:0};
 const last={source:new Float64Array(n),drain:new Float64Array(n),neighbor:new Float64Array(n),boundary:new Float64Array(n)};
 const amounts={source:0,drain:0,boundaryIn:0,boundaryOut:0};
 const out=new Float64Array(n), available=new Float64Array(n), net=new Float64Array(n), flux=new Float64Array(edge.length), outletFlux=new Float64Array(drains.length+ends.length);
 const outlets=drains.concat(ends);
 function advance(dt,env){
   number(dt,1e-10,1e10,'water dt');diagonal.set(env.sourceG);
   for(let k=0;k<edge.length;k++){
    const [i,j,f]=edge[k],a=env.conductivity[i],b=env.conductivity[j];
    couplings[k]=a+b?2*a*b/(a+b)*f:0;diagonal[i]+=couplings[k];diagonal[j]+=couplings[k];
   }
   for(const d of outlets)diagonal[d.i]+=d.conductance*(d.boundary?1:env.drainFactor[d.i]);
   let stiffness=0;for(const x of diagonal)stiffness=Math.max(stiffness,x);
   const steps=Math.max(1,Math.ceil(dt*stiffness/(.45*C)));
   if(steps>100000)throw Error('water step too large for explicit stability budget');
   const h=dt/steps;
   for(const a of Object.values(last))a.fill(0);
   for(const k of Object.keys(amounts))amounts[k]=0;
   for(let s=0;s<steps;s++){
    out.fill(0);net.fill(0);
    for(let i=0;i<n;i++){
     head[i]=g.cells[i].y+Math.max(0,V[i]-V0)/C;
     const q=env.sourceG[i]*Math.max(0,env.externalHeadM[i]-head[i]);
     last.source[i]+=q*h;amounts.source+=q*h;net[i]=q;
    }
    for(let k=0;k<edge.length;k++){
     const [i,j]=edge[k],q=couplings[k]*(head[i]-head[j]);flux[k]=q;
     if(q>0)out[i]+=q;else out[j]-=q;
    }
    for(let k=0;k<outlets.length;k++){
     const d=outlets[k],f=d.boundary?1:env.drainFactor[d.i];
     const q=Math.max(d.boundary?-d.capacity:0,Math.min(d.capacity*f,d.conductance*f*(head[d.i]-d.head)));
     outletFlux[k]=q;if(q>0)out[d.i]+=q;
    }
    for(let i=0;i<n;i++)available[i]=out[i]?Math.min(1,V[i]/(out[i]*h)):1;
    for(let k=0;k<edge.length;k++){
     const [i,j]=edge[k],q=flux[k]*(flux[k]>0?available[i]:available[j]);
     net[i]-=q;net[j]+=q;last.neighbor[i]-=q*h;last.neighbor[j]+=q*h;
    }
    for(let k=0;k<outlets.length;k++){
     const d=outlets[k],q=outletFlux[k]*(outletFlux[k]>0?available[d.i]:1);net[d.i]-=q;
     if(d.boundary){last.boundary[d.i]-=q*h;if(q<0)amounts.boundaryIn-=q*h;else amounts.boundaryOut+=q*h;}
     else{last.drain[d.i]+=q*h;amounts.drain+=q*h;}
    }
    for(let i=0;i<n;i++){
     const next=V[i]+net[i]*h;
     if(!Number.isFinite(next)||next<-1e-12*Math.max(1,V[i]))throw Error(`invalid negative water storage at cell ${i}`);
     V[i]=next<0?0:next; // floating-point roundoff only; all physical outflow shares the limiter above
    }
   }
   for(const k of Object.keys(amounts))totals[k]+=amounts[k];
   totals.substeps+=steps;
   for(const a of Object.values(last))for(let i=0;i<n;i++)a[i]/=dt;
 }
 function pressure(){return Float64Array.from(V,x=>rhoG*Math.max(0,x-V0)/C);}
 function snapshot(){
  const storage=sum(V),error=totals.initial+totals.source+totals.boundaryIn-totals.drain-totals.boundaryOut-storage;
  const scale=Math.max(1e-15,totals.initial+totals.source+totals.boundaryIn);
  return {volumeM3:Array.from(V),pressurePa:Array.from(pressure()),lastRatesM3s:Object.fromEntries(Object.entries(last).map(([k,v])=>[k,Array.from(v)])),
   balance:{...totals,storage,error,relativeError:Math.abs(error)/scale},initialMode:mode,capacityM3:V0,storagePerHeadM3PerM:C,rhoG};
 }
 function restore(s){
  if(!s||s.volumeM3?.length!==n||s.capacityM3!==V0||s.storagePerHeadM3PerM!==C||s.rhoG!==rhoG)throw Error('water snapshot mismatch');
  for(const v of s.volumeM3)if(!Number.isFinite(v)||v<0)throw Error('invalid snapshot volume');
  for(const k of Object.keys(totals))if(!Number.isFinite(s.balance?.[k])||s.balance[k]<0)throw Error('invalid snapshot balance');
  for(const [k,a] of Object.entries(last))if(s.lastRatesM3s?.[k]?.length!==n||s.lastRatesM3s[k].some(v=>!Number.isFinite(v)))throw Error('invalid snapshot flow');
  V.set(s.volumeM3);for(const k of Object.keys(totals))totals[k]=s.balance[k];for(const [k,a] of Object.entries(last))a.set(s.lastRatesM3s[k]);
 }
 // Transaction checkpoint for the coupled driver; keep the public, validated JSON format separate.
 function checkpoint(){return {volume:V.slice(),totals:{...totals},last:Object.fromEntries(Object.entries(last).map(([k,v])=>[k,v.slice()]))};}
 function rollback(s){V.set(s.volume);Object.assign(totals,s.totals);for(const [k,a] of Object.entries(last))a.set(s.last[k]);}
 return {advance,pressure,snapshot,restore,checkpoint,rollback};
}
module.exports={makeWater};
