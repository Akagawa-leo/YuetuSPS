"""Deterministic P1 report and status builder (no model, no external reads)."""

from __future__ import annotations

from datetime import datetime, timezone

from .contracts import (
    REPORT_SCHEMA_VERSION,
    assessment_id as make_assessment_id,
    input_hash,
    validate_report,
    validate_status,
    versions,
)
from .history import analyze_history, category_group, coverage_state, infer_wall
from .references import integrate_references, load_reference_seed
from .outlook import build_future_risk, build_overall_analysis
from .rules import evaluate_rules
from .report_context import reference_excerpts
from .formal_retrieval import build_formal_clause_context, formal_context_key


def utc_now() -> str:
    return (
        datetime.now(timezone.utc)
        .isoformat(timespec="seconds")
        .replace("+00:00", "Z")
    )


def _day_key(day: str, baseline_day: str) -> str:
    return "baseline" if day == baseline_day else "review"


def _fact(obs: dict) -> dict:
    return {
        "id": obs["id"],
        "task": obs["task"],
        "day": obs["day"],
        "capturedSec": obs["capturedSec"],
        "stoppedSec": obs["stoppedSec"],
        "frame": obs["frame"],
        "camera": obs["camera"],
        "category": obs["category"],
        "category_group": category_group(obs["category"]),
        "archive": obs["archive"],
        "decision": obs["decision"],
        "source": obs["source"],
        "wall": obs["wall"],
        "wall_inferred": infer_wall(obs),
        "xM": obs["xM"],
        "yM": obs["yM"],
        "zM": obs["zM"],
        "confidence": obs["confidence"],
        "lengthMm": obs["lengthMm"],
        "widthMm": obs["widthMm"],
        "areaCm2": obs["areaCm2"],
        "coverage": obs["coverage"],
        "coverage_state": coverage_state(obs),
        "coverage_evidence": obs["coverage_evidence"],
        "missingReason": obs["missingReason"],
        "photo": obs["photo"],
        "stop_id": obs["stop_id"],
        "calibration_version": obs["calibration_version"],
        "length_error_mm": obs["length_error_mm"],
        "width_error_mm": obs["width_error_mm"],
        "area_error_cm2": obs["area_error_cm2"],
        "camera_status": obs["camera_status"],
    }


def _followup_actions(analysis: dict, missing: list[dict], extra: list[str] | tuple = ()) -> list[str]:
    actions: list[str] = []

    def add(text: str):
        if text not in actions:
            actions.append(text)

    if analysis["pending_review"]:
        add("人工复核未归入档案的 review 观测，确认档案归属后再比较；复核前不作为历史事实。")

    codes = {gap["code"] for gap in missing}
    mapping = [
        ("task_state_unknown", "确认当日巡检任务是否完成并补录已完成任务记录。"),
        ("task_state_unconfirmed", "确认观测所属任务是否已完成并补录任务状态。"),
        ("task_not_completed", "完成或重跑当日巡检任务后再研判。"),
        ("task_failed", "排查任务失败原因并重跑当日巡检任务。"),
        ("not_detected_unverified", "补充目标区域覆盖确认与检测有效性证据，确认后方可写未检出。"),
        ("archive_association_paused", "人工复核档案归属、墙面、类别与位置冲突，暂停自动比较。"),
        ("wall_unknown", "补充墙面或覆盖证据以确认同一病害。"),
        ("baseline_observation_missing", "补充基准日档案观测或确认任务覆盖后再比较。"),
        ("review_observation_missing", "补充复查日档案观测或确认任务覆盖后再比较。"),
        ("coverage_unknown", "补充目标区域覆盖证据；无覆盖证据不得判未检出或确定变化。"),
        ("coverage_partial", "在完整覆盖条件下复拍，partial 观测不用于确定变化。"),
        ("coverage_mismatch", "在相同镜头与一致覆盖标记下复拍后再比较。"),
        ("camera_status_invalid", "检查相机状态并在有效采集条件下复拍。"),
        ("photo_reference_missing", "核对并恢复原图引用；无法核对时只显示已有一张，不伪造关联。"),
        ("calibration_unknown", "补录标定版本后再进行变化判读。"),
        ("calibration_mismatch", "统一标定版本后再进行比较。"),
        ("length_missing", "补测裂缝长度并记录单位、测量方法与误差。"),
        ("area_missing", "补测渗水面积并记录单位、测量方法与误差。"),
        ("width_unavailable", "如条件允许，补充记录宽度等补充测量（未记录保持 null）。"),
        ("measurement_error_unknown", "补录测量误差或误差评估说明。"),
        ("trend_conditions_not_configured", "完成误差评估并配置经验证的变化容差与测试夹具条件；此前仅保留原始记录值与差值。"),
    ]
    for code, action in mapping:
        if code in codes:
            add(action)

    for key in ("baseline", "review"):
        finding = analysis["by_day"][
            analysis["baseline_day"] if key == "baseline" else analysis["review_day"]
        ]
        if finding["observation_status"] == "not_detected":
            add("对已确认覆盖且有效识别但未检出的日期安排复查；未检出不等于已修复。")
    for action in extra:
        add(action)
    return actions


def _sources() -> list[dict]:
    return [
        {"type": "snapshot", "ref": "input.json", "description": "已校验的输入快照"},
        {
            "type": "rule_bundle",
            "ref": f"rules:{versions()['rules']}",
            "description": "内置确定性证据缺口规则；未引用任何外部知识条款或模型",
        },
    ]


def build_report(
    request: dict,
    *,
    reference: dict | None = None,
    generated_at: str | None = None,
    formal_clause_options: dict | None = None,
) -> tuple[dict, dict]:
    """Return ``(report, status)`` for a validated, normalized request."""
    if reference is None:
        reference = load_reference_seed()
    analysis = analyze_history(request)
    reference_integration = integrate_references(reference, analysis)
    baseline_day = request["baseline_day"]
    review_day = request["review_day"]
    pending_review = sorted(analysis["pending_review"], key=lambda obs: (obs["day"], obs["id"]))
    active = sorted(analysis["active"], key=lambda obs: (obs["day"], obs["id"]))

    observed_facts = [_fact(obs) for obs in active]
    pending_entries = []
    for obs in pending_review:
        fact = _fact(obs)
        fact["reason"] = "review_not_assigned_to_archive"
        pending_entries.append(fact)

    day_findings = {}
    for key, day in (("baseline", baseline_day), ("review", review_day)):
        info = analysis["by_day"][day]
        day_findings[key] = {
            "day": day,
            "execution": info["execution"],
            "observation_status": info["observation_status"],
            "observation_ids": info["observation_ids"],
            "task_states": info["task_states"],
        }

    missing_evidence = list(analysis["missing_evidence"]) + list(
        reference_integration["missing_evidence"]
    )
    rules = evaluate_rules(request, analysis)
    blocking_gaps = [gap for gap in missing_evidence if gap.get("blocking")]

    if analysis["has_conflict"] or pending_review:
        status_value = "needs_review"
    elif blocking_gaps:
        status_value = "partial"
    else:
        status_value = "complete"

    notes = [
        "本报告为 P1 离线确定性简报，不含模型推断、正式条文评级或结构安全结论。",
        "原始差值为记录值的算术差，不自动解释为增长、稳定或修复。",
        "总体分析与未来风险分支由当前档案证据和规则结果确定性生成；未来风险为条件性情景，不是概率预测、物理模拟或工程处置建议。",
    ]
    if request["fixture"]:
        notes.append(
            "输入已显式标记为测试夹具（fixture）：其中配置的容差比较仅用于流程验证，不代表工程标定或正式结论。"
        )
    if reference["status"] == "loaded":
        notes.append(
            "参考知识种子仅作未验证参考背景、缺证提示与复检建议；不构成确认成因、"
            "正式条文引用、评级或自动修复建议。"
        )
    else:
        notes.append("参考知识种子不可用；本次仅输出基础证据缺口简报。")

    reference_meta = reference.get("meta")
    knowledge = reference_excerpts(observed_facts)
    knowledge_key = 'lexical-reference-v1:' + knowledge.get('corpus_hash', knowledge['status'])
    options = dict(formal_clause_options or {})
    formal_context = build_formal_clause_context(
        registry_path=options.get("registry_path"),
        as_of_date=options.get("as_of_date"),
        scope=options.get("scope"),
        category_groups=[fact["category_group"] for fact in observed_facts],
    )
    formal_key = formal_context_key(formal_context)
    versions_meta = versions(reference_meta, knowledge_key, formal_key)
    report = {
        "schema_version": REPORT_SCHEMA_VERSION,
        "assessment_id": make_assessment_id(request, reference_meta, knowledge_key, formal_key),
        "knowledge_references": knowledge,
        "formal_clause_context": formal_context,
        "experiment_id": request["experiment_id"],
        "archive_id": request["archive_id"],
        "baseline_day": baseline_day,
        "review_day": review_day,
        "fixture": request["fixture"],
        "observation_ids": [obs["id"] for obs in active],
        "observed_facts": observed_facts,
        "changes": analysis["changes"],
        "rule_results": rules,
        "candidate_causes": [],
        "candidate_causes_note": "P1 确定性简报不生成候选成因；后续候选解释必须列出支持、反证和待验证项。",
        "missing_evidence": missing_evidence,
        "followup_actions": _followup_actions(
            analysis, missing_evidence, reference_integration["followup_actions"]
        ),
        "sources": _sources() + reference_integration["sources"],
        "versions": versions_meta,
        "status": status_value,
        "pending_review": pending_entries,
        "day_findings": day_findings,
        "event_counts": analysis["event_counts"],
        "reference_seed": reference_integration["reference_seed"],
        "reference_context": reference_integration["reference_context"],
        "notes": notes,
        "generated_at": generated_at or utc_now(),
    }
    report["overall_analysis"] = build_overall_analysis(
        analysis=analysis,
        status=status_value,
        changes=report["changes"],
        missing_evidence=missing_evidence,
        day_findings=day_findings,
        pending_review=pending_entries,
        fixture=request["fixture"],
        reference_status=reference["status"],
    )
    report["future_risk"] = build_future_risk(
        analysis=analysis,
        status=status_value,
        changes=report["changes"],
        missing_evidence=missing_evidence,
        day_findings=day_findings,
        overall=report["overall_analysis"],
    )
    validate_report(report)

    task_states = {}
    task_summary = {}
    for key, day in (("baseline", baseline_day), ("review", review_day)):
        info = analysis["by_day"][day]
        task_states[day] = [
            {"task_id": task["task_id"], "state": task["state"]} for task in info["task_states"]
        ]
        task_summary[day] = info["execution"]

    status = {
        "schema_version": REPORT_SCHEMA_VERSION,
        "assessment_id": report["assessment_id"],
        "experiment_id": request["experiment_id"],
        "archive_id": request["archive_id"],
        "baseline_day": baseline_day,
        "review_day": review_day,
        "report_status": status_value,
        "task_states": task_states,
        "task_state_summary": task_summary,
        "input_hash": input_hash(request),
        "versions": versions_meta,
        "generated_at": report["generated_at"],
    }
    validate_status(status)
    return report, status
