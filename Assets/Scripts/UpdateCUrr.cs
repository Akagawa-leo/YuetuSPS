using System.Collections;
using System.Collections.Generic;
using TMPro;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.UIElements;

public class UpdateCUrr : MonoBehaviour
{
    public TMP_Dropdown currFlaw;
    public TMP_Dropdown currSound;

    public GameObject cameraGroup;
    public TextMeshProUGUI position;
    private void OnEnable()
    {
        currFlaw.options.Clear();
        currFlaw.options.Add(new TMP_Dropdown.OptionData("当前故障"));
        currFlaw.value = 0; 
        currFlaw.options.AddRange(Config.Instance.flawList.flaws.ConvertAll(f => new TMP_Dropdown.OptionData(f.name)));
        currSound.options.Clear();
        currSound.options.Add(new TMP_Dropdown.OptionData("当前声音"));
        currFlaw.value = 0;
        currSound.options.AddRange(Config.Instance.soundList.sounds.ConvertAll(f => new TMP_Dropdown.OptionData(f.name)));
    }

    public void ChangeCameraPosFlaw()
    {
        var name = currFlaw.options[currFlaw.value].text;
        Config.Instance.flawList.flaws.ForEach(f =>
        {
            if (f.name == name)
            {
                var pos = cameraGroup.transform.position;
                cameraGroup.transform.position = new Vector3(pos.x, pos.y, f.xpos);
                position.text = string.Format("{0}m", f.xpos);
            }
        });

        currSound.value = 0;
    }

    public void ChangeCameraPosSound()
    {
        var name = currSound.options[currSound.value].text;
        Config.Instance.soundList.sounds.ForEach(f =>
        {
            if (f.name == name)
            {
                var pos = cameraGroup.transform.position;
                cameraGroup.transform.position = new Vector3(pos.x, pos.y, f.startpos);
                position.text = string.Format("{0}m", f.startpos);
            }
        });

        currFlaw.value = 0;
    }

    
}


