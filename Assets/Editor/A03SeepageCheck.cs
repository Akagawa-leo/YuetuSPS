using System;
using System.IO;
using UnityEngine;
using static WallPlacement;

/// <summary>
/// A03 early small-area seepage capture & verification helper.
/// -captureA03: captures clean native 960x540 side-camera frames of early seepage (M002 Day 2 onset on-grid & off-grid,
/// M002 +6h, M002 Day 3, W001 Day 3 onset, and coupled M001-wet at breakthrough) into LocalData/A03/samples/.
/// </summary>
public static class A03SeepageCheck
{
    static void CaptureFeed(Camera cam, string filePath)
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

    public static void CaptureSamples(ThreeDayReplay replay)
    {
        string dir = Path.GetFullPath(Path.Combine(Application.dataPath, "../LocalData/A03/samples"));
        Directory.CreateDirectory(dir);
        var p = replay.GetComponent<WallPlacement>();
        // Match Mixed5 M002 exactly: Left wall, z=36m, y=3.4m, Day 2 onset.
        p.Select(true, 2);
        if (!p.Coordinates(Surface.Left, "36", "3.4"))
            throw new Exception("A03 failed placing M002 at Left 36m 3.4m");
        // Also place a coupled crack on Right wall z=18m y=3.2m Day 1 (breaks through at 12h).
        p.Select(false, 1);
        p.CoupleWater(true);
        if (!p.Coordinates(Surface.Right, "18", "3.2"))
            throw new Exception("A03 failed placing coupled M001 at Right 18m 3.2m");

        var rig = replay.Rig;
        replay.Show(2, 0);
        rig.Enter();

        void Snap(string name, int dayStartSec, float metres, int channel)
        {
            replay.Seek(dayStartSec + metres / InspectionRig.Speed);
            CaptureFeed(rig.Feed(channel), Path.Combine(dir, name + ".png"));
            Debug.Log($"A03_SNAP {name} z={metres:0.00} ch={channel} t={replay.Seconds:0.0}");
        }

        // M002 Day 2 exact onset (fraction ~0.1166): on-grid and off-grid shifted passes
        foreach (float z in new[] { 35.0f, 35.5f, 35.73f, 36.0f, 36.23f, 36.5f, 37.0f })
            Snap($"m002_day2_z{z:0.00}", ReplayGrowth.Day, z, 1);

        // M002 Day 2 + 6h and Day 3
        Snap("m002_day2_6h_z36.00", ReplayGrowth.Day + 6 * 3600, 36.0f, 1);
        Snap("m002_day3_z36.00", ReplayGrowth.Day * 2, 36.0f, 1);

        // W001 Day 3 exact onset (Right wall z=30m)
        foreach (float z in new[] { 29.5f, 29.73f, 30.0f, 30.23f, 30.5f })
            Snap($"w001_day3_z{z:0.00}", ReplayGrowth.Day * 2, z, 2);

        // Coupled M001-wet right at 12h breakthrough (Right wall z=18m)
        Snap("m001_coupled_12h_z18.00", 43200, 18.0f, 2);
        Snap("m001_coupled_14h_z18.00", 50400, 18.0f, 2);

        // Clean Left wall at Day 2 z=14.23m (off-grid negative control)
        Snap("clean_left_offgrid_z14.23", ReplayGrowth.Day, 14.23f, 1);

        rig.Leave();
        Debug.Log("A03_CAPTURE_OK " + dir);
    }
}
