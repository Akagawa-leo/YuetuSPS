"""The patrol CLI, story, evidence and speaker share one task and one clock."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import wave

from PIL import Image

from assessment.tests.test_archive_adapter import archive_record
from inspection_video.broadcast_layout import screen_count
from inspection_video.contracts import VideoContractError, atomic_json, read_json
from inspection_video.patrol import generate_patrol
from inspection_video.patrol_audio import RATE, narrate
from inspection_video.patrol_evidence import build_patrol_evidence
from inspection_video.patrol_script import plan_patrol


class BroadcastTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)/"巡检 记录"
        self.out = self.root/"视频"

    def task(self, d, records):
        task = f"T{d}"
        atomic_json(self.root/"tasks"/(task+".json"), {
            "taskId": task, "experiment": "demo", "day": d, "confirmed": len(records),
            "stops": [f"stop{i}" for i in range(len(records))]})
        for i, (key, category, length) in enumerate(records):
            obs = f"obs{d}-{i}"
            row = archive_record(obs, f"2026-01-{d:02}", key, 0 if not key else 1 if d == 1 else 2,
                                 task=task, category=category, lengthMm=length)
            folder = self.root/"Inspection/exp-demo"/f"obs-{obs}"
            atomic_json(folder/"record.json", row)
            Image.new("RGB", (20, 20), (d, i, 18)).save(folder/"photo.png")
        return task

    def story(self, task, sample=False):
        scenes = plan_patrol(build_patrol_evidence(self.root, task), sample=sample)
        self.assertEqual(scenes[0]["kind"], "overview")
        self.assertEqual([s["kind"] for s in scenes[-2:]], ["verdict", "advice"])
        for scene in scenes:
            if "screen_lines" in scene:
                starts = scene["screen_lines"]
                self.assertEqual(len(starts), screen_count(scene))
                self.assertEqual(starts, sorted(set(starts)))
                self.assertEqual(starts[0], 0)
                self.assertLess(starts[-1], len(scene["lines"]))
        return scenes

    def test_empty_first_and_unassociated_trips(self):
        empty = self.story(self.task(1, []))
        self.assertFalse(any(s["photos"] for s in empty))
        self.assertIn("还没有可确认的病害记录", "".join(empty[0]["lines"]))
        fresh = self.story(self.task(2, [("A", "seepage", None)]))
        self.assertNotIn("timeline", [s["kind"] for s in fresh])
        self.assertIn("面积未测", str(fresh))
        self.assertNotIn("核对两期测量条件", str(fresh))
        review = self.story(self.task(3, [(None, "crack", 50), (None, "seepage", None)]))
        self.assertIn("裂缝有1条，渗水有1条", "".join(review[0]["lines"]))
        self.assertEqual(review[0]["stats"][2]["value"], "待核")
        self.assertEqual(len(review[1]["photos"]), 2)

    def test_date_order_gaps_and_unmeasured_water(self):
        self.task(1, [("A", "crack", 125), ("B", "seepage", None)])
        self.task(2, [])
        task = self.task(3, [("A", "crack", 150), ("B", "seepage", None)])
        scenes = self.story(task, sample=True)
        self.assertTrue(all("模拟" in s["disclosure"] for s in scenes))
        self.assertEqual([v["value"] for v in scenes[0]["stats"]], ["1", "1", "待核", "1"])
        timelines = [s for s in scenes if s["kind"] == "timeline"]
        self.assertEqual(len(timelines), 2)
        for s in timelines:
            self.assertEqual([p["date"] for p in s["photos"]], ["2026-01-01", "2026-01-02", "2026-01-03"])
            self.assertIsNone(s["photos"][1]["path"])
        self.assertIn("多了25毫米", str(scenes))
        self.assertIn("目前没有面积测量值", str(scenes))
        self.assertNotIn("确认恶化0处", str(scenes))

    def test_report_focuses_on_evidence_not_archive_procedure(self):
        for d in range(1, 4):
            self.task(d, [("A", "crack", 100+d), ("B", "water", None)])
        task = self.task(4, [("A", "crack", 115), ("B", "water", None),
                             ("C", "crack", 124), ("D", "crack", 35)])
        scenes = self.story(task, sample=True)
        script = "".join("".join(s["lines"]) for s in scenes).replace(" ", "")
        for phrase in ("多次拍到", "合并统计", "建档日期", "新建了", "任务确认数", "我们把后续工作"):
            self.assertNotIn(phrase, script)
        self.assertIn("裂缝3处，渗水1处", script)
        self.assertIn("多了12毫米", script)
        self.assertLess(len(script), 800)
        gallery, = (s for s in scenes if s["kind"] == "gallery")
        self.assertEqual([p["observation_id"] for p in gallery["photos"]], ["obs4-2", "obs4-3"])
        timeline = next(s for s in scenes if s["kind"] == "timeline")
        self.assertEqual(timeline["screen_lines"], [0, 1, 2, 3])
        for reading in ("101毫米", "102毫米", "103毫米", "115毫米"):
            self.assertEqual(script.count(reading), 1)

    def test_caption_clock_and_three_to_five_minutes(self):
        scenes = self.story(self.task(1, []))
        wav = self.root/"播报.wav"
        frames = round(150*RATE/sum(len(s["lines"]) for s in scenes))
        with patch("inspection_video.patrol_audio._windows", return_value=b"\x01\x05"*frames):
            result = narrate(scenes, wav, "system")
        with wave.open(str(wav)) as f:
            duration = f.getnframes()/f.getframerate()
        self.assertLess(result["original_seconds"], 180)
        self.assertTrue(180 <= duration <= 300)
        self.assertAlmostEqual(duration, scenes[-1]["end"])
        previous = 0
        for s in scenes:
            self.assertAlmostEqual(previous, s["start"])
            for cue in s["captions"]:
                self.assertLessEqual(len(cue["text"]), 28)
                self.assertLessEqual(previous, cue["start"])
                self.assertLess(cue["start"], cue["end"])
                previous = cue["end"]
            previous = s["end"]
        self.assertEqual(scenes[-1]["captions"][-1]["text"], "本次巡检汇报完毕。")

    def test_task_refresh_reuses_identical_report_and_rebuilds_for_review(self):
        self.task(1, [("A", "crack", 105)])
        task = self.task(2, [("A", "crack", 115)])
        job = self.out/task

        def speech(scenes, wav, voice, progress):
            wav.write_bytes(b"audio")
            step = 200 / len(scenes)
            for i, scene in enumerate(scenes):
                scene.update(start=i*step, end=(i+1)*step)
            return {"voice": voice}

        def video(scenes, wav, output, progress):
            output.write_bytes(b"example")
            return {"duration_seconds": scenes[-1]["end"], "avatar_status": "test"}

        def run():
            return generate_patrol(self.root, task, self.out, voice="warm")

        with patch("inspection_video.patrol.narrate", side_effect=speech), \
             patch("inspection_video.broadcast_render.render_broadcast", side_effect=video) as renderer:
            self.assertEqual(run()["status"], "completed")
            self.assertTrue((job/"index.html").exists())
            self.assertIsNone(run()["counts"]["worsened"])
            self.assertEqual(renderer.call_count, 1)
            atomic_json(self.root/"patrol_reviews"/f"{task}.json", {
                "task_id": task, "experiment": "demo", "reviewer": "测试员",
                "items": [{"archive_id": "A", "observation_id": "obs2-0",
                           "decision": "worsened", "basis": "模拟复核"}]})
            self.assertEqual(run()["counts"]["worsened"], 1)
            self.assertEqual(renderer.call_count, 2)
            self.assertTrue(Path(read_json(job/"evidence.json")["cases"][0]["report"]).is_file())
            self.assertIn("模拟复核", (job/"index.html").read_text(encoding="utf-8"))
            renderer.side_effect = RuntimeError("interrupted")
            with self.assertRaises(RuntimeError):
                generate_patrol(self.root, task, self.out, force=True)
            self.assertEqual((job/"inspection_report.mp4").read_bytes(), b"example")
            self.assertEqual(read_json(job/"status.json")["status"], "failed")
            self.assertFalse(list(job.glob("build-*")))

    def test_reject_traversal_and_incomplete_trip(self):
        with self.assertRaises(VideoContractError):
            generate_patrol(self.root, "T../other", self.out)
        with self.assertRaises(VideoContractError):
            generate_patrol(self.root, "Tnew", self.out)
        self.assertEqual(read_json(self.out/"Tnew/status.json")["status"], "failed")
        self.assertFalse((self.out/"Tnew/inspection_report.mp4").exists())
