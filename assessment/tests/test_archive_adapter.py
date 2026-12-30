"""Unity B-side archive adapter tests (synthetic store, no tracked data copies)."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from assessment.archive_adapter import load_archive_request
from assessment.contracts import ContractError
from assessment.tests.helpers import REPO_ROOT


def archive_record(obs_id: str, day: str, archive, decision: int, **overrides) -> dict:
    record = {
        "id": obs_id,
        "task": "T-day-" + day,
        "day": day,
        "frame": "F1",
        "camera": "right",
        "category": "crack",
        "archive": archive,
        "decision": decision,
        "source": 1,
        "capturedSec": 1000.0,
        "stoppedSec": 0.8,
        "xM": 6.0,
        "yM": 2.5,
        "zM": 16.0,
        "confidence": 0.8,
        "lengthMm": 1000.0,
        "widthMm": None,
        "areaCm2": None,
        "coverage": "right-right",
        "missingReason": None,
    }
    record.update(overrides)
    return record


class ArchiveFixture:
    def __init__(self, root: Path):
        self.root = root
        self.store = root / "Inspection"
        self.tasks = root / "tasks"
        self.tasks.mkdir(parents=True, exist_ok=True)
        self.store.mkdir(parents=True, exist_ok=True)

    def add_obs(self, experiment: str, obs_id: str, record: dict, *, photo: bool = True) -> Path:
        folder = self.store / ("exp-" + experiment) / ("obs-" + obs_id)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "record.json").write_text(
            json.dumps(record, ensure_ascii=False), encoding="utf-8"
        )
        if photo:
            (folder / "photo.png").write_bytes(b"not-read-by-adapter")
        return folder

    def add_task(self, filename: str, payload: dict) -> None:
        (self.tasks / filename).write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    def build_default(self):
        self.add_obs("expA", "obsbase", archive_record("obsbase", "2026-01-02", "A-123", 1))
        self.add_obs(
            "expA",
            "obsreview",
            archive_record("obsreview", "2026-01-03", "A-123", 2, lengthMm=1010.0),
        )
        self.add_obs(
            "expA",
            "obspending",
            archive_record(
                "obspending", "2026-01-03", None, 0, coverage="right-right-partial"
            ),
        )
        # Noise rows that must be excluded without being read as history facts.
        self.add_obs(
            "expA",
            "obssample",
            archive_record("obssample", "2026-01-03", "A-123", 2, source=0, lengthMm=9999.0),
        )
        self.add_obs(
            "expA",
            "obsotherarchive",
            archive_record("obsotherarchive", "2026-01-03", "A-999", 1, lengthMm=8888.0),
        )
        self.add_obs(
            "expA",
            "obsotherday",
            archive_record("obsotherday", "2026-01-04", "A-123", 1, lengthMm=7777.0),
        )
        # Another experiment must never be mixed in.
        self.add_obs(
            "otherExp",
            "obsexternal",
            archive_record("obsexternal", "2026-01-03", "A-123", 1, lengthMm=6666.0),
        )
        # Decoy evaluation/summary/C-archive files that the adapter must not read.
        exp_root = self.store / "exp-expA"
        (exp_root / "evaluation.csv").write_text("truth,decoy-truth-value\n", encoding="utf-8")
        (exp_root / "summary.csv").write_text("summary,decoy-summary-value\n", encoding="utf-8")
        (exp_root / "archive.json").write_text(
            json.dumps({"rows": [{"sim_length_mm": 5555.0}]}), encoding="utf-8"
        )
        self.add_task(
            "T1.json",
            {"taskId": "T1", "experiment": "expA", "day": 2, "confirmed": 1, "stops": []},
        )
        self.add_task(
            "T2.json",
            {"taskId": "T2", "experiment": "expA", "day": 3, "confirmed": 1, "stops": []},
        )
        self.add_task(
            "T3.json",
            {"taskId": "T3", "experiment": "otherExp", "day": 2, "confirmed": 1, "stops": []},
        )
        self.add_task(
            "T4.json",
            {"taskId": "T4", "experiment": "expA", "day": 4, "confirmed": 1, "stops": []},
        )


def run_cli(*args: str):
    return subprocess.run(
        [sys.executable, "-m", "assessment.cli", *args],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
    )


class ArchiveAdapterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.fixture = ArchiveFixture(self.root)
        self.fixture.build_default()

    def tearDown(self):
        self.tmp.cleanup()

    def test_load_archive_request_selects_explicit_slice(self):
        request = load_archive_request(
            self.fixture.store,
            "expA",
            "A-123",
            "2026-01-02",
            "2026-01-03",
            tasks_dir=self.fixture.tasks,
        )
        ids = [obs["id"] for obs in request["observations"]]
        self.assertEqual(ids, ["obsbase", "obspending", "obsreview"])
        active_ids = [obs["id"] for obs in request["observations"] if obs["decision"] != "review"]
        self.assertEqual(active_ids, ["obsbase", "obsreview"])
        pending = [obs for obs in request["observations"] if obs["decision"] == "review"]
        self.assertEqual(pending[0]["id"], "obspending")
        self.assertTrue(all(obs["source"] == "inference" for obs in request["observations"]))
        self.assertEqual([obs["photo"] for obs in request["observations"]], [
            "obs-obsbase/photo.png",
            "obs-obspending/photo.png",
            "obs-obsreview/photo.png",
        ])
        self.assertEqual([task["task_id"] for task in request["tasks"]], ["T1", "T2"])
        self.assertTrue(all(task["state"] == "done" for task in request["tasks"]))

    def test_cli_archive_mode_writes_report_and_ignores_decoys(self):
        out = self.root / "out"
        result = run_cli(
            "--archive-store", str(self.fixture.store),
            "--experiment", "expA",
            "--archive", "A-123",
            "--baseline-day", "2026-01-02",
            "--review-day", "2026-01-03",
            "--tasks-dir", str(self.fixture.tasks),
            "--out", str(out),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        summary = json.loads(result.stdout)
        report_dir = Path(summary["report_dir"])
        self.assertTrue((report_dir / "input.json").is_file())
        self.assertTrue((report_dir / "result.json").is_file())
        self.assertTrue((report_dir / "status.json").is_file())
        self.assertTrue((report_dir / "report.md").is_file())
        self.assertEqual(summary["experiment_id"], "expA")
        self.assertEqual(summary["archive_id"], "A-123")
        self.assertEqual(summary["report_status"], "needs_review")

        result_text = (report_dir / "result.json").read_text(encoding="utf-8")
        input_text = (report_dir / "input.json").read_text(encoding="utf-8")
        for forbidden in (
            "9999", "8888", "7777", "6666", "5555",
            "decoy-truth-value", "decoy-summary-value", "sim_length_mm",
            "obssample", "obsotherarchive", "obsotherday", "obsexternal",
        ):
            self.assertNotIn(forbidden, result_text)
            self.assertNotIn(forbidden, input_text)

        result_json = json.loads(result_text)
        status_json = json.loads((report_dir / "status.json").read_text(encoding="utf-8"))
        self.assertEqual(result_json["observation_ids"], ["obsbase", "obsreview"])
        self.assertEqual([item["id"] for item in result_json["pending_review"]], ["obspending"])
        self.assertEqual(status_json["task_state_summary"], {"2026-01-02": "done", "2026-01-03": "done"})
        self.assertEqual(sorted(status_json["task_states"]["2026-01-02"][0].keys()), ["state", "task_id"])
        length = next(c for c in result_json["changes"] if c["metric"] == "length")
        self.assertTrue(length["raw_delta_allowed"])
        self.assertEqual(length["raw_delta"], 10.0)
        self.assertIsNone(length["trend"])
        self.assertTrue(length["comparable"])  # active pair has matching complete coverage/content
        self.assertEqual(length["status"], "raw_only_unconfigured")

    def test_cli_without_tasks_dir_records_task_unknown(self):
        out = self.root / "out-no-tasks"
        result = run_cli(
            "--archive-store", str(self.fixture.store),
            "--experiment", "expA",
            "--archive", "A-123",
            "--baseline-day", "2026-01-02",
            "--review-day", "2026-01-03",
            "--out", str(out),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        summary = json.loads(result.stdout)
        status = json.loads((Path(summary["report_dir"]) / "status.json").read_text(encoding="utf-8"))
        report = json.loads((Path(summary["report_dir"]) / "result.json").read_text(encoding="utf-8"))
        self.assertEqual(status["task_states"], {"2026-01-02": [], "2026-01-03": []})
        self.assertEqual(status["task_state_summary"], {"2026-01-02": "unknown", "2026-01-03": "unknown"})
        codes = {gap["code"] for gap in report["missing_evidence"]}
        self.assertIn("task_state_unknown", codes)

    def test_missing_photo_is_evidence_gap(self):
        self.fixture.add_obs(
            "expA",
            "obsnophoto",
            archive_record("obsnophoto", "2026-01-02", "A-123", 1),
            photo=False,
        )
        request = load_archive_request(
            self.fixture.store, "expA", "A-123", "2026-01-02", "2026-01-03"
        )
        obs = next(o for o in request["observations"] if o["id"] == "obsnophoto")
        self.assertIsNone(obs["photo"])

    def test_unknown_or_truth_record_field_rejected(self):
        bad = archive_record("obsbad", "2026-01-02", "A-123", 1)
        bad["sim_length_mm"] = 123.0
        self.fixture.add_obs("expA", "obsbad", bad)
        with self.assertRaises(ContractError) as ctx:
            load_archive_request(self.fixture.store, "expA", "A-123", "2026-01-02", "2026-01-03")
        self.assertEqual(ctx.exception.code, "forbidden_field")

        import shutil
        shutil.rmtree(self.fixture.store / "exp-expA" / "obs-obsbad")
        self.fixture.add_obs(
            "expA",
            "obsbad2",
            archive_record("obsbad2", "2026-01-02", "A-123", 1, unexpected="x"),
        )
        with self.assertRaises(ContractError) as ctx:
            load_archive_request(self.fixture.store, "expA", "A-123", "2026-01-02", "2026-01-03")
        self.assertEqual(ctx.exception.code, "unknown_field")

    def test_folder_record_conflict_rejected(self):
        folder = self.fixture.store / "exp-expA" / "obs-mismatch"
        folder.mkdir(parents=True)
        (folder / "record.json").write_text(
            json.dumps(archive_record("otherid", "2026-01-02", "A-123", 1)), encoding="utf-8"
        )
        (folder / "photo.png").write_bytes(b"x")
        with self.assertRaises(ContractError) as ctx:
            load_archive_request(self.fixture.store, "expA", "A-123", "2026-01-02", "2026-01-03")
        self.assertEqual(ctx.exception.code, "archive_record_conflict")

    def test_unrelated_obs_unknown_fields_do_not_fail_selected_assessment(self):
        self.fixture.add_obs(
            "expA",
            "obsunkday",
            archive_record(
                "obsunkday", "2026-01-04", "A-123", 1, future_note="TOLERATED-DAY"
            ),
        )
        self.fixture.add_obs(
            "expA",
            "obsunkarchive",
            archive_record(
                "obsunkarchive", "2026-01-03", "A-999", 1, extra_nested={"note": "TOLERATED-ARCHIVE"}
            ),
        )
        self.fixture.add_obs(
            "expA",
            "obsunksample",
            archive_record(
                "obsunksample", "2026-01-03", "A-123", 2, source=0, extra_sample="TOLERATED-SAMPLE"
            ),
        )
        request = load_archive_request(
            self.fixture.store,
            "expA",
            "A-123",
            "2026-01-02",
            "2026-01-03",
            tasks_dir=self.fixture.tasks,
        )
        self.assertEqual(
            [obs["id"] for obs in request["observations"]],
            ["obsbase", "obspending", "obsreview"],
        )

        out = self.root / "out-unrelated-unknown"
        result = run_cli(
            "--archive-store", str(self.fixture.store),
            "--experiment", "expA",
            "--archive", "A-123",
            "--baseline-day", "2026-01-02",
            "--review-day", "2026-01-03",
            "--tasks-dir", str(self.fixture.tasks),
            "--out", str(out),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        summary = json.loads(result.stdout)
        report_dir = Path(summary["report_dir"])
        report = json.loads((report_dir / "result.json").read_text(encoding="utf-8"))
        self.assertEqual(report["observation_ids"], ["obsbase", "obsreview"])
        combined = (report_dir / "result.json").read_text(encoding="utf-8") + (
            report_dir / "input.json"
        ).read_text(encoding="utf-8")
        for marker in ("TOLERATED-DAY", "TOLERATED-ARCHIVE", "TOLERATED-SAMPLE", "obsunk"):
            self.assertNotIn(marker, combined)

    def test_selected_obs_unknown_field_rejected_by_cli(self):
        self.fixture.add_obs(
            "expA",
            "obsselectedunknown",
            archive_record("obsselectedunknown", "2026-01-02", "A-123", 1, unexpected="x"),
        )
        out = self.root / "out-selected-unknown"
        result = run_cli(
            "--archive-store", str(self.fixture.store),
            "--experiment", "expA",
            "--archive", "A-123",
            "--baseline-day", "2026-01-02",
            "--review-day", "2026-01-03",
            "--out", str(out),
        )
        self.assertEqual(result.returncode, 2)
        self.assertEqual(json.loads(result.stderr)["error"], "unknown_field")
        self.assertFalse(out.exists())

    def test_unrelated_obs_truth_field_still_rejected_by_cli(self):
        self.fixture.add_obs(
            "expA",
            "obsunrelatedtruth",
            archive_record(
                "obsunrelatedtruth",
                "2026-01-04",
                "A-999",
                1,
                source=0,
                truth={"sim_length_mm": 123.0},
            ),
        )
        with self.assertRaises(ContractError) as ctx:
            load_archive_request(self.fixture.store, "expA", "A-123", "2026-01-02", "2026-01-03")
        self.assertEqual(ctx.exception.code, "forbidden_field")

        out = self.root / "out-truth"
        result = run_cli(
            "--archive-store", str(self.fixture.store),
            "--experiment", "expA",
            "--archive", "A-123",
            "--baseline-day", "2026-01-02",
            "--review-day", "2026-01-03",
            "--out", str(out),
        )
        self.assertEqual(result.returncode, 2)
        self.assertEqual(json.loads(result.stderr)["error"], "forbidden_field")
        self.assertFalse(out.exists())

    def test_unrelated_obs_folder_id_conflict_still_rejected(self):
        folder = self.fixture.store / "exp-expA" / "obs-unrelated-mismatch"
        folder.mkdir(parents=True)
        (folder / "record.json").write_text(
            json.dumps(
                archive_record(
                    "differentid",
                    "2026-01-04",
                    "A-999",
                    1,
                    source=0,
                    extra_field="ignored-only-after-id-check",
                )
            ),
            encoding="utf-8",
        )
        (folder / "photo.png").write_bytes(b"x")
        with self.assertRaises(ContractError) as ctx:
            load_archive_request(self.fixture.store, "expA", "A-123", "2026-01-02", "2026-01-03")
        self.assertEqual(ctx.exception.code, "archive_record_conflict")

    def test_missing_store_rejected_by_cli(self):
        out = self.root / "out-missing"
        result = run_cli(
            "--archive-store", str(self.root / "does-not-exist"),
            "--experiment", "expA",
            "--archive", "A-123",
            "--baseline-day", "2026-01-02",
            "--review-day", "2026-01-03",
            "--out", str(out),
        )
        self.assertEqual(result.returncode, 2)
        self.assertEqual(json.loads(result.stderr)["error"], "archive_store_missing")

    def test_sample_only_archive_has_no_history(self):
        empty_root = self.root / "sample-only"
        fixture = ArchiveFixture(empty_root)
        fixture.add_obs(
            "expS",
            "obs-sample-only",
            archive_record("obs-sample-only", "2026-01-02", "A-S", 1, source=0),
        )
        request = load_archive_request(
            fixture.store, "expS", "A-S", "2026-01-02", "2026-01-03"
        )
        self.assertEqual(request["observations"], [])


class CliInputTests(unittest.TestCase):
    def test_cli_input_mode_and_reuse(self):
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
            payload = json.loads(first.stdout)
            self.assertFalse(payload["reused"])
            report_dir = Path(payload["report_dir"])
            self.assertEqual(report_dir, out / "fixture-exp" / payload["assessment_id"])
            self.assertEqual(
                sorted(p.name for p in report_dir.iterdir()),
                ["input.json", "report.md", "result.json", "status.json"],
            )
            report_before = (report_dir / "result.json").read_text(encoding="utf-8")
            status_before = (report_dir / "status.json").read_text(encoding="utf-8")

            second = run_cli(*args)
            self.assertEqual(second.returncode, 0, second.stderr)
            payload2 = json.loads(second.stdout)
            self.assertTrue(payload2["reused"])
            self.assertEqual(payload2["assessment_id"], payload["assessment_id"])
            self.assertEqual(payload2["generated_at"], payload["generated_at"])
            self.assertEqual((report_dir / "result.json").read_text(encoding="utf-8"), report_before)
            self.assertEqual((report_dir / "status.json").read_text(encoding="utf-8"), status_before)

    def test_cli_rejects_truth_injection_and_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            req = json.loads(
                (REPO_ROOT / "assessment" / "examples" / "snapshot_crack_gap.json").read_text(
                    encoding="utf-8"
                )
            )
            req["truth"] = {"growth_mm": 590.3}
            path = Path(tmp) / "bad.json"
            path.write_text(json.dumps(req, ensure_ascii=False), encoding="utf-8")
            out = Path(tmp) / "out"
            result = run_cli("--input", str(path), "--out", str(out))
            self.assertEqual(result.returncode, 2)
            error = json.loads(result.stderr)
            self.assertEqual(error["error"], "forbidden_field")
            self.assertFalse(out.exists())

    def test_cli_rejects_unknown_field(self):
        with tempfile.TemporaryDirectory() as tmp:
            req = json.loads(
                (REPO_ROOT / "assessment" / "examples" / "snapshot_crack_gap.json").read_text(
                    encoding="utf-8"
                )
            )
            req["observations"][0]["mystery"] = 1
            path = Path(tmp) / "bad.json"
            path.write_text(json.dumps(req, ensure_ascii=False), encoding="utf-8")
            result = run_cli("--input", str(path), "--out", str(Path(tmp) / "out"))
            self.assertEqual(result.returncode, 2)
            self.assertEqual(json.loads(result.stderr)["error"], "unknown_field")

    def test_cli_mixed_modes_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = run_cli(
                "--input",
                str(REPO_ROOT / "assessment" / "examples" / "snapshot_crack_gap.json"),
                "--archive-store",
                tmp,
                "--out",
                str(Path(tmp) / "out"),
            )
            self.assertEqual(result.returncode, 2)
            self.assertEqual(json.loads(result.stderr)["error"], "mixed_input_modes")

    def test_cli_missing_archive_args_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = run_cli("--out", str(Path(tmp) / "out"))
            self.assertEqual(result.returncode, 2)
            self.assertEqual(json.loads(result.stderr)["error"], "missing_archive_arguments")

    def test_cli_output_path_file_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_file = Path(tmp) / "not-a-dir"
            out_file.write_text("x", encoding="utf-8")
            result = run_cli(
                "--input",
                str(REPO_ROOT / "assessment" / "examples" / "snapshot_crack_gap.json"),
                "--out",
                str(out_file),
            )
            self.assertEqual(result.returncode, 2)
            self.assertEqual(json.loads(result.stderr)["error"], "output_path_invalid")

    def test_cli_invalid_json_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.json"
            path.write_text("{not json", encoding="utf-8")
            result = run_cli("--input", str(path), "--out", str(Path(tmp) / "out"))
            self.assertEqual(result.returncode, 2)
            self.assertEqual(json.loads(result.stderr)["error"], "invalid_json")

    def test_cli_invalid_utf8_input_returns_structured_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad-utf8.json"
            path.write_bytes(b'{"schema_version": "1.0", "experiment_id": "\xff"}')
            out = Path(tmp) / "out"
            result = run_cli("--input", str(path), "--out", str(out))
            self.assertEqual(result.returncode, 2)
            error = json.loads(result.stderr)
            self.assertEqual(error["error"], "input_unreadable")
            self.assertIn("UTF-8", error["message"])
            self.assertFalse(out.exists())

    def test_cli_rejects_edited_result_and_rewrites(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            args = (
                "--input",
                str(REPO_ROOT / "assessment" / "examples" / "snapshot_crack_gap.json"),
                "--out",
                str(out),
            )
            first = run_cli(*args)
            self.assertEqual(first.returncode, 0, first.stderr)
            payload = json.loads(first.stdout)
            report_dir = Path(payload["report_dir"])
            result_path = report_dir / "result.json"
            result = json.loads(result_path.read_text(encoding="utf-8"))
            result["followup_actions"].append("EDITED-REPORT-MARKER")
            result_path.write_text(
                json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
            )

            second = run_cli(*args)
            self.assertEqual(second.returncode, 0, second.stderr)
            payload2 = json.loads(second.stdout)
            self.assertFalse(payload2["reused"])
            fresh = json.loads(result_path.read_text(encoding="utf-8"))
            self.assertNotIn("EDITED-REPORT-MARKER", fresh["followup_actions"])

            third = run_cli(*args)
            self.assertEqual(third.returncode, 0, third.stderr)
            self.assertTrue(json.loads(third.stdout)["reused"])

    def test_cli_rejects_mixed_generation_result_and_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            args = (
                "--input",
                str(REPO_ROOT / "assessment" / "examples" / "snapshot_crack_gap.json"),
                "--out",
                str(out),
            )
            first = run_cli(*args)
            self.assertEqual(first.returncode, 0, first.stderr)
            payload = json.loads(first.stdout)
            report_dir = Path(payload["report_dir"])
            result_path = report_dir / "result.json"
            status_path = report_dir / "status.json"
            result = json.loads(result_path.read_text(encoding="utf-8"))
            result["generated_at"] = "1999-01-01T00:00:00Z"
            result_path.write_text(
                json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
            )

            second = run_cli(*args)
            self.assertEqual(second.returncode, 0, second.stderr)
            self.assertFalse(json.loads(second.stdout)["reused"])
            fresh_result = json.loads(result_path.read_text(encoding="utf-8"))
            fresh_status = json.loads(status_path.read_text(encoding="utf-8"))
            self.assertEqual(fresh_result["generated_at"], fresh_status["generated_at"])
            self.assertNotEqual(fresh_result["generated_at"], "1999-01-01T00:00:00Z")

    def test_cli_rewrite_sweeps_only_own_stale_temp_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            args = (
                "--input",
                str(REPO_ROOT / "assessment" / "examples" / "snapshot_crack_gap.json"),
                "--out",
                str(out),
            )
            first = run_cli(*args)
            self.assertEqual(first.returncode, 0, first.stderr)
            report_dir = Path(json.loads(first.stdout)["report_dir"])
            stale_a = report_dir / ".tmp-stale-a.json"
            stale_b = report_dir / ".tmp-stale-b.json"
            unrelated_file = report_dir / "user.tmp.json"
            unrelated_text = report_dir / ".tmp-notes.txt"
            unrelated_dir = report_dir / ".tmp-directory.json"
            stale_a.write_text("stale", encoding="utf-8")
            stale_b.write_text("stale", encoding="utf-8")
            unrelated_file.write_text("keep", encoding="utf-8")
            unrelated_text.write_text("keep", encoding="utf-8")
            unrelated_dir.mkdir()

            result_path = report_dir / "result.json"
            result = json.loads(result_path.read_text(encoding="utf-8"))
            result["notes"].append("force-rewrite")
            result_path.write_text(
                json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            second = run_cli(*args)
            self.assertEqual(second.returncode, 0, second.stderr)
            self.assertFalse(json.loads(second.stdout)["reused"])
            self.assertFalse(stale_a.exists())
            self.assertFalse(stale_b.exists())
            self.assertTrue(unrelated_file.is_file())
            self.assertTrue(unrelated_text.is_file())
            self.assertTrue(unrelated_dir.is_dir())


if __name__ == "__main__":
    unittest.main()
