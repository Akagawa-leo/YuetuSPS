"""Single per-frame V2 prediction shared by both V1 result types."""
from pathlib import Path
import sys
import cv2
import numpy as np
from .crack import CrackDetector
from .water import WaterDetector
from .audio import AudioDetector
from .light import LightDetector
from .service import PerceptionState
from .schema import result

folder=Path(__file__).resolve().parents[1]/"Detection"
sys.path.insert(0,str(folder))
from ttd_v2 import PhotoV2
from ttd_model import regions,NAMES
from ttd_texture import features
from inspect_ttd import starts


def yolo(path,threshold=.5,iou=.45):
    from patrol_runtime import providers, patrol_model
    detector=CrackDetector(model_path=str(patrol_model(path)),conf_threshold=threshold,iou_threshold=iou,
                           providers=providers(),intra_op_num_threads=2)
    s=detector.session
    if s is None or s.get_inputs()[0].shape!=[1,3,640,640] or s.get_outputs()[0].shape!=[1,5,8400]:
        raise ValueError(detector.load_error or 'Unexpected YOLO model')
    return detector


def boxes_from_yolo(detector,bgr):
    report=detector.analyze(bgr)
    if report['status']!='ready':
        raise RuntimeError(report['reason'])
    h,w=bgr.shape[:2]
    boxes=[]
    for b in report['metrics']['detections']:
        x,y=max(0,b['x']),max(0,b['y'])
        right,bottom=min(w,b['x']+b['width']),min(h,b['y']+b['height'])
        if right>x and bottom>y:
            boxes.append(dict(b,x=x,y=y,width=right-x,height=bottom-y,method='yolo'))
    return boxes


class Joint:
    def __init__(self,photo,patrol):
        self.photo,self.patrol=photo,patrol
        self.calls=0

    def predict(self,image,**kwargs):
        # WaterDetector invokes this once, while PerceptionState holds the vision lock.
        gray=cv2.cvtColor(image,cv2.COLOR_BGR2GRAY)
        h,w=gray.shape
        if self.patrol:
            h,w=min(h,512),min(w,512)
        y0,x0=(image.shape[0]-h)//2,(image.shape[1]-w)//2
        H,W=max(512,h),max(512,w)
        padded=cv2.copyMakeBorder(gray[y0:y0+h,x0:x0+w],0,H-h,0,W-w,cv2.BORDER_REFLECT)
        votes=np.zeros((2,H,W),np.float32)
        hits=np.zeros((H,W),np.float32)
        for y in starts(H):
            for x in starts(W):
                tile=cv2.resize(padded[y:y+512,x:x+512],(256,256),interpolation=cv2.INTER_AREA)
                memo=getattr(self,"tile_memo",None)
                if memo is None:
                    outputs=self.photo.tile(tile,features(tile)[None])
                else:
                    key=tile.tobytes()
                    if key not in memo:
                        if len(memo)>=192:
                            memo.pop(next(iter(memo)))
                        memo[key]=tuple(p.copy() for p in self.photo.tile(tile,features(tile)[None]))
                    memo[key]=memo.pop(key)
                    outputs=memo[key]
                for i,p in enumerate(outputs):
                    votes[i,y:y+512,x:x+512]+=cv2.resize(p,(512,512),interpolation=cv2.INTER_NEAREST)
                hits[y:y+512,x:x+512]+=1
                self.calls+=1
        union=np.zeros(image.shape[:2],np.uint8)
        self.roi=[x0,y0,w,h]
        self.boxes=[[],[]]
        for i,key in enumerate(NAMES):
            r=self.photo.rules[key]
            for x,y,bw,bh,a,score,mask in regions(votes[i,:h,:w]/hits[:h,:w],dict(r,area=r['area']*4)):
                x+=x0
                y+=y0
                self.boxes[i].append(dict(x=x,y=y,width=bw,height=bh,area_px=a,confidence=score,
                                          class_id=i,class_name=key,method="v2-strict"))
                if i:
                    union[y:y+bh,x:x+bw]|=mask.astype('u1')
        if not self.boxes[1]:
            return dict(masks=[],confidences=[])
        return dict(masks=[union],confidences=[max(b['confidence'] for b in self.boxes[1])])

    def analyze(self,image,water,crack):
        before=self.calls
        wet=water.analyze(image)
        if wet['status']!='ready':
            return wet,result('crack','error',reason='v2_failed')
        wet['metrics'].update(detections=self.boxes[1],roi=self.roi,tiles=self.calls-before)
        boxes=boxes_from_yolo(crack,image)+self.boxes[0]
        return wet,result('crack','ready',detected=bool(boxes),
            confidence=max((b['confidence'] for b in boxes),default=None),
            metrics=dict(detections=boxes,num_detections=len(boxes),model='yolo+v2-strict'))


def make_state(config=None,*,patrol=False):
    config=config or {}
    opts=dict(config.get('light',{}))
    reference=opts.pop('reference_file',None)
    light=LightDetector(**opts)
    if reference:
        light.load_references(reference)
    joint=Joint(PhotoV2(strict=True),patrol)
    return PerceptionState(WaterDetector(adapter=joint,conf_threshold=0),light,
        AudioDetector(**config.get('audio',{})),crack=yolo(folder/'best.onnx'),
        stale_s=config.get('stale_s',5),joint=joint,overlays=not patrol)
