using System.Collections;
using System.Collections.Generic;
using TMPro;
using UnityEngine;
using UnityEngine.UI;

public class ChangeView : MonoBehaviour
{
    [Header("要切换显示的对象")]
    public GameObject objectA;
    public GameObject objectB;

    [Header("可选：切换显示时改变的 TextMeshPro 文本")]
    public TextMeshProUGUI toggleTMP;
    public string textWhenA = "显示 A";
    public string textWhenB = "显示 B";

    private bool showingA = false;

    public void Toggle()
    {
        if (objectA == null || objectB == null)
        {
            Debug.LogWarning("ToggleTwoObjectsWithTMP: 请绑定 objectA 和 objectB");
            return;
        }

        // 切换显示状态
        showingA = !showingA;

        objectA.SetActive(showingA);
        objectB.SetActive(!showingA);

        // 切换 TMP 文本
        if (toggleTMP != null)
        {
            toggleTMP.text = showingA ? textWhenA : textWhenB;
        }
    }
}
