using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Reflection.Emit;
using TMPro;
using UnityEngine;
using UnityEngine.UI;
using static Config;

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
            }
        });
    }

    public void AddFlaw()
    {
        // 添加到Config中的当前故障列表
        var name = nameInput.text;
        var z = float.Parse(xInput.text);
        var y = float.Parse(yInput.text);
        var rate = float.Parse(rateInput.text);

        var itemName = firstDropdown.options[firstDropdown.value].text;
        var flawName = secondDropdown.options[secondDropdown.value].text;

        Debug.Log("Flaw added: " + secondDropdown.options[secondDropdown.value].text);

        // 添加到场景

        GameObject item = Instantiate(flawItemPrefab, new Vector3((float)6.75, 4, z), Quaternion.Euler(0, 90, 0));
        var decal = item.GetComponent<DecalObject>();


        //var flaw = Config.Instance.flawList.flaws.FirstOrDefault(f => f.type == itemName && f.name == flawName);
        var flaw = FlawImageManager.Instance.GetFlawMetasForCategory(map[itemName]).FirstOrDefault(f => f.name == flawName);

        if (flaw != null)
        {
            Debug.Log("Flaw found: " + flaw.name);
            //flaw.relPath
            Debug.Log("Flaw relative path: " + flaw.relPath);
            Config.Instance.flawList.AddFlaw(new Flaw(name, itemName, z, y, rate, flaw.relPath));
            var path = Path.Combine(FlawImageManager.Instance.baseFolder, flaw.relPath);
            Debug.Log("Loading texture from path: " + path);
            var texture2d = LoadTexture(path);
            decal.SetDecalTexture(texture2d);
            OperatorAnnotations.Track(decal, name, map[itemName] == "Water", z);
        }

        Debug.Log("Flaw instantiated at position: " + item.transform.position.ToString());
        //Debug.Log("")
        Reset();
    }

    public void Reset()
    {

        firstDropdown.value = 0;
        secondDropdown.options.Clear();
        secondDropdown.options.Add(new TMP_Dropdown.OptionData("具体故障"));
        secondDropdown.value = 0;

        previewImage.sprite = null;
        nameInput.text = "";
        xInput.text = "";
        yInput.text = "";
        rateInput.text = "";
    }

    Texture2D LoadTexture(string filePath)
    {
        byte[] fileData = File.ReadAllBytes(filePath);
        Texture2D tex = new Texture2D(2, 2);
        tex.LoadImage(fileData);
        return tex;
    }

    private static bool HasWaterPath(string path)
    {
        var folder = Path.GetDirectoryName(path);
        return string.Equals(Path.GetFileName(folder), "Water", System.StringComparison.OrdinalIgnoreCase);
    }

    public void AddFlawBatch(List<Flaw> flaws)
    {
        foreach (var item in flaws)
        {
            GameObject pf = Instantiate(_flawItemPrefab, new Vector3((float)6.75, 4, item.xpos), Quaternion.Euler(0, 90, 0));
            var decal = pf.GetComponent<DecalObject>();
            var path = Path.Combine(FlawImageManager.Instance.baseFolder, item.imageUrl);
            Debug.Log("Loading texture from path: " + path);
            var texture2d = LoadTexture(path);
            decal.SetDecalTexture(texture2d);
            OperatorAnnotations.Track(decal, item.name, HasWaterPath(item.imageUrl), item.xpos);
            Debug.Log("Flaw instantiated at position: " + pf.transform.position.ToString());
        }
    }
}
