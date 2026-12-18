using UnityEngine;
using UnityEngine.UI;
public class AccordionElement : MonoBehaviour
{
    public Button headerButton;
    public GameObject subMenuContainer;
    void Start()
    {
        headerButton.onClick.AddListener(() => {
            subMenuContainer.SetActive(!subMenuContainer.activeSelf);
            LayoutRebuilder.ForceRebuildLayoutImmediate(transform.parent as RectTransform);
        });
    }
}