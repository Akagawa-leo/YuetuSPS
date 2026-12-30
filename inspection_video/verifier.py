"""Render-blocking fact verification for v2 director storyboards (fail-closed).

Four checks, matching the V2.0 plan:
1. Number provenance: every digit sequence in spoken/subtitle/on-screen text must
   equal a claim measurement, a deterministic whitelist approximation of one, or
   a recorded sim date. Anything else is rejected.
2. Banned vocabulary: internal ids, field names, filenames and null markers never
   reach the screen or the narration.
3. Trend lock: while any historical_change claim has trend=None, assertive trend
   or safety-rating phrases are forbidden.
4. Claim binding: every narration sentence carries at least one claim_id that
   exists in the frozen handoff.

Failure raises VideoContractError; the caller decides between hard failure
(deterministic board) and LLM fallback.
"""
from __future__ import annotations

import re

from .contracts import VideoContractError, require, validate_handoff, validate_storyboard_v2
from .director import audience_text, spoken_value

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")
_ID_TOKEN_RE = re.compile(r"\b[A-Z]{1,4}-[0-9a-f]{12,}(?:-\d+)?\b")
_BANNED_SUBSTRINGS = (
    "result.json", "schema_version", "future_risk", "overall_analysis", "conditional_unverified",
    "S0_CURRENT_CONTINUATION", "calibration_unknown", "measurement_status", "measurement_error",
    "claim_id", "evidence_id", "defect_id", "assessment_revision", "handoff_hash", "sha256",
    ".json", ".wav", ".mp4", ".png", "null", "None", "observation_id",
)
_TREND_LOCKED_PHRASES = (
    "确认增长", "已确认扩展", "确认扩展", "持续增长", "趋势增长", "趋势为增", "已经变长", "确定变长",
    "扩展已确认", "安全等级", "风险等级", "危险等级", "结构安全", "已修复", "无需复查", "必须维修", "立即维修",
)
_VISUAL_TEXT_KEYS = ("text",)


def _iter_texts(storyboard: dict):
    """Yield (where, text) for every audience-visible or spoken string."""
    for segment in storyboard["segments"]:
        for shot in segment["shots"]:
            for sentence in shot["narration_sentences"]:
                yield f"{shot['shot_id']}.narration", sentence["text"]
            subtitle = shot.get("subtitle") or {}
            yield f"{shot['shot_id']}.subtitle", subtitle.get("text", "")
            if shot.get("on_screen_value"):
                yield f"{shot['shot_id']}.value", shot["on_screen_value"]["text"]
            for label in shot.get("labels", []):
                yield f"{shot['shot_id']}.label", label
        for row in segment.get("appendix_rows", []):
            yield f"{segment['segment_id']}.appendix", row


def _allowed_number_corpus(handoff: dict) -> set[str]:
    allowed: set[str] = set()
    for claim in handoff["claims"]:
        corpus = "\n".join([claim["text"], *[audience_text(q) for q in claim.get("conditions", []) + claim.get("limitations", [])]])
        allowed.update(_NUMBER_RE.findall(corpus))
        for item in claim.get("measurements", []):
            value = item.get("value")
            if value is None:
                continue
            unit = item.get("unit") or ""
            allowed.add(f"{value:g}")
            approx = spoken_value(float(value), unit)
            allowed.update(_NUMBER_RE.findall(approx))
            if unit == "mm":
                allowed.add(f"{round(float(value) / 1000, 1):g}")
                allowed.add(f"{round(float(value) / 10):g}")
            if unit == "cm2":
                allowed.add(f"{round(float(value) / 100, 1):g}")
    for item in handoff["evidence"]:
        day = item.get("sim_time")
        if day and _DATE_RE.match(str(day)):
            allowed.update(_NUMBER_RE.findall(str(day)))
    as_of = handoff.get("as_of_sim_time")
    if as_of and _DATE_RE.match(str(as_of)):
        allowed.update(_NUMBER_RE.findall(str(as_of)))
    return allowed


def _spoken_and_subtitles(storyboard: dict):
    for segment in storyboard["segments"]:
        for shot in segment["shots"]:
            for sentence in shot["narration_sentences"]:
                yield sentence["text"]
            subtitle = shot.get("subtitle") or {}
            if subtitle.get("text"):
                yield subtitle["text"]


def verify_storyboard(storyboard: dict, handoff: dict) -> dict:
    """Return a pass report or raise VideoContractError on the first violation."""
    validate_handoff(handoff)
    validate_storyboard_v2(storyboard, handoff)
    violations: list[dict] = []
    claims = {c["claim_id"]: c for c in handoff["claims"]}
    allowed_numbers = _allowed_number_corpus(handoff)

    for where, text in _iter_texts(storyboard):
        if not text:
            continue
        if _ID_TOKEN_RE.search(text):
            violations.append({"check": "banned_identifier", "where": where, "text": text[:80]})
        lowered = text.lower()
        for banned in _BANNED_SUBSTRINGS:
            if banned.lower() in lowered:
                violations.append({"check": "banned_vocabulary", "where": where, "text": banned})
        for token in _NUMBER_RE.findall(text):
            if _DATE_RE.match(text.strip()):
                continue
            if token not in allowed_numbers:
                violations.append({"check": "untraceable_number", "where": where, "text": token})

    trend_locked = any(c["type"] == "historical_change" and c.get("trend") is None for c in handoff["claims"])
    if trend_locked:
        for text in _spoken_and_subtitles(storyboard):
            for phrase in _TREND_LOCKED_PHRASES:
                if phrase in text:
                    violations.append({"check": "trend_assertion_locked", "text": phrase})

    for segment in storyboard["segments"]:
        for shot in segment["shots"]:
            for sentence in shot["narration_sentences"]:
                if not sentence.get("claim_ids"):
                    violations.append({"check": "unbound_sentence", "where": shot["shot_id"], "text": sentence.get("text", "")[:60]})
                elif any(cid not in claims for cid in sentence["claim_ids"]):
                    violations.append({"check": "unknown_claim_binding", "where": shot["shot_id"]})

    require(not violations, "verify_failed", repr(violations[:5]))
    return {"ok": True, "checks": ["number_provenance", "banned_vocabulary", "trend_lock", "claim_binding"], "texts_examined": sum(1 for _ in _iter_texts(storyboard))}
