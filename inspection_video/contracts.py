"""Fail-closed contracts for evidence-bound inspection video production.

Assessment records remain the only source of professional claims. This module
never reads simulator truth, changes measurements, or invents a risk rating.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path
from typing import Any

SCHEMA_VERSION = "1.0"
STORYBOARD_SCHEMA_V2 = "2.0"
ADAPTER_VERSION = "video-handoff/1.0"
PLANNER_VERSION = "deterministic-storyboard/1.0"
CLAIM_TYPES = {"observation", "historical_change", "hypothesis", "rule_result", "recommendation", "scenario", "unknown"}
CLAIM_STATUSES = {"supported", "partial", "unknown"}
EVIDENCE_KINDS = {"inspection_recording", "inspection_image", "unity_reenactment", "unity_illustration", "scenario_simulation", "chart", "text"}
SOURCE_LABELS = {
    "inspection_recording": "模拟巡检记录",
    "inspection_image": "模拟巡检照片",
    "unity_reenactment": "仿真重现",
    "unity_illustration": "示意演示",
    "scenario_simulation": "假设情景 / 模拟结果",
    "chart": "数据图表",
    "text": "研判结论",
}
_ID = re.compile(r"[A-Za-z0-9_.:-]{1,160}")
_RESERVED = {"truth", "ground_truth", "hidden_state", "material_seed", "future_events", "safety_rating"}


class VideoContractError(ValueError):
    def __init__(self, code: str, message: str = ""):
        self.code = code
        super().__init__(f"{code}: {message}" if message else code)


def require(condition: bool, code: str, message: str = "") -> None:
    if not condition:
        raise VideoContractError(code, message)


def identifier(value: Any, name: str = "id") -> str:
    require(isinstance(value, str) and bool(_ID.fullmatch(value)), "invalid_identifier", f"{name}={value!r}")
    return value


def finite(value: Any, name: str) -> float:
    require(isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value), "invalid_number", name)
    return float(value)


def loads(text: str) -> Any:
    def pairs(items):
        obj = {}
        for k, v in items:
            require(k not in obj, "duplicate_json_key", k)
            obj[k] = v
        return obj
    try:
        return json.loads(text, object_pairs_hook=pairs, parse_constant=lambda v: require(False, "invalid_json_constant", v))
    except json.JSONDecodeError as exc:
        raise VideoContractError("invalid_json", str(exc)) from exc


def read_json(path: str | Path) -> Any:
    return loads(Path(path).read_text(encoding="utf-8-sig"))


def canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value: Any) -> str:
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def file_sha256(path: str | Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def atomic_json(path: str | Path, value: Any) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8")
    temp.replace(path)
    return path


def contained_path(root: str | Path, reference: str | Path, must_exist: bool = True) -> Path:
    """Resolve a media path while preventing accidental reads outside its store."""
    root = Path(root).resolve()
    ref = Path(reference)
    path = (root / ref).resolve() if not ref.is_absolute() else ref.resolve()
    require(path.is_relative_to(root), "path_escape", str(path))
    if must_exist:
        require(path.is_file(), "media_unavailable", str(path))
    return path


def reject_forbidden(value: Any) -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            require(key.lower() not in _RESERVED, "forbidden_truth_field", key)
            reject_forbidden(item)
    elif isinstance(value, list):
        for item in value:
            reject_forbidden(item)


def validate_handoff(doc: dict, schema_dir: Path | None = None) -> dict:
    reject_forbidden(doc)
    require(doc.get("schema_version") == SCHEMA_VERSION, "schema_version")
    for field in ("inspection_id", "assessment_revision"):
        identifier(doc.get(field), field)
    for field in ("inspection_id", "assessment_revision", "as_of_sim_time", "summary", "claims", "evidence", "assessment_refs", "scenario_refs", "sources", "missing_evidence", "status", "adapter"):
        require(field in doc, "missing_field", field)
    require(doc["status"] in {"complete", "partial", "needs_review"}, "invalid_status")
    require(isinstance(doc["claims"], list) and isinstance(doc["evidence"], list), "invalid_collection")
    claims = {identifier(c.get("claim_id"), "claim_id"): c for c in doc["claims"]}
    require(len(claims) == len(doc["claims"]), "duplicate_claim_id")
    evidence = {identifier(e.get("evidence_id"), "evidence_id"): e for e in doc["evidence"]}
    require(len(evidence) == len(doc["evidence"]), "duplicate_evidence_id")
    require(len(doc["claims"]) == len({c["claim_id"] for c in doc["claims"]}), "duplicate_claim_id")
    for cid, claim in claims.items():
        require(claim.get("type") in CLAIM_TYPES, "invalid_claim_type", cid)
        require(claim.get("status") in CLAIM_STATUSES, "invalid_claim_status", cid)
        require(isinstance(claim.get("text"), str) and claim["text"].strip(), "empty_claim", cid)
        require(claim.get("inspection_id") == doc["inspection_id"], "inspection_mismatch", cid)
        require(claim.get("assessment_revision") == doc["assessment_revision"], "revision_mismatch", cid)
        require(isinstance(claim.get("evidence_ids"), list), "invalid_evidence_refs", cid)
        require(all(eid in evidence for eid in claim["evidence_ids"]), "unresolved_evidence", cid)
        require(isinstance(claim.get("defect_id"), str) or claim.get("defect_id") is None, "defect_mismatch", cid)
        require(isinstance(claim.get("limitations"), list), "invalid_limitations", cid)
        require(isinstance(claim.get("conditions"), list), "invalid_conditions", cid)
    for eid, item in evidence.items():
        require(item.get("kind") in EVIDENCE_KINDS, "invalid_evidence_kind", eid)
        require(item.get("observation_id") in {None} | set(doc.get("observation_ids", [])), "unknown_observation", eid)
        if item.get("source_range_seconds") is not None:
            bounds = item["source_range_seconds"]
            require(isinstance(bounds, list) and len(bounds) == 2, "invalid_source_range", eid)
            require(finite(bounds[0], eid) >= 0 and finite(bounds[1], eid) > bounds[0], "invalid_source_range", eid)
    require(doc.get("status") != "complete" or all(c["status"] == "supported" for c in claims.values()), "incomplete_claim_status")
    # The complete JSON Schema is intentionally shipped for external validators.
    if schema_dir is not None:
        require((schema_dir / "inspection_video_handoff.schema.json").is_file(), "schema_missing")
    return doc


def validate_storyboard(doc: dict, handoff: dict) -> dict:
    validate_handoff(handoff)
    claims = {c["claim_id"]: c for c in handoff["claims"]}
    evidence = {e["evidence_id"]: e for e in handoff["evidence"]}
    require(doc.get("schema_version") == SCHEMA_VERSION, "schema_version")
    require(doc.get("inspection_id") == handoff["inspection_id"], "inspection_mismatch")
    require(doc.get("assessment_revision") == handoff["assessment_revision"], "revision_mismatch")
    require(isinstance(doc.get("segments"), list) and doc["segments"], "empty_storyboard")
    segment_ids = set()
    used_claims = set()
    for segment in doc["segments"]:
        sid = identifier(segment.get("segment_id"), "segment_id")
        require(sid not in segment_ids, "duplicate_segment_id", sid)
        segment_ids.add(sid)
        require(isinstance(segment.get("narration"), str) and segment["narration"].strip(), "empty_narration", sid)
        cids = segment.get("claim_ids")
        require(isinstance(cids, list) and all(c in claims for c in cids), "unresolved_claim", sid)
        require(bool(cids) or segment.get("overview") is True, "empty_claim_ids", sid)
        used_claims.update(cids)
        eids = segment.get("required_evidence_ids")
        require(isinstance(eids, list) and all(e in evidence for e in eids), "unresolved_evidence", sid)
        for claim in (claims[c] for c in cids):
            # A claim cannot be narrated without the evidence declared by the adapter.
            require(all(e in eids for e in claim["evidence_ids"]), "claim_evidence_omitted", claim["claim_id"])
            for condition in claim["conditions"] + claim["limitations"]:
                require(condition in segment["narration"] or condition in segment.get("on_screen_labels", []), "qualification_omitted", sid)
        require(isinstance(segment.get("shot_requests"), list) and segment["shot_requests"], "missing_shot_requests", sid)
        for shot in segment["shot_requests"]:
            identifier(shot.get("shot_id"), "shot_id")
            require(isinstance(shot.get("visual_goal"), str) and shot["visual_goal"], "missing_visual_goal", sid)
            require(finite(shot.get("candidate_budget"), "candidate_budget") > 0, "invalid_candidate_budget")
            require(finite(shot.get("duration_seconds"), "duration_seconds") > 0, "invalid_duration")
    required = {c["claim_id"] for c in handoff["claims"] if c.get("priority") in {"report_focus", "mandatory_limitation"}}
    require(required <= used_claims, "required_claim_omitted", canonical(sorted(required - used_claims)))
    return doc


def validate_storyboard_v2(doc: dict, handoff: dict) -> dict:
    """Storyboard schema 2.0: segments embed director shots with claim-bound sentences.

    The v2 contract checks structure and claim binding. Fact verification
    (number provenance, banned vocabulary, trend lock) is the verifier's job
    and runs again before rendering; this layer stays fail-closed on shape.
    """
    from .director import CHAPTERS, VISUAL_TYPES
    validate_handoff(handoff)
    claims = {c["claim_id"]: c for c in handoff["claims"]}
    evidence = {e["evidence_id"]: e for e in handoff["evidence"]}
    require(doc.get("schema_version") == STORYBOARD_SCHEMA_V2, "schema_version")
    require(doc.get("inspection_id") == handoff["inspection_id"], "inspection_mismatch")
    require(doc.get("assessment_revision") == handoff["assessment_revision"], "revision_mismatch")
    require(isinstance(doc.get("segments"), list) and doc["segments"], "empty_storyboard")
    segment_ids, shot_ids, used_claims = set(), set(), set()
    for segment in doc["segments"]:
        sid = identifier(segment.get("segment_id"), "segment_id")
        require(sid not in segment_ids, "duplicate_segment_id", sid)
        segment_ids.add(sid)
        require(segment.get("chapter") in CHAPTERS, "invalid_chapter", sid)
        cids = segment.get("claim_ids")
        require(isinstance(cids, list) and cids and all(c in claims for c in cids), "unresolved_claim", sid)
        used_claims.update(cids)
        eids = segment.get("required_evidence_ids")
        require(isinstance(eids, list) and all(e in evidence for e in eids), "unresolved_evidence", sid)
        shots = segment.get("shots")
        require(isinstance(shots, list) and shots, "missing_shots", sid)
        bound = set()
        for shot in shots:
            shid = identifier(shot.get("shot_id"), "shot_id")
            require(shid not in shot_ids, "duplicate_shot_id", shid)
            shot_ids.add(shid)
            duration = finite(shot.get("duration_seconds"), "duration_seconds")
            require(0.5 <= duration <= 8.0, "invalid_duration", shid)
            require(shot.get("visual_type") in VISUAL_TYPES, "invalid_visual_type", shid)
            require(isinstance(shot.get("evidence_ids"), list) and all(e in evidence for e in shot["evidence_ids"]), "unresolved_evidence", shid)
            sentences = shot.get("narration_sentences")
            require(isinstance(sentences, list) and sentences, "empty_narration", shid)
            for sentence in sentences:
                require(isinstance(sentence.get("text"), str) and sentence["text"].strip(), "empty_narration", shid)
                scids = sentence.get("claim_ids")
                require(isinstance(scids, list) and scids and all(c in claims for c in scids), "sentence_without_claim", shid)
                bound.update(scids)
            subtitle = shot.get("subtitle")
            require(isinstance(subtitle, dict) and isinstance(subtitle.get("text"), str), "invalid_subtitle", shid)
            require(subtitle.get("sync") == "sentence_level", "invalid_subtitle", shid)
            value = shot.get("on_screen_value")
            if value is not None:
                require(isinstance(value.get("text"), str) and value["text"].strip(), "invalid_on_screen_value", shid)
                require(value.get("source_claim") in claims, "unresolved_claim", shid)
                bound.add(value["source_claim"])
            require(isinstance(shot.get("labels"), list) and all(isinstance(x, str) for x in shot["labels"]), "invalid_labels", shid)
        require(set(cids) <= bound, "claim_not_bound_to_shot", sid)
        shot_evidence = {i for s in shots for i in s["evidence_ids"]}
        require(all(e in shot_evidence for c in cids for e in claims[c]["evidence_ids"]), "claim_evidence_omitted", sid)
    require(any(s.get("chapter") == "appendix" for s in doc["segments"]), "appendix_missing")
    required = {c["claim_id"] for c in handoff["claims"] if c.get("priority") in {"report_focus", "mandatory_limitation"}}
    require(required <= used_claims, "required_claim_omitted", canonical(sorted(required - used_claims)))
    return doc


def handoff_from_reports(reports: list[dict], asset_root: str | Path) -> dict:
    from .handoff import export_handoff
    return export_handoff(reports, asset_root)
