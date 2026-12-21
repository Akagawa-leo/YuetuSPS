using SFB;
using System;
using System.IO;
using UnityEngine;

public class FileController : MonoBehaviour
{
    public void ImportFromFile()
    {
        var paths = StandaloneFileBrowser.OpenFilePanel("Import File", "", "", false);
        if (paths != null && paths.Length > 0)
        {
            string jsonString = File.ReadAllText(paths[0]);
            try
            {
                SimulationRuntime.ImportJson(jsonString);
                ConfigController.RefreshInputs();
            }
            catch (Exception ex)
            {
                Debug.LogWarning("Config import rejected: " + ex.Message);
            }
        }
    }

    public void ExportToFile()
    {
        Config cfg = Config.Instance;
        string jsonString = SimulationRuntime.ExportJson(true);
        var path = StandaloneFileBrowser.SaveFilePanel("Export File", "", cfg.name, "json");
        if (!string.IsNullOrEmpty(path))
        {
            File.WriteAllText(path, jsonString);
        }
    }
}
