"""Adapter from the Unity B-side Archive store to a validated P1 request.

Only the explicitly selected experiment root is inspected::

    <archive_store>/exp-<experiment>/obs-<id>/record.json   (+ optional photo.png)

Only records with ``source == Source.Inference`` (1) are considered. Records
are selected by the explicit archive id and baseline/review dates; review rows
(``decision == Review``, archive null) from those dates go to the pending-review
list. Optional task records are read only when ``tasks_dir`` is explicitly
passed (direct ``T*.json`` files there); the shared task state is recorded as
``done`` because Unity writes these files only after finishing a patrol task.

B-side records do not carry a stop index, so the adapter does not fabricate
observation-to-stop links; callers may explicitly supply ``stop_id`` in a JSON
snapshot when the exporter can verify it (one stop with multiple photos then
counts once).

Nothing else is opened: no evaluation.csv/summary.csv, no C-side PatrolArchive
``archive.json``, no project-wide search, no image bytes, and no unknown fields.
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from pathlib import Path

from .contracts import (
    SCHEMA_VERSION,
    ContractError,
    _check_keys,
    _scan_forbidden,
    load_json_file,
    validate_request,
)

ARCHIVE_RECORD_KEYS = {
    "id",
    "task",
    "day",
    "frame",
    "camera",
    "category",
    "archive",
    "decision",
    "source",
    "capturedSec",
    "stoppedSec",
    "xM",
    "yM",
    "zM",
    "confidence",
    "lengthMm",
    "widthMm",
    "areaCm2",
    "coverage",
    "missingReason",
}
TASK_RECORD_KEYS = {
    "taskId",
    "experiment",
    "day",
    "confirmed",
    "stops",
    "targetsRecorded",
    "crackLabVisible",
}
_ID_RE = re.compile(r"\A[A-Za-z0-9_-]{1,80}\Z")
_DAY_RE = re.compile(r"\A\d{4}-\d{2}-\d{2}\Z")
_DECISIONS = {0: "review", 1: "new", 2: "matched"}
_SOURCES = {0: "sample", 1: "inference"}
# UnifiedPatrolBridge.BaseDate = 2026-01-01; PatrolTaskRecord.day starts at 1.
SIMULATION_BASE_DATE = date(2026, 1, 1)


class AdapterError(ContractError):
    """Raised when the Unity archive store cannot be read safely."""


def _identifier(value, code: str) -> str:
    if not isinstance(value, str) or not _ID_RE.fullmatch(value.strip()):
        raise AdapterError(code, f"invalid identifier {value!r}")
    return value.strip()


def _sim_day(value) -> str:
    if not isinstance(value, str) or not _DAY_RE.fullmatch(value.strip()):
        raise AdapterError("invalid_day", f"expected YYYY-MM-DD, got {value!r}")
    text = value.strip()
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError as exc:
        raise AdapterError("invalid_day", f"{value!r} is not a calendar date") from exc


def _within(path: Path, root: Path) -> Path:
    resolved_root = root.resolve()
    resolved = path.resolve()
    if not resolved.is_relative_to(resolved_root):
        raise AdapterError("path_escape", f"{path} resolves outside {root}")
    return resolved


def _check_record_base(obj: dict, label: str) -> None:
    if not isinstance(obj, dict):
        raise AdapterError("invalid_archive_record", f"{label}: expected JSON object")
    try:
        _scan_forbidden(obj)
    except ContractError as exc:
        raise AdapterError(exc.code, f"{label}: {exc.message}") from exc


def _check_record_keys(obj: dict, allowed: set[str], label: str) -> None:
    _check_record_base(obj, label)
    _check_keys(obj, allowed, label)


def _record_source(obj: dict, label: str) -> str:
    raw = obj.get("source")
    if isinstance(raw, bool):
        raise AdapterError("invalid_archive_record", f"{label}.source")
    if isinstance(raw, int):
        if raw not in _SOURCES:
            raise AdapterError("invalid_archive_record", f"{label}.source")
        return _SOURCES[raw]
    if isinstance(raw, str) and raw.lower() in {"sample", "inference"}:
        return raw.lower()
    raise AdapterError("invalid_archive_record", f"{label}.source")


def _record_decision(obj: dict, label: str) -> str:
    raw = obj.get("decision")
    if isinstance(raw, bool):
        raise AdapterError("invalid_archive_record", f"{label}.decision")
    if isinstance(raw, int):
        if raw not in _DECISIONS:
            raise AdapterError("invalid_archive_record", f"{label}.decision")
        return _DECISIONS[raw]
    if isinstance(raw, str) and raw.lower() in {"review", "new", "matched"}:
        return raw.lower()
    raise AdapterError("invalid_archive_record", f"{label}.decision")


def _load_archive_observations(
    experiment_root: Path,
    archive_id: str,
    baseline_day: str,
    review_day: str,
) -> list[dict]:
    selected_days = {baseline_day, review_day}
    observations: list[dict] = []
    entries = sorted(experiment_root.iterdir(), key=lambda item: item.name)
    for entry in entries:
        if not entry.name.startswith("obs-"):
            continue
        suffix = entry.name[4:]
        if not entry.is_dir() or not _ID_RE.fullmatch(suffix):
            raise AdapterError("invalid_archive_record", f"invalid observation folder {entry.name}")
        obs_dir = _within(entry, experiment_root)
        record_path = obs_dir / "record.json"
        if not record_path.is_file():
            raise AdapterError("archive_record_missing", f"{entry.name}/record.json")
        _within(record_path, experiment_root)
        obj = load_json_file(record_path)
        _check_record_base(obj, entry.name + "/record.json")

        obs_id = _identifier(obj.get("id"), "invalid_archive_record")
        if obs_id != suffix:
            raise AdapterError(
                "archive_record_conflict",
                f"{entry.name}/record.json id does not match folder ({obs_id})",
            )
        day = _sim_day(obj.get("day"))
        source = _record_source(obj, entry.name)
        decision = _record_decision(obj, entry.name)
        archive = obj.get("archive")
        if archive is not None:
            archive = _identifier(archive, "invalid_archive_record") if archive != "" else None

        if source != "inference":
            # Sample data is not B-side inference history.
            continue
        if day not in selected_days:
            continue
        if decision == "review":
            if archive is not None:
                raise AdapterError(
                    "invalid_archive_record",
                    f"{entry.name}: review observation must have null archive",
                )
        elif archive is None:
            raise AdapterError(
                "invalid_archive_record",
                f"{entry.name}: {decision} observation has no archive",
            )
        elif archive != archive_id:
            # Different archive in the same experiment: explicitly out of scope.
            continue

        _check_keys(obj, ARCHIVE_RECORD_KEYS, entry.name + "/record.json")

        photo_ref = None
        photo_path = obs_dir / "photo.png"
        if photo_path.is_file():
            try:
                _within(photo_path, experiment_root)
            except AdapterError:
                photo_ref = None
            else:
                photo_ref = f"obs-{obs_id}/photo.png"

        row = {key: obj.get(key) for key in ARCHIVE_RECORD_KEYS}
        row["source"] = "inference"
        row["decision"] = decision
        row["photo"] = photo_ref
        observations.append(row)

    return observations


def _load_tasks(
    tasks_dir, experiment: str, baseline_day: str, review_day: str
) -> list[dict]:
    if tasks_dir is None:
        return []
    root = Path(tasks_dir)
    if not root.exists() or not root.is_dir():
        raise AdapterError("tasks_dir_missing", str(tasks_dir))
    selected_days = {baseline_day, review_day}
    tasks: list[dict] = []
    for entry in sorted(root.iterdir(), key=lambda item: item.name):
        if not entry.is_file() or not (entry.name.startswith("T") and entry.name.endswith(".json")):
            continue
        resolved = _within(entry, root)
        obj = load_json_file(resolved)
        _check_record_keys(obj, TASK_RECORD_KEYS, entry.name)
        task_id = _identifier(obj.get("taskId"), "invalid_task_record")
        if entry.name != task_id + ".json":
            raise AdapterError("task_record_conflict", f"{entry.name} does not match taskId {task_id}")
        if obj.get("experiment") != experiment:
            continue
        day_number = obj.get("day")
        if isinstance(day_number, bool) or not isinstance(day_number, int) or day_number < 1:
            raise AdapterError("invalid_task_record", f"{entry.name}: invalid day")
        day = (SIMULATION_BASE_DATE + timedelta(days=day_number - 1)).isoformat()
        if day not in selected_days:
            continue
        tasks.append(
            {
                "task_id": task_id,
                "day": day,
                "state": "done",
                "coverage_evidence": None,
                "detection_valid": None,
            }
        )
    return tasks


def load_archive_request(
    archive_store,
    experiment: str,
    archive_id: str,
    baseline_day: str,
    review_day: str,
    *,
    tasks_dir=None,
) -> dict:
    """Read the explicitly selected Unity B-side archive slice into a request."""
    experiment = _identifier(experiment, "invalid_identifier")
    archive_id = _identifier(archive_id, "invalid_identifier")
    baseline_day = _sim_day(baseline_day)
    review_day = _sim_day(review_day)
    if baseline_day >= review_day:
        raise AdapterError("invalid_day_order", "review_day must be later than baseline_day")

    store = Path(archive_store)
    if not store.exists() or not store.is_dir():
        raise AdapterError("archive_store_missing", str(archive_store))
    experiment_root = _within(Path(archive_store) / ("exp-" + experiment), store)
    if not experiment_root.exists() or not experiment_root.is_dir():
        raise AdapterError("archive_store_missing", f"exp-{experiment}")

    observations = _load_archive_observations(
        experiment_root, archive_id, baseline_day, review_day
    )
    tasks = _load_tasks(tasks_dir, experiment, baseline_day, review_day)
    observations.sort(key=lambda item: (str(item.get("day")), str(item.get("id"))))
    tasks.sort(key=lambda item: (item["day"], item["task_id"]))

    raw = {
        "schema_version": SCHEMA_VERSION,
        "experiment_id": experiment,
        "archive_id": archive_id,
        "baseline_day": baseline_day,
        "review_day": review_day,
        "tasks": tasks,
        "observations": observations,
    }
    return validate_request(raw)
