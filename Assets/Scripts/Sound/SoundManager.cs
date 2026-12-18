using System;
using System.Collections.Generic;
using System.IO;
using UnityEngine;
using UnityEngine.Networking;

public class SoundManager : MonoBehaviour
{
    public static SoundManager Instance;

    public string soundFolderPath;

    // 缓存文件名 → AudioClip
    private Dictionary<string, AudioClip> audioCache = new Dictionary<string, AudioClip>();

    void Awake()
    {
        Instance = this;

#if UNITY_EDITOR
        soundFolderPath = Path.Combine(Application.dataPath, "Data/Sound");
        //Debug.Log("Sound folder path: " + soundFolderPath);
#else
        soundFolderPath = Path.Combine(Environment.CurrentDirectory, "Data/Sound");
#endif

        // 如果不存在则自动创建
        if (!Directory.Exists(soundFolderPath))
            Directory.CreateDirectory(soundFolderPath);
    }

    // 获取全部音频文件
    public List<string> GetAllAudioPaths()
    {
        List<string> files = new List<string>();
        files.AddRange(Directory.GetFiles(soundFolderPath, "*.wav"));
        files.AddRange(Directory.GetFiles(soundFolderPath, "*.mp3"));
        files.AddRange(Directory.GetFiles(soundFolderPath, "*.ogg"));
        //Debug.Log("Found " + files.Count + " audio files.");
        return files;
    }

    // 加载（或从缓存中取出）一个 AudioClip
    public AudioClip LoadAudioClip(string path)
    {
        if (!File.Exists(path))
        {
            Debug.LogError("Audio file not found: " + path);
            return null;
        }

        string url = "file://" + path;

        using (UnityWebRequest uwr = UnityWebRequestMultimedia.GetAudioClip(url, AudioType.WAV))
        {
            var op = uwr.SendWebRequest();

            while (!op.isDone) { }

            if (uwr.result != UnityWebRequest.Result.Success)
            {
                Debug.LogError("Load error: " + uwr.error);
                return null;
            }

            return DownloadHandlerAudioClip.GetContent(uwr);
        }
    }

    // 按名称取音频（供其他 UI/系统使用）
    public AudioClip GetAudioByName(string fileName)
    {
        if (audioCache.ContainsKey(fileName))
            return audioCache[fileName];
        return null;
    }

    public List<SoundMeta> GetSoundMetas()
    {
        var list = new List<SoundMeta>();

        var files = Directory.GetFiles(soundFolderPath, "*.wav", SearchOption.TopDirectoryOnly);
        foreach (var f in files)
        {
            string name = Path.GetFileNameWithoutExtension(f);
            string rel = GetRelativePath(f);
            //Debug.Log("SoundMeta found: " + name + " | " + rel);
            var meta = new SoundMeta(name, rel);
            //meta.sprite = LoadSprite(f); // 会用缓存
            list.Add(meta);
        }
        return list;
    }

    public string GetRelativePath(string absolutePath)
    {
        if (absolutePath.StartsWith(soundFolderPath))
        {
            string rel = absolutePath.Substring(soundFolderPath.Length).TrimStart(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
            return rel.Replace('\\', '/'); // 标准化为 '/'
        }
        return absolutePath;
    }

}


public class SoundMeta
{
    public string type = "非法声音";      // 声音类别
    public string name;      // 声音名称
    public string relPath;  // 声音文件相对路径
    public SoundMeta(string name, string relPath)
    {
        //this.type = type;
        this.name = name;
        this.relPath = relPath;
    }
}