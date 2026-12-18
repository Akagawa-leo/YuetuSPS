using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using TMPro;
using UnityEngine;

public class SoundAdder : MonoBehaviour
{
    public TMP_Dropdown firstDropdown;
    public TMP_Dropdown secondDropdown;
    public AudioSource audioSource;

    public TMP_InputField soundName;
    public TMP_InputField startX;
    public TMP_InputField endX;

    public TMP_InputField rateInput;

    public GameObject soundZonePrefab;
    public static GameObject _soundZonePrefab;

    public GameObject cameraGroup;
    public static GameObject _cameraGroup;

    private void Start()
    {
        _soundZonePrefab = soundZonePrefab;
        _cameraGroup = cameraGroup;
    }

    public void UpdateOption()
    {
        secondDropdown.options.Clear();
        secondDropdown.options.Add(new TMP_Dropdown.OptionData("具体声音"));

        var itemName = firstDropdown.options[firstDropdown.value].text;
        //Debug.Log("Selected item: " + itemName);
        if(itemName =="声音类型")
        {
            return;
        }

        var metas = SoundManager.Instance.GetSoundMetas();

        Debug.Log("Sound items count: " + metas.Count);
        foreach (var item in metas)
        {
            Debug.Log(item.name + item.type);
        }

        metas.Where(f => f.type == itemName).ToList().ForEach(f =>
        {
            secondDropdown.options.Add(new TMP_Dropdown.OptionData(f.name));
        });
    }

    public void UpdatePreviewAudio()
    {
        var itemName = firstDropdown.options[firstDropdown.value].text;
        var flawName = secondDropdown.options[secondDropdown.value].text;

        if(flawName == "具体声音")
        {
            return;
        }
        //var sound = Config.Instance.soundList.sounds.FirstOrDefault(f => f.type == itemName && f.name == flawName);
        var sound = SoundManager.Instance.GetSoundMetas().FirstOrDefault(f => f.type == itemName && f.name == flawName);
        if (sound != null)
        {
            var clip = SoundManager.Instance.LoadAudioClip(Path.Combine(SoundManager.Instance.soundFolderPath, sound.relPath));
            audioSource.clip = clip;
        }
    }

    public void RunAudio()
    {
        if(audioSource.clip != null)
        {
            audioSource.Play();
        }
    }

    public void AddSound()
    {
        string name = soundName.text;
        float start = float.Parse(startX.text);
        float end = float.Parse(endX.text);
        float rate = float.Parse(rateInput.text);

        GameObject item = Instantiate(soundZonePrefab);
        var az = item.GetComponent<AudioZone>();
        az.SetRange(start, end);
        az.SetCameraGroup(cameraGroup);

        //Debug.Log("Sound Zone instantiated at range: " + start + " to " + end);

        var itemName = firstDropdown.options[firstDropdown.value].text;
        var flawName = secondDropdown.options[secondDropdown.value].text;
        //var sound = Config.Instance.soundList.sounds.FirstOrDefault(f => f.type == itemName && f.name == flawName);
        var sound = SoundManager.Instance.GetSoundMetas().FirstOrDefault(f => f.type == itemName && f.name == flawName);
        if (sound != null)
        {
            Debug.Log("Sound found: " + sound.name);
            //flaw.relPath
            Debug.Log("Sound relative path: " + sound.relPath);
            Config.Instance.soundList.AddSound(new Sound(name, sound.type, start, end, rate, sound.relPath));
            var path = Path.Combine(SoundManager.Instance.soundFolderPath, sound.relPath);
            Debug.Log("Loading sound from path: " + path);
            var clip = SoundManager.Instance.LoadAudioClip(path);
            az.audioSource.clip = clip;
        }
        Reset();
    }

    public void Reset()
    {
        firstDropdown.value = 0;
        secondDropdown.options.Clear();
        secondDropdown.options.Add(new TMP_Dropdown.OptionData("具体声音"));
        secondDropdown.value = 0;

        soundName.text = "";
        startX.text = "";
        endX.text = "";
        rateInput.text = "";
    }

    public void AddSoundBatch(List<Sound> sounds)
    {
        foreach (var item in sounds)
        {
            GameObject pf = Instantiate(_soundZonePrefab);
            pf.GetComponent<AudioZone>().SetRange(item.startpos, item.endpos);
            pf.GetComponent<AudioZone>().SetCameraGroup(_cameraGroup);

            var path = Path.Combine(SoundManager.Instance.soundFolderPath, item.soundUrl);
            Debug.Log("Loading sound from path: " + path);
            var clip = SoundManager.Instance.LoadAudioClip(path);
            pf.GetComponent<AudioZone>().audioSource.clip = clip;
            Debug.Log("Sound Zone instantiated at range: " + item.startpos + " to " + item.endpos);
        }
    }
}
