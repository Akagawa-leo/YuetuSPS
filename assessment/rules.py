"""Deterministic P1 evidence-gap rules (no external clauses or knowledge files).

Every rule reports one of the four required states:
  applicable_satisfied       applicable and satisfied
  applicable_not_satisfied   applicable but not satisfied
  not_applicable             not applicable
  insufficient_evidence      applicable but evidence is missing (fail closed)

These rules only reference the input snapshot; they never read a knowledge
directory, evaluation files or the wider project tree.
"""

from __future__ import annotations

from .contracts import RULES_VERSION
from .history import category_group, coverage_state, camera_status_valid

STATE_SATISFIED = "applicable_satisfied"
STATE_NOT_SATISFIED = "applicable_not_satisfied"
STATE_NOT_APPLICABLE = "not_applicable"
STATE_MISSING = "insufficient_evidence"


def _rule(rule_id: str, title: str, state: str, message: str, evidence: dict, *, day=None) -> dict:
    entry = {
        "rule_id": rule_id,
        "version": RULES_VERSION,
        "title": title,
        "state": state,
        "message": message,
        "evidence": evidence,
        "references": [
            {"type": "rule", "ref": f"{RULES_VERSION}:{rule_id}"},
            {"type": "snapshot", "ref": "input.json"},
        ],
    }
    if day is not None:
        entry["day"] = day
    return entry


def _primary_metric(request: dict, analysis: dict):
    base = analysis["baseline_obs"]
    review = analysis["review_obs"]
    group = None
    if base:
        group = category_group(base["category"])
    elif review:
        group = category_group(review["category"])
    if not group:
        active = analysis["active"]
        if active:
            group = category_group(active[0]["category"])
    if group == "water":
        metric = "area"
        field = "areaCm2"
        tolerance_field = "tolerance_area_cm2"
    else:
        metric = "length"
        field = "lengthMm"
        tolerance_field = "tolerance_length_mm"
    change = next((item for item in analysis["changes"] if item["metric"] == metric), None)
    return group, metric, field, tolerance_field, change


def evaluate_rules(request: dict, analysis: dict) -> list[dict]:
    rules: list[dict] = []
    baseline_day = request["baseline_day"]
    review_day = request["review_day"]
    base = analysis["baseline_obs"]
    review = analysis["review_obs"]
    association = analysis["association"]

    # 1. Task execution, per day (task state is separate from report status).
    for day in (baseline_day, review_day):
        info = analysis["by_day"][day]
        execution = info["execution"]
        evidence = {"execution": execution, "tasks": info["task_states"]}
        if execution == "done":
            state = STATE_SATISFIED
            message = "当日任务状态为 done。"
        elif execution in {"not_completed", "failed"}:
            state = STATE_NOT_SATISFIED
            message = "当日任务未完成或失败。"
        else:
            state = STATE_MISSING
            message = "当日缺少已完成任务记录，执行状态未知。"
        rules.append(
            _rule(
                "RULE-TASK-EXECUTION",
                "巡检任务是否执行",
                state,
                message,
                evidence,
                day=day,
            )
        )

    # 2. Archive/defect association.
    assoc_evidence = {
        "status": association["status"],
        "reasons": association["reasons"],
        "wall": association["wall"],
        "category_group": association["category_group"],
        "position_deltas_m": association["position_deltas_m"],
    }
    if association["status"] == "confirmed":
        rules.append(
            _rule(
                "RULE-ARCHIVE-ASSOCIATION",
                "同一实验与档案关联",
                STATE_SATISFIED,
                "档案、类别、墙面、镜头与位置检查一致。",
                assoc_evidence,
            )
        )
    elif association["status"] == "paused":
        rules.append(
            _rule(
                "RULE-ARCHIVE-ASSOCIATION",
                "同一实验与档案关联",
                STATE_NOT_SATISFIED,
                "档案关联存在冲突（" + "、".join(association["reasons"]) + "），暂停自动比较。",
                assoc_evidence,
            )
        )
    else:
        rules.append(
            _rule(
                "RULE-ARCHIVE-ASSOCIATION",
                "同一实验与档案关联",
                STATE_MISSING,
                "缺少跨日观测或墙面证据，关联未确认。",
                assoc_evidence,
            )
        )

    # 3. Coverage comparability.
    if not base or not review:
        rules.append(
            _rule(
                "RULE-COVERAGE-COMPARABILITY",
                "覆盖证据与可比性",
                STATE_MISSING,
                "缺少基准日或复查日观测，无法检查覆盖。",
                {"baseline": coverage_state(base) if base else None,
                 "review": coverage_state(review) if review else None},
            )
        )
    else:
        cov_b = coverage_state(base)
        cov_r = coverage_state(review)
        cam_ok = camera_status_valid(base) and camera_status_valid(review)
        same_marker = bool(base.get("coverage")) and base.get("coverage").lower() == (
            review.get("coverage") or ""
        ).lower()
        evidence = {
            "baseline_coverage": base.get("coverage"),
            "review_coverage": review.get("coverage"),
            "baseline_state": cov_b,
            "review_state": cov_r,
            "camera_status_valid": cam_ok,
        }
        if "unknown" in {cov_b, cov_r}:
            rules.append(
                _rule(
                    "RULE-COVERAGE-COMPARABILITY",
                    "覆盖证据与可比性",
                    STATE_MISSING,
                    "存在未知/未记录的覆盖证据，不给出确定变化。",
                    evidence,
                )
            )
        elif cov_b == "complete" and cov_r == "complete" and same_marker and cam_ok:
            rules.append(
                _rule(
                    "RULE-COVERAGE-COMPARABILITY",
                    "覆盖证据与可比性",
                    STATE_SATISFIED,
                    "覆盖完整且标记一致，镜头状态有效。",
                    evidence,
                )
            )
        else:
            rules.append(
                _rule(
                    "RULE-COVERAGE-COMPARABILITY",
                    "覆盖证据与可比性",
                    STATE_NOT_SATISFIED,
                    "覆盖为 partial、标记不一致或相机状态异常，不给出确定变化。",
                    evidence,
                )
            )

    group, metric, field, tolerance_field, change = _primary_metric(request, analysis)

    # 4/5. Primary dimension per category (crack -> length, water -> area).
    for rule_id, title, expected_group, observed_field in (
        ("RULE-CRACK-LENGTH-MEASURED", "裂缝长度测量是否可用", "crack", "lengthMm"),
        ("RULE-WATER-AREA-MEASURED", "渗水面积测量是否可用", "water", "areaCm2"),
    ):
        if group is None:
            rules.append(
                _rule(
                    rule_id,
                    title,
                    STATE_MISSING,
                    "类别未知，无法判断该指标是否适用。",
                    {"category_group": None},
                )
            )
        elif group != expected_group:
            rules.append(
                _rule(
                    rule_id,
                    title,
                    STATE_NOT_APPLICABLE,
                    f"当前类别组为 {group}，不适用该指标检查。",
                    {"category_group": group},
                )
            )
        elif not base or not review:
            rules.append(
                _rule(
                    rule_id,
                    title,
                    STATE_MISSING,
                    "缺少基准日或复查日观测，无法比较该指标。",
                    {"category_group": group},
                )
            )
        else:
            values = {
                "baseline": base.get(observed_field),
                "review": review.get(observed_field),
            }
            if values["baseline"] is not None and values["review"] is not None:
                rules.append(
                    _rule(rule_id, title, STATE_SATISFIED, "两日主要尺寸均已记录。", values)
                )
            else:
                rules.append(
                    _rule(
                        rule_id,
                        title,
                        STATE_MISSING,
                        "主要尺寸缺失（null/unknown），不能比较变化。",
                        values,
                    )
                )

    # 6. Calibration recorded and consistent.
    if not base or not review:
        rules.append(
            _rule(
                "RULE-CALIBRATION-RECORDED",
                "标定版本记录与一致性",
                STATE_MISSING,
                "缺少跨日观测，无法核对标定版本。",
                {"baseline": base.get("calibration_version") if base else None,
                 "review": review.get("calibration_version") if review else None},
            )
        )
    else:
        cal_b = base.get("calibration_version")
        cal_r = review.get("calibration_version")
        evidence = {"baseline": cal_b, "review": cal_r}
        if not cal_b or not cal_r:
            rules.append(
                _rule(
                    "RULE-CALIBRATION-RECORDED",
                    "标定版本记录与一致性",
                    STATE_MISSING,
                    "标定版本未记录，不判增长或稳定。",
                    evidence,
                )
            )
        elif cal_b != cal_r:
            rules.append(
                _rule(
                    "RULE-CALIBRATION-RECORDED",
                    "标定版本记录与一致性",
                    STATE_NOT_SATISFIED,
                    "标定版本不一致，不给出确定变化。",
                    evidence,
                )
            )
        else:
            rules.append(
                _rule(
                    "RULE-CALIBRATION-RECORDED",
                    "标定版本记录与一致性",
                    STATE_SATISFIED,
                    "标定版本已记录且一致。",
                    evidence,
                )
            )

    # 7. Comparison conditions (tolerance + fixture mark + calibration id).
    comparison = request.get("comparison")
    fixture = bool(request.get("fixture"))
    tolerance = comparison.get(tolerance_field) if comparison else None
    comparison_calibration = comparison.get("calibration_id") if comparison else None
    base_cal = base.get("calibration_version") if base else None
    review_cal = review.get("calibration_version") if review else None
    config_evidence = {
        "fixture": fixture,
        "tolerance": tolerance,
        "comparison_calibration_id": comparison_calibration,
        "baseline_calibration_version": base_cal,
        "review_calibration_version": review_cal,
    }
    if not base or not review:
        rules.append(
            _rule(
                "RULE-COMPARISON-CONFIGURED",
                "经验证的变化容差与比较条件",
                STATE_MISSING,
                "缺少跨日观测，无法核对比较条件。",
                config_evidence,
            )
        )
    elif (
        fixture
        and tolerance is not None
        and comparison_calibration
        and base_cal
        and base_cal == review_cal
        and comparison_calibration == base_cal
    ):
        rules.append(
            _rule(
                "RULE-COMPARISON-CONFIGURED",
                "经验证的变化容差与比较条件",
                STATE_SATISFIED,
                "已配置夹具标记、变化容差与一致的比较标定。",
                config_evidence,
            )
        )
    elif comparison is not None and not fixture:
        rules.append(
            _rule(
                "RULE-COMPARISON-CONFIGURED",
                "经验证的变化容差与比较条件",
                STATE_NOT_SATISFIED,
                "比较条件未显式标记为测试夹具（fixture），不得输出确定趋势。",
                config_evidence,
            )
        )
    else:
        rules.append(
            _rule(
                "RULE-COMPARISON-CONFIGURED",
                "经验证的变化容差与比较条件",
                STATE_MISSING,
                "缺少经验证的变化容差、比较标定或夹具标记。",
                config_evidence,
            )
        )

    # 8. Trend interpretation guard.
    if change is None or group is None:
        rules.append(
            _rule(
                "RULE-TREND-INTERPRETATION",
                "变化趋势判读",
                STATE_MISSING,
                "缺少可比观测或类别，不能判读趋势。",
                {"metric": metric},
            )
        )
    elif change["trend"] is not None and change["status"] == "trend_fixture_configured":
        rules.append(
            _rule(
                "RULE-TREND-INTERPRETATION",
                "变化趋势判读",
                STATE_SATISFIED,
                f"仅在夹具配置容差下判读为 {change['trend']}；不构成工程标定结论。",
                {
                    "metric": metric,
                    "trend": change["trend"],
                    "raw_delta": change["raw_delta"],
                    "trend_basis": change["trend_basis"],
                },
            )
        )
    elif change["status"] == "raw_only_unconfigured" and comparison is not None and not fixture:
        rules.append(
            _rule(
                "RULE-TREND-INTERPRETATION",
                "变化趋势判读",
                STATE_NOT_SATISFIED,
                "存在比较配置但未标记夹具，不输出确定趋势。",
                {"metric": metric, "status": change["status"]},
            )
        )
    else:
        rules.append(
            _rule(
                "RULE-TREND-INTERPRETATION",
                "变化趋势判读",
                STATE_MISSING,
                "证据不足或比较条件未配置，仅保留原始值与受守卫的原始差值。",
                {
                    "metric": metric,
                    "status": change["status"],
                    "trend_reasons": change["trend_reasons"],
                },
            )
        )

    # 9. Not-detected distinction, per day.
    for day in (baseline_day, review_day):
        info = analysis["by_day"][day]
        evidence = {
            "execution": info["execution"],
            "observation_status": info["observation_status"],
            "observation_ids": info["observation_ids"],
            "tasks": info["task_states"],
        }
        if info["observation_status"] == "recorded" or info["observation_status"] == "multiple_observations":
            rules.append(
                _rule(
                    "RULE-NOT-DETECTED-CLAIM",
                    "未检出与未执行/覆盖未知区分",
                    STATE_NOT_APPLICABLE,
                    "当日已有观测记录，不适用未检出判定。",
                    evidence,
                    day=day,
                )
            )
        elif info["execution"] != "done":
            rules.append(
                _rule(
                    "RULE-NOT-DETECTED-CLAIM",
                    "未检出与未执行/覆盖未知区分",
                    STATE_NOT_APPLICABLE,
                    "任务未执行/失败/状态未知，不能写未检出。",
                    evidence,
                    day=day,
                )
            )
        elif info["observation_status"] == "not_detected":
            rules.append(
                _rule(
                    "RULE-NOT-DETECTED-CLAIM",
                    "未检出与未执行/覆盖未知区分",
                    STATE_SATISFIED,
                    "任务已完成、目标区域覆盖确认且识别有效，当日未检出；未检出不等于已修复。",
                    evidence,
                    day=day,
                )
            )
        else:
            rules.append(
                _rule(
                    "RULE-NOT-DETECTED-CLAIM",
                    "未检出与未执行/覆盖未知区分",
                    STATE_MISSING,
                    "任务已完成但覆盖或识别有效性证据不足，不能写未检出。",
                    evidence,
                    day=day,
                )
            )

    # 10. Pending review observations.
    pending = analysis["pending_review"]
    if pending:
        rules.append(
            _rule(
                "RULE-PENDING-REVIEW",
                "待复核观测不进入历史事实",
                STATE_NOT_SATISFIED,
                "存在未归入档案的 review 观测，需人工复核，不自动作为历史事实。",
                {"pending_review_ids": [obs["id"] for obs in pending]},
            )
        )
    else:
        rules.append(
            _rule(
                "RULE-PENDING-REVIEW",
                "待复核观测不进入历史事实",
                STATE_NOT_APPLICABLE,
                "无待复核观测。",
                {"pending_review_ids": []},
            )
        )

    return rules
