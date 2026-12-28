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
