using UnityEngine;

public class DecalObject : MonoBehaviour
{
    [Header("Reference")]
    public Material decalMaterial;   // 预制体中拖入 Base 材质

    private Material runtimeMat;     // 实例化后的材质

    [Header("Dynamic Values")]
    public Texture2D decalTexture;

    private const string litShader = "UI/Lit/Transparent";
    private const string unlitShader = "UI/Unlit/Transparent";

    private void Awake()
    {
        // 每个实例都创建独立材质
        runtimeMat = Instantiate(decalMaterial);
        GetComponent<MeshRenderer>().material = runtimeMat;
    }

    public void SetDecalTexture(Texture2D tex)
    {
        decalTexture = tex;

        // 1. 切换到 Unlit
        runtimeMat.shader = Shader.Find(unlitShader);

        // 2. 赋贴图
        runtimeMat.SetTexture("_MainTex", decalTexture);

        // 3. 切回 Lit
        runtimeMat.shader = Shader.Find(litShader);

        //Debug.Log(runtimeMat.GetTexture("_MainTex"));

    }

    private void OnDestroy() => OperatorAnnotations.Untrack(this);

    public void SetSize(float x, float z)
    {
        transform.localScale = new Vector3(x, 1, z);
    }
}
