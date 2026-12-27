"""Alternative crack operating point selected on validation only. Keep the same weights."""
import json
import numpy as np
from ttd_validate_v2 import data,root,profile,score,metrics,forest,texture_scores,fuse,HERE,digest

cfg=json.loads(profile.read_text())
r=cfg["rules"]["crack"]
assert r["weight"]==1
x,y,features,_=data("val")
with np.load(root/"residual_views.npz") as z:
    assert z["key"][0]==digest(HERE/"ttd_residual.onnx")
    p,t=z["p"][:,0],z["t"][:,0]
vote=texture_scores(forest("crack"),features)
v=fuse(p,t,vote,r)
areas=np.array([12,24,48,96,192,384])
best=-1
for threshold in (.25,.35,.45,.55,.65,.75,.85):
    rule=dict(r,threshold=threshold)
    results,_=score(v,(y&1)>0,rule,areas)
    for area,s in zip(areas,results):
        if s["recall"]<.60 or s["fp"]>cfg["val"]["crack"]["fp"]*.6:
            continue
        f05=5*s["tp"]/(5*s["tp"]+4*s["fp"]+s["fn"])
        criterion=.8*f05+.2*s["dice"]
        if criterion>best:
            best=criterion
            choice=dict(rule,area=int(area)),s
assert best>0
cfg.pop("candidates")
cfg["rules"]["crack"],cfg["val"]["crack"]=choice
print(choice,flush=True)
(HERE/"ttd_strict.json").write_text(json.dumps(cfg,indent=2))
