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

    formal = report.get("formal_clause_context") or {}
    if formal:
        lines.append("## 4. 正式条款检索（仅经批准且权利确认的条款）")
        lines.append("")
        lines.append(f"- 检索状态：{_value(formal.get('status'))}")
        lines.append(f"- 评估基准日期（显式）：{_value(formal.get('evaluation_reference_date'))}")
        lines.append(f"- 适用范围（显式）：{_value(formal.get('scope'))}")
        groups = formal.get("defect_groups") or []
        lines.append("- 相关病害组：" + ("、".join(groups) if groups else "无"))
        lines.append(f"- 返回/符合条款数：{formal.get('returned_clauses')} / {formal.get('registry_eligible_clauses')}")
        if formal.get("registry_content_hash"):
            lines.append(f"- 条款清单内容哈希：{formal.get('registry_content_hash')}")
        if formal.get("disclosure"):
            lines.append("")
            lines.append(f"说明：{formal['disclosure']}")
            lines.append("")
        for clause in formal.get("clauses") or []:
            effective = clause.get("effective_from")
            if clause.get("effective_until"):
                effective = f"{effective} 至 {clause['effective_until']}"
            body = clause.get("excerpt")
            if body is None:
                body = clause.get("reference_note")
            lines.append(
                f"- `{clause.get('clause_id')}` · {clause.get('source_id')} "
                f"{clause.get('source_version')} · {clause.get('locator')} · 生效 {effective}"
            )
            lines.append(f"  - 内容（{clause.get('content_mode')}）：{body}")
            if clause.get("excerpt_sha256"):
                lines.append(f"  - 摘录 sha256：{clause.get('excerpt_sha256')}")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def render_model_review_markdown(result: dict) -> str:
    """Deterministically render the separate model candidate sidecar for reading."""
    lines = ["# 模型候选解释（独立旁证，非诊断、非评级）", ""]
    lines.append(f"- 状态：{_value(result.get('status'))}")
    lines.append(f"- 模式：{_value(result.get('mode'))}")
    lines.append(f"- 模型：{_value(result.get('model'))}")
    lines.append(f"- 是否影响规则报告：{_value(result.get('canonical_report_affected'))}")
    lines.append(f"- 是否作为确定结论：{_value(result.get('definitive'))}")
    if result.get("assessment_id"):
        lines.append(f"- 对应研判号：{result.get('assessment_id')}")
    if result.get("conflict_not_definitive"):
        lines.append("- 存在未解决冲突：候选解释仅作暂定参考，不作为确定结论。")
    lines.append("")
    _bullets(lines, "说明", result.get("notes"))
    for candidate in result.get("candidates") or []:
        lines.append(f"## {candidate.get('candidate_id', '候选')} · {candidate.get('mechanism_id', '')}")
        lines.append("")
        if candidate.get("mechanism_label"):
            lines.append(f"- 机制词表说明：{candidate['mechanism_label']}")
        lines.append(f"- 机制来源：{'未验证参考机制词表' if candidate.get('mechanism_reference_only') else '未确定/证据不足'}")
        lines.append("")
        lines.append("**支持证据（程序按可信槽位渲染）**")
        lines.append("")
        for entry in candidate.get("support") or []:
            lines.append(f"- [{entry.get('slot')}] {entry.get('kind')} · {entry.get('ref')}：{entry.get('text')}")
        lines.append("")
        lines.append("**反证证据**")
        lines.append("")
        counter = candidate.get("counter_evidence") or []
        if not counter:
            lines.append("- 未选择反证槽位；局限见下方。")
        for entry in counter:
            lines.append(f"- [{entry.get('slot')}] {entry.get('kind')} · {entry.get('ref')}：{entry.get('text')}")
        lines.append("")
        lines.append(f"**局限**：{candidate.get('limitation', '')}")
        lines.append("")
        verification = candidate.get("verification") or {}
        lines.append(f"**具体验证**（{'已列检查' if verification.get('kind') == 'existing_option' else '模型提议检查'}）：{verification.get('text', '')}")
        lines.append("")
    checks = result.get("proposed_checks") or []
    if checks:
        _bullets(lines, "模型提议的新检查（需人工判断，不自动执行）", checks)
    return "\n".join(lines).rstrip() + "\n"
