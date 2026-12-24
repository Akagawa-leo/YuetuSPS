'use strict';
const {CrackLabV4}=require('../v4-core.js');
const {wrap,number}=require('./grid.cjs');
function wallStress(g,s,z,theta){
 if(!s)throw Error('wall model requires a structure solution');
 const rr=number(z,0,g.length,'wall z')/g.dz;
 const cc=wrap(number(theta,-1e6,1e6,'wall theta'))/g.dtheta;
 const r=Math.min(g.ringCount-2,Math.floor(rr)),j=Math.floor(cc),a=rr-r,b=cc-j;
 return ['innerHoopPa','innerAxialPa','innerShearPa'].map(key=>{
  const p=s[key];if(p?.length!==g.nodeCount)throw Error(`missing structural channel ${key}`);
  const v=((1-a)*((1-b)*p[g.id(r,j)]+b*p[g.id(r,j+1)])+a*((1-b)*p[g.id(r+1,j)]+b*p[g.id(r+1,j+1)]))/1e6;
  if(!Number.isFinite(v))throw Error(`invalid structural channel ${key}`);return v;
 });
}
function makeWall(g,cfg,structure){
 let loading=wallStress(g,structure,cfg.z,cfg.theta);
 let solver=new CrackLabV4({...cfg.options,farField:loading,pressure:0});
 function advance(dt,nextStructure){
  // The previous committed stress drives this interval; the new stress applies at its endpoint.
  const next=wallStress(g,nextStructure,cfg.z,cfg.theta);
  solver.step(dt);solver.setLoad({farField:next});loading=next;
 }
 function capture(){return {z:cfg.z,theta:cfg.theta,innerStressMPa:loading.slice(),state:solver.snapshot()};}
 function restore(q){
  if(q?.z!==cfg.z||q?.theta!==cfg.theta||q.innerStressMPa?.length!==3||!q.innerStressMPa.every(Number.isFinite))throw Error('wall snapshot mismatch');
  solver=CrackLabV4.restore(q.state);loading=q.innerStressMPa.slice();
 }
 return {advance,capture,restore};
}
module.exports={makeWall,wallStress};
