"""Black-box synthetic acceptance suite for assessment V1.

This suite treats ``python -m assessment.cli`` as a black box.  Every fixture
here is temporary, synthetic and generated in-process.  Expected outcomes are
derived from the V1 domain rules in ``docs/assessment-design.md`` and
``docs/assessment-measurement.md``:

* a definitive trend requires an explicitly marked synthetic fixture, matching
  calibration, configured tolerance and complete comparable coverage;
* partial coverage or an unmarked/uncalibrated comparison may show a raw
  difference but never a trend;
* leak observations are judged on area, crack observations on length/width;
* missing dimensions stay empty (never coerced to zero);
* an unobserved review day is only "not detected" when the task ran, coverage
  is confirmed and inference is valid; missing coverage/invalid detection is
  unknown, and "not detected" is not a repair;
* wall/category/camera/position conflicts or multiple candidate observations
  pause automatic comparison;
* simulation truth/evaluation/sample-source fields are rejected fail closed;
* identical snapshots are deterministic and reused, changed snapshots create a
  new report without mutating the previous one.
"""

from __future__ import annotations

import copy
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
BASELINE_DAY = "2026-01-02"
REVIEW_DAY = "2026-01-03"
AS_ID_RE = re.compile(r"\AAS-[0-9a-f]{24}\Z")


def observation(obs_id: str, day: str, **overrides) -> dict:
    obs = {
        "id": obs_id,
        "task": "T-" + day,
        "day": day,
        "capturedSec": 1000.0 if day == BASELINE_DAY else 5000.0,
        "stoppedSec": 0.8,
        "frame": "F1",
        "camera": "right",
        "category": "crack",
        "archive": "A-acc-001",
        "decision": "new" if day == BASELINE_DAY else "matched",
        "source": "inference",
        "xM": 6.0,
        "yM": 2.5,
        "zM": 16.0,
        "confidence": 0.8,
        "lengthMm": 1000.0,
        "widthMm": 2.0,
        "areaCm2": None,
        "coverage": "right-right",
        "missingReason": None,
        "photo": f"obs-{obs_id}/photo.png",
        "wall": "right",
        "stop_id": "stop-1" if day == BASELINE_DAY else "stop-2",
        "calibration_version": "CAL-1",
        "length_error_mm": 2.0,
        "width_error_mm": 0.1,
        "area_error_cm2": None,
        "camera_status": "ok",
        "coverage_evidence": "confirmed",
    }
    obs.update(overrides)
    return obs


def task(day: str, **overrides) -> dict:
    entry = {
        "task_id": "T-" + day,
        "day": day,
        "state": "done",
        "coverage_evidence": "confirmed",
        "detection_valid": True,
    }
    entry.update(overrides)
    return entry


def request(
    *,
    experiment_id: str = "exp-acc",
    archive_id: str = "A-acc-001",
    fixture: bool = True,
    comparison: dict | None = None,
    tasks: list | None = None,
    observations: list | None = None,
) -> dict:
    if comparison is None:
        comparison = {
            "tolerance_length_mm": 5.0,
            "tolerance_width_mm": 0.2,
            "calibration_id": "CAL-1",
        }
    if tasks is None:
        tasks = [task(BASELINE_DAY), task(REVIEW_DAY)]
    if observations is None:
        baseline = observation("obs-base", BASELINE_DAY)
        review = observation(
            "obs-review", REVIEW_DAY, lengthMm=1012.0, widthMm=2.1
        )
        observations = [baseline, review]
    return {
        "schema_version": "1.0",
        "experiment_id": experiment_id,
        "archive_id": archive_id,
        "baseline_day": BASELINE_DAY,
        "review_day": REVIEW_DAY,
        "fixture": fixture,
        "comparison": comparison,
        "tasks": tasks,
        "observations": observations,
    }


def positive_fixture_request(**overrides) -> dict:
    """Calibrated, complete-coverage synthetic growth: the positive control."""
    req = request(**overrides)
    return req


def leak_request(
    *,
    experiment_id: str = "exp-acc-leak",
    area_base: float | None = 250.0,
    area_review: float | None = 290.0,
    coverage_review: str = "right-right",
    fixture: bool = True,
    comparison: dict | None = None,
) -> dict:
    if comparison is None:
        comparison = {
            "tolerance_area_cm2": 10.0,
            "calibration_id": "CAL-LEAK-1",
        }
    baseline = observation(
        "obs-leak-base",
        BASELINE_DAY,
        category="seepage",
        lengthMm=None,
        widthMm=None,
        areaCm2=area_base,
        area_error_cm2=5.0,
        calibration_version="CAL-LEAK-1",
        coverage="right-right",
        archive="A-acc-leak-001",
    )
    review = observation(
        "obs-leak-review",
        REVIEW_DAY,
        category="seepage",
        lengthMm=None,
        widthMm=None,
        areaCm2=area_review,
        area_error_cm2=5.0,
        calibration_version="CAL-LEAK-1",
        coverage=coverage_review,
        archive="A-acc-leak-001",
    )
    return request(
        experiment_id=experiment_id,
        archive_id="A-acc-leak-001",
        fixture=fixture,
        comparison=comparison,
        observations=[baseline, review],
    )


class CliRun:
    def __init__(self, snapshot_path: Path, out_dir: Path, snapshot: dict):
        self.snapshot_path = snapshot_path
        self.out_dir = out_dir
        self.snapshot = snapshot
        self.returncode = None
        self.stdout = ""
        self.stderr = ""
        self.payload = None
        self.report = None
        self.status = None
        self.result_path = None
        self.status_path = None
        self.input_path = None

    def parse(self):
        try:
            self.payload = json.loads(self.stdout)
        except json.JSONDecodeError:
            self.payload = None
        if self.returncode == 0 and self.payload is not None:
            self.result_path = Path(self.payload["files"]["result"])
            self.status_path = Path(self.payload["files"]["status"])
            self.input_path = Path(self.payload["files"]["input"])
            self.report_md_path = Path(self.payload["files"]["report_md"])
            self.report = json.loads(self.result_path.read_text(encoding="utf-8"))
            self.status = json.loads(self.status_path.read_text(encoding="utf-8"))
        return self


def run_cli(snapshot: dict, out_dir: Path | None = None, name: str = "snapshot.json") -> CliRun:
    work = Path(tempfile.mkdtemp(prefix="acc-v1-"))
    snapshot_path = work / name
    snapshot_path.write_text(
        json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    out = out_dir if out_dir is not None else work / "out"
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO_ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    env.setdefault("PYTHONIOENCODING", "utf-8")
    completed = subprocess.run(
        [sys.executable, "-m", "assessment.cli", "--input", str(snapshot_path), "--out", str(out)],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
    )
    run = CliRun(snapshot_path, out, snapshot)
    run.returncode = completed.returncode
    run.stdout = completed.stdout
    run.stderr = completed.stderr
    return run.parse()


def changes_by_metric(report: dict) -> dict:
    return {change["metric"]: change for change in report["changes"]}


def fact_by_id(report: dict, obs_id: str) -> dict:
    for fact in report["observed_facts"]:
        if fact.get("id") == obs_id:
            return fact
    raise AssertionError(f"missing observed_facts entry for {obs_id}")


def rule_entries(report: dict, rule_id: str) -> list:
    return [r for r in report["rule_results"] if r.get("rule_id") == rule_id]


def non_reference_gaps(report: dict) -> list:
    return [
        gap
        for gap in report["missing_evidence"]
        if gap.get("source_type") != "reference_seed"
    ]


def assert_no_rating_or_threshold_keys(test: unittest.TestCase, value, path="$"):
    if isinstance(value, dict):
        for key, item in value.items():
            if isinstance(key, str):
                test.assertNotIn(
                    key.lower(),
                    {"threshold", "thresholds", "rating", "ratings"},
                    f"unexpected rating/threshold field at {path}.{key}",
                )
            assert_no_rating_or_threshold_keys(test, item, f"{path}.{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            assert_no_rating_or_threshold_keys(test, item, f"{path}[{index}]")


def assert_no_definitive_trend(test: unittest.TestCase, report: dict):
    for change in report["changes"]:
        test.assertIsNone(
            change["trend"],
            f"metric {change['metric']} must not infer a trend: {change}",
        )


def assert_not_comparable(test: unittest.TestCase, report: dict):
    for change in report["changes"]:
        test.assertFalse(
            change["comparable"],
            f"metric {change['metric']} must not be marked comparable: {change}",
        )


class AcceptanceV1Tests(unittest.TestCase):
    # ------------------------------------------------------------------
    # 1. Positive control: calibrated fixture growth vs paired guards
    # ------------------------------------------------------------------
    def test_positive_control_calibrated_fixture_growth(self):
        run = run_cli(positive_fixture_request())
        self.assertEqual(run.returncode, 0, run.stderr)
        report = run.report
        self.assertEqual(report["status"], "complete")
        self.assertTrue(report["fixture"])
        self.assertEqual(run.status["report_status"], report["status"])
        self.assertRegex(report["assessment_id"], AS_ID_RE)
        self.assertRegex(run.status["input_hash"], r"\A[0-9a-f]{64}\Z")

        changes = changes_by_metric(report)
        length = changes["length"]
        self.assertEqual(length["raw_delta"], 12.0)
        self.assertTrue(length["raw_delta_allowed"])
        self.assertTrue(length["comparable"])
        self.assertEqual(length["trend"], "increase")
        self.assertTrue(length["guards"]["coverage_complete_and_equal"])
        self.assertTrue(length["guards"]["calibration_recorded_equal"])
        self.assertTrue(length["guards"]["same_defect_association"])

        width = changes["width"]
        self.assertAlmostEqual(width["raw_delta"], 0.1)
        self.assertTrue(width["comparable"])
        self.assertEqual(width["trend"], "stable")

        area = changes["area"]
        self.assertIsNone(area["baseline_value"])
        self.assertIsNone(area["review_value"])
        self.assertIsNone(area["raw_delta"])
        self.assertIsNone(area["trend"])
        self.assertFalse(area["comparable"])

        for rule_id in (
            "RULE-ARCHIVE-ASSOCIATION",
            "RULE-COVERAGE-COMPARABILITY",
            "RULE-CALIBRATION-RECORDED",
            "RULE-COMPARISON-CONFIGURED",
            "RULE-CRACK-LENGTH-MEASURED",
            "RULE-TREND-INTERPRETATION",
        ):
            entries = rule_entries(report, rule_id)
            self.assertTrue(entries, f"missing {rule_id}")
            self.assertTrue(
                all(e["state"] == "applicable_satisfied" for e in entries),
                f"{rule_id} states: {[e['state'] for e in entries]}",
            )
        self.assertEqual(
            rule_entries(report, "RULE-WATER-AREA-MEASURED")[0]["state"],
            "not_applicable",
        )
        assert_no_rating_or_threshold_keys(self, report)

    def test_paired_guard_partial_coverage_blocks_growth(self):
        positive = run_cli(positive_fixture_request())
        self.assertEqual(positive.returncode, 0, positive.stderr)
        self.assertEqual(changes_by_metric(positive.report)["length"]["trend"], "increase")

        req = positive_fixture_request()
        req["observations"][1]["coverage"] = "right-right-partial"
        req["observations"][1]["coverage_evidence"] = "partial"
        guarded = run_cli(req)
        self.assertEqual(guarded.returncode, 0, guarded.stderr)
        report = guarded.report
        self.assertNotEqual(report["status"], "complete")
        assert_no_definitive_trend(self, report)
        assert_not_comparable(self, report)

        length = changes_by_metric(report)["length"]
        # Partial coverage still allows the raw numeric difference, never growth.
        self.assertEqual(length["raw_delta"], 12.0)
        self.assertTrue(length["raw_delta_allowed"])
        self.assertFalse(length["guards"]["coverage_complete_and_equal"])
        self.assertIn("coverage_partial", length["trend_reasons"])
        self.assertTrue(
            any(
                gap.get("code") == "coverage_partial"
                for gap in non_reference_gaps(report)
            ),
            f"missing coverage_partial gap: {non_reference_gaps(report)}",
        )
        coverage_rules = rule_entries(report, "RULE-COVERAGE-COMPARABILITY")
        self.assertTrue(coverage_rules)
        self.assertTrue(
            all(rule["state"] == "applicable_not_satisfied" for rule in coverage_rules)
        )

    def test_paired_guards_unmarked_uncalibrated_or_no_tolerance(self):
        variants = {}

        unmarked = positive_fixture_request()
        unmarked["fixture"] = False
        variants["fixture_false"] = unmarked

        unmarked_omitted = positive_fixture_request()
        unmarked_omitted.pop("fixture")
        variants["fixture_omitted"] = unmarked_omitted

        no_tolerance = positive_fixture_request()
        no_tolerance["comparison"] = None
        variants["no_tolerance"] = no_tolerance

        calibration_mismatch = positive_fixture_request()
        calibration_mismatch["observations"][1]["calibration_version"] = "CAL-2"
        variants["calibration_mismatch"] = calibration_mismatch

        calibration_missing = positive_fixture_request()
        for obs in calibration_missing["observations"]:
            obs["calibration_version"] = None
        calibration_missing["comparison"]["calibration_id"] = None
        variants["calibration_missing"] = calibration_missing

        for name, req in variants.items():
            with self.subTest(variant=name):
                run = run_cli(req)
                self.assertEqual(run.returncode, 0, run.stderr)
                report = run.report
                self.assertNotEqual(report["status"], "complete")
                assert_no_definitive_trend(self, report)
                length = changes_by_metric(report)["length"]
                # Values remain usable for a raw difference if shown; never a trend.
                if length["raw_delta"] is not None:
                    self.assertEqual(length["raw_delta"], 12.0)
                    self.assertTrue(length["raw_delta_allowed"])
                else:
                    self.assertFalse(length["raw_delta_allowed"])
                if name == "calibration_mismatch":
                    self.assertFalse(length["guards"]["calibration_recorded_equal"])
                if name in {"no_tolerance", "calibration_missing"}:
                    self.assertIn("calibration", " ".join(length["trend_reasons"]).lower())
                if name in {"fixture_false", "fixture_omitted"}:
                    self.assertIn("fixture_not_marked", length["trend_reasons"])

    # ------------------------------------------------------------------
    # 2. Leak / area metric scope
    # ------------------------------------------------------------------
    def test_leak_area_calibrated_growth_and_metric_scope(self):
        run = run_cli(leak_request())
        self.assertEqual(run.returncode, 0, run.stderr)
        report = run.report
        self.assertEqual(report["status"], "complete")
        changes = changes_by_metric(report)

        area = changes["area"]
        self.assertEqual(area["raw_delta"], 40.0)
        self.assertTrue(area["raw_delta_allowed"])
        self.assertTrue(area["comparable"])
        self.assertEqual(area["trend"], "increase")
        self.assertEqual(area["baseline_value"], 250.0)
        self.assertEqual(area["review_value"], 290.0)

        length = changes["length"]
        self.assertEqual(length["baseline_value"], None)
        self.assertEqual(length["review_value"], None)
        self.assertIsNone(length["raw_delta"])
        self.assertFalse(length["raw_delta_allowed"])
        self.assertIsNone(length["trend"])
        self.assertFalse(length["comparable"])

        width = changes["width"]
        self.assertIsNone(width["trend"])
        self.assertFalse(width["comparable"])

        water_rules = rule_entries(report, "RULE-WATER-AREA-MEASURED")
        self.assertTrue(water_rules)
        self.assertTrue(
            all(r["state"] == "applicable_satisfied" for r in water_rules)
        )
        crack_rules = rule_entries(report, "RULE-CRACK-LENGTH-MEASURED")
        self.assertTrue(crack_rules)
        self.assertTrue(
            all(r["state"] == "not_applicable" for r in crack_rules)
        )

    def test_leak_area_partial_coverage_or_unmarked_blocks_growth(self):
        positive = run_cli(leak_request())
        self.assertEqual(positive.returncode, 0, positive.stderr)
        self.assertEqual(changes_by_metric(positive.report)["area"]["trend"], "increase")

        partial = run_cli(leak_request(coverage_review="right-right-partial"))
        self.assertEqual(partial.returncode, 0, partial.stderr)
        self.assertNotEqual(partial.report["status"], "complete")
        assert_no_definitive_trend(self, partial.report)
        assert_not_comparable(self, partial.report)
        area = changes_by_metric(partial.report)["area"]
        self.assertEqual(area["raw_delta"], 40.0)
        self.assertFalse(area["guards"]["coverage_complete_and_equal"])

        unmarked = run_cli(leak_request(fixture=False))
        self.assertEqual(unmarked.returncode, 0, unmarked.stderr)
        assert_no_definitive_trend(self, unmarked.report)
        area = changes_by_metric(unmarked.report)["area"]
        self.assertIn("fixture_not_marked", area["trend_reasons"])
        self.assertEqual(area["raw_delta"], 40.0)

    # ------------------------------------------------------------------
    # 3. No detection vs missing coverage / invalid detection
    # ------------------------------------------------------------------
    def test_no_detection_requires_completed_task_confirmed_coverage_and_valid_detection(self):
        req = request(
            experiment_id="exp-acc-nodetect",
            observations=[observation("obs-base", BASELINE_DAY)],
        )
        run = run_cli(req)
        self.assertEqual(run.returncode, 0, run.stderr)
        report = run.report
        self.assertEqual(
            report["day_findings"]["review"]["observation_status"], "not_detected"
        )
        self.assertEqual(
            report["day_findings"]["baseline"]["observation_status"], "recorded"
        )
        # Not detected is not a repair and produces no growth trend.
        assert_no_definitive_trend(self, report)
        self.assertNotEqual(report["status"], "complete")
        codes = {gap.get("code") for gap in non_reference_gaps(report)}
        self.assertIn("review_observation_missing", codes)
        serialized = json.dumps(report, ensure_ascii=False)
        self.assertNotIn("修复完成", serialized)
        self.assertNotIn("repaired", serialized.lower())

    def test_missing_coverage_or_invalid_detection_is_not_not_detected(self):
        cases = {
            "coverage_missing": {"coverage_evidence": "missing"},
            "coverage_unknown": {"coverage_evidence": "unknown"},
            "detection_invalid": {"detection_valid": False},
            "detection_unknown": {"detection_valid": None},
            "task_queued": {"state": "queued"},
            "task_failed": {"state": "failed"},
        }
        for name, overrides in cases.items():
            with self.subTest(case=name):
                req = request(
                    experiment_id=f"exp-acc-guard-{name}",
                    observations=[observation("obs-base", BASELINE_DAY)],
                )
                req["tasks"][1].update(overrides)
                run = run_cli(req)
                self.assertEqual(run.returncode, 0, run.stderr)
                report = run.report
                status = report["day_findings"]["review"]["observation_status"]
                self.assertNotEqual(
                    status,
                    "not_detected",
                    f"{name}: no detection claimed without coverage/valid detection",
                )
                assert_no_definitive_trend(self, report)
                self.assertNotEqual(report["status"], "complete")
                self.assertTrue(
                    non_reference_gaps(report),
                    f"{name}: expected evidence gap, got {report['missing_evidence']}",
                )
                if name.startswith("task_"):
                    self.assertNotEqual(
                        run.status["task_state_summary"][REVIEW_DAY], "done"
                    )
                    self.assertEqual(
                        run.status["task_states"][REVIEW_DAY][0]["state"],
                        "queued" if name == "task_queued" else "failed",
                    )

    # ------------------------------------------------------------------
    # 4. Missing dimensions stay empty, never zero
    # ------------------------------------------------------------------
    def test_missing_dimensions_stay_empty_not_zero(self):
        req = positive_fixture_request(experiment_id="exp-acc-missing-dims")
        for obs in req["observations"]:
            obs["widthMm"] = None
            obs["width_error_mm"] = None
            obs["areaCm2"] = None
            obs["area_error_cm2"] = None
        run = run_cli(req)
        self.assertEqual(run.returncode, 0, run.stderr)
        report = run.report
        changes = changes_by_metric(report)
        # Length still has its calibrated fixture trend; missing dims do not block it.
        self.assertEqual(changes["length"]["trend"], "increase")
        for metric in ("width", "area"):
            change = changes[metric]
            self.assertIsNone(change["baseline_value"])
            self.assertIsNone(change["review_value"])
            self.assertIsNone(change["raw_delta"])
            self.assertIsNone(change["trend"])
            self.assertFalse(change["raw_delta_allowed"])
            self.assertFalse(change["comparable"])
        for obs_id in ("obs-base", "obs-review"):
            fact = fact_by_id(report, obs_id)
            self.assertIsNone(fact["widthMm"])
            self.assertIsNone(fact["areaCm2"])
        codes = {gap.get("code") for gap in non_reference_gaps(report)}
        self.assertIn("width_unavailable", codes)

    def test_leak_missing_area_stays_empty_not_zero(self):
        req = leak_request(
            experiment_id="exp-acc-leak-noarea",
            area_base=None,
            area_review=None,
        )
        run = run_cli(req)
        self.assertEqual(run.returncode, 0, run.stderr)
        report = run.report
        self.assertNotEqual(report["status"], "complete")
        assert_no_definitive_trend(self, report)
        area = changes_by_metric(report)["area"]
        self.assertIsNone(area["baseline_value"])
        self.assertIsNone(area["review_value"])
        self.assertIsNone(area["raw_delta"])
        self.assertFalse(area["raw_delta_allowed"])
        for obs_id in ("obs-leak-base", "obs-leak-review"):
            fact = fact_by_id(report, obs_id)
            self.assertIsNone(fact["areaCm2"])
            self.assertIsNot(fact["areaCm2"], 0)
        self.assertTrue(non_reference_gaps(report))
        water_rules = rule_entries(report, "RULE-WATER-AREA-MEASURED")
        self.assertTrue(water_rules)
        self.assertTrue(
            all(r["state"] != "applicable_satisfied" for r in water_rules)
        )

    # ------------------------------------------------------------------
    # 5. Mismatch and ambiguity pause automatic comparison
    # ------------------------------------------------------------------
    def test_wall_category_and_camera_mismatch_block_comparison(self):
        # Wall conflict on the same archive.
        wall_req = positive_fixture_request(experiment_id="exp-acc-wall")
        wall_req["observations"][0]["wall"] = "left"
        wall_run = run_cli(wall_req)
        self.assertEqual(wall_run.returncode, 0, wall_run.stderr)
        self.assertNotEqual(wall_run.report["status"], "complete")
        assert_no_definitive_trend(self, wall_run.report)
        assert_not_comparable(self, wall_run.report)
        length = changes_by_metric(wall_run.report)["length"]
        self.assertFalse(length["guards"]["same_defect_association"])
        self.assertFalse(length["guards"]["wall_compatible"])
        self.assertIsNone(length["raw_delta"])
        self.assertFalse(length["raw_delta_allowed"])
        assoc = rule_entries(wall_run.report, "RULE-ARCHIVE-ASSOCIATION")
        self.assertTrue(assoc)
        self.assertTrue(
            all(e["state"] != "applicable_satisfied" for e in assoc)
        )

        # Category conflict: crack vs seepage must not be compared on either metric.
        cat_req = positive_fixture_request(experiment_id="exp-acc-category")
        cat_req["observations"][1]["category"] = "seepage"
        cat_req["observations"][1]["areaCm2"] = 30.0
        cat_run = run_cli(cat_req)
        self.assertEqual(cat_run.returncode, 0, cat_run.stderr)
        self.assertNotEqual(cat_run.report["status"], "complete")
        assert_no_definitive_trend(self, cat_run.report)
        assert_not_comparable(self, cat_run.report)
        for change in cat_run.report["changes"]:
            self.assertIsNone(change["raw_delta"])
            self.assertFalse(change["raw_delta_allowed"])
        assoc = rule_entries(cat_run.report, "RULE-ARCHIVE-ASSOCIATION")
        self.assertTrue(assoc)
        self.assertTrue(
            all(e["state"] != "applicable_satisfied" for e in assoc)
        )

        # Camera mismatch is at least a necessary comparability guard.
        cam_req = positive_fixture_request(experiment_id="exp-acc-camera")
        cam_req["observations"][1]["camera"] = "left"
        cam_run = run_cli(cam_req)
        self.assertEqual(cam_run.returncode, 0, cam_run.stderr)
        self.assertNotEqual(cam_run.report["status"], "complete")
        assert_no_definitive_trend(self, cam_run.report)
        assert_not_comparable(self, cam_run.report)
        length = changes_by_metric(cam_run.report)["length"]
        self.assertFalse(length["guards"]["camera_compatible"])

    def test_position_conflict_and_ambiguous_multiple_observations_pause_comparison(self):
        # Far-away coordinates on the same archive/wall/category.
        position_req = positive_fixture_request(experiment_id="exp-acc-position")
        position_req["observations"][1]["zM"] = 40.0
        position_run = run_cli(position_req)
        self.assertEqual(position_run.returncode, 0, position_run.stderr)
        self.assertNotEqual(position_run.report["status"], "complete")
        assert_no_definitive_trend(self, position_run.report)
        assert_not_comparable(self, position_run.report)
        length = changes_by_metric(position_run.report)["length"]
        self.assertFalse(length["guards"]["same_defect_association"])
        self.assertIsNone(length["raw_delta"])
        self.assertFalse(length["raw_delta_allowed"])
        assoc = rule_entries(position_run.report, "RULE-ARCHIVE-ASSOCIATION")
        self.assertTrue(assoc)
        self.assertTrue(
            all(e["state"] != "applicable_satisfied" for e in assoc)
        )

        # Two matched review observations for the same archive: multiple solutions.
        amb_req = positive_fixture_request(experiment_id="exp-acc-ambiguous")
        second = observation(
            "obs-review-alt",
            REVIEW_DAY,
            lengthMm=1300.0,
            widthMm=2.3,
            stop_id="stop-3",
        )
        amb_req["observations"].append(second)
        amb_run = run_cli(amb_req)
        self.assertEqual(amb_run.returncode, 0, amb_run.stderr)
        report = amb_run.report
        self.assertIn(report["status"], ("partial", "needs_review"))
        assert_no_definitive_trend(self, report)
        assert_not_comparable(self, report)
        for change in report["changes"]:
            self.assertIsNone(
                change["raw_delta"],
                f"ambiguous review observations must not pick a baseline pair: {change}",
            )
            self.assertFalse(change["raw_delta_allowed"])
        self.assertTrue(
            any(
                gap.get("code") == "pending_review" for gap in non_reference_gaps(report)
            )
            or len(report["pending_review"]) >= 1
            or any(
                rule["state"] != "applicable_satisfied"
                for rule in rule_entries(report, "RULE-ARCHIVE-ASSOCIATION")
            ),
            "ambiguity should be surfaced (pending review or unconfirmed association)",
        )

    # ------------------------------------------------------------------
    # 6. Truth / sample-source rejection
    # ------------------------------------------------------------------
    def test_truth_evaluation_and_sample_source_fields_are_rejected(self):
        baseline = positive_fixture_request(experiment_id="exp-acc-reject")
        baseline_run = run_cli(baseline)
        self.assertEqual(baseline_run.returncode, 0, baseline_run.stderr)

        def set_root(key, value):
            def mutate(req):
                req[key] = value

            return mutate

        def set_obs(key, value):
            def mutate(req):
                req["observations"][0][key] = value

            return mutate

        mutations = {
            "root_truth": (set_root("truth", 1012.0), "forbidden_field"),
            "root_ground_truth": (set_root("ground_truth", 1012.0), "forbidden_field"),
            "root_evaluation": (
                set_root("evaluation", {"score": 1.0}),
                "forbidden_field",
            ),
            "root_summary": (set_root("summary", {"ok": True}), "forbidden_field"),
            "root_opportunities": (set_root("opportunities", []), "forbidden_field"),
            "root_hidden_parameters": (
                set_root("hidden_parameters", {"focal": 4.0}),
                "forbidden_field",
            ),
            "obs_truth": (set_obs("truth", 1012.0), "forbidden_field"),
            "obs_sim_length_mm": (set_obs("sim_length_mm", 1012.0), "forbidden_field"),
            "obs_expected": (set_obs("expected", 1012.0), "forbidden_field"),
            "obs_cracklab_truth": (
                set_obs("cracklab_truth", 1012.0),
                "forbidden_field",
            ),
            "obs_sample_source": (set_obs("source", "sample"), "invalid_source"),
            "obs_sample_source_number": (set_obs("source", 0), "invalid_source"),
        }
        for name, (mutate, expected_error) in mutations.items():
            with self.subTest(mutation=name):
                req = positive_fixture_request(experiment_id=f"exp-acc-reject-{name}")
                mutate(req)
                run = run_cli(req)
                self.assertEqual(
                    run.returncode, 2, f"{name}: expected fail-closed exit 2"
                )
                self.assertEqual(run.stdout.strip(), "", f"{name}: no success payload")
                try:
                    error = json.loads(run.stderr)
                except json.JSONDecodeError:
                    self.fail(f"{name}: stderr is not JSON: {run.stderr!r}")
                self.assertEqual(error.get("error"), expected_error, error)
                self.assertTrue(error.get("message"), error)
                results = list(run.out_dir.rglob("result.json"))
                self.assertEqual(
                    results, [], f"{name}: rejected snapshot must not write a report"
                )

    # ------------------------------------------------------------------
    # 7. Deterministic evidence, reuse and immutability
    # ------------------------------------------------------------------
    def test_deterministic_report_reuse_and_changed_snapshot_immutability(self):
        with tempfile.TemporaryDirectory(prefix="acc-v1-det-") as tmp:
            out = Path(tmp) / "out"
            req = positive_fixture_request(experiment_id="exp-acc-deterministic")
            first = run_cli(req, out_dir=out)
            self.assertEqual(first.returncode, 0, first.stderr)
            self.assertFalse(first.payload["reused"])
            report_id = first.payload["assessment_id"]
            self.assertRegex(report_id, AS_ID_RE)
            for path in (first.input_path, first.result_path, first.status_path):
                self.assertTrue(path.is_file(), f"missing {path}")
            self.assertEqual(first.status["report_status"], first.report["status"])
            self.assertEqual(first.status["assessment_id"], report_id)
            self.assertEqual(first.status["generated_at"], first.report["generated_at"])
            self.assertEqual(
                sorted(p.name for p in first.result_path.parent.iterdir()),
                ["input.json", "report.md", "result.json", "status.json"],
            )
            first_input_bytes = first.input_path.read_bytes()
            first_result_bytes = first.result_path.read_bytes()
            first_status_bytes = first.status_path.read_bytes()

            # Same snapshot into same out root: reuse, byte-identical files.
            second = run_cli(req, out_dir=out)
            self.assertEqual(second.returncode, 0, second.stderr)
            self.assertTrue(second.payload["reused"])
            self.assertEqual(second.payload["assessment_id"], report_id)
            self.assertEqual(second.input_path.read_bytes(), first_input_bytes)
            self.assertEqual(second.result_path.read_bytes(), first_result_bytes)
            self.assertEqual(second.status_path.read_bytes(), first_status_bytes)

            # Same snapshot into a fresh out root: same report content (modulo timestamp).
            fresh = run_cli(req)
            self.assertEqual(fresh.returncode, 0, fresh.stderr)
            self.assertFalse(fresh.payload["reused"])
            self.assertEqual(fresh.payload["assessment_id"], report_id)
            first_body = {
                k: v for k, v in first.report.items() if k != "generated_at"
            }
            fresh_body = {
                k: v for k, v in fresh.report.items() if k != "generated_at"
            }
            self.assertEqual(first_body, fresh_body)

            # Changed snapshot creates a new report and leaves the old one untouched.
            changed_req = copy.deepcopy(req)
            changed_req["observations"][1]["lengthMm"] = 1030.0
            changed = run_cli(changed_req, out_dir=out)
            self.assertEqual(changed.returncode, 0, changed.stderr)
            self.assertFalse(changed.payload["reused"])
            self.assertNotEqual(changed.payload["assessment_id"], report_id)
            self.assertEqual(first.result_path.read_bytes(), first_result_bytes)
            self.assertEqual(first.status_path.read_bytes(), first_status_bytes)
            self.assertEqual(
                changes_by_metric(changed.report)["length"]["raw_delta"], 30.0
            )


if __name__ == "__main__":
    unittest.main()
