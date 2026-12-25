'use strict';
const {createTunnel}=require('./tunnel.cjs'),{solveStructure}=require('./structure.cjs'),{example}=require('./examples.cjs');
const base=example(20,true),max=xs=>xs.reduce((m,x)=>Math.max(m,Math.abs(x)),0);
function run(c,t){
 const start=performance.now(),m=createTunnel(c,solveStructure),s=m.advanceTo(t);
 return {t,cells:m.grid.cells.length,storageM3:s.water.balance.storage,peakWaterPa:max(s.water.pressurePa),
  maxDisplacementM:max(s.structure.radialM),maxInnerHoopPa:max(s.structure.innerHoopPa),elapsedMs:performance.now()-start,
  retries:s.retries,massErrorM3:s.water.balance.error,relativeResidual:s.structure.diagnostics.relativeResidual};
}
const coarse=run(base,60),timeFine=run({...base,stepSeconds:2.5},60),spaceFine=run({...base,grid:{...base.grid,ringSpacing:.375,sectors:48}},60),large=run(example(100,false),5);
const rel=(a,b)=>Object.fromEntries(['storageM3','peakWaterPa','maxDisplacementM','maxInnerHoopPa'].map(k=>[k,Math.abs(a[k]-b[k])/Math.max(1e-15,Math.abs(a[k]))]));
console.log(JSON.stringify({coarse,timeFine,spaceFine,large,timeRelative:rel(coarse,timeFine),spaceRelative:rel(coarse,spaceFine)},null,2));
