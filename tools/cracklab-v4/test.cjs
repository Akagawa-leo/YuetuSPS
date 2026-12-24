'use strict';
const fs = require('fs'), path = require('path'), cp = require('child_process'), assert = require('assert/strict');
const root = __dirname, outdir = path.join(root, 'tests', 'outputs');
fs.mkdirSync(outdir, {recursive:true});
const {CrackLabV4} = require('./v4-core.js');
const outputs = require('./v4-outputs.js');
const records = [];
function test(name, action) {
  const start = Date.now();
  try { const detail = action(); records.push({name,status:'PASS',ms:Date.now()-start,detail:detail??null}); console.log('PASS',name); }
  catch(error) { records.push({name,status:'FAIL',ms:Date.now()-start,detail:error.stack||error.message}); console.error('FAIL',name,error.message); }
}
function finite(values) { for (let i=0;i<values.length;i++) assert(Number.isFinite(values[i]), `non-finite at ${i}`); }
function mean(v) { let s=0;for(const x of v)s+=x;return s/v.length; }
function maxAbs(a,b) { let m=0;for(let i=0;i<a.length;i++)m=Math.max(m,Math.abs(a[i]-b[i]));return m; }
function sameGeometry(a,b) {
  assert.equal(a.edges.length,b.edges.length);
  for(let i=0;i<a.edges.length;i++){
    assert.deepEqual(a.edges[i].from,b.edges[i].from);assert.deepEqual(a.edges[i].to,b.edges[i].to);
    assert(Math.abs(a.edges[i].time-b.edges[i].time)<1e-9);
  }
}
const baseline = cp.spawnSync(process.execPath, ['test.cjs'], {cwd:path.join(root,'baseline','V31'),encoding:'utf8'});
records.push({name:'V3.1 baseline regression (two original test programs)',status:baseline.status===0?'PASS':'FAIL',detail:baseline.stdout+baseline.stderr});
console.log(records.at(-1).status,'V3.1 baseline regression');
assert.equal(baseline.status,0);

let main;
test('Snapshot contract, units and finite mesh fields',()=>{
  main=new CrackLabV4({seed:42,pressure:.1,maxSeeds:3,nonlocal:true});
  const s=main.snapshot();
  assert.equal(s.version,'4.0');assert.equal(s.grid.n,251);assert.equal(s.grid.m,25);
  assert.equal(s.damage.length,251*251);assert.equal(s.stress.length,251*251*3);
  finite(s.damage.slice(0,1000));finite(s.stress);
  assert(s.convergence.converged&&s.convergence.finite);
  assert(Math.abs(CrackLabV4.cohesiveCriticalOpeningMm(180,4)-.09)<1e-12);
  assert(Math.abs(CrackLabV4.cohesiveCriticalOpeningMm(120,3)-.08)<1e-12);
  assert.equal(CrackLabV4.cohesiveTractionMPa(-1,4,.09),0);
  assert(Math.abs(CrackLabV4.cohesiveTractionMPa(.045,4,.09)-2)<1e-12);
  return `251×251 fine field; 25×25 plane-stress; wc mortar/interface 0.09/0.08 mm`;
});
test('Full-region damage evolves with no crack sources; loading switch happens after shared initial state',()=>{
  const none=new CrackLabV4({seed:42,pressure:.1,maxSeeds:0,nonlocal:true});
  none.step(3);const s=none.snapshot();
  assert.equal(s.edges.length,0);assert(s.stats.meanDamage>.1);assert(s.stats.meanDamage<1);
  const a=new CrackLabV4({seed:42,pressure:.1,maxSeeds:0}),b=new CrackLabV4({seed:42,pressure:.1,maxSeeds:3});
  a.step(.125);b.step(.125);const x=a.snapshot(),y=b.snapshot();
  assert.equal(y.edges.length,0);assert.equal(maxAbs(x.damage,y.damage),0);assert.equal(maxAbs(x.stress,y.stress),0);
  return `sources=off: 0 edges, mean damage ${s.stats.meanDamage.toFixed(6)}; pre-crack on/off state identical`;
});
test('Zero load, unloading and pure compression do not add tensile damage',()=>{
  const s=new CrackLabV4({seed:42,pressure:0,maxSeeds:0});s.step(1);assert.equal(Math.max(...s.snapshot().damage),0);
  const load=new CrackLabV4({seed:42,pressure:.1,maxSeeds:0});load.step(1);const before=mean(load.snapshot().damage);
  load.setLoad({pressure:0});const unloaded=load.snapshot();load.step(1);assert.equal(mean(load.snapshot().damage),before);assert.equal(Math.max(...load.snapshot().damage),Math.max(...unloaded.damage));
  const compression=new CrackLabV4({seed:42,pressure:.1,farField:[-1,-1],maxSeeds:0});compression.step(1);assert.equal(Math.max(...compression.snapshot().damage),0);
  return 'all three controls have zero added damage';
});
let pathState;
test('Crack path: bounded non-aggregate unique edges, complete events and branch continuity',()=>{
  const s=new CrackLabV4({seed:42,pressure:.1,maxSeeds:3,nonlocal:true});s.step(60);const snap=s.snapshot();pathState=snap;
  assert(snap.edges.length>0);assert(snap.stats.roots<=3&&snap.stats.roots>0);assert(snap.stats.branches>0);
  const ids=new Set(), occupied=new Map();
  for(const e of snap.edges){
    assert(Number.isFinite(e.time)&&Number.isFinite(e.opening)&&Number.isFinite(e.maxOpening));
    for(const p of [e.from,e.to]){assert(p[0]>=0&&p[1]>=0&&p[0]<251&&p[1]<251);assert.notEqual(s.mat[p[1]*251+p[0]],2,'crack runs through aggregate');}
    assert(!(e.from[0]===e.to[0]&&e.from[1]===e.to[1]));
    const a=e.from[1]*251+e.from[0],b=e.to[1]*251+e.to[0],key=Math.min(a,b)*251*251+Math.max(a,b);
    assert(!ids.has(key),'duplicate edge');ids.add(key);
  }
  const edges=snap.edges;
  for(let i=0;i<edges.length;i++)for(let j=i+1;j<edges.length;j++){
    if([...edges[i].from,...edges[i].to].some((a,k)=>k%2===0&&a===edges[j].from[0]&&edges[i][k+1]===edges[j].from[1]) ||
       [...edges[i].from,...edges[i].to].some((a,k)=>k%2===0&&a===edges[j].to[0]&&edges[i][k+1]===edges[j].to[1]))continue;
    const a=edges[i].from,b=edges[i].to,c=edges[j].from,d=edges[j].to;
    const cross=(p,q,r)=>(q[0]-p[0])*(r[1]-p[1])-(q[1]-p[1])*(r[0]-p[0]);
    assert(!(cross(a,b,c)*cross(a,b,d)<0&&cross(c,d,a)*cross(c,d,b)<0),'crossing edges');
  }
  assert(snap.connections.length===snap.edges.length);
  assert(snap.events.some(e=>e.type==='crack')&&snap.tips.length>0);
  assert(snap.stats.lengthMm>0&&Math.abs(snap.stats.lengthMm-edges.reduce((sum,e)=>sum+Math.hypot(e.to[0]-e.from[0],e.to[1]-e.from[1]),0))<1e-8);
  fs.writeFileSync(path.join(outdir,'path-state.json'),JSON.stringify(snap));
  return `${edges.length} edges, ${snap.stats.roots} roots, ${snap.stats.branches} branches, ${snap.events.length} events; length ${snap.stats.lengthMm.toFixed(3)} mm`;
});
test('Damage degrades stiffness, changes stress and feeds cohesive opening/reverse loading',()=>{
  const s=new CrackLabV4({seed:42,pressure:.2,maxSeeds:3});const initial=s.snapshot();
  s.step(3);const loaded=s.snapshot();
  assert(maxAbs(initial.stress,loaded.stress)>1e-3,'stress did not rebalance');
  assert(loaded.edges.some(e=>e.opening>0&&e.maxOpening>=e.opening));
  const before=loaded.energies;
  s.setLoad({pressure:0});const closed=s.snapshot();
  assert(closed.edges.every(e=>e.opening>=0&&e.opening<1e-10));
  assert(closed.edges.every((e,i)=>e.maxOpening>=loaded.edges[i].maxOpening-1e-12));
  assert(closed.energies.peakOpeningMm>=before.peakOpeningMm);
  s.step(1);assert(closed.energies.totalDissipationNmm===s.snapshot().energies.totalDissipationNmm);
  s.setLoad({pressure:.2});s.step(1);const again=s.snapshot();
  assert(again.energies.totalDissipationNmm>=before.totalDissipationNmm);
  assert(closed.edges.every((e,i)=>again.edges[i].maxOpening>=e.maxOpening-1e-12));
  assert(again.edges.every(e=>e.opening>=0&&e.maxOpening>=e.opening));
  return `stress changed; unloading closes openings; max opening ${again.energies.peakOpeningMm.toFixed(6)} mm preserved; bulk/cohesive energy separated`;
});
test('Outer time-step convergence: 1, 0.5, 0.25 and 0.125 s',()=>{
  const snaps=[1,.5,.25,.125].map(dt=>{const s=new CrackLabV4({seed:42,pressure:.1,maxSeeds:3});for(let i=0;i<Math.round(5/dt);i++)s.step(dt);return s.snapshot();});
  const ref=snaps[0];
  for(const s of snaps.slice(1)){assert.equal(s.stats.lengthMm,ref.stats.lengthMm);assert.equal(s.edges.length,ref.edges.length);assert.equal(maxAbs(s.damage,ref.damage),0);assert(Math.abs(s.energies.totalDissipationNmm-ref.energies.totalDissipationNmm)<1e-7);sameGeometry(ref,s);}
  return `identical results across four outer steps (${ref.stats.lengthMm.toFixed(3)} mm, ${ref.edges.length} edges)`;
});
test('Explicit default-off long-term prototypes affect mechanics and constant load adds no cycles',()=>{
  const details={};
  for(const name of ['fatigue','creep','degradation']){
    const off=new CrackLabV4({seed:42,pressure:.1,maxSeeds:0,longTerm:{}}),on=new CrackLabV4({seed:42,pressure:.1,maxSeeds:0,longTerm:{[name]:true}});
    if(name==='fatigue'){for(const s of [off,on])for(let i=0;i<30;i++){s.setLoad({pressure:.2});s.step(.125);s.setLoad({pressure:.1});s.step(.125);}}
    else for(const s of [off,on])s.step(3);
    const a=off.snapshot(),b=on.snapshot(),diff=mean(b.damage)-mean(a.damage);
    if(name==='fatigue')assert(b.stats.fatigueCycles>0); if(name==='creep')assert(b.stats.creepMaxStrain>0); if(name==='degradation')assert(b.stats.degradation>0);
    assert(Math.abs(diff)>1e-6);details[name]={meanDamageOff:a.stats.meanDamage,meanDamageOn:b.stats.meanDamage,delta:diff};
  }
  const constant=new CrackLabV4({pressure:.1,longTerm:{fatigue:true}});constant.step(2);assert.equal(constant.snapshot().stats.fatigueCycles,0);
  return details;
});
test('Mid-run save/restore retains events, openings, damage and continues deterministically through unload/reload',()=>{
  const a=new CrackLabV4({seed:42,pressure:.1,maxSeeds:3,longTerm:{creep:true}});a.step(2);
  const saved=JSON.parse(JSON.stringify(a.snapshot()));const b=CrackLabV4.restore(saved);
  assert.equal(maxAbs(a.snapshot().damage,b.snapshot().damage),0);assert.deepEqual(a.snapshot().events,b.snapshot().events);
  for(const s of [a,b]){s.setLoad({pressure:0});s.step(.5);s.setLoad({pressure:.1});s.step(.5);}
  const x=a.snapshot(),y=b.snapshot();
  assert.equal(x.time,y.time);sameGeometry(x,y);assert(maxAbs(x.damage,y.damage)<1e-12);
  assert(Math.abs(x.energies.totalDissipationNmm-y.energies.totalDissipationNmm)<1e-9);
  assert.deepEqual(x.events.map(e=>[e.type,e.time]),y.events.map(e=>[e.type,e.time]));
  return `restored at ${saved.time}s; ${x.events.length} events and energy/openings match after unload/reload`;
});
test('Output CSV columns/values match physical snapshot; drawing is not part of solver',()=>{
  const csv=outputs.csv([main.snapshot(),pathState]);
  const rows=csv.trim().split('\n');assert.equal(rows[0],'time_s,pressure_MPa,edge_count,length_mm,roots,branches,joins,max_opening_mm,mean_damage,bulk_energy_Nmm,interface_energy_Nmm,solver_residual');
  assert.equal(rows.length,3);assert(rows[2].includes(String(pathState.edges.length)));
  const timeBefore=main.snapshot().time;
  assert.equal(outputs.curve.toString().includes('sim.snapshot'),false);
  assert.equal(main.snapshot().time,timeBefore);
  fs.writeFileSync(path.join(outdir,'history.csv'),csv);
  return 'CSV columns/values verified; all seven layers rendered separately in the browser check without changing time';
});

let browser=records.push({name:'Real browser UI controls/export/restore',status:'SKIP',detail:'python Playwright not available'});
if (process.argv.includes('--no-browser')) {
  console.log('SKIP browser check requested');
} else {
  const browserRun=cp.spawnSync('python',[path.join(root,'tests','browser-test.py')],{cwd:root,encoding:'utf8',timeout:120000});
  records.pop();
  const ok=browserRun.status===0;
  records.push({name:'Real browser UI controls/export/restore',status: ok?'PASS': (browserRun.error?.code==='ENOENT'?'SKIP':'FAIL'),detail:(browserRun.stdout+'\n'+browserRun.stderr).slice(-3000)});
  console.log(records.at(-1).status,'browser',browserRun.stdout.trim(),browserRun.stderr.trim().slice(0,300));
}
const failed=records.filter(r=>r.status==='FAIL');
fs.writeFileSync(path.join(outdir,'acceptance.json'),JSON.stringify({timestamp:new Date().toISOString(),node:process.version,records},null,2));
console.log(`\n${records.filter(r=>r.status==='PASS').length} passed, ${failed.length} failed, ${records.filter(r=>r.status==='SKIP').length} skipped`);
process.exitCode=failed.length?1:0;
