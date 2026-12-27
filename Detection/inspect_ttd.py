"""Local, read-only photo assessment with the real TTD model (no Unity heuristics)."""
import argparse
import base64
from html import escape
import json
from datetime import datetime
from pathlib import Path
import mimetypes
import webbrowser

from ttd_model import HERE, NAMES, load, forward, regions
from ttd_texture import features,forest,texture_scores
import numpy as np
import cv2


def starts(size):
    return sorted(set(list(range(0,max(1,size-512),384))+[max(0,size-512)]))


def inspect(path, model, rules):
    gray=cv2.imdecode(np.fromfile(path,np.uint8),cv2.IMREAD_GRAYSCALE)
    if gray is None:
        raise ValueError(f"无法读取图像 {path}")
    h,w=gray.shape
    if max(h,w)>8192 or h*w>24000000:
        raise ValueError("图像过大，请先将照片分块")
    # Single-tile prediction is identical to the held-out evaluation. Merge overlapping
    # high-resolution tiles before filtering connected components.
    ph,pw=max(512,h),max(512,w)
    padded=cv2.copyMakeBorder(gray,0,ph-h,0,pw-w,cv2.BORDER_REFLECT)
    p=np.zeros((2,ph,pw),np.float32)
    weights=np.zeros((ph,pw),np.float32)
    for y in starts(ph):
        for x in starts(pw):
            tile=cv2.resize(padded[y:y+512,x:x+512],(256,256),interpolation=cv2.INTER_AREA)
            feat=features(tile)[None]
            if hasattr(model,"tile"):
                for k,v in enumerate(model.tile(tile,feat)):
                    p[k,y:y+512,x:x+512]+=cv2.resize(v,(512,512),interpolation=cv2.INTER_NEAREST)
                weights[y:y+512,x:x+512]+=1
                continue
            prob,tag=forward(model,tile[None])
            for k,key in enumerate(NAMES):
                if rules[key]["texture_min"] and texture_scores(forest(key),feat)[0]<rules[key]["texture_min"]:
                    continue
                v=prob[0,k]*tag[0,k]**rules[key]["tag_power"]
                p[k,y:y+512,x:x+512]+=cv2.resize(v,(512,512),interpolation=cv2.INTER_NEAREST)
            weights[y:y+512,x:x+512]+=1
    boxes=[]
    for k,key in enumerate(NAMES):
        rule=dict(rules[key],area=4*rules[key]["area"])
        for x,y,bw,bh,a,score,_ in regions(p[k,:h,:w]/weights[:h,:w],rule):
            boxes.append(dict(label=key,x=x,y=y,width=bw,height=bh,area_px=a,score=round(score,5)))
    return dict(file=path.name,width=w,height=h,boxes=boxes)


def card(path,result):
    encoded=base64.b64encode(path.read_bytes()).decode()
    mime=mimetypes.guess_type(path.name)[0] or "image/png"
    w,h=result["width"],result["height"]
    count=[sum(b["label"]==k for b in result["boxes"]) for k in NAMES]
    elements=[]
    for b in result["boxes"]:
        color="#ffb733" if b["label"]=="crack" else "#14e4ff"
        elements.append(f'<rect x="{b["x"]}" y="{b["y"]}" width="{b["width"]}" height="{b["height"]}" stroke="{color}" stroke-width="2" vector-effect="non-scaling-stroke" fill="none"><title>{b["score"]:.3f}</title></rect>')
    return f"""<article><h3>{escape(path.name)}</h3><label><input type="checkbox" checked> 显示候选框　
    <b style="color:#ffb733">裂缝 {count[0]}</b>　<b style="color:#14e4ff">疑似渗水 {count[1]}</b>
    <svg viewBox="0 0 {w} {h}"><image width="{w}" height="{h}" href="data:{mime};base64,{encoded}"/>
    {''.join(elements)}</svg></label></article>"""


def run(paths,open_page=False,legacy=False,strict=False):
    out=HERE.parent/"LocalData"/"实拍检测"/datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    if legacy:
        model,rules=load("best")
        profile=json.loads((HERE/"ttd_best.json").read_text())
    else:
        from ttd_v2 import PhotoV2
        model=PhotoV2(strict)
        rules,profile=model.rules,model.profile
    results=[]
    cards=[]
    for path in paths:
        result=inspect(path,model,rules)
        results.append(result)
        cards.append(card(path,result))
    out.mkdir(parents=True)
    data=dict(version="v1" if legacy else "v2-strict" if strict else "v2",profile=profile,images=results)
    (out/"predictions.json").write_text(json.dumps(data,indent=2,ensure_ascii=False),encoding="utf8")
    page=out/"实拍复核.html"
    page.write_text("""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>实拍病害复核</title>
    <style>body{font:16px/1.7 'Microsoft YaHei',sans-serif;margin:auto;max-width:1200px;padding:3vw;background:#10202a;color:white}
    article{padding:16px;background:#1c313b;overflow-wrap:anywhere}svg{display:block;width:100%;margin-top:10px}
    input:not(:checked)~svg rect{display:none}main{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,450px),1fr));gap:15px}a{color:#6be3d0}</style>
    <h1>隧道实拍病害复核 · """+data["version"].upper()+"""</h1><p>TTD 实拍模型 · 仅供人工复核。数字为候选区域数，同一条裂缝可能分成多段。未检出不能排除病害。分数不是安全等级或测量值。</p>
    <a href="predictions.json">查看像素坐标和模型配置</a><main>"""+"".join(cards)+"</main></html>",encoding="utf8")
    print(page)
    if open_page:
        webbrowser.open(page.as_uri())
    return page


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("files",type=Path,nargs="+")
    parser.add_argument("--open",action="store_true")
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument("--legacy",action="store_true")
    mode.add_argument("--strict",action="store_true")
    args=parser.parse_args()
    run(args.files,args.open,args.legacy,args.strict)
