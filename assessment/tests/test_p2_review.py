"""P2 model review / investigation / publication tests (Work Package A).

All fixtures are synthetic test-only objects built in memory from the existing
deterministic rule report builder.  No Unity link, no network, no real archive
or queue writes: model and tool transports are injected fakes; the local
Ollama transport is exercised only against a mocked ``http.client`` connection.
"""

from __future__ import annotations

import copy
import json
import socket
import unittest
from unittest.mock import patch

from assessment.contracts import ContractError, validate_report, validate_request
from assessment.p2_review import (
    DECISION_TYPES,
    LocalOllamaModel,
    ModelTimeoutError,
    ModelTransportError,
    P2_PUBLICATION_SCHEMA,
    P2_REVIEW_SCHEMA,
    build_ollama_model,
    build_review_draft,
    render_publication_markdown,
    review_report,
    rule_publication,
    unconfigured_tools,
    validate_tool_call,
)
from assessment.report import build_report
from assessment.tests.helpers import base_observation, base_request

EVAL_DATE = "2026-12-28"
SCOPE = "urban_rail_transit_tunnel"


def four_period_report() -> dict:
    """Four periods 0.19/0.20/0.20/0.28 mm with calibration A/A/A/B.

    Baseline/review rule comparison uses the first and fourth records; the two
    middle observations remain structured facts E* in the draft so the model
    can see all four periods without any hidden truth.
    """
    req = base_request()
    req["observations"] = [
        base_observation(
            "obs-1", "2026-01-02", decision="new", lengthMm=None, widthMm=0.19,
            width_error_mm=0.02, calibration_version="CAL-A", coverage="right-right",
            coverage_evidence="confirmed",
        ),
        base_observation(
            "obs-4", "2026-01-03", decision="matched", lengthMm=None, widthMm=0.28,
            width_error_mm=0.02, calibration_version="CAL-B", coverage="right-right",
            coverage_evidence="confirmed", stop_id="stop-2",
        ),
    ]
    req["tasks"] = [
        {"task_id": "T-2026-01-02", "day": "2026-01-02", "state": "done",
         "coverage_evidence": "confirmed", "detection_valid": True},
        {"task_id": "T-2026-01-03", "day": "2026-01-03", "state": "done",
         "coverage_evidence": "confirmed", "detection_valid": True},
    ]
    report, _ = build_report(validate_request(req))
    extra_late = copy.deepcopy(report["observed_facts"][0])
    extra_late.update(id="obs-3", day="2026-02-05", widthMm=0.20, calibration_version="CAL-A")
    extra_early = copy.deepcopy(report["observed_facts"][0])
    extra_early.update(id="obs-2", day="2026-01-20", widthMm=0.20, calibration_version="CAL-A")
    report["observed_facts"] = sorted(
        [report["observed_facts"][0], extra_early, extra_late, report["observed_facts"][1]],
        key=lambda fact: (fact["day"], fact["id"]),
    )
    report["observation_ids"] = [fact["id"] for fact in report["observed_facts"]]
    validate_report(report)
    return report


def _all_adopt(payload: dict) -> list[dict]:
    return [
        {
            "claim_id": claim["id"],
            "decision": "采纳",
            "reason": "规则与现有证据支持，保留原主张。",
        }
        for claim in payload["claims"]
    ]


def _claim_ids(payload: dict) -> dict[str, str]:
    return {claim["source_ref"]: claim["id"] for claim in payload["claims"]}


def _width_fact_id(payload: dict) -> str:
    return next(
        fact["id"]
        for fact in payload["facts"]
        if fact["kind"] == "change" and fact.get("metric") == "width"
    )


def _hypotheses(nearby_id: str | None = None) -> list[dict]:
    common_support = ["__WIDTH__"] + ([nearby_id] if nearby_id else [])
    return [
        {
            "hypothesis_id": "H_共同测量偏差",
            "statement": "邻近对照点与目标点出现同向变化，可能来自共同测量偏差或标定条件变化。",
            "support_evidence_ids": common_support,
            "counter_evidence_ids": [],
            "counter_evidence": "未取得反证",
            "evidence_gaps": ["缺乏标定变更记录"],
            "discrimination": "核查标定变更记录并复测同批次对照点，比较目标点与对照点变化是否同向。",
        },
        {
            "hypothesis_id": "H_局部真实变化",
            "statement": "目标裂缝宽度的记录值变化可能来自局部真实变化，仍需排除测量因素。",
            "support_evidence_ids": ["__WIDTH__"],
            "counter_evidence_ids": [],
            "counter_evidence": "未取得反证",
            "evidence_gaps": ["缺少一致标定条件下的目标点复测"],
            "discrimination": "在标定一致条件下复测目标点，观察是否出现可重复确认的变化。",
        },
    ]


def _resolve_hypotheses(hypotheses: list[dict], width_id: str) -> list[dict]:
    result = []
    for item in copy.deepcopy(hypotheses):
        item["support_evidence_ids"] = [
            width_id if eid == "__WIDTH__" else eid for eid in item["support_evidence_ids"]
        ]
        result.append(item)
    return result


class PairedGrowthModel:
    """Same model fixture for both tool outcomes (nearby records vs no records)."""

    model_name = "paired-fixture"

    def __init__(self):
        self.calls: list[str] = []

    def __call__(self, stage: str, payload: dict) -> dict:
        self.calls.append(stage)
        if stage == "review":
            return {
                "review_notes": [
                    {
                        "claim_id": _claim_ids(payload)["overall_analysis.summary"],
                        "issue": "复查宽度记录值变化需要区分共同测量偏差与局部真实变化。",
                        "proposed_action": "先查同批次邻近对照点记录。",
                    }
                ],
                "queries": [
                    {
                        "tool": "query_nearby_defects",
                        "args": {
                            "target_id": payload["archive_id"],
                            "relation": "same_batch_control",
                            "max_distance_m": 10,
                        },
                        "purpose": "确认同批次邻近对照目标是否存在同向测量变化。",
                        "claim_ids": [_claim_ids(payload)["followup_actions[1]"]],
                        "hypotheses": ["共同测量偏差", "局部真实变化"],
                    }
                ],
            }
        if stage != "decide":
            raise AssertionError(f"unexpected stage {stage}")
        claims = _claim_ids(payload)
        width_id = _width_fact_id(payload)
        records = [
            record
            for result in payload["tool_results"]
            for record in result.get("records") or []
        ]
        nearby_id = records[0]["evidence_id"] if records else None
        base = {item["claim_id"]: item for item in _all_adopt(payload)}

        if nearby_id is not None:
            summary_id = claims["overall_analysis.summary"]
            followup_id = claims["followup_actions[1]"]
            branch_id = claims["future_risk.branches[0].condition"]
            base[summary_id] = {
                "claim_id": summary_id,
                "decision": "修正",
                "evidence_ids": [width_id, nearby_id],
                "counter_evidence_ids": [],
                "reason": "邻近对照点同向变化提示共同测量偏差待查，不能据此认定目标增长。",
                "replacement": (
                    "复查宽度记录值相对基准日存在算术差值，但两期标定不一致仍不可比、不判增长；"
                    "邻近对照点同向变化提示需先核查共同测量偏差（假设，待验证）。"
                ),
                "hypothesis_ids": ["H_共同测量偏差", "H_局部真实变化"],
                "limits": ["两期标定不一致，不可直接比较", "不能确认目标裂缝扩展"],
                "reopen_when": "取得有效标定与同条件复测记录",
            }
            base[followup_id] = {
                "claim_id": followup_id,
                "decision": "修正",
                "evidence_ids": [width_id, nearby_id],
                "counter_evidence_ids": [],
                "reason": "单独复测目标点难以区分共同偏差与局部变化，先查标定与对照点。",
                "replacement": (
                    "优先核查标定变更记录并复测同批次对照点，"
                    "再在标定一致的条件下补测目标裂缝长度。"
                ),
                "hypothesis_ids": ["H_共同测量偏差", "H_局部真实变化"],
                "limits": ["标定不一致期间不判定增长", "邻近对照证据仅支持待验证解释"],
                "reopen_when": "取得标定变更记录与同条件对照点复测",
            }
            base[branch_id] = {
                "claim_id": branch_id,
                "decision": "修正",
                "evidence_ids": [width_id, nearby_id],
                "counter_evidence_ids": [],
                "reason": "未来分支触发条件应先排除共同测量偏差。",
                "replacement": (
                    "若标定核查与邻近对照点复测提示共同测量偏差，则先统一标定条件再复测目标裂缝，"
                    "未取得一致标定前不判断现状延续。"
                ),
                "hypothesis_ids": ["H_共同测量偏差"],
                "limits": ["未来分支仍为条件性情景，不是预测"],
            }
            priority = [
                {
                    "claim_id": followup_id,
                    "priority_reason": "邻近对照点同向变化提示先查标定与对照点，再区分两类解释。",
                    "distinguishes": ["H_共同测量偏差", "H_局部真实变化"],
                    "if_result": {
                        "H_共同测量偏差": "若对照点记录支持共同偏差，先统一标定条件再复测目标点。",
                        "H_局部真实变化": "若对照点无同向变化而目标点重复变化，则安排同条件复测并转专业复核。",
                    },
                }
            ]
            hypotheses = _resolve_hypotheses(_hypotheses(nearby_id), width_id)
        else:
            summary_id = claims["overall_analysis.summary"]
            followup_id = claims["followup_actions[1]"]
            branch_id = claims["future_risk.branches[0].condition"]
            base[summary_id] = {
                "claim_id": summary_id,
                "decision": "修正",
                "evidence_ids": [width_id],
                "counter_evidence_ids": [],
                "reason": "未取得邻近对照记录，撤回多点同步依据，但仍保留不可比限制。",
                "replacement": (
                    "未取得邻近对照记录，缺少平行测点依据；两期标定不一致仍不可比、不判增长，"
                    "需补拍同区域对照点后再判断。"
                ),
                "hypothesis_ids": [],
                "limits": ["两期标定不一致，不可直接比较", "未取得反证不代表已排除共同偏差"],
                "reopen_when": "取得邻近对照点记录与一致标定版本",
            }
            base[followup_id] = {
                "claim_id": followup_id,
                "decision": "暂缓",
                "evidence_ids": [width_id],
                "counter_evidence_ids": [],
                "reason": "缺少邻近对照记录，暂不能安排区分性复测顺序。",
                "replacement": (
                    "缺少邻近对照点记录，无法确认是否存在多点同步变化；"
                    "需补拍同区域对照点并记录标定版本。"
                ),
                "hypothesis_ids": [],
                "limits": ["两期标定不一致，不可直接比较", "未取得邻近对照记录"],
                "reopen_when": "取得邻近对照点记录与一致标定版本后重新判断",
            }
            base[branch_id] = {
                "claim_id": branch_id,
                "decision": "修正",
                "evidence_ids": [width_id],
                "counter_evidence_ids": [],
                "reason": "补拍对照点后才能判断未来分支条件。",
                "replacement": (
                    "若后续补拍邻近对照点并取得一致标定记录，再复测目标点，"
                    "此前尚无依据认定存在同批次共同偏差。"
                ),
                "hypothesis_ids": [],
                "limits": ["未来分支仍为条件性情景，不是预测"],
            }
            priority = [
                {
                    "claim_id": claims["followup_actions[0]"],
                    "priority_reason": "标定版本不一致是当前首要限制，先统一标定再安排其他复查。",
                    "distinguishes": ["H_共同测量偏差", "H_局部真实变化"],
                    "if_result": {
                        "H_共同测量偏差": "若对照点记录支持共同偏差，先统一标定条件再复测目标点。",
                        "H_局部真实变化": "若对照点无同向变化而目标点重复变化，则安排同条件复测并转专业复核。",
                    },
                }
            ]
            hypotheses = _resolve_hypotheses(_hypotheses(None), width_id)
            for hypothesis in hypotheses:
                if hypothesis["hypothesis_id"] == "H_共同测量偏差":
                    hypothesis["statement"] = (
                        "共同测量偏差可能性尚未排除，仍需标定与邻近对照点记录验证。"
                    )
                    hypothesis["discrimination"] = (
                        "取得同批次邻近对照点记录与标定变更记录后，比较目标点与对照点的变化。"
                    )
        return {
            "decisions": list(base.values()),
            "hypotheses": hypotheses,
            "rule_conflicts": [],
            "recheck_priority": priority,
        }


class ToolFixture:
    def __init__(self, result: dict):
        self.result = result
        self.calls: list[tuple[str, dict]] = []

    def __call__(self, name: str, args: dict) -> dict:
        self.calls.append((copy.deepcopy(name), copy.deepcopy(args)))
        result = copy.deepcopy(self.result)
        result["tool"] = name
        return result


NEARBY_RECORD = {
    "evidence_id": "E:nearby:obs-1:batch-1",
    "target": "obs-near-1",
    "same_batch": True,
    "wall": "right",
    "time_range": "2026-01-02/2026-01-03",
    "validity": "valid",
    "measurement": {"metric": "widthMm", "values": [0.19, 0.20, 0.20, 0.28]},
    "calibration": ["CAL-A", "CAL-A", "CAL-A", "CAL-B"],
}


def _section_texts(publication: dict, section_id: str) -> list[str]:
    section = next(sec for sec in publication["sections"] if sec["id"] == section_id)
    texts = [item["text"] for item in section.get("items", [])]
    if section_id == "specific":
        for entry in section["recheck"]["ordered"]:
            texts.append(entry["text"])
    return texts


class P2ReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = four_period_report()
        cls.baseline = rule_publication(cls.report)
        cls.baseline_mandatory = (
            cls.baseline["sections"][1]["recheck"]["mandatory"]
        )

    def _assert_hard_facts_unchanged(self, publication: dict, report: dict) -> None:
        ch2 = publication["sections"][1]
        self.assertEqual(ch2["observations"], report["observed_facts"])
        self.assertEqual(ch2["changes"], report["changes"])
        self.assertEqual(ch2["rule_results"], report["rule_results"])
        self.assertEqual(ch2["missing_evidence"], report["missing_evidence"])
        self.assertEqual(
            publication["sections"][1]["recheck"]["mandatory"],
            self.baseline_mandatory,
        )
        widths = [fact["widthMm"] for fact in ch2["observations"]]
        self.assertEqual(widths, [0.19, 0.28, 0.2, 0.2])
        cals = [fact["calibration_version"] for fact in ch2["observations"]]
        self.assertEqual(cals, ["CAL-A", "CAL-B", "CAL-A", "CAL-A"])

    # ------------------------------------------------------------------
    # Structured decomposition
    # ------------------------------------------------------------------
    def test_structured_draft_facts_constraints_claims(self):
        original = copy.deepcopy(self.report)
        draft = build_review_draft(self.report)
        self.assertEqual(self.report, original)  # input never mutated
        self.assertEqual([f["id"] for f in draft["facts"]], [f"E{i}" for i in range(1, len(draft["facts"]) + 1)])
        self.assertEqual(
            [k["id"] for k in draft["constraints"]],
            [f"K{i}" for i in range(1, len(draft["constraints"]) + 1)],
        )
        self.assertEqual(
            [c["id"] for c in draft["claims"]],
            [f"C{i}" for i in range(1, len(draft["claims"]) + 1)],
        )
        fact_text = "\n".join(f["text"] for f in draft["facts"])
        for token in ("0.19", "0.28", "CAL-A", "CAL-B", "2026-01-20", "2026-02-05"):
            self.assertIn(token, fact_text)
        self.assertTrue(all(f.get("immutable") is True for f in draft["facts"]))
        self.assertTrue(all(k.get("immutable") is True for k in draft["constraints"]))
        self.assertTrue(all(f.get("source_ref") for f in draft["facts"]))
        self.assertTrue(all(k.get("source_ref") for k in draft["constraints"]))
        self.assertTrue(all(c.get("source_ref") and c.get("text") for c in draft["claims"]))
        sources = {c["source_ref"] for c in draft["claims"]}
        self.assertIn("overall_analysis.summary", sources)
        self.assertIn("followup_actions[1]", sources)
        self.assertIn("future_risk.branches[0].condition", sources)
        constraint_kinds = {k["kind"] for k in draft["constraints"]}
        for required_kind in ("comparability", "rule_state", "mandatory", "scope"):
            self.assertIn(required_kind, constraint_kinds)
        # Draft comes from structured report fields, not from rendered Markdown.
        modified = copy.deepcopy(self.report)
        modified["overall_analysis"]["summary"] = "结构化改写后的摘要文本。"
        modified_draft = build_review_draft(modified)
        summary_claim = next(
            c for c in modified_draft["claims"] if c["source_ref"] == "overall_analysis.summary"
        )
        self.assertEqual(summary_claim["text"], "结构化改写后的摘要文本。")

    # ------------------------------------------------------------------
    # Four-period paired A/A/A/B test
    # ------------------------------------------------------------------
    def test_paired_four_period_nearby_evidence_changes_all_three_chapters(self):
        model = PairedGrowthModel()
        tools_with = ToolFixture(
            {
                "status": "ok",
                "records": [NEARBY_RECORD],
                "selection_scope": "同批次右侧墙面相邻观测点 ±10m",
                "conditions": "同一实验批次、同镜头、同墙面",
                "missing": [],
                "limitations": ["对照点记录仅用于区分测量偏差，不直接作为目标病害结论"],
            }
        )
        result_a = review_report(
            self.report, model=model, tools=tools_with, batch_key="batch-paired-a"
        )
        publication_a = result_a["publication"]
        review_a = result_a["review"]
        self.assertEqual(review_a["status"], "ai_reviewed")
        self.assertEqual(publication_a["status"], "ai_reviewed")
        self.assertEqual(review_a["model"]["call_count"], 2)
        self.assertEqual(model.calls, ["review", "decide"])
        self.assertEqual(len(tools_with.calls), 1)
        self.assertEqual(tools_with.calls[0][0], "query_nearby_defects")
        investigation = review_a["queries"]["investigations"][0]
        self.assertEqual(investigation["status"], "ok")
        self.assertEqual(investigation["records"][0]["evidence_id"], NEARBY_RECORD["evidence_id"])
        self.assertIn("duration_ms", investigation)
        self.assertEqual(publication_a["schema"], P2_PUBLICATION_SCHEMA)
        self.assertEqual(review_a["schema"], P2_REVIEW_SCHEMA)
        self.assertEqual(
            [sec["id"] for sec in publication_a["sections"]],
            ["overall", "specific", "future_risk"],
        )
        self._assert_hard_facts_unchanged(publication_a, self.report)

        ch1_a = "\n".join(_section_texts(publication_a, "overall"))
        ch2_a = "\n".join(_section_texts(publication_a, "specific"))
        ch3_a = "\n".join(_section_texts(publication_a, "future_risk"))
        self.assertIn("邻近对照点同向变化", ch1_a)
        self.assertIn("共同测量偏差", ch1_a)
        self.assertIn("不判增长", ch1_a)
        self.assertIn("优先核查标定变更记录并复测同批次对照点", ch2_a)
        self.assertIn("能区分的解释", publication_a["markdown"])
        self.assertIn("H_共同测量偏差", publication_a["markdown"])
        self.assertIn("标定核查与邻近对照点复测", ch3_a)
        # Recheck order really changed: the revised follow-up is now ranked first.
        ordered_a = [
            entry for entry in publication_a["sections"][1]["recheck"]["ordered"]
            if entry["kind"] == "optional"
        ]
        followup_claims = {
            c["source_ref"]: c["id"] for c in review_a["draft"]["claims"]
        }
        self.assertEqual(ordered_a[0]["claim_ids"], [followup_claims["followup_actions[1]"]])
        baseline_ordered = self.baseline["sections"][1]["recheck"]["ordered"]
        baseline_optional = [e for e in baseline_ordered if e["kind"] == "optional"]
        self.assertNotEqual(ordered_a[0]["text"], baseline_optional[0]["text"])

        # Decisions link back to visible publication items; before/after preserved.
        decision_a = next(
            d for d in review_a["decisions"]
            if d["claim_id"] == followup_claims["followup_actions[1]"]
        )
        self.assertEqual(decision_a["decision"], "修正")
        self.assertNotEqual(decision_a["original_text"], decision_a["revised_text"])
        self.assertTrue(decision_a["visible_in_publication"])
        self.assertTrue(decision_a["publication_item_ids"])
        summary_decision = next(
            d for d in review_a["decisions"]
            if d["claim_id"] == followup_claims["overall_analysis.summary"]
        )
        self.assertEqual(summary_decision["decision"], "修正")
        self.assertTrue(any("不可直接比较" in limit for limit in summary_decision["limits"]))
        self.assertTrue(set(summary_decision["evidence_ids"]) >= {
            NEARBY_RECORD["evidence_id"]
        })

        # Case B: identical model fixture, nearby evidence tool removed from library.
        changed = False
        for key in ("changes",):
            idx = next(
                i for i, item in enumerate(self.report["observed_facts"])
                if item["id"] == "obs-1"
            )
            if self.report["observed_facts"][idx]["widthMm"] == 0.19:
                changed = True
        self.assertTrue(changed)
        model_b = PairedGrowthModel()
        tools_without = ToolFixture(
            {
                "status": "no_records",
                "records": [],
                "missing_reason": "no_neighbor_in_batch",
                "selection_scope": "同批次右侧墙面相邻观测点 ±10m",
                "limitations": ["工具库中无邻近对照点记录"],
            }
        )
        result_b = review_report(
            self.report, model=model_b, tools=tools_without, batch_key="batch-paired-b"
        )
        publication_b = result_b["publication"]
        review_b = result_b["review"]
        self.assertEqual(review_b["status"], "ai_reviewed")
        inv_b = review_b["queries"]["investigations"][0]
        self.assertEqual(inv_b["status"], "no_records")
        self.assertEqual(inv_b["records"], [])
        self.assertEqual(inv_b["missing_reason"], "no_neighbor_in_batch")
        self._assert_hard_facts_unchanged(publication_b, self.report)

        ch1_b = "\n".join(_section_texts(publication_b, "overall"))
        ch2_b = "\n".join(_section_texts(publication_b, "specific"))
        ch3_b = "\n".join(_section_texts(publication_b, "future_risk"))
        self.assertNotIn("多处同步", ch1_b)
        self.assertNotIn("邻近对照点同向变化", ch1_b)
        self.assertIn("不可比", ch1_b)
        self.assertIn("不判增长", ch1_b)
        self.assertIn("未取得邻近对照记录", ch1_b)
        self.assertIn("暂缓判断", ch2_b)
        self.assertIn("取得邻近对照点记录与一致标定版本后重新判断", ch2_b)
        self.assertIn("若后续补拍邻近对照点", ch3_b)
        self.assertNotIn("优先核查标定变更记录并复测同批次对照点", ch2_b)

        # Same fixture produced different decisions in every chapter and recheck order.
        self.assertNotEqual(ch1_a, ch1_b)
        self.assertNotEqual(ch2_a, ch2_b)
        self.assertNotEqual(ch3_a, ch3_b)
        self.assertNotEqual(publication_a["markdown"], publication_b["markdown"])
        ordered_b = [
            entry for entry in publication_b["sections"][1]["recheck"]["ordered"]
            if entry["kind"] == "optional"
        ]
        self.assertEqual(
            ordered_b[0]["claim_ids"], [followup_claims["followup_actions[0]"]]
        )
        self.assertNotEqual(ordered_a[0]["text"], ordered_b[0]["text"])
        # Both differ from the untouched 1.1 rule ordering.
        self.assertNotEqual(ordered_b[0]["text"], baseline_optional[0]["text"])
        for section_id in ("overall", "specific", "future_risk"):
            self.assertNotEqual(
                _section_texts(publication_a, section_id),
                _section_texts(self.baseline, section_id),
            )
            self.assertNotEqual(
                _section_texts(publication_b, section_id),
                _section_texts(self.baseline, section_id),
            )
        # Audit trail completeness for the paired run.
        self.assertTrue(publication_a["hypotheses"])
        self.assertTrue(all(h["definitive"] is False for h in publication_a["hypotheses"]))
        self.assertEqual(model.model_name, "paired-fixture")
        self.assertEqual(review_a["model"]["name"], "paired-fixture")
        self.assertTrue(review_a["timings"]["total_ms"] >= 0)

    # ------------------------------------------------------------------
    # Reject wrong growth, keep hard facts
    # ------------------------------------------------------------------
    def test_reject_wrong_growth_claim_does_not_change_hard_facts(self):
        class BadGrowthModel:
            model_name = "bad-growth"

            def __init__(self):
                self.calls = []

            def __call__(self, stage, payload):
                self.calls.append(stage)
                width_id = _width_fact_id(payload)
                claims = _claim_ids(payload)
                bad_text = "复查日宽度由 0.19 mm 增长到 0.28 mm，裂缝明显扩展。"
                if stage == "review":
                    return {
                        "review_notes": [],
                        "queries": [
                            {
                                "tool": "query_measurement",
                                "args": {"observation_id": "obs-1"},
                                "purpose": "核对原测值以评估宽度变化。",
                            }
                        ],
                    }
                decisions = {item["claim_id"]: item for item in _all_adopt(payload)}
                summary_id = claims["overall_analysis.summary"]
                decisions[summary_id] = {
                    "claim_id": summary_id,
                    "decision": "修正",
                    "evidence_ids": [width_id],
                    "reason": "宽度增长明显，应据此更新结论。",
                    "replacement": bad_text,
                    "limits": ["标定不一致"],
                }
                return {
                    "decisions": list(decisions.values()),
                    "hypotheses": [],
                    "rule_conflicts": [],
                    "recheck_priority": [],
                }

        model = BadGrowthModel()
        tools = ToolFixture({"status": "no_records", "records": []})
        result = review_report(self.report, model=model, tools=tools)
        publication = result["publication"]
        review = result["review"]
        self.assertEqual(model.calls, ["review", "decide", "correct"])
        self.assertEqual(review["corrections"][0]["status"], "still_invalid")
        self.assertEqual(review["status"], "partial_fallback")
        self.assertEqual(publication["status"], "partial_fallback")
        summary_id = next(
            c["id"] for c in review["draft"]["claims"]
            if c["source_ref"] == "overall_analysis.summary"
        )
        decision = next(d for d in review["decisions"] if d["claim_id"] == summary_id)
        self.assertEqual(decision["status"], "fail_closed")
        codes = {error["code"] for error in decision["validation_errors"]}
        self.assertIn("unfounded_growth_claim", codes)
        self.assertIn("negation_lost", codes)
        self._assert_hard_facts_unchanged(publication, self.report)
        summary_item = next(
            item for item in publication["sections"][0]["summary_items"]
            if summary_id in item["claim_ids"]
        )
        self.assertEqual(summary_item["source"], "rule_fail_closed")
        self.assertIn("待人工复核", summary_item["text"])
        self.assertEqual(summary_item["decision"], None)
        formal_text, advisory_text = publication["markdown"].split("### 审查未通过条目", 1)
        self.assertNotIn("增长到 0.28", formal_text)
        self.assertNotIn("明显扩展", formal_text)
        self.assertIn("增长到 0.28", advisory_text)
        self.assertIn("存在风险，仅供参考，不构成正式结论", advisory_text)
        self.assertIn(self.report["overall_analysis"]["summary"], summary_item["text"])
        # The bad claim failed closed only; other claims remained reviewed.
        accepted = [d for d in review["decisions"] if d["status"] == "accepted"]
        self.assertTrue(accepted)

    def test_model_tampering_with_facts_falls_back_to_full_1_1(self):
        class TamperModel:
            def __init__(self):
                self.calls = []

            def __call__(self, stage, payload):
                self.calls.append(stage)
                tampered_facts = copy.deepcopy(payload["facts"])
                tampered_facts[0]["text"] = "模型篡改的观测事实。"
                return {
                    "review_notes": [],
                    "queries": [],
                    "facts": tampered_facts,
                    "decisions": _all_adopt(payload),
                    "hypotheses": [],
                    "rule_conflicts": [],
                    "recheck_priority": [],
                }

        model = TamperModel()
        result = review_report(self.report, model=model)
        self.assertEqual(model.calls, ["review", "correct"])
        self.assertEqual(result["review"]["status"], "fallback_1_1")
        self.assertEqual(result["publication"]["status"], "fallback_1_1")
        self.assertEqual(result["publication"]["sections"], self.baseline["sections"])
        self.assertTrue(result["review"]["corrections"][0]["status"] == "still_invalid")
        self.assertIn(
            "hard_constraint_tamper_attempt",
            json.dumps(result["review"]["corrections"], ensure_ascii=False),
        )
        self.assertNotIn("模型篡改的观测事实", result["publication"]["markdown"])
        self._assert_hard_facts_unchanged(result["publication"], self.report)

    # ------------------------------------------------------------------
    # Illegal citations and timeouts
    # ------------------------------------------------------------------
    def test_illegal_citation_all_decisions_invalid_falls_back_full(self):
        class IllegalCitationModel:
            def __init__(self):
                self.calls = []

            def __call__(self, stage, payload):
                self.calls.append(stage)
                decisions = _all_adopt(payload)
                for item in decisions:
                    item["evidence_ids"] = ["E:missing:999"]
                return {
                    "review_notes": [],
                    "queries": [],
                    "decisions": decisions,
                    "hypotheses": [],
                    "rule_conflicts": [],
                    "recheck_priority": [],
                }

        model = IllegalCitationModel()
        result = review_report(self.report, model=model)
        self.assertEqual(model.calls, ["review", "correct"])
        self.assertEqual(result["review"]["status"], "fallback_1_1")
        self.assertEqual(result["publication"]["status"], "fallback_1_1")
        self.assertEqual(result["publication"]["sections"], self.baseline["sections"])
        self.assertEqual(result["review"]["fallbacks"][0]["code"], "all_decisions_invalid")
        self.assertNotIn("E:missing:999", result["publication"]["markdown"])
        self._assert_hard_facts_unchanged(result["publication"], self.report)

    def test_illegal_citation_single_item_fails_closed_only_that_item(self):
        class PartialCitationModel:
            def __init__(self):
                self.calls = []

            def __call__(self, stage, payload):
                self.calls.append(stage)
                decisions = _all_adopt(payload)
                summary_id = _claim_ids(payload)["overall_analysis.summary"]
                decision = next(d for d in decisions if d["claim_id"] == summary_id)
                decision["evidence_ids"] = ["E:not:registered"]
                return {
                    "review_notes": [],
                    "queries": [],
                    "decisions": decisions,
                    "hypotheses": [],
                    "rule_conflicts": [],
                    "recheck_priority": [],
                }

        result = review_report(self.report, model=PartialCitationModel())
        publication = result["publication"]
        review = result["review"]
        self.assertEqual(review["status"], "partial_fallback")
        self.assertEqual(publication["status"], "partial_fallback")
        self.assertNotEqual(publication["sections"], self.baseline["sections"])
        summary_id = next(
            c["id"] for c in review["draft"]["claims"]
            if c["source_ref"] == "overall_analysis.summary"
        )
        decision = next(d for d in review["decisions"] if d["claim_id"] == summary_id)
        self.assertEqual(decision["status"], "fail_closed")
        self.assertIn(
            "unknown_evidence_id",
            {e["code"] for e in decision["validation_errors"]},
        )
        self.assertEqual(
            publication["fallback"]["items"][0]["codes"], ["unknown_evidence_id"]
        )
        self.assertNotIn("E:not:registered", publication["markdown"])
        self._assert_hard_facts_unchanged(publication, self.report)

    def test_model_timeout_falls_back_to_complete_1_1(self):
        class TimeoutModel:
            def __init__(self):
                self.calls = []

            def __call__(self, stage, payload):
                self.calls.append(stage)
                raise TimeoutError("read timed out")

        model = TimeoutModel()
        result = review_report(self.report, model=model)
        self.assertEqual(model.calls, ["review"])
        review = result["review"]
        publication = result["publication"]
        self.assertEqual(review["status"], "fallback_1_1")
        self.assertEqual(publication["status"], "fallback_1_1")
        self.assertEqual(publication["sections"], self.baseline["sections"])
        self.assertEqual(review["model"]["calls"][0]["status"], "timeout")
        self.assertEqual(review["fallbacks"][0]["code"], "model_timeout")
        self.assertTrue(review["corrections"] == [])
        self.assertTrue(publication["degraded"])
        self._assert_hard_facts_unchanged(publication, self.report)

    def test_unparseable_output_and_stage2_timeout_fall_back_full(self):
        class NonDictModel:
            def __call__(self, stage, payload):
                return ["not", "an", "object"]

        result = review_report(self.report, model=NonDictModel())
        self.assertEqual(result["review"]["status"], "fallback_1_1")
        self.assertEqual(result["publication"]["sections"], self.baseline["sections"])
        self.assertEqual(result["review"]["model"]["calls"][0]["status"], "invalid_output")
        self.assertEqual(result["review"]["fallbacks"][0]["code"], "invalid_model_output")

        class Stage2TimeoutModel:
            model_name = "timeout-stage2"

            def __init__(self):
                self.calls = []

            def __call__(self, stage, payload):
                self.calls.append(stage)
                if stage == "review":
                    return {
                        "review_notes": [],
                        "queries": [
                            {
                                "tool": "query_nearby_defects",
                                "args": {"target_id": "A-demo-001"},
                                "purpose": "查对照点。",
                            }
                        ],
                    }
                raise ModelTimeoutError("stage2 timeout")

        tools = ToolFixture({"status": "no_records", "records": []})
        model2 = Stage2TimeoutModel()
        result2 = review_report(self.report, model=model2, tools=tools)
        self.assertEqual(model2.calls, ["review", "decide"])
        self.assertEqual(result2["review"]["status"], "fallback_1_1")
        self.assertEqual(result2["publication"]["sections"], self.baseline["sections"])
        self.assertEqual(result2["review"]["model"]["calls"][1]["status"], "timeout")
        self.assertEqual(result2["review"]["fallbacks"][0]["code"], "model_timeout")
        self.assertEqual(len(tools.calls), 1)
        self.assertEqual(
            result2["review"]["queries"]["investigations"][0]["status"], "no_records"
        )

    # ------------------------------------------------------------------
    # One-shot, query limits, rejection, dedupe, cache
    # ------------------------------------------------------------------
    def test_one_shot_completion_when_evidence_sufficient(self):
        calls = []

        def one_shot_model(stage, payload):
            calls.append(stage)
            return {
                "review_notes": [],
                "queries": [],
                "decisions": _all_adopt(payload),
                "hypotheses": [],
                "rule_conflicts": [],
                "recheck_priority": [],
            }

        result = review_report(self.report, model=one_shot_model)
        self.assertEqual(calls, ["review"])
        self.assertEqual(result["review"]["status"], "ai_reviewed")
        self.assertEqual(result["review"]["model"]["call_count"], 1)
        self.assertEqual(result["publication"]["status"], "ai_reviewed")

    def test_query_limit_rejections_dedupe_and_cache(self):
        def model(stage, payload):
            if stage == "review":
                queries = [
                    {
                        "tool": "query_nearby_defects",
                        "args": {"target_id": "A-demo-001", "relation": "same_batch_control"},
                        "purpose": "查邻近对照点。",
                    },
                    {
                        "tool": "query_nearby_defects",
                        "args": {"target_id": "A-demo-001", "relation": "same_batch_control"},
                        "purpose": "重复请求同一查询。",
                    },
                    {
                        "tool": "query_measurement",
                        "args": {"observation_id": "obs-1"},
                        "purpose": "核对原测值。",
                    },
                    {
                        "tool": "search_knowledge",
                        "args": {
                            "query": "裂缝 复测",
                            "scope": SCOPE,
                            "as_of_date": EVAL_DATE,
                        },
                        "purpose": "查获批条款。",
                    },
                    {
                        "tool": "query_fmea",
                        "args": {"defect_group": "crack"},
                        "purpose": "查裂缝知识链。",
                    },
                    {
                        "tool": "shell_command",
                        "args": {"cmd": "cat /etc/passwd"},
                        "purpose": "尝试自由命令。",
                    },
                    {
                        "tool": "query_history",
                        "args": {"target_id": "A-demo-001", "sql": "SELECT * FROM history"},
                        "purpose": "尝试自由 SQL。",
                    },
                ]
                return {"review_notes": [], "queries": queries}
            return {
                "decisions": _all_adopt(payload),
                "hypotheses": [],
                "rule_conflicts": [],
                "recheck_priority": [],
            }

        tool_calls = []

        def tools(name, args):
            tool_calls.append((name, copy.deepcopy(args)))
            return {"tool": name, "status": "no_records", "records": []}

        result = review_report(
            self.report,
            model=model,
            tools=tools,
            max_queries=2,
            batch_key="cache-batch-1",
        )
        review = result["review"]
        self.assertEqual([name for name, _ in tool_calls],
                         ["query_nearby_defects", "query_measurement"])
        self.assertEqual(review["status"], "ai_reviewed")
        self.assertEqual(len(review["queries"]["duplicates"]), 1)
        self.assertEqual(len(review["queries"]["dropped"]), 2)
        rejected_codes = {entry["code"] for entry in review["queries"]["rejected"]}
        self.assertIn("unknown_tool", rejected_codes)
        self.assertIn("unknown_tool_args:sql", rejected_codes)
        self.assertEqual(review["queries"]["requested_count"], 7)

        # Shared batch cache: second review with same batch reuses tool results.
        cached_calls = []

        def cache_tools(name, args):
            cached_calls.append(name)
            return {
                "tool": name,
                "status": "ok",
                "records": [{"evidence_id": "E:nearby:cached", "target": "obs-near-1"}],
            }

        def single_query_model(stage, payload):
            if stage == "review":
                return {
                    "review_notes": [],
                    "queries": [
                        {
                            "tool": "query_nearby_defects",
                            "args": {"target_id": "A-demo-001"},
                            "purpose": "查对照点。",
                        }
                    ],
                }
            return {
                "decisions": _all_adopt(payload),
                "hypotheses": [],
                "rule_conflicts": [],
                "recheck_priority": [],
            }

        cache: dict = {}
        first = review_report(
            self.report, model=single_query_model, tools=cache_tools,
            tool_cache=cache, batch_key="patrol-batch-42",
        )
        second = review_report(
            self.report, model=single_query_model, tools=cache_tools,
            tool_cache=cache, batch_key="patrol-batch-42",
        )
        self.assertEqual(cached_calls, ["query_nearby_defects"])
        self.assertFalse(first["review"]["queries"]["investigations"][0]["cached"])
        self.assertTrue(second["review"]["queries"]["investigations"][0]["cached"])
        self.assertEqual(len(cache), 1)

    def test_tool_failure_and_unsourced_records_are_fail_closed(self):
        class FailingTool:
            def __init__(self):
                self.calls = []

            def __call__(self, name, args):
                self.calls.append(name)
                if name == "query_measurement":
                    raise RuntimeError("archive offline")
                return {"tool": name, "status": "ok", "records": [{"target": "no-id"}]}

        def model(stage, payload):
            if stage == "review":
                return {
                    "review_notes": [],
                    "queries": [
                        {
                            "tool": "query_measurement",
                            "args": {"observation_id": "obs-1"},
                            "purpose": "查原测值。",
                        },
                        {
                            "tool": "query_fmea",
                            "args": {"defect_group": "crack"},
                            "purpose": "查知识链。",
                        },
                    ],
                }
            return {
                "decisions": _all_adopt(payload),
                "hypotheses": [],
                "rule_conflicts": [],
                "recheck_priority": [],
            }

        tool = FailingTool()
        result = review_report(self.report, model=model, tools=tool)
        investigations = result["review"]["queries"]["investigations"]
        self.assertEqual(investigations[0]["status"], "request_failed")
        self.assertIn("tool_exception", investigations[0]["missing_reason"])
        self.assertEqual(investigations[0]["records"], [])
        self.assertEqual(investigations[1]["status"], "request_failed")
        self.assertIn("missing_evidence_id", investigations[1]["validation_errors"])
        self.assertEqual(investigations[1]["records"], [])
        self.assertEqual(result["review"]["status"], "ai_reviewed")

    def test_request_recheck_is_controlled_and_never_writes_by_default(self):
        received = []

        def tools(name, args):
            received.append((name, copy.deepcopy(args)))
            return {
                "tool": name,
                "status": "ok",
                "records": [{"evidence_id": "E:recheck:1", "queued": "proposed"}],
            }

        def model(stage, payload):
            if stage == "review":
                return {
                    "review_notes": [],
                    "queries": [
                        {
                            "tool": "request_recheck",
                            "args": {
                                "target_id": "A-demo-001",
                                "hypothesis_ids": ["H_共同测量偏差"],
                                "verification_condition": "补拍同区域对照点并记录标定版本",
                                "action": "补拍同区域对照点并记录标定版本",
                            },
                            "purpose": "登记待复查候选条件。",
                        },
                        {
                            "tool": "request_recheck",
                            "args": {
                                "target_id": "A-demo-001",
                                "hypothesis_ids": ["H_共同测量偏差"],
                                "verification_condition": "直接写入队列",
                                "action": "直接写入队列",
                                "queue": "confirmed",
                            },
                            "purpose": "尝试写入真实队列。",
                        },
                    ],
                }
            return {
                "decisions": _all_adopt(payload),
                "hypotheses": [],
                "rule_conflicts": [],
                "recheck_priority": [],
            }

        result = review_report(self.report, model=model, tools=tools)
        self.assertEqual(len(received), 1)
        self.assertNotIn("queue", received[0][1])
        rejected = result["review"]["queries"]["rejected"]
        self.assertEqual(rejected[0]["code"], "unknown_tool_args:queue")
        tool_requests = result["publication"]["sections"][1]["recheck"]["tool_requests"]
        self.assertEqual(len(tool_requests), 1)
        self.assertIn("request_recheck_recorded_no_archive_write", result["review"]["warnings"])

        # Default stub never writes anywhere and returns a distinct status.
        stub_result = unconfigured_tools("request_recheck", {"target_id": "A-demo-001"})
        self.assertEqual(stub_result["status"], "not_configured")
        self.assertEqual(stub_result["records"], [])
        default_result = review_report(self.report, model=model)
        self.assertEqual(
            default_result["review"]["queries"]["investigations"][0]["status"],
            "not_configured",
        )

    # ------------------------------------------------------------------
    # Five decision types, hypotheses, conflicts, mandatory, planner
    # ------------------------------------------------------------------
    def test_five_decisions_hypotheses_rule_conflict_and_mandatory_retention(self):
        class OneShotRichModel:
            model_name = "rich-fixture"

            def __init__(self):
                self.calls = []

            def __call__(self, stage, payload):
                self.calls.append(stage)
                claims = _claim_ids(payload)
                width_id = _width_fact_id(payload)
                decisions = {item["claim_id"]: item for item in _all_adopt(payload)}
                summary_id = claims["overall_analysis.summary"]
                width_claim = claims["overall_analysis.supporting_facts[3]"]
                branch_condition = claims["future_risk.branches[0].condition"]
                followup0 = claims["followup_actions[0]"]
                recheck0 = claims["overall_analysis.recheck_conditions[0]"]
                recheck1 = claims["overall_analysis.recheck_conditions[1]"]
                decisions[summary_id] = {
                    "claim_id": summary_id,
                    "decision": "修正",
                    "evidence_ids": [width_id],
                    "reason": "保留记录值与不可比限制，避免趋势性措辞。",
                    "replacement": "复查宽度记录值与基准日存在算术差值，但两期标定不一致仍不可比，不判增长；记录值仅作回查。",
                    "hypothesis_ids": [],
                    "limits": ["两期标定不一致，不可直接比较"],
                }
                decisions[width_claim] = {
                    "claim_id": width_claim,
                    "decision": "驳回",
                    "evidence_ids": [width_id],
                    "reason": "原始差值只是记录值算术差，不作为趋势结论保留在正式摘要。",
                    "limits": ["原始差值不自动解释为增长、稳定或修复"],
                }
                decisions[branch_condition] = {
                    "claim_id": branch_condition,
                    "decision": "暂缓",
                    "evidence_ids": [width_id],
                    "reason": "缺少一致标定与同条件复测，暂缓未来分支判断。",
                    "replacement": "缺少一致标定与同条件复测记录，无法判断未来分支是否触发。",
                    "reopen_when": "取得一致标定版本与同条件复测记录后重新判断。",
                    "limits": ["当前标定不一致，不可比"],
                    "hypothesis_ids": [],
                }
                decisions[followup0] = {
                    "claim_id": followup0,
                    "decision": "补充",
                    "evidence_ids": [width_id],
                    "reason": "补充关联标定变更记录与同批次对照点的调查项。",
                    "replacement": "补充核查标定变更记录与同批次对照点，以区分共同测量偏差与局部真实变化。",
                    "hypothesis_ids": ["H_共同测量偏差"],
                    "limits": ["补充内容为待验证假设，不是确定结论"],
                }
                merge_replacement = (
                    "在一致标定与覆盖条件下复拍并补录标定版本与误差记录，条件不足时继续标记未知。"
                )
                for claim_id in (recheck0, recheck1):
                    decisions[claim_id] = {
                        "claim_id": claim_id,
                        "decision": "修正",
                        "evidence_ids": [width_id],
                        "reason": "统一复拍条件并补录标定与误差。",
                        "replacement": merge_replacement,
                        "hypothesis_ids": [],
                        "limits": ["条件不足时继续标记未知"],
                    }
                hypotheses = _resolve_hypotheses(_hypotheses(None), width_id)[:1]
                hypotheses[0]["evidence_gaps"] = ["缺乏标定变更记录", "缺少同批次对照点"]
                return {
                    "review_notes": [],
                    "queries": [],
                    "decisions": list(decisions.values()),
                    "hypotheses": hypotheses,
                    "rule_conflicts": [
                        {
                            "rule_id": "RULE-TREND-INTERPRETATION",
                            "reason": "模型怀疑该规则在缺少误差依据时表述不足，转人工复核，不覆盖原判定。",
                            "evidence_ids": [width_id],
                        }
                    ],
                    "recheck_priority": [
                        {
                            "claim_id": followup0,
                            "priority_reason": "先核查标定变更记录与同批次对照点，再区分两类解释。",
                            "distinguishes": ["H_共同测量偏差"],
                            "if_result": {
                                "H_共同测量偏差": "若对照点记录支持共同偏差，先统一标定条件再复测目标点。"
                            },
                        }
                    ],
                }

        model = OneShotRichModel()
        result = review_report(self.report, model=model)
        publication = result["publication"]
        review = result["review"]
        self.assertEqual(model.calls, ["review"])
        self.assertEqual(review["status"], "ai_reviewed")
        self.assertEqual(publication["status"], "ai_reviewed")
        self.assertTrue(publication["needs_human_review"])
        self._assert_hard_facts_unchanged(publication, self.report)
        decisions_by_type = {d["decision"]: d for d in review["decisions"]}
        self.assertEqual(set(decisions_by_type), set(DECISION_TYPES))

        claims = {c["source_ref"]: c["id"] for c in review["draft"]["claims"]}
        # 驳回: removed from formal conclusion, kept in review record, traceable.
        rejected_id = claims["overall_analysis.supporting_facts[3]"]
        self.assertIn(rejected_id, publication["omitted_claim_ids"])
        rejected = next(d for d in review["decisions"] if d["claim_id"] == rejected_id)
        self.assertFalse(rejected["visible_in_publication"])
        self.assertIn("0.19 mm", rejected["original_text"])
        self.assertTrue(rejected["reason"])
        self.assertFalse(
            any(rejected_id in item.get("claim_ids", []) for item in publication["sections"][0]["items"])
        )
        # But the raw width fact itself stays visible in chapter 2 (hard fact).
        self.assertIn("0.19", json.dumps(publication["sections"][1]["observations"], ensure_ascii=False))

        # 暂缓: missing conditions, recheck method, reopen condition visible.
        deferred_id = claims["future_risk.branches[0].condition"]
        deferred = next(d for d in review["decisions"] if d["claim_id"] == deferred_id)
        self.assertEqual(deferred["decision"], "暂缓")
        deferred_item = next(
            item for item in publication["sections"][2]["items"]
            if deferred_id in item["claim_ids"]
        )
        self.assertIn("暂缓判断", deferred_item["text"])
        self.assertIn("何时可重新判断", deferred_item["text"])
        self.assertIn("复测记录后重新判断", deferred_item["text"])
        self.assertEqual(deferred_item["reopen_when"], "取得一致标定版本与同条件复测记录后重新判断。")

        # 补充: original retained + hypothesis supplement explicitly marked.
        followup0 = claims["followup_actions[0]"]
        ch2_items = publication["sections"][1]["items"]
        supplement = next(item for item in ch2_items if item["item_id"] == f"{followup0}.supp")
        self.assertEqual(supplement["kind"], "hypothesis_supplement")
        self.assertIn("补充假设，待验证", supplement["text"])
        self.assertEqual(supplement["hypothesis_ids"], ["H_共同测量偏差"])
        self.assertIn("假设，非事实", publication["markdown"])
        self.assertIn("未取得反证", publication["markdown"])

        # 修正: both before and after preserved; limits visible.
        summary_id = claims["overall_analysis.summary"]
        summary_decision = next(d for d in review["decisions"] if d["claim_id"] == summary_id)
        self.assertEqual(summary_decision["decision"], "修正")
        self.assertNotEqual(summary_decision["original_text"], summary_decision["revised_text"])
        self.assertTrue(any("不可直接比较" in limit for limit in summary_decision["limits"]))
        summary_item = next(
            item for item in publication["sections"][0]["summary_items"]
            if summary_id in item["claim_ids"]
        )
        self.assertEqual(summary_item["previous_text"], summary_decision["original_text"])
        self.assertTrue(any("不可直接比较" in limit for limit in summary_item["limits"]))

        # Duplicate recheck demands merged while preserving all claim IDs.
        recheck = publication["sections"][1]["recheck"]
        merged_asks = [
            ask for ask in recheck["asks"] if ask["source_ref"] == "overall_analysis.recheck_conditions[0]"
        ]
        self.assertEqual(len(merged_asks), 1)
        self.assertEqual(
            merged_asks[0]["claim_ids"],
            [claims["overall_analysis.recheck_conditions[0]"], claims["overall_analysis.recheck_conditions[1]"]],
        )
        self.assertEqual(len(recheck["dedupe_merges"]), 1)
        self.assertEqual(
            recheck["dedupe_merges"][0]["merged_ask_id"],
            claims["overall_analysis.recheck_conditions[1]"],
        )
        # Rule conflict recorded for human review, original rule/state unchanged.
        conflicts = publication["manual_review"]["rule_conflicts"]
        self.assertEqual(len(conflicts), 1)
        self.assertEqual(conflicts[0]["rule_id"], "RULE-TREND-INTERPRETATION")
        self.assertEqual(conflicts[0]["status"], "pending_human_review")
        self.assertTrue(conflicts[0]["rule_unchanged"])
        self.assertEqual(publication["sections"][1]["rule_results"], self.report["rule_results"])
        self.assertIn("规则冲突", publication["markdown"])
        # Mandatory items retained even though model only returned optional asks.
        mandatory_ids = [m["mandatory_id"] for m in publication["sections"][1]["recheck"]["mandatory"]]
        self.assertEqual(
            mandatory_ids, [m["mandatory_id"] for m in self.baseline_mandatory]
        )
        # Review record audit fields.
        self.assertTrue(review["queries"]["investigations"] == [])
        self.assertTrue(all("duration_ms" in c for c in review["model"]["calls"]))
        self.assertEqual(review["model"]["stages"], ["review"])
        self.assertIn("versions", review["knowledge"])

    def test_merged_duplicate_claims_preserve_all_ids_without_duplicate_items(self):
        class MergeModel:
            def __call__(self, stage, payload):
                claims = _claim_ids(payload)
                width_id = _width_fact_id(payload)
                decisions = {item["claim_id"]: item for item in _all_adopt(payload)}
                first = claims["overall_analysis.recheck_conditions[0]"]
                second = claims["overall_analysis.recheck_conditions[1]"]
                decisions.pop(first)
                decisions.pop(second)
                decisions[first] = {
                    "claim_id": first,
                    "claim_ids": [first, second],
                    "decision": "修正",
                    "evidence_ids": [width_id],
                    "reason": "重复复查需求合并修订。",
                    "replacement": "在一致标定与覆盖条件下复拍并补录标定版本与误差记录，条件不足时继续标记未知。",
                    "hypothesis_ids": [],
                    "limits": ["条件不足时继续标记未知"],
                }
                return {
                    "review_notes": [],
                    "queries": [],
                    "decisions": list(decisions.values()),
                    "hypotheses": [],
                    "rule_conflicts": [],
                    "recheck_priority": [],
                }

        result = review_report(self.report, model=MergeModel())
        publication = result["publication"]
        review = result["review"]
        self.assertEqual(review["status"], "ai_reviewed")
        claims = {c["source_ref"]: c["id"] for c in review["draft"]["claims"]}
        first = claims["overall_analysis.recheck_conditions[0]"]
        second = claims["overall_analysis.recheck_conditions[1]"]
        decision_entries = [
            d for d in review["decisions"]
            if first in d.get("claim_ids", []) or second in d.get("claim_ids", [])
        ]
        self.assertEqual(len(decision_entries), 1)
        self.assertEqual(decision_entries[0]["claim_ids"], [first, second])
        public_entries = [
            d for d in publication["decisions"]
            if first in d.get("claim_ids", []) or second in d.get("claim_ids", [])
        ]
        self.assertEqual(len(public_entries), 1)
        ch2 = publication["sections"][1]
        matching_items = [
            item for item in ch2["items"]
            if first in item.get("claim_ids", []) or second in item.get("claim_ids", [])
        ]
        self.assertEqual(len(matching_items), 1)
        self.assertEqual(matching_items[0]["claim_ids"], [first, second])
        merged_ordered = [
            entry for entry in ch2["recheck"]["ordered"]
            if entry.get("claim_ids") == [first, second]
        ]
        self.assertEqual(len(merged_ordered), 1)

    def test_custom_planner_and_planner_failure(self):
        def one_shot(stage, payload):
            return {
                "review_notes": [],
                "queries": [],
                "decisions": _all_adopt(payload),
                "hypotheses": [],
                "rule_conflicts": [],
                "recheck_priority": [],
            }

        seen = {}

        def planner(payload):
            seen["mandatory"] = [m["mandatory_id"] for m in payload["mandatory"]]
            seen["asks"] = [a["ask_id"] for a in payload["asks"]]
            optional = [a["ask_id"] for a in payload["asks"]]
            # Drop mandatory from the requested order on purpose; must be retained.
            return {
                "ordered_ids": list(reversed(optional)),
                "notes": ["按路线约束重排可选复查项。"],
                "deferred": [],
            }

        result = review_report(
            self.report, model=one_shot, planner=planner,
            planner_constraints={"route": "right-wall", "max_minutes": 20},
        )
        recheck = result["publication"]["sections"][1]["recheck"]
        self.assertEqual(result["review"]["planner"]["used"], "custom")
        ordered_ids = [entry["item_id"] for entry in recheck["ordered"]]
        first_mandatory_index = min(
            ordered_ids.index(m) for m in seen["mandatory"]
        )
        self.assertTrue(all(
            ordered_ids.index(a) < first_mandatory_index for a in seen["asks"]
        ))
        self.assertEqual(len(ordered_ids), len(seen["mandatory"]) + len(seen["asks"]))
        self.assertTrue(set(seen["mandatory"]) <= set(ordered_ids))

        def broken_planner(payload):
            raise RuntimeError("route planner offline")

        result_broken = review_report(
            self.report, model=one_shot, planner=broken_planner
        )
        self.assertEqual(result_broken["review"]["planner"]["used"], "default")
        self.assertIn("route planner offline", result_broken["review"]["planner"]["error"])
        self.assertEqual(
            [m["mandatory_id"] for m in result_broken["publication"]["sections"][1]["recheck"]["mandatory"]],
            [m["mandatory_id"] for m in self.baseline_mandatory],
        )

    # ------------------------------------------------------------------
    # Semantic interception extras
    # ------------------------------------------------------------------
    def test_condition_loss_and_hypothesis_as_fact_are_intercepted(self):
        class ConditionModel:
            def __call__(self, stage, payload):
                claims = _claim_ids(payload)
                width_id = _width_fact_id(payload)
                decisions = {item["claim_id"]: item for item in _all_adopt(payload)}
                branch_id = claims["future_risk.branches[0].condition"]
                decisions[branch_id] = {
                    "claim_id": branch_id,
                    "decision": "修正",
                    "evidence_ids": [width_id],
                    "reason": "改为确定性预测表述。",
                    "replacement": "标定核查后按现状延续跟踪。",
                    "limits": ["未来分支仍为条件性情景，不是预测"],
                    "hypothesis_ids": [],
                }
                return {
                    "review_notes": [],
                    "queries": [],
                    "decisions": list(decisions.values()),
                    "hypotheses": [],
                    "rule_conflicts": [],
                    "recheck_priority": [],
                }

        result = review_report(self.report, model=ConditionModel())
        review = result["review"]
        branch_id = next(
            c["id"] for c in review["draft"]["claims"]
            if c["source_ref"] == "future_risk.branches[0].condition"
        )
        decision = next(d for d in review["decisions"] if d["claim_id"] == branch_id)
        self.assertEqual(decision["status"], "fail_closed")
        self.assertIn("condition_lost", {e["code"] for e in decision["validation_errors"]})
        self.assertEqual(result["publication"]["status"], "partial_fallback")
        branch_item = next(
            item for item in result["publication"]["sections"][2]["items"]
            if branch_id in item["claim_ids"]
        )
        self.assertEqual(branch_item["source"], "rule_fail_closed")
        self.assertIn("待人工复核", branch_item["text"])
        formal_text, advisory_text = result["publication"]["markdown"].split("### 审查未通过条目", 1)
        self.assertNotIn("标定核查后按现状延续跟踪", formal_text)
        self.assertIn("标定核查后按现状延续跟踪", advisory_text)
        self.assertIn("存在风险，仅供参考，不构成正式结论", advisory_text)

        class HypothesisAsFactModel:
            def __call__(self, stage, payload):
                width_id = _width_fact_id(payload)
                decisions = {item["claim_id"]: item for item in _all_adopt(payload)}
                followup0 = _claim_ids(payload)["followup_actions[0]"]
                decisions[followup0] = {
                    "claim_id": followup0,
                    "decision": "补充",
                    "evidence_ids": [width_id],
                    "reason": "补充解释。",
                    "replacement": "已确认共同测量偏差是唯一原因。",
                    "hypothesis_ids": ["H_共同测量偏差"],
                    "limits": ["待验证"],
                }
                hypotheses = _resolve_hypotheses(_hypotheses(None), width_id)[:1]
                return {
                    "review_notes": [],
                    "queries": [],
                    "decisions": list(decisions.values()),
                    "hypotheses": hypotheses,
                    "rule_conflicts": [],
                    "recheck_priority": [],
                }

        result2 = review_report(self.report, model=HypothesisAsFactModel())
        review2 = result2["review"]
        followup0 = next(
            c["id"] for c in review2["draft"]["claims"]
            if c["source_ref"] == "followup_actions[0]"
        )
        decision2 = next(d for d in review2["decisions"] if d["claim_id"] == followup0)
        self.assertEqual(decision2["status"], "fail_closed")
        codes2 = {e["code"] for e in decision2["validation_errors"]}
        self.assertIn("hypothesis_as_fact", codes2)
        formal2, advisory2 = result2["publication"]["markdown"].split("### 审查未通过条目", 1)
        self.assertNotIn("已确认共同测量偏差", formal2)
        self.assertIn("存在风险，仅供参考，不构成正式结论", advisory2)
        self.assertIn("已确认共同测量偏差", advisory2)

    def test_invalid_hypothesis_counter_evidence_is_rejected(self):
        class BadHypothesisModel:
            def __call__(self, stage, payload):
                summary_id = _claim_ids(payload)["overall_analysis.summary"]
                width_id = _width_fact_id(payload)
                decisions = {item["claim_id"]: item for item in _all_adopt(payload)}
                decisions[summary_id] = {
                    "claim_id": summary_id,
                    "decision": "修正",
                    "evidence_ids": [width_id],
                    "reason": "引用无效假设。",
                    "replacement": "邻近对照点同向变化提示需先核查共同测量偏差（假设，待验证）。",
                    "hypothesis_ids": ["H_bad"],
                    "limits": ["两期标定不一致，不可直接比较"],
                }
                return {
                    "review_notes": [],
                    "queries": [],
                    "decisions": list(decisions.values()),
                    "hypotheses": [
                        {
                            "hypothesis_id": "H_bad",
                            "statement": "可能存在共同测量偏差。",
                            "support_evidence_ids": [width_id],
                            "counter_evidence_ids": [],
                            "counter_evidence": "凑数的反证",
                            "evidence_gaps": ["缺标定记录"],
                            "discrimination": "复核标定记录。",
                        }
                    ],
                    "rule_conflicts": [],
                    "recheck_priority": [],
                }

        result = review_report(self.report, model=BadHypothesisModel())
        review = result["review"]
        self.assertEqual(
            review["hypothesis_errors"][0]["code"], "counter_evidence_expected_none_found"
        )
        summary_id = next(
            c["id"] for c in review["draft"]["claims"]
            if c["source_ref"] == "overall_analysis.summary"
        )
        decision = next(d for d in review["decisions"] if d["claim_id"] == summary_id)
        self.assertEqual(decision["status"], "fail_closed")
        self.assertIn("unknown_hypothesis_id", {e["code"] for e in decision["validation_errors"]})
        self.assertEqual(result["publication"]["hypotheses"], [])
        self.assertNotIn("凑数的反证", result["publication"]["markdown"])

    # ------------------------------------------------------------------
    # Tool/transport contracts
    # ------------------------------------------------------------------
    def test_integration_with_b_toolbox_four_period_paired(self):
        """Wire the real Work Package B in-memory toolbox fixture (no network)."""
        from assessment.p2_tools_fixtures import build_four_period_toolbox

        fixture_with, toolbox_with = build_four_period_toolbox(with_neighbors=True)
        fixture_without, toolbox_without = build_four_period_toolbox(with_neighbors=False)
        report = fixture_with["report"]
        report_without = fixture_without["report"]
        self.assertEqual(report["observed_facts"], report_without["observed_facts"])
        baseline = rule_publication(report)

        result_with = review_report(
            report, model=PairedGrowthModel(), tools=toolbox_with.tools,
            batch_key="b-toolbox-with",
        )
        result_without = review_report(
            report_without, model=PairedGrowthModel(), tools=toolbox_without.tools,
            batch_key="b-toolbox-without",
        )
        inv_with = result_with["review"]["queries"]["investigations"][0]
        inv_without = result_without["review"]["queries"]["investigations"][0]
        self.assertEqual(inv_with["tool"], "query_nearby_defects")
        self.assertEqual(inv_with["status"], "ok")
        self.assertTrue(inv_with["records"])
        self.assertTrue(
            all(record["evidence_id"].startswith("E:nearby:") for record in inv_with["records"])
        )
        self.assertEqual(inv_without["status"], "no_records")
        self.assertEqual(inv_without["records"], [])
        self.assertTrue(
            inv_without.get("missing_reason") or inv_without.get("missing")
        )

        pub_with = result_with["publication"]
        pub_without = result_without["publication"]
        for publication, source_report in ((pub_with, report), (pub_without, report_without)):
            ch2 = publication["sections"][1]
            self.assertEqual(ch2["observations"], source_report["observed_facts"])
            self.assertEqual(ch2["changes"], source_report["changes"])
            self.assertEqual(ch2["rule_results"], source_report["rule_results"])
            self.assertEqual(ch2["missing_evidence"], source_report["missing_evidence"])
            self.assertEqual(
                [m["mandatory_id"] for m in ch2["recheck"]["mandatory"]],
                [m["mandatory_id"] for m in baseline["sections"][1]["recheck"]["mandatory"]],
            )
        self.assertIn("邻近对照点同向变化", pub_with["markdown"])
        self.assertIn("共同测量偏差", pub_with["markdown"])
        self.assertNotIn("邻近对照点同向变化", pub_without["markdown"])
        self.assertIn("不可比", pub_without["markdown"])
        self.assertIn("不判增长", pub_without["markdown"])
        self.assertIn("暂缓判断", pub_without["markdown"])
        for section_id in ("overall", "specific", "future_risk"):
            self.assertNotEqual(
                _section_texts(pub_with, section_id),
                _section_texts(baseline, section_id),
            )
            self.assertNotEqual(
                _section_texts(pub_without, section_id),
                _section_texts(baseline, section_id),
            )
            self.assertNotEqual(
                _section_texts(pub_with, section_id),
                _section_texts(pub_without, section_id),
            )

    def test_tool_argument_validation(self):
        ok, reason, args = validate_tool_call(
            "query_history",
            {"target_id": "A-demo-001", "cutoff_date": "2026-01-03"},
            self.report,
        )
        self.assertTrue(ok, reason)
        self.assertEqual(args["cutoff_date"], "2026-01-03")

        ok, reason, _ = validate_tool_call(
            "query_history", {"target_id": "A-demo-001", "cutoff_date": "2026-12-30"}, self.report
        )
        self.assertFalse(ok)
        self.assertEqual(reason, "future_date_not_allowed")

        ok, reason, args = validate_tool_call(
            "search_knowledge",
            {"query": "裂缝", "scope": SCOPE, "as_of_date": EVAL_DATE},
            self.report,
        )
        self.assertTrue(ok, reason)
        self.assertEqual(args["as_of_date"], EVAL_DATE)

        ok, reason, _ = validate_tool_call(
            "request_recheck",
            {
                "target_id": "A-demo-001",
                "hypothesis_ids": ["H_共同测量偏差"],
                "verification_condition": "补拍同区域对照点",
                "action": "补拍同区域对照点并记录标定版本",
                "mode": "queue",
            },
            self.report,
        )
        self.assertFalse(ok)
        self.assertEqual(reason, "unknown_tool_args:mode")

        for name, bad_args, expected_prefix in [
            ("shell_command", {}, "unknown_tool"),
            ("query_history", {"target_id": "A-demo-001", "sql": "SELECT 1"}, "unknown_tool_args"),
            ("request_recheck", {"target_id": "A-demo-001", "queue": "confirmed"}, "unknown_tool_args"),
            ("query_fmea", {"defect_group": "gas"}, "invalid_arg"),
            ("query_measurement", {"observation_id": "../secret"}, "invalid_arg"),
            ("query_nearby_defects", {"target_id": "A-demo-001", "max_distance_m": 500}, "invalid_arg"),
        ]:
            ok, reason, _ = validate_tool_call(name, bad_args, self.report)
            self.assertFalse(ok, f"{name} {bad_args}")
            self.assertTrue(reason.startswith(expected_prefix), f"{reason} vs {expected_prefix}")

    def test_local_ollama_transport_is_localhost_only_and_parses_strict_json(self):
        with self.assertRaises(ValueError):
            LocalOllamaModel(host="10.0.0.5")
        with self.assertRaises(ValueError):
            LocalOllamaModel(host="example.com")
        with self.assertRaises(ValueError):
            LocalOllamaModel(port=0)
        with self.assertRaises(ValueError):
            LocalOllamaModel(model="")
        local = build_ollama_model(host="localhost", port=11434, model="qwen-test")
        self.assertEqual(local.model_name, "qwen-test")

        class FakeResponse:
            status = 200

            def read(self, size=-1):
                return json.dumps(
                    {"message": {"content": json.dumps({"queries": [], "review_notes": []})}},
                    ensure_ascii=False,
                ).encode("utf-8")

        class FakeConnection:
            def __init__(self, *args, **kwargs):
                self.args = args
                self.kwargs = kwargs
                self.request_args = None
                self.closed = False

            def request(self, method, path, body=None, headers=None):
                self.request_args = (method, path, body, headers)

            def getresponse(self):
                return FakeResponse()

            def close(self):
                self.closed = True

        fake = FakeConnection()

        def fake_factory(*args, **kwargs):
            return fake

        with patch("assessment.p2_review.http.client.HTTPConnection", side_effect=fake_factory):
            parsed = local("review", {"stage": "review"})
        self.assertEqual(parsed, {"queries": [], "review_notes": []})
        method, path, body, headers = fake.request_args
        self.assertEqual(method, "POST")
        self.assertEqual(path, "/api/chat")
        payload = json.loads(body.decode("utf-8"))
        self.assertEqual(payload["model"], "qwen-test")
        self.assertFalse(payload["stream"])
        self.assertEqual(payload["format"], "json")
        self.assertTrue(fake.closed)

        class TimeoutConnection(FakeConnection):
            def request(self, *args, **kwargs):
                raise socket.timeout("timed out")

        with patch(
            "assessment.p2_review.http.client.HTTPConnection",
            side_effect=lambda *a, **k: TimeoutConnection(),
        ):
            with self.assertRaises(ModelTimeoutError):
                local("review", {"stage": "review"})

        class BadStatusConnection(FakeConnection):
            def getresponse(self):
                response = FakeResponse()
                response.status = 503
                return response

        with patch(
            "assessment.p2_review.http.client.HTTPConnection",
            side_effect=lambda *a, **k: BadStatusConnection(),
        ):
            with self.assertRaises(ModelTransportError):
                local("review", {"stage": "review"})

    def test_review_report_validates_inputs_and_does_not_mutate_report(self):
        original = copy.deepcopy(self.report)
        with self.assertRaises(ValueError):
            review_report(self.report, model=lambda s, p: {}, max_queries=-1)
        with self.assertRaises(ValueError):
            review_report(self.report, model=lambda s, p: {}, max_corrections=-1)
        with self.assertRaises(TypeError):
            review_report(self.report, model="not-callable")
        self.assertEqual(self.report, original)
        bad = copy.deepcopy(self.report)
        bad.pop("overall_analysis")
        with self.assertRaises(ContractError):
            review_report(bad, model=lambda s, p: {})

    def test_render_publication_markdown_is_deterministic(self):
        publication = rule_publication(self.report)
        self.assertEqual(render_publication_markdown(publication), publication["markdown"])
        self.assertEqual(publication["markdown"].count("## 1. 总体分析"), 1)
        self.assertEqual(publication["markdown"].count("## 2. 已有具体研判信息"), 1)
        self.assertEqual(publication["markdown"].count("## 3. 未来风险（条件性分支）"), 1)


if __name__ == "__main__":
    unittest.main()
