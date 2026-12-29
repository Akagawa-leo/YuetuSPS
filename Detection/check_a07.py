"""Audit Unity PerfReview logs, three-camera sampling, and physical stops on day 3."""
import json
import sys
from pathlib import Path
from statistics import median
from check_stage1 import read, valid_photo, rows

def audit(folder, full=False):
    log = Path(str(folder) + ".log").read_text(encoding="utf-8", errors="replace")
    before, sep, result = log.partition("\nPERF_RESULT ")
    assert sep and "PERF_ASYNC True" in before and "PATROL_DEVICE CUDA" in before
    tokens = result.splitlines()[0].split()
    stats = dict(x.split("=", 1) for x in tokens[1:] if "=" in x)
    samples = [s.split()[1:] for s in before.splitlines() if s.startswith("PERF_SAMPLE ")]
    feeds = [json.loads(s[11:]) for s in before.splitlines() if s.startswith("PERF_FEEDS ")]
    positions = [i/2 for i in range(69)]
    if full:
        positions = [float(sample[1]) for sample in samples]
        assert positions[0] == positions[-1] == 0 and max(positions) >= 47.749
        peak = positions.index(max(positions))
        # Unfold the track around the 48 m turn independently of the Unity clock.
        distance = positions[:peak+1] + [96-z for z in positions[peak+1:]]
        assert all(0 <= b-a <= .501 for a,b in zip(distance,distance[1:]))
        # The first run used absolute position differences across the turnaround.
        # Retain the original status and independently verify the sampled route.
        assert "A07_ROUND " in result and "views=6 paused=True" in result
        assert "A07_PAUSE stable=True" in before
        assert [s.split()[1] for s in before.splitlines() if s.startswith("A07_VIEW ")] == [
            "Front", "Left", "Right", "Follow", "Overhead", "Route"]
    assert len(samples) == len(feeds) == int(stats["samples"]) == len(positions)
    for i, (sample, frame, expected) in enumerate(zip(samples, feeds, positions), 1):
        assert int(sample[0]) == frame["frame"] == i and abs(float(sample[1])-expected) < .001
        assert sample[4] == "3" and frame["device"] == "CUDA"
        assert [(f["channel"], f["camera"], f["sample"]) for f in frame["feeds"]] == [
            (j, c, f"{c}-{i}") for j, c in enumerate(("Front","Left","Right"))]
    assert float(stats["gap"]) <= .501 and valid_photo(folder/"Dashboard.png")
    ids = {p.parent.name for p in folder.glob("*/stop.json")}
    assert ids == {p.parent.name for p in folder.glob("*/resume.json")}
    assert len(ids) == int(stats["stops"])
    expected = {"C001":("crack",16),"CL-001":("crack",22),"W001":("water",30)}
    missed = []
    if full:
        task, = folder.glob("tasks/*.json")
        assert set(read(task)["stops"]) == ids
        summary, = folder.glob("Inspection/exp-*/summary.csv")
        run, = [r for r in rows(summary) if r["status"]=="executed"]
        missed = [r["target"] for r in rows(summary.parent/"evaluation.csv") if r["result"]=="miss"]
        assert [int(run[k]) for k in ("expected","hits","false_positive","false_negative")] == [
            3, len(ids), 0, len(missed)]
    stops = []
    for sid in sorted(ids):
        p = folder/sid
        s = read(p/"resume.json")
        assert s["automatic"] and s["day"] == 3 and s["confirmFrames"] >= 2
        assert s["triggerFrame"] < s["stationaryFrame"]
        assert s["stationaryAt"] <= s["checkedAt"] <= s["savedAt"] <= s["resumedAt"]
        assert abs(s["triggerMetres"]-s["stationaryMetres"]) <= .501
        for prefix in ("trigger","stopped"):
            for cam in ("Front","Left","Right"):
                assert valid_photo(p/f"{prefix}-{cam}.png")
        item, = read(p/"archive.json")["rows"]
        assert item["confirmed"] and item["wall"] == "right"
        stops.append([item["group"], round(item["point"]["z"],3), round(s["resumedAt"]-s["stationaryAt"],3)])
    for kind, z, _ in stops:
        key, = [k for k,(label,at) in expected.items() if kind==label and abs(z-at)<=.5]
        del expected[key]
    if full:
        assert sorted(expected)==sorted(missed)
    out = {k:float(stats[k]) for k in ("wall","moving","fps","idle","gap","p95ms")}
    out.update(resolution=tokens[0], frames=len(samples), cold_ms=float(samples[0][3]), stops=stops,
               missed=list(expected), route_status=next((s for s in result.splitlines() if s.startswith("A07_ROUND ")),None))
    for key, col in (("inference",2),("total",3)):
        ms = sorted(float(r[col]) for r in samples[1:])
        out[key+"_ms"] = round(median(ms),2)
        out[key+"_p95_ms"] = ms[int(len(ms)*.95)]
    return out

if __name__ == "__main__":
    root = Path(sys.argv[1])
    results = {name:audit(root/name, name.startswith("roundtrip"))
               for name in ("standard","repeat2","repeat3","roundtrip","roundtrip2")}
    (root/"metrics.json").write_text(json.dumps(results,indent=2),encoding="utf-8")
    print(json.dumps(results))
    if any(item["missed"] or (item["route_status"] and "ok=True" not in item["route_status"])
           for item in results.values()):
        sys.exit("Review required: missed targets or failed route check. See metrics.json.")
