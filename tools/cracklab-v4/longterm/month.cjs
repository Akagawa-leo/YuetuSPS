'use strict';
const fs=require('node:fs'), path=require('node:path');
const {CrackLabV4}=require('../v4-core.js');
const {createTunnel}=require('../tunnel42/tunnel.cjs');
const config={seed:42,pressure:.12,maxSeeds:3,nonlocal:true,maxSubstep:3600,pathPolicy:'energy',
 longTerm:{creep:true,degradation:true,creepRate:2e-8/30,degradationRate:2e-6/30}};
const hydro={grid:{length:48,ringSpacing:2,sectors:12,grade:.008},
 environment:{seed:17,heterogeneity:.3,externalHeadM:5,sourcePerArea:1e-8,layerConductivity:1e-7},
 water:{initial:{kind:'dry'}},events:[{id:'rain',type:'waterRise',unit:'m',start:0,end:2592000,
 z:30,theta:Math.PI/2,axialScale:5,arcScale:3,amplitude:3}],stepSeconds:3600};
const tunnel=createTunnel(hydro), solver=new CrackLabV4(config), samples=[];
for(let hour=0;hour<=720;hour++){
 if(hour){solver.step(3600);tunnel.advanceTo(hour*3600);}
 const s=solver.snapshot(),w=tunnel.sampleWater(30,Math.PI/2);
 const row={hour,edges:s.edges.length,damage:s.stats.meanDamage,degradation:s.stats.degradation,
 creep:s.stats.creepMaxStrain,opening:s.energies.peakOpeningMm,wet:w.volumePerAreaM,pressure:w.pressurePa};
 if(hour%24===0)console.log(row);
 if(!Object.values(row).every(Number.isFinite))throw Error('Invalid solver output '+hour);
 samples.push(row);
}
fs.writeFileSync(path.join(__dirname,'../../../Assets/Resources/Long30.json'),JSON.stringify({config,hydro,samples},null,1));
