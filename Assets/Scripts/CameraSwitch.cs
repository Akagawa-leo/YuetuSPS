using System.Collections;
using System.Collections.Generic;
using TMPro;
using UnityEngine;
using UnityEngine.UI;

public class CameraSwitch : MonoBehaviour
{
    public Camera ActiveCamera { get; private set; }
    public RawImage mainDisplay;
    public RawImage secondDisplay;
    [SerializeField] private Font annotationFont;
    // Start is called before the first frame update
    [SerializeField]
    [Header("摄像机")]
    private Camera[] cameras;

    public TextMeshProUGUI currCamera;

    private int size;
    void Start()
    {
        //Debug.Log("Hello world");
        cameras = GetComponentsInChildren<Camera>();
        size = cameras.Length;
        //Debug.Log(size);

        //Debug.LogFormat("Displays:{0}", Display.displays.Length);

        for (int i = 0; i < Display.displays.Length; i++)
        {
            //开启存在的屏幕显示，激活显示器
            Display.displays[i].Activate();
            //Screen.SetResolution(Display.displays[i].renderingWidth, Display.displays[i].renderingHeight, true);
        }

        if (size >= 1)
        {
            SetCurrCamera(1);
            OperatorAnnotations.Attach(this, mainDisplay, secondDisplay, currCamera.font, annotationFont);
        }
    }

    // Update is called once per frame
    void Update()
    {
        for(int i=1;i<=9;i++){
            if(Input.GetKeyDown(i.ToString())){
                //Debug.LogFormat("Press Key: {0}", i);
                if (i <= size)
                {
                    mainDisplay.texture = cameras[i - 1].targetTexture;
                    secondDisplay.texture = cameras[i - 1].targetTexture;
                    SetCurrCamera(i);
                }
            }
        }
    }

    void SetCurrCamera(int i)
    {
        ActiveCamera = cameras[i - 1];
        currCamera.text = ActiveCamera.name;
    }
}
