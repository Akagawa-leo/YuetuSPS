"""Audit committed Unity records independently. No inference or changes to source records."""
import csv
import json
from collections import Counter
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1] / "LocalData" / "验证记录"


def rows(p):
    with p.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def read(p):
    return json.loads(p.read_text(encoding="utf-8-sig"))


def audit_reports(path):
    summary = rows(path / "summary.csv")
    obs = rows(path / "observations.csv")
    ev = rows(path / "evaluation.csv")
    keys = {(t["day"], t["task"]): t for t in summary}
    assert len(keys) == len(summary), "duplicate tasks"
    for o in obs:
        if o["source"] == "Inference":
            assert (o["day"], o["task"]) in keys, o["id"]
            assert sum(r["observation"] == o["id"] for r in ev) == 1
    for key, t in keys.items():
        group = [o for o in ev if (o["day"], o["task"]) == key]
        assert group
        if t["status"] != "executed":
            assert all(o["result"] == t["status"] for o in group)
            assert not any(t[c] for c in ("hits","expected","false_positive","false_negative"))
            continue
        for col, kind in (("hits","hit"),("false_positive","false_positive"),("false_negative","miss")):
            assert int(t[col]) == sum(o["result"] == kind for o in group), t
    return summary, obs, ev


def check_history():
    folder = ROOT / "History"
    total = Counter()
    for path in (folder / "Inspection").glob("exp-*"):
        summary, obs, ev = audit_reports(path)
        saved = {t["taskId"] for t in map(read, (folder / "tasks").glob("T*.json"))
                 if t["experiment"] == path.name[4:]}
        assert saved == {r["task"] for r in summary if r["status"] == "executed"}
        total.update(r["status"] for r in summary)
        total["observations"] += len(obs)
    print("History", dict(total))


def valid_photo(p):
    return p.is_file() and p.stat().st_size > 8 and cv2.imdecode(np.fromfile(p, np.uint8), 1) is not None


def audit_run(folder, days):
    reports = max(folder.glob("Inspection/exp-*/summary.csv"), key=lambda p:p.stat().st_mtime_ns).parent
    summary, obs, ev = audit_reports(reports)
    by_date = sorted(summary, key=lambda r:r["day"])
    assert len(by_date) == days and by_date[0]["status"] == "not_run"
    results = []
    for day, task in enumerate(by_date, 1):
        task_id = task["task"]
        bad, photos, stops, alerts = [], [], [], []
        group = [r for r in ev if r["task"] == task_id]
        if day > 1:
            record = read(folder / "tasks" / (task_id + ".json"))
            assert record["day"] == day and record["experiment"] == reports.name[4:]
            assert record["taskId"] == task_id and task["status"] == "executed"
            stops = record["stops"]
            alerts = [json.loads(line) for line in (folder / "announcements" / (task_id + ".jsonl")).read_text(encoding="utf-8-sig").splitlines()]
            assert len({a["eventId"] for a in alerts}) == len(alerts)
            assert alerts[0]["type"] == "patrol_started" and alerts[-1]["type"] == "patrol_completed"
            assert len(stops) == len(set(stops))
            for stop in stops:
                directory = folder / stop
                state = read(directory / "resume.json")
                assert state["day"] == day and 0 < state["checkedAt"] <= state["savedAt"] <= state["resumedAt"]
                photos.extend(directory / f"{frame}-{cam}.png" for frame in ("trigger","stopped") for cam in ("Front","Left","Right"))
                for item in read(directory / "archive.json")["rows"]:
                    assert any(o["task"] == task_id and o["id"] == item["observation"] for o in obs)
                    if not item["confirmed"]:
                        bad.append("unconfirmed:"+stop)
            photos.extend(reports / o["photo"] for o in obs if o["task"] == task_id)
            bad.extend(str(p.relative_to(folder)) for p in photos if not valid_photo(p))
        results.append(dict(**task, stops=len(stops), photos=len(photos), failures=sum(a["type"]=="patrol_failed" for a in alerts),
                            missed=" ".join(o["target"] for o in group if o["result"] == "miss"),
                            issues=" ".join(bad)))
    with (reports / "daily.csv").open("w", newline="", encoding="utf-8-sig") as out:
        writer = csv.DictWriter(out, fieldnames=results[0].keys())
        writer.writeheader()
        writer.writerows(results)
    print(reports.name, len(results), "days", {k:sum(int(t[k] or 0) for t in results)
          for k in ("expected","hits","false_positive","false_negative","stops","photos","failures")})
    assert not any(t["issues"] or t["failures"] for t in results), "Check daily.csv"
    return reports


if __name__ == "__main__":
    check_history()
    audit_run(ROOT / "Standard30", 30)
