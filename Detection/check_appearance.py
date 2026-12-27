"""Image-only regression for 194 right-camera samples exported with -probeFrames."""
from pathlib import Path
import csv
import json

import cv2
import numpy as np

from yolo_worker import detect, load_model

probe = Path(__file__).resolve().parents[1] / "LocalData" / "验证记录" / "Unified" / "probe"


def run():
    model = load_model()
    seen = {(day, cue): [] for day in (2, 3) for cue in ("fine-line", "stain")}
    with (probe / "detections.csv").open("w", newline="", encoding="utf-8-sig") as file:
        log = csv.writer(file)
        log.writerow(["day", "vehicle_m", "image", "boxes_json"])
        for day in (2, 3):
            for i in range(97):
                path = probe / f"d{day}-{i}.png"
                bgr = cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_COLOR)
                assert bgr.shape == (540, 960, 3)
                result = detect(model, 2, bgr[::-1, :, ::-1].tobytes())
                log.writerow([day, i/2, path.name, json.dumps(result["boxes"])])
                for b in result["boxes"]:
                    if b["method"] != "yolo":
                        seen[day, b["method"]].append(i / 2)
    for (day, cue), offsets in seen.items():
        print(day, cue, len(offsets), (min(offsets), max(offsets)) if offsets else "-")
        if cue == "stain" and day == 2:
            assert not offsets
        else:
            # Ground truth is used only here, after the detector returns.
            target = 22 if cue == "fine-line" else 30
            assert offsets and all(abs(target - z) < 5 for z in offsets)
            assert any(abs(target - z) <= 1 for z in offsets)


if __name__ == "__main__":
    run()
