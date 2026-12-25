"""Read committed C06 observations and render an offline, read-only history."""
from collections import defaultdict
import csv
from html import escape
import json
from pathlib import Path
import sys
import webbrowser


def measurement(r, folder, link):
    m = r.get("length") or {}
    if r["label"] != "crack":
        return ""
    if m.get("millimetres", -1) <= 0:
        return "<p>不可测 · " + escape(m.get("reason") or "旧档案未测量") + "</p>"
    html = f'<strong>可见长度约 {m["millimetres"]:.0f} mm</strong><p>{escape(m["reason"])}</p>'
    pose = folder / ("trigger.json" if r["photo"].startswith("trigger-") else "stopped.json")
    if not pose.is_file() or not m.get("segments") or not (folder / Path(r["photo"]).name).is_file():
        return html
    frame = json.loads(pose.read_text(encoding="utf-8-sig"))
    w, h = frame["width"], frame["height"]
    lines = m["segments"]
    pts = [s[k] for s in lines for k in ("a", "b")]
    def bounds(axis, size):
        values = [p[axis] for p in pts]
        return max(0, min(values)-18), min(size, max(values)+18)
    x, right = bounds("x", w)
    y, bottom = bounds("y", h)
    path = " ".join(f'M{s["a"]["x"]} {s["a"]["y"]}L{s["b"]["x"]} {s["b"]["y"]}' for s in lines)
    return html + f"""<label><input type="checkbox" checked> 显示测量中心线
    <svg viewBox="{x} {y} {right-x} {bottom-y}" role="img" aria-label="裂缝局部与测量中心线">
    <image href="{link}" width="{w}" height="{h}"/>
    <path d="{path}" fill="none" stroke="#49ffe0" stroke-width="1" stroke-linecap="round"/>
    </svg></label>"""


def render(root):
    groups = defaultdict(list)
    seen = set()
    for path in sorted(root.glob("*/archive.json")):
        if path.parent.name.endswith(".pending"):
            continue
        for row in json.loads(path.read_text(encoding="utf-8-sig"))["rows"]:
            uid = row["observation"]
            key = row["experiment"], uid
            if key in seen:
                continue
            seen.add(key)
            decision = path.parent / ("review-" + uid + ".txt")
            if decision.is_file():
                row["archive"] = decision.read_text(encoding="utf-8-sig")
                row["decision"] = "manual"
            groups[(key[0], row["archive"] or "待复核-"+uid)].append((row, path.parent))
    if not groups:
        raise SystemExit("尚无 C06 自动停车档案。请先在 Unity 完成巡检。")
    out = ["""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>隧道巡检 · 历史档案</title><style>
body{background:#0e1920;color:#ecf3f5;font:16px/1.6 'Microsoft YaHei',sans-serif;margin:0}
main{max-width:1280px;margin:auto;padding:3vw}h1,h2{margin:6px 0}h2{font-size:20px}
small,a{color:#85e3ca}section{border-top:1px solid #36525e;padding:22px 0}
div{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,440px),1fr));gap:18px;margin-top:16px}
article{background:#1b2b34;padding:16px;border-radius:10px}img{width:100%;display:block;margin:12px 0}
p{color:#c1d1d8;margin:6px 0}code{overflow-wrap:anywhere}a{text-decoration:none}
svg{display:block;width:100%;height:300px;background:#101b22;margin:8px 0;overflow:hidden}
input:not(:checked)~svg path{display:none}label{cursor:pointer}strong{font-size:20px;color:#85e3ca}
</style><main><small>YUETU SPS　/　C06 · C07</small><h1>隧道病害历史档案</h1>
<a href="裂缝可见长度.csv">下载测量表 ↓</a><p>单帧估算仅覆盖可辨部分。视角、遮挡和裁切变化会影响长度，不能用两次测量的差值直接推断生长量。</p>
<p>按实验和档案分组。点击图片查看采集原图。墙面交点随检测框变化，坐标差不能直接当作裂缝增长量。</p>"""]
    table = [["experiment","archive","observation","day","photo","status","visible_length_mm","reason"]]
    for (experiment, archive), records in reversed(list(groups.items())):
        out.append(f'<section><small>实验 {escape(experiment)}</small><h2>档案 <code>{escape(archive)}</code></h2><div>')
        for r, folder in sorted(records, key=lambda item: item[0]["day"]):
            photo = folder / Path(r["photo"]).name
            link = escape(photo.relative_to(root).as_posix())
            side = {"right":"右墙","left":"左墙","crown":"顶部"}.get(r["wall"], "位置待核")
            name = {"new":"新建","matched":"沿用","review":"待复核","manual":"人工确认"}[r["decision"]]
            xyz = "　".join(f'{axis.upper()} {r["point"][axis]:.3f}' for axis in "xyz")
            camera = ["前","左","右"][r["channel"]]
            out.append(f'<article><b>第 {r["day"]} 天　{side} · {escape(r["label"])}　{name}</b>')
            if photo.is_file():
                out.append(f'<a href="{link}"><img src="{link}" alt="第 {r["day"]} 天原图"></a>')
            else:
                out.append("<p>原图缺失</p>")
            out.append(measurement(r, folder, link))
            if r["label"] == "crack":
                m = r.get("length") or {}
                mm = m.get("millimetres", -1)
                table.append([experiment, archive, r["observation"], r["day"], photo.relative_to(root).as_posix(),
                              m.get("status","unavailable"), round(mm, 1) if mm > 0 else "",
                              m.get("reason") or "旧档案未测量"])
            out.append(f'<p>墙面交点（米）　{xyz}</p><p>采集里程 {r["vehicleMetres"]:.2f} m　{camera}镜头　置信度 {r["confidence"]:.3f}</p>')
            out.append(f'<small>观测 {escape(r["observation"])}</small><br><a href="{escape(folder.name)}/stop.json">查看停车记录 ↗</a></article>')
        out.append("</div></section>")
    with (root / "裂缝可见长度.csv").open("w", encoding="utf-8-sig", newline="") as dest:
        csv.writer(dest).writerows(table)
    page = root / "历史档案.html"
    page.write_text("".join(out)+"</main></html>",encoding="utf-8")
    return page


if __name__ == "__main__":
    if len(sys.argv)>1:
        render(Path(sys.argv[1]))
    else:
        webbrowser.open(render(Path(__file__).resolve().parents[1]/"LocalData"/"检测记录").as_uri())
