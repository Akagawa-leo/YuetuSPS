"""Overall analysis, conditional future risk, Markdown and cache tests."""

from __future__ import annotations

import contextlib
import copy
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from assessment.cli import main as cli_main
from assessment.contracts import ContractError, validate_report, validate_request, validate_status
from assessment.report import build_report
from assessment.report_context import model_review
from assessment.report_markdown import render_report_markdown
from assessment.tests.helpers import (
    REPO_ROOT,
    base_request,
    copy_request,
    fixture_trend_request,
    load_example,
)

OVERALL_KEYS = {
    "scope",
    "summary",
    "defect_groups",
    "report_status",
    "supporting_facts",
    "unknowns",
    "trackable_conditions",
    "recheck_conditions",
    "escalation_conditions",
    "limitations",
}
BRANCH_KEYS = {
    "branch_id",
    "title",
    "defect_groups",
    "status",
    "condition",
    "supporting_facts",
    "unknowns",
    "trackable_conditions",
    "recheck_conditions",
    "escalation_conditions",
    "limitations",
}
FUTURE_KEYS = {
    "scope",
    "disclaimer",
    "basis",
    "branches",
    "supporting_facts",
    "unknowns",
    "trackable_conditions",
    "recheck_conditions",
    "escalation_conditions",
    "limitations",
}


def water_request(**overrides) -> dict:
    req = copy_request(base_request(**overrides))
    for obs in req["observations"]:
        obs.update(
            category="seepage",
            lengthMm=None,
            widthMm=None,
            areaCm2=250.0 if obs["day"] == "2026-01-02" else 290.0,
            area_error_cm2=5.0,
        )
    return req


class OutlookStructureTests(unittest.TestCase):
    def test_crack_archive_selects_crack_branch_and_never_drainage(self):
        report, _ = build_report(validate_request(load_example("snapshot_crack_gap.json")))
        overall = report["overall_analysis"]
        future = report["future_risk"]
        self.assertEqual(set(overall), OVERALL_KEYS)
        self.assertEqual(set(future), FUTURE_KEYS)
        self.assertEqual(overall["report_status"], report["status"])
        self.assertEqual(overall["defect_groups"], ["crack"])
        branch_ids = [b["branch_id"] for b in future["branches"]]
        self.assertEqual(
            branch_ids,
            ["S0_CURRENT_CONTINUATION", "S1_LOAD_CHANGE", "EVIDENCE_INSUFFICIENT"],
        )
        self.assertNotIn("S3_DRAINAGE_IMPAIRMENT", branch_ids)
        for branch in future["branches"]:
            self.assertEqual(set(branch), BRANCH_KEYS)
            self.assertEqual(branch["status"], "conditional_unverified")
            self.assertTrue(branch["condition"])
        text = json.dumps(
            {"overall_analysis": overall, "future_risk": future}, ensure_ascii=False
        )
        for term in ("排水", "渗漏", "渗水"):
            self.assertNotIn(term, text)
        self.assertIn("原始差值", overall["summary"])
        self.assertIn("不判增长", overall["summary"])
        self.assertTrue(overall["supporting_facts"])
        self.assertTrue(overall["unknowns"])
        self.assertTrue(overall["trackable_conditions"])
        self.assertTrue(overall["recheck_conditions"])
        self.assertTrue(overall["escalation_conditions"])
        self.assertIn("不是概率预测", future["disclaimer"])
        self.assertIn("未运行物理反演", json.dumps(future, ensure_ascii=False))

    def test_water_archive_selects_drainage_branch_and_never_crack_load(self):
        report, _ = build_report(validate_request(water_request()))
        self.assertEqual(report["overall_analysis"]["defect_groups"], ["water"])
        branch_ids = [b["branch_id"] for b in report["future_risk"]["branches"]]
        self.assertEqual(
            branch_ids,
            ["S0_CURRENT_CONTINUATION", "S3_DRAINAGE_IMPAIRMENT", "EVIDENCE_INSUFFICIENT"],
        )
        self.assertNotIn("S1_LOAD_CHANGE", branch_ids)
        text = json.dumps(
            {"overall_analysis": report["overall_analysis"], "future_risk": report["future_risk"]},
            ensure_ascii=False,
        )
        self.assertNotIn("裂缝", text)
        self.assertNotIn("受力", text)
        self.assertIn("渗水面积", text)
        self.assertIn("未确认排水不畅", text)

    def test_mixed_conflict_selects_both_groups_but_pauses_comparison(self):
        req = copy_request(base_request())
        req["observations"][1].update(category="seepage", areaCm2=30.0)
        report, _ = build_report(validate_request(req))
        self.assertEqual(report["status"], "needs_review")
        self.assertEqual(report["overall_analysis"]["defect_groups"], ["crack", "water"])
        branch_ids = [b["branch_id"] for b in report["future_risk"]["branches"]]
        self.assertIn("S1_LOAD_CHANGE", branch_ids)
        self.assertIn("S3_DRAINAGE_IMPAIRMENT", branch_ids)
        self.assertIn("自动比较已暂停", report["overall_analysis"]["summary"])
        s0 = next(
            b for b in report["future_risk"]["branches"] if b["branch_id"] == "S0_CURRENT_CONTINUATION"
        )
        s0_text = json.dumps(s0["supporting_facts"], ensure_ascii=False)
        self.assertIn("冲突", s0_text)
        self.assertIn("暂不作为", s0_text)
        self.assertNotIn("可作为后续同条件复测的历史对照", s0_text)

    def test_equal_observations_with_all_null_measurements_report_missing_baseline(self):
        req = copy_request(base_request())
        for obs in req["observations"]:
            obs.update(lengthMm=None, widthMm=None)
        report, _ = build_report(validate_request(req))
        self.assertEqual(report["overall_analysis"]["defect_groups"], ["crack"])
        s0 = next(
            b for b in report["future_risk"]["branches"] if b["branch_id"] == "S0_CURRENT_CONTINUATION"
        )
        s0_text = json.dumps(s0["supporting_facts"], ensure_ascii=False)
        self.assertIn("已有观测", s0_text)
        self.assertIn("可比测量基线", s0_text)
        combined = json.dumps(
            {"overall_analysis": report["overall_analysis"], "future_risk": report["future_risk"]},
            ensure_ascii=False,
        )
        self.assertNotIn("没有可用观测", combined)

    def test_no_observations_are_conservative_and_not_treated_as_no_defect(self):
        req = copy_request(base_request())
        req["observations"] = []
        report, _ = build_report(validate_request(req))
        self.assertEqual(report["overall_analysis"]["defect_groups"], [])
        branch_ids = [b["branch_id"] for b in report["future_risk"]["branches"]]
        self.assertEqual(branch_ids, ["S0_CURRENT_CONTINUATION", "EVIDENCE_INSUFFICIENT"])
        combined = json.dumps(
            {"overall_analysis": report["overall_analysis"], "future_risk": report["future_risk"]},
            ensure_ascii=False,
        )
        self.assertIn("缺少可用观测", combined)
        self.assertIn("不能判断病害是否存在", combined)
        self.assertIn("缺观测或未检出不表示无病害或已修复", combined)
        self.assertNotIn("修复完成", combined)

    def test_not_detected_and_pending_review_keep_unknown_and_recheck(self):
        report, _ = build_report(
            validate_request(load_example("snapshot_not_detected_and_review.json"))
        )
        self.assertEqual(report["status"], "needs_review")
        combined = json.dumps(
            {"overall_analysis": report["overall_analysis"], "future_risk": report["future_risk"]},
            ensure_ascii=False,
        )
        self.assertIn("人工复核", combined)
        self.assertIn("未检出不等于已修复", combined)
        self.assertTrue(report["overall_analysis"]["recheck_conditions"])
        self.assertTrue(report["future_risk"]["escalation_conditions"])

    def test_fixture_trend_is_conditional_and_stable(self):
        report, _ = build_report(validate_request(fixture_trend_request()))
        overall = report["overall_analysis"]
        self.assertIn("测试夹具", overall["summary"])
        self.assertIn("不代表工程标定", overall["summary"])
        self.assertIn("测试夹具", " ".join(overall["limitations"]))
        combined = json.dumps(
            {"overall_analysis": overall, "future_risk": report["future_risk"]},
            ensure_ascii=False,
        )
        self.assertNotIn("%", combined)
        second, _ = build_report(validate_request(fixture_trend_request()))
        self.assertEqual(report["overall_analysis"], second["overall_analysis"])
        self.assertEqual(report["future_risk"], second["future_risk"])
        self.assertEqual(report["rule_results"], second["rule_results"])
        self.assertEqual(report["changes"], second["changes"])


class SchemaAndMarkdownTests(unittest.TestCase):
    def setUp(self):
        self.report, _ = build_report(validate_request(fixture_trend_request()))

    def test_validate_report_rejects_missing_unknown_or_tampered_sections(self):
        missing = copy.deepcopy(self.report)
        del missing["overall_analysis"]
        with self.assertRaises(ContractError):
            validate_report(missing)

        missing_branch_key = copy.deepcopy(self.report)
        del missing_branch_key["future_risk"]["branches"][0]["condition"]
        with self.assertRaises(ContractError):
            validate_report(missing_branch_key)

        extra = copy.deepcopy(self.report)
        extra["future_risk"]["branches"][0]["probability"] = 0.5
        with self.assertRaises(ContractError):
            validate_report(extra)

        duplicate = copy.deepcopy(self.report)
        duplicate["future_risk"]["branches"][1]["branch_id"] = duplicate[
            "future_risk"
        ]["branches"][0]["branch_id"]
        with self.assertRaises(ContractError):
            validate_report(duplicate)

        bad_status = copy.deepcopy(self.report)
        bad_status["overall_analysis"]["report_status"] = "complete"
        bad_status["status"] = "partial"
        with self.assertRaises(ContractError):
            validate_report(bad_status)

        old_schema = copy.deepcopy(self.report)
        old_schema["schema_version"] = "1.0"
        with self.assertRaises(ContractError):
            validate_report(old_schema)

        branch_status = copy.deepcopy(self.report)
        branch_status["future_risk"]["branches"][0]["status"] = "confirmed"
        with self.assertRaises(ContractError):
            validate_report(branch_status)

        _, status = build_report(validate_request(fixture_trend_request()))
        old_status = copy.deepcopy(status)
        old_status["schema_version"] = "1.0"
        with self.assertRaises(ContractError):
            validate_status(old_status)
        old_versions = copy.deepcopy(status)
        del old_versions["versions"]["report_schema"]
        with self.assertRaises(ContractError):
            validate_status(old_versions)

    def test_markdown_renders_sections_in_order_from_structured_result(self):
        markdown = render_report_markdown(self.report)
        self.assertEqual(markdown, render_report_markdown(self.report))
        first = markdown.index("## 1. 总体分析")
        second = markdown.index("## 2. 已有具体研判信息")
        third = markdown.index("## 3. 未来风险（条件性分支）")
        self.assertLess(first, second)
        self.assertLess(second, third)
        self.assertIn(self.report["overall_analysis"]["summary"], markdown)
        self.assertIn("现状延续（S0）", markdown)
        self.assertIn("受力条件变化（S1，待验证路径）", markdown)
        self.assertIn("证据不足或观测缺口（保守分支）", markdown)
        self.assertIn("条件性", markdown)
        self.assertIn(self.report["changes"][0]["note"], markdown)

    def test_no_model_fallback_keeps_report_and_markdown_unchanged(self):
        before = json.dumps(self.report, sort_keys=True, ensure_ascii=False)
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "missing-preset.json"
            with patch("assessment.report_context._PRESET_PATH", missing):
                self.assertEqual(model_review(self.report, {}), {"status": "disabled"})
        self.assertEqual(json.dumps(self.report, sort_keys=True, ensure_ascii=False), before)
        self.assertIn("overall_analysis", self.report)
        self.assertIn("future_risk", self.report)
        self.assertIn("## 1. 总体分析", render_report_markdown(self.report))


class CliReportMarkdownTests(unittest.TestCase):
    def write_snapshot(self, root: Path) -> Path:
        snapshot = load_example("snapshot_fixture_trend.json")
        path = root / "snapshot.json"
        path.write_text(json.dumps(snapshot, ensure_ascii=False), encoding="utf-8")
        return path

    def run_cli(self, snapshot: Path, out: Path):
        env = dict(os.environ)
        env["PYTHONPATH"] = str(REPO_ROOT) + os.pathsep + env.get("PYTHONPATH", "")
        env.setdefault("PYTHONIOENCODING", "utf-8")
        completed = subprocess.run(
            [sys.executable, "-m", "assessment.cli", "--input", str(snapshot), "--out", str(out)],
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=120,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        return json.loads(completed.stdout)

    def test_cli_writes_explicit_report_md_and_reuses_or_repairs_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            snapshot = self.write_snapshot(root)
            out = root / "out"
            payload = self.run_cli(snapshot, out)
            report_md = Path(payload["files"]["report_md"])
            report_dir = Path(payload["report_dir"])
            result_path = Path(payload["files"]["result"])
            self.assertEqual(report_md, report_dir / "report.md")
            self.assertTrue(report_md.is_file())
            result = json.loads(result_path.read_text(encoding="utf-8"))
            self.assertEqual(
                report_md.read_text(encoding="utf-8"), render_report_markdown(result)
            )
            markdown = report_md.read_text(encoding="utf-8")
            self.assertIn("## 1. 总体分析", markdown)
            self.assertIn("## 2. 已有具体研判信息", markdown)
            self.assertIn("## 3. 未来风险（条件性分支）", markdown)

            md_before = report_md.read_bytes()
            result_before = result_path.read_bytes()
            second = self.run_cli(snapshot, out)
            self.assertTrue(second["reused"])
            self.assertEqual(second["files"]["report_md"], str(report_md))
            self.assertEqual(report_md.read_bytes(), md_before)
            self.assertEqual(result_path.read_bytes(), result_before)

            report_md.write_text("CORRUPTED-MARKDOWN", encoding="utf-8")
            third = self.run_cli(snapshot, out)
            self.assertFalse(third["reused"])
            self.assertNotEqual(report_md.read_text(encoding="utf-8"), "CORRUPTED-MARKDOWN")
            restored = json.loads(result_path.read_text(encoding="utf-8"))
            self.assertEqual(
                report_md.read_text(encoding="utf-8"), render_report_markdown(restored)
            )

            # A legacy/invalid result without the new sections is not reused.
            legacy = json.loads(result_path.read_text(encoding="utf-8"))
            del legacy["future_risk"]
            result_path.write_text(
                json.dumps(legacy, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            fourth = self.run_cli(snapshot, out)
            self.assertFalse(fourth["reused"])
            repaired = json.loads(result_path.read_text(encoding="utf-8"))
            self.assertIn("future_risk", repaired)
            self.assertIn("overall_analysis", repaired)

    def test_cli_no_model_preset_still_writes_full_report_and_markdown(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            snapshot = self.write_snapshot(root)
            out = root / "out"
            missing = root / "missing-model-preset.json"
            stdout = io.StringIO()
            with patch("assessment.report_context._PRESET_PATH", missing):
                with contextlib.redirect_stdout(stdout):
                    code = cli_main(["--input", str(snapshot), "--out", str(out)])
            self.assertEqual(code, 0)
            payload = json.loads(stdout.getvalue())
            self.assertEqual(payload["model_review"], {"status": "disabled"})
            result = json.loads(Path(payload["files"]["result"]).read_text(encoding="utf-8"))
            self.assertIn("overall_analysis", result)
            self.assertIn("future_risk", result)
            self.assertEqual(
                Path(payload["files"]["report_md"]).read_text(encoding="utf-8"),
                render_report_markdown(result),
            )
            self.assertFalse((Path(payload["report_dir"]) / "model_review.json").exists())


if __name__ == "__main__":
    unittest.main()
