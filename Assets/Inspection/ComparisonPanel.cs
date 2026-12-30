using System;
using System.IO;
using System.Linq;
using UnityEngine;

namespace Yuetu.Inspection
{
    public sealed class ComparisonPanel : MonoBehaviour
    {
        public string experiment = "demo", archive = "A-day2", earlier = "2026-01-02", later = "2026-01-03";
        public string basePath;
        public Font labelFont;
        public Action onClose;
        public Source source;
        public bool visible = true;
        public string[] completedDays = new string[0];
        public bool useP2Review;
        public string p2Provider = "ollama";
        public string p2Model = "";
        public string LastMessage => message;
        public string LastAssessmentMessage => assessmentMessage;
        public bool AssessmentRunning => assessmentRunner.Running || assessmentRequested;
        public bool HasImage(int index) => index >= 0 && index < 2 && images[index] != null;
        readonly Texture2D[] images = new Texture2D[2];
        readonly Observation[] rows = new Observation[2];
        readonly string[] captions = new string[2];
        readonly AssessmentRunner assessmentRunner = new AssessmentRunner();
        readonly AssessmentPresenter presenter = new AssessmentPresenter();
        AssessmentSelection pendingAssessment;
        string assessmentMessage = "";
        AssessmentResult displayedAssessment;
        bool assessmentRequested, assessmentLoaded;
        string loadedExperiment, loadedArchive, loadedEarlier, loadedLater, loadedBasePath, loadedStoreBase;
        Source loadedSource;
        string message;
        Vector2 scroll;

        public static Archive Open(string experiment)
        {
            return new Archive(Path.Combine(Application.persistentDataPath, "Inspection"), experiment);
        }

        void Start() { Refresh(); }
        void OnDisable() { DiscardPresentation(); }
        void OnDestroy() { assessmentRunner.Dispose(); Clear(); }

        void DiscardPresentation()
        {
            assessmentRequested = false;
            pendingAssessment = null;
            displayedAssessment = null;
            assessmentMessage = "";
            presenter.Clear();
        }

        bool CurrentSelection()
        {
            return visible && assessmentLoaded && experiment == loadedExperiment &&
                archive == loadedArchive && earlier == loadedEarlier && later == loadedLater &&
                basePath == loadedBasePath && source == loadedSource;
        }

        void Update()
        {
            if ((displayedAssessment != null || pendingAssessment != null) && !CurrentSelection())
                DiscardPresentation();
            if (assessmentRequested && !assessmentRunner.Running)
            {
                assessmentRequested = false;
                // Process launch happens here, never in OnGUI/Repaint.
                string projectRoot = Path.GetFullPath(Path.Combine(Application.dataPath, ".."));
                bool windows = Application.platform == RuntimePlatform.WindowsEditor ||
                    Application.platform == RuntimePlatform.WindowsPlayer;
                string python = AssessmentCommand.ResolvePython(projectRoot, windows);
                displayedAssessment = null;
                if (string.IsNullOrEmpty(python))
                    assessmentMessage = "研判失败：缺少 Python 环境（请配置 .venv 或 YUETU_PYTHON）";
                else if (!assessmentRunner.Start(pendingAssessment, python, projectRoot, 600))
                {
                    AssessmentResult immediate;
                    if (assessmentRunner.TryTakeResult(out immediate)) assessmentMessage = immediate.Message;
                }
                else assessmentMessage = "研判进行中…";
            }
            AssessmentResult result;
            if (assessmentRunner.TryTakeResult(out result))
            {
                if (pendingAssessment == null || !CurrentSelection()) return;
                pendingAssessment = null;
                displayedAssessment = result;
                assessmentMessage = result.Message;
                if (!result.Success) Debug.LogWarning("Assessment: " + result.Reason);
                else if (!Application.isBatchMode)
                    presenter.Show(result, (rows[1] ?? rows[0]).category);
            }
            if (displayedAssessment != null && visible) presenter.Tick(transform);
        }

        string CurrentStoreBase()
        {
            return string.IsNullOrWhiteSpace(basePath)
                ? Path.Combine(Application.persistentDataPath, "Inspection") : basePath;
        }

        bool CanRunAssessment()
        {
            if (!assessmentLoaded || assessmentRequested || assessmentRunner.Running) return false;
            if (rows[0] == null && rows[1] == null) return false;
            // Assessment V1 only interprets inference-detected defects, not sample rows.
            if (source != Source.Inference || source != loadedSource) return false;
            if (experiment != loadedExperiment || archive != loadedArchive ||
                earlier != loadedEarlier || later != loadedLater || basePath != loadedBasePath) return false;
            if (!AssessmentCommand.IsIdentifier(experiment) || !AssessmentCommand.IsIdentifier(archive)) return false;
            try
            {
                return Path.GetFullPath(CurrentStoreBase()) == loadedStoreBase;
            }
            catch { return false; }
        }

        AssessmentSelection SnapshotAssessment()
        {
            string projectRoot = Path.GetFullPath(Path.Combine(Application.dataPath, ".."));
            string archiveStore = Path.GetFullPath(CurrentStoreBase());
            return new AssessmentSelection {
                experiment = experiment,
                archive = archive,
                earlier = earlier,
                later = later,
                archiveStore = archiveStore,
                tasksDir = AssessmentCommand.ResolveTasksDir(archiveStore),
                outputRoot = AssessmentCommand.OutputRoot(projectRoot),
                modelMode = useP2Review ? "review" : "",
                p2Provider = p2Provider,
                p2Model = p2Model
            };
        }

        void Clear()
        {
            for (int i = 0; i < 2; ++i)
            {
                if (images[i])
                {
                    if (Application.isPlaying) Destroy(images[i]);
                    else DestroyImmediate(images[i]);
                }
                images[i] = null;
                rows[i] = null;
                captions[i] = "";
            }
        }

        public void Refresh()
        {
            Clear();
            DiscardPresentation();
            assessmentLoaded = false;
            try
            {
                Archive.CheckDay(earlier);
                Archive.CheckDay(later);
                if (string.CompareOrdinal(earlier, later) >= 0 || string.IsNullOrWhiteSpace(archive))
                    throw new ArgumentException("请填写档案号，右侧日期须晚于左侧");
                string storeBase = CurrentStoreBase();
                var store = string.IsNullOrWhiteSpace(basePath) ? Open(experiment) : new Archive(storeBase, experiment);
                var history = store.All().Where(r => r.archive == archive && r.source == source).ToList();
                for (int i = 0; i < 2; ++i)
                {
                    string day = i == 0 ? earlier : later;
                    var r = rows[i] = history.FirstOrDefault(o => o.day == day);
                    captions[i] = day + "   ";
                    if (r == null)
                    {
                        // No observation alone is not proof of absence: coverage is unverified here.
                        captions[i] += completedDays.Contains(day)
                            ? "无观测（覆盖未确认，不能判定消失或修复）" : "无巡检完成记录";
                        continue;
                    }
                    captions[i] += r.category + "  " + r.camera + "  " + r.capturedSec + " s";
                    if (File.Exists(store.Photo(r.id)))
                    {
                        var texture = new Texture2D(2, 2);
                        if (texture.LoadImage(File.ReadAllBytes(store.Photo(r.id)))) images[i] = texture;
                        else Destroy(texture);
                    }
                    if (!images[i]) captions[i] += "  缺图";
                }
                var a = rows[0];
                var b = rows[1];
                message = a == null || b == null ? "缺少当日观测" :
                    string.IsNullOrWhiteSpace(a.coverage) || a.coverage != b.coverage || a.camera != b.camera ||
                    PartialCoverage(a.coverage) || PartialCoverage(b.coverage)
                    ? "镜头或覆盖范围不可比" : "变化量    " + Values(b.lengthMm - a.lengthMm,
                        b.widthMm - a.widthMm, b.areaCm2 - a.areaCm2);
                assessmentLoaded = true;
                loadedExperiment = experiment;
                loadedArchive = archive;
                loadedEarlier = earlier;
                loadedLater = later;
                loadedBasePath = basePath;
                loadedSource = source;
                loadedStoreBase = Path.GetFullPath(storeBase);
            }
            catch (Exception e) { Clear(); message = e.Message; }
        }

        static string Values(double? length, double? width, double? area)
        {
            return "长 " + Number(length) + " mm   宽 " + Number(width) + " mm   面积 " + Number(area) + " cm²";
        }

        static string Number(double? v) { return v.HasValue ? v.Value.ToString("0.###") : "—"; }

        static bool PartialCoverage(string coverage)
        {
            return !string.IsNullOrEmpty(coverage) &&
                coverage.IndexOf("partial", StringComparison.OrdinalIgnoreCase) >= 0;
        }

        void OnGUI()
        {
            if (!visible) return;
            var oldFont = GUI.skin.font;
            int oldDepth = GUI.depth;
            var oldColor = GUI.color;
            if (labelFont) GUI.skin.font = labelFont;
            // Draw above the legacy IMGUI patrol/replay controls, on an opaque surface.
            GUI.depth = -100;
            GUI.color = new Color(0.09f, 0.11f, 0.14f, 1f);
            GUI.DrawTexture(new Rect(0, 0, Screen.width, Screen.height), Texture2D.whiteTexture);
            GUI.color = oldColor;
            var label = new GUIStyle(GUI.skin.label) { wordWrap = true };
            float contentWidth = Mathf.Min(1040, Mathf.Max(1, Screen.width - 24));
            GUILayout.BeginArea(new Rect((Screen.width - contentWidth) * 0.5f, 12,
                contentWidth, Mathf.Max(1, Screen.height - 24)), GUI.skin.box);
            scroll = GUILayout.BeginScrollView(scroll);
            GUILayout.BeginHorizontal();
            GUILayout.Label("双日期对比    实验 / 档案 / 起始日 / 截止日    " + source);
            if (onClose != null && GUILayout.Button("返回巡检", GUILayout.Width(96))) onClose();
            GUILayout.EndHorizontal();
            GUILayout.BeginHorizontal();
            experiment = GUILayout.TextField(experiment);
            archive = GUILayout.TextField(archive);
            earlier = GUILayout.TextField(earlier);
            later = GUILayout.TextField(later);
            bool canRefresh = GUI.enabled;
            GUI.enabled = canRefresh && !AssessmentRunning;
            if (GUILayout.Button("查询")) Refresh();
            GUI.enabled = canRefresh;
            GUILayout.EndHorizontal();
            GUILayout.BeginHorizontal();
            useP2Review = GUILayout.Toggle(useP2Review, "P2 模型审查（失败回退规则版）", label);
            if (useP2Review && GUILayout.Button("切换模型：" + (p2Provider == "deepseek" ? "DeepSeek" : "Ollama/Qwen"), label))
            {
                p2Provider = p2Provider == "deepseek" ? "ollama" : "deepseek";
                p2Model = "";
            }
            GUILayout.EndHorizontal();
            GUILayout.BeginHorizontal();
            bool oldEnabled = GUI.enabled;
            GUI.enabled = CanRunAssessment();
            if (GUILayout.Button("生成研判", GUILayout.Width(96)) && Event.current.type != EventType.Repaint)
            {
                DiscardPresentation();
                pendingAssessment = SnapshotAssessment();
                assessmentRequested = true;
                assessmentMessage = "研判请求已提交，等待后台执行…";
            }
            GUI.enabled = oldEnabled;
            presenter.Automatic = GUILayout.Toggle(presenter.Automatic, "自动语音汇报", GUILayout.Width(122));
            GUILayout.Label(source != Source.Inference
                ? "仅检测识别（Inference）来源可生成研判"
                : assessmentRequested || assessmentRunner.Running
                    ? "后台研判进行中…"
                    : assessmentLoaded && rows[0] == null && rows[1] == null
                        ? "所选日期无巡检观测，请查询已有档案" : "结果写入 LocalData/Assessment", label);
            GUILayout.EndHorizontal();
            if (!string.IsNullOrEmpty(message)) GUILayout.Label(message, label);
            if (displayedAssessment != null && displayedAssessment.Success)
            {
                presenter.Draw(label);
                GUILayout.BeginVertical(GUI.skin.box);
                GUILayout.Label("研判结果 · " + displayedAssessment.Status +
                    (displayedAssessment.Reused ? "（复用已有报告）" : ""), label);
                if (displayedAssessment.HasP2Review)
                {
                    GUILayout.Label("P2 模型审查正式阅读报告 · " + displayedAssessment.P2Status +
                        (string.IsNullOrEmpty(displayedAssessment.P2ModelName) ? "" : " · " + displayedAssessment.P2ModelName) +
                        (displayedAssessment.P2Degraded ? "（部分回退，规则原文保留）" : ""), label);
                    foreach (var line in displayedAssessment.P2AuditLines) GUILayout.Label(line, label);
                    foreach (var line in displayedAssessment.P2FormalLines) GUILayout.Label(line, label);
                    if (displayedAssessment.P2DecisionLines.Count > 0)
                        GUILayout.Label("逐条决断：修改前后、理由与证据 ID（详情见审查记录）", label);
                    foreach (var line in displayedAssessment.P2DecisionLines) GUILayout.Label(line, label);
                    if (!string.IsNullOrEmpty(displayedAssessment.P2RuleReportPath) && GUILayout.Button("复制规则原稿路径", GUILayout.Width(160)))
                        GUIUtility.systemCopyBuffer = displayedAssessment.P2RuleReportPath;
                    if (!string.IsNullOrEmpty(displayedAssessment.P2ReviewPath) && GUILayout.Button("复制 P2 审查记录路径", GUILayout.Width(160)))
                        GUIUtility.systemCopyBuffer = displayedAssessment.P2ReviewPath;
                    if (!string.IsNullOrEmpty(displayedAssessment.P2PublicationMarkdownPath) && GUILayout.Button("复制正式阅读报告路径", GUILayout.Width(160)))
                        GUIUtility.systemCopyBuffer = displayedAssessment.P2PublicationMarkdownPath;
                    GUILayout.Label("以下为规则原稿，供回查（不是模型改写版）：", label);
                }
                if (displayedAssessment.OverallAnalysisLines.Count > 0)
                {
                    GUILayout.Label(displayedAssessment.HasP2Review ? "规则原稿 · 总体分析" : "总体分析", label);
                    foreach (var line in displayedAssessment.OverallAnalysisLines)
                        GUILayout.Label(line, label);
                }
                // Existing specific findings stay in the middle of the result section.
                if (!string.IsNullOrEmpty(displayedAssessment.Summary)) GUILayout.Label(displayedAssessment.Summary, label);
                if (!string.IsNullOrEmpty(displayedAssessment.Reason)) GUILayout.Label("原因：" + displayedAssessment.Reason, label);
                bool candidateMode = displayedAssessment.ModelStatus == "available" &&
                    !string.IsNullOrEmpty(displayedAssessment.ModelMode) &&
                    displayedAssessment.ModelMode.StartsWith("candidate", StringComparison.Ordinal);
                GUILayout.Label((displayedAssessment.HasP2Review ? "规则原稿 · 复查建议" : "复查建议") + (candidateMode
                    ? "（规则版；模型候选解释见下方独立小节）"
                    : displayedAssessment.ModelStatus == "available"
                        ? "（接口模型排序：" + displayedAssessment.ModelName + "）" : "（规则版）"), label);
                for (int i = 0; i < Mathf.Min(3, displayedAssessment.ReviewActions.Count); i++)
                    GUILayout.Label((i + 1) + "．" + displayedAssessment.ReviewActions[i], label);
                if (displayedAssessment.ModelStatus == "unavailable" || displayedAssessment.ModelStatus == "invalid_response" ||
                    displayedAssessment.ModelStatus == "invalid_config" || displayedAssessment.ModelStatus == "missing_key")
                    GUILayout.Label(candidateMode || !string.IsNullOrEmpty(displayedAssessment.ModelMode)
                        ? "模型接口未返回可用候选解释，请检查预设与密钥；已保留规则报告。"
                        : "模型接口未返回可用建议，请检查预设与密钥；已保留规则报告。", label);
                GUILayout.Label("参考资料（非正式规范依据）", label);
                if (displayedAssessment.Citations.Count == 0)
                    GUILayout.Label("暂无相关参考资料。", label);
                foreach (var citation in displayedAssessment.Citations) GUILayout.Label(citation, label);
                if (displayedAssessment.FormalClauseLines.Count > 0)
                {
                    GUILayout.Label("正式条款检索（仅经人工批准且权利确认；状态：" +
                        (string.IsNullOrEmpty(displayedAssessment.FormalClauseStatus)
                            ? "未知" : displayedAssessment.FormalClauseStatus) + "）", label);
                    foreach (var line in displayedAssessment.FormalClauseLines)
                        GUILayout.Label(line, label);
                }
                if (!string.IsNullOrEmpty(displayedAssessment.ReportPath) && GUILayout.Button("复制报告路径", GUILayout.Width(128)))
                    GUIUtility.systemCopyBuffer = displayedAssessment.ReportPath;
                if (displayedAssessment.FutureRiskLines.Count > 0)
                {
                    GUILayout.Label("未来风险（条件性分支，非概率预测）", label);
                    foreach (var line in displayedAssessment.FutureRiskLines)
                        GUILayout.Label(line, label);
                }
                if (displayedAssessment.CandidateLines.Count > 0 || displayedAssessment.ProposedCheckLines.Count > 0)
                {
                    GUILayout.Label("模型候选解释（独立旁证，非诊断、非评级，不覆盖规则研判）", label);
                    foreach (var line in displayedAssessment.CandidateLines)
                        GUILayout.Label(line, label);
                    if (displayedAssessment.ProposedCheckLines.Count > 0)
                    {
                        GUILayout.Label("模型提议的新检查（需人工判断，不自动执行）", label);
                        foreach (var line in displayedAssessment.ProposedCheckLines)
                            GUILayout.Label(line, label);
                    }
                }
                GUILayout.EndVertical();
            }
            else if (!string.IsNullOrEmpty(assessmentMessage)) GUILayout.Label(assessmentMessage, label);
            GUILayout.BeginHorizontal();
            for (int i = 0; i < 2; ++i)
            {
                GUILayout.BeginVertical(GUILayout.Width(Mathf.Max(1, (contentWidth - 42) * 0.5f)));
                GUILayout.Label(captions[i], label);
                Rect box = GUILayoutUtility.GetRect(10, Mathf.Clamp(Screen.height * 0.36f, 120, 320), GUILayout.ExpandWidth(true));
                if (images[i]) GUI.DrawTexture(box, images[i], ScaleMode.ScaleToFit);
                var r = rows[i];
                if (r != null) GUILayout.Label(Values(r.lengthMm, r.widthMm, r.areaCm2) + "\n" + r.missingReason, label);
                GUILayout.EndVertical();
            }
            GUILayout.EndHorizontal();
            GUILayout.EndScrollView();
            GUILayout.EndArea();
            GUI.depth = oldDepth;
            GUI.skin.font = oldFont;
        }
    }
}
