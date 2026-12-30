"""P2 downstream: validated reading report, hypothesis rounds, planning & video handoff.

Public API (stable for parent/A integration)::

    build_reading_report(rule_report, ai_record=None, *, tool_records=None,
                         tool_results=None, extra_evidence=None,
                         degradation_reason=None, acceptance=None) -> dict
    validate_reading_report(reading_report, *, rule_report=None) -> dict
    render_reading_report_markdown(reading_report) -> str
    build_downstream_handoff(reading_report, *, scenario_solver=None,
                             screen_recording=None, audio_duration_seconds=None,
                             acceptance=None) -> dict
    build_planning_handoff(reading_report, *, scenario_solver=None) -> dict
    build_video_readonly_handoff(reading_report, *, screen_recording=None,
                                 audio_duration_seconds=None) -> dict
    validate_video_narration(reading_report, segments) -> dict

    build_hypothesis_snapshot(assessment_id, hypotheses=None, *,
                              rule_report=None, ai_record=None, catalog=None,
                              tool_records=None, tool_results=None) -> dict
    validate_hypothesis_snapshot(snapshot) -> dict
    update_hypothesis_snapshot(previous_snapshot, next_round_report, *,
                               assessments=None, round_number=None) -> dict
    write_hypothesis_snapshot(directory, snapshot) -> dict
    load_hypothesis_snapshots(directory) -> list[dict]
    load_latest_hypothesis_snapshot(directory) -> dict
    update_and_write_hypothesis_round(directory, next_round_report, *,
                                      assessments=None) -> dict

The reading report keeps the deterministic P1 rule report untouched
(``rule_report_original`` + hash) while recording per-claim AI decisions
(采纳/修正/驳回/补充/暂缓), before/after text, evidence/counter-evidence IDs,
mandatory and optional recheck items, conditional future-risk branches (never
predictions), and a deterministic Markdown rendering of the same validated
structure.  It never invents measurements, diagnoses, ratings or probabilities.

Downstream handoffs are derived from that single validated structure:

* planning receives candidate explanations (hypotheses), missing evidence,
  scenario triggers and recheck needs; it always returns an observation-driven
  recheck plan with failure conditions / checks that would change the plan, and
  keeps optional solver output in a separate ``scenario_comparison`` block that
  is explicitly simulation-only, never measured evidence;
* video handoff is read-only: it lists validated conclusions, evidence
  locators, required qualifiers and forbidden inferences, requests data or a
  real Unity two-period screen recording when missing, and records final video
  status separately.  This module never edits, renders or records video and
  never connects a digital human;
* Unity and Markdown consume the same validated data (``consumers.parity``),
  and offline export vs Unity on-screen acceptance are recorded separately.

Hypothesis snapshots have stable hypothesis IDs across rounds; updating to a
new round appends history and writes a new immutable snapshot file, never
overwriting old snapshot files.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import tempfile
from pathlib import Path

from .contracts import ContractError, canonical_json, load_json_file, validate_report
from .p2_tools import TOOL_NAMES

READING_REPORT_SCHEMA_VERSION = "p2-reading-report-v1"
AI_REVIEW_SCHEMA_VERSION = "p2-ai-review-v1"
HYPOTHESIS_SCHEMA_VERSION = "p2-hypothesis-rounds-v1"
DOWNSTREAM_HANDOFF_SCHEMA_VERSION = "p2-downstream-handoff-v1"
PLANNING_HANDOFF_SCHEMA_VERSION = "p2-planning-handoff-v1"
VIDEO_HANDOFF_SCHEMA_VERSION = "p2-video-readonly-handoff-v1"

DECISIONS = ("采纳", "修正", "驳回", "补充", "暂缓")
HYPOTHESIS_STATUSES = ("pending", "supported", "refuted")
HYPOTHESIS_STATUS_LABELS = {
    "pending": "仍待验证",
    "supported": "得到支持",
    "refuted": "受到反驳",
}
READING_STATUSES = ("complete", "partial", "needs_review", "fallback")
PARAGRAPH_STATUSES = (
    "fact",
    "decision",
    "hypothesis",
    "conditional",
    "limitation",
    "recommendation",
    "scenario",
    "audit",
)

_ID_RE = re.compile(r"\A[A-Za-z0-9_-]{1,80}\Z")
_DAY_RE = re.compile(r"\A\d{4}-\d{2}-\d{2}\Z")
_CLAIM_ID_RE = re.compile(r"\A[A-Za-z0-9_.:/\-\u4e00-\u9fff]{1,80}\Z")
_HYP_ID_RE = re.compile(r"\A[A-Za-z0-9_\u4e00-\u9fff-]{1,80}\Z")
_EVIDENCE_ID_RE = re.compile(r"\A[A-Za-z0-9_.:/\-\u4e00-\u9fff]{1,180}\Z")

_HIDDEN_TRUTH_KEYS = {
    "truth",
    "ground_truth",
    "groundtruth",
    "sim_length_mm",
    "sim_width_mm",
    "sim_area_cm2",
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
    "expected",
}
_FORBIDDEN_OUTPUT_KEYS = {
    "probability",
    "probability_estimate",
    "expected_outcome",
    "risk_rating",
    "safety_rating",
    "safety_level",
    "prediction",
    "predicted_value",
    "diagnosis",
}

_UNCERTAINTY_MARKERS = (
    "不可比",
    "不判",
    "不能",
    "未判定",
    "仅原始",
    "原始差值",
    "未配置",
    "不声称",
    "未知",
    "不足以",
    "无法",
    "不代表",
    "不作为",
)

_ALWAYS_FORBIDDEN_PATTERNS = (
    re.compile(r"已确认\s*(?:为|是)?\s*(?:增长|扩展|扩大|发展|恶化|修复|消失|安全|成因)"),
    re.compile(r"确认\s*(?:为|是)?\s*(?:增长|扩展|扩大|发展|恶化|修复|消失|安全|成因)"),
    re.compile(r"确诊"),
    re.compile(r"已证实\s*(?:为|是)?\s*(?:成因|增长|扩展|扩大)"),
    re.compile(r"安全等级|风险等级|安全评级|缺陷等级|风险分级"),
    re.compile(r"概率|百分比"),
    re.compile(r"已修复|恢复正常|已经消失|病害消失"),
    re.compile(r"(?:将会|预计|预测|必然|一定)\s*(?:增长|扩展|扩大|发生|达到|出现)"),
    re.compile(r"可直接比较|直接可比|可以比较|可直接对比"),
)
_TREND_CLAIM_PATTERNS = (
    re.compile(r"疑似\s*(?:增长|扩展|扩大|发展|恶化|修复|消失)"),
    re.compile(r"增长|扩展|扩大|恶化|稳定|修复|消失|恢复|延伸|上升"),
)
_NEGATION_CHARS = "不未无否非勿禁缺少难"
_INVENTED_ACTION_PATTERNS = (
    re.compile(r"已执行\s*(?:复查|补拍|控制|修复)"),
    re.compile(r"已完成\s*(?:补拍|修复)"),
    re.compile(r"数字人"),
    re.compile(r"自动\s*(?:修复|控制|执行|补拍)"),
    re.compile(r"控制\s*设备"),
)

_DECISION_KEYS = {
    "claim_id",
    "claim_ids",
    "decision",
    "evidence_ids",
    "support_evidence_ids",
    "support_ids",
    "counter_evidence_ids",
    "counter_ids",
    "original_text",
    "before",
    "replacement",
    "after",
    "reason",
    "hypothesis_ids",
    "limits",
    "reopen_when",
    "claim_type",
    "if_only_one",
    "priority",
}
_HYPOTHESIS_DEF_KEYS = {
    "hypothesis_id",
    "statement",
    "text",
    "support_evidence_ids",
    "support_ids",
    "counter_evidence_ids",
    "counter_ids",
    "limits",
    "limitations",
    "verification_condition",
    "reopen_when",
    "verification",
    "check",
    "status",
}
_AI_RECORD_KEYS = {
    "schema_version",
    "assessment_id",
    "status",
    "model",
    "model_version",
    "knowledge_versions",
    "decisions",
    "hypotheses",
    "tool_calls",
    "tool_records",
    "missing_evidence",
    "degradation",
    "fallback_reason",
    "duration_ms",
    "rule_conflicts",
    "optional_rechecks",
    "notes",
}


def _fail(code: str, message: str) -> ContractError:
    return ContractError(code, message)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _doc_hash(doc: object) -> str:
    return _sha(canonical_json(doc))


def _atomic_write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp-", suffix=path.suffix or ".json")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def _scan_hidden_truth(value, path: str = "$") -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise _fail("invalid_type", f"{path}: object key must be a string")
            if key.lower() in _HIDDEN_TRUTH_KEYS:
                raise _fail("forbidden_truth_field", f"{path}.{key}")
            _scan_hidden_truth(item, f"{path}.{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            _scan_hidden_truth(item, f"{path}[{index}]")


def _scan_forbidden_output_keys(value, path: str = "$") -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            if isinstance(key, str) and key.lower() in _FORBIDDEN_OUTPUT_KEYS:
                raise _fail("forbidden_output_field", f"{path}.{key}")
            _scan_forbidden_output_keys(item, f"{path}.{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            _scan_forbidden_output_keys(item, f"{path}[{index}]")


def _identifier(value, label: str, pattern=_ID_RE) -> str:
    if not isinstance(value, str) or not pattern.fullmatch(value.strip()):
        raise _fail("invalid_identifier", f"{label}: invalid identifier {value!r}")
    return value.strip()


def _day(value, label: str) -> str:
    if not isinstance(value, str) or not _DAY_RE.fullmatch(value.strip()):
        raise _fail("invalid_day", f"{label}: expected YYYY-MM-DD")
    return value.strip()


def _text(value, label: str, *, required: bool = False, max_len: int = 2000) -> str | None:
    if value is None:
        if required:
            raise _fail("missing_field", label)
        return None
    if not isinstance(value, str):
        raise _fail("invalid_type", f"{label}: expected string")
    cleaned = value.strip()
    if not cleaned:
        if required:
            raise _fail("missing_field", label)
        return None
    if len(cleaned) > max_len or any(ord(ch) < 32 and ch not in "\n\t" for ch in cleaned):
        raise _fail("invalid_string", f"{label}: invalid length or control character")
    return cleaned


def _string_list(value, label: str, *, allowed_pattern=None, max_items: int = 200) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > max_items:
        raise _fail("invalid_type", f"{label}: expected array")
    result = []
    for index, item in enumerate(value):
        if not isinstance(item, str) or not item.strip():
            raise _fail("invalid_type", f"{label}[{index}]: expected non-empty string")
        text = item.strip()
        if allowed_pattern is not None and not allowed_pattern.fullmatch(text):
            raise _fail("invalid_identifier", f"{label}[{index}]: invalid identifier {text!r}")
        result.append(text)
    if len(set(result)) != len(result):
        raise _fail("duplicate_value", f"{label}: duplicate items")
    return result


def _num_text(value) -> str:
    if value is None:
        return "未记录"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        text = f"{value:.6f}".rstrip("0").rstrip(".")
        return "0" if text in {"", "-0"} else text
    return str(value)


_CONTRAST_BOUNDARIES = ("但是", "但", "然而", "不过", "可是", "却", "而")


def _negated(text: str, index: int) -> bool:
    """True when the current assertion is negated in the same clause.

    Clause boundaries include sentence/comma punctuation and contrast words, so
    "不可比但疑似增长" is still an unsupported growth claim (the "不可比"
    qualification does not negate the growth wording after "但").
    """
    start = max(0, index - 60)
    window = text[start:index]
    cut = None
    for pos in range(len(window) - 1, -1, -1):
        if window[pos] in "。；;！？!?\n，,":
            cut = pos
            break
    if cut is not None:
        window = window[cut + 1:]
    for boundary in _CONTRAST_BOUNDARIES:
        pos = window.rfind(boundary)
        if pos != -1:
            window = window[pos + len(boundary):]
            break
    if any(ch in window for ch in _NEGATION_CHARS):
        return True
    # A conditional clause (e.g. “若复测后差值消失”) is not a current
    # assertion.  Only markers in the same clause count; contrast boundaries
    # above still prevent “不可比但疑似增长” from passing.
    return any(marker in window for marker in ("若", "如果", "一旦", "假设", "条件", "除非", "是否"))


def _conditional_context(text: str, index: int) -> bool:
    """True when the clause is framed as a condition or after-condition rule."""
    start = max(text.rfind(ch, 0, index) for ch in "。；;！？!?\n") + 1
    ends = [pos for ch in "。；;！？!?\n" for pos in [text.find(ch, index)] if pos != -1]
    end = min(ends) if ends else len(text)
    clause = text[start:end]
    return any(
        marker in clause
        for marker in ("若", "如果", "一旦", "假设", "条件", "除非", "是否", "时")
    )


def _prose_violations(text: str, *, allow_trend: bool) -> list[str]:
    """Detect absolute certainty, predictions and unsupported trend claims."""
    violations = []

    def scan(patterns):
        for pattern in patterns:
            for match in pattern.finditer(text):
                if _negated(text, match.start()) or _conditional_context(text, match.start()):
                    continue
                violations.append(match.group(0))

    scan(_ALWAYS_FORBIDDEN_PATTERNS)
    if not allow_trend:
        scan(_TREND_CLAIM_PATTERNS)
    return sorted(set(violations))


_MEASUREMENT_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9_.])([+-]?\d+(?:\.\d+)?)\s*(mm|cm2|cm²)(?![A-Za-z0-9_])")


def _collect_evidence_numbers(value, out: set) -> None:
    if isinstance(value, dict):
        for item in value.values():
            _collect_evidence_numbers(item, out)
    elif isinstance(value, list):
        for item in value:
            _collect_evidence_numbers(item, out)
    elif isinstance(value, bool):
        return
    elif isinstance(value, (int, float)):
        out.add(round(float(value), 6))
    elif isinstance(value, str):
        for match in _MEASUREMENT_TOKEN_RE.finditer(value):
            out.add(round(float(match.group(1)), 6))


def _measurement_claims(text: str) -> list[tuple[str, str]]:
    return [(match.group(1), match.group(2)) for match in _MEASUREMENT_TOKEN_RE.finditer(text)]


def _report_has_trend(rule_report: dict) -> bool:
    return any(change.get("trend") is not None for change in rule_report.get("changes") or [])


def _accepted_acceptance(raw: dict | None) -> dict:
    default = {
        "offline_export": {"status": "not_recorded"},
        "unity_onscreen": {"status": "not_run"},
        "separate_records": True,
    }
    if raw is None:
        return default
    if not isinstance(raw, dict) or set(raw) - {"offline_export", "unity_onscreen"}:
        raise _fail("invalid_acceptance", "acceptance accepts only offline_export/unity_onscreen")
    result = copy.deepcopy(default)
    for key in ("offline_export", "unity_onscreen"):
        if key in raw:
            value = raw[key]
            if isinstance(value, str):
                value = {"status": value}
            if not isinstance(value, dict) or not isinstance(value.get("status"), str) or not value["status"].strip():
                raise _fail("invalid_acceptance", f"acceptance.{key} must have a status string")
            entry = copy.deepcopy(value)
            result[key] = entry
    return result


# ---------------------------------------------------------------------------
# Evidence catalog
# ---------------------------------------------------------------------------


def _catalog_entry(evidence_id: str, kind: str, **fields) -> dict:
    entry = {"evidence_id": evidence_id, "kind": kind}
    entry.update(fields)
    return entry


def _flatten_tool_records(tool_records=None, tool_results=None) -> list[tuple[str | None, dict]]:
    records: list[tuple[str | None, dict]] = []
    if tool_results is not None:
        envelopes = tool_results if isinstance(tool_results, list) else [tool_results]
        for envelope in envelopes:
            if not isinstance(envelope, dict) or not isinstance(envelope.get("records"), list):
                raise _fail("invalid_tool_results", "tool result must be an envelope with records[]")
            tool_name = envelope.get("tool") if isinstance(envelope.get("tool"), str) else None
            for record in envelope["records"]:
                if not isinstance(record, dict) or not isinstance(record.get("evidence_id"), str):
                    raise _fail("invalid_tool_record", "tool record missing evidence_id")
                records.append((tool_name, copy.deepcopy(record)))
    if tool_records is not None:
        if not isinstance(tool_records, list):
            raise _fail("invalid_tool_records", "tool_records must be an array")
        for record in tool_records:
            if not isinstance(record, dict) or not isinstance(record.get("evidence_id"), str):
                raise _fail("invalid_tool_record", "tool record missing evidence_id")
            records.append((record.get("_tool") if isinstance(record.get("_tool"), str) else None, copy.deepcopy(record)))
    return records


def build_evidence_catalog(
    rule_report: dict,
    *,
    tool_records=None,
    tool_results=None,
    extra_evidence=None,
) -> dict:
    """Build the evidence_id -> entry catalog used to validate citations."""
    report = validate_report(copy.deepcopy(rule_report))
    catalog: dict[str, dict] = {}

    def add(key: str, entry: dict, *, overwrite: bool = False) -> None:
        if not isinstance(key, str) or not key.strip():
            return
        if key in catalog and not overwrite:
            return
        item = copy.deepcopy(entry)
        item["evidence_id"] = key
        catalog[key] = item

    for fact in report.get("observed_facts") or []:
        obs_id = fact["id"]
        entry = _catalog_entry(
            obs_id,
            "observation",
            ref=obs_id,
            day=fact.get("day"),
            archive_id=fact.get("archive"),
            category=fact.get("category"),
            wall=fact.get("wall_inferred") or fact.get("wall"),
            photo=fact.get("photo"),
            measurements={
                "lengthMm": fact.get("lengthMm"),
                "widthMm": fact.get("widthMm"),
                "areaCm2": fact.get("areaCm2"),
            },
            units={"lengthMm": "mm", "widthMm": "mm", "areaCm2": "cm2"},
            calibration_version=fact.get("calibration_version"),
            coverage=fact.get("coverage"),
            coverage_state=fact.get("coverage_state"),
            source_ids=["baseline_report:" + report["assessment_id"]],
            reference_only=False,
            formal_citation=False,
        )
        add(obs_id, entry)
        add("E:obs:" + obs_id, entry)
    for fact in report.get("pending_review") or []:
        obs_id = fact["id"]
        entry = _catalog_entry(
            obs_id,
            "pending_review_observation",
            ref=obs_id,
            day=fact.get("day"),
            archive_id=fact.get("archive"),
            reason=fact.get("reason"),
            source_ids=["baseline_report:" + report["assessment_id"]],
            reference_only=False,
            formal_citation=False,
        )
        add(obs_id, entry)
    for change in report.get("changes") or []:
        metric = change.get("metric")
        if not metric:
            continue
        entry = _catalog_entry(
            f"change:{metric}",
            "change",
            ref=metric,
            metric=metric,
            units=change.get("units"),
            baseline_value=change.get("baseline_value"),
            review_value=change.get("review_value"),
            baseline_observation_id=change.get("baseline_observation_id"),
            review_observation_id=change.get("review_observation_id"),
            raw_delta=change.get("raw_delta"),
            comparable=change.get("comparable"),
            trend=change.get("trend"),
            status=change.get("status"),
            note=change.get("note"),
            trend_basis=copy.deepcopy(change.get("trend_basis")),
            guards=copy.deepcopy(change.get("guards")),
            trend_reasons=list(change.get("trend_reasons") or []),
            raw_delta_reasons=list(change.get("raw_delta_reasons") or []),
            baseline_calibration_version=change.get("baseline_calibration_version"),
            review_calibration_version=change.get("review_calibration_version"),
            source_ids=["baseline_report:" + report["assessment_id"]],
            reference_only=False,
            formal_citation=False,
        )
        add(f"change:{metric}", entry)
        add(metric, entry)
    for rule in report.get("rule_results") or []:
        rule_id = rule.get("rule_id")
        if not rule_id:
            continue
        entry = _catalog_entry(
            rule_id,
            "rule",
            ref=rule_id,
            day=rule.get("day"),
            state=rule.get("state"),
            title=rule.get("title"),
            message=rule.get("message"),
            source_ids=["baseline_report:" + report["assessment_id"]],
            reference_only=False,
            formal_citation=False,
        )
        add(rule_id, entry)
        add(f"rule:{rule_id}:{rule.get('day') or 'global'}", entry)
    for index, gap in enumerate(report.get("missing_evidence") or []):
        code = gap.get("code")
        if not code:
            continue
        entry = _catalog_entry(
            f"gap:{code}:{gap.get('day') or 'global'}:{gap.get('observation_id') or 'none'}:{index}",
            "gap",
            ref=code,
            code=code,
            day=gap.get("day"),
            observation_id=gap.get("observation_id"),
            message=gap.get("message"),
            blocking=gap.get("blocking"),
            reference_only=bool(gap.get("reference_only")),
            source_ids=["baseline_report:" + report["assessment_id"]],
            formal_citation=False,
        )
        add(entry["evidence_id"], entry)
        add(code, entry)
    formal = report.get("formal_clause_context") or {}
    for clause in formal.get("clauses") or []:
        clause_id = clause.get("clause_id")
        if not clause_id:
            continue
        entry = _catalog_entry(
            clause_id,
            "formal_clause",
            ref=clause_id,
            locator=clause.get("locator"),
            source_id=clause.get("source_id"),
            source_version=clause.get("source_version"),
            approval_status="approved_by_human",
            approved_by_human=clause.get("approved_by_human"),
            rights_status=clause.get("rights_status"),
            scope={"target_types": list(clause.get("target_types") or [])},
            excerpt=clause.get("excerpt"),
            effective_from=clause.get("effective_from"),
            effective_until=clause.get("effective_until"),
            formal_citation=True,
            reference_only=False,
            source_ids=[clause.get("source_id")] if clause.get("source_id") else [],
        )
        add(clause_id, entry)
        add(f"E:formal:{clause_id}", entry)
    for citation in (report.get("knowledge_references") or {}).get("citations") or []:
        cid = citation.get("id")
        if not cid:
            continue
        entry = _catalog_entry(
            cid,
            "reference_atom",
            ref=cid,
            title=citation.get("title"),
            locator=citation.get("locator"),
            source_id=citation.get("source_id"),
            url=citation.get("url"),
            approval_status="reference_only_not_approved",
            approved=False,
            scope={"applicability": "reference_background_only", "formal_citation_allowed": False},
            formal_citation=False,
            reference_only=True,
            source_ids=[citation.get("source_id")] if citation.get("source_id") else [],
        )
        add(cid, entry)
        add(f"E:ref:{cid}", entry)

    for tool_name, record in _flatten_tool_records(tool_records, tool_results):
        _scan_hidden_truth(record, "$.tool_records[]")
        eid = record["evidence_id"]
        if not _EVIDENCE_ID_RE.fullmatch(eid):
            raise _fail("invalid_evidence_id", f"tool record evidence_id {eid!r} invalid")
        kind = record.get("kind") or "tool_record"
        fields = {
            key: copy.deepcopy(value)
            for key, value in record.items()
            if key not in ("evidence_id", "kind", "ref")
        }
        if tool_name:
            fields["source_tool"] = tool_name
        entry = _catalog_entry(eid, kind, ref=eid, **fields)
        if "reference_only" not in entry:
            entry["reference_only"] = bool(
                kind in ("reference_atom", "fmea_reference_chain") or record.get("reference_only") is True
            )
        if "formal_citation" not in entry:
            entry["formal_citation"] = bool(kind == "formal_clause" and record.get("formal_citation") is True)
        if "source_ids" not in entry:
            entry["source_ids"] = []
        add(eid, entry, overwrite=True)

    if extra_evidence is not None:
        items = extra_evidence if isinstance(extra_evidence, list) else [extra_evidence]
        for index, item in enumerate(items):
            if not isinstance(item, dict) or not isinstance(item.get("evidence_id"), str):
                raise _fail("invalid_extra_evidence", f"extra_evidence[{index}] must be an object with evidence_id")
            _scan_hidden_truth(item, f"$.extra_evidence[{index}]")
            eid = item["evidence_id"]
            if not _EVIDENCE_ID_RE.fullmatch(eid):
                raise _fail("invalid_evidence_id", f"extra_evidence[{index}].evidence_id invalid")
            entry = copy.deepcopy(item)
            entry.setdefault("kind", "extra_evidence")
            entry.setdefault("ref", eid)
            entry.setdefault("reference_only", bool(entry.get("reference_only")))
            entry.setdefault("formal_citation", bool(entry.get("formal_citation")))
            entry.setdefault("source_ids", [])
            add(eid, entry, overwrite=True)
    return catalog


def _resolve_evidence(catalog: dict, evidence_id: str, label: str) -> dict:
    if not isinstance(evidence_id, str) or evidence_id not in catalog:
        raise _fail("unknown_evidence_id", f"{label}: unknown evidence_id {evidence_id!r}")
    return catalog[evidence_id]


def _resolve_evidence_list(catalog: dict, values, label: str) -> list[str]:
    ids = _string_list(values, label, allowed_pattern=_EVIDENCE_ID_RE)
    for evidence_id in ids:
        _resolve_evidence(catalog, evidence_id, label)
    return ids


# ---------------------------------------------------------------------------
# AI review record validation
# ---------------------------------------------------------------------------


def _normalize_check(raw: object, label: str) -> dict | None:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise _fail("invalid_hypothesis_check", f"{label}: expected object")
    allowed = {"kind", "metric", "expect", "require_comparable"}
    if set(raw) - allowed:
        raise _fail("invalid_hypothesis_check", f"{label}: unknown keys {sorted(set(raw) - allowed)}")
    if raw.get("kind") != "metric_change":
        raise _fail("invalid_hypothesis_check", f"{label}.kind: only metric_change is supported")
    metric = raw.get("metric")
    if metric not in ("length", "width", "area"):
        raise _fail("invalid_hypothesis_check", f"{label}.metric: expected length/width/area")
    expect = raw.get("expect")
    if expect not in ("increase", "decrease", "stable"):
        raise _fail("invalid_hypothesis_check", f"{label}.expect: expected increase/decrease/stable")
    require_comparable = raw.get("require_comparable", True)
    if not isinstance(require_comparable, bool):
        raise _fail("invalid_hypothesis_check", f"{label}.require_comparable: expected boolean")
    return {
        "kind": "metric_change",
        "metric": metric,
        "expect": expect,
        "require_comparable": require_comparable,
    }


def _normalize_hypothesis_definition(raw: object, catalog: dict, label: str) -> dict:
    if not isinstance(raw, dict):
        raise _fail("invalid_hypothesis", f"{label}: expected object")
    _scan_hidden_truth(raw, label)
    unknown = set(raw) - _HYPOTHESIS_DEF_KEYS
    if unknown:
        raise _fail("invalid_hypothesis", f"{label}: unknown keys {sorted(unknown)}")
    hypothesis_id = _identifier(raw.get("hypothesis_id"), f"{label}.hypothesis_id", _HYP_ID_RE)
    statement = _text(raw.get("statement", raw.get("text")), f"{label}.statement", required=True, max_len=600)
    condition = _text(
        raw.get("verification_condition", raw.get("reopen_when", raw.get("verification"))),
        f"{label}.verification_condition",
        required=True,
        max_len=600,
    )
    support = raw.get("support_evidence_ids", raw.get("support_ids", []))
    counter = raw.get("counter_evidence_ids", raw.get("counter_ids", []))
    support_ids = _resolve_evidence_list(catalog, support, f"{label}.support_evidence_ids")
    counter_ids = _resolve_evidence_list(catalog, counter, f"{label}.counter_evidence_ids")
    if set(support_ids) & set(counter_ids):
        raise _fail("contradictory_hypothesis_evidence", f"{label}: support and counter overlap")
    limits_raw = raw.get("limits", raw.get("limitations", []))
    limits = _string_list(limits_raw, f"{label}.limits", max_items=20)
    status = raw.get("status", "pending")
    if status not in HYPOTHESIS_STATUSES:
        raise _fail("invalid_hypothesis_status", f"{label}.status: invalid")
    check = _normalize_check(raw.get("check"), f"{label}.check")
    return {
        "hypothesis_id": hypothesis_id,
        "statement": statement,
        "support_evidence_ids": support_ids,
        "counter_evidence_ids": counter_ids,
        "limits": limits,
        "verification_condition": condition,
        "check": check,
        "status": status,
    }


def _normalize_decision(raw: object, catalog: dict, hypothesis_ids: set[str], label: str) -> dict:
    if not isinstance(raw, dict):
        raise _fail("invalid_decision", f"{label}: expected object")
    _scan_hidden_truth(raw, label)
    unknown = set(raw) - _DECISION_KEYS
    if unknown:
        raise _fail("invalid_decision", f"{label}: unknown keys {sorted(unknown)}")
    claim_id = raw.get("claim_id")
    claim_ids_raw = raw.get("claim_ids")
    if claim_id is not None:
        claim_id = _identifier(claim_id, f"{label}.claim_id", _CLAIM_ID_RE)
    if claim_ids_raw is not None:
        if not isinstance(claim_ids_raw, list) or not claim_ids_raw:
            raise _fail("invalid_decision", f"{label}.claim_ids: expected non-empty array")
        claim_ids = [_identifier(item, f"{label}.claim_ids[]", _CLAIM_ID_RE) for item in claim_ids_raw]
        if claim_id is not None and claim_ids[0] != claim_id:
            raise _fail("invalid_decision", f"{label}: claim_id and claim_ids disagree")
        if claim_id is None:
            claim_id = claim_ids[0]
    elif claim_id is not None:
        claim_ids = [claim_id]
    else:
        raise _fail("invalid_decision", f"{label}: missing claim_id")
    if len(set(claim_ids)) != len(claim_ids):
        raise _fail("invalid_decision", f"{label}: duplicate claim_ids")
    decision = raw.get("decision")
    if decision not in DECISIONS:
        raise _fail("invalid_decision", f"{label}.decision: expected one of {DECISIONS}")
    original_text = _text(raw.get("original_text", raw.get("before")), f"{label}.original_text", required=True, max_len=1200)
    replacement = _text(raw.get("replacement", raw.get("after")), f"{label}.replacement", max_len=1200)
    reason = _text(raw.get("reason"), f"{label}.reason", required=True, max_len=1200)
    limits = _string_list(raw.get("limits", []), f"{label}.limits", max_items=20)
    reopen_when = _text(raw.get("reopen_when"), f"{label}.reopen_when", max_len=600)
    support_raw = raw.get("evidence_ids", raw.get("support_evidence_ids", raw.get("support_ids", [])))
    counter_raw = raw.get("counter_evidence_ids", raw.get("counter_ids", []))
    support_ids = _resolve_evidence_list(catalog, support_raw, f"{label}.evidence_ids")
    counter_ids = _resolve_evidence_list(catalog, counter_raw, f"{label}.counter_evidence_ids")
    if set(support_ids) & set(counter_ids):
        raise _fail("contradictory_evidence", f"{label}: support and counter evidence overlap")
    hypothesis_refs = _string_list(raw.get("hypothesis_ids", []), f"{label}.hypothesis_ids", max_items=20)
    for hid in hypothesis_refs:
        if not _HYP_ID_RE.fullmatch(hid) or hid not in hypothesis_ids:
            raise _fail("unknown_hypothesis_id", f"{label}.hypothesis_ids: unknown hypothesis {hid!r}")
    claim_type = _text(raw.get("claim_type"), f"{label}.claim_type", max_len=80)
    if_only_one = _text(raw.get("if_only_one"), f"{label}.if_only_one", max_len=600)
    priority = raw.get("priority")
    if priority is not None and priority not in ("high", "normal", "low"):
        raise _fail("invalid_decision", f"{label}.priority: invalid")
    if decision == "采纳":
        if replacement is not None:
            raise _fail("invalid_decision", f"{label}: 采纳 must not carry replacement")
        if not support_ids:
            raise _fail("invalid_decision", f"{label}: 采纳 requires supporting evidence_ids")
        effective_text = original_text
    elif decision == "修正":
        if replacement is None:
            raise _fail("invalid_decision", f"{label}: 修正 requires replacement")
        if replacement == original_text:
            raise _fail("invalid_decision", f"{label}: 修正 replacement equals original_text")
        if not support_ids:
            raise _fail("invalid_decision", f"{label}: 修正 requires supporting evidence_ids")
        if not limits:
            raise _fail("missing_limits", f"{label}: 修正 requires limits")
        effective_text = replacement
    elif decision == "驳回":
        if replacement is not None:
            raise _fail("invalid_decision", f"{label}: 驳回 must not carry replacement")
        effective_text = f"已驳回主张「{original_text}」：{reason}（保留原文供审查，不作为正式结论）"
    elif decision == "补充":
        if replacement is None:
            raise _fail("invalid_decision", f"{label}: 补充 requires replacement")
        if not support_ids:
            raise _fail("invalid_decision", f"{label}: 补充 requires supporting evidence_ids")
        effective_text = replacement
    else:  # 暂缓
        if not reopen_when:
            raise _fail("invalid_decision", f"{label}: 暂缓 requires reopen_when")
        if not limits:
            raise _fail("missing_limits", f"{label}: 暂缓 requires limits")
        effective_text = replacement or reason
        if reopen_when not in effective_text:
            effective_text = f"{effective_text}（重新判断条件：{reopen_when}）"
    return {
        "decision_id": "D-" + claim_ids[0],
        "claim_id": claim_id,
        "claim_ids": claim_ids,
        "decision": decision,
        "original_text": original_text,
        "replacement": replacement,
        "effective_text": effective_text,
        "reason": reason,
        "limits": limits,
        "reopen_when": reopen_when,
        "evidence_ids": support_ids,
        "counter_evidence_ids": counter_ids,
        "hypothesis_ids": hypothesis_refs,
        "claim_type": claim_type,
        "if_only_one": if_only_one,
        "priority": priority,
        "effective": decision != "驳回",
    }


def _normalize_ai_record(ai_record: object, rule_report: dict, catalog: dict) -> dict:
    if not isinstance(ai_record, dict):
        raise _fail("invalid_ai_record", "ai_record must be a JSON object")
    _scan_hidden_truth(ai_record, "$.ai_record")
    unknown = set(ai_record) - _AI_RECORD_KEYS
    if unknown:
        raise _fail("invalid_ai_record", f"unknown keys {sorted(unknown)}")
    schema_version = ai_record.get("schema_version")
    if schema_version is not None and schema_version != AI_REVIEW_SCHEMA_VERSION:
        raise _fail("invalid_ai_record", f"schema_version must be {AI_REVIEW_SCHEMA_VERSION!r}")
    assessment_id = ai_record.get("assessment_id")
    if assessment_id is not None and assessment_id != rule_report["assessment_id"]:
        raise _fail("assessment_mismatch", "ai_record assessment_id does not match baseline report")
    raw_status = ai_record.get("status", "available")
    status_aliases = {
        "available": "available",
        "ok": "available",
        "success": "available",
        "degraded": "degraded",
        "partial": "degraded",
        "fallback": "fallback",
        "offline": "offline",
        "disabled": "offline",
    }
    if raw_status not in status_aliases:
        raise _fail("invalid_ai_record", f"invalid ai_record status {raw_status!r}")
    ai_status = status_aliases[raw_status]

    if ai_status in ("fallback", "offline"):
        fallback_reason = ai_record.get("fallback_reason") if isinstance(ai_record.get("fallback_reason"), str) else None
        reasons = []
        degradation_raw = ai_record.get("degradation")
        if isinstance(degradation_raw, dict) and isinstance(degradation_raw.get("reasons"), list):
            reasons = [item.strip() for item in degradation_raw["reasons"] if isinstance(item, str) and item.strip()]
        if fallback_reason and fallback_reason.strip() and fallback_reason.strip() not in reasons:
            reasons.append(fallback_reason.strip())
        if not reasons:
            reasons.append(f"ai_{ai_status}")
        model_raw = ai_record.get("model", ai_record.get("model_version"))
        fallback_model = {"name": None, "version": None}
        if isinstance(model_raw, str) and model_raw.strip():
            fallback_model = {"name": model_raw.strip(), "version": model_raw.strip()}
        elif isinstance(model_raw, dict):
            name = model_raw.get("name", model_raw.get("model"))
            version = model_raw.get("version")
            if isinstance(name, str) and name.strip():
                fallback_model = {
                    "name": name.strip(),
                    "version": version.strip() if isinstance(version, str) and version.strip() else name.strip(),
                }
        return {
            "schema_version": AI_REVIEW_SCHEMA_VERSION,
            "assessment_id": rule_report["assessment_id"],
            "status": ai_status,
            "model": fallback_model,
            "knowledge_versions": copy.deepcopy(ai_record.get("knowledge_versions")) if isinstance(ai_record.get("knowledge_versions"), dict) else {},
            "duration_ms": ai_record.get("duration_ms") if isinstance(ai_record.get("duration_ms"), (int, float)) and not isinstance(ai_record.get("duration_ms"), bool) else None,
            "decisions": [],
            "hypotheses": [],
            "optional_rechecks": [],
            "tool_calls": [],
            "tool_records": ai_record.get("tool_records", []),
            "missing_evidence": copy.deepcopy(ai_record.get("missing_evidence")) if isinstance(ai_record.get("missing_evidence"), list) else [],
            "degradation": {"status": "full_fallback_rule_v1", "reasons": list(dict.fromkeys(reasons))},
            "fallback_reason": fallback_reason.strip() if isinstance(fallback_reason, str) and fallback_reason.strip() else reasons[0],
            "rule_conflicts": [],
            "notes": copy.deepcopy(ai_record.get("notes")),
        }

    model_raw = ai_record.get("model", ai_record.get("model_version"))
    if isinstance(model_raw, str) and model_raw.strip():
        model = {"name": model_raw.strip(), "version": _text(ai_record.get("model_version"), "$.ai_record.model_version", max_len=120)}
        if model["version"] is None:
            model["version"] = model["name"]
    elif isinstance(model_raw, dict):
        _scan_hidden_truth(model_raw, "$.ai_record.model")
        name = _text(model_raw.get("name", model_raw.get("model")), "$.ai_record.model.name", max_len=120)
        version = _text(model_raw.get("version"), "$.ai_record.model.version", max_len=120)
        if not name:
            raise _fail("invalid_ai_record", "model.name is required")
        model = {"name": name, "version": version or name}
    elif model_raw is None:
        model = {"name": None, "version": None}
    else:
        raise _fail("invalid_ai_record", "model must be string, object or null")
    knowledge_versions = ai_record.get("knowledge_versions", {})
    if not isinstance(knowledge_versions, dict):
        raise _fail("invalid_ai_record", "knowledge_versions must be an object")
    _scan_hidden_truth(knowledge_versions, "$.ai_record.knowledge_versions")
    duration_ms = ai_record.get("duration_ms")
    if duration_ms is not None:
        if isinstance(duration_ms, bool) or not isinstance(duration_ms, (int, float)) or duration_ms < 0:
            raise _fail("invalid_ai_record", "duration_ms must be a non-negative number")

    hypotheses_raw = ai_record.get("hypotheses", [])
    if not isinstance(hypotheses_raw, list):
        raise _fail("invalid_ai_record", "hypotheses must be an array")
    hypotheses = []
    seen_hyp = set()
    for index, item in enumerate(hypotheses_raw):
        hyp = _normalize_hypothesis_definition(item, catalog, f"$.ai_record.hypotheses[{index}]")
        if hyp["hypothesis_id"] in seen_hyp:
            raise _fail("duplicate_hypothesis_id", f"duplicate hypothesis_id {hyp['hypothesis_id']!r}")
        seen_hyp.add(hyp["hypothesis_id"])
        hypotheses.append(hyp)
    hypothesis_ids = {hyp["hypothesis_id"] for hyp in hypotheses}

    decisions_raw = ai_record.get("decisions", [])
    if not isinstance(decisions_raw, list):
        raise _fail("invalid_ai_record", "decisions must be an array")
    decisions = []
    seen_claims = set()
    for index, item in enumerate(decisions_raw):
        decision = _normalize_decision(item, catalog, hypothesis_ids, f"$.ai_record.decisions[{index}]")
        for claim_id in decision["claim_ids"]:
            if claim_id in seen_claims:
                raise _fail("duplicate_decision", f"claim_id {claim_id!r} is covered by more than one decision")
            seen_claims.add(claim_id)
        decisions.append(decision)

    optional_rechecks = []
    optional_raw = ai_record.get("optional_rechecks", [])
    if not isinstance(optional_raw, list):
        raise _fail("invalid_ai_record", "optional_rechecks must be an array")
    seen_optional = set()
    for index, item in enumerate(optional_raw):
        label = f"$.ai_record.optional_rechecks[{index}]"
        if not isinstance(item, dict):
            raise _fail("invalid_optional_recheck", f"{label}: expected object")
        allowed = {"action", "text", "hypothesis_ids", "evidence_ids", "reopen_when", "if_only_one", "priority"}
        unknown_optional = set(item) - allowed
        if unknown_optional:
            raise _fail("invalid_optional_recheck", f"{label}: unknown keys {sorted(unknown_optional)}")
        text = _text(item.get("action", item.get("text")), f"{label}.text", required=True, max_len=600)
        hyp_ids = _string_list(item.get("hypothesis_ids", []), f"{label}.hypothesis_ids", max_items=20)
        for hid in hyp_ids:
            if hid not in hypothesis_ids:
                raise _fail("unknown_hypothesis_id", f"{label}: unknown hypothesis {hid!r}")
        ev_ids = _resolve_evidence_list(catalog, item.get("evidence_ids", []), f"{label}.evidence_ids")
        reopen = _text(item.get("reopen_when"), f"{label}.reopen_when", max_len=600)
        if_only = _text(item.get("if_only_one"), f"{label}.if_only_one", max_len=600)
        priority = item.get("priority", "normal")
        if priority not in ("high", "normal", "low"):
            raise _fail("invalid_optional_recheck", f"{label}.priority invalid")
        key = text
        if key in seen_optional:
            continue
        seen_optional.add(key)
        optional_rechecks.append(
            {
                "action": text,
                "hypothesis_ids": hyp_ids,
                "evidence_ids": ev_ids,
                "reopen_when": reopen,
                "if_only_one": if_only,
                "priority": priority,
            }
        )

    tool_calls = ai_record.get("tool_calls", [])
    if not isinstance(tool_calls, list):
        raise _fail("invalid_ai_record", "tool_calls must be an array")
    normalized_tool_calls = []
    for index, item in enumerate(tool_calls):
        label = f"$.ai_record.tool_calls[{index}]"
        if not isinstance(item, dict):
            raise _fail("invalid_ai_record", f"{label}: expected object")
        _scan_hidden_truth(item, label)
        tool_name = item.get("tool")
        if tool_name is not None and tool_name not in TOOL_NAMES:
            raise _fail("invalid_ai_record", f"{label}.tool: unknown tool {tool_name!r}")
        summary = {}
        for key in ("tool", "status", "record_count", "evidence_ids", "missing", "error"):
            if key in item:
                summary[key] = copy.deepcopy(item[key])
        if "tool" in summary and not isinstance(summary["tool"], str):
            raise _fail("invalid_ai_record", f"{label}.tool must be string")
        if "status" in summary and not isinstance(summary["status"], str):
            raise _fail("invalid_ai_record", f"{label}.status must be string")
        if "evidence_ids" in summary:
            _string_list(summary["evidence_ids"], f"{label}.evidence_ids", allowed_pattern=_EVIDENCE_ID_RE)
        normalized_tool_calls.append(summary)

    missing_evidence = ai_record.get("missing_evidence", [])
    if not isinstance(missing_evidence, list):
        raise _fail("invalid_ai_record", "missing_evidence must be an array")
    for index, item in enumerate(missing_evidence):
        if isinstance(item, str):
            _text(item, f"$.ai_record.missing_evidence[{index}]", required=True, max_len=600)
        elif isinstance(item, dict):
            _scan_hidden_truth(item, f"$.ai_record.missing_evidence[{index}]")
        else:
            raise _fail("invalid_ai_record", "missing_evidence items must be string or object")

    rule_conflicts = ai_record.get("rule_conflicts", [])
    if not isinstance(rule_conflicts, list):
        raise _fail("invalid_ai_record", "rule_conflicts must be an array")
    rule_ids = {rule.get("rule_id") for rule in rule_report.get("rule_results") or []}
    normalized_conflicts = []
    for index, item in enumerate(rule_conflicts):
        label = f"$.ai_record.rule_conflicts[{index}]"
        if not isinstance(item, dict):
            raise _fail("invalid_rule_conflict", f"{label}: expected object")
        allowed = {"rule_id", "reason", "message", "evidence_ids", "human_review_required"}
        if set(item) - allowed:
            raise _fail("invalid_rule_conflict", f"{label}: unknown keys {sorted(set(item) - allowed)}")
        rule_id = item.get("rule_id")
        if rule_id not in rule_ids:
            raise _fail("unknown_rule_id", f"{label}.rule_id: unknown rule {rule_id!r}")
        reason = _text(item.get("reason", item.get("message")), f"{label}.reason", required=True, max_len=600)
        ev_ids = _resolve_evidence_list(catalog, item.get("evidence_ids", []), f"{label}.evidence_ids")
        normalized_conflicts.append(
            {
                "rule_id": rule_id,
                "reason": reason,
                "evidence_ids": ev_ids,
                "human_review_required": True,
                "rule_result_overridden": False,
            }
        )

    degradation_raw = ai_record.get("degradation")
    fallback_reason = _text(ai_record.get("fallback_reason"), "$.ai_record.fallback_reason", max_len=600)
    if degradation_raw is None:
        degradation = {"status": "none", "reasons": []}
    elif isinstance(degradation_raw, str):
        degradation = {"status": degradation_raw, "reasons": []}
    elif isinstance(degradation_raw, dict):
        _scan_hidden_truth(degradation_raw, "$.ai_record.degradation")
        allowed = {"status", "reasons"}
        if set(degradation_raw) - allowed:
            raise _fail("invalid_ai_record", "degradation unknown keys")
        status = degradation_raw.get("status")
        if not isinstance(status, str) or not status.strip():
            raise _fail("invalid_ai_record", "degradation.status required")
        reasons = _string_list(degradation_raw.get("reasons", []), "$.ai_record.degradation.reasons", max_items=20)
        degradation = {"status": status.strip(), "reasons": reasons}
    else:
        raise _fail("invalid_ai_record", "degradation must be object, string or null")
    if fallback_reason and fallback_reason not in degradation["reasons"]:
        degradation["reasons"].append(fallback_reason)
    if ai_status in ("fallback", "offline"):
        degradation["status"] = "full_fallback_rule_v1"
        if not degradation["reasons"]:
            degradation["reasons"].append(fallback_reason or f"ai_{ai_status}")
    elif ai_status == "degraded" and degradation["status"] == "none":
        degradation["status"] = "partial"
    elif ai_status == "available" and degradation["status"] != "none":
        # A record claiming available but carrying degradation is not a clean success.
        degradation["status"] = degradation["status"] if degradation["status"] != "none" else "partial"

    return {
        "schema_version": AI_REVIEW_SCHEMA_VERSION,
        "assessment_id": rule_report["assessment_id"],
        "status": ai_status,
        "model": model,
        "knowledge_versions": copy.deepcopy(knowledge_versions),
        "duration_ms": duration_ms,
        "decisions": decisions,
        "hypotheses": hypotheses,
        "optional_rechecks": optional_rechecks,
        "tool_calls": normalized_tool_calls,
        "tool_records": ai_record.get("tool_records", []),
        "missing_evidence": copy.deepcopy(missing_evidence),
        "degradation": degradation,
        "fallback_reason": fallback_reason,
        "rule_conflicts": normalized_conflicts,
        "notes": copy.deepcopy(ai_record.get("notes")),
    }


# ---------------------------------------------------------------------------
# Reading report building
# ---------------------------------------------------------------------------


def _branch_evidence_ids(branch: dict, report: dict, catalog: dict) -> list[str]:
    groups = set(branch.get("defect_groups") or [])
    ids = []
    for fact in report.get("observed_facts") or []:
        if groups and fact.get("category_group") not in groups:
            continue
        if fact["id"] in catalog:
            ids.append(fact["id"])
    if branch.get("branch_id") == "EVIDENCE_INSUFFICIENT":
        for gap in report.get("missing_evidence") or []:
            if gap.get("code") in catalog:
                ids.append(gap["code"])
    elif any(gap.get("blocking") for gap in report.get("missing_evidence") or []):
        for gap in report.get("missing_evidence") or []:
            if gap.get("blocking") and gap.get("code") in catalog:
                ids.append(gap["code"])
    return list(dict.fromkeys(ids))


def _build_changes_paragraphs(report: dict, catalog: dict) -> list[dict]:
    paragraphs = []
    for change in report.get("changes") or []:
        metric = change.get("metric")
        if not metric:
            continue
        baseline = change.get("baseline_value")
        review = change.get("review_value")
        raw_delta = change.get("raw_delta")
        unit = change.get("units") or ""
        note = change.get("note") or ""
        reasons = sorted(
            set((change.get("trend_reasons") or []) + (change.get("raw_delta_reasons") or []))
        )
        incomparable_reasons = {
            "calibration_mismatch",
            "calibration_unknown",
            "coverage_partial",
            "coverage_unknown",
            "coverage_mismatch",
            "camera_mismatch",
            "camera_status_invalid",
            "association_not_confirmed",
            "position_conflict",
            "wall_mismatch",
        }
        incomparable = bool(set(reasons) & incomparable_reasons)
        reason_suffix = f"；原因：{'、'.join(reasons)}" if reasons else ""
        if baseline is None and review is None and raw_delta is None:
            text = (
                f"{metric} 测量不足：基准值 {_num_text(baseline)}，复查值 {_num_text(review)}；"
                "不能计算差值或判断变化（不可比，不判趋势）。"
            )
        elif raw_delta is not None:
            text = (
                f"{metric} 变化判读：基准值 {_num_text(baseline)} {unit}，复查值 {_num_text(review)} {unit}，"
                f"原始差值 {raw_delta:+g} {unit}；可比={_num_text(change.get('comparable'))}，"
                f"趋势={change.get('trend') or '未判定'}{reason_suffix}。"
                + ("两期不可直接比较（不可比），不判增长或稳定。" if incomparable else "")
                + f"{note}"
            )
        else:
            text = (
                f"{metric} 变化判读：基准值 {_num_text(baseline)} {unit}，复查值 {_num_text(review)} {unit}，"
                f"未计算原始差值（不可比，不判趋势）。{note}"
            )
        evidence_ids = []
        if f"change:{metric}" in catalog:
            evidence_ids.append(f"change:{metric}")
        for key in ("baseline_observation_id", "review_observation_id"):
            obs_id = change.get(key)
            if obs_id and obs_id in catalog and obs_id not in evidence_ids:
                evidence_ids.append(obs_id)
        limits = [note] if note else []
        if incomparable:
            limits.append("两期不可直接比较（不可比）。")
        if change.get("trend") is None:
            limits.append("原始差值不是增长、稳定或修复结论。")
        paragraphs.append(
            {
                "paragraph_id": f"P-FACTS-{metric}",
                "section": "specific_findings",
                "text": text,
                "decision_ids": [],
                "claim_ids": [],
                "evidence_ids": evidence_ids,
                "counter_evidence_ids": [],
                "hypothesis_ids": [],
                "limits": list(dict.fromkeys(limits)),
                "epistemic_status": "fact",
                "effective": True,
                "before_text": None,
                "reopen_when": None,
                "decision": None,
            }
        )
    return paragraphs


def _decision_paragraph(decision: dict) -> dict:
    if decision["decision"] == "驳回":
        status = "audit"
    elif decision["decision"] == "暂缓":
        status = "conditional"
    elif decision["decision"] == "补充":
        status = "hypothesis" if decision["hypothesis_ids"] else "recommendation"
    else:  # 采纳 / 修正 remain traced decisions with explicit hypothesis links
        status = "decision"
    return {
        "paragraph_id": "P-" + decision["claim_ids"][0],
        "section": "specific_findings",
        "text": decision["effective_text"],
        "decision_ids": [decision["decision_id"]],
        "claim_ids": list(decision["claim_ids"]),
        "evidence_ids": list(decision["evidence_ids"]),
        "counter_evidence_ids": list(decision["counter_evidence_ids"]),
        "hypothesis_ids": list(decision["hypothesis_ids"]),
        "limits": list(decision["limits"]),
        "epistemic_status": status,
        "effective": decision["effective"],
        "before_text": decision["original_text"] if decision["decision"] in ("修正", "驳回") else None,
        "reopen_when": decision["reopen_when"],
        "decision": decision["decision"],
    }


def _build_recheck_plan(report: dict, decisions: list[dict], hypotheses: list[dict], optional_rechecks: list[dict]) -> list[dict]:
    items = []
    seen_text = set()
    gap_codes = list(dict.fromkeys(gap.get("code") for gap in report.get("missing_evidence") or [] if gap.get("code")))
    for index, action in enumerate(report.get("followup_actions") or [], 1):
        text = _text(action, f"followup_actions[{index - 1}]", required=True, max_len=600)
        items.append(
            {
                "item_id": f"RC-M-{index}",
                "text": text,
                "mandatory": True,
                "source": "baseline_rule_followup",
                "decision_ids": [],
                "hypothesis_ids": [],
                "evidence_ids": [],
                "reopen_when": None,
                "if_only_one": None,
                "priority": "high",
                "related_gap_codes": list(gap_codes),
            }
        )
        seen_text.add(text)
    counter = 0

    def add_optional(text, *, source, decision_ids=None, hypothesis_ids=None, evidence_ids=None, reopen_when=None, if_only_one=None, priority="normal", related_gap_codes=None):
        nonlocal counter
        text = _text(text, "optional_recheck", required=True, max_len=600)
        if text in seen_text:
            # Merge decision/hypothesis linkage on an existing optional item if present
            existing = next(item for item in items if item["text"] == text)
            for key, value in (("decision_ids", decision_ids), ("hypothesis_ids", hypothesis_ids), ("evidence_ids", evidence_ids)):
                if value:
                    existing[key] = list(dict.fromkeys(list(existing[key]) + list(value)))
            if reopen_when and not existing["reopen_when"]:
                existing["reopen_when"] = reopen_when
            if if_only_one and not existing["if_only_one"]:
                existing["if_only_one"] = if_only_one
            return
        counter += 1
        seen_text.add(text)
        items.append(
            {
                "item_id": f"RC-O-{counter}",
                "text": text,
                "mandatory": False,
                "source": source,
                "decision_ids": list(decision_ids or []),
                "hypothesis_ids": list(hypothesis_ids or []),
                "evidence_ids": list(evidence_ids or []),
                "reopen_when": reopen_when,
                "if_only_one": if_only_one,
                "priority": priority,
                "related_gap_codes": list(related_gap_codes if related_gap_codes is not None else gap_codes),
            }
        )

    for item in optional_rechecks:
        add_optional(
            item["action"],
            source="ai_optional_recheck",
            hypothesis_ids=item["hypothesis_ids"],
            evidence_ids=item["evidence_ids"],
            reopen_when=item["reopen_when"],
            if_only_one=item["if_only_one"],
            priority=item["priority"],
        )
    for decision in decisions:
        if decision["decision"] == "暂缓" and decision["reopen_when"]:
            add_optional(
                decision["reopen_when"] if not decision["replacement"] else f"{decision['replacement']}；验证条件：{decision['reopen_when']}",
                source="decision_reopen_when",
                decision_ids=[decision["decision_id"]],
                hypothesis_ids=decision["hypothesis_ids"],
                evidence_ids=decision["evidence_ids"],
                reopen_when=decision["reopen_when"],
                if_only_one=decision.get("if_only_one") or decision["reopen_when"],
                priority=decision.get("priority") or "normal",
            )
        elif decision["decision"] == "补充" and (decision["hypothesis_ids"] or decision.get("claim_type") in ("recheck", "recommendation", "check")):
            add_optional(
                decision["replacement"],
                source="decision_supplement",
                decision_ids=[decision["decision_id"]],
                hypothesis_ids=decision["hypothesis_ids"],
                evidence_ids=decision["evidence_ids"],
                reopen_when=decision["reopen_when"],
                if_only_one=decision.get("if_only_one"),
                priority=decision.get("priority") or "normal",
            )
    for hyp in hypotheses:
        add_optional(
            hyp["verification_condition"],
            source="hypothesis_verification",
            hypothesis_ids=[hyp["hypothesis_id"]],
            evidence_ids=hyp["support_evidence_ids"],
            reopen_when=hyp["verification_condition"],
            if_only_one=hyp["verification_condition"],
            priority="normal",
        )
    return items


def _build_conditional_branches(report: dict, catalog: dict) -> list[dict]:
    branches = []
    future = report.get("future_risk") or {}
    for raw in future.get("branches") or []:
        branch = copy.deepcopy(raw)
        branch["status"] = "conditional_unverified"
        branch["epistemic_status"] = "conditional"
        branch["decision_ids"] = []
        branch["evidence_ids"] = _branch_evidence_ids(branch, report, catalog)
        branch["derived_not_measured"] = True
        branches.append(branch)
    return branches


def _build_reading_report_body(report: dict, catalog: dict, decisions: list[dict], branches: list[dict]) -> dict:
    overall = copy.deepcopy(report.get("overall_analysis") or {})
    overall_summary = overall.get("summary") or "当前规则报告没有总体分析摘要。"
    overall_paragraph = {
        "paragraph_id": "P-OVERALL-0",
        "section": "overall",
        "text": overall_summary,
        "decision_ids": [],
        "claim_ids": [],
        "evidence_ids": [
            fact["id"] for fact in report.get("observed_facts") or [] if fact["id"] in catalog
        ],
        "counter_evidence_ids": [],
        "hypothesis_ids": [],
        "limits": list(overall.get("limitations") or []),
        "epistemic_status": "fact",
        "effective": True,
        "before_text": None,
        "reopen_when": None,
        "decision": None,
    }
    overall_block = {
        "summary": overall_summary,
        "scope": overall.get("scope"),
        "defect_groups": list(overall.get("defect_groups") or []),
        "report_status": overall.get("report_status"),
        "supporting_facts": list(overall.get("supporting_facts") or []),
        "unknowns": list(overall.get("unknowns") or []),
        "trackable_conditions": list(overall.get("trackable_conditions") or []),
        "recheck_conditions": list(overall.get("recheck_conditions") or []),
        "escalation_conditions": list(overall.get("escalation_conditions") or []),
        "limitations": list(overall.get("limitations") or []),
        "paragraphs": [overall_paragraph],
    }
    specific = _build_changes_paragraphs(report, catalog)
    for decision in decisions:
        specific.append(_decision_paragraph(decision))
    future_meta = {
        "scope": (report.get("future_risk") or {}).get("scope"),
        "disclaimer": (report.get("future_risk") or {}).get("disclaimer"),
        "basis": (report.get("future_risk") or {}).get("basis"),
        "status": "conditional_unverified",
        "derived_not_measured": True,
        "branches": copy.deepcopy(branches),
    }
    return {
        "overall": overall_block,
        "specific_findings": specific,
        "future_risk": future_meta,
    }


def _build_fallback_core(
    report: dict,
    catalog: dict,
    *,
    degradation_reason: str | None,
    degradation_reasons: list[str] | None,
    model: dict | None = None,
    knowledge_versions: dict | None = None,
    duration_ms=None,
    tool_calls=None,
    ai_missing_evidence=None,
    rule_conflicts=None,
) -> dict:
    reasons = list(degradation_reasons or [])
    if degradation_reason and degradation_reason not in reasons:
        reasons.append(degradation_reason)
    if not reasons:
        reasons.append("ai_review_unavailable")
    degradation = {
        "status": "full_fallback_rule_v1",
        "reasons": reasons,
        "fallback_rule_version": report["versions"].get("rules"),
    }
    branches = _build_conditional_branches(report, catalog)
    body = _build_reading_report_body(report, catalog, [], branches)
    recheck_plan = _build_recheck_plan(report, [], [], [])
    core = {
        "schema_version": READING_REPORT_SCHEMA_VERSION,
        "assessment_id": report["assessment_id"],
        "experiment_id": report["experiment_id"],
        "archive_id": report["archive_id"],
        "baseline_day": report["baseline_day"],
        "review_day": report["review_day"],
        "status": "fallback",
        "ai_success": False,
        "ai_status": "fallback",
        "model": {"used": False, "name": (model or {}).get("name"), "version": (model or {}).get("version")},
        "knowledge_versions": copy.deepcopy(knowledge_versions or {}),
        "duration_ms": duration_ms,
        "tool_calls": copy.deepcopy(tool_calls or []),
        "degradation": degradation,
        "fallback_reason": reasons[0],
        "rule_conflicts": copy.deepcopy(rule_conflicts or []),
        "rule_report_ref": {
            "assessment_id": report["assessment_id"],
            "status": report.get("status"),
            "versions": copy.deepcopy(report.get("versions")),
            "content_hash": _doc_hash(report),
            "input_ref": "input.json",
            "report_ref": "result.json",
            "embedded_original": True,
        },
        "rule_report_original": copy.deepcopy(report),
        "rule_results": copy.deepcopy(report.get("rule_results") or []),
        "changes": copy.deepcopy(report.get("changes") or []),
        "missing_evidence": copy.deepcopy(report.get("missing_evidence") or []),
        "observed_facts": copy.deepcopy(report.get("observed_facts") or []),
        "followup_actions": copy.deepcopy(report.get("followup_actions") or []),
        "body": body,
        "decisions": [],
        "decision_trace": [],
        "hypotheses": [],
        "recheck_plan": recheck_plan,
        "conditional_branches": branches,
        "evidence_index": copy.deepcopy(catalog),
        "ai_missing_evidence": copy.deepcopy(ai_missing_evidence or []),
        "generated_at": None,
        "markdown": "",
    }
    core["markdown"] = render_reading_report_markdown(core)
    return core


def _build_success_core(
    report: dict,
    ai: dict,
    catalog: dict,
    *,
    acceptance: dict | None = None,
) -> dict:
    if ai["status"] in ("fallback", "offline") or ai["degradation"]["status"] == "full_fallback_rule_v1":
        return _build_fallback_core(
            report,
            catalog,
            degradation_reason=ai["fallback_reason"],
            degradation_reasons=ai["degradation"]["reasons"],
            model=ai["model"],
            knowledge_versions=ai["knowledge_versions"],
            duration_ms=ai["duration_ms"],
            tool_calls=ai["tool_calls"],
            ai_missing_evidence=ai["missing_evidence"],
            rule_conflicts=ai["rule_conflicts"],
        )
    decisions = ai["decisions"]
    hypotheses = ai["hypotheses"]
    branches = _build_conditional_branches(report, catalog)
    body = _build_reading_report_body(report, catalog, decisions, branches)
    recheck_plan = _build_recheck_plan(report, decisions, hypotheses, ai["optional_rechecks"])
    decision_trace = []
    for decision in decisions:
        decision_trace.append(
            {
                "decision_id": decision["decision_id"],
                "claim_ids": list(decision["claim_ids"]),
                "decision": decision["decision"],
                "paragraph_ids": ["P-" + decision["claim_ids"][0]],
                "original_text": decision["original_text"],
                "replacement": decision["replacement"],
                "reason": decision["reason"],
                "limits": list(decision["limits"]),
                "reopen_when": decision["reopen_when"],
                "evidence_ids": list(decision["evidence_ids"]),
                "counter_evidence_ids": list(decision["counter_evidence_ids"]),
                "hypothesis_ids": list(decision["hypothesis_ids"]),
                "effective": decision["effective"],
            }
        )
    degraded = ai["status"] == "degraded" or ai["degradation"]["status"] not in ("none",)
    if degraded and ai["degradation"]["status"] == "none":
        ai["degradation"]["status"] = "partial"
    status = "needs_review" if report.get("status") == "needs_review" or ai["rule_conflicts"] else report.get("status", "partial")
    core = {
        "schema_version": READING_REPORT_SCHEMA_VERSION,
        "assessment_id": report["assessment_id"],
        "experiment_id": report["experiment_id"],
        "archive_id": report["archive_id"],
        "baseline_day": report["baseline_day"],
        "review_day": report["review_day"],
        "status": status,
        "ai_success": not degraded,
        "ai_status": ai["status"],
        "model": {
            "used": True,
            "name": ai["model"]["name"],
            "version": ai["model"]["version"],
        },
        "knowledge_versions": copy.deepcopy(ai["knowledge_versions"]),
        "duration_ms": ai["duration_ms"],
        "tool_calls": copy.deepcopy(ai["tool_calls"]),
        "degradation": copy.deepcopy(ai["degradation"]),
        "fallback_reason": ai["fallback_reason"],
        "rule_conflicts": copy.deepcopy(ai["rule_conflicts"]),
        "rule_report_ref": {
            "assessment_id": report["assessment_id"],
            "status": report.get("status"),
            "versions": copy.deepcopy(report.get("versions")),
            "content_hash": _doc_hash(report),
            "input_ref": "input.json",
            "report_ref": "result.json",
            "embedded_original": True,
        },
        "rule_report_original": copy.deepcopy(report),
        "rule_results": copy.deepcopy(report.get("rule_results") or []),
        "changes": copy.deepcopy(report.get("changes") or []),
        "missing_evidence": copy.deepcopy(report.get("missing_evidence") or []),
        "observed_facts": copy.deepcopy(report.get("observed_facts") or []),
        "followup_actions": copy.deepcopy(report.get("followup_actions") or []),
        "body": body,
        "decisions": copy.deepcopy(decisions),
        "decision_trace": decision_trace,
        "hypotheses": copy.deepcopy(hypotheses),
        "recheck_plan": recheck_plan,
        "conditional_branches": branches,
        "evidence_index": copy.deepcopy(catalog),
        "ai_missing_evidence": copy.deepcopy(ai["missing_evidence"]),
        "generated_at": None,
        "markdown": "",
    }
    core["markdown"] = render_reading_report_markdown(core)
    return core


def build_reading_report(
    rule_report: dict,
    ai_record: dict | None = None,
    *,
    tool_records=None,
    tool_results=None,
    extra_evidence=None,
    degradation_reason: str | None = None,
    acceptance: dict | None = None,
) -> dict:
    """Build (and validate) the formal reading report from rule report + AI record.

    With ``ai_record=None`` the builder emits an explicit full fallback to the
    deterministic 1.1 rule report (``status="fallback"``, ``ai_success=False``)
    and never silently marks the output as AI success.
    """
    report = validate_report(copy.deepcopy(rule_report))
    ai_tool_records = None
    if isinstance(ai_record, dict) and ai_record.get("tool_records") is not None:
        ai_tool_records = ai_record.get("tool_records")
    catalog = build_evidence_catalog(
        report,
        tool_records=tool_records or ai_tool_records,
        tool_results=tool_results,
        extra_evidence=extra_evidence,
    )
    if ai_record is None:
        core = _build_fallback_core(
            report,
            catalog,
            degradation_reason=degradation_reason or "ai_review_unavailable",
            degradation_reasons=None,
        )
    else:
        ai = _normalize_ai_record(ai_record, report, catalog)
        core = _build_success_core(report, ai, catalog, acceptance=acceptance)
    _validate_reading_report_core(core, rule_report=report)
    handoff = build_downstream_handoff(core, acceptance=acceptance)
    core["handoff"] = handoff
    validate_reading_report(core, rule_report=report)
    return core


# ---------------------------------------------------------------------------
# Reading report validation
# ---------------------------------------------------------------------------


_PARAGRAPH_KEYS = {
    "paragraph_id",
    "section",
    "text",
    "decision_ids",
    "claim_ids",
    "evidence_ids",
    "counter_evidence_ids",
    "hypothesis_ids",
    "limits",
    "epistemic_status",
    "effective",
    "before_text",
    "reopen_when",
    "decision",
}
_READING_REPORT_KEYS = {
    "schema_version",
    "assessment_id",
    "experiment_id",
    "archive_id",
    "baseline_day",
    "review_day",
    "status",
    "ai_success",
    "ai_status",
    "model",
    "knowledge_versions",
    "duration_ms",
    "tool_calls",
    "degradation",
    "fallback_reason",
    "rule_conflicts",
    "rule_report_ref",
    "rule_report_original",
    "rule_results",
    "changes",
    "missing_evidence",
    "observed_facts",
    "followup_actions",
    "body",
    "decisions",
    "decision_trace",
    "hypotheses",
    "recheck_plan",
    "conditional_branches",
    "evidence_index",
    "ai_missing_evidence",
    "generated_at",
    "markdown",
    "handoff",
}


def _validate_paragraph(paragraph: object, label: str, *, evidence_index: dict, decision_ids: set[str], hypothesis_ids: set[str], allow_trend: bool) -> dict:
    if not isinstance(paragraph, dict):
        raise _fail("invalid_paragraph", f"{label}: expected object")
    if set(paragraph) != _PARAGRAPH_KEYS:
        missing = sorted(_PARAGRAPH_KEYS - set(paragraph))
        extra = sorted(set(paragraph) - _PARAGRAPH_KEYS)
        raise _fail("invalid_paragraph", f"{label}: missing={missing} extra={extra}")
    para_id = _identifier(paragraph["paragraph_id"], f"{label}.paragraph_id", _CLAIM_ID_RE)
    text = _text(paragraph["text"], f"{label}.text", required=True, max_len=2000)
    status = paragraph["epistemic_status"]
    if status not in PARAGRAPH_STATUSES:
        raise _fail("invalid_paragraph", f"{label}.epistemic_status invalid")
    if not isinstance(paragraph["effective"], bool):
        raise _fail("invalid_paragraph", f"{label}.effective: expected boolean")
    dec_ids = _string_list(paragraph["decision_ids"], f"{label}.decision_ids", max_items=20)
    for did in dec_ids:
        if did not in decision_ids:
            raise _fail("unknown_decision_id", f"{label}.decision_ids: {did!r}")
    for key in ("claim_ids",):
        _string_list(paragraph[key], f"{label}.{key}", allowed_pattern=_CLAIM_ID_RE)
    for key in ("evidence_ids", "counter_evidence_ids"):
        ids = _string_list(paragraph[key], f"{label}.{key}", allowed_pattern=_EVIDENCE_ID_RE)
        for eid in ids:
            _resolve_evidence(evidence_index, eid, f"{label}.{key}")
    hyp_refs = _string_list(paragraph["hypothesis_ids"], f"{label}.hypothesis_ids", max_items=20)
    for hid in hyp_refs:
        if hid not in hypothesis_ids:
            raise _fail("unknown_hypothesis_id", f"{label}.hypothesis_ids: {hid!r}")
    limits = _string_list(paragraph["limits"], f"{label}.limits", max_items=30)
    if paragraph["before_text"] is not None:
        _text(paragraph["before_text"], f"{label}.before_text", max_len=1200)
    if paragraph["reopen_when"] is not None:
        _text(paragraph["reopen_when"], f"{label}.reopen_when", max_len=600)
    if paragraph["decision"] is not None and paragraph["decision"] not in DECISIONS:
        raise _fail("invalid_paragraph", f"{label}.decision invalid")
    if hyp_refs and status == "fact":
        raise _fail("hypothesis_as_fact", f"{label}: paragraph with hypothesis_ids marked as fact")
    if status == "audit":
        if paragraph["effective"]:
            raise _fail("invalid_paragraph", f"{label}: audit paragraph must be ineffective")
        if paragraph["decision"] != "驳回":
            raise _fail("invalid_paragraph", f"{label}: audit paragraph must be a 驳回 decision")
    if paragraph["effective"]:
        violations = _prose_violations(text, allow_trend=allow_trend)
        if violations:
            raise _fail("unsupported_prose_claim", f"{label}.text contains unsupported claims: {violations}")
        claims_made = _measurement_claims(text)
        if claims_made:
            allowed_numbers: set[float] = set()
            for eid in paragraph["evidence_ids"] + paragraph["counter_evidence_ids"]:
                _collect_evidence_numbers(evidence_index.get(eid), allowed_numbers)
            for number_text, unit in claims_made:
                if round(float(number_text), 6) not in allowed_numbers:
                    raise _fail(
                        "unsupported_value_or_unit",
                        f"{label}.text cites measurement {number_text} {unit} without supporting evidence value",
                    )
        # Negation-loss guard: paragraphs citing an incomparable/unconfigured
        # change must keep an explicit uncertainty marker in the text itself.
        metric_change = None
        for eid in paragraph["evidence_ids"] + paragraph["counter_evidence_ids"]:
            if isinstance(eid, str) and eid.startswith("change:"):
                metric_change = eid.split(":", 1)[1]
                break
        if metric_change is not None:
            change = next(
                (c for c in evidence_index.values() if c.get("kind") == "change" and c.get("metric") == metric_change),
                None,
            )
            if change is not None and change.get("trend") is None:
                if not any(marker in text for marker in _UNCERTAINTY_MARKERS):
                    raise _fail("negation_loss", f"{label}.text omits incomparability/uncertainty marker")
    return paragraph


def _validate_reading_report_core(doc: object, *, rule_report: dict | None = None) -> dict:
    if not isinstance(doc, dict):
        raise _fail("invalid_reading_report", "$: expected object")
    _scan_hidden_truth(doc, "$.reading_report")
    _scan_forbidden_output_keys(doc, "$.reading_report")
    if doc.get("schema_version") != READING_REPORT_SCHEMA_VERSION:
        raise _fail("invalid_reading_report", f"schema_version must be {READING_REPORT_SCHEMA_VERSION!r}")
    keys = set(doc)
    if "handoff" in keys:
        keys = keys - {"handoff"}
    required = _READING_REPORT_KEYS - {"handoff"}
    if keys != required:
        raise _fail("invalid_reading_report", f"key mismatch: missing={sorted(required - keys)} extra={sorted(keys - required)}")
    assessment_id = _identifier(doc["assessment_id"], "$.assessment_id")
    experiment_id = _identifier(doc["experiment_id"], "$.experiment_id")
    archive_id = _identifier(doc["archive_id"], "$.archive_id")
    baseline_day = _day(doc["baseline_day"], "$.baseline_day")
    review_day = _day(doc["review_day"], "$.review_day")
    if baseline_day >= review_day:
        raise _fail("invalid_reading_report", "review_day must be later than baseline_day")
    status = doc["status"]
    if status not in READING_STATUSES:
        raise _fail("invalid_reading_report", f"invalid status {status!r}")
    if not isinstance(doc["ai_success"], bool):
        raise _fail("invalid_reading_report", "ai_success must be boolean")
    if doc["ai_status"] not in ("available", "degraded", "fallback", "offline"):
        raise _fail("invalid_reading_report", "invalid ai_status")
    model = doc["model"]
    if not isinstance(model, dict) or set(model) != {"used", "name", "version"} or not isinstance(model.get("used"), bool):
        raise _fail("invalid_reading_report", "model must be {used,name,version}")
    degradation = doc["degradation"]
    if not isinstance(degradation, dict) or not isinstance(degradation.get("status"), str):
        raise _fail("invalid_reading_report", "degradation must have status")
    _string_list(degradation.get("reasons", []), "$.degradation.reasons", max_items=20)
    if doc["ai_success"]:
        if degradation["status"] != "none":
            raise _fail("invalid_reading_report", "ai_success cannot be true while degradation is present")
        if not model["used"] or not model.get("name") or not model.get("version"):
            raise _fail("invalid_reading_report", "ai_success requires model used with name and version")
    if degradation["status"] == "full_fallback_rule_v1" or doc["ai_status"] in ("fallback", "offline"):
        if doc["ai_success"] or doc["decisions"]:
            raise _fail("fallback_marked_ai_success", "fallback reading report cannot be marked AI success or carry AI decisions")
        if status != "fallback":
            raise _fail("invalid_reading_report", "full fallback must use status=fallback")
    if doc["status"] == "fallback" and degradation["status"] != "full_fallback_rule_v1":
        raise _fail("invalid_reading_report", "status=fallback requires full_fallback_rule_v1 degradation")

    # Embedded original rule report and rule-result preservation
    original = doc["rule_report_original"]
    try:
        validated_original = validate_report(copy.deepcopy(original))
    except ContractError as exc:
        raise _fail("invalid_reading_report", f"rule_report_original invalid: {exc.message}") from exc
    if validated_original.get("assessment_id") != assessment_id:
        raise _fail("assessment_mismatch", "reading report assessment_id does not match embedded rule report")
    ref = doc["rule_report_ref"]
    if not isinstance(ref, dict) or ref.get("assessment_id") != assessment_id or ref.get("content_hash") != _doc_hash(original):
        raise _fail("rule_report_ref_mismatch", "rule_report_ref hash/assessment mismatch")
    expected_pairs = (
        ("rule_results", original.get("rule_results") or []),
        ("changes", original.get("changes") or []),
        ("missing_evidence", original.get("missing_evidence") or []),
        ("observed_facts", original.get("observed_facts") or []),
        ("followup_actions", original.get("followup_actions") or []),
    )
    for key, expected in expected_pairs:
        if doc[key] != expected:
            raise _fail("rule_state_overwritten", f"reading report {key} differs from original rule report")
    if rule_report is not None:
        validated = validate_report(copy.deepcopy(rule_report))
        if doc["rule_report_original"] != validated:
            raise _fail("rule_report_mismatch", "embedded original rule report differs from supplied rule_report")
        if doc["assessment_id"] != validated["assessment_id"]:
            raise _fail("assessment_mismatch", "reading report does not match supplied rule_report")
        if doc["rule_results"] != validated.get("rule_results"):
            raise _fail("rule_state_overwritten", "rule_results were modified")

    allow_trend = _report_has_trend(original)
    evidence_index = doc["evidence_index"]
    if not isinstance(evidence_index, dict) or not evidence_index:
        raise _fail("invalid_evidence_index", "evidence_index must be a non-empty object")
    for key, entry in evidence_index.items():
        if not isinstance(entry, dict) or entry.get("evidence_id") != key:
            raise _fail("invalid_evidence_index", f"evidence_index[{key!r}] must have matching evidence_id")
        _scan_hidden_truth(entry, f"$.evidence_index[{key}]")
        kind = entry.get("kind")
        if kind == "formal_clause":
            if entry.get("formal_citation") is not True or entry.get("approved_by_human") is not True or entry.get("reference_only") is True:
                raise _fail("approval_distinction_violation", f"formal clause {key!r} lacks approval flags")
        if kind in ("reference_atom", "fmea_reference_chain") or entry.get("approval_status") == "reference_only_not_approved":
            if entry.get("formal_citation") is True:
                raise _fail("approval_distinction_violation", f"reference evidence {key!r} marked as formal citation")
            if entry.get("reference_only") is not True:
                raise _fail("approval_distinction_violation", f"reference evidence {key!r} must be reference_only")
    if doc["rule_results"] != original.get("rule_results"):
        raise _fail("rule_state_overwritten", "rule_results differ from embedded original")

    # Hypotheses
    hypotheses = doc["hypotheses"]
    if not isinstance(hypotheses, list):
        raise _fail("invalid_reading_report", "hypotheses must be array")
    hyp_ids = set()
    for index, hyp in enumerate(hypotheses):
        normalized = _normalize_hypothesis_definition(hyp, evidence_index, f"$.hypotheses[{index}]")
        hid = normalized["hypothesis_id"]
        if hid in hyp_ids:
            raise _fail("duplicate_hypothesis_id", f"duplicate hypothesis {hid!r}")
        hyp_ids.add(hid)
        if set(hyp) - _HYPOTHESIS_DEF_KEYS:
            raise _fail("invalid_hypothesis", f"$.hypotheses[{index}]: unknown keys")

    # Decisions
    decisions = doc["decisions"]
    if not isinstance(decisions, list):
        raise _fail("invalid_reading_report", "decisions must be array")
    decision_by_id = {}
    seen_claims = set()
    for index, decision in enumerate(decisions):
        if not isinstance(decision, dict):
            raise _fail("invalid_reading_report", f"$.decisions[{index}] expected object")
        allowed = {
            "decision_id",
            "claim_id",
            "claim_ids",
            "decision",
            "original_text",
            "replacement",
            "effective_text",
            "reason",
            "limits",
            "reopen_when",
            "evidence_ids",
            "counter_evidence_ids",
            "hypothesis_ids",
            "claim_type",
            "if_only_one",
            "priority",
            "effective",
        }
        if set(decision) != allowed:
            raise _fail("invalid_reading_report", f"$.decisions[{index}] key mismatch")
        raw_equivalent = {
            "claim_id": decision["claim_id"],
            "claim_ids": decision["claim_ids"],
            "decision": decision["decision"],
            "evidence_ids": decision["evidence_ids"],
            "counter_evidence_ids": decision["counter_evidence_ids"],
            "original_text": decision["original_text"],
            "replacement": decision["replacement"],
            "reason": decision["reason"],
            "hypothesis_ids": decision["hypothesis_ids"],
            "limits": decision["limits"],
            "reopen_when": decision["reopen_when"],
            "claim_type": decision["claim_type"],
            "if_only_one": decision["if_only_one"],
            "priority": decision["priority"],
        }
        normalized = _normalize_decision(raw_equivalent, evidence_index, hyp_ids, f"$.decisions[{index}]")
        if normalized != decision:
            raise _fail("invalid_reading_report", f"$.decisions[{index}] differs from canonical decision validation")
        did = decision["decision_id"]
        if did in decision_by_id:
            raise _fail("duplicate_decision", f"duplicate decision_id {did!r}")
        decision_by_id[did] = decision
        for claim_id in decision["claim_ids"]:
            if claim_id in seen_claims:
                raise _fail("duplicate_decision", f"claim_id {claim_id!r} covered twice")
            seen_claims.add(claim_id)

    # Body
    body = doc["body"]
    if not isinstance(body, dict) or set(body) != {"overall", "specific_findings", "future_risk"}:
        raise _fail("invalid_reading_report", "body must contain overall/specific_findings/future_risk")
    overall = body["overall"]
    if not isinstance(overall, dict):
        raise _fail("invalid_reading_report", "body.overall must be object")
    for key in ("summary", "supporting_facts", "unknowns", "trackable_conditions", "recheck_conditions", "escalation_conditions", "limitations", "paragraphs"):
        if key not in overall:
            raise _fail("invalid_reading_report", f"body.overall missing {key}")
    if not isinstance(overall["paragraphs"], list):
        raise _fail("invalid_reading_report", "body.overall.paragraphs must be array")
    specific = body["specific_findings"]
    if not isinstance(specific, list):
        raise _fail("invalid_reading_report", "body.specific_findings must be array")
    future = body["future_risk"]
    if not isinstance(future, dict) or future.get("status") != "conditional_unverified":
        raise _fail("condition_as_prediction", "body.future_risk must remain conditional_unverified")
    _scan_forbidden_output_keys(future, "$.body.future_risk")
    if not isinstance(future.get("branches"), list):
        raise _fail("invalid_reading_report", "body.future_risk.branches must be array")

    paragraphs_by_id = {}
    all_paragraphs = list(overall["paragraphs"]) + list(specific)
    for label, collection in (("$.body.overall.paragraphs", overall["paragraphs"]), ("$.body.specific_findings", specific)):
        for index, paragraph in enumerate(collection):
            validated = _validate_paragraph(
                paragraph,
                f"{label}[{index}]",
                evidence_index=evidence_index,
                decision_ids=set(decision_by_id),
                hypothesis_ids=hyp_ids,
                allow_trend=allow_trend,
            )
            pid = validated["paragraph_id"]
            if pid in paragraphs_by_id:
                raise _fail("duplicate_paragraph_id", f"duplicate paragraph_id {pid!r}")
            if validated["section"] not in ("overall", "specific_findings"):
                raise _fail("invalid_paragraph", f"{label}[{index}].section invalid")
            paragraphs_by_id[pid] = validated
    # Every decision must be traceable to a paragraph, and decision_trace must agree.
    traced = doc["decision_trace"]
    if not isinstance(traced, list) or len(traced) != len(decisions):
        raise _fail("invalid_decision_trace", "decision_trace must cover every decision")
    trace_by_id = {}
    for index, entry in enumerate(traced):
        if not isinstance(entry, dict):
            raise _fail("invalid_decision_trace", f"decision_trace[{index}] expected object")
        required_trace = {
            "decision_id",
            "claim_ids",
            "decision",
            "paragraph_ids",
            "original_text",
            "replacement",
            "reason",
            "limits",
            "reopen_when",
            "evidence_ids",
            "counter_evidence_ids",
            "hypothesis_ids",
            "effective",
        }
        if set(entry) != required_trace:
            raise _fail("invalid_decision_trace", f"decision_trace[{index}] key mismatch")
        did = entry["decision_id"]
        if did not in decision_by_id or did in trace_by_id:
            raise _fail("invalid_decision_trace", f"decision_trace references unknown/duplicate {did!r}")
        trace_by_id[did] = entry
        decision = decision_by_id[did]
        for key in ("claim_ids", "decision", "original_text", "replacement", "reason", "limits", "reopen_when", "evidence_ids", "counter_evidence_ids", "hypothesis_ids", "effective"):
            if entry[key] != decision[key]:
                raise _fail("invalid_decision_trace", f"decision_trace[{did}].{key} differs from decision")
        if not entry["paragraph_ids"]:
            raise _fail("invalid_decision_trace", f"decision_trace[{did}] has no paragraphs")
        for pid in entry["paragraph_ids"]:
            if pid not in paragraphs_by_id:
                raise _fail("invalid_decision_trace", f"decision_trace[{did}] paragraph {pid!r} missing")
            if did not in paragraphs_by_id[pid]["decision_ids"]:
                raise _fail("invalid_decision_trace", f"paragraph {pid!r} does not link decision {did!r}")
    for did, decision in decision_by_id.items():
        linked = [p for p in paragraphs_by_id.values() if did in p["decision_ids"]]
        if not linked:
            raise _fail("decision_not_in_body", f"decision {did!r} is not linked to any body paragraph")
        for paragraph in linked:
            if paragraph["decision"] != decision["decision"]:
                raise _fail("invalid_decision_trace", f"paragraph decision mismatch for {did!r}")

    # Negation-loss global guard for each incomparable / unconfigured change
    for change in doc["changes"]:
        if change.get("raw_delta") is None or change.get("trend") is not None:
            continue
        metric = change.get("metric")
        marker_paragraphs = [
            p for p in paragraphs_by_id.values()
            if p["effective"] and p["epistemic_status"] == "fact"
            and (f"change:{metric}" in p["evidence_ids"] or metric in p["text"])
            and any(marker in p["text"] for marker in _UNCERTAINTY_MARKERS)
        ]
        if not marker_paragraphs:
            raise _fail("negation_loss", f"change {metric!r} lost incomparability/uncertainty wording")

    # Recheck plan: mandatory baseline follow-up actions must all be retained
    recheck_plan = doc["recheck_plan"]
    if not isinstance(recheck_plan, list):
        raise _fail("invalid_reading_report", "recheck_plan must be array")
    seen_item_ids = set()
    mandatory_texts = set()
    optional_count = 0
    for index, item in enumerate(recheck_plan):
        label = f"$.recheck_plan[{index}]"
        if not isinstance(item, dict):
            raise _fail("invalid_reading_report", f"{label} expected object")
        allowed = {
            "item_id",
            "text",
            "mandatory",
            "source",
            "decision_ids",
            "hypothesis_ids",
            "evidence_ids",
            "reopen_when",
            "if_only_one",
            "priority",
            "related_gap_codes",
        }
        if set(item) != allowed:
            raise _fail("invalid_reading_report", f"{label} key mismatch")
        item_id = _identifier(item["item_id"], f"{label}.item_id", _CLAIM_ID_RE)
        if item_id in seen_item_ids:
            raise _fail("invalid_reading_report", f"{label}.item_id duplicate")
        seen_item_ids.add(item_id)
        text = _text(item["text"], f"{label}.text", required=True, max_len=600)
        if not isinstance(item["mandatory"], bool):
            raise _fail("invalid_reading_report", f"{label}.mandatory must be boolean")
        for did in _string_list(item["decision_ids"], f"{label}.decision_ids", max_items=20):
            if did not in decision_by_id:
                raise _fail("unknown_decision_id", f"{label}.decision_ids {did!r}")
        for hid in _string_list(item["hypothesis_ids"], f"{label}.hypothesis_ids", max_items=20):
            if hid not in hyp_ids:
                raise _fail("unknown_hypothesis_id", f"{label}.hypothesis_ids {hid!r}")
        _resolve_evidence_list(evidence_index, item["evidence_ids"], f"{label}.evidence_ids")
        _string_list(item["related_gap_codes"], f"{label}.related_gap_codes", max_items=50)
        if item["mandatory"]:
            mandatory_texts.add(text)
            violations = _prose_violations(text, allow_trend=True)
            if violations and any(v in text for v in ("已修复", "安全等级", "概率")):
                raise _fail("unsupported_prose_claim", f"{label}.text contains unsupported claim {violations}")
        else:
            optional_count += 1
    baseline_followups = doc["rule_report_original"].get("followup_actions") or []
    for index, action in enumerate(baseline_followups):
        if action not in mandatory_texts:
            raise _fail("mandatory_item_missing", f"baseline follow-up action {index} is missing from mandatory recheck_plan")
    if doc["status"] == "fallback" and optional_count:
        raise _fail("invalid_reading_report", "fallback reading report cannot contain optional AI recheck items")

    # Conditional branches preserve baseline branch conditions/status; no predictions.
    branches = doc["conditional_branches"]
    if not isinstance(branches, list):
        raise _fail("invalid_reading_report", "conditional_branches must be array")
    baseline_branches = {
        branch.get("branch_id"): branch
        for branch in (doc["rule_report_original"].get("future_risk") or {}).get("branches") or []
    }
    branch_ids = set()
    for index, branch in enumerate(branches):
        label = f"$.conditional_branches[{index}]"
        if not isinstance(branch, dict):
            raise _fail("invalid_reading_report", f"{label} expected object")
        _scan_forbidden_output_keys(branch, label)
        branch_id = branch.get("branch_id")
        if branch_id in branch_ids:
            raise _fail("invalid_reading_report", f"{label}.branch_id duplicate")
        branch_ids.add(branch_id)
        if branch.get("status") != "conditional_unverified":
            raise _fail("condition_as_prediction", f"{label}.status must stay conditional_unverified")
        condition = _text(branch.get("condition"), f"{label}.condition", required=True, max_len=1200)
        violations = _prose_violations(condition, allow_trend=allow_trend)
        if any("将会" in v or "预计" in v or "预测" in v or "概率" in v or "等级" in v for v in violations):
            raise _fail("condition_as_prediction", f"{label}.condition turns a condition into a prediction")
        _resolve_evidence_list(evidence_index, branch.get("evidence_ids", []), f"{label}.evidence_ids")
        for did in _string_list(branch.get("decision_ids", []), f"{label}.decision_ids", max_items=20):
            if did not in decision_by_id:
                raise _fail("unknown_decision_id", f"{label}.decision_ids {did!r}")
        baseline_branch = baseline_branches.get(branch_id)
        if baseline_branch is not None:
            if baseline_branch.get("condition") != branch.get("condition"):
                raise _fail("branch_condition_overwritten", f"{label}.condition differs from baseline branch")
            if baseline_branch.get("status") != branch.get("status"):
                raise _fail("branch_status_overwritten", f"{label}.status differs from baseline branch")
    if set(baseline_branches) - branch_ids:
        raise _fail("mandatory_item_missing", "baseline conditional branch missing from reading report")

    # Rule conflicts are preserved for human review and never override rule results.
    for conflict in doc["rule_conflicts"]:
        if conflict.get("rule_result_overridden") is not False:
            raise _fail("rule_state_overwritten", "rule conflict must not override rule result")
        if conflict.get("human_review_required") is not True:
            raise _fail("invalid_rule_conflict", "rule conflict must require human review")
    if doc["rule_conflicts"] and doc["status"] != "needs_review":
        raise _fail("invalid_reading_report", "rule conflicts require status=needs_review")

    # Markdown must be deterministic rendering of the same validated structure.
    expected_md = render_reading_report_markdown(doc)
    if doc["markdown"] != expected_md:
        raise _fail("markdown_mismatch", "reading report markdown does not match structured validated data")
    return doc


def validate_reading_report(doc: object, *, rule_report: dict | None = None) -> dict:
    """Validate a complete reading report including its downstream handoff."""
    _validate_reading_report_core(doc, rule_report=rule_report)
    handoff = doc.get("handoff")
    if not isinstance(handoff, dict):
        raise _fail("invalid_handoff", "reading report handoff is required")
    if handoff.get("schema_version") != DOWNSTREAM_HANDOFF_SCHEMA_VERSION:
        raise _fail("invalid_handoff", "handoff schema_version mismatch")
    if handoff.get("assessment_id") != doc["assessment_id"]:
        raise _fail("invalid_handoff", "handoff assessment_id mismatch")
    if handoff.get("status") != doc["status"]:
        raise _fail("invalid_handoff", "handoff status mismatch")
    for key in ("rule_report_ref", "decision_basis", "evidence_index", "degradation", "planning", "video", "consumers", "acceptance", "disclosure"):
        if key not in handoff:
            raise _fail("invalid_handoff", f"handoff missing {key}")
    planning = handoff["planning"]
    if not isinstance(planning, dict) or planning.get("assessment_id") != doc["assessment_id"]:
        raise _fail("invalid_handoff", "planning handoff assessment mismatch")
    if not isinstance(planning.get("observation_recheck_plan"), list):
        raise _fail("invalid_handoff", "planning must retain observation_recheck_plan")
    if planning.get("simulation_results_separate") is not True or planning.get("simulation_not_measured_evidence") is not True:
        raise _fail("invalid_handoff", "planning must keep simulation results separate and not measured")
    scenario = planning.get("scenario_comparison")
    if not isinstance(scenario, dict):
        raise _fail("invalid_handoff", "planning.scenario_comparison required")
    if scenario.get("solver_used") and scenario.get("simulation_only_not_measured_evidence") is not True:
        raise _fail("invalid_handoff", "solver results must be marked simulation-only, not measured evidence")
    video = handoff["video"]
    if not isinstance(video, dict) or video.get("assessment_id") != doc["assessment_id"]:
        raise _fail("invalid_handoff", "video handoff assessment mismatch")
    if video.get("read_only") is not True or video.get("video_editing_performed") is not False or video.get("recording_performed") is not False:
        raise _fail("invalid_handoff", "video handoff must be read-only with no editing/recording")
    if video.get("digital_human_allowed") is not False:
        raise _fail("invalid_handoff", "digital human must not be enabled by handoff")
    for key in ("approved_conclusions", "evidence_locators", "required_qualifiers", "global_required_qualifiers", "forbidden_inferences", "requests", "rule_vs_qwen_comparison", "timing", "final_video_status"):
        if key not in video:
            raise _fail("invalid_handoff", f"video handoff missing {key}")
    consumers = handoff["consumers"]
    if not isinstance(consumers, dict) or consumers.get("parity", {}).get("same_validated_data") is not True:
        raise _fail("invalid_handoff", "consumers parity must assert same validated data")
    md_hash = _sha(doc["markdown"])
    if consumers.get("parity", {}).get("markdown_sha256") != md_hash:
        raise _fail("markdown_mismatch", "handoff markdown hash differs from reading report markdown")
    if consumers.get("markdown", {}).get("entry", {}).get("markdown_sha256") != md_hash:
        raise _fail("markdown_mismatch", "markdown consumer hash mismatch")
    shared = consumers.get("shared_validated_data") or {}
    if shared.get("assessment_id") != doc["assessment_id"] or shared.get("markdown_sha256") != md_hash:
        raise _fail("invalid_handoff", "shared validated data mismatch")
    acceptance = handoff["acceptance"]
    if not isinstance(acceptance, dict) or "offline_export" not in acceptance or "unity_onscreen" not in acceptance:
        raise _fail("invalid_handoff", "offline_export and unity_onscreen must be recorded separately")
    if acceptance.get("separate_records") is not True:
        raise _fail("invalid_handoff", "acceptance records must be separate")
    return doc


# ---------------------------------------------------------------------------
# Markdown rendering
# ---------------------------------------------------------------------------


def _bullets(lines: list[str], heading: str, items) -> None:
    values = [str(item).strip() for item in (items or []) if str(item).strip()]
    if not values:
        return
    lines.append(f"**{heading}**")
    lines.append("")
    for item in values:
        lines.append(f"- {item}")
    lines.append("")


def render_reading_report_markdown(doc: dict) -> str:
    """Render the validated reading report deterministically (three 1.1 sections)."""
    lines: list[str] = []
    lines.append(f"# 正式阅读报告 {doc.get('assessment_id', '')}")
    lines.append("")
    lines.append(f"- 实验：{doc.get('experiment_id')}")
    lines.append(f"- 档案：{doc.get('archive_id')}")
    lines.append(
        f"- 对照日期：基准日 {doc.get('baseline_day')} / 复查日 {doc.get('review_day')}"
    )
    lines.append(f"- 状态：{doc.get('status')}")
    lines.append(f"- 模型状态：{doc.get('ai_status')}（ai_success={_num_text(doc.get('ai_success'))}）")
    model = doc.get("model") or {}
    if model.get("used"):
        lines.append(f"- 模型：{model.get('name')} / {model.get('version')}")
    degradation = doc.get("degradation") or {}
    lines.append(f"- 降级状态：{degradation.get('status')}")
    if degradation.get("reasons"):
        lines.append("- 降级原因：" + "；".join(str(item) for item in degradation["reasons"]))
    ref = doc.get("rule_report_ref") or {}
    lines.append(f"- 规则原稿：{ref.get('assessment_id')}（状态 {ref.get('status')}，哈希 {str(ref.get('content_hash') or '')[:16]}…）")
    lines.append("")

    body = doc.get("body") or {}
    overall = body.get("overall") or {}
    lines.append("## 1. 总体分析")
    lines.append("")
    if overall.get("scope"):
        lines.append(f"范围：{overall['scope']}")
        lines.append("")
    lines.append(f"摘要：{overall.get('summary', '')}")
    lines.append("")
    _bullets(lines, "支持事实", overall.get("supporting_facts"))
    _bullets(lines, "未知与证据缺口", overall.get("unknowns"))
    _bullets(lines, "可跟踪条件", overall.get("trackable_conditions"))
    _bullets(lines, "复查条件", overall.get("recheck_conditions"))
    _bullets(lines, "升级条件", overall.get("escalation_conditions"))
    _bullets(lines, "局限", overall.get("limitations"))

    lines.append("## 2. 已有具体研判信息")
    lines.append("")
    paragraphs = body.get("specific_findings") or []
    if paragraphs:
        lines.append("### 事实与决断正文")
        lines.append("")
        for paragraph in paragraphs:
            status = paragraph.get("epistemic_status")
            if status == "audit" or not paragraph.get("effective", True):
                lines.append(f"- 【驳回·审查记录】({paragraph.get('paragraph_id')}) {paragraph.get('text')}")
            else:
                lines.append(f"- [{status}] ({paragraph.get('paragraph_id')}) {paragraph.get('text')}")
            linked = []
            if paragraph.get("decision_ids"):
                linked.append("决断 " + "、".join(paragraph["decision_ids"]))
            if paragraph.get("claim_ids"):
                linked.append("主张 " + "、".join(paragraph["claim_ids"]))
            if paragraph.get("evidence_ids"):
                linked.append("证据 " + "、".join(paragraph["evidence_ids"]))
            if paragraph.get("counter_evidence_ids"):
                linked.append("反证 " + "、".join(paragraph["counter_evidence_ids"]))
            if paragraph.get("hypothesis_ids"):
                linked.append("假设 " + "、".join(paragraph["hypothesis_ids"]))
            if paragraph.get("limits"):
                linked.append("限定 " + "；".join(paragraph["limits"]))
            if linked:
                lines.append("  - " + "；".join(linked))
        lines.append("")
    else:
        lines.append("本报告未包含具体研判段落。")
        lines.append("")

    decisions = doc.get("decisions") or []
    if decisions:
        lines.append("### 决断依据（可回查）")
        lines.append("")
        for decision in decisions:
            did = decision.get("decision_id")
            text = f"- `{did}` {decision.get('decision')}（主张 {'、'.join(decision.get('claim_ids') or [])}）："
            if decision.get("decision") in ("修正", "驳回"):
                text += f"原句「{decision.get('original_text')}」→「{decision.get('replacement') if decision.get('replacement') is not None else '（驳回，不进入正式结论）'}」；"
            else:
                text += f"内容「{decision.get('effective_text')}」；"
            text += f"理由：{decision.get('reason')}；"
            if decision.get("evidence_ids"):
                text += "支持证据：" + "、".join(decision["evidence_ids"]) + "；"
            if decision.get("counter_evidence_ids"):
                text += "反证：" + "、".join(decision["counter_evidence_ids"]) + "；"
            if decision.get("hypothesis_ids"):
                text += "关联假设：" + "、".join(decision["hypothesis_ids"]) + "；"
            if decision.get("limits"):
                text += "限制：" + "；".join(decision["limits"]) + "；"
            if decision.get("reopen_when"):
                text += f"重新判断条件：{decision['reopen_when']}；"
            lines.append(text.rstrip("；"))
        lines.append("")

    lines.append("### 复查规划")
    lines.append("")
    recheck_plan = doc.get("recheck_plan") or []
    if recheck_plan:
        for item in recheck_plan:
            label = "强制" if item.get("mandatory") else "可选"
            text = f"- `{item.get('item_id')}` [{label}] {item.get('text')}"
            if item.get("hypothesis_ids"):
                text += f"（假设：{'、'.join(item['hypothesis_ids'])}）"
            if item.get("reopen_when"):
                text += f"（重新判断条件：{item['reopen_when']}）"
            if item.get("if_only_one"):
                text += f"（若只能多查一项：{item['if_only_one']}）"
            lines.append(text)
        lines.append("")
    else:
        lines.append("无复查项。")
        lines.append("")

    rules = doc.get("rule_results") or []
    if rules:
        lines.append("### 规则状态（原样保留，未覆盖）")
        lines.append("")
        for rule in rules:
            day = f"（{rule.get('day')}）" if rule.get("day") else ""
            lines.append(f"- `{rule.get('rule_id')}`{day} [{rule.get('state')}] {rule.get('message', '')}")
        lines.append("")
    if doc.get("rule_conflicts"):
        lines.append("### 规则冲突（转人工复核）")
        lines.append("")
        for conflict in doc["rule_conflicts"]:
            lines.append(
                f"- `{conflict.get('rule_id')}`：{conflict.get('reason')}（不覆盖原判定，需人工复核）"
            )
        lines.append("")

    lines.append("## 3. 未来风险（条件性分支）")
    lines.append("")
    future = body.get("future_risk") or {}
    if future.get("disclaimer"):
        lines.append(str(future["disclaimer"]))
        lines.append("")
    if future.get("basis"):
        lines.append(f"分支依据：{future['basis']}")
        lines.append("")
    branches = doc.get("conditional_branches") or []
    if not branches:
        lines.append("无适用条件分支。")
        lines.append("")
    for index, branch in enumerate(branches, 1):
        lines.append(f"### 3.{index} {branch.get('title', branch.get('branch_id', ''))}")
        lines.append("")
        lines.append(f"- 分支标识：`{branch.get('branch_id', '')}`")
        lines.append(f"- 状态：{branch.get('status', '')}")
        lines.append(f"- 触发条件：{branch.get('condition', '')}")
        lines.append(f"- 证据：{'、'.join(branch.get('evidence_ids') or []) or '无'}")
        lines.append("")
        _bullets(lines, "支持事实", branch.get("supporting_facts"))
        _bullets(lines, "未知", branch.get("unknowns"))
        _bullets(lines, "可跟踪条件", branch.get("trackable_conditions"))
        _bullets(lines, "复查条件", branch.get("recheck_conditions"))
        _bullets(lines, "升级条件", branch.get("escalation_conditions"))
        _bullets(lines, "局限", branch.get("limitations"))
    return "\n".join(lines).rstrip() + "\n"


# ---------------------------------------------------------------------------
# Planning handoff
# ---------------------------------------------------------------------------


def _planning_sensitivity_cues(rule_report: dict, hypotheses: list[dict]) -> tuple[list[str], list[str]]:
    changes: list[str] = []
    invalidated: list[str] = []
    codes = {gap.get("code") for gap in rule_report.get("missing_evidence") or []}
    if codes & {"calibration_unknown", "calibration_mismatch", "trend_conditions_not_configured"}:
        changes.append("取得有效且一致的标定版本与同条件复测记录后，变化判读由仅原始差值/不可比转为可比较，可能改变复查顺序与结论范围。")
        invalidated.append("若下一轮仍未取得一致标定或同条件复测，本计划无法区分共同测量偏差与局部真实变化，维持证据不足。")
    if codes & {"coverage_unknown", "coverage_partial", "coverage_mismatch"}:
        changes.append("补齐同镜头、一致覆盖证据后，覆盖缺口可转为有效观测或未检出，从而改变复查项与优先级。")
        invalidated.append("若复查仍无覆盖证据，未覆盖项仍不能判未检出或变化，本计划失效并继续标记未知。")
    if codes & {"measurement_error_unknown", "width_unavailable", "length_missing", "area_missing"}:
        changes.append("补齐测量误差、方法与缺失维度后，可判断变化是否超出误差或补足指标，从而改变复查安排。")
    if codes & {"baseline_observation_missing", "review_observation_missing", "task_state_unknown", "task_state_unconfirmed", "task_not_completed", "task_failed", "not_detected_unverified"}:
        changes.append("补齐缺失日期观测、任务状态与覆盖/识别有效性证据后，可形成完整两期对照或确认未检出，改变复查优先级。")
        invalidated.append("若缺失日期观测或任务证据仍未补齐，本计划只能保留缺口，无法比较两期变化。")
    for hyp in hypotheses:
        statement = hyp.get("statement", "")
        if any(term in statement for term in ("共同", "标定", "对照", "同批次", "邻近", "测量偏差")):
            changes.append("核查标定并复测同批次对照点后，可区分共同测量偏差与局部真实变化；若对照点同向变化，复查顺序应先标定/对照后目标点。")
            invalidated.append("若未取得同批次对照点或有效标定记录，无法区分共同测量偏差与局部真实变化。")
        if hyp.get("verification_condition"):
            changes.append(f"按假设 {hyp['hypothesis_id']} 的验证方法补测：{hyp['verification_condition']}（不同结果将支持或反驳该假设）。")
    if not changes:
        changes.append("若下一轮取得可比实测记录或补齐证据缺口，可重新评估复查顺序与计划。")
    if not invalidated:
        invalidated.append("若复查记录缺失、不可比、超出当前档案范围或出现新冲突，本计划需重新评估。")
    return list(dict.fromkeys(changes)), list(dict.fromkeys(invalidated))


def build_planning_handoff(reading_report: dict, *, scenario_solver=None) -> dict:
    """Build the prevention-planning handoff; never pretends to solve scenarios."""
    _validate_reading_report_core(reading_report)
    report = reading_report["rule_report_original"]
    hypotheses = reading_report.get("hypotheses") or []
    missing = copy.deepcopy(reading_report.get("missing_evidence") or [])
    branches = reading_report.get("conditional_branches") or []
    candidate_explanations = [
        {
            "hypothesis_id": hyp["hypothesis_id"],
            "statement": hyp["statement"],
            "epistemic_status": "hypothesis",
            "not_confirmed_cause": True,
            "support_evidence_ids": list(hyp["support_evidence_ids"]),
            "counter_evidence_ids": list(hyp["counter_evidence_ids"]),
            "limits": list(hyp["limits"]),
            "verification_condition": hyp["verification_condition"],
            "check": copy.deepcopy(hyp.get("check")),
        }
        for hyp in hypotheses
    ]
    scenario_triggers = [
        {
            "branch_id": branch.get("branch_id"),
            "title": branch.get("title"),
            "status": "conditional_unverified",
            "derived_not_measured": True,
            "condition": branch.get("condition"),
            "defect_groups": list(branch.get("defect_groups") or []),
            "trackable_conditions": list(branch.get("trackable_conditions") or []),
            "recheck_conditions": list(branch.get("recheck_conditions") or []),
            "escalation_conditions": list(branch.get("escalation_conditions") or []),
            "evidence_ids": list(branch.get("evidence_ids") or []),
            "not_measured_evidence": True,
        }
        for branch in branches
    ]
    recheck_needs = copy.deepcopy(reading_report.get("recheck_plan") or [])
    changes_cues, invalidated_cues = _planning_sensitivity_cues(report, hypotheses)
    observation_plan = []
    for item in recheck_needs:
        item_changes = list(changes_cues)
        if item.get("hypothesis_ids"):
            item_changes = [
                f"针对假设 {'、'.join(item['hypothesis_ids'])}：{cue}" for cue in item_changes
            ]
        observation_plan.append(
            {
                "plan_item_id": "OP-" + item["item_id"],
                "item_id": item["item_id"],
                "text": item["text"],
                "mandatory": bool(item["mandatory"]),
                "source": item.get("source"),
                "hypothesis_ids": list(item.get("hypothesis_ids") or []),
                "decision_ids": list(item.get("decision_ids") or []),
                "evidence_ids": list(item.get("evidence_ids") or []),
                "reopen_when": item.get("reopen_when"),
                "if_only_one": item.get("if_only_one"),
                "priority": item.get("priority"),
                "basis": "observation_driven_rule_and_hypotheses",
                "not_simulation": True,
                "changed_by_checks": item_changes,
                "invalidated_when": list(invalidated_cues),
            }
        )
    solver_payload = {
        "assessment_id": reading_report["assessment_id"],
        "experiment_id": reading_report["experiment_id"],
        "archive_id": reading_report["archive_id"],
        "candidate_explanations": copy.deepcopy(candidate_explanations),
        "missing_evidence": copy.deepcopy(missing),
        "scenario_triggers": copy.deepcopy(scenario_triggers),
        "recheck_needs": copy.deepcopy(recheck_needs),
        "boundary": {
            "simulation_not_measured_evidence": True,
            "solver_must_not_create_measured_evidence": True,
            "no_machine_actions": True,
        },
    }
    if scenario_solver is None:
        scenario = {
            "status": "solver_unavailable",
            "solver_used": False,
            "solver_adapter": None,
            "results": None,
            "simulation_only_not_measured_evidence": True,
            "separate_from_measured_evidence": True,
            "disclosure": "无可用情景/计划求解器；仅提供观测驱动的复查计划，不执行概率推演、排程优化或物理模拟。",
        }
    else:
        solver_fn = None
        adapter_name = None
        if callable(scenario_solver):
            solver_fn = scenario_solver
            adapter_name = getattr(scenario_solver, "__name__", "callable")
        else:
            for attr in ("compare_scenarios", "compare", "plan"):
                candidate = getattr(scenario_solver, attr, None)
                if callable(candidate):
                    solver_fn = candidate
                    adapter_name = attr
                    break
        if solver_fn is None:
            scenario = {
                "status": "invalid_solver",
                "solver_used": False,
                "solver_adapter": None,
                "results": None,
                "simulation_only_not_measured_evidence": True,
                "separate_from_measured_evidence": True,
                "error": {"code": "invalid_solver", "message": "scenario_solver has no callable compare interface"},
            }
        else:
            try:
                raw = solver_fn(copy.deepcopy(solver_payload))
                if not isinstance(raw, dict):
                    raise ValueError("solver output must be an object")
                solver_status = raw.get("status", "ok")
                if solver_status not in ("ok", "partial", "unavailable"):
                    raise ValueError(f"invalid solver status {solver_status!r}")
                if solver_status == "unavailable":
                    results = None
                    solver_used = False
                else:
                    results = raw.get("results", raw.get("scenario_comparisons", raw.get("plan_comparisons", raw)))
                    solver_used = True
                scenario = {
                    "status": solver_status,
                    "solver_used": solver_used,
                    "solver_adapter": adapter_name,
                    "results": copy.deepcopy(results),
                    "simulation_only_not_measured_evidence": True,
                    "separate_from_measured_evidence": True,
                    "not_measured_evidence": True,
                    "disclosure": "以下为外部求解器/情景推演结果，单列展示，仅作假设情景参考，不构成实测证据或现场安全结论。",
                }
            except Exception as exc:  # solver failure must never break observation plan
                scenario = {
                    "status": "solver_failed",
                    "solver_used": False,
                    "solver_adapter": adapter_name,
                    "results": None,
                    "simulation_only_not_measured_evidence": True,
                    "separate_from_measured_evidence": True,
                    "error": {"code": "solver_failed", "message": str(exc)},
                    "disclosure": "求解器调用失败；观测驱动的复查计划仍保留，未生成或伪造推演结果。",
                }
    return {
        "schema_version": PLANNING_HANDOFF_SCHEMA_VERSION,
        "assessment_id": reading_report["assessment_id"],
        "candidate_explanations": candidate_explanations,
        "missing_evidence": missing,
        "scenario_triggers": scenario_triggers,
        "recheck_needs": recheck_needs,
        "observation_recheck_plan": observation_plan,
        "plan_sensitivity": {
            "plans_fail_when": list(invalidated_cues),
            "supplementary_checks_changing_plan": [
                {
                    "check": item["text"],
                    "hypothesis_ids": item["hypothesis_ids"],
                    "decision_ids": item["decision_ids"],
                    "changes": item["changed_by_checks"],
                }
                for item in observation_plan
            ],
        },
        "scenario_comparison": scenario,
        "simulation_results_separate": True,
        "simulation_not_measured_evidence": True,
        "solver_available": scenario["solver_used"],
        "no_machine_actions": True,
        "disclosure": (
            "规划交接仅接收候选解释、缺失证据、条件触发与复查需求；无求解器时继续输出观测驱动复查计划，"
            "推演结果（若有）单列且不能充当实测证据。"
        ),
    }


# ---------------------------------------------------------------------------
# Video read-only handoff
# ---------------------------------------------------------------------------


def _video_global_qualifiers(reading_report: dict) -> list[str]:
    report = reading_report["rule_report_original"]
    qualifiers = []
    if any(change.get("trend") is None and change.get("raw_delta") is not None for change in report.get("changes") or []):
        qualifiers.append("原始差值不是增长、稳定或修复结论，不可比时不判趋势。")
    if report.get("fixture"):
        qualifiers.append("测试夹具数据仅用于流程验证，不代表工程标定或正式结论。")
    if (report.get("reference_seed") or {}).get("status") == "loaded":
        qualifiers.append("参考知识与 FMEA 链仅作未验证背景，不构成确认病因或正式规范依据。")
    if reading_report.get("hypotheses"):
        qualifiers.append("假设与候选解释未经证实，不得作为已确认结论或诊断口播。")
    if any(branch.get("status") == "conditional_unverified" for branch in reading_report.get("conditional_branches") or []):
        qualifiers.append("未来风险为条件性分支，不是概率预测或已发生的推演结果。")
    qualifiers.append("本报告仅针对当前实验与指定档案的已有记录，不代表全线状况或现场安全等级。")
    return list(dict.fromkeys(qualifiers))


def _video_evidence_locators(reading_report: dict, evidence_ids: list[str]) -> list[dict]:
    index = reading_report.get("evidence_index") or {}
    locators = []
    seen = set()
    for eid in evidence_ids:
        if eid in seen:
            continue
        seen.add(eid)
        entry = index.get(eid)
        if entry is None:
            continue
        locator = entry.get("locator")
        if locator is None:
            if entry.get("kind") == "observation":
                locator = {
                    "observation_id": entry.get("observation_id") or entry.get("ref"),
                    "photo": entry.get("photo"),
                    "day": entry.get("day"),
                }
            elif entry.get("kind") == "measurement":
                locator = {
                    "observation_id": entry.get("observation_id"),
                    "day": entry.get("day"),
                    "photo": (entry.get("original_image_index") or {}).get("photo"),
                }
            elif entry.get("kind") == "change":
                locator = {
                    "metric": entry.get("metric"),
                    "baseline_observation_id": entry.get("baseline_observation_id"),
                    "review_observation_id": entry.get("review_observation_id"),
                }
            else:
                locator = {"ref": entry.get("ref") or eid}
        locators.append(
            {
                "evidence_id": eid,
                "kind": entry.get("kind"),
                "locator": copy.deepcopy(locator),
                "source_ids": list(entry.get("source_ids") or []),
                "photo": entry.get("photo") or (entry.get("original_image_index") or {}).get("photo"),
                "day": entry.get("day"),
                "reference_only": bool(entry.get("reference_only")),
                "formal_citation": bool(entry.get("formal_citation")),
                "approval_status": entry.get("approval_status"),
            }
        )
    return locators


def build_video_readonly_handoff(
    reading_report: dict,
    *,
    screen_recording: dict | None = None,
    audio_duration_seconds: float | None = None,
) -> dict:
    """Read-only video handoff: validated conclusions, locators, qualifiers, requests."""
    _validate_reading_report_core(reading_report)
    report = reading_report["rule_report_original"]
    global_qualifiers = _video_global_qualifiers(reading_report)
    allowed_statuses = {"fact", "decision", "recommendation"}
    approved = []
    excluded = []
    required_qualifiers = []
    referenced_evidence = set()
    for paragraph in reading_report["body"]["specific_findings"]:
        pid = paragraph["paragraph_id"]
        if not paragraph["effective"] or paragraph["epistemic_status"] not in allowed_statuses:
            excluded.append(
                {
                    "paragraph_id": pid,
                    "epistemic_status": paragraph["epistemic_status"],
                    "reason": "not_a_validated_effective_conclusion",
                }
            )
            continue
        qualifiers = list(dict.fromkeys(list(paragraph["limits"])))
        for decision in reading_report["decisions"]:
            if decision["decision_id"] in paragraph["decision_ids"]:
                qualifiers = list(dict.fromkeys(qualifiers + list(decision["limits"])))
        for eid in paragraph["evidence_ids"]:
            entry = reading_report["evidence_index"].get(eid)
            if entry and entry.get("kind") == "change" and entry.get("trend") is None:
                qualifiers.append("原始差值不是增长或稳定结论，不可比时不判趋势。")
        qualifiers = list(dict.fromkeys(qualifiers))
        claim = {
            "claim_id": pid,
            "kind": paragraph["epistemic_status"],
            "text": paragraph["text"],
            "decision_ids": list(paragraph["decision_ids"]),
            "claim_ids": list(paragraph["claim_ids"]),
            "evidence_ids": list(paragraph["evidence_ids"]),
            "epistemic_status": paragraph["epistemic_status"],
            "qualifiers": qualifiers,
            "effective": True,
        }
        approved.append(claim)
        required_qualifiers.append({"claim_id": pid, "qualifiers": qualifiers})
        referenced_evidence.update(paragraph["evidence_ids"])
    conditional = []
    for branch in reading_report.get("conditional_branches") or []:
        conditional.append(
            {
                "branch_id": branch.get("branch_id"),
                "title": branch.get("title"),
                "status": "conditional_unverified",
                "condition": branch.get("condition"),
                "qualifiers": list(branch.get("limitations") or []),
                "evidence_ids": list(branch.get("evidence_ids") or []),
                "not_measured_evidence": True,
            }
        )
        referenced_evidence.update(branch.get("evidence_ids") or [])
    locators = _video_evidence_locators(reading_report, sorted(referenced_evidence))
    forbidden = [
        "不得把原始差值、不可比或未配置容差的两期记录写成增长、稳定、扩展、修复或消失。",
        "不得把假设/候选解释写成已确认成因或诊断。",
        "不得把 conditional_unverified 分支写成概率预测、必然结果或安全等级。",
        "不得把推演/模拟结果当作实测证据。",
        "不得新增未经研判确认的测量值、单位、日期、位置、评级或概率。",
        "不得删除或弱化结论必须保留的限定语。",
        "不得编造未发生的补拍/操作动作，不得使用数字人或合成画面冒充真实操作录屏。",
        "不得把仿真巡检记录宣称为现场实测或全线结论。",
    ]
    requests = []
    for index, gap in enumerate(reading_report.get("missing_evidence") or []):
        code = gap.get("code")
        reason = gap.get("message") or code
        request_id = "VREQ-" + _sha(canonical_json([reading_report["assessment_id"], "data", code, gap.get("day"), gap.get("observation_id"), index]))[:12]
        requests.append(
            {
                "request_id": request_id,
                "kind": "data_supplement",
                "missing_code": code,
                "target_archive_id": reading_report["archive_id"],
                "day": gap.get("day"),
                "observation_id": gap.get("observation_id"),
                "blocking": bool(gap.get("blocking")),
                "reason": reason,
                "purpose": "补充缺失证据后重新生成研判；视频模块不得自行补造数据。",
            }
        )
    for fact in reading_report.get("observed_facts") or []:
        if not fact.get("photo"):
            request_id = "VREQ-" + _sha(canonical_json([reading_report["assessment_id"], "photo", fact.get("id")]))[:12]
            requests.append(
                {
                    "request_id": request_id,
                    "kind": "data_supplement",
                    "missing_code": "photo_reference_missing",
                    "target_archive_id": reading_report["archive_id"],
                    "day": fact.get("day"),
                    "observation_id": fact.get("id"),
                    "blocking": False,
                    "reason": "原图引用缺失，无法展示该观测图像。",
                    "purpose": "核对并补充原图引用；无法核对时不得伪造关联。",
                }
            )

    recording_norm = {"provided": False, "status": "not_provided", "verified": False, "duration_seconds": None}
    if screen_recording is not None:
        if not isinstance(screen_recording, dict):
            raise _fail("invalid_screen_recording", "screen_recording must be an object")
        allowed_sr = {"status", "duration_seconds", "verified", "sha256", "source"}
        if set(screen_recording) - allowed_sr:
            raise _fail("invalid_screen_recording", "screen_recording has unknown keys")
        duration = screen_recording.get("duration_seconds")
        if duration is not None:
            if isinstance(duration, bool) or not isinstance(duration, (int, float)) or duration <= 0:
                raise _fail("invalid_screen_recording", "screen_recording.duration_seconds invalid")
        status = screen_recording.get("status")
        if not isinstance(status, str) or not status.strip():
            raise _fail("invalid_screen_recording", "screen_recording.status required")
        verified = screen_recording.get("verified") is True
        if verified and (duration is None or not 30 <= duration <= 60):
            verified = False
            status = "duration_out_of_range"
        recording_norm = {
            "provided": True,
            "status": status.strip(),
            "verified": verified,
            "duration_seconds": duration,
            "sha256": screen_recording.get("sha256"),
            "source": screen_recording.get("source"),
        }
    if not recording_norm["verified"]:
        request_id = "VREQ-" + _sha(canonical_json([reading_report["assessment_id"], "unity_capture", 30, 60]))[:12]
        requests.append(
            {
                "request_id": request_id,
                "kind": "unity_capture",
                "missing_code": "real_two_period_screen_recording",
                "target_archive_id": reading_report["archive_id"],
                "blocking": False,
                "reason": "录屏未到位或未验证，先验收交接包；需 Unity 补录真实两期对照操作画面（30–60 秒）。",
                "purpose": "真实操作录屏用于规则版与 Qwen 版对照；不得用静态轮播、示意镜头或数字人冒充。",
                "required_duration_seconds": [30, 60],
                "real_operation_required": True,
            }
        )

    audio_duration = None
    if audio_duration_seconds is not None:
        if isinstance(audio_duration_seconds, bool) or not isinstance(audio_duration_seconds, (int, float)) or audio_duration_seconds <= 0:
            raise _fail("invalid_audio_duration", "audio_duration_seconds must be a positive number")
        audio_duration = float(audio_duration_seconds)
    video_duration = recording_norm.get("duration_seconds")
    if audio_duration is not None and video_duration is not None:
        difference = round(abs(float(video_duration) - audio_duration), 3)
        tolerance = 0.25
        sync_check = {
            "status": "within_tolerance" if difference <= tolerance else "out_of_tolerance",
            "audio_duration_seconds": audio_duration,
            "video_duration_seconds": float(video_duration),
            "difference_seconds": difference,
            "tolerance_seconds": tolerance,
            "timing_basis": "actual_audio_duration_not_estimate",
            "checked": True,
        }
    else:
        missing = []
        if audio_duration is None:
            missing.append("actual_audio_duration")
        if video_duration is None:
            missing.append("video_duration")
        sync_check = {
            "status": "not_checked_missing_" + "_and_".join(missing),
            "audio_duration_seconds": audio_duration,
            "video_duration_seconds": float(video_duration) if video_duration is not None else None,
            "difference_seconds": None,
            "tolerance_seconds": 0.25,
            "timing_basis": "actual_audio_duration_not_estimate",
            "checked": False,
            "missing": missing,
        }

    return {
        "schema_version": VIDEO_HANDOFF_SCHEMA_VERSION,
        "assessment_id": reading_report["assessment_id"],
        "status": "handoff_only",
        "read_only": True,
        "video_editing_performed": False,
        "recording_performed": False,
        "digital_human_allowed": False,
        "digital_human_status": "not_connected",
        "approved_conclusions": approved,
        "excluded_paragraphs": excluded,
        "conditional_conclusions": conditional,
        "evidence_locators": locators,
        "required_qualifiers": required_qualifiers,
        "global_required_qualifiers": global_qualifiers,
        "forbidden_inferences": forbidden,
        "requests": requests,
        "screen_recording": recording_norm,
        "rule_vs_qwen_comparison": {
            "required": True,
            "same_screen_recording_required": True,
            "duration_range_seconds": [30, 60],
            "rule_version": {
                "status": "not_recorded",
                "narration_authority": "validated_conclusions_and_deterministic_text",
                "allowed_changes": ["pacing", "timing"],
            },
            "qwen_version": {
                "status": "not_recorded",
                "narration_authority": "may_edit_narration_and_pacing_only",
                "allowed_changes": ["narration_wording", "pacing_timing"],
                "forbidden_changes": [
                    "invent_actions",
                    "invent_measurements",
                    "change_conclusions",
                    "drop_qualifiers",
                    "add_digital_human",
                ],
            },
            "comparison_status": "not_recorded",
            "final_video_separate": True,
        },
        "timing": sync_check,
        "video_model_constraints": {
            "may_change": ["narration_wording", "pacing", "timing"],
            "must_not": [
                "invent_actions",
                "invent_measurements",
                "change_measured_values",
                "drop_qualifiers",
                "change_conditional_status",
                "add_digital_human",
            ],
            "must_use_actual_audio_duration": True,
        },
        "final_video_status": "not_recorded",
        "handoff_package_status": "validated",
        "disclosure": (
            "本视频交接包为只读校验结果，未剪辑、未录音、未录制、未接入数字人；"
            "录屏未到位时先验交接包，成片状态单列。"
        ),
    }


def validate_video_narration(reading_report: dict, segments: list[dict]) -> dict:
    """Read-only check that narration keeps qualifiers and makes no forbidden claim."""
    _validate_reading_report_core(reading_report)
    if not isinstance(segments, list):
        raise _fail("invalid_segments", "segments must be an array")
    handoff = build_video_readonly_handoff(reading_report)
    approved = {item["claim_id"]: item for item in handoff["approved_conclusions"]}
    qualifiers_by_claim = {item["claim_id"]: item["qualifiers"] for item in handoff["required_qualifiers"]}
    global_qualifiers = handoff["global_required_qualifiers"]
    allow_trend = _report_has_trend(reading_report["rule_report_original"])
    issues = []
    all_narration = []
    for index, segment in enumerate(segments):
        label = f"segments[{index}]"
        if not isinstance(segment, dict):
            issues.append({"code": "invalid_segment", "segment": label, "message": "expected object"})
            continue
        allowed_keys = {"segment_id", "paragraph_ids", "claim_ids", "narration", "overview"}
        unknown = set(segment) - allowed_keys
        if unknown:
            issues.append({"code": "invalid_segment", "segment": label, "message": f"unknown keys {sorted(unknown)}"})
            continue
        segment_id = segment.get("segment_id")
        if not isinstance(segment_id, str) or not segment_id.strip():
            issues.append({"code": "invalid_segment", "segment": label, "message": "segment_id required"})
            continue
        narration = segment.get("narration")
        if not isinstance(narration, str) or not narration.strip():
            issues.append({"code": "empty_narration", "segment": segment_id, "message": "narration required"})
            continue
        all_narration.append(narration)
        claim_ids = list(segment.get("paragraph_ids") or []) + [c for c in (segment.get("claim_ids") or []) if c not in (segment.get("paragraph_ids") or [])]
        if not claim_ids and segment.get("overview") is not True:
            issues.append({"code": "empty_claim_refs", "segment": segment_id, "message": "non-overview segment must reference validated conclusions"})
        for cid in claim_ids:
            if not isinstance(cid, str) or cid not in approved:
                issues.append({"code": "unapproved_claim_reference", "segment": segment_id, "claim_id": cid, "message": "claim is not an approved effective conclusion"})
                continue
            for qualifier in qualifiers_by_claim.get(cid, []):
                probe = qualifier.rstrip("。")
                if probe and probe not in narration:
                    issues.append({"code": "dropped_qualifier", "segment": segment_id, "claim_id": cid, "qualifier": qualifier, "message": "required qualifier missing from narration"})
        violations = _prose_violations(narration, allow_trend=allow_trend)
        if violations:
            issues.append({"code": "forbidden_inference", "segment": segment_id, "matches": violations, "message": "narration contains unsupported certainty/trend/prediction wording"})
        for pattern in _INVENTED_ACTION_PATTERNS:
            for match in pattern.finditer(narration):
                if _negated(narration, match.start()):
                    continue
                issues.append({"code": "invented_action_or_digital_human", "segment": segment_id, "match": match.group(0), "message": "narration invents actions or digital human content"})
    combined = "\n".join(all_narration)
    for qualifier in global_qualifiers:
        probe = qualifier.rstrip("。")
        if probe and probe not in combined:
            issues.append({"code": "missing_global_qualifier", "qualifier": qualifier, "message": "required global qualifier missing from narration"})
    return {
        "status": "ok" if not issues else "issues",
        "issues": issues,
        "segment_count": len(segments),
        "read_only": True,
        "edits_performed": False,
        "disclosure": "仅校验口播是否符合已校验结论与限定语，不修改文本、不剪辑视频。",
    }


# ---------------------------------------------------------------------------
# Downstream handoff assembly
# ---------------------------------------------------------------------------


def build_downstream_handoff(
    reading_report: dict,
    *,
    scenario_solver=None,
    screen_recording=None,
    audio_duration_seconds=None,
    acceptance: dict | None = None,
) -> dict:
    _validate_reading_report_core(reading_report)
    planning = build_planning_handoff(reading_report, scenario_solver=scenario_solver)
    video = build_video_readonly_handoff(
        reading_report,
        screen_recording=screen_recording,
        audio_duration_seconds=audio_duration_seconds,
    )
    normalized_acceptance = _accepted_acceptance(acceptance)
    markdown_sha = _sha(reading_report["markdown"])
    evidence_ids = sorted(reading_report["evidence_index"].keys())
    shared = {
        "assessment_id": reading_report["assessment_id"],
        "status": reading_report["status"],
        "ai_status": reading_report["ai_status"],
        "ai_success": reading_report["ai_success"],
        "degradation": copy.deepcopy(reading_report["degradation"]),
        "overall_summary": reading_report["body"]["overall"]["summary"],
        "paragraphs": copy.deepcopy(reading_report["body"]["specific_findings"]),
        "recheck_plan": copy.deepcopy(reading_report["recheck_plan"]),
        "conditional_branches": copy.deepcopy(reading_report["conditional_branches"]),
        "decisions": copy.deepcopy(reading_report["decisions"]),
        "hypotheses": copy.deepcopy(reading_report["hypotheses"]),
        "evidence_ids": evidence_ids,
        "markdown_sha256": markdown_sha,
    }
    decision_basis = [
        {
            "decision_id": decision["decision_id"],
            "claim_ids": list(decision["claim_ids"]),
            "decision": decision["decision"],
            "original_text": decision["original_text"],
            "replacement": decision["replacement"],
            "effective_text": decision["effective_text"],
            "reason": decision["reason"],
            "evidence_ids": list(decision["evidence_ids"]),
            "counter_evidence_ids": list(decision["counter_evidence_ids"]),
            "hypothesis_ids": list(decision["hypothesis_ids"]),
            "limits": list(decision["limits"]),
            "reopen_when": decision["reopen_when"],
            "effective": decision["effective"],
        }
        for decision in reading_report["decisions"]
    ]
    unity_entry = {
        "rule_original": copy.deepcopy(reading_report["rule_report_ref"]),
        "decision_basis": copy.deepcopy(decision_basis),
        "evidence_ids": evidence_ids,
        "evidence_index": copy.deepcopy(reading_report["evidence_index"]),
        "degradation": copy.deepcopy(reading_report["degradation"]),
        "status": reading_report["status"],
        "ai_status": reading_report["ai_status"],
        "ai_success": reading_report["ai_success"],
        "model": copy.deepcopy(reading_report["model"]),
        "rule_conflicts": copy.deepcopy(reading_report["rule_conflicts"]),
    }
    return {
        "schema_version": DOWNSTREAM_HANDOFF_SCHEMA_VERSION,
        "assessment_id": reading_report["assessment_id"],
        "status": reading_report["status"],
        "rule_report_ref": copy.deepcopy(reading_report["rule_report_ref"]),
        "decision_basis": decision_basis,
        "evidence_index": copy.deepcopy(reading_report["evidence_index"]),
        "degradation": copy.deepcopy(reading_report["degradation"]),
        "planning": planning,
        "video": video,
        "consumers": {
            "shared_validated_data": shared,
            "unity": {
                "entry": unity_entry,
                "payload_ref": "shared_validated_data",
                "note": "Unity 展示同一份校验后数据结构；规则原稿、决断依据、证据与降级状态均有入口。",
            },
            "markdown": {
                "entry": {
                    "renderer": "assessment.p2_downstream.render_reading_report_markdown",
                    "markdown_sha256": markdown_sha,
                },
                "same_validated_data": True,
            },
            "parity": {
                "same_validated_data": True,
                "same_assessment_id": True,
                "markdown_sha256": markdown_sha,
                "single_validated_source": True,
            },
        },
        "acceptance": normalized_acceptance,
        "disclosure": (
            "下游交接来自同一份已校验阅读报告；规划推演单列且不是实测证据；"
            "视频仅只读校验，未剪辑/未录制；离线导出与 Unity 实屏验收分别记录。"
        ),
    }


# ---------------------------------------------------------------------------
# Hypothesis rounds
# ---------------------------------------------------------------------------


def _snapshot_revision(snapshot: dict) -> str:
    base = {key: value for key, value in snapshot.items() if key not in ("revision", "snapshot_history")}
    return "HYP-" + _sha(canonical_json(base))[:20]


def _history_entry(round_number: int, status: str, *, rationale: str, evidence_ids: list[str], prior_status: str | None) -> dict:
    return {
        "round": round_number,
        "status": status,
        "status_label": HYPOTHESIS_STATUS_LABELS[status],
        "rationale": rationale,
        "evidence_ids": list(evidence_ids),
        "prior_status": prior_status,
        "changed_from_prior": prior_status is not None and prior_status != status,
    }


def _snapshot_hypothesis_from_definition(hyp: dict, round_number: int) -> dict:
    return {
        "hypothesis_id": hyp["hypothesis_id"],
        "statement": hyp["statement"],
        "support_evidence_ids": list(hyp["support_evidence_ids"]),
        "counter_evidence_ids": list(hyp["counter_evidence_ids"]),
        "limits": list(hyp["limits"]),
        "verification_condition": hyp["verification_condition"],
        "check": copy.deepcopy(hyp.get("check")),
        "status": "pending",
        "status_label": HYPOTHESIS_STATUS_LABELS["pending"],
        "created_round": round_number,
        "updated_round": round_number,
        "latest_rationale": "initial",
        "latest_evidence_ids": [],
        "history": [
            _history_entry(round_number, "pending", rationale="initial", evidence_ids=[], prior_status=None)
        ],
    }


def build_hypothesis_snapshot(
    assessment_id: str,
    hypotheses: list[dict] | None = None,
    *,
    rule_report: dict | None = None,
    ai_record: dict | None = None,
    catalog: dict | None = None,
    tool_records=None,
    tool_results=None,
) -> dict:
    """Create round 1 hypothesis snapshot with stable hypothesis IDs."""
    assessment_id = _identifier(assessment_id, "assessment_id")
    if rule_report is not None:
        report = validate_report(copy.deepcopy(rule_report))
        if report["assessment_id"] != assessment_id:
            raise _fail("assessment_mismatch", "assessment_id does not match rule_report")
        if catalog is None:
            ai_tool_records = ai_record.get("tool_records") if isinstance(ai_record, dict) else None
            catalog = build_evidence_catalog(
                report,
                tool_records=tool_records or ai_tool_records,
                tool_results=tool_results,
            )
        report_ref = {
            "assessment_id": report["assessment_id"],
            "status": report.get("status"),
            "content_hash": _doc_hash(report),
            "baseline_day": report["baseline_day"],
            "review_day": report["review_day"],
        }
        experiment_id = report["experiment_id"]
        archive_id = report["archive_id"]
    else:
        if catalog is None:
            catalog = {}
        report_ref = None
        experiment_id = None
        archive_id = None
    if hypotheses is None and isinstance(ai_record, dict):
        hypotheses = ai_record.get("hypotheses", [])
    if hypotheses is None:
        hypotheses = []
    if not isinstance(hypotheses, list):
        raise _fail("invalid_hypothesis", "hypotheses must be an array")
    if not catalog and any(
        isinstance(item, dict) and (item.get("support_evidence_ids") or item.get("support_ids") or item.get("counter_evidence_ids") or item.get("counter_ids"))
        for item in hypotheses
    ):
        raise _fail("evidence_catalog_required", "rule_report or catalog is required to validate hypothesis evidence IDs")
    normalized = []
    seen = set()
    for index, item in enumerate(hypotheses):
        hyp = _normalize_hypothesis_definition(item, catalog, f"$.hypotheses[{index}]")
        if hyp["status"] != "pending":
            raise _fail("invalid_hypothesis_status", "initial hypothesis snapshot must be pending")
        if hyp["hypothesis_id"] in seen:
            raise _fail("duplicate_hypothesis_id", f"duplicate hypothesis {hyp['hypothesis_id']!r}")
        seen.add(hyp["hypothesis_id"])
        normalized.append(hyp)
    snapshot = {
        "schema_version": HYPOTHESIS_SCHEMA_VERSION,
        "assessment_id": assessment_id,
        "experiment_id": experiment_id,
        "archive_id": archive_id,
        "round": 1,
        "revision": "",
        "prior_revision": None,
        "rule_report_ref": report_ref,
        "source_reports": [
            {
                "round": 1,
                "assessment_id": assessment_id,
                "content_hash": report_ref["content_hash"] if report_ref else None,
                "status": report_ref["status"] if report_ref else None,
            }
        ],
        "hypotheses": [_snapshot_hypothesis_from_definition(hyp, 1) for hyp in normalized],
        "snapshot_history": [],
    }
    snapshot["revision"] = _snapshot_revision(snapshot)
    snapshot["snapshot_history"] = [
        {
            "round": 1,
            "revision": snapshot["revision"],
            "assessment_id": assessment_id,
            "content_hash": report_ref["content_hash"] if report_ref else None,
        }
    ]
    return validate_hypothesis_snapshot(snapshot)


def validate_hypothesis_snapshot(snapshot: object) -> dict:
    if not isinstance(snapshot, dict):
        raise _fail("invalid_hypothesis_snapshot", "expected object")
    _scan_hidden_truth(snapshot, "$.hypothesis_snapshot")
    required = {
        "schema_version",
        "assessment_id",
        "experiment_id",
        "archive_id",
        "round",
        "revision",
        "prior_revision",
        "rule_report_ref",
        "source_reports",
        "hypotheses",
        "snapshot_history",
    }
    if set(snapshot) != required:
        raise _fail("invalid_hypothesis_snapshot", f"key mismatch: missing={sorted(required - set(snapshot))} extra={sorted(set(snapshot) - required)}")
    if snapshot["schema_version"] != HYPOTHESIS_SCHEMA_VERSION:
        raise _fail("invalid_hypothesis_snapshot", "schema_version mismatch")
    _identifier(snapshot["assessment_id"], "$.assessment_id")
    if snapshot["experiment_id"] is not None:
        _identifier(snapshot["experiment_id"], "$.experiment_id")
    if snapshot["archive_id"] is not None:
        _identifier(snapshot["archive_id"], "$.archive_id")
    round_number = snapshot["round"]
    if isinstance(round_number, bool) or not isinstance(round_number, int) or round_number < 1:
        raise _fail("invalid_hypothesis_snapshot", "$.round invalid")
    expected_revision = _snapshot_revision(snapshot)
    if snapshot["revision"] != expected_revision:
        raise _fail("invalid_hypothesis_snapshot", "revision does not match content hash")
    if snapshot["prior_revision"] is not None and round_number == 1:
        raise _fail("invalid_hypothesis_snapshot", "round 1 must not have prior_revision")
    hypotheses = snapshot["hypotheses"]
    if not isinstance(hypotheses, list):
        raise _fail("invalid_hypothesis_snapshot", "hypotheses must be array")
    seen = set()
    required_hyp_keys = {
        "hypothesis_id",
        "statement",
        "support_evidence_ids",
        "counter_evidence_ids",
        "limits",
        "verification_condition",
        "check",
        "status",
        "status_label",
        "created_round",
        "updated_round",
        "latest_rationale",
        "latest_evidence_ids",
        "history",
    }
    for index, hyp in enumerate(hypotheses):
        label = f"$.hypotheses[{index}]"
        if not isinstance(hyp, dict) or set(hyp) != required_hyp_keys:
            raise _fail("invalid_hypothesis_snapshot", f"{label}: key mismatch")
        hid = _identifier(hyp["hypothesis_id"], f"{label}.hypothesis_id", _HYP_ID_RE)
        if hid in seen:
            raise _fail("invalid_hypothesis_snapshot", f"duplicate hypothesis {hid!r}")
        seen.add(hid)
        _text(hyp["statement"], f"{label}.statement", required=True, max_len=600)
        _text(hyp["verification_condition"], f"{label}.verification_condition", required=True, max_len=600)
        _normalize_check(hyp.get("check"), f"{label}.check")
        for key in ("support_evidence_ids", "counter_evidence_ids", "latest_evidence_ids"):
            _string_list(hyp[key], f"{label}.{key}", allowed_pattern=_EVIDENCE_ID_RE)
        _string_list(hyp["limits"], f"{label}.limits", max_items=20)
        status = hyp["status"]
        if status not in HYPOTHESIS_STATUSES:
            raise _fail("invalid_hypothesis_status", f"{label}.status invalid")
        if hyp["status_label"] != HYPOTHESIS_STATUS_LABELS[status]:
            raise _fail("invalid_hypothesis_snapshot", f"{label}.status_label mismatch")
        if hyp["created_round"] != 1:
            raise _fail("invalid_hypothesis_snapshot", f"{label}.created_round must stay 1")
        if hyp["updated_round"] != round_number:
            raise _fail("invalid_hypothesis_snapshot", f"{label}.updated_round must equal snapshot round")
        history = hyp["history"]
        if not isinstance(history, list) or not history:
            raise _fail("invalid_hypothesis_snapshot", f"{label}.history required")
        if history[0].get("round") != 1 or history[0].get("status") != "pending":
            raise _fail("invalid_hypothesis_snapshot", f"{label}.history must begin at round 1 pending")
        if history[-1].get("status") != status or history[-1].get("round") != round_number:
            raise _fail("invalid_hypothesis_snapshot", f"{label}.history latest entry mismatch")
        for h_index, entry in enumerate(history):
            label_h = f"{label}.history[{h_index}]"
            if not isinstance(entry, dict):
                raise _fail("invalid_hypothesis_snapshot", f"{label_h} expected object")
            expected_keys = {
                "round",
                "status",
                "status_label",
                "rationale",
                "evidence_ids",
                "prior_status",
                "changed_from_prior",
            }
            if set(entry) != expected_keys:
                raise _fail("invalid_hypothesis_snapshot", f"{label_h} key mismatch")
            if entry["round"] != h_index + 1:
                raise _fail("invalid_hypothesis_snapshot", f"{label_h}.round must be sequential")
            if entry["status"] not in HYPOTHESIS_STATUSES or entry["status_label"] != HYPOTHESIS_STATUS_LABELS[entry["status"]]:
                raise _fail("invalid_hypothesis_snapshot", f"{label_h}.status invalid")
            _text(entry["rationale"], f"{label_h}.rationale", required=True, max_len=600)
            _string_list(entry["evidence_ids"], f"{label_h}.evidence_ids", allowed_pattern=_EVIDENCE_ID_RE)
            if h_index == 0:
                if entry["prior_status"] is not None or entry["changed_from_prior"] is not False:
                    raise _fail("invalid_hypothesis_snapshot", f"{label_h}: first history entry must have no prior status")
            else:
                if entry["prior_status"] != history[h_index - 1]["status"]:
                    raise _fail("invalid_hypothesis_snapshot", f"{label_h}.prior_status mismatch")
                if entry["changed_from_prior"] != (entry["prior_status"] != entry["status"]):
                    raise _fail("invalid_hypothesis_snapshot", f"{label_h}.changed_from_prior mismatch")
        if hyp["latest_rationale"] != history[-1]["rationale"] or hyp["latest_evidence_ids"] != history[-1]["evidence_ids"]:
            raise _fail("invalid_hypothesis_snapshot", f"{label}: latest_* must match history[-1]")
    source_reports = snapshot["source_reports"]
    if not isinstance(source_reports, list) or len(source_reports) != round_number:
        raise _fail("invalid_hypothesis_snapshot", "source_reports must have one entry per round")
    snapshot_history = snapshot["snapshot_history"]
    if not isinstance(snapshot_history, list) or len(snapshot_history) != round_number:
        raise _fail("invalid_hypothesis_snapshot", "snapshot_history must have one entry per round")
    if snapshot_history[-1].get("round") != round_number or snapshot_history[-1].get("revision") != snapshot["revision"]:
        raise _fail("invalid_hypothesis_snapshot", "snapshot_history latest entry mismatch")
    if round_number > 1 and snapshot_history[-2].get("revision") != snapshot["prior_revision"]:
        raise _fail("invalid_hypothesis_snapshot", "prior_revision must match previous snapshot_history entry")
    return snapshot


def _evaluate_hypothesis_check(check: dict, next_report: dict, catalog: dict) -> dict:
    metric = check["metric"]
    change = next((item for item in next_report.get("changes") or [] if item.get("metric") == metric), None)
    if change is None:
        return {
            "status": "pending",
            "rationale": f"metric_missing:{metric}",
            "evidence_ids": [],
            "missing": [f"change:{metric}"],
        }
    evidence_ids = []
    for candidate in (f"change:{metric}", change.get("baseline_observation_id"), change.get("review_observation_id")):
        if isinstance(candidate, str) and candidate in catalog and candidate not in evidence_ids:
            evidence_ids.append(candidate)
    if change.get("raw_delta") is None and change.get("trend") is None:
        return {
            "status": "pending",
            "rationale": f"measurement_missing_or_uncomparable:{metric}",
            "evidence_ids": evidence_ids,
            "missing": [f"measurement:{metric}"],
        }
    guards = change.get("guards") or {}
    calibration_equal = bool(guards.get("calibration_recorded_equal")) and bool(
        change.get("baseline_calibration_version")
        and change.get("baseline_calibration_version") == change.get("review_calibration_version")
    )
    comparable = bool(change.get("comparable")) and calibration_equal and bool(
        guards.get("coverage_complete_and_equal", True)
    )
    if check.get("require_comparable", True) and not comparable:
        reasons = sorted(set((change.get("trend_reasons") or []) + (change.get("raw_delta_reasons") or [])))
        return {
            "status": "pending",
            "rationale": "not_comparable:" + ",".join(reasons or ["unknown"]),
            "evidence_ids": evidence_ids,
            "missing": reasons or ["comparable_measurement"],
        }
    trend = change.get("trend")
    if trend == "increase":
        direction = "increase"
    elif trend == "decrease":
        direction = "decrease"
    elif trend == "stable":
        direction = "unchanged"
    else:
        raw_delta = change.get("raw_delta")
        if raw_delta is None:
            return {
                "status": "pending",
                "rationale": f"no_direction:{metric}",
                "evidence_ids": evidence_ids,
                "missing": [f"change:{metric}"],
            }
        direction = "increase" if raw_delta > 0 else ("decrease" if raw_delta < 0 else "unchanged")
    expect = check["expect"]
    supported = direction == expect or (expect == "stable" and direction == "unchanged")
    status = "supported" if supported else "refuted"
    return {
        "status": status,
        "rationale": f"program_evaluated_metric_change:{metric}={direction};expect={expect}",
        "evidence_ids": evidence_ids,
        "missing": [],
    }


def _normalize_assessment_entry(raw: object, label: str) -> dict:
    if not isinstance(raw, dict):
        raise _fail("invalid_hypothesis_assessment", f"{label}: expected object")
    _scan_hidden_truth(raw, label)
    allowed = {"hypothesis_id", "status", "evidence_ids", "rationale", "reason", "basis"}
    unknown = set(raw) - allowed
    if unknown:
        raise _fail("invalid_hypothesis_assessment", f"{label}: unknown keys {sorted(unknown)}")
    hypothesis_id = _identifier(raw.get("hypothesis_id"), f"{label}.hypothesis_id", _HYP_ID_RE)
    status = raw.get("status")
    if status not in HYPOTHESIS_STATUSES:
        raise _fail("invalid_hypothesis_status", f"{label}.status invalid")
    evidence_ids = _string_list(raw.get("evidence_ids", []), f"{label}.evidence_ids", allowed_pattern=_EVIDENCE_ID_RE)
    rationale = _text(raw.get("rationale", raw.get("reason", raw.get("basis"))), f"{label}.rationale", required=True, max_len=600)
    return {
        "hypothesis_id": hypothesis_id,
        "status": status,
        "evidence_ids": evidence_ids,
        "rationale": rationale,
    }


def update_hypothesis_snapshot(
    previous_snapshot: dict,
    next_round_report: dict,
    *,
    assessments: list[dict] | None = None,
    round_number: int | None = None,
) -> dict:
    """Update hypothesis statuses by stable ID for a new measurement round."""
    previous = validate_hypothesis_snapshot(copy.deepcopy(previous_snapshot))
    report = validate_report(copy.deepcopy(next_round_report))
    if previous["experiment_id"] is not None and previous["experiment_id"] != report["experiment_id"]:
        raise _fail("hypothesis_round_mismatch", "next round report experiment_id mismatch")
    if previous["archive_id"] is not None and previous["archive_id"] != report["archive_id"]:
        raise _fail("hypothesis_round_mismatch", "next round report archive_id mismatch")
    new_round = previous["round"] + 1
    if round_number is not None:
        if isinstance(round_number, bool) or not isinstance(round_number, int) or round_number != new_round:
            raise _fail("invalid_round_number", "round_number must be exactly previous round + 1")
        new_round = round_number
    catalog = build_evidence_catalog(report)
    hypothesis_ids = [hyp["hypothesis_id"] for hyp in previous["hypotheses"]]
    normalized_assessments = {}
    if assessments is not None:
        if not isinstance(assessments, list):
            raise _fail("invalid_hypothesis_assessment", "assessments must be an array")
        for index, item in enumerate(assessments):
            entry = _normalize_assessment_entry(item, f"$.assessments[{index}]")
            hid = entry["hypothesis_id"]
            if hid not in hypothesis_ids:
                raise _fail("unknown_hypothesis_id", f"$.assessments[{index}] unknown hypothesis {hid!r}")
            if hid in normalized_assessments:
                raise _fail("duplicate_hypothesis_assessment", f"duplicate assessment for {hid!r}")
            if entry["status"] in ("supported", "refuted"):
                if not entry["evidence_ids"]:
                    raise _fail("insufficient_hypothesis_evidence", f"{hid}: {entry['status']} requires evidence_ids")
                resolved = [_resolve_evidence(catalog, eid, f"$.assessments[{index}].evidence_ids") for eid in entry["evidence_ids"]]
                if not any(item.get("kind") not in ("gap", "pending_review_observation") for item in resolved):
                    raise _fail(
                        "insufficient_hypothesis_evidence",
                        f"{hid}: gap/pending records alone cannot support or refute a hypothesis",
                    )
            else:
                for eid in entry["evidence_ids"]:
                    _resolve_evidence(catalog, eid, f"$.assessments[{index}].evidence_ids")
            normalized_assessments[hid] = entry
    updated_hypotheses = []
    for hyp in previous["hypotheses"]:
        hid = hyp["hypothesis_id"]
        if hid in normalized_assessments:
            assessment = normalized_assessments[hid]
        elif hyp.get("check"):
            evaluated = _evaluate_hypothesis_check(hyp["check"], report, catalog)
            assessment = {
                "hypothesis_id": hid,
                "status": evaluated["status"],
                "evidence_ids": [eid for eid in evaluated["evidence_ids"] if eid in catalog],
                "rationale": evaluated["rationale"],
            }
        else:
            assessment = {
                "hypothesis_id": hid,
                "status": "pending",
                "evidence_ids": [],
                "rationale": "no_verification_result_in_next_round",
            }
        new_hyp = copy.deepcopy(hyp)
        prior_status = hyp["status"]
        new_hyp["status"] = assessment["status"]
        new_hyp["status_label"] = HYPOTHESIS_STATUS_LABELS[assessment["status"]]
        new_hyp["updated_round"] = new_round
        new_hyp["latest_rationale"] = assessment["rationale"]
        new_hyp["latest_evidence_ids"] = list(assessment["evidence_ids"])
        new_hyp["history"].append(
            _history_entry(
                new_round,
                assessment["status"],
                rationale=assessment["rationale"],
                evidence_ids=assessment["evidence_ids"],
                prior_status=prior_status,
            )
        )
        updated_hypotheses.append(new_hyp)
    updated = copy.deepcopy({k: v for k, v in previous.items() if k not in {
        "revision", "snapshot_history", "hypotheses", "prior_revision", "round",
        "rule_report_ref", "source_reports", "experiment_id", "archive_id",
    }})
    updated.update(
        {
            "schema_version": HYPOTHESIS_SCHEMA_VERSION,
            "assessment_id": previous["assessment_id"],
            "experiment_id": report["experiment_id"],
            "archive_id": report["archive_id"],
            "round": new_round,
            "revision": "",
            "prior_revision": previous["revision"],
            "rule_report_ref": {
                "assessment_id": report["assessment_id"],
                "status": report.get("status"),
                "content_hash": _doc_hash(report),
                "baseline_day": report["baseline_day"],
                "review_day": report["review_day"],
            },
            "source_reports": copy.deepcopy(previous["source_reports"])
            + [
                {
                    "round": new_round,
                    "assessment_id": report["assessment_id"],
                    "content_hash": _doc_hash(report),
                    "status": report.get("status"),
                }
            ],
            "hypotheses": updated_hypotheses,
            "snapshot_history": copy.deepcopy(previous["snapshot_history"]),
        }
    )
    updated["revision"] = _snapshot_revision(updated)
    updated["snapshot_history"].append(
        {
            "round": new_round,
            "revision": updated["revision"],
            "assessment_id": report["assessment_id"],
            "content_hash": _doc_hash(report),
        }
    )
    return validate_hypothesis_snapshot(updated)


def write_hypothesis_snapshot(directory, snapshot: dict) -> dict:
    """Write an immutable snapshot file; never overwrite an existing snapshot."""
    validated = validate_hypothesis_snapshot(copy.deepcopy(snapshot))
    root = Path(directory)
    filename = f"hypothesis-round-{validated['round']}-{validated['revision'][-8:]}.json"
    path = root / filename
    if path.exists():
        try:
            existing = load_json_file(path)
            validate_hypothesis_snapshot(existing)
        except ContractError as exc:
            raise _fail("hypothesis_snapshot_conflict", f"existing snapshot invalid: {exc.message}") from exc
        if existing != validated:
            raise _fail("hypothesis_snapshot_conflict", f"snapshot file {filename} exists with different content")
        return {
            "path": str(path),
            "reused": True,
            "round": validated["round"],
            "revision": validated["revision"],
        }
    _atomic_write_json(path, validated)
    return {
        "path": str(path),
        "reused": False,
        "round": validated["round"],
        "revision": validated["revision"],
    }


def load_hypothesis_snapshots(directory) -> list[dict]:
    root = Path(directory)
    if not root.is_dir():
        return []
    snapshots = []
    seen_rounds = set()
    for path in sorted(root.glob("hypothesis-round-*.json")):
        doc = load_json_file(path)
        validated = validate_hypothesis_snapshot(doc)
        if validated["round"] in seen_rounds:
            raise _fail("hypothesis_snapshot_conflict", f"duplicate snapshot round {validated['round']}")
        seen_rounds.add(validated["round"])
        snapshots.append(validated)
    snapshots.sort(key=lambda item: item["round"])
    return snapshots


def load_latest_hypothesis_snapshot(directory) -> dict:
    snapshots = load_hypothesis_snapshots(directory)
    if not snapshots:
        raise _fail("hypothesis_snapshot_missing", f"no hypothesis snapshots in {directory}")
    return snapshots[-1]


def update_and_write_hypothesis_round(
    directory,
    next_round_report: dict,
    *,
    assessments: list[dict] | None = None,
) -> dict:
    previous = load_latest_hypothesis_snapshot(directory)
    current = update_hypothesis_snapshot(previous, next_round_report, assessments=assessments)
    written = write_hypothesis_snapshot(directory, current)
    return {"previous": previous, "current": current, "file": written}
