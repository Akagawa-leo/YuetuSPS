"""Versioned structured reference-knowledge corpus + offline lexical baseline.

The corpus in ``assessment/knowledge/reference_corpus.json`` contains two
layers, both explicitly reference-only:

1. FMEA chain atoms derived only from the two curated chains in
   ``assessment/knowledge/reference_seed.json`` (structural crack and leakage).
   Every atom paraphrases one chain field (component / mechanism / defect /
   indicator / cause / intervention) with an exact chain + field locator.
2. A small research-reference layer of careful paraphrase summaries grounded in
   three verified CC BY 4.0 open-access articles (Chen 2022, Zhang 2019,
   Wang 2020), each with DOI, licence verification, access date and section
   locators. No verbatim passages, numeric grading/threshold tables, numeric
   predictions, diagnoses or repair advice are ingested; non-commercial /
   no-derivatives sources are excluded.

Hard boundaries enforced by strict validation (fail closed):
  * every atom is ``reference_only: true`` and ``formal_clause: false``;
  * no threshold/rating/score/grade/clause/recommendation keys anywhere;
  * only the two curated FMEA chains and attributed/verified source ids are
    accepted (research sources must be CC-BY-4.0 metadata entries);
  * provenance/hash/version/locator/source linkage are complete and consistent;
  * the formal-clause registry and metro regulatory candidates are not used.

Retrieval is a deterministic offline lexical baseline only (Latin substring +
Chinese character-bigram terms, field-weighted scoring). It is not LightRAG,
not a vector index, not a graph query engine, and is not wired into reports.

Public API:
    load_reference_corpus(path=None) -> dict
    build_reference_corpus(reference=None) -> dict
    corpus_content_hash(corpus) -> str
    search_reference_corpus(corpus, query, *, limit=None) -> dict
    main(argv=None) -> int            # ``python -m assessment.reference_kb``
"""

from __future__ import annotations

import argparse
import copy
import datetime as _dt
import hashlib
import json
import re
import sys
import unicodedata
from pathlib import Path

from .contracts import ContractError, loads_strict
from .reference_query import expand_reference_query
from .references import DEFAULT_SEED_PATH, load_reference_seed

DEFAULT_CORPUS_PATH = (
    Path(__file__).resolve().parent / "knowledge" / "reference_corpus.json"
)

SUPPORTED_SCHEMA_VERSION = "1.0.0"
CORPUS_KIND = "reference_knowledge_corpus"
LAST_UPDATED = "2026-12-28"
CORPUS_VERSION = "1.0.0"

BUILDER_VERSION = "1.0.0"
BUILDER_NAME = "assessment/reference_kb.py"
BUILD_MODE = "deterministic_from_curated_fmea_chains"
SEED_FILE_LABEL = "assessment/knowledge/reference_seed.json"

RETRIEVAL_MODE = "offline_lexical_baseline"

# The corpus is restricted to the two curated FMEA chains from the seed.
CHAIN_CATEGORY = {
    "FMEA-CRACK-CONC-STRUCT-01": "crack",
    "FMEA-LEAK-CONC-CRACK-01": "water",
}
CHAIN_ATOM_PREFIX = {
    "FMEA-CRACK-CONC-STRUCT-01": "CRACK",
    "FMEA-LEAK-CONC-CRACK-01": "LEAK",
}

# Research-reference layer: verified CC BY 4.0 open-access sources only.
ALLOWED_RESEARCH_LICENSES = {
    "CC-BY-4.0": "https://creativecommons.org/licenses/by/4.0/",
}
RESEARCH_TOPICS = ("mechanism", "indicator", "cause")
RESEARCH_CONTENT_MODE = "paraphrase_summary"
RESEARCH_ACCESS_DATE = "2026-12-28"
RESEARCH_RIGHTS_STATUS = "open_access_cc_by_4_0_attributed"
RESEARCH_USAGE_SCOPE = "reference_only_mechanism_context"

RESEARCH_REFERENCES = (
    {
        "source_id": "SRC-RESEARCH-CHEN-2022-FRONTIERS",
        "title": "Numerical simulation and analysis of crack disease in tunnel lining structure",
        "authors": [
            "Song Chen",
            "Zhao Yang",
            "Shuo Liu",
            "Liufang Li",
            "Yibo Zheng",
            "Ying Yuan",
        ],
        "year": 2022,
        "journal": "Frontiers in Materials",
        "doi": "10.3389/fmats.2022.1007855",
        "url": "https://doi.org/10.3389/fmats.2022.1007855",
        "license": {
            "id": "CC-BY-4.0",
            "url": "https://creativecommons.org/licenses/by/4.0/",
            "verification": (
                "Publisher article page states Creative Commons Attribution License "
                "(CC BY) with CC BY 4.0 link; Crossref licence URL also CC BY 4.0 "
                "(checked 2026-12-28)."
            ),
        },
        "access_date": RESEARCH_ACCESS_DATE,
        "verified_locator": (
            "Abstract; section 'Analysis of the distribution of cracks in the "
            "lining' on frontiersin.org"
        ),
        "rights_status": RESEARCH_RIGHTS_STATUS,
        "usage_scope": RESEARCH_USAGE_SCOPE,
        "verbatim_excerpts_stored": False,
        "numeric_thresholds_ingested": False,
        "rights_notes": (
            "Paraphrased summary atoms only; the paper's numeric crack grading/"
            "threshold table and all numeric simulation cases are excluded."
        ),
    },
    {
        "source_id": "SRC-RESEARCH-ZHANG-2019-CEJ",
        "title": "Analysis and Study on Crack Characteristics of Highway Tunnel Lining",
        "authors": ["Nian Zhang", "Xuejian Zhu", "Yifan Ren"],
        "year": 2019,
        "journal": "Civil Engineering Journal",
        "doi": "10.28991/cej-2019-03091316",
        "url": "https://doi.org/10.28991/cej-2019-03091316",
        "license": {
            "id": "CC-BY-4.0",
            "url": "https://creativecommons.org/licenses/by/4.0/",
            "verification": (
                "Article license tab on civilejournal.org states Creative Commons "
                "Attribution 4.0 International License; Crossref licence URL also "
                "CC BY 4.0 (checked 2026-12-28). Journal site footer carries "
                "generic theme text mentioning other licences, so the "
                "article-level licence was used."
            ),
        },
        "access_date": RESEARCH_ACCESS_DATE,
        "verified_locator": (
            "Abstract and article license tab on civilejournal.org"
        ),
        "rights_status": RESEARCH_RIGHTS_STATUS,
        "usage_scope": RESEARCH_USAGE_SCOPE,
        "verbatim_excerpts_stored": False,
        "numeric_thresholds_ingested": False,
        "rights_notes": (
            "Highway-tunnel field-study reference only; descriptive orientation/"
            "statistics wording taken from the verified abstract. No unverified "
            "causal passage, numeric statistics or thresholds are stored."
        ),
    },
    {
        "source_id": "SRC-RESEARCH-WANG-2020-APPLSCI",
        "title": (
            "Multiscale Analytical Method and Its Parametric Study for Lining "
            "Joint Leakage of Shield Tunnel"
        ),
        "authors": [
            "Yajian Wang",
            "Yuyou Yang",
            "Fei Su",
            "Linbing Wang",
        ],
        "year": 2020,
        "journal": "Applied Sciences",
        "doi": "10.3390/app10238528",
        "url": "https://doi.org/10.3390/app10238528",
        "license": {
            "id": "CC-BY-4.0",
            "url": "https://creativecommons.org/licenses/by/4.0/",
            "verification": (
                "Publisher article page states Creative Commons Attribution "
                "(CC BY) license with CC BY 4.0 link; Crossref licence URL also "
                "CC BY 4.0 (checked 2026-12-28)."
            ),
        },
        "access_date": RESEARCH_ACCESS_DATE,
        "verified_locator": (
            "Abstract; section '1. Introduction'; section 'Conclusions' on mdpi.com"
        ),
        "rights_status": RESEARCH_RIGHTS_STATUS,
        "usage_scope": RESEARCH_USAGE_SCOPE,
        "verbatim_excerpts_stored": False,
        "numeric_thresholds_ingested": False,
        "rights_notes": (
            "Shield-tunnel segment joint leakage mechanism reference only; "
            "paraphrased summaries without numeric predictions, thresholds, "
            "diagnoses or repair advice."
        ),
    },
)

# topic -> exact seed chain field name.
TOPIC_FIELDS = {
    "component": "component",
    "mechanism": "mechanism",
    "defect": "defect",
    "indicator": "indicators",
    "cause": "cause",
    "intervention": "intervention_reference",
}
FIELD_ID_PREFIX = {
    "component": "COMP-",
    "mechanism": "MECH-",
    "defect": "DEF-",
    "indicators": "IND-",
    "cause": "CAUSE-",
    "intervention_reference": "INT-",
}

_TOP_KEYS = (
    "schema_version",
    "corpus_kind",
    "corpus_version",
    "last_updated",
    "usage_policy",
    "source_attribution",
    "research_references",
    "build_provenance",
    "atoms",
    "research_atoms",
)
_USAGE_POLICY_KEYS = (
    "reference_only",
    "non_engineering",
    "formal_clause_corpus",
    "separate_from_formal_clauses",
    "contains_formal_clauses",
    "contains_rating_thresholds",
    "contains_auto_recommendations",
    "research_reference_layer",
    "retrieval_mode",
    "review_status",
)
_ATTRIBUTION_KEYS = (
    "source_id",
    "upstream_repository",
    "upstream_commit",
    "upstream_path",
    "upstream_git_blob_sha",
    "upstream_license",
    "underlying_reference",
    "adaptation_note",
)
_LICENSE_KEYS = ("id", "copyright", "note")
_PROVENANCE_KEYS = (
    "seed_file",
    "seed_schema_version",
    "seed_content_hash",
    "chain_ids",
    "source_ids",
    "research_source_ids",
    "builder",
    "builder_version",
    "build_mode",
)
_RESEARCH_REFERENCE_KEYS = (
    "source_id",
    "title",
    "authors",
    "year",
    "journal",
    "doi",
    "url",
    "license",
    "access_date",
    "verified_locator",
    "rights_status",
    "usage_scope",
    "verbatim_excerpts_stored",
    "numeric_thresholds_ingested",
    "rights_notes",
)
_RESEARCH_LICENSE_KEYS = ("id", "url", "verification")
_ATOM_KEYS = (
    "atom_id",
    "chain_id",
    "category",
    "topic",
    "title",
    "content",
    "keywords",
    "source_ids",
    "locator",
    "reference_only",
    "formal_clause",
)
_RESEARCH_ATOM_KEYS = (
    "atom_id",
    "category",
    "topic",
    "title",
    "content",
    "keywords",
    "source_ids",
    "locator",
    "content_mode",
    "reference_only",
    "formal_clause",
)
_LOCATOR_KEYS = ("chain_id", "field", "item_id")
_RESEARCH_LOCATOR_KEYS = ("source_id", "section", "detail")

# Keys that must never appear anywhere in the corpus (any depth).
_FORBIDDEN_KEYS = {
    "threshold",
    "thresholds",
    "rating",
    "ratings",
    "score",
    "scores",
    "severity",
    "severity_level",
    "severity_levels",
    "grade",
    "grades",
    "grading",
    "clause",
    "clauses",
    "formal_clauses",
    "recommendation",
    "recommendations",
    "auto_recommendation",
    "auto_recommendations",
    "auto_recommend",
    "auto_recommended",
}

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_SOURCE_ID_RE = re.compile(r"^SRC-[A-Za-z0-9._-]+$")
_RESEARCH_SOURCE_ID_RE = re.compile(r"^SRC-RESEARCH-[A-Z0-9]+(?:-[A-Z0-9]+)+$")
_ATOM_ID_RE = re.compile(r"^KB-[A-Z0-9]+(?:-[A-Z0-9]+)+$")
_RESEARCH_ATOM_ID_RE = re.compile(r"^KB-RES-[A-Z0-9]+(?:-[A-Z0-9]+)+$")
_DOI_RE = re.compile(r"^10\.\d{4,9}/\S+$")
_CORPUS_VERSION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_FIELD_ID_RE = re.compile(r"^[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_GIT_SHA_RE = re.compile(r"^[0-9a-f]{40}$")

_WORD_RE = re.compile(r"[a-z0-9]+")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]+")

# Field-weighted lexical scoring: title 4, keywords 3, content 2, metadata 1.
_TITLE_WEIGHT = 4
_KEYWORDS_WEIGHT = 3
_CONTENT_WEIGHT = 2
_META_WEIGHT = 1


# ---------------------------------------------------------------------------
# Strict validation helpers
# ---------------------------------------------------------------------------


def _invalid(message: str) -> ContractError:
    return ContractError("invalid_reference_corpus", message)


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


def _require_nonempty_str(value: object, label: str) -> str:
    _require(isinstance(value, str) and bool(value.strip()), f"{label}: expected non-empty string")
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


def _scan_forbidden(value, path: str = "$") -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise _invalid(f"{path}: key must be string")
            if key.lower() in _FORBIDDEN_KEYS:
                raise _invalid(
                    f"{path}.{key}: thresholds/ratings/grades/clauses/"
                    "recommendations are not allowed in the reference corpus"
                )
            _scan_forbidden(item, f"{path}.{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            _scan_forbidden(item, f"{path}[{index}]")


def _validate_usage_policy(policy: object) -> None:
    _require_keys(policy, _USAGE_POLICY_KEYS, "usage_policy")
    expected = (
        ("reference_only", True),
        ("non_engineering", True),
        ("formal_clause_corpus", False),
        ("separate_from_formal_clauses", True),
        ("contains_formal_clauses", False),
        ("contains_rating_thresholds", False),
        ("contains_auto_recommendations", False),
        ("research_reference_layer", True),
    )
    for key, value in expected:
        _require(
            policy[key] is value,
            f"usage_policy.{key}: must be {str(value).lower()}",
        )
    _require(
        policy["retrieval_mode"] == RETRIEVAL_MODE,
        f"usage_policy.retrieval_mode: must be {RETRIEVAL_MODE!r}",
    )
    _require_nonempty_str(policy["review_status"], "usage_policy.review_status")


def _validate_attribution(entries: object) -> set[str]:
    _require(
        isinstance(entries, list) and bool(entries),
        "source_attribution: expected non-empty array",
    )
    source_ids: set[str] = set()
    for index, entry in enumerate(entries):
        label = f"source_attribution[{index}]"
        _require_keys(entry, _ATTRIBUTION_KEYS, label)
        source_id = entry["source_id"]
        _require(
            isinstance(source_id, str) and _SOURCE_ID_RE.match(source_id) is not None,
            f"{label}.source_id: expected SRC-... identifier",
        )
        _require(source_id not in source_ids, f"duplicate attribution source_id {source_id!r}")
        source_ids.add(source_id)
        _require_nonempty_str(entry["upstream_repository"], f"{label}.upstream_repository")
        _require_nonempty_str(entry["upstream_path"], f"{label}.upstream_path")
        for key in ("upstream_commit", "upstream_git_blob_sha"):
            value = entry[key]
            _require(
                isinstance(value, str) and _GIT_SHA_RE.match(value) is not None,
                f"{label}.{key}: expected 40 lowercase hex characters",
            )
        license_entry = entry["upstream_license"]
        _require_keys(license_entry, _LICENSE_KEYS, f"{label}.upstream_license")
        for key in _LICENSE_KEYS:
            _require_nonempty_str(
                license_entry[key], f"{label}.upstream_license.{key}"
            )
        _require_nonempty_str(entry["underlying_reference"], f"{label}.underlying_reference")
        _require_nonempty_str(entry["adaptation_note"], f"{label}.adaptation_note")
    return source_ids


def _validate_provenance(provenance: object) -> dict:
    _require_keys(provenance, _PROVENANCE_KEYS, "build_provenance")
    _require_nonempty_str(provenance["seed_file"], "build_provenance.seed_file")
    _require_nonempty_str(
        provenance["seed_schema_version"], "build_provenance.seed_schema_version"
    )
    seed_hash = provenance["seed_content_hash"]
    _require(
        isinstance(seed_hash, str) and _SHA256_RE.match(seed_hash) is not None,
        "build_provenance.seed_content_hash: expected 64 lowercase hex characters",
    )
    chain_ids = provenance["chain_ids"]
    _require(
        isinstance(chain_ids, list) and bool(chain_ids),
        "build_provenance.chain_ids: expected non-empty array",
    )
    for index, chain_id in enumerate(chain_ids):
        _require(
            isinstance(chain_id, str) and chain_id in CHAIN_CATEGORY,
            f"build_provenance.chain_ids[{index}]: unknown/curated chain id",
        )
    _require(
        chain_ids == sorted(set(chain_ids)),
        "build_provenance.chain_ids: must be sorted unique",
    )
    source_ids = provenance["source_ids"]
    _require(
        isinstance(source_ids, list) and bool(source_ids),
        "build_provenance.source_ids: expected non-empty array",
    )
    for index, source_id in enumerate(source_ids):
        _require(
            isinstance(source_id, str) and _SOURCE_ID_RE.match(source_id) is not None,
            f"build_provenance.source_ids[{index}]: expected SRC-... identifier",
        )
    _require(
        source_ids == sorted(set(source_ids)),
        "build_provenance.source_ids: must be sorted unique",
    )
    for key in ("builder", "builder_version", "build_mode"):
        _require_nonempty_str(provenance[key], f"build_provenance.{key}")
    research_source_ids = provenance["research_source_ids"]
    _require(
        isinstance(research_source_ids, list) and bool(research_source_ids),
        "build_provenance.research_source_ids: expected non-empty array",
    )
    for index, source_id in enumerate(research_source_ids):
        _require(
            isinstance(source_id, str)
            and _RESEARCH_SOURCE_ID_RE.match(source_id) is not None,
            f"build_provenance.research_source_ids[{index}]: expected SRC-RESEARCH-... identifier",
        )
    _require(
        research_source_ids == sorted(set(research_source_ids)),
        "build_provenance.research_source_ids: must be sorted unique",
    )
    return provenance


def _validate_atom(
    atom: object,
    index: int,
    attribution_ids: set[str],
) -> tuple[str, tuple[str, str, str]]:
    label = f"atoms[{index}]"
    _require_keys(atom, _ATOM_KEYS, label)
    atom_id = atom["atom_id"]
    _require(
        isinstance(atom_id, str) and _ATOM_ID_RE.match(atom_id) is not None,
        f"{label}.atom_id: expected KB-... identifier",
    )
    chain_id = atom["chain_id"]
    _require(
        isinstance(chain_id, str) and chain_id in CHAIN_CATEGORY,
        f"{label}.chain_id: only curated FMEA chains are allowed",
    )
    _require(
        atom["category"] == CHAIN_CATEGORY[chain_id],
        f"{label}.category: must match curated chain category {CHAIN_CATEGORY[chain_id]!r}",
    )
    topic = atom["topic"]
    _require(
        isinstance(topic, str) and topic in TOPIC_FIELDS,
        f"{label}.topic: must be one of {', '.join(TOPIC_FIELDS)}",
    )
    _require_nonempty_str(atom["title"], f"{label}.title")
    _require_nonempty_str(atom["content"], f"{label}.content")

    keywords = atom["keywords"]
    _require(
        isinstance(keywords, list) and bool(keywords),
        f"{label}.keywords: expected non-empty array",
    )
    seen_keywords = set()
    for k_index, keyword in enumerate(keywords):
        _require_nonempty_str(keyword, f"{label}.keywords[{k_index}]")
        _require(
            keyword not in seen_keywords,
            f"{label}.keywords: duplicate keyword {keyword!r}",
        )
        seen_keywords.add(keyword)

    source_ids = atom["source_ids"]
    _require(
        isinstance(source_ids, list) and bool(source_ids),
        f"{label}.source_ids: expected non-empty array",
    )
    _require(
        all(isinstance(item, str) and _SOURCE_ID_RE.match(item) is not None for item in source_ids),
        f"{label}.source_ids: expected SRC-... identifiers",
    )
    _require(
        len(source_ids) == len(set(source_ids)),
        f"{label}.source_ids: duplicate source id",
    )
    for source_id in source_ids:
        _require(
            source_id in attribution_ids,
            f"{label}.source_ids: missing source attribution for {source_id!r}",
        )

    locator = atom["locator"]
    _require_keys(locator, _LOCATOR_KEYS, f"{label}.locator")
    _require(
        locator["chain_id"] == chain_id,
        f"{label}.locator.chain_id: must match atom chain_id",
    )
    expected_field = TOPIC_FIELDS[topic]
    _require(
        locator["field"] == expected_field,
        f"{label}.locator.field: must be {expected_field!r} for topic {topic!r}",
    )
    item_id = locator["item_id"]
    _require(
        isinstance(item_id, str) and _FIELD_ID_RE.match(item_id) is not None,
        f"{label}.locator.item_id: expected uppercase entity identifier",
    )
    prefix = FIELD_ID_PREFIX[expected_field]
    _require(
        item_id.startswith(prefix) and len(item_id) > len(prefix),
        f"{label}.locator.item_id: must start with {prefix!r} for field {expected_field!r}",
    )

    _require(
        atom["reference_only"] is True,
        f"{label}.reference_only: must be true",
    )
    _require(
        atom["formal_clause"] is False,
        f"{label}.formal_clause: must be false (reference knowledge only)",
    )
    return atom_id, (chain_id, expected_field, item_id)


def _validate_research_references(
    entries: object, fmea_attribution_ids: set[str]
) -> set[str]:
    _require(
        isinstance(entries, list) and bool(entries),
        "research_references: expected non-empty array",
    )
    source_ids: set[str] = set()
    for index, entry in enumerate(entries):
        label = f"research_references[{index}]"
        _require_keys(entry, _RESEARCH_REFERENCE_KEYS, label)
        source_id = entry["source_id"]
        _require(
            isinstance(source_id, str)
            and _RESEARCH_SOURCE_ID_RE.match(source_id) is not None,
            f"{label}.source_id: expected SRC-RESEARCH-... identifier",
        )
        _require(
            source_id not in source_ids,
            f"duplicate research reference source_id {source_id!r}",
        )
        _require(
            source_id not in fmea_attribution_ids,
            f"{label}.source_id: research source id collides with FMEA attribution",
        )
        source_ids.add(source_id)
        _require_nonempty_str(entry["title"], f"{label}.title")
        _require_nonempty_str(entry["journal"], f"{label}.journal")
        authors = entry["authors"]
        _require(
            isinstance(authors, list) and bool(authors),
            f"{label}.authors: expected non-empty array",
        )
        seen_authors: set[str] = set()
        for a_index, author in enumerate(authors):
            _require_nonempty_str(author, f"{label}.authors[{a_index}]")
            _require(
                author not in seen_authors,
                f"{label}.authors: duplicate author {author!r}",
            )
            seen_authors.add(author)
        year = entry["year"]
        _require(
            isinstance(year, int) and not isinstance(year, bool) and 1900 <= year <= 2100,
            f"{label}.year: expected integer year",
        )
        doi = entry["doi"]
        _require(
            isinstance(doi, str) and _DOI_RE.match(doi) is not None,
            f"{label}.doi: expected DOI string",
        )
        _require(
            entry["url"] == f"https://doi.org/{doi}",
            f"{label}.url: must be https://doi.org/<doi>",
        )
        license_entry = entry["license"]
        _require_keys(license_entry, _RESEARCH_LICENSE_KEYS, f"{label}.license")
        license_id = license_entry["id"]
        _require(
            license_id in ALLOWED_RESEARCH_LICENSES,
            f"{label}.license.id: only verified CC BY 4.0 sources are allowed",
        )
        _require(
            license_entry["url"] == ALLOWED_RESEARCH_LICENSES[license_id],
            f"{label}.license.url: must match licence id",
        )
        _require_nonempty_str(license_entry["verification"], f"{label}.license.verification")
        _require_date(entry["access_date"], f"{label}.access_date")
        _require_nonempty_str(entry["verified_locator"], f"{label}.verified_locator")
        _require(
            entry["rights_status"] == RESEARCH_RIGHTS_STATUS,
            f"{label}.rights_status: must be {RESEARCH_RIGHTS_STATUS!r}",
        )
        _require(
            entry["usage_scope"] == RESEARCH_USAGE_SCOPE,
            f"{label}.usage_scope: must be {RESEARCH_USAGE_SCOPE!r}",
        )
        _require(
            entry["verbatim_excerpts_stored"] is False,
            f"{label}.verbatim_excerpts_stored: must be false",
        )
        _require(
            entry["numeric_thresholds_ingested"] is False,
            f"{label}.numeric_thresholds_ingested: must be false",
        )
        _require_nonempty_str(entry["rights_notes"], f"{label}.rights_notes")
    return source_ids


def _validate_research_atom(atom: object, index: int, reference_ids: set[str]) -> str:
    label = f"research_atoms[{index}]"
    _require_keys(atom, _RESEARCH_ATOM_KEYS, label)
    atom_id = atom["atom_id"]
    _require(
        isinstance(atom_id, str) and _RESEARCH_ATOM_ID_RE.match(atom_id) is not None,
        f"{label}.atom_id: expected KB-RES-... identifier",
    )
    _require(
        atom["category"] in set(CHAIN_CATEGORY.values()),
        f"{label}.category: must be one of {', '.join(sorted(set(CHAIN_CATEGORY.values())))}",
    )
    topic = atom["topic"]
    _require(
        isinstance(topic, str) and topic in RESEARCH_TOPICS,
        f"{label}.topic: must be one of {', '.join(RESEARCH_TOPICS)}",
    )
    _require_nonempty_str(atom["title"], f"{label}.title")
    _require_nonempty_str(atom["content"], f"{label}.content")
    keywords = atom["keywords"]
    _require(
        isinstance(keywords, list) and bool(keywords),
        f"{label}.keywords: expected non-empty array",
    )
    seen_keywords: set[str] = set()
    for k_index, keyword in enumerate(keywords):
        _require_nonempty_str(keyword, f"{label}.keywords[{k_index}]")
        _require(
            keyword not in seen_keywords,
            f"{label}.keywords: duplicate keyword {keyword!r}",
        )
        seen_keywords.add(keyword)
    source_ids = atom["source_ids"]
    _require(
        isinstance(source_ids, list) and bool(source_ids),
        f"{label}.source_ids: expected non-empty array",
    )
    _require(
        all(
            isinstance(item, str) and _RESEARCH_SOURCE_ID_RE.match(item) is not None
            for item in source_ids
        ),
        f"{label}.source_ids: expected SRC-RESEARCH-... identifiers",
    )
    _require(
        len(source_ids) == len(set(source_ids)),
        f"{label}.source_ids: duplicate source id",
    )
    for source_id in source_ids:
        _require(
            source_id in reference_ids,
            f"{label}.source_ids: missing research reference metadata for {source_id!r}",
        )
    locator = atom["locator"]
    _require_keys(locator, _RESEARCH_LOCATOR_KEYS, f"{label}.locator")
    _require(
        locator["source_id"] in source_ids,
        f"{label}.locator.source_id: must be one of the atom source_ids",
    )
    _require_nonempty_str(locator["section"], f"{label}.locator.section")
    _require_nonempty_str(locator["detail"], f"{label}.locator.detail")
    _require(
        atom["content_mode"] == RESEARCH_CONTENT_MODE,
        f"{label}.content_mode: must be {RESEARCH_CONTENT_MODE!r}",
    )
    _require(
        atom["reference_only"] is True,
        f"{label}.reference_only: must be true",
    )
    _require(
        atom["formal_clause"] is False,
        f"{label}.formal_clause: must be false (reference knowledge only)",
    )
    return atom_id


def _validate_corpus(corpus: object) -> dict:
    _require(isinstance(corpus, dict), "$: expected JSON object")
    _scan_forbidden(corpus)
    _require_keys(corpus, _TOP_KEYS, "$")
    _require(
        corpus["schema_version"] == SUPPORTED_SCHEMA_VERSION,
        f"schema_version: expected {SUPPORTED_SCHEMA_VERSION!r}",
    )
    _require(
        corpus["corpus_kind"] == CORPUS_KIND,
        f"corpus_kind: expected {CORPUS_KIND!r}",
    )
    corpus_version = corpus["corpus_version"]
    _require(
        isinstance(corpus_version, str) and _CORPUS_VERSION_RE.match(corpus_version) is not None,
        "corpus_version: expected non-empty version token",
    )
    _require_date(corpus["last_updated"], "last_updated")
    _validate_usage_policy(corpus["usage_policy"])
    attribution_ids = _validate_attribution(corpus["source_attribution"])
    research_reference_ids = _validate_research_references(
        corpus["research_references"], attribution_ids
    )
    provenance = _validate_provenance(corpus["build_provenance"])

    atoms = corpus["atoms"]
    _require(isinstance(atoms, list) and bool(atoms), "atoms: expected non-empty array")
    seen_atom_ids: set[str] = set()
    seen_locators: set[tuple[str, str, str]] = set()
    atom_chain_ids: set[str] = set()
    atom_source_ids: set[str] = set()
    for index, atom in enumerate(atoms):
        atom_id, locator_key = _validate_atom(atom, index, attribution_ids)
        _require(atom_id not in seen_atom_ids, f"duplicate atom_id {atom_id!r}")
        seen_atom_ids.add(atom_id)
        _require(locator_key not in seen_locators, f"duplicate atom locator {locator_key!r}")
        seen_locators.add(locator_key)
        atom_chain_ids.add(atom["chain_id"])
        atom_source_ids.update(atom["source_ids"])

    research_atoms = corpus["research_atoms"]
    _require(
        isinstance(research_atoms, list) and bool(research_atoms),
        "research_atoms: expected non-empty array",
    )
    research_atom_source_ids: set[str] = set()
    for index, atom in enumerate(research_atoms):
        atom_id = _validate_research_atom(atom, index, research_reference_ids)
        _require(
            atom_id not in seen_atom_ids,
            f"duplicate atom_id {atom_id!r} across atom layers",
        )
        seen_atom_ids.add(atom_id)
        research_atom_source_ids.update(atom["source_ids"])

    _require(
        atom_chain_ids == set(CHAIN_CATEGORY),
        "atoms: corpus must cover exactly the two curated FMEA chains",
    )
    _require(
        provenance["chain_ids"] == sorted(atom_chain_ids),
        "build_provenance.chain_ids: does not match atom chain ids",
    )
    _require(
        provenance["source_ids"] == sorted(atom_source_ids),
        "build_provenance.source_ids: does not match atom source ids",
    )
    _require(
        set(provenance["source_ids"]) <= attribution_ids,
        "build_provenance.source_ids: missing source attribution",
    )
    _require(
        provenance["research_source_ids"] == sorted(research_atom_source_ids),
        "build_provenance.research_source_ids: does not match research atom source ids",
    )
    _require(
        research_atom_source_ids <= research_reference_ids,
        "build_provenance.research_source_ids: missing research reference metadata",
    )
    return corpus


# ---------------------------------------------------------------------------
# Deterministic corpus builder (from the curated seed only)
# ---------------------------------------------------------------------------


def _dedupe(values: list[str]) -> list[str]:
    seen = set()
    result = []
    for value in values:
        if value and value not in seen:
            seen.add(value)
            result.append(value)
    return result


def _join(parts: list[str]) -> str:
    return "；".join(parts)


def _chain_atoms(chain_id: str, chain: dict) -> list[dict]:
    category = CHAIN_CATEGORY[chain_id]
    prefix = CHAIN_ATOM_PREFIX[chain_id]
    source_ids = list(chain["source_ids"])
    component = chain["component"]
    mechanism = chain["mechanism"]
    defect = chain["defect"]
    cause = chain["cause"]
    intervention = chain["intervention_reference"]
    base_keywords = [defect["name"], defect["name_zh"]]

    def make_atom(atom_id, topic, title, content, keywords, item_id):
        return {
            "atom_id": atom_id,
            "chain_id": chain_id,
            "category": category,
            "topic": topic,
            "title": title,
            "content": content,
            "keywords": _dedupe(list(base_keywords) + keywords),
            "source_ids": source_ids,
            "locator": {
                "chain_id": chain_id,
                "field": TOPIC_FIELDS[topic],
                "item_id": item_id,
            },
            "reference_only": True,
            "formal_clause": False,
        }

    atoms = [
        make_atom(
            f"KB-{prefix}-COMP-01",
            "component",
            component["name_zh"],
            f"{component['name_zh']}（{component['name']}）；部件编号：{component['component_id']}。",
            [component["name"], component["name_zh"], component["component_id"]],
            component["component_id"],
        ),
        make_atom(
            f"KB-{prefix}-MECH-01",
            "mechanism",
            f"{component['name_zh']}（机理）",
            (
                f"{mechanism['summary_zh']}"
                f"（机理类别：{mechanism['category']}；机理编号：{mechanism['mechanism_id']}）"
            ),
            [mechanism["category"], mechanism["mechanism_id"]],
            mechanism["mechanism_id"],
        ),
        make_atom(
            f"KB-{prefix}-DEF-01",
            "defect",
            defect["name_zh"],
            (
                f"{defect['name_zh']}（{defect['name']}）：{defect['summary_zh']}"
                f"（病害编号：{defect['defect_id']}）"
            ),
            [defect["name"], defect["name_zh"], defect["defect_id"]],
            defect["defect_id"],
        ),
    ]

    for indicator in chain["indicators"]:
        parts = [
            f"{indicator['name_zh']}（{indicator['name']}）",
            f"指标类型：{indicator['type']}",
            f"来源单位：{indicator['source_unit']}",
            f"测量方式：{indicator['measurement_method']}",
        ]
        keywords = [
            indicator["name"],
            indicator["name_zh"],
            indicator["indicator_id"],
            indicator["type"],
        ]
        codes = indicator.get("source_codes") or []
        if codes:
            code_texts = []
            for code in codes:
                code_texts.append(
                    f"{code['code']}={code['term']}（{code['description']}）"
                )
                keywords.extend([code["term"], code["code"]])
            parts.append("来源描述编码：" + _join(code_texts))
        parts.append(f"指标编号：{indicator['indicator_id']}")
        atoms.append(
            make_atom(
                f"KB-{prefix}-{indicator['indicator_id']}",
                "indicator",
                f"{indicator['name_zh']}（指标）",
                _join(parts),
                keywords,
                indicator["indicator_id"],
            )
        )

    atoms.append(
        make_atom(
            f"KB-{prefix}-CAUSE-01",
            "cause",
            f"{component['name_zh']}（成因）",
            (
                f"{cause['summary_zh']}"
                f"（成因类别：{cause['category']}；相关因素："
                f"{_join(list(cause['contributing_factors']))}；"
                f"成因编号：{cause['cause_id']}）"
            ),
            [cause["category"], cause["cause_id"]] + list(cause["contributing_factors"]),
            cause["cause_id"],
        )
    )
    atoms.append(
        make_atom(
            f"KB-{prefix}-INT-01",
            "intervention",
            intervention["name_zh"],
            (
                f"{intervention['name_zh']}（{intervention['name']}）；"
                f"注意事项：{_join(list(intervention['cautions']))}；"
                f"干预编号：{intervention['intervention_id']}。"
            ),
            [intervention["name"], intervention["name_zh"], intervention["intervention_id"]],
            intervention["intervention_id"],
        )
    )
    return atoms


def _seed_attribution(seed_hash: str) -> dict:
    """Read upstream attribution/licence metadata from the validated seed file."""
    seed_path = Path(DEFAULT_SEED_PATH)
    try:
        raw = seed_path.read_bytes()
    except OSError as exc:
        raise _invalid(f"build_reference_corpus: seed unreadable ({exc})") from exc
    if hashlib.sha256(raw).hexdigest() != seed_hash:
        raise _invalid("build_reference_corpus: seed content hash mismatch")
    try:
        seed = loads_strict(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, ContractError) as exc:
        raise _invalid(f"build_reference_corpus: seed unparseable ({exc})") from exc
    attribution = seed.get("source_attribution") if isinstance(seed, dict) else None
    if not isinstance(attribution, dict):
        raise _invalid("build_reference_corpus: missing source attribution in seed")
    return attribution


def _research_atoms() -> list[dict]:
    """Deterministic paraphrase-summary atoms from verified CC BY 4.0 sources."""

    def make_atom(atom_id, category, topic, title, content, keywords, source_id, section, detail):
        return {
            "atom_id": atom_id,
            "category": category,
            "topic": topic,
            "title": title,
            "content": content,
            "keywords": _dedupe(list(keywords)),
            "source_ids": [source_id],
            "locator": {
                "source_id": source_id,
                "section": section,
                "detail": detail,
            },
            "content_mode": RESEARCH_CONTENT_MODE,
            "reference_only": True,
            "formal_clause": False,
        }

    chen = "SRC-RESEARCH-CHEN-2022-FRONTIERS"
    zhang = "SRC-RESEARCH-ZHANG-2019-CEJ"
    wang = "SRC-RESEARCH-WANG-2020-APPLSCI"
    return [
        make_atom(
            "KB-RES-CHEN-2022-CRACK-LOCATIONS",
            "crack",
            "indicator",
            "衬砌裂缝主要分布部位（拱顶、拱肩、边墙）",
            (
                "数值模拟与裂缝分布分析指出，隧道衬砌裂缝主要集中分布在拱顶（vault）、"
                "拱肩（shoulder）与边墙（sidewall）区域；该文针对这三个部位设置不同裂缝"
                "宽度与深度的有限元工况开展分析。仅作裂缝部位检查背景参考，不作评级或"
                "正式依据。"
            ),
            [
                "vault",
                "shoulder",
                "sidewall",
                "crack distribution",
                "crack disease",
                "拱顶",
                "拱肩",
                "边墙",
                "裂缝分布",
                "衬砌裂缝",
            ],
            chen,
            "Analysis of the distribution of cracks in the lining",
            "Crack distribution concentrated in vault, shoulder and sidewall areas (also stated in Abstract).",
        ),
        make_atom(
            "KB-RES-CHEN-2022-STRESS-CONCENTRATION",
            "crack",
            "mechanism",
            "裂缝宽度与深度对裂缝尖端应力集中的影响（数值模拟）",
            (
                "有限元数值模拟结果表明：裂缝尖端附近的应力集中随裂缝宽度增大而减弱，"
                "随裂缝深度增大而增强；裂缝出现后衬砌其他主要部位应力增大，对衬砌承载"
                "能力与稳定性不利。仅作机理背景参考，不包含数值分级阈值。"
            ),
            [
                "stress concentration",
                "crack tip",
                "crack width",
                "crack depth",
                "numerical simulation",
                "应力集中",
                "裂缝尖端",
                "裂缝宽度",
                "裂缝深度",
                "有限元",
            ],
            chen,
            "Abstract",
            "Findings on stress concentration around crack tip vs crack width/depth.",
        ),
        make_atom(
            "KB-RES-CHEN-2022-DEFORMATION-EFFECT",
            "crack",
            "mechanism",
            "裂缝对衬砌变形与内力分布的影响（数值模拟）",
            (
                "数值模拟结果显示：随裂缝宽度与深度增大，拱顶沉降与仰拱隆起变形增大，"
                "而衬砌开裂对侧向变形影响较小；与拱顶和拱肩裂缝相比，边墙裂缝对裂缝"
                "周边衬砌内力分布的影响更明显。仅作机理背景参考。"
            ),
            [
                "vault settlement",
                "invert heave",
                "lateral deformation",
                "internal force",
                "sidewall crack",
                "拱顶沉降",
                "仰拱隆起",
                "侧向变形",
                "内力分布",
                "边墙裂缝",
            ],
            chen,
            "Abstract",
            "Deformation and internal force distribution effects by crack location/width/depth.",
        ),
        make_atom(
            "KB-RES-ZHANG-2019-CRACK-ORIENTATION",
            "crack",
            "indicator",
            "公路隧道衬砌裂缝走向分类与数量/长度统计（描述性参考）",
            (
                "基于多条公路隧道现场检测数据，衬砌裂缝按走向分为环向（annular/"
                "circumferential）、纵向（longitudinal）与斜向（inclined）裂缝；统计"
                "显示环向裂缝的数量与长度明显高于其他两类，纵向裂缝的开裂程度大于"
                "环向与斜向裂缝。该结论来自公路隧道检测数据，仅作描述性参考，不等同"
                "于地铁隧道依据。"
            ),
            [
                "annular cracks",
                "circumferential cracks",
                "longitudinal cracks",
                "inclined cracks",
                "crack orientation",
                "highway tunnel",
                "环向裂缝",
                "纵向裂缝",
                "斜向裂缝",
                "公路隧道",
                "裂缝统计",
            ],
            zhang,
            "Abstract",
            "Crack orientation classification and descriptive number/length comparison.",
        ),
        make_atom(
            "KB-RES-ZHANG-2019-CRACK-SAFETY-INFLUENCE",
            "crack",
            "mechanism",
            "不同走向裂缝对结构安全影响程度的描述（公路隧道）",
            (
                "该文基于公路隧道检测数据给出描述性判断：纵向裂缝对隧道结构安全的"
                "影响相对最大，斜向裂缝次之，环向裂缝相对较小。仅为公路隧道描述性"
                "参考，不用于地铁隧道评级、预测或诊断。"
            ),
            [
                "longitudinal cracks",
                "inclined cracks",
                "annular cracks",
                "structural safety",
                "highway tunnel",
                "纵向裂缝",
                "斜向裂缝",
                "环向裂缝",
                "结构安全",
                "影响程度",
            ],
            zhang,
            "Abstract",
            "Descriptive influence comparison by crack orientation (longitudinal > inclined > annular).",
        ),
        make_atom(
            "KB-RES-WANG-2020-JOINT-LEAKAGE-LOCATION",
            "water",
            "mechanism",
            "盾构隧道管片接缝渗漏多发部位与潜在影响",
            (
                "盾构隧道衬砌由纵向与环向接缝组成，接缝渗漏主要起始于管片接缝位置且"
                "环向接缝占比明显更高；渗漏发展后水流可能冲刷隧道周围土体，引起隧道"
                "变形并进一步加剧渗漏。仅作机理背景参考。"
            ),
            [
                "shield tunnel",
                "segment joint",
                "circumferential joint",
                "joint leakage",
                "seepage",
                "管片接缝",
                "环向接缝",
                "接缝渗漏",
                "渗漏",
                "盾构隧道",
            ],
            wang,
            "1. Introduction",
            "Joint leakage origin and higher share at circumferential joints.",
        ),
        make_atom(
            "KB-RES-WANG-2020-INFLUENCING-FACTORS",
            "water",
            "cause",
            "盾构接缝渗漏模型考虑的影响因素（参数分析）",
            (
                "基于 Persson 接触力学与渗流理论的盾构接缝渗漏解析模型纳入接缝间隙"
                "（joint gap）、接缝错台（joint offset）、接触面/密封材料粗糙度"
                "（roughness）、服役时间（service time）与地下水压力（groundwater "
                "pressure）等因素；在模型假设下的参数分析认为接触面粗糙度影响最大，"
                "其次为服役时间、地下水压力与接缝间隙，接缝错台影响较小。仅作因素"
                "背景参考，不输出数值预测。"
            ),
            [
                "Persson model",
                "contact mechanics",
                "joint gap",
                "joint offset",
                "roughness",
                "service time",
                "groundwater pressure",
                "接缝间隙",
                "错台",
                "粗糙度",
                "服役时间",
                "地下水压力",
                "影响因素",
            ],
            wang,
            "Conclusions",
            "Influencing factors and their relative influence ordering under model assumptions (also Abstract).",
        ),
        make_atom(
            "KB-RES-WANG-2020-MODEL-LIMITATIONS",
            "water",
            "mechanism",
            "盾构接缝渗漏解析模型的适用边界说明",
            (
                "该文指出其接缝渗漏模型基于多尺度接触力学与渗流理论假设；由于模型"
                "假设与实际工程存在差异，模型用于帮助理解盾构接缝渗漏过程与各因素"
                "影响规律，而不是用于精确预测渗漏状态。仅作机理背景参考，不作诊断、"
                "阈值或维修依据。"
            ),
            [
                "model limitations",
                "Persson model",
                "multiscale contact mechanics",
                "percolation theory",
                "模型局限",
                "多尺度接触力学",
                "渗流理论",
                "解析模型",
                "盾构接缝渗漏",
            ],
            wang,
            "Conclusions",
            "Applicability caveat: understand processes/factor laws rather than accurate prediction.",
        ),
    ]


def build_reference_corpus(reference: dict | None = None) -> dict:
    """Deterministically build the corpus from the curated FMEA seed only.

    ``reference`` defaults to ``load_reference_seed(explicit=True)``. The seed's
    own content hash is recorded in ``build_provenance`` so any seed change
    requires an explicit corpus rebuild.
    """
    if reference is None:
        reference = load_reference_seed(explicit=True)
    if not isinstance(reference, dict) or reference.get("status") != "loaded":
        raise _invalid("build_reference_corpus: reference seed must be loaded")
    seed_hash = reference.get("content_hash")
    if not isinstance(seed_hash, str) or _SHA256_RE.match(seed_hash) is None:
        raise _invalid("build_reference_corpus: missing seed content hash")
    chains = reference.get("chains")
    if not isinstance(chains, dict):
        raise _invalid("build_reference_corpus: missing curated chains")
    for chain_id in CHAIN_CATEGORY:
        if chain_id not in chains:
            raise _invalid(f"build_reference_corpus: missing curated chain {chain_id}")

    atoms: list[dict] = []
    for chain_id in CHAIN_CATEGORY:
        atoms.extend(_chain_atoms(chain_id, chains[chain_id]))

    used_source_ids = sorted({sid for atom in atoms for sid in atom["source_ids"]})
    research_atoms = _research_atoms()
    research_source_ids = sorted(
        {sid for atom in research_atoms for sid in atom["source_ids"]}
    )
    attribution = _seed_attribution(seed_hash)
    corpus = {
        "schema_version": SUPPORTED_SCHEMA_VERSION,
        "corpus_kind": CORPUS_KIND,
        "corpus_version": CORPUS_VERSION,
        "last_updated": LAST_UPDATED,
        "usage_policy": {
            "reference_only": True,
            "non_engineering": True,
            "formal_clause_corpus": False,
            "separate_from_formal_clauses": True,
            "contains_formal_clauses": False,
            "contains_rating_thresholds": False,
            "contains_auto_recommendations": False,
            "research_reference_layer": True,
            "retrieval_mode": RETRIEVAL_MODE,
            "review_status": reference["usage_policy"]["review_status"],
        },
        "source_attribution": [copy.deepcopy(attribution)],
        "research_references": copy.deepcopy(list(RESEARCH_REFERENCES)),
        "build_provenance": {
            "seed_file": SEED_FILE_LABEL,
            "seed_schema_version": reference["schema_version"],
            "seed_content_hash": seed_hash,
            "chain_ids": sorted(CHAIN_CATEGORY),
            "source_ids": used_source_ids,
            "research_source_ids": research_source_ids,
            "builder": BUILDER_NAME,
            "builder_version": BUILDER_VERSION,
            "build_mode": BUILD_MODE,
        },
        "atoms": atoms,
        "research_atoms": research_atoms,
    }
    return _validate_corpus(corpus)


# ---------------------------------------------------------------------------
# Loader + content hash
# ---------------------------------------------------------------------------


def load_reference_corpus(path=None) -> dict:
    """Load and strictly validate the versioned reference corpus.

    ``path`` defaults to ``assessment/knowledge/reference_corpus.json``.
    Missing, unreadable, malformed, or structurally/provenance-invalid corpora
    raise ``ContractError`` (fail closed).
    """
    corpus_path = DEFAULT_CORPUS_PATH if path is None else Path(path)
    if not corpus_path.exists() or not corpus_path.is_file():
        raise ContractError("reference_corpus_missing", str(corpus_path))
    try:
        raw = corpus_path.read_bytes()
    except OSError as exc:
        raise ContractError("reference_corpus_unreadable", str(exc)) from exc
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ContractError(
            "invalid_reference_corpus", "corpus is not valid UTF-8"
        ) from exc
    try:
        corpus = loads_strict(text)
    except ContractError as exc:
        raise ContractError("invalid_reference_corpus", str(exc)) from exc
    return _validate_corpus(corpus)


def corpus_content_hash(corpus: dict) -> str:
    """Return the canonical sha256 over a validated corpus."""
    validated = _validate_corpus(corpus)
    canonical = json.dumps(
        validated,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Deterministic offline lexical baseline search
# ---------------------------------------------------------------------------


def _normalize_text(text: str) -> str:
    return unicodedata.normalize("NFKC", text).casefold()


def _query_terms(query: object) -> tuple[str, list[str]]:
    if not isinstance(query, str):
        raise ContractError("invalid_query", "query: expected string")
    text = query.strip()
    if not text:
        raise ContractError("invalid_query", "query: expected non-empty string")
    normalized = expand_reference_query(_normalize_text(text))
    terms: set[str] = set()
    for token in _WORD_RE.findall(normalized):
        if len(token) >= 2:
            terms.add(token)
    for run in _CJK_RE.findall(normalized):
        if len(run) == 1:
            terms.add(run)
        else:
            for index in range(len(run) - 1):
                terms.add(run[index : index + 2])
    if not terms:
        raise ContractError(
            "invalid_query",
            "query: no searchable terms (use at least one CJK character or Latin token of length >= 2)",
        )
    return text, sorted(terms)


def _atom_fields(atom: dict, origin: str) -> tuple[str, str, str, str]:
    locator = atom["locator"]
    title = _normalize_text(atom["title"])
    keywords = _normalize_text(" ".join(atom["keywords"]))
    content = _normalize_text(atom["content"])
    if origin == "fmea_chain":
        meta_parts = [
            atom["atom_id"],
            atom["chain_id"],
            atom["category"],
            atom["topic"],
            locator["chain_id"],
            locator["field"],
            locator["item_id"],
            *atom["source_ids"],
        ]
    else:
        meta_parts = [
            atom["atom_id"],
            atom["category"],
            atom["topic"],
            locator["source_id"],
            locator["section"],
            locator["detail"],
            *atom["source_ids"],
        ]
    meta = _normalize_text(" ".join(meta_parts))
    return title, keywords, content, meta


def search_reference_corpus(corpus: dict, query: str, *, limit: int | None = None) -> dict:
    """Deterministic offline lexical search over the validated corpus.

    Latin/digit tokens are matched as normalized substrings; CJK runs are
    matched via sliding character bigrams (single characters match directly).
    Each term contributes the highest field weight among title (4), keywords
    (3), content (2) and metadata (1); hits are sorted by score descending then
    ``atom_id`` ascending. Unknown queries return an empty ``hits`` list.
    """
    validated = _validate_corpus(corpus)
    query_text, terms = _query_terms(query)
    if limit is not None:
        if isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0:
            raise ContractError("invalid_limit", "limit: expected positive integer")
    content_hash = corpus_content_hash(validated)

    weighted: list[tuple[int, str, dict]] = []
    for origin, layer in (
        ("fmea_chain", validated["atoms"]),
        ("research_reference", validated["research_atoms"]),
    ):
        for atom in layer:
            title, keywords, content, meta = _atom_fields(atom, origin)
            matched: list[str] = []
            score = 0
            for term in terms:
                weight = 0
                if term in title:
                    weight = _TITLE_WEIGHT
                elif term in keywords:
                    weight = _KEYWORDS_WEIGHT
                elif term in content:
                    weight = _CONTENT_WEIGHT
                elif term in meta:
                    weight = _META_WEIGHT
                if weight:
                    matched.append(term)
                    score += weight
            if not matched:
                continue
            hit = {
                "atom_id": atom["atom_id"],
                "origin": origin,
                "chain_id": atom.get("chain_id"),
                "category": atom["category"],
                "topic": atom["topic"],
                "title": atom["title"],
                "content": atom["content"],
                "content_mode": atom.get("content_mode", RESEARCH_CONTENT_MODE),
                "source_ids": list(atom["source_ids"]),
                "locator": copy.deepcopy(atom["locator"]),
                "reference_only": True,
                "formal_clause": False,
                "score": score,
                "matched_terms": matched,
            }
            weighted.append((score, atom["atom_id"], hit))

    weighted.sort(key=lambda item: (-item[0], item[1]))
    if limit is not None:
        weighted = weighted[:limit]
    hits = [item[2] for item in weighted]
    return {
        "status": "ok" if hits else "no_match",
        "query": query_text,
        "terms": terms,
        "corpus_version": validated["corpus_version"],
        "schema_version": validated["schema_version"],
        "content_hash": content_hash,
        "match_count": len(hits),
        "hits": hits,
    }


# ---------------------------------------------------------------------------
# Optional CLI
# ---------------------------------------------------------------------------


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m assessment.reference_kb",
        description=(
            "Offline lexical search over the reference-only FMEA knowledge corpus "
            "(stdlib only, deterministic, not a formal-clause index)."
        ),
    )
    parser.add_argument(
        "--query",
        action="append",
        default=[],
        help="lexical query string (repeatable)",
    )
    parser.add_argument(
        "--corpus",
        help="optional reference corpus JSON path (default assessment/knowledge/reference_corpus.json)",
    )
    parser.add_argument(
        "--limit",
        type=int,
        help="optional maximum number of hits per query",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="validate the corpus and print metadata (can be combined with --query)",
    )
    return parser


def main(argv=None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    try:
        if not args.check and not args.query:
            raise ContractError(
                "missing_query", "--query is required unless --check is given"
            )
        corpus = load_reference_corpus(args.corpus)
        content_hash = corpus_content_hash(corpus)
        payload = {
            "status": "ok",
            "corpus_version": corpus["corpus_version"],
            "schema_version": corpus["schema_version"],
            "content_hash": content_hash,
            "atom_count": len(corpus["atoms"]),
            "research_atom_count": len(corpus["research_atoms"]),
            "chain_ids": sorted({atom["chain_id"] for atom in corpus["atoms"]}),
            "research_source_ids": sorted(
                {sid for atom in corpus["research_atoms"] for sid in atom["source_ids"]}
            ),
            "reference_only": True,
            "formal_clause_corpus": False,
        }
        if args.query:
            payload["results"] = [
                search_reference_corpus(corpus, query, limit=args.limit)
                for query in args.query
            ]
        print(json.dumps(payload, ensure_ascii=False))
        return 0
    except ContractError as exc:
        print(
            json.dumps({"error": exc.code, "message": exc.message}, ensure_ascii=False),
            file=sys.stderr,
        )
        return 2
    except OSError as exc:
        print(
            json.dumps({"error": "io_error", "message": str(exc)}, ensure_ascii=False),
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
