"""AI-director layer: fixed narrative template over frozen claims (storyboard schema 2.0).

The director owns only restructuring and expression rights, never fact rights:
every spoken sentence carries claim_ids, precise values stay on screen, and
spoken numbers are whitelist approximations recomputed by the verifier.
"""
from __future__ import annotations

import re

from .contracts import STORYBOARD_SCHEMA_V2, VideoContractError, finite, identifier, require, validate_handoff

DIRECTOR_VERSION = "director-v2/1.0"
CHAPTERS = ("hook", "question", "first_inspection", "second_inspection", "incomparable", "judgment", "scenarios", "action", "appendix")
VISUAL_TYPES = ("evidence_full", "evidence_zoom", "outline_overlay", "compare_split", "unity_demo", "scenario_demo", "text_conclusion")
_ORDINALS = ("第一次", "第二次", "第三次", "第四次", "第五次")
_SCENE_RE = re.compile(r"的([^。；，,]+?)记录一处(疑似[^。；，,]+?)。")

# 观众展示层：内部值 -> 观众文案（渲染层只消费映射后的文本）
AUDIENCE_MAP = (
    ("S0_CURRENT_CONTINUATION", "现状延续"),
    ("conditional_unverified", "假设情景，尚未发生"),
    ("待验证路径", "假设情景，尚未发生"),
    ("future_risk", "后续可能情景"),
    ("calibration_unknown", "标定待补录"),
    ("measurement_error_unknown", "测量误差待补录"),
    ("task_state_unknown", "任务状态待补录"),
    ("width_unavailable", "宽度未记录"),
    ("8 项阻塞性证据缺口", "多项关键测量信息待补齐"),
)
_INTERNAL_CODE_RE = re.compile(r"（S\d[^）]*）|\(S\d[^)]*\)")
_SCENE_TITLES = (
    ("现状延续", "情景一 · 现状延续"),
    ("受力", "情景二 · 受力条件变化"),
    ("证据不足", "情景三 · 证据不足"),
)
_GAP_RE = re.compile(r"\d+ 项阻塞性证据缺口")


def audience_text(text: str) -> str:
    """Map internal field values to audience-facing copy."""
    out = text
    for internal, public in AUDIENCE_MAP:
        out = out.replace(internal, public)
    out = _INTERNAL_CODE_RE.sub("", out)
    out = _GAP_RE.sub("多项关键测量信息待补齐", out)
    return out


def scenario_title(card_title: str) -> str:
    for prefix, title in _SCENE_TITLES:
        if card_title.startswith(prefix):
            return title
    return "后续可能情景"


def spoken_value(value: float, unit: str) -> str:
    """Deterministic spoken approximation whitelist (verifier recomputes this)."""
    value = float(value)
    if unit == "mm":
        if 450.0 <= value <= 550.0:
            return "约半米"
        if value >= 1000.0:
            return f"约{round(value / 1000, 1):g}米"
        if value >= 200.0:
            return f"约{round(value / 100) / 10:g}米"
        return f"约{round(value / 10):g}厘米"
    if unit == "cm2" and value >= 1000.0:
        return f"约{round(value / 1000, 1):g}平方米"
    return f"约{value:g}{unit}"


_TRIGGER_PHRASES = (
    ("现状延续", "若后续复测没有可重复变化。"),
    ("受力", "若后续出现荷载或受力条件变化。"),
    ("证据不足", "若遮挡与漏拍仍未补齐。"),
)


def _trigger_sentence(title: str) -> str:
    for key, phrase in _TRIGGER_PHRASES:
        if key in title:
            return phrase
    return "若该条件出现。"


def _sentence_estimate(texts: list[str]) -> float:
    body = max(0.0, sum(len(t) for t in texts) / 5.2 - 0.3 * (len(texts) - 1))
    return round(min(7.0, max(2.0, body + 0.4)), 3)


def _claim_facts(claim: dict, evidence: dict) -> tuple[str, str]:
    match = _SCENE_RE.search(claim["text"])
    if match:
        return match.group(1), match.group(2)
    item = evidence.get(claim["evidence_ids"][0]) if claim.get("evidence_ids") else None
    wall = {"left": "左侧墙面", "right": "右侧墙面", "crown": "拱顶", "top": "拱顶"}.get((item or {}).get("wall"), "记录位置")
    return wall, "疑似异常"


def _measurement(claim: dict, metric: str) -> dict | None:
    for item in claim.get("measurements", []):
        if item.get("metric") == metric and item.get("value") is not None:
            return item
    return None


def _shot(shot_id: str, visual_type: str, sentences: list[dict], evidence_ids: list[str], *,
          value: tuple[str, str] | None = None, labels: list[str] = (), highlight: list[str] = (),
          subtitle: str | None = None, scenario: str | None = None, camera_move: str = "push_in",
          duration: float | None = None, target: str | None = None) -> dict:
    require(visual_type in VISUAL_TYPES, "invalid_visual_type", visual_type)
    texts = [s["text"] for s in sentences]
    shot = {
        "shot_id": identifier(shot_id, "shot_id"),
        "duration_seconds": finite(duration, "duration_seconds") if duration is not None else _sentence_estimate(texts),
        "visual_type": visual_type,
        "evidence_ids": list(evidence_ids),
        "camera": {"move": camera_move, "target": target or ("crack_center" if evidence_ids else None)},
        "narration_sentences": sentences,
        "subtitle": {"text": subtitle or (texts[0] if texts else ""), "sync": "sentence_level", "highlight": list(highlight)},
        "labels": [audience_text(x) for x in labels if audience_text(x)],
    }
    if value is not None:
        shot["on_screen_value"] = {"text": value[0], "source_claim": identifier(value[1], "source_claim")}
    if scenario is not None:
        shot["scenario"] = scenario
    return shot


def _sentence(text: str, claim_ids: list[str]) -> dict:
    text = text.strip()
    require(text and text[-1] in "。！？", "invalid_sentence", text)
    require(claim_ids, "sentence_without_claim", text)
    return {"text": text, "claim_ids": list(dict.fromkeys(claim_ids))}


def _labels(claim: dict, cap: int = 2) -> list[str]:
    rows = []
    for raw in claim.get("limitations", []) + claim.get("conditions", []):
        clean = audience_text(raw.rstrip("。"))
        if not clean or len(clean) > 26:
            continue
        if clean not in rows:
            rows.append(clean)
        if len(rows) >= cap:
            break
    return rows


def _segment(segment_id: str, chapter: str, shots: list[dict], claims: list[dict], evidence_ids: list[str], visual_goal: str) -> dict:
    require(chapter in CHAPTERS, "invalid_chapter", chapter)
    narration = "".join(s["text"] for shot in shots for s in shot["narration_sentences"])
    bound = {cid for shot in shots for s in shot["narration_sentences"] for cid in s["claim_ids"]}
    bound |= {shot["on_screen_value"]["source_claim"] for shot in shots if shot.get("on_screen_value")}
    claim_ids = [c["claim_id"] for c in claims]
    require(set(claim_ids) <= bound, "claim_not_bound_to_shot", segment_id)
    return {
        "segment_id": segment_id, "chapter": chapter, "narration": narration, "shots": shots,
        "claim_ids": claim_ids, "required_evidence_ids": list(dict.fromkeys(evidence_ids)),
        "visual_goal": visual_goal, "estimated_duration": round(sum(s["duration_seconds"] for s in shots), 3),
        "avatar_layout": "picture_in_picture",
    }


def build_template(handoff: dict) -> list[dict]:
    """Fill the fixed 8-chapter narrative template from frozen claims."""
    validate_handoff(handoff)
    claims = handoff["claims"]
    evidence = {e["evidence_id"]: e for e in handoff["evidence"]}
    obs_claims = sorted((c for c in claims if c["type"] == "observation" and c.get("evidence_ids")), key=lambda c: evidence[c["evidence_ids"][0]]["sim_time"])
    change = next((c for c in claims if c["type"] == "historical_change" and c.get("measurements")), None)
    overall = next((c for c in claims if c.get("report_card", {}).get("section") == "overall"), None)
    risks = [c for c in claims if c.get("report_card", {}).get("section") == "risk"]
    recs = [c for c in claims if c["type"] == "recommendation"]
    require(len(obs_claims) >= 2 and change is not None, "director_insufficient_claims", "v2 template needs two observations and one change claim")
    require(overall is not None and risks, "director_insufficient_claims", "v2 template needs overall and risk report cards")
    baseline, review = obs_claims[0], obs_claims[1]
    b_eid, r_eid = baseline["evidence_ids"][0], review["evidence_ids"][0]
    b_len = _measurement(baseline, "length")
    r_len = _measurement(review, "length")
    delta = _measurement(change, "length") or change["measurements"][0]
    require(b_len and r_len, "director_insufficient_claims", "length measurements required")
    _, category = _claim_facts(review, evidence)
    b_loc, _ = _claim_facts(baseline, evidence)
    delta_text = f"{delta['value']:+g} {delta['unit']}"
    b_day = evidence[b_eid]["sim_time"]
    r_day = evidence[r_eid]["sim_time"]
    disclosure = audience_text(handoff["disclosure"])
    segments: list[dict] = []

    def seg(chapter: str, shots: list[dict], group: list[dict], eids: list[str], goal: str) -> None:
        segments.append(_segment(f"S{len(segments) + 1:03d}", chapter, shots, group, eids, goal))

    # 0–5s 发现异常：最新观测推近锁定
    seg("hook", [_shot(
        "S001-01", "evidence_zoom", [_sentence(f"最新巡检在{b_loc}记录到一处{category}。", [review["claim_id"]])],
        [r_eid], labels=[disclosure], highlight=[category], camera_move="push_in",
    )], [review], [r_eid], "发现异常：最新记录推近锁定")

    # 5–10s 提出疑问：差值大字卡，口播约数
    seg("question", [_shot(
        "S002-01", "text_conclusion", [
            _sentence(f"两次记录的原始差值{spoken_value(delta['value'], delta['unit'])}。", [change["claim_id"]]),
            _sentence("这个差值说明什么？", [change["claim_id"]]),
        ],
        [b_eid, r_eid], value=(delta_text, change["claim_id"]), labels=[change["conditions"][0]] if change.get("conditions") else [],
        highlight=["原始差值"], camera_move="static", subtitle="两次记录的原始差值",
    )], [change], [b_eid, r_eid], "提出疑问：差值大字卡")

    # 10–20s 第一次巡检：原图 → 放大 → 轮廓
    seg("first_inspection", [
        _shot("S003-01", "evidence_full", [_sentence(f"第一次巡检，记录到这处{category}。", [baseline["claim_id"]])],
              [b_eid], labels=[f"第一次巡检 · {b_day}", *_labels(baseline, 1)], highlight=["第一次巡检"], subtitle=f"第一次巡检 · {b_day}"),
        _shot("S003-02", "evidence_zoom", [_sentence(f"当时记录的{category.replace('疑似', '')}长度{spoken_value(b_len['value'], b_len['unit'])}。", [baseline["claim_id"]])],
              [b_eid], value=(f"{b_len['value']:g} {b_len['unit']}", baseline["claim_id"]), labels=_labels(baseline), highlight=["长度"]),
        _shot("S003-03", "outline_overlay", [_sentence("轮廓增强只是示意，不是新测量。", [baseline["claim_id"]])],
              [b_eid], labels=["轮廓增强示意 · 非测量"], highlight=["示意"]),
    ], [baseline], [b_eid], "第一次巡检：原图、放大与轮廓")

    # 20–30s 第二次巡检：原图 → 轮廓 → 双屏对照 → 范围差异标注
    seg("second_inspection", [
        _shot("S004-01", "evidence_full", [_sentence("第二次巡检，同一位置再次记录。", [review["claim_id"]])],
              [r_eid], labels=[f"第二次巡检 · {r_day}"], highlight=["第二次巡检"], subtitle=f"第二次巡检 · {r_day}"),
        _shot("S004-02", "outline_overlay", [_sentence("这一次看到的范围与第一次不完全相同。", [change["claim_id"]])],
              [r_eid], labels=_labels(change, 1), highlight=["范围"]),
        _shot("S004-03", "compare_split", [_sentence(f"两期原始照片并排，原始差值{spoken_value(delta['value'], delta['unit'])}。", [change["claim_id"]])],
              [b_eid, r_eid], value=(delta_text, change["claim_id"]), labels=["不可比，不判趋势"], highlight=["原始差值"], subtitle="两期原始照片对照"),
        _shot("S004-04", "evidence_full", [_sentence("两次拍摄范围与标定条件存在差异。", [change["claim_id"]])],
              [r_eid], labels=["拍摄范围存在差异"], highlight=["拍摄范围"], camera_move="static", subtitle="拍摄范围差异标注"),
    ], [review, change], [b_eid, r_eid], "第二次巡检：对照与范围差异")

    # 30–42s 解释不可比：coverage 演示（Unity 缺席时 2D 取景框降级）
    seg("incomparable", [
        _shot("S005-01", "unity_demo", [_sentence("演示：目标不动，只改拍摄范围，看到的部分会变化。", [change["claim_id"]])],
              [r_eid, b_eid], labels=["仿真示意｜非历史重现", "固定目标演示可见范围变化"], highlight=["拍摄范围"], camera_move="coverage_demo", scenario="coverage_demo"),
        _shot("S005-02", "unity_demo", [_sentence("所以，多看到一部分，不等于裂缝变长。", [change["claim_id"]])],
              [r_eid, b_eid], labels=["仿真示意｜非历史重现", *_labels(change)], highlight=["不等于"], camera_move="coverage_demo", scenario="coverage_demo"),
    ], [change], [b_eid, r_eid], "解释不可比：固定目标变范围演示")

    # 42–48s 当前判断：唯一整屏文字结论
    seg("judgment", [_shot(
        "S006-01", "text_conclusion", [_sentence("当前条件下，尚无法确认裂缝是否扩展。", [change["claim_id"]])],
        [b_eid, r_eid], labels=["不判趋势 · 无工程安全评级"], highlight=[], camera_move="static", subtitle="当前判断",
    )], [change], [b_eid, r_eid], "当前判断：一句结论")

    # 48–63s 三情景（各一支，5s 左右；完整条件保留在报告与角标）
    scenarios = []
    variants = ("static", "load", "reshoot")
    for i, risk in enumerate(risks[:3]):
        title = scenario_title(risk["report_card"]["title"])
        trigger = _trigger_sentence(risk["report_card"]["title"])
        scenarios.append(_shot(
            f"S007-0{i + 1}", "scenario_demo",
            [_sentence(f"{title}。", [risk["claim_id"]]), _sentence(trigger, [risk["claim_id"]])],
            [r_eid], labels=["假设情景，尚未发生", *_labels(risk, 1)], highlight=[title.split(" · ")[-1]],
            subtitle=title, scenario=variants[i] if i < len(variants) else "static", camera_move="static",
        ))
    seg("scenarios", scenarios, risks[:3], [r_eid], "三情景：条件性分支")

    # 63–72s 下一步行动：recommendations 聚合为一条
    rec = recs[0] if recs else overall
    rec_eids = list(dict.fromkeys(rec.get("evidence_ids", [])))
    rec_extra = "并补齐标定记录" if any("标定" in r["text"] for r in recs[:4]) else ""
    seg("action", [_shot(
        "S008-01", "text_conclusion", [_sentence(f"下一步：同位置同镜头复拍，{rec_extra}。", [rec["claim_id"]])],
        rec_eids, labels=["建议人工复核，不是自动维修指令", "多项关键测量信息待补齐"], highlight=[], camera_move="static", subtitle="下一步行动",
    )], [rec], rec_eids, "下一步行动：复查任务")

    # 片尾附录：边界与待补清单汇总
    appendix_rows = [*_labels(change), *_labels(overall, 1), *([audience_text(risks[0]["limitations"][0])] if risks and risks[0].get("limitations") else []),
                     "建议人工复核，不是自动维修指令", "完整清单见研判报告"]
    seg("appendix", [_shot(
        "S009-01", "text_conclusion", [_sentence("以上分析仅针对本档案，不代表整条路线。", [overall["claim_id"]])],
        [], labels=[], camera_move="static", subtitle="分析边界与待补清单",
    )], [overall], [], "片尾附录")
    segments[-1]["appendix_rows"] = list(dict.fromkeys(appendix_rows))
    return segments


def assemble_v2(handoff: dict, segments: list[dict], target_duration_seconds: float, planner: dict, capabilities: dict | None) -> dict:
    from .contracts import digest, validate_storyboard_v2
    doc = {
        "schema_version": STORYBOARD_SCHEMA_V2, "inspection_id": handoff["inspection_id"],
        "assessment_revision": handoff["assessment_revision"], "handoff_hash": digest(handoff),
        "planner": planner, "target_duration_seconds": target_duration_seconds,
        "estimated_duration_seconds": round(sum(s["estimated_duration"] for s in segments), 3),
        "timing_basis": "estimate_only_replace_with_audio",
        "capabilities": capabilities or {"unity": "not_connected", "avatar": "not_connected"},
        "segments": segments,
        "safety": {"risk_rating_allowed": False, "simulation_truth_allowed": False, "professional_text_source": "frozen_claims_only", "source_mismatch": "reject"},
    }
    return validate_storyboard_v2(doc, handoff)


def direct(handoff: dict, *, target_duration_seconds: float = 90, capabilities: dict | None = None) -> dict:
    """Deterministic director: fixed template, spoken-style narration, shots bound to claims."""
    segments = build_template(handoff)
    return assemble_v2(handoff, segments, target_duration_seconds, {
        "version": DIRECTOR_VERSION, "mode": "v2_director", "llm_used": False,
        "narration_policy": "spoken rewrite; precise values on screen; whitelist approximations only",
    }, capabilities)
