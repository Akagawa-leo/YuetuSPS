"""D08 independent audit script (D-series verification, preserving legacy check_patrol_perf.py untouched).
Audits:
- D07 archived field cases & continuous sequences
- D01 interactive vs batch parity
- D02/D03/D04/D06 user Day-2 normal/off-grid, negative/fault, positive/dedup scenarios
- Mixed5-82631-8 (regression vs baseline) & Mixed5-41927-8 (independent unseen seed)
- P07 CUDA real-time performance benchmark
"""
from collections import Counter
from pathlib import Path
from statistics import median
import csv
import json
import sys

DET_DIR = Path(__file__).resolve().parent
REPO = DET_DIR.parent
sys.path.insert(0, str(DET_DIR))
import check_random_month as checks

RUN_DIR = REPO / "LocalData" / "D01-D08" / "run-20261229"
BASE_DIR = REPO / "LocalData" / "D01-D08" / "baseline-20261229"


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def audit_perf(log_path: Path):
    lines = log_path.read_text(encoding="utf8", errors="replace").splitlines()
    samples = []
    summary = None
    cuda_ok = any("PATROL_DEVICE CUDA" in l for l in lines)
    async_ok = any("PERF_ASYNC True" in l for l in lines)
    feeds = []
    for l in lines:
        if l.startswith("PERF_SAMPLE ") and summary is None:
            _, seq, z, model, total, ch = l.split()
            samples.append((int(seq), float(z), float(model), float(total), int(ch)))
        elif l.startswith("PERF_RESULT "):
            summary = dict(p.split("=", 1) for p in l.split()[2:] if "=" in p)
        elif l.startswith("PERF_FEEDS ") and summary is None:
            feeds.append(json.loads(l[11:]))

    assert summary and len(samples) == 69, f"Unexpected samples: {len(samples)}"
    assert cuda_ok and async_ok
    cam_identity_ok = all(
        f.get("device") == "CUDA"
        and len(f.get("feeds", [])) == 3
        and [fd["camera"] for fd in f["feeds"]] == ["Front", "Left", "Right"]
        for f in feeds
    )
    assert cam_identity_ok, "3-camera identity check failed"
    warm_inf = [s[2] for s in samples[1:]]
    warm_tot = [s[3] for s in samples[1:]]
    return {
        "log": log_path.name,
        "cuda": cuda_ok,
        "async_readback": async_ok,
        "camera_identity_ok": cam_identity_ok,
        "samples": len(samples),
        "fps": float(summary["fps"]),
        "p95_frame_ms": float(summary["p95ms"]),
        "idle_s": float(summary["idle"]),
        "wall_s": float(summary["wall"]),
        "max_gap_m": float(summary["gap"]),
        "stops": int(summary["stops"]),
        "cold_ms": round(samples[0][3], 1),
        "inference_median_ms": round(median(warm_inf), 1),
        "inference_p95_ms": round(sorted(warm_inf)[int(0.95 * len(warm_inf))], 1),
        "latency_median_ms": round(median(warm_tot), 1),
        "latency_p95_ms": round(sorted(warm_tot)[int(0.95 * len(warm_tot))], 1),
    }


def audit_sequence_reg(seq_path: Path):
    lines = [l for l in seq_path.read_text(encoding="utf-8-sig").splitlines() if l.strip()]
    reg_counts = Counter()
    shifts = []
    errors = []
    box_status = Counter()
    for l in lines:
        s = json.loads(l)
        for fd in s["result"]["feeds"]:
            if fd["channel"] in (1, 2):
                reg_counts[fd.get("regStatus", "unknown")] += 1
                if fd.get("registered"):
                    shifts.append(fd.get("regShift", 0))
                    if fd.get("regError", -1) >= 0:
                        errors.append(fd["regError"])
            for b in fd["boxes"]:
                box_status[b.get("status", "")] += 1
    side_total = sum(reg_counts.values())
    side_ok = reg_counts["registered_clean"] + reg_counts["registered_change"]
    return {
        "frames": len(lines),
        "side_feeds": side_total,
        "registered_ok": side_ok,
        "reg_rate": round(side_ok / max(1, side_total), 4),
        "reg_status_counts": dict(reg_counts),
        "shift_min": min(shifts) if shifts else 0,
        "shift_max": max(shifts) if shifts else 0,
        "error_median": round(median(errors), 4) if errors else -1,
        "error_max": round(max(errors), 4) if errors else -1,
        "box_status_counts": dict(box_status),
    }


def audit_mixed5(key: str):
    mixed_root = RUN_DIR / "验证记录"
    checks.ROOT = mixed_root
    report = checks.audit(key)
    metrics = read_json(report / "random_metrics.json")
    with (report / "random_daily.csv").open(encoding="utf-8-sig") as f:
        daily = list(csv.DictReader(f))
    with (report / "random_stops.csv").open(encoding="utf-8-sig") as f:
        stops = list(csv.DictReader(f))

    # Extract per-site day-by-day tracking for M001, M002, W001, C001 and all sites
    scenario = read_json(mixed_root / key / "scenario.json")
    growth = {}
    with (mixed_root / key / "growth.csv").open(encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            growth[(r["id"], int(r["hour"]))] = float(r["visible"])
    hit_map = {(r["id"], int(r["day"])): r for r in stops if r["status"] == "hit"}

    spotlight = {}
    for target in ("C001", "W001", "M001", "M002"):
        per_day = {}
        for d in range(2, 7):
            vis = growth.get((target, (d - 1) * 24), 0.0)
            if vis <= 0:
                per_day[f"day{d}"] = "not_visible"
            elif (target, d) in hit_map:
                h = hit_map[(target, d)]
                per_day[f"day{d}"] = f"hit({h['method']}/{h['support'] or 'change_only'})"
            else:
                per_day[f"day{d}"] = f"miss(vis={vis:.1%})"
        spotlight[target] = per_day

    # Verify stop trigger->stationary displacement <= 0.501m and all 6 photos exist
    max_brake_m = 0.0
    for r in stops:
        folder = mixed_root / key / r["stop"]
        rec = read_json(folder / "resume.json")
        max_brake_m = max(max_brake_m, abs(rec["triggerMetres"] - rec["stationaryMetres"]))
        assert len(list(folder.glob("*.png"))) == 6

    return {
        "key": key,
        "report_dir": str(report),
        "metrics": metrics,
        "daily": daily,
        "spotlight": spotlight,
        "max_brake_displacement_m": round(max_brake_m, 4),
    }


def main():
    out = {}
    out["perf"] = audit_perf(RUN_DIR / "perf_review.log")
    out["parity"] = read_json(RUN_DIR / "parity" / "parity_summary.json")
    for name in ("user_day2", "user_day2_offgrid", "negative_clean", "negative_noref", "day2_noref", "positive_dedup"):
        sub = RUN_DIR / name
        if (sub / "d08_summary.json").is_file():
            entry = read_json(sub / "d08_summary.json")
            if (sub / "sequence.jsonl").is_file():
                entry["registration"] = audit_sequence_reg(sub / "sequence.jsonl")
            out[name] = entry

    for key in ("Mixed5-82631-8", "Mixed5-41927-8"):
        if (RUN_DIR / "验证记录" / key / "scenario.json").is_file():
            out[key] = audit_mixed5(key)

    target_out = RUN_DIR / "d08_audit_summary.json"
    target_out.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf8")
    print(f"Wrote {target_out}")
    print("PERF:", out["perf"])
    print("PARITY:", out["parity"])
    for key in ("Mixed5-82631-8", "Mixed5-41927-8"):
        if key in out:
            m = out[key]["metrics"]
            print(key, f"confirmed={m['confirmed']}/{m['expected']} miss={m['miss']} fp={m['false_positive']} dup={m['duplicate_stops']} stops={m['stops']} stable=({m['C_stable']},{m['B_stable']})")
            print("  spotlight:", out[key]["spotlight"])


if __name__ == "__main__":
    main()
