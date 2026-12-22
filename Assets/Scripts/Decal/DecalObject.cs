using System;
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

    private Vector3 nativeScale = new Vector3(1f, 1f, 1f);
    private float scaleFactor = 1f;
    private bool hasScaleFactor;
    private bool initialized;

    private void Awake()
    {
        EnsureInitialized();
    }

    /// <summary>
    /// Lazily initializes runtime material and captures the prefab's native
    /// local scale. Safe to call outside play mode (e.g. from EditMode tests).
    /// </summary>
    public void EnsureInitialized()
    {
        if (initialized)
        {
            return;
        }
        nativeScale = transform.localScale;

        MeshRenderer renderer = GetComponent<MeshRenderer>();
        if (renderer != null)
        {
            if (decalMaterial != null)
            {
                runtimeMat = Instantiate(decalMaterial);
                renderer.material = runtimeMat;
            }
            else
            {
                runtimeMat = renderer.sharedMaterial;
            }
        }
        initialized = true;
    }

    public void SetDecalTexture(Texture2D tex)
    {
        EnsureInitialized();
        decalTexture = tex;

        if (runtimeMat != null)
        {
            // 1. 切换到 Unlit
            Shader unlit = Shader.Find(unlitShader);
            if (unlit != null)
            {
                runtimeMat.shader = unlit;
            }

            // 2. 赋贴图
            runtimeMat.SetTexture("_MainTex", decalTexture);

            // 3. 切回 Lit
            Shader lit = Shader.Find(litShader);
            if (lit != null)
            {
                runtimeMat.shader = lit;
            }
        }

        if (hasScaleFactor)
        {
            ApplyScale();
        }
    }

    /// <summary>
    /// Applies a uniform magnification factor relative to the prefab's native
    /// scale. The texture's native aspect ratio is preserved when a texture is
    /// available.
    /// </summary>
    private void OnDestroy() => OperatorAnnotations.Untrack(this);

    public void SetScaleFactor(float factor)
    {
        if (!SimulationParameterRules.IsFinite(factor)
            || factor < SimulationParameterRules.MinDecalScale
            || factor > SimulationParameterRules.MaxDecalScale)
        {
            throw new ArgumentOutOfRangeException("factor", factor, "Decal scale factor is out of range.");
        }
        EnsureInitialized();
        scaleFactor = factor;
        hasScaleFactor = true;
        ApplyScale();
    }

    public float GetScaleFactor()
    {
        return scaleFactor;
    }

    /// <summary>
    /// Uniform overload for the decal magnification factor.
    /// </summary>
    public void SetSize(float uniformScale)
    {
        SetScaleFactor(uniformScale);
    }

    /// <summary>
    /// Legacy overload kept for compatibility. Non-uniform sizes would squash
    /// the decal, so only equal X/Z factors are accepted.
    /// </summary>
    public void SetSize(float x, float z)
    {
        if (!Mathf.Approximately(x, z))
        {
            throw new ArgumentException("Decal size must be uniform; use SetScaleFactor or SetSize(float).", "z");
        }
        SetScaleFactor(x);
    }

    private void ApplyScale()
    {
        int width = decalTexture != null ? decalTexture.width : 0;
        int height = decalTexture != null ? decalTexture.height : 0;
        transform.localScale = SimulationParameterRules.ComputeDecalScale(nativeScale, scaleFactor, width, height);
    }
}
