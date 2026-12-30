"""Versioned formal-clause registry and eligibility filtering.

This module is deliberately separate from the unverified FMEA reference seed
and from the pending metro regulatory candidate pack. It stores only clauses
that a human has approved and for which text storage/retrieval/quotation rights
are confirmed. The shipped registry contains zero clauses.

Public API:
    load_formal_clauses(path=None) -> dict
    eligible_clauses(registry, as_of_date, scope) -> list[dict]

Validation is strict and fails closed: unknown fields, duplicate clause ids,
missing provenance/locator/version/effective dates/scope, non-approved review,
unconfirmed rights, or missing/oversized/inconsistent short text all raise
``ContractError``. Eligibility is a pure filter over review status, rights,
effective date window and target-type scope; this module does not retrieve
documents, call a model, or alter reports/CLI output.
"""

from __future__ import annotations

import copy
import datetime as _dt
import hashlib
import re
from pathlib import Path

from .contracts import ContractError, loads_strict

DEFAULT_REGISTRY_PATH = Path(__file__).resolve().parent / "knowledge" / "formal_clauses.json"

SUPPORTED_SCHEMA_VERSION = "1.0.0"
REGISTRY_KIND = "formal_clause_registry"
MAX_EXCERPT_CHARS = 240

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_SOURCE_ID_RE = re.compile(r"^SRC-[A-Za-z0-9._-]+$")
_CLAUSE_ID_RE = re.compile(r"^CL-[A-Za-z0-9._-]+$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

_REVIEW_STATUSES = (
    "pending_human_approval",
    "approved",
    "rejected",
    "withdrawn",
)
_RIGHTS_STATUSES = ("confirmed", "pending", "not_assessed", "denied")
_CONTENT_MODES = ("short_original_excerpt", "reference_only")


def _invalid(message: str) -> ContractError:
    return ContractError("invalid_formal_clause_registry", message)


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise _invalid(message)


def _require_keys(obj: object, expected: tuple[str, ...], label: str) -> dict:
    _require(isinstance(obj, dict), f"{label}: expected object")
    keys = set(obj)
    allowed = set(expected)
    missing = [key for key in expected if key not in keys]
    _require(not missing, f"{label}: missing required field(s) {', '.join(missing)}")
    unknown = sorted(keys - allowed)
    _require(not unknown, f"{label}: unknown field(s) {', '.join(unknown)}")
    return obj


def _require_nonempty_str(value: object, label: str, *, max_chars: int | None = None) -> str:
    _require(isinstance(value, str) and bool(value.strip()), f"{label}: expected non-empty string")
    if max_chars is not None:
        _require(
            len(value) <= max_chars,
            f"{label}: exceeds {max_chars} character limit (short excerpts only)",
        )
    return value


def _require_bool(value: object, label: str) -> bool:
    _require(isinstance(value, bool), f"{label}: expected boolean")
    return value


def _require_date(value: object, label: str) -> str:
    _require(isinstance(value, str), f"{label}: expected YYYY-MM-DD date string")
    _require(_DATE_RE.match(value) is not None, f"{label}: expected YYYY-MM-DD date string")
    try:
        _dt.date.fromisoformat(value)
    except ValueError as exc:
        raise _invalid(f"{label}: invalid calendar date {value!r}") from exc
    return value


def _require_date_or_null(value: object, label: str) -> str | None:
    if value is None:
        return None
    return _require_date(value, label)


def _parse_date(value: object, label: str) -> _dt.date:
    text = _require_date(value, label)
    return _dt.date.fromisoformat(text)


def _validate_usage_policy(policy: object) -> None:
    _require_keys(
        policy,
        (
            "formal_clause_registry",
            "separate_from_fmea_reference_seed",
            "requires_human_approval",
            "requires_confirmed_rights",
            "contains_rating_thresholds",
            "stores_full_standard_text",
        ),
        "usage_policy",
    )
    expected = (
        ("formal_clause_registry", True),
        ("separate_from_fmea_reference_seed", True),
        ("requires_human_approval", True),
        ("requires_confirmed_rights", True),
        ("contains_rating_thresholds", False),
        ("stores_full_standard_text", False),
    )
    for key, value in expected:
        _require(
            policy[key] is value,
            f"usage_policy.{key}: must be {str(value).lower()}",
        )


def _validate_scope(scope: object, label: str) -> None:
    _require_keys(scope, ("target_types",), label)
    target_types = scope["target_types"]
    _require(
        isinstance(target_types, list) and bool(target_types),
        f"{label}.target_types: expected non-empty array",
    )
    seen = set()
    for index, target_type in enumerate(target_types):
        _require_nonempty_str(target_type, f"{label}.target_types[{index}]")
        _require(
            target_type not in seen,
            f"{label}.target_types: duplicate target type {target_type!r}",
        )
        seen.add(target_type)


def _validate_review(review: object, label: str) -> None:
    _require_keys(
        review,
        ("status", "approved_by_human", "reviewed_by", "reviewed_on"),
        label,
    )
    status = review["status"]
    _require(
        status in _REVIEW_STATUSES,
        f"{label}.status: must be one of {', '.join(_REVIEW_STATUSES)}",
    )
    approved_by_human = _require_bool(review["approved_by_human"], f"{label}.approved_by_human")
    reviewed_by = review["reviewed_by"]
    reviewed_on = review["reviewed_on"]
    if status == "approved":
        _require(approved_by_human is True, f"{label}.approved_by_human: must be true when approved")
        _require_nonempty_str(reviewed_by, f"{label}.reviewed_by")
        _require_date(reviewed_on, f"{label}.reviewed_on")
    else:
        _require(
            approved_by_human is False,
            f"{label}.approved_by_human: must be false unless status is approved",
        )
        if reviewed_by is not None:
            _require_nonempty_str(reviewed_by, f"{label}.reviewed_by")
        _require_date_or_null(reviewed_on, f"{label}.reviewed_on")


def _validate_rights(rights: object, label: str) -> None:
    _require_keys(
        rights,
        (
            "status",
            "storage_permitted",
            "retrieval_permitted",
            "quotation_permitted",
            "basis",
            "confirmed_on",
        ),
        label,
    )
    status = rights["status"]
    _require(
        status in _RIGHTS_STATUSES,
        f"{label}.status: must be one of {', '.join(_RIGHTS_STATUSES)}",
    )
    flags = {
        key: _require_bool(rights[key], f"{label}.{key}")
        for key in ("storage_permitted", "retrieval_permitted", "quotation_permitted")
    }
    basis = rights["basis"]
    confirmed_on = rights["confirmed_on"]
    if status == "confirmed":
        _require(
            all(flags.values()),
            f"{label}: storage/retrieval/quotation must all be permitted when confirmed",
        )
        _require_nonempty_str(basis, f"{label}.basis")
        _require_date(confirmed_on, f"{label}.confirmed_on")
    else:
        _require(
            not all(flags.values()),
            f"{label}: cannot mark all permissions true unless rights status is confirmed",
        )
        if basis is not None:
            _require_nonempty_str(basis, f"{label}.basis")
        _require(
            confirmed_on is None,
            f"{label}.confirmed_on: must be null unless status is confirmed",
        )


def _validate_text(text: object, label: str) -> None:
    _require_keys(
        text,
        (
            "content_mode",
            "language",
            "excerpt",
            "excerpt_sha256",
            "reference_note",
            "full_text_stored",
        ),
        label,
    )
    mode = text["content_mode"]
    _require(
        mode in _CONTENT_MODES,
        f"{label}.content_mode: must be one of {', '.join(_CONTENT_MODES)}",
    )
    _require_nonempty_str(text["language"], f"{label}.language")
    _require(
        text["full_text_stored"] is False,
        f"{label}.full_text_stored: must be false (full standard text is not stored)",
    )
    excerpt = text["excerpt"]
    excerpt_sha256 = text["excerpt_sha256"]
    reference_note = text["reference_note"]
    if mode == "short_original_excerpt":
        _require_nonempty_str(excerpt, f"{label}.excerpt", max_chars=MAX_EXCERPT_CHARS)
        _require(
            isinstance(excerpt_sha256, str) and _SHA256_RE.match(excerpt_sha256) is not None,
            f"{label}.excerpt_sha256: expected 64 lowercase hex characters",
        )
        actual = hashlib.sha256(excerpt.encode("utf-8")).hexdigest()
        _require(
            excerpt_sha256 == actual,
            f"{label}.excerpt_sha256: does not match excerpt text",
        )
        _require(
            reference_note is None,
            f"{label}.reference_note: must be null for short_original_excerpt",
        )
    else:
        _require(
            excerpt is None and excerpt_sha256 is None,
            f"{label}: excerpt and excerpt_sha256 must be null for reference_only",
        )
        _require_nonempty_str(reference_note, f"{label}.reference_note")


def _validate_clause(clause: object, index: int) -> str:
    label = f"clauses[{index}]"
    _require_keys(
        clause,
        (
            "clause_id",
            "source_id",
            "source_version",
            "locator",
            "effective_from",
            "effective_until",
            "scope",
            "review",
            "rights",
            "text",
        ),
        label,
    )
    clause_id = clause["clause_id"]
    _require(
        isinstance(clause_id, str) and _CLAUSE_ID_RE.match(clause_id) is not None,
        f"{label}.clause_id: expected CL-... identifier",
    )
    source_id = clause["source_id"]
    _require(
        isinstance(source_id, str) and _SOURCE_ID_RE.match(source_id) is not None,
        f"{label}.source_id: expected SRC-... identifier",
    )
    _require_nonempty_str(clause["source_version"], f"{label}.source_version")
    _require_nonempty_str(clause["locator"], f"{label}.locator")
    effective_from = _parse_date(clause["effective_from"], f"{label}.effective_from")
    effective_until_text = _require_date_or_null(
        clause["effective_until"], f"{label}.effective_until"
    )
    if effective_until_text is not None:
        effective_until = _dt.date.fromisoformat(effective_until_text)
        _require(
            effective_until >= effective_from,
            f"{label}.effective_until: must not be earlier than effective_from",
        )
    _validate_scope(clause["scope"], f"{label}.scope")
    _validate_review(clause["review"], f"{label}.review")
    _validate_rights(clause["rights"], f"{label}.rights")
    _validate_text(clause["text"], f"{label}.text")
    return clause_id


def _validate_registry(registry: object) -> dict:
    _require_keys(
        registry,
        ("schema_version", "registry_kind", "last_updated", "usage_policy", "clauses"),
        "$",
    )
    _require(
        registry["schema_version"] == SUPPORTED_SCHEMA_VERSION,
        f"schema_version: expected {SUPPORTED_SCHEMA_VERSION!r}",
    )
    _require(
        registry["registry_kind"] == REGISTRY_KIND,
        f"registry_kind: expected {REGISTRY_KIND!r}",
    )
    _require_date(registry["last_updated"], "last_updated")
    _validate_usage_policy(registry["usage_policy"])
    clauses = registry["clauses"]
    _require(isinstance(clauses, list), "clauses: expected array")
    seen_ids = set()
    for index, clause in enumerate(clauses):
        clause_id = _validate_clause(clause, index)
        _require(clause_id not in seen_ids, f"duplicate clause_id {clause_id!r}")
        seen_ids.add(clause_id)
    return registry


def load_formal_clauses(path=None) -> dict:
    """Load and strictly validate the versioned formal-clause registry.

    ``path`` defaults to ``assessment/knowledge/formal_clauses.json``. Missing,
    unreadable, malformed or invalid registries raise ``ContractError``.
    """
    registry_path = DEFAULT_REGISTRY_PATH if path is None else Path(path)
    if not registry_path.exists() or not registry_path.is_file():
        raise ContractError("formal_clause_registry_missing", str(registry_path))
    try:
        raw = registry_path.read_bytes()
    except OSError as exc:
        raise ContractError("formal_clause_registry_unreadable", str(exc)) from exc
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ContractError(
            "invalid_formal_clause_registry", "registry is not valid UTF-8"
        ) from exc
    try:
        registry = loads_strict(text)
    except ContractError as exc:
        raise ContractError("invalid_formal_clause_registry", str(exc)) from exc
    return _validate_registry(registry)


def _normalise_requested_scope(scope: object) -> str:
    if isinstance(scope, str):
        return _require_nonempty_str(scope, "scope")
    if isinstance(scope, dict):
        _require_keys(scope, ("target_type",), "scope")
        return _require_nonempty_str(scope["target_type"], "scope.target_type")
    raise ContractError("invalid_scope", "scope: expected target type string or {target_type}")


def eligible_clauses(registry: dict, as_of_date: str, scope) -> list[dict]:
    """Return clauses eligible for retrieval on ``as_of_date`` for ``scope``.

    Pure filter over the validated registry: keeps only human-approved clauses
    with confirmed storage/retrieval/quotation rights, an effective date window
    covering ``as_of_date`` (inclusive), and a matching target type. Returns a
    deterministically sorted, deep-copied list without mutating ``registry``.
    """
    validated = _validate_registry(registry)
    assessment_date = _parse_date(as_of_date, "as_of_date")
    target_type = _normalise_requested_scope(scope)

    eligible = []
    for clause in validated["clauses"]:
        if clause["review"]["status"] != "approved":
            continue
        if clause["review"]["approved_by_human"] is not True:
            continue
        rights = clause["rights"]
        if rights["status"] != "confirmed":
            continue
        if not (
            rights["storage_permitted"]
            and rights["retrieval_permitted"]
            and rights["quotation_permitted"]
        ):
            continue
        if target_type not in clause["scope"]["target_types"]:
            continue
        effective_from = _dt.date.fromisoformat(clause["effective_from"])
        if assessment_date < effective_from:
            continue
        if clause["effective_until"] is not None:
            effective_until = _dt.date.fromisoformat(clause["effective_until"])
            if assessment_date > effective_until:
                continue
        eligible.append(clause)

    eligible.sort(key=lambda item: item["clause_id"])
    return [copy.deepcopy(clause) for clause in eligible]
