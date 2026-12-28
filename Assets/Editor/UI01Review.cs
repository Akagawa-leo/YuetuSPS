using System.Collections;
using System.IO;
using UnityEditor;
using UnityEngine;

// Dedicated editor process only. Use -executeMethod UI01Review.Run -ui01Review -jointV2.
public static class UI01Review
{
    const string Gate = "UI01.Capture";
    static bool PlanReview => System.Array.IndexOf(System.Environment.GetCommandLineArgs(), "-ui02Review") >= 0;
    static string Output => Path.GetFullPath(Path.Combine(Application.dataPath, PlanReview ? "../LocalData/UI02" : "../LocalData/UI01"));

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

    static void CheckPlan(ThreeDayReplay replay, WallPlacement placement)
    {
        void Check(bool ok, string message)
        {
            if (!ok) throw new System.InvalidOperationException(message);
        }
        replay.Seek(0);
        int onset = replay.NextAppearance();
        Check(onset > 0 && onset < ReplayPlan.Day, "Fixed history onset");
        replay.Seek(onset-1);
        Check(replay.Bridge.CrackLabView.DisplayedEdges == 0, "Early branch");
        replay.Seek(onset);
        Check(replay.Bridge.CrackLabView.DisplayedEdges > 0, "Missing branch");
        placement.Select(false, 2);
        placement.DelayWater(true);
        Check(placement.Coordinates(WallPlacement.Surface.Right,"18","3.2"), "Manual coordinates");
        var item = replay.transform.Find("M001");
        var wet = replay.transform.Find("M001-wet");
        Check(item && wet && item.gameObject.activeSelf && !wet.gameObject.activeSelf, "First appearance");
        // The crack grows upwards. Its lower endpoint, not the mesh centre, is fixed.
        Vector3 Anchor() => item.position - item.up * (item.localScale.y * .5f);
        var point = Anchor();
        float initial = item.localScale.y;
        replay.Seek(ReplayPlan.Day-1);
        Check(!item.gameObject.activeSelf && replay.NextAppearance()==ReplayPlan.Day, "Rewind");
        replay.Seek(replay.NextAppearance());
        Check(item.gameObject.activeSelf && replay.NextAppearance()==129600, "Next leak");
        replay.Seek(129600);
        Check(wet.gameObject.activeSelf && !replay.water.enabled, "Delayed leak");
        replay.Seek(172800);
        Check(replay.water.enabled && !replay.Bridge.FullTunnelActive, "Preset seepage");
        Check(Vector3.Distance(Anchor(), point) < .0001f && item.localScale.y > initial, "Fixed origin and growth");
        replay.Seek(ReplayPlan.Day);
        Check(!replay.water.enabled && !wet.gameObject.activeSelf && Mathf.Approximately(item.localScale.y, initial), "Replay rewind");
        replay.Seek(172800);
        var ray = new Ray(new Vector3(0,3.2f,18),Vector3.right);
        Check(!placement.Click(ray) && placement.Count == 1, "Duplicate clicked position");
        placement.Select(true, 3);
        Check(placement.Click(ray) && placement.Count == 2 && placement.Remove(1), "Pick wall and remove");
        Check(placement.Confirm(Path.Combine(Output,"Checks")), "Lock");
        Check(!placement.Remove(0) && !placement.Coordinates(WallPlacement.Surface.Left,"20","3.2"), "Locked edits");
        placement.OpenPlan();
        Debug.Log("UI02_PLAN_OK first=" + onset);
    }

    static IEnumerator Review(ThreeDayReplay replay)
    {
        yield return null;
        var game = EditorWindow.GetWindow(System.Type.GetType("UnityEditor.GameView,UnityEditor"));
        game.Focus();
        // Do not change editor layout from a rendering callback.
        bool maximize = !game.maximized && System.Array.IndexOf(
            System.Environment.GetCommandLineArgs(), "-ui01Large") >= 0;
        bool windowed = game.maximized && PlanReview &&
            System.Array.IndexOf(System.Environment.GetCommandLineArgs(), "-ui02Windowed") >= 0 &&
            File.Exists(Path.Combine(Application.dataPath, "../UserSettings/Layouts/CurrentMaximizeLayout.dwlt"));
        if (windowed)
        {
            game.maximized = false;
            yield return null;
            game = EditorWindow.GetWindow(System.Type.GetType("UnityEditor.GameView,UnityEditor"));
            game.Focus();
        }
        else if (maximize) game.maximized = true;
        yield return new WaitForSecondsRealtime(1);
        if (PlanReview && replay.Month == null)
        {
            replay.Show(1,0);
            yield return Capture("Day1");
            if (replay.Bridge.FullTunnelActive) { EditorApplication.Exit(2); yield break; }
            replay.Bridge.ToggleFullTunnel();
            var solver = Object.FindAnyObjectByType<FullTunnelLodBridge>();
            float until = Time.realtimeSinceStartup + 20;
            while (solver && !solver.Ready && Time.realtimeSinceStartup < until) yield return null;
            yield return Capture("Solver");
            bool solved = solver && solver.Ready && solver.DockRight;
            replay.Bridge.ToggleFullTunnel();
            yield return null;
            yield return null;
            if (!solved || solver || replay.Bridge.FullTunnelActive)
            {
                Debug.LogError("Full tunnel start or shutdown failed");
                EditorApplication.Exit(2);
                yield break;
            }
            Debug.Log("UI02_SOLVER_OK");
        }
        replay.Show(3,0);
        yield return Capture("Replay");
        var placement = replay.GetComponent<WallPlacement>();
        placement.OpenPlan();
        yield return Capture("Placement");
        if (PlanReview && replay.Month == null)
        {
            placement.OpenAddForm();
            yield return Capture("Form");
            try { CheckPlan(replay, placement); }
            catch (System.Exception ex) { Debug.LogException(ex); EditorApplication.Exit(2); yield break; }
            yield return Capture("Locked");
        }
        placement.ClosePlan();
        replay.Rig.Enter();
        float deadline = Time.realtimeSinceStartup + 35;
        while (replay.Rig.Detector.Latest == null && Time.realtimeSinceStartup < deadline)
            yield return null;
        yield return Capture("Patrol");
        replay.Rig.Switch(InspectionRig.View.Overhead);
        yield return Capture("Overhead");
        bool ready = replay.Rig.Detector.Latest != null;
        yield return null;
        if (windowed && !game.maximized) game.maximized = true;
        else if (maximize && game.maximized) game.maximized = false;
        yield return null;
        Debug.Log("UI01_COMPLETE detector=" + ready);
        EditorApplication.Exit(ready ? 0 : 1);
    }
}
