'use strict';
// A site has its own material seed, local clock and hydraulic boundary.
// Use the same V4 and tunnel42 settings as month.cjs, without running its exporter.
const {CrackLabV4}=require('../v4-core.js');
const {createTunnel}=require('../tunnel42/tunnel.cjs');
const {makeGrid}=require('../tunnel42/grid.cjs');
const {makeEnvironment}=require('../tunnel42/environment.cjs');
const {makeWater}=require('../tunnel42/water.cjs');
const {config,hydro}=require('../../../Assets/Resources/Long30.json');

const ROUND4 = v => Math.round(v * 10000) / 10000;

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
      ax: ROUND4(au),
      ay: ROUND4(av),
      bx: ROUND4(bu),
      by: ROUND4(bv),
      second: segSeconds[i],
      opening: ROUND4(Math.max(0.0005, Number.isFinite(e.opening) ? e.opening : (e.maxOpening || 0.002))),
      branch: edgeOrder[i],
      tip: (deg.get(k2) || 0) <= 1
    };
  });
  segments.sort((a, b) => a.second - b.second);
  const heightNorm = ROUND4(Math.max(0, maxV - minV));
  const widthNorm = ROUND4(Math.max(0, maxU - minU));
  return {
    root: bestRoot,
    spanMm: ROUND4(spanMm),
    widthNorm,
    heightNorm,
    forks,
    segments
  };
}

function evalCrackHydraulics(solver) {
  let num = 0, den = 0;
  for (const e of solver.edges) {
    const l = Math.max(0.1, e.length || 1);
    const w = Math.max(0.0005, e.opening || e.maxOpening || 0.002);
    num += l * w * w * w;
    den += l;
  }
  const wEff = den > 0 ? Math.cbrt(num / den) : 0.002;
  let creepMax = 0;
  for (let i = 0; i < solver.creepStrain.length; i++) {
    if (solver.creepStrain[i] > creepMax) creepMax = solver.creepStrain[i];
  }
  return {
    length: solver.length,
    branches: solver.branches,
    degradation: solver.degradation || 0,
    creepMax,
    wEff
  };
}

function computeSeepageLocus(morphology, breakthroughSecond) {
  if (!morphology || !Array.isArray(morphology.segments) || morphology.segments.length === 0) {
    return { u: 0, v: 0.5 };
  }
  const active = breakthroughSecond >= 0
    ? morphology.segments.filter(s => s.second <= breakthroughSecond)
    : [];
  const pool = active.length > 0 ? active : morphology.segments.slice(0, Math.min(4, morphology.segments.length));
  let sumW = 0, sumU = 0, sumV = 0;
  for (const s of pool) {
    const len = Math.max(1e-4, Math.hypot(s.bx - s.ax, s.by - s.ay));
    const op = Math.max(0.0005, s.opening || 0.002);
    const w = op * op * op * len * (s.branch > 0 ? 1.5 : 1.0);
    sumW += w;
    sumU += w * 0.5 * (s.ax + s.bx);
    sumV += w * 0.5 * (s.ay + s.by);
  }
  if (!(sumW > 0)) return { u: 0, v: 0.5 };
  const u = Math.max(-0.35, Math.min(0.35, sumU / sumW));
  const v = Math.max(0.15, Math.min(0.85, sumV / sumW));
  return { u: ROUND4(u), v: ROUND4(v) };
}

function solveCoupled({wall, z, height, start, rate, days, seed, theta}) {
  const g = makeGrid({...hydro.grid, length: 56});
  const event = {...hydro.events[0], z, theta};
  const envGen = makeEnvironment(g, {...hydro.environment, seed}, [event]);
  const water = makeWater(g, hydro.water);
  const cellId = g.cellAt(z, theta);
  const cell = g.cells[cellId];
  const solver = new CrackLabV4({...config, seed, branch: true, maxSubstep: 86400});

  const W_REF = 0.0045; // reference fracture aperture (mm)
  const L_REF = 25.0;   // reference crack length (mm)
  const H_REF = 8.5;    // reference hydrostatic head (m)
  const BASE_GM = solver.options.gm;
  const BASE_GI = solver.options.gi;
  const BASE_DEG = config.longTerm.degradationRate;
  const BASE_CREEP = config.longTerm.creepRate;

  const keys = [];
  const seepageKeys = [];
  let lastCrackTime = 0;
  let penProgress = 0;
  let breakthroughSecond = -1;
  let breakthroughApertureMm = 0;
  let breakthroughLengthMm = 0;
  let initialHeadM = 0;
  let peakPressurePa = 0;
  let peakVolumePerArea = 0;
  let peakConductanceGain = 0;
  let latestPressurePa = 0;
  let latestVolumePerArea = 0;
  let appliedHydroEffect = 0;
  let cur = { length: 0, branches: 0, degradation: 0, creepMax: 0, wEff: 0.004 };

  for (let h = 0; h <= days * 24; h++) {
    const time = (1 + h * rate) * 3600;
    const second = start + h * 3600;
    const isCrackStep = (h === 0) || (h < 120 ? (h % 6 === 0) : (h % 24 === 0));

    if (isCrackStep) {
      // Two-way hydro-mechanical feedback (Seepage -> Crack):
      // Pore-water pressure and lining saturation soften concrete fracture energy (Rehbinder effect)
      // and accelerate hydro-chemical degradation & tensile creep inside CrackLabV4.
      if (breakthroughSecond >= 0 && (latestPressurePa > 0 || latestVolumePerArea > 0)) {
        const sat = Math.min(1, latestVolumePerArea / 0.012);
        const hydroStress = Math.min(1, latestPressurePa / 40000);
        const hydroEffect = 0.6 * sat + 0.4 * hydroStress;
        if (Math.abs(hydroEffect - appliedHydroEffect) > 0.02) {
          solver.setLoad({
            gm: BASE_GM * (1 - 0.14 * hydroEffect),
            gi: BASE_GI * (1 - 0.16 * hydroEffect),
            longTerm: {
              ...config.longTerm,
              degradationRate: BASE_DEG * (1 + 2.6 * hydroEffect),
              creepRate: BASE_CREEP * (1 + 1.2 * hydroEffect)
            }
          });
          appliedHydroEffect = hydroEffect;
        }
      }
      solver.step(time - lastCrackTime);
      lastCrackTime = time;
      cur = evalCrackHydraulics(solver);
      const row = {
        second,
        length: cur.length,
        branches: cur.branches,
        degradation: cur.degradation,
        creep: cur.creepMax,
        fraction: 1 - Math.exp(-Math.sqrt(cur.length / 65) - cur.degradation)
      };
      if (!Object.values(row).every(Number.isFinite) || row.fraction <= 0) {
        throw Error('Invalid coupled crack output ' + JSON.stringify(row));
      }
      row.fraction = Math.min(1, row.fraction);
      keys.push(row);
    }

    // Crack -> Seepage (Darcy lining penetration & Poiseuille cubic-law transmissibility)
    const eBase = envGen.at(time);
    const headM = Math.max(0, eBase.externalHeadM[cellId] - cell.y);
    if (h === 0) initialHeadM = headM;

    const ap2 = Math.pow(cur.wEff / W_REF, 2);
    const ap3 = Math.pow(cur.wEff / W_REF, 3);
    const lenRatio = cur.length / L_REF;
    const branchFactor = 1 + 0.18 * cur.branches;
    const degFactor = 1 + 3.0 * cur.degradation;
    const penDrive = Math.max(0.05, ap2 * Math.sqrt(Math.max(0.1, lenRatio)) * branchFactor * degFactor);
    const transmissibility = Math.max(0.05, ap3 * lenRatio * branchFactor * degFactor);

    if (h > 0 && breakthroughSecond < 0 && headM > 0) {
      const dPen = Math.pow(headM / H_REF, 1.45) * (0.049 + 0.060 * penDrive) * rate;
      penProgress = Math.min(2, penProgress + dPen);
      if (penProgress >= 1.0) {
        breakthroughSecond = second;
        breakthroughApertureMm = cur.wEff;
        breakthroughLengthMm = cur.length;
      }
    }

    if (breakthroughSecond >= 0) {
      const conductanceGain = Math.min(14.0, 1.05 + 1.05 * transmissibility);
      if (conductanceGain > peakConductanceGain) peakConductanceGain = conductanceGain;
      const eCoupled = {
        sourceG: new Float64Array(g.cells.length),
        conductivity: new Float64Array(eBase.conductivity),
        externalHeadM: eBase.externalHeadM,
        drainFactor: eBase.drainFactor
      };
      // Groundwater breaches specifically through the cracked cell; neighboring cells wet via Darcy diffusion.
      eCoupled.sourceG[cellId] = eBase.sourceG[cellId] * conductanceGain;
      eCoupled.conductivity[cellId] = eBase.conductivity[cellId] * (1 + 0.5 * Math.max(0, conductanceGain - 1));
      water.advance(3600 * rate, eCoupled);
      const wSnap = water.snapshot();
      latestVolumePerArea = wSnap.volumeM3[cellId] / cell.area;
      latestPressurePa = wSnap.pressurePa[cellId];
      if (latestVolumePerArea > peakVolumePerArea) peakVolumePerArea = latestVolumePerArea;
      if (latestPressurePa > peakPressurePa) peakPressurePa = latestPressurePa;

      const sRow = {
        second,
        volume: latestVolumePerArea,
        pressure: latestPressurePa,
        fraction: Math.sqrt(latestVolumePerArea / 0.025)
      };
      if (!Object.values(sRow).every(Number.isFinite) || sRow.fraction <= 0) {
        throw Error('Invalid coupled seepage output ' + JSON.stringify(sRow));
      }
      sRow.fraction = Math.min(1, sRow.fraction);
      seepageKeys.push(sRow);
    }
  }

  const finalSnap = solver.snapshot();
  const morphology = extractMorphology(finalSnap.edges, keys.map(k => k.second), start, rate);
  if (!morphology || morphology.segments.length === 0) throw Error('Missing crack morphology');
  const locus = computeSeepageLocus(morphology, breakthroughSecond);
  const coupling = {
    enabled: true,
    breakthroughSecond,
    headM: ROUND4(initialHeadM),
    breakthroughApertureMm: ROUND4(breakthroughApertureMm),
    breakthroughLengthMm: ROUND4(breakthroughLengthMm),
    peakPressurePa: ROUND4(peakPressurePa),
    peakVolumePerArea: ROUND4(peakVolumePerArea),
    peakConductanceGain: ROUND4(peakConductanceGain),
    peakDegradation: ROUND4(cur.degradation),
    locusU: locus.u,
    locusV: locus.v
  };
  return {
    engine: 'CrackLabV4+tunnel42',
    seed,
    keys,
    morphology,
    seepageKeys,
    coupling
  };
}

function solve({wall,z,height,start,wet,rate,days,coupled=false}) {
  if (![z,height,start,rate,days].every(Number.isFinite) || ![0,1,2].includes(wall) ||
      z<0 || z>56 || (wall===2?Math.abs(height)>6:height<0||height>10) || start<0 || !Number.isInteger(start) || rate<=0 || rate>1 ||
      ![3,30].includes(days) || typeof wet!=='boolean' || typeof coupled!=='boolean' || (coupled && wet)) throw Error('Invalid site');
  const seed=(Math.imul(Math.round(z*1000)+1,7919) ^
    Math.imul(Math.round(height*1000)+10000,104729) ^ ((wall+1)*65537))>>>0;
  const theta=wall===2?Math.atan2(height,5):(wall===1?-1:1)*Math.atan2(5,height-5);
  if (coupled) return solveCoupled({wall, z, height, start, rate, days, seed, theta});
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
