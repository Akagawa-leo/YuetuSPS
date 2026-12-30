"""Deterministic first-version planner with strict, machine-checkable facts.

An optional semantic planner may be added later; this baseline does not pretend
to call an LLM. All professional sentences are copied from frozen claims.
"""
from __future__ import annotations

from .contracts import PLANNER_VERSION, SCHEMA_VERSION, digest, validate_handoff, validate_storyboard


def _duration(text: str) -> float:
    # Planning estimate only. Final timing must use actual audio duration.
    return min(28.0, max(5.0, 2.0 + len(text) / 4.5))


def apply_qualifications(narration: str, claims: list[dict]) -> str:
    """Keep conditions and limitations visible in every spoken segment."""
    text = narration.strip()
    if text and text[-1] not in "。！？!?":
        text += "。"
    for claim in claims:
        for qualification in claim["conditions"] + claim["limitations"]:
            clean = qualification.rstrip("。")
            if clean and clean not in text:
                text += " " + clean + "。"
    return text


def overview_segment(handoff: dict) -> dict:
    summary = handoff["summary"]
    overview = f"本次为{handoff['as_of_sim_time']}的仿真巡检记录简报，共载入 {summary['observation_count']} 条所选档案观测。覆盖状态为{summary['coverage_status']}，统计不代表整条路线。"
    return {
        "segment_id": "S001", "narration": overview, "claim_ids": [], "required_evidence_ids": [], "overview": True,
        "visual_goal": "交代仿真巡检范围与统计口径", "target_ref": None,
        "shot_requests": [{"shot_id": "SHOT-S001-01", "semantic_role": "route_overview", "visual_goal": "交代仿真巡检范围与统计口径", "source_preferences": [], "scene_time": handoff["as_of_sim_time"], "target": None, "view_constraints": {"wide": True}, "duration_seconds": 6.0, "duration": None, "candidate_budget": 3, "required_labels": ["示意演示"], "capture_mode": "overview_without_hidden_targets", "allow_new_measurement": False}],
        "estimated_duration": _duration(overview), "avatar_layout": "opening_fullscreen_then_picture_in_picture", "on_screen_labels": _labels(handoff, []),
    }


def claim_segment(handoff: dict, segment_id: str, claims: list[dict], narration: str, visual_goal: str) -> dict:
    evidence = {e["evidence_id"]: e for e in handoff["evidence"]}
    eids = list(dict.fromkeys(eid for claim in claims for eid in claim["evidence_ids"]))
    linked = [evidence[eid] for eid in eids]
    kinds = {claim["type"] for claim in claims}
    if "historical_change" in kinds:
        role = "historical_comparison"
    elif "recommendation" in kinds:
        role = "review_checklist"
    else:
        role = "observation_detail"
    uncertainty_markers = ("不可比", "不判", "不能", "未知", "不足", "未判定", "无法", "未记录")
    text = narration.strip()
    for claim in claims:
        if claim.get("status") == "unknown" and not any(marker in text for marker in uncertainty_markers):
            text += " " + claim["text"]
    text = apply_qualifications(text, claims)
    shot_request = _shot(segment_id, linked, role=role)
    shot_request["visual_goal"] = visual_goal
    return {
        "segment_id": segment_id, "narration": text, "claim_ids": [c["claim_id"] for c in claims],
        "required_evidence_ids": eids, "visual_goal": visual_goal,
        "target_ref": claims[0]["defect_id"] if len({c["defect_id"] for c in claims}) == 1 else None,
        "shot_requests": [shot_request], "estimated_duration": _duration(text),
        "avatar_layout": "picture_in_picture", "on_screen_labels": _labels(handoff, claims),
    }


def assemble_storyboard(handoff: dict, target_duration_seconds: float, segments: list[dict], planner: dict, capabilities: dict | None = None) -> dict:
    doc = {
        "schema_version": SCHEMA_VERSION, "inspection_id": handoff["inspection_id"], "assessment_revision": handoff["assessment_revision"],
        "handoff_hash": digest(handoff), "planner": planner,
        "target_duration_seconds": target_duration_seconds,
        "estimated_duration_seconds": sum(s["estimated_duration"] for s in segments),
        "timing_basis": "estimate_only_replace_with_audio",
        "capabilities": capabilities or {"unity": "not_connected", "avatar": "not_connected"}, "segments": segments,
        "safety": {"risk_rating_allowed": False, "simulation_truth_allowed": False, "professional_text_source": "frozen_claims_only", "source_mismatch": "reject"},
    }
    return validate_storyboard(doc, handoff)


def _labels(handoff: dict, claims: list[dict]) -> list[str]:
    labels = [handoff["disclosure"], "无工程安全评级"]
    for claim in claims:
        labels.extend(claim["limitations"] + claim["conditions"])
    return list(dict.fromkeys(labels))


def _shot(segment_id: str, evidence: list[dict], *, role: str = "observation_detail") -> dict:
    target = None
    preferences = []
    for e in evidence:
        if e.get("media_ref"):
            preferences.append({"source_kind": e["kind"], "evidence_ids": [e["evidence_id"]]})
        if target is None and e.get("world_position"):
            target = {"observation_id": e["observation_id"], "defect_id": e["defect_id"], "world_position": e["world_position"], "wall": e.get("wall"), "position_error_m": e["world_position"].get("position_error_m")}
    return {
        "shot_id": f"SHOT-{segment_id}-01", "semantic_role": role, "visual_goal": role,
        "source_preferences": preferences, "scene_time": evidence[0].get("sim_time") if evidence else None,
        "target": target, "view_constraints": {"angles_deg": [-25, 0, 25], "keep_target_visible": True, "same_pose_for_comparison": role == "historical_comparison"},
        "duration": None, "duration_seconds": 6.0, "candidate_budget": 4,
        "required_labels": [e["source_label"] for e in evidence],
        "capture_mode": "observation_driven_illustration_only_until_snapshot_verified",
        "allow_new_measurement": False,
    }


def _v11_plan(handoff, target, capabilities):
    """Three chapters with concise narration; complete report text remains on cards."""
    segments, used = [], set()
    claims = handoff["claims"]
    evidence = {item["evidence_id"]: item for item in handoff["evidence"]}

    def add(group, narration, goal, chapter, *, card=None, highlight=None):
        sid = f"S{len(segments) + 1:03d}"
        linked = [evidence[eid] for eid in dict.fromkeys(eid for c in group for eid in c["evidence_ids"])]
        role = "review_checklist" if chapter == "overall" else ("risk_review" if chapter == "risk" else "historical_comparison")
        shot = _shot(sid, linked, role=role)
        shot["visual_goal"] = goal
        narration = narration.strip()
        if not narration.endswith(("。", "！", "？")):
            narration += "。"
        segment = {
            "segment_id": sid, "narration": narration, "claim_ids": [c["claim_id"] for c in group],
            "required_evidence_ids": list(dict.fromkeys(eid for c in group for eid in c["evidence_ids"])),
            "visual_goal": goal, "target_ref": group[0]["defect_id"], "chapter": chapter,
            "shot_requests": [shot], "estimated_duration": _duration(narration),
            "avatar_layout": "picture_in_picture", "on_screen_labels": _labels(handoff, group),
        }
        if card:
            segment["report_card"] = card
            segment["report_boundary"] = group[0]["limitations"][-1]
        if highlight:
            segment["detail_highlight"] = highlight
        segments.append(segment)
        used.update(segment["claim_ids"])

    overall = [c for c in claims if c.get("report_card", {}).get("section") == "overall"]
    guidance = [c for c in claims if c["type"] == "recommendation"]
    if overall:
        card = overall[0]["report_card"]
        add(overall + guidance, card["rows"][0][1] + " " + card["rows"][1][1],
            "总体分析与优先补查", "overall", card=card)
    changes = [c for c in claims if c["type"] == "historical_change" and c["priority"] != "optional"]
    observations = [c for c in claims if c["type"] == "observation" and c["claim_id"] not in used]
    if changes:
        for change in changes:
            paired = [o for o in observations if set(o["evidence_ids"]) <= set(change["evidence_ids"])]
            add([change] + paired, change["text"], "两期原图与对比边界", "detail", highlight=change["text"])
    else:
        observations += [o for o in claims if o["type"] == "observation"]
    remaining = [o for o in observations if o["claim_id"] not in used]
    if remaining:
        add(remaining, remaining[0]["text"], "档案观测与边界", "detail")
    risks = [c for c in claims if c.get("report_card", {}).get("section") == "risk"]
    for i, risk in enumerate(risks):
        card = risk["report_card"]
        suffix = " 以上为条件性分析，不是概率预测或工程安全结论。" if i == 0 else ""
        add([risk], card["title"] + "：" + risk["text"] + suffix,
            "条件性未来风险", "risk", card=card)
    return assemble_storyboard(handoff, target, segments, {
        "version": PLANNER_VERSION, "mode": "v11_three_part", "llm_used": False,
        "narration_policy": "frozen report text; full rows and qualifications remain visible on cards",
    }, capabilities)


def _v2_plan(handoff, target, capabilities):
    """Director v2: fixed 8-chapter template, shot-level storyboard, verifier-gated.

    Any contract or verification failure falls back to the proven v1.1 layout
    rather than rendering a suspect film.
    """
    from .director import direct
    from .verifier import verify_storyboard
    try:
        doc = direct(handoff, target_duration_seconds=target, capabilities=capabilities)
        report = verify_storyboard(doc, handoff)
        doc["planner"]["verifier"] = report
        return doc
    except Exception as exc:  # fail-closed: legacy template, never a broken v2 film
        legacy = _v11_plan(handoff, target, capabilities)
        legacy["planner"].update({"fallback_from": "v2_director", "fallback_reason": getattr(exc, "code", type(exc).__name__), "fallback_detail": str(exc)[:300]})
        return legacy


def plan(handoff: dict, *, target_duration_seconds: float = 90, capabilities: dict | None = None) -> dict:
    validate_handoff(handoff)
    if not 20 <= target_duration_seconds <= 600:
        raise ValueError("target duration must be 20..600 seconds")
    if any(c.get("report_card") for c in handoff["claims"]):
        return _v2_plan(handoff, target_duration_seconds, capabilities)
    segments = [overview_segment(handoff)]
    order = sorted(handoff["claims"], key=lambda c: ({"report_focus": 0, "mandatory_limitation": 0, "optional": 2}[c["priority"]], c["claim_id"]))
    total = segments[0]["estimated_duration"]
    for claim in order:
        narration = claim["text"].rstrip("。") + "。" + "".join(" " + q.rstrip("。") + "。" for q in claim["conditions"] + claim["limitations"] if q.rstrip("。") not in claim["text"])
        duration = _duration(narration)
        # Mandatory limitation/focus claims take priority over optional sections.
        if total + duration > target_duration_seconds and claim["priority"] == "optional":
            continue
        sid = f"S{len(segments) + 1:03d}"
        visual_goal = {"observation": "显示对应原始巡检照片", "historical_change": "同屏显示两期原始照片及不可比状态", "recommendation": "显示待复查清单", "hypothesis": "仅显示有来源的候选示意", "scenario": "显示有版本的候选模拟", "rule_result": "显示规则状态", "unknown": "显示证据缺口"}[claim["type"]]
        segment = claim_segment(handoff, sid, [claim], narration, visual_goal)
        segments.append(segment)
        total += segment["estimated_duration"]
    return assemble_storyboard(handoff, target_duration_seconds, segments, {"version": PLANNER_VERSION, "mode": "deterministic_baseline", "llm_used": False}, capabilities)
