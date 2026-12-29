using System;
using System.Collections.Generic;
using System.IO;
using UnityEngine;
using Process = System.Diagnostics.Process;

// Solve once per local material and schedule. No solver process on the render path.
public static class SiteEvolution
{
    [Serializable] public class Segment
    {
        public float ax, ay, bx, by, opening;
        public int second, branch;
        public bool tip;
    }

    [Serializable] public class Morphology
    {
        public int root, forks;
        public float spanMm, widthNorm, heightNorm;
        public Segment[] segments;

        public int VisibleCount(double seconds)
        {
            if (segments == null || segments.Length == 0 || seconds < segments[0].second) return 0;
            int lo = 0, hi = segments.Length;
            while (lo < hi)
            {
                int mid = (lo + hi) >> 1;
                if (segments[mid].second <= seconds) lo = mid + 1;
                else hi = mid;
            }
            return lo;
        }

        public int VisibleBranchCount(double seconds)
        {
            int count = VisibleCount(seconds);
            int branches = 0;
            for (int i = 0; i < count; i++)
                if (segments[i].branch > 0) branches++;
            return branches;
        }

        public bool IsValid(int start)
        {
            if (segments == null || segments.Length == 0 || !(spanMm > 0)) return false;
            int prev = start;
            for (int i = 0; i < segments.Length; i++)
            {
                var s = segments[i];
                if (s == null || s.second < prev ||
                    !float.IsFinite(s.ax) || !float.IsFinite(s.ay) ||
                    !float.IsFinite(s.bx) || !float.IsFinite(s.by) ||
                    !float.IsFinite(s.opening) || s.opening <= 0)
                    return false;
                prev = s.second;
            }
            return segments[0].second == start;
        }

        public Morphology Clone()
        {
            var copy = new Morphology
            {
                root = root,
                forks = forks,
                spanMm = spanMm,
                widthNorm = widthNorm,
                heightNorm = heightNorm,
                segments = segments == null ? null : new Segment[segments.Length]
            };
            if (segments != null)
            {
                for (int i = 0; i < segments.Length; i++)
                {
                    var s = segments[i];
                    copy.segments[i] = new Segment
                    {
                        ax = s.ax, ay = s.ay, bx = s.bx, by = s.by,
                        opening = s.opening, second = s.second, branch = s.branch, tip = s.tip
                    };
                }
            }
            return copy;
        }
    }

    [Serializable] public class CouplingInfo
    {
        public bool enabled;
        public int breakthroughSecond = -1;
        public float headM;
        public float breakthroughApertureMm;
        public float breakthroughLengthMm;
        public float peakPressurePa;
        public float peakVolumePerArea;
        public float peakConductanceGain;
        public float peakDegradation;
        public float locusU, locusV;

        public bool IsValid(int start) =>
            enabled &&
            float.IsFinite(headM) && headM >= 0f &&
            float.IsFinite(breakthroughApertureMm) && breakthroughApertureMm >= 0f &&
            float.IsFinite(breakthroughLengthMm) && breakthroughLengthMm >= 0f &&
            float.IsFinite(peakPressurePa) && peakPressurePa >= 0f &&
            float.IsFinite(peakVolumePerArea) && peakVolumePerArea >= 0f &&
            float.IsFinite(peakConductanceGain) && peakConductanceGain >= 0f &&
            float.IsFinite(peakDegradation) && peakDegradation >= 0f &&
            float.IsFinite(locusU) && locusU >= -0.5f && locusU <= 0.5f &&
            float.IsFinite(locusV) && locusV >= 0f && locusV <= 1f &&
            (breakthroughSecond < 0 || breakthroughSecond >= start);

        public CouplingInfo Clone() => (CouplingInfo)MemberwiseClone();
    }

    public sealed class Result
    {
        public ReplayGrowth.Key[] keys;
        public ReplayGrowth.Key[] seepageKeys;
        public Morphology morphology;
        public CouplingInfo coupling;
        public string engine;
        public uint seed;

        public Result Clone() => new Result
        {
            keys = keys == null ? null : (ReplayGrowth.Key[])keys.Clone(),
            seepageKeys = seepageKeys == null ? null : (ReplayGrowth.Key[])seepageKeys.Clone(),
            morphology = morphology?.Clone(),
            coupling = coupling?.Clone(),
            engine = engine,
            seed = seed
        };
    }

    [Serializable] class Input
    {
        public int wall, start, days;
        public float z, height, rate;
        public bool wet, coupled;
    }

    [Serializable] class Output
    {
        public ReplayGrowth.Key[] keys = null;
        public ReplayGrowth.Key[] seepageKeys = null;
        public Morphology morphology = null;
        public CouplingInfo coupling = null;
        public string engine = null;
        public uint seed;
    }

    static readonly Dictionary<string, Result> cache = new();

    public static ReplayGrowth.Key[] Solve(int wall, float z, float height, int start, bool wet, float rate = 1, int planDays = 0) =>
        SolveDetailed(wall, z, height, start, wet, rate, false, planDays).keys;

    public static Result SolveDetailed(int wall, float z, float height, int start, bool wet, float rate = 1, bool coupled = false, int planDays = 0)
    {
        if (coupled && wet) throw new ArgumentException("Coupled seepage applies to cracks only");
        int effectiveDays = planDays > 0 ? Math.Clamp(planDays, 1, 30) : ThreeDayReplay.ActiveTotalDays;
        int solverDays = effectiveDays <= 3 ? 3 : 30;
        int requiredEnd = effectiveDays * ReplayGrowth.Day - 1;
        var request = JsonUtility.ToJson(new Input
        {
            wall = wall,
            z = z,
            height = height,
            start = start,
            days = solverDays,
            wet = wet,
            coupled = coupled,
            rate = rate
        });
        if (cache.TryGetValue(request, out var saved)) return saved.Clone();
        string root = Path.GetFullPath(Path.Combine(Application.dataPath, ".."));
        string node = Environment.GetEnvironmentVariable("FULL_TUNNEL_NODE");
        if (string.IsNullOrEmpty(node)) node = File.Exists(@"D:\nodejs\node.exe") ? @"D:\nodejs\node.exe" : "node";
        using var process = new Process
        {
            StartInfo = new System.Diagnostics.ProcessStartInfo
            {
                FileName = node,
                WorkingDirectory = root,
                Arguments = "tools/cracklab-v4/longterm/site.cjs",
                UseShellExecute = false,
                CreateNoWindow = true,
                RedirectStandardInput = true,
                RedirectStandardOutput = true,
                RedirectStandardError = true
            }
        };
        process.Start();
        var output = process.StandardOutput.ReadToEndAsync();
        var errors = process.StandardError.ReadToEndAsync();
        process.StandardInput.WriteLine(request);
        process.StandardInput.Close();
        if (!process.WaitForExit(60000))
        {
            process.Kill();
            throw new TimeoutException("病害求解超时 " + request);
        }
        if (process.ExitCode != 0) throw new InvalidDataException(errors.Result);
        var parsed = JsonUtility.FromJson<Output>(output.Result);
        string expectedEngine = wet ? "tunnel42" : coupled ? "CrackLabV4+tunnel42" : "CrackLabV4";
        bool couplingOk = !coupled || (
            parsed != null &&
            parsed.coupling != null &&
            parsed.coupling.IsValid(start) &&
            (parsed.coupling.breakthroughSecond < 0 ||
                (ReplayGrowth.Valid(parsed.seepageKeys, start) &&
                 parsed.seepageKeys[0].second == parsed.coupling.breakthroughSecond)));
        if (parsed == null || parsed.engine != expectedEngine ||
            !ReplayGrowth.Valid(parsed.keys, start) || parsed.keys[0].second != start ||
            parsed.keys[^1].second < requiredEnd ||
            (!wet && (parsed.morphology == null || !parsed.morphology.IsValid(start))) ||
            !couplingOk)
            throw new InvalidDataException("病害求解结果无效 " + request);
        string dir = Path.Combine(root, "LocalData", "SiteEvolution");
        Directory.CreateDirectory(dir);
        string path = Path.Combine(dir, Guid.NewGuid().ToString("N") + ".json");
        File.WriteAllText(path, output.Result);
        Debug.Log("SITE_SOLVED " + path + " " + request);
        var entry = new Result
        {
            keys = parsed.keys,
            seepageKeys = coupled ? (parsed.seepageKeys ?? Array.Empty<ReplayGrowth.Key>()) : null,
            morphology = wet ? null : parsed.morphology,
            coupling = coupled ? parsed.coupling : null,
            engine = parsed.engine,
            seed = parsed.seed
        };
        cache[request] = entry.Clone();
        return entry;
    }
}
