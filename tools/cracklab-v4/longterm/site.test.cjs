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
  for(const fix of [{z:NaN},{start:-1},{wall:3},{rate:0},{days:4},{wet:1},{coupled:1},{wet:true,coupled:true}])
    assert.throws(()=>solve({...point,...fix}));
});

test('A02 coupled crack-seepage establishes two-way physical causality',()=>{
  const m001={wall:0,z:18,height:3.2,start:0,rate:1,wet:false,days:3};
  const dry=solve(m001);
  const mid=solve({...m001,coupled:true});
  const midShifted=solve({...m001,start:86400,coupled:true});
  const low=solve({...m001,height:1.2,coupled:true});
  const high=solve({...m001,height:6.5,coupled:true});
  const crown=solve({...m001,wall:2,height:1.0,coupled:true});
  const slow=solve({...m001,rate:0.5,coupled:true});

  // Output schema & breakthrough sanity
  assert.equal(mid.engine,'CrackLabV4+tunnel42');
  assert.equal(mid.seed,dry.seed);
  assert.ok(mid.coupling && mid.coupling.enabled);
  assert.ok(mid.morphology && mid.morphology.segments.length>=10);
  assert.ok(Array.isArray(mid.seepageKeys) && mid.seepageKeys.length>10);
  assert.equal(mid.coupling.breakthroughSecond,mid.seepageKeys[0].second);
  assert.equal(mid.coupling.breakthroughSecond,43200,'mid-wall M001 breakthrough matches 12h baseline');
  assert.ok(mid.seepageKeys.at(-1).volume>mid.seepageKeys[0].volume);
  assert.ok(mid.seepageKeys.at(-1).pressure>0);
  assert.ok(mid.coupling.peakConductanceGain>1.5);
  assert.ok(mid.coupling.locusU>=-0.35 && mid.coupling.locusU<=0.35);
  assert.ok(mid.coupling.locusV>=0.15 && mid.coupling.locusV<=0.85);

  // Two-way feedback (Seepage -> Crack): wet crack degrades & grows strictly more than dry crack at same site
  assert.ok(mid.keys.at(-1).degradation>dry.keys.at(-1).degradation,'moisture softening increases degradation');
  assert.ok(mid.keys.at(-1).fraction>dry.keys.at(-1).fraction,'hydro-mechanical feedback accelerates crack severity');
  assert.ok(mid.keys.at(-1).length>=dry.keys.at(-1).length,'coupled crack length >= dry crack length at M001');

  // Elevation / hydrostatic head monotonicity (Low -> Mid -> High -> Crown)
  assert.ok(low.coupling.headM>mid.coupling.headM && mid.coupling.headM>high.coupling.headM && high.coupling.headM>crown.coupling.headM);
  assert.ok(low.coupling.breakthroughSecond<mid.coupling.breakthroughSecond,'higher head breaks through earlier');
  assert.ok(mid.coupling.breakthroughSecond<high.coupling.breakthroughSecond,'lower head breaks through later');
  assert.ok(high.coupling.breakthroughSecond<crown.coupling.breakthroughSecond,'crown breaks through latest');
  assert.ok(low.coupling.peakVolumePerArea>mid.coupling.peakVolumePerArea);
  assert.ok(mid.coupling.peakVolumePerArea>high.coupling.peakVolumePerArea);
  assert.ok(high.coupling.peakVolumePerArea>crown.coupling.peakVolumePerArea);
  assert.ok(low.coupling.peakPressurePa>mid.coupling.peakPressurePa && mid.coupling.peakPressurePa>crown.coupling.peakPressurePa);

  // Crack evolution rate causality: slower crack growth delays hydraulic breakthrough
  assert.ok(slow.coupling.breakthroughSecond>mid.coupling.breakthroughSecond);
  assert.ok(slow.coupling.peakVolumePerArea<mid.coupling.peakVolumePerArea);

  // Exact shift invariance
  assert.equal(midShifted.coupling.breakthroughSecond,mid.coupling.breakthroughSecond+86400);
  assert.deepEqual(mid.keys,midShifted.keys.map(k=>({...k,second:k.second-86400})));
  assert.deepEqual(mid.seepageKeys,midShifted.seepageKeys.map(k=>({...k,second:k.second-86400})));
  assert.deepEqual(mid.morphology.segments,midShifted.morphology.segments.map(s=>({...s,second:s.second-86400})));

  // 3d vs 30d horizon consistency on the first 72h
  const longRun=solve({...m001,days:30,coupled:true});
  assert.equal(longRun.coupling.breakthroughSecond,mid.coupling.breakthroughSecond);
  assert.deepEqual(longRun.seepageKeys.filter(k=>k.second<=72*3600),mid.seepageKeys);
});
