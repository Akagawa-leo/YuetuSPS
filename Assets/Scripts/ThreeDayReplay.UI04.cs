using System;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;

public partial class ThreeDayReplay
{
    public enum ConsoleView { Main, Experiment, Schedule, Advanced }

    public sealed class ExperimentSpec
    {
        public string experimentId;
        public string name;
        public string scheme = "fixed"; // "fixed" | "random"
        public int totalDays = 30;
        public int randomSeed = 82631;
        public int randomCount = 12;
        public bool fixedCrackCoupled;
        public bool crackLabEnabled = true;
        public string manualConfigFile;
        public int startDay = 1;
        public PatrolSchedule.Snapshot savedSchedule;
    }

    public sealed class ShortenImpact
    {
        public int oldDays;
        public int newDays;
        public List<string> outOfRangeDefects = new List<string>();
        public List<string> outOfRangeManualDrafts = new List<string>();
        public List<string> outOfRangeManualLocked = new List<string>();
        public List<PatrolSchedule.DayEntry> outOfRangeDays = new List<PatrolSchedule.DayEntry>();
        public bool HasImpact =>
            outOfRangeDefects.Count > 0 ||
            outOfRangeManualDrafts.Count > 0 ||
            outOfRangeManualLocked.Count > 0 ||
            outOfRangeDays.Count > 0;
    }

    public ConsoleView ActiveConsoleView { get; private set; } = ConsoleView.Main;
    public bool HasPendingUnsavedSwitch => pendingSwitchSpec != null;
    public bool HasPendingShorten => pendingShorten != null;
    public ShortenImpact PendingShortenImpact => pendingShorten;

    string dayJumpInput = "1";
    int lastSyncedReplayDay = 1;
    int lastSyncedRangeStart = -1, lastSyncedRangeEnd = -1;
    GUIStyle calBtnNormal, calBtnSelected;
    string dayJumpError = "";
    string ui04Notice = "";
    string newExpNameInput = "";
    string customDaysInput = "30";
    string randomSeedInput = "82631";
    string randomCountInput = "12";
    int newSchemeIndex; // 0 = fixed, 1 = random
    string rangeStartInput = "2";
    string rangeEndInput = "30";
    int calendarSelectedDay = 2;

    ExperimentSpec pendingSwitchSpec;
    string pendingSwitchReason = "";
    ShortenImpact pendingShorten;
    string pendingDeleteExpId = "";
    string pendingDeleteExpName = "";
    string pendingDeleteManualPath = "";
    string pendingDeleteManualLabel = "";
    List<ExperimentSummary> cachedHistory;
    List<SavedManualConfigSummary> cachedManualConfigs;
    bool advancedEnteredFromRandom;
    double savedSecondsBeforeAdvanced;

    public bool HasUnsavedChanges =>
        (placement && placement.Count > 0 && !placement.Locked) ||
        (Schedule != null && Schedule.HasActiveOrPausedPlan) ||
        (Rig && Rig.Detector && Rig.Detector.Saving);

    void InitUi04Defaults()
    {
        dayJumpInput = "1";
        customDaysInput = TotalDays.ToString();
        newExpNameInput = ExperimentName;
        randomSeedInput = (RandomMonth.Active ? RandomMonth.Seed : 82631).ToString();
        randomCountInput = (RandomMonth.Active ? RandomMonth.Count : 12).ToString();
        newSchemeIndex = Month != null ? 1 : 0;
        SyncRangeInputsFromSchedule();
        if (!Application.isBatchMode && Rig && Rig.Detector)
        {
            Rig.Detector.PrepareSession();
            if (Bridge) Schedule.SyncCompletedTasks(Bridge.CompletedTasks);
        }
    }

    void SyncRangeInputsFromSchedule()
    {
        if (Schedule == null) return;
        rangeStartInput = Schedule.RangeStart.ToString();
        rangeEndInput = Schedule.RangeEnd.ToString();
        calendarSelectedDay = TotalDays >= 2 ? Mathf.Clamp(calendarSelectedDay, 2, TotalDays) : 1;
    }

    public void OpenConsoleView(ConsoleView view)
    {
        ActiveConsoleView = view;
        scroll = Vector2.zero;
        ui04Notice = "";
        if (view == ConsoleView.Experiment)
        {
            customDaysInput = TotalDays.ToString();
            newExpNameInput = ExperimentName;
            newSchemeIndex = Month != null ? 1 : 0;
            if (Month != null)
            {
                randomSeedInput = Month.seed.ToString();
                randomCountInput = Month.defectCount.ToString();
            }
            RefreshHistoryCatalog();
        }
        else if (view == ConsoleView.Schedule)
        {
            if (Bridge) Schedule.SyncCompletedTasks(Bridge.CompletedTasks);
            SyncRangeInputsFromSchedule();
        }
    }

    public void CloseConsoleSubView()
    {
        if (!string.IsNullOrEmpty(pendingDeleteExpId) || !string.IsNullOrEmpty(pendingDeleteManualPath))
        {
            CancelPendingDelete();
            return;
        }
        if (pendingShorten != null) { CancelShorten(); return; }
        if (pendingSwitchSpec != null) { CancelPendingSwitch(); return; }
        if (ActiveConsoleView == ConsoleView.Advanced && Bridge && Bridge.FullTunnelActive)
        {
            CloseAdvancedFullTunnel();
            return;
        }
        ActiveConsoleView = ConsoleView.Main;
        scroll = Vector2.zero;
    }

    public void CancelPendingDelete()
    {
        pendingDeleteExpId = "";
        pendingDeleteExpName = "";
        pendingDeleteManualPath = "";
        pendingDeleteManualLabel = "";
    }

    public bool DeleteSavedExperiment(string experimentId, out string error)
    {
        bool ok = ExperimentCatalog.Delete(ExperimentsDir, experimentId, ExperimentId, out error);
        if (ok)
        {
            CancelPendingDelete();
            RefreshHistoryCatalog();
            ui04Notice = "已删除保存的实验配置（历史巡检照片与观测文件保留在本地）。";
        }
        else ui04Notice = error;
        return ok;
    }

    public bool DeleteSavedManualConfig(string filePath, out string error)
    {
        string manualDir = placement ? placement.DirectoryPath : "";
        string activePath = placement && placement.Locked ? placement.SavedConfigPath : "";
        bool ok = ExperimentCatalog.DeleteManualConfig(manualDir, filePath, activePath, out error);
        if (ok)
        {
            CancelPendingDelete();
            RefreshHistoryCatalog();
            ui04Notice = "已删除选中的手动病害保存配置。";
        }
        else ui04Notice = error;
        return ok;
    }

    public void RefreshHistoryCatalog()
    {
        string patrolRoot = Rig && Rig.Detector ? Rig.Detector.Root : "";
        string manualDir = placement ? placement.DirectoryPath : "";
        cachedHistory = ExperimentCatalog.ListAll(ExperimentsDir, patrolRoot, manualDir);
        cachedManualConfigs = ExperimentCatalog.ListManualConfigs(manualDir);
    }

    public void OnManualConfigConfirmed(string experimentKey, string filePath)
    {
        if (string.IsNullOrEmpty(experimentKey)) return;
        ExperimentId = experimentKey;
        if (Rig && Rig.Detector)
        {
            Rig.Detector.PrepareSession();
            if (Bridge) Schedule.SyncCompletedTasks(Bridge.CompletedTasks);
        }
        SaveCurrentExperiment();
    }

    public void SaveCurrentExperiment()
    {
        if (Application.isBatchMode && Array.IndexOf(Environment.GetCommandLineArgs(), "-ui04Review") < 0) return;
        if (string.IsNullOrEmpty(ExperimentId)) return;
        string patrolRoot = Rig && Rig.Detector ? Rig.Detector.Root : "";
        var existing = ExperimentCatalog.Load(ExperimentsDir, ExperimentId);
        var record = new ExperimentRecord
        {
            experimentId = ExperimentId,
            name = string.IsNullOrEmpty(ExperimentName) ? ExperimentId : ExperimentName,
            scheme = Month != null ? "random" : "fixed",
            totalDays = TotalDays,
            randomSeed = Month != null ? Month.seed : (int.TryParse(randomSeedInput, out int s) ? Math.Max(1, s) : 82631),
            randomCount = Month != null ? Month.defectCount : (int.TryParse(randomCountInput, out int c) ? Math.Clamp(c, 4, 20) : 12),
            fixedCrackCoupled = FixedCrackCoupled,
            crackLabEnabled = Bridge && Bridge.CrackLabEnabled,
            manualConfigFile = placement && placement.Locked ? (placement.SavedConfigPath ?? "") : "",
            patrolRoot = patrolRoot,
            createdAt = existing?.createdAt ?? "",
            lastDay = day,
            schedule = Schedule.ToSnapshot()
        };
        try { ExperimentCatalog.Save(ExperimentsDir, record); }
        catch (Exception ex) { Debug.LogWarning("SaveCurrentExperiment failed: " + ex.Message); }
    }

    public bool ApplyFixedExperiment(int days, string name = null, bool forceDiscardUnsaved = false)
    {
        if (days < 1 || days > 30)
        {
            ui04Notice = days > 30
                ? "首版支持自定义 1–30 天，超过 30 天将在 UI07.3 验收后开放。"
                : "总天数需在 1–30 天之间。";
            return false;
        }
        var spec = new ExperimentSpec
        {
            name = string.IsNullOrWhiteSpace(name) ? (days == 3 ? "3 天快速演示（固定方案）" : $"固定方案 · {days} 天") : name.Trim(),
            scheme = "fixed",
            totalDays = days,
            fixedCrackCoupled = false,
            crackLabEnabled = true,
            startDay = 1
        };
        return RequestSwitchExperiment(spec, forceDiscardUnsaved);
    }

    public bool ApplyRandomExperiment(int days, int seed, int count, string name = null, bool forceDiscardUnsaved = false)
    {
        if (days < 1 || days > 30)
        {
            ui04Notice = days > 30
                ? "首版支持自定义 1–30 天，超过 30 天将在 UI07.3 验收后开放。"
                : "总天数需在 1–30 天之间。";
            return false;
        }
        seed = Math.Max(1, seed);
        count = Math.Clamp(count, 4, 20);
        var spec = new ExperimentSpec
        {
            name = string.IsNullOrWhiteSpace(name) ? $"随机方案 #{seed} · {count}处 · {days}天" : name.Trim(),
            scheme = "random",
            totalDays = days,
            randomSeed = seed,
            randomCount = count,
            fixedCrackCoupled = false,
            crackLabEnabled = false,
            startDay = 1
        };
        return RequestSwitchExperiment(spec, forceDiscardUnsaved);
    }

    public bool ReopenExperiment(ExperimentRecord record, bool forceDiscardUnsaved = false)
    {
        if (record == null || string.IsNullOrEmpty(record.experimentId)) return false;
        var spec = new ExperimentSpec
        {
            experimentId = record.experimentId,
            name = string.IsNullOrEmpty(record.name) ? record.experimentId : record.name,
            scheme = record.scheme == "random" ? "random" : "fixed",
            totalDays = Math.Clamp(record.totalDays > 0 ? record.totalDays : 30, 1, 30),
            randomSeed = Math.Max(1, record.randomSeed > 0 ? record.randomSeed : 82631),
            randomCount = Math.Clamp(record.randomCount > 0 ? record.randomCount : 12, 4, 20),
            fixedCrackCoupled = record.fixedCrackCoupled,
            crackLabEnabled = record.scheme != "random" && record.crackLabEnabled,
            manualConfigFile = record.manualConfigFile,
            startDay = Math.Clamp(record.lastDay > 0 ? record.lastDay : 1, 1, Math.Clamp(record.totalDays > 0 ? record.totalDays : 30, 1, 30)),
            savedSchedule = record.schedule
        };
        return RequestSwitchExperiment(spec, forceDiscardUnsaved);
    }

    public bool RequestSwitchExperiment(ExperimentSpec spec, bool forceDiscardUnsaved = false)
    {
        if (spec == null) return false;
        if (Rig && Rig.Detector && Rig.Detector.Saving)
        {
            ui04Notice = "当前正在保存停车证据，请等待写入完成后再切换方案。";
            return false;
        }
        if (!forceDiscardUnsaved && HasUnsavedChanges)
        {
            var reasons = new List<string>();
            if (placement && placement.Count > 0 && !placement.Locked)
                reasons.Add($"有 {placement.Count} 处尚未锁定的手动病害草稿");
            if (Schedule != null && Schedule.HasActiveOrPausedPlan)
                reasons.Add($"连续巡检计划正处于「{PatrolSchedule.PlanStateLabel(Schedule.State, Schedule.ActiveSingleRerun)}」");
            pendingSwitchSpec = spec;
            pendingSwitchReason = string.Join("；", reasons);
            return false;
        }
        ExecuteSwitchExperiment(spec);
        return true;
    }

    public void ConfirmPendingSwitchDiscard()
    {
        var spec = pendingSwitchSpec;
        pendingSwitchSpec = null;
        pendingSwitchReason = "";
        if (spec != null) ExecuteSwitchExperiment(spec);
    }

    public void CancelPendingSwitch()
    {
        pendingSwitchSpec = null;
        pendingSwitchReason = "";
    }

    void ExecuteSwitchExperiment(ExperimentSpec spec)
    {
        Pause();
        pendingSwitchSpec = null;
        pendingSwitchReason = "";
        pendingShorten = null;

        if (Bridge && Bridge.FullTunnelActive) Bridge.ToggleFullTunnel();
        if (Rig && Rig.Active) Rig.Leave();
        if (placement && placement.Open) placement.ClosePlan();

        // Preserve any interrupted state of the outgoing experiment before switching away.
        if (Schedule != null && Schedule.HasActiveOrPausedPlan)
            Schedule.InterruptCurrent(-1, "切换方案前已中断原计划。");
        SaveCurrentExperiment();

        Month?.Dispose();
        Month = null;
        if (placement) placement.ClearAll(resetKey: true);

        TotalDays = Math.Clamp(spec.totalDays, 1, 30);
        ExperimentId = !string.IsNullOrEmpty(spec.experimentId)
            ? spec.experimentId
            : ExperimentCatalog.NewId(spec.scheme == "random" ? "RND" : "EXP");
        ExperimentName = string.IsNullOrWhiteSpace(spec.name) ? ExperimentId : spec.name.Trim();

        if (spec.scheme == "random")
        {
            SuppressFixedDefects = true;
            FixedCrackCoupled = false;
            if (fixedCrackDamp) fixedCrackDamp.enabled = false;
            if (Bridge) Bridge.SetCrackLabEnabled(false);
            Month = new RandomMonth(this, placement, spec.randomSeed, spec.randomCount, TotalDays);
        }
        else
        {
            SuppressFixedDefects = false;
            SolveFixedCrack(spec.fixedCrackCoupled);
            FixedWater = SiteEvolution.Solve(0, data.water.metres, data.water.height, WaterStart, true, 1f, TotalDays);
            if (Bridge)
            {
                Bridge.SetCrackLabEnabled(spec.crackLabEnabled);
                Bridge.RefreshCrackLabSchedule();
            }
            if (!string.IsNullOrEmpty(spec.manualConfigFile) && placement)
            {
                if (!placement.LoadFromFile(spec.manualConfigFile))
                    ui04Notice = "原手动配置文件未加载，已按固定方案恢复。";
            }
        }

        if (spec.savedSchedule != null) Schedule.LoadSnapshot(spec.savedSchedule, TotalDays);
        else Schedule.ResetForDays(TotalDays, selectDefaultRange: true);

        if (Rig && Rig.Detector)
        {
            Rig.Detector.PrepareSession();
            if (Bridge) Schedule.SyncCompletedTasks(Bridge.CompletedTasks);
            Rig.ClampCompareDays();
        }

        int targetDay = Math.Clamp(spec.startDay, 1, TotalDays);
        Seek(ReplayPlan.Start(targetDay));
        dayJumpInput = targetDay.ToString();
        dayJumpError = "";
        customDaysInput = TotalDays.ToString();
        newExpNameInput = ExperimentName;
        SyncRangeInputsFromSchedule();
        SaveCurrentExperiment();
        ActiveConsoleView = ConsoleView.Main;
        scroll = Vector2.zero;
        ui04Notice = $"已切换至「{ExperimentName}」（共 {TotalDays} 天）。";
    }

    public bool RequestChangeTotalDays(int newDays, out ShortenImpact impact)
    {
        impact = null;
        if (newDays < 1 || newDays > 30)
        {
            ui04Notice = newDays > 30
                ? "首版支持 1–30 天；超过 30 天的演化与调度将在 UI07.3 验收后开放。"
                : "总天数需在 1–30 天之间。";
            return false;
        }
        if (newDays == TotalDays)
        {
            ui04Notice = $"当前周期已为 {TotalDays} 天。";
            return true;
        }
        if (Rig && Rig.Detector && Rig.Detector.Saving)
        {
            ui04Notice = "正在保存停车记录，请稍后再修改实验天数。";
            return false;
        }

        if (newDays > TotalDays)
        {
            ApplyTotalDaysChange(newDays, clampDraftsToLastDay: false);
            ui04Notice = $"实验周期已扩展至 {TotalDays} 天，演化曲线与时间轴已同步更新。";
            return true;
        }

        // Shortening: inspect ALL defects & scheduled/completed patrol days beyond newDays.
        var report = BuildShortenImpact(newDays);
        if (report.HasImpact)
        {
            pendingShorten = report;
            impact = report;
            return false;
        }

        ApplyTotalDaysChange(newDays, clampDraftsToLastDay: false);
        ui04Notice = $"实验周期已调整为 {TotalDays} 天。";
        return true;
    }

    ShortenImpact BuildShortenImpact(int newDays)
    {
        var report = new ShortenImpact { oldDays = TotalDays, newDays = newDays };
        int newEnd = newDays * ReplayGrowth.Day - 1;
        bool newUsesLong = newDays > 3;
        int newWaterStart = newUsesLong ? MonthEvolution.Onset + 1 :
            ReplayPlan.Start(1 + Array.FindIndex(data.days, d => d.seepage));

        if (Month != null)
        {
            foreach (var s in Month.OutOfRangeSites(newDays))
                report.outOfRangeDefects.Add($"{s.id}（{(s.category == "water" ? "渗水" : "裂缝")} · 第 {1 + s.FirstVisible / ReplayGrowth.Day} 天出现）");
        }
        else
        {
            if (newWaterStart > newEnd)
                report.outOfRangeDefects.Add($"{data.water.id}（预设渗水 · 第 {1 + newWaterStart / ReplayGrowth.Day} 天出现）");
            if (placement)
            {
                foreach (var item in placement.OutOfRangeItems(newDays))
                {
                    string desc = $"{item.id}（{item.type} · {item.wall} {item.metres:0.#}m · 第 {item.firstDay} 天出现）";
                    if (placement.Locked) report.outOfRangeManualLocked.Add(desc);
                    else report.outOfRangeManualDrafts.Add(desc);
                }
            }
        }
        if (Schedule != null)
            report.outOfRangeDays.AddRange(Schedule.FindOutOfRangeDays(newDays));
        return report;
    }

    public void CancelShorten()
    {
        pendingShorten = null;
        customDaysInput = TotalDays.ToString();
        ui04Notice = $"已取消缩短，保持原周期 {TotalDays} 天。";
    }

    public void ConfirmShorten(bool clampDraftsToLastDay)
    {
        if (pendingShorten == null) return;
        int newDays = pendingShorten.newDays;
        pendingShorten = null;
        ApplyTotalDaysChange(newDays, clampDraftsToLastDay);
        ui04Notice = $"已确认调整周期至 {TotalDays} 天（历史归档记录保留在本地未被删除）。";
    }

    void ApplyTotalDaysChange(int newDays, bool clampDraftsToLastDay)
    {
        Pause();
        bool shortening = newDays < TotalDays;
        TotalDays = Math.Clamp(newDays, 1, 30);

        if (Month != null)
        {
            Month.EnsureHorizon(TotalDays);
        }
        else
        {
            SolveFixedCrack(FixedCrackCoupled);
            FixedWater = SiteEvolution.Solve(0, data.water.metres, data.water.height, WaterStart, true, 1f, TotalDays);
            if (Bridge) Bridge.RefreshCrackLabSchedule();
            if (placement)
            {
                if (shortening && !placement.Locked)
                    placement.HandleShortenDrafts(TotalDays, clampDraftsToLastDay);
                else if (!shortening)
                    placement.EnsureHorizon(TotalDays);
            }
        }

        if (shortening) Schedule.TruncateToDays(TotalDays);
        else Schedule.ExtendToDays(TotalDays, selectAddedDays: false);

        if (Rig) Rig.ClampCompareDays();

        double clampedSec = Math.Clamp(Seconds, 0, PlanEndTime);
        Seek(clampedSec);
        dayJumpInput = day.ToString();
        customDaysInput = TotalDays.ToString();
        SyncRangeInputsFromSchedule();
        SaveCurrentExperiment();
    }

    public void ApplyRandomPreservingManual(int seed, int count)
    {
        Pause();
        if (Bridge && Bridge.FullTunnelActive) Bridge.ToggleFullTunnel();
        Month?.Dispose();
        Month = null;
        SuppressFixedDefects = true;
        FixedCrackCoupled = false;
        if (fixedCrackDamp) fixedCrackDamp.enabled = false;
        if (Bridge) Bridge.SetCrackLabEnabled(false);
        Month = new RandomMonth(this, placement, seed, count, TotalDays);
        if (!placement || !placement.Locked)
            ExperimentId = ExperimentCatalog.NewId("RND");
        ExperimentName = $"随机方案 #{Month.seed} · {Month.defectCount}处 · {TotalDays}天";
        if (Rig && Rig.Detector)
        {
            Rig.Detector.PrepareSession();
            if (Bridge) Schedule.SyncCompletedTasks(Bridge.CompletedTasks);
        }
        RenderTime();
        SaveCurrentExperiment();
    }

    public void ApplyFixedPreservingManual()
    {
        Pause();
        if (Bridge && Bridge.FullTunnelActive) Bridge.ToggleFullTunnel();
        Month?.Dispose();
        Month = null;
        SuppressFixedDefects = false;
        SolveFixedCrack(FixedCrackCoupled);
        FixedWater = SiteEvolution.Solve(0, data.water.metres, data.water.height, WaterStart, true, 1f, TotalDays);
        if (Bridge)
        {
            Bridge.SetCrackLabEnabled(true);
            Bridge.RefreshCrackLabSchedule();
        }
        if (!placement || !placement.Locked)
            ExperimentId = ExperimentCatalog.NewId("EXP");
        ExperimentName = TotalDays == 3 ? "3 天快速演示（固定方案）" : $"固定方案 · {TotalDays} 天";
        if (Rig && Rig.Detector)
        {
            Rig.Detector.PrepareSession();
            if (Bridge) Schedule.SyncCompletedTasks(Bridge.CompletedTasks);
        }
        RenderTime();
        SaveCurrentExperiment();
    }

    internal void DrawManagedDefectList(WallPlacement wp)
    {
        if (Month != null)
        {
            Interface.Section($"随机点位   /   种子 #{Month.seed}（共 {Month.sites.Count} 处）");
            GUILayout.Label("随机点位可通过「随机生成」重新预览替换，不会影响下方手动布置。", Interface.Caption);
            foreach (var site in Month.sites)
            {
                string side = site.wall == "left" ? "左墙" : "右墙";
                string type = site.category == "water" ? "渗水" : "裂缝";
                int appearDay = 1 + site.FirstVisible / ReplayGrowth.Day;
                bool outOfRange = site.FirstVisible > PlanEndTime;
                bool visibleNow = site.surface && site.surface.enabled;
                string state = outOfRange ? "超出周期" : visibleNow ? "已出现" : "尚未出现";
                int act = wp.DrawManagedCard("随机", type, side, site.z, $"高 {site.height:0.##}m", appearDay, state, false);
                if (act == 1)
                {
                    FocusSite(site.centre, side == "左墙" ? -1 : 1);
                    if (!visibleNow) wp.SetPreviewMarker(site.centre, $"[尚未出现] {type} · 第 {appearDay} 天出现");
                    else wp.ClearPreviewMarker();
                }
                else if (act == 2)
                {
                    wp.ClearPreviewMarker();
                    Seek(Math.Min(site.FirstVisible, PlanEndTime));
                    FocusSite(site.centre, side == "左墙" ? -1 : 1);
                }
            }
        }
        else if (!SuppressFixedDefects)
        {
            Interface.Section("固定基准点位   /   只读对照");
            GUILayout.Label("说明：固定点位为统一演示与对比基准，设为只读不可删除或移动；如需补充请使用「手动添加」。", Interface.Caption);

            // C001 crack
            string crackMeta = fixedCrackMesh && fixedCrackMesh.VisibleSegments > 0
                ? $"已出现 · {fixedCrackMesh.VisibleSegments}段"
                : fraction > 0 ? $"已出现 {Mathf.RoundToInt(fraction * 100)}%" : "尚未出现";
            int actC = wp.DrawManagedCard("固定", "裂缝", "右墙", data.crack.metres, $"高 {data.crack.height:0.##}m", 1, crackMeta, false);
            if (actC == 1) { wp.ClearPreviewMarker(); Look(0); }
            else if (actC == 2) { wp.ClearPreviewMarker(); Seek(0); Look(0); }

            // CL-001 branching crack
            if (Bridge.CrackLabEnabled && Bridge.CrackLabView)
            {
                int clOnset = Math.Max(0, Bridge.FirstCrackSecond);
                int clDay = 1 + clOnset / ReplayGrowth.Day;
                bool clVisible = Bridge.CrackLabView.DisplayedEdges > 0;
                string clState = clOnset > PlanEndTime ? "超出周期" : clVisible ? "已出现" : "尚未出现";
                Vector3 clPos = SimulationParameterRules.ComputeDecalWorldPosition(UnifiedPatrolBridge.CrackLabMileageM, UnifiedPatrolBridge.CrackLabHeightM) - Vector3.right * 0.255f;
                int actCl = wp.DrawManagedCard("固定", "分叉裂缝", "右墙", UnifiedPatrolBridge.CrackLabMileageM, $"高 {UnifiedPatrolBridge.CrackLabHeightM:0.##}m", clDay, clState, false);
                if (actCl == 1)
                {
                    FocusSite(new Vector3(0, UnifiedPatrolBridge.CrackLabHeightM, UnifiedPatrolBridge.CrackLabMileageM), 1);
                    if (!clVisible) wp.SetPreviewMarker(clPos, $"[尚未出现] 分叉裂缝 · 第 {clDay} 天出现");
                    else wp.ClearPreviewMarker();
                }
                else if (actCl == 2)
                {
                    wp.ClearPreviewMarker();
                    Seek(Math.Min(clOnset, PlanEndTime));
                    FocusSite(new Vector3(0, UnifiedPatrolBridge.CrackLabHeightM, UnifiedPatrolBridge.CrackLabMileageM), 1);
                }
            }

            // W001 seepage
            int wDay = 1 + WaterStart / ReplayGrowth.Day;
            bool wVisible = water && water.enabled;
            string wState = WaterStart > PlanEndTime ? "超出周期" : wVisible ? "已出现" : "尚未出现";
            int actW = wp.DrawManagedCard("固定", "渗水", "右墙", data.water.metres, $"高 {data.water.height:0.##}m", wDay, wState, false);
            if (actW == 1)
            {
                Look(1);
                if (!wVisible) wp.SetPreviewMarker(Position(data.water), $"[尚未出现] 渗水 · 第 {wDay} 天出现");
                else wp.ClearPreviewMarker();
            }
            else if (actW == 2)
            {
                wp.ClearPreviewMarker();
                Seek(Math.Min(WaterStart, PlanEndTime));
                Look(1);
            }
        }
        else if (wp.Count == 0)
        {
            Interface.Section("当前暂无任何病害");
            GUILayout.Label("当前隧道中没有任何病害点位。请点击上方「使用固定方案」「随机生成」或「手动添加」。", Interface.Caption);
        }

        wp.DrawItems(true);
    }

    public void EnterAdvancedFullTunnel()
    {
        Pause();
        savedSecondsBeforeAdvanced = Seconds;
        advancedEnteredFromRandom = Month != null;
        ActiveConsoleView = ConsoleView.Advanced;
        if (Bridge && !Bridge.FullTunnelActive) Bridge.ToggleFullTunnel();
    }

    public void CloseAdvancedFullTunnel()
    {
        if (Bridge && Bridge.FullTunnelActive) Bridge.ToggleFullTunnel();
        ActiveConsoleView = ConsoleView.Main;
        Seek(Math.Clamp(savedSecondsBeforeAdvanced, 0, PlanEndTime));
        ui04Notice = $"已关闭高级实验，返回原方案「{ExperimentName}」。";
    }

    public void EnterPatrolWithPlan(bool autoStartPlan = false)
    {
        if (!Rig) return;
        if (placement && placement.Count > 0 && !placement.Locked)
        {
            ui04Notice = "请先在病害管理中保存并锁定手动病害，再进入小车巡检。";
            return;
        }
        if (Bridge && Bridge.FullTunnelActive)
        {
            ui04Notice = "请先关闭高级实验（全隧道求解），再进入小车巡检。";
            return;
        }
        ActiveConsoleView = ConsoleView.Main;
        Rig.Enter();
        if (autoStartPlan) Rig.StartOrResumeScheduledPlan();
    }

    void DrawUnifiedConsole()
    {
        var ev = Event.current;
        if (ev.type == EventType.KeyDown && ev.keyCode == KeyCode.Escape)
        {
            if (!string.IsNullOrEmpty(pendingDeleteExpId) || !string.IsNullOrEmpty(pendingDeleteManualPath) ||
                pendingShorten != null || pendingSwitchSpec != null || ActiveConsoleView != ConsoleView.Main)
            {
                ev.Use();
                CloseConsoleSubView();
                return;
            }
        }

        var layout = PatrolLayout.Current(648);
        ActivePanelRect = layout.Pixels;
        string schemeBadge = Bridge.FullTunnelActive
            ? "高级实验 · 全隧道"
            : Month != null
                ? $"随机方案 #{Month.seed} · {TotalDays}天"
                : $"固定方案 · {TotalDays}天";
        string pageTitle = ActiveConsoleView == ConsoleView.Experiment ? "实验与方案"
            : ActiveConsoleView == ConsoleView.Schedule ? "巡检日历"
            : ActiveConsoleView == ConsoleView.Advanced ? "高级实验"
            : "隧道巡检操作台";
        Interface.Begin(layout, labelFont, pageTitle, schemeBadge);

        // Persistent experiment status strip required on home & subviews (UI04.1).
        GUILayout.BeginVertical(Interface.Card);
        GUILayout.BeginHorizontal();
        GUILayout.Label(ExperimentName);
        GUILayout.Label($"第 {day} / {TotalDays} 天", Interface.Value, GUILayout.Width(86));
        GUILayout.EndHorizontal();
        GUILayout.BeginHorizontal();
        GUILayout.Label($"模拟日期 {ReplayPlan.DateText(day)}", Interface.Caption);
        string tripMeta = Schedule.IsSingleDayNoPatrol
            ? "1 天无默认巡检"
            : $"计划 {Schedule.PlannedTripCount} 趟 · 已完 {Schedule.CompletedTripCount} 趟";
        GUILayout.Label(tripMeta, Interface.Value);
        GUILayout.EndHorizontal();
        GUILayout.EndVertical();

        scroll = GUILayout.BeginScrollView(scroll);

        if (!string.IsNullOrEmpty(pendingDeleteExpId) || !string.IsNullOrEmpty(pendingDeleteManualPath))
            DrawDeleteConfirmModal();
        else if (pendingShorten != null)
            DrawShortenModal();
        else if (pendingSwitchSpec != null)
            DrawUnsavedSwitchModal();
        else if (ActiveConsoleView == ConsoleView.Experiment)
            DrawExperimentView();
        else if (ActiveConsoleView == ConsoleView.Schedule)
            DrawScheduleView();
        else if (ActiveConsoleView == ConsoleView.Advanced)
            DrawAdvancedView();
        else
            DrawMainTimelineView();

        GUILayout.EndScrollView();
        Interface.End();
    }

    void DrawMainTimelineView()
    {
        bool draft = placement.Count > 0 && !placement.Locked;

        GUILayout.BeginHorizontal();
        if (GUILayout.Button("切换 / 新建实验")) OpenConsoleView(ConsoleView.Experiment);
        if (GUILayout.Button(draft ? "保存病害草稿" : "病害管理")) placement.OpenPlan();
        GUILayout.EndHorizontal();

        GUILayout.BeginHorizontal();
        if (GUILayout.Button(Schedule.IsSingleDayNoPatrol ? "巡检日历（无默认）" : $"巡检日历 ({Schedule.PlannedTripCount}趟)"))
            OpenConsoleView(ConsoleView.Schedule);
        bool enabledBefore = GUI.enabled;
        GUI.enabled = enabledBefore && !draft && !Bridge.FullTunnelActive;
        string patrolBtn = Schedule.State == PatrolPlanState.Interrupted
            ? "进入巡检 · 接续"
            : Schedule.PlannedTripCount > 0 ? $"进入巡检 ({Schedule.PlannedTripCount}趟)" : "进入小车巡检";
        if (GUILayout.Button(patrolBtn, Interface.Primary)) EnterPatrolWithPlan(false);
        GUI.enabled = enabledBefore;
        if (GUILayout.Button("检测数据")) OpenDailyData();
        GUILayout.EndHorizontal();

        if (draft) GUILayout.Label("当前有未锁定的手动病害草稿，请先保存并锁定再巡检。", Interface.Caption);
        else if (Bridge.FullTunnelActive) GUILayout.Label("高级实验（全隧道求解）运行中，请先关闭后再巡检。", Interface.Caption);
        else if (Schedule.IsSingleDayNoPatrol) GUILayout.Label("当前仅 1 个模拟日，第 1 天默认只演化，无默认巡检趟次。", Interface.Caption);
        else if (Schedule.State == PatrolPlanState.Interrupted)
            GUILayout.Label("存在已中断的巡检计划，进入小车巡检可接续剩余日期。", Interface.Caption);
        if (!string.IsNullOrEmpty(ui04Notice)) GUILayout.Label(ui04Notice, Interface.Caption);

        // Timeline & Date navigation (UI04.2)
        GUILayout.BeginVertical(Interface.Card);
        GUILayout.BeginHorizontal();
        GUILayout.Label(ReplayPlan.When((int)Seconds), Interface.Clock, GUILayout.Height(32));
        GUILayout.Label(Playing ? "播放中" : Seconds >= PlanEndTime ? "已结束" : "单纯回看", Interface.Value);
        GUILayout.EndHorizontal();

        if (lastSyncedReplayDay != day)
        {
            lastSyncedReplayDay = day;
            dayJumpInput = day.ToString();
        }
        int target = ReplayPlan.ChooseDayWithJump(day, TotalDays, ref dayJumpInput, ref dayJumpError);
        if (target != day) Seek(ReplayPlan.Start(target));
        if (!string.IsNullOrEmpty(dayJumpError)) GUILayout.Label(dayJumpError, Interface.Caption);

        int start = ReplayPlan.Start(day);
        float within = Mathf.Min(ReplayPlan.Day - 1, (float)(Seconds - start));
        float value = GUILayout.HorizontalSlider(within, 0, ReplayPlan.Day - 1);
        if (Mathf.Abs(value - within) > 0.5f) Seek(start + Math.Round(value));
        GUILayout.BeginHorizontal();
        GUILayout.Label("00:00", Interface.Caption);
        GUILayout.Label("拖动时间轴不触发巡检或观测", Interface.Value);
        GUILayout.EndHorizontal();

        GUILayout.BeginHorizontal();
        if (GUILayout.Button("− 1 小时")) Seek(Seconds - 3600);
        if (GUILayout.Button(Playing ? "暂停" : Seconds >= PlanEndTime ? "重新播放" : "播放", Interface.Primary))
        {
            if (Playing) Pause(); else PlayAt(speed, adaptive);
        }
        if (GUILayout.Button("+ 1 小时")) Seek(Seconds + 3600);
        GUILayout.EndHorizontal();
        speed = GUILayout.Toolbar(speed, captions);
        adaptive = GUILayout.Toggle(adaptive, "接近病害出现时间时减速");

        int next = NextAppearance(out string upcoming);
        if (next <= PlanEndTime)
        {
            if (GUILayout.Button("跳至下次病害出现 · " + upcoming + " · " + ReplayPlan.When(next)))
                Seek(next);
        }
        else GUILayout.Label("当前周期内所有预设病害均已出现", Interface.Caption);
        GUILayout.EndVertical();

        GUILayout.BeginHorizontal();
        Interface.Section("病害清单");
        if (GUILayout.Button("隧道概览", GUILayout.Width(88))) Look(2);
        GUILayout.EndHorizontal();
        DrawPlan(false);

        Bridge.ShowAnnotations = GUILayout.Toggle(Bridge.ShowAnnotations, "显示病害位置标注（仅供人工核对）");
        if (placement.Count > 0) placement.DrawMarkerToggle();
        if (Month == null)
        {
            bool coupledFixed = GUILayout.Toggle(FixedCrackCoupled, "C001 裂缝渗水物理联动");
            if (coupledFixed != FixedCrackCoupled) SetFixedCrackCoupled(coupledFixed);
        }

        GUILayout.BeginHorizontal();
        if (GUILayout.Button(Bridge.FullTunnelActive ? "高级实验（运行中）" : "高级实验（全隧道求解）"))
            OpenConsoleView(ConsoleView.Advanced);
        if ((TotalDays <= 3 || placement.Count > 0) && GUILayout.Button(moreTools ? "收起导出" : "导出样图"))
            moreTools = !moreTools;
        GUILayout.EndHorizontal();
        if (moreTools) ExportTools();
    }

    void DrawExperimentView()
    {
        if (GUILayout.Button("← 返回主操作台  Esc")) CloseConsoleSubView();
        if (!string.IsNullOrEmpty(ui04Notice)) GUILayout.Label(ui04Notice, Interface.Caption);

        // Quick switch presets (UI04.1)
        GUILayout.BeginVertical(Interface.Card);
        Interface.Section("01   快捷预设方案");
        GUILayout.Label("固定方案默认仅按预设出现；随机方案仅在您主动选择后生成。", Interface.Caption);
        GUILayout.BeginHorizontal();
        if (GUILayout.Button("默认 30 天固定方案", Interface.Primary)) ApplyFixedExperiment(30, "固定方案 · 30 天");
        if (GUILayout.Button("3 天快速演示")) ApplyFixedExperiment(3, "3 天快速演示（固定方案）");
        GUILayout.EndHorizontal();
        GUILayout.EndVertical();

        // Adjust current experiment duration (UI04.2)
        GUILayout.BeginVertical(Interface.Card);
        Interface.Section("02   调整当前实验周期（1–30 天）");
        GUILayout.Label("实验时长、时间轴、病害出现日、解算范围、调度与报表同步生效。缩短时列出越界项，绝不静默删除。", Interface.Caption);
        GUILayout.BeginHorizontal();
        GUILayout.Label("总天数", GUILayout.Width(54));
        customDaysInput = GUILayout.TextField(customDaysInput, 3, GUILayout.Width(56));
        if (GUILayout.Button("1 天", GUILayout.Width(44))) customDaysInput = "1";
        if (GUILayout.Button("15 天", GUILayout.Width(48))) customDaysInput = "15";
        if (GUILayout.Button("30 天", GUILayout.Width(48))) customDaysInput = "30";
        if (GUILayout.Button("应用天数", Interface.Primary))
        {
            if (int.TryParse((customDaysInput ?? "").Trim(), out int d))
                RequestChangeTotalDays(d, out _);
            else
                ui04Notice = "请输入 1–30 之间的整数天数。";
        }
        GUILayout.EndHorizontal();
        GUILayout.EndVertical();

        // Create custom Fixed or Random experiment (UI04.1 & UI04.5)
        GUILayout.BeginVertical(Interface.Card);
        Interface.Section("03   新建自定义实验");
        newSchemeIndex = GUILayout.Toolbar(newSchemeIndex, new[] { "固定方案（预设+可手动）", "随机生成方案" });
        GUILayout.BeginHorizontal();
        GUILayout.Label("实验名称", GUILayout.Width(68));
        newExpNameInput = GUILayout.TextField(newExpNameInput ?? "", 32);
        GUILayout.EndHorizontal();
        if (newSchemeIndex == 1)
        {
            GUILayout.BeginHorizontal();
            GUILayout.Label("随机种子", GUILayout.Width(68));
            randomSeedInput = GUILayout.TextField(randomSeedInput, 10, GUILayout.Width(90));
            GUILayout.Label("数量(4-20)", GUILayout.Width(72));
            randomCountInput = GUILayout.TextField(randomCountInput, 2, GUILayout.Width(46));
            GUILayout.EndHorizontal();
            if (GUILayout.Button("换一个种子"))
                randomSeedInput = UnityEngine.Random.Range(10000, 99999).ToString();
        }
        if (GUILayout.Button(newSchemeIndex == 1 ? "生成并启用随机方案" : "新建自定义固定方案", Interface.Primary))
        {
            if (!int.TryParse((customDaysInput ?? "").Trim(), out int d))
                ui04Notice = "请输入 1–30 之间的整数天数。";
            else if (newSchemeIndex == 1)
            {
                int seed = int.TryParse(randomSeedInput, out int sv) ? sv : 82631;
                int count = int.TryParse(randomCountInput, out int cv) ? cv : 12;
                ApplyRandomExperiment(d, seed, count, newExpNameInput);
            }
            else
            {
                ApplyFixedExperiment(d, newExpNameInput);
            }
        }
        GUILayout.EndVertical();

        // Reopen historical experiments and records (UI04.1)
        GUILayout.BeginVertical(Interface.Card);
        GUILayout.BeginHorizontal();
        Interface.Section("04   打开历史实验与记录");
        if (GUILayout.Button("刷新列表", GUILayout.Width(76))) RefreshHistoryCatalog();
        GUILayout.EndHorizontal();
        if (cachedHistory == null || cachedHistory.Count == 0)
        {
            GUILayout.Label("暂无已保存的历史实验或巡检记录。", Interface.Caption);
        }
        else
        {
            foreach (var item in cachedHistory)
            {
                bool isCurrent = item.experimentId == ExperimentId;
                GUILayout.BeginHorizontal(Interface.Card);
                GUILayout.BeginVertical();
                string tag = item.scheme == "random" ? "随机" : "固定";
                string statusTag = isCurrent ? "当前" : item.hasInterruptedPlan ? "可接续" : item.isLegacyDiscovered ? "历史档案" : "已保存";
                GUILayout.Label($"{item.name}  [{statusTag}]");
                GUILayout.Label($"{tag} · {item.totalDays}天 · 已完{item.completedTrips}趟 · {item.observationCount}条观测 · {item.updatedAt}", Interface.Caption);
                GUILayout.EndVertical();
                bool prev = GUI.enabled;
                GUI.enabled = prev && !isCurrent;
                if (GUILayout.Button(isCurrent ? "使用中" : "打开", GUILayout.Width(54)))
                    ReopenExperiment(item.record);
                if (!item.isLegacyDiscovered && GUILayout.Button("删除", GUILayout.Width(48)))
                {
                    pendingDeleteExpId = item.experimentId;
                    pendingDeleteExpName = item.name;
                    pendingDeleteManualPath = "";
                }
                GUI.enabled = prev;
                GUILayout.EndHorizontal();
            }
        }
        GUILayout.EndVertical();

        // Saved manual defect configurations management (delete saved C01-*.json configs)
        GUILayout.BeginVertical(Interface.Card);
        Interface.Section("05   已保存的手动病害配置");
        if (cachedManualConfigs == null || cachedManualConfigs.Count == 0)
        {
            GUILayout.Label("暂无已保存的手动病害配置。", Interface.Caption);
        }
        else
        {
            string activeLocked = placement && placement.Locked && !string.IsNullOrEmpty(placement.SavedConfigPath)
                ? System.IO.Path.GetFullPath(placement.SavedConfigPath) : "";
            foreach (var cfg in cachedManualConfigs)
            {
                bool inUse = !string.IsNullOrEmpty(activeLocked) &&
                    string.Equals(cfg.filePath, activeLocked, StringComparison.OrdinalIgnoreCase);
                GUILayout.BeginHorizontal(Interface.Card);
                GUILayout.BeginVertical();
                GUILayout.Label($"{cfg.savedAt} · {cfg.itemCount} 处病害" + (inUse ? "  [使用中]" : ""));
                string firstLine = cfg.previewLines.Count > 0 ? cfg.previewLines[0] : "空配置";
                if (cfg.previewLines.Count > 1) firstLine += $" 等 {cfg.previewLines.Count} 处";
                GUILayout.Label(firstLine, Interface.Caption);
                GUILayout.EndVertical();
                bool prev = GUI.enabled;
                GUI.enabled = prev && !inUse;
                if (GUILayout.Button(inUse ? "使用中" : "删除", GUILayout.Width(56)))
                {
                    pendingDeleteManualPath = cfg.filePath;
                    pendingDeleteManualLabel = $"{cfg.savedAt}（{cfg.itemCount} 处手动病害）";
                    pendingDeleteExpId = "";
                }
                GUI.enabled = prev;
                GUILayout.EndHorizontal();
            }
        }
        GUILayout.EndVertical();
    }

    void DrawDeleteConfirmModal()
    {
        GUILayout.BeginVertical(Interface.Card);
        if (!string.IsNullOrEmpty(pendingDeleteExpId))
        {
            Interface.Section("确认删除已保存实验配置");
            GUILayout.Label($"将删除实验配置：「{pendingDeleteExpName}」。", Interface.Caption);
            GUILayout.Label("说明：仅删除该实验的保存配置与计划记录，本地已归档的巡检照片与观测 CSV 不会被删除。", Interface.Caption);
            if (GUILayout.Button("确认删除实验配置", Interface.Primary))
                DeleteSavedExperiment(pendingDeleteExpId, out _);
        }
        else
        {
            Interface.Section("确认删除手动病害配置");
            GUILayout.Label($"将永久删除本机保存的手动病害配置：{pendingDeleteManualLabel}。", Interface.Caption);
            GUILayout.Label("说明：删除后无法再恢复该份手动布置，已完成的巡检照片档案不受影响。", Interface.Caption);
            if (GUILayout.Button("确认删除该配置", Interface.Primary))
                DeleteSavedManualConfig(pendingDeleteManualPath, out _);
        }
        if (GUILayout.Button("取消  Esc")) CancelPendingDelete();
        GUILayout.EndVertical();
    }

    void DrawScheduleView()
    {
        GUILayout.BeginHorizontal();
        if (GUILayout.Button("← 返回主操作台  Esc")) CloseConsoleSubView();
        bool draft = placement.Count > 0 && !placement.Locked;
        bool prev = GUI.enabled;
        GUI.enabled = prev && !draft && !Bridge.FullTunnelActive && !Schedule.IsSingleDayNoPatrol && Schedule.PlannedTripCount > 0;
        if (GUILayout.Button($"进入巡检并开始 ({Schedule.PlannedTripCount}趟)", Interface.Primary))
            EnterPatrolWithPlan(autoStartPlan: true);
        GUI.enabled = prev;
        GUILayout.EndHorizontal();

        DrawPatrolCalendar(inPatrolMode: false);
    }

    internal void DrawPatrolCalendar(bool inPatrolMode)
    {
        var ui = Interface;
        GUILayout.BeginVertical(ui.Card);
        ui.Section("巡检计划概览");
        if (Schedule.IsSingleDayNoPatrol)
        {
            GUILayout.Label("当前实验仅 1 个模拟日。按第 1 天默认只演化规则，默认无巡检趟次。", ui.Caption);
            GUILayout.Label("如需安排巡检，请先将实验总天数设为 2–30 天。", ui.Caption);
            GUILayout.EndVertical();
            return;
        }
        GUILayout.Label($"总周期 {TotalDays} 个模拟日（第 1 天默认只演化）  ·  预计巡检 {Schedule.PlannedTripCount} 趟");
        GUILayout.Label($"当前计划状态：{PatrolSchedule.PlanStateLabel(Schedule.State, Schedule.ActiveSingleRerun)}   ·   已完成 {Schedule.CompletedInCurrentPlan} / {Schedule.PlannedTripCount} 趟（累计 {Schedule.CompletedTripCount} 趟）", ui.Caption);
        if (!string.IsNullOrEmpty(Schedule.LastNotice))
            GUILayout.Label(Schedule.LastNotice, ui.Caption);

        // Quick selection modes (UI04.3)
        GUILayout.BeginHorizontal();
        if (GUILayout.Button($"默认全选 (2–{TotalDays}天)")) { Schedule.SelectDefaultAll(); SyncRangeInputsFromSchedule(); SaveCurrentExperiment(); }
        if (GUILayout.Button("仅选当日"))
        {
            if (Schedule.SelectSingleDay(day >= 2 ? day : 2)) { SyncRangeInputsFromSchedule(); SaveCurrentExperiment(); }
        }
        if (GUILayout.Button("清空计划", GUILayout.Width(76))) { Schedule.ClearSelection(); SaveCurrentExperiment(); }
        GUILayout.EndHorizontal();

        if (lastSyncedRangeStart != Schedule.RangeStart || lastSyncedRangeEnd != Schedule.RangeEnd)
        {
            lastSyncedRangeStart = Schedule.RangeStart;
            lastSyncedRangeEnd = Schedule.RangeEnd;
            rangeStartInput = Schedule.RangeStart.ToString();
            rangeEndInput = Schedule.RangeEnd.ToString();
        }
        // Continuous start-end range selector (UI04.3: e.g., 2-16 -> 15 trips)
        GUILayout.BeginHorizontal();
        GUILayout.Label("连续起止", GUILayout.Width(58));
        GUILayout.Label("第", GUILayout.Width(16));
        rangeStartInput = GUILayout.TextField(rangeStartInput, 2, GUILayout.Width(34));
        GUILayout.Label("至", GUILayout.Width(16));
        rangeEndInput = GUILayout.TextField(rangeEndInput, 2, GUILayout.Width(34));
        GUILayout.Label("天", GUILayout.Width(16));
        if (GUILayout.Button("应用连续范围", ui.Primary))
        {
            if (int.TryParse(rangeStartInput, out int rs) && int.TryParse(rangeEndInput, out int re))
            {
                Schedule.SelectRange(rs, re);
                SyncRangeInputsFromSchedule();
                SaveCurrentExperiment();
            }
        }
        GUILayout.EndHorizontal();
        GUILayout.EndVertical();

        // Interactive 5-column calendar grid with text + status markers (UI04.3)
        calBtnNormal ??= new GUIStyle(GUI.skin.button) { fontSize = 12, padding = new RectOffset(2, 2, 2, 2), fixedHeight = 29 };
        calBtnSelected ??= new GUIStyle(ui.Primary) { fontSize = 12, padding = new RectOffset(2, 2, 2, 2), fixedHeight = 29 };
        GUILayout.BeginVertical(ui.Card);
        ui.Section("日历勾选（点日期可切换多日计划）");
        GUILayout.Label("图例：[演]只演化  [待]待巡检  [行]进行中  [完]已完成  [断]中断   (* 已入选)", ui.Caption);
        for (int rowStart = 1; rowStart <= TotalDays; rowStart += 5)
        {
            GUILayout.BeginHorizontal();
            for (int d = rowStart; d < rowStart + 5; d++)
            {
                if (d > TotalDays)
                {
                    GUILayout.FlexibleSpace();
                    continue;
                }
                var entry = Schedule.GetDay(d);
                string mark = PatrolSchedule.StatusShort(entry.Status);
                string sel = entry.selected ? "*" : "";
                string label = $"D{d}{sel} {mark}";
                var style = entry.selected || entry.Status == PatrolDayStatus.InProgress ? calBtnSelected : calBtnNormal;
                if (GUILayout.Button(label, style, GUILayout.MinWidth(0)))
                {
                    calendarSelectedDay = d;
                    if (d == 1) Schedule.ToggleDay(1);
                    else { Schedule.ToggleDay(d); SaveCurrentExperiment(); }
                }
            }
            GUILayout.EndHorizontal();
        }

        // Detail & explicit action bar for focused calendar day (distinguish review vs single rerun vs plan!)
        calendarSelectedDay = Mathf.Clamp(calendarSelectedDay, 1, TotalDays);
        var focused = Schedule.GetDay(calendarSelectedDay);
        if (focused != null)
        {
            GUILayout.Space(4);
            string info = $"选中第 {focused.day} 天 ({ReplayPlan.DateText(focused.day)}) · {PatrolSchedule.StatusLabel(focused.Status)}"
                + (focused.completedTrips > 0 ? $" · 已完成 {focused.completedTrips} 趟" : "");
            GUILayout.Label(info, ui.Caption);
            GUILayout.BeginHorizontal();
            if (GUILayout.Button("单纯回看该日"))
            {
                if (inPatrolMode && Rig) Rig.ViewDayForReview(focused.day);
                else Seek(ReplayPlan.Start(focused.day));
            }
            if (focused.day >= 2 && GUILayout.Button("设为单日计划"))
            {
                Schedule.SelectSingleDay(focused.day);
                SyncRangeInputsFromSchedule();
                SaveCurrentExperiment();
            }
            if (inPatrolMode && focused.day >= 2 && Rig && GUILayout.Button(focused.completedTrips > 0 ? "重跑该日" : "单跑该日"))
            {
                Rig.StartSingleDayRerun(focused.day);
            }
            GUILayout.EndHorizontal();
        }
        GUILayout.EndVertical();
    }

    void DrawAdvancedView()
    {
        if (GUILayout.Button(Bridge.FullTunnelActive ? "关闭高级实验并返回原方案  Esc" : "← 返回主操作台  Esc"))
            CloseConsoleSubView();

        GUILayout.BeginVertical(Interface.Card);
        Interface.Section("高级实验   /   全隧道力学求解");
        GUILayout.Label("说明：\n1. 全隧道求解独立于当前巡检实验时钟运行，不会篡改原实验方案。\n2. 求解过程可能在隧道壁面新增动态演化裂缝。\n3. 求解运行期间禁止进入小车巡检。\n4. 点击下方「关闭高级实验并返回原方案」或按 Esc 即可随时停止求解并恢复原先方案与时间点。", Interface.Caption);
        GUILayout.Space(4);
        GUILayout.Label(Bridge.FullTunnelActive ? "当前状态：全隧道求解运行中（右侧可查看求解控制面板）" : "当前状态：未启动（固定方案按预设出现，随机方案仅手动触发）");
        if (GUILayout.Button(Bridge.FullTunnelActive ? "停止求解并关闭高级实验" : "启动全隧道求解", Interface.Primary))
        {
            if (Bridge.FullTunnelActive) CloseAdvancedFullTunnel();
            else EnterAdvancedFullTunnel();
        }
        GUILayout.EndVertical();
    }

    void DrawUnsavedSwitchModal()
    {
        GUILayout.BeginVertical(Interface.Card);
        Interface.Section("切换方案前确认 · 检测到未保存/未结束项");
        GUILayout.Label($"当前存在：{pendingSwitchReason}。", Interface.Caption);
        GUILayout.Label($"即将切换至：「{pendingSwitchSpec.name}」（{pendingSwitchSpec.totalDays} 天）。", Interface.Caption);
        if (placement && placement.Count > 0 && !placement.Locked && GUILayout.Button("先去病害管理保存并锁定", Interface.Primary))
        {
            CancelPendingSwitch();
            placement.OpenPlan();
        }
        if (GUILayout.Button("放弃未保存改动并切换")) ConfirmPendingSwitchDiscard();
        if (GUILayout.Button("取消切换  Esc")) CancelPendingSwitch();
        GUILayout.EndVertical();
    }

    void DrawShortenModal()
    {
        var r = pendingShorten;
        GUILayout.BeginVertical(Interface.Card);
        Interface.Section($"缩短周期越界提示（{r.oldDays} 天 → {r.newDays} 天）");
        GUILayout.Label("以下病害或巡检任务超出新的结束日期，系统不会默默删除，请确认处理方式：", Interface.Caption);
        if (r.outOfRangeDefects.Count > 0)
        {
            GUILayout.Label($"· 超出周期的预设/随机病害（{r.outOfRangeDefects.Count} 处，在 {r.newDays} 天内不会出现）：", Interface.Caption);
            foreach (var d in r.outOfRangeDefects.Take(6)) GUILayout.Label("   - " + d, Interface.Caption);
            if (r.outOfRangeDefects.Count > 6) GUILayout.Label($"   … 其余 {r.outOfRangeDefects.Count - 6} 处", Interface.Caption);
        }
        if (r.outOfRangeManualDrafts.Count > 0)
        {
            GUILayout.Label($"· 超出周期的手动草稿病害（{r.outOfRangeManualDrafts.Count} 处）：", Interface.Caption);
            foreach (var d in r.outOfRangeManualDrafts) GUILayout.Label("   - " + d, Interface.Caption);
        }
        if (r.outOfRangeManualLocked.Count > 0)
        {
            GUILayout.Label($"· 已锁定的手动病害（{r.outOfRangeManualLocked.Count} 处，原配置保留不删，仅在新周期外不出现）：", Interface.Caption);
            foreach (var d in r.outOfRangeManualLocked) GUILayout.Label("   - " + d, Interface.Caption);
        }
        if (r.outOfRangeDays.Count > 0)
        {
            int doneCount = r.outOfRangeDays.Count(x => x.completedTrips > 0);
            string daySpan = string.Join("、", r.outOfRangeDays.Take(8).Select(x => $"第{x.day}天({PatrolSchedule.StatusLabel(x.Status)})"));
            if (r.outOfRangeDays.Count > 8) daySpan += $" 等共 {r.outOfRangeDays.Count} 天";
            GUILayout.Label($"· 超出周期的巡检计划/任务：{daySpan}", Interface.Caption);
            if (doneCount > 0)
                GUILayout.Label($"  注：其中 {doneCount} 天已有落盘档案，缩短仅移出当前调度表，本地照片与观测不会被删除。", Interface.Caption);
        }

        if (GUILayout.Button($"取消缩短，保持 {r.oldDays} 天  Esc", Interface.Primary)) CancelShorten();
        if (r.outOfRangeManualDrafts.Count > 0)
        {
            if (GUILayout.Button($"将越界草稿改到第 {r.newDays} 天，并缩短周期")) ConfirmShorten(clampDraftsToLastDay: true);
            if (GUILayout.Button($"移除越界草稿病害，并缩短至 {r.newDays} 天")) ConfirmShorten(clampDraftsToLastDay: false);
        }
        else
        {
            if (GUILayout.Button($"确认缩短至 {r.newDays} 天（保留本地历史档案）")) ConfirmShorten(clampDraftsToLastDay: false);
        }
        GUILayout.EndVertical();
    }
}
