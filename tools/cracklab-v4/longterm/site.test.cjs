'use strict';
const test=require('node:test');
const assert=require('node:assert/strict');
const {solve}=require('./site.cjs');
const point={wall:0,z:16,height:3.2,start:0,rate:1,wet:false,days:3};

test('fixed / manual / random requests have the same evolution for identical inputs',()=>{
  const a=solve(point), b=solve({...point,start:86400});
  assert.equal(a.engine,'CrackLabV4');
  assert.equal(a.seed,b.seed);
  assert.deepEqual(a.keys,b.keys.map(k=>({...k,second:k.second-86400})));
  assert.ok(a.keys.at(-1).length>a.keys[0].length);
  assert.ok(a.keys.at(-1).branches>0);
  assert.ok(a.keys.at(-1).degradation>a.keys[0].degradation);
  assert.notDeepEqual(a.keys,solve({...point,wall:1}).keys);
  assert.notDeepEqual(a.keys,solve({...point,rate:.8}).keys);
  // A01: real crack morphology (segments, bends, forks, shift invariance)
  assert.ok(a.morphology && a.morphology.segments.length>=10);
  assert.ok(a.morphology.forks>=1);
  assert.ok(a.morphology.widthNorm>0 && a.morphology.heightNorm>0);
  assert.equal(a.morphology.segments[0].second,0);
  assert.ok(a.morphology.segments.some(s=>s.branch>=1));
  for(let i=1;i<a.morphology.segments.length;i++)
    assert.ok(a.morphology.segments[i].second>=a.morphology.segments[i-1].second);
  assert.deepEqual(a.morphology.segments,b.morphology.segments.map(s=>({...s,second:s.second-86400})));
  assert.notDeepEqual(a.morphology.segments,solve({...point,wall:1}).morphology.segments);
  // Horizon consistency: same physical crack keeps matching normalized path between 3d and 30d runs
  const longRun=solve({...point,days:30});
  assert.equal(longRun.morphology.root,a.morphology.root);
  const geom=s=>({ax:s.ax,ay:s.ay,bx:s.bx,by:s.by,second:s.second,branch:s.branch});
  const d2Short=a.morphology.segments.filter(s=>s.second<=86400).map(geom);
  const d2Long=longRun.morphology.segments.filter(s=>s.second<=86400).map(geom);
  assert.deepEqual(d2Long,d2Short);
});

test('delayed water starts locally, with finite pressure and increasing wet volume',()=>{
  const a=solve({...point,wet:true,start:43200});
  assert.equal(a.engine,'tunnel42');
  assert.equal(a.keys[0].second,43200);
  assert.ok(a.keys.at(-1).volume>a.keys[0].volume);
  assert.ok(a.keys.at(-1).pressure>0);
  assert.notDeepEqual(a.keys,solve({...point,wet:true,wall:2,height:-2,start:43200}).keys);
});

test('invalid inputs cannot silently use a preset track',()=>{
  for(const fix of [{z:NaN},{start:-1},{wall:3},{rate:0},{days:4},{wet:1}])
    assert.throws(()=>solve({...point,...fix}));
});
