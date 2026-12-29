"""Reconstruct exact-registered crack evidence from saved photos for editor-only replay."""
import json
from pathlib import Path
import sys
import cv2
import numpy as np
from wall_change import WallReference, read_image

def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))

def run(root, output):
    output.mkdir(parents=True, exist_ok=True)
    models = {i: WallReference(i) for i in (1, 2)}
    n = 0
    for file in sorted(root.glob("*/archive.json")):
        for row in read(file)["rows"]:
            if row["label"] != "crack":
                continue
            folder = file.parent
            cam = row["channel"]
            live = read_image(folder / row["photo"])[50:490,280:680]
            boxes, info, _ = models[cam].detect_with_info(live)
            hit = next(h for h in read(folder / "stop.json")["observations"] if h["id"] == row["observation"])
            orig = hit["box"]
            assert info["dx"] == 0 and info["status"].startswith("registered_")
            box = orig
            if orig["method"] == "wall-change":
                box = next(b for b in boxes if all(b[k] == orig[k] for k in ("x","y","w","h","label","changePx")))
            if orig.get("visibleBits"):
                assert box["visibleBits"] == orig["visibleBits"]
            box["wall"] = row["wall"]
            ref = models[cam].frames[info["k"]]
            # Evaluation only. Use the original unfiltered channel difference on the rendered centreline.
            delta = np.clip(ref[:,:,1].astype(np.int16)-live[:,:,1],0,255).astype(np.uint8)
            fn = output / row["observation"]
            fn.with_suffix(".bin").write_bytes(delta.tobytes())
            fn.with_suffix(".json").write_text(json.dumps(box), encoding="utf8")
            n += 1
    print("Reproduced", n, "exactly registered crack boxes")

if __name__ == "__main__":
    cv2.setNumThreads(1)
    run(Path(sys.argv[1]),Path(sys.argv[2]))
