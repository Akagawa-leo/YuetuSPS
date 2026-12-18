using System.Collections;
using System.Collections.Generic;
using UnityEngine;

public class CameraController : MonoBehaviour
{

    [SerializeField]
    [Header("ÉãÏñ»ú")]
    private Camera[] cameras;

    private static Camera[] _cameras;
    // Start is called before the first frame update
    public void Start()
    {
        cameras = GetComponentsInChildren<Camera>();
        _cameras = cameras;
        ReSetCamera();
    }

    public void ReSetCamera()
    {
        foreach (var cam in _cameras)
        {
            cam.transform.position = new Vector3(cam.transform.position.x, (float)Config.Instance.cameraHeight, cam.transform.position.z);
            cam.transform.rotation = Quaternion.Euler((float)Config.Instance.cameraAngle, cam.transform.rotation.eulerAngles.y, cam.transform.rotation.eulerAngles.z);
            float radian = 2 * Mathf.Atan(12f / (float)Config.Instance.cameraFocal);
            cam.fieldOfView = Mathf.Rad2Deg * radian;
        }
    }
}
