"""Patrol bulletin checks. Only the final test starts FFmpeg; none needs a browser or API."""
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from inspection_video import broadcast_layout as layout, broadcast_render as render
from inspection_video.contracts import VideoContractError, file_sha256


class BroadcastTimingTests(unittest.TestCase):
    def test_timeline_keeps_normal_history_and_samples_only_when_dense(self):
        scene = {"kind": "timeline", "photos": [{}] * 30}
        self.assertEqual(list(render._cuts(scene, 360, 30)), list(range(30)))
        scene["photos"] *= 10
        cuts = render._cuts(scene, 600, 30)
        self.assertEqual((cuts[0], cuts[-1]), (0, 299))
        self.assertEqual(cuts, sorted(set(cuts)))
        self.assertEqual(len(cuts), 25)

    def test_caption_seconds_are_absolute_and_short_pauses_do_not_flash(self):
        scene = {"captions": [{"start": 4, "end": 6, "text": "甲"},
                              {"start": 6.3, "end": 7.2, "text": "乙"}]}
        self.assertEqual(render._caption_changes(scene, 120, 270, 30),
                         {120: "甲", 189: "乙", 216: ""})

    def test_screen_cues_follow_speech_except_for_sampled_histories(self):
        shots = [{"kind": "advice", "points": ["首屏", "结论"], "start": 0},
                 {"kind": "timeline", "photos": [{"path": None}] * 3, "start": 2,
                  "screen_starts": [2, 2.5, 4.6]},
                 {"kind": "timeline", "photos": [{"path": None}] * 100, "start": 5,
                  "screen_starts": [5 + i*.02 for i in range(100)]}]
        image = Image.new("RGB", (1, 1))
        with tempfile.TemporaryDirectory() as folder, \
                patch.object(render, "draw_screen", return_value=(image, [0])), \
                patch.object(render, "lower_third", return_value=image):
            track, _, result = render._screens(shots, 210, 30, Path(folder))
            rows = track.read_text().splitlines()
            self.assertEqual([r[9:] for r in rows if r.startswith("duration ")],
                             ["1000000us", "1000000us", "500000us", "2100000us", "400000us",
                              "1000000us", "1000000us"])
            self.assertEqual(result["sampled_scenes"][0]["indices"], [0, 99])
            shots[1]["screen_starts"] = [2, 2.01, 4]
            with self.assertRaisesRegex(VideoContractError, "invalid_screen_starts"):
                render._screens(shots, 210, 30, Path(folder))


class BroadcastLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            layout._typeface(False)
        except VideoContractError as exc:
            raise unittest.SkipTest(str(exc))

    def test_all_poses_land_outside_the_evidence_and_missing_stays_missing(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "原始照片.png"
            Image.new("RGB", (100, 200), "red").save(path)
            photo = {"path": str(path), "date": "2026-01-01",
                     "label": "可见长度 2432.123456 毫米，宽度 12.234567 毫米", "note": "部分覆盖"}
            scene = {"kind": "timeline", "title": "历史观测",
                     "photos": [photo, dict(photo, path=None), dict(photo, path=str(path)+"_bad")]}
            shown, missing = layout.draw_screen(scene, 0)
            self.assertFalse(missing)
            self.assertEqual(shown.getpixel((420, 500)), (255, 0, 0))
            self.assertNotEqual(shown.getpixel((176, 500)), (255, 0, 0))  # portrait stays portrait
            self.assertEqual(shown.crop(layout.HOST).tobytes(), layout.studio().crop(layout.HOST).tobytes())
            for i in (1, 2):
                unavailable, missing = layout.draw_screen(scene, i)
                self.assertEqual(missing, [i])
                self.assertNotEqual(unavailable.getpixel((420, 500)), (255, 0, 0))

    def test_location_and_precise_numeric_readings_fit_in_both_field_orders(self):
        label = "可见长度 1120.234565 毫米，宽度 5.123456 毫米"
        location = "右侧 18.74823 米"
        self.assertEqual(layout._wrap(label, layout._font(19, True), 334),
                         ["可见长度 1120.234565 毫米，", "宽度 5.123456 毫米"])
        for kind in ("overview", "timeline", "case", "gallery"):
            with self.subTest(kind=kind):
                layout.draw_screen({"kind": kind, "photos": [
                    {"label": label, "note": location},
                    {"label": location, "note": label}]}, 0)

    def test_no_node_still_uses_portrait_and_the_same_audio(self):
        try:
            encoder = render._encoder()
        except VideoContractError as exc:
            self.skipTest(str(exc))
        with tempfile.TemporaryDirectory() as folder:
            wav, mp4 = Path(folder)/"播报.wav", Path(folder)/"成片.mp4"
            with wave.open(str(wav), "wb") as out:
                out.setparams((1, 2, 22050, 0, "NONE", ""))
                out.writeframes(b"\x00\x00"*11025 + b"\x00\x10"*11025)
            original = file_sha256(wav)
            scene = {"start": 0, "end": 1, "kind": "advice", "title": "复查建议",
                     "points": ["优先核对覆盖范围。"], "captions": [
                         {"start": 0, "end": 1, "text": "优先核对覆盖范围。"}]}
            with patch.object(render, "_encoder", return_value=encoder), patch.object(
                    render.shutil, "which", return_value=None):
                result = render.render_broadcast([scene], wav, mp4, fps=10)
            self.assertEqual(result["narration_wav_sha256"], original)
            self.assertEqual(result["avatar_status"], "patrol_atlas")
            self.assertGreaterEqual(result["pose_count"], 2)
            self.assertEqual(result["frames"], 10)
            self.assertGreater(mp4.stat().st_size, 1000)
            with self.assertRaisesRegex(VideoContractError, "broadcast_output_exists"):
                render.render_broadcast([scene], wav, mp4)
