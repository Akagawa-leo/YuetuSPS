'use strict';
const fs=require('node:fs'),path=require('node:path');
const {CrackLabV4}=require('../v4-core.js');
const rate={creepRate:2e-8,degradationRate:2e-6};
const solver=new CrackLabV4({seed:42,pressure:.12,maxSeeds:3,nonlocal:true,maxSubstep:3600,pathPolicy:'energy',
 longTerm:{creep:true,degradation:true,...rate}});
const history=[],timeline=[];
for(let hour=0;hour<=24;hour++){
 if(hour)solver.step(3600);
 const s=solver.snapshot();
 timeline.push({hour,edges:s.edges.map(e=>({from:e.from.slice(),to:e.to.slice(),root:e.root}))});
 history.push({hour,edges:s.edges.length,roots:s.stats.roots,branches:s.stats.branches,
  meanDamage:s.stats.meanDamage,degradation:s.stats.degradation,creep:s.stats.creepMaxStrain,
  maxOpeningMm:s.energies.peakOpeningMm});
}
const final=solver.snapshot();
const data={seed:42,pressureMPa:.12,hours:24,history,timeline,stats:final.stats,energies:final.energies,
 edges:final.edges.map(e=>({from:e.from,to:e.to,time:e.time,opening:e.opening,maxOpening:e.maxOpening,root:e.root}))};
const dir=__dirname;
fs.writeFileSync(path.join(dir,'day-cracks.json'),JSON.stringify(data,null,2));
const svg=[];const W=900,pad=45,scale=W-2*pad;
svg.push(`<svg xmlns="http://www.w3.org/2000/svg" width="${W}" height="${W}" viewBox="0 0 ${W} ${W}">`);
svg.push(`<rect width="${W}" height="${W}" fill="#edf0f1"/><rect x="${pad}" y="${pad}" width="${scale}" height="${scale}" fill="#fafbfb" stroke="#8296a6" stroke-width="2"/>`);
svg.push(`<g fill="none" stroke="#311b16" stroke-width="2.3" stroke-linecap="round" stroke-linejoin="round">`);
for(const e of data.edges)svg.push(`<path d="M${(pad+e.from[0]*scale/250).toFixed(2)} ${(pad+e.from[1]*scale/250).toFixed(2)}L${(pad+e.to[0]*scale/250).toFixed(2)} ${(pad+e.to[1]*scale/250).toFixed(2)}"/>`);
svg.push('</g>');
svg.push(`<text x="${pad}" y="27" font-family="sans-serif" font-size="16" fill="#24313c">24 h · 0.12 MPa · seed 42 · ${data.edges.length} segments · ${data.stats.roots} roots</text>`);
svg.push('</svg>');
fs.writeFileSync(path.join(dir,'day-cracks.svg'),svg.join(''));
console.log(JSON.stringify({file:path.join(dir,'day-cracks.svg'),edges:data.edges.length,stats:data.stats,energies:data.energies,history},null,2));
