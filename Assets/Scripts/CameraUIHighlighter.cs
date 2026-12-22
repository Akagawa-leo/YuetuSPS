using System.Collections;
using System.Collections.Generic;
using UnityEditor;
using UnityEngine;
using UnityEngine.UI;

public class CameraUIHighlighter : MonoBehaviour
{
    public RawImage[] cameraViews;
    public Color highlightColor = Color.red;

    public float borderThickness = 5f;

    private int currentIndex = -1;
    private Outline[] outlines;

    void Start()
    {
        outlines = new Outline[cameraViews.Length];

        for (int i = 0; i < cameraViews.Length; i++)
        {
            Outline ol = cameraViews[i].gameObject.GetComponent<Outline>();
            if (ol == null)
                ol = cameraViews[i].gameObject.AddComponent<Outline>();

            ol.enabled = false; 
            outlines[i] = ol;
        }

        HighlightCamera(1);
    }
    
    void Update()
    {
        for (int i = 1; i < cameraViews.Length+1 && i <= 9; i++)
        {
            if (Input.GetKeyDown(i.ToString()))
            {
                HighlightCamera(i);
            }
        }
    }
    public void HighlightCamera(int index)
    {
        if (outlines == null || index < 1 || index > outlines.Length) return;
        currentIndex = index-1;

        for (int i = 0; i < outlines.Length; i++)
        {
            if (i == index-1)
            {
                outlines[i].effectColor = highlightColor;
                outlines[i].effectDistance = new Vector2(borderThickness, borderThickness);
                outlines[i].enabled = true;
            }
            else
            {
                outlines[i].enabled = false;
            }
        }
    }
}
