using System;
using System.Collections;
using System.IO;
using UnityEditor;
using UnityEngine;

// Interactive editor verification & screenshot capture for UI06.
// Run via: -executeMethod UI06Review.Run -ui06Review -jointV2 -patrolRoot <isolatedDir>
public static class UI06Review
{
    const string Gate = "UI06.Capture";
    static bool Requested => Array.IndexOf(Environment.GetCommandLineArgs(), "-ui06Review") >= 0;
    static string Output => Path.GetFullPath(Path.Combine(Application.dataPath, "../LocalData/UI06"));

    public static void Run()
    {
        if (Application.isBatchMode || !Requested)
            throw new InvalidOperationException("Use an interactive editor with -ui06Review.");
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
            Debug.LogError("UI06_FAIL: " + label);
            EditorApplication.Exit(2);
            throw new InvalidOperationException("UI06_FAIL: " + label);
        }
        Debug.Log("UI06_PASS: " + label);
    }

    static IEnumerator Capture(string name)
    {
        yield return new WaitForSecondsRealtime(0.45f);
        yield return new WaitForEndOfFrame();
        var image = ScreenCapture.CaptureScreenshotAsTexture();
        File.WriteAllBytes(Path.Combine(Output, name + ".png"), image.EncodeToPNG());
        Debug.Log($"UI06_SCREEN {name} {image.width}x{image.height}");
        UnityEngine.Object.Destroy(image);
    }

    static IEnumerator Verify(ThreeDayReplay replay)
    {
        yield return null;
        var game = EditorWindow.GetWindow(Type.GetType("UnityEditor.GameView,UnityEditor"));
        if (game) game.Focus();
        yield return new WaitForSecondsRealtime(0.8f);


        const string key="ff926992cb02455abbc900b0ffcf7f0d";
        var root=Path.GetFullPath(Path.Combine(Application.dataPath,"../LocalData/UI03/finalReview"));
        var d=PatrolDaily.Read(root,key,null);
        Check(d.rows.Count==5 && d.done.Count==2,"Two completed trips and five observations");
        var a=d.rows.Find(o=>o.day==2 && Mathf.Abs(o.point.z-16)<.1f);
        var b=d.rows.Find(o=>o.day==2 && Mathf.Abs(o.point.z-22)<.1f);
        var days=d.Build(3,target:a.archive);
        Check(!days[0].HasData && days[1].cracks==2 && days[1].first==2 && days[2].cracks==2 &&
            days[2].water==1 && days[2].first==1 && days[1].stops==2 && days[2].stops==3,"Day counts");
        Check(PatrolDaily.Mm(days[2].point)==1460.9 && PatrolDaily.Mm(days[2].prior)==1257.1,"Comparable pair");
        Check(d.Build(3,target:b.archive)[2].prior==null,"Partial has no delta");
        replay.OpenDailyData();
        yield return Capture("00-Current");
        replay.ReviewDaily(root,key,3);
        yield return Capture("01-Daily");
        replay.ReviewDaily(root,key,3,a.archive);
        yield return Capture("02-Crack");
        replay.ReviewDaily(root,key,3,a.archive,3);
        yield return Capture("03-Photos");
        replay.ReviewDaily(root,key,3,b.archive);
        yield return Capture("04-Partial");
        Debug.Log("UI06_COMPLETE");
        EditorApplication.Exit(0);
    }
}
