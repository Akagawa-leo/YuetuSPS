using System.Collections;
using System.Collections.Generic;
using UnityEngine;

public class TunnerController : MonoBehaviour
{
    public GameObject SDPrefab;

    private static GameObject _SDPrefab;
    // Start is called before the first frame update
    void Start()
    {
        _SDPrefab = SDPrefab;
        SimulationRuntime.RegisterTunnelPrefab(SDPrefab);
        ReBuildTunnel();
    }

    public void ReBuildTunnel()
    {
        try
        {
            SimulationRuntime.RebuildTunnel();
        }
        catch (SimulationValidationException ex)
        {
            Debug.LogWarning("Tunnel rebuild rejected: " + ex.Message);
        }
    }
}
