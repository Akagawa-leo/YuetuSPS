using UnityEngine;

public class AudioZone : MonoBehaviour
{
    public float startX;
    public float endX;

    public AudioSource audioSource;
    public GameObject cameraGroup;

    private void Awake()
    {
        audioSource = GetComponent<AudioSource>();
        //cam = Camera.main;
    }

    private void Update()
    {
        float camX = cameraGroup.transform.position.z;
        //Debug.Log("Camera Z Position: " + camX);

        // 判断是否在区间内
        if (camX >= startX && camX <= endX)
        {
            if (!audioSource.isPlaying)
                audioSource.Play();
        }
        else
        {
            if (audioSource.isPlaying)
                audioSource.Pause();
        }
    }

    public void SetRange(float x1, float x2)
    {
        startX = Mathf.Min(x1, x2);
        endX = Mathf.Max(x1, x2);

        // 设置 BoxCollider 大小
        var box = GetComponent<BoxCollider>();
        float length = endX - startX;

        box.isTrigger = true;
        box.size = new Vector3(length, 10, 10);     // 根据隧道尺寸调
        box.center = new Vector3(length / 2, 0, 0);

        transform.position = new Vector3(startX, 0, 0);
    }

    public void SetCameraGroup(GameObject group)
    {
        cameraGroup = group;
    }
}
