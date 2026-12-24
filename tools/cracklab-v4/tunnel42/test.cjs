'use strict';
const assert=require('node:assert/strict');
const {makeGrid}=require('./grid.cjs');
const {createTunnel}=require('./tunnel.cjs');
const {example}=require('./examples.cjs');
const results={};
const max=a=>a.reduce((s,v)=>Math.max(s,v),0);
function balance(s){const b=s.water.balance;assert(Math.abs(b.error)<1e-9);assert(b.relativeError<1e-9);assert(s.water.volumeM3.every(x=>x>=0));return b;}
const grid={length:2,ringSpacing:1,sectors:8,grade:0};
const base={grid,environment:{sourcePerArea:0,layerConductivity:1e-4,heterogeneity:0},stepSeconds:1};
{
 const s=createTunnel({...base,water:{drains:[{cell:0,headM:-4,conductance:.01}]},events:[{id:'dry',type:'clog',start:1,end:3,z:.5,theta:0,axialScale:1,arcScale:1,unit:'fraction',amplitude:1}]});
 const q=s.advanceTo(5);assert.equal(balance(q).storage,0);assert.equal(max(q.water.pressurePa),0);results.dry=balance(q);
}
{
 const g=makeGrid(grid),v=Array(g.cells.length).fill(0);v[0]=.02;
 const s=createTunnel({...base,water:{initial:{kind:'volume',values:v}}});
 const q=s.advanceTo(1);assert(Math.abs(balance(q).storage-.02)<1e-12);
 assert(q.water.volumeM3[7]>0,'periodic seam must transfer water');
 assert(q.water.volumeM3[8]>0,'axial neighbors must transfer water');
 assert(s.sampleWater(-1,0,1)===null&&s.sampleWater(.5,0,.5)===null);
 results.closed={...balance(q),seamVolume:q.water.volumeM3[7]};
}
{
 const s=createTunnel({...base,water:{initial:{kind:'head',headM:5}}});
 const a=s.capture(),b=s.advanceTo(100);balance(b);
 assert(max(a.water.pressurePa.map((x,i)=>Math.abs(x-b.water.pressurePa[i])))<1e-7);
 const p=b.water.pressurePa;assert(p[3]>p[0]);results.hydrostatic={crownPa:p[0],invertPa:p[3],...balance(b)};
}
{
 const config=example(20,true),a=createTunnel(example(20,false)),b=createTunnel(config);
 const before=a.advanceTo(1200),after=b.advanceTo(1200);assert(balance(after).storage>balance(before).storage);
 const resumed=createTunnel(config);resumed.restore(JSON.parse(JSON.stringify(after)));
 const end=b.advanceTo(1800),again=resumed.advanceTo(1800);assert.deepEqual(end.water,again.water);
 assert(balance(end).drain>balance(after).drain);assert(end.eventCrossings.some(x=>x.time===300)&&end.eventCrossings.some(x=>x.time===1200));
 const fine=createTunnel({...config,stepSeconds:2.5}).advanceTo(1800);balance(fine);
 const diff=Math.abs(fine.water.balance.storage-end.water.balance.storage)/end.water.balance.storage;
 const peakDiff=Math.abs(max(fine.water.pressurePa)-max(end.water.pressurePa))/max(end.water.pressurePa);
 assert(diff<.02);assert(peakDiff<.02);
 results.blockage={normalAt1200:before.water.balance,blockedAt1200:after.water.balance,unblockedAt1800:end.water.balance,restoredExact:true,halvedStepRelativeStorage:diff,halvedStepRelativePeakPressure:peakDiff};
}
{
 const s=createTunnel({...base,water:{ends:[{end:'start',headM:5,conductance:.002,capacity:.001}]}});
 const q=s.advanceTo(5);assert(balance(q).boundaryIn>0);const nodes=s.waterAtNodes(q.water.pressurePa);
 const lumped=nodes.reduce((sum,x,i)=>sum+x*s.grid.area[i],0), area=q.water.pressurePa.reduce((sum,x)=>sum+x*s.grid.cellArea,0);
 assert(Math.abs(lumped-area)<1e-8);results.endBoundary={...balance(q),lumpedNormalForceN:lumped,integratedNormalForceN:area};
}
{
 const {CrackLabV4}=require('../v4-core.js');
 const exercise=value=>new CrackLabV4({farField:[0,0,value],frac:0,maxSeeds:0}).snapshot();
 const pos=exercise(1),neg=exercise(-1),center=(125*251+125)*3;
 for(const [s,sign] of [[pos,1],[neg,-1]]){
  assert(Math.abs(s.stress[center])<1e-6 && Math.abs(s.stress[center+1])<1e-6);
  assert(Math.abs(s.stress[center+2]-sign)<1e-6);
 }
 results.wallBlockShearMPa={positive:pos.stress[center+2],negative:neg.stress[center+2]};
}
{
 const config={...base,environment:{...base.environment,sourcePerArea:.0001},stepSeconds:1};
 let calls=0;
 const failFirstStep=()=>({converged:++calls!==2});
 const recovered=createTunnel(config,failFirstStep).advanceTo(1);
 const reference=createTunnel({...config,stepSeconds:.5}).advanceTo(1);
 assert.deepEqual(recovered.water,reference.water);
 results.rollback={exactWaterState:true,attempts:calls};
}
console.log(JSON.stringify(results,null,2));