"""Local pipe worker. Each job contains three Unity RGB buffers from the same pose."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import ast
import json
import struct
import sys
import time
import cv2
import numpy as np
import onnxruntime as ort

W, H = 960, 540
SIZE = W * H * 3
CONF = 0.5
IOU = 0.45
cv2.setNumThreads(1)


def load_model():
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.inter_op_num_threads = 1
    model = ort.InferenceSession(str(Path(__file__).with_name("best.onnx")), options,
                                 providers=["CPUExecutionProvider"])
    names = ast.literal_eval(model.get_modelmeta().custom_metadata_map["names"])
    if names != {0: "crack"} or model.get_inputs()[0].shape != [1, 3, 640, 640] or model.get_outputs()[0].shape != [1, 5, 8400]:
        raise ValueError("Expected the project YOLOv8 crack detector")
    return model


def detect(model, index, raw):
    # Unity raw RGB is bottom-up. All reported coordinates use a top-left origin.
    rgb = np.frombuffer(raw, np.uint8).reshape(H, W, 3)[::-1]
    blob = cv2.dnn.blobFromImage(rgb, 1 / 255, (640, 640), swapRB=False)
    pred = model.run(None, {model.get_inputs()[0].name: blob})[0][0].T
    rects, scores = [], []
    for x, y, w, h, p in pred[(pred[:, 4] >= CONF) & np.isfinite(pred).all(axis=1)]:
        left = max(0, round(float(x-w/2)*W/640))
        top = max(0, round(float(y-h/2)*H/640))
        right = min(W, round(float(x+w/2)*W/640))
        bottom = min(H, round(float(y+h/2)*H/640))
        if left < right and top < bottom:
            rects.append([left, top, right-left, bottom-top])
            scores.append(float(p))
    keep = cv2.dnn.NMSBoxes(rects, scores, CONF-1e-7, IOU) if rects else []
    boxes = []
    for i in np.asarray(keep, dtype=int).reshape(-1):
        x, y, w, h = rects[i]
        boxes.append(dict(label="crack", score=scores[i], x=x, y=y, w=w, h=h))
    return dict(channel=index, boxes=boxes)


def main():
    model = load_model()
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
            futures = [pool.submit(detect, model, i, memoryview(raw)[i*SIZE:(i+1)*SIZE]) for i in range(3)]
            feeds = [job.result() for job in futures]
            print(json.dumps(dict(frame=frame, feeds=feeds, threshold=CONF, nms=IOU,
                                  ms=round((time.perf_counter()-start)*1000, 2)), allow_nan=False), flush=True)


if __name__ == "__main__":
    main()
