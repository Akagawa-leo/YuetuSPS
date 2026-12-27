"""Rebuild a local, reviewable V1/V2 comparison from the saved rows."""
import json
import numpy as np
from check_stage1 import rows
from check_ttd30 import audit
from ttd_report import out,read,table,labels,panels
from ttd_v2 import PhotoV2,digest,HERE


def paired():
    before=rows(out/"best_test.csv")
    after=rows(out/"v2_test.csv")
    split={r["file"]:r["frame"] for r in rows(out/"split.csv") if r["split"]=="test"}
    groups=sorted(set(split.values()))
    assert len(groups)==59 and len(split)==511
    indexes=np.random.default_rng(2601).integers(len(groups),size=(3000,len(groups)))
    results={}
    for label in labels:
        totals=[]
        for data in (before,after):
            by_file={r["file"]:r for r in data if r["class"]==label}
            assert set(by_file)==set(split)
            counts=np.zeros((len(groups),3),int)
            for fn,r in by_file.items():
                counts[groups.index(split[fn])]+=[int(r[k]) for k in ("tp","fp","fn")]
            tp,fp,fn=counts[indexes].sum(1).T
            totals.append(2*tp/np.maximum(1,2*tp+fp+fn))
        dif=totals[1]-totals[0]
        results[label]=np.percentile(dif,[2.5,97.5]).tolist()
    (out/"v2_paired.json").write_text(json.dumps(results,indent=2))
    return results


def build():
    model=PhotoV2()
    old,new=read("best_test.json"),read("v2_test.json")
    assert new["profile_sha256"]==digest(HERE/"ttd_v2.json")
    data=rows(out/"v2_test.csv")
    intervals=paired()
    html="""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>隧道巡检 · V2 验证</title><style>
    body{font:16px/1.7 'Microsoft YaHei',sans-serif;background:#edf3f4;color:#153541;max-width:1150px;margin:auto;padding:3vw}
    header{background:#123846;color:#fff;padding:24px;border-radius:12px}h1,h2{margin:12px 0}a{color:#006960}
    div{overflow:auto}table{width:100%;background:white;white-space:nowrap;border-collapse:collapse}
    th,td{padding:10px;border-bottom:1px solid #e1e8ea;text-align:center}th{background:#d7e6eb}
    section{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,310px),1fr));gap:15px}
    article{background:white;padding:12px}label{cursor:pointer;display:block}svg{width:100%;display:block;margin:8px 0}
    input:not(:checked)~svg g{display:none}small{color:#54696e;overflow-wrap:anywhere}summary{cursor:pointer;font-weight:bold}
    </style><header>YUETU SPS　/　个人副本　/　V2<h1>裂缝与渗水识别复核</h1>
    真实照片和虚拟巡检分别评估。实拍结果只供人工复核。</header>
    <h2>实拍照片 · 相同的 511 张留出图块</h2>
    <p>按原始相机帧分组。使用相同测试集比较两版，未增加新隧道。命中只表示图块类别正确，像素 Dice 衡量分割重叠。分数越高越好。</p>"""
    html+="<h3>新版 V2</h3><div>"+table(new)+"</div><h3>首版 V1</h3><div>"+table(old)+"</div>"
    strict=read("strict_test.json")
    assert strict["profile_sha256"]==digest(HERE/"ttd_strict.json")
    html+="<h3>V2 低误报模式 · 补充评估</h3><div>"+table(strict)+"</div>"
    html+='<p>观察到 V2 的实拍误报增加后，在验证集上另选了更严格的裂缝阈值。下表以外的版本变化说明均对比常规 V2 与首版。补充模式复用了同一测试集，仍需新数据验证。<a href="strict_test.csv">查看逐图明细</a></p>'
    for k,title in labels.items():
        a,b=old[k],new[k]
        delta=lambda metric:b["all"][metric]-a["all"][metric]
        lo,hi=intervals[k]
        html+=f"""<p><b>{title}</b>　误报变化 {delta('fp'):+d}，漏检变化 {delta('fn'):+d}。预测和标注至少有一个像素重合的图块从 {a['positive_tiles_with_overlap']} 变为 {b['positive_tiles_with_overlap']}，IoU ≥ 0.25 的从 {a['positive_tiles_iou_25']} 变为 {b['positive_tiles_iou_25']}。F1 差值 {delta('F1'):+.3f}，重采样区间 [{lo:+.3f}, {hi:+.3f}]。</p>"""
    html+="""<p>以 59 个原帧组为单位，对两版结果配对重采样 3000 次，给出 95% 百分位区间。区间跨零时提升仍不确定。渗水仅 27 张阳性，来自 11 个原帧组，TA 没有渗水阳性。</p>
    <a href="v2_test.csv">逐图结果</a>　<a href="v2_test.json">分隧道统计</a>　<a href="../../Detection/ttd_v2.json">验证集选型和阈值</a>　<a href="实拍标定报告.html">首版报告</a>
    <h2>实拍复核样例</h2><p>绿色为标注轮廓，黄色为候选框。按标注和预测总面积取各组中间样例。取消勾选可查看原始图块。</p><section>"""
    html+="".join(panels(k,model,model.rules,data) for k in labels)+"</section>"
    html+="<h2>虚拟侧视相机 · 135 个留出视窗</h2><p>模拟模型使用原图和水平镜像预测均值，同场景共享素材。虚拟视窗的误报可能在墙面复核时被排除。</p><div>"+table(read("sim_v2_test.json"))+"</div>"
    path=audit()
    base="../"+path.relative_to(out.parent).as_posix()
    days=rows(path/"daily.csv")
    photos=sum(int(r["photos"]) for r in days)
    html+=f"""<h2>Unity · 30 个模拟日</h2><p>第 1 天未出车。第 2 至 30 天完成 29 次往返，普通裂缝由 YOLO 触发，动态裂缝和渗水由侧视迁移模型触发。使用固定路线，不代表实拍模型在隧道现场的效果。</p>
    <a href="{base}/daily.csv">每日核验</a>　<a href="{base}/sources.csv">逐次触发来源</a>　<a href="{base}/evaluation.csv">匹配明细</a>
    <details open><summary>查看每日停车与照片（共 {photos} 张）</summary><div><table><tr><th>日期</th><th>状态</th><th>命中 / 预期</th><th>误停</th><th>漏停</th><th>停车</th><th>照片</th></tr>"""
    for r in days:
        status="已完成" if r["status"]=="executed" else "未出车"
        html+=f"""<tr><td>{r['day']}</td><td>{status}</td><td>{r['hits'] or '—'} / {r['expected'] or '—'}</td><td>{r['false_positive'] or '—'}</td><td>{r['false_negative'] or '—'}</td><td>{r['stops']}</td><td>{r['photos']}</td></tr>"""
    html+="</table></div></details><p>实拍图像来自 Sjölander、Belloni、Fekadu、Nascetti（2025），TACK Tunnel Data，CC BY-NC 4.0。图上另加人工标注和推理图层。</p></html>"
    (out/"V2模型与30天巡检.html").write_text(html,encoding="utf8")


if __name__=="__main__":
    build()
