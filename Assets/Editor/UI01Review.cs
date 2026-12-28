using System.Collections;
using System.IO;
using UnityEditor;
using UnityEngine;

// Dedicated editor process only. Use -executeMethod UI01Review.Run -ui01Review -jointV2.
public static class UI01Review
{
    const string Gate = "UI01.Capture";
    static string Output => Path.GetFullPath(Path.Combine(Application.dataPath, "../LocalData/UI01"));

    public static void Run()
    {
        if (Application.isBatchMode || !Requested)
            throw new System.InvalidOperationException("Use an interactive editor with -ui01Review.");
        SessionState.SetBool(Gate, true);
        Directory.CreateDirectory(Output);
        ReplaySetup.Launch();
    }

    static bool Requested => System.Array.IndexOf(System.Environment.GetCommandLineArgs(), "-ui01Review") >= 0;

    [InitializeOnLoadMethod]
    static void OnLoad()
    {
        if (!Requested) return;
        EditorApplication.playModeStateChanged += state =>
        {
            if (state != PlayModeStateChange.EnteredPlayMode || !SessionState.GetBool(Gate, false)) return;
            SessionState.SetBool(Gate, false);
            var replay = Object.FindAnyObjectByType<ThreeDayReplay>();
            Application.runInBackground = true;
            replay.StartCoroutine(Review(replay));
        };
    }

    static IEnumerator Capture(string name)
    {
        yield return new WaitForSecondsRealtime(.5f);
        yield return new WaitForEndOfFrame();
        var image = ScreenCapture.CaptureScreenshotAsTexture();
        File.WriteAllBytes(Path.Combine(Output, name + ".png"), image.EncodeToPNG());
        Debug.Log($"UI01_SCREEN {name} {image.width}x{image.height}");
        Object.Destroy(image);
    }

    static IEnumerator Review(ThreeDayReplay replay)
    {
        yield return null;
        var game = EditorWindow.GetWindow(System.Type.GetType("UnityEditor.GameView,UnityEditor"));
        game.Focus();
        // Do not change editor layout from a rendering callback.
        bool maximize = !game.maximized && System.Array.IndexOf(
            System.Environment.GetCommandLineArgs(), "-ui01Large") >= 0;
        if (maximize) game.maximized = true;
        yield return new WaitForSecondsRealtime(1);
        replay.Show(3,0);
        yield return Capture("Replay");
        var placement = replay.GetComponent<WallPlacement>();
        placement.Open = true;
        yield return Capture("Placement");
        placement.Open = false;
        replay.Rig.Enter();
        float deadline = Time.realtimeSinceStartup + 35;
        while (replay.Rig.Detector.Latest == null && Time.realtimeSinceStartup < deadline)
            yield return null;
        yield return Capture("Patrol");
        replay.Rig.Switch(InspectionRig.View.Overhead);
        yield return Capture("Overhead");
        bool ready = replay.Rig.Detector.Latest != null;
        yield return null;
        if (maximize && game.maximized) game.maximized = false;
        yield return null;
        Debug.Log("UI01_COMPLETE detector=" + ready);
        EditorApplication.Exit(ready ? 0 : 1);
    }
}
