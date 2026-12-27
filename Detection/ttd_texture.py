"""Optional second opinion on real-photo texture; trained without frame identifiers."""
from pathlib import Path
import cv2
import numpy as np
import gzip
from functools import lru_cache

here=Path(__file__).resolve().parent
root=here.parent/"LocalData"/"TTD"


def features(img):
    x=img.astype(np.float32)/255
    values=[]
    def stats(a):
        values.extend((a.mean(),a.std(),a.min(),a.max(),*np.percentile(a,[5,25,50,75,95])))
    for k in (1,4,16,32):
        a=x.reshape(256//k,k,256//k,k).mean((1,3)) if k>1 else x
        stats(a)
        blur=cv2.GaussianBlur(a,(5,5),1)
        stats(a-blur)
        u=cv2.Sobel(a,cv2.CV_32F,1,0)
        v=cv2.Sobel(a,cv2.CV_32F,0,1)
        stats(cv2.magnitude(u,v))
        values.extend([np.abs(u).mean(),np.abs(v).mean(),(u*v).mean()])
        stats(np.mean(a,axis=1))
        stats(np.mean(a,axis=0))
        if k==1:
            std=x.reshape(16,16,16,16).std((1,3))
            stats(std)
    return np.array(values,np.float32)


def texture_scores(model,features):
    votes=model.getVotes(features,0)
    return votes[1:,1]/votes[1:].sum(axis=1)


@lru_cache(maxsize=2)
def forest(name):
    with gzip.open(here/(name+".xml.gz"),"rt",encoding="utf8") as f:
        data=cv2.FileStorage(f.read(),cv2.FILE_STORAGE_READ|cv2.FILE_STORAGE_MEMORY)
    model=cv2.ml.RTrees_create()
    model.read(data.getFirstTopLevelNode())
    data.release()
    return model


if __name__=="__main__":
    cv2.setRNGSeed(2601)
    cv2.setNumThreads(2)
    d=np.load(root/"data.npz")
    split=d["split"]
    f=np.load(root/"features.npy") if (root/"features.npy").exists() else np.stack([features(a) for a in d["x"]])
    np.save(root/"features.npy",f)
    for i,name in enumerate(["crack","seepage"]):
        y=((d["y"] & (1<<i))>0).any((1,2)).astype(np.int32)
        train=split=="train"
        val=split=="val"
        model=cv2.ml.RTrees_create()
        model.setMaxDepth(16)
        model.setMinSampleCount(4)
        model.setActiveVarCount(16)
        model.setTermCriteria((cv2.TERM_CRITERIA_MAX_ITER,240,0))
        model.train(f[train],cv2.ml.ROW_SAMPLE,y[train])
        model.save("LocalData/TTD/"+name+".xml")
        (here/(name+".xml.gz")).write_bytes(gzip.compress((root/(name+".xml")).read_bytes(),mtime=0))
        v=texture_scores(model,f[val])
        print(name, max((float(2*y[val][v>t].sum()/(y[val].sum()+(v>t).sum())),float(t)) for t in np.arange(.01,.91,.01)))
