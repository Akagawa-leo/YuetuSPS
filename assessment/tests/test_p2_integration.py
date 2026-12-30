"""P2 integration bridge: formal conclusions, advisory hypotheses, planning/video."""
from __future__ import annotations

import base64
import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from assessment.contracts import validate_report
from assessment.p2_integration import (
    build_integration_bundle,
    build_video_source_report,
    export_video_handoff_from_bundle,
)
from assessment.p2_review import review_report
from assessment.p2_tools_fixtures import (
    build_four_period_toolbox,
    write_four_period_inputs,
)
from inspection_video.planner import plan as plan_video

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAFgwJ/lC9J7wAAAABJRU5ErkJggg=="
)


class BridgeModel:
    """One-shot model: one validated edit, one rejected risky rewrite and one hypothesis."""

    def __call__(self, stage, payload):
        rechecks = [c for c in payload["claims"] if c.get("kind") == "recheck_suggestion"]
        valid_id = rechecks[0]["id"]
        bad_id = rechecks[1]["id"] if len(rechecks) > 1 else None
        width_id = next(
            f["id"] for f in payload["facts"]
            if f.get("kind") == "change" and f.get("data", {}).get("metric") == "width"
        )
        decisions = []
        for claim in payload["claims"]:
            if claim["id"] == valid_id:
                decisions.append(
                    {
                        "claim_id": claim["id"],
                        "decision": "修正",
                        "evidence_ids": [width_id],
                        "hypothesis_ids": ["H_BRIDGE"],
                        "reason": "先核查标定并复测对照点，不能只测目标点。",
                        "replacement": "优先核查标定并复测同批次对照点，再在一致条件下复测目标裂缝；期间不判增长或稳定。",
                        "limits": ["两期标定不一致，不可比", "不判增长或稳定"],
                    }
                )
            elif claim["id"] == bad_id:
                decisions.append(
                    {
                        "claim_id": claim["id"],
                        "decision": "修正",
                        "evidence_ids": [width_id],
                        "reason": "风险建议示例。",
                        "replacement": "已确认裂缝扩展，可直接加固。",
                        "limits": ["仅供参考"],
                    }
                )
            else:
                decisions.append(
                    {"claim_id": claim["id"], "decision": "采纳", "reason": "保留规则原文。"}
                )
        return {
            "review_notes": [],
            "queries": [],
            "decisions": decisions,
            "hypotheses": [
                {
                    "hypothesis_id": "H_BRIDGE",
                    "statement": "标定版本切换与同批次对照点的原始变化可能同向，需排除共同测量偏差（假设，待验证）。",
                    "support_evidence_ids": [width_id],
                    "counter_evidence_ids": [],
                    "counter_evidence": "未取得反证",
                    "evidence_gaps": ["缺少统一标定下的重复测量"],
                    "discrimination": "统一标定后复测目标与同批次对照点，比较原始差值是否同向消失。",
                }
            ],
            "rule_conflicts": [],
            "recheck_priority": [],
        }


class IntegrationBridgeTests(unittest.TestCase):
    def setUp(self):
        self.fixture, self.toolbox = build_four_period_toolbox(with_neighbors=True)
        self.result = review_report(
            self.fixture["report"], model=BridgeModel(), tools=self.toolbox.tools,
            max_corrections=0,
        )
        self.review = self.result["review"]
        self.publication = self.result["publication"]
        self.bundle = build_integration_bundle(
            self.fixture["report"], self.review, self.publication
        )

    def test_bridge_keeps_advisory_out_of_formal_and_video_conclusions(self):
        self.assertEqual(self.publication["status"], "partial_fallback")
        pending = self.publication["manual_review"]["pending_items"]
        advisory_text = next(
            item["ai_advisory"]["proposed_text"] for item in pending if item.get("ai_advisory")
        )
        bundle = self.bundle
        self.assertTrue(bundle["advisory_policy"]["formal_conclusions_exclude_advisory"])
        self.assertTrue(bundle["advisory_policy"]["advisories_are_pending_hypotheses_only"])
        self.assertGreaterEqual(bundle["advisory_policy"]["advisory_count"], 1)
        reading = bundle["reading_report"]
        self.assertEqual(reading["status"], "partial")
        self.assertIn("H_ADV_", " ".join(
            hypothesis["hypothesis_id"] for hypothesis in reading["hypotheses"]
        ))
        self.assertTrue(any(
            "待验证 AI 风险建议" in h["statement"]
            for h in reading["hypotheses"]
        ))
        video_texts = [
            claim["text"] for claim in bundle["video_handoff"]["approved_conclusions"]
        ]
        self.assertFalse(any(advisory_text in text for text in video_texts))
        self.assertTrue(any("同批次对照点" in text for text in video_texts))
        self.assertEqual(bundle["video_handoff"]["status"], "handoff_only")
        self.assertFalse(bundle["video_handoff"]["digital_human_allowed"])
        self.assertEqual(bundle["video_handoff"]["final_video_status"], "not_recorded")

        planning = bundle["planning_handoff"]
        self.assertEqual(planning["scenario_comparison"]["status"], "solver_unavailable")
        self.assertTrue(planning["simulation_results_separate"])
        self.assertTrue(planning["simulation_not_measured_evidence"])
        self.assertEqual(planning["scenario_comparison"]["solver_used"], False)
        self.assertTrue(any(
            hypothesis["hypothesis_id"].startswith("H_ADV_")
            and hypothesis["epistemic_status"] == "hypothesis"
            and hypothesis["not_confirmed_cause"] is True
            for hypothesis in planning["candidate_explanations"]
        ))

    def test_video_source_report_validates_and_exports_existing_video_handoff(self):
        source = self.bundle["video_source_report"]
        validate_report(source)
        self.assertIn("同批次对照点", json.dumps(source, ensure_ascii=False))
        root = Path(tempfile.mkdtemp(prefix="p2-integration-video-"))
        for fact in source["observed_facts"]:
            path = root / fact["photo"]
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(PNG)
        handoff = export_video_handoff_from_bundle(
            self.bundle, root, root / "out" / "handoff.json"
        )
        self.assertIn("同批次对照点", json.dumps(handoff["claims"], ensure_ascii=False))
        self.assertTrue(any(
            c.get("report_card", {}).get("section") == "risk" for c in handoff["claims"]
        ))
        advisory_text = next(
            item["ai_advisory"]["proposed_text"]
            for item in self.publication["manual_review"]["pending_items"]
            if item.get("ai_advisory")
        )
        self.assertFalse(any(advisory_text in c["text"] for c in handoff["claims"]))
        storyboard = plan_video(handoff, target_duration_seconds=30)
        self.assertTrue(storyboard["segments"])
        self.assertEqual(storyboard["safety"]["professional_text_source"], "frozen_claims_only")

    def test_full_fallback_still_produces_safe_downstream_handoff(self):
        class OfflineModel:
            def __call__(self, stage, payload):
                raise RuntimeError("offline")

        fallback = review_report(
            self.fixture["report"], model=OfflineModel(), tools=self.toolbox.tools,
            max_corrections=0,
        )
        self.assertEqual(fallback["review"]["status"], "fallback_1_1")
        bundle = build_integration_bundle(
            self.fixture["report"], fallback["review"], fallback["publication"]
        )
        self.assertFalse(bundle["reading_report"]["ai_success"])
        self.assertEqual(bundle["reading_report"]["status"], "fallback")
        self.assertEqual(bundle["video_handoff"]["status"], "handoff_only")
        self.assertGreater(len(bundle["planning_handoff"]["observation_recheck_plan"]), 0)

    def test_cli_review_fallback_still_writes_integration_outputs(self):
        root = Path(tempfile.mkdtemp(prefix="p2-integration-cli-"))
        fixture = write_four_period_inputs(root / "case", with_neighbors=True)
        files = fixture["files"]
        proc = subprocess.run(
            [
                sys.executable, "-m", "assessment.cli",
                "--input", files["request.json"],
                "--p2-context", files["context.json"],
                "--out", str(root / "out"),
                "--model-mode", "review",
                "--p2-provider", "deepseek",
                "--p2-model", "invalid-model-for-fallback-test",
            ],
            cwd=str(Path(__file__).resolve().parents[2]),
            capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr[:500])
        payload = json.loads(proc.stdout)
        for key in (
            "reading_report", "planning_handoff", "video_handoff",
            "hypothesis_snapshot", "video_source_report", "integration_bundle",
        ):
            self.assertIn(key, payload["files"])
            self.assertTrue(Path(payload["files"][key]).is_file())
        self.assertEqual(payload["p2_review"]["status"], "fallback_1_1")
        self.assertEqual(payload["p2_integration"]["status"], "available")
        handoff = json.loads(Path(payload["files"]["planning_handoff"]).read_text())
        self.assertEqual(handoff["scenario_comparison"]["status"], "solver_unavailable")

    def test_bad_video_update_falls_back_to_original_report(self):
        review = copy.deepcopy(self.review)
        for decision in review["decisions"]:
            if decision.get("visible_in_publication") and decision.get("decision") == "修正":
                decision["source_ref"] = "observed_facts[0].invalid.path"
        report, warnings = build_video_source_report(self.fixture["report"], review)
        validate_report(report)
        self.assertEqual(report["overall_analysis"]["summary"],
                         self.fixture["report"]["overall_analysis"]["summary"])
        self.assertTrue(warnings == [] or all(isinstance(w, str) for w in warnings))


if __name__ == "__main__":
    unittest.main()
