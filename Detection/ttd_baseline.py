"""Compare real TTD tile presence with the original crack-only model at patrol settings."""
import csv
import json
import cv2
import numpy as np
from ttd_model import HERE
from yolo_worker import load_model

root=HERE.parent/"LocalData"/"TTD"
source=HERE.parents[2]/"datasets"/"TACK_Tunnel_Data"/"3_img"
if __name__=="__main__":
    model=load_model().session
    with (root/"split.csv").open(encoding="utf8") as f:
        data=[r for r in csv.DictReader(f) if r["split"]=="test"]
    rows=[]
    for row in data:
        img=cv2.imdecode(np.fromfile(source/row["file"],np.uint8),1)
        x=cv2.dnn.blobFromImage(img,1/255,(640,640),swapRB=True)
        pred=model.run(None,{model.get_inputs()[0].name:x})[0][0].T
        score=float(pred[:,4].max())
        rows.append([row["file"],int(row["crack_px"])>0,score])
    with (root/"yolo_test.csv").open("w",newline="",encoding="utf8") as f:
        csv.writer(f).writerows([["file","crack","max_score"],*rows])
    report={}
    for threshold in (.5,.55):
        tp=sum(y and score>=threshold for _,y,score in rows)
        fp=sum(not y and score>=threshold for _,y,score in rows)
        fn=sum(y and score<threshold for _,y,score in rows)
        report[str(threshold)]=dict(tp=tp,fp=fp,fn=fn,tn=len(rows)-tp-fp-fn,F1=2*tp/(2*tp+fn+fp))
    (root/"yolo_test.json").write_text(json.dumps(report,indent=2))
    print(report)
