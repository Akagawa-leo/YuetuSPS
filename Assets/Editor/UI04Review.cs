using System;
using System.Collections;
using System.IO;
using System.Linq;
using UnityEditor;
using UnityEngine;

// Interactive editor verification & screenshot capture for UI04.
// Run via: -executeMethod UI04Review.Run -ui04Review -jointV2 -patrolRoot <isolatedDir>
public static class UI04Review
{
    const string Gate = "UI04.Capture";
    static bool Requested => Array.IndexOf(Environment.GetCommandLineArgs(), "-ui04Review") >= 0;
    static bool LivePatrol => Array.IndexOf(Environment.GetCommandLineArgs(), "-ui04Live") >= 0;
    static string Output => Path.GetFullPath(Path.Combine(Application.dataPath, "../LocalData/UI04"));

    public static void Run()
    {
        if (Application.isBatchMode || !Requested)
            throw new InvalidOperationException("Use an interactive editor with -ui04Review.");
        SessionState.SetBool(Gate, true);
        Directory.CreateDirectory(Output);
        ReplaySetup.Launch();
    }

    [InitializeOnLoadMethod]
    static void OnLoad()
    {
        if (!Requested) return;
        EditorApplication.playModeStateChanged += state =>
        {
            if (state != PlayModeStateChange.EnteredPlayMode || !SessionState.GetBool(Gate, false)) return;
            SessionState.SetBool(Gate, false);
            var replay = UnityEngine.Object.FindAnyObjectByType<ThreeDayReplay>();
            Application.runInBackground = true;
            replay.StartCoroutine(Verify(replay));
        };
    }

    static void Check(bool condition, string label)
    {
        if (!condition)
        {
            Debug.LogError("UI04_FAIL: " + label);
            EditorApplication.Exit(2);
            throw new InvalidOperationException("UI04_FAIL: " + label);
        }
        Debug.Log("UI04_PASS: " + label);
    }

    static IEnumerator Capture(string name)
    {
        yield return new WaitForSecondsRealtime(0.45f);
        yield return new WaitForEndOfFrame();
        var image = ScreenCapture.CaptureScreenshotAsTexture();
        File.WriteAllBytes(Path.Combine(Output, name + ".png"), image.EncodeToPNG());
        Debug.Log($"UI04_SCREEN {name} {image.width}x{image.height}");
        UnityEngine.Object.Destroy(image);
    }

    static IEnumerator Verify(ThreeDayReplay replay)
    {
        yield return null;
        var game = EditorWindow.GetWindow(Type.GetType("UnityEditor.GameView,UnityEditor"));
        if (game) game.Focus();
        yield return new WaitForSecondsRealtime(0.8f);

        var placement = replay.GetComponent<WallPlacement>();
        var rig = replay.Rig;
        var ai = rig.Detector;
        var bridge = replay.Bridge;

        // 1. UI04.1 Unified startup defaults to 30-day fixed scheme (29 default patrol trips).
        Check(replay.TotalDays == 30 && replay.Month == null, "Default startup is 30-day fixed scheme");
            Check(replay.Schedule.PlannedTripCount == 29, "30 simulated days -> 29 default patrol trips");
            Check(replay.Schedule.GetDay(1).Status == PatrolDayStatus.EvolutionOnly, "Day 1 defaults to EvolutionOnly");
            Check(!replay.ApplyFixedExperiment(35), "Rejects >30 days (deferred to UI07.3)");
            yield return Capture("01-Home-30DayFixed");

            // 2. Experiment switcher view screenshot.
            replay.OpenConsoleView(ThreeDayReplay.ConsoleView.Experiment);
            yield return Capture("02-Experiment-Switcher");

            // 3. UI04.3 Patrol calendar: Days 2..16 = 15 trips vs 15 simulated days.
            replay.OpenConsoleView(ThreeDayReplay.ConsoleView.Schedule);
            Check(replay.Schedule.SelectRange(2, 16) && replay.Schedule.PlannedTripCount == 15,
                "Days 2..16 range yields exactly 15 patrol trips");
            yield return Capture("03-Calendar-15Trips");
            replay.CloseConsoleSubView();

            // 4. UI04.2 Shortening out-of-range warning (no silent deletion) & unsaved switch guard.
            placement.Select(false, 20);
            Check(placement.Coordinates(WallPlacement.Surface.Right, "18", "3.2"), "Added Day 20 manual draft crack M001");
            bool shortenedNow = replay.RequestChangeTotalDays(15, out var impact);
            Check(!shortenedNow && replay.HasPendingShorten && impact != null, "Shortening 30->15 triggers warning modal");
            Check(impact.outOfRangeManualDrafts.Count == 1 && impact.outOfRangeDays.Count >= 1,
                "Warning lists both out-of-range defect (M001) and out-of-range patrol day (Day 16)");
            yield return Capture("04-Shorten-Warning");

            // Cancel shorten preserves everything.
            replay.CancelShorten();
            Check(replay.TotalDays == 30 && placement.Count == 1 && placement.Items[0].firstDay == 20,
                "Cancel shorten preserves 30 days and Day 20 draft");

            // Switching scheme with unsaved draft triggers confirmation modal.
            Check(!replay.ApplyFixedExperiment(3, "3天快速演示"), "Unsaved draft blocks silent scheme switch");
            Check(replay.HasPendingUnsavedSwitch, "Unsaved switch confirmation shown");
            yield return Capture("05-Unsaved-Switch-Guard");
            replay.CancelPendingSwitch();

            // Confirm shorten to 15 simulated days (clamping M001 draft to Day 15).
            replay.RequestChangeTotalDays(15, out _);
            replay.ConfirmShorten(clampDraftsToLastDay: true);
            Check(replay.TotalDays == 15 && replay.PlanEndTime == 15 * ReplayGrowth.Day - 1, "Shortened to 15 simulated days");
            Check(placement.Items[0].firstDay == 15, "M001 clamped to Day 15 by explicit user choice");
            replay.Seek(ReplayPlan.Start(14));
            Check(!placement.Items[0].graphic.activeSelf, "M001 hidden on Day 14");
            replay.Seek(ReplayPlan.Start(15));
            Check(placement.Items[0].graphic.activeSelf, "M001 visible on Day 15");
            replay.Schedule.SelectDefaultAll();
            Check(replay.Schedule.PlannedTripCount == 14, "15 simulated days default to 14 patrol trips");

            // Check 1-day experiment: Day 1 evolution-only -> 0 trips & W001 out of range.
            Check(replay.ApplyFixedExperiment(1, "1天测试", forceDiscardUnsaved: true), "Switched to 1-day fixed experiment");
            Check(replay.TotalDays == 1 && replay.Schedule.IsSingleDayNoPatrol && replay.Schedule.PlannedTripCount == 0,
                "1-day experiment explicitly reports 0 default trips");
            replay.Seek(replay.PlanEndTime);
            Check(!replay.water.enabled, "W001 does not appear within 1-day horizon");

            // 5. UI04.1 3-day quick demo & Random 15-day scheme (only on explicit user choice).
            Check(replay.ApplyFixedExperiment(3, "3天快速演示", forceDiscardUnsaved: true), "Switched to 3-day quick demo");
            replay.Show(1, 0);
            Check(!replay.water.enabled, "3-day demo Day 1 W001 hidden");
            replay.Show(3, 1);
            Check(replay.water.enabled && replay.Bridge.CrackLabEnabled, "3-day demo Day 3 W001 & CL-001 visible");

            Check(replay.ApplyRandomExperiment(15, 82631, 12, "随机15天方案", forceDiscardUnsaved: true),
                "Generated explicit 15-day random scheme");
            Check(replay.Month != null && replay.Month.sites.Count == 12 && replay.TotalDays == 15,
                "Random 15-day scheme active with 12 sites");
            replay.Show(1, 2);
            replay.Show(15, 2);
            yield return Capture("06-Random-15Day");

            // 6. UI04.5 Advanced Lab (Full Tunnel Solver) isolated & clean return to previous scheme.
            Check(replay.ApplyFixedExperiment(30, "固定方案 · 30天验收", forceDiscardUnsaved: true),
                "Returned to 30-day fixed scheme");
            string exp30Id = replay.ExperimentId;
            replay.Seek(ReplayPlan.Start(5));
            replay.EnterAdvancedFullTunnel();
            var solver = UnityEngine.Object.FindAnyObjectByType<FullTunnelLodBridge>();
            float solverDeadline = Time.realtimeSinceStartup + 20f;
            while (solver && !solver.Ready && Time.realtimeSinceStartup < solverDeadline) yield return null;
            Check(bridge.FullTunnelActive && solver && solver.Ready, "Advanced FullTunnel started cleanly");
            yield return Capture("07-Advanced-FullTunnel");
            replay.CloseAdvancedFullTunnel();
            yield return null;
            yield return null;
            Check(!bridge.FullTunnelActive && replay.ExperimentId == exp30Id && replay.Day == 5,
                "Closing Advanced Lab restored exact prior scheme and day");

            // 7. UI04.2 Arbitrary two-day simulation comparison + zero side effects during review/scrub/compare.
            int filesBefore = Directory.Exists(ai.Root)
                ? Directory.GetFiles(ai.Root, "*", SearchOption.AllDirectories).Length : 0;
            rig.Enter();
            float waitReady = Time.realtimeSinceStartup + 45f;
            while (ai.Latest == null && Time.realtimeSinceStartup < waitReady) yield return null;
            Check(ai.Latest != null, "Patrol detector initialized");

            rig.ViewDayForReview(5);
            rig.Scrub(16f / InspectionRig.Speed);
            Check(Mathf.Abs(rig.Metres - 16f) < 0.2f && !replay.Playing, "Review day switch + scrub pauses cleanly");

            Check(rig.Compare(2, 2, 15), "Arbitrary simulation compare Day 2 vs Day 15 succeeded");
            Check(rig.CompareDayA == 2 && rig.CompareDayB == 15 && rig.Comparing, "Compare tracks arbitrary Day 2 vs Day 15");
            yield return Capture("08-SimCompare-Day2vs15");
            rig.Back();
            Check(!rig.Comparing, "Esc/Back exits simulation comparison");
            Check(ai.StopCount == 0 && ai.Archive.Rows.Count == 0, "Review/scrub/compare wrote 0 observations");
            int filesAfterReview = Directory.Exists(ai.Root)
                ? Directory.GetFiles(ai.Root, "*", SearchOption.AllDirectories).Length : 0;
            Check(filesAfterReview == filesBefore, "Review/scrub/compare created 0 files on disk");

            // 8. UI04.3 & UI04.4 Live continuous multi-day patrol + pause/resume + hold/retry + cross-day dedup reset + reopen.
            replay.Schedule.SelectRange(2, 3);
            Check(replay.Schedule.PlannedTripCount == 2, "Selected continuous Days 2..3 (2 trips)");
            rig.SelectModule(InspectionRig.Module.Plan);
            yield return Capture("09-Patrol-Calendar");
            rig.SelectModule(InspectionRig.Module.Drive);
            yield return Capture("10-Patrol-PlanControl");

            if (LivePatrol)
            {
                Check(rig.StartOrResumeScheduledPlan(), "Started continuous planned patrol (Days 2..3)");
                Check(replay.Day == 2 && replay.Schedule.State == PatrolPlanState.Running, "Plan running on Day 2");

                // Pause mid-Day-2, verify paused state, then resume in place.
                bool testedPause = false;
                bool injectedFault = false;
                bool sawHold = false;
                float deadline = Time.realtimeSinceStartup + 280f;
                while (Time.realtimeSinceStartup < deadline && replay.Schedule.State != PatrolPlanState.Finished)
                {
                    if (!testedPause && replay.Day == 2 && rig.Metres >= 6f && !ai.Saving && replay.Playing)
                    {
                        testedPause = true;
                        rig.PauseScheduledPlan();
                        Check(replay.Schedule.State == PatrolPlanState.Paused && !replay.Playing, "Paused mid-Day-2");
                        yield return new WaitForSecondsRealtime(0.4f);
                        Check(rig.StartOrResumeScheduledPlan(), "Resumed Day 2 in place");
                        Check(replay.Schedule.State == PatrolPlanState.Running && rig.Metres >= 5.5f, "Resumed from paused position");
                    }
                    // Inject 2 write failures once on Day 2 to verify save-failure hold + retry!
                    if (!injectedFault && replay.Day == 2 && rig.Metres >= 12f && !ai.Saving)
                    {
                        injectedFault = true;
                        ai.TestWriteFailures = 2;
                    }
                    if (ai.Held)
                    {
                        sawHold = true;
                        Check(replay.Schedule.State == PatrolPlanState.Held && replay.Day == 2,
                            "Save failure held on Day 2 without skipping to Day 3");
                        ai.RetryHeld();
                        yield return new WaitForSecondsRealtime(0.3f);
                    }
                    yield return null;
                }

                Check(testedPause, "Mid-route pause & resume executed");
                Check(sawHold, "Save-failure hold & manual retry executed");
                Check(replay.Schedule.State == PatrolPlanState.Finished, "Continuous Days 2..3 plan finished");
                Check(replay.Schedule.GetDay(2).Status == PatrolDayStatus.Completed &&
                      replay.Schedule.GetDay(3).Status == PatrolDayStatus.Completed,
                    "Both Day 2 and Day 3 marked Completed after commit");
                int day2Obs = ai.Archive.Rows.Count(r => r.day == 2 && r.confirmed);
                int day3Obs = ai.Archive.Rows.Count(r => r.day == 3 && r.confirmed);
                Check(day2Obs >= 2 && day3Obs >= 3, $"Cross-day dedup reset verified (day2={day2Obs}, day3={day3Obs})");

                // Interrupt a Day 4..5 plan, leave patrol, switch away, and reopen saved experiment!
                replay.Schedule.SelectRange(4, 5);
                Check(rig.StartOrResumeScheduledPlan(), "Started Days 4..5 plan");
                float waitMove = Time.realtimeSinceStartup + 20f;
                while (rig.Metres < 3f && Time.realtimeSinceStartup < waitMove) yield return null;
                rig.EndScheduledPlan();
                Check(replay.Schedule.State == PatrolPlanState.Interrupted &&
                      replay.Schedule.GetDay(4).Status == PatrolDayStatus.Interrupted,
                    "Ending plan marks Day 4 Interrupted and preserves completed Days 2..3");
                rig.Leave();

                // Switch to 3-day demo, then reopen saved 30-day experiment from ExperimentCatalog!
                Check(replay.ApplyFixedExperiment(3, "临时演示", forceDiscardUnsaved: true), "Switched away to 3-day demo");
                var savedRec = ExperimentCatalog.Load(replay.ExperimentsDir, exp30Id);
                Check(savedRec != null, "Experiment record persisted on disk");
                Check(replay.ReopenExperiment(savedRec, forceDiscardUnsaved: true), "Reopened saved 30-day experiment");
                Check(replay.TotalDays == 30 && replay.ExperimentId == exp30Id, "Reopened experiment identity & days match");
                Check(replay.Schedule.State == PatrolPlanState.Interrupted &&
                      replay.Schedule.GetDay(2).Status == PatrolDayStatus.Completed &&
                      replay.Schedule.GetDay(3).Status == PatrolDayStatus.Completed &&
                      replay.Schedule.GetDay(4).Status == PatrolDayStatus.Interrupted,
                    "Reopened experiment restored completed days & interrupted resume point");
                Check(ai.Archive.Rows.Count == day2Obs + day3Obs,
                    $"Reopened experiment restored all {ai.Archive.Rows.Count} saved observations");
            }
            else
            {
                rig.Leave();
            }

            Debug.Log("UI04_COMPLETE live=" + LivePatrol);
            EditorApplication.Exit(0);
    }
}
