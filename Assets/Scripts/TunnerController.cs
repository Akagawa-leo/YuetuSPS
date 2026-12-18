using System.Collections;
using System.Collections.Generic;
using UnityEngine;
using UnityEngine.Experimental.GlobalIllumination;

public class TunnerController : MonoBehaviour
{
    public GameObject SDPrefab;

    private static GameObject _SDPrefab;
    // Start is called before the first frame update
    void Start()
    {
        _SDPrefab = SDPrefab;
        var length = Config.Instance.length;
        for (int i = 0; i < length; i++)
        {
            GameObject item = Instantiate(_SDPrefab, new Vector3(0, 0, i*16), Quaternion.identity);
            Light[] lights = item.GetComponentsInChildren<Light>();
            //Debug.Log(lights.Length);
            foreach(var light in lights)
            {
                light.intensity = (float)Config.Instance.luminance;
            }
        }
    }

    public void ReBuildTunnel()
    {
        var length = Config.Instance.length;
        var sds = GameObject.FindGameObjectsWithTag("SuiDao");

        foreach(var sd in sds)
        {
            Destroy(sd);
        }

        for (int i = 0; i < length; i++)
        {
            GameObject item = Instantiate(_SDPrefab, new Vector3(0, 0, i * 16), Quaternion.identity);
            Light[] lights = item.GetComponentsInChildren<Light>();
            //Debug.Log(lights.Length);
            foreach (var light in lights)
            {
                light.intensity = (float)Config.Instance.luminance;
            }
        }
    }

}
