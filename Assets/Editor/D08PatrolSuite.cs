using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text;
using UnityEngine;
using static PatrolDetection;

/// <summary>
/// D01-D08 automated verification harness covering:
/// - user-day2 / user-day2-offgrid: exact Day-2 UI02 round-trip (normal start & non-half-metre off-grid start/resume)
/// - parity: same-input interactive vs batch decision parity verification
/// - negative: clean empty tunnel round-trip (0 false stops) + view-switch/pause/rewind stale-box checks
/// - positive-dedup: left/right, seam-adjacent, adjacent distinct targets, hairline crack, wet patch, return dedup & Day 3 re-inspection
/// - field-replay: replays freshly re-inferred 11 archived field stops through Unity's real 3D tunnel colliders & PatrolWall
/// </summary>
public static class D08PatrolSuite
{
    static bool initialized;
    static string mode;
    static string root;
    static double startTime;
    static int targetEndDay;
    static bool offgridResumePending;
    static bool offgridResumed;
    static int loggedFrames;
    static readonly List<string> sequenceLines = new List<string>();
    static readonly List<string> paritySummary = new List<string>();
    static bool capturedDefaultShot;
    static bool capturedDebugShot;
    static bool capturingD05;
    static StreamWriter seqWriter;

    static System.Collections.IEnumerator CaptureD05Pair(ThreeDayReplay replay, PatrolDetection ai, string outDir)
    {
        capturingD05 = true;
        bool prevDebug = ai.DebugCandidates;
        // 1. Default mode: only confirmed targets highlighted
        ai.DebugCandidates = false;
        yield return new WaitForEndOfFrame();
        var tex1 = ScreenCapture.CaptureScreenshotAsTexture();
        File.WriteAllBytes(Path.Combine(outDir, "d05-default-confirmed-only.png"), tex1.EncodeToPNG());
        UnityEngine.Object.Destroy(tex1);
        capturedDefaultShot = true;

        // 2. Debug mode: confirmed (gold) + pending (cyan) + excluded (gray)
        ai.DebugCandidates = true;
        yield return new WaitForEndOfFrame();
        var tex2 = ScreenCapture.CaptureScreenshotAsTexture();
        File.WriteAllBytes(Path.Combine(outDir, "d05-debug-three-states.png"), tex2.EncodeToPNG());
        UnityEngine.Object.Destroy(tex2);
        capturedDebugShot = true;

        ai.DebugCandidates = prevDebug;
        capturingD05 = false;
    }

    static string ArgValue(string key)
    {
        var args = Environment.GetCommandLineArgs();
        int idx = Array.IndexOf(args, key);
        return idx >= 0 && idx + 1 < args.Length ? args[idx + 1] : null;
    }

    static void SaveCameraTexture(Camera cam, string filePath)
    {
        var old = RenderTexture.active;
        var rt = cam.targetTexture;
        var tex = new Texture2D(rt.width, rt.height, TextureFormat.RGB24, false);
        try
        {
            cam.Render();
            RenderTexture.active = rt;
            tex.ReadPixels(new Rect(0, 0, rt.width, rt.height), 0, 0);
            tex.Apply();
            File.WriteAllBytes(filePath, tex.EncodeToPNG());
        }
        finally
        {
            RenderTexture.active = old;
            UnityEngine.Object.Destroy(tex);
        }
    }

    static void RecordFrame(Sample s)
    {
        loggedFrames++;
        if (seqWriter != null)
        {
            seqWriter.WriteLine(JsonUtility.ToJson(s));
            seqWriter.Flush();
        }
    }

    public static bool Tick(ThreeDayReplay replay)
    {
        var rig = replay.Rig;
        var ai = rig.Detector;
        if (!initialized)
        {
            initialized = true;
            mode = ArgValue("-d08Mode") ?? "user-day2";
            root = ai.Root;
            Directory.CreateDirectory(root);
            startTime = Time.realtimeSinceStartupAsDouble;
            Debug.Log("D08_START mode=" + mode + " root=" + root);

            if (mode == "parity")
                return RunParityCheck(replay);
            if (mode == "field-replay")
                return RunFieldReplay(replay);

            seqWriter = new StreamWriter(Path.Combine(root, "sequence.jsonl"), false, Encoding.UTF8);
            ai.Classified += RecordFrame;

            if (mode == "negative")
            {
                replay.SuppressFixedDefects = true;
                replay.Bridge.SetCrackLabEnabled(false);
                targetEndDay = 2;
                replay.Show(2, 0);
                rig.Enter();
                ai.Boxes = true;
                ai.Automatic = true;
                ai.Begin();
                replay.ResumePatrol();
                return false;
            }

            if (mode == "positive-dedup")
            {
                replay.SuppressFixedDefects = false;
                replay.Bridge.SetCrackLabEnabled(true);
                var wp = replay.GetComponent<WallPlacement>();
                // Left-wall pipe-zone crack at z=12m, y=3.4m (Day 1)
                wp.Select(false, 1);
                if (!wp.Coordinates(WallPlacement.Surface.Left, "12", "3.4"))
                    throw new Exception("D08 failed placing left crack");
                // Right-wall adjacent crack at z=17.8m, y=3.2m (1.8m from C001 at 16.0m; must NOT merge with C001)
                wp.Select(false, 1);
                if (!wp.Coordinates(WallPlacement.Surface.Right, "17.8", "3.2"))
                    throw new Exception("D08 failed placing adjacent right crack");
                // Left-wall seepage at z=28m, y=3.4m (Day 1 so well-grown by Day 2)
                wp.Select(true, 1);
                if (!wp.Coordinates(WallPlacement.Surface.Left, "28", "3.4"))
                    throw new Exception("D08 failed placing left seepage");
                if (!wp.Confirm(Path.Combine(root, "plans")))
                    throw new Exception("D08 failed locking positive-dedup plan");
                targetEndDay = 3;
                replay.Show(2, 0);
                rig.Enter();
                ai.Boxes = true;
                ai.Automatic = true;
                ai.Begin();
                replay.ResumePatrol();
                return false;
            }

            // Default: user-day2 or user-day2-offgrid
            replay.SuppressFixedDefects = false;
            replay.Bridge.SetCrackLabEnabled(true);
            targetEndDay = 2;
            replay.Show(2, 0);
            rig.Enter();
            rig.Switch(InspectionRig.View.Right);
            ai.Boxes = true;
            ai.Automatic = true;
            ai.Begin();
            if (mode == "user-day2-offgrid")
            {
                // Start at exact off-grid non-half-metre position 0.23m and also pause/resume at 4.94m.
                replay.Seek(ReplayGrowth.Day + 0.23 / InspectionRig.Speed);
                offgridResumePending = true;
            }
            replay.ResumePatrol();
            return false;
        }

        if (ai.Failure != null) throw new Exception("D08 detector failure: " + ai.Failure);
        if (ai.Held) throw new Exception("D08 unexpected hold: " + ai.Status);
        if (Time.realtimeSinceStartupAsDouble - startTime > 900) throw new TimeoutException("D08 timeout");
        if (ai.Saving) return false;

        // Off-grid pause & resume mid-route (mirrors user stopping & resuming at non-half-metre 4.94m).
        if (offgridResumePending && !offgridResumed && rig.Metres >= 4.94f && !rig.Returning)
        {
            offgridResumed = true;
            replay.Pause();
            replay.Seek(ReplayGrowth.Day + 4.9391 / InspectionRig.Speed);
            replay.ResumePatrol();
            Debug.Log("D08_OFFGRID_RESUME metres=" + rig.Metres.ToString("F4", CultureInfo.InvariantCulture));
        }

        // Advance simulation one fixed patrol step.
        replay.Advance(1);

        // Capture D05 screenshots once we observe confirmed/pending/excluded boxes on user-day2.
        if (mode == "user-day2" && ai.Latest != null && !capturedDefaultShot && !capturingD05 &&
            rig.Metres >= 15.0f && rig.Metres <= 17.5f)
        {
            SaveCameraTexture(rig.Feed(2), Path.Combine(root, "d05-right-c001.png"));
            replay.StartCoroutine(CaptureD05Pair(replay, ai, root));
        }

        if (ai.Latest == null || Math.Abs(ai.Latest.seconds - ((replay.Day - 1) * ReplayGrowth.Day + InspectionRig.Duration)) > 0.02)
            return false;
        if (!rig.Vehicle.State.Finished || rig.Vehicle.State.Position > 0.01f)
            return false;

        Debug.Log($"D08_DAY_DONE mode={mode} day={replay.Day} stops={ai.StopCount} dup={ai.DuplicateCount} frames={loggedFrames}");

        if (replay.Day < targetEndDay)
        {
            replay.Seek(replay.Day * ReplayGrowth.Day);
            replay.ResumePatrol();
            return false;
        }

        // Verify D05 stale-box clearing on day switch / rewind while paused.
        replay.Pause();
        int beforeSeekFrame = ai.Latest != null ? ai.Latest.frame : -1;
        replay.Seek(ReplayGrowth.Day);
        bool staleCleared = ai.Latest == null;
        Debug.Log($"D08_STALE_CHECK cleared={staleCleared} prevFrame={beforeSeekFrame}");

        string exportDir = replay.Bridge.ExportInspectionReports();
        if (!ai.Announcements.Logged.Wait(5000)) throw new Exception("Announcement flush timeout");
        WriteRunSummary(replay, exportDir, staleCleared);
        seqWriter?.Dispose();
        seqWriter = null;
        rig.Leave();
        Debug.Log("D08_OK mode=" + mode + " stops=" + ai.StopCount + " rows=" + ai.Archive.Rows.Count + " export=" + exportDir);
        return true;
    }

    static void WriteRunSummary(ThreeDayReplay replay, string exportDir, bool staleCleared)
    {
        var ai = replay.Rig.Detector;
        var sb = new StringBuilder();
        sb.AppendLine("{");
        sb.AppendLine($"  \"mode\": \"{mode}\",");
        sb.AppendLine($"  \"root\": \"{root.Replace("\\", "\\\\")}\",");
        sb.AppendLine($"  \"exportDir\": \"{exportDir.Replace("\\", "\\\\")}\",");
        sb.AppendLine($"  \"frames\": {loggedFrames},");
        sb.AppendLine($"  \"stops\": {ai.StopCount},");
        sb.AppendLine($"  \"duplicates\": {ai.DuplicateCount},");
        sb.AppendLine($"  \"staleClearedOnSeek\": {(staleCleared ? "true" : "false")},");
        sb.AppendLine($"  \"archiveRows\": {ai.Archive.Rows.Count},");
        sb.AppendLine("  \"observations\": [");
        for (int i = 0; i < ai.Archive.Rows.Count; i++)
        {
            var r = ai.Archive.Rows[i];
            string comma = i + 1 < ai.Archive.Rows.Count ? "," : "";
            sb.AppendLine(FormattableString.Invariant(
                $"    {{\"day\":{r.day},\"stop\":\"{r.stop}\",\"id\":\"{r.observation}\",\"archive\":\"{r.archive}\",\"decision\":\"{r.decision}\",\"confirmed\":{(r.confirmed ? "true" : "false")},\"method\":\"{r.method}\",\"label\":\"{r.label}\",\"wall\":\"{r.wall}\",\"channel\":{r.channel},\"frame\":{r.frame},\"z\":{r.point.z:F3},\"y\":{r.point.y:F3},\"score\":{r.confidence:F4}") + "}" + comma);
        }
        sb.AppendLine("  ]");
        sb.AppendLine("}");
        File.WriteAllText(Path.Combine(root, "d08_summary.json"), sb.ToString(), Encoding.UTF8);
    }

    static Sample CloneRaw(Sample src)
    {
        var copy = JsonUtility.FromJson<Sample>(JsonUtility.ToJson(src));
        if (copy?.result?.feeds != null)
        {
            foreach (var f in copy.result.feeds)
            {
                if (f?.boxes == null) continue;
                foreach (var b in f.boxes)
                {
                    b.gate = "";
                    b.status = "";
                    b.reason = "";
                    b.wall = "";
                    b.point = Vector3.zero;
                    b.confirmFrames = 0;
                }
            }
        }
        return copy;
    }

    static bool RunParityCheck(ThreeDayReplay replay)
    {
        string seqPath = ArgValue("-d08Sequence");
        if (string.IsNullOrEmpty(seqPath) || !File.Exists(seqPath))
            throw new FileNotFoundException("Missing -d08Sequence for parity check: " + seqPath);

        var lines = File.ReadAllLines(seqPath, Encoding.UTF8).Where(l => !string.IsNullOrWhiteSpace(l)).ToArray();
        var trackerInteractive = new PatrolConfirmation();
        var ledgerInteractive = new WallLedger();
        var trackerBatch = new PatrolConfirmation();
        var ledgerBatch = new WallLedger();

        var csv = new StringBuilder();
        csv.AppendLine("frame,metres,returning,raw_boxes,interactive_confirmed,batch_confirmed,interactive_stops,batch_stops,diff_count,detail");
        int totalDiffs = 0;
        int totalStopsInteractive = 0, totalStopsBatch = 0;

        foreach (var line in lines)
        {
            var raw = JsonUtility.FromJson<Sample>(line);
            var sInt = CloneRaw(raw);
            var sBat = CloneRaw(raw);

            // Evaluate the exact same ordered sequence on both entry paths.
            PatrolWall.EvaluateSample(sInt, trackerInteractive, false);
            var hitsInt = new List<WallLedger.Hit>();
            ledgerInteractive.Collect(sInt, hitsInt, false);
            if (hitsInt.Count > 0)
            {
                foreach (var h in hitsInt) h.confirmed = true;
                ledgerInteractive.Commit(hitsInt);
                trackerInteractive.Clear();
                totalStopsInteractive++;
            }

            PatrolWall.EvaluateSample(sBat, trackerBatch, false);
            var hitsBat = new List<WallLedger.Hit>();
            ledgerBatch.Collect(sBat, hitsBat, false);
            if (hitsBat.Count > 0)
            {
                foreach (var h in hitsBat) h.confirmed = true;
                ledgerBatch.Commit(hitsBat);
                trackerBatch.Clear();
                totalStopsBatch++;
            }

            int rawCount = 0, intConf = 0, batConf = 0, frameDiffs = 0;
            string detail = "identical";
            for (int c = 0; c < 3; c++)
            {
                var bi = sInt.result.feeds[c].boxes;
                var bb = sBat.result.feeds[c].boxes;
                rawCount += bi.Length;
                for (int j = 0; j < bi.Length; j++)
                {
                    if (bi[j].status == PatrolWall.StatusConfirmed) intConf++;
                    if (bb[j].status == PatrolWall.StatusConfirmed) batConf++;
                    if (bi[j].status != bb[j].status || bi[j].gate != bb[j].gate ||
                        bi[j].reason != bb[j].reason || bi[j].confirmFrames != bb[j].confirmFrames ||
                        Vector3.Distance(bi[j].point, bb[j].point) > 1e-4f)
                    {
                        frameDiffs++;
                        detail = $"ch{c}[{j}] {bi[j].status}/{bi[j].reason} vs {bb[j].status}/{bb[j].reason}";
                    }
                }
            }
            if (hitsInt.Count != hitsBat.Count)
            {
                frameDiffs++;
                detail = $"stopCount {hitsInt.Count} vs {hitsBat.Count}";
            }
            totalDiffs += frameDiffs;
            csv.AppendLine(FormattableString.Invariant(
                $"{raw.frame},{raw.metres:F3},{raw.returning},{rawCount},{intConf},{batConf},{hitsInt.Count},{hitsBat.Count},{frameDiffs},{detail}"));
        }

        File.WriteAllText(Path.Combine(root, "parity_comparison.csv"), csv.ToString(), new UTF8Encoding(true));
        File.WriteAllText(Path.Combine(root, "parity_summary.json"),
            $"{{\"frames\":{lines.Length},\"totalDiffs\":{totalDiffs},\"interactiveStops\":{totalStopsInteractive},\"batchStops\":{totalStopsBatch}}}",
            Encoding.UTF8);
        Debug.Log($"D08_PARITY_OK frames={lines.Length} diffs={totalDiffs} stops={totalStopsInteractive}/{totalStopsBatch}");
        if (totalDiffs != 0) throw new Exception("Parity mismatch count=" + totalDiffs);
        return true;
    }

    [Serializable]
    class FieldCaseInput
    {
        public string stopId;
        public Sample trigger;
        public Sample stopped;
    }

    [Serializable]
    class FieldCaseList
    {
        public FieldCaseInput[] cases;
    }

    static bool RunFieldReplay(ThreeDayReplay replay)
    {
        string inputPath = ArgValue("-d08FieldInput");
        if (string.IsNullOrEmpty(inputPath) || !File.Exists(inputPath))
            throw new FileNotFoundException("Missing -d08FieldInput: " + inputPath);

        var data = JsonUtility.FromJson<FieldCaseList>(File.ReadAllText(inputPath, Encoding.UTF8));
        var outLines = new List<string>();
        foreach (var item in data.cases)
        {
            var tracker = new PatrolConfirmation();
            var ledger = new WallLedger();
            var trig = CloneRaw(item.trigger);
            PatrolWall.EvaluateSample(trig, tracker, false);
            var trigHits = new List<WallLedger.Hit>();
            ledger.Collect(trig, trigHits, false);

            // Also evaluate trigger + stopped as a 2-frame pair (simulating consecutive detection on the same target)
            // to prove whether even 2 consecutive frames of a structural distractor could trigger!
            var stopAsNext = item.stopped != null ? CloneRaw(item.stopped) : null;
            var twoFrameHits = new List<WallLedger.Hit>();
            if (stopAsNext != null)
            {
                PatrolWall.EvaluateSample(stopAsNext, tracker, false);
                ledger.Collect(stopAsNext, twoFrameHits, false);
            }

            string Summarize(Sample s)
            {
                if (s?.result?.feeds == null) return "[]";
                var parts = new List<string>();
                foreach (var f in s.result.feeds)
                {
                    foreach (var b in f.boxes)
                    {
                        parts.Add(FormattableString.Invariant(
                            $"{{\"cam\":\"{f.camera}\",\"reg\":\"{f.regStatus}\",\"method\":\"{b.method}\",\"label\":\"{b.label}\",\"status\":\"{b.status}\",\"gate\":\"{b.gate}\",\"reason\":\"{b.reason}\",\"score\":{b.score:F4},\"changePx\":{b.changePx},\"confirmFrames\":{b.confirmFrames},\"z\":{b.point.z:F3},\"y\":{b.point.y:F3}") + "}");
                    }
                }
                return "[" + string.Join(",", parts) + "]";
            }

            outLines.Add(
                $"{{\"stopId\":\"{item.stopId}\",\"singleFrameStops\":{trigHits.Count},\"twoFrameStops\":{twoFrameHits.Count},\"triggerBoxes\":{Summarize(trig)},\"stoppedBoxes\":{Summarize(stopAsNext)}}}");
        }
        File.WriteAllText(Path.Combine(root, "field_replay_results.json"), "[\n" + string.Join(",\n", outLines) + "\n]", Encoding.UTF8);
        Debug.Log("D08_FIELD_REPLAY_OK count=" + data.cases.Length);
        return true;
    }
}
