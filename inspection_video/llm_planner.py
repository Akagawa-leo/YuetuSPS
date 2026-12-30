"""Optional OpenAI-compatible semantic storyboard planner with fail-closed facts.

The model may only choose frozen claim aliases and rephrase the supplied claims.
It receives no photos, paths, world coordinates, archive ids or hidden truth.
Numbers, units, qualifications and business validation stay deterministic.
"""
from __future__ import annotations

import http.client
import json
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

from .contracts import SCHEMA_VERSION, VideoContractError, atomic_json, loads, require, validate_handoff, validate_storyboard
from .planner import assemble_storyboard, claim_segment, overview_segment, plan

LLM_PLANNER_VERSION = "llm-semantic/1.0"
_DEFAULT_PRESET = Path(__file__).resolve().parents[1] / "LocalData" / "VideoModelPreset.json"
_MODEL_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,99}")
_KEY_ENV_RE = re.compile(r"[A-Z_][A-Z0-9_]{0,99}")
_NUMBER_RE = re.compile(r"(?<![A-Za-z_])\d+(?:\.\d+)?")
_UNIT_RE = re.compile(r"(?<![A-Za-z])(mm|cm2|cm|m|%)(?![A-Za-z0-9])", re.I)
_UPGRADE_PHRASES = (
    "安全等级", "风险等级", "危险等级", "安全评级", "结构安全", "已修复", "确认增长",
    "确定增长", "确定为病害成因", "已经稳定", "立即维修", "必须维修", "无需复查",
)


def _preset(path: str | Path | None, env: dict[str, str]):
    preset_path = Path(path) if path is not None else _DEFAULT_PRESET
    if not preset_path.is_file():
        return None, "preset_missing", None
    try:
        config = loads(preset_path.read_text(encoding="utf-8-sig"))
        require(isinstance(config, dict) and set(config) == {"enabled", "endpoint", "model", "api_key_env"}, "invalid_preset", "unexpected preset keys")
        require(type(config["enabled"]) is bool, "invalid_preset", "enabled must be boolean")
        require(all(type(config[k]) is str for k in ("endpoint", "model", "api_key_env")), "invalid_preset", "string fields required")
    except (OSError, VideoContractError, ValueError) as exc:
        return None, "invalid_config", None
    if not config["enabled"]:
        return None, "disabled", None
    endpoint_text = config["endpoint"].strip()
    endpoint = urlsplit(endpoint_text)
    valid = (
        _MODEL_RE.fullmatch(config["model"].strip()) is not None
        and len(endpoint_text) <= 512
        and all(33 <= ord(c) < 127 for c in endpoint_text)
        and "\\" not in endpoint_text
        and endpoint.scheme == "https"
        and bool(endpoint.hostname)
        and endpoint.username is None
        and endpoint.password is None
        and not endpoint.query
        and not endpoint.fragment
        and endpoint.path.endswith("/chat/completions")
        and _KEY_ENV_RE.fullmatch(config["api_key_env"]) is not None
    )
    port = endpoint.port if endpoint.port is not None else 443
    if not valid or not 1 <= port <= 65535:
        return None, "invalid_config", None
    key = env.get(config["api_key_env"], "").strip()
    if not key:
        return None, "missing_key", config["model"].strip()
    if len(key) > 2048 or any(ord(c) <= 32 or ord(c) >= 127 for c in key):
        return None, "invalid_config", config["model"].strip()
    return {"endpoint": endpoint, "port": port, "model": config["model"].strip(), "key": key}, "configured", None


def _prompt(handoff: dict, aliases: dict[str, str], target_duration_seconds: float):
    facts = []
    for alias, claim in aliases.items():
        measurements = [
            {k: m.get(k) for k in ("metric", "name", "value", "unit", "measurement_status", "error", "error_unit")}
            for m in claim.get("measurements", [])
        ]
        facts.append({
            "alias": alias, "type": claim["type"], "text": claim["text"], "status": claim["status"],
            "priority": claim["priority"], "conditions": claim["conditions"], "limitations": claim["limitations"],
            "measurements": measurements,
        })
    required = [alias for alias, c in aliases.items() if c["priority"] in {"report_focus", "mandatory_limitation"}]
    system = (
        "You are a constrained inspection-video storyboard planner. Use ONLY the supplied claim aliases. "
        "Do not invent causes, measurements, units, risk/safety grades, maintenance orders, future scenarios, "
        "or new facts. Preserve uncertainty and limitations. Mandatory claims must each appear once; optional "
        "claims may be omitted if needed to fit the duration. Return ONLY strict JSON with this exact shape: "
        "{\"segments\":[{\"segment_id\":\"S001\",\"narration\":\"...\",\"claim_ids\":[\"C001\"],\"visual_goal\":\"...\"}]}. "
        "No markdown, no extra keys, no new numbers or units. Each claim can be used at most once. "
        "The program will append every condition and limitation to the narration; do not remove or contradict them."
    )
    user = {
        "target_duration_seconds": target_duration_seconds,
        "required_aliases": required,
        "claims": facts,
        "language": "zh-CN",
        "style": "concise professional inspection briefing, spoken narration, segment-level alignment",
    }
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": json.dumps(user, ensure_ascii=False, separators=(",", ":"))},
    ]


def _http_transport(config: dict, messages: list[dict]) -> str:
    body = json.dumps({
        "model": config["model"], "messages": messages, "stream": False,
        "temperature": 0.2, "max_tokens": 1600,
    }, ensure_ascii=False).encode("utf-8")
    connection = http.client.HTTPSConnection(config["endpoint"].hostname, config["port"], timeout=45)
    try:
        connection.request("POST", config["endpoint"].path, body=body, headers={
            "Content-Type": "application/json", "Authorization": "Bearer " + config["key"],
        })
        response = connection.getresponse()
        if response.status != 200:
            raise VideoContractError("model_http_error", str(response.status))
        raw = response.read(262145)
        if len(raw) > 262144:
            raise VideoContractError("model_response_too_large")
        envelope = loads(raw.decode("utf-8"))
        content = envelope["choices"][0]["message"]["content"]
        require(isinstance(content, str), "invalid_model_message")
        return content
    except (OSError, http.client.HTTPException, KeyError, IndexError, TypeError) as exc:
        raise VideoContractError("model_unavailable", str(exc)) from exc
    finally:
        connection.close()


def _fact_check(narration: str, claim_list: list[dict]) -> None:
    safe_measurements = [
        [{k: m.get(k) for k in ("metric", "name", "value", "unit", "measurement_status", "error", "error_unit")} for m in c.get("measurements", [])]
        for c in claim_list
    ]
    allowed = "\n".join(
        [c["text"] for c in claim_list]
        + [q for c in claim_list for q in c["conditions"] + c["limitations"]]
        + [json.dumps(items, ensure_ascii=False) for items in safe_measurements]
    )
    allowed_numbers = set(_NUMBER_RE.findall(allowed))
    for number in _NUMBER_RE.findall(narration):
        try:
            allowed_numeric = {float(n) for n in allowed_numbers}
        except ValueError:
            allowed_numeric = set()
        require(float(number) in allowed_numeric, "model_added_number", number)
    allowed_units = {u.lower() for u in _UNIT_RE.findall(allowed)}
    for unit in _UNIT_RE.findall(narration):
        require(unit.lower() in allowed_units, "model_added_unit", unit)
    allowed_lower = allowed.lower()
    for phrase in _UPGRADE_PHRASES:
        if phrase in narration and phrase not in allowed_lower:
            raise VideoContractError("model_upgraded_claim", phrase)


def _validate_llm_output(content: str, handoff: dict, alias_to_claim: dict[str, dict], target_duration_seconds: float, capabilities, model_name: str) -> dict:
    parsed = loads(content)
    require(isinstance(parsed, dict) and set(parsed) == {"segments"}, "invalid_model_schema", "top-level segments required")
    rows = parsed["segments"]
    require(isinstance(rows, list) and 1 <= len(rows) <= 24, "invalid_model_schema", "segments 1..24 required")
    used_aliases = set()
    built = [overview_segment(handoff)]
    for row in rows:
        require(isinstance(row, dict) and set(row) == {"segment_id", "narration", "claim_ids", "visual_goal"}, "invalid_model_schema", "segment keys mismatch")
        sid, narration, ids, goal = row["segment_id"], row["narration"], row["claim_ids"], row["visual_goal"]
        require(isinstance(sid, str) and re.fullmatch(r"S\d{3}", sid), "invalid_model_schema", "segment_id")
        require(isinstance(narration, str) and 1 <= len(narration.strip()) <= 500, "invalid_model_schema", "narration")
        require(isinstance(goal, str) and 1 <= len(goal.strip()) <= 160, "invalid_model_schema", "visual_goal")
        require(isinstance(ids, list) and 1 <= len(ids) <= 3 and all(isinstance(a, str) and a in alias_to_claim for a in ids), "unknown_claim_alias")
        require(len(ids) == len(set(ids)), "duplicate_claim_in_segment")
        require(not (set(ids) & used_aliases), "claim_reused")
        used_aliases.update(ids)
        claim_list = [alias_to_claim[a] for a in ids]
        _fact_check(narration, claim_list)
        # The program owns final segment numbering; the model cannot collide with the overview ID.
        assigned_sid = f"S{len(built) + 1:03d}"
        built.append(claim_segment(handoff, assigned_sid, claim_list, narration, goal.strip()))
    required = {alias for alias, claim in alias_to_claim.items() if claim["priority"] in {"report_focus", "mandatory_limitation"}}
    require(required <= used_aliases, "required_claim_omitted", ",".join(sorted(required - used_aliases)))
    total = sum(s["estimated_duration"] for s in built)
    require(total <= target_duration_seconds, "model_script_over_budget", f"{total:.2f}>{target_duration_seconds}")
    doc = assemble_storyboard(handoff, target_duration_seconds, built, {
        "version": LLM_PLANNER_VERSION, "mode": "llm_semantic", "llm_used": True,
        "model": model_name, "fact_check": "numeric_units_upgrades_claim_ids_and_qualifications",
    }, capabilities)
    validate_storyboard(doc, handoff)
    return doc


def generate_storyboard_with_log(
    handoff: dict, *, target_duration_seconds: float = 90, mode: str = "auto",
    preset_path: str | Path | None = None, env: dict[str, str] | None = None,
    capabilities: dict | None = None, transport=None, qwen_ask=None,
) -> tuple[dict, dict]:
    validate_handoff(handoff)
    if mode not in {"auto", "llm", "deterministic"}:
        raise ValueError("planner mode must be auto, llm or deterministic")
    baseline = plan(handoff, target_duration_seconds=target_duration_seconds, capabilities=capabilities)
    log = {"planner_mode": mode, "fallback_used": False, "model": None, "validation_errors": []}
    if baseline["planner"]["mode"].startswith("v2_director"):
        if mode == "deterministic":
            log["status"] = "v2_director_template"
            return baseline, log
        from . import local_qwen
        doc, dlog = local_qwen.direct_v2(handoff, baseline, ask=qwen_ask)
        if doc is None:
            baseline["planner"] = {**baseline["planner"], "fallback_reason": dlog.get("reason")}
            log.update({"status": "fallback", "fallback_used": True, "reason": dlog.get("reason"), "model": dlog.get("model")})
            return baseline, log
        log.update({"status": "available", **{k: v for k, v in dlog.items() if k != "status"}})
        return doc, log
    if baseline["planner"]["mode"] == "v11_three_part":
        log["status"] = "v11_three_part"
        if baseline["planner"].get("fallback_from"):
            log.update({"fallback_used": True, "reason": baseline["planner"].get("fallback_reason")})
        return baseline, log
    if mode == "deterministic":
        log["status"] = "deterministic_baseline"
        return baseline, log
    environment = os.environ if env is None else env
    config, reason, model_name = _preset(preset_path, environment)
    if config is None:
        baseline["planner"] = {**baseline["planner"], "fallback_reason": reason}
        log.update({"status": "fallback", "fallback_used": True, "reason": reason, "model": model_name})
        return baseline, log
    aliases = {}
    for index, claim in enumerate(sorted(handoff["claims"], key=lambda c: c["claim_id"]), 1):
        aliases[f"C{index:03d}"] = claim
    messages = _prompt(handoff, aliases, target_duration_seconds)
    log["model"] = config["model"]
    try:
        content = transport(config, messages) if transport else _http_transport(config, messages)
        doc = _validate_llm_output(content, handoff, aliases, target_duration_seconds, capabilities, config["model"])
        log.update({"status": "available", "segment_count": len(doc["segments"]), "model_output_chars": len(content)})
        return doc, log
    except Exception as exc:
        code = getattr(exc, "code", "model_plan_failed")
        baseline["planner"] = {**baseline["planner"], "fallback_reason": code, "fallback_detail": str(exc)[:300]}
        log.update({"status": "fallback", "fallback_used": True, "reason": code, "validation_errors": [str(exc)[:300]]})
        return baseline, log


def generate_storyboard(handoff: dict, **kwargs) -> dict:
    return generate_storyboard_with_log(handoff, **kwargs)[0]


def write_preset_example(path: str | Path) -> Path:
    """Create an explicitly disabled preset example, never a credential."""
    return atomic_json(path, {"enabled": False, "endpoint": "", "model": "", "api_key_env": "YUETU_VIDEO_API_KEY"})
