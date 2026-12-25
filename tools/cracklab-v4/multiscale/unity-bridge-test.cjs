'use strict';
const assert=require('node:assert/strict');
const path=require('node:path');
const {spawnSync}=require('node:child_process');
const {toFineStress}=require('./unity-bridge.cjs');
const {CrackLabV4}=require('../v4-core.js');

// Same inputs and options as the preferred HTML direction gallery. The shell basis
// must arrive at the solver as the exact same load, including signed shear.
function solve(farField){
 const solver=new CrackLabV4({seed:42,frac:34,farField,crackDamage:.70,maxSeeds:3,branch:true,pathPolicy:'energy'});
 solver.step(3);
 return solver.edges.map(e=>[e.from,e.to]);
}
for(let i=0;i<8;i++){
 const a=i*Math.PI/8,x=Math.cos(a),y=Math.sin(a);
 const original=[28*x*x,28*y*y,28*x*y];
 const converted=toFineStress([original[1],original[0],original[2]]);
 assert.deepEqual(converted,original);
 const expected=solve(original);
 assert(expected.length>0);
 assert.deepEqual(solve(converted),expected);
}
const commands=[{cmd:'init'},...Array.from({length:10},()=>({cmd:'tick'})),{cmd:'observe',camera:{z:999,focusId:'not-a-crack'}}];
const result=spawnSync(process.execPath,[path.join(__dirname,'unity-bridge.cjs')],{
 input:commands.map(c=>JSON.stringify(c)).join('\n')+'\n',encoding:'utf8',timeout:120000,maxBuffer:8*1024*1024
});
assert.ifError(result.error);
assert.equal(result.status,0,result.stderr);
const steps=result.stdout.trim().split('\n').map(line=>JSON.parse(line));
assert.equal(steps.length,commands.length);
for(const step of steps){
 assert.equal(step.ok,true,step.error);
 assert.equal(step.fineStates.length,step.coarseCracks);
 assert(step.fineStates.every(s=>s.through===step.time));
 assert(step.candidates.every(c=>c.z===Math.floor(c.sourceCell/step.grid.sectors)+.5 && c.probability<=.82));
}
const last=steps.at(-1);
assert.deepEqual(last,steps.at(-2));
const natural=last.candidates.filter(c=>c.crackId!=='demo-anchor');
assert.equal(natural.length,last.coarseCracks-1,'all natural cracks in the demo have display slots');
assert(natural.length>=3&&natural.length<10,'fewer natural cracks than the previous demo');
const ready=new Set(last.refined.filter(c=>c.edgeCount>0).map(c=>c.id));
for(const [min,max] of [[0,6],[6,14],[14,20]]){
 assert(natural.some(c=>c.z>=min&&c.z<max&&ready.has(c.crackId)),`expected fine crack in ${min}–${max} m without a camera`);
}
console.log(`8 direction cases identical; ${natural.length} natural cracks, ${last.refined.length} fine geometries at ${last.time}s; displayed where they formed.`);
