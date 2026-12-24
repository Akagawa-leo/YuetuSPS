// Export unmodified V4.0 mechanics snapshots for a local V4.3 display smoke test.
const fs = require('node:fs');
const path = require('node:path');
const { CrackLabV4 } = require('../v4-core.js');
const out = process.argv[2];
if (!out) throw new Error('usage: node v43/make-snapshots.cjs OUTPUT_DIRECTORY');
fs.mkdirSync(out, {recursive:true});
const solver = new CrackLabV4({seed:42,pressure:.2,maxSeeds:3});
function save(name) {
  const snap = solver.snapshot();
  fs.writeFileSync(path.join(out, name+'.json'), JSON.stringify(snap)+'\n');
  console.log(`${name}: t=${snap.time}s, edges=${snap.edges.length}, max current opening=${snap.energies.currentPeakOpeningMm}mm`);
}
solver.step(1); save('growth');
solver.step(2); save('loaded');
solver.setLoad({pressure:0}); solver.step(1); save('unloaded');
