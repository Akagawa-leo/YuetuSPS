using System;
using UnityEngine;

public class AudioZone : MonoBehaviour
{
    public float startX;
    public float endX;

    public AudioSource audioSource;
    public GameObject cameraGroup;

    private void Awake()
    {
        EnsureInitialized();
    }

    /// <summary>
    /// Ensures the zone has an AudioSource even in EditMode or when the script
    /// is added at runtime.
    /// </summary>
    public void EnsureInitialized()
    {
        if (audioSource == null)
        {
            audioSource = GetComponent<AudioSource>();
        }
        if (audioSource == null)
        {
            audioSource = gameObject.AddComponent<AudioSource>();
        }
    }

    private void Update()
    {
        EnsureInitialized();
        if (cameraGroup == null || audioSource == null)
        {
            return;
        }

        float camX = cameraGroup.transform.position.z;

        // 判断是否在声音区间内
        if (camX >= startX && camX <= endX)
        {
            if (!audioSource.isPlaying)
            {
                audioSource.Play();
            }
        }
        else
        {
            if (audioSource.isPlaying)
            {
                audioSource.Pause();
            }
        }
    }

    /// <summary>
    /// Sets the longitudinal sound interval (metres along the tunnel, mapped to
    /// world Z). startX must be strictly smaller than endX.
    /// </summary>
    public void SetRange(float x1, float x2)
    {
        if (!SimulationParameterRules.IsFinite(x1) || !SimulationParameterRules.IsFinite(x2))
        {
            throw new ArgumentOutOfRangeException("x2", "Sound range must be finite.");
        }
        if (x2 <= x1)
        {
            throw new ArgumentOutOfRangeException("x2", x2, "Sound range end must be greater than start.");
        }

        startX = x1;
        endX = x2;

        var box = GetComponent<BoxCollider>();
        if (box != null)
        {
            float length = endX - startX;
            box.isTrigger = true;
            box.size = new Vector3(10f, 10f, length);
            box.center = new Vector3(0f, 0f, length / 2f);
        }

        Vector3 position = transform.position;
        transform.position = new Vector3(position.x, position.y, startX);
    }

    /// <summary>
    /// Maps the normalized sound level parameter [0, 1] directly to
    /// AudioSource.volume.
    /// </summary>
    public void SetVolume(float normalizedVolume)
    {
        float volume = SimulationParameterRules.NormalizeSoundVolume(normalizedVolume);
        EnsureInitialized();
        audioSource.volume = volume;
    }

    public float GetVolume()
    {
        EnsureInitialized();
        return audioSource.volume;
    }

    public void SetCameraGroup(GameObject group)
    {
        cameraGroup = group;
    }
}
