"""A04: Verify ONNX parity, calibrate zero-FP thresholds on val, score held-out test, and lock Detection/ttd_sim.json."""
import hashlib
import json
import os
import sys
from pathlib import Path
import cv2
import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent / "LocalData" / "A04"
sys.path.insert(0, str(HERE))
import patrol_runtime

os.environ["YUETU_PATROL_CUDA"] = "1" if patrol_runtime.configure() else "0"
import onnxruntime as ort
from ttd_calibrate import metrics, score

NAMES = ("crack", "seepage")
TILE = 384


def sigmoid(v):
    return 1.0 / (1.0 + np.exp(-np.clip(v, -40.0, 40.0)))


def forward_rgb(sess, rgb_batch):
    # rgb_batch: [B, H, W, 3] uint8 RGB -> NCHW float32 in [-1, 1]
    x = np.ascontiguousarray(np.transpose(rgb_batch.astype(np.float32) / 127.5 - 1.0, (0, 3, 1, 2)))
    seg, tags = sess.run(None, {"rgb": x})
    return sigmoid(seg), sigmoid(tags)


def infer_single(sess, rgb_all):
    probs, tags = [], []
    for i in range(0, len(rgb_all), 8):
        p1, t1 = forward_rgb(sess, rgb_all[i : i + 8])
        probs.append(p1)
        tags.append(t1)
    return np.concatenate(probs), np.concatenate(tags)


def tune_zero_fp(p, t, y):
    areas = np.array([3, 5, 8, 12, 16, 24, 36, 56, 80, 120])
    best_zero_fp = None
    best_any = None
    for power in (0.0, 0.25, 0.5, 0.75, 1.0):
        fused = p * (t[:, None, None] ** power)
        for thr in (0.30, 0.35, 0.40, 0.45, 0.50, 0.55, 0.60, 0.65, 0.70, 0.75, 0.80):
            rule = dict(threshold=thr, tag_power=power, area=int(areas[0]))
            results, _ = score(fused, y, rule, areas, False)
            for a, s in zip(areas, results):
                cand_rule = dict(threshold=thr, tag_power=power, area=int(a), texture_min=0.0)
                crit = 0.70 * s["F1"] + 0.30 * s["dice"] + 0.002 * thr
                if s["fp"] == 0:
                    if best_zero_fp is None or crit > best_zero_fp[0]:
                        best_zero_fp = (crit, cand_rule, s)
                pen_crit = crit - 0.08 * s["fp"]
                if best_any is None or pen_crit > best_any[0]:
                    best_any = (pen_crit, cand_rule, s)
    chosen = best_zero_fp if best_zero_fp is not None else best_any
    return chosen[1], chosen[2]


def main():
    onnx_path = HERE / "ttd_sim.onnx"
    sess = ort.InferenceSession(str(onnx_path), providers=patrol_runtime.providers())
    print("Calibrating with providers:", sess.get_providers())

    # 1. Exact numerical parity against PyTorch export reference
    ref = np.load(ROOT / "sim_parity.npz")
    seg_o, tags_o = sess.run(None, {"rgb": ref["rgb"]})
    parity = [float(np.max(np.abs(seg_o - ref["seg"]))), float(np.max(np.abs(tags_o - ref["tags"])))]
    score_err = [
        float(np.max(np.abs(sigmoid(seg_o) - sigmoid(ref["seg"])))),
        float(np.max(np.abs(sigmoid(tags_o) - sigmoid(ref["tags"])))),
    ]
    print("Parity max logit err:", parity, "max prob err:", score_err)
    assert max(score_err) < 5e-4, f"Score parity too large: {score_err}"

    # 2. Load val & test splits
    n = TILE * TILE
    records = np.fromfile(ROOT / "train_pairs.bin", dtype=np.uint8).reshape(-1, 2 + 4 * n)
    split = records[:, 0]
    rgb = np.ascontiguousarray(records[:, 2 : 2 + 3 * n].reshape(-1, TILE, TILE, 3)[:, ::-1])
    mask = np.ascontiguousarray(records[:, 2 + 3 * n :].reshape(-1, TILE, TILE)[:, ::-1])

    val_idx = np.where(split == 1)[0]
    test_idx = np.where(split == 2)[0]

    vp, vt = infer_single(sess, rgb[val_idx])
    tp, tt = infer_single(sess, rgb[test_idx])

    profile = dict(
        sha256=hashlib.sha256(onnx_path.read_bytes()).hexdigest(),
        input_name="rgb",
        roi_size=TILE,
        mirrored=False,
        rules={},
        val={},
        test={},
        parity=parity,
        score_error=score_err,
    )

    for k, label in enumerate(NAMES):
        y_val = (mask[val_idx] & (1 << k)) > 0
        y_test = (mask[test_idx] & (1 << k)) > 0
        rule, val_m = tune_zero_fp(vp[:, k], vt[:, k], y_val)
        profile["rules"][label] = rule
        profile["val"][label] = val_m
        fused_t = tp[:, k] * (tt[:, k, None, None] ** rule["tag_power"])
        test_m, _ = score(fused_t, y_test, rule, np.array([rule["area"]]), False)
        profile["test"][label] = test_m[0]
        print(f"  {label:8s} rule={rule}")
        print(f"    VAL : {val_m}")
        print(f"    TEST: {test_m[0]}")

    (HERE / "ttd_sim.json").write_text(json.dumps(profile, indent=2), encoding="utf8")
    print("Locked Detection/ttd_sim.json successfully.")


if __name__ == "__main__":
    main()
