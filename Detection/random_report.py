"""Build an offline review page linking directly to Unity's recorded evidence."""
from check_stage1 import read,rows,ROOT
import json
import sys

def build(report):
    root=report.parents[1]
    scenario=read(root/'scenario.json')
    metrics=read(report/'random_metrics.json')
    daily=rows(report/'random_daily.csv')
    stops=rows(report/'random_stops.csv')
    for r in stops:
        record=read(root/r['stop']/'resume.json')
        hit=min(record['observations'],key=lambda h:abs(h['box']['point']['z']-float(r['z'])) if h['box']['wall']==r['wall'] else 100)
        b=hit['box']
        r.update(x=b['x'],y=b['y'],w=b['w'],h=b['h'])
        for fn in (r['photo'],'stopped-'+r['wall'].capitalize()+'.png','resume.json'):
            assert (root/r['stop']/fn).is_file()
    data=json.dumps(dict(scene=scenario,metrics=metrics,daily=daily,stops=stops),ensure_ascii=False).replace('</','<\\/')
    html="""<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>双侧随机病害 · 30 天巡检</title>
<style>
*{box-sizing:border-box}body{max-width:1180px;margin:auto;padding:3vw;background:#f1f5f6;color:#153344;font:16px/1.6 system-ui}
header{background:#102d42;color:white;padding:25px 32px;border-radius:14px}h1,h2,p{margin:.4em 0}header p{color:#b9e2df}
#summary,.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(245px,1fr));gap:14px;margin:18px 0}
article,.panel{background:white;padding:15px;border:1px solid #dae4e6;border-radius:12px}b{font-size:24px;color:#08736f}
a{color:#086661}input{width:100%;accent-color:#14747e}button,select{font:inherit;border:1px solid #b1cece;background:white;border-radius:5px;padding:4px 10px}
figure{margin:8px 0;background:#182532;overflow:hidden;position:relative;aspect-ratio:16/9}img{width:100%;display:block}
i{border:2px solid #ffd754;position:absolute;pointer-events:none}small{color:#446170}.warn{color:#ab3d14}
#map{width:100%;display:block}nav{padding:10px 0}table{width:100%;text-align:center;font-size:14px;border-collapse:collapse}
td,th{border-bottom:1px solid #d6e2e4;padding:5px}summary{cursor:pointer}
</style>
<header><p id="seed"></p><h1>双侧随机病害 · 30 天巡检</h1>
<p>第 1 天只演化。第 2 至 30 天每天出车往返一次。每处病害每天只计一次命中。</p></header>
<section id="summary"></section>
<section class="panel"><h2>沿线分布</h2><small>横轴为里程，橙色为裂缝，蓝色为渗水。浅灰色表示当日发车时尚未出现。</small>
<svg viewBox="0 0 1040 158" id="map"></svg>
<button id="prev">前一天</button> <strong id="day"></strong> <button id="next">后一天</button>
<input type="range" id="date" min="1" max="30" value="30" aria-label="选择巡检日">
<p id="status"></p><select id="filter" aria-label="按病害查看"><option value="">当日全部病害</option></select>
<small>选择单处病害可对比首次命中和所选日期。黄框仅用于查看，点击图片可打开无标注原图。</small></section>
<div class="grid" id="cards"></div>
<section class="panel"><details><summary>展开逐日验收表</summary><div style="overflow:auto"><table><thead><tr>
<th>天</th><th>应检</th><th>确认</th><th>误报</th><th>漏检</th><th>停车</th><th>重复停车</th><th>未确认</th></tr></thead><tbody id="rows"></tbody></table></div></details>
<p id="method"></p><p>本次使用虚拟隧道的固定光照和空墙参考图，按纹理配准识别变化。网络候选与变化框相交时记录辅助来源。单次停车可能覆盖多处。
本报告只验证这组随机场景，无法据此推算实拍准确率。</p>
<nav><a href="random_daily.csv">逐日结果</a> · <a href="random_stops.csv">停车明细</a> · <a href="random_metrics.json">复核统计</a> · <a href="../../scenario.json">随机配置</a> · <a href="../../growth.csv">逐小时演化</a></nav></section>
<script>
const {scene,metrics:m,daily,stops}=DATA_HERE;
const el=id=>document.getElementById(id),name=s=>(s.wall==='left'?'左墙':'右墙')+' '+(s.category==='crack'?'裂缝':'渗水');
el('seed').textContent='种子 '+scene.seed+'   /   '+scene.sites.length+' 处病害   /   48 米往返路线';
el('summary').innerHTML=[['停稳确认 / 应检',m.confirmed+' / '+m.expected],['误报 / 漏检 / 重复停车',[m.false_positive,m.miss,m.duplicate_stops].join(' / ')],['停车 / 照片',m.stops+' / '+m.photos],['精确率 / 召回率',(m.precision*100).toFixed(2)+'% / '+(m.recall*100).toFixed(2)+'%']].map(([a,b])=>'<article>'+a+'<br><b>'+b+'</b></article>').join('');
el('method').textContent='三摄同步 '+m.frames+' 批，整帧复用 '+m.cached+' 路次。网络辅助来源按每次观测的首个重叠候选统计，'+Object.entries(m.support).map(([k,v])=>(k==='change_only'?'仅图像变化':k)+' '+v+' 次').join('，')+'。';
el('rows').innerHTML=daily.map(d=>'<tr>'+['day','expected','confirmed','false_positive','miss','stops','duplicate_stops','unconfirmed'].map(k=>'<td>'+d[k]+'</td>').join('')+'</tr>').join('');
for(const s of scene.sites)el('filter').add(new Option(s.id+' '+name(s)+' '+s.z.toFixed(2)+' m',s.id));
function draw(){
 const day=+el('date').value,d=daily[day-2],filter=el('filter').value;
 el('day').textContent='第 '+day+' 天';
 el('status').textContent=d?'确认 '+d.confirmed+' / '+d.expected+' 处 · 停车 '+d.stops+' 次 · 漏检 '+(d.missing||'无'):'当日无巡检任务';
 let svg='<path d="M60 40H1020 M60 105H1020" stroke="#afcacc"/><text x="5" y="46">左墙</text><text x="5" y="111">右墙</text>';
 for(let i=0;i<=48;i+=6)svg+='<text text-anchor="middle" x="'+(60+i*20)+'" y="147">'+i+'m</text>';
 for(const s of scene.sites){
  const x=60+s.z*20,y=s.wall==='left'?40:105,c=s.onset>=(day-1)*86400?'#cbd3d4':s.category==='crack'?'#cf5b25':'#127bc4';
  svg+='<circle cx="'+x+'" cy="'+y+'" r="'+(s.id===filter?10:6)+'" fill="'+c+'"/><text text-anchor="middle" x="'+x+'" y="'+(y-15)+'" font-size="12">'+s.id+'</text>';
 }
 el('map').innerHTML=svg;
 const list=stops.filter(s=>+s.day===day&&(!filter||filter===s.id));
 if(filter){let first=stops.find(s=>s.id===filter&&+s.day<day);if(first)list.unshift(first)}
 el('cards').innerHTML=list.map(s=>{
 const dir='../../'+s.stop+'/',photo=dir+s.photo;
 return '<article><strong>'+s.id+' · '+name(s)+' · 第 '+s.day+' 天</strong><a href="'+photo+'"><figure><img src="'+photo+'"><i style="left:'+s.x/9.6+'%;top:'+s.y/5.4+'%;width:'+s.w/9.6+'%;height:'+s.h/5.4+'%"></i></figure></a><small>'+s.z+' m · '+(s.support||'仅图像变化')+' · '+(s.status==='hit'?'已确认':s.status)+'</small><br><a href="'+dir+'stopped-'+(s.wall==='left'?'Left':'Right')+'.png">停稳照片</a>　<a href="'+dir+'resume.json">恢复记录</a></article>';
 }).join('')||'<p>当日无对应观测。</p>';
}
el('prev').onclick=()=>{el('date').stepDown();draw()};el('next').onclick=()=>{el('date').stepUp();draw()};
el('date').oninput=draw;el('filter').onchange=draw;draw();
</script></html>"""
    (report/'随机巡检验收.html').write_text(html.replace('DATA_HERE',data),encoding='utf8')

if __name__=='__main__':
    root=ROOT/(sys.argv[1] if len(sys.argv)>1 else 'Random30-82631-12')
    build(max(root.glob('Inspection/exp-*/random_metrics.json'),key=lambda p:p.stat().st_mtime_ns).parent)
