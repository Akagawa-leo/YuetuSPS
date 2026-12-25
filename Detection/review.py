"""Write a standalone index next to a saved batch. Read original PNGs without editing them."""
import json
from pathlib import Path
import sys


def write_review(folder):
    folder = Path(folder)
    items = {key: json.loads((folder / (key + ".json")).read_text("utf-8-sig"))
             for key in ("trigger", "stopped")}
    template = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>三路裂缝候选复核</title>
<style>
body{margin:0;background:#101b22;color:#e8f2f5;font:16px/1.6 "Microsoft YaHei",sans-serif}
main{max-width:1200px;margin:auto;padding:30px}button{font:inherit;color:inherit;background:#253a45;border:0;border-radius:5px;padding:7px 14px;cursor:pointer}
button.on{background:#78dfcc;color:#143d40}h1{margin:6px 0;font-size:26px}p{color:#b3cbd3}
nav{display:flex;flex-wrap:wrap;gap:9px;align-items:center}small,a{color:#78dfcc}
section{display:grid;grid-template-columns:repeat(3,1fr);gap:16px}article{min-width:0}
article:first-child{grid-column:1/-1}svg{width:100%;background:#182735;display:block}
h3{font-weight:400;margin-bottom:6px}a{font-size:14px}
@media(max-width:700px){section{display:block}main{padding:12px}}
</style>
<main><small>YUETU SPS　/　C04</small><h1>三路裂缝候选复核</h1>
<nav><button id="a">触发帧</button><button id="b">停稳帧</button>
<label><input type="checkbox" checked id="mark">显示候选框</label></nav>
<p id="info"></p><section id="views"></section>
<p>橙框来自 YOLO，数字为模型置信度。轨道、管线及接缝可能误报。未检出不代表没有病害。模型只识别裂缝。</p></main>
<script>
const data=__DATA__, el=id=>document.getElementById(id);
let phase='trigger';
function show(key){
phase=key;const s=data[key],r=s.result;
el('a').className=key=='trigger'?'on':'';el('b').className=key=='stopped'?'on':'';
el('info').textContent='第 '+s.day+' 天　'+s.metres.toFixed(2)+' 米　批次 #'+s.frame+'　阈值 '+r.threshold+'　推理 '+r.ms.toFixed(1)+' ms';
el('views').innerHTML=[2,0,1].map((i,j)=>{
let path=phase+'-'+['Front','Left','Right'][i]+'.png', boxes=r.feeds[i].boxes;
let marks=el('mark').checked?boxes.map(q=>{
let color=(!q.gate||q.gate==='wall')?'#ffc04d':'#a5b4c4';
return '<rect fill="none" stroke="'+color+'" stroke-width="3" x="'+q.x+'" y="'+q.y+'" width="'+q.w+'" height="'+q.h+'"/><text font-size="22" font-weight="bold" fill="'+color+'" stroke="#111" stroke-width="4" paint-order="stroke" x="'+Math.min(q.x,890)+'" y="'+Math.max(22,q.y-6)+'">'+q.score.toFixed(3)+'</text>'}).join(''):'';
return '<article><h3>'+['前方','左侧','右侧'][i]+'　'+boxes.length+' 个候选　<a href="'+path+'">查看原图</a></h3><svg viewBox="0 0 960 540"><image href="'+path+'" width="960" height="540"/>'+marks+'</svg></article>';
}).join('');}
el('a').onclick=()=>show('trigger');el('b').onclick=()=>show('stopped');el('mark').onchange=()=>show(phase);show(phase);
</script></html>"""
    if (folder / "stop.json").is_file():
        summary = json.loads((folder / "stop.json").read_text("utf-8-sig"))
        kind = "自动停车" if summary["automatic"] else "手动停车"
        line = f"<p>{kind}　触发 {summary['triggerMetres']:.2f} m　停稳 {summary['stationaryMetres']:.2f} m</p>"
        line += "<p>橙框符合停车筛选条件，灰框仅供复核。停稳帧的弱候选也可用于核对已发现的目标。</p>"
        template = template.replace("C04", "C05").replace("<nav>", line + "<nav>").replace("橙框来自 YOLO", "原始框来自 YOLO")
    if (folder / "day3-route.csv").is_file():
        template = template.replace("</main>", '<a href="day3-route.csv">另看第 3 天完整往返记录（CSV）</a></main>')
    payload = json.dumps(items, ensure_ascii=True).replace("<", r"\u003c")
    (folder / "三路检测复核.html").write_text(template.replace("__DATA__", payload), "utf-8")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        write_review(sys.argv[1])
    else:
        import webbrowser
        root = Path(__file__).resolve().parents[1] / "LocalData" / "检测记录"
        paths = sorted(p.parent for p in root.glob("*/stopped.json") if not p.parent.name.endswith(".pending"))
        if not paths:
            raise SystemExit("No saved stop yet. Use the capture button in Unity first.")
        write_review(paths[-1])
        webbrowser.open((paths[-1] / "三路检测复核.html").as_uri())
