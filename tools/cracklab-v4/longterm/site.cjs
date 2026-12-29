'use strict';
// A site has its own material seed, local clock and hydraulic boundary.
// Use the same V4 and tunnel42 settings as month.cjs, without running its exporter.
const {CrackLabV4}=require('../v4-core.js');
const {createTunnel}=require('../tunnel42/tunnel.cjs');
const {config,hydro}=require('../../../Assets/Resources/Long30.json');

function extractMorphology(edges, stepSeconds, start, rate) {
  if (!Array.isArray(edges) || edges.length === 0) return null;
  const byRoot = new Map();
  for (const e of edges) {
    const r = e.root ?? 0;
    if (!byRoot.has(r)) byRoot.set(r, []);
    byRoot.get(r).push(e);
  }
  let bestRoot = null, bestScore = null, bestEdges = null;
  for (const [rootId, list] of byRoot.entries()) {
    const deg = new Map();
    let totalLen = 0;
    for (const e of list) {
      const k1 = e.from[0] + ',' + e.from[1], k2 = e.to[0] + ',' + e.to[1];
      deg.set(k1, (deg.get(k1) || 0) + 1);
      deg.set(k2, (deg.get(k2) || 0) + 1);
      totalLen += Number.isFinite(e.lengthMm) ? e.lengthMm : Math.hypot(e.to[0] - e.from[0], e.to[1] - e.from[1]);
    }
    let forks = 0;
    for (const d of deg.values()) if (d >= 3) forks++;
    const score = [forks > 0 ? 1 : 0, forks, totalLen, list.length, -rootId];
    const better = !bestScore || score.some((v, i) => v !== bestScore[i] && v > bestScore[i] && score.slice(0, i).every((x, j) => x === bestScore[j]));
    if (better) { bestRoot = rootId; bestScore = score; bestEdges = list; }
  }
  if (!bestEdges || bestEdges.length === 0) return null;

  // Build degree & adjacency on the primary connected crack cluster to label main trunk vs branches.
  const deg = new Map();
  const adj = new Map();
  let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
  for (let i = 0; i < bestEdges.length; i++) {
    const e = bestEdges[i];
    const k1 = e.from[0] + ',' + e.from[1], k2 = e.to[0] + ',' + e.to[1];
    deg.set(k1, (deg.get(k1) || 0) + 1);
    deg.set(k2, (deg.get(k2) || 0) + 1);
    if (!adj.has(k1)) adj.set(k1, []);
    if (!adj.has(k2)) adj.set(k2, []);
    adj.get(k1).push({ idx: i, next: k2 });
    adj.get(k2).push({ idx: i, next: k1 });
    minX = Math.min(minX, e.from[0], e.to[0]);
    maxX = Math.max(maxX, e.from[0], e.to[0]);
    minY = Math.min(minY, e.from[1], e.to[1]);
    maxY = Math.max(maxY, e.from[1], e.to[1]);
  }
  let forks = 0;
  for (const d of deg.values()) if (d >= 3) forks++;

  // Compute branch order from earliest node: bilateral main trunk (up to 2 primary arms at startNode) stays order 0;
  // additional forks at any degree >= 3 junction increment branch order.
  const startNode = bestEdges[0].from[0] + ',' + bestEdges[0].from[1];
  const edgeOrder = new Int32Array(bestEdges.length).fill(-1);
  const visitedNodes = new Set([startNode]);
  const queue = [{ node: startNode, order: 0, isRoot: true }];
  while (queue.length > 0) {
    const { node, order, isRoot } = queue.shift();
    const out = (adj.get(node) || []).filter(item => edgeOrder[item.idx] < 0);
    out.sort((a, b) => (bestEdges[a.idx].time - bestEdges[b.idx].time) || (a.idx - b.idx));
    const trunkSlots = isRoot ? 2 : 1;
    for (let k = 0; k < out.length; k++) {
      const nextOrder = k < trunkSlots ? order : order + 1;
      edgeOrder[out[k].idx] = nextOrder;
      if (!visitedNodes.has(out[k].next)) {
        visitedNodes.add(out[k].next);
        queue.push({ node: out[k].next, order: nextOrder, isRoot: false });
      }
    }
  }
  for (let i = 0; i < edgeOrder.length; i++) if (edgeOrder[i] < 0) edgeOrder[i] = 1;

  // Map internal edge.time onto simulation seconds, preserving exact step boundaries and monotonic intra-step order.
  const sortedSteps = [...new Set(stepSeconds)].sort((a, b) => a - b);
  const byStep = new Map();
  for (let i = 0; i < bestEdges.length; i++) {
    const e = bestEdges[i];
    const rawSec = start + Math.round(Math.max(0, (e.time || 3600) - 3600) / rate);
    if (!byStep.has(rawSec)) byStep.set(rawSec, []);
    byStep.get(rawSec).push(i);
  }
  const segSeconds = new Int32Array(bestEdges.length);
  for (const [sec, indices] of byStep.entries()) {
    if (sec <= start || indices.length <= 1) {
      for (const idx of indices) segSeconds[idx] = Math.max(start, sec);
      continue;
    }
    let prev = start;
    for (const s of sortedSteps) if (s < sec) prev = s; else break;
    const gap = sec - prev;
    for (let j = 0; j < indices.length; j++) {
      segSeconds[indices[j]] = prev + Math.max(1, Math.round(gap * (j + 1) / indices.length));
    }
  }

  const ox = bestEdges[0].from[0];
  const oy = bestEdges[0].from[1];
  const spanMm = Math.max(maxY - minY, maxX - minX, 1);
  const round4 = v => Math.round(v * 10000) / 10000;
  // Horizon-independent separable smooth compression centered at nucleation origin (0, 0.5):
  // near-isotropic linear slope at origin (0.45/24 ~= 0.48/22), preserves full lateral fork separation
  // even at long vertical tip extensions, stays strictly inside (-0.45, 0.45) x (0.02, 0.98),
  // and keeps existing vertices static across both 3-day and 30-day runs.
  const mapPoint = ([x, y]) => {
    const dx = x - ox;
    const dy = oy - y;
    const u = Math.sign(dx) * 0.45 * (1 - Math.exp(-Math.abs(dx) / 24));
    const v = 0.5 + Math.sign(dy) * 0.48 * (1 - Math.exp(-Math.abs(dy) / 22));
    return [u, v];
  };
  let minU = Infinity, maxU = -Infinity, minV = Infinity, maxV = -Infinity;
  const segments = bestEdges.map((e, i) => {
    const k2 = e.to[0] + ',' + e.to[1];
    const [au, av] = mapPoint(e.from);
    const [bu, bv] = mapPoint(e.to);
    minU = Math.min(minU, au, bu);
    maxU = Math.max(maxU, au, bu);
    minV = Math.min(minV, av, bv);
    maxV = Math.max(maxV, av, bv);
    return {
      ax: round4(au),
      ay: round4(av),
      bx: round4(bu),
      by: round4(bv),
      second: segSeconds[i],
      opening: round4(Math.max(0.0005, Number.isFinite(e.opening) ? e.opening : (e.maxOpening || 0.002))),
      branch: edgeOrder[i],
      tip: (deg.get(k2) || 0) <= 1
    };
  });
  segments.sort((a, b) => a.second - b.second);
  const heightNorm = round4(Math.max(0, maxV - minV));
  const widthNorm = round4(Math.max(0, maxU - minU));
  return {
    root: bestRoot,
    spanMm: round4(spanMm),
    widthNorm,
    heightNorm,
    forks,
    segments
  };
}

function solve({wall,z,height,start,wet,rate,days}) {
  if (![z,height,start,rate,days].every(Number.isFinite) || ![0,1,2].includes(wall) ||
      z<0 || z>56 || (wall===2?Math.abs(height)>6:height<0||height>10) || start<0 || !Number.isInteger(start) || rate<=0 || rate>1 ||
      ![3,30].includes(days) || typeof wet!=='boolean') throw Error('Invalid site');
  const seed=(Math.imul(Math.round(z*1000)+1,7919) ^
    Math.imul(Math.round(height*1000)+10000,104729) ^ ((wall+1)*65537))>>>0;
  const theta=wall===2?Math.atan2(height,5):(wall===1?-1:1)*Math.atan2(5,height-5);
  const event={...hydro.events[0],z,theta};
  const tunnel=wet && createTunnel({...hydro,grid:{...hydro.grid,length:56},
    environment:{...hydro.environment,seed},events:[event]});
  const solver=!wet && new CrackLabV4({...config,seed,branch:true,maxSubstep:86400});
  const keys=[];
  // Onset is first visible material (one hour of local nucleation).
  let last=0;
  let lastSnap=null;
  for(let h=0;h<=days*24;h+=wet?1:h<120?6:24){
    const time=(1+h*rate)*3600, second=start+h*3600;
    let row;
    if(wet){
      tunnel.advanceTo(time);
      const w=tunnel.sampleWater(z,theta);
      const volume=w.volumePerAreaM;
      row={second,volume,pressure:w.pressurePa,fraction:Math.sqrt(volume/0.025)};
    }else{
      solver.step(time-last);
      const s=solver.snapshot();
      lastSnap=s;
      const length=solver.length, degradation=s.stats.degradation;
      row={second,length,branches:solver.branches,degradation,creep:s.stats.creepMaxStrain,
        fraction:1-Math.exp(-Math.sqrt(length/65)-degradation)};
    }
    last=time;
    if(!Object.values(row).every(Number.isFinite) || row.fraction<=0) throw Error('Invalid site output '+JSON.stringify(row));
    row.fraction=Math.min(1,row.fraction);
    keys.push(row);
  }
  const morphology=!wet && lastSnap ? extractMorphology(lastSnap.edges,keys.map(k=>k.second),start,rate) : null;
  if(!wet && (!morphology || morphology.segments.length===0)) throw Error('Missing crack morphology');
  return {engine:wet?'tunnel42':'CrackLabV4',seed,keys,morphology};
}
module.exports={solve};
if(require.main===module){
  const request=JSON.parse(require('node:fs').readFileSync(0,'utf8'));
  console.log(JSON.stringify({...solve(request),request}));
}
