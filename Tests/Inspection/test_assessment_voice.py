"""Timing regression tests for the offline voice. No model download required."""
import unittest

import numpy as np

from tools.assessment_voice import MODEL_RATE, VOICES, narration_parts, smooth_pauses, voice_style


class TextEncoder:
    @staticmethod
    def encode(text):
        return list(map(ord, text))


class NarrationTests(unittest.TestCase):
    def test_phrase_hints_keep_one_pass_per_sentence(self):
        text = "先看 右侧16米处的裂缝。可见长度 多了44毫米。"
        connected = narration_parts(text, TextEncoder, "warm", phrase_spaces=True)
        self.assertEqual(len(connected), 2)
        self.assertEqual("".join(map(chr, connected[1][0])), "可见长度 多了四十四毫米。")
        self.assertGreaterEqual(connected[0][2], .33)
        default = narration_parts(text, TextEncoder, "warm")
        self.assertEqual([i for i in connected[0][0] if i != ord(" ")], default[0][0])

    def test_sentence_breaks_survive_across_different_reports(self):
        for text, count in (
            ("可见长度的原始差值是正590.3毫米。但两次观测不可比，不能据此判断变化趋势。建议复拍。", 3),
            ("这次研判已经完成。宽度稳定，2.0到2.1毫米，此判断仅适用于测试样例。", 2),
            ("请注意！复查日缺少该档案的观测。建议先核对档案；复核前不作为历史事实。", 4),
            ("未确认覆盖范围, 请先核对.\n渗水面积的原始差值是负3.2平方厘米。", 2),
        ):
            with self.subTest(text=text):
                warm = narration_parts(text, TextEncoder, "warm")
                steady = narration_parts(text, TextEncoder, "steady")
                self.assertEqual(len(warm), count)
                self.assertEqual([p[0] for p in warm], [p[0] for p in steady])
                for _, _, pause in warm[:-1]:
                    self.assertGreaterEqual(pause, .33)
                    self.assertLessEqual(pause, .40)

    def test_only_prosody_changes_without_writing_to_the_model(self):
        styles = np.zeros((max(VOICES.values()) + 1, 2, 256), np.float32)
        styles[VOICES["steady"], 1] = 1
        styles.setflags(write=False)
        warm = voice_style(styles, "warm", 2)
        np.testing.assert_array_equal(warm[:, :128], 0)
        self.assertTrue(np.all((warm[:, 128:] > 0) & (warm[:, 128:] < 1)))
        np.testing.assert_array_equal(voice_style(styles, "steady", 2), 1)

    def test_review_and_long_sentences_keep_their_own_boundary(self):
        text = "请注意，这次渗漏研判需要人工复核。面积的原始差值是负3.2平方厘米。"
        parts = narration_parts(text, TextEncoder, "warm")
        self.assertEqual(len(parts), 2)
        self.assertIn("负三点二平方厘米", "".join(map(chr, parts[1][0])))
        other = narration_parts("2026年01月03日，差值是正590.3毫米。", TextEncoder, "warm")
        self.assertEqual("".join(map(chr, other[0][0])), "二零二六年一月三日，差值是，正五百九十点三毫米。")
        long = "这是复查记录" * 12 + "。"
        self.assertEqual(len(narration_parts(long * 2, TextEncoder, "warm")), 2)

    def test_only_long_quiet_spans_are_shortened(self):
        # Two voiced sections with a 400 ms gap. Token 2 starts at 450 ms.
        tokens = {".": 4, ",": 3, ":": 2}
        durations = np.array([1, 17, 5, 1])
        voice = np.linspace(.01, .1, MODEL_RATE // 10, dtype=np.float32)
        gap = np.zeros(MODEL_RATE * 4 // 10, dtype=np.float32)
        samples = np.concatenate([voice, gap, -voice])
        for token in (2, 3, 4):
            result = smooth_pauses(samples, [9, token], durations, tokens)
            np.testing.assert_array_equal(result, samples)
        result = smooth_pauses(samples, [9, 10], durations, tokens)
        np.testing.assert_array_equal(result[result != 0], samples[samples != 0])
        length_ms = (len(result) - 2 * len(voice)) * 1000 / MODEL_RATE
        self.assertAlmostEqual(length_ms, 98, delta=1)
        untouched = np.concatenate([gap, voice, gap[:MODEL_RATE // 20], -voice, gap])
        result = smooth_pauses(untouched, [9, 10], durations, tokens)
        np.testing.assert_array_equal(result, untouched)
