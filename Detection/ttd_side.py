"""Group neighboring predicted segments, in native side-camera pixels only."""
from ttd_model import load, predict
import cv2
import numpy as np


class SideModel:
    def __init__(self):
        self.model,self.rules=load("sim")

    def detect(self,rgb):
        # Keep the original resolution. In the centre of a side view the source wall
        # is less oblique; no frame number, mileage, or scene label goes to the model.
        h,w=rgb.shape[:2]
        top,left=(h-256)//2,(w-256)//2
        tile=cv2.cvtColor(rgb[top:top+256,left:left+256],cv2.COLOR_RGB2GRAY)
        items=list(predict(self.model,self.rules,tile))
        for label in ("crack","seepage"):
            remaining=[b for b in items if b["label"]==label]
            while remaining:
                group=[remaining.pop()]
                for a in group:
                    for b in remaining.copy():
                        gap_x=max(0,a["x"]-b["x"]-b["w"],b["x"]-a["x"]-a["w"])
                        gap_y=max(0,a["y"]-b["y"]-b["h"],b["y"]-a["y"]-a["h"])
                        # Rasterization can interrupt a hairline. Only bridge longer
                        # gaps when both ends are narrow and nearly collinear.
                        aligned=(max(a["w"],b["w"])<=5 and
                                 abs(a["x"]+a["w"]/2-b["x"]-b["w"]/2)<=2)
                        if (label=="crack" and gap_x<=12 and gap_y<=(48 if aligned else 42)) or (
                                label=="seepage" and np.hypot(gap_x,gap_y)<=50):
                            group.append(b)
                            remaining.remove(b)
                x=min(b["x"] for b in group)
                y=min(b["y"] for b in group)
                end=max(b["x"]+b["w"] for b in group)
                bottom=max(b["y"]+b["h"] for b in group)
                score=sum(b["score"]*b["area"] for b in group)/sum(b["area"] for b in group)
                # Single-pixel lines still need a support window for wall raycasts.
                pad=max(0,(9-end+x)//2)
                yield dict(label=label,method="ttd-sim",score=round(score,5),
                           x=left+x-pad,y=top+y,w=end-x+2*pad,h=bottom-y)
