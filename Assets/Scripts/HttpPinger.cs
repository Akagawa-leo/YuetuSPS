using UnityEngine;
using UnityEngine.Networking;
using System.Collections;
using TMPro;

public class HttpPinger : MonoBehaviour
{
    public TextMeshProUGUI connectStatus;

    public TextMeshProUGUI show;

    private Coroutine pingRoutine;

    private void Start()
    {
        // Stop the default offline demo loop so it does not spam connection errors while Play Mode runs.
        // Re-enable from the Inspector if the local data service is actually available.
        enabled = false;
    }

    private void OnDisable()
    {
        if (pingRoutine != null)
            StopCoroutine(pingRoutine);
    }

    IEnumerator SendRequestLoop()
    {
        while (true)
        {
            yield return StartCoroutine(SendRequest());
            yield return new WaitForSeconds(Config.Instance.interval);
        }
    }

    IEnumerator SendRequest()
    {
        using (UnityWebRequest www = UnityWebRequest.Get(Config.Instance.url))
        {
            yield return www.SendWebRequest();

            if (www.result == UnityWebRequest.Result.ConnectionError ||
                www.result == UnityWebRequest.Result.ProtocolError)
            {
                connectStatus.text = "����ʧ��";
                connectStatus.color = Color.red;
                //Debug.LogError("HTTP Error: " + www.error);
            }
            else
            {
                connectStatus.text = "������";
                connectStatus.color = Color.green;
                show.text = www.downloadHandler.text;
                //Debug.Log("HTTP Response: " + www.downloadHandler.text);
            }
        }
    }
}
