using System.Collections;
using System.Collections.Generic;
using TMPro;
using UnityEngine;
using UnityEngine.UI;

public class ConfigController : MonoBehaviour
{
    // Start is called before the first frame update
    private static TMP_InputField[] inputs;
    void Start()
    {
        LoadDefaultConfig();
    }

    public void LoadDefaultConfig()
    {
        inputs = GetComponentsInChildren<TMP_InputField>();
        var defaultConfig = Config.Instance;
        foreach (var input in inputs)
        {
            switch (input.name)
            {
                case "UrlInput":
                    input.text = defaultConfig.url;
                    break;
                case "IntervalInput":
                    input.text = defaultConfig.interval.ToString();
                    break;  
                case "NameInput":
                    input.text = defaultConfig.name;
                    break;
                case "LuminanceInput":
                    input.text = defaultConfig.luminance.ToString();
                    break;
                case "LengthInput":
                    input.text = defaultConfig.length.ToString();
                    break;
                case "CameraHeightInput":
                    input.text = defaultConfig.cameraHeight.ToString();
                    break;
                case "CameraAngleInput":
                    input.text = defaultConfig.cameraAngle.ToString();
                    break;
                case "CameraFocalInput":
                    input.text = defaultConfig.cameraFocal.ToString();
                    break;
            }

            
        }

        Deactivate();
    }

    public void Activate()
    {
        foreach (var input in inputs)
        {
            var cb = input.colors;
            cb.disabledColor = new Color(1f, 1f, 1f, 1f);
            input.colors = cb;
            input.interactable = true;
        }
    }

    public static void ImportConfig()
    {
        foreach(var input in inputs)
        {
            switch (input.name)
            {
                case "UrlInput":
                    input.text = Config.Instance.url;
                    break;
                case "IntervalInput":
                    input.text = Config.Instance.interval.ToString();
                    break;
                case "LuminanceInput":
                    input.text = Config.Instance.luminance.ToString();
                    break;
                case "LengthInput":
                    input.text = Config.Instance.length.ToString();
                    break;
                case "CameraHeightInput":
                    input.text = Config.Instance.cameraHeight.ToString();
                    break;
                case "CameraAngleInput":
                    input.text = Config.Instance.cameraAngle.ToString();
                    break;
                case "CameraFocalInput":
                    input.text = Config.Instance.cameraFocal.ToString();
                    break;
            }
        }

        TunnerController tunnerController = new TunnerController();
        tunnerController.ReBuildTunnel();
        CameraController cameraController = new CameraController();
        cameraController.ReSetCamera();    
        FlawAdder flawAdder = new FlawAdder();
        flawAdder.AddFlawBatch(Config.Instance.flawList.flaws);

        SoundAdder soundAdder = new SoundAdder();
        soundAdder.AddSoundBatch(Config.Instance.soundList.sounds);
    }

    public void SaveConfig()
    {
        var config = Config.Instance;
        foreach (var input in inputs)
        {
            switch (input.name)
            {
                case "UrlInput":
                    config.url = input.text;
                    break;
                case "IntervalInput":
                    config.interval=float.Parse(input.text);
                    break;
                case "NameInput":
                    config.name = input.text;
                    break;
                case "LuminanceInput":
                    config.luminance = float.Parse(input.text);
                    break;
                case "LengthInput":
                    config.length = int.Parse(input.text);
                    break;
                case "CameraHeightInput":
                    config.cameraHeight = float.Parse(input.text);
                    break;
                case "CameraAngleInput":
                    config.cameraAngle = float.Parse(input.text);
                    break;
                case "CameraFocalInput":
                    config.cameraFocal = float.Parse(input.text);
                    break;
            }
        }
        //Config.SaveConfig(config);
        TunnerController tunnerController = new TunnerController();
        tunnerController.ReBuildTunnel();
        Deactivate();
    }

    public void Deactivate()
    {
        foreach (var input in inputs)
        {
            var cb = input.colors;
            cb.disabledColor = new Color(176f / 255f, 176f / 255f, 176f / 255f, 1f);
            input.colors = cb;
            input.interactable = false;
        }
    }
}
