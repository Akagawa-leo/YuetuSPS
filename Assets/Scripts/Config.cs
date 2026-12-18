using System.Collections;
using System.Collections.Generic;
using UnityEngine;

[System.Serializable]
public class Config
{
    public string url;
    public float interval;
    public string name = "spsConfig";

    public double luminance;
    public int length;

    public double cameraHeight;
    public double cameraAngle;
    public double cameraFocal;

    public FlawList flawList;
    public SoundList soundList;

    private static Config Default = new Config()
    {
        url = "http://localhost:8888/tea",
        interval = 0.5f,
        luminance = 1.0,
        length = 10,
        cameraHeight = 4.2,
        cameraAngle = 0.0,
        cameraFocal = 35.0,
        flawList = new FlawList() { flaws = new List<Flaw>() },
        soundList = new SoundList() { sounds = new List<Sound>() }
    };

    private static Config instance;
    private static readonly object padlock = new object();

    public static Config Instance
    {
        get
        {
            lock (padlock)
            {
                if (instance == null)
                {
                    instance = Default;
                }
                return instance;
            }
        }
        set
        {
            lock (padlock)
            {
                instance = value;
            }
        }
    }

    public Flaw GetFlawByName(string name)
    {
        foreach (var flaw in flawList.flaws)
        {
            if (flaw.name == name)
            {
                return flaw;
            }
        }
        return null;
    }

    public Sound GetSoundByName(string name)
    {
        foreach (var sound in soundList.sounds)
        {
            if (sound.name == name)
            {
                return sound;
            }
        }
        return null;
    }
    
}

[System.Serializable]
public class FlawList
{
    public List<Flaw> flaws;

    public void AddFlaw(Flaw flaw)
    {
        flaws.Add(flaw);
    }

    public void RemoveFlaw(Flaw flaw)
    {
        flaws.Remove(flaw);
    }
}

[System.Serializable]
public class Flaw
{
    public string name;
    public string type;
    public float xpos;
    public float ypos;
    public float rate;

    public string imageUrl;

    public Flaw(string name, string type, float xpos, float ypos, float rate, string imageUrl)
    {
        this.name = name;
        this.type = type;
        this.xpos = xpos;
        this.ypos = ypos;
        this.rate = rate;
        this.imageUrl = imageUrl;
    }
}


[System.Serializable]
public class SoundList
{
    public List<Sound> sounds;

    public void AddSound(Sound sound)
    {
        sounds.Add(sound);
    }

    public void RemoveSound(Sound sound)
    {
        sounds.Remove(sound);
    }
}

[System.Serializable]
public class Sound
{
    public string name;
    public string type;
    public float startpos;
    public float endpos;
    public float rate;

    public string soundUrl;

    public Sound(string name, string type, float startpos, float endpos, float rate, string soundUrl)
    {
        this.name = name;
        this.type = type;
        this.startpos = startpos;
        this.endpos = endpos;
        this.rate = rate;
        this.soundUrl = soundUrl;
    }
}