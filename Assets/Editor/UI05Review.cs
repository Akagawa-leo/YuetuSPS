using System;
using System.Collections;
using System.IO;
using UnityEditor;
using UnityEngine;

// Interactive editor verification & screenshot capture for UI05.
// Run via: -executeMethod UI05Review.Run -ui05Review -jointV2 -patrolRoot <isolatedDir>
public static class UI05Review
{
    const string Gate = "UI05.Capture";
    static bool Requested => Array.IndexOf(Environment.GetCommandLineArgs(), "-ui05Review") >= 0;
    static string Output => Path.GetFullPath(Path.Combine(Application.dataPath, "../LocalData/UI05"));

    public static void Run()
    {
        if (Application.isBatchMode || !Requested)
            throw new InvalidOperationException("Use an interactive editor with -ui05Review.");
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
            Debug.LogError("UI05_FAIL: " + label);
            EditorApplication.Exit(2);
            throw new InvalidOperationException("UI05_FAIL: " + label);
        }
        Debug.Log("UI05_PASS: " + label);
    }

    static IEnumerator Capture(string name)
    {
        yield return new WaitForSecondsRealtime(0.45f);
        yield return new WaitForEndOfFrame();
        var image = ScreenCapture.CaptureScreenshotAsTexture();
        File.WriteAllBytes(Path.Combine(Output, name + ".png"), image.EncodeToPNG());
        Debug.Log($"UI05_SCREEN {name} {image.width}x{image.height}");
        UnityEngine.Object.Destroy(image);
    }

    static IEnumerator Verify(ThreeDayReplay replay)
    {
        yield return null;
        var game = EditorWindow.GetWindow(Type.GetType("UnityEditor.GameView,UnityEditor"));
        if (game) game.Focus();
        yield return new WaitForSecondsRealtime(0.8f);

        var wp = replay.GetComponent<WallPlacement>();
        var rig = replay.Rig;

        // 1. UI05.1 Fixed scheme direct patrol check & Home view with source-labeled list and empty manual notice.
        Check(replay.Month == null && wp.Count == 0 && !wp.Locked, "Starts in fixed scheme with 0 manual defects");
        rig.Enter();
        Check(rig.Active && replay.Day == 2, "Fixed scheme enters patrol directly without needing file setup");
        rig.Leave();

        replay.Show(1, 0);
        wp.OpenPlan();
        Check(wp.Open && wp.CurrentPage == WallPlacement.PlanPage.Home, "Opened Defect Management Home");
        yield return Capture("01-DefectHome-Fixed");

        // 2. UI05.2 Three-step manual add, preview position, custom sizeScale, and Undo last add.
        wp.OpenAddForm();
        Check(wp.CurrentPage == WallPlacement.PlanPage.Add, "Opened 3-step Add page");
        wp.Select(false, 10);
        wp.SetSizeScale(1.35f);
        Check(Mathf.Approximately(wp.CurrentSizeScale, 1.35f), "Size scale set to 1.35x");
        Check(wp.Coordinates(WallPlacement.Surface.Right, "18", "3.2", preview: true) && wp.Count == 0,
            "Preview coordinates aims camera with marker without adding");
        yield return Capture("02-ManualAdd-Preview");

        Check(wp.Coordinates(WallPlacement.Surface.Right, "18", "3.2", preview: false) && wp.Count == 1,
            "Added M001 crack on Day 10 at 1.35x size");
        Check(Mathf.Approximately(wp.Items[0].sizeScale, 1.35f), "M001 stored sizeScale 1.35x");
        Check(wp.CanUndoLastAdd && wp.UndoLastAdd() && wp.Count == 0, "Undo last added manual defect cleanly");

        // Re-add M001 on Day 10 so we can verify viewing a not-yet-appeared defect on Day 1!
        wp.Select(false, 10);
        wp.SetSizeScale(1.35f);
        Check(wp.Coordinates(WallPlacement.Surface.Right, "18", "3.2") && wp.Count == 1, "Re-added M001 on Day 10");
        replay.Seek(0); // Day 1: M001 is not yet appeared
        Check(!wp.Items[0].graphic.activeSelf, "M001 not yet visible on Day 1");
        wp.BackStep(); // Add -> Home
        Check(wp.CurrentPage == WallPlacement.PlanPage.Home, "BackStep returned from Add to Home");
        wp.SetPreviewMarker(wp.Items[0].position + wp.Items[0].normal * 0.04f, "[尚未出现] 裂缝 · 第 10 天出现");
        yield return Capture("03-DefectHome-WithDraft");

        // 3. UI05.2 Random preview + cancel leaves scene untouched, then apply preserves manual draft!
        wp.OpenRandomPreview();
        Check(wp.CurrentPage == WallPlacement.PlanPage.RandomPreview && wp.CurrentRandomPreview != null,
            "Random preview populated without mutating scene");
        Check(wp.CurrentRandomPreview.totalCount == 12 &&
              wp.CurrentRandomPreview.leftCount == 6 &&
              wp.CurrentRandomPreview.rightCount == 6,
            "Random preview shows 12 defects (6 left / 6 right)");
        yield return Capture("04-RandomPreview");

        wp.CancelRandomPreview();
        Check(replay.Month == null && wp.Count == 1 && wp.CurrentPage == WallPlacement.PlanPage.Home,
            "Cancel random preview left Fixed scheme and manual draft intact");

        wp.OpenRandomPreview();
        wp.RequestRandomPreview(41927, 8);
        Check(wp.ConfirmApplyRandomPreview(), "Applied random scheme while preserving manual draft");
        Check(replay.Month != null && replay.Month.seed == 41927 && replay.Month.sites.Count == 8 && wp.Count == 1,
            "Random 8 sites active AND 1 manual defect preserved");
        yield return Capture("05-DefectHome-RandomPlusManual");

        // Switch back to fixed preserving manual draft
        replay.ApplyFixedPreservingManual();
        Check(replay.Month == null && wp.Count == 1, "Switched back to Fixed while preserving manual draft");

        // 4. UI05.3 Restore draft-protection, Save & Use, Copy to Edit, Restore preview, Empty history
        wp.OpenRestoreView();
        Check(wp.CurrentPage == WallPlacement.PlanPage.Restore, "Opened Restore view with active draft");
        yield return Capture("06-Restore-DraftProtected");

        // Save & Use (Lock)
        string testCfgDir = Path.Combine(Output, "SavedConfigs");
        if (Directory.Exists(testCfgDir)) Directory.Delete(testCfgDir, true);
        Check(ExperimentCatalog.ListManualConfigs(testCfgDir).Count == 0, "Empty history folder detected cleanly");
        Check(wp.Confirm(wp.DirectoryPath) && wp.Locked, "Saved and activated manual scheme");
        string savedPath = wp.SavedConfigPath;
        Check(File.Exists(savedPath), "Saved C01 config file exists on disk");
        wp.BackStep(); // Restore -> Home
        yield return Capture("07-DefectHome-SavedLocked");

        // Copy to Edit does not alter original file
        string originalFileContent = File.ReadAllText(savedPath);
        wp.CopyToEditableDraft();
        Check(!wp.Locked && wp.Count == 1 && File.ReadAllText(savedPath) == originalFileContent,
            "Copy to Edit unlocked draft copy without altering saved file");

        // Clear draft and restore from saved history
        wp.ClearAll(true);
        Check(wp.Count == 0, "Cleared draft");
        wp.OpenRestoreView();
        yield return Capture("08-Restore-Preview");
        Check(wp.LoadFromFile(savedPath, allowReplaceLocked: true) && wp.Locked && wp.Count == 1,
            "Restored saved manual scheme from history");
        wp.BackStep(); // Restore -> Home

        // 5. UI05.4 Three data categories & file import rejection / acceptance
        wp.OpenMoreView();
        Check(wp.CurrentPage == WallPlacement.PlanPage.More, "Opened More / Data Categories view");
        string tempBadDir = Path.Combine(Output, "BadFiles");
        Directory.CreateDirectory(tempBadDir);
        string badCsv = Path.Combine(tempBadDir, "observations.csv");
        string badPng = Path.Combine(tempBadDir, "photo.png");
        string badOnnx = Path.Combine(tempBadDir, "model.onnx");
        File.WriteAllText(badCsv, "id,day\n1,2026-01-02");
        File.WriteAllBytes(badPng, new byte[] { 137, 80, 78, 71 });
        File.WriteAllBytes(badOnnx, new byte[] { 0, 1, 2, 3 });

        Check(!wp.ValidateImportPath(badCsv) && wp.LastImportError.Contains("导出数据表"), "Rejected CSV import");
        Check(!wp.ValidateImportPath(badPng) && wp.LastImportError.Contains("照片"), "Rejected PNG import");
        Check(!wp.ValidateImportPath(badOnnx) && wp.LastImportError.Contains("模型权重"), "Rejected ONNX import");
        yield return Capture("09-More-RejectWrongFile");

        // Valid JSON import preview & restore
        wp.CopyToEditableDraft();
        wp.ClearAll(true);
        Check(wp.ValidateImportPath(savedPath) && wp.CurrentImportPreview != null && wp.CurrentImportPreview.itemCount == 1,
            "Validated compatible scheme JSON with preview");
        yield return Capture("10-More-ImportValidPreview");
        Check(wp.ConfirmImportValidated() && wp.Count == 1 && wp.CurrentPage == WallPlacement.PlanPage.Home,
            "Imported validated scheme JSON cleanly");

        // 6. UI05.5 Esc step-by-step return & unsaved draft exit prompt
        wp.CopyToEditableDraft(); // now Count==1 && !Locked
        wp.BackStep(); // on Home with draft -> opens exitDraftConfirm!
        Check(wp.Open && wp.ShowingExitDraftConfirm, "Esc/Back on Home with unsaved draft prompts explicit choice");
        yield return Capture("11-ExitDraft-Confirm");
        wp.BackStep(); // Esc closes modal, stays in Defect Management
        Check(wp.Open && !wp.ShowingExitDraftConfirm, "Second Esc closes modal and keeps editing");

        // Clean up test-created saved file so we don't pollute user's real LocalData/病害配置!
        wp.ClearAll(true);
        ExperimentCatalog.DeleteManualConfig(wp.DirectoryPath, savedPath, "", out _);
        wp.BackStep(); // clean Home -> closes Defect Management
        Check(!wp.Open, "Clean BackStep closes Defect Management to main console");

        Debug.Log("UI05_COMPLETE");
        EditorApplication.Exit(0);
    }
}
