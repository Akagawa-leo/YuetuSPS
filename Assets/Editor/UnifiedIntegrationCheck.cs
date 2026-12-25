using System;
using System.IO;
using System.Linq;
using UnityEngine;
using Yuetu.Inspection;

/// <summary>
/// End-to-end Stage-1 unified check verifying A + B + C running inside one main Unity workflow:
/// - A: CrackLab V3.1 evolution synced to shared SimulationScheduler clock + human-only annotation projection.
/// - B: InspectionVehicle + Trip driving the cart, Archive saving real YOLO stops, ComparisonPanel loading
///      two-day real photos, and Report.Export writing observations.csv, evaluation.csv, and summary.csv.
/// - C: ThreeDayReplay, InspectionRig 3-camera clean feeds, PatrolDetection real YOLO, PatrolArchive,
///      CrackLength measurement, and AnnouncementBus.
/// </summary>
public static class UnifiedIntegrationCheck
{
    static int stage;
    static double start;

    static void Assert(bool ok, string label)
    {
        if (!ok) throw new Exception("UNIFIED FAIL: " + label);
        Debug.Log("UNIFIED PASS: " + label);
    }

    public static bool Tick(ThreeDayReplay replay)
    {
        var rig = replay.Rig;
        var ai = rig.Detector;
        var bridge = replay.Bridge;

        if (stage == 0)
        {
            start = Time.realtimeSinceStartupAsDouble;
            Assert(bridge != null, "UnifiedPatrolBridge attached");
            Assert(rig.Vehicle != null, "B InspectionVehicle drives InspectionRig");
            Assert(bridge.CrackLabView != null && bridge.CrackLabEnabled, "A CrackLab V3.1 active on shared clock");

            // Verify A's CrackLab V3.1 evolution follows the shared 3-day clock deterministically.
            replay.Seek(0);
            int e1 = bridge.CrackLabView.DisplayedEdges;
            replay.Seek(ReplayGrowth.Day);
            int e2 = bridge.CrackLabView.DisplayedEdges;
            replay.Seek(2 * ReplayGrowth.Day);
            int e3 = bridge.CrackLabView.DisplayedEdges;
            Assert(e1 == 0 && e2 > 0 && e3 >= e2, $"A CrackLab edges grew with clock ({e1} -> {e2} -> {e3})");
            replay.Seek(0);
            Assert(bridge.CrackLabView.DisplayedEdges == 0, "A CrackLab rewind consistent");

            // Verify A's human-only OperatorAnnotations projection works without touching camera RenderTextures.
            replay.Show(2, 0);
            var mf = replay.crack.GetComponent<MeshFilter>();
            var b = mf.sharedMesh.bounds;
            var tr = mf.transform;
            var corners = new[] {
                tr.TransformPoint(b.min.x, b.min.y, b.center.z),
                tr.TransformPoint(b.max.x, b.min.y, b.center.z),
                tr.TransformPoint(b.max.x, b.max.y, b.center.z),
                tr.TransformPoint(b.min.x, b.max.y, b.center.z)
            };
            Assert(OperatorAnnotations.TryProject(replay.lens, corners, new Rect(0, 0, 1, 1), out var projected) &&
                   projected.width > 0.01f && projected.height > 0.01f, "A OperatorAnnotations projects C001 cleanly");
            bridge.ShowAnnotations = true;

            // Start unified patrol on Day 2 (B vehicle + C real YOLO + C08 announcements + B Archive).
            rig.Enter();
            Assert(rig.Vehicle.State != null && rig.Vehicle.State.Position == 0 && rig.Vehicle.State.Stopped,
                "B Vehicle initialized at Day 2 departure");
            ai.Begin();
            replay.ResumePatrol();
            stage = 1;
            return false;
        }

        if (ai.Failure != null || Time.realtimeSinceStartupAsDouble - start > 240)
            throw new Exception("UNIFIED timeout/error: " + ai.Failure);
        if (ai.Held) throw new Exception("UNIFIED unexpected hold");
        if (ai.Saving)
        {
            Assert(rig.Vehicle.State.Stopped && !replay.Playing, "B Vehicle stopped during auto-stop");
            return false;
        }

        replay.Advance(1);
        var sample = ai.Latest;
        if (sample == null || sample.seconds != (replay.Day - 1) * ReplayGrowth.Day + InspectionRig.Duration)
            return false;

        Assert(rig.Vehicle.State.Finished && rig.Vehicle.State.Position == 0 && rig.Vehicle.State.Direction == 0,
            $"B Vehicle completed Day {replay.Day} round trip");
        Assert(ai.Today >= 1, $"Day {replay.Day} recorded at least one real YOLO stop ({ai.Today})");

        if (stage == 1)
        {
            stage = 2;
            replay.Seek(2 * ReplayGrowth.Day);
            replay.ResumePatrol();
            return false;
        }

        // Verify B's Archive received real Inference observations across Day 2 and Day 3 with C07 lengths & PNGs.
        var store = bridge.InspectionStore;
        Assert(store != null, "B Archive initialized");
        var rows = store.All();
        Assert(rows.Count >= 2, $"B Archive persisted {rows.Count} real YOLO observations");
        var multiDayGroup = rows.Where(r => r.source == Source.Inference && !string.IsNullOrEmpty(r.archive))
            .GroupBy(r => r.archive)
            .FirstOrDefault(g => g.Any(r => r.day == UnifiedPatrolBridge.VirtualDay(2)) &&
                                 g.Any(r => r.day == UnifiedPatrolBridge.VirtualDay(3)));
        Assert(multiDayGroup != null, "B Archive shares one archive ID across Day 2 and Day 3");
        foreach (var r in multiDayGroup)
        {
            Assert(File.Exists(store.Photo(r.id)), "B Archive photo exists for " + r.day);
            Assert(r.lengthMm.HasValue && r.lengthMm.Value > 0, $"B Archive carries C07 lengthMm ({r.lengthMm}) on {r.day}");
        }

        // Verify B's ComparisonPanel loads both days' real photos inside Unity.
        bridge.OpenArchiveComparison();
        Assert(bridge.ArchiveComparison != null && bridge.ArchiveComparison.visible, "B ComparisonPanel opened");
        Assert(bridge.ArchiveComparison.HasImage(0) && bridge.ArchiveComparison.HasImage(1),
            "B ComparisonPanel loaded both Day 2 and Day 3 real photos");
        Debug.Log("UNIFIED B ComparisonPanel message: " + bridge.ArchiveComparison.LastMessage);
        bridge.CloseArchiveComparison();

        // Verify B's Report.Export generated observations.csv, evaluation.csv, and summary.csv.
        string exportDir = bridge.ExportInspectionReports();
        string obsCsv = Path.Combine(exportDir, "observations.csv");
        string evalCsv = Path.Combine(exportDir, "evaluation.csv");
        string sumCsv = Path.Combine(exportDir, "summary.csv");
        Assert(File.Exists(obsCsv) && File.Exists(evalCsv) && File.Exists(sumCsv), "B exported all three CSV reports");
        string evalText = File.ReadAllText(evalCsv);
        string sumText = File.ReadAllText(sumCsv);
        Assert(evalText.Contains("not_run") && evalText.Contains("hit"),
            "evaluation.csv contains Day 1 not_run and real hit rows");
        Assert(sumText.Contains("2026-01-01") && sumText.Contains("2026-01-02") && sumText.Contains("2026-01-03"),
            "summary.csv covers all three virtual days");

        rig.Leave();
        Debug.Log("UNIFIED_ABC_OK " + exportDir);
        return true;
    }
}
