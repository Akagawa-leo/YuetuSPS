'use strict';
const assert=require('node:assert/strict');
const {makeField}=require('./field.cjs'),{makeView}=require('./view.cjs');
const {createTunnel}=require('../tunnel42/tunnel.cjs'),{solveStructure}=require('../tunnel42/structure.cjs');
const config={grid:{length:6,ringSpacing:.5,sectors:24,grade:0},environment:{heterogeneity:0,rockAnisotropy:0,rockPressurePa:70000,supportPaPerM:1e8,sourcePerArea:0},water:{initial:{kind:'head',headM:5}},structure:{precompressionM:.004},stepSeconds:.25,globalDamage:{seed:42,damageSeconds:1,hazardRatePerSecond:1,strengthMPa:2.5},events:[{id:'settlement',type:'settlement',unit:'m',z:3,theta:0,axialScale:1,arcScale:6,start:1,end:26,rise:1,amplitude:.045}]};
const camera=(z,theta)=>({z,theta,range:.7,halfAngleRad:.72,pixelsPerRadian:700});
async function main(){
 const start=performance.now(),a=createTunnel(config,solveStructure),b=createTunnel(config,solveStructure),view=makeView({cacheSize:4});
 assert.equal(a.capture().field.cracks.length,0);
 const frames=[a.capture().field];let viewMs=0;
 for(let t=1;t<=20;t++){
  const r=a.advanceTo(t).field; frames.push(r);
  const tick=performance.now();await view.prepare(r,view.get(r,camera(t%6,1+t*.3)));viewMs+=performance.now()-tick;
 }
 const final=frames.at(-1);assert(final.cracks.length>0);
 const offline=b.advanceTo(20).field;assert.deepEqual(final,offline,'camera route must not affect physics');
 assert.deepEqual(a.capture().field,final,'display must not alter committed field');
 const other=createTunnel({...config,globalDamage:{...config.globalDamage,seed:123}},solveStructure).advanceTo(20).field;
 assert.notDeepEqual(final.cracks,other.cracks,'different microdefects must influence crack evolution');
 const unloaded=createTunnel({...config,events:[]},solveStructure).advanceTo(20).field;
 assert.equal(unloaded.cracks.length,0,'no tensile overload gives no cracks in this fixture');
 const first=final.cracks[0], [z,theta]=first.segments[0].from;
 const jobs=view.get(final,camera(z,theta));const fine=await view.prepare(final,jobs);
 const one=fine.find(c=>c.id===first.id);assert(one);assert.deepEqual(one.segments,first.segments);
 view.get(final,null);assert.equal(view.cacheEntries(),0);
 const again=await view.prepare(final,view.get(final,camera(z,theta)));assert.deepEqual(again.find(c=>c.id===first.id),one);
 const promise=view.prepare(final,view.get(final,camera(z,theta+0.05)));view.get(final,null);await promise;assert.equal(view.cacheEntries(),0);
 const retry=createTunnel(config,solveStructure); const middle=retry.advanceTo(10);const restored=createTunnel(config,solveStructure);restored.restore(JSON.parse(JSON.stringify(middle)));
 assert.deepEqual(restored.advanceTo(20).field,final);
 const before=a.capture();const missing=makeField(a.grid,config.globalDamage);assert.throws(()=>missing.advance(1,{}));assert.deepEqual(before.field,final);
 const data={nodes:a.grid.nodeCount,cells:a.grid.cells.length,grid:{spans:a.grid.spans,sectors:a.grid.sectors,length:a.grid.length,radius:a.grid.outerRadius},elapsedMs:performance.now()-start,totalViewMs:viewMs,rssBytes:process.memoryUsage().rss,
  frames:frames.map(f=>({time:f.time,damage:f.damage,cracks:f.cracks,segments:f.cracks.reduce((s,c)=>s+c.segments.length,0)})),results:{cameraIndependent:true,cacheIdentityStable:true,restoreExact:true,seedChangesCracks:true,lowerLoadNoCracks:true}};
 if(process.argv.includes('--demo'))require('node:fs').writeFileSync(require('node:path').join(__dirname,'demo-data.js'),'window.YUETU_MULTISCALE='+JSON.stringify(data)+';\n');
 console.log(JSON.stringify({...data,frames:data.frames.map(f=>({time:f.time,cracks:f.cracks.length,segments:f.segments}))},null,2));
}
if(require.main===module)main().catch(e=>{console.error(e);process.exitCode=1;});
module.exports={config,main};
