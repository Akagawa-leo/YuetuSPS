using System;
using System.Collections.Generic;
using System.IO;
using UnityEngine;

public class FlawImageManager : MonoBehaviour
{
    public static FlawImageManager Instance;

    // base folder: Data/Flaw 下包含多个类别子目录 e.g. Crack, Water
    public string baseFolder;

    // 缓存 相对路径 -> Sprite
    private Dictionary<string, Sprite> spriteCache = new Dictionary<string, Sprite>(StringComparer.OrdinalIgnoreCase);

    private void Awake()
    {
        Instance = this;

#if UNITY_EDITOR
        // 编辑器下取 Assets/Data/Flaw
        baseFolder = Path.Combine(Application.dataPath, "Data/Flaw");
#else
        // 运行时假设可执行目录下有 Data/Flaw
        baseFolder = Path.Combine(Environment.CurrentDirectory, "Data/Flaw");
#endif

        if (!Directory.Exists(baseFolder))
            Directory.CreateDirectory(baseFolder);
    }

    // 返回某个类别的所有图片绝对路径（不递归其它类别）
    public List<string> GetImagePathsForCategory(string category)
    {
        string catFolder = Path.Combine(baseFolder, category);
        if (!Directory.Exists(catFolder))
            return new List<string>();
        // 只读取 png/jpg
        var files = new List<string>();
        files.AddRange(Directory.GetFiles(catFolder, "*.png", SearchOption.TopDirectoryOnly));
        files.AddRange(Directory.GetFiles(catFolder, "*.jpg", SearchOption.TopDirectoryOnly));
        files.Sort(StringComparer.OrdinalIgnoreCase);
        return files;
    }

    // 返回给定类别的 FlawMeta 列表（并加载 Sprite 缓存）
    public List<FlawMeta> GetFlawMetasForCategory(string category)
    {
        var list = new List<FlawMeta>();
        string catFolder = Path.Combine(baseFolder, category);
        if (!Directory.Exists(catFolder)) return list;

        var files = Directory.GetFiles(catFolder, "*.png", SearchOption.TopDirectoryOnly);
        foreach (var f in files)
        {
            string name = Path.GetFileNameWithoutExtension(f);
            string rel = GetRelativePath(f);
            var meta = new FlawMeta(category, name, rel);
            meta.sprite = LoadSprite(f); // 会用缓存
            list.Add(meta);
        }
        return list;
    }

    // 返回基于 baseFolder 的相对路径（用于缓存 key）
    public string GetRelativePath(string absolutePath)
    {
        if (absolutePath.StartsWith(baseFolder))
        {
            string rel = absolutePath.Substring(baseFolder.Length).TrimStart(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
            return rel.Replace('\\', '/'); // 标准化为 '/'
        }
        return absolutePath;
    }

    // 加载并缓存 Sprite，key 使用相对路径
    public Sprite LoadSprite(string absolutePath)
    {
        if (!File.Exists(absolutePath))
        {
            Debug.LogWarning("FlawImageManager: file not found: " + absolutePath);
            return null;
        }

        string rel = GetRelativePath(absolutePath);

        if (spriteCache.TryGetValue(rel, out var cached))
            return cached;

        byte[] bytes = File.ReadAllBytes(absolutePath);
        Texture2D tex = new Texture2D(2, 2);
        tex.LoadImage(bytes);

        Sprite sprite = Sprite.Create(tex, new Rect(0, 0, tex.width, tex.height), new Vector2(0.5f, 0.5f));
        sprite.name = Path.GetFileNameWithoutExtension(absolutePath);

        spriteCache[rel] = sprite;
        return sprite;
    }

    // 通过相对路径获取 Sprite（如果已缓存）
    public Sprite GetSpriteByRelativePath(string relPath)
    {
        string normalized = relPath.Replace('\\', '/').TrimStart('/');
        if (spriteCache.TryGetValue(normalized, out var s))
            return s;
        // 如果未缓存，尝试加载
        string full = Path.Combine(baseFolder, relPath);
        if (File.Exists(full))
            return LoadSprite(full);
        return null;
    }

    // 清除某类别缓存（在刷新时调用）
    public void ClearCategoryCache(string category)
    {
        string prefix = category.Trim('/', '\\') + "/";
        var keys = new List<string>(spriteCache.Keys);
        foreach (var k in keys)
        {
            if (k.StartsWith(prefix, StringComparison.OrdinalIgnoreCase))
                spriteCache.Remove(k);
        }
    }

    // 可选：完全清缓存
    public void ClearAllCache()
    {
        spriteCache.Clear();
    }
}


// FlawMeta.cs
public class FlawMeta
{
    public string category;   // e.g. "Crack" or "Water"
    public string name;       // 文件名（不含扩展名）
    public string relPath;    // 相对于 baseFolder 的相对路径 e.g. "Crack/cr1.png"
    public UnityEngine.Sprite sprite;

    public FlawMeta(string category, string name, string relPath)
    {
        this.category = category;
        this.name = name;
        this.relPath = relPath;
    }
}
