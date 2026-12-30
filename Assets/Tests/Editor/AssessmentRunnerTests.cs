using System;
using System.Collections.Generic;
using System.IO;
using System.Reflection;
using System.Text;
using NUnit.Framework;
using UnityEngine;
using Yuetu.Inspection;

public sealed class AssessmentRunnerTests
{
    readonly List<string> temps = new List<string>();

    [TearDown]
    public void Cleanup()
    {
        foreach (string dir in temps)
        {
            try { if (Directory.Exists(dir)) Directory.Delete(dir, true); } catch { }
        }
        temps.Clear();
    }

    string TempRoot()
    {
        string dir = Path.Combine(Path.GetTempPath(), "assessment-tests-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(dir);
        temps.Add(dir);
        return dir;
    }

    static string EscapeJson(string value)
    {
        return (value ?? "").Replace("\\", "\\\\").Replace("\"", "\\\"");
    }

    static string ReportPayload(string reportDir, string status, bool reused)
    {
        return "{\"report_dir\":\"" + EscapeJson(reportDir) +
            "\",\"report_status\":\"" + EscapeJson(status) +
            "\",\"reused\":" + (reused ? "true" : "false") + "}";
    }

    static string WriteReport(string root, string relative, string resultJson)
    {
        string dir = Path.Combine(AssessmentCommand.OutputRoot(root),
            relative.Replace('/', Path.DirectorySeparatorChar));
        Directory.CreateDirectory(dir);
        File.WriteAllText(Path.Combine(dir, "result.json"), resultJson, new UTF8Encoding(false));
        return dir;
    }

    [Test]
    public void BuildArguments_QuotesChineseSpacesAndPassesFallbackOutputRoot()
    {
        string root = TempRoot();
        string store = Path.Combine(root, "验证 记录", "JointV2", "Inspection");
        string tasks = Path.Combine(root, "验证 记录", "JointV2", "tasks");
        string output = Path.Combine(root, "研判 输出", "Assessment");
        Directory.CreateDirectory(store);
        Directory.CreateDirectory(tasks);
        var selection = new AssessmentSelection
        {
            experiment = "exp1", archive = "A-1", earlier = "2026-01-02", later = "2026-01-03",
            archiveStore = store, tasksDir = null, outputRoot = output
        };
        string args = AssessmentCommand.BuildArguments(selection);
        StringAssert.Contains("-B -u -m assessment.cli", args);
        StringAssert.Contains("--archive-store \"" + store + "\"", args);
        StringAssert.Contains("--archive A-1", args);
        StringAssert.Contains("--baseline-day 2026-01-02", args);
        StringAssert.Contains("--review-day 2026-01-03", args);
        StringAssert.Contains("--tasks-dir \"" + tasks + "\"", args);
        StringAssert.Contains("--out \"" + output + "\"", args);

        var fallback = new AssessmentSelection
        {
            experiment = "exp1", archive = "A-1", earlier = "2026-01-02", later = "2026-01-03",
            archiveStore = store, tasksDir = tasks, outputRoot = null
        };
        string fallbackArgs = AssessmentCommand.BuildArguments(fallback, root);
        StringAssert.Contains("--out ", fallbackArgs);
        StringAssert.Contains(AssessmentCommand.OutputRoot(root), fallbackArgs);
        StringAssert.Contains("--tasks-dir \"" + tasks + "\"", fallbackArgs);

        var quoted = new AssessmentSelection
        {
            experiment = "exp1", archive = "A-1", earlier = "2026-01-02", later = "2026-01-03",
            archiveStore = store, outputRoot = "C:\\研判 目录\\带\"引号"
        };
        string quotedArgs = AssessmentCommand.BuildArguments(quoted, root);
        StringAssert.Contains("带\\\"引号", quotedArgs);
    }

    [Test]
    public void ResolveTasksDir_RequiresInspectionSiblingWithExistingTasks()
    {
        string root = TempRoot();
        string store = Path.Combine(root, "run", "Inspection");
        string tasks = Path.Combine(root, "run", "tasks");
        Directory.CreateDirectory(store);
        Assert.IsNull(AssessmentCommand.ResolveTasksDir(store));
        Directory.CreateDirectory(tasks);
        Assert.AreEqual(Path.GetFullPath(tasks),
            Path.GetFullPath(AssessmentCommand.ResolveTasksDir(store)));
        Assert.AreEqual(Path.GetFullPath(tasks), Path.GetFullPath(
            AssessmentCommand.ResolveTasksDir(store + Path.DirectorySeparatorChar)));

        string other = Path.Combine(root, "run2", "Other");
        Directory.CreateDirectory(other);
        Directory.CreateDirectory(Path.Combine(root, "run2", "tasks"));
        Assert.IsNull(AssessmentCommand.ResolveTasksDir(other));
        Assert.IsNull(AssessmentCommand.ResolveTasksDir(null));
        Assert.IsNull(AssessmentCommand.ResolveTasksDir(""));
    }

    [Test]
    public void Parse_RejectsBadJsonErrorsAndEscapedPaths()
    {
        string root = TempRoot();
        string outRoot = AssessmentCommand.OutputRoot(root);
        Directory.CreateDirectory(outRoot);
        string inside = WriteReport(root, "exp/AS-1",
            "{\"status\":\"complete\",\"observed_facts\":[],\"changes\":[],\"missing_evidence\":[],\"notes\":[\"ok\"]}");

        var badJson = AssessmentCommand.Parse("{not json", "", 0, outRoot);
        Assert.IsFalse(badJson.Success);
        StringAssert.Contains("无法解析", badJson.Reason);

        var missingPath = AssessmentCommand.Parse("{}", "", 0, outRoot);
        Assert.IsFalse(missingPath.Success);
        StringAssert.Contains("缺少结果路径", missingPath.Reason);

        string outside = Path.Combine(root, "LocalData", "Assessment2", "exp", "AS-1");
        Directory.CreateDirectory(outside);
        File.WriteAllText(Path.Combine(outside, "result.json"),
            "{\"status\":\"complete\",\"observed_facts\":[],\"changes\":[],\"missing_evidence\":[],\"notes\":[]}");
        var escaped = AssessmentCommand.Parse(ReportPayload(outside, "complete", false), "", 0, outRoot);
        Assert.IsFalse(escaped.Success);
        StringAssert.Contains("结果路径不在", escaped.Reason);

        string traversal = Path.Combine(outRoot, "..", "Assessment2", "exp", "AS-1");
        var escapedTraversal = AssessmentCommand.Parse(
            ReportPayload(traversal, "complete", false), "", 0, outRoot);
        Assert.IsFalse(escapedTraversal.Success);
        StringAssert.Contains("结果路径不在", escapedTraversal.Reason);

        var badRoot = AssessmentCommand.Parse(ReportPayload(inside, "complete", false), "", 0, null);
        Assert.IsFalse(badRoot.Success);
        StringAssert.Contains("结果目录无效", badRoot.Reason);

        var structured = AssessmentCommand.Parse("",
            "{\"error\":\"contract_violation\",\"message\":\"坏输入\"}", 2, outRoot);
        Assert.IsFalse(structured.Success);
        Assert.AreEqual("contract_violation: 坏输入", structured.Reason);

        var plain = AssessmentCommand.Parse("", "Traceback: bad input", 1, outRoot);
        Assert.IsFalse(plain.Success);
        StringAssert.Contains("Traceback", plain.Reason);

        var ok = AssessmentCommand.Parse(ReportPayload(inside, "complete", true), "", 0, outRoot);
        Assert.IsTrue(ok.Success);
        Assert.IsTrue(ok.Reused);
        Assert.AreEqual(Path.GetFullPath(inside), ok.ReportPath);
        StringAssert.Contains("复用已有报告", ok.Message);
    }

    static readonly string RawPartialChanges =
        "\"changes\":[" +
        "{\"metric\":\"length\",\"units\":\"mm\",\"status\":\"raw_only_not_comparable\"," +
        "\"comparable\":false,\"raw_delta_allowed\":true,\"raw_delta\":506.8,\"trend\":null}," +
        "{\"metric\":\"width\",\"units\":\"mm\",\"status\":\"insufficient_measurements\"," +
        "\"comparable\":false,\"raw_delta_allowed\":false,\"raw_delta\":null,\"trend\":null}," +
        "{\"metric\":\"area\",\"units\":\"cm2\",\"status\":\"insufficient_measurements\"," +
        "\"comparable\":false,\"raw_delta_allowed\":false,\"raw_delta\":null,\"trend\":null}]," +
        "\"notes\":[\"本报告为 P1 离线确定性简报。\"]";

    [Test]
    public void Parse_OnlyBlockingGapsAreReasonAndSummaryIsStillShown()
    {
        string root = TempRoot();
        string outRoot = AssessmentCommand.OutputRoot(root);
        string dir = WriteReport(root, "exp/AS-blocking",
            "{\"status\":\"partial\"," +
            "\"observed_facts\":[{\"category\":\"crack\",\"category_group\":\"crack\"}]," +
            "\"missing_evidence\":[" +
            "{\"code\":\"reference_evidence_gap\",\"blocking\":false,\"message\":\"未验证参考链缺证提示\"}," +
            "{\"code\":\"measurement_error_unknown\",\"blocking\":false,\"message\":\"长度测量误差未记录\"}," +
            "{\"code\":\"calibration_unknown\",\"blocking\":true," +
            "\"message\":\"标定版本未记录（null/unknown），不判增长或稳定。\"}]," +
            RawPartialChanges + "}");
        var result = AssessmentCommand.Parse(ReportPayload(dir, "partial", false), "", 0, outRoot);
        Assert.IsTrue(result.Success);
        Assert.AreEqual("partial", result.Status);
        Assert.AreEqual("标定版本未记录（null/unknown），不判增长或稳定。", result.Reason);
        StringAssert.Contains("长", result.Summary);
        StringAssert.Contains("506.8", result.Summary);
        StringAssert.Contains("mm", result.Summary);
        StringAssert.DoesNotContain("参考链", result.Summary);
        StringAssert.Contains("原因 标定版本未记录", result.Message);
        StringAssert.Contains("摘要", result.Message);
        StringAssert.Contains("506.8", result.Message);
        StringAssert.DoesNotContain("未验证参考链缺证提示", result.Message);
    }

    [Test]
    public void Parse_NonBlockingReferenceGapsDoNotHideRawSummary()
    {
        string root = TempRoot();
        string outRoot = AssessmentCommand.OutputRoot(root);
        string dir = WriteReport(root, "exp/AS-nonblocking",
            "{\"status\":\"partial\"," +
            "\"observed_facts\":[{\"category\":\"crack\",\"category_group\":\"crack\"}]," +
            "\"missing_evidence\":[" +
            "{\"code\":\"reference_evidence_gap\",\"blocking\":false,\"message\":\"未验证参考链缺证提示\"}," +
            "{\"code\":\"measurement_error_unknown\",\"blocking\":false,\"message\":\"长度测量误差未记录\"}]," +
            RawPartialChanges + "}");
        var result = AssessmentCommand.Parse(ReportPayload(dir, "partial", false), "", 0, outRoot);
        Assert.IsTrue(result.Success);
        Assert.IsNull(result.Reason);
        StringAssert.Contains("506.8", result.Summary);
        StringAssert.Contains("mm", result.Summary);
        StringAssert.Contains("摘要", result.Message);
        StringAssert.DoesNotContain("未验证参考链缺证提示", result.Message);
    }

    [Test]
    public void Parse_CompleteTrendAndWaterAreaPriorityAndNotesFallback()
    {
        string root = TempRoot();
        string outRoot = AssessmentCommand.OutputRoot(root);
        string trendDir = WriteReport(root, "exp/AS-trend",
            "{\"status\":\"complete\"," +
            "\"observed_facts\":[{\"category\":\"crack\",\"category_group\":\"crack\"}]," +
            "\"missing_evidence\":[{\"code\":\"reference_evidence_gap\",\"blocking\":false," +
            "\"message\":\"参考提示\"}]," +
            "\"changes\":[" +
            "{\"metric\":\"length\",\"units\":\"mm\",\"status\":\"trend_fixture_configured\"," +
            "\"comparable\":true,\"raw_delta_allowed\":true,\"raw_delta\":20," +
            "\"baseline_value\":100,\"review_value\":120,\"trend\":\"increase\"}]," +
            "\"notes\":[\"通用说明。\"]}");
        var trend = AssessmentCommand.Parse(ReportPayload(trendDir, "complete", false), "", 0, outRoot);
        Assert.IsTrue(trend.Success);
        Assert.IsNull(trend.Reason);
        StringAssert.Contains("长", trend.Summary);
        StringAssert.Contains("增长", trend.Summary);
        StringAssert.Contains("100", trend.Summary);
        StringAssert.Contains("120", trend.Summary);
        StringAssert.Contains("mm", trend.Summary);
        StringAssert.Contains("摘要", trend.Message);

        string waterDir = WriteReport(root, "exp/AS-water",
            "{\"status\":\"partial\"," +
            "\"observed_facts\":[{\"category\":\"seepage\",\"category_group\":\"water\"}]," +
            "\"missing_evidence\":[]," +
            "\"changes\":[" +
            "{\"metric\":\"length\",\"units\":\"mm\",\"status\":\"raw_only_not_comparable\"," +
            "\"comparable\":false,\"raw_delta_allowed\":true,\"raw_delta\":506.8,\"trend\":null}," +
            "{\"metric\":\"area\",\"units\":\"cm2\",\"status\":\"raw_only_not_comparable\"," +
            "\"comparable\":false,\"raw_delta_allowed\":true,\"raw_delta\":12.5,\"trend\":null}]," +
            "\"notes\":[\"通用说明。\"]}");
        var water = AssessmentCommand.Parse(ReportPayload(waterDir, "partial", false), "", 0, outRoot);
        Assert.IsTrue(water.Success);
        StringAssert.Contains("面积", water.Summary);
        StringAssert.Contains("12.5", water.Summary);
        StringAssert.Contains("cm²", water.Summary);
        StringAssert.DoesNotContain("506.8", water.Summary);
        StringAssert.Contains("摘要", water.Message);

        string notesDir = WriteReport(root, "exp/AS-notes",
            "{\"status\":\"partial\",\"observed_facts\":[],\"missing_evidence\":[]," +
            "\"changes\":[],\"notes\":[\"后备说明文本\"]}");
        var notes = AssessmentCommand.Parse(ReportPayload(notesDir, "partial", false), "", 0, outRoot);
        Assert.IsTrue(notes.Success);
        Assert.AreEqual("后备说明文本", notes.Summary);
        StringAssert.Contains("摘要 后备说明文本", notes.Message);
    }

    static byte[] Png()
    {
        var tex = new Texture2D(2, 2, TextureFormat.RGB24, false);
        try { return tex.EncodeToPNG(); }
        finally { UnityEngine.Object.DestroyImmediate(tex); }
    }

    static Observation Row(string id, string day, double sec, string archive, string coverage,
        double lengthMm)
    {
        return new Observation
        {
            id = id, task = "task-" + id, day = day, frame = "F1", camera = "left",
            category = "crack", source = Source.Inference, capturedSec = sec, stoppedSec = sec,
            decision = archive == null ? Decision.New : Decision.Matched, archive = archive,
            coverage = coverage, lengthMm = lengthMm, widthMm = 1, areaCm2 = 2
        };
    }

    static bool CanAssess(ComparisonPanel panel)
    {
        var method = typeof(ComparisonPanel).GetMethod("CanRunAssessment",
            BindingFlags.NonPublic | BindingFlags.Instance);
        Assert.IsNotNull(method);
        return (bool)method.Invoke(panel, null);
    }

    static string[] Captions(ComparisonPanel panel)
    {
        var field = typeof(ComparisonPanel).GetField("captions",
            BindingFlags.NonPublic | BindingFlags.Instance);
        Assert.IsNotNull(field);
        return (string[])field.GetValue(panel);
    }

    [Test]
    public void Refresh_PartialCoverageIsIncomparableAndCoversFullChange()
    {
        string basePath = TempRoot();
        byte[] png = Png();
        var partialStore = new Archive(basePath, "demoPartial");
        var first = partialStore.Save(Row("one", "2026-01-02", 86400, null, "partial-top", 100), png);
        partialStore.Save(Row("two", "2026-01-03", 172800, first.archive, "partial-top", 120), png);

        var fullStore = new Archive(basePath, "demoFull");
        var fullFirst = fullStore.Save(Row("fone", "2026-01-02", 86400, null, "full-left", 100), png);
        fullStore.Save(Row("ftwo", "2026-01-03", 172800, fullFirst.archive, "full-left", 120), png);

        var go = new GameObject("AssessmentPanelTest");
        try
        {
            var panel = go.AddComponent<ComparisonPanel>();
            panel.basePath = basePath;
            panel.experiment = "demoPartial";
            panel.archive = first.archive;
            panel.earlier = "2026-01-02";
            panel.later = "2026-01-03";
            panel.source = Source.Inference;
            panel.completedDays = new[] { "2026-01-02", "2026-01-03" };
            panel.Refresh();
            StringAssert.Contains("镜头或覆盖范围不可比", panel.LastMessage);

            panel.experiment = "demoFull";
            panel.archive = fullFirst.archive;
            panel.Refresh();
            StringAssert.Contains("变化量", panel.LastMessage);
            StringAssert.Contains("长 20", panel.LastMessage);
        }
        finally
        {
            UnityEngine.Object.DestroyImmediate(go);
        }
    }

    [Test]
    public void Refresh_MissingObservationCaptionDoesNotClaimNotDetectedAndGatesNonInference()
    {
        string basePath = TempRoot();
        byte[] png = Png();
        var store = new Archive(basePath, "demoGap");
        var first = store.Save(Row("gone", "2026-01-02", 86400, null, "full-left", 100), png);

        var go = new GameObject("AssessmentPanelGapTest");
        try
        {
            var panel = go.AddComponent<ComparisonPanel>();
            panel.basePath = basePath;
            panel.experiment = "demoGap";
            panel.archive = first.archive;
            panel.earlier = "2026-01-02";
            panel.later = "2026-01-03";
            panel.source = Source.Inference;
            panel.completedDays = new[] { "2026-01-02", "2026-01-03" };
            panel.Refresh();
            string[] captions = Captions(panel);
            StringAssert.DoesNotContain("未检出", captions[1]);
            StringAssert.Contains("无观测", captions[1]);
            Assert.IsTrue(CanAssess(panel));

            panel.archive = "A-none";
            panel.Refresh();
            Assert.IsFalse(CanAssess(panel), "An archive with no observations cannot generate an assessment.");
            panel.archive = first.archive;
            panel.Refresh();
            Assert.IsTrue(CanAssess(panel), "A single-period observation remains assessable.");

            panel.source = Source.Sample;
            Assert.IsFalse(CanAssess(panel));
            panel.Refresh();
            Assert.IsFalse(CanAssess(panel));
        }
        finally
        {
            UnityEngine.Object.DestroyImmediate(go);
        }
    }
}
