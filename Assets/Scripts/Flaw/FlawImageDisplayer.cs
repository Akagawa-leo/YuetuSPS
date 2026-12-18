using UnityEngine;
using UnityEngine.UI;
using TMPro;
using System.IO;

public class FlawImageDisplayer : MonoBehaviour
{
    public Transform CrackContainer;           // GridLayoutGroup or Vertical Layout
    public Transform waterContainer;
    public GameObject flawItemPrefab;     // Prefab with Image + Text

    // 当前类别（Crack / Water）
    public string CrackCategory = "Crack";
    public string WaterCategory = "Water";

    void OnEnable()
    {
        // 每次打开图鉴都刷新（你可以在UI打开时调用）
        RefreshDisplay();
    }

    public void RefreshDisplay()
    {
        var CrackPaths = FlawImageManager.Instance.GetImagePathsForCategory(CrackCategory);
        var WaterPaths = FlawImageManager.Instance.GetImagePathsForCategory(WaterCategory);

        foreach (Transform child in CrackContainer)
            Destroy(child.gameObject);

        foreach (Transform child in waterContainer)
            Destroy(child.gameObject);

        foreach (var path in CrackPaths)
        {
            Sprite sprite = FlawImageManager.Instance.LoadSprite(path);
            GameObject item = Instantiate(flawItemPrefab, CrackContainer);

            var img = item.transform.Find("Border/Image");
            var txt = item.transform.Find("Text");

            img.GetComponent<Image>().sprite = sprite;
            txt.GetComponent<TMP_Text>().text = Path.GetFileNameWithoutExtension(path);
        }

        foreach (var path in WaterPaths) 
        { 
            Sprite sprite = FlawImageManager.Instance.LoadSprite(path); 
            string name = Path.GetFileNameWithoutExtension(path);
            GameObject item = Instantiate(flawItemPrefab, waterContainer); 
            Image img = item.transform.Find("Border/Image").GetComponent<Image>(); 
            TMP_Text label = item.transform.Find("Text").GetComponent<TMP_Text>(); 
            img.sprite = sprite; 
            label.text = name; 
        }
    }

}
