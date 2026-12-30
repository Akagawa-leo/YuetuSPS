"""Offline page generation requires neither a running browser nor a model."""
import tempfile
import unittest
from html import escape
from pathlib import Path

from inspection_video.patrol_page import write_page


class PatrolPageTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.target = Path(folder.name) / "index.html"
        self.brief = {"day": "2026-01-01", "task_id": "T1", "cases": [], "pending": [],
                      "counts": {"crack": 0, "water": 0, "worsened": None,
                                 "reviewed": 0, "raw_increase": 0, "comparable": 0}}
        self.scenes = [{"start": 0, "end": 75.25, "title": "巡检概况"},
                       {"start": 75.25, "end": 190, "title": "后续建议"}]

    def page(self, **manifest):
        write_page(self.target, self.brief, self.scenes, manifest)
        return self.target.read_text(encoding="utf-8")

    def test_unknown_review_is_distinct_from_zero_in_an_empty_patrol(self):
        page = self.page(sample=True)
        self.assertIn("模拟样例 · 非真实巡检结论", page)
        self.assertIn("人工确认恶化</dt><dd>待核", page)
        self.assertIn("本趟暂无关联观测", page)
        self.assertIn('src="inspection_report.mp4"', page)
        self.assertIn('data-start="75.25"', page)
        self.assertNotIn("部分章节按时间抽帧", page)

    def test_every_state_survives_sampling_and_only_local_originals_are_linked(self):
        original = self.target.parent / "原图 #01.png"
        row = {"day": "2026-01-01", "observation_id": "O1", "photo": str(original),
               "value": "宽度 0.17432 毫米", "detail": "部分覆盖"}
        self.brief["cases"] = [{"title": "裂缝01", "archive_id": "C1", "conclusion": "需复核",
                                "formal_conclusion": "不判趋势", "source": "ai_reviewed",
                                "history": [{"day": "2025-12-30", "state": "missing"},
                                            dict(row, photo=None, day="2025-12-31"), row]}]
        self.brief["pending"] = [dict(row, photo="https://example.invalid/photo.png"),
                                  dict(row, photo="//share/obs.png"),
                                  dict(row, photo=str(self.target))]
        page = self.page(sampled_scenes=[{"scene": 1, "indices": [0, 2]}])
        self.assertIn("部分章节按时间抽帧", page)
        self.assertIn("当前观测 ID　O1", page)
        self.assertIn("档案 ID　C1", page)
        self.assertIn("正式发布结论</b>　不判趋势", page)
        self.assertIn("本趟未关联观测", page)
        self.assertIn("本期原图不可用", page)
        self.assertIn("待核观测", page)
        self.assertIn("宽度 0.17432 毫米", page)
        self.assertIn(f'src="{original.as_uri()}" loading="lazy"', page)
        self.assertEqual(page.count("<img "), 1)
        self.assertNotIn("example.invalid", page)
        self.assertNotIn("share/obs", page)
        self.assertEqual(list(self.target.parent.iterdir()), [self.target])

    def test_untrusted_text_can_never_insert_markup_or_script(self):
        payload = '</span><script>alert("x")</script><img src="x" onerror="run()">'
        self.brief.update(task_id=payload, warnings=[payload])
        self.scenes[1].update(title=payload, captions=[{"start": 80, "end": 82, "text": payload}])
        self.brief["cases"] = [{"title": payload, "archive_id": "C1", "conclusion": payload,
                                "formal_conclusion": payload, "history": [],
                                "review": {"basis": payload, "observation_id": "O1",
                                           "decision": "worsened"}}]
        page = self.page()
        self.assertNotIn(payload, page)
        self.assertIn("规则研判</b>　" + escape(payload), page)
        self.assertIn("复核依据</b>　" + escape(payload), page)
        self.assertEqual(page.count("<script>"), 1)
        self.assertIn("script-src 'sha256-", page)
        self.assertNotIn("unsafe-inline", page)
