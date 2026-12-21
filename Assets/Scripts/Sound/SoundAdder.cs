using System;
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
        SimulationRuntime.RegisterSoundZone(soundZonePrefab, cameraGroup);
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
        float start;
        float end;
        float rate;
        if (!SimulationParameterRules.TryParseFloat(startX.text, out start)
            || !SimulationParameterRules.TryParseFloat(endX.text, out end)
            || !SimulationParameterRules.TryParseFloat(rateInput.text, out rate))
        {
            Debug.LogWarning("Sound rejected: start, end and volume must be finite numbers.");
            return;
        }

        var itemName = firstDropdown.options[firstDropdown.value].text;
        var flawName = secondDropdown.options[secondDropdown.value].text;
        var sound = SoundManager.Instance.GetSoundMetas().FirstOrDefault(f => f.type == itemName && f.name == flawName);
        if (sound == null)
        {
            Debug.LogWarning("Sound rejected: no sound selected.");
            return;
        }

        try
        {
            Debug.Log("Sound found: " + sound.name);
            Debug.Log("Sound relative path: " + sound.relPath);
            SimulationRuntime.AddSound(new Sound(name, sound.type, start, end, rate, sound.relPath));
        }
        catch (SimulationValidationException ex)
        {
            Debug.LogWarning("Sound rejected: " + ex.Message);
            return;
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
        if (sounds == null)
        {
            throw new SimulationValidationException("Sound batch must not be null.");
        }
        Config candidate = SimulationRuntime.CaptureConfig();
        candidate.soundList = new SoundList
        {
            sounds = new List<Sound>(sounds.Where(s => s != null).Select(s => new Sound(s.name, s.type, s.startpos, s.endpos, s.rate, s.soundUrl)))
        };
        SimulationRuntime.ApplyConfig(candidate);
    }
}
