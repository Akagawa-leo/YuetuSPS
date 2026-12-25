'use strict';
const fs=require('node:fs'),path=require('node:path');
const {CrackLabV4}=require('../v4-core.js');
const dir=__dirname;
const segments=[];
for(const seed of [42,43,44,45,46,47]){
 const solver=new CrackLabV4({seed,pressure:.12,maxSeeds:3,pathPolicy:'energy',maxSubstep:3600,
  longTerm:{creep:true,degradation:true,creepRate:2e-8,degradationRate:2e-6}});
 for(let h=0;h<24;h++)solver.step(3600);
 const s=solver.snapshot();
 segments.push({seed,edges:s.edges.map(e=>[e.from[0],e.from[1],e.to[0],e.to[1]]),edgeCount:s.edges.length,lengthMm:s.stats.lengthMm});
}
let rng=1234567;const rnd=()=>((rng=(Math.imul(1664525,rng)+1013904223)>>>0)/4294967296);
for(const s of segments)s.rotationDeg=Math.round((-35+70*rnd())*10)/10;
const html=`<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>CrackLab · 区域竖直生成＋随机旋转外观演示</title><style>
:root{font:15px/1.55 system-ui,"Microsoft YaHei",sans-serif;color:#243540;background:#ebf2f5}*{box-sizing:border-box}body{max-width:1150px;margin:24px auto;padding:0 20px}h1{font-size:31px;line-height:1.25;margin:4px 0 8px}h2{font-size:19px;margin:0 0 10px}p{margin:.45em 0}.kicker{font-size:12px;font-weight:700;letter-spacing:.14em;color:#127b96}.meta{color:#607581}.banner{border-left:5px solid #e0a348;background:#fff7e3;padding:12px 16px;border-radius:6px;color:#6d4e23;margin:16px 0}.grid{display:grid;grid-template-columns:1fr 1fr;gap:18px}.panel{border:1px solid #d4e3e9;border-radius:12px;padding:16px;background:white;box-shadow:0 4px 14px #1730470b}.panelhead{display:flex;justify-content:space-between;align-items:baseline;gap:8px}.panelhead h2{margin:0;font-size:18px}.angle{color:#126e85;font-weight:700}.panel canvas{display:block;width:100%;height:auto;border:1px solid #d5e3e9;border-radius:7px;margin:10px 0;background:#fbfdfd}.small{font-size:13px;color:#627985}footer{color:#6f8491;font-size:12px;padding:14px 3px 26px}@media(max-width:720px){.grid{grid-template-columns:1fr}h1{font-size:27px}}
</style></head><body><header><div class="kicker">CRACKLAB · STYLIZED REGIONAL APPEARANCE</div><h1>区域竖直基础形态 → 固定种子随机旋转</h1><p class="meta">每个区域独立材料种子，用上一版能量束搜索求解 24 小时长期竖直基础形态，再对整幅形态做刚体旋转。用于模拟展示，不代表结构应力的真实方向。</p></header>
<section class="banner"><b>外观演示模式，不是物理验证结果。</b>这些旋转角由固定随机种子生成，不是由 V4.2 结构应力张量算出；没有修改原物理求解器的方向误差、对照基线或工程结论。基准物理演化和随机旋转后的图分开保存。</section>
<section class="grid" id="grid"></section><p class="small" id="summary"></p><footer>由 rotated-demo.cjs 生成 · 冻结随机种子 1234567 · 物理基础形态使用能量束搜索的 24 h 竖直求解，长时控制与主演示一致</footer>
<script>const DATA=${JSON.stringify(segments)};const grid=document.getElementById('grid');
DATA.forEach((d,i)=>{const el=document.createElement('section');el.className='panel';el.innerHTML='<div class="panelhead"><h2>区域 '+String.fromCharCode(65+i)+' · 材料种子 '+d.seed+'</h2><span class="angle">旋转 '+d.rotationDeg.toFixed(1)+'°</span></div><canvas width="500" height="500"></canvas><div class="small">裂段 '+d.edgeCount+' 条 · 竖直基础总长 '+d.lengthMm.toFixed(1)+' mm · 旋转仅改变显示朝向</div>';grid.appendChild(el);const c=el.querySelector('canvas'),ctx=c.getContext('2d'),pad=28,S=c.width-2*pad;ctx.fillStyle='#fff';ctx.fillRect(0,0,c.width,c.height);ctx.strokeStyle='#d5e3e9';ctx.lineWidth=1;ctx.strokeRect(pad,pad,S,S);ctx.save();ctx.beginPath();ctx.rect(pad,pad,S,S);ctx.clip();const angle=d.rotationDeg*Math.PI/180,cos=Math.cos(angle),sin=Math.sin(angle),scale=.78;ctx.translate(c.width/2,c.height/2);ctx.rotate(angle);ctx.scale(scale,scale);ctx.translate(-125*S/250,-125*S/250);ctx.strokeStyle='#311b16';ctx.lineWidth=2.5;ctx.lineCap='round';ctx.lineJoin='round';ctx.beginPath();for(const e of d.edges){ctx.moveTo(e[0]*S/250,e[1]*S/250);ctx.lineTo(e[2]*S/250,e[3]*S/250);}ctx.stroke();ctx.restore();});
document.getElementById('summary').textContent='六个区域的随机旋转角为 '+DATA.map(d=>d.rotationDeg.toFixed(1)+'°').join('、')+'；重新运行脚本会恢复同一组角度和图形。';
</script></body></html>`;
fs.writeFileSync(path.join(dir,'rotated-regions.html'),html);
console.log(JSON.stringify({file:path.join(dir,'rotated-regions.html'),segments:segments.map(s=>({seed:s.seed,angle:s.rotationDeg,edges:s.edgeCount}))}));
