"""Deterministic overall analysis and conditional future-risk branches.

This module never reads files, calls a model or runs a simulation.  It only
re-phrases facts, rule results, gaps and conditional follow-up logic already
present in the validated request/report context for the selected archive.
"""

from __future__ import annotations

from .history import category_group

GROUP_LABELS = {"crack": "裂缝", "water": "渗漏"}
METRIC_LABELS = {"length": "裂缝可见长度", "width": "裂缝宽度", "area": "渗水面积"}
METRIC_UNITS = {"length": "mm", "width": "mm", "area": "cm²"}
METRIC_GROUP = {"length": "crack", "width": "crack", "area": "water"}
TREND_LABELS = {"increase": "增长", "decrease": "减小", "stable": "稳定"}
EXECUTION_LABELS = {
    "done": "已完成",
    "failed": "失败",
    "not_completed": "未完成",
    "unknown": "状态未知",
}
OBSERVATION_LABELS = {
    "recorded": "已记录观测",
    "multiple_observations": "存在多条待消歧观测",
    "not_detected": "在覆盖确认且识别有效的前提下未检出",
    "not_detected_unverified": "无观测但覆盖或识别有效性证据不足，不能记为未检出",
    "task_failed": "任务失败，无观测",
    "not_executed": "任务未完成，无观测",
    "task_unknown": "任务状态未知，无观测",
}


def _unique(items):
    result = []
    seen = set()
    for item in items:
        if item is None:
            continue
        text = str(item).strip()
        if text and text not in seen:
            seen.add(text)
            result.append(text)
    return result


def _num(value) -> str:
    if value is None:
        return "未记录"
    if isinstance(value, float):
        text = f"{value:.6f}".rstrip("0").rstrip(".")
        if text in {"", "-0"}:
            return "0"
        return text
    return str(value)


def _signed_num(value) -> str:
    return ("+" if value > 0 else "") + _num(value)


def _groups_label(groups) -> str:
    if not groups:
        return "无可用病害记录"
    return "、".join(GROUP_LABELS.get(group, group) for group in groups)


def _defect_groups(analysis: dict) -> list[str]:
    groups = {
        category_group(obs["category"])
        for obs in analysis["active"]
        if category_group(obs["category"])
    }
    return sorted(groups)


def _gap_list(missing_evidence: list[dict]) -> list[str]:
    texts = []
    for gap in missing_evidence:
        if gap.get("source_type") == "reference_seed":
            continue
        prefix = ""
        if gap.get("day") and gap.get("observation_id"):
            prefix = f"{gap['day']} {gap['observation_id']}："
        elif gap.get("day"):
            prefix = f"{gap['day']}："
        elif gap.get("observation_id"):
            prefix = f"{gap['observation_id']}："
        message = gap.get("message") or gap.get("code")
        if message:
            texts.append(prefix + message)
    return _unique(texts)


def _selected_metric_changes(changes: list[dict], groups: list[str]) -> list[dict]:
    if not groups:
        return [c for c in changes if c.get("baseline_value") is not None or c.get("review_value") is not None]
    selected = []
    for change in changes:
        group = METRIC_GROUP.get(change.get("metric"))
        if group is None or group in groups:
            selected.append(change)
        elif not any(g in GROUP_LABELS for g in groups):
            selected.append(change)
    return selected


def _metric_facts(changes: list[dict], groups: list[str]) -> list[str]:
    facts = []
    for change in _selected_metric_changes(changes, groups):
        metric = change.get("metric")
        label = METRIC_LABELS.get(metric, metric)
        unit = METRIC_UNITS.get(metric, change.get("units") or "")
        baseline = change.get("baseline_value")
        review = change.get("review_value")
        status = change.get("status")
        if baseline is not None and review is not None:
            text = f"{label}：基准日 {_num(baseline)} {unit}，复查日 {_num(review)} {unit}"
            trend = change.get("trend")
            if trend is not None:
                text += (
                    f"；仅在显式测试夹具配置容差下判读为{TREND_LABELS.get(trend, trend)}，"
                    "不代表工程标定或正式结论。"
                )
            elif change.get("raw_delta") is not None:
                text += (
                    f"；记录值原始差值 {_signed_num(change['raw_delta'])} {unit}，仅作回查，"
                    "不判增长或稳定"
                )
                if status == "raw_only_not_comparable":
                    text += "（覆盖、关联或镜头条件不可比）。"
                elif status == "raw_only_unconfigured":
                    text += "（未配置经验证变化容差）。"
                else:
                    text += "。"
            else:
                text += "；当前条件未计算原始差值，不判增长或稳定。"
            facts.append(text)
        elif baseline is not None or review is not None:
            present_side = "基准日" if baseline is not None else "复查日"
            missing_side = "复查日" if baseline is not None else "基准日"
            value = baseline if baseline is not None else review
            facts.append(
                f"{label}：仅{present_side}记录 {_num(value)} {unit}，{missing_side}缺失，不能比较变化。"
            )
    return _unique(facts)


def _day_facts(day_findings: dict) -> list[str]:
    facts = []
    for key in ("baseline", "review"):
        info = day_findings.get(key) or {}
        execution = EXECUTION_LABELS.get(info.get("execution"), info.get("execution") or "未知")
        status = OBSERVATION_LABELS.get(
            info.get("observation_status"), info.get("observation_status") or "未知"
        )
        ids = "、".join(info.get("observation_ids") or []) or "无"
        facts.append(
            f"{info.get('day', key)}：巡检任务{execution}，观测状态为{status}（观测：{ids}）。"
        )
    return facts


def _has_not_detected(day_findings: dict) -> bool:
    return any(
        (day_findings.get(key) or {}).get("observation_status") == "not_detected"
        for key in ("baseline", "review")
    )


def build_overall_analysis(
    *,
    analysis: dict,
    status: str,
    changes: list[dict],
    missing_evidence: list[dict],
    day_findings: dict,
    pending_review: list[dict],
    fixture: bool,
    reference_status: str,
) -> dict:
    groups = _defect_groups(analysis)
    active = analysis["active"]
    metric_facts = _metric_facts(changes, groups)
    unknowns = _gap_list(missing_evidence)
    unknowns.append("未观测日期、未覆盖区域及本档案以外的病害情况未知，不在本报告推断范围内。")
    if not active:
        unknowns.append("当前档案缺少可用观测记录，不能判断病害是否存在、消失、是否修复或有无变化。")
    if pending_review:
        unknowns.append("存在未归入档案的 review 观测，复核前不作为历史事实参与比较。")
    unknowns = _unique(unknowns)

    supporting_facts = []
    if active:
        counts = analysis["event_counts"]
        supporting_facts.append(
            "当前档案纳入 "
            f"{counts['total_observation_count']} 条有效来源观测"
            f"（基准日 {counts['baseline']['observation_count']} 条，"
            f"复查日 {counts['review']['observation_count']} 条），"
            f"共 {counts['total_stop_event_count']} 次停车事件。"
        )
    supporting_facts.extend(_day_facts(day_findings))
    supporting_facts.extend(metric_facts)
    if _has_not_detected(day_findings):
        supporting_facts.append("已有日期满足未检出条件（任务完成、覆盖确认且识别有效）；未检出不等于已修复。")
    supporting_facts = _unique(supporting_facts)

    codes = {gap.get("code") for gap in missing_evidence}
    trackable = []
    if codes & {
        "task_state_unknown",
        "task_state_unconfirmed",
        "task_not_completed",
        "task_failed",
        "not_detected_unverified",
    }:
        trackable.append("确认巡检任务已完成并补录任务状态、目标区域覆盖证据与识别有效性。")
    if codes & {
        "archive_association_paused",
        "wall_unknown",
        "coverage_unknown",
        "coverage_partial",
        "coverage_mismatch",
        "camera_status_invalid",
        "baseline_observation_missing",
        "review_observation_missing",
    }:
        trackable.append("保持同一档案、墙面、镜头与位置一致，补齐目标区域覆盖证据后再比较。")
    if codes & {
        "calibration_unknown",
        "calibration_mismatch",
        "measurement_error_unknown",
        "trend_conditions_not_configured",
    }:
        trackable.append("补齐标定版本、测量方法、测量误差与可比条件；未补齐时只保留记录值。")
    if "crack" in groups:
        trackable.append("跟踪同位置裂缝可见长度（条件允许时补记宽度），缺失保持 null，不填零。")
    if "water" in groups:
        trackable.append("跟踪同位置渗水湿润边界与面积，缺失保持 null，不填零。")
    if not groups:
        trackable.append("先补齐同位置有效观测，建立可比较的历史基线。")
    trackable.append("每次复查记录日期、任务状态、观测条件与上述测量项，并保持在本档案范围内关联。")
    trackable = _unique(trackable)

    recheck = [
        "下一轮优先在同位置、同镜头与一致覆盖条件下复拍，并补齐缺失测量、标定与误差记录；条件不足时继续标记未知。",
        "补齐缺证后重新生成研判；不得用一次未检出或原始差值代替复查。",
    ]
    if codes & {"archive_association_paused", "pending_review"}:
        recheck.append("先人工复核档案归属、墙面、类别、镜头或位置冲突，暂停自动比较。")
    if _has_not_detected(day_findings):
        recheck.append("对未检出日期安排复查；未检出不等于已修复。")
    recheck = _unique(recheck)

    escalation = [
        "若出现档案归属、墙面、类别、位置冲突或待复核观测，转人工复核后再比较。",
        "若后续多次在完整覆盖、标定一致且具备误差依据的可比测量中确认变化持续发展，按已审核规则转专业复核；本报告不给出工程处置。",
        "若新观测超出当前规则或候选解释范围，暂停自动判断并排查测量、匹配与模型缺项。",
    ]
    if "crack" in groups:
        escalation.append("若裂缝出现可重复确认的延伸、分支或开度变化，转专业复核，不推算未来长度或寿命。")
    if "water" in groups:
        escalation.append("若同位置湿润范围持续扩大或核查发现排水、补给异常线索，转专业核查并补充证据，不直接认定成因。")
    escalation = _unique(escalation)

    limitations = [
        "本报告仅针对当前实验与指定档案的已有记录，不代表其他档案、全线状况或现场安全等级。",
        "原始差值只是记录值的算术差，不自动解释为增长、稳定或修复；缺观测或未检出不表示无病害或已修复。",
        "不提供概率、安全等级、数值预测或物理模拟结果；未来风险仅为条件性跟踪分支。",
    ]
    if fixture:
        limitations.append("输入已显式标记为测试夹具：容差趋势仅用于流程验证，不代表工程标定或正式结论。")
    if reference_status == "loaded":
        limitations.append("参考种子与参考资料仅作未验证背景和复查提示，不构成确认病因或正式条文引用。")
    if groups == ["crack"]:
        limitations.append("仅按当前裂缝证据选择适用分支，不套用其他病害类型分支；未确认受力变化等候选成因。")
    elif groups == ["water"]:
        limitations.append("仅按当前渗漏证据选择适用分支，不套用其他病害类型分支；未确认排水不畅或背后水压升高。")
    elif groups:
        limitations.append("未确认受力变化、排水不畅或背后水压等任何候选成因。")
    else:
        limitations.append("当前无可用观测，不推断具体病害类型或成因。")
    limitations = _unique(limitations)

    selected = _selected_metric_changes(changes, groups)
    summary_parts = []
    if not active or not groups:
        summary_parts.append("当前档案缺少可用观测记录，尚不能判断病害现状或变化；仅保留证据缺口与复查要求。")
    else:
        summary_parts.append(f"本档案当前涉及{_groups_label(groups)}记录。")
        trends = [c for c in selected if c.get("trend") is not None]
        if trends:
            described = "、".join(
                f"{METRIC_LABELS.get(c['metric'], c['metric'])}{TREND_LABELS.get(c['trend'], c['trend'])}"
                for c in trends
            )
            summary_parts.append(
                f"在显式测试夹具配置容差下，{described}；该结果仅用于流程验证，不代表工程标定或正式结论。"
            )
        else:
            raw = [c for c in selected if c.get("raw_delta") is not None]
            if raw:
                summary_parts.append("已保留记录值的原始差值，但当前条件下不可比或未配置经验证容差，不判增长或稳定。")
            else:
                summary_parts.append("当前没有可计算的原始差值，不能判断变化趋势。")
    blocking = [gap for gap in missing_evidence if gap.get("blocking")]
    if blocking:
        summary_parts.append(f"仍存在 {len(blocking)} 项阻塞性证据缺口，需补齐后重新研判。")
    if status == "needs_review":
        summary_parts.append("存在待复核项或档案关联冲突，自动比较已暂停。")
    elif active and not blocking:
        summary_parts.append("当前规则检查未发现阻塞性证据缺口。")

    return {
        "scope": "本结论仅针对当前实验与指定档案的这两日已有记录，不代表全线状况、其他档案或现场安全等级。",
        "summary": "".join(summary_parts),
        "defect_groups": groups,
        "report_status": status,
        "supporting_facts": supporting_facts,
        "unknowns": unknowns,
        "trackable_conditions": trackable,
        "recheck_conditions": recheck,
        "escalation_conditions": escalation,
        "limitations": limitations,
    }


def _branch(
    branch_id: str,
    title: str,
    groups: list[str],
    *,
    condition: str,
    supporting_facts,
    unknowns,
    trackable_conditions,
    recheck_conditions,
    escalation_conditions,
    limitations,
) -> dict:
    return {
        "branch_id": branch_id,
        "title": title,
        "defect_groups": list(groups),
        "status": "conditional_unverified",
        "condition": condition,
        "supporting_facts": _unique(supporting_facts),
        "unknowns": _unique(unknowns),
        "trackable_conditions": _unique(trackable_conditions),
        "recheck_conditions": _unique(recheck_conditions),
        "escalation_conditions": _unique(escalation_conditions),
        "limitations": _unique(limitations),
    }


def build_future_risk(
    *,
    analysis: dict,
    status: str,
    changes: list[dict],
    missing_evidence: list[dict],
    day_findings: dict,
    overall: dict,
) -> dict:
    groups = overall["defect_groups"]
    active = analysis["active"]
    codes = {gap.get("code") for gap in missing_evidence}
    blocking_count = len([gap for gap in missing_evidence if gap.get("blocking")])
    metric_facts = _metric_facts(changes, groups)
    crack_metric_facts = [text for text in metric_facts if text.startswith("裂缝")]
    water_metric_facts = [text for text in metric_facts if text.startswith("渗水")]
    not_detected = _has_not_detected(day_findings)

    branches = []

    if groups == ["crack"] or (groups and "crack" in groups):
        s0_condition = (
            "若后续在相同位置、镜头和一致覆盖条件下复测，裂缝可见长度等指标未出现可重复确认的变化。"
        )
        s0_track = [
            "跟踪同位置、同镜头、一致覆盖标记下的重复测量，记录任务状态、覆盖证据、标定版本与测量误差。",
            "关注裂缝可见长度及可测宽度是否出现超出测量误差的重复变化。",
        ]
    elif groups == ["water"] or (groups and "water" in groups):
        s0_condition = (
            "若后续在相同位置、镜头和一致覆盖条件下复测，渗水可见范围未出现可重复确认的变化。"
        )
        s0_track = [
            "跟踪同位置、同镜头、一致覆盖标记下的重复测量，记录任务状态、覆盖证据、标定版本与测量误差。",
            "关注可见湿润边界与面积是否出现超出测量误差的重复变化。",
        ]
    else:
        s0_condition = (
            "当前缺少可用观测；只有在补齐同位置观测并满足可比条件后，才能讨论现状延续。"
        )
        s0_track = [
            "先跟踪任务完成情况、目标区域覆盖证据与识别有效性，补齐同位置有效观测。",
        ]
    s0_support = []
    if metric_facts:
        if "archive_association_paused" in codes:
            s0_support.append(
                "当前观测存在档案关联或类别冲突，记录值暂不作为现状延续的可比基线，需人工复核后再比较。"
            )
        else:
            s0_support.append("当前记录值可作为后续同条件复测的历史对照；原始差值不判增长或稳定。")
    if active and len(analysis["baseline_observations"]) != len(analysis["review_observations"]):
        s0_support.append("当前两日观测数量不一致或某日缺失，缺少完整跨日对照。")
    if not s0_support:
        if active:
            s0_support.append("当前已有观测记录，但缺少可比测量基线，暂不能形成现状延续的观察基线。")
        else:
            s0_support.append("当前没有可用观测记录，无法形成现状延续的观察基线。")
    s0_unknown = []
    if blocking_count:
        s0_unknown.append("当前覆盖、标定、误差或关联条件尚不完整，不能判断观察期是否稳定。")
    else:
        s0_unknown.append("观察期长度和后续巡检频次未设定，不能以有限次数保证长期稳定。")
    if not_detected:
        s0_unknown.append("某日未检出不等同病害消失或修复，仍需后续复查。")
    branches.append(
        _branch(
            "S0_CURRENT_CONTINUATION",
            "现状延续（S0）",
            groups,
            condition=s0_condition,
            supporting_facts=s0_support,
            unknowns=s0_unknown,
            trackable_conditions=s0_track,
            recheck_conditions=[
                "下一轮先补拍同位置照片并核实覆盖范围；条件不足时继续标记未知。",
                "连续稳定且覆盖充分时，仅在满足预设复核条件后才考虑撤销额外复查任务并保留常规巡检；不因一次未变化判定长期安全或修复。",
            ],
            escalation_conditions=[
                "若后续多次可比测量确认变化持续发展，转专业复核；不由本报告输出工程处置。",
                "若出现档案归属、位置或观测条件冲突，先转人工复核并暂停自动比较。",
            ],
            limitations=[
                "现状延续允许完全不增长，但当前证据不足时不能据此判稳定，也不提供概率或长期安全保证。",
                "额外复查只获取证据，不直接修复病害。",
            ],
        )
    )

    if "crack" in groups:
        crack_support = [
            "当前裂缝记录为后续复查提供位置与历史值对照；本次未确认任何荷载或受力变化。",
        ]
        if crack_metric_facts:
            crack_support.extend(crack_metric_facts)
        crack_unknown = [
            "当前档案没有可追溯的荷载或受力变化证据，不能把受力变化当作已证实成因。",
        ]
        if "width_unavailable" in codes:
            crack_unknown.append("宽度或开度未记录，无法评估开度变化；缺失保持 null。")
        if codes & {
            "coverage_unknown",
            "coverage_partial",
            "coverage_mismatch",
            "calibration_unknown",
            "calibration_mismatch",
            "measurement_error_unknown",
        }:
            crack_unknown.append("覆盖、标定或测量误差条件尚未满足，不能确认裂缝是否出现可比变化。")
        branches.append(
            _branch(
                "S1_LOAD_CHANGE",
                "受力条件变化（S1，待验证路径）",
                groups,
                condition=(
                    "若后续出现有依据的荷载或受力条件变化（当前档案未确认），需关注裂缝是否出现"
                    "可重复确认的延伸、分支或开度变化。"
                ),
                supporting_facts=crack_support,
                unknowns=crack_unknown,
                trackable_conditions=[
                    "核查是否有可追溯的荷载或受力条件变化依据；记录裂缝端点、分支和可测开度，未测保持 null。",
                    "在同一位置、同一镜头、一致覆盖和一致标定条件下重复测量可见长度。",
                ],
                recheck_conditions=[
                    "下一轮复拍裂缝全貌与端点，补齐被遮挡区域、标定版本与测量误差后再比较。",
                    "若仅有单次或不可比记录，只保留原始值，不判定发展趋势。",
                ],
                escalation_conditions=[
                    "多次在完整覆盖、标定一致且具备误差依据的可比测量中确认持续延伸、分支或开度变化时，按已审核规则转专业复核。",
                    "若新观测超出当前规则或未来候选解释范围，暂停自动判断并排查测量、匹配与模型缺项。",
                ],
                limitations=[
                    "受力变化分支仅是待验证路径，不表示本档案已发生受力变化或裂缝已扩展；不推算未来长度、发展速度或剩余寿命。",
                    "候选受力成因未经证实；不提供概率、数值预测或物理模拟结果。",
                ],
            )
        )

    if "water" in groups:
        water_support = [
            "当前渗漏记录提供同位置对照线索；本次未确认排水不畅、持续补给或背后水压升高。",
            "现有湿润影像只能支持记录可见范围，不能从背后水压直接推出墙面漏水量。",
        ]
        if water_metric_facts:
            water_support.extend(water_metric_facts)
        water_unknown = [
            "当前未确认排水不畅、持续补给或背后水压条件，不能把排水不畅当作已证实成因。",
        ]
        if "area_missing" in codes:
            water_unknown.append("渗水面积未记录，无法判断湿润范围变化；缺失保持 null，不写成零。")
        if codes & {
            "baseline_observation_missing",
            "review_observation_missing",
            "coverage_unknown",
            "coverage_partial",
            "coverage_mismatch",
            "calibration_unknown",
            "calibration_mismatch",
            "measurement_error_unknown",
        }:
            water_unknown.append("同位置两期观测或覆盖、标定、误差条件尚不完整，不能确认湿润范围变化。")
        branches.append(
            _branch(
                "S3_DRAINAGE_IMPAIRMENT",
                "排水条件不利（S3，待验证路径）",
                groups,
                condition=(
                    "若后续核查发现排水不畅并存在持续补给（当前档案未证实），需跟踪同位置湿润边界"
                    "及相关环境记录。"
                ),
                supporting_facts=water_support,
                unknowns=water_unknown,
                trackable_conditions=[
                    "核查补给、排水与相关环境记录，只记录有依据的观察，不把推测写成事实。",
                    "在同一墙面、同镜头和一致覆盖条件下复拍湿润区域，补测湿润边界、面积、单位、方法与误差。",
                ],
                recheck_conditions=[
                    "下一轮先形成同位置、可比条件的两期记录；若前期观测或面积缺失，继续保留 null 并标记未知。",
                    "若排水条件核查需要现场专业手段，先转人工核查，不凭单张照片判定堵塞。",
                ],
                escalation_conditions=[
                    "若后续同位置可比记录显示湿润范围持续扩大，或核查发现排水、补给异常线索，转专业复核并补充证据。",
                    "排水不畅相关的定量情景推演只有在相应水量与传力链路等模型通过验证后才可讨论；本报告不执行也不引用为结论。",
                ],
                limitations=[
                    "排水不畅与背后水压升高均未证实；不能从湿润影像认定堵塞，也不能从水压直接推出墙面漏水量。",
                    "不给出渗漏扩大概率、未来面积数值、缺陷等级或现场安全等级。",
                ],
            )
        )

    evidence_support = [f"当前报告状态为 {status}。"]
    if active:
        evidence_support.append(f"当前纳入 {len(active)} 条该档案有效来源观测。")
    evidence_support.append(f"当前识别到 {blocking_count} 项阻塞性证据缺口。")
    evidence_unknown = list(overall["unknowns"])
    branches.append(
        _branch(
            "EVIDENCE_INSUFFICIENT",
            "证据不足或观测缺口（保守分支）",
            groups,
            condition=(
                "若下一轮仍存在遮挡、漏拍、位置匹配歧义、覆盖未知、标定或测量缺失、任务未完成，"
                "继续按证据不足处理。"
            ),
            supporting_facts=evidence_support,
            unknowns=evidence_unknown,
            trackable_conditions=[
                "跟踪每次巡检任务状态、目标区域覆盖证据、识别有效性、档案关联以及墙面、镜头、位置一致性。",
                "跟踪标定版本、测量方法、误差记录与缺测维度，缺失值保持 null。",
            ],
            recheck_conditions=[
                "补齐缺口后重新生成研判；未补齐前不判增长、稳定或修复。",
                "对未检出日期安排复查；未检出不等于已修复，未覆盖或未拍摄不得写成无病害。",
                "若仍无法补齐关键证据，转人工复测或专业核查，不强行给出结论。",
            ],
            escalation_conditions=[
                "存在档案归属、墙面、类别、位置冲突或待复核观测时，转人工复核后再比较。",
                "若新观测超出当前规则或候选解释范围，暂停自动判断并排查测量、匹配与模型缺项。",
            ],
            limitations=[
                "证据不足既不能当作安全，也不能直接当作病害加重；不以差值当增长，不以缺观测当无病害。",
                "本分支仅针对该档案范围，不推断其他区域、其他档案或全线状况。",
                "未运行物理反演、情景模拟或排程优化，不提供概率、安全等级或数值预测。",
            ],
        )
    )

    disabled = [b for b in branches if b["branch_id"] != "EVIDENCE_INSUFFICIENT"]

    def aggregate(key):
        return _unique(item for branch in branches for item in branch[key])

    return {
        "scope": overall["scope"],
        "disclaimer": (
            "以下为基于当前档案病害类型与证据缺口生成的条件性情景分支，不是概率预测、"
            "物理模拟或已执行的推演结果；不构成工程安全结论。"
        ),
        "basis": (
            f"依据当前档案病害组（{_groups_label(groups)}）与现有证据缺口选择适用分支；"
            f"共保留 {len(branches)} 条条件分支、{len(disabled)} 条病害相关分支，不套用其他病害类型分支。"
        ),
        "branches": branches,
        "supporting_facts": aggregate("supporting_facts"),
        "unknowns": aggregate("unknowns"),
        "trackable_conditions": aggregate("trackable_conditions"),
        "recheck_conditions": aggregate("recheck_conditions"),
        "escalation_conditions": aggregate("escalation_conditions"),
        "limitations": aggregate("limitations"),
    }
