"""Link each of the five daily patrol results to its original local evidence."""
from html import escape
from pathlib import Path
import sys
import json
from bisect import bisect_right
from check_stage1 import rows, read
from check_random_month import audit

def verify_solver(root,sites,progress):
    # Match by solver input, independent of execution order and generated file names.
    local=root.parents[1]
    log=max((local/'MergeChecks').glob(root.name+'-*.log'),key=lambda p:p.stat().st_mtime_ns)
    tracks=[]
    for line in log.read_text(encoding='utf8',errors='replace').splitlines():
        if line.startswith('SITE_SOLVED '):
            path=Path(line.split(' {',1)[0][12:])
            tracks.append(read(local/'SiteEvolution'/path.name))
    assert len(tracks)==len(sites)
    evidence={}
    for site in sites:
        key=site['id']
        start=site['onset']+int(site['origin']=='random')
        wet=site['category']=='water'
        def matches(q):
            return (q['wall']==int(site['wall']=='left') and q['wet']==wet and
                    q['start']==start and q['days']==30 and abs(q['rate']-site['rate'])<1e-6 and
                    abs(q['height']-site['height'])<1e-5 and abs(q['z']-site['z'])<1e-5)
        track,=[t for t in tracks if matches(t['request'])]
        assert track['engine']==('tunnel42' if wet else 'CrackLabV4')
        events=track['keys']
        times=[r['second'] for r in events]
        assert times[0]==start and times[-1]>=720*3600 and times==sorted(set(times))
        for h in range(721):
            t=h*3600
            index=bisect_right(times,t)-1
            value=0
            if index>=0:
                value=events[index]['fraction']
                if index+1<len(events):
                    weight=(t-times[index])/(times[index+1]-times[index])
                    value+=weight*(events[index+1]['fraction']-value)
            assert abs(progress[key,h]-value)<1e-5,(key,h)
        evidence[key]=track
    return evidence

def render(report):
    root=report.parents[1]
    scenario=read(root/'scenario.json')
    sites=sorted(scenario['sites'],key=lambda s:s['id'])
    stats=read(report/'random_metrics.json')
    daily=rows(report/'random_daily.csv')
    hits={(r['id'],int(r['day'])):r for r in rows(report/'random_stops.csv') if r['status']=='hit'}
    progress={(r['id'],int(r['hour'])):float(r['visible']) for r in rows(root/'growth.csv')}
    evidence=verify_solver(root,sites,progress)
    (report/'solver-inputs-and-results.json').write_text(json.dumps(evidence,ensure_ascii=False),encoding='utf8')
    source={'manual':'手动','fixed':'固定','random':'随机'}
    output=['''<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>五天联合巡检 · 逐点验收</title>
<style>
body{margin:0;background:#eff4fb;color:#182b49;font:15px/1.6 "Microsoft YaHei",sans-serif}
main{max-width:1080px;margin:auto;padding:3vh 3vw}
header{background:#0c1d39;color:white;border-radius:16px;padding:24px}
h1{margin:0;font-size:26px}h2{font-size:18px}header p{color:#bfd7fa;margin:6px 0}
section{overflow:auto}table{width:100%;background:white;border-collapse:collapse;white-space:nowrap}
td,th{padding:9px;text-align:center;border-bottom:1px solid #e3ebf6}
th{background:#22477b;color:white}a{color:#194799}td a{display:block;font-weight:bold;background:#e5efff;border-radius:5px;text-decoration:none}
td a:hover{background:#194799;color:white}b{color:#9d3211}small{color:#526780}
dialog{border:0;padding:12px;border-radius:10px;max-width:90vw}img{display:block;max-width:85vw;max-height:75vh}
button{float:right;padding:6px 16px}dialog::backdrop{background:#071428cc}
</style><main><header><h1>五天联合巡检 · 逐点验收</h1>''']
    output.append(f"""<p>种子 {scenario['seed']}　·　{len(sites)} 处病害　·　第 1 天演化，第 2 至 6 天往返巡检</p>
    检出 {stats['confirmed']} / {stats['expected']}　漏检 {stats['miss']}　误报 {stats['false_positive']}　重复停车 {stats['duplicate_stops']}
    <p>三摄联合采样 {stats['frames']} 帧组　·　{stats['camera_samples']} 路次（含缓存）　·　停车 {stats['stops']} 次</p></header>
    <h2>每日结果</h2><section><table><tr><th>模拟日</th><th>应检</th><th>确认</th><th>误报</th><th>漏检点位</th><th>停车</th><th>重复停车</th></tr>""")
    for day in daily:
        output.append('<tr>'+''.join('<td>'+escape(day[k] or '—')+'</td>' for k in
            ('day','expected','confirmed','false_positive','missing','stops','duplicate_stops'))+'</tr>')
    output.append('''</table></section><h2>病害演化与实拍证据</h2>
    <p>蓝色数字可打开对应的 Unity 停车照片。百分比为当天出发时的显示比例，仅用于可视化。灰色横线表示尚未出现。</p>
    <section><table><tr><th>编号</th><th>来源</th><th>类型</th><th>位置</th>''')
    output.extend(f'<th>第 {d} 天</th>' for d in range(2,7))
    output.append('</tr>')
    for site in sites:
        key=site['id']
        side='左墙' if site['wall']=='left' else '右墙'
        category='裂缝' if site['category']=='crack' else '渗水'
        output.append(f"<tr><td>{escape(key)}</td><td>{source[site['origin']]}</td><td>{category}</td><td>{side} {site['z']:.2f} m</td>")
        for d in range(2,7):
            value=progress[key,(d-1)*24]
            hit=hits.get((key,d))
            text=f'<b>漏检 {value:.1%}</b>' if value else '—'
            if hit:
                photo=(report/hit['evidence']).resolve().relative_to(report.resolve()).as_posix()
                assert (report/photo).is_file()
                desc=f"{key} · 第 {d} 天 · {hit['method']} · {hit['support'] or '仅墙面变化'}"
                text=f'<a href="{escape(photo)}" title="{escape(desc)}">{value:.1%}</a>'
            output.append('<td>'+text+'</td>')
        output.append('</tr>')
    output.append('</table></section>')
    if (root/'rendered-recheck.csv').exists():
        output.append('<p><a href="../../rendered-recheck.csv">Unity 实测显示尺寸与回退记录</a></p>')
    output.append('''<p>统计使用三摄 V2、墙面变化和停车确认的联合结果。检出数按每天可见的点位累计。</p>
    <a href="random_stops.csv">停车明细</a>　<a href="random_metrics.json">统计指标</a>　<a href="../../growth.csv">逐时求解比例</a>　<a href="solver-inputs-and-results.json">求解器原始数据</a>
    <dialog><button onclick="this.parentNode.close()">关闭</button><p></p><img alt="巡检记录"></dialog>
    <script>const panel=document.querySelector("dialog");
    document.querySelectorAll("td a").forEach(a=>a.onclick=e=>{
      e.preventDefault();panel.querySelector("img").src=a.href;
      panel.querySelector("p").textContent=a.title;panel.showModal()
    })</script></main></html>''')
    path=report/'五天巡检验收.html'
    path.write_text(''.join(output),encoding='utf8')
    print(path)

if __name__=='__main__':
    key=sys.argv[1] if len(sys.argv)>1 else 'Mixed5-82631-8'
    if not key.startswith('Mixed5-') or Path(key).name!=key:
        raise ValueError('Expected a Mixed5 run key')
    render(audit(key))
