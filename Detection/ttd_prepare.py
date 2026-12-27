"""TTD grayscale segmentation. Keep tiles from one source camera frame together."""
import csv
from concurrent.futures import ThreadPoolExecutor
import hashlib
from pathlib import Path
from collections import defaultdict
import cv2
import numpy as np

project = Path(__file__).resolve().parents[1]
source = project.parents[1] / "datasets" / "TACK_Tunnel_Data"
out = project / "LocalData" / "TTD"
out.mkdir(parents=True, exist_ok=True)


def load(path):
    prefix, tile = path.stem.rsplit("_", 1)
    mask_path = source / "3_mask" / f"{prefix}_fuse_{tile}_1band.png"
    x = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_GRAYSCALE)
    m = cv2.imdecode(np.fromfile(mask_path, np.uint8), cv2.IMREAD_UNCHANGED)
    assert x.shape == m.shape == (512, 512), path
    assert set(np.unique(m)) <= {0, 40, 160, 200}, mask_path
    group = "_".join(path.stem.split("_")[:3])
    counts = [int((m == v).sum()) for v in (40, 160, 200)]
    # Pool the two channels separately so a thin positive is never averaged away.
    y = ((m == 40).astype(np.uint8) + 2 * (m == 160).astype(np.uint8))
    y = np.bitwise_or.reduce(np.bitwise_or.reduce(y.reshape(256,2,256,2), axis=3),axis=1)
    return (path.name, group, *counts, hashlib.sha256(x).hexdigest()), cv2.resize(x,(256,256),interpolation=cv2.INTER_AREA), y


def main():
    paths = sorted((source / "3_img").glob("*.png"))
    x = np.empty((len(paths),256,256), np.uint8)
    y = np.empty_like(x)
    rows, groups = [], defaultdict(list)
    cv2.setNumThreads(1)
    with ThreadPoolExecutor(6) as pool:
        for i, (row, image, mask) in enumerate(pool.map(load, paths)):
            x[i], y[i] = image, mask
            rows.append(row)
            groups[row[1]].append(i)
    strata = defaultdict(list)
    for group, indices in groups.items():
        kind = "water" if any(rows[i][3] for i in indices) else "crack" if any(rows[i][2] for i in indices) else "other"
        strata[group[:2],kind].append(group)
    rng = np.random.default_rng(2601)
    split = np.full(len(rows), "train", dtype="<U5")
    for ids in strata.values():
        rng.shuffle(ids)
        n = round(len(ids)*.15)
        for i, group in enumerate(ids):
            if i < 2*n:
                split[groups[group]] = "test" if i < n else "val"
    seen = {}
    for row, part in zip(rows, split):
        assert seen.setdefault(row[-1], part) == part, row[0]
    with (out / "split.csv").open("w",encoding="utf-8",newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["file","frame","crack_px","water_px","leaching_px","sha256","split"])
        writer.writerows((*row, part) for row, part in zip(rows,split))
    for part in ("train","val","test"):
        indices = np.where(split==part)[0]
        print(part, len(indices),len({rows[i][1] for i in indices}),[sum(rows[i][j]>0 for i in indices) for j in (2,3,4)])
    np.savez(out/"data.npz",x=x,y=y,split=split)


if __name__=="__main__":
    main()
