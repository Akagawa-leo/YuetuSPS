using System;
using System.IO;
using System.Linq;
using NUnit.Framework;
using UnityEngine;

public sealed class UI04PlanAndScheduleTests
{
    [Test]
    public void Day1IsEvolutionOnlyAndSingleDayHasZeroTrips()
    {
        var sched = new PatrolSchedule(1, selectDefaultRange: true);
        Assert.IsTrue(sched.IsSingleDayNoPatrol);
        Assert.AreEqual(0, sched.PlannedTripCount);
        Assert.AreEqual(PatrolDayStatus.EvolutionOnly, sched.GetDay(1).Status);
        Assert.IsFalse(sched.ToggleDay(1));
        StringAssert.Contains("只演化", sched.LastNotice);
        Assert.IsFalse(sched.SelectSingleDay(1));
        Assert.IsFalse(sched.StartOrResumePlan(out _, out _));
        StringAssert.Contains("无巡检", sched.LastNotice);
    }

    [Test]
    public void DefaultTripCountsDistinguish15SimulatedDaysFrom15PatrolTrips()
    {
        var full30 = new PatrolSchedule(30, selectDefaultRange: true);
        Assert.AreEqual(29, full30.PlannedTripCount, "30 simulated days -> 29 default trips");
        Assert.AreEqual(PatrolDayStatus.EvolutionOnly, full30.GetDay(1).Status);
        Assert.AreEqual(PatrolDayStatus.Pending, full30.GetDay(2).Status);
        Assert.AreEqual(PatrolDayStatus.Pending, full30.GetDay(30).Status);

        // 15 simulated days (Day 1 evolution-only + Days 2..15 = 14 patrol trips)
        var sim15 = new PatrolSchedule(15, selectDefaultRange: true);
        Assert.AreEqual(15, sim15.TotalDays);
        Assert.AreEqual(14, sim15.PlannedTripCount, "15 simulated days -> 14 default trips");

        // Days 2..16 selected on a 30-day plan = exactly 15 patrol trips
        Assert.IsTrue(full30.SelectRange(2, 16));
        Assert.AreEqual(15, full30.PlannedTripCount, "Days 2..16 -> 15 patrol trips");
        Assert.IsTrue(full30.GetDay(2).selected && full30.GetDay(16).selected);
        Assert.IsFalse(full30.GetDay(1).selected);
        Assert.IsFalse(full30.GetDay(17).selected);

        // 3-day quick demo -> 2 default trips
        var demo3 = new PatrolSchedule(3, selectDefaultRange: true);
        Assert.AreEqual(2, demo3.PlannedTripCount);
    }

    [Test]
    public void SingleMultiAndContinuousRangeSelectionsWork()
    {
        var sched = new PatrolSchedule(15, selectDefaultRange: false);
        Assert.AreEqual(0, sched.PlannedTripCount);

        // Single day
        Assert.IsTrue(sched.SelectSingleDay(5));
        Assert.AreEqual(1, sched.PlannedTripCount);
        Assert.IsTrue(sched.GetDay(5).selected);

        // Multi-day toggle
        Assert.IsTrue(sched.ToggleDay(9));
        Assert.IsTrue(sched.ToggleDay(12));
        Assert.AreEqual(3, sched.PlannedTripCount);
        Assert.IsTrue(sched.ToggleDay(9));
        Assert.AreEqual(2, sched.PlannedTripCount);

        // Range starting at Day 1 auto-adjusts to Day 2 with notice
        Assert.IsTrue(sched.SelectRange(1, 6));
        Assert.AreEqual(5, sched.PlannedTripCount);
        Assert.IsFalse(sched.GetDay(1).selected);
        StringAssert.Contains("第 1 天默认只演化", sched.LastNotice);

        sched.ClearSelection();
        Assert.AreEqual(0, sched.PlannedTripCount);
    }

    [Test]
    public void ContinuousPlanSupportsPauseHoldRetryInterruptSnapshotAndResume()
    {
        var sched = new PatrolSchedule(10, selectDefaultRange: false);
        sched.ToggleDay(2);
        sched.ToggleDay(4);
        sched.ToggleDay(6);
        Assert.AreEqual(3, sched.PlannedTripCount);

        // Start plan -> Day 2
        Assert.IsTrue(sched.StartOrResumePlan(out int d, out bool inPlace));
        Assert.AreEqual(2, d);
        Assert.IsFalse(inPlace);
        Assert.AreEqual(PatrolPlanState.Running, sched.State);
        Assert.AreEqual(PatrolDayStatus.InProgress, sched.GetDay(2).Status);
        Assert.AreEqual(4, sched.NextPlannedDay);

        // Pause and resume in place
        sched.MarkPaused();
        Assert.AreEqual(PatrolPlanState.Paused, sched.State);
        Assert.IsTrue(sched.StartOrResumePlan(out d, out inPlace));
        Assert.AreEqual(2, d);
        Assert.IsTrue(inPlace);
        Assert.AreEqual(PatrolPlanState.Running, sched.State);

        // Hold on save failure -> stays on Day 2
        sched.MarkHeld("save failed");
        Assert.AreEqual(PatrolPlanState.Held, sched.State);
        Assert.AreEqual(2, sched.CurrentDay);
        sched.MarkResumedFromHold();
        Assert.AreEqual(PatrolPlanState.Running, sched.State);

        // Complete Day 2 -> auto-advance to Day 4
        sched.MarkDayCompleted(2, "T-day2", out int next);
        Assert.AreEqual(4, next);
        Assert.AreEqual(PatrolDayStatus.Completed, sched.GetDay(2).Status);
        Assert.AreEqual(1, sched.GetDay(2).completedTrips);
        Assert.AreEqual(1, sched.CompletedInCurrentPlan);
        Assert.AreEqual(2, sched.RemainingInCurrentPlan);
        Assert.AreEqual(PatrolDayStatus.InProgress, sched.GetDay(4).Status);

        // Interrupt mid Day 4, serialize snapshot, and reload
        sched.InterruptCurrent(18.5, "user ended");
        Assert.AreEqual(PatrolPlanState.Interrupted, sched.State);
        Assert.AreEqual(PatrolDayStatus.Interrupted, sched.GetDay(4).Status);

        var snap = sched.ToSnapshot();
        var reloaded = new PatrolSchedule(10, false);
        reloaded.LoadSnapshot(snap, 10);
        Assert.AreEqual(PatrolPlanState.Interrupted, reloaded.State);
        Assert.AreEqual(PatrolDayStatus.Completed, reloaded.GetDay(2).Status);
        Assert.AreEqual(PatrolDayStatus.Interrupted, reloaded.GetDay(4).Status);

        // Resume interrupted plan -> resumes at Day 4, then Day 6, then Finished
        Assert.IsTrue(reloaded.StartOrResumePlan(out d, out inPlace));
        Assert.AreEqual(4, d);
        Assert.IsFalse(inPlace);
        reloaded.MarkDayCompleted(4, "T-day4", out next);
        Assert.AreEqual(6, next);
        reloaded.MarkDayCompleted(6, "T-day6", out next);
        Assert.AreEqual(0, next);
        Assert.AreEqual(PatrolPlanState.Finished, reloaded.State);
        Assert.AreEqual(3, reloaded.CompletedInCurrentPlan);
        Assert.AreEqual(0, reloaded.RemainingInCurrentPlan);
    }

    [Test]
    public void SingleDayRerunPreservesHistoryAndDoesNotAutoAdvance()
    {
        var sched = new PatrolSchedule(5, selectDefaultRange: true);
        sched.StartOrResumePlan(out _, out _);
        sched.MarkDayCompleted(2, "T-first", out _);
        sched.InterruptCurrent();

        Assert.IsTrue(sched.BeginSingleDayRerun(2));
        Assert.IsTrue(sched.ActiveSingleRerun);
        Assert.AreEqual(PatrolPlanState.Running, sched.State);

        sched.MarkDayCompleted(2, "T-rerun", out int next);
        Assert.AreEqual(0, next, "Single-day rerun must not auto-advance to day 3");
        Assert.IsFalse(sched.ActiveSingleRerun);
        Assert.AreEqual(2, sched.GetDay(2).completedTrips);
        Assert.AreEqual("T-rerun", sched.GetDay(2).lastTaskId);
    }

    [Test]
    public void ShorteningReportsOutOfRangeDaysBeforeTruncating()
    {
        var sched = new PatrolSchedule(30, selectDefaultRange: true);
        var outOfRange = sched.FindOutOfRangeDays(15);
        Assert.AreEqual(15, outOfRange.Count);
        Assert.AreEqual(16, outOfRange[0].day);
        Assert.AreEqual(30, outOfRange[outOfRange.Count - 1].day);

        sched.TruncateToDays(15);
        Assert.AreEqual(15, sched.TotalDays);
        Assert.AreEqual(14, sched.PlannedTripCount);
    }

    [Test]
    public void ExperimentCatalogSavesReloadsAndDiscoversLegacyRecords()
    {
        string tempRoot = Path.Combine(Application.dataPath, "../LocalData/MergeChecks/UI04Catalog_" + Guid.NewGuid().ToString("N"));
        string expDir = Path.Combine(tempRoot, "Experiments");
        string patrolDir = Path.Combine(tempRoot, "Patrol");
        string manualDir = Path.Combine(tempRoot, "Manual");
        try
        {
            var sched = new PatrolSchedule(15, true);
            sched.SelectRange(2, 10);
            var rec = new ExperimentRecord
            {
                experimentId = "EXP-TEST-001",
                name = "15天自定义测试",
                scheme = "fixed",
                totalDays = 15,
                patrolRoot = patrolDir,
                lastDay = 4,
                schedule = sched.ToSnapshot()
            };
            ExperimentCatalog.Save(expDir, rec);
            var loaded = ExperimentCatalog.Load(expDir, "EXP-TEST-001");
            Assert.IsNotNull(loaded);
            Assert.AreEqual("15天自定义测试", loaded.name);
            Assert.AreEqual(15, loaded.totalDays);
            Assert.AreEqual(4, loaded.lastDay);

            // Create a simulated legacy inspection folder with 1 completed task + 2 CSV rows
            string legacyId = "LEGACY-UI03";
            Directory.CreateDirectory(Path.Combine(patrolDir, "tasks"));
            File.WriteAllText(Path.Combine(patrolDir, "tasks", "T001.json"),
                JsonUtility.ToJson(new PatrolTaskRecord { taskId = "T001", experiment = legacyId, day = 3, confirmed = 2 }));
            string legacyInsp = Path.Combine(patrolDir, "Inspection", "exp-" + legacyId);
            Directory.CreateDirectory(legacyInsp);
            File.WriteAllLines(Path.Combine(legacyInsp, "observations.csv"), new[] { "id,day", "o1,2026-01-02", "o2,2026-01-03" });

            var list = ExperimentCatalog.ListAll(expDir, patrolDir, manualDir);
            Assert.IsTrue(list.Any(x => x.experimentId == "EXP-TEST-001" && !x.isLegacyDiscovered));
            var legacy = list.FirstOrDefault(x => x.experimentId == legacyId);
            Assert.IsNotNull(legacy);
            Assert.IsTrue(legacy.isLegacyDiscovered);
            Assert.AreEqual(1, legacy.completedTrips);
            Assert.AreEqual(2, legacy.observationCount);

            // Delete saved experiment config: block when active, succeed when inactive
            Assert.IsFalse(ExperimentCatalog.Delete(expDir, "EXP-TEST-001", "EXP-TEST-001", out _));
            Assert.IsTrue(ExperimentCatalog.Delete(expDir, "EXP-TEST-001", "OTHER-EXP", out _));
            Assert.IsNull(ExperimentCatalog.Load(expDir, "EXP-TEST-001"));

            // Saved manual config list & safe delete
            Directory.CreateDirectory(manualDir);
            string c01Path = Path.Combine(manualDir, "C01-20261229-100000-001-abc123.json");
            File.WriteAllText(c01Path, "{\"experiment\":\"C01-20261229-100000-001-abc123\",\"items\":[{\"id\":\"M001\",\"type\":\"裂缝\",\"wall\":\"右墙\",\"metres\":18,\"heightOrX\":3.2,\"firstDay\":2}]}");
            string csvPath = Path.Combine(manualDir, "observations.csv");
            File.WriteAllText(csvPath, "a,b\n1,2\n");
            var manuals = ExperimentCatalog.ListManualConfigs(manualDir);
            Assert.AreEqual(1, manuals.Count);
            Assert.AreEqual(1, manuals[0].itemCount);
            // Refuse active locked config and non-C01 files
            Assert.IsFalse(ExperimentCatalog.DeleteManualConfig(manualDir, c01Path, c01Path, out _));
            Assert.IsFalse(ExperimentCatalog.DeleteManualConfig(manualDir, csvPath, "", out _));
            // Delete inactive C01 config cleanly
            Assert.IsTrue(ExperimentCatalog.DeleteManualConfig(manualDir, c01Path, "", out _));
            Assert.IsFalse(File.Exists(c01Path));
            Assert.IsTrue(File.Exists(csvPath));
        }
        finally
        {
            if (Directory.Exists(tempRoot)) Directory.Delete(tempRoot, true);
        }
    }

    [Test]
    public void SiteEvolutionSupportsDynamic1To30DayHorizonsConsistently()
    {
        var d3 = SiteEvolution.SolveDetailed(0, 16, 3.2f, 0, false, 1f, false, planDays: 3);
        var d15 = SiteEvolution.SolveDetailed(0, 16, 3.2f, 0, false, 1f, false, planDays: 15);
        var d30 = SiteEvolution.SolveDetailed(0, 16, 3.2f, 0, false, 1f, false, planDays: 30);

        Assert.GreaterOrEqual(d3.keys[d3.keys.Length - 1].second, 3 * ReplayGrowth.Day - 1);
        Assert.GreaterOrEqual(d15.keys[d15.keys.Length - 1].second, 15 * ReplayGrowth.Day - 1);
        Assert.GreaterOrEqual(d30.keys[d30.keys.Length - 1].second, 30 * ReplayGrowth.Day - 1);
        Assert.AreEqual(ReplayGrowth.At(d3.keys, ReplayGrowth.Day), ReplayGrowth.At(d15.keys, ReplayGrowth.Day), 1e-6f);
        Assert.AreEqual(ReplayGrowth.At(d15.keys, 10 * ReplayGrowth.Day), ReplayGrowth.At(d30.keys, 10 * ReplayGrowth.Day), 1e-6f);
    }
}
