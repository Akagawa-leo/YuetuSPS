'use strict';
const assert=require('node:assert/strict');
const {CrackLabV4}=require('../v4-core.js');
function measure(degrees,pathStencil){
 const a=degrees*Math.PI/180,x=Math.cos(a),y=Math.sin(a);
 const sim=new CrackLabV4({seed:42,frac:34,maxSeeds:3,farField:[28*x*x,28*y*y,28*x*y],pathStencil});
 sim.step(3);const edges=sim.snapshot().edges;
 let err=0,length=0,offGrid=0;
 const seen=new Set();
 for(const e of edges){
  const dx=e.to[0]-e.from[0],dy=e.to[1]-e.from[1],l=Math.hypot(dx,dy);
  const d=(Math.atan2(dy,dx)*180/Math.PI+180)%180,delta=Math.abs(d-(degrees+90)%180);
  err+=Math.min(delta,180-delta)*l;length+=l;if(dx&&dy&&Math.abs(dx)!==Math.abs(dy))offGrid++;
  const key=[e.from[1]*251+e.from[0],e.to[1]*251+e.to[0]].sort((a,b)=>a-b).join(':');
  assert(!seen.has(key));seen.add(key);
  for(let j=0;j<=100;j++){
   const xx=Math.round(e.from[0]+dx*j/100),yy=Math.round(e.from[1]+dy*j/100);
   assert(xx>=0&&xx<=250&&yy>=0&&yy<=250);assert.notEqual(sim.mat[yy*251+xx],2);
  }
 }
 assert(length>0);
 return {edges:edges.length,lengthMm:length,meanAngleErrorDeg:err/length,non45Edges:offGrid};
}
const report=[0,22.5,45,67.5,90].map(degrees=>({degrees,legacy:measure(degrees,'legacy'),wide:measure(degrees,'wide')}));
for(const row of [report[1],report[3]]){
 assert(row.wide.non45Edges>0);
 assert(row.wide.meanAngleErrorDeg<row.legacy.meanAngleErrorDeg*.65);
}
assert(report[0].wide.meanAngleErrorDeg<18&&report[4].wide.meanAngleErrorDeg<18);
console.log(JSON.stringify(report,null,2));
