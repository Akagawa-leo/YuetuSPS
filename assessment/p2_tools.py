"""P2 evidence tools: bounded, read-only evidence access for the review model.

This module implements the six controlled evidence tools described in the P2
taskbook behind one shared callable interface::

    toolbox = build_toolbox(report, context_path=..., archive_store=...)
    result = toolbox.tools(name, args)      # shared interface tools(name, args)
    # or: tools = make_tools(report, ...); result = tools(name, args)

Tool names (``TOOL_NAMES``)::

    query_history
    query_nearby_defects
    query_measurement
    query_fmea
    search_knowledge
    request_recheck

Every call returns a plain dict with at least::

    {
        "tool": <name>,
        "status": "ok" | "no_records" | "not_covered" | "not_detected" | "request_failed",
        "records": [{"evidence_id": ..., ...}, ...],
        "query": {...},
        "scope": {...},            # explicit assessment/archive/cutoff scope
        "cutoff_date": "YYYY-MM-DD",  # effective read cutoff (no future archive access)
        "time_range": {"earliest_day": ..., "latest_day": ...},
        "provenance": {...},       # source ids, snapshot/report hashes, adapter version
        "missing": {...},          # distinctions: not covered / not detected / no records / failed
        "distinctions": {...},     # boolean counterparts of the four missing states
        "filtered": {...},         # future / mismatch / permission / review counts
        "limitations": [...],
        "disclosure": "...",
    }

Inputs
------
* ``report``: the validated baseline P1 rule report (``assessment.contracts``).
* ``context_path`` / ``context``: optional validated contextual snapshot file
  (schema ``p2-context-v1``) that may add earlier patrol periods, comparison
  targets and coverage facts.  It must match the report experiment/archive and
  its cutoff may not exceed the report review day.  Hidden-truth keys are
  rejected fail-closed.  Snapshot keys:
  ``schema_version="p2-context-v1"``, ``experiment_id``, ``archive_id``,
  ``cutoff_date``, optional ``permissions={read,tools,archives}``,
  ``related_targets`` (note: the key ``targets`` is forbidden by the shared
  contract scan; entries are ``{archive_id, role:"target"|"comparison",
  relation, same_batch, distance_m, region, wall, category_group, category,
  note}``), ``observations`` (normalized observation field whitelist, source
  must be ``inference``), and ``coverage`` (``{archive_id, day, task_id,
  task_state, coverage, detection_valid, reason}``).  Multiple ``coverage`` or
  observation rows may cover any patrol days; rows after the effective cutoff
  are counted in ``filtered.future`` and never returned.
* ``archive_store`` (+ ``experiment``, ``archive``): optional explicit Unity
  B-side archive root (``<store>/exp-<experiment>/obs-<id>/record.json``), read
  with the same whitelist as ``assessment.archive_adapter``; only observations
  with ``day <= cutoff`` and permitted archive ids are exposed.  No image bytes,
  no evaluation/summary tables and no other directories are opened.

Knowledge distinction
---------------------
* ``query_fmea`` returns only the two curated FMEA reference chains from
  ``assessment/knowledge/reference_seed.json`` (``reference_only: true``,
  ``formal_clause: false``, interventions never auto-recommended).
* ``search_knowledge`` keeps two strictly separate layers: approved formal
  clauses through ``assessment.formal_retrieval`` (only human-approved clauses
  with confirmed rights, effective date and target scope; the shipped registry
  has 0 approved clauses and that is normal, disclosed as ``none_eligible``)
  and reference-only atoms through the existing offline lexical baseline or
  optional local LightRAG index.  Reference atoms are never promoted to formal
  citations and test registries stay in their caller-supplied temporary path.
* ``request_recheck`` only proposes or, with explicit ``mode="queue"`` and
  ``confirmed=True``, writes a validated pending-recheck item to the explicit
  queue file passed to ``build_toolbox``.  It never controls devices or
  performs machine actions (``machine_action: false``, ``device_control: false``).
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import tempfile
from datetime import date
from pathlib import Path

from .archive_adapter import ARCHIVE_RECORD_KEYS
from .contracts import (
    ContractError,
    _check_keys,
    _scan_forbidden,
    canonical_json,
    load_json_file,
    normalize_observation,
    validate_report,
)
from .formal_retrieval import build_formal_clause_context
from .history import (
    POSITION_TOLERANCE_M,
    camera_status_valid,
    category_group,
    coverage_state,
    infer_wall,
)
from .reference_kb import corpus_content_hash, load_reference_corpus, search_reference_corpus
from .references import CURATED_CHAINS, load_reference_seed

P2_TOOLS_VERSION = "p2-tools-v1"
CONTEXT_SCHEMA_VERSION = "p2-context-v1"
RECHECK_QUEUE_SCHEMA_VERSION = "p2-recheck-queue-v1"

TOOL_NAMES = (
    "query_history",
    "query_nearby_defects",
    "query_measurement",
    "query_fmea",
    "search_knowledge",
    "request_recheck",
)
TOOL_STATUSES = ("ok", "no_records", "not_covered", "not_detected", "request_failed")

_ID_RE = re.compile(r"\A[A-Za-z0-9_-]{1,80}\Z")
_DAY_RE = re.compile(r"\A\d{4}-\d{2}-\d{2}\Z")
_SCOPE_RE = re.compile(r"\A[a-z][a-z0-9_.-]{1,63}\Z")
_SAFE_TEXT_RE = re.compile(r"\A[^\x00-\x1f\x7f]{1,600}\Z")
_EVIDENCE_ID_RE = re.compile(r"\A[A-Za-z0-9_.:/\-\u4e00-\u9fff]{1,180}\Z")

RELATIONS = ("same_batch", "adjacent_area", "same_batch_control", "adjacent_area_control")
TASK_STATES = ("done", "queued", "running", "failed", "unknown")
COVERAGE_VALUES = ("confirmed", "complete", "full", "partial", "missing", "unknown")
_METRICS = (
    ("length", "lengthMm", "mm", "length_error_mm"),
    ("width", "widthMm", "mm", "width_error_mm"),
    ("area", "areaCm2", "cm2", "area_error_cm2"),
)
_METRIC_BY_KEY = {key: (field, unit, error) for key, field, unit, error in _METRICS}

_CONTEXT_KEYS = {
    "schema_version",
    "experiment_id",
    "archive_id",
    "cutoff_date",
    "permissions",
    "related_targets",
    "observations",
    "coverage",
}
_TARGET_KEYS = {
    "archive_id",
    "role",
    "relation",
    "same_batch",
    "distance_m",
    "region",
    "wall",
    "category_group",
    "category",
    "note",
}
_COVERAGE_KEYS = {
    "archive_id",
    "day",
    "task_id",
    "task_state",
    "coverage",
    "detection_valid",
    "reason",
}
_PERMISSION_KEYS = {"read", "tools", "archives"}

_MACHINE_ACTION_KEYS = {
    "command",
    "commands",
    "device",
    "devices",
    "actuator",
    "actuators",
    "motor",
    "motors",
    "control",
    "controls",
    "robot",
    "robots",
    "move",
    "motion",
    "speed",
    "start",
    "stop",
    "execute",
    "run",
    "capture_command",
    "servo",
    "relay",
    "drive",
    "machine_action",
    "device_control",
}

_HISTORY_ARG_KEYS = {"target_id", "archive_id", "category", "defect_group", "as_of_date", "cutoff_date", "day", "days", "limit"}
_NEARBY_ARG_KEYS = {"target_id", "archive_id", "relation", "max_distance_m", "as_of_date", "cutoff_date", "limit"}
_MEASUREMENT_ARG_KEYS = {"target_id", "archive_id", "observation_id", "metrics", "as_of_date", "cutoff_date", "day", "days", "limit"}
_FMEA_ARG_KEYS = {"defect_group", "category", "chain_id", "as_of_date", "cutoff_date"}
_KNOWLEDGE_ARG_KEYS = {
    "query",
    "as_of_date",
    "scope",
    "defect_group",
    "category",
    "backend",
    "limit",
    "cutoff_date",
}
_RECHECK_ARG_KEYS = {
    "mode",
    "confirmed",
    "target_id",
    "archive_id",
    "hypothesis_ids",
    "verification_condition",
    "action",
    "text",
    "reason",
    "evidence_ids",
    "mandatory",
    "priority",
    "created_by",
}


class _ToolFailure(Exception):
    def __init__(self, reason: str, message: str | None = None, details: dict | None = None):
        self.reason = reason
        self.message = message or reason
        self.details = details or {}
        super().__init__(self.message)


def _contract_day(value: object, label: str) -> str:
    if not isinstance(value, str) or not _DAY_RE.fullmatch(value.strip()):
        raise ContractError("invalid_day", f"{label}: expected YYYY-MM-DD")
    text = value.strip()
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError as exc:
        raise ContractError("invalid_day", f"{label}: invalid calendar date {value!r}") from exc


def _arg_day(value: object, label: str) -> str:
    try:
        return _contract_day(value, label)
    except ContractError as exc:
        raise _ToolFailure("invalid_argument", exc.message) from exc


def _contract_identifier(value: object, label: str) -> str:
    if not isinstance(value, str) or not _ID_RE.fullmatch(value.strip()):
        raise ContractError("invalid_identifier", f"{label}: invalid identifier {value!r}")
    return value.strip()


def _arg_identifier(value: object, label: str) -> str:
    try:
        return _contract_identifier(value, label)
    except ContractError as exc:
        raise _ToolFailure("invalid_argument", exc.message) from exc


def _contract_text(value: object, label: str, *, max_len: int = 600, required: bool = False) -> str | None:
    if value is None:
        if required:
            raise ContractError("missing_field", label)
        return None
    if not isinstance(value, str):
        raise ContractError("invalid_type", f"{label}: expected string")
    text = value.strip()
    if not text:
        if required:
            raise ContractError("missing_field", label)
        return None
    if len(text) > max_len or any(ord(ch) < 32 or ord(ch) == 127 for ch in text):
        raise ContractError("invalid_string", f"{label}: invalid length or control character")
    return text


def _arg_text(value: object, label: str, *, max_len: int = 600, required: bool = False) -> str | None:
    try:
        return _contract_text(value, label, max_len=max_len, required=required)
    except ContractError as exc:
        raise _ToolFailure("invalid_argument", exc.message) from exc


def _contract_number(value: object, label: str, *, minimum=None) -> float | int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ContractError("invalid_type", f"{label}: expected number")
    if isinstance(value, float) and not (value == value and abs(value) != float("inf")):
        raise ContractError("invalid_number", f"{label}: number must be finite")
    if minimum is not None and value < minimum:
        raise ContractError("out_of_range", f"{label}: must be >= {minimum}")
    return value


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _atomic_write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp-", suffix=path.suffix or ".json")
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except BaseException:
        try:
            tmp_path.unlink()
        except OSError:
            pass
        raise


def _forbid_machine_action_keys(value, path: str = "$.args") -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            if isinstance(key, str) and key.lower() in _MACHINE_ACTION_KEYS:
                raise _ToolFailure(
                    "machine_action_forbidden",
                    f"{path}.{key}: device/machine actions are not permitted by evidence tools",
                )
            _forbid_machine_action_keys(item, f"{path}.{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            _forbid_machine_action_keys(item, f"{path}[{index}]")


# ---------------------------------------------------------------------------
# Context snapshot validation
# ---------------------------------------------------------------------------


def _validate_permissions(raw: object, label: str = "$.permissions") -> dict:
    if raw is None:
        return {"read": True, "tools": None, "archives": None}
    if not isinstance(raw, dict):
        raise ContractError("invalid_p2_context", f"{label}: expected object")
    _scan_forbidden(raw)
    _check_keys(raw, _PERMISSION_KEYS, label)
    read = raw.get("read", True)
    if not isinstance(read, bool):
        raise ContractError("invalid_p2_context", f"{label}.read: expected boolean")
    tools = raw.get("tools")
    if tools is not None:
        if not isinstance(tools, list) or not all(isinstance(item, str) for item in tools):
            raise ContractError("invalid_p2_context", f"{label}.tools: expected string array")
        if len(set(tools)) != len(tools) or any(item not in TOOL_NAMES for item in tools):
            raise ContractError("invalid_p2_context", f"{label}.tools: unknown or duplicate tool")
        tools = sorted(tools)
    archives = raw.get("archives")
    if archives is not None:
        if not isinstance(archives, list) or not all(isinstance(item, str) for item in archives):
            raise ContractError("invalid_p2_context", f"{label}.archives: expected string array")
        if len(set(archives)) != len(archives):
            raise ContractError("invalid_p2_context", f"{label}.archives: duplicate archive")
        archives = sorted(_contract_identifier(item, f"{label}.archives[]") for item in archives)
    return {"read": read, "tools": tools, "archives": archives}


def _merge_permissions(base: dict, override: dict | None) -> dict:
    if override is None:
        return copy.deepcopy(base)
    result = {"read": base["read"] and override["read"], "tools": None, "archives": None}
    if base["tools"] is None:
        result["tools"] = override["tools"]
    elif override["tools"] is None:
        result["tools"] = base["tools"]
    else:
        result["tools"] = sorted(set(base["tools"]) & set(override["tools"]))
    if base["archives"] is None:
        result["archives"] = override["archives"]
    elif override["archives"] is None:
        result["archives"] = base["archives"]
    else:
        result["archives"] = sorted(set(base["archives"]) & set(override["archives"]))
    return result


def _validate_target_entry(raw: object, label: str, *, default_archive: str) -> dict:
    if not isinstance(raw, dict):
        raise ContractError("invalid_p2_context", f"{label}: expected object")
    _scan_forbidden(raw)
    _check_keys(raw, _TARGET_KEYS, label)
    archive_id = _contract_identifier(raw.get("archive_id"), f"{label}.archive_id")
    role = raw.get("role")
    if role not in {"target", "comparison"}:
        raise ContractError("invalid_p2_context", f"{label}.role: expected target or comparison")
    relation = raw.get("relation")
    if relation is not None:
        if relation not in RELATIONS:
            raise ContractError("invalid_p2_context", f"{label}.relation: unsupported relation")
        if role != "comparison":
            raise ContractError("invalid_p2_context", f"{label}.relation: only comparison targets have relations")
    elif role == "comparison":
        raise ContractError("invalid_p2_context", f"{label}.relation: required for comparison target")
    same_batch = _contract_text(raw.get("same_batch"), f"{label}.same_batch", max_len=80)
    distance = _contract_number(raw.get("distance_m"), f"{label}.distance_m", minimum=0)
    region = _contract_text(raw.get("region"), f"{label}.region", max_len=120)
    wall = raw.get("wall")
    if wall is not None and wall not in ("left", "right", "crown", "top", "front", "unknown"):
        raise ContractError("invalid_p2_context", f"{label}.wall: invalid value")
    category_group_value = _contract_text(raw.get("category_group"), f"{label}.category_group", max_len=40)
    category = _contract_text(raw.get("category"), f"{label}.category", max_len=64)
    note = _contract_text(raw.get("note"), f"{label}.note", max_len=200)
    if role == "comparison" and archive_id == default_archive:
        raise ContractError("invalid_p2_context", f"{label}.archive_id: comparison must differ from target")
    return {
        "archive_id": archive_id,
        "role": role,
        "relation": relation,
        "same_batch": same_batch,
        "distance_m": distance,
        "region": region,
        "wall": wall,
        "category_group": category_group_value,
        "category": category,
        "note": note,
    }


def _validate_coverage_entry(raw: object, label: str) -> dict:
    if not isinstance(raw, dict):
        raise ContractError("invalid_p2_context", f"{label}: expected object")
    _scan_forbidden(raw)
    _check_keys(raw, _COVERAGE_KEYS, label)
    archive_id = _contract_identifier(raw.get("archive_id"), f"{label}.archive_id")
    day = _contract_day(raw.get("day"), f"{label}.day")
    task_id = raw.get("task_id")
    if task_id is not None:
        task_id = _contract_identifier(task_id, f"{label}.task_id")
    task_state = raw.get("task_state", "done")
    if task_state not in TASK_STATES:
        raise ContractError("invalid_p2_context", f"{label}.task_state: invalid value")
    coverage = raw.get("coverage")
    if coverage not in COVERAGE_VALUES:
        raise ContractError("invalid_p2_context", f"{label}.coverage: invalid value")
    detection_valid = raw.get("detection_valid", False)
    if not isinstance(detection_valid, bool):
        raise ContractError("invalid_p2_context", f"{label}.detection_valid: expected boolean")
    reason = _contract_text(raw.get("reason"), f"{label}.reason", max_len=300)
    return {
        "archive_id": archive_id,
        "day": day,
        "task_id": task_id,
        "task_state": task_state,
        "coverage": coverage,
        "detection_valid": detection_valid,
        "reason": reason,
    }


def validate_context_snapshot(raw: object, *, report: dict | None = None) -> dict:
    """Strictly validate a ``p2-context-v1`` snapshot (fail closed)."""
    if not isinstance(raw, dict):
        raise ContractError("invalid_p2_context", "$: expected JSON object")
    _scan_forbidden(raw)
    _check_keys(raw, _CONTEXT_KEYS, "$")
    if raw.get("schema_version") != CONTEXT_SCHEMA_VERSION:
        raise ContractError(
            "invalid_p2_context",
            f"$.schema_version: expected {CONTEXT_SCHEMA_VERSION!r}",
        )
    experiment_id = _contract_identifier(raw.get("experiment_id"), "$.experiment_id")
    archive_id = _contract_identifier(raw.get("archive_id"), "$.archive_id")
    cutoff_date = _contract_day(raw.get("cutoff_date"), "$.cutoff_date")
    if report is not None:
        if experiment_id != report.get("experiment_id") or archive_id != report.get("archive_id"):
            raise ContractError(
                "p2_context_mismatch",
                "context snapshot experiment_id/archive_id does not match the baseline report",
            )
        if cutoff_date > report["review_day"]:
            raise ContractError(
                "p2_context_cutoff_out_of_scope",
                f"context cutoff {cutoff_date} exceeds report review_day {report['review_day']}",
            )
    permissions = _validate_permissions(raw.get("permissions"))
    targets_raw = raw.get("related_targets", [])
    if not isinstance(targets_raw, list):
        raise ContractError("invalid_p2_context", "$.related_targets: expected array")
    targets = []
    seen_archives = set()
    target_role_count = 0
    for index, item in enumerate(targets_raw):
        entry = _validate_target_entry(item, f"$.related_targets[{index}]", default_archive=archive_id)
        if entry["archive_id"] in seen_archives:
            raise ContractError("invalid_p2_context", f"$.related_targets[{index}].archive_id: duplicate")
        seen_archives.add(entry["archive_id"])
        if entry["role"] == "target":
            target_role_count += 1
            if entry["archive_id"] != archive_id:
                raise ContractError(
                    "p2_context_mismatch",
                    f"$.related_targets[{index}]: target role must use snapshot archive_id {archive_id}",
                )
        targets.append(entry)
    if target_role_count > 1:
        raise ContractError("invalid_p2_context", "$.related_targets: duplicate target role entry")
    observations_raw = raw.get("observations", [])
    if not isinstance(observations_raw, list):
        raise ContractError("invalid_p2_context", "$.observations: expected array")
    observations = []
    seen_obs = set()
    for index, item in enumerate(observations_raw):
        if not isinstance(item, dict):
            raise ContractError("invalid_p2_context", f"$.observations[{index}]: expected object")
        obs = normalize_observation(item, f"$.observations[{index}]")
        key = (obs["archive"], obs["id"])
        if key in seen_obs:
            raise ContractError("invalid_p2_context", f"$.observations[{index}]: duplicate observation")
        seen_obs.add(key)
        observations.append(obs)
    coverage_raw = raw.get("coverage", [])
    if not isinstance(coverage_raw, list):
        raise ContractError("invalid_p2_context", "$.coverage: expected array")
    coverage = []
    seen_coverage = set()
    for index, item in enumerate(coverage_raw):
        entry = _validate_coverage_entry(item, f"$.coverage[{index}]")
        key = (entry["archive_id"], entry["day"])
        if key in seen_coverage:
            raise ContractError("invalid_p2_context", f"$.coverage[{index}]: duplicate coverage entry")
        seen_coverage.add(key)
        coverage.append(entry)
    return {
        "schema_version": CONTEXT_SCHEMA_VERSION,
        "experiment_id": experiment_id,
        "archive_id": archive_id,
        "cutoff_date": cutoff_date,
        "permissions": permissions,
        "related_targets": targets,
        "observations": observations,
        "coverage": coverage,
    }


def load_context_snapshot(path, *, report: dict | None = None) -> dict:
    path = Path(path)
    raw = load_json_file(path)
    return validate_context_snapshot(raw, report=report)


# ---------------------------------------------------------------------------
# Baseline report / archive-store adapters
# ---------------------------------------------------------------------------


def _report_observations(report: dict) -> list[dict]:
    raw_facts = list(report.get("observed_facts") or []) + list(report.get("pending_review") or [])
    result = []
    for fact in raw_facts:
        raw = {key: fact.get(key) for key in (
            "id", "task", "day", "capturedSec", "stoppedSec", "frame", "camera", "category",
            "archive", "decision", "source", "xM", "yM", "zM", "confidence", "lengthMm",
            "widthMm", "areaCm2", "coverage", "missingReason", "photo", "wall", "stop_id",
            "calibration_version", "length_error_mm", "width_error_mm", "area_error_cm2",
            "camera_status", "coverage_evidence",
        )}
        obs = normalize_observation(raw, "$.baseline_report.observed_facts[]")
        obs["_origin"] = "baseline_report"
        result.append(obs)
    return result


def _report_coverage(report: dict) -> list[dict]:
    target = report["archive_id"]
    entries = []
    for key in ("baseline", "review"):
        info = (report.get("day_findings") or {}).get(key) or {}
        day = info.get("day")
        if not day:
            continue
        execution = info.get("execution")
        task_state = execution if execution in TASK_STATES else "unknown"
        status = info.get("observation_status")
        if status == "not_detected":
            coverage = "confirmed"
            detection_valid = True
            reason = "report_day_findings_not_detected"
        elif status == "not_detected_unverified":
            coverage = "unknown"
            detection_valid = False
            reason = "not_detected_unverified"
        elif task_state == "failed":
            coverage = "unknown"
            detection_valid = False
            reason = "task_failed"
        elif task_state in ("queued", "running"):
            coverage = "unknown"
            detection_valid = False
            reason = "task_not_completed"
        elif task_state == "unknown":
            coverage = "unknown"
            detection_valid = False
            reason = "task_state_unknown"
        else:
            coverage = "confirmed"
            detection_valid = True
            reason = "report_day_findings_recorded"
        entries.append(
            {
                "archive_id": target,
                "day": day,
                "task_id": None,
                "task_state": task_state,
                "coverage": coverage,
                "detection_valid": detection_valid,
                "reason": reason,
                "_origin": "baseline_report",
            }
        )
    return entries


def _normalize_archive_record(obj: object, folder_id: str, label: str) -> dict:
    if not isinstance(obj, dict):
        raise ContractError("invalid_archive_record", f"{label}: expected JSON object")
    _scan_forbidden(obj)
    _check_keys(obj, ARCHIVE_RECORD_KEYS, label)
    obs_id = _contract_identifier(obj.get("id"), f"{label}.id")
    if obs_id != folder_id:
        raise ContractError("archive_record_conflict", f"{label}: id does not match folder ({obs_id})")
    source_raw = obj.get("source")
    if source_raw in (1, "inference"):
        source = "inference"
    elif source_raw in (0, "sample"):
        source = "sample"
    else:
        raise ContractError("invalid_archive_record", f"{label}.source")
    if source != "inference":
        raise ContractError("archive_sample_record", f"{label}: sample source is not inference history")
    decision_raw = obj.get("decision")
    decision = {0: "review", 1: "new", 2: "matched"}.get(decision_raw, decision_raw)
    if decision not in ("review", "new", "matched"):
        raise ContractError("invalid_archive_record", f"{label}.decision")
    archive = obj.get("archive")
    if archive is not None:
        archive = _contract_identifier(archive, f"{label}.archive")
    if decision == "review" and archive is not None:
        raise ContractError("invalid_archive_record", f"{label}: review observation must have null archive")
    if decision != "review" and archive is None:
        raise ContractError("invalid_archive_record", f"{label}: {decision} observation has no archive")
    raw = {key: obj.get(key) for key in (
        "id", "task", "day", "capturedSec", "stoppedSec", "frame", "camera", "category",
        "archive", "decision", "source", "xM", "yM", "zM", "confidence", "lengthMm",
        "widthMm", "areaCm2", "coverage", "missingReason",
    )}
    raw["source"] = "inference"
    raw["decision"] = decision
    raw["photo"] = None
    return normalize_observation(raw, label)


def _load_archive_store_observations(
    archive_store,
    experiment: str,
    report: dict,
    *,
    cutoff_date: str,
    allowed_archives: set[str],
    permitted_archives: set[str] | None,
) -> tuple[list[dict], dict, dict]:
    store = Path(archive_store)
    if not store.is_dir():
        raise ContractError("archive_store_missing", str(archive_store))
    resolved_store = store.resolve()
    experiment_root = (store / ("exp-" + experiment)).resolve()
    if not experiment_root.is_relative_to(resolved_store):
        raise ContractError("path_escape", "experiment root escapes archive store")
    if not experiment_root.is_dir():
        raise ContractError("archive_store_missing", f"exp-{experiment}")
    observations: list[dict] = []
    filtered = {"future": 0, "mismatch": 0, "sample": 0, "review": 0, "permission_denied": 0}
    record_paths = []
    for entry in sorted(experiment_root.iterdir(), key=lambda item: item.name):
        if not entry.name.startswith("obs-"):
            continue
        suffix = entry.name[4:]
        if not entry.is_dir() or not _ID_RE.fullmatch(suffix):
            raise ContractError("invalid_archive_record", f"invalid observation folder {entry.name}")
        record_path = (entry / "record.json").resolve()
        if not record_path.is_relative_to(resolved_store):
            raise ContractError("path_escape", f"{entry.name}/record.json")
        if not record_path.is_file():
            raise ContractError("archive_record_missing", f"{entry.name}/record.json")
        obj = load_json_file(record_path)
        if isinstance(obj, dict) and isinstance(obj.get("day"), str) and obj["day"] > cutoff_date:
            filtered["future"] += 1
            continue
        try:
            obs = _normalize_archive_record(obj, suffix, f"{entry.name}/record.json")
        except ContractError as exc:
            if exc.code == "archive_sample_record":
                filtered["sample"] += 1
                continue
            raise
        if obs["day"] > cutoff_date:
            filtered["future"] += 1
            continue
        if obs["decision"] == "review":
            filtered["review"] += 1
            continue
        if obs["archive"] not in allowed_archives:
            filtered["mismatch"] += 1
            continue
        if permitted_archives is not None and obs["archive"] not in permitted_archives:
            filtered["permission_denied"] += 1
            continue
        photo_path = (entry / "photo.png").resolve()
        if photo_path.is_file() and photo_path.is_relative_to(resolved_store):
            obs["photo"] = f"obs-{obs['id']}/photo.png"
        obs["_origin"] = "archive_store"
        observations.append(obs)
        record_paths.append(f"exp-{experiment}/{entry.name}/record.json")
    provenance = {
        "experiment_id": experiment,
        "archive_ids": sorted(allowed_archives),
        "read_only": True,
        "adapter": "archive-store-bounded-v1",
        "opened_files": len(record_paths),
        "no_hidden_truth": True,
    }
    return observations, filtered, provenance


def _merge_observation(existing: dict, incoming: dict) -> dict:
    merged = dict(existing)
    origins = set()
    for value in (existing.get("_origin"), existing.get("_origins") or []):
        if value:
            origins.add(value)
    for value in (incoming.get("_origin"), incoming.get("_origins") or []):
        if value:
            origins.add(value)
    for key in incoming:
        if key in ("_origin", "_origins"):
            continue
        old = merged.get(key)
        new = incoming[key]
        if old is None:
            merged[key] = new
        elif new is None:
            continue
        elif old != new:
            raise ContractError(
                "p2_evidence_conflict",
                f"conflicting observation {existing.get('archive')}/{existing.get('id')} field {key}",
            )
    merged["_origins"] = sorted(origins)
    merged.pop("_origin", None)
    return merged


# ---------------------------------------------------------------------------
# Toolbox
# ---------------------------------------------------------------------------


class EvidenceToolbox:
    """Bounded evidence toolbox for one validated baseline report."""

    def __init__(
        self,
        report: dict,
        *,
        context_path=None,
        context: dict | None = None,
        archive_store=None,
        experiment: str | None = None,
        archive: str | None = None,
        related_archives: list[dict] | None = None,
        cutoff_date: str | None = None,
        permissions: dict | None = None,
        recheck_queue_path=None,
        formal_registry_path=None,
        reference_corpus_path=None,
        reference_seed_path=None,
        lightrag_root=None,
        use_lightrag: bool = False,
        known_hypotheses=None,
        known_evidence_ids=None,
    ):
        try:
            self._report = validate_report(copy.deepcopy(report))
        except ContractError:
            raise
        self._report_json = canonical_json(self._report)
        self._report_hash = _sha256_text(self._report_json)
        self._assessment_id = self._report["assessment_id"]
        self._experiment_id = self._report["experiment_id"]
        self._target_archive = self._report["archive_id"]
        self._baseline_day = self._report["baseline_day"]
        self._review_day = self._report["review_day"]

        raw_context = None
        context_source = None
        context_hash = None
        if context_path is not None and context is not None:
            raise ContractError("invalid_p2_context", "pass either context_path or context, not both")
        if context_path is not None:
            context_path = Path(context_path)
            raw_context = load_json_file(context_path)
            context_source = context_path.name
            context_hash = _sha256_text(canonical_json(raw_context))
        elif context is not None:
            raw_context = copy.deepcopy(context)
            context_source = "inline"
            context_hash = _sha256_text(canonical_json(raw_context))
        self._snapshot = validate_context_snapshot(raw_context, report=self._report) if raw_context is not None else None
        if self._snapshot is not None:
            self._context_provenance = {
                "schema_version": self._snapshot["schema_version"],
                "source": context_source,
                "content_hash": context_hash,
                "cutoff_date": self._snapshot["cutoff_date"],
            }
            allowed_cutoff = self._snapshot["cutoff_date"]
        else:
            self._context_provenance = None
            allowed_cutoff = self._review_day
        if cutoff_date is not None:
            cutoff = _contract_day(cutoff_date, "cutoff_date")
            if cutoff > allowed_cutoff:
                raise ContractError(
                    "p2_cutoff_out_of_scope",
                    f"cutoff_date {cutoff} exceeds allowed cutoff {allowed_cutoff}",
                )
            self._cutoff_date = cutoff
        else:
            self._cutoff_date = allowed_cutoff

        base_permissions = self._snapshot["permissions"] if self._snapshot else {"read": True, "tools": None, "archives": None}
        override_permissions = _validate_permissions(permissions, "permissions") if permissions is not None else None
        self._permissions = _merge_permissions(base_permissions, override_permissions)

        # Targets metadata
        self._targets: dict[str, dict] = {}
        if self._snapshot:
            for entry in self._snapshot["related_targets"]:
                self._targets[entry["archive_id"]] = dict(entry)
        if self._target_archive not in self._targets:
            self._targets[self._target_archive] = {
                "archive_id": self._target_archive,
                "role": "target",
                "relation": None,
                "same_batch": None,
                "distance_m": None,
                "region": None,
                "wall": None,
                "category_group": None,
                "category": None,
                "note": None,
            }
        if related_archives is not None:
            if not isinstance(related_archives, list):
                raise ContractError("invalid_p2_context", "related_archives: expected array")
            for index, raw in enumerate(related_archives):
                entry = _validate_target_entry(raw, f"related_archives[{index}]", default_archive=self._target_archive)
                if entry["role"] != "comparison":
                    raise ContractError("invalid_p2_context", f"related_archives[{index}].role must be comparison")
                if entry["archive_id"] in self._targets:
                    raise ContractError("invalid_p2_context", f"related_archives[{index}]: duplicate archive")
                self._targets[entry["archive_id"]] = entry

        # Known hypotheses / evidence ids for request_recheck validation
        self._known_hypotheses = set()
        if known_hypotheses:
            for item in known_hypotheses:
                value = item.get("hypothesis_id") if isinstance(item, dict) else item
                if isinstance(value, str) and value.strip():
                    self._known_hypotheses.add(value.strip())
        self._extra_evidence_ids = set()
        if known_evidence_ids:
            for item in known_evidence_ids:
                if isinstance(item, str) and item.strip():
                    self._extra_evidence_ids.add(item.strip())

        # Merge observations
        merged: dict[tuple, dict] = {}

        def add_obs(obs: dict) -> None:
            key = (obs.get("archive"), obs["id"])
            if key in merged:
                merged[key] = _merge_observation(merged[key], obs)
            else:
                merged[key] = copy.deepcopy(obs)

        for obs in _report_observations(self._report):
            add_obs(obs)
        if self._snapshot:
            for obs in self._snapshot["observations"]:
                item = copy.deepcopy(obs)
                item["_origin"] = "context_snapshot"
                add_obs(item)
        self._archive_filtered = {"future": 0, "mismatch": 0, "sample": 0, "review": 0, "permission_denied": 0}
        self._archive_provenance = None
        if archive_store is not None:
            exp = experiment or self._experiment_id
            arch = archive or self._target_archive
            if exp != self._experiment_id or arch != self._target_archive:
                raise ContractError("p2_context_mismatch", "archive source experiment/archive must match the baseline report")
            allowed_archives = set(self._targets)
            archive_obs, archive_filtered, archive_prov = _load_archive_store_observations(
                archive_store,
                exp,
                self._report,
                cutoff_date=self._cutoff_date,
                allowed_archives=allowed_archives,
                permitted_archives=self._permissions["archives"],
            )
            self._archive_filtered = archive_filtered
            self._archive_provenance = archive_prov
            for obs in archive_obs:
                add_obs(obs)
        self._observations = sorted(
            merged.values(), key=lambda obs: (obs["day"], str(obs.get("archive")), obs["id"])
        )

        # Coverage entries
        coverage_map: dict[tuple, dict] = {}
        if self._snapshot:
            for entry in self._snapshot["coverage"]:
                coverage_map[(entry["archive_id"], entry["day"])] = copy.deepcopy(entry)
        for entry in _report_coverage(self._report):
            key = (entry["archive_id"], entry["day"])
            if key not in coverage_map:
                coverage_map[key] = entry
        self._coverage = coverage_map

        # Target defect groups: baseline report facts / overall analysis and
        # target metadata only.  Context rows that conflict with the report
        # defect group stay filtered as category mismatches instead of
        # redefining the target defect.
        groups = set()
        for fact in self._report.get("observed_facts") or []:
            group = fact.get("category_group") or category_group(fact.get("category"))
            if group:
                groups.add(group)
        if not groups:
            overall_groups = (self._report.get("overall_analysis") or {}).get("defect_groups") or []
            for group in overall_groups:
                groups.add(group)
        meta = self._targets.get(self._target_archive) or {}
        if meta.get("category_group"):
            groups.add(meta["category_group"])
        elif meta.get("category"):
            group = category_group(meta["category"])
            if group:
                groups.add(group)
        self._target_groups = sorted(groups)

        # Config / provenance
        self._recheck_queue_path = Path(recheck_queue_path) if recheck_queue_path is not None else None
        self._formal_registry_path = Path(formal_registry_path) if formal_registry_path is not None else None
        self._reference_corpus_path = Path(reference_corpus_path) if reference_corpus_path is not None else None
        self._reference_seed_path = Path(reference_seed_path) if reference_seed_path is not None else None
        self._lightrag_root = lightrag_root
        self._use_lightrag = bool(use_lightrag)
        self._source_ids = [f"baseline_report:{self._assessment_id}"]
        if self._context_provenance:
            self._source_ids.append(f"context_snapshot:{self._context_provenance['content_hash']}")
        if self._archive_provenance:
            self._source_ids.append(
                f"archive_store:exp-{self._archive_provenance['experiment_id']}:"
                + ",".join(self._archive_provenance["archive_ids"])
            )

    # -- shared interface -------------------------------------------------

    def __call__(self, name: str, args: dict | None = None) -> dict:
        return self.tools(name, args)

    def names(self) -> tuple:
        return TOOL_NAMES

    def snapshot(self) -> dict:
        """Return a copy of the validated context snapshot (or minimal dict)."""
        if self._snapshot is not None:
            return copy.deepcopy(self._snapshot)
        return {
            "schema_version": CONTEXT_SCHEMA_VERSION,
            "experiment_id": self._experiment_id,
            "archive_id": self._target_archive,
            "cutoff_date": self._cutoff_date,
            "permissions": copy.deepcopy(self._permissions),
            "related_targets": [copy.deepcopy(self._targets[self._target_archive])],
            "observations": [],
            "coverage": [],
        }

    def tools(self, name: str, args: dict | None = None) -> dict:
        if not isinstance(name, str) or name not in TOOL_NAMES:
            return self._error_envelope(str(name), args, "unknown_tool", f"unknown evidence tool {name!r}")
        if args is None:
            args = {}
        if not isinstance(args, dict):
            return self._error_envelope(name, {}, "invalid_argument", "args must be a JSON object")
        try:
            _scan_forbidden(args)
            _forbid_machine_action_keys(args)
            result = getattr(self, "_tool_" + name)(args)
            return result
        except _ToolFailure as exc:
            return self._error_envelope(name, args, exc.reason, exc.message, exc.details)
        except ContractError as exc:
            return self._error_envelope(name, args, exc.code, exc.message)

    # -- envelope helpers -------------------------------------------------

    def _provenance(self) -> dict:
        return {
            "tool_version": P2_TOOLS_VERSION,
            "assessment_id": self._assessment_id,
            "experiment_id": self._experiment_id,
            "source_ids": list(self._source_ids),
            "baseline_report": {
                "assessment_id": self._assessment_id,
                "content_hash": self._report_hash,
                "baseline_day": self._baseline_day,
                "review_day": self._review_day,
                "rule_status": self._report.get("status"),
            },
            "context_snapshot": copy.deepcopy(self._context_provenance),
            "archive_store": copy.deepcopy(self._archive_provenance),
            "computed_by": "program",
            "read_only": True,
            "external_network": False,
            "no_hidden_truth": True,
        }

    def _scope(self, archive_id: str, *, extra: dict | None = None) -> dict:
        scope = {
            "assessment_id": self._assessment_id,
            "experiment_id": self._experiment_id,
            "archive_id": archive_id,
            "target_archive_id": self._target_archive,
            "defect_groups": list(self._target_groups),
            "cutoff_date": self._cutoff_date,
            "read_only": True,
        }
        if extra:
            scope.update(extra)
        return scope

    def _base_envelope(
        self,
        tool: str,
        *,
        status: str,
        records: list[dict],
        query: dict,
        scope: dict,
        effective_cutoff: str,
        missing: dict,
        filtered: dict,
        limitations: list[str],
        disclosure: str,
        extra: dict | None = None,
    ) -> dict:
        if status not in TOOL_STATUSES:
            raise ValueError(f"invalid tool status {status!r}")
        days = []
        for record in records:
            day = record.get("day")
            if day:
                days.append(day)
            for period in record.get("matched_periods") or []:
                if period.get("day"):
                    days.append(period["day"])
        envelope = {
            "tool": tool,
            "status": status,
            "records": records,
            "query": query,
            "scope": scope,
            "cutoff_date": effective_cutoff,
            "time_range": {
                "earliest_day": min(days) if days else None,
                "latest_day": max(days) if days else None,
                "cutoff_date": effective_cutoff,
            },
            "provenance": self._provenance(),
            "missing": missing,
            "distinctions": {
                "ok": status == "ok",
                "no_records": status == "no_records",
                "not_covered": status == "not_covered",
                "not_detected": status == "not_detected",
                "request_failed": status == "request_failed",
            },
            "filtered": filtered,
            "limitations": list(limitations),
            "disclosure": disclosure,
        }
        if extra:
            envelope.update(extra)
        return envelope

    def _error_envelope(
        self,
        tool: str,
        args: object,
        reason: str,
        message: str,
        details: dict | None = None,
    ) -> dict:
        query = {"args_rejected": True}
        if isinstance(args, dict):
            safe = {}
            for key in ("target_id", "archive_id", "as_of_date", "cutoff_date", "day", "mode", "backend"):
                if key in args and isinstance(args[key], (str, int, float, bool)) and len(str(args[key])) <= 120:
                    safe[key] = args[key]
            if safe:
                query.update(safe)
        filtered = {
            "future": self._archive_filtered.get("future", 0),
            "archive_mismatch": self._archive_filtered.get("mismatch", 0),
            "category_mismatch": 0,
            "permission_denied": self._archive_filtered.get("permission_denied", 0),
            "review_pending": self._archive_filtered.get("review", 0),
            "sample_skipped": self._archive_filtered.get("sample", 0),
        }
        return self._base_envelope(
            tool,
            status="request_failed",
            records=[],
            query=query,
            scope=self._scope(self._target_archive, extra={"request_failed": True}),
            effective_cutoff=self._cutoff_date,
            missing={
                "state": "request_failed",
                "reasons": [reason],
                "details": dict(details or {}, message=message),
                "not_covered_days": [],
                "not_detected_days": [],
                "no_record_days": [],
                "missing_measurement_fields": [],
                "permission_denied": reason == "permission_denied",
            },
            filtered=filtered,
            limitations=["本次请求被拒绝，未返回任何证据记录。"],
            disclosure="请求未通过受控证据工具校验，未访问未来档案或隐藏真值。",
            extra={"error": {"code": reason, "message": message, "details": details or {}}},
        )

    # -- common argument handling ----------------------------------------

    def _check_args(self, args: dict, allowed: set[str]) -> None:
        for key in args:
            if not isinstance(key, str) or key not in allowed:
                raise _ToolFailure("invalid_argument", f"unknown argument {key!r}")

    def _effective_cutoff(self, args: dict) -> tuple[str, dict]:
        as_of = args.get("as_of_date")
        cutoff_alias = args.get("cutoff_date")
        if as_of is not None and cutoff_alias is not None and as_of != cutoff_alias:
            raise _ToolFailure("invalid_argument", "as_of_date and cutoff_date disagree")
        value = as_of if as_of is not None else cutoff_alias
        if value is None:
            return self._cutoff_date, {}
        parsed = _arg_day(value, "as_of_date")
        if parsed > self._cutoff_date:
            raise _ToolFailure(
                "beyond_cutoff",
                f"requested cutoff {parsed} exceeds allowed cutoff {self._cutoff_date}",
                {"requested": parsed, "allowed": self._cutoff_date},
            )
        return parsed, {"requested_as_of_date": parsed}

    def _check_permission(self, tool: str, archive_id: str | None = None) -> None:
        perms = self._permissions
        if not perms.get("read", True):
            raise _ToolFailure("permission_denied", "read permission is disabled for this toolbox")
        if perms.get("tools") is not None and tool not in perms["tools"]:
            raise _ToolFailure("permission_denied", f"tool {tool} is not permitted")
        if archive_id is not None and perms.get("archives") is not None and archive_id not in perms["archives"]:
            raise _ToolFailure("permission_denied", f"archive {archive_id} is not permitted")

    def _resolve_target(self, args: dict, *, requested_tool: str) -> tuple[str, dict]:
        target_id = args.get("target_id")
        archive_id = args.get("archive_id")
        if target_id is not None and archive_id is not None and target_id != archive_id:
            raise _ToolFailure("invalid_argument", "target_id and archive_id disagree")
        requested = target_id if target_id is not None else archive_id
        if requested is None:
            requested = self._target_archive
        requested = _arg_identifier(requested, "target_id")
        if requested not in self._targets:
            raise _ToolFailure(
                "target_mismatch",
                f"requested archive {requested} is not the assessment target or a declared comparison target",
            )
        self._check_permission(requested_tool, requested)
        return requested, self._targets[requested]

    def _resolve_groups(self, args: dict, *, allow_unknown_target: bool = False) -> tuple[list[str], str | None]:
        raw = args.get("defect_group", args.get("category"))
        if raw is not None:
            if not isinstance(raw, str) or not raw.strip():
                raise _ToolFailure("invalid_argument", "category/defect_group must be a non-empty string")
            group = category_group(raw.strip())
            if group is None:
                raise _ToolFailure("invalid_argument", "invalid category/defect_group")
            if self._target_groups and group not in self._target_groups:
                raise _ToolFailure(
                    "defect_mismatch",
                    f"requested defect group {group} does not match target groups {self._target_groups}",
                )
            return [group], group
        if self._target_groups:
            return list(self._target_groups), None
        if allow_unknown_target:
            return [], None
        raise _ToolFailure("defect_mismatch", "target defect group is unknown; cannot confirm same defect")

    def _day_filter(self, args: dict, effective_cutoff: str) -> tuple[set[str] | None, list[str]]:
        raw_days = []
        if args.get("day") is not None:
            raw_days.append(args["day"])
        if args.get("days") is not None:
            days = args["days"]
            if not isinstance(days, list) or not all(isinstance(item, str) for item in days):
                raise _ToolFailure("invalid_argument", "days must be a string array")
            raw_days.extend(days)
        if not raw_days:
            return None, []
        parsed = []
        for index, value in enumerate(raw_days):
            day = _arg_day(value, f"days[{index}]")
            if day > self._cutoff_date:
                raise _ToolFailure("beyond_cutoff", f"requested day {day} exceeds allowed cutoff {self._cutoff_date}")
            if day <= effective_cutoff and day not in parsed:
                parsed.append(day)
        if not parsed:
            return set(), []
        return set(parsed), parsed

    def _coverage_distinctions(
        self,
        archive_id: str,
        *,
        effective_cutoff: str,
        day_filter: set[str] | None,
        observation_days: set[str],
    ) -> dict:
        not_covered_days = []
        not_detected_days = []
        reasons = []
        for (entry_archive, day), entry in sorted(self._coverage.items()):
            if entry_archive != archive_id:
                continue
            if day > effective_cutoff:
                continue
            if day_filter is not None and day not in day_filter:
                continue
            if day in observation_days:
                continue
            classification, reason = self._classify_coverage(entry)
            if classification == "not_covered":
                if day not in not_covered_days:
                    not_covered_days.append(day)
                reasons.append(f"{reason}:{day}")
            elif classification == "not_detected":
                if day not in not_detected_days:
                    not_detected_days.append(day)
                reasons.append(f"not_detected_covered_valid:{day}")
        no_record_days = []
        if day_filter is not None:
            for day in sorted(day_filter):
                if day in observation_days:
                    continue
                has_coverage = (archive_id, day) in self._coverage
                if not has_coverage:
                    no_record_days.append(day)
                    reasons.append(f"no_record_no_coverage:{day}")
        return {
            "not_covered_days": not_covered_days,
            "not_detected_days": not_detected_days,
            "no_record_days": no_record_days,
            "reasons": reasons,
        }

    @staticmethod
    def _classify_coverage(entry: dict) -> tuple[str, str]:
        task_state = entry.get("task_state", "done")
        coverage = entry.get("coverage")
        valid = entry.get("detection_valid") is True
        if task_state != "done":
            return "not_covered", f"task_not_done_{task_state}"
        if coverage in ("missing", "partial", "unknown"):
            return "not_covered", f"coverage_{coverage}"
        if coverage in ("confirmed", "complete", "full"):
            if valid:
                return "not_detected", "covered_and_detection_valid_no_observation"
            return "not_covered", "not_detected_unverified"
        return "not_covered", "coverage_unknown"

    def _base_filtered(self) -> dict:
        return {
            "future": self._archive_filtered.get("future", 0),
            "archive_mismatch": self._archive_filtered.get("mismatch", 0),
            "category_mismatch": 0,
            "permission_denied": self._archive_filtered.get("permission_denied", 0),
            "review_pending": self._archive_filtered.get("review", 0),
            "sample_skipped": self._archive_filtered.get("sample", 0),
            "day_filtered": 0,
            "limit_truncated": 0,
        }

    @staticmethod
    def _status_from_distinctions(records: list[dict], distinctions: dict) -> str:
        if records:
            return "ok"
        if distinctions["not_covered_days"]:
            return "not_covered"
        if distinctions["not_detected_days"]:
            return "not_detected"
        return "no_records"

    def _missing_block(self, status: str, *, reasons: list[str], distinctions: dict, measurement_fields=None, permission_denied=False) -> dict:
        state = status if status != "ok" else ("partial" if reasons else "none")
        return {
            "state": state,
            "reasons": list(dict.fromkeys(reasons)),
            "not_covered_days": list(distinctions.get("not_covered_days") or []),
            "not_detected_days": list(distinctions.get("not_detected_days") or []),
            "no_record_days": list(distinctions.get("no_record_days") or []),
            "missing_measurement_fields": list(measurement_fields or []),
            "permission_denied": bool(permission_denied),
        }

    # -- history ----------------------------------------------------------

    @staticmethod
    def _valid_position_pair(a: dict, b: dict) -> tuple[bool, dict]:
        deltas = {}
        conflict = False
        for axis in ("xM", "yM", "zM"):
            if a.get(axis) is not None and b.get(axis) is not None:
                delta = round(abs(b[axis] - a[axis]), 6)
                deltas[axis] = delta
                if delta > POSITION_TOLERANCE_M:
                    conflict = True
        if a.get("xM") is not None and b.get("xM") is not None:
            if (a["xM"] < -0.05 and b["xM"] > 0.05) or (a["xM"] > 0.05 and b["xM"] < -0.05):
                conflict = True
        return not conflict, deltas

    def _match_quality(self, obs: dict, *, requested_archive: str, query_group: str | None) -> dict:
        reasons = []
        same_archive = obs.get("archive") == requested_archive
        group = category_group(obs.get("category"))
        same_group = query_group is None or group == query_group
        if not same_archive:
            reasons.append("archive_mismatch")
        if not same_group:
            reasons.append("category_mismatch")
        same_defect = same_archive and same_group
        # anchor: first active observation of the requested archive on the report review/baseline day, else earliest
        anchors = [
            item for item in self._observations
            if item.get("archive") == requested_archive
            and item.get("decision") != "review"
            and (query_group is None or category_group(item.get("category")) == query_group)
        ]
        anchor = None
        for day in (self._review_day, self._baseline_day):
            candidates = [item for item in anchors if item["day"] == day]
            if candidates:
                anchor = sorted(candidates, key=lambda item: item["id"])[0]
                break
        if anchor is None and anchors:
            anchor = sorted(anchors, key=lambda item: (item["day"], item["id"]))[0]
        wall = infer_wall(obs)
        anchor_wall = infer_wall(anchor) if anchor else None
        wall_known = wall in ("left", "right", "crown")
        wall_match = True
        if anchor_wall and anchor_wall != "unknown":
            wall_match = wall == anchor_wall
            if not wall_known:
                reasons.append("wall_unknown")
            elif not wall_match:
                reasons.append("wall_mismatch")
        pos_ok = True
        deltas = {}
        if anchor is not None:
            pos_ok, deltas = self._valid_position_pair(anchor, obs)
            if not pos_ok:
                reasons.append("position_conflict")
        camera_match = True
        if anchor is not None and anchor.get("camera") != obs.get("camera"):
            camera_match = False
            reasons.append("camera_mismatch")
        if not same_defect:
            level = "unmatched"
        elif not wall_known or not wall_match or not pos_ok:
            level = "weak"
        elif reasons:
            level = "moderate"
        else:
            level = "strong"
        return {
            "level": level,
            "same_archive": same_archive,
            "same_defect_group": same_group,
            "wall_match": wall_match,
            "wall": wall,
            "anchor_observation_id": anchor["id"] if anchor else None,
            "position_deltas_m": deltas,
            "position_within_tolerance": pos_ok,
            "camera_match": camera_match,
            "reasons": reasons,
            "basis": "archive_id + category_group + wall + position_tolerance(0.75m)",
        }

    def _tool_query_history(self, args: dict) -> dict:
        self._check_args(args, _HISTORY_ARG_KEYS)
        self._check_permission("query_history")
        effective_cutoff, cutoff_query = self._effective_cutoff(args)
        requested_archive, meta = self._resolve_target(args, requested_tool="query_history")
        groups, explicit_group = self._resolve_groups(args, allow_unknown_target=True)
        query_group = groups[0] if len(groups) == 1 else (explicit_group or (groups[0] if groups else None))
        day_filter, requested_days = self._day_filter(args, effective_cutoff)
        limit = args.get("limit", 50)
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
            raise _ToolFailure("invalid_argument", "limit must be an integer in 1..100")

        filtered = self._base_filtered()
        records = []
        for obs in self._observations:
            if obs["day"] > effective_cutoff:
                filtered["future"] += 1
                continue
            if obs.get("archive") == requested_archive:
                if day_filter is not None and obs["day"] not in day_filter:
                    filtered["day_filtered"] += 1
                    continue
                if obs.get("decision") == "review":
                    filtered["review_pending"] += 1
                    continue
                group = category_group(obs.get("category"))
                if query_group is not None and group != query_group:
                    filtered["category_mismatch"] += 1
                    continue
                quality = self._match_quality(obs, requested_archive=requested_archive, query_group=query_group)
                if quality["level"] == "unmatched":
                    filtered["category_mismatch"] += 1
                    continue
                records.append(
                    {
                        "evidence_id": f"E:hist:{obs['id']}",
                        "kind": "history_observation",
                        "origin": sorted(obs.get("_origins") or [obs.get("_origin") or "baseline_report"]),
                        "observation_id": obs["id"],
                        "archive_id": obs["archive"],
                        "day": obs["day"],
                        "category": obs["category"],
                        "category_group": group,
                        "match_quality": quality,
                        "measurements": {
                            "lengthMm": obs.get("lengthMm"),
                            "widthMm": obs.get("widthMm"),
                            "areaCm2": obs.get("areaCm2"),
                        },
                        "measurement_conditions": {
                            "units": {"lengthMm": "mm", "widthMm": "mm", "areaCm2": "cm2"},
                            "calibration_version": obs.get("calibration_version"),
                            "camera": obs.get("camera"),
                            "wall": infer_wall(obs),
                            "coverage": obs.get("coverage"),
                            "coverage_state": coverage_state(obs),
                            "coverage_evidence": obs.get("coverage_evidence"),
                            "camera_status": obs.get("camera_status"),
                            "camera_status_valid": camera_status_valid(obs),
                            "length_error_mm": obs.get("length_error_mm"),
                            "width_error_mm": obs.get("width_error_mm"),
                            "area_error_cm2": obs.get("area_error_cm2"),
                            "position": {"xM": obs.get("xM"), "yM": obs.get("yM"), "zM": obs.get("zM")},
                            "stop_id": obs.get("stop_id"),
                            "frame": obs.get("frame"),
                            "photo": obs.get("photo"),
                        },
                        "provenance": {
                            "origins": sorted(obs.get("_origins") or [obs.get("_origin") or "baseline_report"]),
                            "assessment_id": self._assessment_id,
                        },
                    }
                )
            elif obs["day"] <= effective_cutoff and obs.get("archive") not in self._targets:
                filtered["archive_mismatch"] += 1

        records.sort(key=lambda item: (item["day"], item["observation_id"]))
        for index, record in enumerate(records):
            if index == 0:
                record["changes_from_previous"] = []
                continue
            prev = records[index - 1]
            changes = []
            prev_cond = prev["measurement_conditions"]
            cond = record["measurement_conditions"]
            for label, key in (
                ("calibration", "calibration_version"),
                ("coverage", "coverage"),
                ("camera", "camera"),
                ("wall", "wall"),
                ("camera_status", "camera_status"),
            ):
                if prev_cond.get(key) != cond.get(key):
                    changes.append(f"{label}_changed:{prev_cond.get(key)}->{cond.get(key)}")
            record["changes_from_previous"] = changes
        if len(records) > limit:
            filtered["limit_truncated"] = len(records) - limit
            records = records[:limit]

        observation_days = {item["day"] for item in records}
        distinctions = self._coverage_distinctions(
            requested_archive,
            effective_cutoff=effective_cutoff,
            day_filter=day_filter,
            observation_days=observation_days,
        )
        # If no day filter, include coverage distinctions for days without any observation
        if day_filter is None:
            # Only days with explicit coverage entries are classified; records on other days unaffected.
            pass
        status = self._status_from_distinctions(records, distinctions)
        reasons = list(distinctions["reasons"])
        missing_fields = []
        for record in records:
            cond = record["measurement_conditions"]
            if not cond.get("calibration_version"):
                reasons.append("calibration_unknown")
            if cond.get("coverage_state") == "unknown":
                reasons.append("coverage_unknown")
            elif cond.get("coverage_state") == "partial":
                reasons.append("coverage_partial")
            if not cond.get("camera_status_valid"):
                reasons.append("camera_status_invalid")
            if not cond.get("photo"):
                reasons.append("photo_reference_missing")
            for field, key in (("lengthMm", "length"), ("widthMm", "width"), ("areaCm2", "area")):
                if record["measurements"].get(field) is None:
                    missing_fields.append(f"{key}:{record['observation_id']}")
        if status == "no_records" and not reasons:
            reasons.append("no_matching_history_records_before_cutoff")
        if status == "not_covered":
            reasons.append("target_period_not_covered")
        if status == "not_detected":
            reasons.append("covered_and_detection_valid_no_observation")
        return self._base_envelope(
            "query_history",
            status=status,
            records=records,
            query={
                "target_id": requested_archive,
                "category": args.get("category", args.get("defect_group")),
                "day_filter": sorted(day_filter) if day_filter is not None else None,
                "limit": limit,
                **cutoff_query,
            },
            scope=self._scope(
                requested_archive,
                extra={
                    "role": meta.get("role"),
                    "same_defect_only": True,
                    "defect_group": query_group,
                    "same_batch": meta.get("same_batch"),
                },
            ),
            effective_cutoff=effective_cutoff,
            missing=self._missing_block(
                status,
                reasons=reasons,
                distinctions=distinctions,
                measurement_fields=sorted(set(missing_fields)),
            ),
            filtered=filtered,
            limitations=[
                "仅返回截止日期前同一档案、同一病害组的记录；未来记录、其他档案与待复核 review 观测不返回。",
                "匹配质量由档案 ID、病害组、墙面与位置容差(0.75 m)程序判定；标定、覆盖与镜头条件按各期原样列出，不等同于可比结论。",
            ],
            disclosure="历史证据只读；原始差值不由模型计算，缺失测量保持 null。",
        )

    # -- measurement ------------------------------------------------------

    @staticmethod
    def _pair_metrics_compare(older: dict, newer: dict, metric_key: str) -> dict:
        field, unit, error_field = _METRIC_BY_KEY[metric_key]
        old_val = older.get(field)
        new_val = newer.get(field)
        reasons = []
        if old_val is None or new_val is None:
            reasons.append("measurement_missing")
        if not (older.get("archive") and newer.get("archive") and older["archive"] == newer["archive"]):
            reasons.append("archive_mismatch")
        if category_group(older.get("category")) != category_group(newer.get("category")):
            reasons.append("category_mismatch")
        if older.get("camera") != newer.get("camera"):
            reasons.append("camera_mismatch")
        if not camera_status_valid(older) or not camera_status_valid(newer):
            reasons.append("camera_status_invalid")
        old_cov = coverage_state(older)
        new_cov = coverage_state(newer)
        if old_cov == "unknown" or new_cov == "unknown":
            reasons.append("coverage_unknown")
        elif old_cov == "partial" or new_cov == "partial":
            reasons.append("coverage_partial")
        old_marker = (older.get("coverage") or "").lower()
        new_marker = (newer.get("coverage") or "").lower()
        if old_marker and new_marker and old_marker != new_marker:
            reasons.append("coverage_mismatch")
        old_cal = older.get("calibration_version")
        new_cal = newer.get("calibration_version")
        if not old_cal or not new_cal:
            reasons.append("calibration_unknown")
        elif old_cal != new_cal:
            reasons.append("calibration_mismatch")
        old_wall = infer_wall(older)
        new_wall = infer_wall(newer)
        if old_wall == "unknown" or new_wall == "unknown":
            reasons.append("wall_unknown")
        elif old_wall != new_wall:
            reasons.append("wall_mismatch")
        pos_ok, _ = EvidenceToolbox._valid_position_pair(older, newer)
        if not pos_ok:
            reasons.append("position_conflict")
        comparable = not reasons
        raw_delta = None
        direction = None
        if old_val is not None and new_val is not None:
            raw_delta = round(new_val - old_val, 6)
            if raw_delta > 0:
                direction = "increase"
            elif raw_delta < 0:
                direction = "decrease"
            else:
                direction = "unchanged"
        return {
            "metric": metric_key,
            "field": field,
            "unit": unit,
            "from_observation_id": older["id"],
            "to_observation_id": newer["id"],
            "from_day": older["day"],
            "to_day": newer["day"],
            "from_value": old_val,
            "to_value": new_val,
            "raw_delta": raw_delta,
            "direction": direction,
            "comparable": comparable,
            "reasons": sorted(set(reasons)),
            "error_from": older.get(error_field),
            "error_to": newer.get(error_field),
            "note": "程序计算的记录值算术差；原始差值不是增长/稳定结论。",
        }

    def _tool_query_measurement(self, args: dict) -> dict:
        self._check_args(args, _MEASUREMENT_ARG_KEYS)
        self._check_permission("query_measurement")
        effective_cutoff, cutoff_query = self._effective_cutoff(args)
        requested_archive, meta = self._resolve_target(args, requested_tool="query_measurement")
        groups, explicit_group = self._resolve_groups(args, allow_unknown_target=True)
        query_group = groups[0] if len(groups) == 1 else (explicit_group or (groups[0] if groups else None))
        day_filter, requested_days = self._day_filter(args, effective_cutoff)
        observation_id = args.get("observation_id")
        if observation_id is not None:
            observation_id = _arg_identifier(observation_id, "observation_id")
            if day_filter is None:
                matching_days = {
                    obs["day"]
                    for obs in self._observations
                    if obs.get("archive") == requested_archive
                    and obs["id"] == observation_id
                    and obs["day"] <= effective_cutoff
                    and obs.get("decision") != "review"
                    and (
                        query_group is None
                        or category_group(obs.get("category")) == query_group
                    )
                }
                day_filter = matching_days
        metrics = args.get("metrics")
        if metrics is not None:
            if not isinstance(metrics, list) or not metrics or not all(
                isinstance(item, str) and item in _METRIC_BY_KEY for item in metrics
            ):
                raise _ToolFailure("invalid_argument", "metrics must be a non-empty subset of length/width/area")
            if len(set(metrics)) != len(metrics):
                raise _ToolFailure("invalid_argument", "metrics contains duplicates")
            selected_metrics = list(metrics)
        else:
            selected_metrics = [key for key, _, _, _ in _METRICS]
        limit = args.get("limit", 100)
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 200:
            raise _ToolFailure("invalid_argument", "limit must be an integer in 1..200")

        filtered = self._base_filtered()
        records = []
        for obs in self._observations:
            if obs["day"] > effective_cutoff:
                filtered["future"] += 1
                continue
            if obs.get("archive") != requested_archive:
                if obs["day"] <= effective_cutoff and obs.get("archive") not in self._targets:
                    filtered["archive_mismatch"] += 1
                continue
            if day_filter is not None and obs["day"] not in day_filter:
                filtered["day_filtered"] += 1
                continue
            if obs.get("decision") == "review":
                filtered["review_pending"] += 1
                continue
            group = category_group(obs.get("category"))
            if query_group is not None and group != query_group:
                filtered["category_mismatch"] += 1
                continue
            if observation_id is not None and obs["id"] != observation_id:
                continue
            measurements = {}
            missing_fields = []
            for key, field, unit, error_field in _METRICS:
                value = obs.get(field)
                error = obs.get(error_field)
                measurements[key] = {
                    "value": value,
                    "unit": unit,
                    "error": error,
                    "error_unit": unit if error is not None else None,
                    "status": "recorded" if value is not None else "missing",
                }
                if value is None:
                    missing_fields.append(key)
            records.append(
                {
                    "evidence_id": f"E:meas:{obs['id']}",
                    "kind": "measurement",
                    "origin": sorted(obs.get("_origins") or [obs.get("_origin") or "baseline_report"]),
                    "observation_id": obs["id"],
                    "archive_id": obs["archive"],
                    "day": obs["day"],
                    "category": obs["category"],
                    "category_group": group,
                    "measurements": measurements,
                    "calibration": {
                        "version": obs.get("calibration_version"),
                        "recorded": bool(obs.get("calibration_version")),
                    },
                    "measurement_points": {
                        "stop_id": obs.get("stop_id"),
                        "camera": obs.get("camera"),
                        "wall": infer_wall(obs),
                        "frame": obs.get("frame"),
                        "capturedSec": obs.get("capturedSec"),
                        "position": {"xM": obs.get("xM"), "yM": obs.get("yM"), "zM": obs.get("zM")},
                    },
                    "coverage": {
                        "coverage": obs.get("coverage"),
                        "state": coverage_state(obs),
                        "evidence": obs.get("coverage_evidence"),
                        "camera_status": obs.get("camera_status"),
                        "camera_status_valid": camera_status_valid(obs),
                    },
                    "original_image_index": {
                        "photo": obs.get("photo"),
                        "frame": obs.get("frame"),
                        "present": obs.get("photo") is not None,
                        "note": "仅返回原图索引引用，不读取或传输图像字节。",
                    },
                    "missing": {
                        "metrics": missing_fields,
                        "calibration": not bool(obs.get("calibration_version")),
                        "photo": obs.get("photo") is None,
                    },
                    "provenance": {
                        "origins": sorted(obs.get("_origins") or [obs.get("_origin") or "baseline_report"]),
                        "assessment_id": self._assessment_id,
                    },
                }
            )
        records.sort(key=lambda item: (item["day"], item["observation_id"]))
        if len(records) > limit:
            filtered["limit_truncated"] = len(records) - limit
            records = records[:limit]

        # Program-computed series/deltas (always by program, never by model)
        observed_by_key = {(obs.get("archive"), obs["id"]): obs for obs in self._observations}
        ordered_obs = []
        for record in records:
            source = observed_by_key.get((record["archive_id"], record["observation_id"]))
            if source is not None:
                ordered_obs.append((record, source))
        computed_metrics = {}
        for metric_key in selected_metrics:
            field, unit, error_field = _METRIC_BY_KEY[metric_key]
            values = [
                {
                    "day": record["day"],
                    "observation_id": record["observation_id"],
                    "value": record["measurements"][metric_key]["value"],
                    "unit": unit,
                    "error": record["measurements"][metric_key]["error"],
                    "calibration_version": record["calibration"]["version"],
                    "coverage_state": record["coverage"]["state"],
                }
                for record in records
            ]
            deltas = []
            for index in range(1, len(ordered_obs)):
                older = ordered_obs[index - 1][1]
                newer = ordered_obs[index][1]
                deltas.append(self._pair_metrics_compare(older, newer, metric_key))
            calibrations = [record["calibration"]["version"] for record in records]
            computed_metrics[metric_key] = {
                "field": field,
                "unit": unit,
                "values": values,
                "deltas": deltas,
                "calibration_versions": calibrations,
                "calibration_consistent": bool(calibrations) and None not in calibrations and len(set(calibrations)) == 1,
                "series_comparable": bool(deltas) and all(item["comparable"] for item in deltas),
                "missing_values": [v["observation_id"] for v in values if v["value"] is None],
                "note": "由程序计算的记录值与相邻期算术差；不可比时仍列出原始差值但不判趋势。",
            }

        observation_days = {record["day"] for record in records}
        distinctions = self._coverage_distinctions(
            requested_archive,
            effective_cutoff=effective_cutoff,
            day_filter=day_filter,
            observation_days=observation_days,
        )
        status = self._status_from_distinctions(records, distinctions)
        reasons = list(distinctions["reasons"])
        missing_fields = []
        for record in records:
            for key in record["missing"]["metrics"]:
                missing_fields.append(f"{key}:{record['observation_id']}")
            if record["missing"]["calibration"]:
                reasons.append("calibration_unknown")
            if record["coverage"]["state"] == "unknown":
                reasons.append("coverage_unknown")
            elif record["coverage"]["state"] == "partial":
                reasons.append("coverage_partial")
            if not record["coverage"]["camera_status_valid"]:
                reasons.append("camera_status_invalid")
            if record["missing"]["photo"]:
                reasons.append("photo_reference_missing")
        if status == "no_records" and not reasons:
            reasons.append("no_measurement_records_before_cutoff")
        if status == "no_records" and observation_id is not None:
            reasons.append(f"observation_not_found:{observation_id}")
        if status == "not_covered":
            reasons.append("target_period_not_covered")
        if status == "not_detected":
            reasons.append("covered_and_detection_valid_no_observation")
        return self._base_envelope(
            "query_measurement",
            status=status,
            records=records,
            query={
                "target_id": requested_archive,
                "observation_id": observation_id,
                "metrics": selected_metrics,
                "day_filter": sorted(day_filter) if day_filter is not None else None,
                **cutoff_query,
            },
            scope=self._scope(
                requested_archive,
                extra={"role": meta.get("role"), "defect_group": query_group, "computed_by": "program"},
            ),
            effective_cutoff=effective_cutoff,
            missing=self._missing_block(
                status,
                reasons=reasons,
                distinctions=distinctions,
                measurement_fields=sorted(set(missing_fields)),
            ),
            filtered=filtered,
            limitations=[
                "原测值、标定、单位、测点、覆盖与原图索引均来自档案记录；缺失测量保持 null，不填零。",
                "所有差值与可比性标记由程序计算；原始差值不自动解释为增长、稳定或修复。",
            ],
            disclosure="测量计算在程序内完成，模型只读取结构化结果，不执行计算也不访问图像字节。",
            extra={"computed": {"by": "program", "metrics": computed_metrics}},
        )

    # -- nearby defects ---------------------------------------------------

    def _target_pair_reference(self, target_archive: str, days: tuple[str, str], query_group: str | None) -> dict:
        pair = {}
        for day in days:
            candidates = [
                obs for obs in self._observations
                if obs.get("archive") == target_archive
                and obs["day"] == day
                and obs.get("decision") != "review"
                and (query_group is None or category_group(obs.get("category")) == query_group)
            ]
            if candidates:
                pair[day] = sorted(candidates, key=lambda item: item["id"])[0]
        return pair

    def _tool_query_nearby_defects(self, args: dict) -> dict:
        self._check_args(args, _NEARBY_ARG_KEYS)
        self._check_permission("query_nearby_defects")
        effective_cutoff, cutoff_query = self._effective_cutoff(args)
        requested_archive, anchor_meta = self._resolve_target(args, requested_tool="query_nearby_defects")
        groups, explicit_group = self._resolve_groups(args, allow_unknown_target=True)
        query_group = groups[0] if len(groups) == 1 else (explicit_group or (groups[0] if groups else None))
        relation_filter = args.get("relation")
        if relation_filter is not None:
            if not isinstance(relation_filter, str) or relation_filter not in ("any", "same_batch", "adjacent_area") + RELATIONS:
                raise _ToolFailure("invalid_argument", "relation filter is invalid")
            if relation_filter == "any":
                relation_filter = None
        max_distance = args.get("max_distance_m")
        if max_distance is not None:
            max_distance = _contract_number(max_distance, "max_distance_m", minimum=0)
        limit = args.get("limit", 20)
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 50:
            raise _ToolFailure("invalid_argument", "limit must be an integer in 1..50")

        filtered = self._base_filtered()
        anchor_meta = self._targets.get(requested_archive) or anchor_meta
        anchor_pair = self._target_pair_reference(requested_archive, (self._baseline_day, self._review_day), query_group)
        anchor_delta = None
        if self._baseline_day in anchor_pair and self._review_day in anchor_pair:
            anchor_delta = self._pair_metrics_compare(
                anchor_pair[self._baseline_day], anchor_pair[self._review_day], "width"
            )
            if anchor_delta["raw_delta"] is None:
                anchor_delta = self._pair_metrics_compare(
                    anchor_pair[self._baseline_day], anchor_pair[self._review_day], "area"
                )
        excluded_targets = []
        selected_targets = []
        records = []
        all_common = set()
        all_exceptions = []

        for target_id, meta in sorted(self._targets.items()):
            if target_id == requested_archive or meta.get("role") != "comparison":
                continue
            target_excluded = []
            if relation_filter is not None:
                rel = meta.get("relation") or ""
                if relation_filter in ("same_batch", "adjacent_area"):
                    if relation_filter not in rel:
                        target_excluded.append(f"relation_mismatch:{rel}")
                elif rel != relation_filter:
                    target_excluded.append(f"relation_mismatch:{rel}")
            if max_distance is not None:
                if meta.get("distance_m") is None:
                    target_excluded.append("distance_missing")
                elif meta["distance_m"] > max_distance:
                    target_excluded.append("distance_exceeds_max")
            if self._permissions.get("archives") is not None and target_id not in self._permissions["archives"]:
                filtered["permission_denied"] += 1
                target_excluded.append("permission_denied")
            if target_excluded:
                excluded_targets.append({"target_id": target_id, "reasons": target_excluded})
                continue
            selected_targets.append(target_id)

            periods = []
            for obs in self._observations:
                if obs.get("archive") != target_id:
                    continue
                if obs["day"] > effective_cutoff:
                    filtered["future"] += 1
                    continue
                if obs.get("decision") == "review":
                    filtered["review_pending"] += 1
                    continue
                obs_group = category_group(obs.get("category"))
                if query_group is not None and obs_group != query_group:
                    filtered["category_mismatch"] += 1
                    continue
                periods.append(obs)
            periods.sort(key=lambda item: (item["day"], item["id"]))

            # Coverage distinctions per comparison target
            observation_days = {item["day"] for item in periods}
            coverage_info = self._coverage_distinctions(
                target_id,
                effective_cutoff=effective_cutoff,
                day_filter=None,
                observation_days=observation_days,
            )
            for day in coverage_info["not_covered_days"]:
                all_exceptions.append({"target_id": target_id, "exception": f"not_covered:{day}"})
            for day in coverage_info["not_detected_days"]:
                all_exceptions.append({"target_id": target_id, "exception": f"not_detected:{day}"})

            if not periods:
                if not coverage_info["not_covered_days"] and not coverage_info["not_detected_days"]:
                    excluded_targets.append({"target_id": target_id, "reasons": ["no_observations_before_cutoff"]})
                    selected_targets.remove(target_id)
                continue

            # Compare common conditions on aligned report days
            common = ["comparison_target_in_same_configuration_scope"]
            exceptions = []
            meta_group = meta.get("category_group") or (
                category_group(meta.get("category")) if meta.get("category") else None
            )
            if periods:
                obs_groups = sorted({category_group(item.get("category")) for item in periods if item.get("category")})
                target_group_set = obs_groups
            else:
                target_group_set = []
            if query_group and query_group in target_group_set:
                common.append("same_defect_group")
            elif query_group and target_group_set:
                exceptions.append(f"different_defect_group:{target_group_set}")
            if anchor_meta.get("same_batch") and meta.get("same_batch"):
                if anchor_meta["same_batch"] == meta["same_batch"]:
                    common.append("same_batch")
                else:
                    exceptions.append(
                        f"different_same_batch:{anchor_meta['same_batch']}->{meta['same_batch']}"
                    )
            elif meta.get("same_batch"):
                common.append("same_batch_declared")
            else:
                exceptions.append("same_batch_not_declared")
            anchor_wall = anchor_meta.get("wall") or (
                infer_wall(anchor_pair[self._review_day]) if self._review_day in anchor_pair else None
            )
            target_wall = meta.get("wall") or infer_wall(periods[-1])
            if anchor_wall and target_wall and anchor_wall == target_wall:
                common.append("same_wall")
            elif anchor_wall and target_wall:
                exceptions.append(f"different_wall:{anchor_wall}->{target_wall}")

            # Common camera/calibration/coverage on aligned days where both exist
            aligned_checks = []
            for day in (self._baseline_day, self._review_day):
                target_obs = next((item for item in periods if item["day"] == day), None)
                anchor_obs = anchor_pair.get(day)
                if target_obs is None or anchor_obs is None:
                    aligned_checks.append({"day": day, "status": "missing_side"})
                    if target_obs is None:
                        exceptions.append(f"missing_target_observation:{day}")
                    continue
                same_camera = target_obs.get("camera") == anchor_obs.get("camera")
                same_coverage = (target_obs.get("coverage") or "").lower() == (anchor_obs.get("coverage") or "").lower()
                same_calibration = target_obs.get("calibration_version") == anchor_obs.get("calibration_version")
                if same_camera:
                    common.append("same_camera_on_aligned_days")
                else:
                    exceptions.append(
                        f"different_camera:{day}:{anchor_obs.get('camera')}->{target_obs.get('camera')}"
                    )
                if same_coverage:
                    common.append("same_coverage_marker_on_aligned_days")
                else:
                    exceptions.append(
                        f"different_coverage:{day}:{anchor_obs.get('coverage')}->{target_obs.get('coverage')}"
                    )
                if same_calibration:
                    common.append("same_calibration_version_on_aligned_days")
                else:
                    exceptions.append(
                        f"different_calibration:{day}:{anchor_obs.get('calibration_version')}->{target_obs.get('calibration_version')}"
                    )
                aligned_checks.append(
                    {
                        "day": day,
                        "same_camera": same_camera,
                        "same_coverage_marker": same_coverage,
                        "same_calibration": same_calibration,
                    }
                )
            if meta.get("distance_m") is not None:
                common.append("distance_within_selection_scope")
            all_common.update(common)
            all_exceptions.append({"target_id": target_id, "exceptions": exceptions})

            pair_obs = {item["day"]: item for item in periods}
            program_computed = None
            primary_metric = "width" if query_group == "crack" or query_group is None else "area"
            if self._baseline_day in pair_obs and self._review_day in pair_obs:
                program_computed = self._pair_metrics_compare(
                    pair_obs[self._baseline_day], pair_obs[self._review_day], primary_metric
                )
                if program_computed["raw_delta"] is None:
                    alt_metric = "length" if primary_metric == "width" else "width"
                    program_computed = self._pair_metrics_compare(
                        pair_obs[self._baseline_day], pair_obs[self._review_day], alt_metric
                    )
                program_computed["basis"] = "aligned_to_target_report_days"
            else:
                exceptions.append("comparison_pair_days_missing")
                # Fall back to last two periods if aligned days are unavailable
                if len(periods) >= 2:
                    program_computed = self._pair_metrics_compare(
                        periods[-2], periods[-1], primary_metric
                    )
                    program_computed["basis"] = "last_two_available_periods"

            same_direction = None
            comparison_basis = "no_computed_delta"
            if program_computed and program_computed.get("direction") and anchor_delta and anchor_delta.get("direction"):
                target_dir = program_computed["direction"]
                anchor_dir = anchor_delta["direction"]
                same_direction = target_dir == anchor_dir
                if program_computed.get("comparable") and anchor_delta.get("comparable"):
                    comparison_basis = "comparable_raw_direction"
                else:
                    comparison_basis = "raw_direction_only_not_comparable"
            elif program_computed and program_computed.get("direction") is not None:
                comparison_basis = "target_direction_missing"

            records.append(
                {
                    "evidence_id": f"E:nearby:{target_id}",
                    "kind": "nearby_comparison",
                    "origin": sorted(
                        {origin for item in periods for origin in (item.get("_origins") or [item.get("_origin") or "baseline_report"])}
                    ),
                    "target_id": target_id,
                    "archive_id": target_id,
                    "relation": meta.get("relation"),
                    "same_batch": meta.get("same_batch"),
                    "distance_m": meta.get("distance_m"),
                    "region": meta.get("region"),
                    "selection_scope": {
                        "relation_filter": relation_filter,
                        "max_distance_m": max_distance,
                        "same_batch": anchor_meta.get("same_batch"),
                        "comparison_target_archive_id": target_id,
                    },
                    "matched_periods": [
                        {
                            "day": item["day"],
                            "observation_id": item["id"],
                            "category": item.get("category"),
                            "category_group": category_group(item.get("category")),
                            "measurements": {
                                "lengthMm": item.get("lengthMm"),
                                "widthMm": item.get("widthMm"),
                                "areaCm2": item.get("areaCm2"),
                            },
                            "conditions": {
                                "calibration_version": item.get("calibration_version"),
                                "camera": item.get("camera"),
                                "wall": infer_wall(item),
                                "coverage": item.get("coverage"),
                                "coverage_state": coverage_state(item),
                                "camera_status": item.get("camera_status"),
                                "length_error_mm": item.get("length_error_mm"),
                                "width_error_mm": item.get("width_error_mm"),
                                "area_error_cm2": item.get("area_error_cm2"),
                                "stop_id": item.get("stop_id"),
                                "photo": item.get("photo"),
                            },
                        }
                        for item in periods
                    ],
                    "common_conditions": list(dict.fromkeys(common)),
                    "exceptions": list(dict.fromkeys(exceptions)),
                    "aligned_conditions_check": aligned_checks,
                    "program_computed": program_computed,
                    "same_direction_as_target": same_direction,
                    "comparison_basis": comparison_basis,
                    "target_reference_computed": anchor_delta,
                    "coverage_distinctions": coverage_info,
                    "provenance": {
                        "origins": sorted(
                            {origin for item in periods for origin in (item.get("_origins") or [item.get("_origin") or "baseline_report"])}
                        ),
                        "assessment_id": self._assessment_id,
                    },
                }
            )
            if len(records) >= limit:
                filtered["limit_truncated"] = sum(1 for t in self._targets if t not in {r["target_id"] for r in records})
                break

        records.sort(key=lambda item: item["evidence_id"])
        all_common_sorted = sorted(all_common)
        observations_by_target = {
            record["target_id"]: [period["day"] for period in record["matched_periods"]]
            for record in records
        }
        # distinctions across selected targets (only for empty records)
        empty_not_covered = []
        empty_not_detected = []
        for target_id in selected_targets:
            days = set(observations_by_target.get(target_id, []))
            info = self._coverage_distinctions(
                target_id, effective_cutoff=effective_cutoff, day_filter=None, observation_days=days
            )
            empty_not_covered.extend(info["not_covered_days"])
            empty_not_detected.extend(info["not_detected_days"])
        distinctions = {
            "not_covered_days": sorted(set(empty_not_covered)),
            "not_detected_days": sorted(set(empty_not_detected)),
            "no_record_days": [],
            "reasons": [],
        }
        status = self._status_from_distinctions(records, distinctions)
        permission_only = (
            not records
            and filtered.get("permission_denied", 0) > 0
            and any("permission_denied" in item["reasons"] for item in excluded_targets)
        )
        reasons = []
        if not records:
            reasons.append("no_comparison_targets_with_available_evidence")
            if not any(meta.get("role") == "comparison" for meta in self._targets.values()):
                reasons.append("no_comparison_targets_configured")
            if status == "not_covered":
                reasons.append("comparison_target_period_not_covered")
            if status == "not_detected":
                reasons.append("comparison_target_covered_detection_valid_no_observation")
            if permission_only:
                reasons.append("permission_denied")
        if permission_only and not records:
            status = "request_failed"
            return self._base_envelope(
                "query_nearby_defects",
                status="request_failed",
                records=[],
                query={"target_id": requested_archive, "relation": relation_filter, "max_distance_m": max_distance, **cutoff_query},
                scope=self._scope(
                    requested_archive,
                    extra={
                        "role": anchor_meta.get("role"),
                        "defect_group": query_group,
                        "selection_scope": {
                            "relation_filter": relation_filter,
                            "max_distance_m": max_distance,
                            "same_batch": anchor_meta.get("same_batch"),
                        },
                    },
                ),
                effective_cutoff=effective_cutoff,
                missing={
                    "state": "request_failed",
                    "reasons": ["permission_denied"],
                    "not_covered_days": [],
                    "not_detected_days": [],
                    "no_record_days": [],
                    "missing_measurement_fields": [],
                    "permission_denied": True,
                },
                filtered=filtered,
                limitations=["对照目标均被权限过滤，未返回任何对照证据。"],
                disclosure="请求被权限校验拒绝，未泄露被拒绝目标的数据。",
                extra={
                    "error": {"code": "permission_denied", "message": "no permitted comparison target", "details": {}},
                    "selection_scope": {
                        "relation_filter": relation_filter,
                        "max_distance_m": max_distance,
                        "same_batch": anchor_meta.get("same_batch"),
                        "candidate_targets": sorted(
                            [tid for tid, meta in self._targets.items() if meta.get("role") == "comparison"]
                        ),
                        "selected_targets": [],
                        "excluded_targets": excluded_targets,
                    },
                    "common_conditions": [],
                    "exceptions": all_exceptions,
                },
            )

        return self._base_envelope(
            "query_nearby_defects",
            status=status,
            records=records,
            query={
                "target_id": requested_archive,
                "relation": relation_filter,
                "max_distance_m": max_distance,
                "limit": limit,
                **cutoff_query,
            },
            scope=self._scope(
                requested_archive,
                extra={
                    "role": anchor_meta.get("role"),
                    "defect_group": query_group,
                    "selection_scope": {
                        "relation_filter": relation_filter,
                        "max_distance_m": max_distance,
                        "same_batch": anchor_meta.get("same_batch"),
                    },
                },
            ),
            effective_cutoff=effective_cutoff,
            missing=self._missing_block(status, reasons=reasons, distinctions=distinctions),
            filtered=filtered,
            limitations=[
                "仅返回已声明的同批次或相邻对照目标；未声明对照目标时返回无记录，不虚构对照证据。",
                "共同条件与例外由程序按同一批次、病害组、墙面、镜头、覆盖与标定逐项比较；对照目标本身不是同一病害。",
                "对照变化由程序按对齐日期计算；同向变化仅表示模式一致，不证明共同测量偏差或局部真实变化。",
            ],
            disclosure="相邻/同批次证据仅作对照，不限定或替代目标本身的实测结论。",
            extra={
                "selection_scope": {
                    "relation_filter": relation_filter,
                    "max_distance_m": max_distance,
                    "same_batch": anchor_meta.get("same_batch"),
                    "candidate_targets": sorted(
                        [tid for tid, meta in self._targets.items() if meta.get("role") == "comparison"]
                    ),
                    "selected_targets": selected_targets,
                    "excluded_targets": excluded_targets,
                },
                "common_conditions": all_common_sorted,
                "exceptions": all_exceptions,
                "program_computed": True,
                "target_reference_computed": anchor_delta,
            },
        )

    # -- FMEA -------------------------------------------------------------

    def _tool_query_fmea(self, args: dict) -> dict:
        self._check_args(args, _FMEA_ARG_KEYS)
        self._check_permission("query_fmea")
        effective_cutoff, cutoff_query = self._effective_cutoff(args)
        chain_filter = args.get("chain_id")
        if chain_filter is not None:
            chain_filter = _arg_text(chain_filter, "chain_id", max_len=80, required=True)
        groups, _ = self._resolve_groups(args, allow_unknown_target=True)
        requested_groups = [group for group in groups if group in ("crack", "water")]
        if not groups:
            reasons = ["defect_group_unknown"]
            return self._base_envelope(
                "query_fmea",
                status="no_records",
                records=[],
                query={"defect_group": None, **cutoff_query},
                scope=self._scope(self._target_archive, extra={"defect_groups": []}),
                effective_cutoff=effective_cutoff,
                missing=self._missing_block(
                    "no_records",
                    reasons=reasons,
                    distinctions={"not_covered_days": [], "not_detected_days": [], "no_record_days": [], "reasons": reasons},
                ),
                filtered=self._base_filtered(),
                limitations=["未识别裂缝或渗漏病害组，未返回 FMEA 参考链。"],
                disclosure="FMEA 参考链仅作未验证背景，不构成诊断、正式条款或自动维修建议。",
            )
        if not requested_groups:
            reasons = ["no_curated_chain_for_group"]
            return self._base_envelope(
                "query_fmea",
                status="no_records",
                records=[],
                query={"defect_group": groups, **cutoff_query},
                scope=self._scope(self._target_archive, extra={"defect_groups": groups}),
                effective_cutoff=effective_cutoff,
                missing=self._missing_block(
                    "no_records",
                    reasons=reasons,
                    distinctions={"not_covered_days": [], "not_detected_days": [], "no_record_days": [], "reasons": reasons},
                ),
                filtered=self._base_filtered(),
                limitations=["当前参考知识仅接入裂缝与接缝渗漏两条 FMEA 链；其他病害组无参考链。"],
                disclosure="FMEA 参考链仅作未验证背景，不构成诊断、正式条款或自动维修建议。",
            )
        try:
            seed = load_reference_seed(self._reference_seed_path, explicit=True)
        except ContractError as exc:
            raise _ToolFailure("reference_seed_unavailable", exc.message) from exc

        records = []
        missing_reasons = []
        for group in requested_groups:
            chain_id = CURATED_CHAINS.get(group)
            if chain_filter is not None and chain_filter != chain_id:
                continue
            chain = (seed.get("chains") or {}).get(chain_id) if chain_id else None
            if chain is None:
                missing_reasons.append(f"chain_missing:{group}")
                continue
            intervention = copy.deepcopy(chain.get("intervention_reference") or {})
            intervention["not_auto_recommended"] = True
            conditions = [
                "参考链仅为未验证背景，候选成因与机理需现场证据验证。",
                "干预参考不是自动维修建议，需专业评估与适用条件核实。",
            ]
            conditions.extend(intervention.get("cautions") or [])
            records.append(
                {
                    "evidence_id": f"E:fmea:{chain['chain_id']}",
                    "kind": "fmea_reference_chain",
                    "chain_id": chain["chain_id"],
                    "defect_group": group,
                    "component": copy.deepcopy(chain.get("component") or {}),
                    "mechanism": copy.deepcopy(chain.get("mechanism") or {}),
                    "defect": copy.deepcopy(chain.get("defect") or {}),
                    "indicators": copy.deepcopy(chain.get("indicators") or []),
                    "candidate_causes": copy.deepcopy(chain.get("cause") or {}),
                    "conditions": list(dict.fromkeys(conditions)),
                    "measures": intervention,
                    "reference_only": True,
                    "non_engineering": True,
                    "formal_clause": False,
                    "approved": False,
                    "approval_status": "reference_only_not_approved",
                    "scope": {
                        "defect_group": group,
                        "applicability": "reference_background_only",
                        "formal_citation_allowed": False,
                        "requires_field_verification": True,
                    },
                    "provenance": {
                        "seed_schema_version": seed.get("schema_version"),
                        "seed_content_hash": seed.get("content_hash"),
                        "source_ids": list(chain.get("source_ids") or []),
                        "source_documents": list(chain.get("source_documents") or []),
                    },
                }
            )
        status = "ok" if records else "no_records"
        if chain_filter is not None and not records:
            missing_reasons.append("requested_chain_not_found")
        if not records and not missing_reasons:
            missing_reasons.append("no_fmea_chain_records")
        extra = {
            "reference_seed": {
                "status": seed.get("status"),
                "schema_version": seed.get("schema_version"),
                "content_hash": seed.get("content_hash"),
                "usage_policy": copy.deepcopy(seed.get("usage_policy")),
            },
            "formal_clause": False,
            "reference_only": True,
        }
        return self._base_envelope(
            "query_fmea",
            status=status,
            records=records,
            query={"defect_group": requested_groups, "chain_id": chain_filter, **cutoff_query},
            scope=self._scope(
                self._target_archive,
                extra={"defect_groups": requested_groups, "reference_only": True},
            ),
            effective_cutoff=effective_cutoff,
            missing=self._missing_block(
                status,
                reasons=missing_reasons,
                distinctions={"not_covered_days": [], "not_detected_days": [], "no_record_days": [], "reasons": missing_reasons},
            ),
            filtered=self._base_filtered(),
            limitations=[
                "FMEA 参考链只提供部件、机理、指标、候选成因、条件与措施参考，不是现场诊断、评级或正式规范依据。",
                "措施字段仅作参考背景并明确禁止自动执行；不控制设备、不生成维修指令。",
            ],
            disclosure="FMEA 知识链来自现有未验证参考种子（reference_only），与正式条款库严格分离。",
            extra=extra,
        )

    # -- knowledge --------------------------------------------------------

    @staticmethod
    def _knowledge_terms(text: str) -> list[str]:
        normalized = text.casefold()
        terms = set()
        for token in re.findall(r"[a-z0-9]{2,}", normalized):
            terms.add(token)
        for run in re.findall(r"[\u3400-\u9fff]+", normalized):
            if len(run) == 1:
                terms.add(run)
            else:
                for index in range(len(run) - 1):
                    terms.add(run[index : index + 2])
        return sorted(terms)

    def _tool_search_knowledge(self, args: dict) -> dict:
        self._check_args(args, _KNOWLEDGE_ARG_KEYS)
        self._check_permission("search_knowledge")
        # Note: in search_knowledge, as_of_date is the explicit formal-clause
        # evaluation reference date, not an archive cutoff; only cutoff_date
        # may further bound the knowledge envelope.
        cutoff_query = {}
        if args.get("cutoff_date") is not None:
            cutoff = _arg_day(args["cutoff_date"], "cutoff_date")
            if cutoff > self._cutoff_date:
                raise _ToolFailure(
                    "beyond_cutoff",
                    f"requested cutoff {cutoff} exceeds allowed cutoff {self._cutoff_date}",
                )
            effective_cutoff = cutoff
            cutoff_query = {"requested_cutoff_date": cutoff}
        else:
            effective_cutoff = self._cutoff_date
        query_text = _arg_text(args.get("query"), "query", max_len=1024, required=True)
        backend = args.get("backend", "auto")
        if backend not in ("auto", "lexical", "lightrag"):
            raise _ToolFailure("invalid_argument", "backend must be auto, lexical or lightrag")
        limit = args.get("limit", 5)
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 24:
            raise _ToolFailure("invalid_argument", "limit must be an integer in 1..24")

        groups, _ = self._resolve_groups(args, allow_unknown_target=True)
        formal_groups = [group for group in groups if group in ("crack", "water")]

        # Formal layer: only explicit arguments; zero approved clauses is normal.
        formal_context = build_formal_clause_context(
            registry_path=self._formal_registry_path,
            as_of_date=args.get("as_of_date"),
            scope=args.get("scope"),
            category_groups=formal_groups,
        )
        formal_records = []
        formal_missing_reasons = []
        formal_status = formal_context.get("status")
        if formal_status == "available":
            query_terms = self._knowledge_terms(query_text)
            matched = 0
            filtered_out = 0
            for clause in formal_context.get("clauses") or []:
                body = clause.get("excerpt") or clause.get("reference_note") or ""
                haystack = " ".join(
                    str(item)
                    for item in (
                        clause.get("clause_id"),
                        clause.get("source_id"),
                        clause.get("source_version"),
                        clause.get("locator"),
                        " ".join(clause.get("target_types") or []),
                        body,
                    )
                ).casefold()
                hit = any(term in haystack for term in query_terms)
                if not hit:
                    filtered_out += 1
                    continue
                matched += 1
                formal_records.append(
                    {
                        "evidence_id": f"E:formal:{clause['clause_id']}",
                        "kind": "formal_clause",
                        "clause_id": clause["clause_id"],
                        "source_id": clause["source_id"],
                        "source_version": clause["source_version"],
                        "edition": clause["source_version"],
                        "locator": clause["locator"],
                        "effective_from": clause["effective_from"],
                        "effective_until": clause["effective_until"],
                        "approval_status": "approved_by_human",
                        "approved_by_human": True,
                        "rights_status": clause["rights_status"],
                        "approval": {
                            "status": "approved",
                            "approved_by_human": True,
                        },
                        "scope": {
                            "target_types": list(clause["target_types"]),
                            "requested_scope": formal_context.get("scope"),
                            "applicable": True,
                        },
                        "language": clause["language"],
                        "content_mode": clause["content_mode"],
                        "excerpt": clause["excerpt"],
                        "excerpt_sha256": clause["excerpt_sha256"],
                        "reference_note": clause["reference_note"],
                        "formal_citation": True,
                        "reference_only": False,
                        "approved": True,
                        "provenance": {
                            "registry_content_hash": formal_context.get("registry_content_hash"),
                            "registry_last_updated": formal_context.get("registry_last_updated"),
                            "evaluation_reference_date": formal_context.get("evaluation_reference_date"),
                        },
                    }
                )
            formal_context_summary = {
                "status": "available",
                "matched_clauses": matched,
                "query_filtered_out": filtered_out,
                "registry_eligible_clauses": formal_context.get("registry_eligible_clauses"),
                "registry_content_hash": formal_context.get("registry_content_hash"),
                "evaluation_reference_date": formal_context.get("evaluation_reference_date"),
                "scope": formal_context.get("scope"),
            }
            if matched == 0:
                formal_missing_reasons.append("formal_approved_but_no_query_match")
        else:
            formal_context_summary = {
                "status": formal_status,
                "matched_clauses": 0,
                "registry_eligible_clauses": formal_context.get("registry_eligible_clauses"),
                "registry_content_hash": formal_context.get("registry_content_hash"),
                "evaluation_reference_date": formal_context.get("evaluation_reference_date"),
                "scope": formal_context.get("scope"),
                "error_code": formal_context.get("registry_error_code"),
                "disclosure": formal_context.get("disclosure"),
            }
            formal_missing_reasons.append(f"formal_{formal_status}")

        # Reference layer: offline lexical baseline and optional local LightRAG.
        corpus = None
        corpus_status = {"status": "not_loaded"}
        corpus_error = None
        if backend in ("auto", "lexical"):
            try:
                corpus = load_reference_corpus(self._reference_corpus_path)
                corpus_status = {
                    "status": "loaded",
                    "corpus_version": corpus.get("corpus_version"),
                    "content_hash": corpus_content_hash(corpus),
                }
            except ContractError as exc:
                corpus_error = exc.code
                corpus_status = {"status": "unavailable", "error_code": exc.code}
        reference_hits: dict[str, dict] = {}
        backends = {"lexical": {"status": "not_requested"}, "lightrag": {"status": "not_requested"}}
        if corpus is not None and backend in ("auto", "lexical"):
            try:
                lexical = search_reference_corpus(corpus, query_text, limit=limit)
            except ContractError as exc:
                raise _ToolFailure(exc.code, exc.message) from exc
            backends["lexical"] = {
                "status": "ok" if lexical["hits"] else "no_match",
                "match_count": lexical["match_count"],
                "corpus_version": lexical["corpus_version"],
                "content_hash": lexical["content_hash"],
            }
            for rank, hit in enumerate(lexical["hits"], 1):
                reference_hits[hit["atom_id"]] = {
                    "hit": hit,
                    "backends": ["lexical"],
                    "rank": rank,
                }
        elif corpus is None and backend in ("auto", "lexical"):
            backends["lexical"] = {"status": "unavailable", "error_code": corpus_error}

        should_attempt_lightrag = (
            backend == "lightrag"
            or (backend == "auto" and (self._use_lightrag or self._lightrag_root is not None))
        )
        if should_attempt_lightrag:
            try:
                import asyncio

                from . import lightrag_reference

                root = self._lightrag_root if self._lightrag_root is not None else lightrag_reference.ROOT
                lightrag_result = asyncio.run(lightrag_reference.query_index(query_text, limit=limit, root=root))
                backends["lightrag"] = {
                    "status": "ok" if lightrag_result.get("hits") else "no_match",
                    "match_count": len(lightrag_result.get("hits") or []),
                    "corpus_version": lightrag_result.get("corpus_version"),
                    "content_hash": lightrag_result.get("corpus_hash"),
                    "mode": lightrag_result.get("mode"),
                    "graph_edges": lightrag_result.get("graph_edges"),
                }
                for rank, hit in enumerate(lightrag_result.get("hits") or [], 1):
                    existing = reference_hits.get(hit["atom_id"])
                    if existing:
                        if "lightrag" not in existing["backends"]:
                            existing["backends"].append("lightrag")
                        existing["lightrag_rank"] = rank
                    else:
                        reference_hits[hit["atom_id"]] = {
                            "hit": hit,
                            "backends": ["lightrag"],
                            "rank": rank,
                        }
            except (ContractError, OSError, RuntimeError, ValueError) as exc:
                code = getattr(exc, "code", "lightrag_unavailable")
                backends["lightrag"] = {"status": "unavailable", "error_code": code, "message": str(exc)}
                if backend == "lightrag":
                    raise _ToolFailure(
                        "lightrag_unavailable",
                        f"LightRAG retrieval unavailable: {code}",
                        {"backend": "lightrag", "error_code": code},
                    ) from exc
                formal_missing_reasons.append("lightrag_unavailable")

        reference_records = []
        for atom_id in sorted(reference_hits):
            entry = reference_hits[atom_id]
            hit = entry["hit"]
            reference_records.append(
                {
                    "evidence_id": f"E:ref:{atom_id}",
                    "kind": "reference_atom",
                    "atom_id": atom_id,
                    "origin": hit.get("origin") or "reference_corpus",
                    "category": hit.get("category"),
                    "topic": hit.get("topic"),
                    "title": hit.get("title"),
                    "content": hit.get("content"),
                    "source_ids": list(hit.get("source_ids") or []),
                    "locator": copy.deepcopy(hit.get("locator")),
                    "edition": {
                        "corpus_version": (corpus or {}).get("corpus_version") or backends["lexical"].get("corpus_version"),
                        "corpus_hash": (corpus_status or {}).get("content_hash") or backends["lexical"].get("content_hash"),
                        "atom_content_mode": hit.get("content_mode"),
                    },
                    "approval_status": "reference_only_not_approved",
                    "approved": False,
                    "approval": {
                        "status": "not_approved_for_formal_citation",
                        "reference_only": True,
                        "formal_citation_allowed": False,
                    },
                    "scope": {
                        "applicability": "reference_background_only",
                        "category": hit.get("category"),
                        "formal_citation_allowed": False,
                        "not_engineering_basis": True,
                    },
                    "formal_citation": False,
                    "reference_only": True,
                    "retrieval_backends": sorted(entry["backends"]),
                    "score": hit.get("score"),
                    "matched_terms": list(hit.get("matched_terms") or []),
                    "provenance": {
                        "corpus_content_hash": (corpus_status or {}).get("content_hash") or backends["lexical"].get("content_hash"),
                        "source_ids": list(hit.get("source_ids") or []),
                    },
                }
            )
        # Sort reference records by best rank then atom_id
        reference_records.sort(key=lambda item: (reference_hits[item["atom_id"]]["rank"], item["atom_id"]))
        records = formal_records + reference_records

        if not records:
            if backend == "lexical" and corpus is None:
                raise _ToolFailure("reference_corpus_unavailable", f"reference corpus unavailable: {corpus_error}")
            if backend == "auto" and corpus is None and backends["lightrag"].get("status") == "unavailable":
                raise _ToolFailure("knowledge_unavailable", "no knowledge backend available")
            if corpus is not None or formal_status not in ("registry_unavailable",):
                pass
            else:
                raise _ToolFailure("knowledge_unavailable", "formal registry and reference corpus are unavailable")

        status = "ok" if records else "no_records"
        missing_reasons = []
        if not records:
            missing_reasons.extend(formal_missing_reasons)
            if backends["lexical"].get("status") in ("no_match", "not_loaded", "not_requested"):
                missing_reasons.append("reference_no_match")
            if backends["lightrag"].get("status") in ("no_match", "not_configured", "not_requested"):
                missing_reasons.append("lightrag_no_match_or_not_configured")
            missing_reasons.append("no_knowledge_records")
        else:
            if formal_status != "available":
                missing_reasons.append(f"formal_{formal_status}")
            if backends["lexical"].get("status") == "unavailable":
                missing_reasons.append("reference_corpus_unavailable")
            if backends["lightrag"].get("status") == "unavailable":
                missing_reasons.append("lightrag_unavailable")
            if formal_status == "available" and not formal_records:
                missing_reasons.append("formal_approved_but_no_query_match")
        distinctions = {
            "not_covered_days": [],
            "not_detected_days": [],
            "no_record_days": [],
            "reasons": missing_reasons,
        }
        extra = {
            "formal_retrieval": formal_context_summary,
            "reference_retrieval": {
                "corpus": corpus_status,
                "backends": backends,
                "requested_backend": backend,
            },
            "approval_distinction": {
                "approved_formal_clauses": len(formal_records),
                "registry_eligible_clauses": formal_context.get("registry_eligible_clauses") or 0,
                "reference_only_records": len(reference_records),
                "zero_approved_is_normal": True,
                "reference_promoted_to_formal": False,
            },
        }
        return self._base_envelope(
            "search_knowledge",
            status=status,
            records=records,
            query={
                "query": query_text,
                "as_of_date": args.get("as_of_date"),
                "scope": args.get("scope"),
                "defect_group": formal_groups,
                "backend": backend,
                "limit": limit,
                **cutoff_query,
            },
            scope=self._scope(
                self._target_archive,
                extra={
                    "defect_groups": formal_groups,
                    "formal_registry": "explicit-args-only",
                    "reference_only": True,
                },
            ),
            effective_cutoff=effective_cutoff,
            missing=self._missing_block(status, reasons=missing_reasons, distinctions=distinctions),
            filtered=self._base_filtered(),
            limitations=[
                "只有经人工批准、权利确认、在有效日期内且适用范围匹配的正式条款才能作为正式依据；当前正式库 0 条获批属于正常状态。",
                "参考资料（FMEA 参考原子与论文转述）仅为未批准参考背景，不构成正式规范判断、诊断或评级。",
                "测试条款只存在于调用方显式提供的临时 registry 路径，不会写入正式知识库。",
            ],
            disclosure=(
                "正式条款与参考资料分层返回并明确标注审批状态；未用参考资料替代正式条款，"
                "未批准资料不冒充正式依据。"
            ),
            extra=extra,
        )

    # -- recheck queue ----------------------------------------------------

    def _known_evidence_catalog(self) -> set[str]:
        catalog = set(self._extra_evidence_ids)
        for obs in self._observations:
            catalog.add(obs["id"])
            catalog.add(f"E:hist:{obs['id']}")
            catalog.add(f"E:meas:{obs['id']}")
        for archive_id in self._targets:
            catalog.add(f"E:nearby:{archive_id}")
            catalog.add(archive_id)
        for gap in self._report.get("missing_evidence") or []:
            if gap.get("code"):
                catalog.add(gap["code"])
        for rule in self._report.get("rule_results") or []:
            if rule.get("rule_id"):
                catalog.add(rule["rule_id"])
        for change in self._report.get("changes") or []:
            catalog.add(change.get("metric"))
            catalog.add(f"change:{change.get('metric')}")
        formal = self._report.get("formal_clause_context") or {}
        for clause in formal.get("clauses") or []:
            if clause.get("clause_id"):
                catalog.add(clause["clause_id"])
        for citation in (self._report.get("knowledge_references") or {}).get("citations") or []:
            if citation.get("id"):
                catalog.add(citation["id"])
        catalog.discard(None)
        return catalog

    def _tool_request_recheck(self, args: dict) -> dict:
        self._check_args(args, _RECHECK_ARG_KEYS)
        self._check_permission("request_recheck")
        effective_cutoff, cutoff_query = self._effective_cutoff(args)
        requested_archive, meta = self._resolve_target(args, requested_tool="request_recheck")
        mode = args.get("mode", "propose")
        if mode not in ("propose", "queue"):
            raise _ToolFailure("invalid_argument", "mode must be propose or queue")
        confirmed = args.get("confirmed", False)
        if not isinstance(confirmed, bool):
            raise _ToolFailure("invalid_argument", "confirmed must be boolean")
        hypothesis_ids = args.get("hypothesis_ids")
        if (
            not isinstance(hypothesis_ids, list)
            or not hypothesis_ids
            or not all(isinstance(item, str) and _SAFE_TEXT_RE.fullmatch(item.strip()) for item in hypothesis_ids)
        ):
            raise _ToolFailure("invalid_argument", "hypothesis_ids must be a non-empty string array")
        hypothesis_ids = [item.strip() for item in hypothesis_ids]
        if len(set(hypothesis_ids)) != len(hypothesis_ids):
            raise _ToolFailure("invalid_argument", "hypothesis_ids contains duplicates")
        if self._known_hypotheses:
            unknown = [item for item in hypothesis_ids if item not in self._known_hypotheses]
            if unknown:
                raise _ToolFailure("unknown_hypothesis", f"unknown hypothesis id(s): {unknown}")
        verification_condition = _arg_text(
            args.get("verification_condition"), "verification_condition", max_len=600, required=True
        )
        action_text = args.get("action", args.get("text"))
        action_text = _arg_text(action_text, "action", max_len=600, required=True)
        reason = _arg_text(args.get("reason"), "reason", max_len=600)
        evidence_ids = args.get("evidence_ids", [])
        if not isinstance(evidence_ids, list) or not all(
            isinstance(item, str) and _EVIDENCE_ID_RE.fullmatch(item) for item in evidence_ids
        ):
            raise _ToolFailure("invalid_argument", "evidence_ids must be an array of evidence identifiers")
        catalog = self._known_evidence_catalog()
        unknown_evidence = [item for item in evidence_ids if item not in catalog]
        if unknown_evidence:
            raise _ToolFailure("unknown_evidence_id", f"unknown evidence id(s): {unknown_evidence}")
        mandatory = args.get("mandatory", False)
        if not isinstance(mandatory, bool):
            raise _ToolFailure("invalid_argument", "mandatory must be boolean")
        priority = args.get("priority", "normal")
        if priority not in ("high", "normal", "low"):
            raise _ToolFailure("invalid_argument", "priority must be high, normal or low")
        created_by = _arg_text(args.get("created_by"), "created_by", max_len=80) or "p2_tools"

        canonical_payload = {
            "assessment_id": self._assessment_id,
            "target_id": requested_archive,
            "hypothesis_ids": sorted(hypothesis_ids),
            "verification_condition": verification_condition,
            "action": action_text,
            "evidence_ids": sorted(evidence_ids),
            "mandatory": mandatory,
            "priority": priority,
        }
        recheck_id = "RQ-" + _sha256_text(canonical_json(canonical_payload))[:16]
        record = {
            "evidence_id": f"E:recheck:{recheck_id}",
            "kind": "recheck_request",
            "recheck_id": recheck_id,
            "status": "queued" if mode == "queue" else "proposed",
            "target_id": requested_archive,
            "archive_id": requested_archive,
            "experiment_id": self._experiment_id,
            "assessment_id": self._assessment_id,
            "hypothesis_ids": hypothesis_ids,
            "verification_condition": verification_condition,
            "action": action_text,
            "reason": reason,
            "evidence_ids": evidence_ids,
            "mandatory": mandatory,
            "priority": priority,
            "created_by": created_by,
            "machine_action": False,
            "device_control": False,
            "queued": mode == "queue",
            "requires_confirmation_for_queue": True,
        }
        write_performed = False
        created = False
        queue_path_label = None
        if mode == "queue":
            if not confirmed:
                raise _ToolFailure(
                    "confirmation_required",
                    "mode=queue requires explicit confirmed=true",
                )
            if self._recheck_queue_path is None:
                raise _ToolFailure("queue_not_configured", "no explicit recheck queue path configured")
            queue_path_label = self._recheck_queue_path.name
            queue_doc = self._load_or_init_queue()
            existing = next(
                (item for item in queue_doc["items"] if item.get("recheck_id") == recheck_id), None
            )
            stored_item = {
                "recheck_id": recheck_id,
                "target_id": requested_archive,
                "hypothesis_ids": list(hypothesis_ids),
                "verification_condition": verification_condition,
                "action": action_text,
                "reason": reason,
                "evidence_ids": list(evidence_ids),
                "mandatory": mandatory,
                "priority": priority,
                "created_by": created_by,
                "status": "queued",
                "machine_action": False,
                "device_control": False,
                "sources": {
                    "assessment_id": self._assessment_id,
                    "evidence_ids": list(evidence_ids),
                },
            }
            if existing is not None:
                comparable_existing = {k: v for k, v in existing.items() if k not in ("queued_at", "sources")}
                comparable_new = {k: v for k, v in stored_item.items() if k not in ("queued_at", "sources")}
                if canonical_json(comparable_existing) != canonical_json(comparable_new):
                    raise _ToolFailure(
                        "recheck_conflict",
                        f"recheck id {recheck_id} already queued with different content",
                    )
                created = False
            else:
                queue_doc["items"].append(stored_item)
                queue_doc["items"].sort(key=lambda item: item.get("recheck_id") or "")
                _atomic_write_json(self._recheck_queue_path, queue_doc)
                created = True
                write_performed = True
            record["status"] = "queued"
            record["queued"] = True
        else:
            record["status"] = "proposed"
        missing_reasons = []
        if mode == "propose":
            missing_reasons.append("proposal_only_not_written")
        extra = {
            "mode": mode,
            "queued": mode == "queue",
            "write_performed": write_performed,
            "created": created,
            "requires_confirmation": mode == "queue" and not confirmed,
            "machine_action": False,
            "device_control": False,
            "queue": {
                "configured": self._recheck_queue_path is not None,
                "file": queue_path_label,
                "schema_version": RECHECK_QUEUE_SCHEMA_VERSION,
            },
            "recheck": {
                "recheck_id": recheck_id,
                "target_id": requested_archive,
                "hypothesis_ids": hypothesis_ids,
                "verification_condition": verification_condition,
            },
        }
        distinctions = {
            "not_covered_days": [],
            "not_detected_days": [],
            "no_record_days": [],
            "reasons": missing_reasons,
        }
        return self._base_envelope(
            "request_recheck",
            status="ok",
            records=[record],
            query={
                "target_id": requested_archive,
                "mode": mode,
                "confirmed": confirmed,
                "priority": priority,
                **cutoff_query,
            },
            scope=self._scope(
                requested_archive,
                extra={
                    "role": meta.get("role"),
                    "write_scope": "pending_recheck_queue_only",
                    "machine_control": False,
                },
            ),
            effective_cutoff=effective_cutoff,
            missing=self._missing_block("ok", reasons=missing_reasons, distinctions=distinctions),
            filtered=self._base_filtered(),
            limitations=[
                "复查请求只进入待复查队列，不控制设备、不触发机械动作，也不代表已执行复查。",
                "队列写入必须显式 mode=queue 且 confirmed=true，并经过字段与引用校验；propose 模式不写文件。",
            ],
            disclosure="待复查项关联目标、待区分假设与验证条件，供人工/规划使用；不直接控制设备。",
            extra=extra,
        )

    def _load_or_init_queue(self) -> dict:
        path = self._recheck_queue_path
        if path is None:
            raise _ToolFailure("queue_not_configured", "no explicit recheck queue path configured")
        if not path.exists():
            return {
                "schema_version": RECHECK_QUEUE_SCHEMA_VERSION,
                "assessment_id": self._assessment_id,
                "experiment_id": self._experiment_id,
                "target_archive_id": self._target_archive,
                "items": [],
            }
        if not path.is_file():
            raise _ToolFailure("queue_invalid", "recheck queue path is not a file")
        try:
            doc = load_json_file(path)
        except ContractError as exc:
            raise _ToolFailure("queue_invalid", exc.message) from exc
        if not isinstance(doc, dict) or doc.get("schema_version") != RECHECK_QUEUE_SCHEMA_VERSION:
            raise _ToolFailure("queue_invalid", "recheck queue schema mismatch")
        if (
            doc.get("assessment_id") != self._assessment_id
            or doc.get("experiment_id") != self._experiment_id
            or doc.get("target_archive_id") != self._target_archive
        ):
            raise _ToolFailure("queue_mismatch", "recheck queue belongs to a different assessment/target")
        items = doc.get("items")
        if not isinstance(items, list) or not all(isinstance(item, dict) and isinstance(item.get("recheck_id"), str) for item in items):
            raise _ToolFailure("queue_invalid", "recheck queue items invalid")
        if len({item["recheck_id"] for item in items}) != len(items):
            raise _ToolFailure("queue_invalid", "duplicate recheck_id in queue")
        for item in items:
            if item.get("machine_action") not in (False, None) or item.get("device_control") not in (False, None):
                raise _ToolFailure("queue_invalid", "recheck queue contains machine/device action")
        return doc


def build_toolbox(report: dict, **kwargs) -> EvidenceToolbox:
    """Construct an :class:`EvidenceToolbox` for one validated baseline report."""
    return EvidenceToolbox(report, **kwargs)


def make_tools(report: dict, **kwargs):
    """Return the shared ``tools(name, args)`` callable bound to a new toolbox."""
    toolbox = build_toolbox(report, **kwargs)
    return toolbox.tools


def tools(name: str, args: dict | None = None, *, toolbox: EvidenceToolbox | None = None) -> dict:
    """Shared module-level dispatcher; requires an explicit toolbox instance."""
    if toolbox is None:
        raise ContractError(
            "toolbox_required",
            "use build_toolbox(report).tools(name, args) or pass toolbox=...",
        )
    return toolbox.tools(name, args)
