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

    static void CheckEvaluation(string path, int expected)
    {
        // The first five columns contain generated IDs, dates and result codes, never free text.
        var results=File.ReadLines(path).Skip(1).Select(line=>line.Split(',')[4].Trim('"')).ToArray();
        Assert(results.Count(s=>s=="not_run")==1 && results.Count(s=>s=="hit")==expected &&
            results.Length==expected+1, "Exact fixture hit count, no misses or false positives");
    }

    public static void VerifySaved(string root)
    {
        var file=Directory.GetFiles(Path.Combine(root,"Inspection"),"evaluation.csv",SearchOption.AllDirectories)
            .OrderByDescending(File.GetLastWriteTimeUtc).First();
        CheckEvaluation(file,86);
        var experiment=Path.GetFileName(Path.GetDirectoryName(file)).Substring(4);
        var archive=new PatrolArchive(experiment);
        archive.Restore(root,null);
        Assert(archive.Rows.Count==86 && archive.Rows.All(o=>o.confirmed),"86 confirmed observations after reload");
        Assert(archive.Rows.Select(o=>o.archive).Distinct().Count()==3,"Three stable archives after reload");
        var tasks=Directory.GetFiles(Path.Combine(root,"tasks"),"T*.json")
            .Select(p=>JsonUtility.FromJson<PatrolTaskRecord>(File.ReadAllText(p)))
            .Where(t=>t.experiment==experiment).ToArray();
        Assert(tasks.Length==29 && tasks.Sum(t=>t.confirmed)==86 &&
            tasks.All(t=>File.ReadAllLines(Path.Combine(root,"announcements",t.taskId+".jsonl"))
                .Last().Contains("patrol_completed")), "29 completed tasks and persisted announcement logs");
        Debug.Log("STANDARD30_RELOAD_OK "+experiment);
    }

    static void CheckMonth(ThreeDayReplay replay,InspectionRig rig,string root)
    {
        string dir=Path.Combine(root,"Evolution");
        Directory.CreateDirectory(dir);
        var tex=new Texture2D(320,320,TextureFormat.RGB24,false);
        var active=RenderTexture.active;
        var lines=new System.Collections.Generic.List<string>{"hour,C001,CL001_scale,CL001_edges,W001_scale"};
        float prev=-1,wet=0;
        try
        {
            for(int i=0;i<=30;i++)
            {
                int t=Math.Min(i*ReplayGrowth.Day,ThreeDayReplay.EndTime);
                replay.Seek(t);
                var v=replay.Bridge.CrackLabView;
                float w=replay.water.enabled?replay.water.transform.localScale.x:0;
                Assert(replay.VisibleFraction>prev && (i<2?w==0:w>wet),"Daily growth "+i);
                wet=w;
                prev=replay.VisibleFraction;
                lines.Add(FormattableString.Invariant($"{t/3600.0:F5},{prev:R},{v.transform.localScale.x:R},{v.DisplayedEdges},{w:R}"));
                if(i==0 || i==30) continue;
                foreach(int z in new[]{16,22,30})
                {
                    replay.Seek(t+z/InspectionRig.Speed);
                    var cam=rig.Feed(2);
                    cam.Render();
                    RenderTexture.active=cam.targetTexture;
                    tex.ReadPixels(new Rect(320,110,320,320),0,0);
                    tex.Apply();
                    File.WriteAllBytes(Path.Combine(dir,$"d{i+1}-{z}.png"),tex.EncodeToPNG());
                }
            }
            File.WriteAllLines(Path.Combine(dir,"growth.csv"),lines);
            replay.Seek(ReplayGrowth.Day);
            Assert(!replay.water.enabled,"Month rewind");
            Debug.Log("MONTH_CURVE_OK");
        }
        finally { RenderTexture.active=active; UnityEngine.Object.Destroy(tex); }
    }

    public static bool Tick(ThreeDayReplay replay)
    {
        if(RandomMonth.Active) return RandomMonthCheck.Tick(replay);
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
            if(ThreeDayReplay.Long) CheckMonth(replay,rig,ai.Root);
            if(Array.IndexOf(Environment.GetCommandLineArgs(),"-probeFrames")>=0)
            {
                string dir=Path.Combine(ai.Root,"probe");
                Directory.CreateDirectory(dir);
                var tex=new Texture2D(960,540,TextureFormat.RGB24,false);
                var old=RenderTexture.active;
                for(int day=2;day<=3;day++)
                for(int i=0;i<=96;i++)
                {
                    replay.Seek((day-1)*ReplayGrowth.Day+i*.5/InspectionRig.Speed);
                    var cam=rig.Feed(2);
                    cam.Render();
                    RenderTexture.active=cam.targetTexture;
                    tex.ReadPixels(new Rect(0,0,960,540),0,0);
                    tex.Apply();
                    File.WriteAllBytes(Path.Combine(dir,$"d{day}-{i}.png"),tex.EncodeToPNG());
                }
                RenderTexture.active=old;
                UnityEngine.Object.Destroy(tex);
                rig.Leave();
                Debug.Log("PROBE_OK");
                return true;
            }
            Assert(rig.Vehicle.State != null && rig.Vehicle.State.Position == 0 && rig.Vehicle.State.Stopped,
                "B Vehicle initialized at Day 2 departure");
            ai.Begin();
            replay.ResumePatrol();
            stage = 1;
            return false;
        }

        if (ai.Failure != null || Time.realtimeSinceStartupAsDouble - start > (ThreeDayReplay.Long?10800:ThreeDayReplay.Soak?3600:PatrolDetection.Joint?1200:480))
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
        Assert(ai.Today >= 1, $"Day {replay.Day} has saved observations ({ai.Today})");

        Debug.Log($"DAY {replay.Day} saved={ai.Today} frames={sample.frame} time={Time.realtimeSinceStartupAsDouble-start:F1}");
        if (replay.Day < (ThreeDayReplay.Soak ? 30 : 3))
        {
            stage++;
            replay.Seek(replay.Day * ReplayGrowth.Day);
            replay.ResumePatrol();
            return false;
        }

        // Verify B's Archive received real Inference observations across Day 2 and Day 3 with C07 lengths & PNGs.
        var store = bridge.InspectionStore;
        Assert(store != null, "B Archive initialized");
        var rows = store.All();
        Assert(rows.Count >= 2, $"B Archive persisted {rows.Count} image observations");
        var multiDayGroup = rows.Where(r => r.source == Source.Inference && r.lengthMm.HasValue && !string.IsNullOrEmpty(r.archive))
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

        CheckEvaluation(evalCsv,ThreeDayReplay.Soak?86:5);
        Assert(rows.Count==(ThreeDayReplay.Soak?86:5), "Expected number of observations");
        Assert(ai.Archive.Rows.All(o=>o.confirmed), "Every stop has stationary confirmation");
        if(PatrolDetection.Calibrated)
        {
            int last=ThreeDayReplay.Soak?30:3;
            for(int day=2; day<=last; day++)
            {
                var today=ai.Archive.Rows.Where(o=>o.day==day && o.method=="ttd-sim");
                Assert(today.Count(o=>o.label=="crack" && Mathf.Abs(o.point.z-22)<1.5f)==1,
                    $"Day {day} dynamic crack from segmentation");
                if(day>=3)
                    Assert(today.Count(o=>o.label=="seepage" && Mathf.Abs(o.point.z-30)<1.5f)==1,
                        $"Day {day} seepage from segmentation");
            }
        }
        Assert(ai.Announcements.Logged.Wait(3000), "Announcement log flushed");
        rig.Leave();
        if(ThreeDayReplay.Long) VerifySaved(ai.Root);
        Debug.Log("UNIFIED_ABC_OK " + exportDir);
        return true;
    }
}
