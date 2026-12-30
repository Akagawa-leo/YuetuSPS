"""Strict P2 evidence-use gate: fetched control evidence must affect an optional recheck."""
import copy
import unittest

from assessment.p2_review import review_report
from assessment.p2_tools_fixtures import build_four_period_toolbox


class EvidenceGateModel:
    def __init__(self, repair=False):
        self.repair = repair
        self.calls = []

    def _adopt_all(self, claims):
        return [
            {"claim_id": c["id"], "decision": "采纳", "reason": "保留规则原文。"}
            for c in claims
        ]

    def __call__(self, stage, payload):
        self.calls.append(stage)
        if stage == "review":
            return {
                "review_notes": [],
                "queries": [
                    {
                        "tool": "query_nearby_defects",
                        "args": {"target_id": payload["archive_id"]},
                        "purpose": "核对同批次对照点是否同向变化。",
                        "claim_ids": [],
                        "hypotheses": [],
                    }
                ],
            }
        decisions = self._adopt_all(payload["claims"])
        if stage == "correct" and self.repair:
            target = next(c for c in payload["claims"] if c.get("recheck"))
            nearby = next(e for e in payload["known_evidence_ids"] if e.startswith("E:nearby:"))
            item = next(d for d in decisions if d["claim_id"] == target["id"])
            item.update(
                {
                    "decision": "修正",
                    "evidence_ids": [nearby],
                    "reason": "对照点同向变化提示先查共同测量偏差与对照点，不能仅复测目标点。",
                    "replacement": "优先核查标定变更并复测同批次对照点，再在标定一致的条件下复测目标裂缝；期间不判增长或稳定。",
                    "limits": ["标定不一致，不判增长", "对照证据仅提示待验证解释"],
                }
            )
        return {
            "decisions": decisions,
            "hypotheses": [],
            "rule_conflicts": [],
            "recheck_priority": [],
        }


class EvidenceGateTests(unittest.TestCase):
    def test_ordering_alone_is_rejected_after_one_correction(self):
        fixture, toolbox = build_four_period_toolbox(with_neighbors=True)
        model = EvidenceGateModel(repair=False)
        out = review_report(fixture["report"], model=model, tools=toolbox.tools)
        self.assertEqual(model.calls, ["review", "decide", "correct"])
        self.assertEqual(out["publication"]["status"], "fallback_1_1")
        self.assertTrue(
            any(x.get("code") == "evidence_not_acted_on" for x in out["review"]["fallbacks"])
        )

    def test_correction_that_revises_recheck_is_published(self):
        fixture, toolbox = build_four_period_toolbox(with_neighbors=True)
        model = EvidenceGateModel(repair=True)
        out = review_report(fixture["report"], model=model, tools=toolbox.tools)
        self.assertEqual(model.calls, ["review", "decide", "correct"])
        self.assertEqual(out["publication"]["status"], "ai_reviewed")
        recheck = out["publication"]["sections"][1]["recheck"]["ordered"]
        revised = [item for item in recheck if item.get("decision") == "修正"]
        self.assertTrue(revised)
        self.assertIn("同批次对照点", "".join(item["text"] for item in revised))


if __name__ == "__main__":
    unittest.main()
