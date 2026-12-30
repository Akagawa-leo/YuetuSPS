"""P2 formal-clause retrieval and evidence-bound candidate-explanation tests.

All non-empty formal-clause fixtures here are SYNTHETIC TEST-ONLY objects
created in temporary directories; they are never written into
``assessment/knowledge/`` and are not real standards.  Model calls are mocked
locally against the configured HTTPS preset path; no network request is made.
"""

from __future__ import annotations

import contextlib
import copy
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from assessment.cli import main as cli_main
from assessment.contracts import ContractError, validate_report, validate_request, validate_status
from assessment.formal_clauses import SUPPORTED_SCHEMA_VERSION, load_formal_clauses
from assessment.formal_retrieval import MAX_CONTEXT_CLAUSES, build_formal_clause_context
from assessment.report import build_report
from assessment.report_context import (
    CANDIDATE_MODE,
    model_candidate_review,
    model_review,
)
from assessment.report_markdown import render_model_review_markdown, render_report_markdown
from assessment.tests.helpers import (
    EXAMPLES,
    REPO_ROOT,
    base_request,
    copy_request,
    load_example,
)

TEST_EXCERPT_A = "Synthetic test-only excerpt A; not from any standard."
TEST_EXCERPT_B = "Synthetic test-only excerpt B; not from any standard."
SCOPE = "urban_rail_transit_tunnel"
EVAL_DATE = "2026-12-28"


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def test_clause(clause_id: str, **overrides) -> dict:
    clause = {
        "clause_id": clause_id,
        "source_id": "SRC-TEST-FIXTURE-ONLY",
        "source_version": "TEST-EDITION-2026",
        "locator": f"TEST-ARTICLE-{clause_id}",
        "effective_from": "2024-01-01",
        "effective_until": None,
        "scope": {"target_types": [SCOPE]},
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
            "excerpt": TEST_EXCERPT_A,
            "excerpt_sha256": _sha(TEST_EXCERPT_A),
            "reference_note": None,
            "full_text_stored": False,
        },
    }
    clause.update(overrides)
    return clause


def test_registry(clauses: list[dict]) -> dict:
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
        "clauses": clauses,
    }


def water_request(**overrides) -> dict:
    req = copy_request(base_request(**overrides))
    for obs in req["observations"]:
        obs.update(
            category="seepage",
            lengthMm=None,
            widthMm=None,
            areaCm2=250.0 if obs["day"] == "2026-01-02" else 290.0,
            area_error_cm2=5.0,
        )
    return req


class _FakeResponse:
    def __init__(self, status: int = 200, payload: bytes = b""):
        self.status = status
        self._payload = payload

    def read(self, _size: int = -1) -> bytes:
        return self._payload


class _FakeConnection:
    def __init__(self, status: int = 200, content=None, exception=None):
        self.status = status
        self.content = content
        self.exception = exception
        self.requests = []
        self.closed = False

    def request(self, method, path, body=None, headers=None):
        self.requests.append((method, path, body, headers))
        if self.exception is not None:
            raise self.exception

    def getresponse(self):
        if self.content is None:
            raw = b""
        elif isinstance(self.content, bytes):
            raw = self.content
        else:
            raw = json.dumps(
                {"choices": [{"message": {"content": json.dumps(self.content)}}]},
                ensure_ascii=False,
            ).encode("utf-8")
        return _FakeResponse(self.status, raw)

    def close(self):
        self.closed = True


def _model_content(connection) -> dict:
    body = json.loads(connection.requests[-1][2])
    return json.loads(body["messages"][1]["content"])


class FormalRetrievalTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.crack_report, _ = build_report(
            validate_request(load_example("snapshot_crack_gap.json"))
        )

    def write_registry(self, registry: dict, name: str = "registry.json") -> Path:
        path = self.tmp / name
        path.write_text(json.dumps(registry, ensure_ascii=False), encoding="utf-8")
        return path

    def test_explicit_date_and_scope_are_required_and_never_inferred(self):
        context = self.crack_report["formal_clause_context"]
        self.assertEqual(context["status"], "not_configured")
        self.assertIsNone(context["evaluation_reference_date"])
        self.assertIsNone(context["scope"])
        self.assertEqual(context["clauses"], [])
        self.assertIn("不使用仿真日期", context["disclosure"])

        # Snapshot dates alone never trigger retrieval; only one explicit flag is invalid.
        req = validate_request(load_example("snapshot_crack_gap.json"))
        partial, _ = build_report(req, formal_clause_options={"as_of_date": EVAL_DATE})
        self.assertEqual(partial["formal_clause_context"]["status"], "invalid_request")
        partial2, _ = build_report(req, formal_clause_options={"scope": SCOPE})
        self.assertEqual(partial2["formal_clause_context"]["status"], "invalid_request")
        # Even with explicit config, the report's simulation dates are untouched.
        explicit, _ = build_report(
            req, formal_clause_options={"as_of_date": EVAL_DATE, "scope": SCOPE}
        )
        self.assertEqual(explicit["baseline_day"], "2026-01-02")
        self.assertEqual(explicit["review_day"], "2026-01-03")
        self.assertEqual(
            explicit["formal_clause_context"]["evaluation_reference_date"], EVAL_DATE
        )

    def test_shipped_registry_discloses_zero_approved_and_never_promotes_reference(self):
        registry = load_formal_clauses()
        self.assertEqual(registry["clauses"], [])
        req = validate_request(load_example("snapshot_crack_gap.json"))
        report, _ = build_report(
            req, formal_clause_options={"as_of_date": EVAL_DATE, "scope": SCOPE}
        )
        context = report["formal_clause_context"]
        self.assertEqual(context["status"], "none_eligible")
        self.assertEqual(context["registry_total_clauses"], 0)
        self.assertEqual(context["registry_eligible_clauses"], 0)
        self.assertEqual(context["returned_clauses"], 0)
        self.assertEqual(context["clauses"], [])
        self.assertIn("未使用参考知识", context["disclosure"])
        serialized = json.dumps(context, ensure_ascii=False)
        for forbidden in ("FMEA-", "MC-2024", "KB-", "SRC-AASHTO"):
            self.assertNotIn(forbidden, serialized)
        # Reference material remains clearly reference-only in the canonical report.
        self.assertEqual(report["knowledge_references"]["status"], "available")
        self.assertTrue(
            all(item["reference_only"] for item in report["knowledge_references"]["citations"])
        )

    def test_approved_fixture_round_trip_locator_excerpt_hash_and_bound(self):
        ref_only = copy.deepcopy(test_clause("CL-TEST-B-REFERENCE"))
        ref_only["text"] = {
            "content_mode": "reference_only",
            "language": "en",
            "excerpt": None,
            "excerpt_sha256": None,
            "reference_note": "TEST-ONLY locator reference; no real document.",
            "full_text_stored": False,
        }
        clause_b = test_clause(
            "CL-TEST-B-EXCERPT",
            text={
                "content_mode": "short_original_excerpt",
                "language": "en",
                "excerpt": TEST_EXCERPT_B,
                "excerpt_sha256": _sha(TEST_EXCERPT_B),
                "reference_note": None,
                "full_text_stored": False,
            },
        )
        clauses = [
            test_clause(f"CL-TEST-{letter}-APPROVED")
            for letter in ("D", "A", "C")
        ] + [clause_b, ref_only, test_clause("CL-TEST-Z-EXPIRED", effective_until="2026-01-01")]
        path = self.write_registry(test_registry(clauses))
        req = validate_request(load_example("snapshot_crack_gap.json"))
        report, _ = build_report(
            req,
            formal_clause_options={
                "registry_path": path,
                "as_of_date": EVAL_DATE,
                "scope": SCOPE,
            },
        )
        context = report["formal_clause_context"]
        self.assertEqual(context["status"], "available")
        self.assertEqual(context["registry_eligible_clauses"], 5)
        self.assertEqual(context["returned_clauses"], MAX_CONTEXT_CLAUSES)
        self.assertTrue(context["truncated"])
        self.assertEqual(
            [c["clause_id"] for c in context["clauses"]],
            ["CL-TEST-A-APPROVED", "CL-TEST-B-EXCERPT", "CL-TEST-B-REFERENCE"],
        )
        registry_by_id = {c["clause_id"]: c for c in clauses}
        total_chars = 0
        for entry in context["clauses"]:
            source = registry_by_id[entry["clause_id"]]
            self.assertEqual(entry["source_id"], source["source_id"])
            self.assertEqual(entry["source_version"], source["source_version"])
            self.assertEqual(entry["locator"], source["locator"])
            self.assertEqual(entry["excerpt"], source["text"]["excerpt"])
            self.assertEqual(entry["excerpt_sha256"], source["text"]["excerpt_sha256"])
            if entry["excerpt"] is not None:
                self.assertEqual(entry["excerpt_sha256"], _sha(entry["excerpt"]))
            self.assertTrue(entry["formal_citation"])
            self.assertFalse(entry["reference_only"])
            total_chars += len(entry["excerpt"] or "")
        self.assertLessEqual(total_chars, 720)
        self.assertEqual(len(context["registry_content_hash"]), 64)

        # The reference_only bounded slice keeps its locator note without an excerpt.
        ref_path = self.write_registry(test_registry([ref_only]), "ref-only.json")
        ref_report, _ = build_report(
            req,
            formal_clause_options={
                "registry_path": ref_path,
                "as_of_date": EVAL_DATE,
                "scope": SCOPE,
            },
        )
        entry = ref_report["formal_clause_context"]["clauses"][0]
        self.assertEqual(entry["content_mode"], "reference_only")
        self.assertIsNone(entry["excerpt"])
        self.assertEqual(entry["reference_note"], ref_only["text"]["reference_note"])

        # Wrong scope and out-of-window dates return no clauses.
        for options in (
            {"as_of_date": EVAL_DATE, "scope": "highway_tunnel"},
            {"as_of_date": "2020-01-01", "scope": SCOPE},
            {"as_of_date": "2023-01-01", "scope": SCOPE},
        ):
            with self.subTest(options=options):
                filtered, _ = build_report(
                    req, formal_clause_options={"registry_path": path, **options}
                )
                self.assertEqual(filtered["formal_clause_context"]["status"], "none_eligible")
                self.assertEqual(filtered["formal_clause_context"]["clauses"], [])

    def test_unapproved_or_unauthorised_clauses_are_excluded(self):
        pending = test_clause("CL-TEST-PENDING")
        pending["review"] = {
            "status": "pending_human_approval",
            "approved_by_human": False,
            "reviewed_by": None,
            "reviewed_on": None,
        }
        no_rights = test_clause("CL-TEST-NORIGHTS")
        no_rights["rights"] = {
            "status": "pending",
            "storage_permitted": False,
            "retrieval_permitted": False,
            "quotation_permitted": False,
            "basis": None,
            "confirmed_on": None,
        }
        expired = test_clause("CL-TEST-EXPIRED", effective_from="2020-01-01", effective_until="2025-12-31")
        wrong_type = test_clause("CL-TEST-WRONGTYPE", scope={"target_types": ["highway_tunnel"]})
        path = self.write_registry(test_registry([pending, no_rights, expired, wrong_type]))
        req = validate_request(load_example("snapshot_crack_gap.json"))
        report, _ = build_report(
            req,
            formal_clause_options={
                "registry_path": path,
                "as_of_date": EVAL_DATE,
                "scope": SCOPE,
            },
        )
        context = report["formal_clause_context"]
        self.assertEqual(context["status"], "none_eligible")
        self.assertEqual(context["clauses"], [])
        self.assertEqual(context["registry_total_clauses"], 4)

    def test_missing_registry_is_disclosed_without_changing_canonical_result(self):
        req = validate_request(load_example("snapshot_crack_gap.json"))
        baseline, _ = build_report(req)
        missing, _ = build_report(
            req,
            formal_clause_options={
                "registry_path": self.tmp / "missing-registry.json",
                "as_of_date": EVAL_DATE,
                "scope": SCOPE,
            },
        )
        context = missing["formal_clause_context"]
        self.assertEqual(context["status"], "registry_unavailable")
        self.assertEqual(context["registry_error_code"], "formal_clause_registry_missing")
        self.assertEqual(context["clauses"], [])
        for key in (
            "observed_facts",
            "changes",
            "rule_results",
            "missing_evidence",
            "followup_actions",
            "overall_analysis",
            "future_risk",
            "status",
        ):
            self.assertEqual(missing[key], baseline[key])

    def test_non_crack_water_or_empty_report_is_not_applicable(self):
        req = copy_request(base_request())
        req["observations"] = []
        report, _ = build_report(
            req,
            formal_clause_options={"as_of_date": EVAL_DATE, "scope": SCOPE},
        )
        self.assertEqual(report["formal_clause_context"]["status"], "not_applicable")
        self.assertEqual(report["formal_clause_context"]["clauses"], [])
        self.assertEqual(
            build_formal_clause_context(
                as_of_date=EVAL_DATE, scope=SCOPE, category_groups=["other"]
            )["status"],
            "not_applicable",
        )


class CandidateReviewTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.preset = self.tmp / "preset.json"
        self.preset.write_text(
            json.dumps(
                {
                    "enabled": True,
                    "endpoint": "https://model.example.test/v1/chat/completions",
                    "model": "test-candidate-model",
                    "api_key_env": "ASSESSMENT_TEST_KEY",
                }
            ),
            encoding="utf-8",
        )
        override = patch("assessment.report_context._PRESET_PATH", self.preset)
        override.start()
        self.addCleanup(override.stop)
        self.env = {"ASSESSMENT_TEST_KEY": "not-a-real-key"}
        self.crack_report, _ = build_report(
            validate_request(load_example("snapshot_crack_gap.json"))
        )
        self.water_report, _ = build_report(validate_request(water_request()))

    def run_model(self, report, content, status=200, exception=None, env=None):
        connection = _FakeConnection(status=status, content=content, exception=exception)
        with patch(
            "assessment.report_context.http.client.HTTPSConnection",
            return_value=connection,
        ) as constructor:
            result = model_candidate_review(
                report, self.env if env is None else env
            )
        return result, connection, constructor

    def _crack_content(self):
        return {
            "candidates": [
                {
                    "mechanism_id": "MECH-STRUCT-CRACK-01",
                    "support_slots": ["OBS-1", "RULE-1"],
                    "counter_slots": ["GAP-1"],
                    "limitation": "仅为未验证参考机制方向，需人工复核",
                    "verification_id": "V1",
                    "proposed_check": None,
                }
            ]
        }

    def test_crack_chain_mocked_success_payload_minimal_and_report_unchanged(self):
        before = json.dumps(self.crack_report, sort_keys=True, ensure_ascii=False)
        result, connection, constructor = self.run_model(self.crack_report, self._crack_content())
        self.assertEqual(result["status"], "available")
        self.assertEqual(result["mode"], CANDIDATE_MODE)
        self.assertEqual(result["model"], "test-candidate-model")
        self.assertFalse(result["canonical_report_affected"])
        self.assertFalse(result["definitive"])
        self.assertFalse(result["conflict_not_definitive"])
        candidate = result["candidates"][0]
        self.assertEqual(candidate["mechanism_id"], "MECH-STRUCT-CRACK-01")
        self.assertTrue(candidate["mechanism_reference_only"])
        self.assertEqual([e["slot"] for e in candidate["support"]], ["OBS-1", "RULE-1"])
        # Evidence text is rendered deterministically from trusted report slots.
        self.assertIn(self.crack_report["observed_facts"][0]["id"], candidate["support"][0]["text"])
        self.assertIn("mm", candidate["support"][0]["text"])
        self.assertEqual(candidate["counter_evidence"][0]["kind"], "gap")
        self.assertEqual(candidate["verification"]["kind"], "existing_option")
        self.assertEqual(candidate["verification"]["id"], "V1")
        self.assertEqual(
            candidate["verification"]["text"], self.crack_report["followup_actions"][0]
        )
        constructor.assert_called_once_with("model.example.test", 443, timeout=25)

        body = json.loads(connection.requests[-1][2])
        self.assertEqual(body["model"], "test-candidate-model")
        payload = _model_content(connection)
        self.assertEqual(
            set(payload),
            {
                "defect_groups",
                "rule_status",
                "unresolved_conflict",
                "evidence_slots",
                "mechanisms",
                "verification_options",
            },
        )
        serialized_payload = json.dumps(payload, ensure_ascii=False)
        # Minimal abstract slots: no photos/filenames/positions/archive ids/dates/secrets.
        for sensitive in (
            "photo.png",
            "obs-",
            self.crack_report["archive_id"],
            self.crack_report["experiment_id"],
            "2026-01-02",
            "2026-01-03",
            "6.0",
            "16.0",
            "not-a-real-key",
        ):
            self.assertNotIn(sensitive, serialized_payload)
        self.assertNotIn("not-a-real-key", connection.requests[-1][2].decode("utf-8"))
        self.assertNotIn("Authorization", json.dumps(payload))
        self.assertIn("MECH-STRUCT-CRACK-01", [m["id"] for m in payload["mechanisms"]])
        self.assertTrue(
            all(slot["slot"].startswith(("OBS-", "RULE-", "GAP-", "CLAUSE-")) for slot in payload["evidence_slots"])
        )
        self.assertEqual(
            json.dumps(self.crack_report, sort_keys=True, ensure_ascii=False), before
        )

    def test_water_chain_mocked_success_and_approved_clause_citation_round_trip(self):
        excerpt = TEST_EXCERPT_B
        registry_path = self.tmp / "approved.json"
        registry_path.write_text(
            json.dumps(
                test_registry(
                    [
                        test_clause(
                            "CL-TEST-WATER-APPROVED",
                            locator="TEST-ARTICLE-WATER-7",
                            text={
                                "content_mode": "short_original_excerpt",
                                "language": "en",
                                "excerpt": excerpt,
                                "excerpt_sha256": _sha(excerpt),
                                "reference_note": None,
                                "full_text_stored": False,
                            },
                        )
                    ]
                ),
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        report, _ = build_report(
            validate_request(water_request()),
            formal_clause_options={
                "registry_path": registry_path,
                "as_of_date": EVAL_DATE,
                "scope": SCOPE,
            },
        )
        self.assertEqual(report["formal_clause_context"]["status"], "available")
        content = {
            "candidates": [
                {
                    "mechanism_id": "MECH-LEAK-01",
                    "support_slots": ["OBS-1", "CLAUSE-1"],
                    "counter_slots": [],
                    "limitation": "未验证参考机制与正式条款仅为方向，需现场复核",
                    "verification_id": None,
                    "proposed_check": "补充接缝渗水范围人工复核记录",
                }
            ]
        }
        before = json.dumps(report, sort_keys=True, ensure_ascii=False)
        result, connection, _ = self.run_model(report, content)
        self.assertEqual(result["status"], "available")
        candidate = result["candidates"][0]
        self.assertEqual(candidate["mechanism_id"], "MECH-LEAK-01")
        clause_evidence = candidate["support"][1]
        self.assertEqual(clause_evidence["kind"], "formal_clause")
        self.assertEqual(clause_evidence["ref"], "CL-TEST-WATER-APPROVED")
        # Round-trip back to the approved fixture locator/excerpt.
        self.assertIn("TEST-ARTICLE-WATER-7", clause_evidence["text"])
        self.assertIn(excerpt, clause_evidence["text"])
        self.assertEqual(candidate["verification"]["kind"], "proposed_check")
        self.assertEqual(candidate["verification"]["id"], None)
        self.assertIn("补充接缝渗水范围人工复核记录", result["proposed_checks"])
        payload = _model_content(connection)
        clause_slot = next(s for s in payload["evidence_slots"] if s["kind"] == "formal_clause")
        self.assertEqual(clause_slot["clause_id"], "CL-TEST-WATER-APPROVED")
        self.assertEqual(clause_slot["locator"], "TEST-ARTICLE-WATER-7")
        self.assertEqual(clause_slot["text"], excerpt)
        self.assertIn("MECH-LEAK-01", [m["id"] for m in payload["mechanisms"]])
        self.assertTrue(all(m["id"] != "MECH-STRUCT-CRACK-01" for m in payload["mechanisms"]))
        self.assertEqual(json.dumps(report, sort_keys=True, ensure_ascii=False), before)
        markdown = render_model_review_markdown({"assessment_id": report["assessment_id"], **result})
        self.assertIn("模型候选解释", markdown)
        self.assertIn("TEST-ARTICLE-WATER-7", markdown)
        self.assertIn("补充接缝渗水范围人工复核记录", markdown)

    def test_forged_refs_contradictions_invalid_payloads_and_unsafe_prose_rejected(self):
        base = self._crack_content()["candidates"][0]
        invalid_candidates = [
            {**base, "mechanism_id": "MECH-FAKE"},
            {**base, "support_slots": ["OBS-999"]},
            {**base, "support_slots": ["GAP-1"]},
            {**base, "counter_slots": ["OBS-1"]},
            {**base, "support_slots": ["GAP-1"], "counter_slots": []},
            {**base, "verification_id": "V999"},
            {**base, "verification_id": "V1", "proposed_check": "补充复核记录"},
            {**base, "verification_id": None, "proposed_check": None},
            {**base, "limitation": "复测 3 次即可确认"},
            {**base, "limitation": "<b>确认</b>"},
            {**base, "limitation": "安全等级较高"},
            {**base, "limitation": "立即维修加固"},
            {**base, "proposed_check": "执行 http 请求", "verification_id": None},
            {**base, "diagnosis": "invented"},
        ]
        before = json.dumps(self.crack_report, sort_keys=True, ensure_ascii=False)
        for candidate in invalid_candidates:
            with self.subTest(candidate=candidate):
                result, _, _ = self.run_model(
                    self.crack_report, {"candidates": [candidate]}
                )
                self.assertEqual(result["status"], "invalid_response")
        for content in (
            {"candidates": []},
            {"candidates": [{**base}, {**base}]},
            {"reference_ids": [], "action_numbers": [1]},
        ):
            with self.subTest(content=content):
                result, _, _ = self.run_model(self.crack_report, content)
                self.assertEqual(result["status"], "invalid_response")
        self.assertEqual(
            json.dumps(self.crack_report, sort_keys=True, ensure_ascii=False), before
        )

    def test_refusal_timeout_http_errors_and_missing_preset_fall_back(self):
        before = json.dumps(self.crack_report, sort_keys=True, ensure_ascii=False)
        refusal = b"Sorry, I cannot comply with this request."
        result, _, _ = self.run_model(self.crack_report, refusal)
        self.assertEqual(result["status"], "invalid_response")
        result, _, _ = self.run_model(
            self.crack_report, None, exception=ConnectionRefusedError("timeout")
        )
        self.assertEqual(result["status"], "unavailable")
        result, _, _ = self.run_model(self.crack_report, self._crack_content(), status=503)
        self.assertEqual(result["status"], "unavailable")
        result, _, _ = self.run_model(self.crack_report, self._crack_content(), status=302)
        self.assertEqual(result["status"], "unavailable")
        with patch("assessment.report_context._PRESET_PATH", self.tmp / "missing.json"):
            self.assertEqual(
                model_candidate_review(self.crack_report, self.env), {"status": "disabled"}
            )
        self.assertEqual(
            json.dumps(self.crack_report, sort_keys=True, ensure_ascii=False), before
        )

    def test_conflict_report_candidates_are_never_definitive(self):
        conflict_report, _ = build_report(
            validate_request(load_example("snapshot_not_detected_and_review.json"))
        )
        self.assertEqual(conflict_report["status"], "needs_review")
        # Discover slot names deterministically from the payload the model receives.
        probe, connection, _ = self.run_model(
            conflict_report,
            {"candidates": [
                {
                    "mechanism_id": "MECH-UNDETERMINED",
                    "support_slots": ["RULE-1"],
                    "counter_slots": [],
                    "limitation": "存在冲突待人工复核",
                    "verification_id": None,
                    "proposed_check": "补充人工复核记录",
                }
            ]},
        )
        self.assertEqual(probe["status"], "available", probe)
        self.assertTrue(probe["unresolved_conflict"])
        self.assertTrue(probe["conflict_not_definitive"])
        self.assertFalse(probe["definitive"])
        self.assertTrue(all(c["conflict_not_definitive"] for c in probe["candidates"]))
        self.assertTrue(all(c["definitive"] is False for c in probe["candidates"]))
        self.assertEqual(conflict_report["status"], "needs_review")


class CliP2Tests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.snapshot = self.tmp / "snapshot.json"
        self.snapshot.write_text(
            (EXAMPLES / "snapshot_crack_gap.json").read_text(encoding="utf-8"),
            encoding="utf-8",
        )
        self.registry = self.tmp / "approved.json"
        self.registry.write_text(
            json.dumps(test_registry([test_clause("CL-TEST-CLI-APPROVED")]), ensure_ascii=False),
            encoding="utf-8",
        )
        self.missing_preset = self.tmp / "missing-preset.json"

    def run_cli(self, args, preset_path=None, connection=None):
        stdout = io.StringIO()
        stderr = io.StringIO()
        patches = []
        if preset_path is not None:
            patches.append(
                patch("assessment.report_context._PRESET_PATH", preset_path)
            )
        if connection is not None:
            patches.append(
                patch(
                    "assessment.report_context.http.client.HTTPSConnection",
                    return_value=connection,
                )
            )
        for item in patches:
            item.start()
        try:
            with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                code = cli_main(args)
        finally:
            for item in reversed(patches):
                item.stop()
        return code, stdout.getvalue(), stderr.getvalue()

    def test_cli_formal_flags_cache_and_missing_registry_fallback(self):
        out = self.tmp / "out"
        base_args = [
            "--input", str(self.snapshot),
            "--formal-registry", str(self.registry),
            "--formal-as-of", EVAL_DATE,
            "--formal-scope", SCOPE,
            "--out", str(out),
        ]
        code, stdout, stderr = self.run_cli(base_args, preset_path=self.missing_preset)
        self.assertEqual(code, 0, stderr)
        payload = json.loads(stdout)
        self.assertEqual(payload["model_review"], {"status": "disabled"})
        report_dir = Path(payload["report_dir"])
        self.assertEqual(
            sorted(p.name for p in report_dir.iterdir()),
            ["input.json", "report.md", "result.json", "status.json"],
        )
        result = json.loads(Path(payload["files"]["result"]).read_text(encoding="utf-8"))
        self.assertEqual(result["formal_clause_context"]["status"], "available")
        self.assertEqual(
            result["formal_clause_context"]["clauses"][0]["clause_id"],
            "CL-TEST-CLI-APPROVED",
        )
        self.assertEqual(
            Path(payload["files"]["report_md"]).read_text(encoding="utf-8"),
            render_report_markdown(result),
        )
        self.assertIn("## 4. 正式条款检索", Path(payload["files"]["report_md"]).read_text(encoding="utf-8"))

        result_bytes = Path(payload["files"]["result"]).read_bytes()
        status_bytes = Path(payload["files"]["status"]).read_bytes()
        second_code, second_stdout, _ = self.run_cli(base_args, preset_path=self.missing_preset)
        self.assertEqual(second_code, 0)
        second = json.loads(second_stdout)
        self.assertTrue(second["reused"])
        self.assertEqual(second["assessment_id"], payload["assessment_id"])
        self.assertEqual(Path(second["files"]["result"]).read_bytes(), result_bytes)

        # Changing the explicit evaluation date creates a new report, never overwrites the old.
        changed_args = list(base_args)
        changed_args[changed_args.index(EVAL_DATE)] = "2020-01-01"
        changed_code, changed_stdout, _ = self.run_cli(changed_args, preset_path=self.missing_preset)
        self.assertEqual(changed_code, 0)
        changed = json.loads(changed_stdout)
        self.assertFalse(changed["reused"])
        self.assertNotEqual(changed["assessment_id"], payload["assessment_id"])
        changed_result = json.loads(Path(changed["files"]["result"]).read_text(encoding="utf-8"))
        self.assertEqual(changed_result["formal_clause_context"]["status"], "none_eligible")
        self.assertEqual(Path(payload["files"]["result"]).read_bytes(), result_bytes)
        self.assertEqual(Path(payload["files"]["status"]).read_bytes(), status_bytes)

        # Incomplete grouped flags fail closed without writing a report.
        out2 = self.tmp / "out-incomplete"
        code, _, stderr = self.run_cli(
            [
                "--input", str(self.snapshot),
                "--formal-as-of", EVAL_DATE,
                "--out", str(out2),
            ],
            preset_path=self.missing_preset,
        )
        self.assertEqual(code, 2)
        self.assertIn("incomplete_formal_clause_arguments", stderr)
        self.assertFalse(out2.exists())

        # Missing registry file still writes a valid report that discloses the gap.
        missing_out = self.tmp / "out-missing"
        code, stdout, stderr = self.run_cli(
            [
                "--input", str(self.snapshot),
                "--formal-registry", str(self.tmp / "missing.json"),
                "--formal-as-of", EVAL_DATE,
                "--formal-scope", SCOPE,
                "--out", str(missing_out),
            ],
            preset_path=self.missing_preset,
        )
        self.assertEqual(code, 0, stderr)
        missing = json.loads(stdout)
        missing_result = json.loads(Path(missing["files"]["result"]).read_text(encoding="utf-8"))
        self.assertEqual(
            missing_result["formal_clause_context"]["status"], "registry_unavailable"
        )
        self.assertEqual(missing_result["changes"], result["changes"])
        self.assertEqual(missing_result["observed_facts"], result["observed_facts"])

    def test_cli_candidate_sidecar_keeps_canonical_files_and_legacy_ranking_mode(self):
        out = self.tmp / "out"
        args = [
            "--input", str(self.snapshot),
            "--formal-registry", str(self.registry),
            "--formal-as-of", EVAL_DATE,
            "--formal-scope", SCOPE,
            "--out", str(out),
        ]
        code, stdout, stderr = self.run_cli(args, preset_path=self.missing_preset)
        self.assertEqual(code, 0, stderr)
        baseline = json.loads(stdout)
        result_bytes = Path(baseline["files"]["result"]).read_bytes()
        md_bytes = Path(baseline["files"]["report_md"]).read_bytes()

        preset = self.tmp / "preset.json"
        preset.write_text(
            json.dumps(
                {
                    "enabled": True,
                    "endpoint": "https://model.example.test/v1/chat/completions",
                    "model": "test-candidate-model",
                    "api_key_env": "ASSESSMENT_TEST_KEY",
                }
            ),
            encoding="utf-8",
        )
        env = dict(os.environ)
        env["ASSESSMENT_TEST_KEY"] = "not-a-real-key"
        connection = _FakeConnection(
            content={
                "candidates": [
                    {
                        "mechanism_id": "MECH-STRUCT-CRACK-01",
                        "support_slots": ["OBS-1", "CLAUSE-1"],
                        "counter_slots": ["GAP-1"],
                        "limitation": "仅为参考方向，需人工复核",
                        "verification_id": "V1",
                        "proposed_check": None,
                    }
                ]
            }
        )
        with patch.dict(os.environ, env, clear=False):
            code, stdout, stderr = self.run_cli(
                args, preset_path=preset, connection=connection
            )
        self.assertEqual(code, 0, stderr)
        payload = json.loads(stdout)
        self.assertTrue(payload["reused"])
        self.assertEqual(payload["model_review"]["status"], "available")
        self.assertEqual(payload["model_review"]["mode"], CANDIDATE_MODE)
        self.assertIn("model_review", payload["files"])
        self.assertIn("model_review_md", payload["files"])
        self.assertEqual(Path(payload["files"]["result"]).read_bytes(), result_bytes)
        self.assertEqual(Path(payload["files"]["report_md"]).read_bytes(), md_bytes)
        sidecar = json.loads(Path(payload["files"]["model_review"]).read_text(encoding="utf-8"))
        self.assertEqual(sidecar["assessment_id"], baseline["assessment_id"])
        self.assertFalse(sidecar["canonical_report_affected"])
        self.assertEqual(sidecar["candidates"][0]["mechanism_id"], "MECH-STRUCT-CRACK-01")
        markdown = Path(payload["files"]["model_review_md"]).read_text(encoding="utf-8")
        self.assertIn("模型候选解释", markdown)
        self.assertIn("CL-TEST-CLI-APPROVED", markdown)
        self.assertNotIn("模型候选解释", md_bytes.decode("utf-8"))
        self.assertNotIn("仅为参考方向", md_bytes.decode("utf-8"))

        # Legacy ranking mode remains available for compatibility.
        legacy_connection = _FakeConnection(
            content={
                "reference_ids": [json.loads(Path(baseline["files"]["result"]).read_text(encoding="utf-8"))["knowledge_references"]["citations"][0]["id"]],
                "action_numbers": [1],
            }
        )
        legacy_out = self.tmp / "out-legacy"
        with patch.dict(os.environ, env, clear=False):
            code, stdout, stderr = self.run_cli(
                [
                    "--input", str(self.snapshot),
                    "--model-mode", "ranking",
                    "--out", str(legacy_out),
                ],
                preset_path=preset,
                connection=legacy_connection,
            )
        self.assertEqual(code, 0, stderr)
        legacy = json.loads(stdout)
        self.assertEqual(legacy["model_review"]["status"], "available")
        self.assertIn("prioritized_actions", legacy["model_review"])
        self.assertNotIn("model_review_md", legacy["files"])
        self.assertTrue(Path(legacy["files"]["model_review"]).is_file())

        # Explicit --model-mode off never connects even when a preset exists.
        off_connection = _FakeConnection(content={"candidates": []})
        with patch.dict(os.environ, env, clear=False):
            code, stdout, _ = self.run_cli(
                ["--input", str(self.snapshot), "--model-mode", "off", "--out", str(self.tmp / "out-off")],
                preset_path=preset,
                connection=off_connection,
            )
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(stdout)["model_review"], {"status": "disabled"})
        self.assertEqual(off_connection.requests, [])


if __name__ == "__main__":
    unittest.main()
