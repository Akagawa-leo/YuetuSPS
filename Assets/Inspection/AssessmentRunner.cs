using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;

namespace Yuetu.Inspection
{
    public sealed class AssessmentSelection
    {
        public string experiment, archive, earlier, later, archiveStore, tasksDir, outputRoot;
        public string modelMode, p2Provider, p2Model, p2Context;
    }

    public sealed class AssessmentResult
    {
        public bool Success, Reused;
        public string Status, Reason, Summary, ReportPath, ReportMarkdownPath, Message;
        public string KnowledgeStatus, ModelStatus, ModelName, ModelMode;
        public string FormalClauseStatus;
        public string P2Status, P2ModelName, P2RuleReportPath, P2ReviewPath, P2PublicationPath, P2PublicationMarkdownPath;
        public bool P2Degraded;
        public bool HasP2Review { get { return !string.IsNullOrEmpty(P2Status); } }
        public readonly List<string> P2FormalLines = new List<string>();
        public readonly List<string> P2DecisionLines = new List<string>();
        public readonly List<string> P2AuditLines = new List<string>();
        public readonly List<string> Citations = new List<string>();
        public readonly List<string> ReviewActions = new List<string>();
        public readonly List<string> OverallAnalysisLines = new List<string>();
        public readonly List<string> FutureRiskLines = new List<string>();
        public readonly List<string> CandidateLines = new List<string>();
        public readonly List<string> ProposedCheckLines = new List<string>();
        public readonly List<string> FormalClauseLines = new List<string>();

        public static AssessmentResult Failure(string reason)
        {
            if (string.IsNullOrEmpty(reason)) reason = "未知错误";
            return new AssessmentResult {
                Success = false, Reason = reason, Message = "研判失败：" + reason
            };
        }
    }

    // Runs the P1 offline CLI in archive mode. Process output is captured and parsed
    // tolerantly so optional report fields added later cannot break the panel.
    public sealed class AssessmentRunner : IDisposable
    {
        readonly object gate = new object();
        Process process;
        Thread worker;
        bool disposed, cancelRequested, running, hasResult;
        AssessmentResult pendingResult;

        public bool Running
        {
            get { lock (gate) return running; }
        }

        public bool Start(AssessmentSelection selection, string python, string projectRoot, int timeoutSeconds)
        {
            if (selection == null || string.IsNullOrEmpty(python))
                return false;
            lock (gate)
            {
                if (disposed || running) return false;
                running = true;
                cancelRequested = false;
                hasResult = false;
                pendingResult = null;
            }

            Process p = null;
            try
            {
                string outputRoot = selection.outputRoot;
                if (string.IsNullOrEmpty(outputRoot))
                    outputRoot = AssessmentCommand.OutputRoot(projectRoot);
                var info = new ProcessStartInfo(python,
                    AssessmentCommand.BuildArguments(selection, projectRoot))
                {
                    WorkingDirectory = projectRoot,
                    UseShellExecute = false,
                    CreateNoWindow = true,
                    RedirectStandardOutput = true,
                    RedirectStandardError = true,
                    StandardOutputEncoding = Encoding.UTF8,
                    StandardErrorEncoding = Encoding.UTF8
                };
                info.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8";
                p = new Process { StartInfo = info };
                var stdout = new StringBuilder();
                var stderr = new StringBuilder();
                p.OutputDataReceived += (sender, e) => {
                    if (e.Data != null) lock (gate) stdout.AppendLine(e.Data);
                };
                p.ErrorDataReceived += (sender, e) => {
                    if (e.Data != null) lock (gate) stderr.AppendLine(e.Data);
                };
                p.Start();
                lock (gate)
                {
                    if (disposed || cancelRequested)
                    {
                        try { if (!p.HasExited) p.Kill(); } catch { }
                        p.Dispose();
                        running = false;
                        hasResult = true;
                        pendingResult = AssessmentResult.Failure("研判已取消");
                        return false;
                    }
                    process = p;
                }
                try
                {
                    p.BeginOutputReadLine();
                    p.BeginErrorReadLine();
                }
                catch { }
                worker = new Thread(() => Run(p, stdout, stderr, outputRoot, timeoutSeconds));
                worker.IsBackground = true;
                worker.Start();
                return true;
            }
            catch (Exception e)
            {
                if (p != null)
                {
                    try { if (!p.HasExited) p.Kill(); } catch { }
                    try { p.Dispose(); } catch { }
                }
                lock (gate)
                {
                    process = null;
                    running = false;
                    hasResult = true;
                    pendingResult = AssessmentResult.Failure("无法启动 Python：" + e.Message);
                }
                return false;
            }
        }

        void Run(Process p, StringBuilder stdout, StringBuilder stderr, string outputRoot, int timeoutSeconds)
        {
            bool timedOut = false, cancelled = false;
            try
            {
                var clock = Stopwatch.StartNew();
                while (!p.WaitForExit(100))
                {
                    lock (gate) cancelled = disposed || cancelRequested;
                    if (cancelled)
                    {
                        try { if (!p.HasExited) p.Kill(); } catch { }
                        break;
                    }
                    if (timeoutSeconds > 0 && clock.Elapsed.TotalSeconds > timeoutSeconds)
                    {
                        timedOut = true;
                        try { if (!p.HasExited) p.Kill(); } catch { }
                        break;
                    }
                }
                try { p.WaitForExit(); } catch { }
                int exitCode = -1;
                try { if (p.HasExited) exitCode = p.ExitCode; } catch { }
                string outText, errText;
                lock (gate)
                {
                    outText = stdout.ToString();
                    errText = stderr.ToString();
                }
                AssessmentResult result;
                if (cancelled || cancelledAfterWait())
                    result = AssessmentResult.Failure("研判已取消");
                else if (timedOut)
                    result = AssessmentResult.Failure("后台研判超时（" + timeoutSeconds + " 秒）");
                else
                    result = AssessmentCommand.Parse(outText, errText, exitCode, outputRoot);
                lock (gate)
                {
                    if (!disposed && !cancelRequested)
                    {
                        pendingResult = result;
                        hasResult = true;
                    }
                    running = false;
                }
            }
            catch (Exception e)
            {
                lock (gate)
                {
                    if (!disposed && !cancelRequested)
                    {
                        pendingResult = AssessmentResult.Failure("研判后台异常：" + e.Message);
                        hasResult = true;
                    }
                    running = false;
                }
            }
            finally
            {
                try { p.Dispose(); } catch { }
                lock (gate)
                {
                    if (ReferenceEquals(process, p)) process = null;
                }
            }
        }

        bool cancelledAfterWait()
        {
            lock (gate) return disposed || cancelRequested;
        }

        public bool TryTakeResult(out AssessmentResult result)
        {
            lock (gate)
            {
                if (hasResult)
                {
                    result = pendingResult;
                    pendingResult = null;
                    hasResult = false;
                    return true;
                }
            }
            result = null;
            return false;
        }

        public void Dispose()
        {
            Process toKill;
            Thread thread;
            lock (gate)
            {
                if (disposed) return;
                disposed = true;
                cancelRequested = true;
                toKill = process;
                thread = worker;
            }
            if (toKill != null)
            {
                try { if (!toKill.HasExited) toKill.Kill(); } catch { }
            }
            if (thread != null && thread.IsAlive && thread != Thread.CurrentThread)
            {
                try { thread.Join(1000); } catch { }
            }
        }
    }

    public static class AssessmentCommand
    {
        static readonly Regex Identifier = new Regex(@"\A[A-Za-z0-9_-]{1,80}\z");

        public static bool IsIdentifier(string value)
        {
            return Identifier.IsMatch(value ?? "");
        }

        public static string OutputRoot(string projectRoot)
        {
            return Path.GetFullPath(Path.Combine(projectRoot, "LocalData", "Assessment"));
        }

        // Matches PatrolDetection.ResolvePython: YUETU_PYTHON, repo/parent .venv, then PATH.
        public static string ResolvePython(string projectRoot, bool windows)
        {
            string env = Environment.GetEnvironmentVariable("YUETU_PYTHON");
            if (!string.IsNullOrEmpty(env) && File.Exists(env)) return env;
            string[] rels = {
                ".venv/Scripts/python.exe", ".venv/bin/python",
                "../.venv/Scripts/python.exe", "../.venv/bin/python",
                "../../.venv/Scripts/python.exe", "../../.venv/bin/python"
            };
            foreach (string rel in rels)
            {
                string candidate = Path.GetFullPath(Path.Combine(
                    projectRoot, rel.Replace('/', Path.DirectorySeparatorChar)));
                if (File.Exists(candidate)) return candidate;
            }
            string pathEnv = Environment.GetEnvironmentVariable("PATH") ?? "";
            string[] names = windows
                ? new[] { "python.exe", "python3.exe" }
                : new[] { "python3", "python" };
            foreach (string dir in pathEnv.Split(Path.PathSeparator))
            {
                string trimmed = dir.Trim().Trim('"');
                if (string.IsNullOrEmpty(trimmed)) continue;
                foreach (string name in names)
                {
                    try
                    {
                        string candidate = Path.Combine(trimmed, name);
                        if (File.Exists(candidate)) return candidate;
                    }
                    catch { }
                }
            }
            return null;
        }

        // Known repo layout: <run root>/Inspection with sibling <run root>/tasks.
        // Only return the sibling when it actually exists; never invent directories.
        public static string ResolveTasksDir(string archiveStore)
        {
            if (string.IsNullOrEmpty(archiveStore)) return null;
            try
            {
                string fullStore = Path.GetFullPath(archiveStore)
                    .TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
                if (!string.Equals(Path.GetFileName(fullStore), "Inspection", StringComparison.OrdinalIgnoreCase))
                    return null;
                string runRoot = Path.GetDirectoryName(fullStore);
                if (string.IsNullOrEmpty(runRoot)) return null;
                string tasksDir = Path.Combine(runRoot, "tasks");
                return Directory.Exists(tasksDir) ? tasksDir : null;
            }
            catch { return null; }
        }

        static bool IsArgumentToken(string value)
        {
            return Regex.IsMatch(value ?? "", @"\A[A-Za-z0-9_.:-]{1,120}\z");
        }

        public static string BuildArguments(AssessmentSelection selection, string projectRoot = null)
        {
            var raw = new List<string> {
                "-B", "-u", "-m", "assessment.cli",
                "--archive-store", selection.archiveStore,
                "--experiment", selection.experiment,
                "--archive", selection.archive,
                "--baseline-day", selection.earlier,
                "--review-day", selection.later
            };
            string tasksDir = !string.IsNullOrEmpty(selection.tasksDir)
                ? selection.tasksDir : ResolveTasksDir(selection.archiveStore);
            if (!string.IsNullOrEmpty(tasksDir) && Directory.Exists(tasksDir))
            {
                raw.Add("--tasks-dir");
                raw.Add(tasksDir);
            }
            if (!string.IsNullOrEmpty(selection.modelMode) && IsArgumentToken(selection.modelMode))
            {
                raw.Add("--model-mode");
                raw.Add(selection.modelMode);
            }
            if (selection.p2Provider == "ollama" || selection.p2Provider == "deepseek")
            {
                raw.Add("--p2-provider");
                raw.Add(selection.p2Provider);
            }
            if (!string.IsNullOrEmpty(selection.p2Model) && IsArgumentToken(selection.p2Model))
            {
                raw.Add("--p2-model");
                raw.Add(selection.p2Model);
            }
            if (!string.IsNullOrEmpty(selection.p2Context))
            {
                raw.Add("--p2-context");
                raw.Add(selection.p2Context);
            }
            // Always pass the same output root that Parse validates against; when the
            // caller omitted it, resolve the project default here instead of passing "".
            string outputRoot = selection.outputRoot;
            if (string.IsNullOrEmpty(outputRoot) && !string.IsNullOrEmpty(projectRoot))
                outputRoot = OutputRoot(projectRoot);
            raw.Add("--out");
            raw.Add(outputRoot);
            var quoted = new string[raw.Count];
            for (int i = 0; i < raw.Count; ++i) quoted[i] = QuoteArgument(raw[i]);
            return string.Join(" ", quoted);
        }

        internal static string QuoteArgument(string arg)
        {
            if (string.IsNullOrEmpty(arg)) return "\"\"";
            bool needsQuote = false;
            for (int i = 0; i < arg.Length; ++i)
            {
                if (char.IsWhiteSpace(arg[i]) || arg[i] == '"') { needsQuote = true; break; }
            }
            if (!needsQuote) return arg;
            var builder = new StringBuilder("\"");
            int backslashes = 0;
            for (int i = 0; i < arg.Length; ++i)
            {
                char c = arg[i];
                if (c == '\\') backslashes++;
                else if (c == '"')
                {
                    builder.Append('\\', backslashes * 2 + 1);
                    builder.Append('"');
                    backslashes = 0;
                }
                else
                {
                    if (backslashes > 0) { builder.Append('\\', backslashes); backslashes = 0; }
                    builder.Append(c);
                }
            }
            if (backslashes > 0) builder.Append('\\', backslashes * 2);
            builder.Append('"');
            return builder.ToString();
        }

        public static AssessmentResult Parse(string stdout, string stderr, int exitCode, string outputRoot)
        {
            if (exitCode != 0)
            {
                string errorReason = ExtractError(stderr);
                if (string.IsNullOrEmpty(errorReason))
                {
                    string trimmed = (stderr ?? "").Trim();
                    errorReason = trimmed.Length > 0 ? trimmed : "Python 退出码 " + exitCode;
                }
                return AssessmentResult.Failure(errorReason);
            }

            Dictionary<string, object> doc;
            try
            {
                doc = AssessmentJson.Parse(stdout) as Dictionary<string, object>;
                if (doc == null) throw new FormatException("expected JSON object");
            }
            catch (Exception e)
            {
                return AssessmentResult.Failure("无法解析 CLI 输出：" + e.Message);
            }

            string reportDir = GetString(doc, "report_dir");
            if (string.IsNullOrEmpty(reportDir))
            {
                var files = AsObject(GetValue(doc, "files"));
                string resultFile = GetString(files, "result");
                if (!string.IsNullOrEmpty(resultFile))
                    reportDir = Path.GetDirectoryName(resultFile);
            }
            if (string.IsNullOrEmpty(reportDir))
                return AssessmentResult.Failure("CLI 输出缺少结果路径");
            string fullReportDir;
            try { fullReportDir = Path.GetFullPath(reportDir); }
            catch (Exception e) { return AssessmentResult.Failure("结果路径无效：" + e.Message); }
            string root;
            try { root = OutputRootSafe(outputRoot); }
            catch (Exception e) { return AssessmentResult.Failure("结果目录无效：" + e.Message); }
            if (!IsUnderRoot(fullReportDir, root))
                return AssessmentResult.Failure("结果路径不在 LocalData/Assessment 内：" + reportDir);

            string reportStatus = GetString(doc, "report_status");
            bool reused = false;
            object reusedRaw = GetValue(doc, "reused");
            if (reusedRaw != null && reusedRaw.GetType() == typeof(bool)) reused = (bool)reusedRaw;

            string status = reportStatus;
            string reason = null;
            string summary = null;
            string knowledgeStatus = null;
            var citations = new List<string>();
            var reviewActions = new List<string>();
            var overallAnalysis = new List<string>();
            var futureRisk = new List<string>();
            var candidateLines = new List<string>();
            var proposedChecks = new List<string>();
            var formalClauseLines = new List<string>();
            string formalClauseStatus = null;
            string p2Status = null, p2ModelName = null, p2ReviewPath = null, p2PublicationPath = null, p2PublicationMarkdownPath = null;
            bool p2Degraded = false;
            var p2FormalLines = new List<string>();
            var p2DecisionLines = new List<string>();
            var p2AuditLines = new List<string>();
            var payloadFiles = AsObject(GetValue(doc, "files"));
            string reportMarkdownPath = GetString(payloadFiles, "report_md");
            var modelReview = AsObject(GetValue(doc, "model_review"));
            string modelStatus = GetString(modelReview, "status");
            string modelMode = GetString(modelReview, "mode");
            if (modelStatus == "available")
            {
                AppendStrings(reviewActions, GetValue(modelReview, "prioritized_actions"));
                ParseCandidateReview(modelReview, candidateLines, proposedChecks);
            }
            try
            {
                string resultPath = Path.GetFullPath(Path.Combine(fullReportDir, "result.json"));
                if (IsUnderRoot(resultPath, root) && File.Exists(resultPath))
                {
                    var report = AssessmentJson.Parse(File.ReadAllText(resultPath, Encoding.UTF8))
                        as Dictionary<string, object>;
                    if (report != null)
                    {
                        string value = GetString(report, "status");
                        if (!string.IsNullOrEmpty(value)) status = value;
                        // Only blocking evidence gaps are the failure/limitation reason; reference
                        // FMEA notes are non-blocking context and must not hide the change summary.
                        reason = FirstBlockingItemText(report, "missing_evidence");
                        summary = ChangeSummary(report);
                        ParseOverallAnalysis(report, overallAnalysis);
                        ParseFutureRisk(report, futureRisk);
                        var formal = AsObject(GetValue(report, "formal_clause_context"));
                        formalClauseStatus = GetString(formal, "status");
                        ParseFormalClauses(formal, formalClauseLines);
                        if (reviewActions.Count == 0) AppendStrings(reviewActions, GetValue(report, "followup_actions"));
                        var knowledge = AsObject(GetValue(report, "knowledge_references"));
                        knowledgeStatus = GetString(knowledge, "status");
                        var entries = GetValue(knowledge, "citations") as List<object>;
                        if (entries != null)
                        {
                            foreach (var entry in entries)
                            {
                                var cite = AsObject(entry);
                                var title = GetString(cite, "title");
                                var locator = GetString(cite, "locator");
                                if (!string.IsNullOrEmpty(title) && !string.IsNullOrEmpty(locator) &&
                                    Equals(GetValue(cite, "reference_only"), true))
                                    citations.Add(title + " · " + locator);
                            }
                        }
                    }
                }
            }
            catch { }

            var p2Meta = AsObject(GetValue(doc, "p2_review"));
            p2Status = GetString(p2Meta, "status");
            try
            {
                p2ReviewPath = SafeChildFile(GetString(payloadFiles, "p2_review"), root);
                p2PublicationPath = SafeChildFile(GetString(payloadFiles, "publication"), root);
                p2PublicationMarkdownPath = SafeChildFile(GetString(payloadFiles, "publication_md"), root);
                if (!string.IsNullOrEmpty(p2PublicationPath))
                    ParseP2Publication(p2PublicationPath, p2FormalLines, p2DecisionLines, p2AuditLines,
                        ref p2Status, ref p2ModelName, ref p2Degraded);
                if (!string.IsNullOrEmpty(p2ReviewPath))
                    ParseP2ReviewAudit(p2ReviewPath, p2DecisionLines, p2AuditLines);
            }
            catch { }

            var parts = new List<string>();
            if (!string.IsNullOrEmpty(status)) parts.Add("状态 " + status);
            if (!string.IsNullOrEmpty(reason)) parts.Add("原因 " + reason);
            if (!string.IsNullOrEmpty(summary)) parts.Add("摘要 " + summary);
            string detail = string.Join("；", parts.ToArray());
            string message = "研判完成";
            if (!string.IsNullOrEmpty(detail)) message += "：" + detail;
            if (reused) message += "（复用已有报告）";
            message += "\n结果：" + fullReportDir;
            var parsed = new AssessmentResult {
                Success = true,
                Reused = reused,
                Status = status,
                Reason = reason,
                Summary = summary,
                ReportPath = fullReportDir,
                ReportMarkdownPath = reportMarkdownPath,
                Message = message,
                KnowledgeStatus = knowledgeStatus,
                ModelStatus = modelStatus,
                ModelName = GetString(modelReview, "model"),
                ModelMode = modelMode,
                FormalClauseStatus = formalClauseStatus,
                P2Status = p2Status,
                P2ModelName = p2ModelName,
                P2Degraded = p2Degraded,
                P2RuleReportPath = Path.Combine(fullReportDir, "result.json"),
                P2ReviewPath = p2ReviewPath,
                P2PublicationPath = p2PublicationPath,
                P2PublicationMarkdownPath = p2PublicationMarkdownPath
            };
            parsed.Citations.AddRange(citations);
            parsed.ReviewActions.AddRange(reviewActions);
            parsed.OverallAnalysisLines.AddRange(overallAnalysis);
            parsed.FutureRiskLines.AddRange(futureRisk);
            parsed.CandidateLines.AddRange(candidateLines);
            parsed.ProposedCheckLines.AddRange(proposedChecks);
            parsed.FormalClauseLines.AddRange(formalClauseLines);
            parsed.P2FormalLines.AddRange(p2FormalLines);
            parsed.P2DecisionLines.AddRange(p2DecisionLines);
            parsed.P2AuditLines.AddRange(p2AuditLines);
            return parsed;
        }

        static string SafeChildFile(string rawPath, string root)
        {
            if (string.IsNullOrWhiteSpace(rawPath)) return null;
            try
            {
                string full = Path.GetFullPath(rawPath);
                return IsUnderRoot(full, root) && File.Exists(full) ? full : null;
            }
            catch { return null; }
        }

        static bool GetBool(Dictionary<string, object> obj, string key)
        {
            object value = GetValue(obj, key);
            return value is bool && (bool)value;
        }

        static string JoinStrings(object value, string separator)
        {
            var list = value as List<object>;
            if (list == null) return "";
            var parts = new List<string>();
            foreach (var item in list)
            {
                string text = item as string;
                if (!string.IsNullOrWhiteSpace(text)) parts.Add(text);
            }
            return string.Join(separator, parts.ToArray());
        }

        static void ParseP2Publication(string path, List<string> formalLines, List<string> decisionLines,
            List<string> auditLines, ref string status, ref string modelName, ref bool degraded)
        {
            var pub = AssessmentJson.Parse(File.ReadAllText(path, Encoding.UTF8)) as Dictionary<string, object>;
            if (pub == null) return;
            string value = GetString(pub, "status");
            if (!string.IsNullOrEmpty(value)) status = value;
            var model = AsObject(GetValue(pub, "model"));
            modelName = GetString(model, "name");
            degraded = GetBool(pub, "degraded");
            var fallback = AsObject(GetValue(pub, "fallback"));
            var fallbackItems = GetValue(fallback, "items") as List<object>;
            if (fallbackItems != null)
            {
                foreach (var entry in fallbackItems)
                {
                    var item = AsObject(entry);
                    if (item == null) continue;
                    string cid = GetString(item, "claim_id");
                    string codes = JoinStrings(GetValue(item, "codes"), "、");
                    if (!string.IsNullOrEmpty(cid) || !string.IsNullOrEmpty(codes))
                        auditLines.Add("降级/待人工复核：" + (cid ?? "") +
                            (string.IsNullOrEmpty(codes) ? "" : " · " + codes) + "（规则原文保留）");
                }
            }
            var manual = AsObject(GetValue(pub, "manual_review"));
            var pendingItems = GetValue(manual, "pending_items") as List<object>;
            if (pendingItems != null)
            {
                foreach (var entry in pendingItems)
                {
                    var item = AsObject(entry);
                    if (item == null) continue;
                    var advisory = AsObject(GetValue(item, "ai_advisory"));
                    if (advisory == null) continue;
                    string proposed = GetString(advisory, "proposed_text");
                    if (string.IsNullOrWhiteSpace(proposed)) continue;
                    string label = GetString(advisory, "label");
                    if (string.IsNullOrWhiteSpace(label)) label = "AI建议 · 存在风险 · 仅供参考";
                    string codes = JoinStrings(GetValue(advisory, "risk_codes"), "、");
                    auditLines.Add((GetString(item, "claim_id") ?? "") + " · " + label + "：" + proposed +
                        (string.IsNullOrEmpty(codes) ? "" : "（风险：" + codes + "）") + "；正式结论保留规则原文");
                }
            }
            var sections = GetValue(pub, "sections") as List<object>;
            if (sections != null)
            {
                foreach (var entry in sections)
                {
                    var sec = AsObject(entry);
                    if (sec == null) continue;
                    string id = GetString(sec, "id");
                    if (id == "overall")
                    {
                        var items = GetValue(sec, "items") as List<object>;
                        if (items != null)
                        {
                            foreach (var rawItem in items)
                            {
                                var item = AsObject(rawItem);
                                if (item == null) continue;
                                if (GetString(item, "kind") == "summary")
                                {
                                    string text = GetString(item, "text");
                                    if (!string.IsNullOrWhiteSpace(text))
                                        formalLines.Add("总体分析：" + text);
                                }
                            }
                        }
                    }
                    else if (id == "specific")
                    {
                        var recheck = AsObject(GetValue(sec, "recheck"));
                        var ordered = GetValue(recheck, "ordered") as List<object>;
                        if (ordered != null)
                        {
                            int shown = 0;
                            foreach (var rawEntry in ordered)
                            {
                                if (shown >= 8) break;
                                var recheckEntry = AsObject(rawEntry);
                                if (recheckEntry == null) continue;
                                string text = GetString(recheckEntry, "text");
                                if (string.IsNullOrWhiteSpace(text)) continue;
                                string decision = GetString(recheckEntry, "decision");
                                formalLines.Add("复查顺序 " + (shown + 1) + "：" + text +
                                    (string.IsNullOrEmpty(decision) ? "" : "（" + decision + "）"));
                                shown++;
                            }
                        }
                    }
                }
            }
        }

        static void ParseP2ReviewAudit(string path, List<string> decisionLines, List<string> auditLines)
        {
            var review = AssessmentJson.Parse(File.ReadAllText(path, Encoding.UTF8)) as Dictionary<string, object>;
            if (review == null) return;
            string reviewStatus = GetString(review, "status");
            if (!string.IsNullOrEmpty(reviewStatus) && reviewStatus != "ai_reviewed")
                auditLines.Add("AI 审查状态：" + reviewStatus + "（仅校验通过的分项生效）");
            var decisions = GetValue(review, "decisions") as List<object>;
            if (decisions == null) return;
            foreach (var entry in decisions)
            {
                var decision = AsObject(entry);
                if (decision == null || !GetBool(decision, "visible_in_publication")) continue;
                string kind = GetString(decision, "decision");
                if (string.IsNullOrEmpty(kind) || kind == "采纳") continue;
                string cid = GetString(decision, "claim_id") ?? "";
                string original = GetString(decision, "original_text") ?? "";
                string revised = GetString(decision, "revised_text") ?? "";
                string evidence = JoinStrings(GetValue(decision, "evidence_ids"), "、");
                decisionLines.Add(cid + " · " + kind + "：原「" + original + "」→「" + revised + "」" +
                    (string.IsNullOrEmpty(evidence) ? "" : "（证据：" + evidence + "）"));
            }
        }

        static void AddPrefixedStrings(List<string> target, Dictionary<string, object> obj,
            string key, string prefix)
        {
            var list = obj == null ? null : GetValue(obj, key) as List<object>;
            if (list == null) return;
            foreach (var item in list)
            {
                var text = item as string;
                if (!string.IsNullOrWhiteSpace(text))
                    target.Add(prefix + text.Trim());
            }
        }

        // Optional sections: older reports without them stay fully readable.
        static void ParseOverallAnalysis(Dictionary<string, object> report, List<string> lines)
        {
            var obj = AsObject(GetValue(report, "overall_analysis"));
            if (obj == null) return;
            var scope = GetString(obj, "scope");
            var summary = GetString(obj, "summary");
            if (!string.IsNullOrWhiteSpace(scope)) lines.Add("范围：" + scope);
            if (!string.IsNullOrWhiteSpace(summary)) lines.Add(summary);
            AddPrefixedStrings(lines, obj, "supporting_facts", "支持事实：");
            AddPrefixedStrings(lines, obj, "unknowns", "未知/缺口：");
            AddPrefixedStrings(lines, obj, "trackable_conditions", "可跟踪条件：");
            AddPrefixedStrings(lines, obj, "recheck_conditions", "复查条件：");
            AddPrefixedStrings(lines, obj, "escalation_conditions", "升级条件：");
            AddPrefixedStrings(lines, obj, "limitations", "局限：");
        }

        static void ParseFutureRisk(Dictionary<string, object> report, List<string> lines)
        {
            var obj = AsObject(GetValue(report, "future_risk"));
            if (obj == null) return;
            var scope = GetString(obj, "scope");
            var disclaimer = GetString(obj, "disclaimer");
            var basis = GetString(obj, "basis");
            if (!string.IsNullOrWhiteSpace(scope)) lines.Add("范围：" + scope);
            if (!string.IsNullOrWhiteSpace(disclaimer)) lines.Add(disclaimer);
            if (!string.IsNullOrWhiteSpace(basis)) lines.Add("分支依据：" + basis);
            var branches = GetValue(obj, "branches") as List<object>;
            if (branches != null && branches.Count > 0)
            {
                foreach (var item in branches)
                {
                    var branch = AsObject(item);
                    if (branch == null) continue;
                    var title = GetString(branch, "title");
                    if (string.IsNullOrWhiteSpace(title)) title = GetString(branch, "branch_id");
                    if (!string.IsNullOrWhiteSpace(title)) lines.Add("【" + title + "】");
                    var condition = GetString(branch, "condition");
                    if (!string.IsNullOrWhiteSpace(condition)) lines.Add("触发条件：" + condition);
                    AddPrefixedStrings(lines, branch, "supporting_facts", "支持事实：");
                    AddPrefixedStrings(lines, branch, "unknowns", "未知：");
                    AddPrefixedStrings(lines, branch, "trackable_conditions", "跟踪条件：");
                    AddPrefixedStrings(lines, branch, "recheck_conditions", "复查条件：");
                    AddPrefixedStrings(lines, branch, "escalation_conditions", "升级条件：");
                    AddPrefixedStrings(lines, branch, "limitations", "局限：");
                }
            }
            else
            {
                AddPrefixedStrings(lines, obj, "supporting_facts", "支持事实：");
                AddPrefixedStrings(lines, obj, "unknowns", "未知：");
                AddPrefixedStrings(lines, obj, "trackable_conditions", "跟踪条件：");
                AddPrefixedStrings(lines, obj, "recheck_conditions", "复查条件：");
                AddPrefixedStrings(lines, obj, "escalation_conditions", "升级条件：");
                AddPrefixedStrings(lines, obj, "limitations", "局限：");
            }
        }

        // Optional P2 model section: candidates/proposed checks stay separate from canonical findings.
        static void ParseCandidateReview(Dictionary<string, object> modelReview,
            List<string> candidateLines, List<string> proposedChecks)
        {
            if (modelReview == null) return;
            if (Equals(GetValue(modelReview, "conflict_not_definitive"), true))
                candidateLines.Add("存在未解决冲突：以下模型候选解释仅作暂定参考，不作为确定结论。");
            var candidates = GetValue(modelReview, "candidates") as List<object>;
            if (candidates != null)
            {
                foreach (var item in candidates)
                {
                    var candidate = AsObject(item);
                    if (candidate == null) continue;
                    string candidateId = GetString(candidate, "candidate_id");
                    string mechanismId = GetString(candidate, "mechanism_id");
                    if (string.IsNullOrEmpty(candidateId) && string.IsNullOrEmpty(mechanismId)) continue;
                    candidateLines.Add("候选 " + (candidateId ?? "") + " · " + (mechanismId ?? ""));
                    var label = GetString(candidate, "mechanism_label");
                    if (!string.IsNullOrWhiteSpace(label))
                        candidateLines.Add((Equals(GetValue(candidate, "mechanism_reference_only"), true)
                            ? "机制（未验证参考词表）：" : "机制（证据不足/待定）：") + label);
                    AddSlotLines(candidateLines, candidate, "support", "支持：");
                    AddSlotLines(candidateLines, candidate, "counter_evidence", "反证：");
                    var limitation = GetString(candidate, "limitation");
                    if (!string.IsNullOrWhiteSpace(limitation)) candidateLines.Add("局限：" + limitation);
                    var verification = AsObject(GetValue(candidate, "verification"));
                    var verificationText = GetString(verification, "text");
                    if (!string.IsNullOrWhiteSpace(verificationText))
                        candidateLines.Add((GetString(verification, "kind") == "proposed_check"
                            ? "模型提议验证：" : "验证：") + verificationText);
                }
            }
            AppendStrings(proposedChecks, GetValue(modelReview, "proposed_checks"));
        }

        static void AddSlotLines(List<string> target, Dictionary<string, object> obj,
            string key, string prefix)
        {
            var list = GetValue(obj, key) as List<object>;
            if (list == null) return;
            foreach (var item in list)
            {
                var slot = AsObject(item);
                if (slot == null) continue;
                var text = GetString(slot, "text");
                if (string.IsNullOrWhiteSpace(text)) continue;
                target.Add(prefix + "[" + (GetString(slot, "slot") ?? "") + "] " + text);
            }
        }

        // Optional approved formal-clause context: older reports simply have no lines.
        static void ParseFormalClauses(Dictionary<string, object> formal, List<string> lines)
        {
            if (formal == null) return;
            var disclosure = GetString(formal, "disclosure");
            if (!string.IsNullOrWhiteSpace(disclosure)) lines.Add(disclosure);
            var clauses = GetValue(formal, "clauses") as List<object>;
            if (clauses == null) return;
            foreach (var item in clauses)
            {
                var clause = AsObject(item);
                if (clause == null) continue;
                string clauseId = GetString(clause, "clause_id");
                if (string.IsNullOrEmpty(clauseId)) continue;
                lines.Add(clauseId + " · " + (GetString(clause, "source_id") ?? "") + " " +
                    (GetString(clause, "source_version") ?? "") + " · " +
                    (GetString(clause, "locator") ?? ""));
                string body = GetString(clause, "excerpt");
                if (string.IsNullOrEmpty(body)) body = GetString(clause, "reference_note");
                if (!string.IsNullOrEmpty(body)) lines.Add("摘录/定位：" + body);
            }
        }

        static void AppendStrings(List<string> target, object values)
        {
            var list = values as List<object>;
            if (list == null) return;
            foreach (var value in list)
            {
                var text = value as string;
                if (!string.IsNullOrWhiteSpace(text)) target.Add(text);
            }
        }

        static string OutputRootSafe(string outputRoot)
        {
            if (string.IsNullOrEmpty(outputRoot))
                throw new ArgumentException("outputRoot is required");
            return Path.GetFullPath(outputRoot);
        }

        static string ExtractError(string stderr)
        {
            string trimmed = (stderr ?? "").Trim();
            if (trimmed.Length == 0) return null;
            try
            {
                var doc = AssessmentJson.Parse(trimmed) as Dictionary<string, object>;
                if (doc != null)
                {
                    string code = GetString(doc, "error");
                    string message = GetString(doc, "message");
                    if (!string.IsNullOrEmpty(code) && !string.IsNullOrEmpty(message))
                        return code + ": " + message;
                    if (!string.IsNullOrEmpty(message)) return message;
                    if (!string.IsNullOrEmpty(code)) return code;
                }
            }
            catch { }
            return trimmed;
        }

        static bool IsUnderRoot(string path, string root)
        {
            string fullPath = Path.GetFullPath(path);
            string fullRoot = Path.GetFullPath(root)
                .TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar)
                + Path.DirectorySeparatorChar;
            StringComparison comparison = Path.DirectorySeparatorChar == '\\'
                ? StringComparison.OrdinalIgnoreCase : StringComparison.Ordinal;
            return fullPath.StartsWith(fullRoot, comparison);
        }

        static object GetValue(Dictionary<string, object> obj, string key)
        {
            if (obj == null) return null;
            object value;
            return obj.TryGetValue(key, out value) ? value : null;
        }

        static Dictionary<string, object> AsObject(object value)
        {
            return value as Dictionary<string, object>;
        }

        static string GetString(Dictionary<string, object> obj, string key)
        {
            object value = GetValue(obj, key);
            return value as string;
        }

        static string FirstBlockingItemText(Dictionary<string, object> doc, string key)
        {
            var items = GetValue(doc, key) as List<object>;
            if (items == null) return null;
            foreach (object item in items)
            {
                var obj = item as Dictionary<string, object>;
                if (obj == null) continue;
                object blocking = GetValue(obj, "blocking");
                if (blocking is bool && !(bool)blocking) continue;
                string text = GetString(obj, "message");
                if (string.IsNullOrEmpty(text)) text = GetString(obj, "note");
                if (!string.IsNullOrEmpty(text)) return text;
            }
            return null;
        }

        // Prefer a guarded trend, else a guarded raw delta with units, falling back to notes.
        // Water/leakage reports prioritize area over length/width; crack reports the reverse.
        static string ChangeSummary(Dictionary<string, object> report)
        {
            var changes = new List<Dictionary<string, object>>();
            var rawChanges = GetValue(report, "changes") as List<object>;
            if (rawChanges != null)
            {
                foreach (object item in rawChanges)
                {
                    var obj = item as Dictionary<string, object>;
                    if (obj != null) changes.Add(obj);
                }
            }
            string[] order = IsWaterReport(report)
                ? new[] { "area", "width", "length" }
                : new[] { "length", "width", "area" };
            foreach (string metric in order)
            {
                foreach (var change in changes)
                {
                    if (!string.Equals(GetString(change, "metric"), metric,
                        StringComparison.OrdinalIgnoreCase)) continue;
                    string trend = GetString(change, "trend");
                    if (!string.IsNullOrEmpty(trend))
                        return MetricLabel(metric) + " " + TrendLabel(trend) + TrendDetail(change);
                    string raw = RawDeltaText(change, metric);
                    if (!string.IsNullOrEmpty(raw)) return raw;
                }
            }
            return FirstArrayString(report, "notes");
        }

        static bool IsWaterReport(Dictionary<string, object> report)
        {
            var facts = GetValue(report, "observed_facts") as List<object>;
            if (facts == null) return false;
            foreach (object item in facts)
            {
                var fact = item as Dictionary<string, object>;
                if (fact == null) continue;
                string group = GetString(fact, "category_group");
                if (string.IsNullOrEmpty(group)) group = GetString(fact, "category");
                if (IsWaterCategory(group)) return true;
            }
            return false;
        }

        static bool IsWaterCategory(string value)
        {
            if (string.IsNullOrEmpty(value)) return false;
            switch (value.Trim().ToLowerInvariant())
            {
                case "water":
                case "seepage":
                case "leak":
                case "leakage":
                    return true;
            }
            return value == "渗水" || value == "漏水";
        }

        static string MetricLabel(string metric)
        {
            if (string.Equals(metric, "length", StringComparison.OrdinalIgnoreCase)) return "长";
            if (string.Equals(metric, "width", StringComparison.OrdinalIgnoreCase)) return "宽";
            if (string.Equals(metric, "area", StringComparison.OrdinalIgnoreCase)) return "面积";
            return metric;
        }

        static string TrendLabel(string trend)
        {
            if (string.Equals(trend, "increase", StringComparison.OrdinalIgnoreCase)) return "增长";
            if (string.Equals(trend, "decrease", StringComparison.OrdinalIgnoreCase)) return "减小";
            if (string.Equals(trend, "stable", StringComparison.OrdinalIgnoreCase)) return "稳定";
            return trend;
        }

        static string UnitText(string unit)
        {
            if (string.IsNullOrEmpty(unit)) return "";
            if (string.Equals(unit, "cm2", StringComparison.OrdinalIgnoreCase)) return "cm²";
            return unit;
        }

        static string TrendDetail(Dictionary<string, object> change)
        {
            string unit = UnitText(GetString(change, "units"));
            double? before = ToDouble(GetValue(change, "baseline_value"));
            double? after = ToDouble(GetValue(change, "review_value"));
            if (!before.HasValue || !after.HasValue)
                return unit.Length > 0 ? "（仅测试夹具配置容差，" + unit + "）" : "";
            return "（" + FormatNumber(before.Value) + " → " + FormatNumber(after.Value) +
                (unit.Length > 0 ? " " + unit : "") + "，仅测试夹具配置容差）";
        }

        static string RawDeltaText(Dictionary<string, object> change, string metric)
        {
            object allowedRaw = GetValue(change, "raw_delta_allowed");
            if (!(allowedRaw is bool) || !(bool)allowedRaw) return null;
            double? delta = ToDouble(GetValue(change, "raw_delta"));
            if (!delta.HasValue) return null;
            string unit = UnitText(GetString(change, "units"));
            object comparableRaw = GetValue(change, "comparable");
            bool comparable = comparableRaw is bool && (bool)comparableRaw;
            string status = GetString(change, "status");
            bool notComparable = !comparable ||
                string.Equals(status, "raw_only_not_comparable", StringComparison.OrdinalIgnoreCase);
            string guard = notComparable
                ? "仅原始差值，不可比，不判趋势"
                : "仅原始差值，未配置容差，不判趋势";
            string signed = delta.Value > 0
                ? "+" + FormatNumber(delta.Value) : FormatNumber(delta.Value);
            return MetricLabel(metric) + " " + signed + (unit.Length > 0 ? " " + unit : "") +
                "（" + guard + "）";
        }

        static double? ToDouble(object value)
        {
            if (value is double) return (double)value;
            if (value is long) return (long)value;
            if (value is int) return (int)value;
            return null;
        }

        static string FormatNumber(double value)
        {
            return value.ToString("0.###", CultureInfo.InvariantCulture);
        }

        static string FirstArrayString(Dictionary<string, object> doc, string key)
        {
            var items = GetValue(doc, key) as List<object>;
            if (items == null) return null;
            foreach (object item in items)
            {
                string text = item as string;
                if (!string.IsNullOrEmpty(text)) return text;
            }
            return null;
        }
    }

    // Minimal tolerant JSON reader: ignores unknown/optional fields such as FMEA.
    sealed class AssessmentJson
    {
        const int MaxDepth = 64;
        readonly string text;
        int index;

        AssessmentJson(string text) { this.text = text ?? ""; }

        public static object Parse(string text)
        {
            var reader = new AssessmentJson(text);
            reader.Skip();
            if (reader.index >= reader.text.Length) throw new FormatException("empty JSON");
            object value = reader.ReadValue(0);
            reader.Skip();
            if (reader.index != reader.text.Length) throw new FormatException("trailing JSON");
            return value;
        }

        void Skip()
        {
            while (index < text.Length && char.IsWhiteSpace(text[index])) index++;
        }

        object ReadValue(int depth)
        {
            if (depth > MaxDepth) throw new FormatException("JSON nesting too deep");
            Skip();
            if (index >= text.Length) throw new FormatException("unexpected end of JSON");
            char c = text[index];
            if (c == '{') return ReadObject(depth + 1);
            if (c == '[') return ReadArray(depth + 1);
            if (c == '"') return ReadString();
            if (c == 't') { Expect("true"); return true; }
            if (c == 'f') { Expect("false"); return false; }
            if (c == 'n') { Expect("null"); return null; }
            return ReadNumber();
        }

        Dictionary<string, object> ReadObject(int depth)
        {
            var result = new Dictionary<string, object>(StringComparer.Ordinal);
            index++; // {
            Skip();
            if (index < text.Length && text[index] == '}') { index++; return result; }
            while (true)
            {
                Skip();
                if (index >= text.Length || text[index] != '"')
                    throw new FormatException("expected object key");
                string key = ReadString();
                Skip();
                if (index >= text.Length || text[index] != ':')
                    throw new FormatException("expected colon");
                index++;
                result[key] = ReadValue(depth);
                Skip();
                if (index >= text.Length) throw new FormatException("unterminated object");
                if (text[index] == ',') { index++; continue; }
                if (text[index] == '}') { index++; return result; }
                throw new FormatException("expected object separator");
            }
        }

        List<object> ReadArray(int depth)
        {
            var result = new List<object>();
            index++; // [
            Skip();
            if (index < text.Length && text[index] == ']') { index++; return result; }
            while (true)
            {
                result.Add(ReadValue(depth));
                Skip();
                if (index >= text.Length) throw new FormatException("unterminated array");
                if (text[index] == ',') { index++; continue; }
                if (text[index] == ']') { index++; return result; }
                throw new FormatException("expected array separator");
            }
        }

        string ReadString()
        {
            index++; // opening quote
            var builder = new StringBuilder();
            while (index < text.Length)
            {
                char c = text[index++];
                if (c == '"') return builder.ToString();
                if (c != '\\') { builder.Append(c); continue; }
                if (index >= text.Length) throw new FormatException("unterminated escape");
                char escape = text[index++];
                switch (escape)
                {
                    case '"': builder.Append('"'); break;
                    case '\\': builder.Append('\\'); break;
                    case '/': builder.Append('/'); break;
                    case 'b': builder.Append('\b'); break;
                    case 'f': builder.Append('\f'); break;
                    case 'n': builder.Append('\n'); break;
                    case 'r': builder.Append('\r'); break;
                    case 't': builder.Append('\t'); break;
                    case 'u':
                        if (index + 4 > text.Length) throw new FormatException("invalid unicode escape");
                        int code = int.Parse(text.Substring(index, 4),
                            NumberStyles.HexNumber, CultureInfo.InvariantCulture);
                        index += 4;
                        builder.Append((char)code);
                        break;
                    default: throw new FormatException("unknown escape");
                }
            }
            throw new FormatException("unterminated string");
        }

        object ReadNumber()
        {
            int start = index;
            while (index < text.Length)
            {
                char c = text[index];
                if ((c >= '0' && c <= '9') || c == '-' || c == '+' || c == '.' || c == 'e' || c == 'E')
                    index++;
                else break;
            }
            if (index == start) throw new FormatException("expected JSON value");
            return double.Parse(text.Substring(start, index - start),
                NumberStyles.Float, CultureInfo.InvariantCulture);
        }

        void Expect(string token)
        {
            if (index + token.Length > text.Length ||
                string.CompareOrdinal(text, index, token, 0, token.Length) != 0)
                throw new FormatException("expected " + token);
            index += token.Length;
        }
    }
}
