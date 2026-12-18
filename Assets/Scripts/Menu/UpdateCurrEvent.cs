using System.Collections;
using System.Collections.Generic;
using System.Linq;
using System.Windows.Forms;
using TMPro;
using Unity.VisualScripting;
using UnityEngine;

public class UpdateCurrEvent : MonoBehaviour
{
    public GameObject prefab;

    public Transform container;

    //[Header("Current Event")]
    public TextMeshProUGUI currEvent;

    public string type;

    [Header("Prefab")]
    public GameObject activateViewFlaw;
    public GameObject activateViewSound;

    public AudioSource player;

    public GameObject deactivateView1;
    public GameObject deactivateView2;
    public GameObject deactivateView3;
    public GameObject deactivateView4;
    public GameObject deactivateView5;

    public GameObject parentPanel;

    public void UpdateItems()
    {

        Debug.Log("Update Curr Event Items for type: " + type);
        foreach (Transform child in container)
        {
            Destroy(child.gameObject);
        }

        if (type == "Flaw")
        {
            var typeName = currEvent.text;
            Debug.Log("Update Curr Event Flaw Type: " + typeName);
            Config.Instance.flawList.flaws.Where(flaw => flaw.type == typeName).ToList().ForEach(flaw =>
            {
                GameObject item = Instantiate(prefab, container);
                item.GetComponentInChildren<TMP_Text>().text = flaw.name;
                var smi = item.GetComponent<SubMenuItem>();
                smi.activateView = activateViewFlaw;
                smi.parentPanel = parentPanel;
                var cvs = item.GetComponent<ControllerViewSwitcher>();
                cvs.activateView = activateViewFlaw;
                cvs.deactivateView1 = deactivateView1;
                cvs.deactivateView2 = deactivateView2;
                cvs.deactivateView3 = deactivateView3;
                cvs.deactivateView4 = deactivateView4;
                cvs.deactivateView5 = deactivateView5;
                cvs.deactivateView6 = activateViewSound;
            });
        }
        else if (type == "Sound")
        {
            var typeName = currEvent.text;
            Debug.Log("Update Curr Event Sound Type: " + typeName);
            Config.Instance.soundList.sounds.Where(sound => sound.type == typeName).ToList().ForEach(sound =>
            {
                GameObject item = Instantiate(prefab, container);
                item.GetComponentInChildren<TMP_Text>().text = sound.name;
                var smi = item.GetComponent<SubMenuItem>();
                smi.activateView = activateViewSound;
                smi.player = player;
                smi.parentPanel = parentPanel;
                var cvs = item.GetComponent<ControllerViewSwitcher>();
                cvs.activateView = activateViewSound;
                cvs.deactivateView1 = deactivateView1;
                cvs.deactivateView2 = deactivateView2;
                cvs.deactivateView3 = deactivateView3;
                cvs.deactivateView4 = deactivateView4;
                cvs.deactivateView5 = deactivateView5;
                cvs.deactivateView6 = activateViewFlaw;
            });
        }
    }
}
