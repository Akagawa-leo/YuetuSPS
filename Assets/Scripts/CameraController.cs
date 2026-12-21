using System.Collections;
using System.Collections.Generic;
using UnityEngine;

public class CameraController : MonoBehaviour
{

    [SerializeField]
    [Header("摄像机")]
    private Camera[] cameras;

    private static Camera[] _cameras;
    // Start is called before the first frame update
    public void Start()
    {
        cameras = GetComponentsInChildren<Camera>();
        _cameras = cameras;
        SimulationRuntime.RegisterCameras(_cameras);
        ReSetCamera();
    }

    public void ReSetCamera()
    {
        if (_cameras == null || _cameras.Length == 0)
        {
            _cameras = GetComponentsInChildren<Camera>();
            SimulationRuntime.RegisterCameras(_cameras);
        }
        try
        {
            SimulationRuntime.ApplyCameraSettings(_cameras, Config.Instance);
        }
        catch (SimulationValidationException ex)
        {
            Debug.LogWarning("Camera settings rejected: " + ex.Message);
        }
    }
}
