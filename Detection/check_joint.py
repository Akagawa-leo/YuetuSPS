"""Independently verify per-camera Unity batches and the persisted stop lifecycle."""
from pathlib import Path
import csv
import json
import statistics
import sys
from collections import Counter
from check_stage1 import ROOT, audit_run, rows, read

folder=ROOT/"JointV2"
log=ROOT/"JointV2.log"
cameras=("Front","Left","Right")


def check_feeds(result,previous=None):
    assert len(result["feeds"])==3
    for i,(cam,feed) in enumerate(zip(cameras,result["feeds"])):
        assert (feed["channel"],feed["camera"],feed["sample"],feed["tiles"])==(
            i,cam,f"{cam}-{result['frame']}",1)
        for b in feed["boxes"]:
            assert 0<=b["score"]<=1
            if b["method"]=="v2-strict":
                if b["gate"]=="wall":
                    assert previous and previous["frame"]+1==result["frame"] and i in (1,2)
                    assert b["label"]=="crack" and any(
                        a["method"]==b["method"] and a["label"]==b["label"] and
                        a["wall"]==b["wall"] and a["gate"] in ("weak","wall") and
                        max(a["score"],b["score"])>=.5 and
                        abs(a["point"]["z"]-b["point"]["z"])<.15
                        for a in previous["feeds"][i]["boxes"])
                assert 224<=b["x"]<b["x"]+b["w"]<=736
                assert 14<=b["y"]<b["y"]+b["h"]<=526


def main():
    source=Path(sys.argv[1]) if len(sys.argv)>1 else log
    if len(sys.argv)==1 and not source.is_file():
        source=ROOT.parents[2]/"验证记录"/"JointV2.log"
    lines=source.read_text(encoding="utf8",errors="replace").splitlines()
    reports=audit_run(folder,3)
    assert any(l.startswith("UNIFIED_ABC_OK") and reports.name in l for l in lines)
    days=rows(reports/"daily.csv")
    assert [r["status"] for r in days]==["not_run","executed","executed"]
    assert [int(r["stops"]) for r in days]==[0,2,3]
    assert [int(r["photos"]) for r in days]==[0,14,21]
    assert all(int(r["false_positive"])==int(r["false_negative"])==0 for r in days[1:])
    frames=[json.loads(l.split(" ",1)[1]) for l in lines if l.startswith("JOINT_FRAME ")]
    assert len(frames)==388 and [f["frame"] for f in frames]==list(range(1,389))
    details=[]
    for f in frames:
        check_feeds(f)
        for feed in f["feeds"]:
            details.append(dict(frame=f["frame"],camera=feed["camera"],sample=feed["sample"],
              tiles=feed["tiles"],batch_ms=round(f["ms"],2),boxes=json.dumps(feed["boxes"],separators=(",",":"))))
    assert len({r["sample"] for r in details})==1164
    with (reports/"feeds.csv").open("w",encoding="utf-8-sig",newline="") as file:
        writer=csv.DictWriter(file,fieldnames=list(details[0]))
        writer.writeheader()
        writer.writerows(details)
    ev=rows(reports/"evaluation.csv")
    targets={e["observation"]:e["target"] for e in ev if e["result"]=="hit"}
    assert Counter(targets.values())=={"C001":2,"CL-001":2,"W001":1}
    obs={o["id"]:o for o in rows(reports/"observations.csv")}
    assert set(targets)==set(obs)
    cards=[]
    groups={}
    for day in days[1:]:
        for sid in read(folder/"tasks"/(day["task"]+".json"))["stops"]:
            stop=folder/sid
            state=read(stop/"stop.json")
            assert state["automatic"] and state["triggerFrame"]<state["stationaryFrame"]
            for kind,k in (("trigger","triggerFrame"),("stopped","stationaryFrame")):
                sample=read(stop/(kind+".json"))
                assert sample["frame"]==state[k] and sample["result"]==frames[state[k]-1]
                assert "V2 strict" in sample["model"]
                check_feeds(sample["result"])
            item,=read(stop/"archive.json")["rows"]
            oid=item["observation"]
            target=targets[oid]
            o=obs[oid]
            assert item["confirmed"] and item["method"]==("yolo" if target=="C001" else "ttd-sim")
            assert abs(float(o["z_m"])-{"C001":16,"CL-001":22,"W001":30}[target])<1.5
            assert groups.setdefault(target,o["archive"])==o["archive"]
            assert o["task"]==day["task"] and o["source"]=="Inference"
            if target!="W001":
                assert float(o["length_mm"])>0
            cards.append(dict(day=item["day"],target=target,source=item["method"],metres=o["z_m"],
                      stop=sid,frame=state["triggerFrame"],stationary=state["stationaryFrame"]))
    assert len(set(groups.values()))==3
    times=[f["ms"] for f in frames]
    candidates=Counter((feed["camera"],b["label"],b["gate"]) for f in frames for feed in f["feeds"]
                       for b in feed["boxes"] if b["method"]=="v2-strict")
    points=[dict(frame=f["frame"],camera=feed["camera"],label=b["label"],gate=b["gate"],
                 z_m=round(b["point"]["z"],3),score=round(b["score"],4))
            for f in frames for feed in f["feeds"] for b in feed["boxes"] if b["method"]=="v2-strict"]
    summary=dict(experiment=reports.name,batches=len(frames),tiles=len(details),
                 median_ms=round(statistics.median(times),1),p95_ms=round(sorted(times)[int(.95*len(times))],1),
                 v2_candidates={" ".join(k):v for k,v in candidates.items()},stops=cards)
    print(summary)
    summary["v2_points"]=points
    (reports/"joint.json").write_text(json.dumps(summary,indent=2),encoding="utf8")
    html="""<!doctype html><html lang=zh-CN><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
    <title>联合感知巡检 · 三天验收</title><style>
    body{font:16px/1.6 'Microsoft YaHei',sans-serif;background:#edf4f3;color:#143b40;margin:auto;padding:3vw;max-width:1150px}
    header{background:#143b40;color:white;padding:24px}article{padding:18px;background:white;margin:18px 0}
    section{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,300px),1fr));gap:12px}
    img{width:100%;display:block}a{color:#066963}h1,h2{margin:8px 0}</style>
    <header>YUETU SPS　/　联合感知　/　个人副本<h1>3 个模拟日 · 2 次往返 · 5 次停车</h1>
    首日未出车。第 2 天命中 2/2，第 3 天命中 3/3。无误停、漏停、重复停车。35 张照片均可解码。</header>"""
    html+=f"""<p>388 批同帧三路输入，1,164 个独立样本。单批推理中位数 {summary['median_ms']} ms，P95 为 {summary['p95_ms']} ms。
    V2 低误报模式处理三路中央 512×512 区域，产生 {sum(candidates.values())} 个原始候选，仅可辅助停稳复核。
    普通裂缝由全图 YOLO 触发，动态裂缝和水迹由侧视模拟模型触发。固定路线结果不代表实拍精度。</p>
    <a href="daily.csv">逐日检查</a>　<a href="feeds.csv">三路逐帧</a>　<a href="observations.csv">观测与测量</a>　<a href="joint.json">模型来源</a>"""
    html+='<details><summary>展开 V2 复核候选及墙面坐标</summary><p>同一目标可能在多帧出现，候选数不等于病害数。</p>'
    for p in points:
        html+=f'<div>帧 {p["frame"]} · {p["camera"]} · {p["label"]} · {p["z_m"]} m · 得分 {p["score"]} · {p["gate"]}</div>'
    html+='</details>'
    for c in cards:
        path="../../"+c['stop']+"/"
        html+=f"""<article><h2>第 {c['day']} 天 · {c['target']} · {c['metres']} m</h2>
        {c['source']}　触发帧 {c['frame']} → 停稳帧 {c['stationary']}　<a href="{path}stop.json">停车记录</a><section>"""
        for cam,title in zip(cameras,("前","左","右")):
            html+=f'<div>{title}摄 · 触发<a href="{path}trigger-{cam}.png"><img src="{path}trigger-{cam}.png"></a>停稳<a href="{path}stopped-{cam}.png"><img src="{path}stopped-{cam}.png"></a></div>'
        html+='</section></article>'
    (reports/"三天联合巡检.html").write_text(html+"</html>",encoding="utf8")


if __name__=="__main__":
    main()
