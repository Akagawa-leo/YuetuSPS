using System.Collections;
using System.Collections.Generic;
using TMPro;
using UnityEngine;
using UnityEngine.UI;

public class CameraMovement : MonoBehaviour
{
    public TextMeshProUGUI currPosition;

    public Toggle keyBoardCtl;

    public float moveSpeed = 5f;
    // Start is called before the first frame update
    void Start()
    {
        //Debug.Log("Camera Movement Script Started");
    }

    // Update is called once per frame
    void Update()
    {
        //Debug.Log("Keyboard Control is " + (keyBoardCtl.isOn ? "On" : "Off"));
        if (keyBoardCtl.isOn)
        {
                Vector3 move = Vector3.zero;

                if (Input.GetKey(KeyCode.W))
                    move += Vector3.forward;

                if (Input.GetKey(KeyCode.S) && transform.position.z > 0)
                    move += Vector3.back;

                if (Input.GetKey(KeyCode.A))
                    move += Vector3.left;

                if (Input.GetKey(KeyCode.D))
                    move += Vector3.right;

                // 移动父对象 → 所有子对象都会跟着
                transform.Translate(move * moveSpeed * Time.deltaTime, Space.World);
                currPosition.text = string.Format("{0:F2}m", Mathf.Max(transform.position.z,0));
        }
    }
        
}
