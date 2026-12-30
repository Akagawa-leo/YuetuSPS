"""Deterministic evidence-gap rule tests."""

from __future__ import annotations

import copy
import unittest

from assessment.contracts import RULE_STATES, validate_request
from assessment.report import build_report
from assessment.tests.helpers import base_request, copy_request, fixture_trend_request


def run(req: dict):
    return build_report(validate_request(copy.deepcopy(req)))


class RuleTests(unittest.TestCase):
    def test_rules_cover_all_four_states(self):
        req = copy_request(base_request())
        req["observations"][1]["coverage"] = "right-right-partial"
        report, _ = run(req)
        states = {rule["state"] for rule in report["rule_results"]}
        self.assertEqual(states, set(RULE_STATES))
        for rule in report["rule_results"]:
            self.assertIn(rule["state"], RULE_STATES)
            self.assertTrue(rule["rule_id"].startswith("RULE-"))
            refs = rule["references"]
            self.assertTrue(all(ref["type"] in {"snapshot", "rule"} for ref in refs))

    def test_rules_only_reference_snapshot_builtin_rules_and_unverified_reference(self):
        report, _ = run(fixture_trend_request())
        self.assertEqual(
            {source["type"] for source in report["sources"]},
            {"snapshot", "rule_bundle", "reference_chain"},
        )
        for source in report["sources"]:
            self.assertNotIn("knowledge", source["ref"].lower())
            self.assertNotIn("clause", source["ref"].lower())
            if source["type"] == "reference_chain":
                self.assertTrue(source["reference_only"])
                self.assertTrue(source["non_engineering"])
                self.assertFalse(source["formal_citation"])
                self.assertEqual(source["source_ids"], ["SRC-AASHTO-DCRT-CH16-VIA-TUNNEL-DT2026"])
                self.assertTrue(source["chain_id"].startswith("FMEA-"))
                self.assertEqual(len(source["seed_content_hash"]), 64)

    def test_task_execution_rule_states(self):
        done_report, _ = run(fixture_trend_request())
        done_rules = [r for r in done_report["rule_results"] if r["rule_id"] == "RULE-TASK-EXECUTION"]
        self.assertEqual([r["state"] for r in done_rules], ["applicable_satisfied", "applicable_satisfied"])

        queued = copy_request(base_request())
        queued["tasks"][1]["state"] = "running"
        report, _ = run(queued)
        rule = next(
            r for r in report["rule_results"]
            if r["rule_id"] == "RULE-TASK-EXECUTION" and r.get("day") == "2026-01-03"
        )
        self.assertEqual(rule["state"], "applicable_not_satisfied")

        unknown = copy_request(base_request())
        unknown["tasks"] = [unknown["tasks"][0]]
        report, _ = run(unknown)
        rule = next(
            r for r in report["rule_results"]
            if r["rule_id"] == "RULE-TASK-EXECUTION" and r.get("day") == "2026-01-03"
        )
        self.assertEqual(rule["state"], "insufficient_evidence")

    def test_coverage_rule_unknown_is_insufficient(self):
        req = copy_request(base_request())
        req["observations"][1]["coverage"] = None
        report, _ = run(req)
        rule = next(r for r in report["rule_results"] if r["rule_id"] == "RULE-COVERAGE-COMPARABILITY")
        self.assertEqual(rule["state"], "insufficient_evidence")

    def test_crack_vs_water_primary_metric_rules(self):
        crack_report, _ = run(fixture_trend_request())
        crack_length = next(r for r in crack_report["rule_results"] if r["rule_id"] == "RULE-CRACK-LENGTH-MEASURED")
        crack_area = next(r for r in crack_report["rule_results"] if r["rule_id"] == "RULE-WATER-AREA-MEASURED")
        self.assertEqual(crack_length["state"], "applicable_satisfied")
        self.assertEqual(crack_area["state"], "not_applicable")

        water = copy_request(base_request())
        water["observations"][0].update(
            {"category": "seepage", "lengthMm": None, "areaCm2": 250.0, "area_error_cm2": 5.0}
        )
        water["observations"][1].update(
            {"category": "seepage", "lengthMm": None, "areaCm2": 260.0, "area_error_cm2": 5.0}
        )
        water_report, _ = run(water)
        length_rule = next(r for r in water_report["rule_results"] if r["rule_id"] == "RULE-CRACK-LENGTH-MEASURED")
        area_rule = next(r for r in water_report["rule_results"] if r["rule_id"] == "RULE-WATER-AREA-MEASURED")
        self.assertEqual(length_rule["state"], "not_applicable")
        self.assertEqual(area_rule["state"], "applicable_satisfied")
        area_change = next(c for c in water_report["changes"] if c["metric"] == "area")
        self.assertEqual(area_change["raw_delta"], 10.0)

        missing_area = copy_request(water)
        missing_area["observations"][1]["areaCm2"] = None
        report_missing, _ = run(missing_area)
        area_rule = next(r for r in report_missing["rule_results"] if r["rule_id"] == "RULE-WATER-AREA-MEASURED")
        self.assertEqual(area_rule["state"], "insufficient_evidence")
        self.assertIn("area_missing", {gap["code"] for gap in report_missing["missing_evidence"]})

    def test_calibration_rule_not_satisfied_on_mismatch(self):
        req = fixture_trend_request()
        req["observations"][1]["calibration_version"] = "CAL-2"
        report, _ = run(req)
        rule = next(r for r in report["rule_results"] if r["rule_id"] == "RULE-CALIBRATION-RECORDED")
        self.assertEqual(rule["state"], "applicable_not_satisfied")
        trend_rule = next(r for r in report["rule_results"] if r["rule_id"] == "RULE-TREND-INTERPRETATION")
        self.assertEqual(trend_rule["state"], "insufficient_evidence")

    def test_comparison_configuration_rule_requires_fixture(self):
        unmarked = fixture_trend_request(fixture=False)
        report, _ = run(unmarked)
        rule = next(r for r in report["rule_results"] if r["rule_id"] == "RULE-COMPARISON-CONFIGURED")
        self.assertEqual(rule["state"], "applicable_not_satisfied")
        trend_rule = next(r for r in report["rule_results"] if r["rule_id"] == "RULE-TREND-INTERPRETATION")
        self.assertEqual(trend_rule["state"], "applicable_not_satisfied")

        report_ok, _ = run(fixture_trend_request())
        rule_ok = next(r for r in report_ok["rule_results"] if r["rule_id"] == "RULE-COMPARISON-CONFIGURED")
        self.assertEqual(rule_ok["state"], "applicable_satisfied")
        trend_ok = next(r for r in report_ok["rule_results"] if r["rule_id"] == "RULE-TREND-INTERPRETATION")
        self.assertEqual(trend_ok["state"], "applicable_satisfied")

    def test_not_detected_rule_does_not_apply_to_executed_observation(self):
        report, _ = run(base_request())
        rules = [
            r for r in report["rule_results"]
            if r["rule_id"] == "RULE-NOT-DETECTED-CLAIM" and r.get("day") == "2026-01-03"
        ]
        self.assertEqual(rules[0]["state"], "not_applicable")


if __name__ == "__main__":
    unittest.main()
