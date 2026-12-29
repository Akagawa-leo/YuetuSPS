using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text.RegularExpressions;
using UnityEngine;

[Serializable]
public sealed class ExperimentRecord
{
    public string experimentId = "";
    public string name = "";
    public string scheme = "fixed"; // "fixed" | "random"
    public int totalDays = 30;
    public int randomSeed = 82631;
    public int randomCount = 12;
    public bool fixedCrackCoupled;
    public bool crackLabEnabled = true;
    public string manualConfigFile = "";
    public string patrolRoot = "";
    public string createdAt = "";
    public string updatedAt = "";
    public int lastDay = 1;
    public PatrolSchedule.Snapshot schedule;
}

public sealed class ExperimentSummary
{
    public string experimentId;
    public string name;
    public string scheme;
    public int totalDays;
    public string updatedAt;
    public int completedTrips;
    public int observationCount;
    public bool hasInterruptedPlan;
    public bool isLegacyDiscovered;
    public ExperimentRecord record;
}

/// <summary>
/// Persists and discovers local experiments under LocalData/Experiments/,
/// plus legacy recorded experiments under PatrolDetection.Root/Inspection/exp-* and LocalData/病害配置/C01-*.json.
/// Never runs per-frame; invoked on save, task completion, or when opening the history panel.
/// </summary>
public sealed class SavedManualConfigSummary
{
    public string filePath;
    public string fileName;
    public string experimentId;
    public string savedAt;
    public int itemCount;
    public List<string> previewLines = new List<string>();
}

public static class ExperimentCatalog
{
    public static string NewId(string prefix = "EXP")
    {
        return $"{prefix}-{DateTime.Now:yyyyMMdd-HHmmss}-{Guid.NewGuid().ToString("N").Substring(0, 6)}";
    }

    public static string SafeFileName(string id)
    {
        string clean = Regex.Replace(id ?? "", @"[^A-Za-z0-9_-]", "_");
        if (string.IsNullOrEmpty(clean)) clean = "exp";
        return clean.Length > 80 ? clean.Substring(0, 80) : clean;
    }

    public static string RecordPath(string dir, string experimentId) =>
        Path.Combine(dir, SafeFileName(experimentId) + ".json");

    public static void Save(string dir, ExperimentRecord record)
    {
        if (string.IsNullOrEmpty(dir) || record == null || string.IsNullOrEmpty(record.experimentId)) return;
        Directory.CreateDirectory(dir);
        string now = DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss");
        if (string.IsNullOrEmpty(record.createdAt)) record.createdAt = now;
        record.updatedAt = now;
        string path = RecordPath(dir, record.experimentId);
        string tmp = path + ".tmp";
        File.WriteAllText(tmp, JsonUtility.ToJson(record, true));
        if (File.Exists(path)) File.Replace(tmp, path, null);
        else File.Move(tmp, path);
    }

    public static ExperimentRecord Load(string dir, string experimentId)
    {
        if (string.IsNullOrEmpty(dir) || string.IsNullOrEmpty(experimentId)) return null;
        string path = RecordPath(dir, experimentId);
        if (!File.Exists(path)) return null;
        try { return JsonUtility.FromJson<ExperimentRecord>(File.ReadAllText(path)); }
        catch (Exception ex) { Debug.LogWarning("Invalid experiment record " + path + ": " + ex.Message); return null; }
    }

    public static bool Delete(string dir, string experimentId, string activeExperimentId, out string error)
    {
        error = "";
        if (string.IsNullOrEmpty(dir) || string.IsNullOrWhiteSpace(experimentId))
        {
            error = "未指定要删除的实验配置。";
            return false;
        }
        if (!string.IsNullOrEmpty(activeExperimentId) &&
            string.Equals(experimentId, activeExperimentId, StringComparison.Ordinal))
        {
            error = "当前正在使用该实验，请先切换到其他实验后再删除。";
            return false;
        }
        string fullDir = Path.GetFullPath(dir);
        string path = Path.GetFullPath(RecordPath(fullDir, experimentId));
        if (!path.StartsWith(fullDir + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
        {
            error = "文件路径无效，已拒绝删除。";
            return false;
        }
        if (!File.Exists(path))
        {
            error = "找不到该已保存的实验配置文件。";
            return false;
        }
        try
        {
            File.Delete(path);
            return true;
        }
        catch (Exception ex)
        {
            error = "删除失败：" + ex.Message;
            return false;
        }
    }

    [Serializable]
    class ManualConfigPreviewItem
    {
        public string id, type, wall;
        public float metres, heightOrX;
        public int firstDay;
    }

    [Serializable]
    class ManualConfigPreview
    {
        public string experiment;
        public List<ManualConfigPreviewItem> items;
    }

    public static List<SavedManualConfigSummary> ListManualConfigs(string manualConfigDir)
    {
        var list = new List<SavedManualConfigSummary>();
        if (string.IsNullOrEmpty(manualConfigDir) || !Directory.Exists(manualConfigDir)) return list;
        var files = Directory.GetFiles(manualConfigDir, "C01-*.json");
        Array.Sort(files, StringComparer.Ordinal);
        for (int i = files.Length - 1; i >= 0; i--)
        {
            string file = files[i];
            try
            {
                var parsed = JsonUtility.FromJson<ManualConfigPreview>(File.ReadAllText(file));
                if (parsed == null || string.IsNullOrEmpty(parsed.experiment) || parsed.items == null) continue;
                var summary = new SavedManualConfigSummary
                {
                    filePath = Path.GetFullPath(file),
                    fileName = Path.GetFileName(file),
                    experimentId = parsed.experiment,
                    savedAt = File.GetLastWriteTime(file).ToString("yyyy-MM-dd HH:mm:ss"),
                    itemCount = parsed.items.Count
                };
                foreach (var it in parsed.items)
                {
                    string axis = it.wall == "顶部" ? $"横向 {it.heightOrX:0.##}m" : $"高 {it.heightOrX:0.##}m";
                    summary.previewLines.Add($"{it.wall} {it.metres:0.##}m ({axis}) · {it.type} · 第{it.firstDay}天出现");
                }
                list.Add(summary);
            }
            catch (Exception ex) { Debug.LogWarning("Skip invalid manual config " + file + ": " + ex.Message); }
        }
        return list;
    }

    public static bool DeleteManualConfig(string manualConfigDir, string filePath, string activeLockedPath, out string error)
    {
        error = "";
        if (string.IsNullOrEmpty(manualConfigDir) || string.IsNullOrWhiteSpace(filePath))
        {
            error = "未指定要删除的手动配置文件。";
            return false;
        }
        string fullDir = Path.GetFullPath(manualConfigDir);
        string fullPath = Path.GetFullPath(filePath);
        string name = Path.GetFileName(fullPath);
        if (!fullPath.StartsWith(fullDir + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase) ||
            !name.StartsWith("C01-", StringComparison.OrdinalIgnoreCase) ||
            !name.EndsWith(".json", StringComparison.OrdinalIgnoreCase))
        {
            error = "仅允许删除本机病害配置目录中的 C01-*.json 保存文件。";
            return false;
        }
        if (!string.IsNullOrEmpty(activeLockedPath) &&
            string.Equals(fullPath, Path.GetFullPath(activeLockedPath), StringComparison.OrdinalIgnoreCase))
        {
            error = "该配置正被当前已锁定方案使用，请先切换方案或复制后编辑，再删除。";
            return false;
        }
        if (!File.Exists(fullPath))
        {
            error = "该配置文件已不存在。";
            return false;
        }
        try
        {
            File.Delete(fullPath);
            return true;
        }
        catch (Exception ex)
        {
            error = "删除失败：" + ex.Message;
            return false;
        }
    }

    public static (int trips, int observations, int maxDay) InspectDiskRecords(string patrolRoot, string experimentId)
    {
        int trips = 0, obs = 0, maxDay = 1;
        if (string.IsNullOrEmpty(patrolRoot) || string.IsNullOrEmpty(experimentId) || !Directory.Exists(patrolRoot))
            return (0, 0, 1);

        string tasksDir = Path.Combine(patrolRoot, "tasks");
        if (Directory.Exists(tasksDir))
        {
            foreach (string file in Directory.GetFiles(tasksDir, "T*.json"))
            {
                try
                {
                    var task = JsonUtility.FromJson<PatrolTaskRecord>(File.ReadAllText(file));
                    if (task != null && task.experiment == experimentId && task.day >= 2)
                    {
                        trips++;
                        if (task.day > maxDay) maxDay = task.day;
                    }
                }
                catch { }
            }
        }

        string safeExp = SafeFileName(experimentId);
        string expObsCsv = Path.Combine(patrolRoot, "Inspection", "exp-" + safeExp, "observations.csv");
        if (File.Exists(expObsCsv))
        {
            try
            {
                int lines = File.ReadLines(expObsCsv).Count();
                obs = Math.Max(0, lines - 1);
            }
            catch { }
        }
        else
        {
            string obsDir = Path.Combine(patrolRoot, "Inspection", "exp-" + safeExp, "observations");
            if (Directory.Exists(obsDir))
            {
                try { obs = Directory.GetFiles(obsDir, "*.json").Length; }
                catch { }
            }
        }
        return (trips, obs, maxDay);
    }

    public static List<ExperimentSummary> ListAll(string experimentsDir, string patrolRoot, string manualConfigDir)
    {
        var byId = new Dictionary<string, ExperimentSummary>(StringComparer.Ordinal);

        if (!string.IsNullOrEmpty(experimentsDir) && Directory.Exists(experimentsDir))
        {
            foreach (string file in Directory.GetFiles(experimentsDir, "*.json"))
            {
                try
                {
                    var rec = JsonUtility.FromJson<ExperimentRecord>(File.ReadAllText(file));
                    if (rec == null || string.IsNullOrEmpty(rec.experimentId)) continue;
                    string root = !string.IsNullOrEmpty(rec.patrolRoot) && Directory.Exists(rec.patrolRoot)
                        ? rec.patrolRoot : patrolRoot;
                    var stats = InspectDiskRecords(root, rec.experimentId);
                    int schedTrips = rec.schedule?.days?.Sum(d => Math.Max(0, d.completedTrips)) ?? 0;
                    bool interrupted = rec.schedule != null && (
                        rec.schedule.state == (int)PatrolPlanState.Interrupted ||
                        (rec.schedule.days != null && rec.schedule.days.Any(d => d.status == (int)PatrolDayStatus.Interrupted)));
                    byId[rec.experimentId] = new ExperimentSummary
                    {
                        experimentId = rec.experimentId,
                        name = string.IsNullOrEmpty(rec.name) ? rec.experimentId : rec.name,
                        scheme = rec.scheme == "random" ? "random" : "fixed",
                        totalDays = Math.Clamp(rec.totalDays > 0 ? rec.totalDays : 30, 1, 30),
                        updatedAt = string.IsNullOrEmpty(rec.updatedAt) ? File.GetLastWriteTime(file).ToString("yyyy-MM-dd HH:mm:ss") : rec.updatedAt,
                        completedTrips = Math.Max(stats.trips, schedTrips),
                        observationCount = stats.observations,
                        hasInterruptedPlan = interrupted,
                        isLegacyDiscovered = false,
                        record = rec
                    };
                }
                catch (Exception ex) { Debug.LogWarning("Skipping experiment file " + file + ": " + ex.Message); }
            }
        }

        // Discover historical Inspection/exp-* folders so prior UI03/C01/fixed records can also be reopened.
        if (!string.IsNullOrEmpty(patrolRoot))
        {
            string inspDir = Path.Combine(patrolRoot, "Inspection");
            if (Directory.Exists(inspDir))
            {
                foreach (string dir in Directory.GetDirectories(inspDir, "exp-*"))
                {
                    string folderName = Path.GetFileName(dir);
                    if (folderName.Length <= 4) continue;
                    string expId = folderName.Substring(4);
                    if (byId.ContainsKey(expId)) continue;
                    var stats = InspectDiskRecords(patrolRoot, expId);
                    if (stats.trips == 0 && stats.observations == 0) continue;
                    string manualFile = "";
                    if (!string.IsNullOrEmpty(manualConfigDir))
                    {
                        string candidate = Path.Combine(manualConfigDir, expId + ".json");
                        if (File.Exists(candidate)) manualFile = candidate;
                    }
                    int inferredDays = stats.maxDay <= 3 ? 3 : 30;
                    var rec = new ExperimentRecord
                    {
                        experimentId = expId,
                        name = !string.IsNullOrEmpty(manualFile) ? $"历史手动实验 ({expId.Substring(0, Math.Min(16, expId.Length))})"
                            : $"历史巡检记录 ({expId.Substring(0, Math.Min(10, expId.Length))})",
                        scheme = "fixed",
                        totalDays = inferredDays,
                        manualConfigFile = manualFile,
                        patrolRoot = patrolRoot,
                        updatedAt = Directory.GetLastWriteTime(dir).ToString("yyyy-MM-dd HH:mm:ss"),
                        lastDay = Math.Max(1, stats.maxDay)
                    };
                    byId[expId] = new ExperimentSummary
                    {
                        experimentId = expId,
                        name = rec.name,
                        scheme = "fixed",
                        totalDays = inferredDays,
                        updatedAt = rec.updatedAt,
                        completedTrips = stats.trips,
                        observationCount = stats.observations,
                        hasInterruptedPlan = false,
                        isLegacyDiscovered = true,
                        record = rec
                    };
                }
            }
        }

        return byId.Values
            .OrderByDescending(x => x.updatedAt, StringComparer.Ordinal)
            .ToList();
    }
}
