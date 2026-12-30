"""Deterministic Markdown rendering of one structured assessment report."""

from __future__ import annotations


def _value(value) -> str:
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        text = f"{value:.6f}".rstrip("0").rstrip(".")
        return "0" if text in {"", "-0"} else text
    return str(value)


def _cell(value) -> str:
    return _value(value).replace("|", "\\|").replace("\n", " ")


def _bullets(lines: list[str], heading: str, items) -> None:
    values = [str(item).strip() for item in (items or []) if str(item).strip()]
    if not values:
        return
    lines.append(f"**{heading}**")
    lines.append("")
    for item in values:
        lines.append(f"- {item}")
    lines.append("")


def render_report_markdown(report: dict) -> str:
    """Render a report dict deterministically (including its generated_at)."""
    lines: list[str] = []
    lines.append(f"# 研判报告 {report.get('assessment_id', '')}")
    lines.append("")
    lines.append(f"- 实验：{_value(report.get('experiment_id'))}")
    lines.append(f"- 档案：{_value(report.get('archive_id'))}")
    lines.append(
        f"- 对照日期：基准日 {_value(report.get('baseline_day'))} / "
        f"复查日 {_value(report.get('review_day'))}"
    )
    lines.append(f"- 报告状态：{_value(report.get('status'))}")
    lines.append(f"- 生成时间：{_value(report.get('generated_at'))}")
    lines.append(f"- 测试夹具：{_value(report.get('fixture'))}")
    lines.append("")

    overall = report.get("overall_analysis") or {}
    lines.append("## 1. 总体分析")
    lines.append("")
    if overall.get("scope"):
        lines.append(f"范围：{overall['scope']}")
        lines.append("")
    if overall.get("summary"):
        lines.append(f"摘要：{overall['summary']}")
        lines.append("")
    if overall.get("defect_groups"):
        lines.append("涉及病害组：" + "、".join(overall["defect_groups"]))
        lines.append("")
    _bullets(lines, "支持事实", overall.get("supporting_facts"))
    _bullets(lines, "未知与证据缺口", overall.get("unknowns"))
    _bullets(lines, "可跟踪条件", overall.get("trackable_conditions"))
    _bullets(lines, "复查条件", overall.get("recheck_conditions"))
    _bullets(lines, "升级条件", overall.get("escalation_conditions"))
    _bullets(lines, "局限", overall.get("limitations"))

    lines.append("## 2. 已有具体研判信息")
    lines.append("")
    facts = report.get("observed_facts") or []
    if facts:
        lines.append("### 观测事实")
        lines.append("")
        lines.append("| 观测 | 日期 | 类别 | 墙面 | 镜头 | 覆盖 | 标定 | 长度 mm | 宽度 mm | 面积 cm² | 原图 |")
        lines.append("|---|---|---|---|---|---|---|---:|---:|---:|---|")
        for fact in facts:
            lines.append(
                "| "
                + " | ".join(
                    _cell(item)
                    for item in (
                        fact.get("id"),
                        fact.get("day"),
                        fact.get("category"),
                        fact.get("wall"),
                        fact.get("camera"),
                        fact.get("coverage"),
                        fact.get("calibration_version"),
                        fact.get("lengthMm"),
                        fact.get("widthMm"),
                        fact.get("areaCm2"),
                        fact.get("photo"),
                    )
                )
                + " |"
            )
        lines.append("")
    else:
        lines.append("本报告没有纳入比较的观测事实。")
        lines.append("")

    changes = report.get("changes") or []
    if changes:
        lines.append("### 变化判读")
        lines.append("")
        lines.append("| 指标 | 基准值 | 复查值 | 原始差值 | 可比 | 趋势 | 状态 | 说明 |")
        lines.append("|---|---:|---:|---:|---|---|---|---|")
        for change in changes:
            lines.append(
                "| "
                + " | ".join(
                    _cell(item)
                    for item in (
                        change.get("metric"),
                        change.get("baseline_value"),
                        change.get("review_value"),
                        change.get("raw_delta"),
                        change.get("comparable"),
                        change.get("trend"),
                        change.get("status"),
                        change.get("note"),
                    )
                )
                + " |"
            )
        lines.append("")

    rules = report.get("rule_results") or []
    if rules:
        lines.append("### 规则结果")
        lines.append("")
        for rule in rules:
            day = f"（{rule['day']}）" if rule.get("day") else ""
            lines.append(
                f"- `{rule.get('rule_id')}`{day} [{rule.get('state')}] "
                f"{rule.get('title', '')}：{rule.get('message', '')}"
            )
        lines.append("")

    gaps = report.get("missing_evidence") or []
    if gaps:
        lines.append("### 证据缺口")
        lines.append("")
        for gap in gaps:
            bits = [f"`{gap.get('code')}`"]
            if gap.get("day"):
                bits.append(f"日期 {gap['day']}")
            if gap.get("observation_id"):
                bits.append(f"观测 {gap['observation_id']}")
            if "blocking" in gap:
                bits.append("阻塞" if gap.get("blocking") else "非阻塞")
            if gap.get("reference_only"):
                bits.append("仅参考/未验证")
            lines.append("- " + "，".join(bits) + "：" + str(gap.get("message", "")))
        lines.append("")

    _bullets(lines, "复查建议", report.get("followup_actions"))

    citations = (report.get("knowledge_references") or {}).get("citations") or []
    if citations:
        lines.append("### 参考资料（非正式规范依据）")
        lines.append("")
        for citation in citations:
            lines.append(
                f"- {citation.get('title', '')} · {citation.get('locator', '')} · "
                f"{citation.get('url', '')}（仅参考）"
            )
        lines.append("")

    pending = report.get("pending_review") or []
    if pending:
        lines.append("### 待人工复核观测")
        lines.append("")
        for entry in pending:
            lines.append(
                f"- {entry.get('id')}（{entry.get('day')}，{entry.get('category')}）："
                "未归入当前档案，不作为历史事实参与比较。"
            )
        lines.append("")

    _bullets(lines, "报告说明", report.get("notes"))

    future = report.get("future_risk") or {}
    lines.append("## 3. 未来风险（条件性分支）")
    lines.append("")
    if future.get("disclaimer"):
        lines.append(future["disclaimer"])
        lines.append("")
    if future.get("basis"):
        lines.append(f"分支依据：{future['basis']}")
        lines.append("")
    if future.get("scope"):
        lines.append(f"范围：{future['scope']}")
        lines.append("")
    branches = future.get("branches") or []
    if not branches:
        _bullets(lines, "支持事实", future.get("supporting_facts"))
        _bullets(lines, "未知", future.get("unknowns"))
        _bullets(lines, "可跟踪条件", future.get("trackable_conditions"))
        _bullets(lines, "复查条件", future.get("recheck_conditions"))
        _bullets(lines, "升级条件", future.get("escalation_conditions"))
        _bullets(lines, "局限", future.get("limitations"))
    for index, branch in enumerate(branches, 1):
        lines.append(f"### 3.{index} {branch.get('title', branch.get('branch_id', ''))}")
        lines.append("")
        lines.append(f"- 分支标识：`{branch.get('branch_id', '')}`")
        lines.append(f"- 状态：{branch.get('status', '')}")
        lines.append(f"- 触发条件：{branch.get('condition', '')}")
        lines.append("")
        _bullets(lines, "支持事实", branch.get("supporting_facts"))
        _bullets(lines, "未知", branch.get("unknowns"))
        _bullets(lines, "可跟踪条件", branch.get("trackable_conditions"))
        _bullets(lines, "复查条件", branch.get("recheck_conditions"))
        _bullets(lines, "升级条件", branch.get("escalation_conditions"))
        _bullets(lines, "局限", branch.get("limitations"))

    return "\n".join(lines).rstrip() + "\n"
