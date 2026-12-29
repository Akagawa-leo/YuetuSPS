"""D07 field-sample regression driver.
Re-runs the live patrol worker (CUDA + phase-shifted WallReference) on the archived 10+1 live stops
from 2026-12-29, builds input for Unity 3D raycast/decision replay, and generates the before/after case table.
"""
import csv
import json
import os
import struct
import subprocess
import sys
from pathlib import Path
import cv2
import numpy as np

DET_DIR = Path(__file__).resolve().parent
REPO = DET_DIR.parent
BASELINE = REPO / "LocalData" / "D01-D08" / "baseline-20261229"
OUT_DIR = REPO / "LocalData" / "D01-D08" / "run-20261229"
CHANNELS = ("Front", "Left", "Right")


def load_unity_raw_rgb(png_path: Path) -> bytes:
    """Unity ReadPixels / AsyncGPUReadback sends bottom-up RGB24 (yolo_worker flips [::-1])."""
    bgr = cv2.imdecode(np.frombuffer(png_path.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
    if bgr is None or bgr.shape != (540, 960, 3):
        raise ValueError(f"Invalid PNG {png_path}: {None if bgr is None else bgr.shape}")
    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)[::-1]
    return np.ascontiguousarray(rgb).tobytes()


def reinfer_field_stops(out_path: Path, disable_wall_ref: bool = False):
    snap = BASELINE / "field_stops"
    if not snap.is_dir():
        raise FileNotFoundError(f"Missing baseline field stops: {snap}")
    stop_dirs = sorted(p for p in snap.iterdir() if p.is_dir())
    cmd = [sys.executable, "-B", "-u", str(DET_DIR / "yolo_worker.py"), "--joint"]
    if not disable_wall_ref:
        cmd.append("--wall-reference")
    proc = subprocess.Popen(
        cmd,
        cwd=str(DET_DIR),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    cases = []
    frame_seq = 0
    try:
        for d in stop_dirs:
            entry = {"stopId": d.name, "trigger": None, "stopped": None}
            for kind in ("trigger", "stopped"):
                jpath = d / f"{kind}.json"
                if not jpath.is_file():
                    continue
                sample = json.loads(jpath.read_text(encoding="utf8"))
                frame_seq += 1
                raw_chunks = [load_unity_raw_rgb(d / f"{kind}-{cam}.png") for cam in CHANNELS]
                proc.stdin.write(struct.pack("<i", frame_seq))
                for chunk in raw_chunks:
                    proc.stdin.write(chunk)
                proc.stdin.flush()
                line = proc.stdout.readline().decode("utf8")
                if not line:
                    err = proc.stderr.read().decode("utf8", errors="replace")
                    raise RuntimeError(f"yolo_worker exited early: {err}")
                res = json.loads(line)
                # Keep original frame numbers/poses/timestamps while replacing result with updated worker output.
                res["frame"] = sample["frame"]
                for i, fd in enumerate(res["feeds"]):
                    fd["sample"] = f"{CHANNELS[i]}-{sample['frame']}"
                sample["result"] = res
                entry[kind] = sample
            cases.append(entry)
    finally:
        try:
            proc.stdin.close()
        except Exception:
            pass
        proc.wait(timeout=15)
        stderr_txt = proc.stderr.read().decode("utf8", errors="replace").strip()
        if stderr_txt:
            print("[d07_regression worker stderr]", stderr_txt)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps({"cases": cases}, ensure_ascii=False, indent=2), encoding="utf8")
    print(f"Wrote {len(cases)} re-inferred field cases -> {out_path}")


def build_case_table(replay_json: Path, replay_noref_json: Path | None, csv_out: Path):
    forensics = {r["stop_id"]: r for r in json.loads((BASELINE / "field_forensics.json").read_text(encoding="utf-8-sig"))}
    replayed = {r["stopId"]: r for r in json.loads(replay_json.read_text(encoding="utf-8-sig"))}
    replayed_nr = (
        {r["stopId"]: r for r in json.loads(replay_noref_json.read_text(encoding="utf-8-sig"))}
        if replay_noref_json and replay_noref_json.is_file()
        else {}
    )

    # Human-verified ground-truth audit of the 11 archived field stops (post-hoc grading only, never used online):
    human_audit = {
        "20261229-105532-585-2fc33e8e": ("负例-前视左上管线接缝结构", False),
        "20261229-105544-527-a911e46f": ("正例-真实动态细裂缝 CL-001 (z=22.0m)", True),
        "20261229-105556-336-f9dfb7ac": ("负例-前视左上管线接缝结构 (间隔32m重复)", False),
        "20261229-105608-141-0ebf4990": ("负例-返程右缘竖向管片环缝 (z=35.84m)", False),
        "20261229-105613-694-f1f90a27": ("负例-返程右缘竖向管片环缝 (z=27.85m)", False),
        "20261229-105619-350-a614257e": ("负例-返程右缘竖向管片环缝 (z=19.84m)", False),
        "20261229-105629-075-02855d0e": ("负例触发(右缘环缝z=11.89m) / 画面中央同时含真实C001(z=16.0m)", False),
        "20261229-105633-336-8663ee54": ("负例-返程左缘竖向管片环缝 (z=16.10m, 原报表误记C001)", False),
        "20261229-105635-778-5d5e5c27": ("负例-返程右缘竖向管片环缝 (z=3.90m)", False),
        "20261229-105639-419-6f971978": ("负例-返程左缘竖向管片环缝 (z=8.09m, 旧版连帧误归档)", False),
        "20261229-105642-512-e7b5bd4a": ("负例-返程右缘竖向管片环缝 (z=-4.10m)", False),
    }

    rows = []
    for sid, old in forensics.items():
        new = replayed[sid]
        new_nr = replayed_nr.get(sid)
        audit_note, is_true_trigger = human_audit[sid]
        old_trig = old["trig_wall"][0] if old["trig_wall"] else {}
        old_verdict = f"停车({old_trig.get('cam')}/{old_trig.get('method')} {old_trig.get('score')}, reg={old_trig.get('reg')})"

        def summarize_new(rec):
            t_conf = [b for b in rec["triggerBoxes"] if b["status"] == "confirmed"]
            s_conf = [b for b in rec["stoppedBoxes"] if b["status"] == "confirmed"]
            reasons = sorted({b["reason"] for b in rec["triggerBoxes"] if b["reason"]})
            reg_r = next((b["reg"] for b in rec["triggerBoxes"] if b["cam"] == "Right"), "none")
            if rec["singleFrameStops"] > 0:
                return f"单帧停车({len(t_conf)})", reg_r, ";".join(reasons[:4])
            if rec["twoFrameStops"] > 0:
                targets = [f"{b['cam']}:{b['method']}(z={b['z']:.2f}m,{b['reason']})" for b in s_conf]
                return f"两帧确认真病害({'/'.join(targets)})", reg_r, ";".join(reasons[:4])
            return "拦截不停车", reg_r, ";".join(reasons[:4])

        new_verdict, reg_state, reasons = summarize_new(new)
        nr_verdict = summarize_new(new_nr)[0] if new_nr else "未测"

        # Check whether the OLD false-positive box itself would stop now.
        # Note: for 105629, the old trigger was the ring seam at z=11.89m (now excluded!), while real C001 at z=16.0m
        # genuinely enters center view across trigger & stopped and is correctly confirmed!
        false_stop_after = False
        if not is_true_trigger:
            for b in new["triggerBoxes"] + new["stoppedBoxes"]:
                if b["status"] == "confirmed" and abs(b["z"] - 16.0) > 1.0:
                    false_stop_after = True

        rows.append({
            "stop_id": sid,
            "in_task": "是" if old["in_task"] else "否(额外记录)",
            "returning": "返程" if old["returning"] else "去程",
            "camera": old_trig.get("cam", ""),
            "vehicle_m": old["trigger_m"],
            "old_point_z": old_trig.get("pt", {}).get("z", ""),
            "human_audit": audit_note,
            "old_verdict": old_verdict,
            "new_reg_status": reg_state,
            "new_verdict_with_ref": new_verdict,
            "new_reasons": reasons,
            "new_verdict_no_ref": nr_verdict,
            "old_false_stop": "否" if is_true_trigger else "是",
            "new_false_stop": "是" if false_stop_after else "否",
        })

    csv_out.parent.mkdir(parents=True, exist_ok=True)
    with csv_out.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    print(f"Wrote D07 forensic case table ({len(rows)} rows) -> {csv_out}")
    for r in rows:
        print(f"  {r['stop_id']} | old_fp={r['old_false_stop']} -> new_fp={r['new_false_stop']} | reg={r['new_reg_status']} | {r['new_verdict_with_ref']} | noRef={r['new_verdict_no_ref']}")


if __name__ == "__main__":
    action = sys.argv[1] if len(sys.argv) > 1 else "reinfer"
    if action == "reinfer":
        reinfer_field_stops(OUT_DIR / "field_reinfer_with_ref.json", disable_wall_ref=False)
        reinfer_field_stops(OUT_DIR / "field_reinfer_no_ref.json", disable_wall_ref=True)
    elif action == "table":
        build_case_table(
            OUT_DIR / "field_replay_with_ref" / "field_replay_results.json",
            OUT_DIR / "field_replay_no_ref" / "field_replay_results.json",
            OUT_DIR / "d07_field_cases.csv",
        )
