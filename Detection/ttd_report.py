"""Review the actual detector output against hand masks; no writes to the dataset."""
import csv
import json
from pathlib import Path
from html import escape
import base64
import cv2
import numpy as np
from inspect_ttd import inspect
from ttd_model import HERE,load

out=HERE.parent/"LocalData"/"TTD"
source=HERE.parents[2]/"datasets"/"TACK_Tunnel_Data"
labels={"crack":"裂缝","seepage":"疑似渗水"}
def read(name):
    return json.loads((out/name).read_text(encoding="utf8"))


def panels(name,model,rules,data):
    title=labels[name]
    result=[]
    cases=[r for r in data if r["class"]==name]
    for key,kind in (("tp","命中（有重叠）"),("fp","误报"),("fn","漏检")):
        options=[r for r in cases if r[key]=="1" and (key!="tp" or int(r["intersection"])>0)]
        if not options:
            continue
        # Show a median-size example, not the highest confidence image.
        row=sorted(options,key=lambda r:int(r["target_px"])+int(r["predicted_px"]))[len(options)//2]
        fn=row["file"]
        a,b=Path(fn).stem.rsplit("_",1)
        mask=cv2.imdecode(np.fromfile(source/"3_mask"/f"{a}_fuse_{b}_1band.png",np.uint8),-1)
        contours,_=cv2.findContours((mask==(40 if name=="crack" else 160)).astype(np.uint8),cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)
        path=source/"3_img"/fn
        pred=[b for b in inspect(path,model,rules)["boxes"] if b["label"]==name]
        assert bool(pred)==(key!="fn"),fn
        assert sum(p["area_px"] for p in pred)==4*int(row["predicted_px"]),fn
        truth=" ".join("M"+" ".join(f"{x},{y}" for x,y in c[:,0,:])+"Z" for c in contours)
        boxes="".join(f'<rect x="{p["x"]}" y="{p["y"]}" width="{p["width"]}" height="{p["height"]}" fill="none" stroke="#ffd066" stroke-width="2"/>' for p in pred)
        img=base64.b64encode(path.read_bytes()).decode()
        result.append(f"""<article><b>{title} · {kind}</b><label><input type="checkbox" checked> 显示对照
          <svg viewBox="0 0 512 512"><image width="512" height="512" href="data:image/png;base64,{img}"/>
          <g><path d="{truth}" fill="#29f0c5" fill-opacity=".28" stroke="#29f0c5" stroke-width="1"/>{boxes}</g></svg>
          </label><small>{escape(fn)}</small></article>""")
    return "".join(result)


def table(stats,sim=False):
    html="<table><tr><th>类别</th><th>命中</th><th>误报</th><th>漏检</th><th>精确率</th><th>召回率</th><th>F1</th><th>像素 Dice</th></tr>"
    for k,label in labels.items():
        s=stats[k]["all"]
        html+=f'<tr><td>{label}</td><td>{s["tp"]}</td><td>{s["fp"]}</td><td>{s["fn"]}</td><td>{s["precision"]:.1%}</td><td>{s["recall"]:.1%}</td><td>{s["F1"]:.3f}</td><td>{s["dice"]:.3f}</td></tr>'
    return html+"</table>"


def patrol():
    root=out.parent/"验证记录"/"TTD巡检"
    daily=max(root.glob("Inspection/exp-*/daily.csv"),key=lambda f:f.stat().st_mtime_ns,default=None)
    if not daily:
        return ""
    experiment=daily.parent.name[4:]
    cards=[]
    for archive in sorted(root.glob("*/archive.json")):
        for row in json.loads(archive.read_text(encoding="utf-8-sig"))["rows"]:
            if row["experiment"]!=experiment or row["method"]!="ttd-sim":
                continue
            folder=root/row["stop"]
            stop=json.loads((folder/"stop.json").read_text(encoding="utf-8-sig"))
            box=next(o["box"] for o in stop["observations"] if o["id"]==row["observation"])
            x,y,w,h=(box[k] for k in ("x","y","w","h"))
            photo=(folder/row["photo"]).read_bytes()
            height,width=cv2.imdecode(np.frombuffer(photo,np.uint8),0).shape
            img=base64.b64encode(photo).decode()
            cards.append(f"""<article>第 {row['day']} 天 · {labels[row['label']]} · {row['point']['z']:.2f} m
            <svg viewBox="{x+w/2-100} {y+h/2-100} 200 200" overflow="hidden">
            <image width="{width}" height="{height}" href="data:image/png;base64,{img}"/>
            <rect x="{x}" y="{y}" width="{w}" height="{h}" fill="none" stroke="#ffcd36"/></svg>
            <small>触发帧 {row['frame']} · ttd-sim · 得分 {box['score']:.3f}</small></article>""")
    return ('<h2>模拟巡检第 2、3 天 · 迁移模型触发画面</h2><p>黄色框为停车时记录的候选区域，局部放大。演示路线与独立测试分开统计。</p>'
            +'<section>'+''.join(cards)+'</section><a href="../'+daily.relative_to(out.parent).as_posix()+'">每日停车核验</a>')


def build():
    model,rules=load("best")
    with (out/"best_test.csv").open(encoding="utf-8-sig") as f:
        data=list(csv.DictReader(f))
    stats=read("best_test.json")
    raw=read("yolo_test.json")["0.55"]
    html="""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>实拍病害标定 · 留出测试</title><style>
    body{font:16px/1.7 'Microsoft YaHei',sans-serif;background:#eff4f5;color:#153541;max-width:1160px;margin:auto;padding:3vw}
    header{background:#123846;color:#fff;padding:24px;border-radius:12px}h1,h2{margin:8px 0}a{color:#006960}
    div{overflow:auto}table{width:100%;background:#fff;white-space:nowrap;border-collapse:collapse}
    th,td{padding:10px;border-bottom:1px solid #e1e8ea;text-align:center}th{background:#d7e6eb}
    section{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,310px),1fr));gap:15px}
    article{background:white;padding:12px}label{cursor:pointer}svg{width:100%;display:block;margin:8px 0}
    input:not(:checked)~svg g{display:none}small{color:#54696e;overflow-wrap:anywhere}label{display:block;width:100%}
    </style><header>YUETU SPS　/　个人副本　/　实拍评估<h1>裂缝与渗水 · 模型标定</h1>
    3 座隧道　·　396 个原帧组　·　3,774 张图块　·　保留 511 张图块作测试</header>
    <h2>实拍留出测试</h2><p>每类单独统计图块是否存在目标。命中不保证框的位置正确，像素 Dice 衡量分割重合度。测试图块来自 59 个原帧组，并非独立的 511 处病害。</p>"""
    html+="<div>"+table(stats)+"</div>"
    html+=f"""<p>有像素重叠的阳性图块为裂缝 {stats['crack']['positive_tiles_with_overlap']}/104、渗水 {stats['seepage']['positive_tiles_with_overlap']}/27。渗水阳性仅来自 11 个原帧组，TA 测试集中没有渗水阳性。</p>
    <p>原 YOLO 仅支持裂缝，按 0.55 图块最高分门槛命中 {raw['tp']}，误报 {raw['fp']}，漏检 {raw['fn']}。此对比未套用 Unity 墙面筛选。</p>
    <a href="best_test.csv">逐图预测与混淆计数</a>　<a href="best_test.json">分隧道指标</a>　<a href="split.csv">分组清单</a>　<a href="yolo_test.csv">原模型结果</a>
    <h2>原图对照</h2><p>绿色为人工标注轮廓，黄色为模型候选框。每组按目标与预测面积之和取中间样例，取消勾选可看原图。</p><section>"""
    html+="".join(panels(k,model,rules,data) for k in labels)+"</section>"
    if (out/"sim_test.json").exists():
        html+="<h2>Unity 迁移模型 · 独立统计</h2><p>留出 135 个模拟视窗。模拟标签来自同一镜头开关病害前后的像素差，不代表实拍精度或真实演化速度。</p><div>"+table(read("sim_test.json"))+'</div><a href="sim_test.csv">虚拟样本明细</a>'
    html+=patrol()
    html+="""<p>数据来源为 Sjölander、Belloni、Fekadu、Nascetti（2025），TACK Tunnel Data，CC BY-NC 4.0。此处在原图上另加标注与预测图层。本地分组划分，不与论文官方榜单直接比较。只作辅助复核。</p></html>"""
    (out/"实拍标定报告.html").write_text(html,encoding="utf8")


if __name__=="__main__":
    build()
