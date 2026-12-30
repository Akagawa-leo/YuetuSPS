"""Unverified FMEA reference-seed integration and cache-key tests."""

from __future__ import annotations

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from assessment.contracts import ContractError, validate_report, validate_request
from assessment.references import DEFAULT_SEED_PATH, load_reference_seed
from assessment.report import build_report
from assessment.tests.helpers import REPO_ROOT, base_request, copy_request, fixture_trend_request


def run_cli(*args: str):
    return subprocess.run(
        [sys.executable, "-m", "assessment.cli", *args],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
    )


class ReferenceSeedTests(unittest.TestCase):
    def test_default_seed_loads_curated_chains_as_unverified_reference(self):
        reference = load_reference_seed()
        self.assertEqual(reference["status"], "loaded")
        self.assertEqual(
            reference["available_chain_ids"],
            ["FMEA-CRACK-CONC-STRUCT-01", "FMEA-LEAK-CONC-CRACK-01"],
        )
        self.assertEqual(
            reference["source_ids"],
            ["SRC-AASHTO-DCRT-CH16-VIA-TUNNEL-DT2026"],
        )
        self.assertTrue(reference["usage_policy"]["reference_only"])
        self.assertTrue(reference["usage_policy"]["non_engineering"])
        self.assertFalse(reference["usage_policy"]["contains_rating_thresholds"])
        self.assertFalse(reference["usage_policy"]["contains_formal_clauses"])
        self.assertEqual(len(reference["content_hash"]), 64)
        self.assertEqual(reference["meta"]["status"], "loaded")
        self.assertEqual(reference["meta"]["content_hash"], reference["content_hash"])

    def test_crack_report_integrates_reference_gaps_and_followups_without_causes(self):
        report, status = build_report(validate_request(fixture_trend_request()))
        self.assertEqual(report["status"], "complete")
        self.assertEqual(status["report_status"], "complete")
        self.assertEqual(report["candidate_causes"], [])
        self.assertEqual(report["reference_seed"]["status"], "loaded")
        self.assertEqual(
            report["reference_seed"]["used_chain_ids"],
            ["FMEA-CRACK-CONC-STRUCT-01"],
        )
        self.assertEqual(
            [ctx["chain_id"] for ctx in report["reference_context"]],
            ["FMEA-CRACK-CONC-STRUCT-01"],
        )
        context = report["reference_context"][0]
        self.assertTrue(context["reference_only"])
        self.assertTrue(context["non_engineering"])
        self.assertFalse(context["formal_citation"])
        self.assertFalse(context["rating_assigned"])
        self.assertFalse(context["confirmed_cause"])
        self.assertEqual(
            context["source_ids"], ["SRC-AASHTO-DCRT-CH16-VIA-TUNNEL-DT2026"]
        )
        self.assertFalse(context["unverified_reference_background"]["confirmed_cause"])
        self.assertEqual(
            context["unverified_reference_background"]["status"],
            "unverified_reference_background_not_confirmed_cause",
        )
        intervention = context["intervention_reference"]
        self.assertTrue(intervention["not_auto_recommended"])
        self.assertFalse(intervention["auto_repair"])

        sources = [s for s in report["sources"] if s["type"] == "reference_chain"]
        self.assertEqual(len(sources), 1)
        self.assertEqual(sources[0]["chain_id"], "FMEA-CRACK-CONC-STRUCT-01")
        self.assertEqual(sources[0]["source_ids"], ["SRC-AASHTO-DCRT-CH16-VIA-TUNNEL-DT2026"])
        self.assertFalse(sources[0]["formal_citation"])
        self.assertTrue(sources[0]["reference_only"])
        self.assertTrue(sources[0]["non_engineering"])

        reference_gaps = [
            gap for gap in report["missing_evidence"] if gap["code"] == "reference_evidence_gap"
        ]
        self.assertTrue(reference_gaps)
        self.assertTrue(all(gap["blocking"] is False for gap in reference_gaps))
        self.assertTrue(
            all(gap["chain_id"] == "FMEA-CRACK-CONC-STRUCT-01" for gap in reference_gaps)
        )
        self.assertTrue(
            all(gap["source_ids"] == context["source_ids"] for gap in reference_gaps)
        )
        self.assertTrue(
            all(gap["unverified_reference"] is True for gap in reference_gaps)
        )
        indicator_ids = {gap["indicator_id"] for gap in reference_gaps}
        self.assertEqual(
            indicator_ids,
            {"IND-CRACK-MOVEMENT-01", "IND-CRACK-TYPE-01"},
        )
        self.assertTrue(
            any(
                "FMEA-CRACK-CONC-STRUCT-01" in action
                and "SRC-AASHTO-DCRT-CH16-VIA-TUNNEL-DT2026" in action
                and "未验证参考" in action
                for action in report["followup_actions"]
            )
        )

    def test_water_report_uses_leak_chain_and_width_evidence_presence(self):
        req = copy_request(base_request())
        req["observations"][0].update(
            {
                "category": "seepage",
                "lengthMm": None,
                "widthMm": None,
                "areaCm2": 250.0,
                "area_error_cm2": 5.0,
            }
        )
        req["observations"][1].update(
            {
                "category": "seepage",
                "lengthMm": None,
                "widthMm": None,
                "areaCm2": 260.0,
                "area_error_cm2": 5.0,
            }
        )
        report, _ = build_report(validate_request(req))
        self.assertEqual(
            [ctx["chain_id"] for ctx in report["reference_context"]],
            ["FMEA-LEAK-CONC-CRACK-01"],
        )
        gaps = [g for g in report["missing_evidence"] if g["code"] == "reference_evidence_gap"]
        gap_indicators = {g["indicator_id"] for g in gaps}
        self.assertIn("IND-LEAK-CRACK-WIDTH-01", gap_indicators)
        self.assertIn("IND-LEAK-MOIST-STATE-01", gap_indicators)
        self.assertIn("IND-LEAK-FLOW-RATE-01", gap_indicators)
        self.assertIn("IND-LEAK-JOINT-MOVEMENT-01", gap_indicators)

        # When width is recorded on both active observations, that indicator has
        # no reference evidence gap but remains traceable in context.
        with_width = copy_request(req)
        with_width["observations"][0]["widthMm"] = 1.0
        with_width["observations"][1]["widthMm"] = 1.1
        report_width, _ = build_report(validate_request(with_width))
        width_context = next(
            indicator
            for indicator in report_width["reference_context"][0]["indicators"]
            if indicator["indicator_id"] == "IND-LEAK-CRACK-WIDTH-01"
        )
        self.assertEqual(width_context["evidence_status"], "recorded_in_snapshot")
        width_gaps = [
            g
            for g in report_width["missing_evidence"]
            if g["code"] == "reference_evidence_gap"
            and g.get("indicator_id") == "IND-LEAK-CRACK-WIDTH-01"
        ]
        self.assertEqual(width_gaps, [])

    def test_seed_policy_and_forbidden_content_fail_closed(self):
        def mutate(mutator):
            seed = json.loads(DEFAULT_SEED_PATH.read_text(encoding="utf-8"))
            mutator(seed)
            return seed

        cases = {
            "thresholds": lambda seed: seed["chains"][0].__setitem__("thresholds", [1]),
            "threshold": lambda seed: seed["chains"][0].__setitem__("threshold", 1),
            "rating": lambda seed: seed["chains"][0].__setitem__("rating", "A"),
            "reference_only": lambda seed: seed["usage_policy"].__setitem__("reference_only", False),
            "non_engineering": lambda seed: seed["chains"][0].__setitem__("non_engineering", False),
            "formal_clauses": lambda seed: seed["usage_policy"].__setitem__("contains_formal_clauses", True),
            "auto_repair": lambda seed: seed["chains"][0]["intervention_reference"].__setitem__(
                "not_auto_recommended", False
            ),
            "grading": lambda seed: seed["chains"][0]["defect"].__setitem__("grading", "A"),
        }
        for name, mutator in cases.items():
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "seed.json"
                path.write_text(json.dumps(mutate(mutator), ensure_ascii=False), encoding="utf-8")
                with self.assertRaises(ContractError) as ctx:
                    load_reference_seed(path, explicit=True)
                self.assertEqual(ctx.exception.code, "invalid_reference_seed")

    def test_missing_seed_fallback_and_explicit_missing_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "missing.json"
            fallback = load_reference_seed(missing, explicit=False)
            self.assertEqual(fallback["status"], "unavailable")
            report, status = build_report(
                validate_request(fixture_trend_request()), reference=fallback
            )
            self.assertEqual(report["status"], "complete")
            self.assertEqual(status["report_status"], "complete")
            self.assertEqual(report["reference_seed"]["status"], "unavailable")
            self.assertEqual(report["reference_context"], [])
            self.assertIn(
                "reference_seed_unavailable",
                {gap["code"] for gap in report["missing_evidence"]},
            )
            self.assertEqual(
                report["versions"]["reference_seed"]["status"], "unavailable"
            )
            with self.assertRaises(ContractError) as ctx:
                load_reference_seed(missing, explicit=True)
            self.assertEqual(ctx.exception.code, "reference_seed_missing")

    def test_validate_report_rejects_formal_citation_or_auto_repair_flags(self):
        report, _ = build_report(validate_request(fixture_trend_request()))
        bad_citation = copy.deepcopy(report)
        bad_citation["reference_context"][0]["formal_citation"] = True
        with self.assertRaises(ContractError):
            validate_report(bad_citation)

        bad_repair = copy.deepcopy(report)
        bad_repair["reference_context"][0]["intervention_reference"]["auto_repair"] = True
        with self.assertRaises(ContractError):
            validate_report(bad_repair)

        bad_source = copy.deepcopy(report)
        bad_source["sources"][-1]["formal_citation"] = True
        with self.assertRaises(ContractError):
            validate_report(bad_source)


class ReferenceCliTests(unittest.TestCase):
    def test_cli_report_contains_traceable_reference_and_reuses_same_seed(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            args = (
                "--input",
                str(REPO_ROOT / "assessment" / "examples" / "snapshot_fixture_trend.json"),
                "--out",
                str(out),
            )
            first = run_cli(*args)
            self.assertEqual(first.returncode, 0, first.stderr)
            payload1 = json.loads(first.stdout)
            self.assertFalse(payload1["reused"])
            self.assertEqual(payload1["reference_seed"]["status"], "loaded")
            report_dir = Path(payload1["report_dir"])
            result = json.loads((report_dir / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(
                [ctx["chain_id"] for ctx in result["reference_context"]],
                ["FMEA-CRACK-CONC-STRUCT-01"],
            )
            self.assertEqual(
                result["reference_context"][0]["source_ids"],
                ["SRC-AASHTO-DCRT-CH16-VIA-TUNNEL-DT2026"],
            )
            self.assertEqual(result["candidate_causes"], [])
            self.assertIn(
                "reference_evidence_gap",
                {gap["code"] for gap in result["missing_evidence"]},
            )
            self.assertEqual(result["status"], "complete")

            second = run_cli(*args)
            self.assertEqual(second.returncode, 0, second.stderr)
            payload2 = json.loads(second.stdout)
            self.assertTrue(payload2["reused"])
            self.assertEqual(payload2["assessment_id"], payload1["assessment_id"])

    def test_seed_content_change_invalidates_cache_key_and_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            seed_path = Path(tmp) / "seed.json"
            seed = json.loads(DEFAULT_SEED_PATH.read_text(encoding="utf-8"))
            seed_path.write_text(json.dumps(seed, ensure_ascii=False), encoding="utf-8")
            out = Path(tmp) / "out"
            args = (
                "--reference-seed",
                str(seed_path),
                "--input",
                str(REPO_ROOT / "assessment" / "examples" / "snapshot_fixture_trend.json"),
                "--out",
                str(out),
            )
            first = run_cli(*args)
            self.assertEqual(first.returncode, 0, first.stderr)
            payload1 = json.loads(first.stdout)
            hash1 = payload1["reference_seed"]["content_hash"]
            self.assertFalse(payload1["reused"])

            # Semantic content change while schema_version stays the same.
            seed["chains"][0]["mechanism"]["summary_zh"] = "CHANGED-REFERENCE-TEXT-FOR-CACHE-TEST"
            seed_path.write_text(json.dumps(seed, ensure_ascii=False), encoding="utf-8")
            second = run_cli(*args)
            self.assertEqual(second.returncode, 0, second.stderr)
            payload2 = json.loads(second.stdout)
            hash2 = payload2["reference_seed"]["content_hash"]
            self.assertNotEqual(hash1, hash2)
            self.assertNotEqual(payload1["assessment_id"], payload2["assessment_id"])
            self.assertFalse(payload2["reused"])
            self.assertNotEqual(payload1["report_dir"], payload2["report_dir"])
            self.assertTrue(Path(payload1["report_dir"]).is_dir())  # old report retained
            result2 = json.loads(
                (Path(payload2["report_dir"]) / "result.json").read_text(encoding="utf-8")
            )
            self.assertEqual(
                result2["reference_context"][0]["mechanism"]["summary_zh"],
                "CHANGED-REFERENCE-TEXT-FOR-CACHE-TEST",
            )
            self.assertEqual(result2["versions"]["reference_seed"]["content_hash"], hash2)

            third = run_cli(*args)
            self.assertEqual(third.returncode, 0, third.stderr)
            payload3 = json.loads(third.stdout)
            self.assertTrue(payload3["reused"])
            self.assertEqual(payload3["assessment_id"], payload2["assessment_id"])

    def test_cli_invalid_seed_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            seed = json.loads(DEFAULT_SEED_PATH.read_text(encoding="utf-8"))
            seed["chains"][0]["rating"] = "A"
            seed_path = Path(tmp) / "bad-seed.json"
            seed_path.write_text(json.dumps(seed, ensure_ascii=False), encoding="utf-8")
            out = Path(tmp) / "out"
            result = run_cli(
                "--reference-seed",
                str(seed_path),
                "--input",
                str(REPO_ROOT / "assessment" / "examples" / "snapshot_fixture_trend.json"),
                "--out",
                str(out),
            )
            self.assertEqual(result.returncode, 2)
            self.assertEqual(json.loads(result.stderr)["error"], "invalid_reference_seed")
            self.assertFalse(out.exists())


if __name__ == "__main__":
    unittest.main()
