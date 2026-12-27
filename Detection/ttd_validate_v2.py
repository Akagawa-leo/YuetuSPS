"""Calibrate exclusively on validation frames. Evaluate a frozen profile separately."""
import csv
import sys
import json
import numpy as np
from ttd_calibrate import root,score,metrics
from ttd_model import HERE,NAMES,session
from ttd_v2 import views,combine,inputs,digest,fuse,PhotoV2
from ttd_texture import forest,texture_scores

profile=HERE/"ttd_v2.json"


def data(part):
    archive=np.load(root/"data.npz")
    use=archive["split"]==part
    with (root/"split.csv").open(encoding="utf8") as f:
        rows=list(csv.DictReader(f))
    assert [r["split"] for r in rows]==list(archive["split"])
    return archive["x"][use],archive["y"][use],np.load(root/"features.npy")[use],[r["file"] for r in rows if r["split"]==part]


def validation(name,x):
    # Invalidate cached validation predictions after any weights or code changes.
    key=[digest(f) for f in (HERE/f"ttd_{name}.onnx",HERE/"ttd_v2.py",HERE/"ttd_model.py",root/"data.npz")]
    path=root/f"{name}_views.npz"
    if path.exists():
        with np.load(path) as z:
            if list(z["key"])==key:
                return z["p"],z["t"]
    model=session(name)
    p,t=map(np.stack,zip(*(views(model,tile) for tile in x)))
    np.savez(path,p=p,t=t,key=key)
    print("cached",name,len(x),flush=True)
    return p,t


if __name__=="__main__" and sys.argv[1]=="cache":
    validation(sys.argv[2],data("val")[0])


def search(old,new,y,votes,baseline):
    areas=np.array([4,12,24,48,96,192,384,768,1536,3072,6144,12288])
    best=-1
    candidates=[]
    for weight in (1.,.5,0.):
        p,t=combine(old,new,weight)
        local=-1
        for tag,texture in ((0.,0.),(.5,0.),(1.,0.),(0.,.5),(.5,.5)):
            v=fuse(p,t,votes,dict(tag_power=tag,texture_power=texture,texture_min=0))
            for threshold in (.04,.08,.15,.25,.35,.45,.55,.65,.75,.85,.95):
                rule=dict(weight=weight,tag_power=tag,texture_power=texture,threshold=threshold,area=4)
                _,detail=score(v,y,rule,areas,True)
                for cut in (0.,.05,.1,.13,.16,.2,.25,.3):
                    passed=votes>=cut
                    subtotal=detail[passed].sum(0)
                    dropped=detail[~passed].sum(0)
                    subtotal[:,2]+=dropped[:,0]+dropped[:,2]
                    subtotal[:,3]+=dropped[:,1]+dropped[:,3]
                    subtotal[:,6]+=dropped[:,6]
                    for area,count in zip(areas,subtotal):
                        s=metrics(count)
                        # Balance tile detection and localization. Discourage sacrificing either error type.
                        extra=sum(max(0,s[k]-baseline[k]) for k in ("fp","fn"))
                        value=.65*s["F1"]+.35*s["dice"]-.25*extra/max(1,s["tp"]+s["fn"])
                        if value>local:
                            local=value
                            choice=dict(rule,area=int(area),texture_min=cut),s
        candidates.append(dict(rule=choice[0],metrics=choice[1],objective=local))
        print(candidates[-1],flush=True)
        if local>best:
            best=local
            result=choice
    return result,candidates


def calibrate():
    x,y,features,_=data("val")
    old=validation("best",x)
    new=validation("residual",x)
    baseline=json.loads((HERE/"ttd_best.json").read_text())["val"]
    config=dict(inputs=inputs(),rules={},val={},candidates={})
    for i,name in enumerate(NAMES):
        votes=texture_scores(forest(name),features)
        channel=lambda pair:(pair[0][:,i],pair[1][:,i])
        (r,s),choices=search(channel(old),channel(new),(y&(1<<i))>0,votes,baseline[name])
        config["rules"][name]=r
        config["val"][name]=s
        config["candidates"][name]=choices
    profile.write_text(json.dumps(config,indent=2),encoding="utf8")


def evaluate(strict=False):
    model=PhotoV2(strict)
    path=HERE/"ttd_strict.json" if strict else profile
    stem="strict" if strict else "v2"
    key=digest(path)
    x,y,features,files=data("test")
    preds=np.stack([list(model.tile(a,b[None])) for a,b in zip(x,features)])
    stats={"profile_sha256":key}
    with (root/f"{stem}_test.csv").open("w",encoding="utf-8-sig",newline="") as f:
        writer=csv.writer(f)
        writer.writerow(["file","class","tp","fp","fn","tn","intersection","predicted_px","target_px"])
        for i,name in enumerate(NAMES):
            r=model.rules[name]
            totals,detail=score(preds[:,i],(y&(1<<i))>0,r,np.array([r["area"]]))
            info=stats[name]=dict(all=totals[0],positive_tiles_with_overlap=int((detail[:,4]>0).sum()),
                positive_tiles_iou_25=int((detail[:,4]>=.25*np.maximum(1,detail[:,5]+detail[:,6]-detail[:,4])).sum()))
            for tunnel in ("TA","TB","TC"):
                info[tunnel]=metrics(detail[[s.startswith(tunnel) for s in files]].sum(0))
            for file,row in zip(files,detail):
                writer.writerow([file,name,*row])
            print(name,info["all"])
    assert digest(path)==key
    (root/f"{stem}_test.json").write_text(json.dumps(stats,indent=2),encoding="utf8")


if __name__=="__main__":
    if sys.argv[1]=="calibrate":
        calibrate()
    elif sys.argv[1]=="test":
        evaluate("--strict" in sys.argv)
