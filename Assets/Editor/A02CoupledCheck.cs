using System;
using System.IO;
using UnityEngine;
using static WallPlacement;

/// <summary>
/// A02 PlayMode verification & visual screenshot capture for physical crack-seepage coupling.
/// Invoked via -executeMethod ReplaySetup.Launch -checkA02.
/// Outputs isolated artifacts under LocalData/A02/.
/// </summary>
public static class A02CoupledCheck
{
    static void Check(bool ok, string name)
    {
        if (!ok) throw new Exception("A02 FAIL " + name);
        Debug.Log("A02 PASS " + name);
    }

    static void Shot(Camera camera, string file)
    {
        var old = RenderTexture.active;
        var target = camera.targetTexture;
        var rt = RenderTexture.GetTemporary(960, 540, 24);
        var tex = new Texture2D(960, 540, TextureFormat.RGB24, false);
        try
        {
            camera.targetTexture = rt;
            camera.Render();
            RenderTexture.active = rt;
            tex.ReadPixels(new Rect(0, 0, 960, 540), 0, 0);
            tex.Apply();
            File.WriteAllBytes(file + ".png", tex.EncodeToPNG());
        }
        finally
        {
            camera.targetTexture = target;
            RenderTexture.active = old;
            RenderTexture.ReleaseTemporary(rt);
            UnityEngine.Object.Destroy(tex);
        }
    }

    public static void Run(ThreeDayReplay replay)
    {
        string dir = Path.GetFullPath(Path.Combine(Application.dataPath, "../LocalData/A02"));
        Directory.CreateDirectory(dir);

        // Part 1: Fixed crack C001 physical coupling lifecycle & visual captures
        Check(!replay.FixedCrackCoupled, "C001 default uncoupled for baseline compatibility");
        replay.SetFixedCrackCoupled(true);
        Check(replay.FixedCrackCoupled && replay.FixedCrackCoupling != null && replay.FixedCrackCoupling.enabled,
            "C001 coupling enabled");
        Check(replay.FixedCrackCoupling.peakDegradation > 0.025f && replay.FixedCrackCoupling.peakPressurePa > 10000f,
            $"C001 two-way hydro-mechanical feedback active (deg={replay.FixedCrackCoupling.peakDegradation:0.0000} p={replay.FixedCrackCoupling.peakPressurePa:0}Pa)");
        int c001Bt = replay.FixedCrackCoupling.breakthroughSecond;
        Check(c001Bt > 0 && c001Bt < ReplayGrowth.Day, "C001 physical breakthrough within Day 1");
        var c001Damp = replay.FixedCrackDamp;
        Check(c001Damp != null, "C001-wet renderer created");

        replay.Show(1, 0);
        Check(!c001Damp.enabled, "C001-wet hidden at t=0");
        Shot(replay.lens, Path.Combine(dir, "01-C001-0h-dry"));

        replay.Seek(c001Bt - 1);
        Check(!c001Damp.enabled, "C001-wet hidden 1s before breakthrough");
        replay.Seek(c001Bt);
        Check(c001Damp.enabled, "C001-wet visible at exact breakthrough");
        float scaleBt = c001Damp.transform.localScale.x;
        Shot(replay.lens, Path.Combine(dir, "02-C001-breakthrough"));

        replay.Seek(ReplayGrowth.Day);
        Check(c001Damp.enabled && c001Damp.transform.localScale.x > scaleBt, "C001-wet grew by Day 2");
        float scaleDay2 = c001Damp.transform.localScale.x;
        Shot(replay.lens, Path.Combine(dir, "03-C001-day2"));

        replay.Seek(ReplayGrowth.End);
        Check(c001Damp.enabled && c001Damp.transform.localScale.x > scaleDay2, "C001-wet grew through Day 3");
        Shot(replay.lens, Path.Combine(dir, "04-C001-day3"));

        replay.Seek(0);
        Check(!c001Damp.enabled, "C001-wet rewinds back to hidden");
        replay.SetFixedCrackCoupled(false);
        Check(!replay.FixedCrackCoupled && !c001Damp.enabled, "C001 coupling toggles off cleanly");

        // Part 2: Manual coupled cracks across elevations (Low 1.2m, Mid 3.2m, High 6.5m, Crown 1.0m)
        var p = replay.GetComponent<WallPlacement>();
        p.Select(false, 1);
        p.CoupleWater(true);
        Check(p.Coordinates(Surface.Right, "18", "3.2"), "add Mid M001");
        Check(p.Coordinates(Surface.Right, "20", "1.5"), "add Low M002");
        Check(p.Coordinates(Surface.Right, "22", "6.2"), "add High M003");
        Check(p.Coordinates(Surface.Crown, "18", "1"), "add Crown M004");

        var mid = p.Items[0];
        var low = p.Items[1];
        var high = p.Items[2];
        var crown = p.Items[3];
        Check(mid.coupling != null && low.coupling != null && high.coupling != null && crown.coupling != null,
            "all manual items carry physical coupling telemetry");
        Check(low.coupling.breakthroughSecond < mid.coupling.breakthroughSecond,
            "Low wall breaks through earlier than Mid wall");
        Check(mid.coupling.breakthroughSecond < high.coupling.breakthroughSecond,
            "Mid wall breaks through earlier than High wall");
        Check(high.coupling.breakthroughSecond < crown.coupling.breakthroughSecond,
            "High wall breaks through earlier than Crown");
        Check(low.coupling.peakVolumePerArea > mid.coupling.peakVolumePerArea &&
              mid.coupling.peakVolumePerArea > high.coupling.peakVolumePerArea &&
              high.coupling.peakVolumePerArea > crown.coupling.peakVolumePerArea,
            "Peak wet volume follows hydrostatic elevation gradient");

        // Focus Mid M001 and verify visual progression & locus alignment
        p.Coordinates(Surface.Right, "18", "3.2", true);
        replay.Seek(mid.coupling.breakthroughSecond - 1);
        Check(!mid.damp.gameObject.activeSelf && low.damp.gameObject.activeSelf,
            "Low already seeping while Mid still dry 1s before Mid breakthrough");
        Shot(replay.lens, Path.Combine(dir, "05-M001-pre-breakthrough"));

        replay.Seek(ReplayGrowth.Day);
        Check(mid.damp.gameObject.activeSelf && high.damp.gameObject.activeSelf && !crown.damp.gameObject.activeSelf,
            "Day 2: Low/Mid/High seeping while low-head Crown not yet broken through");
        float dampDist = Vector3.Distance(mid.damp.transform.position, mid.position);
        Check(dampDist < 0.6f, "M001-wet physically anchored on M001 crack locus (dist=" + dampDist.ToString("0.000") + ")");
        Shot(replay.lens, Path.Combine(dir, "06-M001-day2-coupled"));

        replay.Seek(ReplayGrowth.End);
        Check(crown.damp.gameObject.activeSelf, "Day 3 end: Crown seepage also broke through");
        Shot(replay.lens, Path.Combine(dir, "07-M001-day3-coupled"));

        // Save & reload locked configuration without spurious migration
        string cfgDir = Path.Combine(dir, "Config");
        Check(p.Confirm(cfgDir), "save locked coupled config");
        var reader = p.gameObject.AddComponent<WallPlacement>();
        Check(reader.LoadLatest(cfgDir) && reader.Locked && reader.Count == 4,
            "reload coupled config preserves lock and items");
        Check(reader.Items[0].coupling != null &&
              reader.Items[0].coupling.breakthroughSecond == mid.coupling.breakthroughSecond,
            "reload preserves exact coupling telemetry");

        Debug.Log($"A02_OK c001Bt={c001Bt} lowBt={low.coupling.breakthroughSecond} midBt={mid.coupling.breakthroughSecond} highBt={high.coupling.breakthroughSecond} crownBt={crown.coupling.breakthroughSecond}");
    }
}
