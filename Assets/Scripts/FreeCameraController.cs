using UnityEngine;

public class FreeCameraController : MonoBehaviour
{
    public Camera cameraToControl; // 需要控制的相机

    private float zoomSpeed = 10f;     // 滚轮缩放速度
    //private float moveSpeed = 1f;      // 平移速度
    private float rotateSpeed = 120f;  // 旋转速度
    private float pitch = 0f; // 垂直角度记录（防止翻转）

    void Update()
    {
        // ========= 滚轮缩放 =========
        float scroll = Input.mouseScrollDelta.y;
        if (cameraToControl != null)
        {
            cameraToControl.fieldOfView -= scroll * zoomSpeed;
            cameraToControl.fieldOfView = Mathf.Clamp(cameraToControl.fieldOfView, 10f, 120f);
        }

        // ========= 右键旋转 =========
        if (Input.GetMouseButton(1))
        {
            float mouseX = Input.GetAxis("Mouse X") * rotateSpeed * Time.deltaTime;
            float mouseY = Input.GetAxis("Mouse Y") * rotateSpeed * Time.deltaTime;

            // 水平旋转（Yaw）
            transform.Rotate(Vector3.up, mouseX, Space.World);

            // 垂直旋转（Pitch）
            pitch -= mouseY;
            pitch = Mathf.Clamp(pitch, -80f, 80f);

            Vector3 euler = transform.eulerAngles;
            euler.x = pitch;
            transform.eulerAngles = euler;
        }
    }
}
