"""Build the read-only acceptance page from check_stage1 outputs."""
from html import escape
from check_stage1 import ROOT, read, rows


def build(folder):
    base = max(folder.glob("Inspection/exp-*/daily.csv"), key=lambda p:p.stat().st_mtime_ns).parent
    relative = base.relative_to(folder).as_posix()
    daily = rows(base / "daily.csv")
    results = {e["observation"]:e["target"] for e in rows(base / "evaluation.csv") if e["result"] == "hit"}
    def total(field):
        return sum(int(r[field] or 0) for r in daily)
    html = ["""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>隧道巡检 · 验收记录</title>
<style>
body{font:16px/1.65 'Microsoft YaHei',sans-serif;background:#eff4f5;color:#18343d;margin:0}
main{max-width:1080px;margin:auto;padding:3vw}a{color:#006865}h1,h2{margin:18px 0 6px}
header{background:#103943;color:white;padding:24px;border-radius:12px}
section{display:grid;grid-template-columns:repeat(auto-fit,minmax(235px,1fr));gap:14px}
article,table{background:white;border-radius:10px;overflow:hidden}
article{padding:14px}svg{display:block;width:100%;height:218px;background:#16262e;margin:10px 0}
table{width:100%;border-collapse:collapse}th,td{padding:8px;border-bottom:1px solid #dee6e8;text-align:center}
div{overflow:auto}tr.bad{background:#ffe8df}small{color:#45656c}p{margin:8px 0}
</style><main><header>YUETU SPS　/　虚拟巡检　/　30 个模拟日"""]
    html.append(f'<h1>命中 {total("hits")} / {total("expected")}　漏检 {total("false_negative")}　误报 {total("false_positive")}</h1>')
    html.append(f'停车 {total("stops")} 次　已检查 {total("photos")} 个图像文件　任务异常提示 {total("failures")} 次</header>')
    html.append('<p>第 1 天只演化。第 2、3 天展示内置病害，后续沿用第 3 天的布置，动态裂缝演化到末态后保持。重复场景只能检验流程稳定性，不能代表真实隧道识别率。</p>')
    html.append("　".join(f'<a href="{relative}/{file}.csv">{label}</a>' for file,label in
                         [("daily","每日检查"),("observations","观测明细"),("evaluation","目标核验"),("summary","任务汇总")]))
    for day in (2,3):
        html.append(f"<h2>第 {day} 天 · 右墙观测</h2><section>")
        record = read(folder / "tasks" / (daily[day-1]["task"]+".json"))
        for stop in record["stops"]:
            evidence = read(folder / stop / "stop.json")
            for r in read(folder / stop / "archive.json")["rows"]:
                hit = next(h for h in evidence["observations"] if h["id"] == r["observation"])
                b = hit["box"]
                title = {"yolo":"YOLO 裂缝","fine-line":"动态细线规则","stain":"疑似渗水规则"}[b["method"]]
                link = escape(stop+"/"+r["photo"])
                size = max(b["w"], b["h"]) + 28
                x = max(0,min(960-size,b["x"]+(b["w"]-size)/2))
                y = max(0,min(540-size,b["y"]+(b["h"]-size)/2))
                html.append(f"""<article><b>{escape(results.get(r["observation"],"未匹配"))} · {title}</b>
                <a href="{link}"><svg viewBox="{x} {y} {size} {size}" overflow="hidden">
                <image href="{link}" width="960" height="540"/>
                <rect x="{b['x']}" y="{b['y']}" width="{b['w']}" height="{b['h']}" fill="none" stroke="#59e7d4" stroke-width="0.65"/>
                </svg>查看相机原图 ↗</a>　<small>墙面 {r["point"]["z"]:.2f} 米</small></article>""")
        html.append("</section>")
    html.append("<h2>每日核验</h2><p>点击日期查看任务记录。图像计数含每次停车的六张相机图及归档副本。着色行提示异常。</p>")
    html.append("<div><table><tr><th>日期</th><th>命中 / 应检</th><th>误报</th><th>漏检目标</th><th>停车</th><th>图像</th><th>检查</th></tr>")
    for d in daily:
        if d["status"] == "not_run":
            html.append(f'<tr><td>{d["day"]}</td><td colspan="6">未安排巡检</td></tr>')
            continue
        bad = d["issues"] or d["missed"] or int(d["failures"]) or int(d["false_positive"])
        html.append(f"""<tr class="{'bad' if bad else ''}"><td><a href="tasks/{d['task']}.json">{d['day']}</a></td>
        <td>{d['hits']} / {d['expected']}</td><td>{d['false_positive']}</td><td>{escape(d['missed']) or '—'}</td>
        <td>{d['stops']}</td><td>{d['photos']}</td><td>{escape(d['issues']) or ('复核' if bad else '正常')}</td></tr>""")
    (folder / "巡检验收.html").write_text("".join(html)+"</table></div></main></html>", encoding="utf-8")


if __name__ == "__main__":
    build(ROOT / "Standard30")
