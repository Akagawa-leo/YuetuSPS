"""Patrol-level evidence, using only temporary Unity-format files."""
from pathlib import Path
import tempfile
import unittest

from PIL import Image

from assessment.archive_adapter import load_archive_request
from assessment.contracts import ContractError
from assessment.p2_integration import build_video_source_report
from assessment.p2_review import P2_PUBLICATION_SCHEMA, P2_REVIEW_SCHEMA
from assessment.report import build_report
from inspection_video.contracts import VideoContractError, atomic_json, file_sha256, read_json
from inspection_video.patrol_evidence import build_patrol_evidence


class PatrolEvidenceTests(unittest.TestCase):
    def setUp(self):
        scratch = Path(__file__).resolve().parents[2] / "LocalData"
        scratch.mkdir(exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=scratch)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = self.root / "Inspection" / "exp-demo"
        self.store.mkdir(parents=True)

    def task(self, day, confirmed=1, **overrides):
        data = {"taskId": f"T{day}", "experiment": "demo", "day": day,
                "confirmed": confirmed, "stops": ["S1", "S1"] if confirmed else [],
                "targetsRecorded": True, "crackLabVisible": True, **overrides}
        atomic_json(self.root / "tasks" / (data["taskId"] + ".json"), data)

    def capture(self, day, obs, archive="A1", **overrides):
        row = {"id": obs, "day": f"2026-01-{day:02d}", "task": f"T{day}", "source": 1,
               "decision": 0 if not archive else 1 if day == 1 else 2, "archive": archive,
               "capturedSec": 10, "camera": "right", "category": "crack", "coverage": "right-right",
               "zM": 16.0, "lengthMm": 100.0, "frame": "F1", **overrides}
        folder = self.store / ("obs-" + obs)
        atomic_json(folder / "record.json", row)
        photo = folder / "photo.png"
        Image.new("RGB", (16, 9), (day, 23, 15)).save(photo)
        return photo

    def brief(self, task="T2"):
        return build_patrol_evidence(self.root, task, report_dir=self.root / "reports",
                                     assessment_root=self.root / "assessment")

    def test_single_trip_counts_archives_not_return_photos_samples_or_pending(self):
        self.task(1, 4)
        self.capture(1, "outbound")
        self.capture(1, "return", capturedSec=60, decision=2)
        self.capture(1, "leak", "A2", category="leak", areaCm2=59)
        self.capture(1, "unknown", None)
        self.capture(1, "sample", "A3", source=0)
        brief = self.brief("T1")
        counts = brief["counts"]
        self.assertEqual((brief["confirmed"], brief["stops"]), (4, 1))
        self.assertEqual((counts["total"], counts["crack"], counts["water"], counts["pending"]), (2, 1, 1, 1))
        self.assertEqual(counts["new"], 2)
        self.assertEqual(brief["pending"][0]["observation_id"], "unknown")
        self.assertEqual([s["observation_id"] for s in brief["cases"][0]["history"]], ["outbound", "return"])
        self.assertEqual(brief["cases"][1]["history"][0]["value"], "面积 59 平方厘米")
        self.assertTrue(all(not c["report"] and not c["raw_increase"] for c in brief["cases"]))
        self.assertIsNone(brief["cases"][0]["baseline_observation_id"])
        self.assertIsNone(brief["cases"][0]["review_observation_id"])
        self.assertIsNone(counts["worsened"])

    def test_missing_day_and_task_scoping_no_inference_from_lab_targets(self):
        for d in range(1, 5):
            self.task(d)
        self.task(3, taskId="Tsame")
        self.task(1, taskId="Tother", experiment="other")
        before = self.capture(1, "prior")
        self.capture(2, "old", "A2")
        after = self.capture(3, "current", lengthMm=110)
        self.capture(4, "future", lengthMm=150)
        self.capture(3, "same", "A2", task="Tsame")
        self.capture(1, "foreign", task="Tother")
        self.capture(2, "unfinished", task="Tunfinished")
        brief = self.brief("T3")
        case, = brief["cases"]
        points = case["history"]
        self.assertEqual([p["observation_id"] for p in points], ["prior", None, "current"])
        self.assertEqual([p["photo"] for p in points], [str(before), None, str(after)])
        self.assertEqual(points[1]["state"], "missing")
        self.assertEqual(points[2]["photo_sha256"], file_sha256(after))
        self.assertEqual(case["baseline_day"], "2026-01-01")
        self.assertEqual((case["baseline_observation_id"], case["review_observation_id"]), ("prior", "current"))
        self.assertEqual(case["location"], "右侧 16 米")
        self.assertEqual((case["raw_delta"], case["raw_increase"]), (10.0, True))
        self.assertEqual((brief["counts"]["not_seen"], brief["counts"]["raw_increase"]), (1, 1))
        self.assertIsNone(brief["counts"]["worsened"])
        self.assertFalse(any(c["trend"] for c in read_json(case["report"])["changes"]))

    def test_unity_guids_and_replaying_earlier_day_after_completion(self):
        task = "T" + "a" * 32
        obs = "d" * 32
        archive = "A-" + obs
        self.task(3, taskId=task, stops=["20261231-113344-395-103a7ec4"])
        self.capture(3, obs, archive, task=task, category="seepage", decision=1, lengthMm=None,
                     areaCm2=None, widthMm=None, capturedSec=172832.1, stoppedSec=1.1)
        self.task(2, stops=["20261231-120044-712-393a29c8"])
        self.capture(2, "other", archive, category="seepage", areaCm2=90, lengthMm=None)
        original, = self.brief(task)["cases"]
        self.assertEqual(original["status"], "new")
        self.assertIsNone(original["baseline_day"])
        state, = original["history"]
        self.assertEqual((state["observation_id"], state["category"], state["value"]), (obs, "water", "面积未测"))
        # In a second trip on the same day, Unity may assign only a pending
        # observation. It must not inherit the first trip's archive or photo.
        self.task(3, stops=["20261231-130101-200-8a0213bc"])
        self.capture(3, "repeat", None, category="seepage", lengthMm=None)
        repeat = self.brief("T3")
        self.assertFalse(repeat["cases"])
        self.assertEqual(repeat["pending"][0]["observation_id"], "repeat")

    def test_different_recorded_calibrations_do_not_count_as_increases(self):
        self.task(1)
        self.task(2)
        self.capture(1, "before", calibration_version="v1")
        self.capture(2, "after", calibration_version="v2", lengthMm=120)
        brief = self.brief()
        case, = brief["cases"]
        self.assertFalse(case["comparable"])
        self.assertEqual(brief["counts"]["raw_increase"], 0)
        self.assertIn("不可比", case["conclusion"])

    def test_timeline_uses_stop_time_but_preserves_rule_adapter_task_order(self):
        self.task(1, taskId="Tz", stops=["20261231-080101-222-bb223344"])
        self.task(1, taskId="Ta", stops=["20261231-090202-222-bb223344"])
        self.task(2, stops=["20261231-100303-222-bb223344"])
        self.capture(1, "base", task="Tz")
        self.capture(1, "repeat", None, task="Ta")
        self.capture(2, "now")
        case, = self.brief()["cases"]
        self.assertEqual([p["task_id"] for p in case["history"]], ["Tz", "Ta", "T2"])
        self.assertEqual([p["observation_id"] for p in case["history"]], ["base", None, "now"])
        request = load_archive_request(self.store.parent, "demo", "A1", "2026-01-01", "2026-01-02",
                                       tasks_dir=self.root / "tasks")
        self.assertEqual(case["assessment_id"], build_report(request)[0]["assessment_id"])

    def test_partial_missing_conflicting_and_decreasing_are_not_growth(self):
        self.task(1, 4)
        self.task(2, 4)
        for index in range(4):
            self.capture(1, f"base{index}", f"A{index}")
        self.capture(2, "partial", "A0", lengthMm=200, coverage="right-right-partial")
        self.capture(2, "absent", "A1", lengthMm=None)
        self.capture(2, "moved", "A2", lengthMm=200, zM=85)
        self.capture(2, "smaller", "A3", lengthMm=90)
        brief = self.brief()
        cases = {c["archive_id"]: c for c in brief["cases"]}
        self.assertEqual(brief["counts"]["raw_increase"], 0)
        self.assertEqual(brief["counts"]["unassessable"], 3)
        self.assertFalse(cases["A0"]["comparable"])
        self.assertIsNone(cases["A1"]["raw_delta"])
        self.assertIsNone(cases["A2"]["raw_delta"])
        self.assertEqual(cases["A3"]["raw_delta"], -10)

    def test_unreadable_png_is_never_replaced_by_an_earlier_capture(self):
        self.task(1)
        self.task(2)
        self.capture(1, "before")
        after = self.capture(2, "after")
        after.write_bytes(b"not a PNG")
        for _ in range(2):
            brief = self.brief()
            self.assertEqual(brief["counts"]["missing_photos"], 1)
            self.assertIsNone(brief["cases"][0]["history"][-1]["photo"])
            self.assertTrue(brief["warnings"])
            after.unlink(missing_ok=True)

    def test_absent_or_incomplete_task_does_not_certify_zero_defects(self):
        for task in ("T2", "T../other"):
            with self.assertRaises(VideoContractError):
                self.brief(task)
        self.task(2)
        with self.assertRaisesRegex(VideoContractError, "confirmed_without_archive"):
            self.brief()
        self.task(2, 0)
        brief = self.brief()
        self.assertTrue(brief["warnings"] and brief["actions"])
        self.assertIsNone(brief["counts"]["worsened"])
        self.capture(2, "tainted", ground_truth=True)
        with self.assertRaises(ContractError):
            self.brief()

    def test_empty_or_staging_folders_never_contribute_counts(self):
        self.task(2, 0)
        self.store.rmdir()
        empty = self.brief()
        self.assertEqual(empty["counts"]["total"], 0)
        self.assertTrue(empty["warnings"] and empty["actions"])
        self.task(2)
        self.capture(2, "completed")
        atomic_json(self.store / ".pending-1" / "record.json", {"task": "T2"})
        self.assertFalse(self.brief()["warnings"])
        (self.store / "obs-unknown").mkdir()
        brief = self.brief()
        self.assertEqual(brief["counts"]["total"], 1)
        self.assertIn("无法确定任务归属", brief["warnings"][0])

    def test_only_explicit_current_review_decisions_count_and_sort_first(self):
        self.task(1)
        self.task(2, 3)
        self.capture(1, "previous", "A1")
        self.capture(2, "increased", "A1", lengthMm=150)
        self.capture(2, "reviewed", "A2", decision=1)
        self.capture(2, "third", "A3", decision=1)
        path = self.root / "patrol_reviews" / "T2.json"
        doc = {"task_id": "T2", "experiment": "demo", "reviewer": "检查员"}
        item = {"archive_id": "A2", "observation_id": "reviewed", "decision": "worsened", "basis": "人工复核记录"}
        atomic_json(path, {**doc, "items": [item]})
        brief = self.brief()
        self.assertEqual((brief["counts"]["reviewed"], brief["counts"]["worsened"]), (1, 1))
        self.assertEqual(brief["cases"][0]["label_id"], "裂缝02")
        self.assertEqual(brief["cases"][0]["review"], item)
        self.assertIsNone(brief["cases"][1]["review"])
        self.assertEqual(brief["reviewer"], "检查员")
        atomic_json(path, {**doc, "items": [{**item, "decision": "not_worsened"}]})
        self.assertEqual(self.brief()["counts"]["worsened"], 0)
        for bad in ({"task_id": "T1"}, {"experiment": "other"}, {"reviewer": " "}, {"items": [item, item]},
                    {"items": [{**item, "observation_id": "previous", "archive_id": "A1"}]},
                    {"items": [{**item, "observation_id": "increased"}]},
                    {"items": [{**item, "basis": ""}]}, {"items": [{**item, "decision": "possible"}]}):
            with self.subTest(bad=bad):
                atomic_json(path, {**doc, "items": [item], **bad})
                brief = self.brief()
                self.assertEqual(brief["counts"]["reviewed"], 0)
                self.assertIsNone(brief["counts"]["worsened"])
                self.assertTrue(brief["warnings"])

    def test_publication_must_match_real_adapter_hash_and_visible_decisions(self):
        self.task(1, taskId="Tz")
        self.task(2)
        self.capture(1, "base", task="Tz")
        self.capture(2, "current")
        request = load_archive_request(self.store.parent, "demo", "A1", "2026-01-01", "2026-01-02",
                                       tasks_dir=self.root / "tasks")
        rule, _ = build_report(request)
        rid = rule["assessment_id"]
        base_dir = self.root / "assessment" / "demo" / rid
        original = atomic_json(base_dir / "result.json", rule)
        run = base_dir / "p2_runs" / "run"
        meta = {"assessment_id": rid, "experiment_id": "demo", "archive_id": "A1", "status": "ai_reviewed"}
        review = {**meta, "schema": P2_REVIEW_SCHEMA, "decisions": [
            {"claim_id": "C1", "decision": "补充", "revised_text": "核对相邻档案。", "visible_in_publication": True},
            {"claim_id": "C2", "decision": "补充", "revised_text": "未发布的结论。", "visible_in_publication": False},
        ]}
        atomic_json(run / "review.json", review)
        atomic_json(run / "publication.json", {**meta, "schema": P2_PUBLICATION_SCHEMA,
                    "baseline_day": "2026-01-01", "review_day": "2026-01-02"})
        video, errors = build_video_source_report(rule, review)
        self.assertFalse(errors)
        ref = atomic_json(run / "video_source_report.json", video)
        case, = self.brief()["cases"]
        self.assertEqual(case["assessment_id"], rid)
        self.assertEqual(case["source"], "ai_reviewed")
        self.assertEqual(case["publication"], str(ref))
        self.assertEqual(case["formal_conclusion"], video["overall_analysis"]["summary"])
        self.assertIn(video["overall_analysis"]["recheck_conditions"][0], case["actions"])
        self.assertIn("核对相邻档案。", case["actions"])
        self.assertNotIn("未发布的结论。", case["actions"])
        atomic_json(ref, {**video, "followup_actions": ["伪造"]})
        fallback, = self.brief()["cases"]
        self.assertEqual(fallback["source"], "rules")
        self.assertNotIn("伪造", fallback["actions"])
        self.assertEqual(read_json(original), rule)
