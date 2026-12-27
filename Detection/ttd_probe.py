"""Run the adapted head alone on standard side images, without using the old rules."""
from pathlib import Path
import json
import cv2
import numpy as np
from ttd_side import SideModel

root=Path(__file__).resolve().parents[1]/"LocalData"
probe=root/"验证记录"/"Unified"/"probe"
model=SideModel()
results={}
for day in (2,3):
    for i in range(97):
        path=probe/f"d{day}-{i}.png"
        im=cv2.imdecode(np.fromfile(path,np.uint8),1)
        pred=list(model.detect(im[:,:,::-1]))
        results[path.name]=pred
        if pred:
            print(path.name,[(b["label"],b["x"],b["y"],b["w"],b["h"],round(b["score"],3)) for b in pred][:5])
(root/"TTD"/"probe.json").write_text(json.dumps(results,indent=2))
