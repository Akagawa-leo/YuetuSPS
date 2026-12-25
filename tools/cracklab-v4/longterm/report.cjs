'use strict';
const fs=require('node:fs'),path=require('node:path');
const d=path.join(__dirname),v=JSON.parse(fs.readFileSync(path.join(d,'validation.json'),'utf8'));
const day=JSON.parse(fs.readFileSync(path.join(d,'day-cracks.json'),'utf8'));
const png=fs.readFileSync(path.join(d,'day-cracks.png')).toString('base64');
const f=(x,n=3)=>Number(x).toFixed(n), pct=x=>(100*x).toFixed(2)+'%';
const esc=s=>String(s).replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));
function chart(series,max,unit){
 const W=460,H=230,L=48,R=14,T=18,B=35,plotW=W-L-R,plotH=H-T-B;
 const x=hour=>L+hour/24*plotW,y=val=>T+plotH-Math.min(1,val/max)*plotH;
 let s=`<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${unit}随时间曲线">`;
 s+=`<rect width="${W}" height="${H}" rx="8" fill="#f7fbfd"/>`;
 for(let i=0;i<=4;i++){let yy=T+plotH*i/4; s+=`<line x1="${L}" y1="${yy}" x2="${W-R}" y2="${yy}" stroke="#dce7ed"/><text x="${L-7}" y="${yy+4}" text-anchor="end" font-size="11" fill="#617482">${f(max*(4-i)/4,max<.1?3:2)}</text>`;}
 for(let hr=0;hr<=24;hr+=6)s+=`<text x="${x(hr)}" y="${H-12}" text-anchor="middle" font-size="11" fill="#617482">${hr} h</text>`;
 for(const item of series){const pts=item.values.map((val,i)=>`${x(i)},${y(val)}`).join(' ');s+=`<polyline fill="none" stroke="${item.color}" stroke-width="${item.width||2.4}" points="${pts}"/>`;}
 s+='</svg>';return s;
}
const damageSeries=[
 {name:'仅时间',color:'#93a5b5',values:v.curves.off.map(q=>q.meanDamage)},
 {name:'仅徐变',color:'#299fb8',values:v.curves.creep.map(q=>q.meanDamage)},
 {name:'仅退化',color:'#d97843',values:v.curves.degrade.map(q=>q.meanDamage)},
 {name:'徐变＋退化',color:'#c73e3a',values:v.curves.both.map(q=>q.meanDamage)}];
const effectSeries=[
 {name:'最大徐变应变',color:'#299fb8',values:v.curves.both.map(q=>q.creepStrain)},
 {name:'材料退化',color:'#d97843',values:v.curves.both.map(q=>q.degradation)}];
const legend=series=>`<div class="legend">${series.map(z=>`<span><i style="background:${z.color}"></i>${z.name}</span>`).join('')}</div>`;
const conv=v.convergence.map(x=>`<tr><td>${x.macroSeconds} s</td><td>${f(x.last.meanDamage,6)}</td><td>${f(x.last.creepStrain,6)}</td><td>${f(x.last.residual,2)}</td></tr>`).join('');
const hours=day.history.filter(x=>[0,6,12,24].includes(x.hour)).map(x=>`<tr><td>${x.hour} h</td><td>${x.edges}</td><td>${f(x.meanDamage,4)}</td><td>${x.maxOpeningMm?f(x.maxOpeningMm,5):'—'}</td></tr>`).join('');
const final=v.curves.both.at(-1), off=v.curves.off.at(-1),cy0=v.cycle.off.at(-1),cy1=v.cycle.on.at(-1);
const html=`<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>CrackLab · 24 小时长时间模拟结果</title><style>
:root{font:15px/1.65 system-ui,"Microsoft YaHei",sans-serif;color:#21313d;background:#edf3f6}*{box-sizing:border-box}body{max-width:1040px;margin:24px auto;padding:0 20px}h1{font-size:32px;line-height:1.25;margin:6px 0 8px}h2{font-size:21px;margin:0 0 12px}h3{font-size:16px;margin:0 0 8px}p{margin:.45em 0}.kicker{color:#157c97;font-size:12px;font-weight:700;letter-spacing:.14em}.meta{color:#617482}.card{background:white;border:1px solid #d6e3e9;border-radius:12px;padding:22px;margin:18px 0;box-shadow:0 3px 12px #1730470a}.summary{display:grid;grid-template-columns:repeat(3,1fr);gap:12px;margin:18px 0}.metric{border:1px solid #d6e3e9;border-radius:10px;padding:14px;background:#f8fbfd}.metric b{display:block;color:#17384b;font-size:27px;line-height:1.2}.metric span{font-size:13px;color:#617482}.grid{display:grid;grid-template-columns:1fr 1fr;gap:20px}.chart svg{width:100%;height:auto;display:block}.legend{display:flex;flex-wrap:wrap;gap:14px;margin-top:8px;color:#516674;font-size:13px}.legend i{display:inline-block;vertical-align:middle;width:17px;height:4px;border-radius:2px;margin-right:6px}.figure{display:grid;grid-template-columns:minmax(280px,420px) 1fr;gap:24px;align-items:center}.figure img{width:100%;height:auto;border:1px solid #cfdee6;border-radius:8px}table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}th,td{text-align:left;padding:8px 10px;border-bottom:1px solid #e0eaef}th{font-size:12px;color:#516674;font-weight:600}.note{background:#fff8e8;border-left:4px solid #e4ab54;padding:12px 15px;border-radius:5px;color:#704f23}.small{font-size:13px;color:#617482}.tag{display:inline-block;padding:2px 9px;border-radius:99px;background:#e2f2f7;color:#126d84;font-size:12px;margin-right:6px}footer{padding:12px 4px 28px;color:#6a7f8c;font-size:12px}@media(max-width:720px){.summary{grid-template-columns:repeat(2,1fr)}.grid,.figure{grid-template-columns:1fr}}
</style></head><body>
<header><div class="kicker">CRACKLAB · LONG-TERM RESULT BRIEF</div><h1>隧道局部衬砌 24 小时演化结果</h1><p><a href="evolution.html">▶ 打开自动播放的 0→24 小时裂缝演化动画</a></p><p class="meta">250 × 250 mm 局部分析 · 恒载 0.12 MPa · 固定种子 42 · 徐变＋退化开启 · 未标定研究原型</p></header>
<div class="summary">
 <div class="metric"><span>模拟时长</span><b>24 h</b></div>
 <div class="metric"><span>平均损伤（徐变＋退化）</span><b>${f(final.meanDamage,4)}</b></div>
 <div class="metric"><span>平均损伤（仅基本演化）</span><b>${f(off.meanDamage,4)}</b></div>
 <div class="metric"><span>材料退化程度</span><b>${f(final.degradation,4)}</b></div>
 <div class="metric"><span>最大徐变应变</span><b>${f(final.creepStrain,6)}</b></div>
 <div class="metric"><span>24 h 裂缝骨架</span><b>${day.edges.length} 段</b></div>
</div>
<section class="card"><h2>01　跑满 24 小时的裂缝形态</h2><div class="figure"><img src="data:image/png;base64,${png}" alt="24 小时实际求解的裂缝骨架"><div><h3>实际求解后的裂段</h3><p>${day.stats.roots} 个裂源 · ${day.stats.branches} 次分支 · ${day.edges.length} 条裂段 · 总长 <b>${f(day.stats.lengthMm,2)} mm</b></p><p>峰值开口 <b>${f(day.energies.peakOpeningMm,5)} mm</b>，体积耗能 ${f(day.energies.bulkDissipationNmm,1)} N·mm，黏聚耗能 ${f(day.energies.cohesiveDissipationNmm,2)} N·mm。</p><p class="small">图像直接由该时刻求解得到的裂段坐标绘制；线宽仅是显示参数，不代表物理开裂宽度。</p></div></div>
<table aria-label="裂缝随时间发展"><thead><tr><th>时间</th><th>裂段数</th><th>平均损伤</th><th>峰值开口 mm</th></tr></thead><tbody>${hours}</tbody></table><p class="small">计算采用 1 小时宏步（<code>maxSubstep=3600 s</code>）、能量束路径搜索推进 24 步；裂缝在 6、12、24 小时持续增加。</p></section>
<section class="card"><h2>02　一天内的连续演化曲线</h2><div class="grid"><div class="chart"><h3>平均损伤（0–24 h）</h3>${chart(damageSeries,0.7,'平均损伤')}${legend(damageSeries)}</div><div class="chart"><h3>长期状态量（徐变应变／退化）</h3>${chart(effectSeries,0.2,'长期状态')}${legend(effectSeries)}</div></div><p class="small">四组均使用同一材料、固定种子、同一载荷；仅长期机制开关不同。徐变与退化曲线用于说明原型模型确实影响应力/损伤，不是实测参数。</p></section>
<section class="card"><h2>03　七天载荷循环与数值验证</h2><p><span class="tag">7 天循环</span>每 12 小时在 0.08／0.12 MPa 间切换：关闭疲劳平均损伤 <b>${f(cy0.meanDamage,4)}</b>；开启疲劳平均损伤 <b>${f(cy1.meanDamage,4)}</b>，记录 ${cy1.cycles} 次反向循环。</p><h3>宏步收敛对照（一天末态）</h3><table><thead><tr><th>最大宏步</th><th>平均损伤</th><th>最大徐变应变</th><th>相对残差</th></tr></thead><tbody>${conv}</tbody></table><p class="small">0–10 分钟逐步（每秒）平均损伤 ${f(v.short.fine.meanDamage,5)}；60 s 宏步 ${f(v.short.macro60.meanDamage,5)}，相对差异约 ${pct(Math.abs(v.short.fine.meanDamage-v.short.macro60.meanDamage)/v.short.fine.meanDamage)}。大步长并非与逐步完全等价。</p></section>
<section class="card"><h2>04　结果如何理解</h2><p><b>已实现：</b>固定种子可复现，徐变、退化、疲劳等长期原型开关会真实进入 V4 求解器并改变状态；图表和裂缝图均来自实际运行结果。</p><p><b>边界：</b>24 小时结果是模型时间；长期速率、特征时间和材料参数未经试验标定，不能据此预测真实隧道寿命或裂缝宽度。本次裂缝图采用能量束搜索，仍受规则格网、材料场和载荷方向影响，主要沿主拉法向扩展；不能理解为真实隧道一定只出现竖向裂缝。</p><p class="note">本页为只读结果简报：无输入框、无滑块、无实时求解，打开即可阅读。完整可交互模型在项目 <code>index.html</code> 的「04 长时间」。</p></section>
<footer>数据文件：tools/cracklab-v4/longterm/validation.json、day-cracks.json、day-cracks.png · 本页由 report.cjs 根据实际求解数据生成</footer>
</body></html>`;
fs.writeFileSync(path.join(d,'report.html'),html);
console.log(JSON.stringify({html:path.join(d,'report.html'),bytes:Buffer.byteLength(html)}));
