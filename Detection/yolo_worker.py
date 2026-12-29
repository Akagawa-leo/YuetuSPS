"""Local pipe worker. Each job contains three Unity RGB buffers from the same pose."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import hashlib
import uuid
import json
import struct
import sys
import time
import os
import patrol_runtime
if __name__ == '__main__':
    os.environ['YUETU_PATROL_CUDA'] = '1' if patrol_runtime.configure() else '0'
import cv2
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from perception.joint import make_state, yolo, boxes_from_yolo
from appearance import candidates

W, H = 960, 540
SIZE = W * H * 3
CONF = 0.5
IOU = 0.45
cv2.setNumThreads(1)


def load_model():
    return yolo(Path(__file__).with_name("best.onnx"),CONF,IOU)


CHANNELS=("Front","Left","Right")


def detect(model, index, raw, side=None, frame=0, run="legacy"):
    rgb=np.frombuffer(raw,np.uint8).reshape(H,W,3)[::-1]
    bgr=cv2.cvtColor(rgb,cv2.COLOR_RGB2BGR)
    camera=CHANNELS[index]
    sample=f"{camera}-{frame}"
    cache=getattr(model,"memo",None)
    if cache is not None:
        key=hashlib.sha256(raw).digest()
        if key in cache:
            cache[key]=cache.pop(key)
            return dict(cache[key],sample=sample,cached=True)
    tiles=0
    if hasattr(model,"joint"):
        # A process belongs to one run. Frame sequence is monotonic even at a frozen stop.
        meta=dict(run_id=run,camera_id=camera,sample_id=sample,timestamp_s=time.monotonic(),
                  clock_type="local_capture",imaging_profile="Unity960",position_m=None)
        if not model.frame(bgr,meta):
            raise RuntimeError("Rejected camera sample")
        resp=model.latest(run,camera,sample)
        values={r["type"]:r for r in resp["results"]}
        if resp["sample_id"]!=sample or resp["camera_id"]!=camera or any(
                values[k]["status"]!="ready" for k in ("crack","water")):
            raise RuntimeError("No matching detection")
        wet=values["water"]["metrics"]
        tiles=wet["tiles"]
        detections=values["crack"]["metrics"]["detections"]+wet["detections"]
    else:
        detections=boxes_from_yolo(model,bgr)
    boxes=[dict(label=b["class_name"],method=b["method"],score=b["confidence"],
                x=b["x"],y=b["y"],w=b["width"],h=b["height"]) for b in detections]
    # Supplement the side-on wall views only. Keep YOLO on all three cameras.
    if index in (1, 2):
        for box in (side.detect(rgb) if side is not None else candidates(rgb)):
            cx, cy = box["x"] + box["w"]/2, box["y"] + box["h"]/2
            if not any(b["method"]=="yolo" and b["label"] == box["label"] and b["x"] <= cx <= b["x"]+b["w"]
                       and b["y"] <= cy <= b["y"]+b["h"] for b in boxes):
                boxes.append(box)
    registered=False
    reg_status="no_reference"
    reg_error=-1.0
    reg_shift=0
    change_masks=None
    if hasattr(model,"wall_reference"):
        changes,reg_info,change_masks=model.wall_reference.detect_with_info(bgr[50:490,280:680])
        reg_status=reg_info["status"]
        reg_error=float(reg_info["error"])
        reg_shift=int(reg_info["dx"])
        if changes is not None:
            registered=True
            for b in boxes:
                b["changePx"]=model.wall_reference.count_change_pixels(
                    change_masks,b["label"],b["x"],b["y"],b["w"],b["h"])
            for change in changes:
                for b in boxes:
                    if change["label"]!=b["label"]:
                        continue
                    ox=min(b["x"]+b["w"],change["x"]+change["w"])-max(b["x"],change["x"])
                    oy=min(b["y"]+b["h"],change["y"]+change["h"])-max(b["y"],change["y"])
                    if ox>0 and oy>0 and ox*oy>.3*min(b["w"]*b["h"],change["w"]*change["h"]):
                        change["support"]=b["method"]
                        break
            boxes.extend(changes)
        else:
            for b in boxes:
                b["changePx"]=-1
    else:
        for b in boxes:
            b["changePx"]=-1
    result=dict(channel=index,camera=camera,sample=sample,tiles=tiles,boxes=boxes,cached=False,
                registered=registered,regStatus=reg_status,regError=reg_error,regShift=reg_shift)
    if cache is not None:
        if len(cache)>=384:
            cache.pop(next(iter(cache)))
        cache[key]=result
    return result


def main():
    joint="--joint" in sys.argv
    run=uuid.uuid4().hex
    def load():
        models=[make_state(patrol=True) if joint else load_model() for _ in CHANNELS]
        side=None
        if joint or "--ttd" in sys.argv:
            from ttd_side import SideModel
            side=SideModel()
        sessions=[(m.crack if joint else m).session for m in models]
        if side is not None:
            sessions.append(side.model)
        if joint:
            sessions.extend(net for m in models for net in (m.joint.photo.old,m.joint.photo.new) if net is not None)
        gpu=all(s.get_providers()[0]=="CUDAExecutionProvider" for s in sessions)
        if not gpu and os.environ.get("YUETU_PATROL_CUDA")=="1":
            raise RuntimeError("Incomplete CUDA provider initialization")
        return models,side,"CUDA" if gpu else "CPU",len(sessions)
    try:
        models,side,device,total=load()
    except Exception as exc:
        if os.environ.get("YUETU_PATROL_CUDA")!="1":
            raise
        print("CUDA unavailable; falling back to CPU:",exc,file=sys.stderr,flush=True)
        os.environ["YUETU_PATROL_CUDA"]="0"
        models,side,device,total=load()
    print(f"PATROL_DEVICE {device} sessions={total}",file=sys.stderr,flush=True)
    if joint and "--memo" in sys.argv:
        for model in models:
            model.memo={}
            model.joint.tile_memo={}
    if "--wall-reference" in sys.argv:
        from wall_change import WallReference
        if WallReference.is_available():
            for i in (1,2):
                models[i].wall_reference=WallReference(i)
        else:
            print("WALL_REFERENCE unavailable; falling back to conservative rules",file=sys.stderr,flush=True)
    stream = sys.stdin.buffer
    with ThreadPoolExecutor(max_workers=3) as pool:
        while True:
            header = stream.read(4)
            if not header:
                return
            frame, = struct.unpack("<i", header)
            raw = stream.read(SIZE*3)
            if len(raw) != SIZE*3:
                return
            start = time.perf_counter()
            futures = [pool.submit(detect, models[i], i, memoryview(raw)[i*SIZE:(i+1)*SIZE],side,frame,run) for i in range(3)]
            feeds = [job.result() for job in futures]
            print(json.dumps(dict(frame=frame, feeds=feeds, device=device, threshold=CONF, nms=IOU,
                                  ms=round((time.perf_counter()-start)*1000, 2)), allow_nan=False), flush=True)


if __name__ == "__main__":
    main()
