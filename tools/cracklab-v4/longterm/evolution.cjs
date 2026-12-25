'use strict';
const fs=require('node:fs'),path=require('node:path');
const d=path.join(__dirname),day=JSON.parse(fs.readFileSync(path.join(d,'day-cracks.json'),'utf8'));
const data={seed:day.seed,pressureMPa:day.pressureMPa,hours:day.hours,history:day.history,timeline:day.timeline};
const html=`<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>CrackLab · 24 小时裂缝演化演示</title><style>
:root{font:16px/1.55 system-ui,"Microsoft YaHei",sans-serif;color:#21313d;background:#eaf2f5}*{box-sizing:border-box}body{max-width:1120px;margin:22px auto;padding:0 22px}h1{font-size:33px;line-height:1.2;margin:4px 0 8px}h2{font-size:19px;margin:0 0 10px}h3{font-size:15px;margin:0 0 7px}p{margin:.4em 0}.kicker{font-size:12px;font-weight:700;letter-spacing:.14em;color:#177f99}.meta{color:#617482}.card{background:#fff;border:1px solid #d6e3e9;border-radius:13px;padding:22px;margin:15px 0;box-shadow:0 4px 14px #1730470b}.bar{display:flex;gap:12px;align-items:center;flex-wrap:wrap}.button{border:0;border-radius:8px;background:#166f88;color:white;padding:8px 17px;font:inherit;font-weight:600;cursor:pointer}.button:hover{background:#0e5469}.progress{height:10px;border-radius:8px;background:#dce8ed;flex:1;min-width:220px;overflow:hidden}.progress span{display:block;height:100%;background:linear-gradient(90deg,#6dbbca,#e28651);transition:width .18s linear}.stage{display:grid;grid-template-columns:minmax(320px,620px) 1fr;gap:24px;align-items:start}.viewport{position:relative;background:#fafcfc;border:1px solid #cbdde5;border-radius:10px;padding:12px}.viewport canvas{width:100%;height:auto;display:block;background:#fafcfc}.badge{position:absolute;left:22px;top:22px;background:#163949e8;color:#fff;border-radius:6px;padding:5px 11px;font-size:22px;font-weight:700;font-variant-numeric:tabular-nums}.axis{display:flex;justify-content:space-between;color:#8296a3;font-size:11px;margin-top:4px}.clock{font-size:46px;line-height:1.1;color:#123a4e;font-variant-numeric:tabular-nums;font-weight:750}.states{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-top:12px}.metric{background:#f5fafc;border:1px solid #dbe8ed;border-radius:9px;padding:11px 12px}.metric b{display:block;font-size:23px;color:#123a4e;font-variant-numeric:tabular-nums}.metric span{font-size:12px;color:#657b88}.curves{display:grid;grid-template-columns:1fr 1fr;gap:22px}.chart{position:relative}.chart svg{width:100%;height:auto;display:block}.note{border-left:4px solid #dfab56;background:#fff8e8;padding:11px 14px;border-radius:5px;color:#6e5227;font-size:14px}footer{color:#6e8491;font-size:12px;padding:10px 3px 24px}@media(max-width:760px){.stage,.curves{grid-template-columns:1fr}.states{grid-template-columns:1fr 1fr}h1{font-size:27px}}
</style></head><body>
<header><div class="kicker">CRACKLAB · LONG-TERM ANIMATED DEMO</div><h1>24 小时裂缝演化</h1><p class="meta">250 × 250 mm 局部衬砌 · 0.12 MPa · 种子 42 · 徐变＋退化开启 · 能量束路径搜索 · 未标定研究原型</p></header>
<section class="card"><div class="bar"><button class="button" id="toggle">暂停</button><button class="button" id="restart" style="background:#5f7b89">从头播放</button><div class="progress"><span id="bar"></span></div><b id="timeText" style="min-width:64px;text-align:right">0 h</b></div><div class="axis" aria-hidden="true"><span>0 h</span><span>6 h</span><span>12 h</span><span>18 h</span><span>24 h</span></div></section>
<section class="card"><div class="stage"><div class="viewport"><span class="badge" id="badge">00 h</span><canvas id="crack" width="760" height="760" aria-label="裂缝随时长变化动画"></canvas></div><div><h2>这一时刻发生了什么</h2><div class="clock" id="bigClock">0 小时</div><p class="meta" id="phaseNote"></p><div class="states"><div class="metric"><span>裂缝条数</span><b id="roots">0</b></div><div class="metric"><span>裂段数</span><b id="edges">0</b></div><div class="metric"><span>平均损伤</span><b id="damage">0.0000</b></div><div class="metric"><span>材料退化</span><b id="degrade">0.0000</b></div><div class="metric"><span>最大徐变应变</span><b id="creep">0.000000</b></div><div class="metric"><span>峰值开口 mm</span><b id="opening">0</b></div></div></div></div></section>
<section class="card"><h2>随 24 小时的变化曲线</h2><div class="curves"><div class="chart"><h3>平均损伤</h3><svg id="damageChart" viewBox="0 0 460 220"></svg></div><div class="chart"><h3>徐变应变与退化</h3><svg id="fxChart" viewBox="0 0 460 220"></svg></div></div><p class="meta">蓝色竖线表示当前播放时刻。裂缝图来自每个整点真实求解得到的裂段坐标，不是把最终图逐渐淡入。</p></section>
<section class="card"><p class="note">这是基于未标定参数的模型时间演示，不是实际隧道一天的现场预测。裂缝沿主要受力与材料分布演化；图中所有线条均来自求解结果。</p></section>
<footer>数据：longterm/day-cracks.json（小时快照） · 由 evolution.cjs 生成</footer>
<script>const DATA=${JSON.stringify(data)};
const $=id=>document.getElementById(id),canvas=$('crack'),ctx=canvas.getContext('2d'),W=canvas.width,H=canvas.height,PAD=58,S=W-2*PAD;
let frame=DATA.timeline.length-1,playing=false,lastTick=0,acc=0;
const pad=n=>String(n).padStart(2,'0');
function drawCrack(f){
 ctx.fillStyle='#fafcfc';ctx.fillRect(0,0,W,H);ctx.fillStyle='#fff';ctx.fillRect(PAD,PAD,S,S);
 ctx.strokeStyle='#d2e0e7';ctx.lineWidth=1;ctx.strokeRect(PAD,PAD,S,S);
 ctx.fillStyle='#8296a3';ctx.font='13px system-ui,sans-serif';ctx.textAlign='center';ctx.fillText('0 mm',PAD,PAD+S+25);ctx.fillText('250 mm',PAD+S,PAD+S+25);ctx.textAlign='right';ctx.fillText('0 mm',PAD-12,PAD+5);ctx.fillText('250 mm',PAD-12,PAD+S+5);
 ctx.strokeStyle='#2b1812';ctx.lineWidth=2.6;ctx.lineCap='round';ctx.lineJoin='round';ctx.beginPath();
 for(const e of f.edges){ctx.moveTo(PAD+e.from[0]*S/250,PAD+e.from[1]*S/250);ctx.lineTo(PAD+e.to[0]*S/250,PAD+e.to[1]*S/250);}
 ctx.stroke();
}
function chart(id,series,max,current){
 const Wc=460,Hc=220,L=44,R=15,T=18,B=32,pw=Wc-L-R,ph=Hc-T-B,x=h=>L+h/24*pw,y=v=>T+ph-Math.min(1,v/max)*ph;
 let s='';for(let i=0;i<=4;i++){const yy=T+ph*i/4;s+='<line x1="'+L+'" y1="'+yy+'" x2="'+(Wc-R)+'" y2="'+yy+'" stroke="#dce7ed"/><text x="'+(L-7)+'" y="'+(yy+4)+'" text-anchor="end" font-size="11" fill="#6c808c">'+((max*(4-i)/4).toFixed(2))+'</text>';}
 for(let h=0;h<=24;h+=6)s+='<text x="'+x(h)+'" y="'+(Hc-10)+'" text-anchor="middle" font-size="11" fill="#6c808c">'+h+'h</text>';
 for(const z of series){const pts=z.values.map((v,h)=>x(h)+','+y(v)).join(' ');s+='<polyline points="'+pts+'" fill="none" stroke="'+z.color+'" stroke-width="2.4"/>';}
 const cx=x(current);s+='<line x1="'+cx+'" y1="'+T+'" x2="'+cx+'" y2="'+(T+ph)+'" stroke="#1d98b2" stroke-width="1.5" stroke-dasharray="4 3"/>';
 for(const z of series)s+='<circle cx="'+cx+'" cy="'+y(z.values[current])+'" r="4" fill="'+z.color+'" stroke="white" stroke-width="1.4"/>';
 $(id).innerHTML=s;
}
function render(){
 const f=DATA.timeline[frame],p=DATA.history[frame],frac=frame/DATA.hours;
 $('badge').textContent=pad(p.hour)+' h';$('timeText').textContent=p.hour+' h';$('bigClock').textContent=p.hour+' 小时';$('bar').style.width=(frac*100)+'%';
 $('roots').textContent=p.roots;$('edges').textContent=p.edges;$('damage').textContent=p.meanDamage.toFixed(4);$('degrade').textContent=p.degradation.toFixed(4);$('creep').textContent=p.creep.toFixed(6);$('opening').textContent=p.maxOpeningMm?p.maxOpeningMm.toFixed(5):'0';
 $('phaseNote').textContent=p.hour===0?'初始状态：尚未出现裂缝。':p.hour<6?'损伤累积，裂缝开始萌生。':p.hour<12?'裂缝沿不同局部材料方向持续扩展。':p.hour<24?'多方向裂段继续扩展，弯折与分支逐渐增多。':'24 小时状态：保留已形成的全部裂段。';
 drawCrack(f);
 chart('damageChart',[{color:'#c9473e',values:DATA.history.map(q=>q.meanDamage)}],0.70,frame);
 chart('fxChart',[{color:'#259cb5',values:DATA.history.map(q=>q.creep)},{color:'#d57c43',values:DATA.history.map(q=>q.degradation)}],0.20,frame);
}
function tick(t){
 if(!playing){lastTick=0;return;}
 if(lastTick===0)lastTick=t;const dt=t-lastTick;lastTick=t;
 acc+=dt;if(acc>=420){acc=0;if(frame>=DATA.timeline.length-1){playing=false;lastTick=0;$('toggle').textContent='播放';acc=0;}else{frame++;render();}}
 if(playing)requestAnimationFrame(tick);
}
$('toggle').onclick=()=>{if(playing){playing=false;$('toggle').textContent='播放';return;}if(frame>=DATA.timeline.length-1)frame=0;playing=true;acc=0;lastTick=0;$('toggle').textContent='暂停';render();requestAnimationFrame(tick);};
$('restart').onclick=()=>{playing=false;frame=0;acc=0;lastTick=0;$('toggle').textContent='播放';render();};
$('toggle').textContent='播放';render();
</script></body></html>`;
fs.writeFileSync(path.join(d,'evolution.html'),html);
console.log(JSON.stringify({file:path.join(d,'evolution.html'),bytes:Buffer.byteLength(html)}));
