using UnityEngine;
using UnityEngine.UI;
using TMPro;
using System.Collections.Generic;
using System.Linq;

public class SoundDisplayer : MonoBehaviour
{
    public Transform container;           // Grid 或 Vertical  Layout 组件
    public GameObject soundItemPrefab;    // 预制体：一条音频 + 名称 + 播放按钮

    private AudioSource player;

    void Start()
    {
        player = gameObject.AddComponent<AudioSource>();
        RefreshDisplay();

        player.volume = 1f;
        player.loop = false;
        player.playOnAwake = false;
        //Debug.Log("AudioSource created, volume = " + player.volume);

    }

    public void RefreshDisplay()
    {
        foreach (Transform child in container)
            Destroy(child.gameObject);

        //Debug.LogError("11111111111111");

        List<string> paths = SoundManager.Instance.GetAllAudioPaths();

        foreach (var path in paths)
        {
            //Debug.LogError("Loading sound from path: " + path);
            string name = System.IO.Path.GetFileNameWithoutExtension(path);
            AudioClip clip = SoundManager.Instance.LoadAudioClip(path);

            GameObject item = Instantiate(soundItemPrefab, container);
            //Debug.Log("Created item: " + item.name);
            //foreach (Transform t in item.GetComponentsInChildren<Transform>(true))
            //    Debug.Log(" - " + t.name);


            TMP_Text label = item.transform.Find("Text").GetComponent<TMP_Text>();
            Button btn = item.transform.Find("PlayButton").GetComponent<Button>();

            label.text = name;

            btn.onClick.AddListener(() =>
            {
                //Debug.Log("Play clicked: " + name + " | clip = " + (clip != null));

                player.clip = clip;
                player.Play();
            });
        }
    }
}
