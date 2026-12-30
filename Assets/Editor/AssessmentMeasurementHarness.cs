using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Text;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using static PatrolDetection;

// B1 repeatability diagnostic for crack length measurement.
// This harness only drives the existing public CrackLength.Estimate + PatrolWall
// ray/pose path. It does not change measurement, detection, assessment rules,
// or inspection archives. All raw results go to git-ignored LocalData/Measurement.
public static class AssessmentMeasurementHarness
{
    const int Width = 640, Height = 480;
    const string FixtureName = "suizaobi_b1_fixture";
    const string TruthBoundary =
        "Synthetic geometry inside this harness is independent evaluation truth only; " +
        "it is not read by assessment CLI, not stored in inspection archives, and does not " +
        "activate calibrated tolerance or trend rules.";

    sealed class CrackPart
    {
        public Vector3 a, b;
        public float Metres => Vector3.Distance(a, b);
    }

    sealed class PoseCondition
    {
        public string Scenario, Condition, Coverage, TruthKind;
        public float Distance, Yaw, Pitch, Roll;
        public int BackgroundGray, CrackGray;
        public Vector3 Jitter;
    }

    sealed class Row
    {
        public string Run, Scenario, Condition, Coverage, TruthKind, Status, Reason;
        public int Repeat;
        public float KnownMm, EstimatedMm, ErrorMm, ErrorPercent;
        public int Components, Segments, SkeletonPixels, Unprojected, Threshold;
        public bool Clipped;
        public float Distance, Yaw, Pitch, Roll;
        public Vector3 Camera;
        public int BackgroundGray, CrackGray;
    }

    sealed class CheckResult
    {
        public string Name, Detail;
        public bool Pass;
    }

    static readonly StringBuilder Log = new StringBuilder();

    public static void Run()
    {
        // This diagnostic creates a synthetic scene; never run it in an interactive Editor.
        if (!Application.isBatchMode)
        {
            Debug.LogError("AssessmentMeasurementHarness.Run 仅支持批处理调用：" +
                "Unity.exe -batchmode -executeMethod AssessmentMeasurementHarness.Run");
            return;
        }
        try
        {
            Execute();
        }
        catch (Exception ex)
        {
            Debug.LogException(ex);
            if (Application.isBatchMode) EditorApplication.Exit(1);
        }
    }

    static void Execute()
    {
        // Isolate from any open scene so only the labeled synthetic fixture is hit by PatrolWall rays.
        EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);

        string runId = "b1-" + DateTime.UtcNow.ToString("yyyyMMdd-HHmmss", CultureInfo.InvariantCulture);
        string outDir = Path.GetFullPath(Path.Combine(Application.dataPath, "../LocalData/Measurement", runId));
        Directory.CreateDirectory(outDir);

        GameObject wall = null;
        try
        {
            wall = new GameObject(FixtureName);
            var collider = wall.AddComponent<BoxCollider>();
            collider.size = new Vector3(12f, 6f, .1f);
            collider.center = new Vector3(0f, 0f, .05f);
            wall.transform.position = new Vector3(200f, 3f, 4f);
            Physics.SyncTransforms();

            // Wall-local crack geometry. The wall front face is local z=0.
            Vector3 Local(float x, float y) => wall.transform.TransformPoint(new Vector3(x, y, 0f));
            var diagonal = new List<CrackPart>
            {
                new CrackPart { a = Local(-.25f, -.5f), b = Local(.25f, .5f) }
            };
            var clipped = new List<CrackPart>
            {
                new CrackPart { a = Local(0f, 1.7f), b = Local(0f, 2.7f) }
            };
            var gap = new List<CrackPart>
            {
                new CrackPart { a = Local(0f, -.5f), b = Local(0f, -.1f) },
                new CrackPart { a = Local(0f, .1f), b = Local(0f, .5f) }
            };

            var rows = new List<Row>();
            var checks = new List<CheckResult>();
            var probe = new Sample { width = Width, height = Height };
            Vector3 target = Local(0f, 0f);

            // Baseline pose and image state.
            PoseCondition Base(string scenario, string condition, string coverage,
                float distance, float yaw, float pitch, float roll, int background,
                int crackGray, Vector3 jitter, string truthKind = "synthetic_geometry")
            {
                return new PoseCondition
                {
                    Scenario = scenario, Condition = condition, Coverage = coverage,
                    TruthKind = truthKind, Distance = distance, Yaw = yaw, Pitch = pitch,
                    Roll = roll, BackgroundGray = background, CrackGray = crackGray,
                    Jitter = jitter
                };
            }

            // Repeat identical input five times.
            for (int i = 0; i < 5; i++)
            {
                PoseCondition c = Base("repeat_identical", "identical_" + i, "full",
                    4f, 0f, 0f, 0f, 120, 10, Vector3.zero);
                rows.Add(Capture(runId, c, i, probe, target, diagonal));
            }

            // Controlled re-acquisition jitter at the same nominal pose.
            float[] yawJitter = { .20f, -.15f, .10f, -.20f, .15f };
            Vector3[] positionJitter =
            {
                new Vector3(.003f, .002f, .004f), new Vector3(-.002f, .001f, -.003f),
                new Vector3(.001f, -.002f, .002f), new Vector3(-.003f, -.001f, .001f),
                new Vector3(.002f, .002f, -.002f)
            };
            for (int i = 0; i < positionJitter.Length; i++)
            {
                PoseCondition c = Base("repeat_reacquire_jitter", "jitter_" + i, "full",
                    4f, yawJitter[i], 0f, 0f, 120, 10, positionJitter[i]);
                rows.Add(Capture(runId, c, i, probe, target, diagonal));
            }

            // Controlled lighting change, same pose and target.
            rows.Add(Capture(runId, Base("condition_lighting", "background_90", "full",
                4f, 0f, 0f, 0f, 90, 10, Vector3.zero), 0, probe, target, diagonal));
            rows.Add(Capture(runId, Base("condition_lighting", "background_150", "full",
                4f, 0f, 0f, 0f, 150, 10, Vector3.zero), 0, probe, target, diagonal));
            rows.Add(Capture(runId, Base("condition_low_contrast", "crack_80_on_120", "full",
                4f, 0f, 0f, 0f, 120, 80, Vector3.zero), 0, probe, target, diagonal));

            // Controlled viewpoint changes around the same fixed target.
            foreach (float yaw in new[] { 15f, 30f, 38f })
                rows.Add(Capture(runId, Base("viewpoint_yaw", "yaw_" + yaw.ToString("F0", CultureInfo.InvariantCulture),
                    "full", 4f, yaw, 0f, 0f, 120, 10, Vector3.zero), 0, probe, target, diagonal));
            foreach (float distance in new[] { 3f, 5f })
                rows.Add(Capture(runId, Base("viewpoint_distance", "distance_" + distance.ToString("F0", CultureInfo.InvariantCulture),
                    "full", distance, 0f, 0f, 0f, 120, 10, Vector3.zero), 0, probe, target, diagonal));
            foreach (float pitch in new[] { 10f, -10f })
                rows.Add(Capture(runId, Base("viewpoint_pitch", "pitch_" + pitch.ToString("F0", CultureInfo.InvariantCulture),
                    "full", 4f, 0f, pitch, 0f, 120, 10, Vector3.zero), 0, probe, target, diagonal));
            foreach (float roll in new[] { 10f, -10f })
                rows.Add(Capture(runId, Base("viewpoint_roll", "roll_" + roll.ToString("F0", CultureInfo.InvariantCulture),
                    "full", 4f, 0f, 0f, roll, 120, 10, Vector3.zero), 0, probe, target, diagonal));

            // Full and partial coverage on controlled synthetic geometry.
            rows.Add(Capture(runId, Base("coverage_partial_clip", "top_frame_clip", "partial_boundary_clip",
                4f, 0f, 0f, 0f, 120, 10, Vector3.zero), 0, probe, target, clipped));
            rows.Add(Capture(runId, Base("coverage_partial_gap", "occlusion_gap", "partial_occlusion_gap",
                4f, 0f, 0f, 0f, 120, 10, Vector3.zero), 0, probe, target, gap));

            // Sanity checks use public Estimate output only; no assessment tolerance is activated.
            Row BaselineRow(string scenario, string condition) =>
                rows.Find(r => r.Scenario == scenario && r.Condition == condition);

            var repeated = rows.FindAll(r => r.Scenario == "repeat_identical");
            bool identical = repeated.Count == 5 && repeated[0].EstimatedMm > 0f;
            foreach (Row r in repeated)
                identical &= r.Status == repeated[0].Status &&
                    Mathf.Approximately(r.EstimatedMm, repeated[0].EstimatedMm) &&
                    r.Components == repeated[0].Components &&
                    r.Segments == repeated[0].Segments;
            checks.Add(MakeCheck("repeat_identical_deterministic", identical,
                repeated.Count > 0 ? repeated[0].EstimatedMm.ToString("F3", CultureInfo.InvariantCulture) + " mm, " + repeated[0].Status : "no rows"));

            Row b = repeated[0];
            checks.Add(MakeCheck("full_baseline_estimated_within_8pct",
                b.Status == "estimated" && Mathf.Abs(b.ErrorPercent) < 8f,
                b.EstimatedMm.ToString("F3", CultureInfo.InvariantCulture) + " mm vs " +
                b.KnownMm.ToString("F3", CultureInfo.InvariantCulture) + " mm, " +
                b.ErrorPercent.ToString("F2", CultureInfo.InvariantCulture) + "%"));

            Row oblique = BaselineRow("viewpoint_yaw", "yaw_38");
            checks.Add(MakeCheck("oblique_38_estimated_within_8pct",
                oblique != null && oblique.Status == "estimated" && Mathf.Abs(oblique.ErrorPercent) < 8f,
                oblique == null ? "no row" : oblique.EstimatedMm.ToString("F3", CultureInfo.InvariantCulture) +
                " mm, " + oblique.ErrorPercent.ToString("F2", CultureInfo.InvariantCulture) + "%"));

            Row lowContrast = BaselineRow("condition_low_contrast", "crack_80_on_120");
            checks.Add(MakeCheck("low_contrast_records_unavailable",
                lowContrast != null && lowContrast.Status == "unavailable" && lowContrast.EstimatedMm < 0f,
                lowContrast == null ? "no row" : lowContrast.Status + " / " + lowContrast.Reason));

            Row clip = BaselineRow("coverage_partial_clip", "top_frame_clip");
            checks.Add(MakeCheck("partial_clip_marked_partial",
                clip != null && clip.Status == "partial" && clip.Clipped && clip.EstimatedMm > 0f,
                clip == null ? "no row" : clip.EstimatedMm.ToString("F3", CultureInfo.InvariantCulture) +
                " mm vs visible " + clip.KnownMm.ToString("F3", CultureInfo.InvariantCulture) + " mm, " +
                clip.ErrorPercent.ToString("F2", CultureInfo.InvariantCulture) + "%"));

            Row gapRow = BaselineRow("coverage_partial_gap", "occlusion_gap");
            checks.Add(MakeCheck("partial_gap_marked_partial_two_components",
                gapRow != null && gapRow.Status == "partial" && gapRow.Components == 2 &&
                Mathf.Abs(gapRow.ErrorPercent) < 8f,
                gapRow == null ? "no row" : gapRow.EstimatedMm.ToString("F3", CultureInfo.InvariantCulture) +
                " mm vs visible " + gapRow.KnownMm.ToString("F3", CultureInfo.InvariantCulture) + " mm, " +
                gapRow.ErrorPercent.ToString("F2", CultureInfo.InvariantCulture) + "%"));

            foreach (Row r in rows)
                if (r.Scenario != "condition_low_contrast")
                    checks.Add(MakeCheck("usable_status_" + r.Scenario + "_" + r.Condition,
                        r.Status == "estimated" || r.Status == "partial",
                        r.Status + " / " + r.Reason));

            WriteRawCsv(Path.Combine(outDir, "raw.csv"), rows);
            WriteSummary(Path.Combine(outDir, "summary.json"), runId, rows, checks);
            Log.AppendLine("B1 output=" + outDir);
            Debug.Log(Log.ToString());
            foreach (CheckResult c in checks)
                Debug.Log((c.Pass ? "B1 PASS " : "B1 FAIL ") + c.Name + " :: " + c.Detail);
            bool allPass = true;
            foreach (CheckResult c in checks) allPass &= c.Pass;
            if (!allPass) throw new Exception("B1 measurement checks failed");
            Debug.Log("B1_MEASUREMENT_OK rows=" + rows.Count + " path=" + outDir);
        }
        finally
        {
            if (wall != null) UnityEngine.Object.DestroyImmediate(wall);
        }
    }

    static Row Capture(string runId, PoseCondition c, int repeat, Sample probe,
        Vector3 target, List<CrackPart> parts)
    {
        Quaternion rotation = Quaternion.Euler(c.Pitch, c.Yaw, c.Roll);
        Vector3 position = target - rotation * Vector3.forward * c.Distance + c.Jitter;
        var pose = new PatrolDetection.Pose
        {
            camera = "B1 synthetic",
            position = position,
            rotation = rotation,
            projection = Matrix4x4.Perspective(2f * Mathf.Atan(.6f) * Mathf.Rad2Deg, Width / (float)Height, .1f, 30f)
        };
        probe.poses[0] = pose;

        byte[] rgb = Render(pose, parts, c.BackgroundGray, c.CrackGray, out Box roi, out float knownVisibleMm);
        CrackLength m = CrackLength.Estimate(probe, 0, roi, rgb);
        float errorMm = m.millimetres > 0f ? m.millimetres - knownVisibleMm : float.NaN;
        float errorPercent = m.millimetres > 0f ? 100f * errorMm / knownVisibleMm : float.NaN;

        Log.AppendLine("B1 row " + c.Scenario + "/" + c.Condition + " => " +
            m.millimetres.ToString("F2", CultureInfo.InvariantCulture) + " mm " + m.status +
            " (" + m.reason + ")");

        return new Row
        {
            Run = runId, Scenario = c.Scenario, Condition = c.Condition, Repeat = repeat,
            Coverage = c.Coverage, TruthKind = c.TruthKind,
            KnownMm = knownVisibleMm, EstimatedMm = m.millimetres,
            ErrorMm = errorMm, ErrorPercent = errorPercent,
            Status = m.status, Reason = m.reason,
            Components = m.components, Segments = m.segments.Count,
            SkeletonPixels = m.skeletonPixels, Unprojected = m.unprojected,
            Clipped = m.clipped, Threshold = m.threshold,
            Distance = c.Distance, Yaw = c.Yaw, Pitch = c.Pitch, Roll = c.Roll,
            Camera = position, BackgroundGray = c.BackgroundGray, CrackGray = c.CrackGray
        };
    }

    static byte[] Render(PatrolDetection.Pose pose, List<CrackPart> parts, int background, int crackGray,
        out Box roi, out float knownVisibleMm)
    {
        var rgb = new byte[Width * Height * 3];
        for (int i = 0; i < rgb.Length; i++) rgb[i] = (byte)background;
        int minX = Width, minY = Height, maxX = -1, maxY = -1;
        double visibleMetres = 0.0;
        const int samples = 2000;
        foreach (CrackPart part in parts)
        {
            int visibleSamples = 0;
            for (int j = 0; j < samples; j++)
            {
                float t = j / (float)samples;
                Vector3 world = Vector3.Lerp(part.a, part.b, t);
                Vector2 p = Project(pose, world);
                int u = Mathf.RoundToInt(p.x), v = Mathf.RoundToInt(p.y);
                if (!(p.x >= 0f && p.x <= Width - 1 && p.y >= 0f && p.y <= Height - 1)) continue;
                visibleSamples++;
                for (int dy = -1; dy <= 1; dy++)
                for (int dx = -1; dx <= 1; dx++)
                {
                    int x = u + dx, y = v + dy;
                    if (x < 0 || x >= Width || y < 0 || y >= Height) continue;
                    int index = 3 * ((Height - 1 - y) * Width + x);
                    rgb[index] = rgb[index + 1] = rgb[index + 2] = (byte)crackGray;
                    minX = Math.Min(minX, x); minY = Math.Min(minY, y);
                    maxX = Math.Max(maxX, x); maxY = Math.Max(maxY, y);
                }
            }
            visibleMetres += part.Metres * (visibleSamples / (double)samples);
        }
        knownVisibleMm = (float)(visibleMetres * 1000.0);
        if (maxX < minX || maxY < minY) throw new Exception("Fixture crack did not render inside the image");
        roi = new Box { label = "crack", wall = "right", x = minX, y = minY, w = maxX + 1 - minX, h = maxY + 1 - minY };
        return rgb;
    }

    static Vector2 Project(PatrolDetection.Pose p, Vector3 world)
    {
        Vector3 local = Quaternion.Inverse(p.rotation) * (world - p.position);
        float ndcX = local.x / local.z * p.projection.m00;
        float ndcY = local.y / local.z * p.projection.m11;
        return new Vector2(((ndcX - p.projection.m02 + 1f) * .5f) * Width,
            ((1f + p.projection.m12 - ndcY) * .5f) * Height);
    }

    static CheckResult MakeCheck(string name, bool pass, string detail)
    {
        return new CheckResult { Name = name, Pass = pass, Detail = detail };
    }

    static string F(float value) => value.ToString("F4", CultureInfo.InvariantCulture);

    static string Escape(string value)
    {
        if (value == null) return "";
        return value.Replace("\"", "\"\"");
    }

    static void WriteRawCsv(string path, List<Row> rows)
    {
        var sb = new StringBuilder();
        sb.AppendLine("run_id,scenario,condition,repeat,fixture_kind,truth_kind,coverage," +
            "known_visible_mm,estimated_mm,error_mm,error_percent,status,reason," +
            "components,segments,skeleton_pixels,unprojected,clipped,threshold," +
            "distance_m,yaw_deg,pitch_deg,roll_deg,camera_x,camera_y,camera_z," +
            "background_gray,crack_gray");
        foreach (Row r in rows)
        {
            sb.Append(Escape(r.Run)).Append(',')
                .Append(Escape(r.Scenario)).Append(',')
                .Append(Escape(r.Condition)).Append(',')
                .Append(r.Repeat.ToString(CultureInfo.InvariantCulture)).Append(',')
                .Append("synthetic_plain_wall_crack").Append(',')
                .Append(Escape(r.TruthKind)).Append(',')
                .Append(Escape(r.Coverage)).Append(',')
                .Append(F(r.KnownMm)).Append(',')
                .Append(F(r.EstimatedMm)).Append(',')
                .Append(float.IsNaN(r.ErrorMm) ? "" : F(r.ErrorMm)).Append(',')
                .Append(float.IsNaN(r.ErrorPercent) ? "" : r.ErrorPercent.ToString("F3", CultureInfo.InvariantCulture)).Append(',')
                .Append(Escape(r.Status)).Append(',')
                .Append('"').Append(Escape(r.Reason)).Append('"').Append(',')
                .Append(r.Components.ToString(CultureInfo.InvariantCulture)).Append(',')
                .Append(r.Segments.ToString(CultureInfo.InvariantCulture)).Append(',')
                .Append(r.SkeletonPixels.ToString(CultureInfo.InvariantCulture)).Append(',')
                .Append(r.Unprojected.ToString(CultureInfo.InvariantCulture)).Append(',')
                .Append(r.Clipped ? "true" : "false").Append(',')
                .Append(r.Threshold.ToString(CultureInfo.InvariantCulture)).Append(',')
                .Append(F(r.Distance)).Append(',')
                .Append(F(r.Yaw)).Append(',')
                .Append(F(r.Pitch)).Append(',')
                .Append(F(r.Roll)).Append(',')
                .Append(F(r.Camera.x)).Append(',')
                .Append(F(r.Camera.y)).Append(',')
                .Append(F(r.Camera.z)).Append(',')
                .Append(r.BackgroundGray.ToString(CultureInfo.InvariantCulture)).Append(',')
                .Append(r.CrackGray.ToString(CultureInfo.InvariantCulture)).AppendLine();
        }
        File.WriteAllText(path, sb.ToString(), new UTF8Encoding(false));
    }

    static void WriteSummary(string path, string runId, List<Row> rows, List<CheckResult> checks)
    {
        var sb = new StringBuilder();
        sb.AppendLine("{");
        sb.AppendLine("  \"run_id\": \"" + Escape(runId) + "\",");
        sb.AppendLine("  \"generated_utc\": \"" + DateTime.UtcNow.ToString("o", CultureInfo.InvariantCulture) + "\",");
        sb.AppendLine("  \"fixture\": \"controlled synthetic plain wall with painted crack segments; not field data\",");
        sb.AppendLine("  \"truth_boundary\": \"" + Escape(TruthBoundary) + "\",");
        sb.AppendLine("  \"rows\": " + rows.Count.ToString(CultureInfo.InvariantCulture) + ",");
        sb.AppendLine("  \"checks\": [");
        for (int i = 0; i < checks.Count; i++)
        {
            CheckResult c = checks[i];
            sb.Append("    {\"name\": \"").Append(Escape(c.Name))
                .Append("\", \"pass\": ").Append(c.Pass ? "true" : "false")
                .Append(", \"detail\": \"").Append(Escape(c.Detail)).Append("\"}")
                .AppendLine(i + 1 < checks.Count ? "," : "");
        }
        sb.AppendLine("  ]");
        sb.AppendLine("}");
        File.WriteAllText(path, sb.ToString(), new UTF8Encoding(false));
    }
}
