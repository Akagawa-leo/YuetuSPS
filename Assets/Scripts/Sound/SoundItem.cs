using UnityEngine;
using UnityEngine.UI;

public class SoundItem : MonoBehaviour
{
    public Text nameText;
    public Button playButton;
    private AudioClip clip;
    private AudioSource audioSource;

    public void Init(string fileName, AudioClip audioClip)
    {
        nameText.text = fileName;
        clip = audioClip;

        audioSource = GetComponent<AudioSource>();

        playButton.onClick.AddListener(() =>
        {
            audioSource.clip = clip;
            audioSource.Play();
        });
    }
}
