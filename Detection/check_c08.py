"""Verify Unity C08 integration logs. Only read the isolated validation runs."""
import json
from pathlib import Path

base = Path(__file__).resolve().parents[1] / "LocalData" / "验证记录"
route, retry = base / "C08", base / "C08重试"


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def lines(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines()]


def verify(root, file, failed=False):
    events = lines(file)
    expected = (["patrol_started", "patrol_failed", "patrol_failed", "fault_confirmed"]
                if failed else ["patrol_started", "fault_confirmed", "patrol_completed"])
    assert [e["type"] for e in events] == expected, file
    assert len({e["eventId"] for e in events}) == len(events)
    day = events[0]["day"]
    for e in events:
        assert e["taskId"] == file.stem and e["eventId"].startswith(file.stem + "-")
        assert e["day"] == day and e["text"].strip()
        if e["type"] != "fault_confirmed":
            assert "mileageM" not in e
    fault = next(e for e in events if e["type"] == "fault_confirmed")
    stop = fault["eventId"][len(file.stem)+1:-len("-confirmed")]
    saved = read(root / stop / "resume.json")
    assert saved["id"] == stop and saved["day"] == day
    assert 0 < saved["checkedAt"] <= saved["savedAt"] <= saved["resumedAt"]
    confirmed = [h for h in saved["observations"] if h["confirmed"]]
    assert len(confirmed) == 1
    assert fault["mileageM"] == round(confirmed[0]["box"]["point"]["z"])
    if failed:
        assert saved["checkRetries"] == saved["saveRetries"] == 1
        assert not (root / "tasks" / (file.stem + ".json")).exists()
    else:
        summary = read(root / "tasks" / (file.stem + ".json"))
        assert summary["taskId"] == file.stem and summary["day"] == day
        assert summary["stops"] == [stop] and summary["confirmed"] == 1
        assert summary["experiment"] == saved["experiment"]
    print(file.stem, "day", day, "OK", " -> ".join(expected))
    return events


if __name__ == "__main__":
    files = sorted((route / "announcements").glob("T*.jsonl"), key=lambda f: f.stat().st_mtime_ns)
    runs = [verify(route, file) for file in files[-2:]]
    assert [run[0]["day"] for run in runs] == [2, 3]
    failure = verify(retry, max((retry / "announcements").glob("T*.jsonl"),
                                key=lambda f: f.stat().st_mtime_ns), True)
    merged = lines(max(route.glob("fixtures/*/announcements/fixture.jsonl"),
                       key=lambda f: f.stat().st_mtime_ns))
    assert len(merged) == 1 and "2 处" in merged[0]["text"] and "mileageM" not in merged[0]
    examples = {"day2": runs[0], "day3": runs[1], "retry": failure, "mergedFixture": merged}
    (route / "播报样例.json").write_text(json.dumps(examples, ensure_ascii=False, indent=2),
                                         encoding="utf-8")
