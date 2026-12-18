using System.Collections;
using System.IO;
using TMPro;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.UI;
public class SubMenuItem : MonoBehaviour
{
    public GameObject activateView;

    public Button self;

    public GameObject parentPanel;

    private TextMeshProUGUI viewName;
    private TextMeshProUGUI itemName;

    public AudioSource player;


    void Start()
    {
        viewName = activateView.GetComponentInChildren<TextMeshProUGUI>();
        itemName = self.GetComponentInChildren<TextMeshProUGUI>();
    }

    public void SetView()
    {
        var currFlaw = Config.Instance.GetFlawByName(itemName.text);
        var currSound = Config.Instance.GetSoundByName(itemName.text);
        Debug.Log("SubMenuItem SetView: " + itemName.text);
        viewName.text = itemName.text;

        var inputs = activateView.GetComponentsInChildren<TMP_InputField>();
        Debug.LogFormat("Input Fields Counts:{0}",inputs.Length);
        foreach (var input in inputs)
        {
            if(input.name=="xinput")
            {
                input.text = currFlaw.xpos.ToString();
                //Debug.Log(input.text);
            }
            else if(input.name =="yinput")
            {
                input.text = currFlaw.ypos.ToString();
                //Debug.Log(input.text);
            }
            else if(input.name == "RateInput")
            {
                if (currFlaw != null)
                {
                    input.text = currFlaw.rate.ToString();
                }else if (currSound != null)
                {
                    input.text = currSound.rate.ToString();
                }
                //Debug.Log(input.text);
            }
            else if (input.name == "StartInput")
            {
                input.text = currSound.startpos.ToString();
                //Debug.Log(input.text);
            }
            else if (input.name == "EndInput")
            {
                input.text = currSound.endpos.ToString();
                //Debug.Log(input.text);
            }
        }

        var previewImages = activateView.GetComponentsInChildren<Image>();
        foreach (var image in previewImages)
        {
            if(image.name=="PreviewImage")
            {
                Debug.Log("Preview Image Found: " + image.name);
                // Here you can add code to update the preview image if needed
                var imagePath = Path.Combine(FlawImageManager.Instance.baseFolder, currFlaw.imageUrl).Replace("\\", "/"); 
                //Debug.LogWarning("Loading Image from Path: " + imagePath);
                var sprite =  FlawImageManager.Instance.LoadSprite(imagePath);
                image.sprite = sprite;
            }
        }

        var buttons = activateView.GetComponentsInChildren<Button>();
        foreach (var button in buttons)
        {
            if (button.name == "PreviewButton")
            {
                //Debug.Log(SoundManager.Instance.soundFolderPath);
                //Debug.Log(currSound.soundUrl);
                var audioPath = Path.Combine(SoundManager.Instance.soundFolderPath, currSound.soundUrl).Replace("\\", "/");
                //Debug.Log(audioPath);
                var clip = SoundManager.Instance.LoadAudioClip(audioPath);
                
                //var player = gameObject.AddComponent<AudioSource>();
                player.clip = clip;
                player.volume = 1f;
                player.loop = false;
                player.playOnAwake = false;
                button.onClick.AddListener(() =>
                {
                    //Debug.Log("Preview Button Clicked: " + itemName.text);
                    player.Play();
                });
            }
        }

        parentPanel.SetActive(false);
    }

   
}