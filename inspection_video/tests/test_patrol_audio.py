"""Short reports give the audience time to inspect photos at normal speech speed."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import wave

from inspection_video.broadcast_render import _caption_changes
from inspection_video.patrol_audio import RATE, _reading_time, narrate


class PatrolAudioTests(unittest.TestCase):
    def test_viewing_time_preserves_pcm_cues_and_screen_changes(self):
        scenes = [
            {"kind": "overview", "lines": ["巡检开始。", "共有两处裂缝。"]},
            {"kind": "timeline", "photos": [{}, {}], "screen_lines": [0, 2],
             "lines": ["右侧十六米。", "上次观测。", "本次观测。"]},
            {"kind": "advice", "points": ["复查", "跟踪"], "screen_lines": [0, 1],
             "lines": ["安排复查。", "汇报结束。"]},
        ]
        clips = [bytes([i, 0])*round(24.5*RATE) for i in range(1, 8)]
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/"voice.wav"
            with patch("inspection_video.patrol_audio._windows", side_effect=clips):
                info = narrate(scenes, path, "system")
            with wave.open(str(path)) as track:
                data = track.readframes(track.getnframes())
        self.assertLess(info["original_seconds"], 180)
        self.assertEqual(len(data), 180*RATE*2)
        cues = [cue for scene in scenes for cue in scene["captions"]]
        for cue, clip in zip(cues, clips):
            start, end = (round(cue[k]*RATE)*2 for k in ("start", "end"))
            self.assertEqual(data[start:end], clip)
        for scene in scenes[1:]:
            expected = [scene["captions"][i]["start"] for i in scene["screen_lines"]]
            self.assertEqual(scene["screen_starts"], expected)
        timeline = scenes[1]
        changes = _caption_changes(timeline, round(timeline["start"]*30), round(timeline["end"]*30), 30)
        self.assertEqual(changes[round(cues[3]["end"]*30)], "")
        self.assertGreater(cues[4]["start"]-cues[3]["end"], cues[2]["start"]-cues[1]["end"])
        self.assertAlmostEqual(cues[3]["start"]-cues[2]["end"], .14, places=4)
        self.assertAlmostEqual(180-cues[-1]["end"], .48, places=4)

    def test_sparse_and_full_reports(self):
        scenes = [{"kind": "advice", "lines": ["一。", "二。", "三。"]}]
        self.assertEqual(list(_reading_time(scenes, 181*RATE)), [0, 0, 0])
        gaps = list(_reading_time(scenes, 100*RATE))
        self.assertEqual(sum(gaps), 80*RATE)
        self.assertTrue(all(gap > 0 for gap in gaps))
