"""Real photographs only. Average de-augmented predictions before thresholding."""
import hashlib
import json
import numpy as np
from ttd_model import HERE,NAMES,forward,session
from ttd_texture import forest,texture_scores


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def inputs():
    return {p.name:digest(p) for p in [HERE/"ttd_best.onnx",HERE/"ttd_residual.onnx",
                                      HERE/"crack.xml.gz",HERE/"seepage.xml.gz"]}


def views(model,gray):
    # Keep the same batch shape during calibration and interactive use.
    a=gray[None]
    p,t=forward(model,np.concatenate([a,a[:,:,::-1],a[:,::-1,:],a[:,::-1,::-1]]))
    return (p[0]+p[1,:,:,::-1]+p[2,:,::-1,:]+p[3,:,::-1,::-1])*.25,t.mean(0)


def combine(old,new,weight):
    return tuple(a*(1-weight)+b*weight for a,b in zip(old,new))


def fuse(p,t,vote,rule):
    score=p*t[...,None,None]**rule["tag_power"]
    if rule["texture_power"]:
        score=score*(np.minimum(vote/.4,1).astype(np.float32)[...,None,None]**rule["texture_power"])
    return np.where(vote[...,None,None]>=rule["texture_min"],score,0).astype(np.float32)


class PhotoV2:
    def __init__(self,strict=False):
        self.profile=json.loads((HERE/("ttd_strict.json" if strict else "ttd_v2.json")).read_text(encoding="utf8"))
        if self.profile["inputs"]!=inputs():
            raise ValueError("V2 calibration does not match weights")
        self.rules=self.profile["rules"]
        self.old=session("best") if any(r["weight"]<1 for r in self.rules.values()) else None
        self.new=session("residual") if any(r["weight"]>0 for r in self.rules.values()) else None

    def tile(self,gray,features):
        old=views(self.old,gray) if self.old else None
        new=views(self.new,gray) if self.new else None
        for k,key in enumerate(NAMES):
            r=self.rules[key]
            p,t=combine(old or new,new or old,r["weight"])
            vote=texture_scores(forest(key),features)
            yield fuse(p[k:k+1],t[k:k+1],vote,r)[0]
