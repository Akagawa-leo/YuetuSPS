"""Input, report and status contracts for the offline P1 assessment.

All inputs are validated against strict field whitelists. Unknown keys,
simulation/evaluation truth fields, sample-source observations and unrecorded
non-JSON numbers are rejected (fail closed). Missing measurements stay ``None``
and are never coerced to zero.

Canonical observation fields mirror ``Assets/Inspection/Archive.cs``
(``Observation`` public fields, serialized with DataContractJsonSerializer) and
add explicitly named supplemental fields from the P1 design:

Supplemental (nullable, ``None`` means not recorded):
  wall, stop_id, calibration_version, length_error_mm, width_error_mm,
  area_error_cm2, camera_status, coverage_evidence

Request-level optional fields:
  comparison: {tolerance_length_mm, tolerance_width_mm, tolerance_area_cm2,
               calibration_id}
  fixture: bool (must be true for a definitive trend; see history.py)
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from datetime import date

SCHEMA_VERSION = "1.0"
REPORT_SCHEMA_VERSION = "1.2"
CONTRACT_VERSION = "1.2"
ENGINE_VERSION = "assessment-p1/1.2"
RULES_VERSION = "builtin-p1/1.0"

REPORT_STATUSES = ("complete", "partial", "needs_review")
FUTURE_RISK_BRANCH_IDS = (
    "S0_CURRENT_CONTINUATION",
    "S1_LOAD_CHANGE",
    "S3_DRAINAGE_IMPAIRMENT",
    "EVIDENCE_INSUFFICIENT",
)
FUTURE_RISK_STATUSES = ("conditional_unverified",)
RULE_STATES = (
    "applicable_satisfied",
    "applicable_not_satisfied",
    "not_applicable",
    "insufficient_evidence",
)
TASK_STATES = ("queued", "running", "done", "failed")
COVERAGE_EVIDENCE_VALUES = ("confirmed", "partial", "missing", "unknown")

_ID_RE = re.compile(r"\A[A-Za-z0-9_-]{1,80}\Z")
_DAY_RE = re.compile(r"\A\d{4}-\d{2}-\d{2}\Z")
_TOKEN_RE = re.compile(r"\A[A-Za-z0-9_-]{1,32}\Z")
_PHOTO_RE = re.compile(r"\Aobs-[A-Za-z0-9_-]{1,80}/photo\.png\Z")

ROOT_KEYS = {
    "schema_version",
    "experiment_id",
    "archive_id",
    "baseline_day",
    "review_day",
    "tasks",
    "observations",
    "comparison",
    "fixture",
}
OBSERVATION_KEYS = {
    "id",
    "task",
    "day",
    "capturedSec",
    "stoppedSec",
    "frame",
    "camera",
    "category",
    "archive",
    "decision",
    "source",
    "xM",
    "yM",
    "zM",
    "confidence",
    "lengthMm",
    "widthMm",
    "areaCm2",
    "coverage",
    "missingReason",
    "photo",
    "wall",
    "stop_id",
    "calibration_version",
    "length_error_mm",
    "width_error_mm",
    "area_error_cm2",
    "camera_status",
    "coverage_evidence",
}
TASK_KEYS = {"task_id", "day", "state", "coverage_evidence", "detection_valid"}
COMPARISON_KEYS = {
    "tolerance_length_mm",
    "tolerance_width_mm",
    "tolerance_area_cm2",
    "calibration_id",
}

# Fields that must never enter the assessment pipeline. Whitelisting already
# rejects them, but an explicit check gives a clearer, fail-closed error.
FORBIDDEN_KEYS = {
    "truth",
    "ground_truth",
    "groundtruth",
    "sim_length_mm",
    "sim_width_mm",
    "sim_area_cm2",
    "onssetsec",
    "onsetsec",
    "onset_sec",
    "target",
    "targets",
    "expected",
    "expectation",
    "evaluation",
    "summary",
    "cracklab_truth",
    "hidden_parameters",
    "hiddenparams",
    "preset_target",
    "preset",
    "grading",
    "score",
    "sample_score",
    "label_truth",
    "opportunities",
    "patrol_archive",
    "evaluation_csv",
    "summary_csv",
}

WALL_VALUES = ("left", "right", "crown", "top", "front", "unknown")
CAMERA_STATUS_VALUES = ("ok", "degraded", "unknown", "unavailable", "failed", "not_ready")
DECISION_NUMBERS = {0: "review", 1: "new", 2: "matched"}
SOURCE_NUMBERS = {0: "sample", 1: "inference"}


class ContractError(ValueError):
    """Raised when an input, report or status violates the contract."""

    def __init__(self, code: str, message: str | None = None):
        self.code = code
        self.message = message or code
        super().__init__(f"{code}: {self.message}")


def _reject_constant(value: str):
    raise ContractError("invalid_json_constant", f"non-finite JSON constant {value!r} is not allowed")


def _no_duplicate_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ContractError("duplicate_json_key", f"duplicate key {key!r}")
        result[key] = value
    return result


def loads_strict(text: str):
    """Parse JSON while rejecting NaN/Infinity and duplicate object keys."""
    try:
        return json.loads(
            text,
            parse_constant=_reject_constant,
            object_pairs_hook=_no_duplicate_keys,
        )
    except ContractError:
        raise
    except json.JSONDecodeError as exc:
        raise ContractError("invalid_json", str(exc)) from exc


def load_json_file(path) -> object:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise ContractError("input_unreadable", str(exc)) from exc
    except UnicodeDecodeError as exc:
        raise ContractError("input_unreadable", f"{path}: input is not valid UTF-8 ({exc})") from exc
    return loads_strict(text)


def _scan_forbidden(value, path: str = "$") -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise ContractError("invalid_key", f"{path}: object key must be a string")
            if key.lower() in FORBIDDEN_KEYS:
                raise ContractError("forbidden_field", f"{path}.{key}")
            _scan_forbidden(item, f"{path}.{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            _scan_forbidden(item, f"{path}[{index}]")


def _check_keys(obj: dict, allowed: set[str], path: str) -> None:
    if not isinstance(obj, dict):
        raise ContractError("invalid_type", f"{path}: expected object")
    for key in obj:
        if key not in allowed:
            raise ContractError("unknown_field", f"{path}.{key}")


def _string(value, path: str, *, required: bool = False, max_len: int = 200):
    if value is None:
        if required:
            raise ContractError("missing_field", path)
        return None
    if not isinstance(value, str):
        raise ContractError("invalid_type", f"{path}: expected string or null")
    text = value.strip()
    if not text:
        if required:
            raise ContractError("missing_field", path)
        return None
    if len(text) > max_len or any(ord(ch) < 32 for ch in text):
        raise ContractError("invalid_string", f"{path}: invalid length or control character")
    return text


def _identifier(value, path: str, *, required: bool = True):
    text = _string(value, path, required=required, max_len=80)
    if text is None:
        return None
    if not _ID_RE.fullmatch(text):
        raise ContractError("invalid_identifier", f"{path}: {text!r} must match [A-Za-z0-9_-]{{1,80}}")
    return text


def _day(value, path: str) -> str:
    text = _string(value, path, required=True, max_len=10)
    if not _DAY_RE.fullmatch(text):
        raise ContractError("invalid_day", f"{path}: expected YYYY-MM-DD")
    try:
        parsed = date.fromisoformat(text)
    except ValueError as exc:
        raise ContractError("invalid_day", f"{path}: {text!r} is not a calendar date") from exc
    return parsed.isoformat()


def _number(value, path: str, *, required: bool = False, minimum=None, maximum=None):
    if value is None:
        if required:
            raise ContractError("missing_field", path)
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ContractError("invalid_type", f"{path}: expected number or null")
    if isinstance(value, float) and not math.isfinite(value):
        raise ContractError("invalid_number", f"{path}: number must be finite")
    if minimum is not None and value < minimum:
        raise ContractError("out_of_range", f"{path}: must be >= {minimum}")
    if maximum is not None and value > maximum:
        raise ContractError("out_of_range", f"{path}: must be <= {maximum}")
    return value


def _bool(value, path: str, *, required: bool = False):
    if value is None:
        if required:
            raise ContractError("missing_field", path)
        return None
    if not isinstance(value, bool):
        raise ContractError("invalid_type", f"{path}: expected boolean or null")
    return value


def _enum(value, path: str, allowed, *, required: bool = True):
    text = _string(value, path, required=required, max_len=64)
    if text is None:
        return None
    lowered = text.lower()
    if lowered not in allowed:
        raise ContractError("invalid_value", f"{path}: expected one of {sorted(allowed)}")
    return lowered


def _coverage_text(value, path: str):
    text = _string(value, path, max_len=120)
    if text is None:
        return None
    if text.lower() in {"unknown", "none", "null", "unrecorded", "n/a"}:
        return None
    return text


def normalize_observation(raw: dict, path: str = "$.observations[]") -> dict:
    _check_keys(raw, OBSERVATION_KEYS, path)

    obs_id = _identifier(raw.get("id"), f"{path}.id")
    task = _identifier(raw.get("task"), f"{path}.task")
    day = _day(raw.get("day"), f"{path}.day")
    captured = _number(raw.get("capturedSec"), f"{path}.capturedSec", required=True, minimum=0)
    stopped = _number(raw.get("stoppedSec"), f"{path}.stoppedSec", minimum=0)
    frame = _string(raw.get("frame"), f"{path}.frame", max_len=64)

    camera = _string(raw.get("camera"), f"{path}.camera", required=True, max_len=32)
    if not _TOKEN_RE.fullmatch(camera.lower()):
        raise ContractError("invalid_value", f"{path}.camera: {camera!r}")
    camera = camera.lower()

    category = _string(raw.get("category"), f"{path}.category", required=True, max_len=64)
    if any(ch.isspace() for ch in category):
        raise ContractError("invalid_value", f"{path}.category: {category!r}")
    category = category.lower()

    archive = _identifier(raw.get("archive"), f"{path}.archive", required=False)

    decision_raw = raw.get("decision")
    if isinstance(decision_raw, bool):
        raise ContractError("invalid_type", f"{path}.decision")
    if isinstance(decision_raw, int):
        if decision_raw not in DECISION_NUMBERS:
            raise ContractError("invalid_value", f"{path}.decision")
        decision = DECISION_NUMBERS[decision_raw]
    else:
        decision = _enum(decision_raw, f"{path}.decision", {"review", "new", "matched"})

    source_raw = raw.get("source")
    if isinstance(source_raw, bool):
        raise ContractError("invalid_type", f"{path}.source")
    if isinstance(source_raw, int):
        if source_raw not in SOURCE_NUMBERS:
            raise ContractError("invalid_value", f"{path}.source")
        source = SOURCE_NUMBERS[source_raw]
    else:
        source = _enum(source_raw, f"{path}.source", {"sample", "inference"})
    if source != "inference":
        raise ContractError("invalid_source", f"{path}.source: only B-side Source.Inference is accepted")

    if decision == "review":
        if archive is not None:
            raise ContractError("review_archive_not_null", f"{path}.archive must be null for review")
    elif archive is None:
        raise ContractError("missing_archive", f"{path}.archive is required for {decision}")

    x_m = _number(raw.get("xM"), f"{path}.xM")
    y_m = _number(raw.get("yM"), f"{path}.yM")
    z_m = _number(raw.get("zM"), f"{path}.zM")
    confidence = _number(raw.get("confidence"), f"{path}.confidence", minimum=0, maximum=1)
    length_mm = _number(raw.get("lengthMm"), f"{path}.lengthMm", minimum=0)
    width_mm = _number(raw.get("widthMm"), f"{path}.widthMm", minimum=0)
    area_cm2 = _number(raw.get("areaCm2"), f"{path}.areaCm2", minimum=0)
    coverage = _coverage_text(raw.get("coverage"), f"{path}.coverage")
    missing_reason = _string(raw.get("missingReason"), f"{path}.missingReason", max_len=500)

    photo = _string(raw.get("photo"), f"{path}.photo", max_len=120)
    if photo is not None and not _PHOTO_RE.fullmatch(photo):
        raise ContractError("invalid_photo_ref", f"{path}.photo: only obs-<id>/photo.png is allowed")

    wall = _enum(raw.get("wall"), f"{path}.wall", set(WALL_VALUES), required=False)
    stop_id = _identifier(raw.get("stop_id"), f"{path}.stop_id", required=False)
    calibration_version = _string(
        raw.get("calibration_version"), f"{path}.calibration_version", max_len=80
    )
    length_error = _number(raw.get("length_error_mm"), f"{path}.length_error_mm", minimum=0)
    width_error = _number(raw.get("width_error_mm"), f"{path}.width_error_mm", minimum=0)
    area_error = _number(raw.get("area_error_cm2"), f"{path}.area_error_cm2", minimum=0)
    camera_status = _enum(
        raw.get("camera_status"), f"{path}.camera_status", set(CAMERA_STATUS_VALUES), required=False
    )
    coverage_evidence = _string(
        raw.get("coverage_evidence"), f"{path}.coverage_evidence", max_len=200
    )

    return {
        "id": obs_id,
        "task": task,
        "day": day,
        "capturedSec": captured,
        "stoppedSec": stopped,
        "frame": frame,
        "camera": camera,
        "category": category,
        "archive": archive,
        "decision": decision,
        "source": "inference",
        "xM": x_m,
        "yM": y_m,
        "zM": z_m,
        "confidence": confidence,
        "lengthMm": length_mm,
        "widthMm": width_mm,
        "areaCm2": area_cm2,
        "coverage": coverage,
        "missingReason": missing_reason,
        "photo": photo,
        "wall": wall,
        "stop_id": stop_id,
        "calibration_version": calibration_version,
        "length_error_mm": length_error,
        "width_error_mm": width_error,
        "area_error_cm2": area_error,
        "camera_status": camera_status,
        "coverage_evidence": coverage_evidence,
    }


def normalize_task(raw: dict, path: str = "$.tasks[]") -> dict:
    _check_keys(raw, TASK_KEYS, path)
    return {
        "task_id": _identifier(raw.get("task_id"), f"{path}.task_id"),
        "day": _day(raw.get("day"), f"{path}.day"),
        "state": _enum(raw.get("state"), f"{path}.state", set(TASK_STATES)),
        "coverage_evidence": _enum(
            raw.get("coverage_evidence"),
            f"{path}.coverage_evidence",
            set(COVERAGE_EVIDENCE_VALUES),
            required=False,
        ),
        "detection_valid": _bool(raw.get("detection_valid"), f"{path}.detection_valid"),
    }


def normalize_comparison(raw: dict) -> dict:
    _check_keys(raw, COMPARISON_KEYS, "$.comparison")
    return {
        "tolerance_length_mm": _number(
            raw.get("tolerance_length_mm"), "$.comparison.tolerance_length_mm", minimum=0
        ),
        "tolerance_width_mm": _number(
            raw.get("tolerance_width_mm"), "$.comparison.tolerance_width_mm", minimum=0
        ),
        "tolerance_area_cm2": _number(
            raw.get("tolerance_area_cm2"), "$.comparison.tolerance_area_cm2", minimum=0
        ),
        "calibration_id": _string(
            raw.get("calibration_id"), "$.comparison.calibration_id", max_len=80
        ),
    }


def validate_request(raw: object) -> dict:
    """Validate and normalize an assessment request. Fail closed on any gap."""
    if not isinstance(raw, dict):
        raise ContractError("invalid_type", "$: expected JSON object")
    _scan_forbidden(raw)
    _check_keys(raw, ROOT_KEYS, "$")

    schema_version = _string(raw.get("schema_version"), "$.schema_version", required=True, max_len=16)
    if schema_version != SCHEMA_VERSION:
        raise ContractError(
            "unsupported_schema_version",
            f"expected {SCHEMA_VERSION!r}, got {schema_version!r}",
        )
    experiment_id = _identifier(raw.get("experiment_id"), "$.experiment_id")
    archive_id = _identifier(raw.get("archive_id"), "$.archive_id")
    baseline_day = _day(raw.get("baseline_day"), "$.baseline_day")
    review_day = _day(raw.get("review_day"), "$.review_day")
    if baseline_day >= review_day:
        raise ContractError("invalid_day_order", "review_day must be later than baseline_day")
    selected_days = {baseline_day, review_day}

    tasks_raw = raw.get("tasks")
    if not isinstance(tasks_raw, list):
        raise ContractError("invalid_type", "$.tasks: expected array")
    tasks = []
    task_ids = set()
    for index, item in enumerate(tasks_raw):
        task = normalize_task(item, f"$.tasks[{index}]")
        if task["day"] not in selected_days:
            raise ContractError(
                "day_out_of_scope",
                f"$.tasks[{index}].day: {task['day']} is not a selected day",
            )
        if task["task_id"] in task_ids:
            raise ContractError("duplicate_task_id", f"$.tasks[{index}].task_id")
        task_ids.add(task["task_id"])
        tasks.append(task)

    observations_raw = raw.get("observations")
    if not isinstance(observations_raw, list):
        raise ContractError("invalid_type", "$.observations: expected array")
    observations = []
    observation_ids = set()
    for index, item in enumerate(observations_raw):
        obs = normalize_observation(item, f"$.observations[{index}]")
        if obs["day"] not in selected_days:
            raise ContractError(
                "day_out_of_scope",
                f"$.observations[{index}].day: {obs['day']} is not a selected day",
            )
        if obs["archive"] is not None and obs["archive"] != archive_id:
            raise ContractError(
                "archive_mismatch",
                f"$.observations[{index}].archive: {obs['archive']} != {archive_id}",
            )
        if obs["id"] in observation_ids:
            raise ContractError("duplicate_observation_id", f"$.observations[{index}].id")
        observation_ids.add(obs["id"])
        observations.append(obs)

    fixture = _bool(raw.get("fixture"), "$.fixture")
    fixture = bool(fixture) if fixture is not None else False

    comparison_raw = raw.get("comparison")
    comparison = normalize_comparison(comparison_raw) if comparison_raw is not None else None

    return {
        "schema_version": SCHEMA_VERSION,
        "experiment_id": experiment_id,
        "archive_id": archive_id,
        "baseline_day": baseline_day,
        "review_day": review_day,
        "tasks": tasks,
        "observations": observations,
        "comparison": comparison,
        "fixture": fixture,
    }


def canonical_json(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def input_hash(request: dict) -> str:
    return hashlib.sha256(canonical_json(request).encode("utf-8")).hexdigest()


def _reference_meta(reference_meta: dict | None) -> dict:
    if reference_meta is None:
        return {
            "status": "not_loaded",
            "schema_version": None,
            "content_hash": None,
            "chain_ids": [],
            "seed_kind": None,
        }
    return {
        "status": reference_meta.get("status"),
        "schema_version": reference_meta.get("schema_version"),
        "content_hash": reference_meta.get("content_hash"),
        "chain_ids": list(reference_meta.get("chain_ids") or []),
        "seed_kind": reference_meta.get("seed_kind"),
    }


def versions(
    reference_meta: dict | None = None,
    knowledge_key: str | None = None,
    formal_key: str | None = None,
) -> dict:
    result = {
        "engine": ENGINE_VERSION,
        "contract": CONTRACT_VERSION,
        "rules": RULES_VERSION,
        "report_schema": REPORT_SCHEMA_VERSION,
        "reference_seed": _reference_meta(reference_meta),
    }
    if knowledge_key is not None:
        result['knowledge_references'] = knowledge_key
    if formal_key is not None:
        result['formal_clauses'] = formal_key
    return result


def assessment_id(
    request: dict,
    reference_meta: dict | None = None,
    knowledge_key: str | None = None,
    formal_key: str | None = None,
) -> str:
    """Deterministic id for one snapshot + configuration/reference/formal version."""
    payload = {
        "input_hash": input_hash(request),
        "versions": versions(reference_meta, knowledge_key, formal_key),
    }
    digest = hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()
    return "AS-" + digest[:24]


def _string_list(value, path: str, *, min_items: int = 0, max_len: int = 1200) -> list[str]:
    if not isinstance(value, list):
        raise ContractError("invalid_report", f"{path} must be an array")
    if len(value) < min_items:
        raise ContractError("invalid_report", f"{path} needs at least {min_items} item(s)")
    result = []
    for index, item in enumerate(value):
        text = _string(item, f"{path}[{index}]", required=True, max_len=max_len)
        result.append(text)
    return result


def _exact_report_keys(obj, keys: set[str], path: str) -> None:
    if not isinstance(obj, dict):
        raise ContractError("invalid_report", f"{path} must be an object")
    missing = sorted(keys - set(obj))
    if missing:
        raise ContractError("invalid_report", f"{path} missing fields: {missing}")
    extra = sorted(set(obj) - keys)
    if extra:
        raise ContractError("invalid_report", f"{path} unknown fields: {extra}")


def _validate_text_section(obj, path: str, required: set[str], *, allow_branch: bool = False) -> None:
    _exact_report_keys(obj, required, path)
    for key in ("scope", "condition", "disclaimer", "basis"):
        if key in required:
            _string(obj.get(key), f"{path}.{key}", required=True, max_len=1200)
    if "summary" in required:
        _string(obj.get("summary"), f"{path}.summary", required=True, max_len=2000)
    if "title" in required:
        _string(obj.get("title"), f"{path}.title", required=True, max_len=200)
    if "report_status" in required:
        if obj.get("report_status") not in REPORT_STATUSES:
            raise ContractError("invalid_report", f"{path}.report_status is invalid")
    if "defect_groups" in required:
        groups = _string_list(obj.get("defect_groups"), f"{path}.defect_groups", max_len=64)
        for index, group in enumerate(groups):
            if not re.fullmatch(r"\A[A-Za-z0-9_-]{1,64}\Z", group):
                raise ContractError("invalid_report", f"{path}.defect_groups[{index}] is invalid")
    if "branch_id" in required:
        if obj.get("branch_id") not in FUTURE_RISK_BRANCH_IDS:
            raise ContractError("invalid_report", f"{path}.branch_id is invalid")
    if "status" in required and allow_branch:
        if obj.get("status") not in FUTURE_RISK_STATUSES:
            raise ContractError("invalid_report", f"{path}.status is invalid")
    for key in (
        "supporting_facts",
        "unknowns",
        "trackable_conditions",
        "recheck_conditions",
        "escalation_conditions",
        "limitations",
    ):
        if key in required:
            _string_list(obj.get(key), f"{path}.{key}")
    if "branches" in required:
        branches = obj.get("branches")
        if not isinstance(branches, list) or not branches:
            raise ContractError("invalid_report", f"{path}.branches must be a non-empty array")
        branch_keys = {
            "branch_id",
            "title",
            "defect_groups",
            "status",
            "condition",
            "supporting_facts",
            "unknowns",
            "trackable_conditions",
            "recheck_conditions",
            "escalation_conditions",
            "limitations",
        }
        seen = set()
        for index, branch in enumerate(branches):
            branch_path = f"{path}.branches[{index}]"
            _validate_text_section(branch, branch_path, branch_keys, allow_branch=True)
            branch_id = branch["branch_id"]
            if branch_id in seen:
                raise ContractError("invalid_report", f"{branch_path}.branch_id is duplicated")
            seen.add(branch_id)


FORMAL_CONTEXT_STATUSES = (
    "not_configured",
    "invalid_request",
    "not_applicable",
    "registry_unavailable",
    "none_eligible",
    "available",
)
FORMAL_CONTEXT_KEYS = {
    "status",
    "context_version",
    "formal_citation_only",
    "reference_sources_promoted",
    "evaluation_reference_date",
    "scope",
    "defect_groups",
    "registry_last_updated",
    "registry_content_hash",
    "registry_error_code",
    "registry_total_clauses",
    "registry_eligible_clauses",
    "returned_clauses",
    "truncated",
    "clauses",
    "disclosure",
}
FORMAL_CLAUSE_KEYS = {
    "clause_id",
    "source_id",
    "source_version",
    "locator",
    "effective_from",
    "effective_until",
    "target_types",
    "approved_by_human",
    "rights_status",
    "storage_permitted",
    "retrieval_permitted",
    "quotation_permitted",
    "formal_citation",
    "reference_only",
    "language",
    "content_mode",
    "excerpt",
    "excerpt_sha256",
    "reference_note",
}


def _invalid_report(message: str) -> ContractError:
    return ContractError("invalid_report", message)


def _validate_formal_clause_context(context: object) -> None:
    path = "$.formal_clause_context"
    _exact_report_keys(context, FORMAL_CONTEXT_KEYS, path)
    if context["status"] not in FORMAL_CONTEXT_STATUSES:
        raise _invalid_report(f"{path}.status is invalid")
    if context["context_version"] != "formal-clause-context-v1":
        raise _invalid_report(f"{path}.context_version is invalid")
    if context["formal_citation_only"] is not True:
        raise _invalid_report(f"{path}.formal_citation_only must be true")
    if context["reference_sources_promoted"] is not False:
        raise _invalid_report(f"{path}.reference_sources_promoted must be false")
    _string(context["disclosure"], f"{path}.disclosure", required=True, max_len=500)
    for key in ("evaluation_reference_date", "registry_last_updated"):
        value = context[key]
        if value is not None:
            if not isinstance(value, str) or not _DAY_RE.fullmatch(value):
                raise _invalid_report(f"{path}.{key} must be null or YYYY-MM-DD")
            try:
                date.fromisoformat(value)
            except ValueError as exc:
                raise _invalid_report(f"{path}.{key} is not a calendar date") from exc
    scope = context["scope"]
    if scope is not None:
        if not isinstance(scope, str) or not re.fullmatch(r"\A[a-z][a-z0-9_.-]{1,63}\Z", scope):
            raise _invalid_report(f"{path}.scope is invalid")
    groups = context["defect_groups"]
    if not isinstance(groups, list) or any(
        group not in {"crack", "water"} for group in groups
    ) or groups != sorted(set(groups)):
        raise _invalid_report(f"{path}.defect_groups is invalid")
    digest = context["registry_content_hash"]
    if digest is not None and (
        not isinstance(digest, str) or not re.fullmatch(r"\A[0-9a-f]{64}\Z", digest)
    ):
        raise _invalid_report(f"{path}.registry_content_hash is invalid")
    error_code = context["registry_error_code"]
    if error_code is not None:
        _string(error_code, f"{path}.registry_error_code", required=True, max_len=80)
    for key in (
        "registry_total_clauses",
        "registry_eligible_clauses",
        "returned_clauses",
    ):
        value = context[key]
        if key == "registry_total_clauses" and value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise _invalid_report(f"{path}.{key} must be a non-negative integer")
    if not isinstance(context["truncated"], bool):
        raise _invalid_report(f"{path}.truncated must be boolean")
    clauses = context["clauses"]
    if not isinstance(clauses, list):
        raise _invalid_report(f"{path}.clauses must be an array")
    if len(clauses) > 3:
        raise _invalid_report(f"{path}.clauses exceeds bounded context")
    if context["returned_clauses"] != len(clauses):
        raise _invalid_report(f"{path}.returned_clauses does not match clauses")
    excerpt_chars = 0
    seen_ids = set()
    for index, clause in enumerate(clauses):
        clause_path = f"{path}.clauses[{index}]"
        _exact_report_keys(clause, FORMAL_CLAUSE_KEYS, clause_path)
        if not isinstance(clause["clause_id"], str) or not re.fullmatch(
            r"\ACL-[A-Za-z0-9._-]+\Z", clause["clause_id"]
        ):
            raise _invalid_report(f"{clause_path}.clause_id is invalid")
        if clause["clause_id"] in seen_ids:
            raise _invalid_report(f"{clause_path}.clause_id is duplicated")
        seen_ids.add(clause["clause_id"])
        if not isinstance(clause["source_id"], str) or not re.fullmatch(
            r"\ASRC-[A-Za-z0-9._-]+\Z", clause["source_id"]
        ):
            raise _invalid_report(f"{clause_path}.source_id is invalid")
        for key in ("source_version", "locator", "language"):
            _string(clause[key], f"{clause_path}.{key}", required=True, max_len=200)
        for key in ("effective_from", "effective_until"):
            value = clause[key]
            if value is None and key == "effective_until":
                continue
            if not isinstance(value, str) or not _DAY_RE.fullmatch(value):
                raise _invalid_report(f"{clause_path}.{key} is invalid")
            try:
                date.fromisoformat(value)
            except ValueError as exc:
                raise _invalid_report(f"{clause_path}.{key} is invalid") from exc
        targets = clause["target_types"]
        if (
            not isinstance(targets, list)
            or not targets
            or any(not isinstance(item, str) or not item.strip() for item in targets)
            or len(set(targets)) != len(targets)
        ):
            raise _invalid_report(f"{clause_path}.target_types is invalid")
        for key in ("approved_by_human", "storage_permitted", "retrieval_permitted", "quotation_permitted", "formal_citation"):
            if clause[key] is not True:
                raise _invalid_report(f"{clause_path}.{key} must be true")
        if clause["reference_only"] is not False:
            raise _invalid_report(f"{clause_path}.reference_only must be false")
        if clause["rights_status"] != "confirmed":
            raise _invalid_report(f"{clause_path}.rights_status must be confirmed")
        if clause["content_mode"] not in {"short_original_excerpt", "reference_only"}:
            raise _invalid_report(f"{clause_path}.content_mode is invalid")
        excerpt = clause["excerpt"]
        note = clause["reference_note"]
        sha = clause["excerpt_sha256"]
        if clause["content_mode"] == "short_original_excerpt":
            if not isinstance(excerpt, str) or not excerpt.strip() or len(excerpt) > 240:
                raise _invalid_report(f"{clause_path}.excerpt is invalid")
            excerpt_chars += len(excerpt)
            if not isinstance(sha, str) or not re.fullmatch(r"\A[0-9a-f]{64}\Z", sha):
                raise _invalid_report(f"{clause_path}.excerpt_sha256 is invalid")
            if hashlib.sha256(excerpt.encode("utf-8")).hexdigest() != sha:
                raise _invalid_report(f"{clause_path}.excerpt_sha256 mismatch")
            if note is not None:
                raise _invalid_report(f"{clause_path}.reference_note must be null")
        else:
            if excerpt is not None or sha is not None:
                raise _invalid_report(f"{clause_path}: excerpt fields must be null")
            _string(note, f"{clause_path}.reference_note", required=True, max_len=400)
    if excerpt_chars > 720:
        raise _invalid_report(f"{path}: excerpt context exceeds bounded limit")
    if context["status"] == "available":
        if (
            not clauses
            or context["evaluation_reference_date"] is None
            or context["scope"] is None
            or context["registry_content_hash"] is None
            or context["registry_eligible_clauses"] < len(clauses)
        ):
            raise _invalid_report(f"{path}: available context is incomplete")
    elif clauses or context["returned_clauses"] != 0:
        raise _invalid_report(f"{path}: non-available context cannot carry clauses")


def validate_report(report: object) -> dict:
    if not isinstance(report, dict):
        raise ContractError("invalid_report", "report must be an object")
    required = {
        "schema_version",
        "assessment_id",
        "experiment_id",
        "archive_id",
        "baseline_day",
        "review_day",
        "observation_ids",
        "observed_facts",
        "changes",
        "rule_results",
        "candidate_causes",
        "missing_evidence",
        "followup_actions",
        "sources",
        "versions",
        "status",
        "fixture",
        "pending_review",
        "day_findings",
        "event_counts",
        "reference_seed",
        "reference_context",
        "formal_clause_context",
        "overall_analysis",
        "future_risk",
    }
    missing = sorted(required - set(report))
    if missing:
        raise ContractError("invalid_report", f"missing report fields: {missing}")
    if report["schema_version"] != REPORT_SCHEMA_VERSION:
        raise ContractError("invalid_report", "unsupported report schema_version")
    if not isinstance(report["assessment_id"], str) or not re.fullmatch(
        r"\AAS-[0-9a-f]{24}\Z", report["assessment_id"]
    ):
        raise ContractError("invalid_report", "invalid assessment_id")
    if report["status"] not in REPORT_STATUSES:
        raise ContractError("invalid_report", f"invalid status {report['status']!r}")
    if not isinstance(report["fixture"], bool):
        raise ContractError("invalid_report", "fixture must be boolean")
    for key in (
        "observation_ids",
        "observed_facts",
        "changes",
        "rule_results",
        "candidate_causes",
        "missing_evidence",
        "followup_actions",
        "sources",
    ):
        if not isinstance(report[key], list):
            raise ContractError("invalid_report", f"{key} must be an array")
    for rule in report["rule_results"]:
        if not isinstance(rule, dict) or "rule_id" not in rule or rule.get("state") not in RULE_STATES:
            raise ContractError("invalid_report", "invalid rule_result entry")
    for cause in report["candidate_causes"]:
        if not isinstance(cause, dict) or not {"claim", "support", "counter_evidence", "to_verify"} <= set(
            cause
        ):
            raise ContractError("invalid_report", "candidate cause needs support/counter_evidence/to_verify")
    for source in report["sources"]:
        if not isinstance(source, dict) or source.get("type") not in {
            "snapshot",
            "rule",
            "rule_bundle",
            "reference_chain",
            "reference_seed",
        }:
            raise ContractError(
                "invalid_report",
                "P1 sources may only reference snapshot, rules or unverified reference seed",
            )
        if source["type"] in {"reference_chain", "reference_seed"}:
            if source.get("reference_only") is not True or source.get("non_engineering") is not True:
                raise ContractError("invalid_report", "reference sources must be reference_only/non_engineering")
            if not isinstance(source.get("source_ids"), list) or not source["source_ids"]:
                raise ContractError("invalid_report", "reference source needs traceable source_ids")
            if source.get("formal_citation") is not False:
                raise ContractError("invalid_report", "reference source cannot be a formal citation")
            if source["type"] == "reference_chain":
                if not isinstance(source.get("chain_id"), str) or not source["chain_id"].startswith("FMEA-"):
                    raise ContractError("invalid_report", "reference chain source needs chain_id")

    reference_seed = report["reference_seed"]
    if not isinstance(reference_seed, dict) or reference_seed.get("status") not in {
        "loaded",
        "unavailable",
    }:
        raise ContractError("invalid_report", "invalid reference_seed metadata")
    if not isinstance(reference_seed.get("chain_ids"), list) or not isinstance(
        reference_seed.get("source_ids"), list
    ) or not isinstance(reference_seed.get("used_chain_ids"), list):
        raise ContractError("invalid_report", "invalid reference_seed metadata")
    if reference_seed["status"] == "loaded":
        if not isinstance(reference_seed.get("schema_version"), str) or not reference_seed["schema_version"]:
            raise ContractError("invalid_report", "loaded reference_seed needs schema_version")
        if not isinstance(reference_seed.get("content_hash"), str) or not reference_seed["content_hash"]:
            raise ContractError("invalid_report", "loaded reference_seed needs content_hash")
        policy = reference_seed.get("usage_policy")
        if not isinstance(policy, dict) or policy.get("reference_only") is not True or policy.get(
            "non_engineering"
        ) is not True:
            raise ContractError("invalid_report", "reference usage policy must be reference_only/non_engineering")
        if policy.get("contains_rating_thresholds") is not False or policy.get(
            "contains_formal_clauses"
        ) is not False:
            raise ContractError("invalid_report", "reference seed cannot contain thresholds or formal clauses")

    if not isinstance(report["reference_context"], list):
        raise ContractError("invalid_report", "reference_context must be an array")
    for context in report["reference_context"]:
        if not isinstance(context, dict):
            raise ContractError("invalid_report", "invalid reference_context entry")
        if not isinstance(context.get("chain_id"), str) or not context["chain_id"].startswith("FMEA-"):
            raise ContractError("invalid_report", "reference_context needs chain_id")
        if not isinstance(context.get("source_ids"), list) or not context["source_ids"]:
            raise ContractError("invalid_report", "reference_context needs source_ids")
        if context.get("reference_only") is not True or context.get("non_engineering") is not True:
            raise ContractError("invalid_report", "reference_context must be reference_only/non_engineering")
        if (
            context.get("formal_citation") is not False
            or context.get("rating_assigned") is not False
            or context.get("confirmed_cause") is not False
        ):
            raise ContractError(
                "invalid_report",
                "reference_context cannot be a formal citation, rating or confirmed cause",
            )
        intervention = context.get("intervention_reference") or {}
        if intervention.get("not_auto_recommended") is not True or intervention.get("auto_repair") is not False:
            raise ContractError("invalid_report", "reference intervention cannot be auto-recommended repair")
        background = context.get("unverified_reference_background") or {}
        if background.get("confirmed_cause") is not False:
            raise ContractError("invalid_report", "reference background cannot be a confirmed cause")

    for gap in report["missing_evidence"]:
        if not isinstance(gap, dict):
            raise ContractError("invalid_report", "invalid missing_evidence entry")
        if gap.get("source_type") == "reference_seed":
            if (
                gap.get("reference_only") is not True
                or gap.get("non_engineering") is not True
                or gap.get("unverified_reference") is not True
                or gap.get("blocking") is not False
            ):
                raise ContractError("invalid_report", "reference evidence gap must be non-blocking/unverified")
            if not isinstance(gap.get("chain_id"), str) or not gap.get("source_ids"):
                raise ContractError("invalid_report", "reference evidence gap needs chain_id/source_ids")

    def scan_output_keys(value, path="$"):
        if isinstance(value, dict):
            for key, item in value.items():
                if isinstance(key, str) and key.lower() in {"threshold", "thresholds", "rating", "ratings"}:
                    raise ContractError("invalid_report", f"{path}.{key}: rating/threshold fields not allowed")
                scan_output_keys(item, f"{path}.{key}")
        elif isinstance(value, list):
            for index, item in enumerate(value):
                scan_output_keys(item, f"{path}[{index}]")

    _validate_formal_clause_context(report["formal_clause_context"])

    overall_keys = {
        "scope",
        "summary",
        "defect_groups",
        "report_status",
        "supporting_facts",
        "unknowns",
        "trackable_conditions",
        "recheck_conditions",
        "escalation_conditions",
        "limitations",
    }
    _validate_text_section(report["overall_analysis"], "$.overall_analysis", overall_keys)
    if report["overall_analysis"]["report_status"] != report["status"]:
        raise ContractError("invalid_report", "overall_analysis report_status does not match status")
    future_keys = {
        "scope",
        "disclaimer",
        "basis",
        "branches",
        "supporting_facts",
        "unknowns",
        "trackable_conditions",
        "recheck_conditions",
        "escalation_conditions",
        "limitations",
    }
    _validate_text_section(report["future_risk"], "$.future_risk", future_keys)

    scan_output_keys(report)

    if not isinstance(report["versions"], dict) or report["versions"].get("engine") != ENGINE_VERSION:
        raise ContractError("invalid_report", "invalid versions")
    if report["versions"].get("report_schema") != REPORT_SCHEMA_VERSION:
        raise ContractError("invalid_report", "invalid report schema version metadata")
    if not isinstance(report["versions"].get("reference_seed"), dict):
        raise ContractError("invalid_report", "versions needs reference_seed metadata")
    return report


def validate_status(status: object) -> dict:
    if not isinstance(status, dict):
        raise ContractError("invalid_status", "status must be an object")
    required = {
        "schema_version",
        "assessment_id",
        "experiment_id",
        "archive_id",
        "baseline_day",
        "review_day",
        "report_status",
        "task_states",
        "task_state_summary",
        "input_hash",
        "versions",
        "generated_at",
    }
    missing = sorted(required - set(status))
    if missing:
        raise ContractError("invalid_status", f"missing status fields: {missing}")
    if status["schema_version"] != REPORT_SCHEMA_VERSION:
        raise ContractError("invalid_status", "unsupported status schema_version")
    if status["report_status"] not in REPORT_STATUSES:
        raise ContractError("invalid_status", "invalid report_status")
    if not isinstance(status["task_states"], dict):
        raise ContractError("invalid_status", "task_states must be an object")
    for day, entries in status["task_states"].items():
        if not isinstance(entries, list):
            raise ContractError("invalid_status", f"task_states[{day}] must be an array")
        for entry in entries:
            if not isinstance(entry, dict) or entry.get("state") not in TASK_STATES:
                raise ContractError("invalid_status", "invalid task state entry")
    if not isinstance(status["task_state_summary"], dict):
        raise ContractError("invalid_status", "task_state_summary must be an object")
    if (
        not isinstance(status.get("versions"), dict)
        or status["versions"].get("engine") != ENGINE_VERSION
        or status["versions"].get("report_schema") != REPORT_SCHEMA_VERSION
    ):
        raise ContractError("invalid_status", "invalid versions")
    return status
