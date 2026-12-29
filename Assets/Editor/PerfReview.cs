using System;
using System.Collections;
using System.Collections.Generic;
using UnityEditor;
using UnityEngine;

// Measure real-time movement on the same interactive route. Excludes warmup and intentional stops.
public static class PerfReview
{
    const string Gate="PatrolPerf.Pending";
    static double Now=>Time.realtimeSinceStartupAsDouble;
    public static void Run()
    {
        SessionState.SetBool(Gate,true);
        ReplaySetup.Launch();
    }
    [InitializeOnLoadMethod]
    static void Hook()
    {
        if(Array.IndexOf(Environment.GetCommandLineArgs(),"-perfReview")<0) return;
        EditorApplication.playModeStateChanged+=s=>{
            if(s!=PlayModeStateChange.EnteredPlayMode || !SessionState.GetBool(Gate,false))return;
            SessionState.SetBool(Gate,false);
            Application.runInBackground=true;
            var replay=UnityEngine.Object.FindAnyObjectByType<ThreeDayReplay>();
            replay.StartCoroutine(Measure(replay));
        };
    }
    static IEnumerator Measure(ThreeDayReplay replay)
    {
        yield return new WaitForSecondsRealtime(1);
        replay.Show(3,0);
        var rig=replay.Rig;
        Debug.Log("PERF_ASYNC "+SystemInfo.supportsAsyncGPUReadback);
        rig.Enter();
        rig.Switch(InspectionRig.View.Right);
        var ai=rig.Detector;
        bool full=Array.IndexOf(Environment.GetCommandLineArgs(),"-a07RoundTrip")>=0;
        var views=new[]{InspectionRig.View.Front,InspectionRig.View.Left,InspectionRig.View.Right,
            InspectionRig.View.Follow,InspectionRig.View.Overhead,InspectionRig.View.Route};
        int switched=0;
        bool paused=false;
        double path=0;
        double deadline=Now+200;
        int samples=0;
        double gap=0,last=-1;
        ai.Classified+=s=>{
            samples++;
            Debug.Log("PERF_FEEDS "+JsonUtility.ToJson(s.result));

            // A pause can move the sample grid off 0.5 m multiples. Include both sides
            // of the turn even when no sample lands exactly at the end of the track.
            double distance=(s.seconds-(s.day-1)*ReplayGrowth.Day)*InspectionRig.Speed;
            if(last>=0) gap=Math.Max(gap,distance-path);
            path=distance;
            last=s.metres;
            Debug.Log(FormattableString.Invariant($"PERF_SAMPLE {s.frame} {s.metres:F4} {s.result.ms:F2} {(s.detectedAt-s.capturedAt)*1000:F2} {s.result.feeds.Length}"));
        };
        while(ai.Latest==null && ai.Failure==null && Now<deadline)yield return null;
        if(ai.Latest==null){EditorApplication.Exit(2);yield break;}
        replay.ResumePatrol();
        double start=Now,prev=start,elapsed=0,idle=0;
        float z=rig.Metres;
        var dt=new List<double>();
        bool Pending()=>ai.Saving || (full ? !rig.Vehicle.State.Finished || last>.001 : last<33.99);
        while(Now<deadline && !ai.Held && ai.Failure==null && Pending())
        {
            if(full && replay.Playing && !ai.Saving)
            {
                if(switched<views.Length && path>=2+switched*14)
                {
                    rig.Switch(views[switched++]);
                    Debug.Log($"A07_VIEW {rig.Current} frame={samples}");
                }
                if(!paused && path>=6)
                {
                    replay.Pause();
                    float at=rig.Metres;
                    yield return new WaitForSecondsRealtime(1);
                    paused=!replay.Playing && Mathf.Abs(at-rig.Metres)<.001f;
                    Debug.Log($"A07_PAUSE stable={paused} metres={rig.Metres}");
                    if(!paused){EditorApplication.Exit(2);yield break;}
                    replay.ResumePatrol();
                    prev=Now;z=rig.Metres;
                }
            }
            bool moving=replay.Playing && !ai.Saving;
            yield return null;
            double now=Now;
            if(moving && replay.Playing && !ai.Saving)
            {
                elapsed+=now-prev;
                dt.Add((now-prev)*1000);
                if(Math.Abs(rig.Metres-z)<.00001)idle+=now-prev;
            }
            prev=now;z=rig.Metres;
        }
        dt.Sort();
        Debug.Log(FormattableString.Invariant($"PERF_RESULT {Screen.width}x{Screen.height} distance={last:F2} wall={Now-start:F2} moving={elapsed:F2} idle={idle:F2} fps={dt.Count/elapsed:F1} p95ms={(dt.Count>0?dt[(int)(dt.Count*.95)]:0):F1} samples={samples} gap={gap:F4} stops={ai.StopCount} root={ai.Root}"));
        bool ok=!Pending() && gap<=.501 && !ai.Held && ai.Failure==null;
        if(full)
        {
            ok &= paused && switched==views.Length && Math.Abs(path-2*InspectionRig.Length)<.01;
            Debug.Log(FormattableString.Invariant($"A07_ROUND distance={path:F3} views={switched} paused={paused} ok={ok}"));
        }
        yield return new WaitForEndOfFrame();
        var image=ScreenCapture.CaptureScreenshotAsTexture();
        System.IO.Directory.CreateDirectory(ai.Root);
        System.IO.File.WriteAllBytes(System.IO.Path.Combine(ai.Root,"Dashboard.png"),image.EncodeToPNG());
        UnityEngine.Object.Destroy(image);
        if(Array.IndexOf(Environment.GetCommandLineArgs(),"-d05Capture")>=0)
        {
            // Capture real interactive UI showing confirmed-only default vs debug 3-state display at C001 (16m).
            replay.Show(3,0);
            replay.Seek(2*ReplayGrowth.Day + 16.0/InspectionRig.Speed);
            ai.Invalidate();
            double waitUntil=Now+10;
            while(ai.Latest==null && Now<waitUntil) yield return null;
            ai.DebugCandidates=false;
            yield return new WaitForEndOfFrame();
            var shotDef=ScreenCapture.CaptureScreenshotAsTexture();
            System.IO.File.WriteAllBytes(System.IO.Path.Combine(ai.Root,"d05-default-confirmed.png"),shotDef.EncodeToPNG());
            UnityEngine.Object.Destroy(shotDef);
            ai.DebugCandidates=true;
            yield return new WaitForEndOfFrame();
            var shotDbg=ScreenCapture.CaptureScreenshotAsTexture();
            System.IO.File.WriteAllBytes(System.IO.Path.Combine(ai.Root,"d05-debug-three-states.png"),shotDbg.EncodeToPNG());
            UnityEngine.Object.Destroy(shotDbg);
            ai.DebugCandidates=false;
        }
        rig.Leave();
        EditorApplication.Exit(ok?0:2);
    }
}
