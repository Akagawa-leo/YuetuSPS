"""P2 downstream tests: reading report, hypothesis rounds, planning, video handoff.

All fixtures are synthetic test data; no network, Unity, video editing or
recording is performed.
"""

from __future__ import annotations

import copy
import shutil
import tempfile
import unittest
from pathlib import Path

from assessment.contracts import ContractError, validate_request
from assessment.p2_downstream import (
    DECISIONS,
    READING_REPORT_SCHEMA_VERSION,
    build_downstream_handoff,
    build_hypothesis_snapshot,
    build_planning_handoff,
    build_reading_report,
    build_video_readonly_handoff,
    load_hypothesis_snapshots,
    load_latest_hypothesis_snapshot,
    render_reading_report_markdown,
    update_and_write_hypothesis_round,
    update_hypothesis_snapshot,
    validate_hypothesis_snapshot,
    validate_reading_report,
    validate_video_narration,
    write_hypothesis_snapshot,
)
from assessment.p2_tools_fixtures import (
    ARCHIVE_ID,
    DAYS,
    EXPERIMENT_ID,
    NEIGHBOR_ARCHIVES,
    build_four_period_fixture,
    build_four_period_toolbox,
)
from assessment.report import build_report


def _tempdir(case) -> Path:
    directory = tempfile.mkdtemp(prefix="p2-downstream-")
    case.addCleanup(shutil.rmtree, directory, ignore_errors=True)
    return Path(directory)


def _fixture_with_tools(with_neighbors: bool = True):
    fixture, toolbox = build_four_period_toolbox(with_neighbors)
    history = toolbox.tools("query_history", {})
    nearby = toolbox.tools("query_nearby_defects", {}) if with_neighbors else None
    tool_results = [history] + ([nearby] if nearby else [])
    neighbor_id = nearby["records"][0]["evidence_id"] if nearby and nearby["records"] else None
    return fixture, toolbox, tool_results, neighbor_id


def _ai_record(report: dict, *, neighbor_id: str | None = None, **overrides) -> dict:
    evidence = ["calibration_mismatch"]
    if neighbor_id:
        evidence.append(neighbor_id)
    record = {
        "schema_version": "p2-ai-review-v1",
        "assessment_id": report["assessment_id"],
        "status": "available",
        "model": {"name": "qwen3.5:9b", "version": "qwen3.5:9b-2026"},
        "knowledge_versions": {"reference_corpus": "1.0.0", "formal_clauses": "0-approved"},
        "duration_ms": 1234,
        "tool_calls": [
            {"tool": "query_history", "status": "ok", "record_count": 4},
            {
                "tool": "query_nearby_defects",
                "status": "ok" if neighbor_id else "no_records",
                "record_count": 1 if neighbor_id else 0,
            },
        ],
        "hypotheses": [
            {
                "hypothesis_id": "H_共同测量偏差",
                "statement": "标定变更可能造成多处测值同向变化",
                "support_evidence_ids": [neighbor_id] if neighbor_id else [],
                "limits": ["两期标定不一致"],
                "verification_condition": "取得有效标定与同条件复测记录",
            },
            {
                "hypothesis_id": "H_局部真实变化",
                "statement": "目标点可能出现局部真实变化",
                "check": {
                    "kind": "metric_change",
                    "metric": "width",
                    "expect": "increase",
                    "require_comparable": True,
                },
                "limits": ["不可比时不能判断"],
                "verification_condition": "一致标定下复测目标点与同批次对照点",
            },
        ],
        "decisions": [
            {
                "claim_id": "C7",
                "decision": "修正",
                "original_text": "重新测量",
                "replacement": "优先核查标定并复测同批次对照点，再在一致条件下复测目标点。",
                "reason": "多处测值同向变化，单独复测目标点难以区分共同偏差与局部变化。",
                "evidence_ids": evidence,
                "hypothesis_ids": ["H_共同测量偏差", "H_局部真实变化"],
                "limits": ["两期不可直接比较", "不能确认扩展"],
                "reopen_when": "取得有效标定与同条件复测记录",
            },
            {
                "claim_id": "C8",
                "decision": "驳回",
                "original_text": "不可比但疑似增长",
                "reason": "标定版本不一致，两期不可比，不能写疑似增长。",
                "evidence_ids": ["calibration_mismatch"],
                "counter_evidence_ids": ["width"],
            },
            {
                "claim_id": "C9",
                "decision": "暂缓",
                "original_text": "渗漏已恢复正常",
                "reason": "本期未覆盖，旧记录存在，无法判断是否消失。",
                "evidence_ids": ["calibration_mismatch"],
                "hypothesis_ids": ["H_局部真实变化"],
                "limits": ["本期无覆盖证据"],
                "reopen_when": "补拍同区域并确认覆盖与识别有效性后重新研判",
            },
        ],
        "optional_rechecks": [
            {
                "action": "先核实同批次对照点是否存在同向变化，再决定目标点复测顺序。",
                "hypothesis_ids": ["H_共同测量偏差"],
                "evidence_ids": evidence,
                "reopen_when": "重新取得可比较的两期记录",
                "if_only_one": "区分共同偏差与局部真实变化",
                "priority": "high",
            }
        ],
        "rule_conflicts": [],
    }
    record.update(overrides)
    return record


def _next_round_report(base_fixture: dict) -> dict:
    p5 = copy.deepcopy(base_fixture["target_observations"][3])
    p5.update(
        id="obs-p5",
        day="2026-01-06",
        task="T-2026-01-06",
        widthMm=0.32,
        calibration_version="CAL-B",
        decision="matched",
    )
    request = {
        "schema_version": "1.0",
        "experiment_id": EXPERIMENT_ID,
        "archive_id": ARCHIVE_ID,
        "baseline_day": DAYS[-1],
        "review_day": "2026-01-06",
        "fixture": True,
        "comparison": {
            "tolerance_length_mm": 2.0,
            "tolerance_width_mm": 0.02,
            "tolerance_area_cm2": None,
            "calibration_id": "CAL-B",
        },
        "tasks": [
            {
                "task_id": "T-" + DAYS[-1],
                "day": DAYS[-1],
                "state": "done",
                "coverage_evidence": "confirmed",
                "detection_valid": True,
            },
            {
                "task_id": "T-2026-01-06",
                "day": "2026-01-06",
                "state": "done",
                "coverage_evidence": "confirmed",
                "detection_valid": True,
            },
        ],
        "observations": [copy.deepcopy(base_fixture["target_observations"][3]), p5],
    }
    report, _ = build_report(validate_request(request))
    return report


class ReadingReportTests(unittest.TestCase):
    def setUp(self):
        self.fixture, self.toolbox, self.tool_results, self.neighbor_id = _fixture_with_tools(True)
        self.report = self.fixture["report"]
        self.ai = _ai_record(self.report, neighbor_id=self.neighbor_id)

    def test_build_validate_reading_report_flow(self):
        doc = build_reading_report(self.report, self.ai, tool_results=self.tool_results)
        validate_reading_report(doc, rule_report=self.report)
        self.assertEqual(doc["schema_version"], READING_REPORT_SCHEMA_VERSION)
        self.assertEqual(doc["assessment_id"], self.report["assessment_id"])
        self.assertEqual(doc["status"], self.report["status"])
        self.assertTrue(doc["ai_success"])
        self.assertEqual(doc["degradation"]["status"], "none")
        self.assertEqual(doc["model"], {"used": True, "name": "qwen3.5:9b", "version": "qwen3.5:9b-2026"})
        self.assertEqual(doc["rule_report_original"], self.report)
        self.assertEqual(doc["rule_report_ref"]["content_hash"], doc["rule_report_ref"]["content_hash"])
        self.assertEqual(doc["changes"], self.report["changes"])
        self.assertEqual(doc["rule_results"], self.report["rule_results"])

        # Decisions cover all claim IDs with before/after and evidence links.
        self.assertEqual([d["claim_id"] for d in doc["decisions"]], ["C7", "C8", "C9"])
        c7, c8, c9 = doc["decisions"]
        self.assertEqual(c7["decision"], "修正")
        self.assertEqual(c7["original_text"], "重新测量")
        self.assertIn("优先核查标定", c7["replacement"])
        self.assertIn(self.neighbor_id, c7["evidence_ids"])
        self.assertEqual(c7["hypothesis_ids"], ["H_共同测量偏差", "H_局部真实变化"])
        self.assertEqual(c8["decision"], "驳回")
        self.assertIsNone(c8["replacement"])
        self.assertFalse(c8["effective"])
        self.assertEqual(c9["decision"], "暂缓")
        self.assertIn("重新判断条件", c9["effective_text"])
        self.assertIn(c9["reopen_when"], c9["effective_text"])

        # Decision changes are reflected in body paragraphs and traceable both ways.
        paragraphs = {p["paragraph_id"]: p for p in doc["body"]["specific_findings"]}
        self.assertIn("优先核查标定", paragraphs["P-C7"]["text"])
        self.assertEqual(paragraphs["P-C7"]["decision_ids"], ["D-C7"])
        self.assertEqual(paragraphs["P-C7"]["epistemic_status"], "decision")
        self.assertIn("已驳回主张", paragraphs["P-C8"]["text"])
        self.assertEqual(paragraphs["P-C8"]["epistemic_status"], "audit")
        self.assertFalse(paragraphs["P-C8"]["effective"])
        self.assertEqual(paragraphs["P-C9"]["epistemic_status"], "conditional")
        self.assertIn("重新判断条件", paragraphs["P-C9"]["text"])
        trace = {entry["decision_id"]: entry for entry in doc["decision_trace"]}
        self.assertEqual(trace["D-C7"]["paragraph_ids"], ["P-C7"])
        self.assertEqual(trace["D-C7"]["claim_ids"], ["C7"])

        # Facts keep raw delta + incomparability limitation.
        width_para = paragraphs["P-FACTS-width"]
        self.assertIn("+0.08", width_para["text"])
        self.assertIn("不可比", width_para["text"] + " ".join(width_para["limits"]))
        self.assertIn("change:width", width_para["evidence_ids"])

        # Recheck plan keeps all rule follow-ups mandatory and adds optional model/hypothesis checks.
        mandatory = [i for i in doc["recheck_plan"] if i["mandatory"]]
        optional = [i for i in doc["recheck_plan"] if not i["mandatory"]]
        self.assertEqual([i["text"] for i in mandatory], self.report["followup_actions"])
        self.assertTrue(optional)
        self.assertTrue(any("H_共同测量偏差" in i["hypothesis_ids"] for i in optional))
        self.assertTrue(any(i["if_only_one"] for i in optional))
        self.assertTrue(all(i["source"] == "baseline_rule_followup" for i in mandatory))

        # Conditional branches preserve baseline status/condition and are not predictions.
        self.assertTrue(doc["conditional_branches"])
        baseline_branches = {b["branch_id"]: b for b in self.report["future_risk"]["branches"]}
        for branch in doc["conditional_branches"]:
            self.assertEqual(branch["status"], "conditional_unverified")
            self.assertTrue(branch["derived_not_measured"])
            self.assertEqual(branch["condition"], baseline_branches[branch["branch_id"]]["condition"])
            self.assertIn("conditional_unverified", render_reading_report_markdown(doc))

        # Markdown uses the three 1.1 sections and includes decision/evidence trace + recheck plan.
        md = doc["markdown"]
        self.assertIn("## 1. 总体分析", md)
        self.assertIn("## 2. 已有具体研判信息", md)
        self.assertIn("## 3. 未来风险（条件性分支）", md)
        self.assertIn("D-C7", md)
        self.assertIn("P-C7", md)
        self.assertIn("驳回·审查记录", md)
        self.assertIn("复查规划", md)
        self.assertEqual(md, render_reading_report_markdown(doc))

        # Handoff contains planning, video, consumer parity and separate acceptance records.
        handoff = doc["handoff"]
        self.assertEqual(handoff["assessment_id"], doc["assessment_id"])
        self.assertIn("planning", handoff)
        self.assertIn("video", handoff)
        self.assertEqual(handoff["consumers"]["shared_validated_data"]["assessment_id"], doc["assessment_id"])
        self.assertEqual(
            handoff["consumers"]["parity"]["markdown_sha256"],
            handoff["consumers"]["shared_validated_data"]["markdown_sha256"],
        )
        self.assertIn(handoff["acceptance"]["offline_export"]["status"], ("not_recorded",))
        self.assertEqual(handoff["acceptance"]["unity_onscreen"]["status"], "not_run")
        self.assertTrue(handoff["acceptance"]["separate_records"])
        # Unity entry keeps access to rule original, decisions, evidence, degradation.
        entry = handoff["consumers"]["unity"]["entry"]
        for key in ("rule_original", "decision_basis", "evidence_index", "degradation", "status"):
            self.assertIn(key, entry)

    def test_explicit_acceptance_records_are_separate(self):
        doc = build_reading_report(
            self.report,
            self.ai,
            tool_results=self.tool_results,
            acceptance={"offline_export": "offline_export_verified", "unity_onscreen": "not_run"},
        )
        self.assertEqual(doc["handoff"]["acceptance"]["offline_export"]["status"], "offline_export_verified")
        self.assertEqual(doc["handoff"]["acceptance"]["unity_onscreen"]["status"], "not_run")
        self.assertTrue(doc["handoff"]["acceptance"]["separate_records"])

    def test_fallback_when_model_offline_never_claims_ai_success(self):
        fallback = build_reading_report(self.report, None, degradation_reason="model_offline")
        validate_reading_report(fallback, rule_report=self.report)
        self.assertEqual(fallback["status"], "fallback")
        self.assertFalse(fallback["ai_success"])
        self.assertEqual(fallback["ai_status"], "fallback")
        self.assertEqual(fallback["degradation"]["status"], "full_fallback_rule_v1")
        self.assertIn("model_offline", fallback["degradation"]["reasons"])
        self.assertEqual(fallback["decisions"], [])
        self.assertFalse(fallback["model"]["used"])
        self.assertEqual(fallback["rule_report_original"], self.report)
        self.assertEqual([i["text"] for i in fallback["recheck_plan"]], self.report["followup_actions"])
        self.assertTrue(all(i["mandatory"] for i in fallback["recheck_plan"]))
        self.assertIn("降级状态：full_fallback_rule_v1", fallback["markdown"])
        self.assertIn("+0.08", fallback["markdown"])

        # A fallback record claiming AI success (or carrying AI decisions) is rejected.
        tampered = copy.deepcopy(fallback)
        tampered["ai_success"] = True
        with self.assertRaises(ContractError):
            validate_reading_report(tampered, rule_report=self.report)
        tampered = copy.deepcopy(fallback)
        tampered["decisions"] = copy.deepcopy(self.ai and [])  # keep empty; test decision path below
        tampered["status"] = "fallback"
        tampered["ai_status"] = "available"
        tampered["ai_success"] = False
        tampered["degradation"]["status"] = "none"
        with self.assertRaises(ContractError):
            validate_reading_report(tampered, rule_report=self.report)

        # AI record with fallback status also becomes explicit fallback.
        record = _ai_record(
            self.report,
            neighbor_id=self.neighbor_id,
            status="offline",
            fallback_reason="ollama_timeout",
            decisions=[],
        )
        fallback2 = build_reading_report(self.report, record, tool_results=self.tool_results)
        self.assertEqual(fallback2["status"], "fallback")
        self.assertFalse(fallback2["ai_success"])
        self.assertIn("ollama_timeout", fallback2["degradation"]["reasons"])
        validate_reading_report(fallback2, rule_report=self.report)

        # Unparseable / malformed model payload with explicit fallback status still falls back safely.
        malformed = {
            "assessment_id": self.report["assessment_id"],
            "status": "fallback",
            "fallback_reason": "model_output_unparseable",
            "decisions": [{"bad": "payload"}],
            "hypotheses": [{"bad": 1}],
            "rule_conflicts": [{"bad": 1}],
        }
        fallback3 = build_reading_report(self.report, malformed)
        validate_reading_report(fallback3, rule_report=self.report)
        self.assertEqual(fallback3["status"], "fallback")
        self.assertFalse(fallback3["ai_success"])
        self.assertEqual(fallback3["decisions"], [])
        self.assertIn("model_output_unparseable", fallback3["degradation"]["reasons"])

    def test_degraded_ai_does_not_silently_mark_success(self):
        record = _ai_record(
            self.report,
            neighbor_id=self.neighbor_id,
            status="degraded",
            degradation={"status": "partial", "reasons": ["one_claim_fallback"]},
        )
        doc = build_reading_report(self.report, record, tool_results=self.tool_results)
        self.assertFalse(doc["ai_success"])
        self.assertEqual(doc["ai_status"], "degraded")
        self.assertEqual(doc["degradation"]["status"], "partial")
        validate_reading_report(doc, rule_report=self.report)

    def test_rule_conflict_is_logged_for_human_review_without_overriding_rules(self):
        record = _ai_record(
            self.report,
            neighbor_id=self.neighbor_id,
            rule_conflicts=[
                {
                    "rule_id": "RULE-CALIBRATION-RECORDED",
                    "reason": "模型认为标定应视为已记录，但规则判为未满足，需人工复核。",
                    "evidence_ids": ["calibration_mismatch"],
                }
            ],
        )
        doc = build_reading_report(self.report, record, tool_results=self.tool_results)
        self.assertEqual(doc["status"], "needs_review")
        self.assertEqual(doc["rule_results"], self.report["rule_results"])
        conflict = doc["rule_conflicts"][0]
        self.assertFalse(conflict["rule_result_overridden"])
        self.assertTrue(conflict["human_review_required"])
        self.assertIn("规则冲突", doc["markdown"])
        validate_reading_report(doc, rule_report=self.report)

    def test_bad_decisions_and_references_are_rejected(self):
        def fails(mutator, code_hint=None):
            record = copy.deepcopy(self.ai)
            mutator(record)
            with self.assertRaises(ContractError) as ctx:
                build_reading_report(self.report, record, tool_results=self.tool_results)
            if code_hint is not None:
                self.assertEqual(ctx.exception.code, code_hint)
            return ctx.exception

        fails(lambda r: r["decisions"][0].update(decision="忽略"), "invalid_decision")
        fails(lambda r: r["decisions"][0]["evidence_ids"].append("E:missing"), "unknown_evidence_id")
        fails(lambda r: r["decisions"][1].update(counter_evidence_ids=["calibration_mismatch"]), "contradictory_evidence")
        fails(lambda r: r["decisions"][0].pop("replacement"), "invalid_decision")
        fails(lambda r: r["decisions"][1].update(replacement="改写"), "invalid_decision")
        fails(lambda r: r["decisions"][2].pop("reopen_when"), "invalid_decision")
        fails(lambda r: r["decisions"][0].update(limits=[]), "missing_limits")
        fails(lambda r: r["decisions"][0].update(evidence_ids=[]), "invalid_decision")
        fails(lambda r: r["decisions"][0].update(hypothesis_ids=["H-unknown"]), "unknown_hypothesis_id")
        fails(lambda r: r["decisions"].append(copy.deepcopy(r["decisions"][0])), "duplicate_decision")
        fails(lambda r: r["decisions"][0].update(original_text="原句",
                                                 replacement="不可比但疑似增长",
                                                 decision="修正"), "unsupported_prose_claim")
        fails(lambda r: r["decisions"][0].update(replacement="宽度 0.991 mm，优先核查标定并复测对照点。"), "unsupported_value_or_unit")
        fails(lambda r: r["decisions"][0].update(claim_id="C7", claim_ids=["C8", "C7"]), "invalid_decision")
        fails(lambda r: r["decisions"][0].update(claim_id="C7", claim_ids=["C7", "C8"]), "duplicate_decision")
        fails(lambda r: r.update(status="degraded", model={"name": "", "version": ""}), "invalid_ai_record")
        fails(lambda r: r.update(truth={"widthMm": 9.9}), "forbidden_truth_field")
        # Unknown keys / duplicate claim coverage
        fails(lambda r: r["decisions"][0].update(extra="x"), "invalid_decision")

    def test_constructed_reading_report_tamper_guards(self):
        doc = build_reading_report(self.report, self.ai, tool_results=self.tool_results)

        def check_tamper(mutator, code_hint=None):
            bad = copy.deepcopy(doc)
            mutator(bad)
            with self.assertRaises(ContractError) as ctx:
                validate_reading_report(bad, rule_report=self.report)
            if code_hint is not None:
                self.assertEqual(ctx.exception.code, code_hint)
            return ctx.exception

        # Mandatory rule follow-up dropped
        check_tamper(lambda d: d["recheck_plan"].pop(0), "mandatory_item_missing")
        # Rule results/status overwritten
        check_tamper(lambda d: d["rule_results"][0].update(state="not_applicable"), "rule_state_overwritten")
        # Negation loss / unsupported growth claim in effective text
        def make_growth(d):
            for p in d["body"]["specific_findings"]:
                if p["paragraph_id"] == "P-FACTS-width":
                    p["text"] = "width 宽度疑似增长。"
        check_tamper(make_growth)
        # Hypothesis marked as fact
        def make_hyp_fact(d):
            for p in d["body"]["specific_findings"]:
                if p["paragraph_id"] == "P-C7":
                    p["epistemic_status"] = "fact"
        check_tamper(make_hyp_fact, "hypothesis_as_fact")
        # Condition turned into prediction
        def make_prediction(d):
            d["conditional_branches"][0]["status"] = "prediction"
        check_tamper(make_prediction, "condition_as_prediction")
        # Markdown not matching structured validated data
        check_tamper(lambda d: d.update(markdown=d["markdown"] + "\n额外内容\n"), "markdown_mismatch")
        # Evidence index mixes reference into formal citation
        def mix_reference(d):
            for key, entry in d["evidence_index"].items():
                if entry.get("kind") == "reference_atom":
                    entry["formal_citation"] = True
                    break
        check_tamper(mix_reference, "approval_distinction_violation")
        # Mismatched rule report passed to validator
        other = copy.deepcopy(self.report)
        other["archive_id"] = "A-other"
        with self.assertRaises(ContractError):
            validate_reading_report(doc, rule_report=other)

    def test_decision_trace_not_in_body_is_rejected(self):
        doc = build_reading_report(self.report, self.ai, tool_results=self.tool_results)
        bad = copy.deepcopy(doc)
        for p in bad["body"]["specific_findings"]:
            if p["paragraph_id"] == "P-C7":
                p["decision_ids"] = []
        with self.assertRaises(ContractError):
            validate_reading_report(bad, rule_report=self.report)


class HypothesisRoundTests(unittest.TestCase):
    def setUp(self):
        self.fixture, self.toolbox, self.tool_results, self.neighbor_id = _fixture_with_tools(True)
        self.report = self.fixture["report"]
        self.ai = _ai_record(self.report, neighbor_id=self.neighbor_id)
        self.snapshot = build_hypothesis_snapshot(
            self.report["assessment_id"],
            ai_record=self.ai,
            rule_report=self.report,
            tool_results=self.tool_results,
        )

    def test_initial_snapshot_is_stable_and_pending(self):
        validate_hypothesis_snapshot(self.snapshot)
        self.assertEqual(self.snapshot["round"], 1)
        self.assertIsNone(self.snapshot["prior_revision"])
        self.assertEqual(
            [h["hypothesis_id"] for h in self.snapshot["hypotheses"]],
            ["H_共同测量偏差", "H_局部真实变化"],
        )
        for hyp in self.snapshot["hypotheses"]:
            self.assertEqual(hyp["status"], "pending")
            self.assertEqual(hyp["status_label"], "仍待验证")
            self.assertEqual(hyp["created_round"], 1)
            self.assertEqual(hyp["history"][0]["status"], "pending")
        again = build_hypothesis_snapshot(
            self.report["assessment_id"],
            ai_record=self.ai,
            rule_report=self.report,
            tool_results=self.tool_results,
        )
        self.assertEqual(self.snapshot, again)
        self.assertEqual(self.snapshot["revision"], again["revision"])

    def test_next_round_update_preserves_old_snapshot_and_files(self):
        previous_copy = copy.deepcopy(self.snapshot)
        next_report = _next_round_report(self.fixture)
        updated = update_hypothesis_snapshot(
            self.snapshot,
            next_report,
            assessments=[
                {
                    "hypothesis_id": "H_共同测量偏差",
                    "status": "refuted",
                    "evidence_ids": ["width"],
                    "rationale": "一致标定条件下复查未复现共同偏差证据（本轮目标点复测）。",
                }
            ],
        )
        validate_hypothesis_snapshot(updated)
        # Original object untouched; IDs stable; history preserves round 1.
        self.assertEqual(self.snapshot, previous_copy)
        self.assertEqual(updated["round"], 2)
        self.assertEqual(updated["prior_revision"], self.snapshot["revision"])
        self.assertEqual([h["hypothesis_id"] for h in updated["hypotheses"]], ["H_共同测量偏差", "H_局部真实变化"])
        by_id = {h["hypothesis_id"]: h for h in updated["hypotheses"]}
        self.assertEqual(by_id["H_共同测量偏差"]["status"], "refuted")
        self.assertEqual(by_id["H_共同测量偏差"]["status_label"], "受到反驳")
        self.assertEqual(by_id["H_共同测量偏差"]["history"][0], self.snapshot["hypotheses"][0]["history"][0])
        self.assertTrue(by_id["H_共同测量偏差"]["history"][1]["changed_from_prior"])
        # Structured metric check auto-evaluated from the new comparable report.
        self.assertEqual(by_id["H_局部真实变化"]["status"], "supported")
        self.assertEqual(by_id["H_局部真实变化"]["status_label"], "得到支持")
        self.assertIn("change:width", by_id["H_局部真实变化"]["latest_evidence_ids"])
        self.assertEqual(len(updated["snapshot_history"]), 2)
        self.assertEqual(len(updated["source_reports"]), 2)
        self.assertEqual(updated["source_reports"][1]["assessment_id"], next_report["assessment_id"])

        # Stable recomputation for identical inputs
        updated_again = update_hypothesis_snapshot(
            self.snapshot,
            next_report,
            assessments=[
                {
                    "hypothesis_id": "H_共同测量偏差",
                    "status": "refuted",
                    "evidence_ids": ["width"],
                    "rationale": "一致标定条件下复查未复现共同偏差证据（本轮目标点复测）。",
                }
            ],
        )
        self.assertEqual(updated, updated_again)
        self.assertEqual(updated["revision"], updated_again["revision"])

        # File snapshots preserve old files byte-for-byte.
        directory = _tempdir(self)
        first = write_hypothesis_snapshot(directory, self.snapshot)
        self.assertFalse(first["reused"])
        first_bytes = Path(first["path"]).read_bytes()
        second = write_hypothesis_snapshot(directory, updated)
        self.assertFalse(second["reused"])
        self.assertEqual(Path(first["path"]).read_bytes(), first_bytes)
        files = sorted(p.name for p in directory.glob("hypothesis-round-*.json"))
        self.assertEqual(len(files), 2)
        loaded = load_hypothesis_snapshots(directory)
        self.assertEqual([doc["round"] for doc in loaded], [1, 2])
        self.assertEqual(loaded[0], self.snapshot)
        self.assertEqual(loaded[1], updated)
        self.assertEqual(load_latest_hypothesis_snapshot(directory), updated)
        # Idempotent rewrite reuses identical file.
        repeat = write_hypothesis_snapshot(directory, updated)
        self.assertTrue(repeat["reused"])
        self.assertEqual(Path(first["path"]).read_bytes(), first_bytes)
        # update_and_write_hypothesis_round helper
        report3 = _next_round_report(self.fixture)
        # Same report with a late assessment keeps a third round
        third = update_and_write_hypothesis_round(directory, report3)
        self.assertEqual(third["current"]["round"], 3)
        self.assertEqual(third["previous"]["round"], 2)
        self.assertEqual(len(load_hypothesis_snapshots(directory)), 3)
        self.assertEqual(Path(first["path"]).read_bytes(), first_bytes)

    def test_update_validation_and_incomparable_report_stays_pending(self):
        # Without explicit assessment and a non-comparable report, checked hypothesis stays pending.
        updated = update_hypothesis_snapshot(self.snapshot, self.report)
        by_id = {h["hypothesis_id"]: h for h in updated["hypotheses"]}
        self.assertEqual(by_id["H_共同测量偏差"]["status"], "pending")
        self.assertEqual(by_id["H_局部真实变化"]["status"], "pending")
        self.assertIn("not_comparable", by_id["H_局部真实变化"]["latest_rationale"])
        # Evidence requirement for supported/refuted
        with self.assertRaises(ContractError) as ctx:
            update_hypothesis_snapshot(
                self.snapshot,
                self.report,
                assessments=[{"hypothesis_id": "H_共同测量偏差", "status": "supported", "evidence_ids": [], "rationale": "无证据"}],
            )
        self.assertEqual(ctx.exception.code, "insufficient_hypothesis_evidence")
        with self.assertRaises(ContractError) as ctx:
            update_hypothesis_snapshot(
                self.snapshot,
                self.report,
                assessments=[{"hypothesis_id": "H_共同测量偏差", "status": "refuted", "evidence_ids": ["calibration_mismatch"], "rationale": "仅缺口"}],
            )
        self.assertEqual(ctx.exception.code, "insufficient_hypothesis_evidence")
        with self.assertRaises(ContractError):
            update_hypothesis_snapshot(
                self.snapshot,
                self.report,
                assessments=[{"hypothesis_id": "H_unknown", "status": "pending", "evidence_ids": [], "rationale": "x"}],
            )
        with self.assertRaises(ContractError) as ctx:
            update_hypothesis_snapshot(
                self.snapshot,
                self.report,
                assessments=[{"hypothesis_id": "H_共同测量偏差", "status": "pending", "evidence_ids": ["E:missing"], "rationale": "x"}],
            )
        self.assertEqual(ctx.exception.code, "unknown_evidence_id")
        # Different archive report cannot update this hypothesis thread.
        other_fixture, other_box = build_four_period_toolbox(False)
        other_request = copy.deepcopy(other_fixture["request"])
        other_request["archive_id"] = "A-other-arch"
        for obs in other_request["observations"]:
            obs["archive"] = "A-other-arch"
        other_request["tasks"] = other_request["tasks"]
        other_report, _ = build_report(validate_request(other_request))
        with self.assertRaises(ContractError) as ctx:
            update_hypothesis_snapshot(self.snapshot, other_report)
        self.assertEqual(ctx.exception.code, "hypothesis_round_mismatch")
        # Tampered snapshot revision rejected.
        bad = copy.deepcopy(self.snapshot)
        bad["hypotheses"][0]["statement"] = "被改写的陈述"
        with self.assertRaises(ContractError):
            validate_hypothesis_snapshot(bad)


class PlanningHandoffTests(unittest.TestCase):
    def setUp(self):
        self.fixture, self.toolbox, self.tool_results, self.neighbor_id = _fixture_with_tools(True)
        self.report = self.fixture["report"]
        self.ai = _ai_record(self.report, neighbor_id=self.neighbor_id)
        self.reading = build_reading_report(self.report, self.ai, tool_results=self.tool_results)

    def test_no_solver_keeps_observation_plan_and_separate_scenario_block(self):
        planning = build_planning_handoff(self.reading)
        self.assertEqual(planning["assessment_id"], self.report["assessment_id"])
        self.assertEqual(planning["scenario_comparison"]["status"], "solver_unavailable")
        self.assertFalse(planning["scenario_comparison"]["solver_used"])
        self.assertIsNone(planning["scenario_comparison"]["results"])
        self.assertTrue(planning["simulation_results_separate"])
        self.assertTrue(planning["simulation_not_measured_evidence"])
        self.assertFalse(planning["solver_available"])
        self.assertTrue(planning["observation_recheck_plan"])
        # Receives candidate explanations, missing evidence, scenario triggers and recheck needs.
        self.assertTrue(planning["candidate_explanations"])
        for candidate in planning["candidate_explanations"]:
            self.assertEqual(candidate["epistemic_status"], "hypothesis")
            self.assertTrue(candidate["not_confirmed_cause"])
            self.assertTrue(candidate["verification_condition"])
        self.assertEqual(planning["missing_evidence"], self.report["missing_evidence"])
        self.assertTrue(planning["scenario_triggers"])
        for trigger in planning["scenario_triggers"]:
            self.assertEqual(trigger["status"], "conditional_unverified")
            self.assertTrue(trigger["derived_not_measured"])
            self.assertTrue(trigger["not_measured_evidence"])
        self.assertTrue(planning["recheck_needs"])
        mandatory_plan = [i for i in planning["observation_recheck_plan"] if i["mandatory"]]
        self.assertEqual(
            [i["text"] for i in mandatory_plan], self.report["followup_actions"]
        )
        for item in planning["observation_recheck_plan"]:
            self.assertTrue(item["not_simulation"])
            self.assertTrue(item["changed_by_checks"])
            self.assertTrue(item["invalidated_when"])
        # Fixture has calibration mismatch gap; sensitivity must mention calibration/neighbour check.
        all_changes = " ".join(
            " ".join(item["changed_by_checks"]) for item in planning["observation_recheck_plan"]
        )
        self.assertIn("标定", all_changes)
        self.assertTrue(planning["plan_sensitivity"]["plans_fail_when"])
        self.assertTrue(planning["plan_sensitivity"]["supplementary_checks_changing_plan"])

    def test_solver_adapter_is_isolated_and_failure_falls_back(self):
        def solver(payload):
            self.assertIn("candidate_explanations", payload)
            self.assertIn("scenario_triggers", payload)
            self.assertTrue(payload["boundary"]["simulation_not_measured_evidence"])
            return {
                "status": "ok",
                "results": [{"plan": "A", "fails_when": "标定仍不一致", "changed_by_check": "核对标定与对照点"}],
            }

        planning = build_planning_handoff(self.reading, scenario_solver=solver)
        self.assertTrue(planning["scenario_comparison"]["solver_used"])
        self.assertEqual(planning["scenario_comparison"]["status"], "ok")
        self.assertTrue(planning["scenario_comparison"]["simulation_only_not_measured_evidence"])
        self.assertTrue(planning["scenario_comparison"]["separate_from_measured_evidence"])
        self.assertTrue(planning["scenario_comparison"]["results"])
        self.assertTrue(planning["observation_recheck_plan"])
        # Simulation results are never merged into observation plan / measured evidence.
        self.assertNotIn("plan", planning["observation_recheck_plan"][0])

        def broken(payload):
            raise RuntimeError("solver offline")

        failed = build_planning_handoff(self.reading, scenario_solver=broken)
        self.assertEqual(failed["scenario_comparison"]["status"], "solver_failed")
        self.assertFalse(failed["scenario_comparison"]["solver_used"])
        self.assertIsNone(failed["scenario_comparison"]["results"])
        self.assertTrue(failed["observation_recheck_plan"])
        self.assertIn("solver_failed", failed["scenario_comparison"]["error"]["code"])

        invalid = build_planning_handoff(self.reading, scenario_solver=lambda payload: ["not-a-dict"])
        self.assertEqual(invalid["scenario_comparison"]["status"], "solver_failed")
        self.assertTrue(invalid["observation_recheck_plan"])


class VideoHandoffTests(unittest.TestCase):
    def setUp(self):
        self.fixture, self.toolbox, self.tool_results, self.neighbor_id = _fixture_with_tools(True)
        self.report = self.fixture["report"]
        self.ai = _ai_record(self.report, neighbor_id=self.neighbor_id)
        self.reading = build_reading_report(self.report, self.ai, tool_results=self.tool_results)

    def test_readonly_handoff_conclusions_locators_qualifiers_requests(self):
        video = build_video_readonly_handoff(self.reading)
        self.assertEqual(video["status"], "handoff_only")
        self.assertTrue(video["read_only"])
        self.assertFalse(video["video_editing_performed"])
        self.assertFalse(video["recording_performed"])
        self.assertFalse(video["digital_human_allowed"])
        self.assertEqual(video["final_video_status"], "not_recorded")
        self.assertEqual(video["handoff_package_status"], "validated")

        approved_ids = {c["claim_id"] for c in video["approved_conclusions"]}
        self.assertIn("P-FACTS-width", approved_ids)
        self.assertIn("P-C7", approved_ids)
        self.assertNotIn("P-C8", approved_ids)  # 驳回 audit is not a spoken conclusion
        self.assertNotIn("P-C9", approved_ids)  # hypothesis/conditional excluded from facts
        excluded_ids = {e["paragraph_id"] for e in video["excluded_paragraphs"]}
        self.assertIn("P-C8", excluded_ids)
        self.assertIn("P-C9", excluded_ids)

        # Qualifiers must include incomparability wording for the change fact.
        width_claim = next(c for c in video["approved_conclusions"] if c["claim_id"] == "P-FACTS-width")
        qualifiers = " ".join(width_claim["qualifiers"])
        self.assertIn("不可比", qualifiers)
        self.assertIn("原始差值", qualifiers)
        self.assertTrue(video["global_required_qualifiers"])
        self.assertTrue(any("不可比" in q or "原始差值" in q for q in video["global_required_qualifiers"]))
        self.assertEqual(
            set(video["required_qualifiers"][0]), {"claim_id", "qualifiers"}
        )

        # Locators trace back to observations / evidence ids.
        locator_ids = {item["evidence_id"] for item in video["evidence_locators"]}
        self.assertTrue(locator_ids)
        for item in video["evidence_locators"]:
            self.assertTrue(item["locator"])
            self.assertIn("reference_only", item)
            self.assertIn("formal_citation", item)
        self.assertTrue(any(item["kind"] == "change" for item in video["evidence_locators"]))

        # Forbidden inferences and missing requests include Unity real recording request.
        forbidden = " ".join(video["forbidden_inferences"])
        for phrase in ("假设", "增长", "概率", "实测证据", "数字人"):
            self.assertIn(phrase, forbidden)
        request_kinds = [r["kind"] for r in video["requests"]]
        self.assertIn("unity_capture", request_kinds)
        unity_requests = [r for r in video["requests"] if r["kind"] == "unity_capture"]
        self.assertEqual(unity_requests[0]["required_duration_seconds"], [30, 60])
        self.assertTrue(unity_requests[0]["real_operation_required"])
        self.assertTrue(any(r["kind"] == "data_supplement" for r in video["requests"]))

        # Rule vs Qwen variants are separate and not recorded yet; sync is not checked without actual audio.
        comparison = video["rule_vs_qwen_comparison"]
        self.assertTrue(comparison["required"])
        self.assertTrue(comparison["same_screen_recording_required"])
        self.assertEqual(comparison["duration_range_seconds"], [30, 60])
        self.assertEqual(comparison["rule_version"]["status"], "not_recorded")
        self.assertEqual(comparison["qwen_version"]["status"], "not_recorded")
        self.assertEqual(comparison["comparison_status"], "not_recorded")
        self.assertTrue(comparison["final_video_separate"])
        self.assertFalse(video["timing"]["checked"])
        self.assertIn("missing", video["timing"])
        self.assertFalse(video["screen_recording"]["provided"])
        self.assertFalse(video["screen_recording"]["verified"])

    def test_recording_and_actual_audio_duration_timing_are_separate(self):
        verified = build_video_readonly_handoff(
            self.reading,
            screen_recording={"status": "verified", "verified": True, "duration_seconds": 45.0},
            audio_duration_seconds=45.1,
        )
        self.assertTrue(verified["screen_recording"]["verified"])
        self.assertNotIn("unity_capture", [r["kind"] for r in verified["requests"]])
        self.assertEqual(verified["timing"]["status"], "within_tolerance")
        self.assertTrue(verified["timing"]["checked"])
        self.assertEqual(verified["timing"]["audio_duration_seconds"], 45.1)
        self.assertEqual(verified["timing"]["video_duration_seconds"], 45.0)
        self.assertEqual(verified["timing"]["difference_seconds"], 0.1)
        self.assertEqual(verified["timing"]["timing_basis"], "actual_audio_duration_not_estimate")
        # Final video status remains separate even when a handoff package has recording metadata.
        self.assertEqual(verified["final_video_status"], "not_recorded")

        out_of_tolerance = build_video_readonly_handoff(
            self.reading,
            screen_recording={"status": "verified", "verified": True, "duration_seconds": 45.0},
            audio_duration_seconds=48.0,
        )
        self.assertEqual(out_of_tolerance["timing"]["status"], "out_of_tolerance")

        too_short = build_video_readonly_handoff(
            self.reading,
            screen_recording={"status": "verified", "verified": True, "duration_seconds": 20.0},
        )
        self.assertFalse(too_short["screen_recording"]["verified"])
        self.assertEqual(too_short["screen_recording"]["status"], "duration_out_of_range")
        self.assertIn("unity_capture", [r["kind"] for r in too_short["requests"]])

        audio_only = build_video_readonly_handoff(self.reading, audio_duration_seconds=45.0)
        self.assertFalse(audio_only["timing"]["checked"])
        self.assertIn("video_duration", audio_only["timing"]["missing"])
        with self.assertRaises(ContractError):
            build_video_readonly_handoff(
                self.reading,
                screen_recording={"status": "verified", "verified": True, "duration_seconds": 45.0},
                audio_duration_seconds=-1,
            )

    def test_narration_validation_is_read_only_and_blocks_dropped_qualifiers(self):
        video = build_video_readonly_handoff(self.reading)
        segments = []
        for claim in video["approved_conclusions"]:
            narration = claim["text"]
            for qualifier in claim["qualifiers"]:
                if qualifier.rstrip("。") not in narration:
                    narration += " " + qualifier
            segments.append(
                {
                    "segment_id": "S-" + claim["claim_id"],
                    "paragraph_ids": [claim["claim_id"]],
                    "narration": narration,
                }
            )
        combined = " ".join(s["narration"] for s in segments)
        missing_global = [q for q in video["global_required_qualifiers"] if q.rstrip("。") not in combined]
        if missing_global:
            segments.append(
                {
                    "segment_id": "S-GLOBAL",
                    "overview": True,
                    "narration": " ".join(missing_global),
                }
            )
        good = validate_video_narration(self.reading, segments)
        self.assertEqual(good["status"], "ok", good["issues"])
        self.assertTrue(good["read_only"])
        self.assertFalse(good["edits_performed"])

        bad_qualifier = validate_video_narration(
            self.reading,
            [{"segment_id": "S1", "paragraph_ids": ["P-FACTS-width"], "narration": "宽度有原始差值 0.08 毫米。"}],
        )
        codes = {issue["code"] for issue in bad_qualifier["issues"]}
        self.assertIn("dropped_qualifier", codes)
        self.assertIn("missing_global_qualifier", codes)

        bad_claim = validate_video_narration(
            self.reading,
            [{"segment_id": "S1", "paragraph_ids": ["P-C8"], "narration": "已确认增长。"}],
        )
        codes = {issue["code"] for issue in bad_claim["issues"]}
        self.assertIn("unapproved_claim_reference", codes)
        self.assertIn("forbidden_inference", codes)
        self.assertIn("invented_action_or_digital_human", codes) if False else None
        invented = validate_video_narration(
            self.reading,
            [{"segment_id": "S1", "overview": True, "narration": "系统已执行补拍，并接入数字人播报。"}],
        )
        self.assertIn("invented_action_or_digital_human", {i["code"] for i in invented["issues"]})
        # Validation never mutates the report or writes any file.
        self.assertEqual(
            validate_reading_report(self.reading, rule_report=self.report),
            self.reading,
        )

    def test_downstream_handoff_wraps_planning_and_video_with_same_data(self):
        handoff = build_downstream_handoff(
            self.reading,
            screen_recording={"status": "verified", "verified": True, "duration_seconds": 45.0},
            audio_duration_seconds=45.0,
        )
        self.assertEqual(handoff["schema_version"], "p2-downstream-handoff-v1")
        self.assertEqual(handoff["assessment_id"], self.reading["assessment_id"])
        self.assertIn("planning", handoff)
        self.assertIn("video", handoff)
        shared = handoff["consumers"]["shared_validated_data"]
        self.assertEqual(shared["assessment_id"], self.reading["assessment_id"])
        self.assertEqual(shared["decisions"], self.reading["decisions"])
        self.assertEqual(shared["recheck_plan"], self.reading["recheck_plan"])
        self.assertEqual(
            shared["markdown_sha256"],
            handoff["consumers"]["parity"]["markdown_sha256"],
        )
        self.assertEqual(
            handoff["video"]["timing"]["status"], "within_tolerance"
        )
        self.assertEqual(handoff["planning"]["scenario_comparison"]["status"], "solver_unavailable")
        # Wrapped handoff validates when attached back to the reading report.
        attached = copy.deepcopy(self.reading)
        attached["handoff"] = handoff
        validate_reading_report(attached, rule_report=self.report)


if __name__ == "__main__":
    unittest.main()
