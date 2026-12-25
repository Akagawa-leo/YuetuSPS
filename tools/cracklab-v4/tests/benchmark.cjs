'use strict';
/* Generate concrete fixed-seed artifacts; writes only beneath validation/ and ignored tests/outputs/. */
const fs=require('fs'),path=require('path'),os=require('os');
const root=path.resolve(__dirname,'..'),validation=path.join(root,'validation');
fs.mkdirSync(validation,{recursive:true});
const {CrackLabV4}=require('../v4-core.js');
const outputs=require('../v4-outputs.js');
const times=[0,.125,.5,1,2,5,10,20,40,60],frames=[],s=new CrackLabV4({seed:42,pressure:.1,maxSeeds:3,nonlocal:true});
let elapsed=0,millis=0;
frames.push(s.snapshot());
for(const target of times.slice(1)){const start=process.hrtime.bigint();s.step(target-elapsed);millis+=Number(process.hrtime.bigint()-start)/1e6;elapsed=target;frames.push(s.snapshot());}
fs.writeFileSync(path.join(validation,'history.csv'),outputs.csv(frames));
fs.writeFileSync(path.join(validation,'state-42-60s.json'),JSON.stringify(frames.at(-1)));
const metrics={
  scenario:'seed 42, 0.1 MPa held 60 s, nonlocal, maxSeeds 3',
  hardware:{cpu:os.cpus()[0].model,logicalCpus:os.cpus().length,platform:os.platform(),node:process.version},
  measuredIntegrationMs:millis, framesGenerated:frames.length,
  final:{time:s.snapshot().time,edges:frames.at(-1).edges.length,lengthMm:frames.at(-1).stats.lengthMm,meanDamage:frames.at(-1).stats.meanDamage,peakOpeningMm:frames.at(-1).energies.peakOpeningMm,bulkDissipationNmm:frames.at(-1).energies.bulkDissipationNmm,cohesiveDissipationNmm:frames.at(-1).energies.cohesiveDissipationNmm},
  memory:{rssBytes:process.memoryUsage().rss,heapUsedBytes:process.memoryUsage().heapUsed},
  scope:'Solver only; excludes browser rendering and plotting. Peak RSS measured by /usr/bin/time in validation/benchmark.txt. No reference performance target or comparison to other hardware.'
};
fs.writeFileSync(path.join(validation,'benchmark.json'),JSON.stringify(metrics,null,2));
console.log(JSON.stringify(metrics,null,2));
