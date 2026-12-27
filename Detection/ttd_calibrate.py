"""Pick thresholds on val, then lock JSON before scoring test. Counts are per input tile."""
from pathlib import Path
import hashlib
import csv
import json
import sys
import numpy as np
import cv2
from ttd_model import HERE, NAMES, session, forward, regions

root=HERE.parent/"LocalData"/"TTD"
cv2.setNumThreads(1)


def infer(model, gray):
    out=[forward(model,gray[i:i+6]) for i in range(0,len(gray),6)]
    return tuple(np.concatenate(v) for v in zip(*out))


def metrics(counts):
    tp,fp,fn,tn,common,estimated,actual=map(int,counts)
    return dict(tp=tp,fp=fp,fn=fn,tn=tn,precision=tp/max(1,tp+fp),recall=tp/max(1,tp+fn),
                F1=2*tp/max(1,2*tp+fp+fn),dice=2*common/max(1,estimated+actual),
                iou=common/max(1,estimated+actual-common))


def score(prob,y,rule,areas,raw=False):
    total=np.zeros((len(areas),7),np.int64)
    detail=[]
    for frame,target in zip(prob,y):
        n=target.sum().item()
        found=np.zeros((len(areas),2),np.int64)
        for x,v,w,h,a,_,mask in regions(frame,rule):
            common=int((mask & target[v:v+h,x:x+w]).sum())
            found[areas<=a]+=(common,a)
        pos=found[:,1]>0
        counts=np.column_stack((pos if n else pos*0,pos*0 if n else pos,
                                ~pos if n else pos*0,pos*0 if n else ~pos,
                                found,np.full(len(areas),n))).astype(np.int64)
        total+=counts
        if raw: detail.append(counts)
        elif len(areas)==1: detail.append(counts[0])
    return [metrics(t) for t in total],np.array(detail)


def tune(p,t,y,sim,votes):
    areas=np.array([1,2,4,8,12,20,40,80,150] if sim else [4,12,24,48,96,192,384,768,1536,3072,6144,12288])
    best=-1
    for power in [0.,.5,1.]:
        fused=p*t[:,None,None]**power
        for threshold in [.03,.06,.1,.15,.2,.3,.4,.5,.6,.7,.8,.9,.95,.98,.995]:
            rule=dict(threshold=threshold,tag_power=power,area=int(areas[0]))
            _,counts=score(fused,y,rule,areas,True)
            for cut in ([0.] if sim else [0.,.025,.05,.08,.1,.13,.16,.2,.25,.3,.35,.4,.5]):
                selected=votes>=cut
                subtotal=counts[selected].sum(0)
                dropped=counts[~selected]
                subtotal[:,2]+=dropped[:,:,0].sum(0)+dropped[:,:,2].sum(0)
                subtotal[:,3]+=dropped[:,:,1].sum(0)+dropped[:,:,3].sum(0)
                subtotal[:,6]+=dropped[:,:,6].sum(0)
                for a,total in zip(areas,subtotal):
                    s=metrics(total)
                    criterion=(s["F1"]+s["dice"])/2
                    if criterion>best:
                        best=criterion
                        result=dict(rule,area=int(a),texture_min=cut),s
    return result


def calibrate(name,validate_only=False):
    sim=name=="sim"
    data=np.load(root/("sim.npz" if sim else "data.npz"))
    x,y,split=[data[k] for k in ("x","y","split")]
    model=session(name)
    def votes(label,part):
        if sim:
            return np.ones(int((split==part).sum()))
        from ttd_texture import texture_scores,forest
        return texture_scores(forest(label),np.load(root/"features.npy")[split==part])
    test_input=np.load(root/(name+"_parity.npz"))
    values=model.run(None,{"gray":test_input["gray"]})
    parity=[float(np.max(np.abs(p-test_input[k]))) for p,k in zip(values,("seg","tags"))]
    # Decisions operate on sigmoid outputs. Track both errors because very negative
    # logits can differ more than their scores after fused CPU ops.
    def sigmoid(v):
        return 1/(1+np.exp(-np.clip(v,-40,40)))
    score_error=[float(np.max(np.abs(sigmoid(p)-sigmoid(test_input[k])))) for p,k in zip(values,("seg","tags"))]
    assert max(score_error)<.0005 and max(parity)<.02,(parity,score_error)
    vp,vt=infer(model,x[split=="val"])
    profile=dict(sha256=hashlib.sha256((HERE/f"ttd_{name}.onnx").read_bytes()).hexdigest(),
                 rules={},val={},parity=parity,score_error=score_error)
    for k,label in enumerate(NAMES):
        rule,result=tune(vp[:,k],vt[:,k],(y[split=="val"]&(1<<k))>0,sim,votes(label,"val"))
        profile["rules"][label]=rule
        profile["val"][label]=result
        print("val",label,rule,result,flush=True)
    if validate_only:
        (root/f"{name}_val.json").write_text(json.dumps(profile,indent=2),encoding="utf8")
        return
    (HERE/f"ttd_{name}.json").write_text(json.dumps(profile,indent=2),encoding="utf8")
    tp,tt=infer(model,x[split=="test"])
    tests={}
    ids=np.where(split=="test")[0]
    if not sim:
        with (root/"split.csv").open(encoding="utf8") as f:
            files=[r["file"] for r in csv.DictReader(f)]
    else:
        files=[f"synthetic_{i}" for i in range(len(x))]
    with (root/f"{name}_test.csv").open("w",encoding="utf-8-sig",newline="") as f:
        writer=csv.writer(f)
        writer.writerow(["file","class","tp","fp","fn","tn","intersection","predicted_px","target_px"])
        for k,label in enumerate(NAMES):
            rule=profile["rules"][label]
            fused=tp[:,k]*tt[:,k,None,None]**rule["tag_power"]
            fused[votes(label,"test")<rule["texture_min"]]=0
            results,detail=score(fused,(y[ids]&(1<<k))>0,rule,np.array([rule["area"]]))
            tests[label]={"all":results[0]}
            tests[label]["positive_tiles_with_overlap"]=int((detail[:,4]>0).sum())
            tests[label]["positive_tiles_iou_25"]=int((detail[:,4]>=.25*np.maximum(1,detail[:,5]+detail[:,6]-detail[:,4])).sum())
            print("test",label,results[0],flush=True)
            for i,counts in zip(ids,detail):
                writer.writerow([files[i],label,*counts])
            if not sim:
                for tunnel in ("TA","TB","TC"):
                    mask=[files[i].startswith(tunnel) for i in ids]
                    tests[label][tunnel]=metrics(detail[mask].sum(0))
    (root/f"{name}_test.json").write_text(json.dumps(tests,indent=2),encoding="utf8")


if __name__=="__main__":
    calibrate(sys.argv[1],"--val-only" in sys.argv)
