/* CrackLab V4.0 core solver (research prototype, uncalibrated).
 * Shared browser/Node implementation. Physical units: mm, MPa, s, J/m^2 input.
 * Coordinate system: x right, y down, 250 x 250 mm region, 1 mm path grid,
 * 10 mm plane-stress continuum mesh (25 x 25 cells).
 */
(function (root, factory) {
  'use strict';
  const C = factory(root);
  if (typeof module === 'object' && module.exports) module.exports = C;
  root.CrackLabV4 = C;
  try { root.CrackLabV4.CrackLabV4 = C; } catch (_) {}
})(typeof globalThis !== 'undefined' ? globalThis : this, function (root) {
  'use strict';
  const VERSION = '4.0';
  const N = 251, S = N * N, M = 25, Q = M + 1;
  const PITCH = 1, COARSE = 10;
  const J_PER_M2_TO_N_PER_MM = 0.001;

  function loadBase() {
    if (root.CrackLabBase && typeof root.CrackLabBase.material === 'function' &&
        typeof root.CrackLabBase.stressField === 'function') return root.CrackLabBase;
    if (typeof require === 'function') {
      const fs = require('fs'), path = require('path'), vm = require('vm');
      const dir = path.join(__dirname, 'baseline', 'V31');
      const sandbox = {};
      vm.createContext(sandbox);
      vm.runInContext(
        fs.readFileSync(path.join(dir, 'stress_basis.js'), 'utf8') + '\n' +
        fs.readFileSync(path.join(dir, 'base.js'), 'utf8'), sandbox);
      if (typeof sandbox.material === 'function' && typeof sandbox.stressField === 'function') {
        return { material: sandbox.material, stressField: sandbox.stressField };
      }
    }
    throw new Error('CrackLabBase (material/stressField) 未加载。');
  }

  const MAT_PROPS = {
    0: { name: 'mortar',    E: 30000, nu: 0.2, ft: 4, GfInput: 180 }, // Gf J/m^2
    1: { name: 'interface', E: 24000, nu: 0.2, ft: 3, GfInput: 120 },
    2: { name: 'aggregate', E: 45000, nu: 0.2, ft: 12, GfInput: 200 }
  };

  const DIRS8 = [[1, 0], [0, 1], [-1, 0], [0, -1], [1, 1], [-1, 1], [-1, -1], [1, -1]];
  const gcd = (a, b) => b ? gcd(b, a % b) : a;
  const ENERGY_DIRS = [];
  for (let y = -5; y <= 5; y++) for (let x = -5; x <= 5; x++) {
    if ((!x && !y) || Math.max(Math.abs(x), Math.abs(y)) > 5) continue;
    if (gcd(Math.abs(x), Math.abs(y)) === 1) ENERGY_DIRS.push([x, y]);
  }
  const WIDE_DIRS = DIRS8.concat([[2,1],[3,1],[3,2]].flatMap(([x,y]) =>
    [[x,y],[y,x],[-x,y],[-y,x],[x,-y],[y,-x],[-x,-y],[-y,-x]]));
  const keyOf = (u, v) => Math.min(u, v) * S + Math.max(u, v);
  const xyOf = u => [u % N, Math.floor(u / N)];
  const cross2 = (a, b, c) => (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]);
  const clamp = (v, a, b) => v < a ? a : v > b ? b : v;
  const isNum = v => Number.isFinite(v);

  function defaultOptions(input) {
    const o = {
      seed: 42, pressure: 0.1, maxSeeds: 3, frac: 34, nonlocal: true,
      // carrier/load history parameters kept compatible with V3.1
      asym: 0.6, angle: 0, patch: 0, stressmode: 2,
      // material / evolution parameters
      gm: 180, gi: 120, tau: 4,
      branch: true, maxBranches: 4,
      // continuum damage / CZM prototype parameters
      residualStiffness: 0.02,
      nonlocalRadiusMm: 10,
      nonlocalSigmaMm: 4,
      damageTimeFactor: 0.055,   // T_visc = tau * factor (uncalibrated demo scale)
      crackDamage: 0.70,
      crackStressFraction: 0.30,
      maxSeedsBlockRadius: 30,
      pathPolicy: 'legacy',
      mixedModeWeight: 0.25,
      selfAvoidRadiusMm: 1.8,
      maxCumulativeTurnDeg: 105,
      tipHistoryEdges: 6,
      branchMinDriveRatio: 0.8,
      parallelSeparationMm: 2.4,
      parallelOverlapMm: 2.0,
      parallelCos: 0.94,
      duplicateDriveFactor: 1.25,
      beamDepth: 3,
      beamWidth: 6,
      turnPenalty: 0.16,
      aggregateDriveFactor: 1.15,
      maxSubstep: 0.125,
      maxSolveIterations: 1200,
      solveRelTol: 1e-7,
      openingGaugeMm: 10,
      longTerm: { fatigue: false, creep: false, degradation: false, fatigueRate: 0.02, creepRate: 8e-7, degradationRate: 1e-3 },
      // optional hooks for validation: custom farField [sx,sy] or stressField fn, material override
      farField: null,
      stressField: null,
      materialGrid: null
    };
    Object.assign(o, input || {});
    if (input && input.longTerm) o.longTerm = Object.assign({}, o.longTerm, input.longTerm);
    return o;
  }

  function loadMat(options, base) {
    if (options.materialGrid && options.materialGrid.length === S) {
      return { m: Uint8Array.from(options.materialGrid), circles: [], count: 0 };
    }
    return base.material(options.seed, options.frac);
  }

  function buildBaseField(options, base) {
    if (Array.isArray(options.farField) && options.farField.length >= 2) {
      return Array.from({ length: N }, () => [options.farField[0], options.farField[1], options.farField[2] || 0]);
    }
    if (typeof options.stressField === 'function') {
      const f = options.stressField(options);
      if (f && f.length === N) return f;
    }
    const f = base.stressField(options);
    // stressField returns 251 [sx,sy]; append zero far-field shear
    return f.map(r => [r[0], r[1], r[2] || 0]);
  }

  class CrackLabV4 {
    constructor(input) {
      const opts = defaultOptions(input);
      const base = loadBase();
      this.base = base;
      this.options = opts;
      this.version = VERSION;
      this.time = 0;

      const matInfo = loadMat(opts, base);
      this.mat = matInfo.m;
      this.circles = matInfo.circles || [];

      // material property tables
      this.Efine = new Float64Array(S);
      this.nufine = new Float64Array(S);
      this.ftfine = new Float64Array(S);
      this.Gffine = new Float64Array(S); // N/mm
      this.eps0 = new Float64Array(S);
      this.epsu = new Float64Array(S);
      const GfNmm = opts.gm * J_PER_M2_TO_N_PER_MM;
      const GiNmm = opts.gi * J_PER_M2_TO_N_PER_MM;
      const lc = opts.nonlocal ? Math.max(1, opts.nonlocalRadiusMm) : 1; // regularisation length mm
      this.charLength = lc;
      for (let i = 0; i < S; i++) {
        const m = this.mat[i];
        const p = MAT_PROPS[m];
        const E = p.E;
        let ft = p.ft, Gf = p.GfInput * J_PER_M2_TO_N_PER_MM;
        if (m === 0) { Gf = GfNmm; }
        else if (m === 1) { Gf = GiNmm; ft = 3; }
        else if (m === 2) { Gf = 0.2; }
        this.Efine[i] = E;
        this.nufine[i] = p.nu;
        this.ftfine[i] = ft;
        this.Gffine[i] = Gf;
        this.eps0[i] = ft / E;
        // Linear softening with crack-band regularisation: epsu*lc = 2*Gf/ft = wc
        this.epsu[i] = m === 2 ? 1 : Math.max(this.eps0[i] * 1.01, 2 * Gf / (ft * lc));
      }

      // fields
      this.damage = new Float32Array(S);
      this.kappa = new Float32Array(S);
      this.stress = new Float64Array(S * 3);
      this.epsLocal = new Float32Array(S);
      this.epsNonlocal = new Float32Array(S);
      this.barrier = new Uint8Array(S);
      this._hNum = new Float64Array(S);
      this._hDen = new Float64Array(S);

      // crack / cohesive network
      this.edges = [];
      this.edgeMap = new Map();
      this.owner = new Map();
      this.rootLinks = new Map();
      this.tips = [];
      this.blockedSites = new Set();
      this.roots = 0;
      this.branches = 0;
      this.joins = 0;
      this.length = 0;
      this.events = [];
      this._siteBlocked = false;
      this.pathPolicy = opts.pathPolicy === 'energy' ? 'energy' : 'legacy';
      this._dirs = this.pathPolicy === 'energy' ? ENERGY_DIRS :
        (opts.pathStencil === 'wide' ? DIRS8.concat([[2,1],[3,1],[3,2]].flatMap(([x,y]) =>
          [[x,y],[y,x],[-x,y],[-y,x],[x,-y],[y,-x],[-x,-y],[-y,-x]])) : DIRS8);

      // energies (N*mm)
      this.bulkDissipation = 0;
      this.cohesiveDissipation = 0;
      this.peakOpening = 0;          // historical maximum opening (mm)
      this.currentPeakOpening = 0;   // current maximum opening (mm)
      this.rollbacks = 0;
      this.failures = 0;
      this.solveCount = 0;

      // build representative initiation sites (independent of load, as V3.1)
      this._buildSites();

      // build continuum FEM mesh
      this._buildFEM();

      // interpolation tables from coarse cell stresses to 251x251 field
      this._buildInterp();

      // load field & initial equilibrium at t=0 (no damage evolution yet)
      this._updateBaseField();
      this._solveEquilibrium();
      this._computeStressField();
      this._convergence = { converged: true, residual: 0, iterations: 0, relativeResidual: 0 };

      // isolated long-term / slow-variable prototype state (uncalibrated, default off)
      this.creepStrain = new Float32Array(S);
      this.degradation = 0;
      this.fatigueCycles = 0;
      this.fatigueHalfCycles = 0;
      this._fatiguePendingCycles = 0;
      this._fatigueToApply = 0;
      this._loadDir = 0;
      this.fatigueAppliedCycles = 0;

      this.lastLoad = {
        pressure: opts.pressure, asym: opts.asym, angle: opts.angle,
        patch: opts.patch, stressmode: opts.stressmode
      };
      this.status = '尚未起裂';
      this._refreshEdgeGeometry();
      this._updateOpenings(false);
      this._updateStatus();
    }

    _buildSites() {
      const rank = new Float64Array(M * M).fill(Infinity);
      this.sites = [];
      for (let y = 1; y < N - 1; y++) {
        for (let x = 1; x < N - 1; x++) {
          const u = y * N + x, m = this.mat[u];
          if (m === 2) continue;
          const cx = Math.min(M - 1, Math.floor(x / COARSE));
          const cy = Math.min(M - 1, Math.floor(y / COARSE));
          const k = cy * M + cx;
          const r = (1 - m) * 100 + (x % COARSE - 5) ** 2 + (y % COARSE - 5) ** 2;
          if (r < rank[k]) { rank[k] = r; this.sites[k] = u; }
        }
      }
    }

    _buildFEM() {
      const ND = 2 * Q * Q;
      this.ND = ND;
      this.boundary = new Uint8Array(ND).fill(1);
      this.freeDofs = [];
      this.diag = new Float64Array(ND);
      this.u = new Float64Array(ND);
      this.v = new Float64Array(ND);
      this.cohForce = new Float64Array(ND);
      this._tmp = new Float64Array(ND);

      for (let j = 0; j < Q; j++) {
        for (let i = 0; i < Q; i++) {
          const node = j * Q + i;
          const onB = i === 0 || j === 0 || i === M || j === M;
          if (onB) {
            this.boundary[2 * node] = 1;
            this.boundary[2 * node + 1] = 1;
          } else {
            this.boundary[2 * node] = 0;
            this.boundary[2 * node + 1] = 0;
            this.freeDofs.push(2 * node, 2 * node + 1);
          }
        }
      }

      // coarse cell effective material from fine grid composition
      this.cellD = new Float64Array(M * M * 3); // D0,D1,D2
      this.cellE = new Float64Array(M * M);
      this.cellScale = new Float64Array(M * M).fill(1);
      this.cellDavg = new Float64Array(M * M);
      this.cellCount = new Uint32Array(M * M);
      const Esum = new Float64Array(M * M);
      for (let y = 0; y < N; y++) {
        const cy = Math.min(M - 1, Math.floor(y / COARSE));
        for (let x = 0; x < N; x++) {
          const cx = Math.min(M - 1, Math.floor(x / COARSE));
          const c = cy * M + cx, u = y * N + x;
          Esum[c] += this.Efine[u];
          this.cellCount[c]++;
        }
      }
      for (let c = 0; c < M * M; c++) {
        const E = Esum[c] / Math.max(1, this.cellCount[c]);
        this.cellE[c] = E;
        const nu = 0.2;
        this.cellD[c * 3] = E / (1 - nu * nu);
        this.cellD[c * 3 + 1] = E * nu / (1 - nu * nu);
        this.cellD[c * 3 + 2] = E / (2 * (1 + nu));
      }

      this.tris = [];
      for (let y = 0; y < M; y++) {
        for (let x = 0; x < M; x++) {
          const a = y * Q + x, b = a + 1, c = a + Q, d = c + 1;
          const cell = y * M + x;
          for (const nodes of [[a, b, d], [a, d, c]]) {
            const p = nodes.map(k => [COARSE * (k % Q), COARSE * Math.floor(k / Q)]);
            const B = new Float64Array(18);
            for (let i = 0; i < 3; i++) {
              const j = (i + 1) % 3, k = (i + 2) % 3;
              const gx = (p[j][1] - p[k][1]) / 100, gy = (p[k][0] - p[j][0]) / 100;
              B[i * 2] = gx; B[6 + i * 2 + 1] = gy;
              B[12 + i * 2] = gy; B[12 + i * 2 + 1] = gx;
            }
            const idx = [];
            for (let n of nodes) { idx.push(2 * n, 2 * n + 1); }
            const k0 = new Float64Array(36);
            const D0 = this.cellD[cell * 3], D1 = this.cellD[cell * 3 + 1], D2 = this.cellD[cell * 3 + 2];
            for (let i = 0; i < 6; i++) {
              for (let j = 0; j < 6; j++) {
                k0[i * 6 + j] = 50 * (
                  B[i] * (D0 * B[j] + D1 * B[6 + j]) +
                  B[6 + i] * (D1 * B[j] + D0 * B[6 + j]) +
                  B[12 + i] * D2 * B[12 + j]
                );
              }
            }
            this.tris.push({ cell, idx: Int32Array.from(idx), B, k0 });
          }
        }
      }
      this.sk = new Float64Array(this.tris.length * 36);
      this.cellStress = new Float64Array(M * M * 3);
      this._updateStiffness();
    }

    _buildInterp() {
      const S4 = S * 4;
      this.iIdx = new Uint16Array(S4);
      this.iW = new Float32Array(S4);
      for (let y = 0; y < N; y++) {
        const b = clamp(y / COARSE - 0.5, 0, M - 1);
        const j = Math.min(M - 2, Math.floor(b));
        const v = b - j;
        for (let x = 0; x < N; x++) {
          const a = clamp(x / COARSE - 0.5, 0, M - 1);
          const i = Math.min(M - 2, Math.floor(a));
          const u = a - i;
          const k = (y * N + x) * 4;
          const o = j * M + i;
          this.iIdx[k] = o;
          this.iIdx[k + 1] = o + 1;
          this.iIdx[k + 2] = o + M;
          this.iIdx[k + 3] = o + M + 1;
          this.iW[k] = (1 - u) * (1 - v);
          this.iW[k + 1] = u * (1 - v);
          this.iW[k + 2] = (1 - u) * v;
          this.iW[k + 3] = u * v;
        }
      }
    }

    _updateBaseField() {
      this.baseField = buildBaseField(this.options, this.base);
      const c = this.baseField[125] || [0, 0, 0];
      this.centerField = [c[0], c[1], c[2] || 0];
      this.baseDelta = new Float64Array(N * 3);
      for (let x = 0; x < N; x++) {
        const r = this.baseField[x] || c;
        this.baseDelta[x * 3] = r[0] - c[0];
        this.baseDelta[x * 3 + 1] = r[1] - c[1];
        this.baseDelta[x * 3 + 2] = (r[2] || 0) - (c[2] || 0);
      }
    }

    _updateStiffness() {
      const residual = clamp(this.options.residualStiffness, 0, 0.5);
      // Map fine damage to coarse cells: average over fine points mapped to each cell
      const sum = this.cellDavg;
      sum.fill(0);
      for (let y = 0; y < N; y++) {
        const cy = Math.min(M - 1, Math.floor(y / COARSE));
        for (let x = 0; x < N; x++) {
          const cx = Math.min(M - 1, Math.floor(x / COARSE));
          sum[cy * M + cx] += this.damage[y * N + x];
        }
      }
      const deg = clamp(this.degradation || 0, 0, 0.5);
      const degE = 1 - 0.25 * deg;
      for (let c = 0; c < M * M; c++) {
        const dAvg = clamp(sum[c] / Math.max(1, this.cellCount[c]), 0, 1);
        this.cellDavg[c] = dAvg;
        this.cellScale[c] = (residual + (1 - residual) * (1 - dAvg)) * degE;
      }
      for (let t = 0; t < this.tris.length; t++) {
        const tri = this.tris[t], sc = this.cellScale[tri.cell], off = t * 36;
        for (let k = 0; k < 36; k++) this.sk[off + k] = tri.k0[k] * sc;
      }
    }

    _apply(u, out) {
      const ND = this.ND, sk = this.sk, tris = this.tris;
      out.fill(0);
      for (let t = 0; t < tris.length; t++) {
        const tri = tris[t], idx = tri.idx, off = t * 36;
        const u0 = u[idx[0]], u1 = u[idx[1]], u2 = u[idx[2]];
        const u3 = u[idx[3]], u4 = u[idx[4]], u5 = u[idx[5]];
        for (let i = 0; i < 6; i++) {
          const b = off + i * 6;
          const f = sk[b] * u0 + sk[b + 1] * u1 + sk[b + 2] * u2 +
                    sk[b + 3] * u3 + sk[b + 4] * u4 + sk[b + 5] * u5;
          out[idx[i]] += f;
        }
      }
      // keep unused ND local reference for readability
      if (ND < 0) return out;
    }

    _cohesiveForces() {
      const f = this.cohForce;
      f.fill(0);
      if (!this.edges.length) return f;
      const probe = this.options.openingGaugeMm * 0.5;
      for (const e of this.edges) {
        const tr = e.traction || 0;
        if (!(tr > 0)) continue;
        const F = tr * e.length;
        const n = e.normal;
        const mx = (e.from[0] + e.to[0]) * 0.5, my = (e.from[1] + e.to[1]) * 0.5;
        const px = mx + n[0] * probe, py = my + n[1] * probe;
        const qx = mx - n[0] * probe, qy = my - n[1] * probe;
        // plus face is pulled toward minus face (-n), minus face toward plus (+n)
        this._addNodeForce(f, px, py, -F * n[0], -F * n[1]);
        this._addNodeForce(f, qx, qy, F * n[0], F * n[1]);
      }
      return f;
    }

    _addNodeForce(f, x, y, fx, fy) {
      let a = clamp(x / COARSE, 0, M), b = clamp(y / COARSE, 0, M);
      const i = Math.min(M - 1, Math.floor(a)), j = Math.min(M - 1, Math.floor(b));
      const u = a - i, v = b - j;
      const w = [(1 - u) * (1 - v), u * (1 - v), (1 - u) * v, u * v];
      const nodes = [j * Q + i, j * Q + i + 1, (j + 1) * Q + i, (j + 1) * Q + i + 1];
      for (let k = 0; k < 4; k++) {
        const node = nodes[k];
        f[2 * node] += w[k] * fx;
        f[2 * node + 1] += w[k] * fy;
      }
    }

    _boundaryDisplacement() {
      const ub = new Float64Array(this.ND);
      const E = 30000, nu = 0.2; // reference affine far-field mapping as V3.1
      const sx = this.centerField[0], sy = this.centerField[1];
      const ex = (sx - nu * sy) / E, ey = (sy - nu * sx) / E;
      const shear = (this.centerField[2] || 0) * (1 + nu) / E;
      for (let j = 0; j < Q; j++) {
        for (let i = 0; i < Q; i++) {
          const node = j * Q + i;
          if (!this.boundary[2 * node] && !this.boundary[2 * node + 1]) continue;
          ub[2 * node] = ex * (COARSE * i - 125) + shear * (COARSE * j - 125);
          ub[2 * node + 1] = ey * (COARSE * j - 125) + shear * (COARSE * i - 125);
        }
      }
      return ub;
    }

    _solveEquilibrium() {
      this._updateStiffness();
      const ND = this.ND, free = this.freeDofs;
      const ub = this._boundaryDisplacement();
      const coh = this._cohesiveForces();

      // Dirichlet load vector bDir = -K * ub (only boundary entries of ub nonzero)
      this._apply(ub, this._tmp);
      const bDirNorm = Math.sqrt(free.reduce((s, i) => s + this._tmp[i] * this._tmp[i], 0));
      let fCohNorm = Math.sqrt(free.reduce((s, i) => s + coh[i] * coh[i], 0));

      // full displacement vector with boundary prescribed and warm-started interior
      const u = this.u;
      for (let j = 0; j < Q; j++) {
        for (let i = 0; i < Q; i++) {
          const node = j * Q + i;
          if (this.boundary[2 * node]) u[2 * node] = ub[2 * node];
          if (this.boundary[2 * node + 1]) u[2 * node + 1] = ub[2 * node + 1];
        }
      }
      // if never solved, initialise interior from affine field (better warm start)
      if (!this._hasSolved) {
        const E = 30000, nu = 0.2, sx = this.centerField[0], sy = this.centerField[1];
        const ex = (sx - nu * sy) / E, ey = (sy - nu * sx) / E;
        const shear = (this.centerField[2] || 0) * (1 + nu) / E;
        for (let j = 1; j < M; j++) for (let i = 1; i < M; i++) {
          const node = j * Q + i;
          u[2 * node] = ex * (COARSE * i - 125) + shear * (COARSE * j - 125);
          u[2 * node + 1] = ey * (COARSE * j - 125) + shear * (COARSE * i - 125);
        }
        this._hasSolved = true;
      }

      // diagonal preconditioner
      const diag = this.diag;
      diag.fill(0);
      for (let t = 0; t < this.tris.length; t++) {
        const tri = this.tris[t], idx = tri.idx, off = t * 36;
        for (let i = 0; i < 6; i++) diag[idx[i]] += this.sk[off + i * 6 + i];
      }
      for (let i = 0; i < ND; i++) if (!(diag[i] > 0)) diag[i] = 1;

      // residual r = coh - K*u on free dofs
      this._apply(u, this._tmp);
      const r = new Float64Array(ND), p = new Float64Array(ND), ap = new Float64Array(ND), z = new Float64Array(ND);
      let rr = 0;
      for (const i of free) {
        r[i] = coh[i] - this._tmp[i];
        rr += r[i] * r[i];
      }
      const ref = Math.max(1e-12, Math.sqrt(bDirNorm * bDirNorm + fCohNorm * fCohNorm));
      const tolAbs = Math.max(1e-9, this.options.solveRelTol * ref);
      let residual = Math.sqrt(rr), iterations = 0, converged = residual <= tolAbs;
      const maxIter = Math.max(20, this.options.maxSolveIterations);

      if (!converged) {
        for (const i of free) { z[i] = r[i] / diag[i]; p[i] = z[i]; }
        let rz = 0;
        for (const i of free) rz += r[i] * z[i];
        while (iterations < maxIter) {
          this._apply(p, ap);
          let pap = 0;
          for (const i of free) pap += p[i] * ap[i];
          if (!(pap > 0) || !isNum(pap)) break;
          const alpha = rz / pap;
          for (const i of free) {
            u[i] += alpha * p[i];
            r[i] -= alpha * ap[i];
          }
          rr = 0;
          for (const i of free) rr += r[i] * r[i];
          residual = Math.sqrt(rr);
          iterations++;
          if (residual <= tolAbs) { converged = true; break; }
          let rzNew = 0;
          for (const i of free) {
            z[i] = r[i] / diag[i];
            rzNew += r[i] * z[i];
          }
          if (!isNum(rzNew) || Math.abs(rz) < 1e-300) break;
          const beta = rzNew / rz;
          for (const i of free) p[i] = z[i] + beta * p[i];
          rz = rzNew;
        }
      }
      this.solveCount++;
      let finite = true;
      for (const i of free) if (!isNum(u[i])) { finite = false; break; }
      if (!finite) {
        this.failures++;
        for (let i = 0; i < ND; i++) u[i] = 0;
        this._hasSolved = false;
        converged = false;
        residual = 1;
        this._apply(u, this._tmp);
      }
      this._convergence = {
        converged,
        finite,
        residual,
        relativeResidual: residual / ref,
        iterations,
        tolerance: tolAbs,
        scale: ref
      };
      this._computeCoarseStress();
      this.v.set(u);
    }

    _computeCoarseStress() {
      const cs = this.cellStress;
      cs.fill(0);
      const u = this.u;
      for (let t = 0; t < this.tris.length; t++) {
        const tri = this.tris[t], idx = tri.idx, B = tri.B, sc = this.cellScale[tri.cell];
        let ex = 0, ey = 0, g = 0;
        for (let j = 0; j < 6; j++) {
          const val = u[idx[j]];
          ex += B[j] * val; ey += B[6 + j] * val; g += B[12 + j] * val;
        }
        const D0 = this.cellD[tri.cell * 3], D1 = this.cellD[tri.cell * 3 + 1], D2 = this.cellD[tri.cell * 3 + 2];
        const sx = sc * (D0 * ex + D1 * ey);
        const sy = sc * (D1 * ex + D0 * ey);
        const sxy = sc * D2 * g;
        const off = tri.cell * 3;
        cs[off] += sx * 0.5; cs[off + 1] += sy * 0.5; cs[off + 2] += sxy * 0.5;
      }
    }

    _computeStressField() {
      const stress = this.stress, cs = this.cellStress;
      for (let y = 0; y < N; y++) {
        for (let x = 0; x < N; x++) {
          const i = y * N + x, k = i * 4;
          const a = this.iIdx[k], b = this.iIdx[k + 1], c = this.iIdx[k + 2], d = this.iIdx[k + 3];
          const wa = this.iW[k], wb = this.iW[k + 1], wc = this.iW[k + 2], wd = this.iW[k + 3];
          const a3 = a * 3, b3 = b * 3, c3 = c * 3, d3 = d * 3;
          const sx = wa * cs[a3] + wb * cs[b3] + wc * cs[c3] + wd * cs[d3] + this.baseDelta[x * 3];
          const sy = wa * cs[a3 + 1] + wb * cs[b3 + 1] + wc * cs[c3 + 1] + wd * cs[d3 + 1] + this.baseDelta[x * 3 + 1];
          const sxy = wa * cs[a3 + 2] + wb * cs[b3 + 2] + wc * cs[c3 + 2] + wd * cs[d3 + 2] + this.baseDelta[x * 3 + 2];
          stress[i * 3] = sx; stress[i * 3 + 1] = sy; stress[i * 3 + 2] = sxy;
        }
      }
    }

    _principal(x, y) {
      const i = y * N + x;
      const sx = this.stress[i * 3], sy = this.stress[i * 3 + 1], sxy = this.stress[i * 3 + 2];
      const avg = (sx + sy) * 0.5, rad = Math.hypot((sx - sy) * 0.5, sxy);
      return [avg + rad, avg - rad, sx, sy, sxy];
    }

    _stressAt(x, y) {
      const fx = clamp(x, 0, N - 1), fy = clamp(y, 0, N - 1);
      const i = Math.round(fx), j = Math.round(fy);
      return [this.stress[(j * N + i) * 3], this.stress[(j * N + i) * 3 + 1], this.stress[(j * N + i) * 3 + 2]];
    }

    _damageAt(x, y) {
      const i = clamp(Math.round(x), 0, N - 1), j = clamp(Math.round(y), 0, N - 1);
      return this.damage[j * N + i];
    }

    _dispAt(x, y) {
      let a = clamp(x / COARSE, 0, M), b = clamp(y / COARSE, 0, M);
      const i = Math.min(M - 1, Math.floor(a)), j = Math.min(M - 1, Math.floor(b));
      const u = a - i, v = b - j;
      const uf = this.u;
      const n00 = j * Q + i, n10 = n00 + 1, n01 = n00 + Q, n11 = n01 + 1;
      const w00 = (1 - u) * (1 - v), w10 = u * (1 - v), w01 = (1 - u) * v, w11 = u * v;
      return [
        w00 * uf[2 * n00] + w10 * uf[2 * n10] + w01 * uf[2 * n01] + w11 * uf[2 * n11],
        w00 * uf[2 * n00 + 1] + w10 * uf[2 * n10 + 1] + w01 * uf[2 * n01 + 1] + w11 * uf[2 * n11 + 1]
      ];
    }

    _refreshEdgeGeometry() {
      for (const e of this.edges) {
        const dx = e.to[0] - e.from[0], dy = e.to[1] - e.from[1];
        const l = Math.hypot(dx, dy);
        e.length = l;
        e.normal = [-dy / l, dx / l];
        e.tangent = [dx / l, dy / l];
      }
    }

    _cohesiveTraction(w, maxW, ft, wc) {
      if (!(w > 0)) return 0;
      if (!(maxW > 0)) maxW = 0;
      const envAtMax = ft * Math.max(0, 1 - maxW / wc);
      if (w >= maxW - 1e-12) {
        return ft * Math.max(0, 1 - w / wc);
      }
      // unloading/reloading secant to origin from (maxW, envAtMax)
      return maxW > 1e-15 ? envAtMax * (w / maxW) : ft;
    }

    _cohesiveEnergyPerLength(maxW, ft, wc) {
      if (!(maxW > 0)) return 0;
      if (maxW >= wc) return 0.5 * ft * wc; // Gf_rem, saturation; opening may continue beyond wc
      return ft * maxW - 0.5 * ft * maxW * maxW / wc;
    }

    _updateOpenings(updateEnergy = true) {
      if (!this.edges.length) { this.currentPeakOpening = 0; return; }
      const probe = this.options.openingGaugeMm * 0.5;
      let peak = 0, histPeak = 0;
      let dCoh = 0;
      for (const e of this.edges) {
        const mx = (e.from[0] + e.to[0]) * 0.5, my = (e.from[1] + e.to[1]) * 0.5;
        const n = e.normal;
        const up = this._dispAt(mx + n[0] * probe, my + n[1] * probe);
        const um = this._dispAt(mx - n[0] * probe, my - n[1] * probe);
        const jump = (up[0] - um[0]) * n[0] + (up[1] - um[1]) * n[1];
        const w = Math.max(0, jump); // compression closes, never negative
        const oldMax = e.maxOpening || 0;
        const newMax = Math.max(oldMax, w);
        e.opening = w;
        e.maxOpening = newMax;
        e.traction = this._cohesiveTraction(w, newMax, e.ftCoh, e.wc);
        if (updateEnergy) {
          const oldG = this._cohesiveEnergyPerLength(oldMax, e.ftCoh, e.wc);
          const newG = this._cohesiveEnergyPerLength(newMax, e.ftCoh, e.wc);
          const de = Math.max(0, newG - oldG) * e.length;
          e.energy += de;
          dCoh += de;
        }
        if (w > peak) peak = w;
        if (newMax > histPeak) histPeak = newMax;
      }
      if (updateEnergy) this.cohesiveDissipation += dCoh;
      this.currentPeakOpening = peak;
      if (histPeak > this.peakOpening) this.peakOpening = histPeak;
    }

    _nonlocalAverage(dtEps) {
      // Barrier-aware separable weighted average (Gaussian kernel, radius R).
      // Aggregate and currently opened crack cells block averaging across them.
      const R = Math.max(1, Math.round(this.options.nonlocalRadiusMm));
      const sigma = Math.max(0.5, this.options.nonlocalSigmaMm);
      const kern = new Float64Array(R + 1);
      for (let d = 0; d <= R; d++) kern[d] = Math.exp(-(d * d) / (2 * sigma * sigma));
      const barrier = this.barrier, mat = this.mat;
      const src = dtEps;
      const hNum = this._hNum, hDen = this._hDen;
      const out = this.epsNonlocal;

      // horizontal pass
      for (let y = 0; y < N; y++) {
        const row = y * N;
        for (let x = 0; x < N; x++) {
          const i = row + x;
          if (barrier[i] || mat[i] === 2) { hNum[i] = 0; hDen[i] = 0; continue; }
          let num = kern[0] * src[i], den = kern[0];
          for (let d = 1; d <= R; d++) {
            const xl = x - d;
            if (xl < 0) break;
            const j = row + xl;
            if (barrier[j] || mat[j] === 2) break;
            const w = kern[d]; num += w * src[j]; den += w;
          }
          for (let d = 1; d <= R; d++) {
            const xr = x + d;
            if (xr >= N) break;
            const j = row + xr;
            if (barrier[j] || mat[j] === 2) break;
            const w = kern[d]; num += w * src[j]; den += w;
          }
          hNum[i] = num; hDen[i] = den;
        }
      }
      // vertical pass
      for (let y = 0; y < N; y++) {
        for (let x = 0; x < N; x++) {
          const i = y * N + x;
          if (barrier[i] || mat[i] === 2) { out[i] = 0; continue; }
          let num = hNum[i], den = hDen[i];
          for (let d = 1; d <= R; d++) {
            const yu = y - d;
            if (yu < 0) break;
            const j = yu * N + x;
            if (barrier[j] || mat[j] === 2) break;
            const w = kern[d]; num += w * hNum[j]; den += w * hDen[j];
          }
          for (let d = 1; d <= R; d++) {
            const yd = y + d;
            if (yd >= N) break;
            const j = yd * N + x;
            if (barrier[j] || mat[j] === 2) break;
            const w = kern[d]; num += w * hNum[j]; den += w * hDen[j];
          }
          out[i] = den > 1e-15 ? num / den : 0;
        }
      }
    }

    _updateDamage(subdt) {
      const lt = this.options.longTerm || {};
      const deg = clamp(this.degradation || 0, 0, 0.5);
      // local equivalent tensile strain from current degraded stress (+ creep strain while in tension)
      const stress = this.stress, eps = this.epsLocal, creep = this.creepStrain;
      const creepRate = lt.creep ? Math.max(0, lt.creepRate ?? 8e-7) : 0;
      for (let i = 0; i < S; i++) {
        const m = this.mat[i];
        if (m === 2) { eps[i] = 0; continue; }
        const sx = stress[i * 3], sy = stress[i * 3 + 1], sxy = stress[i * 3 + 2];
        const s1 = (sx + sy) * 0.5 + Math.hypot((sx - sy) * 0.5, sxy);
        if (s1 > 0) {
          const ftHere = this.ftfine[i] * (1 - 0.5 * deg);
          if (creepRate > 0) {
            const ratio = s1 / Math.max(1e-9, ftHere);
            if (ratio > 0.2) {
              const c = creep[i] + creepRate * subdt * (ratio - 0.2);
              creep[i] = Math.min(0.05, c);
            }
          }
          eps[i] = s1 / (this.Efine[i] * (1 - 0.25 * deg)) + creep[i];
        } else {
          eps[i] = 0;
        }
      }
      let epsNl;
      if (this.options.nonlocal) {
        this._nonlocalAverage(eps);
        epsNl = this.epsNonlocal;
      } else {
        epsNl = eps;
      }

      const tv = Math.max(1e-6, this.options.tau * this.options.damageTimeFactor);
      const alpha = 1 - Math.exp(-subdt / tv);
      const lc = this.charLength;
      const D = this.damage, kappa = this.kappa, mat = this.mat;
      let changed = false, maxDelta = 0, dEnergy = 0;
      for (let i = 0; i < S; i++) {
        const m = mat[i];
        if (m === 2) continue;
        const e = epsNl[i];
        const kold = kappa[i];
        const knew = e > kold ? e : kold;
        if (knew !== kold) kappa[i] = knew;
        const ftBase = this.ftfine[i], EBase = this.Efine[i];
        const ft = ftBase * (1 - 0.5 * deg);
        const E = EBase * (1 - 0.25 * deg);
        const e0 = ft / E;
        let eu = this.epsu[i];
        if (deg > 0) eu = Math.max(e0 * 1.01, 2 * this.Gffine[i] / (ft * lc));
        let Deq = 0;
        if (knew > e0) {
          if (knew >= eu) Deq = 1;
          else Deq = 1 - ft * (eu - knew) / ((eu - e0) * E * knew);
        }
        if (Deq > 1) Deq = 1; else if (Deq < 0) Deq = 0;
        // Only grow while current loading still drives tensile strain (freeze on unload/compression/zero load)
        const active = e > e0 && e >= kold * 0.5;
        const dOld = D[i];
        if (active && Deq > dOld) {
          const dNew = dOld + (Deq - dOld) * alpha;
          if (dNew > dOld + 1e-12) {
            D[i] = dNew;
            changed = true;
            const inc = dNew - dOld;
            if (inc > maxDelta) maxDelta = inc;
            dEnergy += (this.Gffine[i] / lc) * inc;
          }
        }
      }

      // Fatigue prototype: discrete cycles from load reversals add damage only in tensile zones.
      // Constant load creates no reversals and therefore zero fatigue cycles/damage.
      if (lt.fatigue && this._fatigueToApply > 0) {
        const cycles = this._fatigueToApply;
        this._fatigueToApply = 0;
        this.fatigueAppliedCycles += cycles;
        const fatRate = Math.max(0, lt.fatigueRate ?? 0.02);
        if (fatRate > 0) {
          for (let i = 0; i < S; i++) {
            if (mat[i] === 2) continue;
            const e0 = this.eps0[i];
            const e = epsNl[i];
            if (!(e > e0)) continue;
            const over = clamp(e / e0 - 1, 0, 4);
            const inc = Math.min(1 - D[i], fatRate * cycles * (0.2 + over));
            if (inc > 1e-12) {
              D[i] += inc;
              if (inc > maxDelta) maxDelta = inc;
              changed = true;
              dEnergy += (this.Gffine[i] / lc) * inc;
            }
          }
        }
      }
      if (dEnergy > 0) this.bulkDissipation += dEnergy;
      return { changed, maxDelta };
    }

    _markBarriers() {
      const b = this.barrier;
      b.fill(0);
      if (!this.edges.length) return;
      for (const e of this.edges) {
        if ((e.opening || 0) > 1e-12 || (e.maxOpening || 0) > 1e-9) {
          const x = Math.round((e.from[0] + e.to[0]) * 0.5);
          const y = Math.round((e.from[1] + e.to[1]) * 0.5);
          const k = clamp(y, 0, N - 1) * N + clamp(x, 0, N - 1);
          b[k] = 1;
          // include endpoint nodes to sever nonlocal averaging across the discrete crack
          b[e.from[1] * N + e.from[0]] = 1;
          b[e.to[1] * N + e.to[0]] = 1;
        }
      }
    }

    _clearEdge(u, i, j) {
      const [x, y] = xyOf(u);
      const a = x + i, b = y + j;
      if (a < 0 || b < 0 || a >= N || b >= N) return false;
      if (this.options.pathPolicy === 'energy') return true; // aggregate is a high-energy path, not an absolute barrier
      if (this.mat[u] === 2 || this.mat[b * N + a] === 2) return false;
      if (this.options.pathStencil === 'wide') {
        // Conservative supercover: the segment may not intersect an aggregate pixel square.
        for (let yy = Math.min(y,b); yy <= Math.max(y,b); yy++) for (let xx = Math.min(x,a); xx <= Math.max(x,a); xx++) {
          if (this.mat[yy*N+xx] !== 2) continue;
          let lo=0,hi=1;
          for (const [center,origin,dir] of [[xx,x,i],[yy,y,j]]) {
            if (!dir) { if (Math.abs(center-origin)>.5) hi=-1; continue; }
            const a0=(center-.5-origin)/dir,a1=(center+.5-origin)/dir;
            lo=Math.max(lo,Math.min(a0,a1));hi=Math.min(hi,Math.max(a0,a1));
          }
          if (lo<=hi) return false;
        }
        return true;
      }
      if (!i || !j) return true;
      if (Math.abs(i * j) === 1) {
        return this.mat[u + i] !== 2 && this.mat[u + j * N] !== 2;
      }
      return true;
    }

    _rootFind(root) {
      let p = this.rootLinks.get(root);
      if (p === undefined) { this.rootLinks.set(root, root); return root; }
      if (p !== root) { p = this._rootFind(p); this.rootLinks.set(root, p); }
      return p;
    }

    _rootUnion(a, b) {
      const ra = this._rootFind(a), rb = this._rootFind(b);
      if (ra !== rb) this.rootLinks.set(Math.max(ra, rb), Math.min(ra, rb));
    }

    _closeParallelConflict(u, v, rootStart, info) {
      const sep = this.options.parallelSeparationMm ?? 2.4;
      const overlapMin = this.options.parallelOverlapMm ?? 2.0;
      const cosMin = this.options.parallelCos ?? 0.94;
      const dx = v % N - u % N, dy = Math.floor(v / N) - Math.floor(u / N);
      const l = Math.hypot(dx, dy), tx = dx / l, ty = dy / l, nx = -ty, ny = tx;
      const ax = u % N, ay = Math.floor(u / N);
      for (const h of this.edges) {
        if (rootStart !== undefined && h.root === rootStart && (h.u === u || h.v === u)) continue;
        const ht = h.tangent || [ (h.to[0]-h.from[0])/(h.length||1), (h.to[1]-h.from[1])/(h.length||1) ];
        if (Math.abs(tx * ht[0] + ty * ht[1]) < cosMin) continue;
        const ca = (h.from[0] - ax) * tx + (h.from[1] - ay) * ty;
        const da = (h.to[0] - ax) * tx + (h.to[1] - ay) * ty;
        const overlap = Math.min(l, Math.max(ca, da)) - Math.max(0, Math.min(ca, da));
        if (overlap <= overlapMin) continue;
        const nc = Math.abs((h.from[0] - ax) * nx + (h.from[1] - ay) * ny);
        const nd = Math.abs((h.to[0] - ax) * nx + (h.to[1] - ay) * ny);
        if (Math.min(nc, nd) > sep) continue;
        if (h.root === rootStart) return true;
        const factor = rootStart === undefined ? (this.options.duplicateDriveFactor ?? 1.25) : 1.1;
        if ((info.drive ?? info.snn) <= (h.drive ?? 0) * factor) return true;
      }
      return false;
    }

    _tooCloseToOwnPath(u, v, root) {
      // A crack may bend, but after leaving a node it cannot curl back beside its own older path.
      // Edges joined to the current tip are excluded so ordinary propagation/branching is allowed.
      if (root === undefined) return false;
      const R = Math.max(0, this.options.selfAvoidRadiusMm || 0);
      if (!R) return false;
      const [vx, vy] = xyOf(v);
      for (const e of this.edges) {
        if (e.root !== root || e.u === u || e.v === u) continue;
        const ax = e.from[0], ay = e.from[1], bx = e.to[0], by = e.to[1];
        const dx = bx - ax, dy = by - ay, den = dx * dx + dy * dy;
        const t = den > 0 ? Math.max(0, Math.min(1, ((vx - ax) * dx + (vy - ay) * dy) / den)) : 0;
        if (Math.hypot(vx - (ax + dx * t), vy - (ay + dy * t)) < R) return true;
      }
      return false;
    }

    _edgeInfo(u, v) {
      const [x, y] = xyOf(u);
      const dx = v % N - x, dy = Math.floor(v / N) - y;
      const l = Math.hypot(dx, dy);
      const nx = -dy / l, ny = dx / l;
      const mx = x + dx * 0.5, my = y + dy * 0.5;
      const s = this._stressAt(mx, my);
      const snn = nx * nx * s[0] + ny * ny * s[1] + 2 * nx * ny * s[2];
      const s1 = (s[0] + s[1]) * 0.5 + Math.hypot((s[0] - s[1]) * 0.5, s[2]);
      const tx = dx / l, ty = dy / l;
      // Complete local in-plane tensor on the candidate crack plane: normal + mode-II shear.
      const tau = nx * tx * s[0] + ny * ty * s[1] + (nx * ty + ny * tx) * s[2];
      const d = this._damageAt(mx, my);
      let ft = Math.min(this.ftfine[u], this.ftfine[v]);
      let gf = 0.5 * (this.Gffine[u] + this.Gffine[v]);
      let aggregateFraction = 0;
      if (this.options.pathPolicy === 'energy') {
        const steps = Math.max(1, Math.ceil(l * 2));
        let agg = 0;
        for (let k = 0; k < steps; k++) {
          const t = (k + 0.5) / steps;
          const ix = Math.min(N - 1, Math.max(0, Math.floor(x + dx * t)));
          const iy = Math.min(N - 1, Math.max(0, Math.floor(y + dy * t)));
          if (this.mat[iy * N + ix] === 2) agg++;
        }
        aggregateFraction = agg / steps;
        if (aggregateFraction > 0) {
          const pAgg = aggregateFraction;
          ft = (1 - pAgg) * ft + pAgg * 12;
          gf = (1 - pAgg) * gf + pAgg * 0.2;
        }
      }
      return { l, nx, ny, tx, ty, mx, my, snn, tau, s1, d, ft, gf, aggregateFraction };
    }

    _candidateReady(u, v) {
      const id = keyOf(u, v);
      if (this.edgeMap.has(id)) return null;
      const [x1, y1] = xyOf(u), [x2, y2] = xyOf(v);
      if (this.options.pathPolicy === 'energy' &&
          (x1 === 0 || y1 === 0 || x1 === N-1 || y1 === N-1 || x2 === 0 || y2 === 0 || x2 === N-1 || y2 === N-1)) return null;
      const a = [x1, y1], b = [x2, y2];
      // geometric crossing with existing edges (no crossing through existing segments)
      const wideGeometry = this.options.pathStencil === 'wide' || this.options.pathPolicy === 'energy';
      let rootStart = undefined;
      if (this.options.pathPolicy === 'energy') {
        const rootAtStart = this.owner.get(u), rootAtEnd = this.owner.get(v);
        rootStart = rootAtStart;
        if (rootAtStart !== undefined && rootAtEnd === rootAtStart) return null;
        if (rootAtStart !== undefined && rootAtEnd !== undefined && rootAtStart !== rootAtEnd &&
            this._rootFind(rootAtStart) === this._rootFind(rootAtEnd)) return null;
        if (this._tooCloseToOwnPath(u, v, rootAtStart)) return null;
      }
      for (const h of this.edges) {
        if (wideGeometry) {
          if ([0,1].some(k=>Math.max(a[k],b[k])<Math.min(h.from[k],h.to[k])||Math.min(a[k],b[k])>Math.max(h.from[k],h.to[k]))) continue;
        } else if ((Math.abs(h.from[0] - x1) > 3 && Math.abs(h.from[0] - x2) > 3) ||
                   (Math.abs(h.from[1] - y1) > 3 && Math.abs(h.from[1] - y2) > 3)) continue;
        const c1 = cross2(a, b, h.from), c2 = cross2(a, b, h.to);
        const c3 = cross2(h.from, h.to, a), c4 = cross2(h.from, h.to, b);
        if (c1 * c2 < 0 && c3 * c4 < 0) return null;
        if (wideGeometry) {
          const interior=(p,q,r)=>(r[0]-p[0])*(r[0]-q[0])+(r[1]-p[1])*(r[1]-q[1])<0;
          if ((!c1 && interior(a,b,h.from)) || (!c2 && interior(a,b,h.to)) ||
              (!c3 && interior(h.from,h.to,a)) || (!c4 && interior(h.from,h.to,b))) return null;
          // Reject positive-length collinear overlap with an existing segment.
          if (!c1 && !c2 && !c3 && !c4 && wideGeometry) {
            const dot=(p,q)=>p[0]*q[0]+p[1]*q[1];
            const vx=b[0]-a[0],vy=b[1]-a[1],wx=h.to[0]-h.from[0],wy=h.to[1]-h.from[1];
            const den=vx*vx+vy*vy;
            if (den>0) {
              const t0=dot([h.from[0]-a[0],h.from[1]-a[1]],[vx,vy])/den;
              const t1=dot([h.to[0]-a[0],h.to[1]-a[1]],[vx,vy])/den;
              if (Math.max(0,Math.min(t0,t1)) < Math.min(1,Math.max(t0,t1))-1e-12) return null;
            }
          }
        }
      }
      const info = this._edgeInfo(u, v);
      const dCrit = this.options.crackDamage;
      info.id = id; info.u = u; info.v = v;
      if (this.options.pathPolicy === 'energy') {
        const agg = info.aggregateFraction >= 0.05;
        // Mode-II contributes only to the part of the candidate plane not already loaded in pure mode I.
        // This prevents a mixed-mode bonus from overwhelming the maximum normal-stress orientation.
        const normalPart = Math.max(0, info.snn);
        const shearPart = info.snn > 0 && info.s1 > 0 ?
          this.options.mixedModeWeight * Math.abs(info.tau) * Math.max(0, 1 - info.snn / info.s1) : 0;
        const drive = normalPart + shearPart;
        const residualFt = info.ft * (1 - info.d) * 0.25;
        const aggregatePass = agg && drive >= this.options.aggregateDriveFactor * 12 && info.d < dCrit;
        if (info.d < dCrit && !aggregatePass) return null;
        if (drive <= residualFt || info.s1 <= 0 || info.snn < this.options.crackStressFraction * info.s1) return null;
        info.drive = drive;
        if (this._closeParallelConflict(u, v, rootStart, info)) return null;
        info.rate = Math.max(0, drive - residualFt) ** 2 /
          Math.max(1e-12, info.gf * (1 - 0.6 * info.d + 2.0 * info.aggregateFraction)) *
          Math.max(0.05, info.d - dCrit + 0.05);
        return info;
      }
      if (info.d < dCrit) return null;
      const residualFt = info.ft * (1 - info.d) * 0.25;
      if (info.snn <= Math.max(residualFt, 0)) return null;
      if (info.s1 <= 0 || info.snn < this.options.crackStressFraction * info.s1) return null;
      info.rate = Math.max(0, info.snn / Math.max(1e-9, info.ft)) * (info.d - dCrit + 0.05);
      return info;
    }

    _createEdge(info, root, tipDir, kind) {
      const u = info.u, v = info.v;
      const from = xyOf(u), to = xyOf(v);
      const dMid = info.d;
      const GfEdge = 0.5 * (this.Gffine[u] + this.Gffine[v]); // N/mm
      const GfRem = Math.max(0.02 * GfEdge, GfEdge * (1 - clamp(dMid, 0, 1)));
      const ftEdge = info.ft;
      const sigN = Math.max(0, info.snn);
      const ftCoh = clamp(sigN, 0.15 * ftEdge, ftEdge);
      const wc = 2 * GfRem / Math.max(1e-9, ftCoh); // mm, 2Gf/ft (0.09 mortar / 0.08 interface if intact)
      const e = {
        u, v, from, to, root,
        time: this.time,
        opening: 0, maxOpening: 0,
        traction: ftCoh,
        ftCoh, wc, GfRem,
        energy: 0,
        length: info.l,
        drive: info.drive ?? info.snn ?? 0,
        rate: info.rate ?? 0
      };
      this.edges.push(e);
      this.edgeMap.set(info.id, e);
      this.owner.set(u, root);
      const hit = this.owner.get(v);
      if (hit === undefined) this.owner.set(v, root);
      this.length += info.l;
      this._refreshEdgeGeometry();
      this.events.push({ type: kind || 'crack', time: this.time, at: [from[0], from[1]], from: [from[0], from[1]], to: [to[0], to[1]], root, damage: dMid, snn: info.snn, basis: 'damage+normal-tension+material+direction' });
      if (hit !== undefined && hit !== root) {
        this.joins++;
        this._rootUnion(root, hit);
        this.events.push({ type: 'join', time: this.time, root, other: hit, at: to });
      }
      if (this.roots < this.options.maxSeeds) {
        const R = this.options.maxSeedsBlockRadius;
        for (const site of this.sites) {
          if (site === undefined) continue;
          const [sx, sy] = xyOf(site);
          if (Math.hypot(sx - to[0], sy - to[1]) < R) this.blockedSites.add(site);
        }
      }
      return { edge: e, hit };
    }

    _addTip(u, i, j, root) {
      const len = Math.hypot(i, j) || 1;
      this.tips.push({ u, i, j, root, histDirs: [[i / len, j / len]] });
    }

    _tipHistory(tip, i, j) {
      const len = Math.hypot(i, j) || 1, nd = [i / len, j / len];
      const old = tip.histDirs && tip.histDirs.length ? tip.histDirs : [[tip.i / (Math.hypot(tip.i,tip.j)||1), tip.j / (Math.hypot(tip.i,tip.j)||1)]];
      const limit = Math.max(1, Math.floor(this.options.maxCumulativeTurnDeg ?? 105));
      const maxHistory = Math.max(1, Math.floor(this.options.tipHistoryEdges ?? 6));
      let total = 0, prev = nd;
      for (let k = old.length - 1; k >= 0; k--) {
        const c = Math.min(1, Math.max(-1, prev[0] * old[k][0] + prev[1] * old[k][1]));
        total += Math.acos(c) * 180 / Math.PI;
        if (total > limit + 1e-9) return null;
        prev = old[k];
      }
      return old.concat([nd]).slice(-maxHistory);
    }

    _fireCrack(info, root, parentTip) {
      const dx = info.v % N - info.u % N;
      const dy = Math.floor(info.v / N) - Math.floor(info.u / N);
      const created = this._createEdge(info, root, null, parentTip ? 'crack' : 'initiation');
      const e = created.edge;
      if (!created.hit || created.hit === root) {
        this._addTip(info.v, dx, dy, root);
      }
      if (!parentTip) {
        // new source: allow reverse tip as well (double-ended extension)
        this._addTip(info.u, -dx, -dy, root);
      }
      // branching from a tip when another well-separated direction is also ready
      if (parentTip && this.options.branch && this.branches < this.options.maxBranches) {
        const parent = this._pendingBranch && this._pendingBranch.get(parentTip);
        if (parent && parent.v !== info.v) {
          // angle from new edge > 45 deg handled by caller via pending list
        }
      }
      return e;
    }

    _beamPick(tip, directions) {
      const depth = Math.min(4, Math.max(1, Math.floor(this.options.beamDepth || 1)));
      const width = Math.min(12, Math.max(1, Math.floor(this.options.beamWidth || 1)));
      const turnLimit = Math.min(0.3, Math.max(0, this.options.turnPenalty || 0));
      const dotLimit = Math.cos(80 * Math.PI / 180); // one increment cannot make a near-U-turn hook
      let states = [{ u: tip.u, prev: [tip.i, tip.j], histDirs: tip.histDirs, path: [tip.u], len: 0, val: 0, first: null }];
      let best = null, bestVal = -Infinity;
      for (let level = 0; level < depth && states.length; level++) {
        const next = [];
        for (const state of states) {
          for (const [i, j] of directions) {
            if (level === 0 && i * tip.i + j * tip.j < 0) continue;
            const l = Math.hypot(i, j), pl = Math.hypot(state.prev[0], state.prev[1]);
            const cos = (state.prev[0] * i + state.prev[1] * j) / Math.max(1e-12, pl * l);
            if (cos < dotLimit) continue;
            const histState = { i: state.prev[0], j: state.prev[1], histDirs: state.histDirs };
            const nextHist = this.options.pathPolicy === 'energy' ? this._tipHistory(histState, i, j) : null;
            if (this.options.pathPolicy === 'energy' && !nextHist) continue;
            const v = state.u + i + j * N;
            if (state.path.includes(v) || !this._clearEdge(state.u, i, j)) continue;
            // Reject geometrical crossings with temporary path segments (not yet committed edges).
            let crossing = false;
            for (let k = 0; k + 1 < state.path.length; k++) {
              const a = xyOf(state.path[k]), b = xyOf(state.path[k + 1]), c = xyOf(state.u), d = xyOf(v);
              const c1 = cross2(a,b,c), c2 = cross2(a,b,d), c3 = cross2(c,d,a), c4 = cross2(c,d,b);
              if (c1 * c2 < 0 && c3 * c4 < 0) { crossing = true; break; }
            }
            if (crossing) continue;
            const info = this._candidateReady(state.u, v);
            if (!info) continue;
            const angle = Math.acos(Math.min(1, Math.max(-1, cos)));
            const contribution = info.rate * (1 - turnLimit * angle / Math.PI);
            const len = state.len + info.l;
            const val = (state.val * state.len + contribution * info.l) / len;
            const item = { u: v, prev: [i, j], histDirs: nextHist || state.histDirs, path: state.path.concat(v), len, val, first: state.first || info };
            next.push(item);
            if (level === depth - 1 || !next.length) { /* evaluated after loop below */ }
          }
        }
        if (!next.length) break;
        next.sort((a, b) => b.val - a.val || a.first.id - b.first.id);
        for (const state of next) if (state.val > bestVal) { bestVal = state.val; best = state.first; }
        states = next.slice(0, width);
      }
      return best;
    }

    _updateCracks() {
      // Must run AFTER damage update. Source limited by maxSeeds; tips limited by geometry/material/damage.
      const maxSeeds = Math.max(0, Math.floor(this.options.maxSeeds));
      let added = 0;
      const readySources = [];
      const directions = this._dirs;
      if (this.roots < maxSeeds) {
        for (const site of this.sites) {
          if (site === undefined || this.blockedSites.has(site)) continue;
          for (const [i, j] of directions) {
            if (!this._clearEdge(site, i, j)) continue;
            const v = site + i + j * N;
            const info = this._candidateReady(site, v);
            if (info) readySources.push(info);
          }
        }
        const centreRank = info => { const [px,py]=xyOf(info.u); return Math.hypot(px-125,py-125); };
        readySources.sort((a, b) => b.rate - a.rate ||
          (this.options.pathPolicy === 'energy' ? centreRank(a) - centreRank(b) : a.id - b.id));
      }

      // initiate sources (one per candidate location; blocked radius separates them)
      for (const info of readySources) {
        if (this.roots >= maxSeeds) break;
        if (this.blockedSites.has(info.u) || this.edgeMap.has(info.id)) continue;
        if ((this.options.pathStencil === 'wide' || this.options.pathPolicy === 'energy') && !this._candidateReady(info.u,info.v)) continue;
        this.roots++;
        this._fireCrack(info, this.roots, null);
        added++;
      }

      // propagate existing tips
      const nextTips = [];
      const branchCandidates = [];
      for (const tip of this.tips) {
        const [tipX, tipY] = xyOf(tip.u);
        if (this.options.pathPolicy === 'energy' && (tipX === 0 || tipY === 0 || tipX === N - 1 || tipY === N - 1)) {
          nextTips.push(tip); continue; // reached the external specimen boundary: stop, do not bounce along it
        }
        const choices = [];
        for (const [i, j] of directions) {
          if (i * tip.i + j * tip.j < 0) continue; // no reversal into previous segment
          // avoid immediate backtracking exactly opposite direction
          if (i === -tip.i && j === -tip.j) continue;
          if (!this._clearEdge(tip.u, i, j)) continue;
          const v = tip.u + i + j * N;
          const info = this._candidateReady(tip.u, v);
          if (info && (this.options.pathPolicy !== 'energy' || this._tipHistory(tip, i, j))) choices.push(info);
        }
        if (!choices.length) { nextTips.push(tip); continue; }
        choices.sort((a, b) => b.rate - a.rate || a.id - b.id);
        const best = this.options.pathPolicy === 'energy' ? (this._beamPick(tip, directions) || choices[0]) : choices[0];
        if (!best) { nextTips.push(tip); continue; }
        const dx = best.v % N - best.u % N, dy = Math.floor(best.v / N) - Math.floor(best.u / N);
        const mainHist = this.options.pathPolicy === 'energy' ? this._tipHistory(tip, dx, dy) : null;
        const createdMain = this._createEdge(best, tip.root, null, 'crack');
        if (createdMain.hit === undefined)
          nextTips.push({ u: best.v, i: dx, j: dy, root: tip.root, histDirs: mainHist || [[dx/Math.hypot(dx,dy),dy/Math.hypot(dx,dy)]] });
        added++;
        // branch if secondary direction sufficiently oblique and branch enabled
        if (this.options.branch && this.branches < this.options.maxBranches && choices.length > 1) {
          const cosMin = Math.SQRT1_2;
          const eligible = choices.filter(c => {
            if (c.id === best.id) return false;
            if (this.options.pathPolicy !== 'energy') return true;
            const cdx = c.v % N - c.u % N, cdy = Math.floor(c.v / N) - Math.floor(c.u / N);
            const cos = (dx * cdx + dy * cdy) / (best.l * c.l);
            return cos <= cosMin && cos >= 0.12 &&
              c.rate >= best.rate * (this.options.branchMinRateRatio ?? 0.8) &&
              (c.drive ?? c.snn) >= (best.drive ?? best.snn) * (this.options.branchMinDriveRatio ?? 0.8);
          });
          const q = eligible[0];
          if (q && ((this.options.pathStencil !== 'wide' && this.options.pathPolicy !== 'energy') || this._candidateReady(q.u,q.v))) {
            const bc = this._createEdge(q, tip.root, null, 'crack');
            const qx = q.v % N - q.u % N, qy = Math.floor(q.v / N) - Math.floor(q.u / N);
            const ql = Math.hypot(qx,qy) || 1;
            if (bc.hit === undefined)
              nextTips.push({ u: q.v, i: qx, j: qy, root: tip.root, histDirs: [[qx/ql,qy/ql]] });
            this.branches++;
            this.events.push({ type: 'branch', time: this.time, root: tip.root, at: xyOf(q.u) });
            added++;
          }
        }
      }
      this.tips = nextTips;

      if (added) {
        this._refreshEdgeGeometry();
        this._markBarriers();
      }
      return added;
    }

    _backupSubstep() {
      return {
        damage: this.damage.slice(),
        kappa: this.kappa.slice(),
        bulk: this.bulkDissipation,
        coh: this.cohesiveDissipation,
        peak: this.peakOpening,
        roots: this.roots, branches: this.branches, joins: this.joins, length: this.length,
        edges: this.edges.map(e => ({ ...e, from: e.from.slice(), to: e.to.slice(), normal: e.normal ? e.normal.slice() : null, tangent: e.tangent ? e.tangent.slice() : null })),
        tips: this.tips.map(t => ({ ...t })),
        owner: new Map(this.owner),
        rootLinks: new Map(this.rootLinks),
        blocked: new Set(this.blockedSites),
        u: this.u.slice(),
        cellStress: this.cellStress.slice(),
        eventsLen: this.events.length,
        degradation: this.degradation,
        creepStrain: this.creepStrain.slice(),
        fatigueToApply: this._fatigueToApply,
        fatigueAppliedCycles: this.fatigueAppliedCycles,
        fatigueCycles: this.fatigueCycles,
        fatiguePendingCycles: this._fatiguePendingCycles,
        loadDir: this._loadDir,
        currentPeakOpening: this.currentPeakOpening
      };
    }

    _restoreSubstep(b) {
      this.damage.set(b.damage);
      this.kappa.set(b.kappa);
      this.bulkDissipation = b.bulk;
      this.cohesiveDissipation = b.coh;
      this.peakOpening = b.peak;
      this.roots = b.roots; this.branches = b.branches; this.joins = b.joins; this.length = b.length;
      this.edges = b.edges;
      this.tips = b.tips;
      this.owner = b.owner;
      this.rootLinks = b.rootLinks || new Map();
      this.blockedSites = b.blocked;
      this.u.set(b.u);
      this.cellStress.set(b.cellStress);
      this.events.length = b.eventsLen;
      this.degradation = b.degradation;
      this.creepStrain.set(b.creepStrain);
      this._fatigueToApply = b.fatigueToApply;
      this.fatigueAppliedCycles = b.fatigueAppliedCycles;
      this.fatigueCycles = b.fatigueCycles;
      this._fatiguePendingCycles = b.fatiguePendingCycles;
      this._loadDir = b.loadDir;
      this.currentPeakOpening = b.currentPeakOpening;
      this.edgeMap = new Map();
      for (const e of this.edges) this.edgeMap.set(keyOf(e.u, e.v), e);
      this._refreshEdgeGeometry();
      this._markBarriers();
    }

    _substep(subdt) {
      // 1. equilibrium + openings
      this._markBarriers();
      this._solveEquilibrium();
      this._computeStressField();
      this._updateOpenings(true);
      this._markBarriers();

      // 2. continuum damage progresses from local equilibrium field (independent of cracks)
      const dmg = this._updateDamage(subdt);

      // 3. crack initiation / propagation based on updated damage + stress
      const newEdges = this._updateCracks();

      // 4. rebalance if state changed (damage stiffness and/or new cohesive segments)
      if (dmg.changed || newEdges > 0) {
        this._solveEquilibrium();
        this._computeStressField();
        this._updateOpenings(true);
      }
      return { dmg, newEdges };
    }

    _updateStatus() {
      if (!this.roots) {
        this.status = this.roots ? '' : (this.options.pressure === 0 ? '已卸载，损伤保持' : '尚未起裂');
      } else {
        this.status = '已起裂 ' + this.roots + ' 处 · ' + this.edges.length + ' 条裂段';
      }
    }

    setLoad(p) {
      if (!p || typeof p !== 'object') return this;
      const oldPressure = this.options.pressure;
      let fieldChanged = false;
      for (const k of ['pressure', 'asym', 'angle', 'patch', 'stressmode']) {
        if (p[k] !== undefined && p[k] !== this.options[k]) {
          this.options[k] = p[k];
          fieldChanged = true;
        }
      }
      if (p.farField !== undefined) { this.options.farField = p.farField; fieldChanged = true; }
      if (p.gm !== undefined) { this.options.gm = p.gm; fieldChanged = true; }
      if (p.gi !== undefined) { this.options.gi = p.gi; fieldChanged = true; }
      if (p.longTerm !== undefined) this.options.longTerm = Object.assign({}, this.options.longTerm, p.longTerm);
      // Fatigue cycle bookkeeping: count pressure reversals only (constant load => 0 cycles).
      if (this.options.longTerm && this.options.longTerm.fatigue && p.pressure !== undefined && p.pressure !== oldPressure) {
        const delta = p.pressure - oldPressure;
        if (Math.abs(delta) > 1e-9) {
          const dir = Math.sign(delta);
          if (this._loadDir === 0) this._loadDir = dir;
          else if (dir !== this._loadDir) {
            this.fatigueCycles++;
            this._fatiguePendingCycles++;
            this._loadDir = dir;
          }
        }
      }
      if (p.gm !== undefined || p.gi !== undefined) {
        // refresh Gf tables if fracture energies changed
        const GfNmm = this.options.gm * J_PER_M2_TO_N_PER_MM;
        const GiNmm = this.options.gi * J_PER_M2_TO_N_PER_MM;
        const lc = this.charLength;
        for (let i = 0; i < S; i++) {
          const m = this.mat[i]; if (m === 2) continue;
          const ft = m === 0 ? 4 : 3;
          const Gf = m === 0 ? GfNmm : GiNmm;
          this.Gffine[i] = Gf;
          this.eps0[i] = ft / this.Efine[i];
          this.epsu[i] = Math.max(this.eps0[i] * 1.01, 2 * Gf / (ft * lc));
        }
      }
      if (fieldChanged) this._updateBaseField();
      // re-solve equilibrium immediately at fixed time/damage (no time or damage accumulation)
      this._solveEquilibrium();
      this._computeStressField();
      this._updateOpenings(true);
      this.lastLoad = {
        pressure: this.options.pressure, asym: this.options.asym, angle: this.options.angle,
        patch: this.options.patch, stressmode: this.options.stressmode
      };
      this._updateStatus();
      return this;
    }

    step(dt) {
      if (!isNum(dt) || dt <= 0) throw new Error('无效时间步');
      const lt = this.options.longTerm || {};
      if (lt.fatigue && this._fatiguePendingCycles > 0) {
        this._fatigueToApply += this._fatiguePendingCycles;
        this._fatiguePendingCycles = 0;
      }
      const end = this.time + dt;
      let hMax = Math.max(1e-5, this.options.maxSubstep || 0.125);
      let remaining = dt;
      let guard = 0;
      while (remaining > 1e-12 && guard++ < 1e7) {
        // keep substeps on a fixed 0.125 s lattice when possible for outer-dt consistency
        const nextLattice = (Math.floor(this.time / hMax + 1e-9) + 1) * hMax;
        let h = Math.min(hMax, remaining);
        if (this.time + h > nextLattice + 1e-12) h = Math.max(1e-9, nextLattice - this.time);
        if (h <= 1e-12) h = Math.min(hMax, remaining);
        const hUsed = Math.min(h, remaining);

        let backup = null;
        const wantRollback = true;
        if (wantRollback) backup = this._backupSubstep();
        const tOld = this.time;
        this.time = Math.min(end, tOld + hUsed);
        try {
          if (lt.degradation) {
            const rate = Math.max(0, lt.degradationRate ?? 1e-3);
            this.degradation = Math.min(0.5, (this.degradation || 0) + rate * hUsed);
          }
          this._substep(hUsed);
          const conv = this._convergence;
          if (!conv || !conv.finite) throw new Error('有限元出现非有限值');
        } catch (err) {
          this.failures++;
          this.rollbacks++;
          if (backup) this._restoreSubstep(backup);
          this.time = tOld;
          if (hUsed <= 1e-4 || this.rollbacks > 2000) {
            throw new Error('求解失败且无法继续减小步长: ' + err.message);
          }
          // retry with a smaller substep
          this.options._adaptiveH = Math.max(1e-4, hUsed * 0.5);
          hMax = Math.min(hMax, this.options._adaptiveH);
          remaining = end - this.time;
          continue;
        }
        remaining = end - this.time;
      }
      this._updateStatus();
      return this.edges.length;
    }

    _principalDirection(x, y) {
      const s = this._stressAt(x, y);
      const avg = (s[0] + s[1]) * 0.5, rad = Math.hypot((s[0] - s[1]) * 0.5, s[2]);
      const s1 = avg + rad;
      if (rad < 1e-10) return { tensile: s1, normalAngle: 0, tangentAngle: 0 };
      // eigenvector of max principal stress (potential crack opening normal)
      let nx, ny;
      if (Math.abs(s[2]) > 1e-10) {
        nx = s1 - s[1]; ny = s[2];
      } else {
        nx = s[0] >= s[1] ? 1 : 0; ny = s[0] >= s[1] ? 0 : 1;
      }
      if (nx < 0) { nx = -nx; ny = -ny; }
      const na = Math.atan2(ny, nx);
      return { tensile: s1, normalAngle: na, tangentAngle: na + Math.PI / 2 };
    }

    snapshot() {
      const edges = this.edges.map(e => ({
        from: [e.from[0], e.from[1]],
        to: [e.to[0], e.to[1]],
        time: e.time,
        opening: e.opening || 0,
        maxOpening: e.maxOpening || 0,
        lengthMm: e.length,
        root: e.root,
        traction: e.traction || 0,
        ftCoh: e.ftCoh,
        wc: e.wc,
        GfRem: e.GfRem,
        energy: e.energy || 0
      }));
      const eventsCopy = this.events.map(ev => {
        const c = { ...ev };
        if (c.from) c.from = c.from.slice();
        if (c.to) c.to = c.to.slice();
        if (c.at) c.at = c.at.slice();
        return c;
      });
      const tipsCopy = this.tips.map(t => ({ at: xyOf(t.u), dir: [t.i, t.j], root: t.root }));
      const connections = this.edges.map(e => ({
        from: [e.from[0], e.from[1]], to: [e.to[0], e.to[1]], root: e.root, time: e.time
      }));
      const state = {
        time: this.time,
        kappa: Array.from(this.kappa),
        edgeMapEntries: this.edges.map(e => ({ u: e.u, v: e.v, root: e.root, ftCoh: e.ftCoh, wc: e.wc, GfRem: e.GfRem, energy: e.energy || 0, drive: e.drive || 0, rate: e.rate || 0 })),
        tips: this.tips.map(t => ({ u: t.u, i: t.i, j: t.j, root: t.root, histDirs: (t.histDirs || []).map(d => d.slice()) })),
        rootLinks: Array.from(this.rootLinks.entries()),
        owner: Array.from(this.owner.entries()),
        blockedSites: Array.from(this.blockedSites),
        roots: this.roots,
        branches: this.branches,
        joins: this.joins,
        length: this.length,
        bulkDissipation: this.bulkDissipation,
        cohesiveDissipation: this.cohesiveDissipation,
        peakOpening: this.peakOpening,
        rollbacks: this.rollbacks,
        failures: this.failures,
        u: Array.from(this.u),
        cellStress: Array.from(this.cellStress),
        lastLoad: { ...this.lastLoad },
        events: eventsCopy,
        creepStrain: (this.options.longTerm && this.options.longTerm.creep) ? Array.from(this.creepStrain) : null,
        degradation: this.degradation,
        fatigueCycles: this.fatigueCycles,
        fatigueHalfCycles: this.fatigueHalfCycles,
        fatiguePendingCycles: this._fatiguePendingCycles,
        fatigueAppliedCycles: this.fatigueAppliedCycles,
        loadDir: this._loadDir,
        currentPeakOpening: this.currentPeakOpening,
        material: this.options.materialGrid ? Array.from(this.mat) : null
      };
      const meanDamage = this.damage.reduce((a, b) => a + b, 0) / S;
      return {
        version: VERSION,
        time: this.time,
        pressure: this.options.pressure,
        seed: this.options.seed,
        grid: { n: N, m: M, coarseMm: COARSE, pitchMm: PITCH },
        damage: Array.from(this.damage),
        stress: Array.from(this.stress),
        edges,
        events: eventsCopy,
        tips: tipsCopy,
        connections,
        energies: {
          bulkDissipationNmm: this.bulkDissipation,
          cohesiveDissipationNmm: this.cohesiveDissipation,
          interfaceDissipationNmm: this.cohesiveDissipation,
          totalDissipationNmm: this.bulkDissipation + this.cohesiveDissipation,
          peakOpeningMm: this.peakOpening,
          currentPeakOpeningMm: this.currentPeakOpening
        },
        convergence: {
          converged: this._convergence.converged,
          finite: this._convergence.finite !== false,
          residual: this._convergence.residual,
          relativeResidual: this._convergence.relativeResidual,
          iterations: this._convergence.iterations,
          tolerance: this._convergence.tolerance,
          solveFailures: this.failures,
          rollbacks: this.rollbacks
        },
        options: Object.assign({}, this.options, {
          longTerm: Object.assign({}, this.options.longTerm),
          farField: this.options.farField ? this.options.farField.slice() : null,
          materialGrid: this.options.materialGrid ? this.options.materialGrid.slice() : null,
          stressField: null
        }),
        stats: {
          roots: this.roots,
          branches: this.branches,
          joins: this.joins,
          edgeCount: this.edges.length,
          lengthMm: this.length,
          meanDamage,
          solveCount: this.solveCount,
          peakOpeningMm: this.peakOpening,
          currentPeakOpeningMm: this.currentPeakOpening,
          fatigueCycles: this.fatigueCycles,
          degradation: this.degradation,
          creepMaxStrain: this.options.longTerm && this.options.longTerm.creep ? Math.max(0, ...this.creepStrain) : 0
        },
        state
      };
    }

    static restore(snap) {
      if (!snap || snap.version !== VERSION) throw new Error('不支持的快照版本');
      if (!snap.options) throw new Error('快照缺少 options');
      if (!snap.state) throw new Error('快照缺少 state');
      const sol = new CrackLabV4(snap.options);
      const st = snap.state;
      // Material is reconstructed deterministically from options.seed/frac or options.materialGrid.
      // Legacy snapshots carrying st.material are accepted for fine material tables only if they match.
      if (Array.isArray(st.material) && st.material.length === S && !sol.options.materialGrid) {
        let same = true;
        for (let i = 0; i < S; i++) if (st.material[i] !== sol.mat[i]) { same = false; break; }
        if (same) { /* identical, nothing to do */ }
      }
      sol.time = snap.time ?? st.time ?? 0;
      sol.damage.set(snap.damage || new Array(S).fill(0));
      if (st.kappa) sol.kappa.set(st.kappa);
      sol.bulkDissipation = st.bulkDissipation ?? snap.energies?.bulkDissipationNmm ?? 0;
      sol.cohesiveDissipation = st.cohesiveDissipation ?? snap.energies?.cohesiveDissipationNmm ?? 0;
      sol.peakOpening = st.peakOpening ?? 0;
      sol.roots = st.roots ?? snap.stats?.roots ?? 0;
      sol.branches = st.branches ?? snap.stats?.branches ?? 0;
      sol.joins = st.joins ?? snap.stats?.joins ?? 0;
      sol.length = st.length ?? snap.stats?.lengthMm ?? 0;
      sol.rollbacks = st.rollbacks ?? 0;
      sol.failures = st.failures ?? 0;
      sol.peakOpening = st.peakOpening ?? snap.energies?.peakOpeningMm ?? sol.peakOpening;
      sol.currentPeakOpening = st.currentPeakOpening ?? snap.energies?.currentPeakOpeningMm ?? 0;
      sol.degradation = st.degradation ?? 0;
      sol.fatigueCycles = st.fatigueCycles ?? 0;
      sol.fatigueHalfCycles = st.fatigueHalfCycles ?? 0;
      sol._fatiguePendingCycles = st.fatiguePendingCycles ?? 0;
      sol.fatigueAppliedCycles = st.fatigueAppliedCycles ?? 0;
      sol._loadDir = st.loadDir ?? 0;
      if (Array.isArray(st.creepStrain) && st.creepStrain.length === S) sol.creepStrain.set(st.creepStrain);
      sol.events = (st.events || snap.events || []).map(ev => {
        const c = { ...ev };
        if (c.from) c.from = c.from.slice();
        if (c.to) c.to = c.to.slice();
        if (c.at) c.at = c.at.slice();
        return c;
      });
      if (Array.isArray(st.u) && st.u.length === sol.ND) {
        sol.u.set(st.u);
        sol._hasSolved = true;
      }
      if (Array.isArray(st.cellStress) && st.cellStress.length === sol.cellStress.length) {
        sol.cellStress.set(st.cellStress);
      }
      // rebuild edges from snapshot edges + state edgeMapEntries
      sol.edges = [];
      sol.edgeMap = new Map();
      const entries = st.edgeMapEntries || [];
      const snapEdges = snap.edges || [];
      for (let k = 0; k < snapEdges.length; k++) {
        const se = snapEdges[k], ent = entries[k] || {};
        const u = ent.u !== undefined ? ent.u : se.from[1] * N + se.from[0];
        const v = ent.v !== undefined ? ent.v : se.to[1] * N + se.to[0];
        const e = {
          u, v,
          from: [se.from[0], se.from[1]],
          to: [se.to[0], se.to[1]],
          root: se.root,
          time: se.time,
          opening: se.opening || 0,
          maxOpening: se.maxOpening || 0,
          traction: se.traction ?? ent.traction ?? 0,
          ftCoh: se.ftCoh ?? ent.ftCoh,
          wc: se.wc ?? ent.wc,
          GfRem: se.GfRem ?? ent.GfRem,
          energy: se.energy ?? ent.energy ?? 0,
          drive: se.drive ?? ent.drive ?? 0,
          rate: se.rate ?? ent.rate ?? 0,
          length: se.lengthMm ?? Math.hypot(se.to[0] - se.from[0], se.to[1] - se.from[1])
        };
        sol.edges.push(e);
        sol.edgeMap.set(keyOf(u, v), e);
      }
      sol._refreshEdgeGeometry();
      sol.tips = (st.tips || []).map(t => ({ ...t, histDirs: Array.isArray(t.histDirs) ? t.histDirs.map(d => d.slice()) : undefined }));
      sol.owner = new Map(st.owner || []);
      sol.rootLinks = new Map(st.rootLinks || []);
      sol.blockedSites = new Set(st.blockedSites || []);
      if (st.lastLoad) sol.lastLoad = { ...st.lastLoad };
      // restore fine stress from snapshot; keep coarse stress from state
      if (snap.stress && snap.stress.length === S * 3) sol.stress.set(snap.stress);
      sol._markBarriers();
      sol._updateStatus();
      // Ensure convergence object is valid
      if (snap.convergence && sol._convergence) {
        sol._convergence = {
          converged: snap.convergence.converged !== false,
          finite: true,
          residual: snap.convergence.residual ?? 0,
          relativeResidual: snap.convergence.relativeResidual ?? 0,
          iterations: snap.convergence.iterations ?? 0,
          tolerance: snap.convergence.tolerance ?? 0
        };
      }
      return sol;
    }
  }

  // Public utilities for validation of local cohesive law / units.
  CrackLabV4.VERSION = VERSION;
  CrackLabV4.materialProperties = { ...MAT_PROPS };
  CrackLabV4.cohesiveCriticalOpeningMm = function (GfJperM2, ftMPa) {
    const GfNmm = GfJperM2 * J_PER_M2_TO_N_PER_MM;
    return 2 * GfNmm / ftMPa;
  };
  CrackLabV4.cohesiveTractionMPa = function (w, ft, wc) {
    return w > 0 ? ft * Math.max(0, 1 - w / wc) : 0;
  };

  return CrackLabV4;
});
