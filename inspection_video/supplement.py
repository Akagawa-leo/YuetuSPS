"""Bounded, auditable assessment gap requests; never self-answer professional gaps."""
from __future__ import annotations

from collections import Counter
from typing import Callable

from .contracts import atomic_json, digest, identifier, validate_handoff


def discover_gaps(handoff: dict) -> list[dict]:
    validate_handoff(handoff)
    requests = []
    evidence = {e["evidence_id"]: e for e in handoff["evidence"]}
    for claim in handoff["claims"]:
        eids = claim["evidence_ids"]
        if claim["type"] == "historical_change" and claim["status"] == "unknown":
            requests.append(_request(handoff, claim, "comparable_measurement", "专业历史变化说明", "measurement", "nonblocking", "补齐覆盖、标定和误差后由研判服务重新判断；视频模块不得改写结论。"))
        for eid in eids:
            item = evidence[eid]
            if not item.get("media_ref"):
                requests.append(_request(handoff, claim, "media_ref", "展示已记录观测", "inspection_image", "nonblocking", "查询原巡检档案；不能用其他病害替代。"))
            if item.get("world_position") is None:
                requests.append(_request(handoff, claim, "world_position", "解析拍摄目标", "localization", "nonblocking", "仅缺少展示定位时不重复专业研判。"))
    return _deduplicate(requests)


def _request(doc, claim, field, purpose, kind, level, reason):
    return {
        "request_id": "REQ-" + digest([doc["inspection_id"], doc["assessment_revision"], claim["claim_id"], field])[:20],
        "inspection_id": doc["inspection_id"], "assessment_revision": doc["assessment_revision"],
        "claim_id": claim["claim_id"], "defect_id": claim["defect_id"], "missing_field": field,
        "purpose": purpose, "requested_evidence_type": kind, "blocking_level": level, "reason": reason,
    }


def _deduplicate(requests):
    unique = {r["request_id"]: r for r in requests}
    return [unique[k] for k in sorted(unique)]


def route_request(request: dict) -> str:
    if request["requested_evidence_type"] in {"inspection_image", "localization"}:
        return "archive_query"
    if request["requested_evidence_type"] == "followup_plan":
        return "existing_prevention_plan_or_unavailable"
    return "assessment_service"


def supplement(handoff: dict, responder: Callable[[dict], dict], *, max_rounds: int = 2, request_limit: int = 8) -> dict:
    """Call an injected real assessment adapter, not a model hidden in this package.

    A response may return a replacement handoff. Its revision and assessment
    hashes are checked, so stale claims cannot silently survive an update.
    """
    validate_handoff(handoff)
    if not 0 <= max_rounds <= 2 or not 0 <= request_limit <= 32:
        raise ValueError("max_rounds must be 0..2 and request_limit 0..32")
    current = handoff
    log = []
    attempted = set()
    for round_index in range(1, max_rounds + 1):
        gaps = [r for r in discover_gaps(current) if r["request_id"] not in attempted][:request_limit]
        if not gaps:
            break
        changed = False
        for request in gaps:
            attempted.add(request["request_id"])
            try:
                response = responder(request)
                status = response.get("status", "unavailable")
                if status not in {"accepted", "partial", "unavailable"}:
                    raise ValueError("invalid supplement response status")
                replacement = response.get("handoff")
                if replacement is not None:
                    validate_handoff(replacement)
                    if replacement["inspection_id"] != current["inspection_id"]:
                        raise ValueError("supplement inspection mismatch")
                    if replacement["assessment_revision"] == current["assessment_revision"]:
                        raise ValueError("supplement did not advance revision")
                    current = replacement
                    changed = True
                log.append({"round": round_index, "request": request, "route": route_request(request), "status": status, "new_revision": current["assessment_revision"], "remaining_missing_fields": response.get("remaining_missing_fields", [])})
            except Exception as exc:
                log.append({"round": round_index, "request": request, "route": route_request(request), "status": "unavailable", "reason": str(exc), "new_revision": current["assessment_revision"]})
        if not changed:
            break
    return {"handoff": current, "requests": log, "attempted_request_ids": sorted(attempted), "remaining_requests": discover_gaps(current), "degraded": bool(discover_gaps(current)), "max_rounds": max_rounds}
