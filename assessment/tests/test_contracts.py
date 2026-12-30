"""Contract and whitelist tests."""

from __future__ import annotations

import copy
import unittest

from assessment.contracts import (
    ContractError,
    assessment_id,
    input_hash,
    loads_strict,
    validate_report,
    validate_request,
    validate_status,
    versions,
)
from assessment.report import build_report
from assessment.tests.helpers import base_request, copy_request, fixture_trend_request


class ContractTests(unittest.TestCase):
    def test_valid_request_normalizes_and_preserves_nulls(self):
        req = copy_request(base_request())
        req["observations"][0]["widthMm"] = None
        req["observations"][0]["decision"] = 1
        req["observations"][0]["source"] = 1
        normalized = validate_request(req)
        obs = normalized["observations"][0]
        self.assertEqual(obs["decision"], "new")
        self.assertEqual(obs["source"], "inference")
        self.assertIsNone(obs["widthMm"])
        self.assertIsNone(obs["areaCm2"])
        self.assertIsNone(obs["missingReason"])

    def test_schema_version_required(self):
        req = copy_request(base_request())
        req["schema_version"] = "2.0"
        with self.assertRaises(ContractError) as ctx:
            validate_request(req)
        self.assertEqual(ctx.exception.code, "unsupported_schema_version")

    def test_unknown_root_field_rejected(self):
        req = copy_request(base_request())
        req["extra"] = 1
        with self.assertRaises(ContractError) as ctx:
            validate_request(req)
        self.assertEqual(ctx.exception.code, "unknown_field")

    def test_truth_fields_rejected_with_whitelist(self):
        injections = [
            ("truth", lambda r: r.__setitem__("truth", {"growth": 10})),
            ("sim_length_mm", lambda r: r["observations"][0].__setitem__("sim_length_mm", 10)),
            ("target", lambda r: r["tasks"][0].__setitem__("target", "C001")),
            ("evaluation", lambda r: r.__setitem__("evaluation", {"summary": 1})),
            ("summary", lambda r: r.__setitem__("summary", {"hit": 1})),
            ("hidden_parameters", lambda r: r.__setitem__("hidden_parameters", {"seed": 1})),
            ("onsetSec", lambda r: r["observations"][0].__setitem__("onsetSec", 0)),
            ("unknown_nested", lambda r: r.__setitem__("comparison", {"tolerance_length_mm": 1, "truth": 2})),
        ]
        for name, mutate in injections:
            with self.subTest(name=name):
                req = copy_request(fixture_trend_request())
                mutate(req)
                with self.assertRaises(ContractError) as ctx:
                    validate_request(req)
                self.assertIn(ctx.exception.code, {"forbidden_field", "unknown_field"})
                if name in {"truth", "sim_length_mm", "target", "evaluation", "summary", "hidden_parameters", "onsetSec"}:
                    self.assertEqual(ctx.exception.code, "forbidden_field")

    def test_unknown_observation_field_rejected(self):
        req = copy_request(base_request())
        req["observations"][0]["unexpected"] = True
        with self.assertRaises(ContractError) as ctx:
            validate_request(req)
        self.assertEqual(ctx.exception.code, "unknown_field")

    def test_sample_source_rejected(self):
        for source in (0, "sample"):
            req = copy_request(base_request())
            req["observations"][0]["source"] = source
            with self.assertRaises(ContractError) as ctx:
                validate_request(req)
            self.assertEqual(ctx.exception.code, "invalid_source")

    def test_archive_mismatch_rejected(self):
        req = copy_request(base_request())
        req["observations"][1]["archive"] = "A-other"
        with self.assertRaises(ContractError) as ctx:
            validate_request(req)
        self.assertEqual(ctx.exception.code, "archive_mismatch")

    def test_review_archive_must_be_null_and_pending_allowed(self):
        req = copy_request(base_request())
        req["observations"].append(
            {
                "id": "obs-pending",
                "task": "T-2026-01-03",
                "day": "2026-01-03",
                "capturedSec": 1500.0,
                "camera": "right",
                "category": "crack",
                "archive": None,
                "decision": "review",
                "source": "inference",
                "coverage": "right-right",
                "lengthMm": None,
            }
        )
        normalized = validate_request(req)
        self.assertEqual(normalized["observations"][-1]["decision"], "review")
        self.assertIsNone(normalized["observations"][-1]["archive"])

        bad = copy_request(req)
        bad["observations"][-1]["archive"] = "A-demo-001"
        with self.assertRaises(ContractError) as ctx:
            validate_request(bad)
        self.assertEqual(ctx.exception.code, "review_archive_not_null")

    def test_active_archive_required(self):
        req = copy_request(base_request())
        req["observations"][0]["archive"] = None
        with self.assertRaises(ContractError) as ctx:
            validate_request(req)
        self.assertEqual(ctx.exception.code, "missing_archive")

    def test_days_validated_and_in_scope(self):
        req = copy_request(base_request())
        req["baseline_day"] = "2026-01-03"
        req["review_day"] = "2026-01-02"
        with self.assertRaises(ContractError) as ctx:
            validate_request(req)
        self.assertEqual(ctx.exception.code, "invalid_day_order")

        req = copy_request(base_request())
        req["observations"][0]["day"] = "2026-01-01"
        with self.assertRaises(ContractError) as ctx:
            validate_request(req)
        self.assertEqual(ctx.exception.code, "day_out_of_scope")

        req = copy_request(base_request())
        req["tasks"][0]["day"] = "2026-02-30"
        with self.assertRaises(ContractError) as ctx:
            validate_request(req)
        self.assertEqual(ctx.exception.code, "invalid_day")

    def test_numeric_types_strict_and_bool_rejected(self):
        req = copy_request(base_request())
        req["observations"][0]["lengthMm"] = True
        with self.assertRaises(ContractError) as ctx:
            validate_request(req)
        self.assertEqual(ctx.exception.code, "invalid_type")

        req = copy_request(base_request())
        req["observations"][0]["lengthMm"] = -1
        with self.assertRaises(ContractError) as ctx:
            validate_request(req)
        self.assertEqual(ctx.exception.code, "out_of_range")

        with self.assertRaises(ContractError) as ctx:
            loads_strict('{"x": NaN}')
        self.assertEqual(ctx.exception.code, "invalid_json_constant")

        with self.assertRaises(ContractError) as ctx:
            loads_strict('{"x": 1, "x": 2}')
        self.assertEqual(ctx.exception.code, "duplicate_json_key")

    def test_photo_reference_must_be_inside_archive_layout(self):
        bad_refs = ["../x/photo.png", "/abs/photo.png", "obs-a/../../photo.png", "other/photo.png", "obs-a/image.png"]
        for ref in bad_refs:
            with self.subTest(ref=ref):
                req = copy_request(base_request())
                req["observations"][0]["photo"] = ref
                with self.assertRaises(ContractError) as ctx:
                    validate_request(req)
                self.assertEqual(ctx.exception.code, "invalid_photo_ref")

    def test_decision_and_state_enums(self):
        req = copy_request(base_request())
        req["tasks"][0]["state"] = "skipped"
        with self.assertRaises(ContractError):
            validate_request(req)
        req = copy_request(base_request())
        req["observations"][0]["decision"] = "maybe"
        with self.assertRaises(ContractError):
            validate_request(req)

    def test_assessment_id_deterministic(self):
        req = validate_request(base_request())
        again = validate_request(copy_request(base_request()))
        self.assertEqual(assessment_id(req), assessment_id(again))
        self.assertEqual(input_hash(req), input_hash(again))
        changed = copy_request(base_request())
        changed["observations"][1]["lengthMm"] = 1011.0
        self.assertNotEqual(assessment_id(req), assessment_id(validate_request(changed)))
        meta_a = {
            "status": "loaded",
            "schema_version": "1.0.0",
            "content_hash": "a" * 64,
            "chain_ids": ["FMEA-CRACK-CONC-STRUCT-01"],
            "seed_kind": "reference_knowledge_seed",
        }
        meta_b = dict(meta_a, content_hash="b" * 64)
        self.assertNotEqual(assessment_id(req, meta_a), assessment_id(req, meta_b))

    def test_report_and_status_validation(self):
        report, status = build_report(validate_request(fixture_trend_request()))
        validate_report(report)
        validate_status(status)
        self.assertEqual(report["status"], "complete")
        self.assertEqual(status["report_status"], "complete")
        self.assertEqual(status["task_state_summary"]["2026-01-02"], "done")

        broken = copy.deepcopy(report)
        broken["status"] = "done"
        with self.assertRaises(ContractError):
            validate_report(broken)

        broken_status = copy.deepcopy(status)
        broken_status["task_states"]["2026-01-02"][0]["state"] = "unknown"
        with self.assertRaises(ContractError):
            validate_status(broken_status)

        self.assertEqual(report["versions"]["engine"], versions()["engine"])
        self.assertEqual(report["versions"]["contract"], versions()["contract"])
        self.assertEqual(report["versions"]["rules"], versions()["rules"])
        self.assertEqual(report["versions"]["reference_seed"]["status"], "loaded")


if __name__ == "__main__":
    unittest.main()
