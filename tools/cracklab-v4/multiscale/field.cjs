'use strict';
const {number,arc}=require('../tunnel42/grid.cjs');

// Coarse tensile damage on the entire outer-surface grid; the stress input is from the inner face.
// These parameters are demonstrator assumptions, not a calibrated crack probability model.
function makeField(g,o={}){
 const n=g.cells.length,seed=number(o.seed??42,-2147483648,2147483647,'field seed');
 if(!Number.isInteger(seed))throw Error('field seed must be an integer');
 const strength=number(o.strengthMPa??3.4,.01,1000,'strengthMPa');
 const tau=number(o.damageSeconds??12,.001,1e9,'damageSeconds');
 const onset=number(o.damageThreshold??.67,0,.99,'damageThreshold');
 const rate=number(o.hazardRatePerSecond??.05,0,1e4,'hazardRatePerSecond');
 const compliance=number(o.openingComplianceMmPerMPa??.003,0,1,'openingComplianceMmPerMPa');
 const own=new Int32Array(n).fill(-1), damage=new Float64Array(n),hist=new Float64Array(n),hazard=new Float64Array(n),stress=new Float64Array(n),angle=new Float64Array(n);
 const threshold=new Float64Array(n),ft=new Float64Array(n),cracks=[];
 let time=0;
 function noise(i,salt){let a=(seed^salt^Math.imul(i+1,0x9e3779b9))>>>0;a=Math.imul(a^(a>>>16),0x21f0aaad);a=Math.imul(a^(a>>>15),0x735a2d97);return (((a^(a>>>15))>>>0)+.5)/2**32;}
 for(let i=0;i<n;i++){
  ft[i]=strength*(.83+.34*noise(i,0x3f19));
  threshold[i]=-Math.log1p(-noise(i,0x44c7));
 }
 const sample=(xs,c)=>.25*(xs[g.id(c.r,c.j)]+xs[g.id(c.r+1,c.j)]+xs[g.id(c.r,c.j+1)]+xs[g.id(c.r+1,c.j+1)]);
 function advance(dt,s){
  number(dt,1e-10,1e8,'field dt');
  const channels=['innerHoopPa','innerAxialPa','innerShearPa'].map(k=>{
    const p=s?.[k];if(p?.length!==g.nodeCount||Array.from(p).some(x=>!Number.isFinite(x)))throw Error(`invalid coarse field channel ${k}`);return p;
  });
  for(const c of g.cells){
   const i=c.id,[xx,yy,xy]=channels.map(a=>sample(a,c)/1e6),delta=(xx-yy)/2;
   const rad=Math.hypot(delta,xy);stress[i]=.5*(xx+yy)+rad;
   if(rad>1e-9)angle[i]=.5*Math.atan2(xy,delta)+Math.PI/2;
   const drive=Math.max(stress[i]/ft[i]-1,0);
   hist[i]=Math.max(hist[i],drive);
   damage[i]+=(1-damage[i])*(-Math.expm1(-dt*Math.min(20,drive)/tau));
   hazard[i]+=dt*rate*Math.max(damage[i]-onset,0)*Math.min(drive,5);
  }
  const next=time+dt;
  // Every cell can qualify. Attach locally if a neighbouring segment already exists and is
  // mechanically aligned. The tie break (cell ID) is deterministic, not a crack quota or spacing.
  for(const c of g.cells){
   const i=c.id;if(own[i]>=0||damage[i]<onset||hazard[i]<threshold[i]||stress[i]<=ft[i])continue;
   const ns=[];
   for(let dr=-1;dr<=1;dr++)for(let dj=-1;dj<=1;dj++){
    if((!dr&&!dj)||c.r+dr<0||c.r+dr>=g.spans)continue;
    const id=g.id(c.r+dr,c.j+dj),k=own[id];if(k<0)continue;
    const front=g.cells[id],s=arc(c.theta,front.theta)*g.outerRadius,z=c.z-front.z,len=Math.hypot(s,z);
    if(Math.abs((Math.cos(angle[i])*s+Math.sin(angle[i])*z)/len)>=Math.SQRT1_2)ns.push({id,k,len});
   }
   ns.sort((a,b)=>a.len-b.len||a.id-b.id);
   const parent=ns[0];let record;
   if(parent){record=cracks[parent.k];own[i]=parent.k;}
   else{own[i]=cracks.length;record={id:`crack-${i}`,seed,bornS:next,updatedS:next,revision:0,lengthM:0,segments:[]};cracks.push(record);}
   const s0=Math.cos(angle[i]),z0=Math.sin(angle[i]),half=Math.min(g.ds,g.dz)*.22;
   const origin=g.cells[parent?.id??i];
   const segment=parent?{from:[origin.z,origin.theta],to:[c.z,c.theta],lengthM:parent.len}
    :{from:[c.z-z0*half,c.theta-s0*half/g.outerRadius],to:[c.z+z0*half,c.theta+s0*half/g.outerRadius],lengthM:2*half};
   record.segments.push({...segment,cell:i,parentCell:parent?.id??null,bornS:next,directionRad:angle[i],openingMm:0,maxOpeningMm:0});
   record.lengthM+=segment.lengthM;
  }
  time=next;
  for(const r of cracks){
   for(const e of r.segments){
    const i=e.cell;e.openingMm=Math.max(0,stress[i]-ft[i])*damage[i]*compliance;
    e.maxOpeningMm=Math.max(e.maxOpeningMm,e.openingMm);
   }
   r.revision++;r.updatedS=time;
  }
 }
 function snapshot(){return {version:1,time,seed,config:{strengthMPa:strength,damageSeconds:tau,damageThreshold:onset,hazardRatePerSecond:rate,openingComplianceMmPerMPa:compliance},
  damage:Array.from(damage),historyDrive:Array.from(hist),hazard:Array.from(hazard),stressMPa:Array.from(stress),directionRad:Array.from(angle),owner:Array.from(own),cracks:structuredClone(cracks)};}
 function restore(s){
  if(s?.version!==1||s.seed!==seed||JSON.stringify(s.config)!==JSON.stringify(snapshot().config)||!Array.isArray(s.cracks))throw Error('invalid field snapshot');
  const fields=[[damage,s.damage],[hist,s.historyDrive],[hazard,s.hazard],[stress,s.stressMPa],[angle,s.directionRad],[own,s.owner]];
  const t=number(s.time,0,1e12,'field time');
  if(fields.some(([,src])=>src?.length!==n||src.some(x=>!Number.isFinite(x)))||s.owner.some(x=>!Number.isInteger(x)||x< -1||x>=s.cracks.length))throw Error('invalid field state');
  for(const [dst,src] of fields)dst.set(src);
  time=t;cracks.length=0;for(const c of structuredClone(s.cracks))cracks.push(c);
 }
 return {advance,snapshot,restore};
}
module.exports={makeField};
