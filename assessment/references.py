"""Unverified FMEA reference-seed integration for deterministic P1 reports.

The curated seed in ``assessment/knowledge/reference_seed.json`` is used only
as explicitly unverified reference context: evidence-gap hints and suggested
follow-up checks traceable to chain/source ids. It never becomes a confirmed
cause, a formal citation/clause, a rating threshold, or an automatic repair
recommendation. Any threshold/rating/clause-like field in the seed fails closed.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from .contracts import ContractError, loads_strict
from .history import category_group

DEFAULT_SEED_PATH = Path(__file__).resolve().parent / "knowledge" / "reference_seed.json"

CURATED_CHAINS = {
    "crack": "FMEA-CRACK-CONC-STRUCT-01",
    "water": "FMEA-LEAK-CONC-CRACK-01",
}
_CURATED_IDS = tuple(CURATED_CHAINS.values())

# Reference indicator -> snapshot evidence field / gap wording.
# field None means the current P1 snapshot schema has no matching evidence.
INDICATOR_EVIDENCE = {
    "IND-CRACK-MOVEMENT-01": {
        "gap_code": "crack_movement_monitoring_not_recorded",
        "field": None,
        "message": "裂缝位移监测/复测记录未提供，无法区分活动性裂缝与稳定裂缝。",
        "followup": "补充裂缝位移监测或按监测周期复测（如裂缝计或重复测量）",
    },
    "IND-CRACK-TYPE-01": {
        "gap_code": "crack_type_classification_not_recorded",
        "field": None,
        "message": "裂缝类型（结构性裂缝与温度/收缩裂缝）未确认，需工程评估。",
        "followup": "结合现场与结构分析区分结构性裂缝与温度/收缩裂缝",
    },
    "IND-LEAK-MOIST-STATE-01": {
        "gap_code": "leak_moisture_state_not_recorded",
        "field": None,
        "message": "渗漏湿润状态（干燥/过往湿润/湿润/反光/流水等观测描述）未记录。",
        "followup": "补充记录渗漏湿润状态等现场可观察描述",
    },
    "IND-LEAK-FLOW-RATE-01": {
        "gap_code": "leak_flow_volume_not_recorded",
        "field": None,
        "message": "渗漏流量/流水体积测量未记录。",
        "followup": "如出现流水，补充渗漏流量/体积测量（项目特定单位）",
    },
    "IND-LEAK-CRACK-WIDTH-01": {
        "gap_code": "crack_width_not_recorded",
        "field": "widthMm",
        "message": "裂缝宽度未记录。",
        "followup": "补充直接测量裂缝宽度，并在怀疑活动时重复测量",
    },
    "IND-LEAK-JOINT-MOVEMENT-01": {
        "gap_code": "joint_movement_monitoring_not_recorded",
        "field": None,
        "message": "接缝/裂缝位移监测记录未提供。",
        "followup": "补充接缝/裂缝位移监测或按足够监测周期重复测量",
    },
}

_FORBIDDEN_SEED_KEYS = {
    "threshold",
    "thresholds",
    "rating",
    "ratings",
    "score",
    "scores",
    "severity_level",
    "clauses",
    "formal_clauses",
}


def _unavailable(reason: str = "reference_seed_unavailable") -> dict:
    return {
        "status": "unavailable",
        "meta": {
            "status": "unavailable",
            "schema_version": None,
            "content_hash": None,
            "chain_ids": [],
            "seed_kind": None,
        },
        "schema_version": None,
        "content_hash": None,
        "seed_kind": None,
        "usage_policy": {
            "reference_only": True,
            "non_engineering": True,
            "contains_rating_thresholds": False,
            "contains_formal_clauses": False,
            "review_status": reason,
        },
        "chains": {},
        "available_chain_ids": [],
        "source_ids": [],
    }


def _scan_seed(value, path: str = "$") -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise ContractError("invalid_reference_seed", f"{path}: key must be string")
            lowered = key.lower()
            if lowered in _FORBIDDEN_SEED_KEYS:
                raise ContractError(
                    "invalid_reference_seed",
                    f"{path}.{key}: thresholds/ratings/formal clauses are not allowed",
                )
            if lowered == "grading" and item != "NOT_GRADED":
                raise ContractError(
                    "invalid_reference_seed",
                    f"{path}.grading must be NOT_GRADED",
                )
            _scan_seed(item, f"{path}.{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            _scan_seed(item, f"{path}[{index}]")


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ContractError("invalid_reference_seed", message)


def _validate_seed(seed: object) -> dict:
    _require(isinstance(seed, dict), "$: expected JSON object")
    _scan_seed(seed)
    _require(isinstance(seed.get("schema_version"), str) and bool(seed["schema_version"]), "schema_version")
    _require(seed.get("seed_kind") == "reference_knowledge_seed", "seed_kind")

    policy = seed.get("usage_policy")
    _require(isinstance(policy, dict), "usage_policy")
    for flag, expected in (
        ("reference_only", True),
        ("non_engineering", True),
        ("contains_rating_thresholds", False),
        ("contains_formal_clauses", False),
    ):
        _require(policy.get(flag) is expected, f"usage_policy.{flag} must be {expected}")
    _require(
        isinstance(policy.get("review_status"), str) and bool(policy["review_status"]),
        "usage_policy.review_status",
    )

    chains = seed.get("chains")
    _require(isinstance(chains, list) and bool(chains), "chains must be non-empty array")
    by_id = {}
    for index, chain in enumerate(chains):
        label = f"chains[{index}]"
        _require(isinstance(chain, dict), f"{label}: expected object")
        chain_id = chain.get("chain_id")
        _require(
            isinstance(chain_id, str) and chain_id.startswith("FMEA-"),
            f"{label}.chain_id",
        )
        _require(chain_id not in by_id, f"duplicate chain_id {chain_id}")
        _require(chain.get("reference_only") is True, f"{label}.reference_only must be true")
        _require(chain.get("non_engineering") is True, f"{label}.non_engineering must be true")

        source_ids = chain.get("source_ids")
        _require(
            isinstance(source_ids, list)
            and bool(source_ids)
            and all(isinstance(item, str) and bool(item) for item in source_ids),
            f"{label}.source_ids",
        )
        for field in ("component", "mechanism", "defect", "cause", "intervention_reference"):
            _require(isinstance(chain.get(field), dict), f"{label}.{field}")
        intervention = chain["intervention_reference"]
        _require(
            intervention.get("not_auto_recommended") is True,
            f"{label}.intervention_reference.not_auto_recommended must be true",
        )
        indicators = chain.get("indicators")
        _require(isinstance(indicators, list) and bool(indicators), f"{label}.indicators")
        for i_index, indicator in enumerate(indicators):
            _require(isinstance(indicator, dict), f"{label}.indicators[{i_index}]")
            _require(
                isinstance(indicator.get("indicator_id"), str) and bool(indicator["indicator_id"]),
                f"{label}.indicators[{i_index}].indicator_id",
            )
        by_id[chain_id] = chain

    for required_id in _CURATED_IDS:
        _require(required_id in by_id, f"missing curated chain {required_id}")
    return by_id


def load_reference_seed(path=None, *, explicit: bool = False) -> dict:
    """Load and validate the curated reference seed (no remote calls)."""
    seed_path = DEFAULT_SEED_PATH if path is None else Path(path)
    if not seed_path.exists() or not seed_path.is_file():
        if explicit:
            raise ContractError("reference_seed_missing", str(seed_path))
        return _unavailable()
    try:
        raw = seed_path.read_bytes()
    except OSError as exc:
        raise ContractError("reference_seed_unreadable", str(exc)) from exc
    content_hash = hashlib.sha256(raw).hexdigest()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ContractError("invalid_reference_seed", "seed is not valid UTF-8") from exc
    try:
        seed = loads_strict(text)
    except ContractError as exc:
        raise ContractError("invalid_reference_seed", str(exc)) from exc
    by_id = _validate_seed(seed)
    curated = {chain_id: by_id[chain_id] for chain_id in _CURATED_IDS}
    policy = seed["usage_policy"]
    source_ids = sorted(
        {source_id for chain in curated.values() for source_id in chain["source_ids"]}
    )
    meta = {
        "status": "loaded",
        "schema_version": seed["schema_version"],
        "content_hash": content_hash,
        "chain_ids": sorted(curated),
        "seed_kind": seed["seed_kind"],
    }
    return {
        "status": "loaded",
        "meta": meta,
        "schema_version": seed["schema_version"],
        "content_hash": content_hash,
        "seed_kind": seed["seed_kind"],
        "usage_policy": {
            "reference_only": True,
            "non_engineering": True,
            "contains_rating_thresholds": False,
            "contains_formal_clauses": False,
            "review_status": policy["review_status"],
        },
        "chains": curated,
        "available_chain_ids": sorted(by_id),
        "source_ids": source_ids,
    }


def _indicator_recorded(mapping: dict | None, active: list[dict]) -> bool:
    if not mapping or not mapping.get("field"):
        return False
    field = mapping["field"]
    return bool(active) and all(obs.get(field) is not None for obs in active)


def integrate_references(reference: dict, analysis: dict) -> dict:
    """Build reference context, non-blocking evidence gaps, follow-ups & sources."""
    active = analysis["active"]
    groups = {category_group(obs["category"]) for obs in active}
    if not groups:
        groups = {category_group(obs["category"]) for obs in analysis["pending_review"]}
    needed_chain_ids = sorted(
        {CURATED_CHAINS[group] for group in groups if group in CURATED_CHAINS}
    )
    chains = reference.get("chains") or {}
    used_chain_ids = [chain_id for chain_id in needed_chain_ids if chain_id in chains]

    context = []
    gaps = []
    followups = []
    sources = []
    seed_summary = {
        "status": reference["status"],
        "schema_version": reference.get("schema_version"),
        "content_hash": reference.get("content_hash"),
        "seed_kind": reference.get("seed_kind"),
        "usage_policy": dict(reference["usage_policy"]),
        "chain_ids": list(reference.get("available_chain_ids", [])),
        "source_ids": list(reference.get("source_ids", [])),
        "used_chain_ids": used_chain_ids,
    }

    if reference["status"] != "loaded":
        gaps.append(
            {
                "code": "reference_seed_unavailable",
                "day": None,
                "observation_id": None,
                "message": "参考知识种子不可用；本次仅生成基础证据缺口简报，未使用任何参考链。",
                "blocking": False,
                "source_type": "reference_seed_unavailable",
                "reference_only": True,
                "non_engineering": True,
                "unverified_reference": True,
            }
        )
        return {
            "reference_seed": seed_summary,
            "reference_context": context,
            "missing_evidence": gaps,
            "followup_actions": followups,
            "sources": sources,
        }

    policy_review_status = reference["usage_policy"]["review_status"]
    for chain_id in used_chain_ids:
        chain = chains[chain_id]
        source_ids = list(chain["source_ids"])
        indicators_ctx = []
        for indicator in chain.get("indicators", []):
            indicator_id = indicator["indicator_id"]
            mapping = INDICATOR_EVIDENCE.get(indicator_id)
            recorded = _indicator_recorded(mapping, active)
            indicators_ctx.append(
                {
                    "indicator_id": indicator_id,
                    "name": indicator.get("name"),
                    "name_zh": indicator.get("name_zh"),
                    "type": indicator.get("type"),
                    "source_unit": indicator.get("source_unit"),
                    "evidence_status": (
                        "recorded_in_snapshot" if recorded else "not_recorded_reference_gap"
                    ),
                    "followup_hint": (
                        mapping["followup"] if mapping else "参考指标未在快照中找到对应证据记录。"
                    ),
                    "reference_only": True,
                    "non_engineering": True,
                }
            )
            if recorded:
                continue
            label = indicator.get("name_zh") or indicator.get("name") or indicator_id
            message = (
                mapping["message"]
                if mapping
                else "该参考指标在快照中没有对应证据记录。"
            )
            followup = (
                mapping["followup"]
                if mapping
                else "按参考指标补充现场检查或测量记录"
            )
            gaps.append(
                {
                    "code": "reference_evidence_gap",
                    "reference_gap_code": (
                        mapping["gap_code"]
                        if mapping
                        else indicator_id.lower().replace("-", "_")
                    ),
                    "day": None,
                    "observation_id": None,
                    "message": (
                        f"未验证参考链 {chain_id}（来源 {', '.join(source_ids)}）缺证提示："
                        f"{label}：{message} 仅作参考背景与复检提示，不代表确认成因、"
                        "评级、正式条文引用或自动修复建议。"
                    ),
                    "blocking": False,
                    "source_type": "reference_seed",
                    "reference_only": True,
                    "non_engineering": True,
                    "unverified_reference": True,
                    "chain_id": chain_id,
                    "source_ids": source_ids,
                    "indicator_id": indicator_id,
                }
            )
            action = (
                f"参考链 {chain_id}（来源 {', '.join(source_ids)}，仅未验证参考，"
                f"非正式条文/非评级/非确认成因）：{followup}。"
            )
            if action not in followups:
                followups.append(action)

        component = chain["component"]
        mechanism = chain["mechanism"]
        defect = chain["defect"]
        cause = chain["cause"]
        intervention = chain["intervention_reference"]
        context.append(
            {
                "chain_id": chain_id,
                "source_ids": source_ids,
                "source_documents": list(chain.get("source_documents") or []),
                "reference_only": True,
                "non_engineering": True,
                "verification_status": "unverified_reference_only_not_project_verified",
                "review_status": policy_review_status,
                "formal_citation": False,
                "rating_assigned": False,
                "confirmed_cause": False,
                "usage": "unverified_reference_context_for_evidence_gaps_and_followup_checks",
                "component": {
                    "component_id": component.get("component_id"),
                    "name": component.get("name"),
                    "name_zh": component.get("name_zh"),
                },
                "mechanism": {
                    "mechanism_id": mechanism.get("mechanism_id"),
                    "category": mechanism.get("category"),
                    "summary_zh": mechanism.get("summary_zh"),
                },
                "defect": {
                    "defect_id": defect.get("defect_id"),
                    "name": defect.get("name"),
                    "name_zh": defect.get("name_zh"),
                    "summary_zh": defect.get("summary_zh"),
                },
                "indicators": indicators_ctx,
                "unverified_reference_background": {
                    "cause_id": cause.get("cause_id"),
                    "category": cause.get("category"),
                    "summary_zh": cause.get("summary_zh"),
                    "contributing_factors": list(cause.get("contributing_factors") or []),
                    "confirmed_cause": False,
                    "status": "unverified_reference_background_not_confirmed_cause",
                },
                "intervention_reference": {
                    "intervention_id": intervention.get("intervention_id"),
                    "name": intervention.get("name"),
                    "name_zh": intervention.get("name_zh"),
                    "not_auto_recommended": True,
                    "auto_repair": False,
                    "cautions": list(intervention.get("cautions") or []),
                },
            }
        )
        sources.append(
            {
                "type": "reference_chain",
                "ref": chain_id,
                "chain_id": chain_id,
                "source_ids": source_ids,
                "source_documents": list(chain.get("source_documents") or []),
                "reference_only": True,
                "non_engineering": True,
                "formal_citation": False,
                "verification_status": "unverified_reference_only_not_project_verified",
                "seed_content_hash": reference["content_hash"],
                "description": (
                    "未验证参考 FMEA 链（仅参考背景、缺证提示与复检建议；"
                    "非正式条文、非评级、非确认成因、非自动修复）"
                ),
            }
        )

    return {
        "reference_seed": seed_summary,
        "reference_context": context,
        "missing_evidence": gaps,
        "followup_actions": followups,
        "sources": sources,
    }
