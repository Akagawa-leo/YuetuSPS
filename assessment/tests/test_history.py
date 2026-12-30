"""History association, coverage, raw-delta guards and trend tests."""

from __future__ import annotations

import copy
import unittest

from assessment.contracts import validate_request
from assessment.history import coverage_state, infer_wall
from assessment.report import build_report
from assessment.tests.helpers import base_observation, base_request, copy_request, fixture_trend_request


def run(req: dict):
    return build_report(validate_request(copy.deepcopy(req)))


def change_for(report: dict, metric: str) -> dict:
    return next(item for item in report["changes"] if item["metric"] == metric)


def gap_codes(report: dict) -> set[str]:
    return {gap["code"] for gap in report["missing_evidence"]}


class HistoryTests(unittest.TestCase):
    def test_same_mileage_different_wall_not_merged(self):
        req = copy_request(base_request())
        req["observations"][0].update(
            {"camera": "left", "wall": "left", "coverage": "left-left", "xM": -6.0}
        )
        req["observations"][1].update(
            {"camera": "right", "wall": "right", "coverage": "right-right", "xM": 6.0}
        )
        report, status = run(req)
        assoc_rule = next(r for r in report["rule_results"] if r["rule_id"] == "RULE-ARCHIVE-ASSOCIATION")
        self.assertEqual(assoc_rule["state"], "applicable_not_satisfied")
        self.assertIn("wall_mismatch", assoc_rule["evidence"]["reasons"])
        self.assertIn("camera_mismatch", assoc_rule["evidence"]["reasons"])
        self.assertEqual(report["status"], "needs_review")
        self.assertEqual(status["report_status"], "needs_review")
        length_change = change_for(report, "length")
        self.assertIsNone(length_change["raw_delta"])
        self.assertIsNone(length_change["trend"])
        self.assertFalse(length_change["comparable"])

    def test_same_wall_different_mileage_position_conflict_pauses(self):
        req = copy_request(base_request())
        req["observations"][1]["zM"] = 20.0
        report, _ = run(req)
        assoc_rule = next(r for r in report["rule_results"] if r["rule_id"] == "RULE-ARCHIVE-ASSOCIATION")
        self.assertEqual(assoc_rule["state"], "applicable_not_satisfied")
        self.assertIn("position_conflict", assoc_rule["evidence"]["reasons"])
        self.assertEqual(report["status"], "needs_review")
        self.assertIsNone(change_for(report, "length")["raw_delta"])

    def test_wall_inference_unknown_fails_closed(self):
        obs = base_observation(
            "obs-x", "2026-01-02", wall=None, coverage=None, xM=None, camera="front"
        )
        self.assertEqual(infer_wall(obs), "unknown")
        req = copy_request(base_request())
        req["observations"][0] = base_observation(
            "obs-base", "2026-01-02", wall=None, coverage=None, xM=None, camera="front"
        )
        req["observations"][1] = base_observation(
            "obs-review", "2026-01-03", wall=None, coverage=None, xM=None, camera="front"
        )
        report, _ = run(req)
        self.assertIn("wall_unknown", gap_codes(report))
        self.assertIsNone(change_for(report, "length")["raw_delta"])
        self.assertEqual(report["status"], "partial")

    def test_multiple_observations_same_day_needs_review(self):
        req = copy_request(base_request())
        req["observations"].append(
            base_observation("obs-base-2", "2026-01-02", decision="matched")
        )
        report, _ = run(req)
        self.assertEqual(report["status"], "needs_review")
        self.assertIn("archive_association_paused", gap_codes(report))
        self.assertIsNone(change_for(report, "length")["raw_delta"])

    def test_same_stop_multiple_photos_counts_once(self):
        req = copy_request(base_request())
        req["observations"].append(
            base_observation(
                "obs-base-2",
                "2026-01-02",
                decision="matched",
                camera="front",
                stop_id="stop-1",
                lengthMm=990.0,
            )
        )
        report, _ = run(req)
        counts = report["event_counts"]["baseline"]
        self.assertEqual(counts["observation_count"], 2)
        self.assertEqual(counts["stop_event_count"], 1)
        self.assertEqual(counts["events"][0]["observation_ids"], ["obs-base", "obs-base-2"])
        self.assertEqual(report["status"], "needs_review")

    def test_different_stop_ids_are_separate_events(self):
        req = copy_request(base_request())
        req["observations"][1]["stop_id"] = "stop-other"
        report, _ = run(req)
        self.assertEqual(report["event_counts"]["total_stop_event_count"], 2)

    def test_partial_coverage_gives_raw_delta_only_not_trend(self):
        req = copy_request(base_request())
        req["observations"][1]["coverage"] = "right-right-partial"
        report, status = run(req)
        change = change_for(report, "length")
        self.assertEqual(change["raw_delta"], 10.0)
        self.assertTrue(change["raw_delta_allowed"])
        self.assertFalse(change["comparable"])
        self.assertIsNone(change["trend"])
        self.assertEqual(change["status"], "raw_only_not_comparable")
        self.assertIn("coverage_partial", change["trend_reasons"])
        self.assertIn("coverage_mismatch", change["trend_reasons"])
        self.assertIn("不判定增长或稳定", change["note"])
        self.assertEqual(report["status"], "partial")
        self.assertEqual(status["report_status"], "partial")

    def test_unknown_coverage_blocks_raw_delta(self):
        req = copy_request(base_request())
        req["observations"][1]["coverage"] = None
        report, _ = run(req)
        change = change_for(report, "length")
        self.assertEqual(coverage_state({"coverage": None}), "unknown")
        self.assertIsNone(change["raw_delta"])
        self.assertIsNone(change["trend"])
        self.assertEqual(change["status"], "not_comparable")
        self.assertIn("coverage_unknown", change["trend_reasons"])
        self.assertIn("coverage_unknown", gap_codes(report))

    def test_missing_length_classified_separately(self):
        req = copy_request(base_request())
        req["observations"][1]["lengthMm"] = None
        report, _ = run(req)
        change = change_for(report, "length")
        self.assertEqual(change["status"], "insufficient_measurements")
        self.assertIsNone(change["raw_delta"])
        self.assertIsNone(change["trend"])
        self.assertIn("length_missing", gap_codes(report))
        self.assertEqual(report["status"], "partial")

    def test_unconfigured_comparison_only_raw_delta(self):
        report, _ = run(base_request())
        change = change_for(report, "length")
        self.assertEqual(change["raw_delta"], 10.0)
        self.assertTrue(change["comparable"])
        self.assertIsNone(change["trend"])
        self.assertEqual(change["status"], "raw_only_unconfigured")
        self.assertIn("fixture_not_marked", change["trend_reasons"])
        self.assertIn("tolerance_not_configured", change["trend_reasons"])
        self.assertIn("trend_conditions_not_configured", gap_codes(report))
        self.assertEqual(report["status"], "partial")

    def test_fixture_configured_trend_increase_stable_decrease(self):
        report, status = run(fixture_trend_request())
        length_change = change_for(report, "length")
        width_change = change_for(report, "width")
        self.assertEqual(length_change["trend"], "increase")
        self.assertEqual(length_change["status"], "trend_fixture_configured")
        self.assertEqual(length_change["trend_basis"]["type"], "fixture_configured_tolerance")
        self.assertTrue(length_change["trend_basis"]["fixture"])
        self.assertEqual(width_change["trend"], "stable")
        self.assertEqual(report["status"], "complete")
        self.assertEqual(status["report_status"], "complete")
        self.assertTrue(report["fixture"])
        self.assertTrue(any("fixture" in note for note in report["notes"]))

        boundary = fixture_trend_request()
        boundary["observations"][1]["lengthMm"] = 1005.0
        boundary_report, _ = run(boundary)
        self.assertEqual(change_for(boundary_report, "length")["trend"], "stable")

        decrease = fixture_trend_request()
        decrease["observations"][1]["lengthMm"] = 900.0
        decrease_report, _ = run(decrease)
        change = change_for(decrease_report, "length")
        self.assertEqual(change["trend"], "decrease")
        self.assertIn("不代表病害已修复", change["note"])

    def test_trend_requires_fixture_marker(self):
        req = fixture_trend_request(fixture=False)
        report, _ = run(req)
        change = change_for(report, "length")
        self.assertTrue(change["comparable"])
        self.assertIsNone(change["trend"])
        self.assertIn("fixture_not_marked", change["trend_reasons"])
        self.assertEqual(report["status"], "partial")

    def test_trend_requires_known_equal_calibration(self):
        unknown = fixture_trend_request()
        unknown["observations"][0]["calibration_version"] = None
        report, _ = run(unknown)
        self.assertIsNone(change_for(report, "length")["trend"])
        self.assertIn("calibration_unknown", gap_codes(report))

        mismatch = fixture_trend_request()
        mismatch["observations"][1]["calibration_version"] = "CAL-2"
        report_mismatch, _ = run(mismatch)
        self.assertIsNone(change_for(report_mismatch, "length")["trend"])
        self.assertIn("calibration_mismatch", gap_codes(report_mismatch))
        self.assertIn("calibration_mismatch", change_for(report_mismatch, "length")["trend_reasons"])

        wrong_comparison = fixture_trend_request()
        wrong_comparison["comparison"]["calibration_id"] = "CAL-OTHER"
        report_wrong, _ = run(wrong_comparison)
        self.assertIsNone(change_for(report_wrong, "length")["trend"])
        self.assertIn("comparison_calibration_mismatch", change_for(report_wrong, "length")["trend_reasons"])

    def test_camera_status_invalid_blocks_comparison(self):
        req = copy_request(base_request())
        req["observations"][1]["camera_status"] = "failed"
        report, _ = run(req)
        change = change_for(report, "length")
        self.assertIsNone(change["raw_delta"])
        self.assertIsNone(change["trend"])
        self.assertIn("camera_status_invalid", gap_codes(report))
        self.assertEqual(report["status"], "partial")

    def test_photo_missing_is_blocking_gap(self):
        req = copy_request(base_request())
        req["observations"][0]["photo"] = None
        report, _ = run(req)
        self.assertIn("photo_reference_missing", gap_codes(report))
        self.assertEqual(report["status"], "partial")

    def test_pending_review_not_used_as_history_fact(self):
        req = copy_request(base_request())
        req["observations"][1].update({"decision": "review", "archive": None})
        report, _ = run(req)
        self.assertEqual(len(report["pending_review"]), 1)
        self.assertEqual(report["pending_review"][0]["id"], "obs-review")
        self.assertEqual(report["observation_ids"], ["obs-base"])
        self.assertNotIn("obs-review", [fact["id"] for fact in report["observed_facts"]])
        self.assertIn("pending_review", gap_codes(report))
        self.assertEqual(report["status"], "needs_review")
        pending_rule = next(r for r in report["rule_results"] if r["rule_id"] == "RULE-PENDING-REVIEW")
        self.assertEqual(pending_rule["state"], "applicable_not_satisfied")

    def test_not_detected_distinguished_from_unexecuted_and_unverified(self):
        # Verified not detected: done task + confirmed coverage + valid detection.
        req = copy_request(base_request())
        req["observations"] = [req["observations"][0]]
        report, _ = run(req)
        self.assertEqual(report["day_findings"]["review"]["observation_status"], "not_detected")
        not_detected_rule = next(
            r for r in report["rule_results"]
            if r["rule_id"] == "RULE-NOT-DETECTED-CLAIM" and r.get("day") == "2026-01-03"
        )
        self.assertEqual(not_detected_rule["state"], "applicable_satisfied")
        self.assertEqual(report["status"], "partial")  # no review comparison observation

        # Done but coverage/detection unconfirmed: cannot write not detected.
        unverified = copy_request(base_request())
        unverified["observations"] = [unverified["observations"][0]]
        unverified["tasks"][1]["coverage_evidence"] = None
        report_unverified, _ = run(unverified)
        self.assertEqual(report_unverified["day_findings"]["review"]["observation_status"], "not_detected_unverified")
        self.assertIn("not_detected_unverified", gap_codes(report_unverified))
        rule = next(
            r for r in report_unverified["rule_results"]
            if r["rule_id"] == "RULE-NOT-DETECTED-CLAIM" and r.get("day") == "2026-01-03"
        )
        self.assertEqual(rule["state"], "insufficient_evidence")

        # Task queued: not executed, not "not detected".
        not_run = copy_request(base_request())
        not_run["observations"] = [not_run["observations"][0]]
        not_run["tasks"][1]["state"] = "queued"
        report_not_run, status_not_run = run(not_run)
        self.assertEqual(report_not_run["day_findings"]["review"]["execution"], "not_completed")
        self.assertEqual(report_not_run["day_findings"]["review"]["observation_status"], "not_executed")
        self.assertIn("task_not_completed", gap_codes(report_not_run))
        self.assertEqual(status_not_run["task_state_summary"]["2026-01-03"], "not_completed")
        rule = next(
            r for r in report_not_run["rule_results"]
            if r["rule_id"] == "RULE-NOT-DETECTED-CLAIM" and r.get("day") == "2026-01-03"
        )
        self.assertEqual(rule["state"], "not_applicable")

        # Task failed.
        failed = copy_request(base_request())
        failed["observations"] = [failed["observations"][0]]
        failed["tasks"][1]["state"] = "failed"
        report_failed, status_failed = run(failed)
        self.assertEqual(report_failed["day_findings"]["review"]["observation_status"], "task_failed")
        self.assertEqual(status_failed["task_state_summary"]["2026-01-03"], "failed")
        self.assertIn("task_failed", gap_codes(report_failed))

        # No task record at all: task state unknown.
        unknown = copy_request(base_request())
        unknown["tasks"] = [unknown["tasks"][0]]
        unknown["observations"] = [unknown["observations"][0]]
        report_unknown, status_unknown = run(unknown)
        self.assertEqual(report_unknown["day_findings"]["review"]["execution"], "unknown")
        self.assertEqual(status_unknown["task_state_summary"]["2026-01-03"], "unknown")
        self.assertIn("task_state_unknown", gap_codes(report_unknown))


if __name__ == "__main__":
    unittest.main()
