"""Image inference shared by calibration, real-photo inspection and the simulator."""
import json
from pathlib import Path
import numpy as np
import cv2
import onnxruntime as ort
if __package__:
    from .patrol_runtime import providers
else:
    from patrol_runtime import providers

HERE=Path(__file__).resolve().parent
NAMES=("crack","seepage")


def session(name):
    options=ort.SessionOptions()
    options.intra_op_num_threads=2
    options.inter_op_num_threads=1
    return ort.InferenceSession(str(HERE/f"ttd_{name}.onnx"),options,providers=providers())


def forward(model, gray):
    x=gray.astype(np.float32)[:,None]/64-2
    prob,tags=model.run(None,{"gray":x})
    return tuple(1/(1+np.exp(-np.clip(v,-40,40))) for v in (prob,tags))


def forward_rgb(model, rgb):
    x=np.ascontiguousarray(np.transpose(rgb.astype(np.float32)/127.5-1.0,(0,3,1,2)))
    prob,tags=model.run(None,{"rgb":x})
    return tuple(1/(1+np.exp(-np.clip(v,-40,40))) for v in (prob,tags))


def regions(prob, rule):
    count, labels, stats,_=cv2.connectedComponentsWithStats((prob>=rule["threshold"]).astype(np.uint8))
    for k in range(1,count):
        x,y,w,h,area=map(int,stats[k])
        if area<rule["area"]:
            continue
        take=labels[y:y+h,x:x+w]==k
        score=float(prob[y:y+h,x:x+w][take].mean())
        yield x,y,w,h,area,score,take


def mirrored(model,gray):
    p,t=forward(model,np.concatenate([gray,gray[:,:,::-1]]))
    a,b=np.split(p,2)
    return (a+b[:,:,:,::-1])*.5,np.mean(np.split(t,2),axis=0)


def mirrored_rgb(model,rgb):
    p,t=forward_rgb(model,np.concatenate([rgb,rgb[:,:,::-1,:]]))
    a,b=np.split(p,2)
    return (a+b[:,:,:,::-1])*.5,np.mean(np.split(t,2),axis=0)


def predict(model, rules, img, use_mirror=True):
    input_name=model.get_inputs()[0].name
    if input_name=="rgb":
        if img.ndim==2:
            img=cv2.cvtColor(img,cv2.COLOR_GRAY2RGB)
        probabilities,tags=mirrored_rgb(model,img[None]) if use_mirror else forward_rgb(model,img[None])
    else:
        gray=cv2.cvtColor(img,cv2.COLOR_RGB2GRAY) if img.ndim==3 else img
        probabilities,tags=mirrored(model,gray[None]) if use_mirror else forward(model,gray[None])
    for i,name in enumerate(NAMES):
        rule=rules[name]
        p=probabilities[0,i]*tags[0,i]**rule["tag_power"]
        for x,y,w,h,area,score,_ in regions(p,rule):
            yield dict(label=name,x=x,y=y,w=w,h=h,area=area,score=round(score,5))


def load_profile(name):
    import hashlib
    profile=json.loads((HERE/f"ttd_{name}.json").read_text(encoding="utf8"))
    if hashlib.sha256((HERE/f"ttd_{name}.onnx").read_bytes()).hexdigest()!=profile["sha256"]:
        raise ValueError("Model and calibrated thresholds do not match")
    return session(name),profile["rules"],profile


def load(name):
    s,rules,_=load_profile(name)
    return s,rules
