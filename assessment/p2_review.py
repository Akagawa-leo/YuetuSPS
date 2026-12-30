"""P2 evidence-bound model review, investigation and publication rewriting.

This module implements Work Package A on top of the structured 1.1/P2 rule
report.  It never parses generated Markdown as model input: the report is
decomposed into numbered facts (``E*``), hard constraints (``K*``) and
reviewable claims (``C*``).  A model may only decide what happens to claims,
cite known evidence IDs, request controlled tool queries and record competing
hypotheses / suspected rule conflicts.  Facts and hard constraints are copied
verbatim from the rule report into the formal publication and can never be
edited by the model.

Public entry point::

    review_report(report, *, model, tools=None, ...)

* ``report``: structured rule report (``assessment.report.build_report``).
* ``model``: callable ``model(stage, payload) -> dict``; stages are
  ``"review"``, ``"decide"`` and ``"correct"``.  ``None`` selects the
  controlled local-only Ollama transport (localhost/127.0.0.1/::1 only).
* ``tools``: callable ``tools(name, args) -> dict`` returning
  ``{"tool", "status", "records": [{"evidence_id", ...}], ...}``.  Only the
  six whitelisted tool names below are ever dispatched.  ``None`` selects a
  fail-closed unconfigured tool stub that never touches any archive.
* ``planner``: optional callable that receives mandatory/optional recheck
  items plus optional resource/route constraints and returns the final order.

Return value: ``{"review": {...}, "publication": {...}}``.

* ``review`` is the AI review record: per-claim decisions with before/after
  text, citations, hypotheses, investigations, model timings, corrections,
  fallbacks and status.
* ``publication`` is the verified structured formal report with the same
  three top-level chapters as 1.1 (总体分析 / 已有具体研判信息 / 未来风险（条件性分支）)
  plus a deterministic Markdown rendering.  Decisions on claims materially
  change all three chapters and the recheck ordering rather than appending a
  model commentary section.

Default limits: at most 4 distinct tool queries and 1 targeted correction per
report; both configurable.  If the model judges the evidence sufficient it may
return decisions together with an empty query list and finish in one call.
Transport failures/timeouts or unparseable output fall back to the complete
1.1 rule publication.  Per-item validation failures are fail-closed: the
affected claim keeps the rule original marked for human review while the rest
of the reviewed publication remains available.
"""

from __future__ import annotations

import copy
import datetime as _dt
import hashlib
import http.client
import json
import re
import socket
import time
from decimal import Decimal, InvalidOperation

from .contracts import ContractError, canonical_json, loads_strict, validate_report

P2_REVIEW_SCHEMA = "p2-review-record-v1"
P2_PUBLICATION_SCHEMA = "p2-publication-v1"

STAGE_REVIEW = "review"
STAGE_DECIDE = "decide"
STAGE_CORRECT = "correct"

DECISION_TYPES = ("采纳", "修正", "驳回", "补充", "暂缓")
DECISION_KEYS = {
    "claim_id",
    "claim_ids",
    "decision",
    "evidence_ids",
    "counter_evidence_ids",
    "reason",
    "replacement",
    "hypothesis_ids",
    "limits",
    "reopen_when",
}

HYPOTHESIS_KEYS = {
    "hypothesis_id",
    "statement",
    "status",
    "support_evidence_ids",
    "counter_evidence_ids",
    "counter_evidence",
    "evidence_gaps",
    "discrimination",
}

RULE_CONFLICT_KEYS = {"rule_id", "constraint_id", "reason", "evidence_ids"}

RECHECK_PRIORITY_KEYS = {"claim_id", "priority_reason", "distinguishes", "if_result"}

STAGE1_KEYS = {
    "review_notes",
    "queries",
    "decisions",
    "hypotheses",
    "rule_conflicts",
    "recheck_priority",
}
DECIDE_KEYS = {"decisions", "hypotheses", "rule_conflicts", "recheck_priority"}
REVIEW_NOTE_KEYS = {"claim_id", "issue", "proposed_action"}
QUERY_KEYS = {"tool", "args", "purpose", "claim_ids", "hypotheses"}

TOOL_NAMES = (
    "query_history",
    "query_nearby_defects",
    "query_measurement",
    "query_fmea",
    "search_knowledge",
    "request_recheck",
)
TOOL_STATUSES = (
    "ok", "no_records", "not_covered", "not_detected", "request_failed", "not_configured"
)
# Legacy/internal aliases accepted on input and normalised to the B toolbox vocabulary.
TOOL_STATUS_ALIASES = {"no_record": "no_records", "failed": "request_failed"}

TOOL_SPECS = {
    "query_history": {
        "description": "按同一病害和截止日期查询历史，返回匹配质量与各期测量条件。",
        "args": {
            "target_id": "str",
            "archive_id": "str",
            "category": "category",
            "defect_group": "category",
            "as_of_date": "archive_date",
            "cutoff_date": "archive_date",
            "day": "archive_date",
            "days": "list[archive_date]",
            "limit": "int:1-100",
        },
        "required_any": (),
    },
    "query_nearby_defects": {
        "description": "查相邻区域或同批次对照目标，说明选择范围、共同条件和例外。",
        "args": {
            "target_id": "str",
            "archive_id": "str",
            "relation": "relation",
            "max_distance_m": "number",
            "as_of_date": "archive_date",
            "cutoff_date": "archive_date",
            "limit": "int:1-50",
        },
        "required_any": (),
    },
    "query_measurement": {
        "description": "查原测值、标定、单位、测点、覆盖和原图索引；计算由程序完成。",
        "args": {
            "target_id": "str",
            "archive_id": "str",
            "observation_id": "str",
            "metrics": "list[metric]",
            "as_of_date": "archive_date",
            "cutoff_date": "archive_date",
            "day": "archive_date",
            "days": "list[archive_date]",
            "limit": "int:1-200",
        },
        "required_any": (),
    },
    "query_fmea": {
        "description": "查询裂缝、接缝渗漏知识链的部件、机理、指标、候选成因、条件和措施。",
        "args": {
            "defect_group": "category",
            "category": "category",
            "chain_id": "str",
            "as_of_date": "archive_date",
            "cutoff_date": "archive_date",
        },
        "required_any": (),
    },
    "search_knowledge": {
        "description": "检索已有授权资料，返回原文定位、版次、审批状态和适用范围；正式条款检索需显式 as_of_date+scope。",
        "args": {
            "query": "str:long",
            "as_of_date": "knowledge_date",
            "scope": "scope",
            "defect_group": "category",
            "category": "category",
            "backend": "backend",
            "limit": "int:1-24",
            "cutoff_date": "archive_date",
        },
        "required_any": ("query",),
    },
    "request_recheck": {
        "description": "写入待复查候选（默认 propose，不直接控制设备，不得由模型设为已确认/已入队），关联目标、待区分假设和验证条件。",
        "args": {
            "target_id": "str",
            "archive_id": "str",
            "hypothesis_ids": "list[str]",
            "verification_condition": "str:long",
            "action": "str:long",
            "text": "str:long",
            "reason": "str:long",
            "evidence_ids": "list[evidence_id]",
            "priority": "priority",
        },
        "required_any": ("action", "text"),
        "required_all": ("hypothesis_ids", "verification_condition"),
    },
}

_CATEGORY_VALUES = {
    "crack", "seepage", "leak", "leakage", "water", "裂缝", "渗水", "漏水",
}
_RELATION_VALUES = {
    "any", "same_batch", "adjacent_area", "same_batch_control", "adjacent_area_control",
}
_BACKEND_VALUES = {"auto", "lexical", "lightrag"}
_PRIORITY_VALUES = {"high", "normal", "low"}
_METRIC_VALUES = {"length", "width", "area"}
_SCOPE_RE = re.compile(r"\A[a-z][a-z0-9_.-]{1,63}\Z")
_EVIDENCE_ID_ARG_RE = re.compile(r"\A[A-Za-z0-9_.:/\-\u4e00-\u9fff]{1,180}\Z")
_STR_MAX = {
    "query": 1024,
    "verification_condition": 600,
    "action": 600,
    "text": 600,
    "reason": 600,
    "scope": 64,
    "chain_id": 80,
}

DEFAULT_MAX_QUERIES = 4
DEFAULT_MAX_CORRECTIONS = 1
MAX_MODEL_CALLS = 8
MAX_TOOL_RECORDS = 64
MAX_JSON_STRING = 4000
MAX_RESPONSE_BYTES = 262144
MAX_TEXT_LEN = 600

DEFAULT_OLLAMA_HOST = "127.0.0.1"
DEFAULT_OLLAMA_PORT = 11434
DEFAULT_OLLAMA_MODEL = "qwen3.5:9b"
LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")

_DECISION_ID_RE = re.compile(r"\A[A-Za-z][A-Za-z0-9_.:\-]{0,159}\Z")
_HYP_ID_RE = re.compile(r"\A[A-Za-z\u4e00-\u9fff][A-Za-z0-9_.:\-\u4e00-\u9fff]{0,63}\Z")
_DAY_RE = re.compile(r"\A\d{4}-\d{2}-\d{2}\Z")
_NUMBER_RE = re.compile(r"(?<![A-Za-z0-9_])[+-]?\d+(?:\.\d+)?(?![A-Za-z0-9_])")
_UNIT_RE = re.compile(r"(?<![A-Za-z])(mm|cm²|cm2|cm|m)(?![A-Za-z])", re.IGNORECASE)

_GROWTH_TERMS = ("增长", "扩展", "扩大", "加剧", "恶化", "变宽", "延伸", "增加", "发展")
_NEGATION_OR_CONDITION = (
    "不", "未", "无", "非", "暂", "缺", "待", "禁止", "无法", "难以", "是否",
    "假设", "可能", "若", "如果", "一旦", "条件", "仅", "只", "不能排除", "尚",
)
_STRONG_NEGATIONS = ("不", "未", "无", "非", "待", "暂", "缺", "无法", "禁止", "尚未", "难以")
_DEFINITIVE_TERMS = (
    "已确认", "确认是", "确定为", "证实", "证明", "一定是", "必然", "肯定",
    "确诊", "已发生", "显然", "确定为", "已经确认",
)
_CAUSAL_TERMS = ("导致", "引起", "造成", "必然导致", "说明是")
_CORRELATION_TERMS = ("同步", "相邻", "同向", "同批次", "同时")
_CONDITIONAL_MARKERS = ("若", "如果", "一旦", "当", "条件", "假设", "是否", "除非", "待")
_UNCERTAINTY_MARKERS = ("假设", "可能", "待验证", "是否", "待查", "不能排除", "不确定", "待复核", "待补查")
_REOPEN_EXPECTED = "未取得反证"


class ModelTimeoutError(RuntimeError):
    """Raised when the model transport times out."""


class ModelTransportError(RuntimeError):
    """Raised when the model transport is unavailable or returns HTTP failure."""


class ModelResponseError(RuntimeError):
    """Raised when the model response cannot be parsed as a JSON object."""


def _utc_now() -> str:
    return (
        _dt.datetime.now(_dt.timezone.utc)
        .isoformat(timespec="seconds")
        .replace("+00:00", "Z")
    )


def _fmt(value, unit="") -> str:
    if value is None:
        return "未记录"
    if isinstance(value, bool):
        text = "true" if value else "false"
    elif isinstance(value, float):
        text = f"{value:.6f}".rstrip("0").rstrip(".")
        if text in {"", "-0"}:
            text = "0"
    else:
        text = str(value)
    return f"{text} {unit}".strip() if unit else text


def _canon(value) -> str:
    return canonical_json(value)


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _is_str(value, *, min_len=1, max_len=MAX_TEXT_LEN) -> bool:
    return (
        isinstance(value, str)
        and min_len <= len(value.strip()) <= max_len
        and not any(ord(ch) < 32 or ord(ch) == 127 for ch in value)
    )


def _clean_str(value, *, min_len=1, max_len=MAX_TEXT_LEN) -> str | None:
    if not _is_str(value, min_len=min_len, max_len=max_len):
        return None
    return value.strip()


def _sanitize_json(value, *, depth: int = 0):
    """Return a bounded JSON-safe copy of tool/model data."""
    if depth > 6:
        return "…"
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if isinstance(value, float) and (value != value or value in (float("inf"), float("-inf"))):
            return None
        return value
    if isinstance(value, str):
        if len(value) > MAX_JSON_STRING:
            return value[:MAX_JSON_STRING] + "…"
        return value
    if isinstance(value, list):
        return [_sanitize_json(item, depth=depth + 1) for item in value[:MAX_TOOL_RECORDS]]
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            if not isinstance(key, str) or len(key) > 80:
                continue
            result[key] = _sanitize_json(item, depth=depth + 1)
        return result
    return str(value)[:MAX_JSON_STRING]


# ---------------------------------------------------------------------------
# Controlled local Ollama transport and fail-closed default tools
# ---------------------------------------------------------------------------


class LocalOllamaModel:
    """Local-only Ollama chat transport (localhost/127.0.0.1/::1 only).

    No API key, no HTTPS preset, no remote host.  Every call returns a strict
    JSON object; transport/timeout/parse failures raise typed exceptions that
    the pipeline turns into a full 1.1 fallback.
    """

    def __init__(
        self,
        *,
        host: str = DEFAULT_OLLAMA_HOST,
        port: int = DEFAULT_OLLAMA_PORT,
        model: str = DEFAULT_OLLAMA_MODEL,
        timeout: float = 120.0,
    ):
        if host not in LOCAL_HOSTS:
            raise ValueError("local Ollama transport only permits localhost/127.0.0.1/::1")
        if type(port) is not int or not 1 <= port <= 65535:
            raise ValueError("invalid Ollama port")
        if not _is_str(model, min_len=1, max_len=120):
            raise ValueError("invalid Ollama model name")
        if not isinstance(timeout, (int, float)) or not 0 < float(timeout) <= 1800:
            raise ValueError("invalid Ollama timeout")
        self.host = host
        self.port = port
        self.model = model.strip()
        self.model_name = self.model
        self.timeout = float(timeout)

    def _system_prompt(self, stage: str) -> str:
        return (
            "You are the evidence-bound reviewer/decider for tunnel inspection assessment. "
            "You must return one strict JSON object and nothing else. Never modify facts (E*), "
            "hard constraints (K*) or mandatory items. Cite only supplied evidence IDs. "
            f"Current stage: {stage}."
        )

    def __call__(self, stage: str, payload: dict) -> dict:
        body = json.dumps(
            {
                "model": self.model,
                "messages": [
                    {"role": "system", "content": self._system_prompt(stage)},
                    {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
                ],
                "stream": False,
                "format": "json",
                "options": {"temperature": 0, "num_ctx": 32768, "num_predict": 4096},
            },
            ensure_ascii=False,
        ).encode("utf-8")
        connection = http.client.HTTPConnection(self.host, self.port, timeout=self.timeout)
        try:
            connection.request(
                "POST",
                "/api/chat",
                body=body,
                headers={"Content-Type": "application/json"},
            )
            response = connection.getresponse()
            if response.status != 200:
                raise ModelTransportError(f"ollama_http_status:{response.status}")
            raw = response.read(MAX_RESPONSE_BYTES + 1)
            if len(raw) > MAX_RESPONSE_BYTES:
                raise ModelResponseError("oversized_model_response")
            envelope = loads_strict(raw.decode("utf-8"))
            if not isinstance(envelope, dict):
                raise ModelResponseError("invalid_ollama_envelope")
            message = envelope.get("message")
            if not isinstance(message, dict) or not isinstance(message.get("content"), str):
                raise ModelResponseError("invalid_ollama_message")
            parsed = loads_strict(message["content"])
            if not isinstance(parsed, dict):
                raise ModelResponseError("model_output_not_object")
            return parsed
        except (ModelTimeoutError, ModelTransportError, ModelResponseError):
            raise
        except (socket.timeout, TimeoutError) as exc:
            raise ModelTimeoutError(f"ollama_timeout: {exc}") from exc
        except (OSError, http.client.HTTPException) as exc:
            raise ModelTransportError(f"ollama_unavailable: {exc}") from exc
        except (ContractError, ValueError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ModelResponseError(f"ollama_invalid_json: {exc}") from exc
        finally:
            connection.close()


def build_ollama_model(
    *,
    host: str = DEFAULT_OLLAMA_HOST,
    port: int = DEFAULT_OLLAMA_PORT,
    model: str = DEFAULT_OLLAMA_MODEL,
    timeout: float = 120.0,
) -> LocalOllamaModel:
    """Factory for the controlled local Qwen/Ollama transport."""
    return LocalOllamaModel(host=host, port=port, model=model, timeout=timeout)


def unconfigured_tools(name: str, args: dict) -> dict:
    """Fail-closed default tool stub; never reads or writes any archive/queue."""
    return {
        "tool": name,
        "status": "not_configured",
        "records": [],
        "missing_reason": "tool_not_configured",
    }


# ---------------------------------------------------------------------------
# Draft decomposition: facts E*, constraints K*, reviewable claims C*
# ---------------------------------------------------------------------------


def _obs_text(obs: dict) -> str:
    return (
        f"{obs.get('day')} 观测 {obs.get('id')}（{obs.get('category')}/"
        f"{obs.get('category_group')}，{obs.get('wall')} 墙面，{obs.get('camera')} 镜头，"
        f"位置 x={_fmt(obs.get('xM'))} y={_fmt(obs.get('yM'))} z={_fmt(obs.get('zM'))} m，"
        f"时间 {_fmt(obs.get('capturedSec'))} s）："
        f"长度 {_fmt(obs.get('lengthMm'), 'mm')}，宽度 {_fmt(obs.get('widthMm'), 'mm')}，"
        f"面积 {_fmt(obs.get('areaCm2'), 'cm²')}；"
        f"覆盖 {obs.get('coverage') or '未记录'}（{obs.get('coverage_state')}）；"
        f"标定 {obs.get('calibration_version') or '未记录'}；"
        f"镜头状态 {obs.get('camera_status') or '未记录'}；"
        f"历史匹配 {obs.get('decision')}"
        f"（{'匹配同一档案' if obs.get('decision') == 'matched' else '新观测或待复核'}）；"
        f"停车事件 {obs.get('stop_id') or '未记录'}；"
        f"原图 {obs.get('photo') or '缺失'}。"
    )


_OBS_DATA_KEYS = (
    "id", "task", "day", "capturedSec", "stoppedSec", "frame", "camera", "category",
    "category_group", "archive", "decision", "source", "wall", "xM", "yM", "zM",
    "confidence", "lengthMm", "widthMm", "areaCm2", "coverage", "coverage_state",
    "missingReason", "photo", "stop_id", "calibration_version", "length_error_mm",
    "width_error_mm", "area_error_cm2", "camera_status",
)


def _change_text(change: dict) -> str:
    return (
        f"指标 {change.get('metric')}（单位 {change.get('units')}，字段 {change.get('field')}）："
        f"基准日 {_fmt(change.get('baseline_value'))}（观测 {change.get('baseline_observation_id') or '缺失'}，"
        f"覆盖 {change.get('baseline_coverage_state') or '未知'}，标定 {change.get('baseline_calibration_version') or '未记录'}），"
        f"复查日 {_fmt(change.get('review_value'))}（观测 {change.get('review_observation_id') or '缺失'}，"
        f"覆盖 {change.get('review_coverage_state') or '未知'}，标定 {change.get('review_calibration_version') or '未记录'}）；"
        f"原始差值 {_fmt(change.get('raw_delta'))} {change.get('units') or ''}；"
        f"可比 {_fmt(change.get('comparable'))}；趋势 {change.get('trend') or '未判定'}；"
        f"状态 {change.get('status')}；未满足条件 {'、'.join(change.get('trend_reasons') or []) or '无'}；"
        f"说明 {change.get('note') or ''}。"
    )


def _comparability_text(change: dict) -> str:
    return (
        f"可比性硬约束（{change.get('metric')}）：comparable={_fmt(change.get('comparable'))}，"
        f"trend={change.get('trend') or '未判定'}，status={change.get('status')}，"
        f"原始差值={_fmt(change.get('raw_delta'))} {change.get('units') or ''}；"
        f"不满足条件：{'、'.join(change.get('trend_reasons') or []) or '无'}。"
        f"{change.get('note') or ''}"
    )


def _rule_text(rule: dict) -> str:
    day = rule.get("day") or "全局"
    return (
        f"规则 {rule.get('rule_id')}（{day}，状态 {rule.get('state')}）："
        f"{rule.get('title', '')} — {rule.get('message', '')}"
    )


def _claim_quality(text: str) -> bool:
    return bool(text and str(text).strip())


def _link_evidence(text: str, obs_map: dict, change_map: dict, day_map: dict, all_eids: list[str]) -> list[str]:
    linked: list[str] = []
    for obs_id, eid in obs_map.items():
        if obs_id and obs_id in text:
            linked.append(eid)
    metric_words = {"length": ("长度",), "width": ("宽度",), "area": ("面积",)}
    for metric, words in metric_words.items():
        if metric in change_map and any(word in text for word in words):
            if change_map[metric] not in linked:
                linked.append(change_map[metric])
    for key, eid in day_map.items():
        day = None
        if key == "baseline":
            day = None
        if key == "baseline" and ("基准日" in text):
            linked.append(eid)
        elif key == "review" and ("复查日" in text):
            linked.append(eid)
    if "标定" in text or "覆盖" in text:
        for eid in obs_map.values():
            if eid not in linked:
                linked.append(eid)
    if not linked:
        linked = list(all_eids[:6])
    # keep deterministic unique order
    result = []
    for eid in linked:
        if eid not in result:
            result.append(eid)
    return result


def _link_constraints(text: str, constraint_index: list[dict], change_constraints: dict[str, str],
                      rule_constraints: list[dict], mandatory_constraints: list[dict]) -> list[str]:
    linked: list[str] = []

    def add(kid):
        if kid and kid not in linked:
            linked.append(kid)

    words_metrics = {"长度": "length", "宽度": "width", "面积": "area"}
    for word, metric in words_metrics.items():
        if word in text and metric in change_constraints:
            add(change_constraints[metric])
    if "标定" in text:
        for entry in rule_constraints:
            if "CALIBRATION" in str(entry.get("rule_id", "")):
                add(entry["constraint_id"])
        for entry in mandatory_constraints:
            if "calibration" in str(entry.get("code", "")):
                add(entry["constraint_id"])
    if "覆盖" in text:
        for entry in rule_constraints:
            if "COVERAGE" in str(entry.get("rule_id", "")):
                add(entry["constraint_id"])
        for entry in mandatory_constraints:
            if "coverage" in str(entry.get("code", "")):
                add(entry["constraint_id"])
    if "容差" in text or "误差" in text:
        for entry in rule_constraints:
            if entry.get("rule_id") in {"RULE-COMPARISON-CONFIGURED", "RULE-TREND-INTERPRETATION"}:
                add(entry["constraint_id"])
        for entry in mandatory_constraints:
            if entry.get("code") == "trend_conditions_not_configured":
                add(entry["constraint_id"])
    if "任务" in text:
        for entry in rule_constraints:
            if entry.get("rule_id") == "RULE-TASK-EXECUTION":
                add(entry["constraint_id"])
    if "关联" in text or "墙面" in text or "位置" in text:
        for entry in rule_constraints:
            if entry.get("rule_id") == "RULE-ARCHIVE-ASSOCIATION":
                add(entry["constraint_id"])
    return linked


def build_review_draft(report: dict) -> dict:
    """Split a structured rule report into facts E*, constraints K* and claims C*."""
    if not isinstance(report, dict):
        raise ContractError("invalid_report", "report must be an object")
    facts: list[dict] = []
    constraints: list[dict] = []
    claims: list[dict] = []

    def add_fact(kind, text, source_ref, *, ref_id=None, data=None, **extra):
        eid = f"E{len(facts) + 1}"
        entry = {
            "id": eid,
            "kind": kind,
            "text": text,
            "source_ref": source_ref,
            "ref_id": ref_id,
            "data": _sanitize_json(data) if data is not None else None,
        }
        entry.update(extra)
        facts.append(entry)
        return eid

    def add_constraint(kind, text, source_ref, *, ref_id=None, data=None, **extra):
        kid = f"K{len(constraints) + 1}"
        entry = {
            "id": kid,
            "kind": kind,
            "text": text,
            "source_ref": source_ref,
            "ref_id": ref_id,
            "data": _sanitize_json(data) if data is not None else None,
            "immutable": True,
        }
        entry.update(extra)
        constraints.append(entry)
        return kid

    obs_map: dict[str, str] = {}
    all_obs_eids: list[str] = []
    for index, obs in enumerate(report.get("observed_facts") or []):
        data = {key: obs.get(key) for key in _OBS_DATA_KEYS if key in obs}
        eid = add_fact(
            "observation",
            _obs_text(obs),
            f"observed_facts[{index}]",
            ref_id=obs.get("id"),
            data=data,
            day=obs.get("day"),
            category_group=obs.get("category_group"),
            immutable=True,
        )
        obs_map[str(obs.get("id"))] = eid
        all_obs_eids.append(eid)

    for index, obs in enumerate(report.get("pending_review") or []):
        data = {key: obs.get(key) for key in _OBS_DATA_KEYS if key in obs}
        add_fact(
            "pending_observation",
            f"待人工复核观测 {obs.get('id')}（{obs.get('day')}，{obs.get('category')}）："
            "未归入当前档案，不作为历史事实参与比较。",
            f"pending_review[{index}]",
            ref_id=obs.get("id"),
            data=data,
            immutable=True,
        )

    change_map: dict[str, str] = {}
    change_constraints: dict[str, str] = {}
    for index, change in enumerate(report.get("changes") or []):
        eid = add_fact(
            "change",
            _change_text(change),
            f"changes[{index}]",
            ref_id=change.get("metric"),
            data=change,
            metric=change.get("metric"),
            units=change.get("units"),
            immutable=True,
        )
        if change.get("metric"):
            change_map[str(change["metric"])] = eid

    day_map: dict[str, str] = {}
    for key, field in (("baseline", "baseline"), ("review", "review")):
        finding = (report.get("day_findings") or {}).get(field)
        if not isinstance(finding, dict):
            continue
        text = (
            f"{finding.get('day')}（{key}）任务执行状态 {finding.get('execution')}，"
            f"观测状态 {finding.get('observation_status')}，观测 {', '.join(finding.get('observation_ids') or []) or '无'}，"
            f"任务记录 {', '.join(t.get('task_id', '') for t in finding.get('task_states') or []) or '无'}。"
        )
        eid = add_fact(
            "day_finding",
            text,
            f"day_findings.{field}",
            ref_id=finding.get("day"),
            data=finding,
            day=finding.get("day"),
            immutable=True,
        )
        day_map[key] = eid

    # Formal clauses are facts only when the deterministic retrieval produced them.
    formal = report.get("formal_clause_context") or {}
    formal_members: dict[str, str] = {}
    if formal.get("status") == "available":
        for index, clause in enumerate(formal.get("clauses") or []):
            body = clause.get("excerpt")
            if body is None:
                body = clause.get("reference_note")
            eid = add_fact(
                "formal_clause",
                f"正式条款 {clause.get('clause_id')}（{clause.get('source_id')} "
                f"{clause.get('source_version')}，定位 {clause.get('locator')}）：{body}",
                f"formal_clause_context.clauses[{index}]",
                ref_id=clause.get("clause_id"),
                data=clause,
                formal_citation=True,
                immutable=True,
            )
            formal_members[str(clause.get("clause_id"))] = eid

    # Reference material stays reference_only and is never promoted to formal basis.
    knowledge = report.get("knowledge_references") or {}
    for index, citation in enumerate(knowledge.get("citations") or []):
        add_fact(
            "reference",
            f"参考资料 {citation.get('title')}（定位 {citation.get('locator')}，仅参考）：{citation.get('context')}",
            f"knowledge_references.citations[{index}]",
            ref_id=citation.get("id"),
            data={
                key: citation.get(key)
                for key in ("id", "title", "locator", "url", "reference_only", "source_id")
                if key in citation
            },
            reference_only=True,
            immutable=True,
        )
    for index, entry in enumerate(report.get("reference_context") or []):
        mechanism = entry.get("mechanism") or {}
        component = entry.get("component") or {}
        add_fact(
            "reference_chain",
            f"参考链 {entry.get('chain_id')}（仅未验证参考，非正式条文/非确认成因）："
            f"{component.get('name_zh') or component.get('name') or ''} · "
            f"{mechanism.get('summary_zh') or mechanism.get('category') or ''}",
            f"reference_context[{index}]",
            ref_id=entry.get("chain_id"),
            data={
                "chain_id": entry.get("chain_id"),
                "source_ids": entry.get("source_ids"),
                "reference_only": entry.get("reference_only"),
                "non_engineering": entry.get("non_engineering"),
            },
            reference_only=True,
            immutable=True,
        )

    # --- hard constraints K* -------------------------------------------------
    overall = report.get("overall_analysis") or {}
    future = report.get("future_risk") or {}
    scope_ids: list[str] = []
    if overall.get("scope"):
        scope_ids.append(add_constraint(
            "scope", f"总体分析适用范围：{overall['scope']}", "overall_analysis.scope", ref_id="overall_analysis.scope"
        ))
    if future.get("scope"):
        scope_ids.append(add_constraint(
            "scope", f"未来风险适用范围：{future['scope']}", "future_risk.scope", ref_id="future_risk.scope"
        ))
    if future.get("disclaimer"):
        add_constraint(
            "disclaimer", f"未来风险免责声明：{future['disclaimer']}", "future_risk.disclaimer",
            ref_id="future_risk.disclaimer",
        )
    if future.get("basis"):
        add_constraint(
            "basis", f"未来风险分支依据：{future['basis']}", "future_risk.basis", ref_id="future_risk.basis"
        )

    for index, change in enumerate(report.get("changes") or []):
        kid = add_constraint(
            "comparability",
            _comparability_text(change),
            f"changes[{index}]",
            ref_id=change.get("metric"),
            data={
                "metric": change.get("metric"),
                "units": change.get("units"),
                "raw_delta": change.get("raw_delta"),
                "comparable": change.get("comparable"),
                "trend": change.get("trend"),
                "status": change.get("status"),
                "trend_reasons": change.get("trend_reasons"),
            },
            metric=change.get("metric"),
            comparable=change.get("comparable"),
            trend=change.get("trend"),
            evidence_id=change_map.get(str(change.get("metric"))),
            immutable=True,
        )
        if change.get("metric"):
            change_constraints[str(change["metric"])] = kid

    rule_constraints: list[dict] = []
    for index, rule in enumerate(report.get("rule_results") or []):
        kid = add_constraint(
            "rule_state",
            _rule_text(rule),
            f"rule_results[{index}]",
            ref_id=rule.get("rule_id"),
            data={
                "rule_id": rule.get("rule_id"),
                "day": rule.get("day"),
                "state": rule.get("state"),
                "title": rule.get("title"),
                "message": rule.get("message"),
                "version": rule.get("version"),
            },
            rule_id=rule.get("rule_id"),
            rule_state=rule.get("state"),
            day=rule.get("day"),
            immutable=True,
        )
        rule_constraints.append({"constraint_id": kid, "rule_id": rule.get("rule_id"), "day": rule.get("day")})

    mandatory_constraints: list[dict] = []
    for index, gap in enumerate(report.get("missing_evidence") or []):
        if gap.get("blocking"):
            kid = add_constraint(
                "mandatory",
                f"必做项（{gap.get('code')}，{gap.get('day') or '全局'}）：{gap.get('message')}",
                f"missing_evidence[{index}]",
                ref_id=gap.get("code"),
                data={
                    "code": gap.get("code"),
                    "day": gap.get("day"),
                    "observation_id": gap.get("observation_id"),
                    "message": gap.get("message"),
                    "blocking": True,
                },
                code=gap.get("code"),
                day=gap.get("day"),
                observation_id=gap.get("observation_id"),
                immutable=True,
            )
            mandatory_constraints.append({"constraint_id": kid, "code": gap.get("code")})
        else:
            add_constraint(
                "evidence_gap",
                f"证据缺口（{gap.get('code')}，{gap.get('day') or '全局'}，非阻塞）：{gap.get('message')}",
                f"missing_evidence[{index}]",
                ref_id=gap.get("code"),
                data={
                    "code": gap.get("code"),
                    "day": gap.get("day"),
                    "observation_id": gap.get("observation_id"),
                    "message": gap.get("message"),
                    "blocking": False,
                    "reference_only": gap.get("reference_only"),
                },
                code=gap.get("code"),
                day=gap.get("day"),
                immutable=True,
            )

    add_constraint(
        "formal_applicability",
        f"正式条款检索（硬约束）：状态 {formal.get('status')}，评估基准日期 "
        f"{formal.get('evaluation_reference_date') or '未指定'}，适用范围 {formal.get('scope') or '未指定'}，"
        f"批准可用条款 {formal.get('returned_clauses', 0)} 条；{formal.get('disclosure') or ''}",
        "formal_clause_context",
        ref_id=formal.get("status"),
        data={
            "status": formal.get("status"),
            "evaluation_reference_date": formal.get("evaluation_reference_date"),
            "scope": formal.get("scope"),
            "returned_clauses": formal.get("returned_clauses"),
            "disclosure": formal.get("disclosure"),
        },
        immutable=True,
    )

    for index, text in enumerate(overall.get("limitations") or []):
        add_constraint(
            "limitation", str(text), f"overall_analysis.limitations[{index}]", ref_id=f"limitations[{index}]"
        )
    for index, text in enumerate(overall.get("unknowns") or []):
        add_constraint(
            "unknown", str(text), f"overall_analysis.unknowns[{index}]", ref_id=f"unknowns[{index}]"
        )

    for b_index, branch in enumerate(future.get("branches") or []):
        branch_id = branch.get("branch_id")
        for index, text in enumerate(branch.get("unknowns") or []):
            add_constraint(
                "branch_unknown",
                str(text),
                f"future_risk.branches[{b_index}].unknowns[{index}]",
                ref_id=branch_id,
                branch_id=branch_id,
                immutable=True,
            )
        for index, text in enumerate(branch.get("limitations") or []):
            add_constraint(
                "branch_limitation",
                str(text),
                f"future_risk.branches[{b_index}].limitations[{index}]",
                ref_id=branch_id,
                branch_id=branch_id,
                immutable=True,
            )

    all_eids = [fact["id"] for fact in facts]

    # --- reviewable claims C* ------------------------------------------------
    def add_claim(kind, section, text, source_ref, *, branch_id=None, evidence_ids=None, **extra):
        cid = f"C{len(claims) + 1}"
        if evidence_ids is None:
            evidence_ids = _link_evidence(text, obs_map, change_map, day_map, all_eids)
        constraint_ids = _link_constraints(
            text, constraints, change_constraints, rule_constraints, mandatory_constraints
        )
        claim = {
            "id": cid,
            "kind": kind,
            "section": section,
            "branch_id": branch_id,
            "text": text,
            "source_ref": source_ref,
            "evidence_ids": evidence_ids,
            "constraint_ids": constraint_ids,
            "immutable": False,
        }
        claim.update(extra)
        claims.append(claim)
        return cid

    if overall.get("summary"):
        add_claim("summary", "overall", overall["summary"], "overall_analysis.summary")
    for index, text in enumerate(overall.get("supporting_facts") or []):
        add_claim(
            "interpretation", "overall", text, f"overall_analysis.supporting_facts[{index}]"
        )
    for index, text in enumerate(overall.get("recheck_conditions") or []):
        add_claim(
            "recheck_suggestion", "specific", text, f"overall_analysis.recheck_conditions[{index}]",
            recheck=True,
        )
    for index, text in enumerate(overall.get("trackable_conditions") or []):
        add_claim(
            "condition", "overall", text, f"overall_analysis.trackable_conditions[{index}]"
        )
    for index, text in enumerate(overall.get("escalation_conditions") or []):
        add_claim(
            "condition", "overall", text, f"overall_analysis.escalation_conditions[{index}]"
        )
    for index, text in enumerate(report.get("followup_actions") or []):
        if not _claim_quality(text):
            continue
        add_claim(
            "recommendation", "specific", text, f"followup_actions[{index}]", recheck=True
        )
    for b_index, branch in enumerate(future.get("branches") or []):
        branch_id = branch.get("branch_id")
        prefix = f"future_risk.branches[{b_index}]"
        if branch.get("condition"):
            add_claim(
                "condition", "future_risk", branch["condition"], f"{prefix}.condition",
                branch_id=branch_id,
            )
        for index, text in enumerate(branch.get("supporting_facts") or []):
            add_claim(
                "interpretation", "future_risk", text, f"{prefix}.supporting_facts[{index}]",
                branch_id=branch_id,
            )
        for index, text in enumerate(branch.get("trackable_conditions") or []):
            add_claim(
                "condition", "future_risk", text, f"{prefix}.trackable_conditions[{index}]",
                branch_id=branch_id,
            )
        for index, text in enumerate(branch.get("recheck_conditions") or []):
            add_claim(
                "recheck_suggestion", "future_risk", text, f"{prefix}.recheck_conditions[{index}]",
                branch_id=branch_id, recheck=True,
            )
        for index, text in enumerate(branch.get("escalation_conditions") or []):
            add_claim(
                "condition", "future_risk", text, f"{prefix}.escalation_conditions[{index}]",
                branch_id=branch_id,
            )

    draft = {
        "assessment_id": report.get("assessment_id"),
        "experiment_id": report.get("experiment_id"),
        "archive_id": report.get("archive_id"),
        "report_status": report.get("status"),
        "baseline_day": report.get("baseline_day"),
        "review_day": report.get("review_day"),
        "facts": facts,
        "constraints": constraints,
        "claims": claims,
        "index": {
            "observation_fact_ids": obs_map,
            "change_fact_ids": change_map,
            "day_fact_ids": day_map,
            "formal_fact_ids": formal_members,
            "change_constraint_ids": change_constraints,
            "rule_constraints": rule_constraints,
            "mandatory_constraints": mandatory_constraints,
            "scope_constraint_ids": scope_ids,
            "claim_ids_by_source": {claim["source_ref"]: claim["id"] for claim in claims},
        },
    }
    draft["draft_hash"] = _sha256_text(
        _canon(
            {
                "assessment_id": draft["assessment_id"],
                "facts": facts,
                "constraints": constraints,
                "claims": claims,
            }
        )
    )
    return draft


# ---------------------------------------------------------------------------
# Tool argument validation and controlled execution
# ---------------------------------------------------------------------------


def _contains_forbidden_chars(value: str) -> bool:
    return any(ord(ch) < 32 or ord(ch) == 127 for ch in value) or "\x00" in value


def _valid_day(value) -> bool:
    if not isinstance(value, str) or not _DAY_RE.fullmatch(value):
        return False
    try:
        _dt.date.fromisoformat(value)
    except ValueError:
        return False
    return True


def validate_tool_call(name: str, args, report: dict) -> tuple[bool, str, dict]:
    """Strictly whitelist tool names and the safe model-facing argument subset.

    Argument names deliberately mirror the Work Package B toolbox (``target_id``,
    ``cutoff_date``, ``max_distance_m``, ...).  Machine-control or queue-confirming
    keys (``mode``, ``confirmed``, SQL/path keys, ...) are never accepted from the
    model and are rejected as unknown args.  Archive reads may never reach past
    the report's review day.
    """
    if name not in TOOL_SPECS:
        return False, "unknown_tool", {}
    if not isinstance(args, dict):
        return False, "args_not_object", {}
    spec = TOOL_SPECS[name]
    allowed = spec["args"]
    extra = sorted(set(args) - set(allowed))
    if extra:
        return False, f"unknown_tool_args:{','.join(extra)}", {}
    for key in spec.get("required_all", ()):
        if args.get(key) in (None, "", []):
            return False, "missing_required_tool_arg", {}
    required_any = spec.get("required_any", ())
    if required_any and not any(args.get(key) not in (None, "", []) for key in required_any):
        return False, "missing_required_tool_arg", {}
    review_day = report.get("review_day")
    cleaned: dict = {}

    def check_date(key, value, *, bound_to_review):
        if not _valid_day(value):
            return f"invalid_arg:{key}"
        if bound_to_review and review_day and value > review_day:
            return "future_date_not_allowed"
        return None

    for key, value in args.items():
        if value is None:
            continue
        kind = allowed[key]
        if kind.startswith("int:"):
            low, high = (int(part) for part in kind.split(":", 1)[1].split("-"))
            if type(value) is not int or not low <= value <= high:
                return False, f"invalid_arg:{key}", {}
            cleaned[key] = value
        elif kind == "str" or kind.startswith("str:"):
            max_len = _STR_MAX.get(key, 200) if kind.endswith(":long") else _STR_MAX.get(key, 200)
            if not _is_str(value, min_len=1, max_len=max_len) or _contains_forbidden_chars(value):
                return False, f"invalid_arg:{key}", {}
            if ".." in value:
                return False, f"invalid_arg:{key}", {}
            cleaned[key] = value.strip()
        elif kind == "category":
            if not _is_str(value, min_len=1, max_len=80) or value.strip().lower() not in _CATEGORY_VALUES:
                return False, f"invalid_arg:{key}", {}
            cleaned[key] = value.strip().lower()
        elif kind == "relation":
            if not isinstance(value, str) or value.strip() not in _RELATION_VALUES:
                return False, f"invalid_arg:{key}", {}
            cleaned[key] = value.strip()
        elif kind == "scope":
            if not isinstance(value, str) or not _SCOPE_RE.fullmatch(value.strip()):
                return False, f"invalid_arg:{key}", {}
            cleaned[key] = value.strip()
        elif kind == "backend":
            if not isinstance(value, str) or value.strip() not in _BACKEND_VALUES:
                return False, f"invalid_arg:{key}", {}
            cleaned[key] = value.strip()
        elif kind == "priority":
            if not isinstance(value, str) or value.strip() not in _PRIORITY_VALUES:
                return False, f"invalid_arg:{key}", {}
            cleaned[key] = value.strip()
        elif kind == "archive_date":
            problem = check_date(key, value, bound_to_review=True)
            if problem:
                return False, problem, {}
            cleaned[key] = value
        elif kind == "knowledge_date":
            # search_knowledge as_of_date is the explicit document validity date.
            problem = check_date(key, value, bound_to_review=False)
            if problem:
                return False, problem, {}
            cleaned[key] = value
        elif kind == "number":
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                return False, f"invalid_arg:{key}", {}
            if key in {"max_distance_m", "max_radius_m"} and not 0 <= float(value) <= 100:
                return False, f"invalid_arg:{key}", {}
            cleaned[key] = value
        elif kind == "bool":
            if type(value) is not bool:
                return False, f"invalid_arg:{key}", {}
            cleaned[key] = value
        elif kind == "list[str]" or kind == "list[metric]" or kind == "list[evidence_id]":
            if not isinstance(value, list) or not 1 <= len(value) <= 8:
                return False, f"invalid_arg:{key}", {}
            items = []
            for item in value:
                if not isinstance(item, str):
                    return False, f"invalid_arg:{key}", {}
                item = item.strip()
                if kind == "list[metric]":
                    if item not in _METRIC_VALUES:
                        return False, f"invalid_arg:{key}", {}
                elif kind == "list[evidence_id]":
                    if not _EVIDENCE_ID_ARG_RE.fullmatch(item):
                        return False, f"invalid_arg:{key}", {}
                elif not _is_str(item, min_len=1, max_len=120) or _contains_forbidden_chars(item):
                    return False, f"invalid_arg:{key}", {}
                items.append(item)
            if len(set(items)) != len(items):
                return False, f"invalid_arg:{key}", {}
            cleaned[key] = items
        elif kind == "list[archive_date]":
            if not isinstance(value, list) or not 1 <= len(value) <= 8:
                return False, f"invalid_arg:{key}", {}
            for item in value:
                problem = check_date(key, item, bound_to_review=True)
                if problem:
                    return False, problem, {}
            cleaned[key] = list(value)
        else:
            return False, f"invalid_arg:{key}", {}
    # Conflicting alias dates are rejected before any tool is called.
    if "as_of_date" in cleaned and "cutoff_date" in cleaned and cleaned["as_of_date"] != cleaned["cutoff_date"]:
        if name != "search_knowledge":
            return False, "conflicting_date_args", {}
    if "target_id" in cleaned and "archive_id" in cleaned and cleaned["target_id"] != cleaned["archive_id"]:
        return False, "conflicting_target_args", {}
    return True, "", cleaned


def _normalize_tool_result(name: str, args: dict, raw, used_ids: set[str]) -> tuple[dict, list[str]]:
    errors: list[str] = []
    if not isinstance(raw, dict):
        return {
            "tool": name,
            "args": args,
            "status": "request_failed",
            "records": [],
            "evidence_ids": [],
            "missing_reason": "invalid_tool_result",
        }, ["invalid_tool_result"]
    status = raw.get("status")
    if isinstance(status, str):
        status = TOOL_STATUS_ALIASES.get(status, status)
    missing_reason = raw.get("missing_reason")
    if status not in TOOL_STATUSES:
        errors.append("invalid_tool_status")
        missing_reason = missing_reason or "invalid_tool_status"
        status = "request_failed"
    records_raw = raw.get("records", [])
    if not isinstance(records_raw, list):
        errors.append("invalid_records")
        missing_reason = missing_reason or "invalid_records"
        records_raw = []
        status = "request_failed"
    if len(records_raw) > MAX_TOOL_RECORDS:
        errors.append("too_many_records")
        missing_reason = "too_many_records"
        records_raw = []
        status = "request_failed"
    records: list[dict] = []
    for item in records_raw:
        if not isinstance(item, dict):
            errors.append("invalid_record")
            continue
        eid = item.get("evidence_id")
        if not isinstance(eid, str) or not _EVIDENCE_ID_ARG_RE.fullmatch(eid):
            errors.append("missing_evidence_id")
            continue
        try:
            json.dumps(item, ensure_ascii=False, allow_nan=False)
        except (TypeError, ValueError):
            errors.append("non_json_record")
            continue
        rec = _sanitize_json(item)
        base = eid
        suffix = 1
        while eid in used_ids:
            eid = f"{base}-T{suffix}"
            suffix += 1
        used_ids.add(eid)
        if eid != base:
            rec["source_evidence_id"] = base
        rec["evidence_id"] = eid
        rec.setdefault("tool", name)
        records.append(rec)
    if errors and not records and status != "request_failed":
        status = "request_failed"
        missing_reason = missing_reason or errors[0]
    if status == "ok" and not records:
        status = "no_records"
        missing_reason = missing_reason or "empty_records"
    if status == "ok" and not missing_reason:
        missing_reason = None
    result = {
        "tool": name,
        "args": args,
        "status": status,
        "records": records,
        "evidence_ids": [record["evidence_id"] for record in records],
        "missing_reason": missing_reason,
    }
    for key, value in raw.items():
        if key in {"tool", "status", "records", "evidence_ids", "missing_reason"}:
            continue
        if key == "args":
            continue
        result[key] = _sanitize_json(value)
    if errors:
        result["invalid_records"] = errors
    return result, errors


def _execute_queries(
    queries: list[dict],
    *,
    tools,
    report: dict,
    draft: dict,
    cache: dict | None,
    batch_key: str,
    max_queries: int,
) -> tuple[list[dict], list[dict], list[dict], list[dict], list[dict]]:
    distinct: list[dict] = []
    seen: set[str] = set()
    duplicates: list[dict] = []
    for query in queries:
        key = f"{query['tool']}::{_canon(query['args'])}"
        if key in seen:
            duplicates.append({"tool": query["tool"], "args": query["args"], "reason": "duplicate_query"})
            continue
        seen.add(key)
        distinct.append(query)
    capped = distinct[:max_queries]
    dropped = [
        {"tool": query["tool"], "args": query["args"], "reason": "max_queries_exceeded"}
        for query in distinct[max_queries:]
    ]
    used_ids = {fact["id"] for fact in draft["facts"]}
    investigations: list[dict] = []
    recheck_requests: list[dict] = []
    for query in capped:
        cache_key = f"{batch_key}::{query['tool']}::{_canon(query['args'])}"
        cached = bool(cache is not None and cache_key in cache)
        tool_error = None
        duration = 0.0
        if cached:
            raw = copy.deepcopy(cache[cache_key])
        else:
            started = time.perf_counter()
            try:
                raw = tools(query["tool"], copy.deepcopy(query["args"]))
            except (socket.timeout, TimeoutError) as exc:
                duration = (time.perf_counter() - started) * 1000.0
                tool_error = ("timeout", str(exc))
                raw = None
            except Exception as exc:  # tool failure never crashes the review
                duration = (time.perf_counter() - started) * 1000.0
                tool_error = ("exception", f"{type(exc).__name__}: {exc}")
                raw = None
            else:
                duration = (time.perf_counter() - started) * 1000.0
                if cache is not None and isinstance(raw, dict):
                    try:
                        json.dumps(raw, ensure_ascii=False, allow_nan=False)
                    except (TypeError, ValueError):
                        pass
                    else:
                        cache[cache_key] = _sanitize_json(copy.deepcopy(raw))
        if tool_error is not None:
            raw = {
                "tool": query["tool"],
                "status": "request_failed",
                "records": [],
                "missing_reason": f"tool_{tool_error[0]}",
                "error_detail": tool_error[1][:200],
            }
        normalized, errors = _normalize_tool_result(query["tool"], query["args"], raw, used_ids)
        investigation = {
            "tool": query["tool"],
            "args": query["args"],
            "status": normalized["status"],
            "records": normalized["records"],
            "evidence_ids": normalized["evidence_ids"],
            "missing_reason": normalized.get("missing_reason"),
            "missing": normalized.get("missing"),
            "cached": cached,
            "duration_ms": round(duration, 3),
            "purpose": query.get("purpose"),
            "claim_ids": query.get("claim_ids") or [],
            "hypotheses": query.get("hypotheses") or [],
            "result": normalized,
        }
        if errors:
            investigation["validation_errors"] = errors
        investigations.append(investigation)
        if query["tool"] == "request_recheck":
            recheck_requests.append(
                {
                    "args": query["args"],
                    "status": normalized["status"],
                    "missing_reason": normalized.get("missing_reason"),
                    "claim_ids": query.get("claim_ids") or [],
                    "hypotheses": query.get("hypotheses") or [],
                }
            )
    return investigations, duplicates, dropped, recheck_requests, [
        {"tool": q["tool"], "args": q["args"]} for q in capped
    ]


# ---------------------------------------------------------------------------
# Text semantic checks
# ---------------------------------------------------------------------------


def _number_tokens(text: str) -> set[str]:
    tokens: set[str] = set()
    if not isinstance(text, str):
        return tokens
    for match in _NUMBER_RE.finditer(text):
        raw = match.group(0).lstrip("+")
        try:
            canon = str(Decimal(raw).normalize())
        except (InvalidOperation, ValueError):
            continue
        if canon in {"-0", "0"}:
            canon = "0"
        tokens.add(canon)
    return tokens


def _allowed_corpus_checks(corpus_texts: list[str]) -> tuple[set[str], str]:
    numbers: set[str] = set()
    for text in corpus_texts:
        numbers |= _number_tokens(text)
    return numbers, "\n".join(corpus_texts).lower()


def _number_unit_violations(text: str, corpus_texts: list[str]) -> list[str]:
    errors: list[str] = []
    allowed_numbers, allowed_text = _allowed_corpus_checks(corpus_texts)
    for token in sorted(_number_tokens(text) - allowed_numbers):
        errors.append(f"unsupported_number:{token}")
    for match in _UNIT_RE.finditer(text or ""):
        unit = match.group(1).lower()
        if unit not in allowed_text:
            errors.append(f"unsupported_unit:{unit}")
    return errors


def _has_unnegated(text: str, terms) -> bool:
    if not isinstance(text, str):
        return False
    for term in terms:
        start = 0
        while True:
            index = text.find(term, start)
            if index < 0:
                break
            prefix = text[max(0, index - 12):index]
            if not any(marker in prefix for marker in _NEGATION_OR_CONDITION):
                return True
            start = index + len(term)
    return False


def _growth_violation(text: str, *, allow_unnegated: bool, require_uncertainty: bool) -> str | None:
    if allow_unnegated:
        return None
    has_growth = any(term in (text or "") for term in _GROWTH_TERMS)
    if not has_growth:
        return None
    if require_uncertainty:
        if any(marker in (text or "") for marker in _UNCERTAINTY_MARKERS):
            # Even with a hypothesis marker, unnegated growth in an assertive
            # clause is tolerated only when explicitly marked as hypothesis text.
            return None
        return "unfounded_growth_claim"
    if _has_unnegated(text, _GROWTH_TERMS):
        return "unfounded_growth_claim"
    return None


def _definitive_violation(text: str) -> str | None:
    if not isinstance(text, str):
        return None
    for term in _DEFINITIVE_TERMS:
        start = 0
        while True:
            index = text.find(term, start)
            if index < 0:
                break
            prefix = text[max(0, index - 6):index]
            if not any(marker in prefix for marker in ("不", "未", "无", "非", "待", "尚", "否", "需")):
                return f"definitive_claim:{term}"
            start = index + len(term)
    return None


def _causality_violation(text: str) -> str | None:
    if not isinstance(text, str):
        return None
    if any(word in text for word in _CAUSAL_TERMS) and any(
        word in text for word in _CORRELATION_TERMS
    ):
        return "causality_from_correlation"
    return None


def _condition_violation(text: str, *, required: bool) -> str | None:
    if not required:
        return None
    if not any(marker in (text or "") for marker in _CONDITIONAL_MARKERS):
        return "condition_lost"
    return None


def _negation_loss_violation(original: str, replacement: str) -> str | None:
    original = original or ""
    replacement = replacement or ""
    had_negation = any(term in original for term in _STRONG_NEGATIONS)
    if not had_negation:
        return None
    if not any(term in replacement for term in _STRONG_NEGATIONS):
        return "negation_lost"
    return None


def _model_text_errors(
    text: str,
    *,
    corpus_texts: list[str],
    growth_allow_unnegated: bool = False,
    growth_require_uncertainty: bool = False,
    check_definitive: bool = False,
    check_causality: bool = True,
    condition_required: bool = False,
    original_text: str | None = None,
) -> list[dict]:
    errors: list[dict] = []
    if not isinstance(text, str):
        return [{"code": "not_text", "message": "文本必须为字符串"}]
    for code in _number_unit_violations(text, corpus_texts):
        errors.append({"code": code.split(":", 1)[0], "message": code, "detail": code})
    growth = _growth_violation(
        text, allow_unnegated=growth_allow_unnegated, require_uncertainty=growth_require_uncertainty
    )
    if growth:
        errors.append({"code": growth, "message": "不可比/未判定条件不允许断言增长或扩展"})
    if check_definitive:
        definitive = _definitive_violation(text)
        if definitive:
            errors.append({"code": "hypothesis_as_fact", "message": definitive, "detail": definitive})
    if check_causality:
        causal = _causality_violation(text)
        if causal:
            errors.append({"code": causal, "message": "禁止把相邻或同步当作因果"})
    if condition_required:
        cond = _condition_violation(text, required=True)
        if cond:
            errors.append({"code": cond, "message": "未来条件分支必须保留条件表述"})
    if original_text is not None:
        neg = _negation_loss_violation(original_text, text)
        if neg:
            errors.append({"code": neg, "message": "修改后丢失了原有否定/限制表述"})
    return errors


# ---------------------------------------------------------------------------
# Model payloads and output validation
# ---------------------------------------------------------------------------


def _review_schema_hints() -> dict:
    """Exact output field shapes shared by first-pass and correction calls."""
    return {
        "strict_keys": (
            "No extra object keys are allowed. Do not use aliases or add constraint_ids, "
            "claims, facts, or rule fields. Each decision MUST have scalar claim_id=C*; "
            "non-immutable facts E*, constraints K*, and mandatory items must not be returned as changes."
        ),
        "decision_schema": {
            "claim_id": "single required C* id (primary claim)",
            "claim_ids": "optional [C*, ...] including the primary, only to merge duplicates",
            "decision": "采纳|修正|驳回|补充|暂缓",
            "evidence_ids": "[existing E* or tool evidence_id]",
            "counter_evidence_ids": "[existing ids] optional",
            "reason": "short reason",
            "replacement": "required text for 修正/补充/暂缓",
            "hypothesis_ids": "required non-empty for 补充; must reference hypotheses[].hypothesis_id",
            "limits": "[limitation strings]; required for 修正/暂缓",
            "reopen_when": "required for 暂缓",
        },
        "hypothesis_schema": {
            "hypothesis_id": "H_* (unique)",
            "statement": "competing explanation, not asserted as fact",
            "support_evidence_ids": "[existing evidence ids]",
            "counter_evidence_ids": "[existing evidence ids]; empty only when no counter evidence exists",
            "counter_evidence": "write exactly 未取得反证 when counter_evidence_ids is empty",
            "evidence_gaps": "[missing information strings]",
            "discrimination": "how to distinguish this hypothesis",
        },
        "recheck_priority_schema": {
            "claim_id": "existing claim C* with recheck=true",
            "priority_reason": "why this check first",
            "distinguishes": "[hypothesis_id, ...] from hypotheses[].hypothesis_id",
            "if_result": "object mapping hypothesis_id -> handling text; keys must be in distinguishes and equal distinguishes when there are 2+ hypotheses",
        },
        "queries_schema": {
            "tool": "one of allowed_tools keys",
            "args": (
                "object accepted by that tool. target_id and archive_id identify the TARGET ARCHIVE "
                "A* from the input facts, never an observation id; when both are present they must "
                "equal the archive_id supplied by the caller. Put observation ids only in "
                "observation_id. Use an explicit cutoff_date/as_of_date from the supplied input, "
                "never a future date. For query_nearby_defects, relation may only be one of "
                "same_batch, adjacent_area, same_batch_control, adjacent_area_control, any; "
                "omit relation to include all permitted comparison targets. "
                "request_recheck must omit mode/confirmed."
            ),
            "purpose": "why this request could change judgement",
            "claim_ids": "[C*] existing ids",
            "hypotheses": "[H_*, ...]",
        },
    }


def _stage1_payload(draft: dict, *, max_queries: int, max_corrections: int) -> dict:
    return {
        "stage": STAGE_REVIEW,
        "assessment_id": draft["assessment_id"],
        "experiment_id": draft["experiment_id"],
        "archive_id": draft["archive_id"],
        "draft_hash": draft["draft_hash"],
        "report_status": draft["report_status"],
        "baseline_day": draft["baseline_day"],
        "review_day": draft["review_day"],
        "facts": draft["facts"],
        "constraints": draft["constraints"],
        "claims": draft["claims"],
        "limits": {"max_queries": max_queries, "max_corrections": max_corrections},
        "allowed_tools": {
            name: {
                "description": TOOL_SPECS[name]["description"],
                "args": TOOL_SPECS[name]["args"],
                "required_any": list(TOOL_SPECS[name]["required_any"]),
            }
            for name in TOOL_NAMES
        },
        "instructions": {
            "argument_conventions": {
                "target_id": draft["archive_id"],
                "archive_id": draft["archive_id"],
                "cutoff_date": draft["review_day"],
                "note": "These are the caller's archive identity and allowed cutoff, not an observation or new evidence.",
            },
            "output": (
                "Return one JSON object with keys review_notes, queries, decisions, hypotheses, "
                "rule_conflicts, recheck_priority. In the review stage return review_notes and "
                "queries (0..max_queries distinct tool requests, each {tool,args,purpose,claim_ids,hypotheses}) "
                "that would change the judgement. Default to review_notes plus at least one relevant "
                "query before deciding. If a relevant allowed tool could supply missing measurement, "
                "calibration or nearby comparison evidence, issue that query instead of guessing or "
                "assuming no further evidence exists. Only when the supplied evidence is already "
                "complete for every decision and no allowed tool could add material evidence may you "
                "return queries=[] together with complete decisions/hypotheses/rule_conflicts/"
                "recheck_priority to finish in one call."
            ),
            "decision_rules": (
                "Decisions must cover every claim C* exactly once (claim_ids may merge duplicates while "
                "preserving all IDs). decision is one of 采纳/修正/驳回/补充/暂缓. Never invent facts, "
                "constraints, rule states or mandatory items; facts E* and constraints K* are immutable. "
                "Cite only supplied evidence IDs (E* or tool record evidence_id). 修正 requires replacement, "
                "evidence_ids and limits. 驳回 removes the unsupported claim from the formal conclusion and "
                "requires reason/evidence. 补充 requires replacement, evidence_ids and hypothesis_ids and is "
                "marked as an unconfirmed hypothesis. 暂缓 requires replacement (missing conditions and "
                "recheck method), limits and reopen_when. Do not assert growth/extension unless a relevant "
                "comparability constraint allows it. For competing explanations list hypotheses with support, "
                "counter evidence, gaps and discrimination; when there is no counter evidence write exactly "
                "'未取得反证'. If you suspect a hard rule is wrong, record rule_conflicts and leave the "
                "original rule unchanged for human review. Optional recheck_priority entries answer: if only "
                "one extra check is possible, what distinguishes which explanations and what to do for each result."
            ),
            "investigation_policy": (
                "Before choosing a recheck priority or attributing a difference, actively test alternative explanations. "
                "When this archive contains crack or water/leak observations, always request query_nearby_defects "
                "for the target archive unless neighbor records are already supplied. Nearby readings may show a "
                "shared calibration or measurement bias; a missing neighbor result means only that no comparison "
                "target is available, not that the target is stable. Query other relevant tools only when they "
                "could change a decision, and keep within the query budget. "
                "In the final decisions, distinguish shared measurement/calibration factors from target-local "
                "change. If comparison records exist, connect them to competing hypotheses and consider whether "
                "remeasuring only the target can distinguish them. When returned evidence changes which check "
                "best separates the hypotheses, use a 修正 decision to revise the relevant recheck suggestion "
                "rather than merely copying the original wording; put the strongest justified check first. "
                "If matched same-batch comparison targets show same-direction raw changes across periods, "
                "treat shared calibration or measurement bias as a competing explanation and consider that "
                "remeasuring only the target may not separate it from local change; in that case the first "
                "check should address calibration evidence and/or compare a control point. "
                "This does not authorize asserting a cause: keep competing hypotheses unconfirmed and record "
                "the evidence still needed."
            ),
            **_review_schema_hints(),
        },
    }


def _stage2_payload(
    draft: dict,
    *,
    investigations: list[dict],
    review_notes: list[dict],
    known_evidence_ids: list[str],
) -> dict:
    return {
        "stage": STAGE_DECIDE,
        "assessment_id": draft["assessment_id"],
        "experiment_id": draft["experiment_id"],
        "archive_id": draft["archive_id"],
        "draft_hash": draft["draft_hash"],
        "report_status": draft["report_status"],
        "facts": draft["facts"],
        "constraints": draft["constraints"],
        "claims": draft["claims"],
        "tool_results": [
            {
                **inv["result"],
                "purpose": inv.get("purpose"),
                "claim_ids": inv.get("claim_ids") or [],
                "hypotheses": inv.get("hypotheses") or [],
            }
            for inv in investigations
        ],
        "review_notes": review_notes,
        "known_evidence_ids": known_evidence_ids,
        "decisions_required_for_claim_ids": [claim["id"] for claim in draft["claims"]],
        "instructions": {
            "output": (
                "Return one JSON object with keys decisions, hypotheses, rule_conflicts, recheck_priority. "
                "Cover every claim id exactly once. Use only known_evidence_ids. If a tool returned "
                "no_record/not_covered/not_detected/failed, do not pretend the record exists."
            ),
            "decision_schema": {
                "claim_id": "C*",
                "claim_ids": "[C*, ...] optional, preserves merged duplicate claim IDs",
                "decision": "采纳|修正|驳回|补充|暂缓",
                "evidence_ids": "[known evidence ids]",
                "counter_evidence_ids": "[known evidence ids] optional",
                "reason": "short reason",
                "replacement": "required for 修正/补充/暂缓",
                "hypothesis_ids": "required non-empty for 补充; references hypotheses list",
                "limits": "list of limitation strings; required for 修正/暂缓",
                "reopen_when": "required for 暂缓",
            },
            "hypothesis_schema": {
                "hypothesis_id": "H_*",
                "statement": "competing explanation",
                "support_evidence_ids": "[known ids]",
                "counter_evidence_ids": "[known ids]",
                "counter_evidence": "write 未取得反证 when counter_evidence_ids is empty",
                "evidence_gaps": "[missing information]",
                "discrimination": "how to distinguish this hypothesis",
            },
            "recheck_priority_schema": {
                "claim_id": "recheck/followup claim id",
                "priority_reason": "why this check first",
                "distinguishes": "[hypothesis_id, ...]",
                "if_result": "{hypothesis_id: handling for that result}",
            },
            **_review_schema_hints(),
        },
    }


def _strip_stage1_only(raw):
    """Drop benign stage-1 envelope keys when validating a decide-shaped output."""
    if not isinstance(raw, dict):
        return raw
    return {key: value for key, value in raw.items() if key not in {"queries", "review_notes"}}


def _parse_stage1_output(raw: dict, draft: dict, report: dict) -> dict:
    structural_errors: list[dict] = []
    rejected_queries: list[dict] = []
    parsed = {
        "review_notes": [],
        "queries": [],
        "one_shot": None,
        "structural_errors": structural_errors,
        "rejected_queries": rejected_queries,
        "warnings": [],
        "raw_query_count": 0,
    }
    if not isinstance(raw, dict):
        structural_errors.append({"code": "invalid_output", "message": "模型输出不是对象"})
        return parsed
    extra = sorted(set(raw) - STAGE1_KEYS)
    if extra:
        if any(key in {"facts", "constraints", "rule_results", "mandatory", "rules", "observed_facts", "changes"} for key in extra):
            structural_errors.append(
                {
                    "code": "hard_constraint_tamper_attempt",
                    "message": f"模型试图写入不可修改的事实/约束字段：{extra}",
                }
            )
        else:
            structural_errors.append(
                {"code": "unexpected_output_keys", "message": f"不支持的输出字段：{extra}"}
            )
    raw_queries = raw.get("queries")
    if not isinstance(raw_queries, list):
        structural_errors.append({"code": "missing_queries", "message": "review 阶段必须返回 queries 数组"})
        raw_queries = []
    parsed["raw_query_count"] = len(raw_queries)
    claim_ids = {claim["id"] for claim in draft["claims"]}
    notes = raw.get("review_notes", [])
    if isinstance(notes, list):
        for note in notes:
            if not isinstance(note, dict):
                parsed["warnings"].append("invalid_review_note_dropped")
                continue
            if set(note) - REVIEW_NOTE_KEYS:
                parsed["warnings"].append("review_note_unknown_keys_dropped")
                continue
            claim_id = note.get("claim_id")
            item = {
                "claim_id": claim_id if claim_id in claim_ids else None,
                "issue": _clean_str(note.get("issue"), max_len=300) or "",
                "proposed_action": _clean_str(note.get("proposed_action"), max_len=300) or "",
            }
            if not item["issue"]:
                parsed["warnings"].append("empty_review_note_dropped")
                continue
            parsed["review_notes"].append(item)
    else:
        parsed["warnings"].append("review_notes_not_list_ignored")

    for index, query in enumerate(raw_queries):
        if not isinstance(query, dict):
            rejected_queries.append({"index": index, "code": "query_not_object"})
            continue
        unknown = sorted(set(query) - QUERY_KEYS)
        if unknown:
            rejected_queries.append({"index": index, "code": "query_unknown_keys", "keys": unknown})
            continue
        tool = query.get("tool")
        purpose = _clean_str(query.get("purpose"), max_len=200)
        if tool not in TOOL_SPECS:
            rejected_queries.append({"index": index, "code": "unknown_tool", "tool": tool})
            continue
        if not purpose:
            rejected_queries.append({"index": index, "code": "missing_purpose", "tool": tool})
            continue
        ok, reason, cleaned_args = validate_tool_call(tool, query.get("args", {}), report)
        if not ok:
            rejected_queries.append({"index": index, "code": reason, "tool": tool})
            continue
        q_claim_ids = query.get("claim_ids", [])
        if not isinstance(q_claim_ids, list) or any(cid not in claim_ids for cid in q_claim_ids):
            rejected_queries.append({"index": index, "code": "invalid_claim_ids", "tool": tool})
            continue
        q_hypotheses = query.get("hypotheses", [])
        if not isinstance(q_hypotheses, list) or any(
            not _is_str(h, max_len=120) for h in q_hypotheses
        ):
            rejected_queries.append({"index": index, "code": "invalid_query_hypotheses", "tool": tool})
            continue
        parsed["queries"].append(
            {
                "tool": tool,
                "args": cleaned_args,
                "purpose": purpose,
                "claim_ids": list(q_claim_ids),
                "hypotheses": [h.strip() for h in q_hypotheses],
            }
        )

    if not parsed["queries"]:
        if any(key in raw for key in ("decisions", "hypotheses", "rule_conflicts", "recheck_priority")):
            if "decisions" not in raw:
                structural_errors.append(
                    {"code": "missing_decisions", "message": "一次完成模式必须同时返回 decisions"}
                )
            else:
                parsed["one_shot"] = raw
    elif any(key in raw for key in ("decisions", "hypotheses", "rule_conflicts", "recheck_priority")):
        parsed["warnings"].append("stage1_decisions_ignored_until_after_queries")
    return parsed


def _validate_hypotheses(
    raw_hypotheses,
    *,
    draft: dict,
    known_evidence: set[str],
    evidence_texts: dict[str, str],
    constraint_texts: list[str],
    growth_allowed: bool,
) -> tuple[dict[str, dict], list[dict]]:
    normalized: dict[str, dict] = {}
    errors: list[dict] = []
    if raw_hypotheses is None:
        return normalized, errors
    if not isinstance(raw_hypotheses, list):
        return normalized, [{"code": "hypotheses_not_list", "message": "hypotheses 必须为数组"}]
    for index, item in enumerate(raw_hypotheses):
        if not isinstance(item, dict):
            errors.append({"index": index, "code": "hypothesis_not_object", "message": "假设必须为对象"})
            continue
        unknown = sorted(set(item) - HYPOTHESIS_KEYS)
        if unknown:
            errors.append(
                {"index": index, "code": "hypothesis_unknown_keys", "message": f"未知字段 {unknown}"}
            )
            continue
        hid = item.get("hypothesis_id")
        if not isinstance(hid, str) or not _HYP_ID_RE.fullmatch(hid):
            errors.append({"index": index, "code": "invalid_hypothesis_id", "message": "假设 ID 非法"})
            continue
        if hid in normalized:
            errors.append({"index": index, "code": "duplicate_hypothesis_id", "hypothesis_id": hid})
            continue
        statement = _clean_str(item.get("statement"), max_len=400)
        if not statement:
            errors.append({"index": index, "hypothesis_id": hid, "code": "missing_statement"})
            continue
        support = item.get("support_evidence_ids")
        if not isinstance(support, list) or not support or any(
            not isinstance(x, str) or x not in known_evidence for x in support
        ):
            errors.append(
                {"index": index, "hypothesis_id": hid, "code": "invalid_support_evidence_ids"}
            )
            continue
        counter_ids = item.get("counter_evidence_ids", [])
        if not isinstance(counter_ids, list) or any(
            not isinstance(x, str) or x not in known_evidence for x in counter_ids
        ):
            errors.append(
                {"index": index, "hypothesis_id": hid, "code": "invalid_counter_evidence_ids"}
            )
            continue
        if set(support) & set(counter_ids):
            errors.append({"index": index, "hypothesis_id": hid, "code": "support_counter_overlap"})
            continue
        counter_text = item.get("counter_evidence")
        if not isinstance(counter_text, str) or not counter_text.strip():
            errors.append({"index": index, "hypothesis_id": hid, "code": "missing_counter_evidence"})
            continue
        counter_text = counter_text.strip()
        if not counter_ids:
            if counter_text != _REOPEN_EXPECTED:
                errors.append(
                    {
                        "index": index,
                        "hypothesis_id": hid,
                        "code": "counter_evidence_expected_none_found",
                        "message": "无反证时 counter_evidence 必须写“未取得反证”",
                    }
                )
                continue
        elif len(counter_text) > MAX_TEXT_LEN or _contains_forbidden_chars(counter_text):
            errors.append({"index": index, "hypothesis_id": hid, "code": "invalid_counter_evidence"})
            continue
        gaps = item.get("evidence_gaps", [])
        if not isinstance(gaps, list) or any(not _is_str(g, min_len=1, max_len=200) for g in gaps):
            errors.append({"index": index, "hypothesis_id": hid, "code": "invalid_evidence_gaps"})
            continue
        if len(gaps) > 6:
            errors.append({"index": index, "hypothesis_id": hid, "code": "too_many_evidence_gaps"})
            continue
        discrimination = _clean_str(item.get("discrimination"), max_len=400)
        if not discrimination:
            errors.append({"index": index, "hypothesis_id": hid, "code": "missing_discrimination"})
            continue
        status = item.get("status", "待验证")
        if not _is_str(status, min_len=1, max_len=60) or _definitive_violation(status):
            errors.append({"index": index, "hypothesis_id": hid, "code": "invalid_status"})
            continue
        corpus = [evidence_texts.get(eid, "") for eid in list(support) + list(counter_ids)] + constraint_texts
        text_errors: list[dict] = []
        for field_name, value, require_uncertain in (
            ("statement", statement, True),
            ("discrimination", discrimination, True),
            ("counter_evidence", counter_text if counter_text != _REOPEN_EXPECTED else "", False),
        ):
            if not value:
                continue
            for error in _model_text_errors(
                value,
                corpus_texts=corpus,
                growth_allow_unnegated=growth_allowed,
                growth_require_uncertainty=require_uncertain,
                check_definitive=True,
                original_text=None,
            ):
                text_errors.append({**error, "field": field_name})
        for gap in gaps:
            for error in _model_text_errors(
                gap,
                corpus_texts=corpus + [statement, discrimination],
                growth_allow_unnegated=growth_allowed,
                growth_require_uncertainty=True,
                check_definitive=True,
            ):
                text_errors.append({**error, "field": "evidence_gaps"})
        if text_errors:
            for error in text_errors:
                errors.append({"index": index, "hypothesis_id": hid, **error})
            continue
        normalized[hid] = {
            "hypothesis_id": hid,
            "statement": statement,
            "status": status.strip(),
            "support_evidence_ids": list(support),
            "counter_evidence_ids": list(counter_ids),
            "counter_evidence": counter_text,
            "evidence_gaps": [g.strip() for g in gaps],
            "discrimination": discrimination,
            "definitive": False,
            "publication_marked": "假设，非事实",
        }
    return normalized, errors


def _validate_rule_conflicts(raw_conflicts, *, draft: dict, known_evidence: set[str]) -> tuple[list[dict], list[dict]]:
    conflicts: list[dict] = []
    errors: list[dict] = []
    if raw_conflicts is None:
        return conflicts, errors
    if not isinstance(raw_conflicts, list):
        return conflicts, [{"code": "rule_conflicts_not_list", "message": "rule_conflicts 必须为数组"}]
    constraint_by_rule = {}
    for constraint in draft["constraints"]:
        if constraint["kind"] != "rule_state":
            continue
        constraint_by_rule.setdefault(str(constraint.get("rule_id")), []).append(constraint)
    constraint_ids = {constraint["id"] for constraint in draft["constraints"]}
    for index, item in enumerate(raw_conflicts):
        if not isinstance(item, dict) or set(item) - RULE_CONFLICT_KEYS:
            errors.append({"index": index, "code": "invalid_rule_conflict"})
            continue
        reason = _clean_str(item.get("reason"), max_len=400)
        if not reason:
            errors.append({"index": index, "code": "missing_rule_conflict_reason"})
            continue
        evidence_ids = item.get("evidence_ids", [])
        if not isinstance(evidence_ids, list) or any(x not in known_evidence for x in evidence_ids):
            errors.append({"index": index, "code": "invalid_rule_conflict_evidence_ids"})
            continue
        constraint_id = item.get("constraint_id")
        rule_id = item.get("rule_id")
        target = None
        if constraint_id is not None:
            if constraint_id not in constraint_ids:
                errors.append({"index": index, "code": "unknown_constraint_id"})
                continue
            target = next(c for c in draft["constraints"] if c["id"] == constraint_id)
        elif rule_id is not None:
            matches = constraint_by_rule.get(str(rule_id)) or []
            if not matches:
                errors.append({"index": index, "code": "unknown_rule_id"})
                continue
            target = matches[0]
        else:
            errors.append({"index": index, "code": "missing_rule_conflict_target"})
            continue
        conflicts.append(
            {
                "constraint_id": target["id"],
                "rule_id": target.get("rule_id"),
                "source_ref": target["source_ref"],
                "original_state": target.get("rule_state"),
                "original_text": target["text"],
                "reason": reason,
                "evidence_ids": list(evidence_ids),
                "status": "pending_human_review",
                "rule_unchanged": True,
            }
        )
    return conflicts, errors


def _validate_recheck_priority(
    raw_priority,
    *,
    draft: dict,
    hypotheses: dict[str, dict],
    known_evidence: set[str],
    evidence_texts: dict[str, str],
    constraint_texts: list[str],
    growth_allowed: bool,
) -> tuple[list[dict], list[dict]]:
    normalized: list[dict] = []
    errors: list[dict] = []
    if raw_priority is None:
        return normalized, errors
    if not isinstance(raw_priority, list):
        return normalized, [{"code": "recheck_priority_not_list"}]
    claim_by_id = {claim["id"]: claim for claim in draft["claims"]}
    seen: set[str] = set()
    corpus_all = list(evidence_texts.values()) + constraint_texts
    for index, item in enumerate(raw_priority):
        if not isinstance(item, dict) or set(item) - RECHECK_PRIORITY_KEYS:
            errors.append({"index": index, "code": "invalid_recheck_priority_entry"})
            continue
        claim_id = item.get("claim_id")
        claim = claim_by_id.get(claim_id)
        if claim is None or not claim.get("recheck"):
            errors.append({"index": index, "code": "recheck_priority_unknown_claim", "claim_id": claim_id})
            continue
        if claim_id in seen:
            errors.append({"index": index, "code": "duplicate_recheck_priority", "claim_id": claim_id})
            continue
        priority_reason = _clean_str(item.get("priority_reason"), max_len=400)
        if not priority_reason:
            errors.append({"index": index, "claim_id": claim_id, "code": "missing_priority_reason"})
            continue
        distinguishes = item.get("distinguishes")
        if (
            not isinstance(distinguishes, list)
            or not distinguishes
            or any(not isinstance(h, str) or h not in hypotheses for h in distinguishes)
        ):
            errors.append({"index": index, "claim_id": claim_id, "code": "invalid_distinguishes"})
            continue
        if_result = item.get("if_result")
        if not isinstance(if_result, dict) or not if_result:
            errors.append({"index": index, "claim_id": claim_id, "code": "invalid_if_result"})
            continue
        if any(key not in distinguishes for key in if_result):
            errors.append({"index": index, "claim_id": claim_id, "code": "if_result_key_unknown"})
            continue
        if len(distinguishes) >= 2 and len(if_result) < 2:
            errors.append({"index": index, "claim_id": claim_id, "code": "if_result_incomplete"})
            continue
        text_errors = []
        for value in {priority_reason, *if_result.values()}:
            if not _is_str(value, min_len=1, max_len=300):
                text_errors.append({"code": "invalid_if_result_text"})
                continue
            text_errors.extend(
                _model_text_errors(
                    value,
                    corpus_texts=corpus_all + [claim["text"]],
                    growth_allow_unnegated=claim["section"] == "future_risk",
                    growth_require_uncertainty=False,
                    check_definitive=True,
                )
            )
        if text_errors:
            for error in text_errors:
                errors.append({"index": index, "claim_id": claim_id, **error})
            continue
        seen.add(claim_id)
        normalized.append(
            {
                "claim_id": claim_id,
                "priority_reason": priority_reason,
                "distinguishes": list(distinguishes),
                "if_result": {key: value.strip() for key, value in if_result.items()},
            }
        )
    return normalized, errors


def _validate_decide_output(
    raw: dict,
    *,
    draft: dict,
    report: dict,
    known_evidence: set[str],
    evidence_texts: dict[str, str],
    constraint_texts: list[str],
    growth_allowed: bool,
) -> dict:
    structural_errors: list[dict] = []
    warnings: list[dict] = []
    result = {
        "decisions": {},       # claim_id -> normalized decision
        "decision_list": [],   # normalized decisions in draft claim order
        "item_errors": {},     # claim_id -> list of error dicts
        "structural_errors": structural_errors,
        "hypotheses": {},
        "hypothesis_errors": [],
        "rule_conflicts": [],
        "conflict_errors": [],
        "recheck_priority": [],
        "priority_errors": [],
        "warnings": warnings,
        "rejected_attempts": {},
    }
    if not isinstance(raw, dict):
        structural_errors.append({"code": "invalid_output", "message": "模型输出不是对象"})
        return result
    extra = sorted(set(raw) - DECIDE_KEYS)
    if extra:
        if any(key in {"facts", "constraints", "rule_results", "mandatory", "rules"} for key in extra):
            structural_errors.append(
                {
                    "code": "hard_constraint_tamper_attempt",
                    "message": f"模型试图写入不可修改的事实/约束字段：{extra}",
                }
            )
        else:
            structural_errors.append(
                {"code": "unexpected_output_keys", "message": f"不支持的输出字段：{extra}"}
            )
    raw_decisions = raw.get("decisions")
    if not isinstance(raw_decisions, list):
        structural_errors.append({"code": "missing_decisions", "message": "必须返回 decisions 数组"})
        raw_decisions = []

    hypotheses, hypothesis_errors = _validate_hypotheses(
        raw.get("hypotheses", []),
        draft=draft,
        known_evidence=known_evidence,
        evidence_texts=evidence_texts,
        constraint_texts=constraint_texts,
        growth_allowed=growth_allowed,
    )
    result["hypotheses"] = hypotheses
    result["hypothesis_errors"] = hypothesis_errors

    claim_by_id = {claim["id"]: claim for claim in draft["claims"]}
    claim_section = {claim["id"]: claim["section"] for claim in draft["claims"]}
    claims_with_growth = {c["id"]: c for c in draft["claims"]}
    covered_by: dict[str, dict] = {}
    pending_errors: dict[str, list[dict]] = {}

    def add_item_error(cid: str, error: dict):
        pending_errors.setdefault(cid, []).append(error)

    for index, raw_decision in enumerate(raw_decisions):
        if not isinstance(raw_decision, dict):
            structural_errors.append({"index": index, "code": "decision_not_object"})
            continue
        # Determine claim ids before checking unknown keys so errors can attach to a claim.
        primary = raw_decision.get("claim_id")
        if not isinstance(primary, str) or primary not in claim_by_id:
            structural_errors.append(
                {"index": index, "code": "unknown_claim_id", "claim_id": primary}
            )
            continue
        errors: list[dict] = []
        unknown_keys = sorted(set(raw_decision) - DECISION_KEYS)
        if unknown_keys:
            errors.append(
                {
                    "code": "decision_unknown_keys",
                    "message": f"不支持或试图修改硬事实的字段：{unknown_keys}",
                }
            )
        claim_ids = raw_decision.get("claim_ids", [primary])
        if (
            not isinstance(claim_ids, list)
            or len(claim_ids) > 6
            or len(set(claim_ids)) != len(claim_ids)
            or primary not in claim_ids
            or any(not isinstance(cid, str) or cid not in claim_by_id for cid in claim_ids)
        ):
            errors.append({"code": "invalid_claim_ids", "message": "claim_ids 非法或包含未知主张"})
            claim_ids = [primary]
        for cid in claim_ids:
            if cid in covered_by:
                errors.append(
                    {
                        "code": "duplicate_claim_decision",
                        "message": f"主张 {cid} 被重复决断",
                    }
                )
        decision_type = raw_decision.get("decision")
        if decision_type not in DECISION_TYPES:
            errors.append({"code": "invalid_decision_type", "message": f"非法决断 {decision_type!r}"})
        evidence_ids = raw_decision.get("evidence_ids", [])
        if not isinstance(evidence_ids, list) or len(evidence_ids) > 12 or any(
            not isinstance(x, str) for x in evidence_ids
        ):
            errors.append({"code": "invalid_evidence_ids"})
            evidence_ids = []
        else:
            unknown_ev = [x for x in evidence_ids if x not in known_evidence]
            if unknown_ev:
                errors.append(
                    {
                        "code": "unknown_evidence_id",
                        "message": f"引用了不存在的证据 ID：{unknown_ev}",
                        "evidence_ids": unknown_ev,
                    }
                )
        counter_ids = raw_decision.get("counter_evidence_ids", [])
        if not isinstance(counter_ids, list) or len(counter_ids) > 12 or any(
            not isinstance(x, str) or x not in known_evidence for x in counter_ids
        ):
            errors.append({"code": "invalid_counter_evidence_ids"})
            counter_ids = []
        elif set(counter_ids) & set(evidence_ids):
            errors.append({"code": "evidence_counter_overlap"})
        hypothesis_ids = raw_decision.get("hypothesis_ids", [])
        if not isinstance(hypothesis_ids, list) or len(hypothesis_ids) > 6 or any(
            not isinstance(h, str) for h in hypothesis_ids
        ):
            errors.append({"code": "invalid_hypothesis_ids"})
            hypothesis_ids = []
        else:
            unknown_hyp = [h for h in hypothesis_ids if h not in hypotheses]
            if unknown_hyp:
                errors.append(
                    {
                        "code": "unknown_hypothesis_id",
                        "message": f"引用了未定义/无效的假设 ID：{unknown_hyp}",
                        "hypothesis_ids": unknown_hyp,
                    }
                )
        limits = raw_decision.get("limits", [])
        if not isinstance(limits, list) or len(limits) > 6 or any(
            not _is_str(limit, min_len=1, max_len=200) for limit in limits
        ):
            errors.append({"code": "invalid_limits"})
            limits = []
        reason = _clean_str(raw_decision.get("reason"), min_len=1, max_len=600)
        if not reason:
            errors.append({"code": "missing_reason"})
            reason = ""
        replacement = raw_decision.get("replacement")
        if replacement is not None and not _is_str(replacement, min_len=1, max_len=600):
            errors.append({"code": "invalid_replacement"})
            replacement = None
        reopen_when = raw_decision.get("reopen_when")
        if reopen_when is not None and not _is_str(reopen_when, min_len=1, max_len=300):
            errors.append({"code": "invalid_reopen_when"})
            reopen_when = None

        claim_ids_set = list(dict.fromkeys([primary] + claim_ids))
        claim = claim_by_id[primary]
        section = claim["section"]
        if decision_type == "采纳":
            if replacement is not None:
                errors.append({"code": "adopt_must_not_replace"})
        elif decision_type == "修正":
            if not replacement:
                errors.append({"code": "missing_replacement"})
            if not evidence_ids:
                errors.append({"code": "missing_evidence_ids"})
            if not limits:
                errors.append({"code": "missing_limits"})
        elif decision_type == "驳回":
            if not evidence_ids:
                errors.append({"code": "missing_evidence_ids"})
            if replacement is not None:
                errors.append({"code": "reject_must_not_replace"})
        elif decision_type == "补充":
            if not replacement:
                errors.append({"code": "missing_replacement"})
            if not evidence_ids:
                errors.append({"code": "missing_evidence_ids"})
            if not hypothesis_ids:
                errors.append({"code": "supplement_requires_hypothesis_ids"})
        elif decision_type == "暂缓":
            if not replacement:
                errors.append({"code": "missing_replacement"})
            if not reopen_when:
                errors.append({"code": "missing_reopen_when"})
            if not limits:
                errors.append({"code": "missing_limits"})

        # Semantic validation of model prose.  Facts/constraints are never writable;
        # these checks stop negation loss, growth claims, hypothesis-as-fact and
        # condition-to-prediction.
        claim_corpus = (
            [evidence_texts.get(eid, "") for eid in claim.get("evidence_ids", [])]
            + [claim["text"]]
            + constraint_texts
        )
        decision_corpus = (
            claim_corpus
            + [evidence_texts.get(eid, "") for eid in evidence_ids + counter_ids]
        )
        future_claim = section == "future_risk"
        if replacement:
            require_conditional = future_claim and any(
                marker in claim["text"] for marker in ("若", "如果", "一旦", "当")
            ) and decision_type in {"修正", "补充"}
            for error in _model_text_errors(
                replacement,
                corpus_texts=decision_corpus,
                growth_allow_unnegated=future_claim or decision_type == "补充",
                growth_require_uncertainty=decision_type == "补充",
                check_definitive=True,
                condition_required=require_conditional,
                original_text=claim["text"] if decision_type in {"修正", "暂缓"} else None,
            ):
                errors.append({**error, "field": "replacement"})
        if reason:
            for error in _model_text_errors(
                reason,
                corpus_texts=decision_corpus,
                growth_allow_unnegated=future_claim,
                growth_require_uncertainty=decision_type == "补充",
                check_definitive=False,
                condition_required=False,
                original_text=None,
            ):
                errors.append({**error, "field": "reason"})
        for limit in limits:
            for error in _model_text_errors(
                limit,
                corpus_texts=decision_corpus,
                growth_allow_unnegated=True,
                growth_require_uncertainty=False,
                check_definitive=False,
            ):
                errors.append({**error, "field": "limits"})
        if reopen_when:
            for error in _model_text_errors(
                reopen_when,
                corpus_texts=decision_corpus,
                growth_allow_unnegated=True,
                growth_require_uncertainty=False,
                check_definitive=False,
            ):
                errors.append({**error, "field": "reopen_when"})

        if errors:
            raw_evidence = raw_decision.get("evidence_ids", [])
            raw_limits = raw_decision.get("limits", [])
            raw_hypotheses = raw_decision.get("hypothesis_ids", [])
            result["rejected_attempts"][primary] = {
                "decision": decision_type if decision_type in DECISION_TYPES else None,
                "proposed_text": replacement.strip() if isinstance(replacement, str) else None,
                "reason": reason.strip() if isinstance(reason, str) else None,
                "limits": [x.strip() for x in raw_limits if isinstance(x, str) and x.strip()][:6] if isinstance(raw_limits, list) else [],
                "evidence_ids": [x for x in raw_evidence if isinstance(x, str)][:12] if isinstance(raw_evidence, list) else [],
                "hypothesis_ids": [x for x in raw_hypotheses if isinstance(x, str)][:6] if isinstance(raw_hypotheses, list) else [],
                "reopen_when": reopen_when.strip() if isinstance(reopen_when, str) else None,
                "risk_codes": sorted({error.get("code", "unknown") for error in errors}),
                "advisory_only": True,
                "not_a_formal_conclusion": True,
            }
            for error in errors:
                add_item_error(primary, {**error, "claim_id": primary, "attempt_index": index})
            continue

        normalized = {
            "claim_id": primary,
            "claim_ids": claim_ids_set,
            "decision": decision_type,
            "evidence_ids": list(dict.fromkeys(evidence_ids)),
            "counter_evidence_ids": list(dict.fromkeys(counter_ids)),
            "reason": reason,
            "replacement": replacement.strip() if isinstance(replacement, str) else None,
            "hypothesis_ids": list(dict.fromkeys(hypothesis_ids)),
            "limits": [limit.strip() for limit in limits],
            "reopen_when": reopen_when.strip() if isinstance(reopen_when, str) else None,
        }
        for cid in claim_ids_set:
            covered_by[cid] = normalized

    # Any claim without a valid decision is a per-item problem (fail-closed).
    for claim in draft["claims"]:
        cid = claim["id"]
        if cid not in covered_by:
            existing = pending_errors.get(cid, [])
            if not existing:
                pending_errors[cid] = [
                    {"claim_id": cid, "code": "missing_decision", "message": "模型未覆盖该主张"}
                ]
            else:
                # attach existing error only if not already represented
                pass
    # decisions that covered multiple claim ids: each claim must resolve cleanly
    for cid, errors in list(pending_errors.items()):
        result["item_errors"][cid] = errors
    for cid, decision in covered_by.items():
        if cid not in result["item_errors"]:
            result["decisions"][cid] = decision

    conflicts, conflict_errors = _validate_rule_conflicts(
        raw.get("rule_conflicts", []), draft=draft, known_evidence=known_evidence
    )
    result["rule_conflicts"] = conflicts
    result["conflict_errors"] = conflict_errors

    priority, priority_errors = _validate_recheck_priority(
        raw.get("recheck_priority", []),
        draft=draft,
        hypotheses=hypotheses,
        known_evidence=known_evidence,
        evidence_texts=evidence_texts,
        constraint_texts=constraint_texts,
        growth_allowed=growth_allowed,
    )
    result["recheck_priority"] = priority
    result["priority_errors"] = priority_errors

    # Preserve deterministic draft order in decision_list.
    for claim in draft["claims"]:
        decision = result["decisions"].get(claim["id"])
        if decision is not None and all(
            decision is not existing for existing in result["decision_list"]
        ):
            result["decision_list"].append(decision)
    return result


def _merge_corrected(original: dict, corrected: dict) -> dict:
    """Merge a correction result into the first attempt (per-item fail-closed)."""
    merged = copy.deepcopy(corrected)
    merged["hypotheses"] = {**original.get("hypotheses", {}), **corrected.get("hypotheses", {})}
    merged["rule_conflicts"] = corrected.get("rule_conflicts") or original.get("rule_conflicts") or []
    merged["conflict_errors"] = corrected.get("conflict_errors") or []
    merged["recheck_priority"] = corrected.get("recheck_priority") or original.get("recheck_priority") or []
    merged["priority_errors"] = corrected.get("priority_errors") or []
    rejected = dict(original.get("rejected_attempts", {}))
    rejected.update(corrected.get("rejected_attempts", {}))
    for cid in merged.get("decisions", {}):
        rejected.pop(cid, None)
    merged["rejected_attempts"] = rejected
    for cid, errors in corrected.get("item_errors", {}).items():
        codes = {error.get("code") for error in errors}
        if codes == {"missing_decision"} and cid in original.get("decisions", {}):
            merged["decisions"][cid] = original["decisions"][cid]
            merged["item_errors"].pop(cid, None)
    for cid, decision in original.get("decisions", {}).items():
        if cid not in merged["decisions"] and cid not in merged.get("item_errors", {}):
            merged["decisions"][cid] = decision
    merged["decision_list"] = []
    for decision in merged["decisions"].values():
        if all(decision is not existing for existing in merged["decision_list"]):
            merged["decision_list"].append(decision)
    return merged


# ---------------------------------------------------------------------------
# Publication building (facts/constraints immutable, decisions materialized)
# ---------------------------------------------------------------------------


def _item(
    item_id: str,
    *,
    claim_ids: list[str],
    text: str,
    source: str,
    kind: str = "claim",
    decision: str | None = None,
    evidence_ids: list[str] | None = None,
    hypothesis_ids: list[str] | None = None,
    limits: list[str] | None = None,
    reopen_when: str | None = None,
    previous_text: str | None = None,
    review_status: str = "accepted",
    **extra,
) -> dict:
    entry = {
        "item_id": item_id,
        "claim_ids": list(claim_ids),
        "kind": kind,
        "text": text,
        "source": source,
        "decision": decision,
        "evidence_ids": list(evidence_ids or []),
        "hypothesis_ids": list(hypothesis_ids or []),
        "limits": list(limits or []),
        "reopen_when": reopen_when,
        "previous_text": previous_text,
        "review_status": review_status,
    }
    entry.update(extra)
    return entry


def _materialize_claim(claim: dict, decision: dict | None, errors: list[dict] | None, *, fallback_mode: bool):
    """Return (items, status) for one claim under a valid decision or fail-closed."""
    cid = claim["id"]
    if fallback_mode:
        return [
            _item(
                cid,
                claim_ids=[cid],
                text=claim["text"],
                source="rule_original_1_1",
                kind=claim["kind"],
                decision=None,
                evidence_ids=claim.get("evidence_ids", []),
                previous_text=None,
                review_status="rule_fallback",
                claim_kind=claim["kind"],
                section=claim["section"],
                branch_id=claim.get("branch_id"),
            )
        ], "rule_original_1_1"
    if decision is None:
        reason = "; ".join(sorted({e.get("code", "unknown") for e in (errors or [])})) or "missing_decision"
        text = claim["text"] + "【待人工复核：审查未通过，保留规则原文】"
        return [
            _item(
                cid,
                claim_ids=[cid],
                text=text,
                source="rule_fail_closed",
                kind=claim["kind"],
                decision=None,
                evidence_ids=claim.get("evidence_ids", []),
                previous_text=None,
                review_status="pending_human_review",
                fallback_reason=reason,
                claim_kind=claim["kind"],
                section=claim["section"],
                branch_id=claim.get("branch_id"),
            )
        ], "fail_closed"
    decision_type = decision["decision"]
    limits = decision.get("limits") or []
    if decision_type == "采纳":
        return [
            _item(
                cid,
                claim_ids=decision["claim_ids"],
                text=claim["text"],
                source="model_reviewed",
                kind=claim["kind"],
                decision="采纳",
                evidence_ids=decision.get("evidence_ids") or claim.get("evidence_ids", []),
                hypothesis_ids=decision.get("hypothesis_ids") or [],
                previous_text=None,
                claim_kind=claim["kind"],
                section=claim["section"],
                branch_id=claim.get("branch_id"),
            )
        ], "accepted"
    if decision_type == "驳回":
        return [], "accepted"
    if decision_type == "修正":
        return [
            _item(
                cid,
                claim_ids=decision["claim_ids"],
                text=decision["replacement"],
                source="model_reviewed",
                kind=claim["kind"],
                decision="修正",
                evidence_ids=decision.get("evidence_ids") or [],
                hypothesis_ids=decision.get("hypothesis_ids") or [],
                limits=limits,
                previous_text=claim["text"],
                claim_kind=claim["kind"],
                section=claim["section"],
                branch_id=claim.get("branch_id"),
            )
        ], "accepted"
    if decision_type == "补充":
        base_item = _item(
            cid,
            claim_ids=decision["claim_ids"],
            text=claim["text"],
            source="model_reviewed",
            kind=claim["kind"],
            decision="补充",
            evidence_ids=decision.get("evidence_ids") or claim.get("evidence_ids", []),
            hypothesis_ids=decision.get("hypothesis_ids") or [],
            limits=limits,
            previous_text=None,
            role="original",
            claim_kind=claim["kind"],
            section=claim["section"],
            branch_id=claim.get("branch_id"),
        )
        supplement_item = _item(
            f"{cid}.supp",
            claim_ids=decision["claim_ids"],
            text=f"【补充假设，待验证】{decision['replacement']}",
            source="model_reviewed",
            kind="hypothesis_supplement",
            decision="补充",
            evidence_ids=decision.get("evidence_ids") or [],
            hypothesis_ids=decision.get("hypothesis_ids") or [],
            limits=limits,
            previous_text=None,
            role="supplement",
            claim_kind=claim["kind"],
            section=claim["section"],
            branch_id=claim.get("branch_id"),
            review_status="accepted_hypothesis",
        )
        return [base_item, supplement_item], "accepted"
    if decision_type == "暂缓":
        text = (
            f"暂缓判断（缺失条件与补查方法）：{decision['replacement']}；"
            f"何时可重新判断：{decision['reopen_when']}"
        )
        return [
            _item(
                cid,
                claim_ids=decision["claim_ids"],
                text=text,
                source="model_reviewed",
                kind="deferred",
                decision="暂缓",
                evidence_ids=decision.get("evidence_ids") or [],
                hypothesis_ids=decision.get("hypothesis_ids") or [],
                limits=limits,
                reopen_when=decision.get("reopen_when"),
                previous_text=claim["text"],
                claim_kind=claim["kind"],
                section=claim["section"],
                branch_id=claim.get("branch_id"),
            )
        ], "accepted"
    raise AssertionError(f"unexpected decision {decision_type!r}")


def _constraint_item(constraint: dict, *, source: str = "rule_original") -> dict:
    return {
        "item_id": f"constraint.{constraint['id']}",
        "claim_ids": [],
        "constraint_ids": [constraint["id"]],
        "kind": "constraint",
        "constraint_kind": constraint["kind"],
        "text": constraint["text"],
        "source": source,
        "decision": None,
        "immutable": True,
        "review_status": "rule_immutable",
        "branch_id": constraint.get("branch_id"),
        "source_ref": constraint.get("source_ref"),
    }


def _normalize_text(text: str) -> str:
    return re.sub(r"[\s\u3000，。；、,.;:：()（）【】\[\]\"'“”‘’\-—]+", "", text or "")


def _dedupe_asks(asks: list[dict]) -> tuple[list[dict], list[dict]]:
    merged: list[dict] = []
    by_key: dict[str, dict] = {}
    merges: list[dict] = []
    for ask in asks:
        key = _normalize_text(ask["text"])
        if key and key in by_key:
            target = by_key[key]
            for cid in ask["claim_ids"]:
                if cid not in target["claim_ids"]:
                    target["claim_ids"].append(cid)
            for eid in ask.get("evidence_ids") or []:
                if eid not in target["evidence_ids"]:
                    target["evidence_ids"].append(eid)
            for hid in ask.get("hypothesis_ids") or []:
                if hid not in target["hypothesis_ids"]:
                    target["hypothesis_ids"].append(hid)
            merges.append({"merged_ask_id": ask["ask_id"], "into": target["ask_id"]})
            continue
        by_key[key] = ask
        merged.append(ask)
    return merged, merges


def _plan_recheck(
    mandatory: list[dict],
    asks: list[dict],
    *,
    priority_map: dict[str, dict],
    planner,
    planner_constraints: dict | None,
    report: dict,
) -> tuple[dict, dict]:
    mandatory_ids = [item["mandatory_id"] for item in mandatory]
    ask_by_id = {ask["ask_id"]: ask for ask in asks}
    default_order: list[str] = list(mandatory_ids)
    prioritized: list[str] = []
    for priority in priority_map.values():
        cid = priority["claim_id"]
        target = ask_by_id.get(cid)
        if target is None:
            target = next((ask for ask in asks if cid in ask["claim_ids"]), None)
        if target is not None and target["ask_id"] not in prioritized:
            prioritized.append(target["ask_id"])
    for ask in asks:
        if ask["ask_id"] not in prioritized:
            prioritized.append(ask["ask_id"])
    default_order.extend(prioritized)
    planner_info = {"used": "default", "notes": [], "deferred": []}
    order = list(default_order)
    if planner is not None:
        payload = {
            "mandatory": mandatory,
            "asks": asks,
            "priorities": list(priority_map.values()),
            "constraints": planner_constraints or {},
            "report_scope": {
                "assessment_id": report.get("assessment_id"),
                "experiment_id": report.get("experiment_id"),
                "baseline_day": report.get("baseline_day"),
                "review_day": report.get("review_day"),
            },
        }
        try:
            planned = planner(payload)
        except Exception as exc:  # planner is optional; fall back to default order
            planner_info = {
                "used": "default",
                "error": f"{type(exc).__name__}: {exc}",
                "notes": [],
                "deferred": [],
            }
            planned = None
        if isinstance(planned, dict):
            raw_order = planned.get("ordered_ids")
            if raw_order is None and isinstance(planned.get("ordered"), list):
                raw_order = []
                for entry in planned["ordered"]:
                    if isinstance(entry, str):
                        raw_order.append(entry)
                    elif isinstance(entry, dict):
                        raw_order.append(
                            entry.get("item_id")
                            or entry.get("ask_id")
                            or entry.get("mandatory_id")
                            or entry.get("id")
                        )
            if isinstance(raw_order, list) and all(
                isinstance(item_id, str) for item_id in raw_order
            ):
                seen: list[str] = []
                for item_id in raw_order:
                    if item_id in mandatory_ids or item_id in ask_by_id:
                        if item_id not in seen:
                            seen.append(item_id)
                # Mandatory items are never dropped by the planner.
                for mid in mandatory_ids:
                    if mid not in seen:
                        seen.append(mid)
                for item_id in default_order:
                    if item_id not in seen:
                        seen.append(item_id)
                order = seen
                planner_info = {
                    "used": "custom",
                    "notes": _sanitize_json(planned.get("notes", [])),
                    "deferred": _sanitize_json(planned.get("deferred", [])),
                }
            else:
                planner_info = {
                    "used": "default",
                    "error": "invalid_planner_output",
                    "notes": [],
                    "deferred": [],
                }
    ordered: list[dict] = []
    for rank, item_id in enumerate(order, 1):
        if item_id in mandatory_ids:
            entry = next(item for item in mandatory if item["mandatory_id"] == item_id)
            ordered.append(
                {
                    "rank": rank,
                    "kind": "mandatory",
                    "item_id": item_id,
                    "mandatory_id": item_id,
                    "text": entry["text"],
                    "code": entry.get("code"),
                    "day": entry.get("day"),
                    "observation_id": entry.get("observation_id"),
                    "evidence_ids": entry.get("evidence_ids", []),
                }
            )
        else:
            ask = ask_by_id[item_id]
            ordered.append(
                {
                    "rank": rank,
                    "kind": "optional",
                    "item_id": item_id,
                    "ask_id": item_id,
                    "claim_ids": ask["claim_ids"],
                    "text": ask["text"],
                    "decision": ask.get("decision"),
                    "evidence_ids": ask.get("evidence_ids", []),
                    "hypothesis_ids": ask.get("hypothesis_ids", []),
                    "limits": ask.get("limits", []),
                    "reopen_when": ask.get("reopen_when"),
                    "priority_reason": ask.get("priority_reason"),
                    "distinguishes": ask.get("distinguishes", []),
                    "if_result": ask.get("if_result") or {},
                    "source_ref": ask.get("source_ref"),
                }
            )
    return {"mandatory": mandatory, "asks": asks, "ordered": ordered}, planner_info


def _three_chapter_publication(
    report: dict,
    draft: dict,
    decisions: dict[str, dict],
    *,
    status: str,
    fallback_mode: bool,
    item_errors: dict[str, list[dict]] | None = None,
    hypotheses: dict[str, dict] | None = None,
    conflicts: list[dict] | None = None,
    priority_map: dict[str, dict] | None = None,
    planner=None,
    planner_constraints: dict | None = None,
    recheck_requests: list[dict] | None = None,
    fallback_info: dict | None = None,
    model_info: dict | None = None,
    advisories: dict[str, dict] | None = None,
) -> tuple[dict, dict]:
    """Build the structured publication and per-claim publication item map."""
    item_errors = item_errors or {}
    advisories = advisories or {}
    hypotheses = hypotheses or {}
    conflicts = conflicts or []
    priority_map = priority_map or {}
    decisions = decisions or {}
    claim_items: dict[str, list[str]] = {}
    claim_status: dict[str, str] = {}
    all_item_lists: dict[str, list[dict]] = {}

    def materialize(claim):
        decision = None if fallback_mode else decisions.get(claim["id"])
        if decision is not None and claim["id"] != decision["claim_id"]:
            # Merged duplicate claim: its ID is preserved on the primary decision's
            # items, so no duplicate publication item is generated.
            claim_status[claim["id"]] = f"merged_into:{decision['claim_id']}"
            return []
        errors = item_errors.get(claim["id"])
        items, state = _materialize_claim(claim, decision, errors, fallback_mode=fallback_mode)
        for item in items:
            for cid in item.get("claim_ids") or []:
                claim_items.setdefault(cid, []).append(item["item_id"])
        claim_status[claim["id"]] = state
        return items

    overall = report.get("overall_analysis") or {}
    future = report.get("future_risk") or {}
    constraint_by_id = {constraint["id"]: constraint for constraint in draft["constraints"]}

    # ---- Chapter 1: 总体分析 ----
    ch1_items: list[dict] = []
    scope_items: list[dict] = []
    summary_items: list[dict] = []
    supporting_items: list[dict] = []
    unknown_items: list[dict] = []
    trackable_items: list[dict] = []
    escalation_items: list[dict] = []
    limitation_items: list[dict] = []
    for constraint in draft["constraints"]:
        if constraint["kind"] == "scope" and constraint["source_ref"] == "overall_analysis.scope":
            scope_items.append(_constraint_item(constraint, source="rule_original_1_1" if fallback_mode else "rule_original"))
        elif constraint["kind"] == "unknown":
            unknown_items.append(_constraint_item(constraint))
        elif constraint["kind"] == "limitation":
            limitation_items.append(_constraint_item(constraint))
    for claim in draft["claims"]:
        if claim["section"] != "overall":
            continue
        items = materialize(claim)
        if claim["kind"] == "summary":
            summary_items.extend(items)
        elif claim["kind"] == "interpretation":
            supporting_items.extend(items)
        elif claim["kind"] == "condition" and "trackable_conditions" in claim["source_ref"]:
            trackable_items.extend(items)
        elif claim["kind"] == "condition" and "escalation_conditions" in claim["source_ref"]:
            escalation_items.extend(items)
        elif claim["kind"] == "condition":
            trackable_items.extend(items)
        else:
            supporting_items.extend(items)
    ch1_items = (
        scope_items + summary_items + supporting_items + unknown_items
        + trackable_items + escalation_items + limitation_items
    )
    chapter1 = {
        "number": 1,
        "id": "overall",
        "title": "总体分析",
        "scope": overall.get("scope"),
        "scope_items": scope_items,
        "summary_items": summary_items,
        "defect_groups": list(overall.get("defect_groups") or []),
        "supporting_items": supporting_items,
        "unknown_items": unknown_items,
        "trackable_items": trackable_items,
        "escalation_items": escalation_items,
        "limitation_items": limitation_items,
        "items": ch1_items,
    }

    # ---- Chapter 2: 已有具体研判信息 + consolidated recheck planning ----
    ch2_items: list[dict] = []
    asks_raw: list[dict] = []
    for claim in draft["claims"]:
        if claim["section"] != "specific":
            continue
        items = materialize(claim)
        ch2_items.extend(items)
        if not claim.get("recheck"):
            continue
        if fallback_mode:
            for item in items:
                asks_raw.append(
                    {
                        "ask_id": item["item_id"],
                        "claim_ids": [claim["id"]],
                        "text": item["text"],
                        "decision": None,
                        "evidence_ids": claim.get("evidence_ids", []),
                        "hypothesis_ids": [],
                        "limits": [],
                        "reopen_when": None,
                        "source_ref": claim["source_ref"],
                    }
                )
            continue
        decision = decisions.get(claim["id"])
        if decision is None:
            # fail-closed: original suggestion retained and marked for review
            items_for_claim = [item for item in items if item.get("role") != "supplement"]
            for item in items_for_claim:
                asks_raw.append(
                    {
                        "ask_id": item["item_id"],
                        "claim_ids": [claim["id"]],
                        "text": item["text"],
                        "decision": None,
                        "evidence_ids": claim.get("evidence_ids", []),
                        "hypothesis_ids": [],
                        "limits": [],
                        "reopen_when": None,
                        "source_ref": claim["source_ref"],
                    }
                )
            continue
        if decision["decision"] == "驳回":
            continue
        if decision["decision"] == "补充":
            base_items = [item for item in items if item.get("role") != "supplement"]
            supp_items = [item for item in items if item.get("role") == "supplement"]
            for item in base_items:
                asks_raw.append(
                    {
                        "ask_id": item["item_id"],
                        "claim_ids": decision["claim_ids"],
                        "text": item["text"],
                        "decision": "补充",
                        "evidence_ids": decision.get("evidence_ids") or [],
                        "hypothesis_ids": [],
                        "limits": decision.get("limits") or [],
                        "reopen_when": None,
                        "source_ref": claim["source_ref"],
                    }
                )
            for item in supp_items:
                asks_raw.append(
                    {
                        "ask_id": item["item_id"],
                        "claim_ids": decision["claim_ids"],
                        "text": item["text"],
                        "decision": "补充",
                        "evidence_ids": decision.get("evidence_ids") or [],
                        "hypothesis_ids": decision.get("hypothesis_ids") or [],
                        "limits": decision.get("limits") or [],
                        "reopen_when": None,
                        "source_ref": claim["source_ref"],
                    }
                )
            continue
        for item in items:
            ask = {
                "ask_id": item["item_id"],
                "claim_ids": decision["claim_ids"],
                "text": item["text"],
                "decision": decision["decision"],
                "evidence_ids": decision.get("evidence_ids") or item.get("evidence_ids", []),
                "hypothesis_ids": decision.get("hypothesis_ids") or [],
                "limits": decision.get("limits") or [],
                "reopen_when": decision.get("reopen_when"),
                "source_ref": claim["source_ref"],
            }
            priority = priority_map.get(claim["id"])
            if priority and decision["decision"] != "驳回":
                ask.update(
                    {
                        "priority_reason": priority["priority_reason"],
                        "distinguishes": priority["distinguishes"],
                        "if_result": priority["if_result"],
                    }
                )
            asks_raw.append(ask)
    asks, ask_merges = _dedupe_asks(asks_raw)

    mandatory_raw: list[dict] = []
    for constraint in draft["constraints"]:
        if constraint["kind"] != "mandatory":
            continue
        data = constraint.get("data") or {}
        mandatory_raw.append(
            {
                "mandatory_id": constraint["id"],
                "code": data.get("code"),
                "day": data.get("day"),
                "observation_id": data.get("observation_id"),
                "text": constraint["text"],
                "evidence_ids": [],
                "source_ref": constraint["source_ref"],
            }
        )
    recheck_plan, planner_info = _plan_recheck(
        mandatory_raw,
        asks,
        priority_map=priority_map,
        planner=planner,
        planner_constraints=planner_constraints,
        report=report,
    )
    recheck_plan["dedupe_merges"] = ask_merges
    recheck_plan["tool_requests"] = list(recheck_requests or [])

    knowledge = report.get("knowledge_references") or {}
    formal = report.get("formal_clause_context") or {}
    chapter2 = {
        "number": 2,
        "id": "specific",
        "title": "已有具体研判信息",
        "observations": copy.deepcopy(report.get("observed_facts") or []),
        "changes": copy.deepcopy(report.get("changes") or []),
        "rule_results": copy.deepcopy(report.get("rule_results") or []),
        "missing_evidence": copy.deepcopy(report.get("missing_evidence") or []),
        "pending_review": copy.deepcopy(report.get("pending_review") or []),
        "items": ch2_items,
        "recheck": recheck_plan,
        "knowledge_references": {
            "status": knowledge.get("status"),
            "corpus_version": knowledge.get("corpus_version"),
            "corpus_hash": knowledge.get("corpus_hash"),
            "citations": copy.deepcopy(knowledge.get("citations") or []),
        },
        "formal_clause_context": copy.deepcopy(formal),
    }

    # ---- Chapter 3: 未来风险（条件性分支） ----
    ch3_items: list[dict] = []
    branch_entries: list[dict] = []
    for branch in future.get("branches") or []:
        branch_id = branch.get("branch_id")
        branch_claim_items: list[dict] = []
        branch_constraint_items: list[dict] = []
        for claim in draft["claims"]:
            if claim["section"] != "future_risk" or claim.get("branch_id") != branch_id:
                continue
            items = materialize(claim)
            branch_claim_items.extend(items)
            ch3_items.extend(items)
        for constraint in draft["constraints"]:
            if constraint.get("branch_id") == branch_id and constraint["kind"] in {
                "branch_unknown", "branch_limitation"
            }:
                branch_constraint_items.append(_constraint_item(constraint))
        branch_entries.append(
            {
                "branch_id": branch_id,
                "title": branch.get("title"),
                "status": branch.get("status"),
                "defect_groups": list(branch.get("defect_groups") or []),
                "condition_items": [
                    item for item in branch_claim_items if item.get("claim_kind") == "condition"
                    and ".condition" in item["item_id"]
                ],
                "items": branch_claim_items,
                "constraints": branch_constraint_items,
            }
        )
    branch_constraints_all: list[dict] = []
    for branch in branch_entries:
        branch_constraints_all.extend(branch["constraints"])
    chapter3 = {
        "number": 3,
        "id": "future_risk",
        "title": "未来风险（条件性分支）",
        "disclaimer": future.get("disclaimer"),
        "basis": future.get("basis"),
        "scope": future.get("scope"),
        "branches": branch_entries,
        "items": ch3_items,
        "constraints": branch_constraints_all,
        "hypotheses": list(hypotheses.values()),
    }

    hypotheses_list = list(hypotheses.values())
    decision_entries = []
    for claim in draft["claims"]:
        cid = claim["id"]
        decision = decisions.get(cid)
        if decision is not None and cid != decision["claim_id"]:
            continue
        if fallback_mode:
            decision_entries.append(
                {
                    "claim_id": cid,
                    "claim_ids": [cid],
                    "decision": None,
                    "status": "fallback_1_1",
                    "source_ref": claim["source_ref"],
                    "section": claim["section"],
                    "item_ids": claim_items.get(cid, []),
                    "visible_in_publication": bool(claim_items.get(cid)),
                }
            )
            continue
        if decision is not None:
            entry = {
                "claim_id": decision["claim_id"],
                "claim_ids": decision["claim_ids"],
                "decision": decision["decision"],
                "status": "accepted",
                "source_ref": claim["source_ref"],
                "section": claim["section"],
                "evidence_ids": decision["evidence_ids"],
                "counter_evidence_ids": decision["counter_evidence_ids"],
                "hypothesis_ids": decision["hypothesis_ids"],
                "reason": decision["reason"],
                "item_ids": claim_items.get(cid, []),
                "visible_in_publication": bool(claim_items.get(cid)),
            }
            if claim_items.get(cid) is None:
                entry["item_ids"] = []
            decision_entries.append(entry)
        else:
            decision_entries.append(
                {
                    "claim_id": cid,
                    "claim_ids": [cid],
                    "decision": None,
                    "status": "fail_closed",
                    "source_ref": claim["source_ref"],
                    "section": claim["section"],
                    "reason": "待人工复核：审查未通过，保留规则原文",
                    "validation_errors": item_errors.get(cid, []),
                    "item_ids": claim_items.get(cid, []),
                    "visible_in_publication": bool(claim_items.get(cid)),
                }
            )
    rejected_claims = [
        entry["claim_id"] for entry in decision_entries if entry["decision"] == "驳回"
    ]
    publication = {
        "schema": P2_PUBLICATION_SCHEMA,
        "assessment_id": report.get("assessment_id"),
        "experiment_id": report.get("experiment_id"),
        "archive_id": report.get("archive_id"),
        "baseline_day": report.get("baseline_day"),
        "review_day": report.get("review_day"),
        "status": status,
        "degraded": status != "ai_reviewed",
        "fallback": fallback_info,
        "needs_human_review": bool(conflicts)
        or any(entry["status"] in {"fail_closed", "fallback_1_1"} for entry in decision_entries),
        "model": model_info,
        "sections": [chapter1, chapter2, chapter3],
        "hypotheses": hypotheses_list,
        "manual_review": {
            "rule_conflicts": conflicts,
            "pending_items": [
                {
                    "claim_id": entry["claim_id"],
                    "source_ref": entry.get("source_ref"),
                    "errors": entry.get("validation_errors", []),
                    "ai_advisory": (
                        {
                            "label": "AI建议 · 存在风险 · 仅供参考",
                            "advisory_only": True,
                            "not_a_formal_conclusion": True,
                            **advisories[entry["claim_id"]],
                        }
                        if entry["claim_id"] in advisories
                        else None
                    ),
                }
                for entry in decision_entries
                if entry["status"] == "fail_closed"
            ],
            "note": "规则冲突不覆盖原判定，转人工复核；必做项与硬规则保持原样。审查未通过的 AI 尝试仅作为风险建议，不进入正式结论。",
        },
        "decisions": decision_entries,
        "omitted_claim_ids": rejected_claims,
        "rule_original": {
            "assessment_id": report.get("assessment_id"),
            "report_status": report.get("status"),
            "claims": [
                {
                    "claim_id": claim["id"],
                    "source_ref": claim["source_ref"],
                    "kind": claim["kind"],
                    "section": claim["section"],
                    "text": claim["text"],
                }
                for claim in draft["claims"]
            ],
        },
    }
    publication["markdown"] = render_publication_markdown(publication)
    return publication, {"claim_items": claim_items, "claim_status": claim_status, "planner": planner_info}


def rule_publication(report: dict) -> dict:
    """Deterministic 1.1 rule publication (all claims original, no model input)."""
    report = validate_report(copy.deepcopy(report))
    draft = build_review_draft(report)
    publication, _ = _three_chapter_publication(
        report,
        draft,
        {},
        status="rule_only_1_1",
        fallback_mode=True,
        fallback_info={"scope": "rule_only_1_1", "reason": "rule_report_only"},
        model_info={"used": False},
    )
    return publication


# ---------------------------------------------------------------------------
# Deterministic publication Markdown renderer
# ---------------------------------------------------------------------------


def _md_value(value) -> str:
    if value is None:
        return "—"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        text = f"{value:.6f}".rstrip("0").rstrip(".")
        return "0" if text in {"", "-0"} else text
    return str(value)


def _md_cell(value) -> str:
    return _md_value(value).replace("|", "\\|").replace("\n", " ")


def _render_item_lines(lines: list[str], item: dict) -> None:
    text = item.get("text", "")
    suffix = ""
    if item.get("limits"):
        suffix += "（限制：" + "；".join(item["limits"]) + "）"
    if item.get("reopen_when"):
        suffix += f"（重新判断条件：{item['reopen_when']}）"
    marker = ""
    if item.get("review_status") == "pending_human_review":
        marker = "〔待人工复核〕"
    elif item.get("kind") == "hypothesis_supplement":
        marker = "〔假设，非事实〕"
    lines.append(f"- {marker}{text}{suffix}")


def render_publication_markdown(publication: dict) -> str:
    """Deterministically render the three-chapter structured publication."""
    lines: list[str] = []
    lines.append(f"# 研判报告 {publication.get('assessment_id', '')}")
    lines.append("")
    lines.append(f"- 实验：{_md_value(publication.get('experiment_id'))}")
    lines.append(f"- 档案：{_md_value(publication.get('archive_id'))}")
    lines.append(
        f"- 对照日期：基准日 {_md_value(publication.get('baseline_day'))} / "
        f"复查日 {_md_value(publication.get('review_day'))}"
    )
    lines.append(f"- 发布状态：{_md_value(publication.get('status'))}")
    lines.append(f"- 降级：{_md_value(publication.get('degraded'))}")
    lines.append(f"- 是否需人工复核：{_md_value(publication.get('needs_human_review'))}")
    fallback = publication.get("fallback")
    if isinstance(fallback, dict) and fallback.get("scope") == "full_1_1":
        lines.append("")
        lines.append(
            f"> 模型审查不可用（{fallback.get('code')}：{fallback.get('message')}），"
            "本报告已回退为完整 1.1 规则原稿；原始规则报告仍可单独查看。"
        )
    elif isinstance(fallback, dict) and fallback.get("scope") == "items":
        lines.append("")
        lines.append(
            "> 部分主张审查未通过并已按分项 fail-closed 回退为规则原文并标记待人工复核；"
            "其余已通过审查的条目继续发布。"
        )
    lines.append("")

    sections = {section["id"]: section for section in publication.get("sections", [])}
    ch1 = sections.get("overall", {})
    lines.append("## 1. 总体分析")
    lines.append("")
    if ch1.get("scope"):
        lines.append(f"范围：{ch1['scope']}")
        lines.append("")
    for item in ch1.get("summary_items", []):
        _render_item_lines(lines, item)
    if ch1.get("summary_items"):
        lines.append("")
    if ch1.get("defect_groups"):
        lines.append("涉及病害组：" + "、".join(ch1["defect_groups"]))
        lines.append("")
    for heading, key in (
        ("支持事实", "supporting_items"),
        ("未知与证据缺口", "unknown_items"),
        ("可跟踪条件", "trackable_items"),
        ("升级条件", "escalation_items"),
        ("局限", "limitation_items"),
    ):
        items = ch1.get(key) or []
        if not items:
            continue
        lines.append(f"**{heading}**")
        lines.append("")
        for item in items:
            _render_item_lines(lines, item)
        lines.append("")

    ch2 = sections.get("specific", {})
    lines.append("## 2. 已有具体研判信息")
    lines.append("")
    observations = ch2.get("observations") or []
    if observations:
        lines.append("### 观测事实（规则事实，不可由模型修改）")
        lines.append("")
        lines.append("| 观测 | 日期 | 类别 | 墙面 | 镜头 | 覆盖 | 标定 | 长度 mm | 宽度 mm | 面积 cm² | 原图 |")
        lines.append("|---|---|---|---|---|---|---|---:|---:|---:|---|")
        for fact in observations:
            lines.append(
                "| "
                + " | ".join(
                    _md_cell(item)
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
    changes = ch2.get("changes") or []
    if changes:
        lines.append("### 变化判读（硬规则，不可由模型修改）")
        lines.append("")
        lines.append("| 指标 | 基准值 | 复查值 | 原始差值 | 可比 | 趋势 | 状态 | 说明 |")
        lines.append("|---|---:|---:|---:|---|---|---|---|")
        for change in changes:
            lines.append(
                "| "
                + " | ".join(
                    _md_cell(item)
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
    rules = ch2.get("rule_results") or []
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
    gaps = ch2.get("missing_evidence") or []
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

    recheck = ch2.get("recheck") or {}
    lines.append("### 复查规划")
    lines.append("")
    mandatory = recheck.get("mandatory") or []
    if mandatory:
        lines.append("**强制任务（必做项，保留不变）**")
        lines.append("")
        for entry in mandatory:
            lines.append(f"- `{entry.get('mandatory_id')}` {entry['text']}")
        lines.append("")
    ordered = recheck.get("ordered") or []
    optional_ordered = [entry for entry in ordered if entry.get("kind") == "optional"]
    if optional_ordered:
        lines.append("**可选复查（按最终规划顺序）**")
        lines.append("")
        for entry in optional_ordered:
            lines.append(f"{entry['rank']}. {entry['text']}")
            if entry.get("priority_reason"):
                lines.append(
                    f"   - 若只能多查一项，查此项的优先理由：{entry['priority_reason']}"
                )
            if entry.get("distinguishes"):
                lines.append("   - 能区分的解释：" + "、".join(entry["distinguishes"]))
            if entry.get("if_result"):
                for key, handling in entry["if_result"].items():
                    lines.append(f"   - 若结果指向 {key}，处理方式：{handling}")
            if entry.get("limits"):
                lines.append("   - 限制：" + "；".join(entry["limits"]))
            if entry.get("reopen_when"):
                lines.append(f"   - 重新判断条件：{entry['reopen_when']}")
        lines.append("")
    elif not mandatory:
        lines.append("本报告无额外复查规划。")
        lines.append("")
    if (recheck.get("dedupe_merges") or []):
        lines.append(f"（已合并重复复查需求 {len(recheck['dedupe_merges'])} 项。）")
        lines.append("")

    formal = ch2.get("formal_clause_context") or {}
    if formal:
        lines.append("### 正式条款检索（仅经批准且权利确认的条款）")
        lines.append("")
        lines.append(f"- 检索状态：{_md_value(formal.get('status'))}")
        lines.append(f"- 评估基准日期（显式）：{_md_value(formal.get('evaluation_reference_date'))}")
        lines.append(f"- 适用范围（显式）：{_md_value(formal.get('scope'))}")
        lines.append(
            f"- 返回/符合条款数：{formal.get('returned_clauses')} / {formal.get('registry_eligible_clauses')}"
        )
        if formal.get("disclosure"):
            lines.append("")
            lines.append(f"说明：{formal['disclosure']}")
        lines.append("")
    citations = (ch2.get("knowledge_references") or {}).get("citations") or []
    if citations:
        lines.append("### 参考资料（非正式规范依据）")
        lines.append("")
        for citation in citations:
            lines.append(
                f"- {citation.get('title', '')} · {citation.get('locator', '')} · "
                f"{citation.get('url', '')}（仅参考）"
            )
        lines.append("")
    pending = ch2.get("pending_review") or []
    if pending:
        lines.append("### 待人工复核观测")
        lines.append("")
        for entry in pending:
            lines.append(
                f"- {entry.get('id')}（{entry.get('day')}，{entry.get('category')}）："
                "未归入当前档案，不作为历史事实参与比较。"
            )
        lines.append("")

    ch3 = sections.get("future_risk", {})
    lines.append("## 3. 未来风险（条件性分支）")
    lines.append("")
    if ch3.get("disclaimer"):
        lines.append(ch3["disclaimer"])
        lines.append("")
    if ch3.get("basis"):
        lines.append(f"分支依据：{ch3['basis']}")
        lines.append("")
    if ch3.get("scope"):
        lines.append(f"范围：{ch3['scope']}")
        lines.append("")
    branches = ch3.get("branches") or []
    if not branches:
        batch_items = ch3.get("items") or []
        for item in batch_items:
            _render_item_lines(lines, item)
        for item in ch3.get("constraints") or []:
            _render_item_lines(lines, item)
        lines.append("")
    for index, branch in enumerate(branches, 1):
        lines.append(f"### 3.{index} {branch.get('title', branch.get('branch_id', ''))}")
        lines.append("")
        lines.append(f"- 分支标识：`{branch.get('branch_id', '')}`")
        lines.append(f"- 状态：{branch.get('status', '')}")
        for item in branch.get("condition_items") or []:
            _render_item_lines(lines, item)
        lines.append("")
        for item in branch.get("items") or []:
            if item.get("item_id") in {i["item_id"] for i in branch.get("condition_items") or []}:
                continue
            _render_item_lines(lines, item)
        if branch.get("constraints"):
            lines.append("")
            for item in branch["constraints"]:
                _render_item_lines(lines, item)
        lines.append("")

    hypotheses = ch3.get("hypotheses") or []
    if hypotheses:
        lines.append("### 待验证解释（假设，非事实，不得作为正式结论）")
        lines.append("")
        for hypothesis in hypotheses:
            lines.append(
                f"- `{hypothesis['hypothesis_id']}`（{hypothesis.get('status', '待验证')}）："
                f"{hypothesis['statement']}"
            )
            lines.append(
                "  - 支持证据：" + ("、".join(hypothesis.get("support_evidence_ids") or []) or "无")
            )
            counter_ids = hypothesis.get("counter_evidence_ids") or []
            lines.append(
                "  - 反证："
                + (
                    "、".join(counter_ids)
                    if counter_ids
                    else hypothesis.get("counter_evidence", _REOPEN_EXPECTED)
                )
            )
            gaps = hypothesis.get("evidence_gaps") or []
            lines.append("  - 缺口：" + ("；".join(gaps) if gaps else "未列出"))
            lines.append(f"  - 区分方法：{hypothesis.get('discrimination', '')}")
        lines.append("")

    manual = publication.get("manual_review") or {}
    if manual.get("rule_conflicts"):
        lines.append("### 规则冲突（转人工复核，不覆盖原判定）")
        lines.append("")
        for conflict in manual["rule_conflicts"]:
            lines.append(
                f"- `{conflict.get('constraint_id')}`（规则 {conflict.get('rule_id')}，"
                f"原状态 {conflict.get('original_state')}）：{conflict.get('reason')}"
            )
        lines.append("")
    pending_items = manual.get("pending_items") or []
    if pending_items:
        lines.append("### 审查未通过条目（正式结论保留规则原文；以下 AI 建议存在风险，仅供参考）")
        lines.append("")
        for item in pending_items:
            codes = ", ".join(sorted({error.get("code", "unknown") for error in item.get("errors", [])}))
            lines.append(f"- {item.get('claim_id')}（{item.get('source_ref')}）：{codes}")
            advisory = item.get("ai_advisory") or {}
            proposed = advisory.get("proposed_text")
            if proposed:
                lines.append(f"  - AI 建议（存在风险，仅供参考，不构成正式结论）：{proposed}")
            if advisory.get("reason"):
                lines.append(f"  - AI 理由（未通过校验）：{advisory['reason']}")
            lines.append("  - 正式结论仍采用规则原文，需人工复核后方可改变。")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


# ---------------------------------------------------------------------------
# Main orchestration
# ---------------------------------------------------------------------------


def _failure_reason(exc: Exception) -> tuple[str, str]:
    if isinstance(exc, ModelTimeoutError):
        return "model_timeout", str(exc)
    if isinstance(exc, ModelResponseError):
        return "invalid_model_output", str(exc)
    return "model_unavailable", str(exc)


def _structured_error_list(errors: list[dict]) -> list[dict]:
    result = []
    for error in errors[:40]:
        result.append(
            {
                key: error[key]
                for key in ("claim_id", "claim_ids", "code", "message", "field", "index", "evidence_ids", "hypothesis_ids")
                if key in error
            }
        )
    return result


def _evidence_gate_errors(draft: dict, decide_result: dict, investigations: list[dict]) -> list[dict]:
    """Reject a report that fetched same-direction control evidence but left every
    optional recheck verbatim. Ordering alone does not make a review decision.

    Only raw-direction comparison signals trigger this gate; absence of controls
    (no_records), failed tools, or non-comparable results do not force edits.
    """
    signals = []
    for inv in investigations:
        result = inv.get("result") or {}
        if inv.get("tool") != "query_nearby_defects" or result.get("status") != "ok":
            continue
        for record in result.get("records") or []:
            if (
                record.get("kind") == "nearby_comparison"
                and record.get("same_direction_as_target") is True
                and record.get("comparison_basis") == "raw_direction_only_not_comparable"
            ):
                signals.append(record.get("evidence_id"))
    if not signals:
        return []
    recheck_ids = [c["id"] for c in draft["claims"] if c.get("recheck")]
    if not recheck_ids:
        return []
    decisions = decide_result.get("decisions") or {}
    errors = decide_result.get("item_errors") or {}
    changed = False
    for cid in recheck_ids:
        decision = decisions.get(cid)
        if not decision or cid in errors:
            continue
        kind = decision.get("decision")
        if kind in ("修正", "驳回", "补充", "暂缓"):
            original = next((c.get("text") for c in draft["claims"] if c["id"] == cid), "")
            replacement = decision.get("replacement") or ""
            if kind != "修正" or _normalize_text(replacement) != _normalize_text(original):
                changed = True
                break
    if changed:
        return []
    return [
        {
            "code": "neighbor_evidence_not_reflected_in_recheck",
            "message": (
                "同批次对照记录显示原始差值同向变化（不可比），但所有可选复查建议仍原样采纳，"
                "只用排序无法体现证据对建议的作用。请比较共同标定/测量偏差与局部变化的解释；"
                "如证据改变最优先复查项，必须以“修正”或“暂缓”给出有证据的新建议并引用对照证据 ID；"
                "不得声称增长或确认原因。"
            ),
            "evidence_ids": sorted(set(signals)),
            "claim_ids": recheck_ids,
        }
    ]


def review_report(
    report: dict,
    *,
    model,
    tools=None,
    planner=None,
    max_queries: int = DEFAULT_MAX_QUERIES,
    max_corrections: int = DEFAULT_MAX_CORRECTIONS,
    tool_cache: dict | None = None,
    batch_key: str | None = None,
    model_name: str | None = None,
    planner_constraints: dict | None = None,
) -> dict:
    """Review, investigate and rewrite one structured rule report.

    Returns ``{"review": dict, "publication": dict}``.  See module docstring
    for the model/tools contract and fallback behaviour.
    """
    started = time.perf_counter()
    started_at = _utc_now()
    if not isinstance(report, dict):
        raise ContractError("invalid_report", "report must be an object")
    report = validate_report(copy.deepcopy(report))
    if type(max_queries) is not int or max_queries < 0 or max_queries > 12:
        raise ValueError("max_queries must be an int between 0 and 12")
    if type(max_corrections) is not int or max_corrections < 0 or max_corrections > 4:
        raise ValueError("max_corrections must be an int between 0 and 4")
    if model is None:
        model = build_ollama_model()
    if not callable(model):
        raise TypeError("model must be callable model(stage, payload) -> dict")
    if tools is not None and not callable(tools):
        raise TypeError("tools must be callable tools(name, args) -> dict")
    if planner is not None and not callable(planner):
        raise TypeError("planner must be callable or None")
    tool_fn = tools if tools is not None else unconfigured_tools
    resolved_model_name = (
        model_name
        or getattr(model, "model_name", None)
        or getattr(model, "__name__", None)
        or "injected_model"
    )
    effective_batch = batch_key or report.get("experiment_id") or report.get("assessment_id")

    draft = build_review_draft(report)
    known_evidence: set[str] = {fact["id"] for fact in draft["facts"]}
    evidence_texts: dict[str, str] = {
        fact["id"]: fact["text"] + " " + _canon(fact.get("data") or {})
        for fact in draft["facts"]
    }
    constraint_texts: list[str] = [constraint["text"] for constraint in draft["constraints"]]
    growth_allowed = bool(report.get("changes")) and all(
        change.get("trend") == "increase"
        for change in report.get("changes") or []
        if change.get("metric") in {"length", "width", "area"} and change.get("raw_delta_allowed")
    ) and any(
        change.get("trend") is not None for change in report.get("changes") or []
    )
    calls: list[dict] = []
    investigations: list[dict] = []
    query_duplicates: list[dict] = []
    query_dropped: list[dict] = []
    query_rejected: list[dict] = []
    recheck_requests: list[dict] = []
    corrections: list[dict] = []
    fallbacks: list[dict] = []
    initial_notes: list[dict] = []
    warnings: list[str] = []
    queries_requested = 0

    def invoke(stage: str, payload: dict) -> dict:
        if len(calls) >= MAX_MODEL_CALLS:
            raise ModelTransportError("model_call_budget_exceeded")
        call_started = time.perf_counter()
        try:
            output = model(stage, payload)
        except (ModelTimeoutError, TimeoutError, socket.timeout) as exc:
            calls.append(
                {
                    "stage": stage,
                    "status": "timeout",
                    "duration_ms": round((time.perf_counter() - call_started) * 1000.0, 3),
                    "error": str(exc)[:200],
                }
            )
            raise ModelTimeoutError(str(exc)) from exc
        except (ModelTransportError, ModelResponseError):
            calls.append(
                {
                    "stage": stage,
                    "status": "error",
                    "duration_ms": round((time.perf_counter() - call_started) * 1000.0, 3),
                }
            )
            raise
        except Exception as exc:
            calls.append(
                {
                    "stage": stage,
                    "status": "error",
                    "duration_ms": round((time.perf_counter() - call_started) * 1000.0, 3),
                    "error": f"{type(exc).__name__}: {exc}"[:200],
                }
            )
            raise ModelTransportError(f"{type(exc).__name__}: {exc}") from exc
        duration = round((time.perf_counter() - call_started) * 1000.0, 3)
        if not isinstance(output, dict):
            calls.append(
                {"stage": stage, "status": "invalid_output", "duration_ms": duration}
            )
            raise ModelResponseError("model_output_not_object")
        calls.append({"stage": stage, "status": "ok", "duration_ms": duration})
        return output

    full_fallback: dict | None = None
    decide_result: dict | None = None
    stages_executed: list[str] = []
    correction_used = 0

    def correction_payload(target_stage: str, errors: list[dict], previous_output: dict) -> dict:
        return {
            "stage": STAGE_CORRECT,
            "target_stage": target_stage,
            "errors": _structured_error_list(errors),
            "previous_output": _sanitize_json(previous_output),
            "allowed_claim_ids": [claim["id"] for claim in draft["claims"]],
            "instructions": {
                "output": (
                    "The previous output failed validation. Return only the corrected JSON object for "
                    f"target_stage={target_stage}: decisions, hypotheses, rule_conflicts, recheck_priority. "
                    "Do not echo this request, stage, errors, previous_output, facts, claims, constraints "
                    "or tool_results. Fix all listed errors; for neighbor_evidence_not_reflected_in_recheck "
                    "revise at least one listed recheck claim with decision 修正 or 暂缓, supported by the "
                    "retrieved neighbor evidence id. Keep facts E* and constraints K* unchanged and cite "
                    "only supplied evidence IDs."
                ),
                **_review_schema_hints(),
            },
            "facts": draft["facts"],
            "constraints": draft["constraints"],
            "claims": draft["claims"],
            "known_evidence_ids": sorted(known_evidence),
            "tool_results": [
                {
                    **inv["result"],
                    "purpose": inv.get("purpose"),
                    "claim_ids": inv.get("claim_ids") or [],
                }
                for inv in investigations
            ],
        }

    # ---- Stage 1: review ---------------------------------------------------
    stage1_parsed: dict | None = None
    try:
        stage1_raw = invoke(
            STAGE_REVIEW,
            _stage1_payload(draft, max_queries=max_queries, max_corrections=max_corrections),
        )
        stages_executed.append(STAGE_REVIEW)
        stage1_parsed = _parse_stage1_output(stage1_raw, draft, report)
        if stage1_parsed["structural_errors"] and max_corrections > 0:
            correction_used += 1
            corrections.append(
                {
                    "target_stage": STAGE_REVIEW,
                    "attempt": correction_used,
                    "errors": _structured_error_list(stage1_parsed["structural_errors"]),
                    "status": "requested",
                }
            )
            try:
                corrected = invoke(
                    STAGE_CORRECT,
                    correction_payload(STAGE_REVIEW, stage1_parsed["structural_errors"], stage1_raw),
                )
                stages_executed.append(STAGE_CORRECT)
                stage1_parsed = _parse_stage1_output(corrected, draft, report)
                corrections[-1]["status"] = "still_invalid" if stage1_parsed["structural_errors"] else "repaired"
            except (ModelTimeoutError, ModelTransportError, ModelResponseError) as exc:
                corrections[-1]["status"] = "failed"
                corrections[-1]["error"] = str(exc)[:200]
                full_fallback = {
                    "scope": "full_1_1",
                    "code": _failure_reason(exc)[0],
                    "message": _failure_reason(exc)[1],
                }
        elif stage1_parsed["structural_errors"]:
            full_fallback = {
                "scope": "full_1_1",
                "code": "invalid_model_output",
                "message": "; ".join(e["code"] for e in stage1_parsed["structural_errors"]),
            }
        if stage1_parsed["structural_errors"] and full_fallback is None:
            full_fallback = {
                "scope": "full_1_1",
                "code": "invalid_model_output",
                "message": "; ".join(e["code"] for e in stage1_parsed["structural_errors"]),
            }
    except (ModelTimeoutError, ModelTransportError, ModelResponseError) as exc:
        code, message = _failure_reason(exc)
        full_fallback = {"scope": "full_1_1", "code": code, "message": message}

    # ---- Stage 1 queries / one-shot ---------------------------------------
    if full_fallback is None and stage1_parsed is not None:
        initial_notes = stage1_parsed["review_notes"]
        query_rejected.extend(stage1_parsed["rejected_queries"])
        if stage1_parsed["one_shot"] is not None:
            decide_raw = _strip_stage1_only(stage1_parsed["one_shot"])
            # one-shot completion: validate decisions from the single review call
            decide_result = _validate_decide_output(
                decide_raw,
                draft=draft,
                report=report,
                known_evidence=known_evidence,
                evidence_texts=evidence_texts,
                constraint_texts=constraint_texts,
                growth_allowed=growth_allowed,
            )
        else:
            queries_requested = stage1_parsed["raw_query_count"]
            investigations, query_duplicates, query_dropped, recheck_requests, _ = _execute_queries(
                stage1_parsed["queries"],
                tools=tool_fn,
                report=report,
                draft=draft,
                cache=tool_cache,
                batch_key=effective_batch,
                max_queries=max_queries,
            )
            for inv in investigations:
                for record in inv["records"]:
                    eid = record["evidence_id"]
                    known_evidence.add(eid)
                    evidence_texts[eid] = _canon(record)
            # ---- Stage 2: decide ----
            if any(q["tool"] == "request_recheck" for q in stage1_parsed["queries"][:max_queries]):
                warnings.append("request_recheck_recorded_no_archive_write")
            stage2_payload = _stage2_payload(
                draft,
                investigations=investigations,
                review_notes=initial_notes,
                known_evidence_ids=sorted(known_evidence),
            )
            try:
                stage2_raw = invoke(STAGE_DECIDE, stage2_payload)
                stages_executed.append(STAGE_DECIDE)
                decide_result = _validate_decide_output(
                    _strip_stage1_only(stage2_raw),
                    draft=draft,
                    report=report,
                    known_evidence=known_evidence,
                    evidence_texts=evidence_texts,
                    constraint_texts=constraint_texts,
                    growth_allowed=growth_allowed,
                )
            except (ModelTimeoutError, ModelTransportError, ModelResponseError) as exc:
                code, message = _failure_reason(exc)
                full_fallback = {"scope": "full_1_1", "code": code, "message": message}

        # ---- Validation correction loop for decide output ----
        if full_fallback is None and decide_result is not None:
            all_errors = (
                decide_result["structural_errors"]
                + [error for errors in decide_result["item_errors"].values() for error in errors]
                + _evidence_gate_errors(draft, decide_result, investigations)
            )
            if all_errors and max_corrections > correction_used:
                correction_used += 1
                previous_output = (
                    _strip_stage1_only(stage1_parsed["one_shot"])
                    if stage1_parsed["one_shot"] is not None
                    else stage2_raw
                )
                corrections.append(
                    {
                        "target_stage": STAGE_DECIDE,
                        "attempt": correction_used,
                        "errors": _structured_error_list(all_errors),
                        "status": "requested",
                    }
                )
                try:
                    corrected = invoke(
                        STAGE_CORRECT,
                        correction_payload(STAGE_DECIDE, all_errors, previous_output),
                    )
                    stages_executed.append(STAGE_CORRECT)
                    second = _validate_decide_output(
                        _strip_stage1_only(corrected),
                        draft=draft,
                        report=report,
                        known_evidence=known_evidence,
                        evidence_texts=evidence_texts,
                        constraint_texts=constraint_texts,
                        growth_allowed=growth_allowed,
                    )
                    decide_result = _merge_corrected(decide_result, second)
                    residual = (
                        decide_result["structural_errors"]
                        + [e for errs in decide_result["item_errors"].values() for e in errs]
                    )
                    corrections[-1]["status"] = "repaired" if not residual else "still_invalid"
                    corrections[-1]["remaining_error_count"] = len(residual)
                except (ModelTimeoutError, ModelTransportError, ModelResponseError) as exc:
                    corrections[-1]["status"] = "failed"
                    corrections[-1]["error"] = str(exc)[:200]
                    if decide_result["structural_errors"]:
                        code, message = _failure_reason(exc)
                        full_fallback = {"scope": "full_1_1", "code": code, "message": message}
            if full_fallback is None:
                remaining_gate = _evidence_gate_errors(draft, decide_result, investigations)
                if remaining_gate:
                    full_fallback = {
                        "scope": "full_1_1",
                        "code": "evidence_not_acted_on",
                        "message": remaining_gate[0]["message"],
                    }
            if full_fallback is None and decide_result["structural_errors"]:
                full_fallback = {
                    "scope": "full_1_1",
                    "code": "invalid_model_output",
                    "message": "; ".join(
                        sorted({e.get("code", "invalid") for e in decide_result["structural_errors"]})
                    ),
                }

    # ---- Build publication / review ---------------------------------------
    finished_at = _utc_now()
    model_info = {
        "name": resolved_model_name,
        "calls": calls,
        "call_count": len(calls),
        "stages": stages_executed,
        "total_duration_ms": round(sum(call["duration_ms"] for call in calls), 3),
    }
    decisions_map: dict[str, dict] = {}
    item_errors: dict[str, list[dict]] = {}
    if full_fallback is None and decide_result is not None:
        for claim in draft["claims"]:
            cid = claim["id"]
            decision = decide_result["decisions"].get(cid)
            if decision is not None and cid not in decide_result["item_errors"]:
                decisions_map[cid] = decision
            else:
                item_errors[cid] = decide_result["item_errors"].get(cid) or [
                    {"claim_id": cid, "code": "missing_decision", "message": "模型未覆盖该主张"}
                ]
        if draft["claims"] and not decisions_map:
            # Every single claim failed validation: the whole model output is
            # untrustworthy, so fall back to the complete 1.1 rule publication.
            full_fallback = {
                "scope": "full_1_1",
                "code": "all_decisions_invalid",
                "message": "; ".join(
                    sorted({e.get("code", "invalid") for errs in item_errors.values() for e in errs})
                ),
            }
            fallbacks.append(
                {
                    "scope": "item",
                    "code": "all_decisions_invalid",
                    "message": full_fallback["message"],
                    "items": [
                        {
                            "claim_id": cid,
                            "codes": sorted({e.get("code", "unknown") for e in errs}),
                        }
                        for cid, errs in sorted(item_errors.items())
                    ][:20],
                }
            )

    if full_fallback is not None:
        fallbacks.append(full_fallback)
        publication, meta = _three_chapter_publication(
            report,
            draft,
            {},
            status="fallback_1_1",
            fallback_mode=True,
            fallback_info=full_fallback,
            model_info=model_info,
        )
        review_status = "fallback_1_1"
        review_decisions = []
        for claim in draft["claims"]:
            review_decisions.append(
                {
                    "claim_id": claim["id"],
                    "claim_ids": [claim["id"]],
                    "decision": None,
                    "status": "fallback_1_1",
                    "source_ref": claim["source_ref"],
                    "section": claim["section"],
                    "original_text": claim["text"],
                    "revised_text": claim["text"],
                    "reason": full_fallback["message"],
                    "evidence_ids": claim.get("evidence_ids", []),
                    "counter_evidence_ids": [],
                    "hypothesis_ids": [],
                    "limits": [],
                    "reopen_when": None,
                    "publication_item_ids": meta["claim_items"].get(claim["id"], []),
                    "visible_in_publication": bool(meta["claim_items"].get(claim["id"])),
                    "review_status": "fallback_1_1",
                }
            )
        review_hypotheses: list[dict] = []
        review_conflicts: list[dict] = []
        planner_info = meta["planner"]
        priority_entries: list[dict] = []
        hypothesis_errors: list[dict] = []
        conflict_errors: list[dict] = []
        priority_errors: list[dict] = []
    else:
        assert decide_result is not None
        hypotheses = decide_result["hypotheses"]
        conflicts = decide_result["rule_conflicts"]
        priority_entries = decide_result["recheck_priority"]
        hypothesis_errors = decide_result["hypothesis_errors"]
        conflict_errors = decide_result["conflict_errors"]
        priority_errors = decide_result["priority_errors"]
        priority_map = {entry["claim_id"]: entry for entry in priority_entries}
        failed_claims = sorted(item_errors)
        status = "partial_fallback" if failed_claims else "ai_reviewed"
        item_fallback = None
        if failed_claims:
            item_fallback = {
                "scope": "items",
                "items": [
                    {
                        "claim_id": cid,
                        "codes": sorted({e.get("code", "unknown") for e in errs}),
                        "status": "pending_human_review",
                    }
                    for cid, errs in sorted(item_errors.items())
                ],
            }
            fallbacks.extend(
                {
                    "scope": "item",
                    "claim_id": cid,
                    "code": "fail_closed",
                    "message": "; ".join(sorted({e.get("code", "unknown") for e in errs})),
                }
                for cid, errs in sorted(item_errors.items())
            )
        publication, meta = _three_chapter_publication(
            report,
            draft,
            decisions_map,
            status=status,
            fallback_mode=False,
            item_errors=item_errors,
            hypotheses=hypotheses,
            conflicts=conflicts,
            priority_map=priority_map,
            planner=planner,
            planner_constraints=planner_constraints,
            recheck_requests=recheck_requests,
            fallback_info=item_fallback,
            model_info=model_info,
            advisories=decide_result.get("rejected_attempts", {}),
        )
        planner_info = meta["planner"]
        review_status = status
        review_decisions = []
        for claim in draft["claims"]:
            cid = claim["id"]
            decision = decisions_map.get(cid)
            if decision is not None and cid != decision["claim_id"]:
                continue
            errors = item_errors.get(cid, [])
            if decision is not None:
                revised_text = None
                if decision["decision"] == "修正":
                    revised_text = decision["replacement"]
                elif decision["decision"] == "补充":
                    revised_text = decision["replacement"]
                elif decision["decision"] == "暂缓":
                    revised_text = (
                        f"暂缓判断（缺失条件与补查方法）：{decision['replacement']}；"
                        f"何时可重新判断：{decision['reopen_when']}"
                    )
                elif decision["decision"] == "采纳":
                    revised_text = claim["text"]
                review_decisions.append(
                    {
                        "claim_id": cid,
                        "claim_ids": decision["claim_ids"],
                        "decision": decision["decision"],
                        "status": "accepted",
                        "source_ref": claim["source_ref"],
                        "section": claim["section"],
                        "original_text": claim["text"],
                        "revised_text": revised_text,
                        "reason": decision["reason"],
                        "evidence_ids": decision["evidence_ids"],
                        "counter_evidence_ids": decision["counter_evidence_ids"],
                        "hypothesis_ids": decision["hypothesis_ids"],
                        "limits": decision["limits"],
                        "reopen_when": decision["reopen_when"],
                        "publication_item_ids": meta["claim_items"].get(cid, []),
                        "visible_in_publication": bool(meta["claim_items"].get(cid)),
                        "review_status": "accepted",
                    }
                )
            else:
                review_decisions.append(
                    {
                        "claim_id": cid,
                        "claim_ids": [cid],
                        "decision": None,
                        "status": "fail_closed",
                        "source_ref": claim["source_ref"],
                        "section": claim["section"],
                        "original_text": claim["text"],
                        "revised_text": claim["text"] + "【待人工复核：审查未通过，保留规则原文】",
                        "reason": "审查未通过，按分项 fail-closed 保留规则原文；模型原建议仅作风险提示",
                        "evidence_ids": claim.get("evidence_ids", []),
                        "counter_evidence_ids": [],
                        "hypothesis_ids": [],
                        "limits": [],
                        "reopen_when": None,
                        "validation_errors": errors,
                        "ai_advisory": (
                            {
                                "label": "AI建议 · 存在风险 · 仅供参考",
                                "advisory_only": True,
                                "not_a_formal_conclusion": True,
                                **decide_result.get("rejected_attempts", {})[cid],
                            }
                            if cid in decide_result.get("rejected_attempts", {})
                            else None
                        ),
                        "publication_item_ids": meta["claim_items"].get(cid, []),
                        "visible_in_publication": bool(meta["claim_items"].get(cid)),
                        "review_status": "pending_human_review",
                    }
                )
        review_hypotheses = list(hypotheses.values())
        review_conflicts = conflicts

    total_ms = round((time.perf_counter() - started) * 1000.0, 3)
    review = {
        "schema": P2_REVIEW_SCHEMA,
        "assessment_id": report.get("assessment_id"),
        "experiment_id": report.get("experiment_id"),
        "archive_id": report.get("archive_id"),
        "status": review_status,
        "model": model_info,
        "knowledge": {
            "versions": copy.deepcopy(report.get("versions") or {}),
            "formal_clause_status": (report.get("formal_clause_context") or {}).get("status"),
            "reference_seed_status": (report.get("reference_seed") or {}).get("status"),
            "knowledge_reference_status": (report.get("knowledge_references") or {}).get("status"),
        },
        "draft": {
            "draft_hash": draft["draft_hash"],
            "fact_ids": [fact["id"] for fact in draft["facts"]],
            "constraint_ids": [constraint["id"] for constraint in draft["constraints"]],
            "claim_ids": [claim["id"] for claim in draft["claims"]],
            "facts": copy.deepcopy(draft["facts"]),
            "constraints": copy.deepcopy(draft["constraints"]),
            "claims": copy.deepcopy(draft["claims"]),
        },
        "initial_review": initial_notes,
        "queries": {
            "requested_count": queries_requested,
            "valid_count": len(stage1_parsed["queries"]) if stage1_parsed else 0,
            "duplicates": query_duplicates,
            "dropped": query_dropped,
            "rejected": query_rejected,
            "investigations": investigations,
        },
        "decisions": review_decisions,
        "hypotheses": review_hypotheses,
        "hypothesis_errors": hypothesis_errors,
        "rule_conflicts": review_conflicts,
        "rule_conflict_errors": conflict_errors,
        "recheck_priority": priority_entries,
        "recheck_priority_errors": priority_errors,
        "planner": planner_info,
        "corrections": corrections,
        "fallbacks": fallbacks,
        "warnings": warnings,
        "limits_config": {
            "max_queries": max_queries,
            "max_corrections": max_corrections,
            "tool_cache_key": effective_batch,
        },
        "timings": {"total_ms": total_ms},
        "started_at": started_at,
        "finished_at": finished_at,
        "notes": [
            "审查记录保留每条主张的修改前后文本、引用证据 ID、工具调查、模型耗时与降级状态。",
            "事实 E*、硬约束 K*、必做项与原判定不因模型输出而修改；规则冲突转人工复核。",
            "模型生成的替代/补充文字经数字、单位、否定、条件、因果与假设标记校验；未通过项按分项 fail-closed 保留规则原文。",
        ],
    }
    return {"review": review, "publication": publication}


__all__ = [
    "P2_REVIEW_SCHEMA",
    "P2_PUBLICATION_SCHEMA",
    "DECISION_TYPES",
    "TOOL_NAMES",
    "TOOL_SPECS",
    "LocalOllamaModel",
    "ModelTimeoutError",
    "ModelTransportError",
    "ModelResponseError",
    "build_ollama_model",
    "unconfigured_tools",
    "validate_tool_call",
    "build_review_draft",
    "rule_publication",
    "render_publication_markdown",
    "review_report",
]
