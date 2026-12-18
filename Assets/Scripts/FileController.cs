using SFB;
using System.Collections;
using System.Collections.Generic;
using UnityEngine;
using System.IO;
using System;

public class FileController : MonoBehaviour
{
    public void ImportFromFile()
    {
        var paths = StandaloneFileBrowser.OpenFilePanel("Import File", "", "", false);
        if (paths.Length > 0)
        {
            string jsonString = File.ReadAllText(paths[0]);
            Config.Instance = JsonUtility.FromJson<Config>(jsonString);
            ConfigController.ImportConfig();
        }
    }

    public void ExportToFile()
    {
        Config cfg = Config.Instance;
        string jsonString = JsonUtility.ToJson(cfg, true);
        var path = StandaloneFileBrowser.SaveFilePanel("Export File", "", cfg.name, "json");
        if (!string.IsNullOrEmpty(path))
        {
            File.WriteAllText(path, jsonString);
        }
    }
}
