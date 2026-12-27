"""Convert Unity training pairs. Preserve single-pixel filaments at native resolution."""
from pathlib import Path
import numpy as np
import cv2

root=Path(__file__).resolve().parents[1]/"LocalData"/"TTD"
n=256*256
records=np.fromfile(root/"pairs.bin",dtype=np.uint8).reshape(-1,4*n+2)
rgb=records[:,2:2+3*n].reshape(-1,256,256,3)[:,::-1]
y=records[:,2+3*n:].reshape(-1,256,256)[:,::-1]
x=np.stack([cv2.cvtColor(a,cv2.COLOR_RGB2GRAY) for a in rgb])
split=np.array(["train","val","test"])[records[:,0]]
for part in ("train","val","test"):
    for k in (0,1,2):
        indices=(split==part)&(records[:,1]==k)
        counts=(y[indices]>0).sum((1,2))
        print(part,k,len(counts),int((counts>0).sum()),np.percentile(counts,[0,50,100]))
np.savez(root/"sim.npz",x=x,y=y,split=split)
