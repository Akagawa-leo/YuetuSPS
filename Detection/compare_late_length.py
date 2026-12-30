"""Pair late-window live measurements with archived C07-3 and C07-4 replays."""
import argparse
import csv
import json
from pathlib import Path
from compare_length import indexed, summarize


def paired(base, current):
    result = []
    for key in sorted(current):
        row, old = current[key], base[key]
        assert row["wall"] == old["wall"], key
        for field in ("visibleRefMM", "meshMM"):
            assert abs(float(row[field]) - float(old[field])) < .2, (key, field)
        result.append(dict(row, oldStatus=old["newStatus"], oldMM=old["newMM"]))
    return result


def compare(original, replay, live, output):
    base, revised, actual = map(indexed, (original, replay, live))
    assert base.keys() == revised.keys()
    assert set(actual) == {key for key in base if 16 <= key[0] <= 30}
    assert {day for day, _ in actual} == set(range(16, 31))
    for key, row in actual.items():
        # The live CSV has the archived runtime estimate and its independent replay.
        assert row["oldStatus"] == row["newStatus"] == revised[key]["newStatus"], key
        for value in (row["oldMM"], revised[key]["newMM"]):
            assert abs(float(value) - float(row["newMM"])) < .2, key
    history = paired(base, revised)
    rows = paired(base, actual)
    metrics = {"live_16_30": summarize(rows),
               "early_replay_2_15": summarize([r for r in history if int(r["day"]) < 16]),
               "late_17_30": summarize([r for r in rows if int(r["day"]) >= 17])}
    for site in sorted({r["site"] for r in rows}):
        metrics[site] = summarize([r for r in rows if r["site"] == site])
    output.mkdir(parents=True, exist_ok=True)
    with (output / "measures.csv").open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    (output / "measurement_metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf8")
    print(metrics["live_16_30"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("original", "replay", "live", "output"):
        parser.add_argument(name, type=Path)
    compare(**vars(parser.parse_args()))
