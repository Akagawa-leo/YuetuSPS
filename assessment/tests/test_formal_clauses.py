"""Tests for the versioned formal-clause registry and eligibility filter.

All non-empty clause fixtures in this file are SYNTHETIC TEST-ONLY objects built
in memory or temporary directories. They are not real standards, not empirical
content, and are never written into ``assessment/knowledge/``. The shipped
registry must remain empty with zero approved entries.
"""

from __future__ import annotations

import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from assessment.contracts import ContractError
from assessment.formal_clauses import (
    DEFAULT_REGISTRY_PATH,
    MAX_EXCERPT_CHARS,
    SUPPORTED_SCHEMA_VERSION,
    eligible_clauses,
    load_formal_clauses,
)
from assessment.tests.helpers import REPO_ROOT

TEST_EXCERPT = "Synthetic test-only excerpt; not from any standard."
TEST_SHA = hashlib.sha256(TEST_EXCERPT.encode("utf-8")).hexdigest()


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def test_clause(clause_id: str = "CL-TEST-001", **overrides) -> dict:
    """Build a clearly synthetic, test-only clause fixture."""
    clause = {
        "clause_id": clause_id,
        "source_id": "SRC-TEST-FIXTURE-ONLY",
        "source_version": "TEST-EDITION-2026",
        "locator": "TEST-ARTICLE-1",
        "effective_from": "2024-01-01",
        "effective_until": None,
        "scope": {"target_types": ["urban_rail_transit_tunnel"]},
        "review": {
            "status": "approved",
            "approved_by_human": True,
            "reviewed_by": "TEST-FIXTURE-REVIEWER-NOT-REAL",
            "reviewed_on": "2026-12-28",
        },
        "rights": {
            "status": "confirmed",
            "storage_permitted": True,
            "retrieval_permitted": True,
            "quotation_permitted": True,
            "basis": "TEST-FIXTURE-PERMISSION-NOT-A-REAL-LICENSE",
            "confirmed_on": "2026-12-28",
        },
        "text": {
            "content_mode": "short_original_excerpt",
            "language": "en",
            "excerpt": TEST_EXCERPT,
            "excerpt_sha256": TEST_SHA,
            "reference_note": None,
            "full_text_stored": False,
        },
    }
    clause.update(overrides)
    return clause


def test_registry(clauses: list | None = None) -> dict:
    """Build a clearly synthetic, test-only registry fixture."""
    return {
        "schema_version": SUPPORTED_SCHEMA_VERSION,
        "registry_kind": "formal_clause_registry",
        "last_updated": "2026-12-28",
        "usage_policy": {
            "formal_clause_registry": True,
            "separate_from_fmea_reference_seed": True,
            "requires_human_approval": True,
            "requires_confirmed_rights": True,
            "contains_rating_thresholds": False,
            "stores_full_standard_text": False,
        },
        "clauses": [] if clauses is None else clauses,
    }


def write_registry(directory: str, registry: dict, name: str = "registry.json") -> Path:
    path = Path(directory) / name
    path.write_text(json.dumps(registry, ensure_ascii=False), encoding="utf-8")
    return path


class RealFormalClauseRegistryTests(unittest.TestCase):
    def test_real_registry_loads_empty_with_zero_approved_entries(self):
        registry = load_formal_clauses()
        self.assertEqual(registry["schema_version"], SUPPORTED_SCHEMA_VERSION)
        self.assertEqual(registry["registry_kind"], "formal_clause_registry")
        self.assertEqual(registry["clauses"], [])
        self.assertTrue(registry["usage_policy"]["requires_human_approval"])
        self.assertTrue(registry["usage_policy"]["requires_confirmed_rights"])
        self.assertFalse(registry["usage_policy"]["contains_rating_thresholds"])
        self.assertFalse(registry["usage_policy"]["stores_full_standard_text"])
        self.assertEqual(load_formal_clauses(DEFAULT_REGISTRY_PATH), registry)
        self.assertEqual(
            eligible_clauses(registry, "2026-12-28", "urban_rail_transit_tunnel"),
            [],
        )
        self.assertEqual(
            eligible_clauses(
                registry, "2026-12-28", {"target_type": "highway_tunnel"}
            ),
            [],
        )

    def test_real_registry_file_contains_no_clause_ids(self):
        raw = json.loads(DEFAULT_REGISTRY_PATH.read_text(encoding="utf-8"))
        self.assertEqual(raw["clauses"], [])
        self.assertNotIn("CL-", DEFAULT_REGISTRY_PATH.read_text(encoding="utf-8"))

    def test_schema_is_valid_and_accepts_real_and_synthetic_registries(self):
        try:
            import jsonschema
        except ImportError:  # pragma: no cover - optional dependency
            self.skipTest("jsonschema not installed")
        schema_path = (
            REPO_ROOT / "assessment" / "knowledge" / "formal_clauses.schema.json"
        )
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        jsonschema.Draft7Validator.check_schema(schema)
        validator = jsonschema.Draft7Validator(schema)
        validator.validate(load_formal_clauses())
        validator.validate(test_registry([test_clause()]))


class EligibleClauseFilteringTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)

    def load(self, registry: dict) -> dict:
        return load_formal_clauses(write_registry(self._tmp.name, registry))

    def test_filters_expired_future_pending_unauthorised_and_wrong_type(self):
        reference_clause = copy.deepcopy(test_clause("CL-TEST-G-REFERENCE"))
        reference_clause.update(
            {
                "effective_from": "2024-01-01",
                "effective_until": "2026-12-28",
                "text": {
                    "content_mode": "reference_only",
                    "language": "en",
                    "excerpt": None,
                    "excerpt_sha256": None,
                    "reference_note": "TEST-ONLY locator reference; no real document.",
                    "full_text_stored": False,
                },
            }
        )
        boundary_clause = copy.deepcopy(test_clause("CL-TEST-H-END-BOUNDARY"))
        boundary_clause.update(
            {"effective_from": "2025-01-01", "effective_until": "2026-12-28"}
        )
        pending_review = copy.deepcopy(test_clause("CL-TEST-B-PENDING"))
        pending_review["review"] = {
            "status": "pending_human_approval",
            "approved_by_human": False,
            "reviewed_by": None,
            "reviewed_on": None,
        }
        rejected_review = copy.deepcopy(test_clause("CL-TEST-I-REJECTED"))
        rejected_review["review"] = {
            "status": "rejected",
            "approved_by_human": False,
            "reviewed_by": "TEST-FIXTURE-REVIEWER-NOT-REAL",
            "reviewed_on": "2026-12-28",
        }
        expired = copy.deepcopy(test_clause("CL-TEST-C-EXPIRED"))
        expired["effective_until"] = "2025-12-31"
        future = copy.deepcopy(test_clause("CL-TEST-D-FUTURE"))
        future["effective_from"] = "2027-01-01"
        unauthorised = copy.deepcopy(test_clause("CL-TEST-E-NORIGHTS"))
        unauthorised["rights"] = {
            "status": "pending",
            "storage_permitted": False,
            "retrieval_permitted": False,
            "quotation_permitted": False,
            "basis": None,
            "confirmed_on": None,
        }
        denied = copy.deepcopy(test_clause("CL-TEST-J-DENIED"))
        denied["rights"] = {
            "status": "denied",
            "storage_permitted": False,
            "retrieval_permitted": False,
            "quotation_permitted": False,
            "basis": None,
            "confirmed_on": None,
        }
        wrong_type = copy.deepcopy(test_clause("CL-TEST-F-WRONGTYPE"))
        wrong_type["scope"] = {"target_types": ["highway_tunnel"]}
        multi_type = copy.deepcopy(test_clause("CL-TEST-K-MULTITYPE"))
        multi_type["scope"] = {
            "target_types": ["highway_tunnel", "urban_rail_transit_tunnel"]
        }

        registry = self.load(
            test_registry(
                [
                    reference_clause,
                    boundary_clause,
                    pending_review,
                    rejected_review,
                    expired,
                    future,
                    unauthorised,
                    denied,
                    wrong_type,
                    multi_type,
                    test_clause("CL-TEST-A-APPROVED"),
                ]
            )
        )

        eligible = eligible_clauses(registry, "2026-12-28", "urban_rail_transit_tunnel")
        self.assertEqual(
            [clause["clause_id"] for clause in eligible],
            [
                "CL-TEST-A-APPROVED",
                "CL-TEST-G-REFERENCE",
                "CL-TEST-H-END-BOUNDARY",
                "CL-TEST-K-MULTITYPE",
            ],
        )
        # Scope may also be passed as a mapping with target_type.
        self.assertEqual(
            eligible,
            eligible_clauses(
                registry, "2026-12-28", {"target_type": "urban_rail_transit_tunnel"}
            ),
        )
        # One day after effective_until is expired (boundary is inclusive).
        self.assertEqual(
            [
                clause["clause_id"]
                for clause in eligible_clauses(
                    registry, "2026-12-29", "urban_rail_transit_tunnel"
                )
            ],
            ["CL-TEST-A-APPROVED", "CL-TEST-K-MULTITYPE"],
        )
        # Effective-from boundary is inclusive; future clauses stay excluded.
        self.assertEqual(
            [
                clause["clause_id"]
                for clause in eligible_clauses(
                    registry, "2027-01-01", "urban_rail_transit_tunnel"
                )
            ],
            [
                "CL-TEST-A-APPROVED",
                "CL-TEST-D-FUTURE",
                "CL-TEST-K-MULTITYPE",
            ],
        )
        self.assertEqual(
            [
                clause["clause_id"]
                for clause in eligible_clauses(
                    registry, "2026-12-28", "highway_tunnel"
                )
            ],
            ["CL-TEST-F-WRONGTYPE", "CL-TEST-K-MULTITYPE"],
        )
        self.assertEqual(
            eligible_clauses(registry, "2026-12-28", "bridge_deck"), []
        )

    def test_eligible_returns_deep_copy_and_does_not_mutate_registry(self):
        registry = self.load(test_registry([test_clause()]))
        snapshot = copy.deepcopy(registry)
        eligible = eligible_clauses(
            registry, "2026-12-28", "urban_rail_transit_tunnel"
        )
        self.assertEqual(len(eligible), 1)
        eligible[0]["review"]["status"] = "withdrawn"
        self.assertEqual(registry, snapshot)

    def test_eligible_rejects_invalid_as_of_date_scope_and_registry(self):
        registry = self.load(test_registry([test_clause()]))
        for bad_date in ("2026-13-01", "2026-02-30", "20261228", None, 20261228):
            with self.subTest(as_of_date=bad_date):
                with self.assertRaises(ContractError) as ctx:
                    eligible_clauses(registry, bad_date, "urban_rail_transit_tunnel")
                self.assertEqual(ctx.exception.code, "invalid_formal_clause_registry")
        for bad_scope in ("", "   ", None, [], {}, {"target_type": ""}, {"type": "x"}, {"target_type": "x", "extra": 1}):
            with self.subTest(scope=bad_scope):
                with self.assertRaises(ContractError):
                    eligible_clauses(registry, "2026-12-28", bad_scope)
        invalid_registry = copy.deepcopy(registry)
        invalid_registry["unknown"] = True
        with self.assertRaises(ContractError):
            eligible_clauses(invalid_registry, "2026-12-28", "urban_rail_transit_tunnel")


class StrictValidationRejectionTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self._counter = 0

    def assert_invalid(self, registry: dict, expected_code: str = "invalid_formal_clause_registry"):
        self._counter += 1
        path = write_registry(self._tmp.name, registry, f"bad-{self._counter}.json")
        with self.assertRaises(ContractError) as ctx:
            load_formal_clauses(path)
        self.assertEqual(ctx.exception.code, expected_code)

    def mutate_clause(self, mutate):
        clause = test_clause()
        mutate(clause)
        return test_registry([clause])

    def test_rejects_top_level_and_clause_shape_violations(self):
        cases = []
        for field in ("schema_version", "registry_kind", "last_updated", "usage_policy", "clauses"):
            reg = test_registry([])
            del reg[field]
            cases.append((f"missing top-level {field}", reg))
        reg = test_registry([])
        reg["extra"] = 1
        cases.append(("unknown top-level field", reg))
        reg = test_registry([])
        reg["schema_version"] = "2.0.0"
        cases.append(("unsupported schema version", reg))
        reg = test_registry([])
        reg["registry_kind"] = "reference_seed"
        cases.append(("wrong registry kind", reg))
        reg = test_registry([])
        reg["last_updated"] = "2026-02-30"
        cases.append(("invalid last_updated", reg))
        for key in (
            "formal_clause_registry",
            "separate_from_fmea_reference_seed",
            "requires_human_approval",
            "requires_confirmed_rights",
            "contains_rating_thresholds",
            "stores_full_standard_text",
        ):
            reg = test_registry([])
            reg["usage_policy"][key] = not reg["usage_policy"][key]
            cases.append((f"usage_policy.{key}", reg))
        reg = test_registry([])
        reg["clauses"] = {}
        cases.append(("clauses not array", reg))

        clause = test_clause()
        del clause["locator"]
        cases.append(("clause missing field", test_registry([clause])))
        cases.append(("clause unknown field", self.mutate_clause(lambda c: c.update({"extra": 1}))))
        cases.append(("duplicate clause_id", test_registry([test_clause("CL-TEST-001"), test_clause("CL-TEST-001")])))

        for name, registry in cases:
            with self.subTest(case=name):
                self.assert_invalid(registry)

    def test_rejects_missing_provenance_locator_version_and_dates(self):
        cases = [
            ("missing source_id", lambda c: c.pop("source_id")),
            ("bad source_id", lambda c: c.update({"source_id": "NOT-A-SOURCE"})),
            ("empty source_id", lambda c: c.update({"source_id": ""})),
            ("missing clause_id", lambda c: c.pop("clause_id")),
            ("bad clause_id", lambda c: c.update({"clause_id": "ARTICLE-1"})),
            ("empty source_version", lambda c: c.update({"source_version": "  "})),
            ("empty locator", lambda c: c.update({"locator": ""})),
            ("missing effective_from", lambda c: c.pop("effective_from")),
            ("missing effective_until", lambda c: c.pop("effective_until")),
            ("malformed effective_from", lambda c: c.update({"effective_from": "2024/01/01"})),
            ("invalid effective_from date", lambda c: c.update({"effective_from": "2025-02-30"})),
            ("malformed effective_until", lambda c: c.update({"effective_until": "not-a-date"})),
            (
                "effective_until before effective_from",
                lambda c: c.update({"effective_from": "2025-01-02", "effective_until": "2025-01-01"}),
            ),
        ]
        for name, mutate in cases:
            with self.subTest(case=name):
                self.assert_invalid(self.mutate_clause(mutate))

    def test_rejects_scope_violations(self):
        cases = [
            ("missing scope", lambda c: c.pop("scope")),
            ("scope not object", lambda c: c.update({"scope": "urban_rail_transit_tunnel"})),
            ("scope missing target_types", lambda c: c.update({"scope": {}})),
            ("scope extra field", lambda c: c.update({"scope": {"target_types": ["x"], "note": "y"}})),
            ("scope empty target_types", lambda c: c.update({"scope": {"target_types": []}})),
            ("scope duplicate target_types", lambda c: c.update({"scope": {"target_types": ["x", "x"]}})),
            ("scope non-string target_type", lambda c: c.update({"scope": {"target_types": [1]}})),
            ("scope empty target_type", lambda c: c.update({"scope": {"target_types": [""]}})),
        ]
        for name, mutate in cases:
            with self.subTest(case=name):
                self.assert_invalid(self.mutate_clause(mutate))

    def test_rejects_non_human_or_incomplete_review(self):
        cases = [
            ("missing review", lambda c: c.pop("review")),
            ("bad review status", lambda c: c["review"].update({"status": "probably_fine"})),
            ("approved not by human", lambda c: c["review"].update({"approved_by_human": False})),
            ("approved without reviewer", lambda c: c["review"].update({"reviewed_by": None})),
            ("approved with blank reviewer", lambda c: c["review"].update({"reviewed_by": " "})),
            ("approved without reviewed_on", lambda c: c["review"].update({"reviewed_on": None})),
            ("approved with invalid reviewed_on", lambda c: c["review"].update({"reviewed_on": "2026-02-30"})),
            ("pending claims human approval", lambda c: c["review"].update({"status": "pending_human_approval"})),
            ("pending with reviewer date but not approved", lambda c: c["review"].update({"status": "rejected", "approved_by_human": True})),
            ("review unknown field", lambda c: c["review"].update({"approved": True})),
            ("review non-bool flag", lambda c: c["review"].update({"approved_by_human": "true"})),
        ]
        for name, mutate in cases:
            with self.subTest(case=name):
                self.assert_invalid(self.mutate_clause(mutate))

    def test_rejects_unconfirmed_or_inconsistent_rights(self):
        def set_rights(**updates):
            def mutate(clause):
                clause["rights"].update(updates)
            return mutate

        non_confirmed = {
            "status": "pending",
            "storage_permitted": False,
            "retrieval_permitted": False,
            "quotation_permitted": False,
            "basis": None,
            "confirmed_on": None,
        }
        cases = [
            ("missing rights", lambda c: c.pop("rights")),
            ("bad rights status", lambda c: set_rights(status="approved")(c)),
            ("confirmed missing retrieval", lambda c: set_rights(retrieval_permitted=False)(c)),
            ("confirmed missing storage", lambda c: set_rights(storage_permitted=False)(c)),
            ("confirmed missing quotation", lambda c: set_rights(quotation_permitted=False)(c)),
            ("confirmed missing basis", lambda c: set_rights(basis=None)(c)),
            ("confirmed blank basis", lambda c: set_rights(basis=" ")(c)),
            ("confirmed missing confirmed_on", lambda c: set_rights(confirmed_on=None)(c)),
            ("confirmed invalid confirmed_on", lambda c: set_rights(confirmed_on="2026-13-01")(c)),
            ("pending all flags true", lambda c: set_rights(status="pending")(c)),
            ("pending with confirmed_on", lambda c: set_rights(**{**non_confirmed, "confirmed_on": "2026-12-28"})(c)),
            ("denied all flags true", lambda c: set_rights(status="denied")(c)),
            ("not_assessed all flags true", lambda c: set_rights(status="not_assessed")(c)),
            ("rights unknown field", lambda c: c["rights"].update({"license": "MIT"})),
            ("rights non-bool flag", lambda c: c["rights"].update({"retrieval_permitted": 1})),
        ]
        # The non-confirmed variants must also clear flags/confirmed_on first.
        for index, (name, mutate) in enumerate(cases):
            if name in {"denied all flags true", "not_assessed all flags true"}:
                target_status = "denied" if name.startswith("denied") else "not_assessed"
                mutate = set_rights(status=target_status)
            with self.subTest(case=name):
                self.assert_invalid(self.mutate_clause(mutate))

    def test_rejects_bad_text_modes_excerpts_hashes_and_full_text(self):
        def set_text(**updates):
            def mutate(clause):
                clause["text"].update(updates)
            return mutate

        long_excerpt = "x" * (MAX_EXCERPT_CHARS + 1)
        missing_ref = {
            "content_mode": "reference_only",
            "language": "en",
            "excerpt": None,
            "excerpt_sha256": None,
            "reference_note": None,
            "full_text_stored": False,
        }
        cases = [
            ("missing text", lambda c: c.pop("text")),
            ("bad content_mode", lambda c: set_text(content_mode="full_text")(c)),
            ("full_text_stored true", lambda c: set_text(full_text_stored=True)(c)),
            ("empty language", lambda c: set_text(language="")(c)),
            ("empty excerpt", lambda c: set_text(excerpt="")(c)),
            ("missing excerpt", lambda c: set_text(excerpt=None)(c)),
            ("oversized excerpt", lambda c: set_text(excerpt=long_excerpt, excerpt_sha256=_sha256(long_excerpt))(c)),
            ("missing excerpt_sha256", lambda c: set_text(excerpt_sha256=None)(c)),
            ("bad sha format", lambda c: set_text(excerpt_sha256="ABC")(c)),
            ("mismatched sha", lambda c: set_text(excerpt_sha256="0" * 64)(c)),
            ("excerpt mode with reference_note", lambda c: set_text(reference_note="extra")(c)),
            ("reference mode with excerpt", lambda c: c.update({"text": {**missing_ref, "excerpt": TEST_EXCERPT, "reference_note": "ref"}})),
            ("reference mode with sha", lambda c: c.update({"text": {**missing_ref, "excerpt_sha256": TEST_SHA, "reference_note": "ref"}})),
            ("reference mode missing note", lambda c: c.update({"text": missing_ref})),
            ("reference mode blank note", lambda c: c.update({"text": {**missing_ref, "reference_note": " "}})),
            ("text unknown field", lambda c: c["text"].update({"url": "https://example.invalid"})),
        ]
        for name, mutate in cases:
            with self.subTest(case=name):
                self.assert_invalid(self.mutate_clause(mutate))

    def test_load_errors_are_strict(self):
        missing = Path(self._tmp.name) / "does-not-exist.json"
        with self.assertRaises(ContractError) as ctx:
            load_formal_clauses(missing)
        self.assertEqual(ctx.exception.code, "formal_clause_registry_missing")

        directory = Path(self._tmp.name)
        malformed = directory / "malformed.json"
        malformed.write_text("{not json", encoding="utf-8")
        with self.assertRaises(ContractError) as ctx:
            load_formal_clauses(malformed)
        self.assertEqual(ctx.exception.code, "invalid_formal_clause_registry")

        duplicate = directory / "duplicate.json"
        duplicate.write_text('{"schema_version": "1.0.0", "schema_version": "1.0.0"}', encoding="utf-8")
        with self.assertRaises(ContractError) as ctx:
            load_formal_clauses(duplicate)
        self.assertEqual(ctx.exception.code, "invalid_formal_clause_registry")

        non_utf8 = directory / "non-utf8.json"
        non_utf8.write_bytes(b"\xff\xfe\x00\x00")
        with self.assertRaises(ContractError) as ctx:
            load_formal_clauses(non_utf8)
        self.assertEqual(ctx.exception.code, "invalid_formal_clause_registry")

        with self.assertRaises(ContractError) as ctx:
            load_formal_clauses(directory)
        self.assertEqual(ctx.exception.code, "formal_clause_registry_missing")

    def test_valid_reference_only_and_max_length_excerpt_clauses_load(self):
        reference_clause = test_clause("CL-TEST-REF")
        reference_clause["text"] = {
            "content_mode": "reference_only",
            "language": "en",
            "excerpt": None,
            "excerpt_sha256": None,
            "reference_note": "TEST-ONLY reference pointer; no real standard text.",
            "full_text_stored": False,
        }
        max_excerpt = "e" * MAX_EXCERPT_CHARS
        max_clause = test_clause("CL-TEST-MAX")
        max_clause["text"].update(
            {"excerpt": max_excerpt, "excerpt_sha256": _sha256(max_excerpt)}
        )
        path = write_registry(
            self._tmp.name, test_registry([reference_clause, max_clause]), "valid.json"
        )
        loaded = load_formal_clauses(path)
        self.assertEqual(
            [
                clause["clause_id"]
                for clause in eligible_clauses(
                    loaded, "2026-12-28", "urban_rail_transit_tunnel"
                )
            ],
            ["CL-TEST-MAX", "CL-TEST-REF"],
        )


if __name__ == "__main__":
    unittest.main()
