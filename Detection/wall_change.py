"""Registered side-wall comparison. No odometry, day, labels or placement data."""
from pathlib import Path
import cv2
import numpy as np

REF=Path(__file__).resolve().parents[1]/'LocalData'/'WallReference'

def read_image(path):
    return cv2.imdecode(np.frombuffer(path.read_bytes(),np.uint8),1)

class WallReference:
    def __init__(self,channel):
        self.frames=[read_image(REF/f'2-{channel}-{i}.png') for i in range(97)]
        self.index=np.stack([self.signature(f) for f in self.frames])

    @staticmethod
    def signature(bgr):
        # Keep strips near floor and ceiling to register the side view independently of the defect.
        bands=np.vstack((bgr[:60],bgr[-50:]))
        return cv2.resize(cv2.cvtColor(bands,cv2.COLOR_BGR2GRAY),(100,28),interpolation=cv2.INTER_AREA).astype(np.float32)

    def match(self,image):
        distances=np.abs(self.index-self.signature(image)).mean(axis=(1,2))
        k=int(distances.argmin())
        return k,float(distances[k]),self.frames[k]

    def detect(self,image):
        _,error,reference=self.match(image)
        if error>.4:
            return None
        diff=image.astype(np.int16)-reference
        blue=image[:,:,0].astype(np.int16)-image[:,:,2]
        gain=diff[:,:,0]-diff[:,:,2]
        masks={'crack':(diff[:,:,1]<=-10)&(blue<=1)&(gain<=3),
               'seepage':(gain>=4)&(blue>=2)}
        output=[]
        for label,mask in masks.items():
            wet=label=='seepage'
            binary=mask.astype('uint8')
            # Remove isolated registration errors before joining portions occluded by pipes.
            binary[cv2.boxFilter(binary,-1,(5,5),normalize=False)<5]=0
            n,ids,stats,_=cv2.connectedComponentsWithStats(cv2.dilate(binary,
                cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(47,65) if wet else (31,43))))
            for k in range(1,n):
                y,x=np.where((ids==k)&(binary!=0))
                if len(x)<(60 if wet else 45):
                    continue
                left,top=int(x.min()),int(y.min())
                width,height=int(x.max())-left+1,int(y.max())-top+1
                if height<(8 if wet else 22) or width>165 or height>250 or abs(left+width/2-200)>133:
                    continue
                output.append(dict(method='wall-change',label=label,x=left+280,y=top+50,
                    w=width,h=height,score=round(min(.99,len(x)/(len(x)+38)),4)))
        return output
