'use strict';
const fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto');
const {createFullTunnel}=require('./full-tunnel.cjs');
const config={grid:{length:20,ringSpacing:1,sectors:24,grade:.008},
 environment:{seed:17,heterogeneity:.9,rockPressurePa:70000,rockAnisotropy:.5,rockAngleRad:.5,supportPaPerM:2e8,externalHeadM:4,sourcePerArea:1e-5,layerConductivity:1e-4},
 events:[{id:'settle',type:'settlement',unit:'m',start:0,end:21600,rise:1800,fall:1800,z:8,theta:3.5,axialScale:2.5,arcScale:4,amplitude:.045}],
 water:{initial:{kind:'head',headM:4}},structure:{precompressionM:.01},stepSeconds:900,
 globalDamage:{seed:42,damageSeconds:1,hazardRatePerSecond:2,strengthMPa:4}};
(async()=>{
 const core=fs.readFileSync(path.join(__dirname,'..','v4-core.js'));
 console.log('核心 v4-core.js SHA-256:',crypto.createHash('sha256').update(core).digest('hex'));
 const lod=createFullTunnel(config,{seed:42,localSteps:3,seedAttempts:4,demoAnchor:true});
 lod.advanceTo(21600);
 const s=lod.coarseState(),cands=lod.detectCandidates();
 console.log('粗场:',s.cells,'单元；',s.cracks,'条粗裂缝（含1条 demo-anchor）；潜在单元',s.potentialCells,'；概率均值',s.meanModelProbability.toFixed(4));
 console.log('固定演示锚点:',lod.capture().field.cracks.find(c=>c.demoAnchor)?.id,'cell',lod.capture().field.cracks.find(c=>c.demoAnchor)?.sourceCell);
 console.log('全隧道检测到的候选位置（前5，不依赖镜头）:');
 for(const c of cands.slice(0,5))console.log(`  cell=${c.cell} z=${c.z.toFixed(1)}m theta=${c.theta.toFixed(2)}rad p=${c.probability.toFixed(3)} crackId=${c.crackId||'-'}`);
 const pick=cands.find(c=>c.crackId&&c.crackId!=='demo-anchor')||cands.find(c=>c.crackId);
 console.log('镜头跳到:',pick.crackId,'位置',pick.z.toFixed(1),pick.theta.toFixed(2));
 const seen=await lod.jumpTo(pick.z,pick.theta,3,1.1),fine=seen.refined.find(x=>x.id===pick.crackId);
 if(!fine){console.log('该粗裂缝的原版核心未产生局部裂段');return;}
 console.log('精细实例:',fine.id,'; 局部种子',fine.localSeed,'; 裂段',fine.edgeCount,'; 长度',fine.lengthMm.toFixed(1),'mm','; 中心距',fine.centerDistMm.toFixed(1),'mm');
 await lod.observe(null);console.log('镜头离开缓存数量:',lod.cacheSize);
 const again=await lod.jumpTo(pick.z,pick.theta,3,1.1),fine2=again.refined.find(x=>x.id===pick.crackId);
 console.log('重新访问同一位置，裂段坐标一致:',Boolean(fine2&&JSON.stringify(fine2.edges)===JSON.stringify(fine.edges)));
 console.log('缓存命中/实例化统计:',JSON.stringify(lod.stats));
})().catch(e=>{console.error(e);process.exitCode=1;});
