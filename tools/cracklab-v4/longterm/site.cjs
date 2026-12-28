'use strict';
// A site has its own material seed, local clock and hydraulic boundary.
// Use the same V4 and tunnel42 settings as month.cjs, without running its exporter.
const {CrackLabV4}=require('../v4-core.js');
const {createTunnel}=require('../tunnel42/tunnel.cjs');
const {config,hydro}=require('../../../Assets/Resources/Long30.json');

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
      const length=solver.length, degradation=s.stats.degradation;
      row={second,length,branches:solver.branches,degradation,creep:s.stats.creepMaxStrain,
        fraction:1-Math.exp(-Math.sqrt(length/65)-degradation)};
    }
    last=time;
    if(!Object.values(row).every(Number.isFinite) || row.fraction<=0) throw Error('Invalid site output '+JSON.stringify(row));
    row.fraction=Math.min(1,row.fraction);
    keys.push(row);
  }
  return {engine:wet?'tunnel42':'CrackLabV4',seed,keys};
}
module.exports={solve};
if(require.main===module){
  const request=JSON.parse(require('node:fs').readFileSync(0,'utf8'));
  console.log(JSON.stringify({...solve(request),request}));
}
