"""Deterministic, offline retrieval over the approved formal-clause registry.

The approved registry (``assessment/knowledge/formal_clauses.json``) is the
only source that may enter a formal citation context.  The unverified FMEA
reference seed, the curated research corpus and the pending metro regulatory
candidate pack are never read here and are never promoted to formal clauses.

Retrieval requires an explicit evaluation reference date and an explicit
target-type scope.  Simulation/snapshot dates are never used implicitly.  The
returned context is deterministic (eligible clauses are sorted by
``clause_id``) and bounded in both clause count and excerpt length.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import re
from pathlib import Path

from .contracts import ContractError, canonical_json
from .formal_clauses import DEFAULT_REGISTRY_PATH, eligible_clauses, load_formal_clauses
from .history import category_group

FORMAL_CONTEXT_VERSION = "formal-clause-context-v1"
MAX_CONTEXT_CLAUSES = 3
MAX_TOTAL_EXCERPT_CHARS = 720  # 3 * formal_clauses.MAX_EXCERPT_CHARS (240)

RELEVANT_DEFECT_GROUPS = ("crack", "water")
_DATE_RE = re.compile(r"\A\d{4}-\d{2}-\d{2}\Z")
_SCOPE_RE = re.compile(r"\A[a-z][a-z0-9_.-]{1,63}\Z")

STATUSES = (
    "not_configured",
    "invalid_request",
    "not_applicable",
    "registry_unavailable",
    "none_eligible",
    "available",
)

_DISCLOSURE = {
    "not_configured": (
        "未提供显式评估基准日期与适用范围，未检索正式条款；"
        "不使用仿真日期或档案日期推断评估基准日。"
    ),
    "invalid_request": (
        "正式条款检索参数无效或不完整（需同时提供合法的评估基准日期与目标适用范围），"
        "未检索正式条款。"
    ),
    "not_applicable": "当前档案没有裂缝或渗漏病害组，不适用本次正式条款检索。",
    "registry_unavailable": (
        "正式条款清单不可用或未通过严格校验，未检索到任何正式条款；"
        "未使用参考知识、FMEA 参考链或待审候选替代。"
    ),
    "none_eligible": (
        "正式条款清单中没有同时满足人工批准、权利确认、评估基准日期与适用范围的有效条款；"
        "未使用参考知识、FMEA 参考链或待审候选作为正式依据。"
    ),
    "available": (
        "以下仅为经人工批准且存储/检索/引用权利已确认的正式条款短摘录或定位引用；"
        "不构成安全评级、阈值或自动处置结论。"
    ),
}


def _parse_date(value: object, label: str) -> str:
    if not isinstance(value, str) or not _DATE_RE.fullmatch(value):
        raise ContractError("invalid_formal_clause_argument", f"{label}: expected YYYY-MM-DD")
    try:
        _dt.date.fromisoformat(value)
    except ValueError as exc:
        raise ContractError(
            "invalid_formal_clause_argument", f"{label}: invalid calendar date {value!r}"
        ) from exc
    return value


def _parse_scope(value: object) -> str:
    if not isinstance(value, str) or not _SCOPE_RE.fullmatch(value):
        raise ContractError(
            "invalid_formal_clause_argument",
            "scope: expected a lowercase target-type token such as urban_rail_transit_tunnel",
        )
    return value


def validate_formal_arguments(as_of_date: object, scope: object) -> tuple[str, str]:
    """Validate explicit retrieval arguments; raise ContractError when invalid."""
    return (
        _parse_date(as_of_date, "evaluation_reference_date"),
        _parse_scope(scope),
    )


def relevant_defect_groups(category_groups) -> list[str]:
    """Keep only the safe crack/water groups actually relevant to this report."""
    groups = set()
    for value in category_groups or []:
        if value is None:
            continue
        group = category_group(value)
        if group in RELEVANT_DEFECT_GROUPS:
            groups.add(group)
    return sorted(groups)


def _base_context(**overrides) -> dict:
    context = {
        "status": "not_configured",
        "context_version": FORMAL_CONTEXT_VERSION,
        "formal_citation_only": True,
        "reference_sources_promoted": False,
        "evaluation_reference_date": None,
        "scope": None,
        "defect_groups": [],
        "registry_last_updated": None,
        "registry_content_hash": None,
        "registry_error_code": None,
        "registry_total_clauses": None,
        "registry_eligible_clauses": 0,
        "returned_clauses": 0,
        "truncated": False,
        "clauses": [],
        "disclosure": _DISCLOSURE["not_configured"],
    }
    context.update(overrides)
    return context


def _clause_entry(clause: dict) -> dict:
    text = clause["text"]
    return {
        "clause_id": clause["clause_id"],
        "source_id": clause["source_id"],
        "source_version": clause["source_version"],
        "locator": clause["locator"],
        "effective_from": clause["effective_from"],
        "effective_until": clause["effective_until"],
        "target_types": list(clause["scope"]["target_types"]),
        "approved_by_human": True,
        "rights_status": "confirmed",
        "storage_permitted": True,
        "retrieval_permitted": True,
        "quotation_permitted": True,
        "formal_citation": True,
        "reference_only": False,
        "language": text["language"],
        "content_mode": text["content_mode"],
        "excerpt": text["excerpt"],
        "excerpt_sha256": text["excerpt_sha256"],
        "reference_note": text["reference_note"],
    }


def build_formal_clause_context(
    *,
    registry_path=None,
    as_of_date=None,
    scope=None,
    category_groups=None,
) -> dict:
    """Build the bounded formal-clause context for one report.

    All retrieval arguments are explicit.  Missing configuration, a missing
    registry, an invalid registry, an inapplicable defect group or zero
    eligible clauses each produce a clearly disclosed empty context; no
    reference/candidate source is ever substituted.
    """
    groups = relevant_defect_groups(category_groups)
    if as_of_date is None and scope is None:
        return _base_context(defect_groups=groups)
    if as_of_date is None or scope is None:
        return _base_context(
            status="invalid_request",
            defect_groups=groups,
            disclosure=_DISCLOSURE["invalid_request"],
        )
    try:
        reference_date, target_scope = validate_formal_arguments(as_of_date, scope)
    except ContractError:
        return _base_context(
            status="invalid_request",
            defect_groups=groups,
            disclosure=_DISCLOSURE["invalid_request"],
        )
    if not groups:
        return _base_context(
            status="not_applicable",
            evaluation_reference_date=reference_date,
            scope=target_scope,
            disclosure=_DISCLOSURE["not_applicable"],
        )

    path = DEFAULT_REGISTRY_PATH if registry_path is None else Path(registry_path)
    try:
        registry = load_formal_clauses(path)
    except ContractError as exc:
        return _base_context(
            status="registry_unavailable",
            evaluation_reference_date=reference_date,
            scope=target_scope,
            defect_groups=groups,
            registry_error_code=exc.code,
            disclosure=_DISCLOSURE["registry_unavailable"],
        )
    try:
        registry_hash = hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return _base_context(
            status="registry_unavailable",
            evaluation_reference_date=reference_date,
            scope=target_scope,
            defect_groups=groups,
            registry_error_code="formal_clause_registry_unreadable",
            disclosure=_DISCLOSURE["registry_unavailable"],
        )
    try:
        eligible = eligible_clauses(registry, reference_date, target_scope)
    except ContractError:
        return _base_context(
            status="invalid_request",
            evaluation_reference_date=reference_date,
            scope=target_scope,
            defect_groups=groups,
            registry_last_updated=registry.get("last_updated"),
            registry_content_hash=registry_hash,
            registry_error_code="invalid_formal_clause_retrieval",
            disclosure=_DISCLOSURE["invalid_request"],
        )

    total_clauses = len(registry.get("clauses") or [])
    if not eligible:
        return _base_context(
            status="none_eligible",
            evaluation_reference_date=reference_date,
            scope=target_scope,
            defect_groups=groups,
            registry_last_updated=registry.get("last_updated"),
            registry_content_hash=registry_hash,
            registry_total_clauses=total_clauses,
            disclosure=_DISCLOSURE["none_eligible"],
        )

    clauses = []
    excerpt_chars = 0
    for clause in eligible:
        if len(clauses) >= MAX_CONTEXT_CLAUSES:
            break
        excerpt = clause["text"]["excerpt"]
        if excerpt is not None and excerpt_chars + len(excerpt) > MAX_TOTAL_EXCERPT_CHARS:
            break
        if excerpt is not None:
            excerpt_chars += len(excerpt)
        clauses.append(_clause_entry(clause))

    return _base_context(
        status="available",
        evaluation_reference_date=reference_date,
        scope=target_scope,
        defect_groups=groups,
        registry_last_updated=registry.get("last_updated"),
        registry_content_hash=registry_hash,
        registry_total_clauses=total_clauses,
        registry_eligible_clauses=len(eligible),
        returned_clauses=len(clauses),
        truncated=len(clauses) < len(eligible),
        clauses=clauses,
        disclosure=_DISCLOSURE["available"],
    )


def formal_context_key(context: dict) -> str:
    """Deterministic version key so cached reports include formal context config."""
    status = context.get("status")
    if status == "not_configured":
        return f"{FORMAL_CONTEXT_VERSION}:not_configured"
    payload = {
        "status": status,
        "as_of": context.get("evaluation_reference_date"),
        "scope": context.get("scope"),
        "groups": context.get("defect_groups"),
        "registry_hash": context.get("registry_content_hash"),
        "error_code": context.get("registry_error_code"),
        "clause_ids": [clause["clause_id"] for clause in context.get("clauses") or []],
    }
    digest = hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()[:16]
    return f"{FORMAL_CONTEXT_VERSION}:{status}:{digest}"
