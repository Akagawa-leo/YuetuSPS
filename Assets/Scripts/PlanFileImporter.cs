using System;
using System.Collections.Generic;
using System.IO;
using UnityEngine;

/// <summary>
/// Validates external defect scheme JSON files for UI05.4 ("更多 -> 从文件恢复病害方案").
/// Strictly separates scheme JSON from detection CSVs, photos, and model weights,
/// providing clear human-readable failure reasons and a preview before loading.
/// </summary>
public static class PlanFileImporter
{
    static readonly HashSet<string> TableExtensions = new HashSet<string>(StringComparer.OrdinalIgnoreCase)
    {
        ".csv", ".tsv", ".xls", ".xlsx"
    };

    static readonly HashSet<string> ImageExtensions = new HashSet<string>(StringComparer.OrdinalIgnoreCase)
    {
        ".png", ".jpg", ".jpeg", ".bmp", ".webp", ".tif", ".tiff"
    };

    static readonly HashSet<string> ModelExtensions = new HashSet<string>(StringComparer.OrdinalIgnoreCase)
    {
        ".onnx", ".pt", ".pth", ".ckpt", ".bin", ".weights", ".safetensors", ".pb", ".tflite"
    };

    static readonly string[] ValidWalls = { "右墙", "左墙", "顶部" };
    static readonly string[] ValidTypes = { "裂缝", "渗水" };

    [Serializable]
    class RawItem
    {
        public string id, type, wall;
        public float metres, heightOrX, sizeScale;
        public int firstDay;
    }

    [Serializable]
    class RawConfig
    {
        public string experiment, evolution;
        public List<RawItem> items;
    }

    public sealed class ImportPreview
    {
        public string filePath;
        public string fileName;
        public string experimentId;
        public string savedAt;
        public int itemCount;
        public List<string> itemSummaries = new List<string>();
    }

    public static bool ValidateExtension(string path, out string error)
    {
        error = "";
        if (string.IsNullOrWhiteSpace(path))
        {
            error = "请先选择或输入一个病害方案 JSON 文件路径。";
            return false;
        }
        string ext = Path.GetExtension(path.Trim());
        if (TableExtensions.Contains(ext))
        {
            error = $"不能导入 {ext} 文件：这是「导出数据表」（检测或统计表格），不是病害方案 JSON。";
            return false;
        }
        if (ImageExtensions.Contains(ext))
        {
            error = $"不能导入 {ext} 文件：这是照片或样图（属于「停车记录」），不是病害方案 JSON。";
            return false;
        }
        if (ModelExtensions.Contains(ext))
        {
            error = $"不能导入 {ext} 文件：这是神经网络模型权重，不能用于恢复病害方案。";
            return false;
        }
        if (!string.Equals(ext, ".json", StringComparison.OrdinalIgnoreCase))
        {
            error = $"不支持的文件类型（{(string.IsNullOrEmpty(ext) ? "无后缀" : ext)}）：仅接收兼容的病害方案 JSON 文件（.json）。";
            return false;
        }
        return true;
    }

    public static bool ValidateFile(string path, int maxDays, Func<int, float, float, bool> geometryValidator,
        out ImportPreview preview, out string error)
    {
        preview = null;
        if (!ValidateExtension(path, out error)) return false;
        string cleanPath = path.Trim().Trim('"');
        if (!File.Exists(cleanPath))
        {
            error = "找不到指定文件，请检查路径是否正确。";
            return false;
        }
        string text;
        try
        {
            var info = new FileInfo(cleanPath);
            if (info.Length == 0)
            {
                error = "文件内容为空，无法解析病害方案。";
                return false;
            }
            if (info.Length > 20 * 1024 * 1024)
            {
                error = "文件过大（超过 20 MB），不是有效的病害方案 JSON。";
                return false;
            }
            text = File.ReadAllText(cleanPath);
        }
        catch (Exception ex)
        {
            error = "读取文件失败：" + ex.Message;
            return false;
        }

        string trimmed = text.TrimStart();
        if (!trimmed.StartsWith("{", StringComparison.Ordinal))
        {
            error = "格式检查失败：文件不是有效的 JSON 对象（请确认不是 CSV 或其他文本文件）。";
            return false;
        }
        if (!trimmed.Contains("\"items\"", StringComparison.Ordinal))
        {
            error = "格式检查失败：该 JSON 不包含病害方案字段（items），可能不是病害方案文件（如任务记录或统计文件）。";
            return false;
        }

        RawConfig parsed;
        try
        {
            parsed = JsonUtility.FromJson<RawConfig>(text);
        }
        catch (Exception ex)
        {
            error = "JSON 语法错误，无法解析：" + ex.Message;
            return false;
        }

        if (parsed == null || parsed.items == null)
        {
            error = "格式检查失败：缺少有效的病害列表（items）。";
            return false;
        }
        if (parsed.items.Count == 0)
        {
            error = "该方案文件不包含任何手动病害点位（0 处），无需恢复。";
            return false;
        }

        int dayLimit = Math.Clamp(maxDays, 1, 30);
        var result = new ImportPreview
        {
            filePath = Path.GetFullPath(cleanPath),
            fileName = Path.GetFileName(cleanPath),
            experimentId = parsed.experiment ?? "",
            savedAt = File.GetLastWriteTime(cleanPath).ToString("yyyy-MM-dd HH:mm:ss"),
            itemCount = parsed.items.Count
        };

        for (int i = 0; i < parsed.items.Count; i++)
        {
            var it = parsed.items[i];
            int wallIdx = Array.IndexOf(ValidWalls, it.wall);
            if (wallIdx < 0)
            {
                error = $"格式检查失败：第 {i + 1} 处病害的墙面「{it.wall}」无效（应为右墙 / 左墙 / 顶部）。";
                return false;
            }
            if (Array.IndexOf(ValidTypes, it.type) < 0)
            {
                error = $"格式检查失败：第 {i + 1} 处病害的类型「{it.type}」无效（应为裂缝或渗水）。";
                return false;
            }
            if (!float.IsFinite(it.metres) || !float.IsFinite(it.heightOrX) ||
                it.metres < 0f || it.metres > 56f ||
                (wallIdx == 2 ? Mathf.Abs(it.heightOrX) > 6f : it.heightOrX < 0f || it.heightOrX > 10f))
            {
                error = $"格式检查失败：第 {i + 1} 处病害坐标超界（{it.wall} 里程 {it.metres:0.##}m，位置 {it.heightOrX:0.##}m）。";
                return false;
            }
            if (it.firstDay < 1 || it.firstDay > dayLimit)
            {
                error = $"周期不匹配：第 {i + 1} 处病害首次出现日为第 {it.firstDay} 天，超出当前实验周期（1–{dayLimit} 天）。可先将实验天数调大后再恢复。";
                return false;
            }
            if (geometryValidator != null && !geometryValidator(wallIdx, it.metres, it.heightOrX))
            {
                error = $"位置与当前隧道不匹配：第 {i + 1} 处病害（{it.wall} {it.metres:0.##}m）被设备遮挡或不在隧道内壁。";
                return false;
            }
            string axis = wallIdx == 2 ? $"横向 {it.heightOrX:0.##}m" : $"高度 {it.heightOrX:0.##}m";
            float sz = it.sizeScale > 0.05f ? it.sizeScale : 1f;
            string szText = Math.Abs(sz - 1f) < 0.02f ? "" : $" · {sz:0.##}×";
            result.itemSummaries.Add($"{it.type} · {it.wall} {it.metres:0.##}m ({axis}) · 第 {it.firstDay} 天{szText}");
        }

        preview = result;
        error = "";
        return true;
    }
}
