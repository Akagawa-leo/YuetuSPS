"""Read a completed Unity patrol and produce a task-scoped broadcast brief.

Use B-side inference records, the matching completion files and their PNGs.
An optional signed-off review is kept separate from all automated conclusions.
Never use simulator targets or evaluation CSVs. Stops, observations and
distinct archives are three different units.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path
import re

from assessment.archive_adapter import SIMULATION_BASE_DATE, TASK_RECORD_KEYS
from assessment.contracts import SCHEMA_VERSION, load_json_file, normalize_observation, validate_request
from assessment.history import category_group, coverage_state, infer_wall
from assessment.p2_integration import build_video_source_report
from assessment.p2_review import P2_PUBLICATION_SCHEMA, P2_REVIEW_SCHEMA
from assessment.report import build_report

from .contracts import atomic_json, contained_path, file_sha256, require


_KEY = re.compile(r"[a-zA-Z0-9_-]{1,80}")
_STOP = re.compile(r"([0-9]{8}-[0-9]{6}-[0-9]{3})-[0-9a-fA-F]{8}")
_LABEL = {"crack": "裂缝", "water": "渗水", "other": "其他病害"}
_SIDE = {"left": "左侧", "right": "右侧", "crown": "拱顶", "unknown": "墙面待核"}
_MEASURE = {"length": ("可见长度", "毫米"), "width": ("宽度", "毫米"), "area": ("面积", "平方厘米")}


def _task(path: Path, root: Path) -> dict:
    data = load_json_file(contained_path(root, path))
    require(isinstance(data, dict) and data.keys() <= TASK_RECORD_KEYS, "invalid_patrol_task", path.name)
    tid = data.get("taskId")
    require(isinstance(tid, str) and _KEY.fullmatch(tid) and path.stem == tid, "task_id_mismatch", path.name)
    exp = data.get("experiment")
    require(isinstance(exp, str) and _KEY.fullmatch(exp), "invalid_experiment", path.name)
    day, count, stops = data.get("day"), data.get("confirmed"), data.get("stops")
    require(type(day) is int and 1 <= day <= (date.max - SIMULATION_BASE_DATE).days + 1,
            "invalid_patrol_day", path.name)
    require(type(count) is int and count >= 0 and isinstance(stops, list)
            and all(isinstance(s, str) and s for s in stops), "invalid_task_counts", path.name)
    stamps = [m[1] for stop in stops if (m := _STOP.fullmatch(stop))]
    return {"task_id": tid, "experiment": exp, "day": (SIMULATION_BASE_DATE + timedelta(days=day-1)).isoformat(),
            "confirmed": count, "stops": len(set(stops)), "first_stop_at": min(stamps, default=None)}


def _scope(root: Path, task_id: str) -> tuple[dict, list[dict], Path]:
    require(isinstance(task_id, str) and _KEY.fullmatch(task_id) and task_id.startswith("T"),
            "invalid_task_id")
    folder = contained_path(root, "tasks", must_exist=False)
    target = _task(folder / (task_id + ".json"), folder)
    earlier = []
    for path in sorted(folder.glob("T*.json")):
        if path.stem == task_id:
            continue
        trip = _task(path, folder)
        # A repeated trip on the same date is not this trip. GUID ordering
        # never determines which of two patrols happened first.
        if trip["experiment"] == target["experiment"] and trip["day"] < target["day"]:
            # The replay UI can rewind to an earlier virtual day. Use Unity's
            # real stop IDs when available to exclude later replays, even
            # after a copy of the archive has changed all file timestamps.
            if trip["first_stop_at"] and target["first_stop_at"] and trip["first_stop_at"] > target["first_stop_at"]:
                continue
            earlier.append(trip)
    store = contained_path(root, "Inspection/exp-" + target["experiment"], must_exist=False)
    require(store.is_dir() or (not store.exists() and not target["confirmed"]), "archive_store_missing", store.name)
    return target, sorted(earlier, key=lambda t: (t["day"], t["task_id"])) + [target], store


def _records(store: Path, trips: list[dict], warnings: list[str]) -> list[dict]:
    days = {t["task_id"]: t["day"] for t in trips}
    records = []
    incomplete = 0
    # Archive.Save publishes a complete .pending-* directory by rename. Do
    # not consume staging data or infer a task from a partially copied folder.
    for folder in sorted(store.glob("obs-*")):
        path = contained_path(store, folder / "record.json", must_exist=False)
        if not path.is_file():
            incomplete += 1
            continue
        raw = load_json_file(path)
        require(isinstance(raw, dict), "invalid_observation", folder.name)
        if raw.get("task") not in days:
            continue
        if (type(raw.get("source")) is int and raw["source"] == 0) or str(raw.get("source")).lower() == "sample":
            continue
        row = normalize_observation(raw)
        require(folder.name == "obs-" + row["id"] and days[row["task"]] == row["day"],
                "observation_mismatch", folder.name)
        # No path supplied in JSON can override the photo paired with this record.
        row["photo"] = None
        records.append(row)
    if incomplete:
        warnings.append(f"实验目录有{incomplete}个观测文件夹缺少记录，无法确定任务归属，已排除。")
    return sorted(records, key=lambda r: (r["day"], r["capturedSec"], r["id"]))


def _photo(store: Path, row: dict) -> str | None:
    """Check the archived file itself. Never substitute another date's photo."""
    from PIL import Image

    ref = "obs-" + row["id"] + "/photo.png"
    path = contained_path(store, ref, must_exist=False)
    require(path == store / ref, "photo_mismatch", ref)
    if not path.is_file():
        return None
    try:
        with Image.open(path, formats=["PNG"]) as image:
            image.verify()
        # PNG.verify checks the chunk checksums, but doesn't decode the
        # compressed pixels which the compositor will actually need.
        with Image.open(path, formats=["PNG"]) as image:
            image.load()
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError):
        return None
    row["photo"] = ref
    return file_sha256(path)


def _category(row: dict) -> str:
    group = category_group(row["category"])
    if group == "渗漏":
        return "water"
    return group if group in _LABEL else "other"


def _number(value: float) -> str:
    return f"{value:.6f}".rstrip("0").rstrip(".")


def _entry(row: dict, store: Path, digest: str | None) -> dict:
    category = _category(row)
    wall = _SIDE[infer_wall(row)]
    loc = wall if row["zM"] is None else f'{wall} {_number(row["zM"])} 米'
    values = []
    if category == "crack":
        if row["lengthMm"] is not None:
            values.append(f'可见长度 {_number(row["lengthMm"])} 毫米')
        if row["widthMm"] is not None:
            values.append(f'宽度 {_number(row["widthMm"])} 毫米')
    elif category == "water" and row["areaCm2"] is not None:
        values.append(f'面积 {_number(row["areaCm2"])} 平方厘米')
    value = "，".join(values) or {"crack": "长度未测", "water": "面积未测", "other": "未测量"}[category]
    coverage = coverage_state(row)
    detail = {"complete": "覆盖完整", "partial": "部分覆盖", "unknown": "覆盖待核"}[coverage]
    if not digest:
        detail += "，原图不可用"
    return {
        "day": row["day"], "task_id": row["task"], "observation_id": row["id"],
        "photo": str(store / row["photo"]) if digest else None, "photo_sha256": digest,
        "category": category, "label": _LABEL[category], "location": loc, "camera": row["camera"],
        "frame": row["frame"], "captured_sec": row["capturedSec"], "missing_reason": row["missingReason"],
        "length_mm": row["lengthMm"], "width_mm": row["widthMm"], "area_cm2": row["areaCm2"],
        "value": value, "detail": detail, "coverage": coverage,
        "state": "review" if row["decision"] == "review" else "observed",
    }


def _timeline(rows: list[dict], trips: list[dict], entries: dict) -> list[dict]:
    per_trip = defaultdict(list)
    for row in rows:
        per_trip[row["task"]].append(entries[row["id"]])
    history = []
    # The rule adapter sorts a given day's tasks by ID for reproducible
    # hashes. For replay, prefer the actual stop time and start at the first
    # observation, never an unrelated earlier trip on the same day.
    for trip in sorted(trips, key=lambda t: (t["day"], t["first_stop_at"] or "", t["task_id"])):
        items = per_trip[trip["task_id"]]
        if items:
            history.extend(items)
        elif history:
            history.append({
                "day": trip["day"], "task_id": trip["task_id"], "observation_id": None,
                "photo": None, "photo_sha256": None, "location": "", "coverage": "unknown",
                "frame": None, "captured_sec": None, "missing_reason": None,
                "length_mm": None, "width_mm": None, "area_cm2": None, "state": "missing",
                "value": "本趟无关联记录", "detail": "覆盖未核实，不能判定病害消失",
            })
    return history


def _publication(rule: dict, assessment_root, warnings: list[str]) -> tuple[dict, str, str | None]:
    """Accept only the newest matching run, never a pending AI advisory.

    The assessment ID covers the normalized input (including task IDs, photos
    and measurements) and rule versions. Replay the formal decision filter and
    compare its output with the saved video copy before using the publication.
    """
    fallback = rule, "rules", None
    if not assessment_root:
        return fallback
    root = Path(assessment_root).resolve()
    rid = rule["assessment_id"]
    path = contained_path(root, Path(rule["experiment_id"]) / rid, must_exist=False)
    runs = contained_path(path, "p2_runs", must_exist=False)
    try:
        latest = max((run for run in runs.glob("*") if run.is_dir()),
                     key=lambda p: (p.stat().st_mtime_ns, p.name), default=None)
        if not latest:
            return fallback
        base = load_json_file(contained_path(path, "result.json"))
        if base != {**rule, "generated_at": base["generated_at"]}:
            raise ValueError("rule snapshot mismatch")
        latest = contained_path(runs, latest, must_exist=False)
        review = load_json_file(contained_path(latest, "review.json"))
        publication = load_json_file(contained_path(latest, "publication.json"))
        source_path = contained_path(latest, "video_source_report.json")
        if (review["schema"] != P2_REVIEW_SCHEMA or publication["schema"] != P2_PUBLICATION_SCHEMA
                or any(publication[key] != rule[key] or review[key] != rule[key]
                       for key in ("assessment_id", "experiment_id", "archive_id"))
                or any(publication[key] != rule[key] for key in ("baseline_day", "review_day"))
                or publication["status"] != review["status"]
                or review["status"] not in ("ai_reviewed", "partial_fallback")
                or not isinstance(review["decisions"], list)
                or (latest / "integration_error.json").exists()):
            raise ValueError("no validated review")
        verified, errors = build_video_source_report(base, review)
        if errors or verified != load_json_file(source_path):
            raise ValueError("video source mismatch")
        return verified, review["status"], str(source_path)
    except (OSError, ValueError, TypeError, AttributeError, KeyError, IndexError):
        warnings.append(f"{rid} 没有可核对的正式审查结果，已采用规则报告。")
        return fallback


def _report(rows, trips, pending, report_dir, assessment_root, warnings):
    target = trips[-1]
    days = sorted({trip["day"] for trip in trips})
    if len(days) < 2:
        return None, None, "single_day", None
    # Compare with the most recent prior observation. Missing trips remain
    # visible in the history. Never manufacture a baseline for a first patrol.
    today = target["day"]
    baseline = max((r["day"] for r in rows if r["day"] < today), default=days[-2])
    pair = {baseline, today}
    request = validate_request({
        "schema_version": SCHEMA_VERSION, "experiment_id": target["experiment"],
        "archive_id": rows[-1]["archive"], "baseline_day": baseline, "review_day": today,
        "tasks": [{"day": t["day"], "task_id": t["task_id"], "state": "done"}
                  for t in trips if t["day"] in pair],
        "observations": sorted([r for r in rows + pending if r["day"] in pair],
                               key=lambda r: (r["day"], r["id"])),
    })
    rule, _ = build_report(request)
    report, source, publication = _publication(rule, assessment_root, warnings)
    output = None
    if report_dir is not None:
        output = atomic_json(Path(report_dir).resolve() / (rule["assessment_id"] + ".json"), report)
    return report, str(output) if output else None, source, publication


def _can_compare(change: dict | None) -> bool:
    if not change or not change["comparable"] or change["raw_delta"] is None:
        return False
    # Unity does not currently record calibration versions. Unknown versions
    # permit arithmetic only. A recorded change of scale blocks even that
    # value from contributing to the broadcast's increase count.
    before, after = change["baseline_calibration_version"], change["review_calibration_version"]
    return not (before and after and before != after)


def _interpret(rows, today, report, group):
    if not any(r["day"] < today for r in rows):
        if any(row["decision"] == "new" for row in rows):
            return "new", "本次新建档案，缺少历史对照，暂不判定变化。", None
        return "unknown", "没有找到可核对的历史记录，暂不判定变化。", None
    if group == "other" or not report:
        return "unknown", "缺少可比测值，需要人工复核。", None
    if any(g["code"] == "archive_association_paused" for g in report["missing_evidence"]):
        return "review", "档案关联存在冲突，已暂停比较，请核对位置和原图。", None
    changes = {c["metric"]: c for c in report["changes"]}
    primary = "area" if group == "water" else "length"
    if primary == "length" and changes["length"]["raw_delta"] is None and changes["width"]["raw_delta"] is not None:
        primary = "width"
    change = changes[primary]
    name, unit = _MEASURE[primary]
    if change["raw_delta"] is None:
        return "unknown", f"{name}缺少有效对照，暂不判定变化。", change
    delta = change["raw_delta"]
    signed = ("正" if delta > 0 else "负" if delta < 0 else "") + _number(abs(delta))
    if not _can_compare(change):
        return "review", f"{name}原始差值为{signed}{unit}。两期不可比，不判趋势。", change
    return "review", f"{name}原始差值为{signed}{unit}。判定条件不足，不能据此确认恶化。", change


def _reviews(root: Path, target: dict, current: list[dict], warnings: list[str]):
    """A reviewed archive must reference one assigned observation on this trip.

    Invalid or ambiguous submissions are ignored as a whole, never converted
    to negative decisions. No review document is modified by video generation.
    """
    def documented(value, limit):
        return (isinstance(value, str) and value.strip() and len(value) <= limit
                and all(c.isprintable() for c in value))

    try:
        path = contained_path(root, f'patrol_reviews/{target["task_id"]}.json', must_exist=False)
        if not path.exists():
            return {}, None
        data = load_json_file(path)
        require(isinstance(data, dict) and set(data) == {"task_id", "experiment", "reviewer", "items"}
                and data["task_id"] == target["task_id"] and data["experiment"] == target["experiment"]
                and documented(data["reviewer"], 80) and isinstance(data["items"], list),
                "invalid_patrol_review")
        linked = {(r["archive"], r["id"]) for r in current if r["archive"]}
        accepted = {}
        for item in data["items"]:
            require(isinstance(item, dict) and set(item) == {"archive_id", "observation_id", "decision", "basis"}
                    and (item["archive_id"], item["observation_id"]) in linked
                    and item["archive_id"] not in accepted
                    and item["decision"] in ("worsened", "not_worsened")
                    and documented(item["basis"], 600), "invalid_patrol_review_item")
            accepted[item["archive_id"]] = item
        return accepted, data["reviewer"]
    except (OSError, TypeError, ValueError):
        warnings.append("人工复核文件不完整、重复或与本趟记录不符，本次未采纳该文件。")
        return {}, None


def build_patrol_evidence(root, task_id: str, *, report_dir=None, assessment_root=None) -> dict:
    """Build one JSON-compatible brief for the specified completed round trip."""
    root = Path(root).resolve()
    target, trips, store = _scope(root, task_id)
    warnings = []
    rows = _records(store, trips, warnings)
    today = target["day"]
    current = [r for r in rows if r["task"] == task_id]
    require(current or not target["confirmed"], "confirmed_without_archive", task_id)
    archives = {r["archive"] for r in current if r["archive"]}
    prior = {r["archive"] for r in rows if r["archive"] and r["day"] < today}
    pending = [r for r in rows if r["decision"] == "review"]
    grouped = defaultdict(list)
    entries = {}
    for row in rows:
        if row["archive"] in archives or row["decision"] == "review":
            if row["archive"]:
                grouped[row["archive"]].append(row)
            entries[row["id"]] = _entry(row, store, _photo(store, row))
    unresolved = [entries[r["id"]] for r in pending if r["task"] == task_id]
    cases, actions = [], []
    reviews, reviewer = _reviews(root, target, current, warnings)
    if unresolved:
        actions.append("人工核对待复核照片和档案归属，确认后再比较。")
    if not current:
        warnings.append("本次未归档有效推理记录，检测有效性和覆盖范围待核实。")
        actions.append("核对本次巡检覆盖范围和检测状态，必要时补巡。")
    if prior - archives:
        actions.append("核对本趟缺少关联记录的历史档案，不把缺测当作病害消失。")
    missing_photos = sum(not entries[r["id"]]["photo"] for r in current)
    if missing_photos:
        warnings.append(f"本趟有{missing_photos}条记录缺少可用原图。")
        actions.append("核对原图保存情况，补拍缺失的照片。")
    if len(current) < target["confirmed"]:
        warnings.append("已保存观测少于任务确认数，需核对档案完整性。")

    counts = Counter()
    for archive, seq in sorted(grouped.items()):
        latest = entries[seq[-1]["id"]]
        group = latest["category"]
        counts[group] += 1
        label_id = f'{_LABEL[group]}{counts[group]:02d}'
        report, path, source, publication = _report(seq, trips, pending, report_dir, assessment_root, warnings)
        status, conclusion, change = _interpret(seq, today, report, group)
        comparable = _can_compare(change)
        raw_increase = comparable and change["raw_delta"] > 0
        history = _timeline(seq, trips, entries)
        analysis = report["overall_analysis"] if report else {}
        case_actions = list(analysis.get("recheck_conditions", []))
        if report:
            case_actions.extend(report["followup_actions"])
        if not case_actions:
            case_actions.append("复查时按相同机位拍摄完整区域，记录测量值和覆盖范围。")
        counts[status] += 1
        counts["comparable"] += int(comparable)
        counts["raw_increase"] += int(raw_increase)
        review = reviews.get(archive)
        if review:
            status = review["decision"]
        cases.append({
            "archive_id": archive, "category": group, "label": latest["label"], "label_id": label_id,
            "title": label_id + " · " + latest["location"], "location": latest["location"],
            "status": status, "history": history, "conclusion": conclusion, "actions": case_actions,
            "formal_conclusion": analysis.get("summary"),
            "report": path, "source": source, "publication": publication,
            "assessment_id": report["assessment_id"] if report else None,
            "baseline_day": report["baseline_day"] if report else None,
            "baseline_observation_id": change["baseline_observation_id"] if change else None,
            "review_observation_id": change["review_observation_id"] if change else None,
            "metric": change["metric"] if change else None, "comparable": comparable,
            "raw_delta": change["raw_delta"] if change else None,
            "raw_increase": raw_increase, "review": review,
        })

    def priority(case):
        photos = sum(bool(point["photo"]) for point in case["history"])
        return (case["status"] != "worsened", not bool(photos), not case["raw_increase"],
                -photos, -len(case["history"]), case["label_id"])

    cases.sort(key=priority)
    for case in cases:
        actions.extend(case["actions"])
    # Assessment 1.2 only supports definitive trends in explicitly configured
    # *test fixtures*. Never turn a real patrol's arithmetic delta into a count
    # of engineering deterioration, or report an unavailable count as zero.
    summary = {key: counts[key] for key in ("crack", "water", "other", "new", "comparable", "raw_increase")}
    worsened = sum(item["decision"] == "worsened" for item in reviews.values()) if reviews else None
    summary.update(total=len(cases), pending=len(unresolved), missing_photos=missing_photos,
                   not_seen=len(prior - archives), unassessable=len(cases) - counts["comparable"],
                   reviewed=len(reviews), worsened=worsened)
    return {
        **target, "counts": summary, "cases": cases, "pending": unresolved,
        "warnings": warnings, "actions": list(dict.fromkeys(actions)), "reviewer": reviewer,
        "count_basis": "本趟推理记录按病害档案去重，未归档观测另列待复核。",
        "trend_limit": ("恶化处数仅统计本趟已人工复核的档案，未复核项仍待确认。" if reviews
                        else "本趟尚无有效的人工复核结论，无法确认恶化处数。"),
    }
