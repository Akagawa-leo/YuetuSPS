using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using TMPro;
using UnityEngine;
using UnityEngine.UI;

public class FlawAdder : MonoBehaviour
{
    public TMP_Dropdown firstDropdown;
    public TMP_Dropdown secondDropdown;
    public Image previewImage;

    public GameObject flawItemPrefab;
    public static GameObject _flawItemPrefab;

    public TMP_InputField nameInput;
    public TMP_InputField xInput;
    public TMP_InputField yInput;

    public TMP_InputField rateInput;

    private Dictionary<string, string> map = new Dictionary<string, string>()
    {
        {"裂缝", "Crack" },
        {"渗水", "Water" }
    };

    private void Start()
    {
        _flawItemPrefab = flawItemPrefab;
        SimulationRuntime.RegisterDecalPrefab(flawItemPrefab);
    }

    public void UpdateOptions()
    {
        secondDropdown.options.Clear();
        secondDropdown.options.Add(new TMP_Dropdown.OptionData("具体故障"));


        var itemName = firstDropdown.options[firstDropdown.value].text;

        if(itemName=="故障类型")
        {
            return;
        }

        var items = FlawImageManager.Instance.GetFlawMetasForCategory(map[itemName]);
        Debug.Log("Flaw items count: " + items.Count);
        items.ForEach(f =>
        {
            secondDropdown.options.Add(new TMP_Dropdown.OptionData(f.name));
        });
    }

    public void UpdatePreviewImage()
    {
        var itemName = firstDropdown.options[firstDropdown.value].text;
        var flawName = secondDropdown.options[secondDropdown.value].text;
        if(flawName=="具体故障")
        {
            return;
        }

        FlawImageManager.Instance.GetFlawMetasForCategory(map[itemName]).ForEach(f =>
        {
            if (f.name == flawName)
            {
                previewImage.sprite = f.sprite;
                previewImage.color = map[itemName] == "Water" ? new Color(0.10f, 0.24f, 0.30f, 1f) : Color.white;
            }
        });
    }

    public void AddFlaw()
    {
        // 添加到Config中的当前故障列表
        var name = nameInput.text;
        float x;
        float y;
        float rate;
        if (!SimulationParameterRules.TryParseFloat(xInput.text, out x)
            || !SimulationParameterRules.TryParseFloat(yInput.text, out y)
            || !SimulationParameterRules.TryParseFloat(rateInput.text, out rate))
        {
            Debug.LogWarning("Flaw rejected: X, Y and size must be finite numbers.");
            return;
        }

        var itemName = firstDropdown.options[firstDropdown.value].text;
        var flawName = secondDropdown.options[secondDropdown.value].text;

        Debug.Log("Flaw added: " + flawName);

        var flaw = FlawImageManager.Instance.GetFlawMetasForCategory(map[itemName]).FirstOrDefault(f => f.name == flawName);
        if (flaw == null)
        {
            Debug.LogWarning("Flaw rejected: no image selected.");
            return;
        }

        try
        {
            Debug.Log("Flaw found: " + flaw.name);
            Debug.Log("Flaw relative path: " + flaw.relPath);
            SimulationRuntime.AddFlaw(new Flaw(name, itemName, x, y, rate, flaw.relPath));
        }
        catch (SimulationValidationException ex)
        {
            Debug.LogWarning("Flaw rejected: " + ex.Message);
            return;
        }

        Reset();
    }

    public void Reset()
    {

        firstDropdown.value = 0;
        secondDropdown.options.Clear();
        secondDropdown.options.Add(new TMP_Dropdown.OptionData("具体故障"));
        secondDropdown.value = 0;

        previewImage.sprite = null;
        previewImage.color = Color.white;
        nameInput.text = "";
        xInput.text = "";
        yInput.text = "";
        rateInput.text = "";
    }

    public void AddFlawBatch(List<Flaw> flaws)
    {
        if (flaws == null)
        {
            throw new SimulationValidationException("Flaw batch must not be null.");
        }
        Config candidate = SimulationRuntime.CaptureConfig();
        candidate.flawList = new FlawList
        {
            flaws = new List<Flaw>(flaws.Where(f => f != null).Select(f => new Flaw(f.name, f.type, f.xpos, f.ypos, f.rate, f.imageUrl)))
        };
        SimulationRuntime.ApplyConfig(candidate);
    }
}
