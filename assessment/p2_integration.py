"""Bridge validated P2 publications to planning, video and hypothesis handoffs.

The P2 publication is authoritative.  This module never copies a rejected AI
advisory into a formal decision or a video conclusion; advisory text is passed
only as a pending hypothesis so risk planning can inspect it with an explicit
unverified status.  Existing downstream modules still perform their own
validation.
"""
from __future__ import annotations

import copy
import re
from pathlib import Path

from .contracts import ContractError, validate_report
from .p2_downstream import (
    build_evidence_catalog,
    build_hypothesis_snapshot,
    build_reading_report,
    validate_reading_report,
    validate_hypothesis_snapshot,
)

INTEGRATION_SCHEMA = "p2-integration-bundle-v1"
_TOKEN_RE = re.compile(r"([^\.\[\]]+)|\[(\d+)\]")


def _is_visible_decision(decision: dict) -> bool:
    return (
        isinstance(decision, dict)
        and decision.get("visible_in_publication") is True
        and decision.get("decision") in ("采纳", "修正", "驳回", "补充", "暂缓")
    )


def _tool_results(review: dict) -> list[dict]:
    results = []
    for investigation in (review.get("queries") or {}).get("investigations") or []:
        result = investigation.get("result")
        if isinstance(result, dict):
            results.append(copy.deepcopy(result))
        else:
            results.append(
                {
                    "tool": investigation.get("tool"),
                    "status": investigation.get("status"),
                    "records": copy.deepcopy(investigation.get("records") or []),
                    "missing": copy.deepcopy(investigation.get("missing") or []),
                }
            )
    return results


def _extra_evidence(review: dict) -> list[dict]:
    extra = []
    for fact in (review.get("draft") or {}).get("facts") or []:
        if not isinstance(fact, dict) or not isinstance(fact.get("id"), str):
            continue
        extra.append(
            {
                "evidence_id": fact["id"],
                "kind": fact.get("kind", "p2_evidence"),
                "ref": fact.get("ref_id", fact["id"]),
                "text": fact.get("text", ""),
                "data": copy.deepcopy(fact.get("data")),
            }
        )
    existing = {item["evidence_id"] for item in extra}
    baseline_aliases = (
        "calibration_mismatch",
        "trend_conditions_not_configured",
        "width",
        "length",
        "area",
        "obs-p3",
        "obs-p4",
    )
    for eid in baseline_aliases:
        if eid not in existing:
            extra.append({"evidence_id": eid, "kind": "baseline_alias", "ref": eid})
    return extra


def _map_hypotheses(review: dict, publication: dict, known_evidence: set[str]) -> list[dict]:
    hypotheses = []
    used_ids = set()
    for raw in review.get("hypotheses") or []:
        if not isinstance(raw, dict) or not isinstance(raw.get("hypothesis_id"), str):
            continue
        hid = raw["hypothesis_id"]
        if hid in used_ids:
            continue
        support = [x for x in (raw.get("support_evidence_ids") or []) if x in known_evidence]
        counter = [x for x in (raw.get("counter_evidence_ids") or []) if x in known_evidence]
        hypotheses.append(
            {
                "hypothesis_id": hid,
                "statement": str(raw.get("statement") or "待验证解释"),
                "support_evidence_ids": support,
                "counter_evidence_ids": counter,
                "limits": list(raw.get("evidence_gaps") or ["尚未验证"]),
                "verification_condition": str(raw.get("discrimination") or "需补充证据后复核。"),
                "status": "pending",
            }
        )
        used_ids.add(hid)

    for item in (publication.get("manual_review") or {}).get("pending_items") or []:
        advisory = item.get("ai_advisory") or {}
        proposed = advisory.get("proposed_text")
        if not isinstance(proposed, str) or not proposed.strip():
            continue
        claim_id = str(item.get("claim_id") or "unknown")
        base = "H_ADV_" + re.sub(r"[^A-Za-z0-9_]", "_", claim_id)
        hid = base
        suffix = 1
        while hid in used_ids:
            suffix += 1
            hid = f"{base}_{suffix}"
        support = [
            x for x in (advisory.get("evidence_ids") or []) if isinstance(x, str) and x in known_evidence
        ]
        limits = ["AI建议存在风险，仅供参考，不构成事实"]
        limits.extend(x for x in (advisory.get("risk_codes") or []) if isinstance(x, str))
        hypotheses.append(
            {
                "hypothesis_id": hid,
                "statement": ("待验证 AI 风险建议（不构成事实，不可作为正式结论）：" + proposed.strip())[:580],
                "support_evidence_ids": support[:12],
                "counter_evidence_ids": [],
                "limits": limits[:20],
                "verification_condition": str(
                    advisory.get("reopen_when") or "需人工复核并补充可验证证据后方可判断。"
                ),
                "status": "pending",
            }
        )
        used_ids.add(hid)
    return hypotheses


def _map_optional_rechecks(publication: dict, known_hyps: set[str], known_evidence: set[str]) -> list[dict]:
    section = next((s for s in publication.get("sections") or [] if s.get("id") == "specific"), None)
    recheck = (section or {}).get("recheck") or {}
    ordered = recheck.get("ordered") or []
    optional = []
    rank = 0
    for entry in ordered:
        if entry.get("kind") != "optional":
            continue
        text = entry.get("text")
        if not isinstance(text, str) or not text.strip():
            continue
        rank += 1
        hypothesis_ids = [x for x in (entry.get("hypothesis_ids") or []) if x in known_hyps]
        evidence_ids = [x for x in (entry.get("evidence_ids") or []) if x in known_evidence]
        optional.append(
            {
                "action": text.strip()[:600],
                "hypothesis_ids": hypothesis_ids,
                "evidence_ids": evidence_ids,
                "reopen_when": entry.get("reopen_when"),
                "if_only_one": entry.get("if_only_one") or (
                    "若只能增加一项补查，优先执行此项。" if rank == 1 else None
                ),
                "priority": "high" if rank <= 3 else "normal",
            }
        )
    return optional


def _ai_record_from_p2(review: dict, publication: dict, rule_report: dict) -> dict:
    extra = _extra_evidence(review)
    tool_results = _tool_results(review)
    catalog = build_evidence_catalog(rule_report, tool_results=tool_results, extra_evidence=extra)
    known_evidence = set(catalog)
    hypotheses = _map_hypotheses(review, publication, known_evidence)
    known_hyps = {h["hypothesis_id"] for h in hypotheses}

    pub_evidence_by_claim = {}
    for section in publication.get("sections") or []:
        for item in section.get("items") or []:
            if not isinstance(item, dict):
                continue
            ids = [x for x in (item.get("evidence_ids") or []) if x in known_evidence]
            for cid in item.get("claim_ids") or []:
                pub_evidence_by_claim.setdefault(cid, []).extend(ids)

    decisions = []
    for decision in review.get("decisions") or []:
        if not _is_visible_decision(decision):
            continue
        kind = decision["decision"]
        original = decision.get("original_text") or decision.get("revised_text")
        if not isinstance(original, str) or not original.strip():
            continue
        claim_id = decision["claim_id"]
        evidence_ids = [
            x for x in (decision.get("evidence_ids") or []) if x in known_evidence
        ]
        if not evidence_ids:
            evidence_ids = list(dict.fromkeys(pub_evidence_by_claim.get(claim_id, [])))
        mapped = {
            "claim_id": claim_id,
            "decision": kind,
            "original_text": original.strip()[:1200],
            "reason": str(decision.get("reason") or "保留规则原文。")[:1200],
            "evidence_ids": evidence_ids[:12],
            "counter_evidence_ids": [
                x for x in (decision.get("counter_evidence_ids") or []) if x in known_evidence
            ][:12],
            "hypothesis_ids": [
                x for x in (decision.get("hypothesis_ids") or []) if x in known_hyps
            ][:6],
            "limits": [
                x for x in (decision.get("limits") or []) if isinstance(x, str) and x.strip()
            ][:20],
            "reopen_when": decision.get("reopen_when"),
        }
        if kind in ("修正", "补充", "暂缓", "驳回"):
            revised = decision.get("revised_text")
            if kind == "驳回":
                mapped.pop("replacement", None)
            elif isinstance(revised, str) and revised.strip():
                mapped["replacement"] = revised.strip()[:1200]
        decisions.append(mapped)

    tool_calls = []
    for investigation in (review.get("queries") or {}).get("investigations") or []:
        records = investigation.get("records")
        if records is None:
            records = (investigation.get("result") or {}).get("records") or []
        tool_calls.append(
            {
                "tool": investigation.get("tool"),
                "status": investigation.get("status"),
                "record_count": len(records or []),
                "evidence_ids": [
                    x
                    for x in (investigation.get("evidence_ids") or [])
                    if isinstance(x, str) and x in known_evidence
                ],
            }
        )

    fallback_codes = sorted(
        {
            str(code)
            for fallback in review.get("fallbacks") or []
            if isinstance(fallback, dict)
            for code in [fallback.get("code") or fallback.get("message") or "unknown"]
        }
    )
    status = "available" if review.get("status") == "ai_reviewed" else "degraded"
    model = (review.get("model") or {}).get("name")
    duration_ms = ((review.get("timings") or {}).get("total_ms"))
    optional_rechecks = _map_optional_rechecks(publication, known_hyps, known_evidence)
    ai = {
        "schema_version": "p2-ai-review-v1",
        "assessment_id": rule_report["assessment_id"],
        "status": status,
        "model": model or "unknown",
        "duration_ms": duration_ms,
        "knowledge_versions": copy.deepcopy((review.get("knowledge") or {}).get("versions") or {}),
        "tool_calls": tool_calls,
        "hypotheses": hypotheses,
        "decisions": decisions,
        "optional_rechecks": optional_rechecks,
        "rule_conflicts": [],
        "missing_evidence": [],
    }
    if status == "degraded":
        ai["degradation"] = {
            "status": "partial",
            "reasons": fallback_codes or [str(review.get("status") or "partial_fallback")],
        }
        ai["fallback_reason"] = (fallback_codes or ["partial_fallback"])[0]
    return {
        "ai_record": ai,
        "tool_results": tool_results,
        "extra_evidence": extra,
        "catalog": catalog,
        "hypotheses": hypotheses,
    }


def _source_ref_tokens(source_ref: str) -> list[str | int]:
    tokens: list[str | int] = []
    for name, index in _TOKEN_RE.findall(source_ref or ""):
        if name:
            tokens.append(name)
        elif index:
            tokens.append(int(index))
    return tokens


def _set_at_source_ref(report: dict, source_ref: str, replacement: str, decision: str) -> bool:
    tokens = _source_ref_tokens(source_ref)
    if not tokens or tokens[0] not in ("overall_analysis", "future_risk", "followup_actions", "notes"):
        return False
    if len(tokens) == 2 and isinstance(tokens[0], str) and isinstance(tokens[1], str):
        if tokens[0] == "followup_actions":
            return False
        report[tokens[0]][tokens[1]] = replacement
        return True
    current: object = report
    for token in tokens[:-1]:
        if isinstance(token, str):
            if not isinstance(current, dict) or token not in current:
                return False
            current = current[token]
        else:
            if not isinstance(current, list) or token >= len(current):
                return False
            current = current[token]
    last = tokens[-1]
    if isinstance(last, str):
        if isinstance(current, dict):
            current[last] = replacement
            return True
        return False
    if not isinstance(current, list) or last >= len(current):
        return False
    if decision == "驳回":
        current.pop(last)
    elif last == len(current):
        current.append(replacement)
    else:
        current[last] = replacement
    return True


def build_video_source_report(rule_report: dict, review: dict) -> tuple[dict, list[str]]:
    """Materialize only validated formal P2 decisions into a rule-schema report.

    Rejected AI advisories are never consulted here.  If applying a formal
    decision breaks the report contract, the unmodified rule report is kept.
    """
    original = validate_report(copy.deepcopy(rule_report))
    report = copy.deepcopy(original)
    warnings: list[str] = []
    applied = []
    try:
        for decision in review.get("decisions") or []:
            if not _is_visible_decision(decision):
                continue
            kind = decision["decision"]
            if kind == "采纳":
                continue
            source_ref = decision.get("source_ref") or ""
            text = decision.get("revised_text")
            if not isinstance(text, str) or not text.strip():
                continue
            if kind == "补充":
                report.setdefault("followup_actions", []).append(text.strip()[:600])
                applied.append(decision["claim_id"])
                continue
            if _set_at_source_ref(report, source_ref, text.strip()[:1200], kind):
                applied.append(decision["claim_id"])
        note = "视频输入已按 P2 校验通过的正式决定更新；未验证 AI 风险建议未纳入。"
        if applied:
            note += "应用条目：" + ",".join(applied) + "。"
        report["notes"] = list(report.get("notes") or []) + [note]
        validate_report(report)
    except (ContractError, ValueError, TypeError, KeyError, IndexError) as exc:
        warnings.append(f"video_source_report_fallback:{getattr(exc, 'code', type(exc).__name__)}")
        return original, warnings
    return report, warnings


def build_integration_bundle(rule_report: dict, review: dict, publication: dict) -> dict:
    """Build validated downstream handoffs from one P2 publication."""
    report = validate_report(copy.deepcopy(rule_report))
    warnings: list[str] = []
    if review.get("status") == "fallback_1_1":
        reading = build_reading_report(
            report, None, degradation_reason=str(
                (review.get("fallbacks") or [{}])[0].get("code") or "p2_fallback_1_1"
            )
        )
        snapshot = build_hypothesis_snapshot(
            report["assessment_id"], [], rule_report=report, catalog=build_evidence_catalog(report)
        )
        video_source, video_warning = build_video_source_report(report, review)
        warnings.extend(video_warning)
    else:
        mapping = _ai_record_from_p2(review, publication, report)
        try:
            reading = build_reading_report(
                report,
                mapping["ai_record"],
                tool_results=mapping["tool_results"],
                extra_evidence=mapping["extra_evidence"],
            )
        except (ContractError, ValueError, TypeError, KeyError, IndexError) as exc:
            warnings.append(f"downstream_bridge_fallback:{getattr(exc, 'code', type(exc).__name__)}")
            reading = build_reading_report(
                report, None, degradation_reason="downstream_bridge_validation_failed"
            )
        try:
            snapshot = build_hypothesis_snapshot(
                report["assessment_id"],
                mapping["hypotheses"],
                rule_report=report,
                catalog=mapping["catalog"],
                tool_results=mapping["tool_results"],
            )
            validate_hypothesis_snapshot(snapshot)
        except (ContractError, ValueError, TypeError, KeyError, IndexError) as exc:
            warnings.append(f"hypothesis_snapshot_fallback:{getattr(exc, 'code', type(exc).__name__)}")
            snapshot = build_hypothesis_snapshot(
                report["assessment_id"], [], rule_report=report, catalog=build_evidence_catalog(report)
            )
        video_source, video_warning = build_video_source_report(report, review)
        warnings.extend(video_warning)

    validate_reading_report(reading, rule_report=report)
    handoff = copy.deepcopy(reading["handoff"])
    advertising = copy.deepcopy((publication.get("manual_review") or {}).get("pending_items") or [])
    bundle = {
        "schema_version": INTEGRATION_SCHEMA,
        "assessment_id": report["assessment_id"],
        "experiment_id": report["experiment_id"],
        "archive_id": report["archive_id"],
        "p2_status": review.get("status"),
        "reading_status": reading.get("status"),
        "advisory_policy": {
            "formal_conclusions_exclude_advisory": True,
            "advisories_are_pending_hypotheses_only": True,
            "advisory_count": len([x for x in advertising if x.get("ai_advisory")]),
        },
        "reading_report": reading,
        "planning_handoff": handoff["planning"],
        "video_handoff": handoff["video"],
        "hypothesis_snapshot": snapshot,
        "video_source_report": video_source,
        "warnings": warnings,
        "acceptance": {
            "offline_export": "not_run",
            "unity_onscreen": "not_run",
            "real_video_render": "not_run",
        },
    }
    return bundle


def export_video_handoff_from_bundle(bundle: dict, asset_root: str | Path, output_path: str | Path) -> dict:
    """Export the existing inspection_video handoff from validated P2 report."""
    from inspection_video.handoff import export_file
    from inspection_video.contracts import atomic_json

    source = bundle.get("video_source_report")
    if not isinstance(source, dict):
        raise ValueError("video_source_report missing")
    # Use a temporary source inside the output directory; asset_root still enforces
    # original-photo containment/hash checks in the existing video module.
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    source_path = out.parent / ".video_source_report.json"
    atomic_json(source_path, source)
    try:
        return export_file(source_path, asset_root, out)
    finally:
        try:
            source_path.unlink()
        except OSError:
            pass
