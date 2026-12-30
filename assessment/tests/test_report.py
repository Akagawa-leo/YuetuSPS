"""Report/status shape and separation-of-concepts tests."""

from __future__ import annotations

import unittest

from assessment.contracts import REPORT_STATUSES, TASK_STATES, validate_request
from assessment.report import build_report
from assessment.tests.helpers import base_request, copy_request, fixture_trend_request, load_example


class ReportTests(unittest.TestCase):
    def test_required_report_fields(self):
        report, status = build_report(validate_request(fixture_trend_request()))
        required = {
            "assessment_id",
            "experiment_id",
            "archive_id",
            "observation_ids",
            "observed_facts",
            "changes",
            "rule_results",
            "candidate_causes",
            "missing_evidence",
            "followup_actions",
            "sources",
            "versions",
            "status",
        }
        self.assertTrue(required <= set(report))
        self.assertEqual(report["candidate_causes"], [])
        self.assertIn("candidate_causes_note", report)
        self.assertIn(report["status"], REPORT_STATUSES)
        self.assertIn(status["report_status"], REPORT_STATUSES)

    def test_task_state_and_report_status_are_separate(self):
        req = copy_request(base_request())
        req["observations"] = [req["observations"][0]]
        req["tasks"][1]["state"] = "queued"
        report, status = build_report(validate_request(req))
        self.assertEqual(report["status"], "partial")
        self.assertEqual(status["report_status"], "partial")
        self.assertEqual(status["task_state_summary"]["2026-01-03"], "not_completed")
        self.assertEqual(status["task_states"]["2026-01-03"][0]["state"], "queued")
        for entry in status["task_states"]["2026-01-03"]:
            self.assertIn(entry["state"], TASK_STATES)

    def test_examples_statuses(self):
        gap_report, gap_status = build_report(validate_request(load_example("snapshot_crack_gap.json")))
        self.assertEqual(gap_report["status"], "partial")
        self.assertEqual(gap_status["report_status"], "partial")
        length = next(c for c in gap_report["changes"] if c["metric"] == "length")
        self.assertIsNone(length["trend"])
        self.assertFalse(length["comparable"])
        self.assertEqual(length["status"], "raw_only_not_comparable")

        trend_report, _ = build_report(validate_request(load_example("snapshot_fixture_trend.json")))
        self.assertEqual(trend_report["status"], "complete")
        self.assertTrue(trend_report["fixture"])
        length = next(c for c in trend_report["changes"] if c["metric"] == "length")
        self.assertEqual(length["trend"], "increase")

        pending_report, _ = build_report(validate_request(load_example("snapshot_not_detected_and_review.json")))
        self.assertEqual(pending_report["status"], "needs_review")
        self.assertEqual(pending_report["day_findings"]["review"]["observation_status"], "not_detected")
        self.assertIn("pending_review", {g["code"] for g in pending_report["missing_evidence"]})

    def test_followup_actions_are_deterministic(self):
        req = copy_request(base_request())
        req["observations"][1]["lengthMm"] = None
        report, _ = build_report(validate_request(req))
        self.assertTrue(report["followup_actions"])
        self.assertTrue(any("补测裂缝长度" in action for action in report["followup_actions"]))
        report2, _ = build_report(validate_request(copy_request(req)))
        self.assertEqual(report["followup_actions"], report2["followup_actions"])


if __name__ == "__main__":
    unittest.main()
