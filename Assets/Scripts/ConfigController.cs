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
        RefreshInputs();
        Deactivate();
    }

    public static void RefreshInputs()
    {
        if (inputs == null)
        {
            return;
        }
        var config = Config.Instance;
        foreach (var input in inputs)
        {
            switch (input.name)
            {
                case "UrlInput":
                    input.text = config.url;
                    break;
                case "IntervalInput":
                    input.text = config.interval.ToString();
                    break;
                case "NameInput":
                    input.text = config.name;
                    break;
                case "LuminanceInput":
                    input.text = config.luminance.ToString();
                    break;
                case "LengthInput":
                    input.text = config.length.ToString();
                    break;
                case "CameraHeightInput":
                    input.text = config.cameraHeight.ToString();
                    break;
                case "CameraAngleInput":
                    input.text = config.cameraAngle.ToString();
                    break;
                case "CameraFocalInput":
                    input.text = config.cameraFocal.ToString();
                    break;
            }
        }
    }

    public void Activate()
    {
        if (inputs == null)
        {
            return;
        }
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
        try
        {
            SimulationRuntime.ApplyConfig(Config.Instance);
        }
        catch (SimulationValidationException ex)
        {
            Debug.LogWarning("Config rejected: " + ex.Message);
            return;
        }
        RefreshInputs();
    }

    public void SaveConfig()
    {
        var candidate = SimulationRuntime.CaptureConfig();
        foreach (var input in inputs)
        {
            switch (input.name)
            {
                case "UrlInput":
                    candidate.url = input.text;
                    break;
                case "IntervalInput":
                    if (!SimulationParameterRules.TryParseFloat(input.text, out candidate.interval))
                    {
                        Debug.LogWarning("Config rejected: interval is not a valid number.");
                        return;
                    }
                    break;
                case "NameInput":
                    candidate.name = input.text;
                    break;
                case "LuminanceInput":
                    float luminance;
                    if (!SimulationParameterRules.TryParseFloat(input.text, out luminance))
                    {
                        Debug.LogWarning("Config rejected: luminance is not a valid number.");
                        return;
                    }
                    candidate.luminance = luminance;
                    break;
                case "LengthInput":
                    if (!SimulationParameterRules.TryParseInt(input.text, out candidate.length))
                    {
                        Debug.LogWarning("Config rejected: length is not a valid integer.");
                        return;
                    }
                    break;
                case "CameraHeightInput":
                    float cameraHeight;
                    if (!SimulationParameterRules.TryParseFloat(input.text, out cameraHeight))
                    {
                        Debug.LogWarning("Config rejected: camera height is not a valid number.");
                        return;
                    }
                    candidate.cameraHeight = cameraHeight;
                    break;
                case "CameraAngleInput":
                    float cameraAngle;
                    if (!SimulationParameterRules.TryParseFloat(input.text, out cameraAngle))
                    {
                        Debug.LogWarning("Config rejected: camera angle is not a valid number.");
                        return;
                    }
                    candidate.cameraAngle = cameraAngle;
                    break;
                case "CameraFocalInput":
                    float cameraFocal;
                    if (!SimulationParameterRules.TryParseFloat(input.text, out cameraFocal))
                    {
                        Debug.LogWarning("Config rejected: camera focal is not a valid number.");
                        return;
                    }
                    candidate.cameraFocal = cameraFocal;
                    break;
            }
        }

        try
        {
            SimulationRuntime.ApplyConfig(candidate);
        }
        catch (SimulationValidationException ex)
        {
            Debug.LogWarning("Config rejected: " + ex.Message);
            return;
        }
        Deactivate();
    }

    public void Deactivate()
    {
        if (inputs == null)
        {
            return;
        }
        foreach (var input in inputs)
        {
            var cb = input.colors;
            cb.disabledColor = new Color(176f / 255f, 176f / 255f, 176f / 255f, 1f);
            input.colors = cb;
            input.interactable = false;
        }
    }
}
