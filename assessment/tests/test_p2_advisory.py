"""Rejected AI rewrite remains visible only as a clearly marked risky advisory."""
import unittest

from assessment.p2_review import review_report
from assessment.p2_tools_fixtures import build_four_period_toolbox


class InvalidRewriteModel:
    def __call__(self, stage, payload):
        if stage != "review":
            raise AssertionError("one-shot fixture should not require correction")
        decisions = []
        for claim in payload["claims"]:
            if claim.get("kind") == "recheck_suggestion":
                decisions.append(
                    {
                        "claim_id": claim["id"],
                        "decision": "修正",
                        "evidence_ids": ["E4"],
                        "reason": "存在风险的建议示例。",
                        "replacement": "该裂缝已经确认扩展，可直接加固。",
                        "limits": ["仅为提案"],
                    }
                )
            else:
                decisions.append(
                    {
                        "claim_id": claim["id"],
                        "decision": "采纳",
                        "reason": "保留规则原文。",
                    }
                )
        return {
            "review_notes": [],
            "queries": [],
            "decisions": decisions,
            "hypotheses": [],
            "rule_conflicts": [],
            "recheck_priority": [],
        }


class AdvisoryTests(unittest.TestCase):
    def test_rejected_model_text_is_advisory_not_formal_conclusion(self):
        fixture, toolbox = build_four_period_toolbox(with_neighbors=True)
        out = review_report(
            fixture["report"], model=InvalidRewriteModel(), tools=toolbox.tools,
            max_corrections=0,
        )
        publication = out["publication"]
        self.assertEqual(publication["status"], "partial_fallback")
        pending = publication["manual_review"]["pending_items"]
        self.assertTrue(pending)
        advisory = pending[0]["ai_advisory"]
        self.assertIsNotNone(advisory)
        self.assertEqual(advisory["label"], "AI建议 · 存在风险 · 仅供参考")
        self.assertTrue(advisory["advisory_only"])
        self.assertTrue(advisory["not_a_formal_conclusion"])
        self.assertIn("已经确认扩展", advisory["proposed_text"])
        self.assertTrue(advisory["risk_codes"])
        for section in publication["sections"]:
            for item in section.get("items") or []:
                self.assertNotIn("可直接加固", item.get("text", ""))
        self.assertIn("AI 建议（存在风险，仅供参考，不构成正式结论）", publication["markdown"])
        self.assertIn("正式结论仍采用规则原文", publication["markdown"])


if __name__ == "__main__":
    unittest.main()
