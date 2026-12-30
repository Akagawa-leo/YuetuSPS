"""P2 evidence-tool tests: bounded adapters, cutoff/permissions, knowledge, recheck.

All fixtures are synthetic test data in temporary directories.  No network,
Unity, evaluation tables or hidden-truth inputs are read.
"""

from __future__ import annotations

import copy
import hashlib
import shutil
import json
import tempfile
import unittest
from pathlib import Path

from assessment.archive_adapter import ARCHIVE_RECORD_KEYS
from assessment.contracts import ContractError, validate_request
from assessment.p2_tools import (
    CONTEXT_SCHEMA_VERSION,
    TOOL_NAMES,
    TOOL_STATUSES,
    build_toolbox,
    make_tools,
    tools as module_tools,
    validate_context_snapshot,
)
from assessment.p2_tools_fixtures import (
    ARCHIVE_ID,
    CALIBRATIONS,
    DAYS,
    EXPERIMENT_ID,
    NEIGHBOR_ARCHIVES,
    OBSERVATION_IDS,
    SAME_BATCH,
    WIDTHS_MM,
    build_four_period_fixture,
    build_four_period_toolbox,
    write_four_period_context,
    write_four_period_inputs,
)
from assessment.report import build_report
from assessment.reference_kb import load_reference_corpus
from assessment.tests.helpers import base_request, copy_request


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _tempdir(case) -> Path:
    directory = tempfile.mkdtemp(prefix="p2-tools-")
    case.addCleanup(shutil.rmtree, directory, ignore_errors=True)
    return Path(directory)


TEST_SCOPE = "urban_rail_transit_tunnel"
TEST_EVAL_DATE = "2026-12-28"
TEST_EXCERPT = "Synthetic test-only excerpt for formal clause retrieval; not a standard."


def _clause(clause_id: str = "CL-TEST-001", **overrides) -> dict:
    clause = {
        "clause_id": clause_id,
        "source_id": "SRC-TEST-FIXTURE-ONLY",
        "source_version": "TEST-EDITION-2026",
        "locator": f"TEST-ARTICLE-{clause_id}",
        "effective_from": "2024-01-01",
        "effective_until": None,
        "scope": {"target_types": [TEST_SCOPE]},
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
            "excerpt_sha256": _sha(TEST_EXCERPT),
            "reference_note": None,
            "full_text_stored": False,
        },
    }
    clause.update(overrides)
    return clause


def _registry(clauses: list[dict]) -> dict:
    return {
        "schema_version": "1.0.0",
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


def _water_report():
    req = copy_request(base_request())
    for obs in req["observations"]:
        obs.update(
            category="seepage",
            lengthMm=None,
            widthMm=None,
            areaCm2=250.0 if obs["day"] == "2026-01-02" else 290.0,
            area_error_cm2=5.0,
        )
    report, _ = build_report(validate_request(req))
    return report


def _archive_record(obs: dict, *, source=1, decision=2, archive=None) -> dict:
    record = {key: None for key in ARCHIVE_RECORD_KEYS}
    record.update(
        {
            "id": obs["id"],
            "task": obs["task"],
            "day": obs["day"],
            "frame": obs.get("frame"),
            "camera": obs.get("camera"),
            "category": obs.get("category"),
            "archive": archive if archive is not None else obs.get("archive"),
            "decision": decision,
            "source": source,
            "capturedSec": obs.get("capturedSec"),
            "stoppedSec": obs.get("stoppedSec"),
            "xM": obs.get("xM"),
            "yM": obs.get("yM"),
            "zM": obs.get("zM"),
            "confidence": obs.get("confidence"),
            "lengthMm": obs.get("lengthMm"),
            "widthMm": obs.get("widthMm"),
            "areaCm2": obs.get("areaCm2"),
            "coverage": obs.get("coverage"),
            "missingReason": obs.get("missingReason"),
        }
    )
    return record


class P2ToolsEnvelopeTests(unittest.TestCase):
    def test_shared_interface_and_envelope_shape(self):
        fixture, toolbox = build_four_period_toolbox(True)
        self.assertEqual(toolbox.names(), TOOL_NAMES)
        self.assertEqual(
            set(toolbox.tools("query_history", {})),
            {
                "tool",
                "status",
                "records",
                "query",
                "scope",
                "cutoff_date",
                "time_range",
                "provenance",
                "missing",
                "distinctions",
                "filtered",
                "limitations",
                "disclosure",
            },
        )
        calls = {
            "query_history": {},
            "query_nearby_defects": {},
            "query_measurement": {},
            "query_fmea": {},
            "search_knowledge": {"query": "裂缝位移怎么测量"},
        }
        for name, args in calls.items():
            with self.subTest(tool=name):
                result = toolbox.tools(name, args)
                self.assertEqual(result["tool"], name)
                self.assertIn(result["status"], TOOL_STATUSES)
                self.assertIsInstance(result["records"], list)
                for record in result["records"]:
                    self.assertIsInstance(record["evidence_id"], str)
                    self.assertTrue(record["evidence_id"])
                for key in ("query", "scope", "cutoff_date", "time_range", "provenance", "missing", "distinctions", "filtered", "limitations", "disclosure"):
                    self.assertIn(key, result)
                self.assertEqual(result["cutoff_date"], DAYS[-1])
                self.assertTrue(result["provenance"]["read_only"])
                self.assertTrue(result["provenance"]["no_hidden_truth"])
                self.assertEqual(set(result["distinctions"]), {"ok", "no_records", "not_covered", "not_detected", "request_failed"})

        unknown = toolbox.tools("drop_table", {})
        self.assertEqual(unknown["status"], "request_failed")
        self.assertEqual(unknown["records"], [])
        self.assertIn("unknown_tool", unknown["missing"]["reasons"])

        callable_tools = make_tools(fixture["report"], context=fixture["context"])
        self.assertEqual(callable_tools("query_history", {})["status"], "ok")
        self.assertEqual(
            module_tools("query_history", {}, toolbox=toolbox)["status"], "ok"
        )
        with self.assertRaises(ContractError):
            module_tools("query_history", {})

    def test_fixture_input_files_reproduce_four_period_toolbox(self):
        directory = _tempdir(self)
        written = write_four_period_inputs(directory, with_neighbors=False)
        for name in ("request.json", "context.json", "report.json", "status.json"):
            self.assertTrue(Path(written["files"][name]).is_file())
        context = json.loads(Path(written["files"]["context.json"]).read_text(encoding="utf-8"))
        report = json.loads(Path(written["files"]["report.json"]).read_text(encoding="utf-8"))
        toolbox = build_toolbox(report, context_path=written["files"]["context.json"])
        history = toolbox.tools("query_history", {})
        self.assertEqual([r["measurements"]["widthMm"] for r in history["records"]], list(WIDTHS_MM))
        self.assertEqual(
            [r["measurement_conditions"]["calibration_version"] for r in history["records"]],
            list(CALIBRATIONS),
        )
        self.assertEqual(context["related_targets"][0]["archive_id"], ARCHIVE_ID)
        self.assertEqual(context["cutoff_date"], DAYS[-1])

    def test_invalid_arguments_and_machine_action_keys_rejected(self):
        _, toolbox = build_four_period_toolbox(True)
        for args in (
            {"unknown": 1},
            {"limit": 0},
            {"as_of_date": "not-a-date"},
            {"as_of_date": DAYS[-1], "cutoff_date": DAYS[0]},
        ):
            with self.subTest(args=args):
                result = toolbox.tools("query_history", args)
                self.assertEqual(result["status"], "request_failed")
                self.assertEqual(result["records"], [])
        bad = toolbox.tools("request_recheck", {"command": "move_robot"})
        self.assertEqual(bad["status"], "request_failed")
        self.assertEqual(bad["records"], [])
        self.assertIn("machine_action_forbidden", bad["missing"]["reasons"])
        forbidden = toolbox.tools("query_history", {"truth": "hidden"})
        self.assertEqual(forbidden["status"], "request_failed")
        self.assertIn("forbidden_field", forbidden["missing"]["reasons"])


class P2ToolsHistoryMeasurementTests(unittest.TestCase):
    def test_four_period_history_match_quality_and_conditions(self):
        fixture, toolbox = build_four_period_toolbox(True)
        result = toolbox.tools("query_history", {})
        self.assertEqual(result["status"], "ok")
        records = result["records"]
        self.assertEqual([r["observation_id"] for r in records], list(OBSERVATION_IDS))
        self.assertEqual([r["measurements"]["widthMm"] for r in records], list(WIDTHS_MM))
        self.assertEqual(
            [r["measurement_conditions"]["calibration_version"] for r in records],
            list(CALIBRATIONS),
        )
        self.assertEqual(records[0]["changes_from_previous"], [])
        self.assertEqual(records[2]["changes_from_previous"], [])
        self.assertIn("calibration_changed:CAL-A->CAL-B", records[3]["changes_from_previous"])
        for record in records:
            self.assertEqual(record["match_quality"]["level"], "strong")
            self.assertTrue(record["match_quality"]["same_archive"])
            self.assertTrue(record["match_quality"]["same_defect_group"])
            self.assertTrue(record["match_quality"]["position_within_tolerance"])
            self.assertEqual(record["measurement_conditions"]["units"]["widthMm"], "mm")
            self.assertEqual(record["measurement_conditions"]["coverage_state"], "complete")
            self.assertEqual(record["measurement_conditions"]["photo"], f"obs-{record['observation_id']}/photo.png")
            self.assertEqual(record["evidence_id"], f"E:hist:{record['observation_id']}")
        self.assertTrue(result["scope"]["same_defect_only"])
        self.assertEqual(result["time_range"]["earliest_day"], DAYS[0])
        self.assertEqual(result["time_range"]["latest_day"], DAYS[-1])
        self.assertEqual(result["provenance"]["baseline_report"]["assessment_id"], fixture["report"]["assessment_id"])

    def test_query_measurement_program_computed_series_and_image_index(self):
        _, toolbox = build_four_period_toolbox(True)
        result = toolbox.tools("query_measurement", {})
        self.assertEqual(result["status"], "ok")
        records = result["records"]
        self.assertEqual([r["observation_id"] for r in records], list(OBSERVATION_IDS))
        self.assertEqual([r["evidence_id"] for r in records], [f"E:meas:{oid}" for oid in OBSERVATION_IDS])
        for record in records:
            self.assertEqual(record["measurements"]["width"]["unit"], "mm")
            self.assertEqual(record["measurements"]["width"]["error_unit"], "mm")
            self.assertEqual(record["measurements"]["area"]["status"], "missing")
            self.assertEqual(record["original_image_index"]["photo"], f"obs-{record['observation_id']}/photo.png")
            self.assertEqual(record["measurement_points"]["stop_id"], "stop-1")
            self.assertEqual(record["coverage"]["state"], "complete")
        computed = result["computed"]
        self.assertEqual(computed["by"], "program")
        width = computed["metrics"]["width"]
        self.assertEqual([v["value"] for v in width["values"]], list(WIDTHS_MM))
        self.assertEqual([d["raw_delta"] for d in width["deltas"]], [0.01, 0.0, 0.08])
        self.assertEqual([d["comparable"] for d in width["deltas"]], [True, True, False])
        self.assertEqual(width["deltas"][2]["reasons"], ["calibration_mismatch"])
        self.assertFalse(width["series_comparable"])
        self.assertEqual(width["calibration_versions"], list(CALIBRATIONS))
        self.assertFalse(width["calibration_consistent"])
        length = computed["metrics"]["length"]
        self.assertEqual([d["raw_delta"] for d in length["deltas"]], [0.0, 0.0, 0.0])
        self.assertEqual([d["comparable"] for d in length["deltas"]], [True, True, False])
        self.assertFalse(length["series_comparable"])
        # A single observation lookup returns one record and only matching computed values
        single = toolbox.tools("query_measurement", {"observation_id": "obs-p3"})
        self.assertEqual(single["status"], "ok")
        self.assertEqual(len(single["records"]), 1)
        self.assertEqual(single["computed"]["metrics"]["width"]["deltas"], [])
        missing = toolbox.tools("query_measurement", {"observation_id": "obs-absent"})
        self.assertEqual(missing["status"], "no_records")
        self.assertEqual(missing["records"], [])
        self.assertIn("observation_not_found:obs-absent", missing["missing"]["reasons"])

    def test_nearby_with_and_without_neighbors(self):
        with_neighbors, tb_with = build_four_period_toolbox(True)
        without_neighbors, tb_without = build_four_period_toolbox(False)
        # Target records are identical in both variants.
        target_with = tb_with.tools("query_history", {})
        target_without = tb_without.tools("query_history", {})
        self.assertEqual(target_with["records"], target_without["records"])

        result = tb_with.tools("query_nearby_defects", {})
        self.assertEqual(result["status"], "ok")
        self.assertEqual(len(result["records"]), 2)
        self.assertEqual(
            [r["target_id"] for r in result["records"]], sorted(NEIGHBOR_ARCHIVES)
        )
        self.assertEqual(result["selection_scope"]["same_batch"], SAME_BATCH)
        self.assertEqual(
            result["selection_scope"]["selected_targets"], sorted(NEIGHBOR_ARCHIVES)
        )
        self.assertIn("same_batch", result["common_conditions"])
        self.assertIn("same_defect_group", result["common_conditions"])
        self.assertIn("same_calibration_version_on_aligned_days", result["common_conditions"])
        for record in result["records"]:
            self.assertEqual(record["kind"], "nearby_comparison")
            self.assertEqual(record["relation"], "same_batch_control")
            self.assertEqual(record["evidence_id"], f"E:nearby:{record['target_id']}")
            self.assertEqual(record["selection_scope"]["max_distance_m"], None)
            computed = record["program_computed"]
            self.assertEqual(computed["raw_delta"], 0.07)
            self.assertEqual(computed["direction"], "increase")
            self.assertFalse(computed["comparable"])
            self.assertEqual(computed["reasons"], ["calibration_mismatch"])
            self.assertTrue(record["same_direction_as_target"])
            self.assertEqual(record["comparison_basis"], "raw_direction_only_not_comparable")
            self.assertTrue(record["common_conditions"])
            self.assertIn("exceptions", record)
            self.assertTrue(result["program_computed"])

        # Relation and distance filters
        filtered = tb_with.tools("query_nearby_defects", {"max_distance_m": 1.5})
        self.assertEqual(filtered["status"], "ok")
        self.assertEqual([r["target_id"] for r in filtered["records"]], [NEIGHBOR_ARCHIVES[0]])
        excluded = filtered["selection_scope"]["excluded_targets"]
        self.assertTrue(any(item["target_id"] == NEIGHBOR_ARCHIVES[1] and "distance_exceeds_max" in item["reasons"] for item in excluded))
        none_relation = tb_with.tools("query_nearby_defects", {"relation": "adjacent_area"})
        self.assertEqual(none_relation["status"], "no_records")
        self.assertEqual(none_relation["records"], [])

        # No-neighbors variant never fabricates comparison evidence.
        empty = tb_without.tools("query_nearby_defects", {})
        self.assertEqual(empty["status"], "no_records")
        self.assertEqual(empty["records"], [])
        self.assertIn("no_comparison_targets_configured", empty["missing"]["reasons"])
        self.assertEqual(empty["selection_scope"]["candidate_targets"], [])
        self.assertTrue(empty["distinctions"]["no_records"])

    def test_future_mismatch_permission_filtering(self):
        fixture = build_four_period_fixture(True)
        context = copy.deepcopy(fixture["context"])
        # Add a future target observation (day after cutoff) and mismatched archive/category rows.
        future_obs = copy.deepcopy(fixture["target_observations"][-1])
        future_obs.update(id="obs-p5-future", day="2026-01-06", task="T-2026-01-06", widthMm=0.35)
        context["observations"].append(future_obs)
        other_archive = copy.deepcopy(fixture["target_observations"][0])
        other_archive.update(id="obs-other-1", archive="A-unlisted")
        context["observations"].append(other_archive)
        wrong_category = copy.deepcopy(fixture["target_observations"][0])
        wrong_category.update(id="obs-cat-1", category="seepage", widthMm=None, areaCm2=120.0)
        context["observations"].append(wrong_category)
        toolbox = build_toolbox(fixture["report"], context=context)

        history = toolbox.tools("query_history", {})
        self.assertEqual(history["status"], "ok")
        ids = [r["observation_id"] for r in history["records"]]
        self.assertEqual(ids, list(OBSERVATION_IDS))
        self.assertNotIn("obs-p5-future", ids)
        self.assertNotIn("obs-other-1", ids)
        self.assertNotIn("obs-cat-1", ids)
        self.assertGreaterEqual(history["filtered"]["future"], 1)
        self.assertGreaterEqual(history["filtered"]["archive_mismatch"], 1)
        self.assertGreaterEqual(history["filtered"]["category_mismatch"], 1)

        measurement = toolbox.tools("query_measurement", {})
        self.assertNotIn("obs-p5-future", [r["observation_id"] for r in measurement["records"]])
        self.assertGreaterEqual(measurement["filtered"]["future"], 1)

        # Explicit future cutoff is refused, not answered from future data.
        future_cutoff = toolbox.tools("query_history", {"as_of_date": "2026-01-06"})
        self.assertEqual(future_cutoff["status"], "request_failed")
        self.assertIn("beyond_cutoff", future_cutoff["missing"]["reasons"])
        self.assertEqual(future_cutoff["records"], [])
        future_day = toolbox.tools("query_measurement", {"day": "2026-01-06"})
        self.assertEqual(future_day["status"], "request_failed")
        self.assertIn("beyond_cutoff", future_day["missing"]["reasons"])

        # Target/category mismatches are refused.
        mismatched_target = toolbox.tools("query_history", {"target_id": "A-unlisted"})
        self.assertEqual(mismatched_target["status"], "request_failed")
        self.assertIn("target_mismatch", mismatched_target["missing"]["reasons"])
        mismatched_category = toolbox.tools("query_history", {"category": "seepage"})
        self.assertEqual(mismatched_category["status"], "request_failed")
        self.assertIn("defect_mismatch", mismatched_category["missing"]["reasons"])

        # Permissions: tool whitelist, archive whitelist and master read flag.
        no_history = build_toolbox(
            fixture["report"],
            context=fixture["context"],
            permissions={"tools": [name for name in TOOL_NAMES if name != "query_history"]},
        )
        denied_tool = no_history.tools("query_history", {})
        self.assertEqual(denied_tool["status"], "request_failed")
        self.assertIn("permission_denied", denied_tool["missing"]["reasons"])
        self.assertEqual(denied_tool["records"], [])
        self.assertTrue(denied_tool["missing"]["permission_denied"])
        self.assertEqual(no_history.tools("query_measurement", {})["status"], "ok")

        target_only = build_toolbox(
            fixture["report"],
            context=fixture["context"],
            permissions={"archives": [ARCHIVE_ID]},
        )
        self.assertEqual(target_only.tools("query_history", {})["status"], "ok")
        denied_nearby = target_only.tools("query_nearby_defects", {})
        self.assertEqual(denied_nearby["status"], "request_failed")
        self.assertIn("permission_denied", denied_nearby["missing"]["reasons"])
        self.assertEqual(denied_nearby["records"], [])
        self.assertGreaterEqual(denied_nearby["filtered"]["permission_denied"], 1)

        read_denied = build_toolbox(
            fixture["report"], context=fixture["context"], permissions={"read": False}
        )
        for name in ("query_history", "query_measurement", "search_knowledge"):
            args = {"query": "裂缝"} if name == "search_knowledge" else {}
            result = read_denied.tools(name, args)
            self.assertEqual(result["status"], "request_failed")
            self.assertIn("permission_denied", result["missing"]["reasons"])

    def test_no_records_not_covered_not_detected_distinctions(self):
        fixture = build_four_period_fixture(True)
        base_context = copy.deepcopy(fixture["context"])

        def context_for(day: str, *, remove_coverage: bool, coverage: str, detection_valid: bool):
            context = copy.deepcopy(base_context)
            context["observations"] = [
                obs for obs in context["observations"]
                if not (obs["archive"] == ARCHIVE_ID and obs["day"] == day)
            ]
            if remove_coverage:
                context["coverage"] = [
                    entry for entry in context["coverage"]
                    if not (entry["archive_id"] == ARCHIVE_ID and entry["day"] == day)
                ]
            else:
                for entry in context["coverage"]:
                    if entry["archive_id"] == ARCHIVE_ID and entry["day"] == day:
                        entry["coverage"] = coverage
                        entry["detection_valid"] = detection_valid
                        entry["task_state"] = "done"
            return context

        # no_records: no observation and no coverage entry for the requested day
        toolbox = build_toolbox(
            fixture["report"],
            context=context_for(DAYS[0], remove_coverage=True, coverage="confirmed", detection_valid=True),
        )
        no_records = toolbox.tools("query_history", {"day": DAYS[0]})
        self.assertEqual(no_records["status"], "no_records")
        self.assertEqual(no_records["records"], [])
        self.assertTrue(no_records["distinctions"]["no_records"])
        self.assertIn(DAYS[0], no_records["missing"]["no_record_days"])

        # not_covered: coverage missing for that day
        toolbox = build_toolbox(
            fixture["report"],
            context=context_for(DAYS[0], remove_coverage=False, coverage="missing", detection_valid=False),
        )
        not_covered = toolbox.tools("query_history", {"day": DAYS[0]})
        self.assertEqual(not_covered["status"], "not_covered")
        self.assertEqual(not_covered["records"], [])
        self.assertTrue(not_covered["distinctions"]["not_covered"])
        self.assertIn(DAYS[0], not_covered["missing"]["not_covered_days"])
        measured = toolbox.tools("query_measurement", {"day": DAYS[0]})
        self.assertEqual(measured["status"], "not_covered")

        # not_detected: task done, coverage confirmed and detection valid, no observation
        toolbox = build_toolbox(
            fixture["report"],
            context=context_for(DAYS[1], remove_coverage=False, coverage="confirmed", detection_valid=True),
        )
        not_detected = toolbox.tools("query_history", {"day": DAYS[1]})
        self.assertEqual(not_detected["status"], "not_detected")
        self.assertEqual(not_detected["records"], [])
        self.assertTrue(not_detected["distinctions"]["not_detected"])
        self.assertIn(DAYS[1], not_detected["missing"]["not_detected_days"])
        measured = toolbox.tools("query_measurement", {"day": DAYS[1]})
        self.assertEqual(measured["status"], "not_detected")

        # Partial coverage on a day with records still reports the coverage gap.
        toolbox = build_toolbox(fixture["report"], context=base_context)
        partial_context = copy.deepcopy(base_context)
        for obs in partial_context["observations"]:
            if obs["archive"] == ARCHIVE_ID and obs["day"] == DAYS[0]:
                obs["coverage"] = "right-right-partial"
        toolbox = build_toolbox(fixture["report"], context=partial_context)
        result = toolbox.tools("query_history", {"day": DAYS[0]})
        self.assertEqual(result["status"], "ok")
        self.assertEqual(len(result["records"]), 1)
        self.assertEqual(result["records"][0]["measurement_conditions"]["coverage_state"], "partial")
        self.assertIn("coverage_partial", result["missing"]["reasons"])


class P2ToolsContextAndArchiveTests(unittest.TestCase):
    def test_context_file_validation_and_hidden_truth_rejection(self):
        fixture, path = write_four_period_context(
            _tempdir(self) / "context.json",
            with_neighbors=True,
        )
        toolbox = build_toolbox(fixture["report"], context_path=path)
        self.assertEqual(toolbox.tools("query_history", {})["status"], "ok")
        self.assertEqual(toolbox.tools("query_nearby_defects", {})["status"], "ok")
        self.assertEqual(toolbox.provenance if hasattr(toolbox, "provenance") else toolbox.snapshot()["schema_version"], CONTEXT_SCHEMA_VERSION)

        # Wrong schema / identity / future cutoff / hidden truth fail closed.
        bad = copy.deepcopy(fixture["context"])
        bad["schema_version"] = "other"
        with self.assertRaises(ContractError):
            validate_context_snapshot(bad, report=fixture["report"])
        bad = copy.deepcopy(fixture["context"])
        bad["archive_id"] = "A-other"
        with self.assertRaises(ContractError) as ctx:
            validate_context_snapshot(bad, report=fixture["report"])
        self.assertEqual(ctx.exception.code, "p2_context_mismatch")
        bad = copy.deepcopy(fixture["context"])
        bad["cutoff_date"] = "2026-01-06"
        with self.assertRaises(ContractError) as ctx:
            validate_context_snapshot(bad, report=fixture["report"])
        self.assertEqual(ctx.exception.code, "p2_context_cutoff_out_of_scope")
        bad = copy.deepcopy(fixture["context"])
        bad["truth"] = {"widthMm": 9.9}
        with self.assertRaises(ContractError):
            validate_context_snapshot(bad, report=fixture["report"])
        bad = copy.deepcopy(fixture["context"])
        bad["observations"][0]["truth"] = 1
        with self.assertRaises(ContractError):
            validate_context_snapshot(bad, report=fixture["report"])
        bad = copy.deepcopy(fixture["context"])
        bad["unknown_key"] = 1
        with self.assertRaises(ContractError):
            validate_context_snapshot(bad, report=fixture["report"])

    def test_archive_store_adapter_cutoff_mismatch_and_no_hidden_truth(self):
        fixture = build_four_period_fixture(False)
        tempdir = _tempdir(self)
        store = tempdir / "archive"
        experiment_root = store / f"exp-{EXPERIMENT_ID}"
        for index, obs in enumerate(fixture["target_observations"]):
            obs_dir = experiment_root / f"obs-{obs['id']}"
            obs_dir.mkdir(parents=True)
            (obs_dir / "record.json").write_text(
                json.dumps(_archive_record(obs), ensure_ascii=False), encoding="utf-8"
            )
        # Future observation after cutoff
        future = copy.deepcopy(fixture["target_observations"][-1])
        future.update(id="obs-future", day="2026-01-06", task="T-2026-01-06")
        obs_dir = experiment_root / "obs-obs-future"
        obs_dir.mkdir(parents=True)
        (obs_dir / "record.json").write_text(json.dumps(_archive_record(future)), encoding="utf-8")
        # Sample-source record is ignored
        sample = copy.deepcopy(fixture["target_observations"][0])
        sample.update(id="obs-sample", archive=ARCHIVE_ID)
        obs_dir = experiment_root / "obs-obs-sample"
        obs_dir.mkdir(parents=True)
        (obs_dir / "record.json").write_text(
            json.dumps(_archive_record(sample, source=0), ensure_ascii=False), encoding="utf-8"
        )
        # Unlisted archive record is filtered as mismatch
        other = copy.deepcopy(fixture["target_observations"][0])
        other.update(id="obs-other", archive="A-other-unlisted")
        obs_dir = experiment_root / "obs-obs-other"
        obs_dir.mkdir(parents=True)
        (obs_dir / "record.json").write_text(json.dumps(_archive_record(other)), encoding="utf-8")

        toolbox = build_toolbox(
            fixture["report"],
            archive_store=store,
            experiment=EXPERIMENT_ID,
            archive=ARCHIVE_ID,
        )
        history = toolbox.tools("query_history", {})
        self.assertEqual(history["status"], "ok")
        self.assertEqual([r["observation_id"] for r in history["records"]], list(OBSERVATION_IDS))
        self.assertEqual([r["measurements"]["widthMm"] for r in history["records"]], list(WIDTHS_MM))
        self.assertNotIn("obs-future", [r["observation_id"] for r in history["records"]])
        self.assertNotIn("obs-other", [r["observation_id"] for r in history["records"]])
        self.assertGreaterEqual(history["filtered"]["future"], 1)
        self.assertGreaterEqual(history["filtered"]["sample_skipped"], 1)
        self.assertGreaterEqual(history["filtered"]["archive_mismatch"], 1)
        # Archive-only periods lack supplemental calibration metadata (null, not fabricated);
        # report periods keep the validated baseline-report calibration values.
        self.assertIsNone(history["records"][0]["measurement_conditions"]["calibration_version"])
        self.assertIsNone(history["records"][1]["measurement_conditions"]["calibration_version"])
        self.assertEqual(history["records"][2]["measurement_conditions"]["calibration_version"], "CAL-A")
        self.assertEqual(history["records"][3]["measurement_conditions"]["calibration_version"], "CAL-B")
        self.assertIn("calibration_unknown", history["missing"]["reasons"])
        self.assertEqual(history["provenance"]["archive_store"]["read_only"], True)
        self.assertEqual(history["provenance"]["archive_store"]["experiment_id"], EXPERIMENT_ID)

        # Related archive can be declared explicitly for nearby queries
        related = [
            {
                "archive_id": NEIGHBOR_ARCHIVES[0],
                "role": "comparison",
                "relation": "same_batch_control",
                "same_batch": SAME_BATCH,
                "distance_m": 1.2,
                "wall": "right",
                "category_group": "crack",
            }
        ]
        neighbor = copy.deepcopy(fixture["target_observations"][0])
        neighbor.update(id="obs-neighbor-p1", archive=NEIGHBOR_ARCHIVES[0])
        obs_dir = experiment_root / f"obs-{neighbor['id']}"
        obs_dir.mkdir(parents=True)
        (obs_dir / "record.json").write_text(json.dumps(_archive_record(neighbor)), encoding="utf-8")
        toolbox2 = build_toolbox(
            fixture["report"],
            archive_store=store,
            experiment=EXPERIMENT_ID,
            archive=ARCHIVE_ID,
            related_archives=related,
        )
        nearby = toolbox2.tools("query_nearby_defects", {})
        self.assertEqual(nearby["status"], "ok")
        self.assertEqual([r["target_id"] for r in nearby["records"]], [NEIGHBOR_ARCHIVES[0]])

        # Hidden truth key inside an archive record fails closed on load.
        store2 = tempdir / "archive-truth"
        exp2 = store2 / f"exp-{EXPERIMENT_ID}"
        obs_dir = exp2 / "obs-obs-p3"
        obs_dir.mkdir(parents=True)
        bad_record = _archive_record(fixture["target_observations"][2])
        bad_record["truth"] = 0.19
        (obs_dir / "record.json").write_text(json.dumps(bad_record), encoding="utf-8")
        with self.assertRaises(ContractError):
            build_toolbox(
                fixture["report"], archive_store=store2, experiment=EXPERIMENT_ID, archive=ARCHIVE_ID
            )

        # Mismatched experiment/archive argument is refused on construction.
        with self.assertRaises(ContractError):
            build_toolbox(
                fixture["report"], archive_store=store, experiment="other-exp", archive=ARCHIVE_ID
            )
        with self.assertRaises(ContractError):
            build_toolbox(
                fixture["report"], archive_store=store, experiment=EXPERIMENT_ID, archive="A-other"
            )


class P2ToolsKnowledgeTests(unittest.TestCase):
    def test_query_fmea_reference_only_chains(self):
        fixture, toolbox = build_four_period_toolbox(True)
        result = toolbox.tools("query_fmea", {})
        self.assertEqual(result["status"], "ok")
        self.assertEqual(len(result["records"]), 1)
        record = result["records"][0]
        self.assertEqual(record["evidence_id"], "E:fmea:FMEA-CRACK-CONC-STRUCT-01")
        self.assertEqual(record["defect_group"], "crack")
        for key in ("component", "mechanism", "indicators", "candidate_causes", "conditions", "measures"):
            self.assertIn(key, record)
            self.assertTrue(record[key])
        self.assertTrue(record["reference_only"])
        self.assertFalse(record["formal_clause"])
        self.assertFalse(record["approved"])
        self.assertEqual(record["approval_status"], "reference_only_not_approved")
        self.assertTrue(record["measures"]["not_auto_recommended"])
        self.assertFalse(result["formal_clause"])
        self.assertTrue(result["reference_only"])
        self.assertEqual(result["reference_seed"]["status"], "loaded")

        water = _water_report()
        water_box = build_toolbox(water, context=None)
        water_result = water_box.tools("query_fmea", {})
        self.assertEqual(water_result["status"], "ok")
        self.assertEqual(
            water_result["records"][0]["evidence_id"], "E:fmea:FMEA-LEAK-CONC-CRACK-01"
        )
        self.assertEqual(water_result["records"][0]["defect_group"], "water")

        # Group mismatch against the report is refused; unavailable seed fails explicitly.
        mismatch = toolbox.tools("query_fmea", {"defect_group": "seepage"})
        self.assertEqual(mismatch["status"], "request_failed")
        self.assertIn("defect_mismatch", mismatch["missing"]["reasons"])
        unavailable = build_toolbox(
            fixture["report"],
            context=fixture["context"],
            reference_seed_path="/nonexistent/reference_seed.json",
        )
        failed = unavailable.tools("query_fmea", {})
        self.assertEqual(failed["status"], "request_failed")
        self.assertIn("reference_seed_unavailable", failed["missing"]["reasons"])
        self.assertEqual(failed["records"], [])

    def test_search_knowledge_zero_approved_and_reference_distinction(self):
        fixture, toolbox = build_four_period_toolbox(True)
        shipped_registry = Path("assessment/knowledge/formal_clauses.json")
        shipped_before = shipped_registry.read_bytes()

        result = toolbox.tools(
            "search_knowledge",
            {
                "query": "裂缝位移怎么测量",
                "as_of_date": TEST_EVAL_DATE,
                "scope": TEST_SCOPE,
            },
        )
        self.assertEqual(result["status"], "ok")
        self.assertTrue(result["records"])
        self.assertTrue(all(r["kind"] == "reference_atom" for r in result["records"]))
        for record in result["records"]:
            self.assertTrue(record["reference_only"])
            self.assertFalse(record["formal_citation"])
            self.assertFalse(record["approved"])
            self.assertEqual(record["approval_status"], "reference_only_not_approved")
            self.assertEqual(record["scope"]["applicability"], "reference_background_only")
            self.assertTrue(record["locator"])
            self.assertIn("corpus_version", record["edition"])
            self.assertTrue(record["source_ids"])
            self.assertEqual(record["evidence_id"], f"E:ref:{record['atom_id']}")
        self.assertEqual(result["formal_retrieval"]["status"], "none_eligible")
        self.assertEqual(result["formal_retrieval"]["registry_eligible_clauses"], 0)
        self.assertTrue(result["approval_distinction"]["zero_approved_is_normal"])
        self.assertEqual(result["approval_distinction"]["approved_formal_clauses"], 0)
        self.assertFalse(result["approval_distinction"]["reference_promoted_to_formal"])
        # Formal evaluation date is independent of the archive cutoff (2026-12-28 > 2026-01-05)
        self.assertEqual(result["formal_retrieval"]["evaluation_reference_date"], TEST_EVAL_DATE)

        unrelated = toolbox.tools("search_knowledge", {"query": "今天天气怎么样"})
        self.assertEqual(unrelated["status"], "no_records")
        self.assertEqual(unrelated["records"], [])
        self.assertIn("no_knowledge_records", unrelated["missing"]["reasons"])

        # LightRAG failure is a real, visible distinction; lexical backend remains available.
        tempdir = _tempdir(self)
        rag_fail = build_toolbox(
            fixture["report"],
            context=fixture["context"],
            lightrag_root=tempdir / "missing-lightrag",
        )
        lightrag_only = rag_fail.tools(
            "search_knowledge", {"query": "裂缝位移怎么测量", "backend": "lightrag"}
        )
        self.assertEqual(lightrag_only["status"], "request_failed")
        self.assertIn("lightrag_unavailable", lightrag_only["missing"]["reasons"])
        self.assertEqual(lightrag_only["records"], [])
        auto = rag_fail.tools(
            "search_knowledge", {"query": "裂缝位移怎么测量", "backend": "auto"}
        )
        self.assertEqual(auto["status"], "ok")
        self.assertTrue(auto["records"])
        self.assertEqual(auto["reference_retrieval"]["backends"]["lightrag"]["status"], "unavailable")
        self.assertIn("lightrag_unavailable", auto["missing"]["reasons"])
        lexical = rag_fail.tools(
            "search_knowledge", {"query": "裂缝位移怎么测量", "backend": "lexical"}
        )
        self.assertEqual(lexical["status"], "ok")
        self.assertEqual(lexical["reference_retrieval"]["backends"]["lexical"]["status"], "ok")

        self.assertEqual(shipped_registry.read_bytes(), shipped_before)

    def test_search_knowledge_temp_approved_clause_isolation_and_applicability(self):
        fixture, base_tb = build_four_period_toolbox(True)
        tempdir = _tempdir(self)
        registry_path = tempdir / "test_registry.json"
        registry_path.write_text(
            json.dumps(_registry([_clause("CL-TEST-001")]), ensure_ascii=False), encoding="utf-8"
        )
        shipped_before = Path("assessment/knowledge/formal_clauses.json").read_bytes()

        toolbox = build_toolbox(
            fixture["report"],
            context=fixture["context"],
            formal_registry_path=registry_path,
        )
        hit = toolbox.tools(
            "search_knowledge",
            {
                "query": "synthetic test excerpt standard",
                "as_of_date": TEST_EVAL_DATE,
                "scope": TEST_SCOPE,
            },
        )
        self.assertEqual(hit["status"], "ok")
        formal_records = [r for r in hit["records"] if r["kind"] == "formal_clause"]
        self.assertEqual(len(formal_records), 1)
        clause = formal_records[0]
        self.assertEqual(clause["evidence_id"], "E:formal:CL-TEST-001")
        self.assertEqual(clause["clause_id"], "CL-TEST-001")
        self.assertEqual(clause["source_version"], "TEST-EDITION-2026")
        self.assertEqual(clause["edition"], "TEST-EDITION-2026")
        self.assertEqual(clause["locator"], "TEST-ARTICLE-CL-TEST-001")
        self.assertEqual(clause["approval_status"], "approved_by_human")
        self.assertTrue(clause["approved_by_human"])
        self.assertTrue(clause["formal_citation"])
        self.assertFalse(clause["reference_only"])
        self.assertTrue(clause["approved"])
        self.assertEqual(clause["scope"]["target_types"], [TEST_SCOPE])
        self.assertEqual(hit["formal_retrieval"]["status"], "available")
        self.assertEqual(hit["formal_retrieval"]["matched_clauses"], 1)
        self.assertEqual(hit["approval_distinction"]["approved_formal_clauses"], 1)
        self.assertTrue(hit["approval_distinction"]["zero_approved_is_normal"])

        # Unrelated query: approved clause exists but is not relevant -> no formal record, no fabrication.
        unrelated_query = toolbox.tools(
            "search_knowledge",
            {
                "query": "今天天气怎么样",
                "as_of_date": TEST_EVAL_DATE,
                "scope": TEST_SCOPE,
            },
        )
        self.assertEqual(unrelated_query["status"], "no_records")
        self.assertEqual(
            [r for r in unrelated_query["records"] if r["kind"] == "formal_clause"], []
        )
        self.assertEqual(unrelated_query["formal_retrieval"]["matched_clauses"], 0)
        self.assertIn("formal_approved_but_no_query_match", unrelated_query["missing"]["reasons"])

        # Applicability rejection: expired date and wrong scope yield none_eligible.
        for options in (
            {"as_of_date": "2020-01-01", "scope": TEST_SCOPE},
            {"as_of_date": TEST_EVAL_DATE, "scope": "highway_tunnel"},
        ):
            with self.subTest(options=options):
                rejected = toolbox.tools(
                    "search_knowledge",
                    {"query": "synthetic test excerpt standard", **options},
                )
                self.assertEqual(rejected["formal_retrieval"]["status"], "none_eligible")
                self.assertEqual(
                    [r for r in rejected["records"] if r["kind"] == "formal_clause"], []
                )

        # Missing explicit formal args: normal not_configured, never inferred from archive dates.
        no_args = toolbox.tools("search_knowledge", {"query": "synthetic test excerpt standard"})
        self.assertEqual(no_args["formal_retrieval"]["status"], "not_configured")
        self.assertEqual(
            [r for r in no_args["records"] if r["kind"] == "formal_clause"], []
        )

        # Pending / unapproved clause stays isolated and is excluded.
        pending = _clause("CL-TEST-PENDING")
        pending["review"] = {
            "status": "pending_human_approval",
            "approved_by_human": False,
            "reviewed_by": None,
            "reviewed_on": None,
        }
        pending_path = tempdir / "pending_registry.json"
        pending_path.write_text(
            json.dumps(_registry([pending]), ensure_ascii=False), encoding="utf-8"
        )
        pending_tb = build_toolbox(
            fixture["report"], context=fixture["context"], formal_registry_path=pending_path
        )
        pending_result = pending_tb.tools(
            "search_knowledge",
            {
                "query": "synthetic test excerpt standard",
                "as_of_date": TEST_EVAL_DATE,
                "scope": TEST_SCOPE,
            },
        )
        self.assertEqual(pending_result["formal_retrieval"]["status"], "none_eligible")
        self.assertEqual(
            [r for r in pending_result["records"] if r["kind"] == "formal_clause"], []
        )

        # The shipped registry remains untouched (0 approved clauses).
        self.assertEqual(Path("assessment/knowledge/formal_clauses.json").read_bytes(), shipped_before)
        shipped = json.loads(Path("assessment/knowledge/formal_clauses.json").read_text(encoding="utf-8"))
        self.assertEqual(shipped["clauses"], [])
        # Default toolbox still sees zero approved clauses.
        default_result = base_tb.tools(
            "search_knowledge",
            {"query": "synthetic test excerpt standard", "as_of_date": TEST_EVAL_DATE, "scope": TEST_SCOPE},
        )
        self.assertEqual(default_result["formal_retrieval"]["status"], "none_eligible")

    def test_query_fmea_no_records_for_empty_report(self):
        report, _ = build_report(
            validate_request(base_request(observations=[], tasks=[]))
        )
        toolbox = build_toolbox(report)
        result = toolbox.tools("query_fmea", {})
        self.assertEqual(result["status"], "no_records")
        self.assertEqual(result["records"], [])
        self.assertIn("defect_group_unknown", result["missing"]["reasons"])


class P2ToolsRecheckTests(unittest.TestCase):
    def _setup(self):
        fixture = build_four_period_fixture(True)
        tempdir = _tempdir(self)
        queue_path = tempdir / "recheck_queue.json"
        toolbox = build_toolbox(
            fixture["report"],
            context=fixture["context"],
            recheck_queue_path=queue_path,
            known_hypotheses=["H_共同测量偏差", "H_局部真实变化"],
        )
        neighbor = toolbox.tools("query_nearby_defects", {})["records"][0]["evidence_id"]
        return fixture, toolbox, queue_path, neighbor

    def test_propose_does_not_write_and_queue_requires_explicit_confirmation(self):
        fixture, toolbox, queue_path, neighbor = self._setup()
        args = {
            "hypothesis_ids": ["H_共同测量偏差", "H_局部真实变化"],
            "verification_condition": "取得有效标定并复测同批次对照点与目标点",
            "action": "优先核查标定版本并同条件复测同批次对照点，再复测目标点。",
            "reason": "多处测值同向变化，单独复测目标点难以区分共同偏差与局部变化。",
            "evidence_ids": ["calibration_mismatch", neighbor],
            "mandatory": True,
            "priority": "high",
        }
        proposed = toolbox.tools("request_recheck", args)
        self.assertEqual(proposed["status"], "ok")
        self.assertEqual(len(proposed["records"]), 1)
        record = proposed["records"][0]
        self.assertEqual(record["kind"], "recheck_request")
        self.assertEqual(record["status"], "proposed")
        self.assertFalse(record["queued"])
        self.assertFalse(record["machine_action"])
        self.assertFalse(record["device_control"])
        self.assertEqual(record["hypothesis_ids"], ["H_共同测量偏差", "H_局部真实变化"])
        self.assertTrue(record["recheck_id"].startswith("RQ-"))
        self.assertEqual(record["evidence_id"], f"E:recheck:{record['recheck_id']}")
        self.assertFalse(proposed["queued"])
        self.assertFalse(proposed["write_performed"])
        self.assertFalse(proposed["machine_action"])
        self.assertFalse(proposed["device_control"])
        self.assertFalse(queue_path.exists())

        unconfirmed = toolbox.tools("request_recheck", {**args, "mode": "queue"})
        self.assertEqual(unconfirmed["status"], "request_failed")
        self.assertIn("confirmation_required", unconfirmed["missing"]["reasons"])
        self.assertFalse(queue_path.exists())

        queued = toolbox.tools("request_recheck", {**args, "mode": "queue", "confirmed": True})
        self.assertEqual(queued["status"], "ok")
        self.assertTrue(queued["queued"])
        self.assertTrue(queued["write_performed"])
        self.assertTrue(queued["created"])
        self.assertTrue(queue_path.is_file())
        queue_doc = json.loads(queue_path.read_text(encoding="utf-8"))
        self.assertEqual(queue_doc["schema_version"], "p2-recheck-queue-v1")
        self.assertEqual(queue_doc["assessment_id"], fixture["report"]["assessment_id"])
        self.assertEqual(len(queue_doc["items"]), 1)
        item = queue_doc["items"][0]
        self.assertEqual(item["status"], "queued")
        self.assertFalse(item["machine_action"])
        self.assertFalse(item["device_control"])
        self.assertEqual(item["hypothesis_ids"], ["H_共同测量偏差", "H_局部真实变化"])

        # Idempotent repeat: no duplicate, no rewrite conflict.
        repeat = toolbox.tools("request_recheck", {**args, "mode": "queue", "confirmed": True})
        self.assertEqual(repeat["status"], "ok")
        self.assertFalse(repeat["created"])
        self.assertFalse(repeat["write_performed"])
        self.assertEqual(len(json.loads(queue_path.read_text(encoding="utf-8"))["items"]), 1)

        # Second distinct request appends and preserves the first.
        second_args = {**args, "action": "补拍同区域覆盖证据后再比较。", "priority": "normal"}
        second = toolbox.tools("request_recheck", {**second_args, "mode": "queue", "confirmed": True})
        self.assertEqual(second["status"], "ok")
        self.assertTrue(second["created"])
        items = json.loads(queue_path.read_text(encoding="utf-8"))["items"]
        self.assertEqual(len(items), 2)
        self.assertIn(record["recheck_id"], [i["recheck_id"] for i in items])

    def test_queue_validation_permissions_and_no_machine_actions(self):
        fixture, toolbox, queue_path, neighbor = self._setup()
        valid = {
            "hypothesis_ids": ["H_共同测量偏差"],
            "verification_condition": "取得有效标定与同条件复测记录",
            "action": "核查标定并复测对照点。",
            "evidence_ids": ["calibration_mismatch"],
        }
        unknown_hyp = toolbox.tools("request_recheck", {**valid, "hypothesis_ids": ["H-unknown"]})
        self.assertEqual(unknown_hyp["status"], "request_failed")
        self.assertIn("unknown_hypothesis", unknown_hyp["missing"]["reasons"])
        missing_condition = toolbox.tools("request_recheck", {k: v for k, v in valid.items() if k != "verification_condition"})
        self.assertEqual(missing_condition["status"], "request_failed")
        self.assertIn("invalid_argument", missing_condition["missing"]["reasons"])
        unknown_evidence = toolbox.tools("request_recheck", {**valid, "evidence_ids": ["E:does-not-exist"]})
        self.assertEqual(unknown_evidence["status"], "request_failed")
        self.assertIn("unknown_evidence_id", unknown_evidence["missing"]["reasons"])
        machine = toolbox.tools("request_recheck", {**valid, "mode": "queue", "confirmed": True, "device": "motor"})
        self.assertEqual(machine["status"], "request_failed")
        self.assertIn("machine_action_forbidden", machine["missing"]["reasons"])
        self.assertFalse(queue_path.exists())

        # No configured queue path -> explicit failure, no write.
        no_queue = build_toolbox(
            fixture["report"],
            context=fixture["context"],
            known_hypotheses=["H_共同测量偏差"],
        )
        failed_queue = no_queue.tools("request_recheck", {**valid, "mode": "queue", "confirmed": True})
        self.assertEqual(failed_queue["status"], "request_failed")
        self.assertIn("queue_not_configured", failed_queue["missing"]["reasons"])

        # Tool permission denial
        denied = build_toolbox(
            fixture["report"],
            context=fixture["context"],
            recheck_queue_path=queue_path,
            known_hypotheses=["H_共同测量偏差"],
            permissions={"tools": [name for name in TOOL_NAMES if name != "request_recheck"]},
        )
        denied_result = denied.tools("request_recheck", valid)
        self.assertEqual(denied_result["status"], "request_failed")
        self.assertIn("permission_denied", denied_result["missing"]["reasons"])
        self.assertFalse(queue_path.exists())

        # Existing queue with different assessment/target is refused, not overwritten.
        queue_path.write_text(
            json.dumps(
                {
                    "schema_version": "p2-recheck-queue-v1",
                    "assessment_id": "AS-other",
                    "experiment_id": fixture["report"]["experiment_id"],
                    "target_archive_id": ARCHIVE_ID,
                    "items": [],
                }
            ),
            encoding="utf-8",
        )
        before = queue_path.read_bytes()
        mismatch = toolbox.tools("request_recheck", {**valid, "mode": "queue", "confirmed": True})
        self.assertEqual(mismatch["status"], "request_failed")
        self.assertIn("queue_mismatch", mismatch["missing"]["reasons"])
        self.assertEqual(queue_path.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
