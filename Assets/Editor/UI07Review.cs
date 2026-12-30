using System.Linq;
using System;
using System.Collections;
using System.IO;
using UnityEditor;
using UnityEngine;

// Interactive editor verification & screenshot capture for UI07.
// Run via: -executeMethod UI07Review.Run -ui07Review -jointV2 -patrolRoot <isolatedDir>
public static class UI07Review
{
    const string Gate = "UI07.Capture";
    static bool Requested => Array.IndexOf(Environment.GetCommandLineArgs(), "-ui07Review") >= 0;
    static bool UI08 => Array.IndexOf(Environment.GetCommandLineArgs(), "-ui08Review") >= 0;
    static string Output => Path.GetFullPath(Path.Combine(Application.dataPath, UI08?"../LocalData/UI08":"../LocalData/UI07"));

    public static void Run()
    {
        if (Application.isBatchMode || !Requested)
            throw new InvalidOperationException("Use an interactive editor with -ui07Review.");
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
            replay.StartCoroutine(Guard(Verify(replay)));
        };
    }

    static IEnumerator Guard(IEnumerator run)
    {
        while(true)
        {
            bool more;
            try { more=run.MoveNext(); }
            catch(Exception ex){ Debug.LogException(ex); EditorApplication.Exit(2); yield break; }
            if(!more) yield break;
            yield return run.Current;
        }
    }

    static void Check(bool condition, string label)
    {
        if (!condition)
        {
            Debug.LogError("UI07_FAIL: " + label);
            EditorApplication.Exit(2);
            throw new InvalidOperationException("UI07_FAIL: " + label);
        }
        Debug.Log("UI07_PASS: " + label);
    }

    static IEnumerator Capture(string name)
    {
        yield return new WaitForSecondsRealtime(0.45f);
        yield return new WaitForEndOfFrame();
        var image = ScreenCapture.CaptureScreenshotAsTexture();
        File.WriteAllBytes(Path.Combine(Output, name + ".png"), image.EncodeToPNG());
        Debug.Log($"UI07_SCREEN {name} {image.width}x{image.height}");
        UnityEngine.Object.Destroy(image);
    }

    static IEnumerator Verify(ThreeDayReplay replay)
    {
        yield return null;
        var game = EditorWindow.GetWindow(Type.GetType("UnityEditor.GameView,UnityEditor"));
        if (game) game.Focus();
        yield return new WaitForSecondsRealtime(0.8f);
        var local=Path.GetDirectoryName(Output);
        string active=replay.ExperimentId;
        var timer=System.Diagnostics.Stopwatch.StartNew();
        var entries=PatrolHistoryIndex.Discover(local,replay.Rig.Detector.Root,out int skipped);
        Debug.Log($"UI07_INDEX groups={entries.Count} skipped={skipped} ms={timer.ElapsedMilliseconds}");
        PatrolHistoryIndex.Entry Find(string source) => entries.Single(e=>e.source.Replace('\\','/')==source);
        if(UI08)
        {
            replay.OpenDailyData();
            var old=Find("UI07Month/Random30-82631-12");
            var overview=replay.ReviewPeriod(old,TrendUnit.Daily);
            Check(overview.periods.All(p=>p.fullCount+p.PartialCount+p.UnavailableCount==p.cracks),"UI08 daily totals");
            yield return Capture("overview");
            Debug.Log("UI08_EXPORT "+replay.ReviewExport());
            var groups=overview.periods.SelectMany(p=>p.days).SelectMany(d=>d.rows)
                .Where(o=>PatrolDaily.Known(o) && o.group=="crack").GroupBy(o=>o.archive).ToList();
            var gaps=groups.First(g=>g.Any(o=>!PatrolDaily.Measured(o)) && g.Any(PatrolDaily.Measured)).Key;
            var split=replay.ReviewPeriod(old,TrendUnit.Daily,gaps);
            Check(split.periods.Any(p=>p.representative!=null && !p.value.HasValue),"UI08 missing");
            yield return Capture("gaps");
            replay.ReviewPeriod(old,TrendUnit.Weekly,gaps);
            yield return Capture("weeks");
            var current=Find("L07/Random15-82631-12");
            var recent=replay.ReviewPeriod(current,TrendUnit.Daily);
            var full=recent.periods.SelectMany(p=>p.days).SelectMany(d=>d.rows).First(PatrolDaily.Full).archive;
            var curve=replay.ReviewPeriod(current,TrendUnit.Daily,full);
            Check(curve.periods.Count(p=>p.value.HasValue)==15,"UI08 L07 full");
            yield return Capture("length");
            replay.ReviewPeriod(current,TrendUnit.Monthly,full);
            yield return Capture("months");
            Debug.Log("UI08_COMPLETE");
            EditorApplication.Exit(0);
            yield break;
        }
        void CheckSource(string source,int count,int pending,int stops)
        {
            var e=Find(source);
            var sample=PatrolDaily.Read(e.root,e.key,null);
            var d=sample.Build(e.total);
            Check(d.Sum(day=>day.cracks+day.water)==count && d.Sum(day=>day.pending)==pending &&
                d.Sum(day=>day.stops)==stops && sample.errors==0,source+" counts");
            Check(sample.rows.All(r=>File.Exists(Path.Combine(r.folder,r.photo)) && sample.TaskFor(r)!="无任务号"),source+" photos and task links");
            if(source.StartsWith("A06")) Check(d[5].pending==1 && d[5].rows.Any(r=>!PatrolDaily.Known(r) &&
                Mathf.Abs(r.point.z-39.695f)<.1f),"A06 day 6 R06 stays pending");
        }
        CheckSource("UI03/finalReview",5,0,5);
        CheckSource("A04/verify/Mixed5-82631-8-joint",58,0,49);
        CheckSource("A05/mixed-41927",46,0,43);
        CheckSource("A05/mixed-59713",48,0,36);
        CheckSource("A06/Mixed15-68417-8",166,1,138);

        var archive=Find("UI07Month/Random30-82631-12");
        Check(archive.completed.SetEquals(Enumerable.Range(2,29)) && archive.total==30,"29 completed round trips");
        replay.OpenDailyData();
        yield return null;
        replay.ReviewHistory("UI07Month");
        yield return Capture("01-History");
        timer.Restart();
        var daily=replay.ReviewPeriod(archive,TrendUnit.Auto);
        Debug.Log("UI07_READ_MS "+timer.ElapsedMilliseconds);
        Check(daily.periods.Count==30 && daily.periods.First().value==null,"daily and empty first day");
        yield return Capture("02-Daily");
        string Export(string label)
        {
            string dir=replay.ReviewExport();
            Debug.Log("UI07_EXPORT "+label+" "+dir);
            return dir;
        }
        Export("daily");
        var weekly=replay.ReviewPeriod(null,TrendUnit.Weekly);
        Check(weekly.periods.Count==5 && weekly.periods.Sum(p=>p.stops)==daily.periods.Sum(p=>p.stops),"weekly totals");
        yield return Capture("03-Weekly");
        Export("weekly");
        var sampleDays=replay.ReviewPeriod(null,TrendUnit.Weekly,"",1);
        Check(sampleDays.start==5 && sampleDays.end==11 && sampleDays.unit==TrendUnit.Daily,"drill down");
        yield return Capture("04-Drill");
        var monthly=replay.ReviewPeriod(null,TrendUnit.Monthly);
        Check(monthly.periods.Single().clipped && monthly.periods.Single().recorded==29,"partial calendar month");
        yield return Capture("05-Month");
        Export("monthly");
        var rows=daily.periods.SelectMany(p=>p.days).SelectMany(d=>d.rows);
        var crack=rows.Where(o=>PatrolDaily.Known(o) && o.group=="crack" && PatrolDaily.Full(o))
            .GroupBy(o=>o.archive).OrderByDescending(g=>g.Count()).First().Key;
        var length=replay.ReviewPeriod(archive,TrendUnit.Weekly,crack);
        Check(length.periods.Any(p=>p.value>0) && length.target==crack,"weekly visible lengths");
        yield return Capture("06-WeeklyCrack");
        Export("weekly-crack");
        replay.ReviewPeriod(null,TrendUnit.Monthly);
        yield return Capture("07-MonthCrack");
        Export("monthly-crack");
        replay.ReviewPeriod(null,TrendUnit.Daily);
        yield return Capture("08-DailyCrack");
        Export("daily-crack");
        Check(active==replay.ExperimentId && !replay.Playing && !replay.Rig.Detector.Running,"query never started a patrol");
        replay.ReviewCloseDaily();
        if(Array.IndexOf(Environment.GetCommandLineArgs(),"-ui07Live")>=0)
        {
            var rig=replay.Rig;
            var ai=rig.Detector;
            Check(replay.Schedule.SelectRange(2,3),"select days 2 and 3");
            rig.Enter();
            float deadline=Time.realtimeSinceStartup+90;
            while(ai.Latest==null && Time.realtimeSinceStartup<deadline && ai.Failure==null) yield return null;
            Check(ai.Latest!=null && ai.Running,"detector ready");
            Check(rig.StartOrResumeScheduledPlan(),"started live days 2 and 3");
            replay.OpenDailyData();
            var samples=new System.Collections.Generic.List<float>();
            deadline=Time.realtimeSinceStartup+360;
            int maxRows=0;
            bool sawIncrement=false;
            while(Time.realtimeSinceStartup<deadline && replay.Schedule.State!=PatrolPlanState.Finished && !ai.Held)
            {
                yield return null;
                samples.Add(Time.unscaledDeltaTime*1000);
                var table=replay.ReviewVisibleTrends;
                if(table==null) continue;
                int rowsNow=table.periods.Sum(p=>p.days[0].rows.Count);
                if(rowsNow>maxRows && table.periods.Any(p=>p.days[0].active))
                {
                    sawIncrement=true;
                    Debug.Log($"UI07_INCREMENT day={replay.Day} observations={rowsNow} stops={ai.StopCount}");
                }
                maxRows=Math.Max(maxRows,rowsNow);
            }
            yield return null;
            yield return null;
            var live=replay.ReviewVisibleTrends;
            Check(sawIncrement && replay.Schedule.State==PatrolPlanState.Finished,"live table increments and schedule finishes");
            Check(live.periods.Sum(p=>p.completed)==2 && live.periods.Sum(p=>p.stops)==ai.StopCount &&
                live.periods.Sum(p=>p.days[0].rows.Count)==ai.Archive.Rows.Count,"live data agrees with detector");
            Check(ai.Latest.result.feeds.Length==3 && ai.StopCount>0,"three feeds and automatic stops");
            samples.Sort();
            Debug.Log($"UI07_LIVE stops={ai.StopCount} observations={ai.Archive.Rows.Count} frames={samples.Count} medianMs={samples[samples.Count/2]:F2} p95Ms={samples[(int)(samples.Count*.95f)]:F2}");
            yield return Capture("09-Live");
            Export("live");
            replay.ReviewCloseDaily();
            rig.Leave();
        }
        Debug.Log("UI07_COMPLETE");
        EditorApplication.Exit(0);
    }
}
