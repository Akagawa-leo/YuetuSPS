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
        // 开启定时任务
        pingRoutine = StartCoroutine(SendRequestLoop());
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
                connectStatus.text = "连接失败";
                connectStatus.color = Color.red;
                //Debug.LogError("HTTP Error: " + www.error);
            }
            else
            {
                connectStatus.text = "已连接";
                connectStatus.color = Color.green;
                show.text = www.downloadHandler.text;
                //Debug.Log("HTTP Response: " + www.downloadHandler.text);
            }
        }
    }
}
