using System.Collections.Generic;
using UnityEngine;
using UnityEngine.Rendering;

/// <summary>
/// A01 true-morphology crack renderer.
/// Renders solved CrackLab V4 segments (propagation, bends, branches, variable opening width, tapered tips)
/// directly onto the tunnel wall while preserving the transform scale/anchor envelope expected by existing tooling.
/// </summary>
[RequireComponent(typeof(MeshFilter), typeof(MeshRenderer))]
public sealed class SiteCrackMesh : MonoBehaviour
{
    static readonly Color32 CoreColor = new Color32(10, 10, 10, 252);
    static readonly Color32 BranchColor = new Color32(18, 18, 18, 240);
    static readonly Color32 HaloColor = new Color32(26, 26, 26, 76);
    static Material sharedMaterial;

    Mesh mesh;
    MeshFilter filter;
    MeshRenderer meshRenderer;
    SiteEvolution.Morphology morphology;
    bool mirror;
    float lateralBend, bendPhase;

    int lastCount = -1;
    float lastSx = -1f, lastSy = -1f, lastFraction = -1f;

    readonly List<Vector3> vertices = new List<Vector3>();
    readonly List<Color32> colors = new List<Color32>();
    readonly List<int> triangles = new List<int>();

    public SiteEvolution.Morphology Morphology => morphology;
    public int VisibleSegments { get; private set; }
    public int VisibleBranchSegments { get; private set; }
    public int TotalSegments => morphology?.segments?.Length ?? 0;
    public int Forks => morphology?.forks ?? 0;
    public bool HasGeometry => VisibleSegments > 0 && mesh != null && mesh.vertexCount > 0;

    static Material SharedMaterial()
    {
        if (sharedMaterial) return sharedMaterial;
        Shader shader = Resources.Load<Shader>("CrackLab/SiteCrack");
        if (!shader) shader = Resources.Load<Shader>("CrackLab/CrackHistoryLine");
        if (!shader) shader = Shader.Find("Sprites/Default");
        sharedMaterial = new Material(shader) { name = "SiteCrackSharedMat" };
        return sharedMaterial;
    }

    public static SiteCrackMesh Attach(Renderer renderer, SiteEvolution.Morphology morphology,
        bool mirror = false, float lateralBend = 0f, float bendPhase = 0f)
    {
        if (!renderer) return null;
        var comp = renderer.GetComponent<SiteCrackMesh>();
        if (!comp) comp = renderer.gameObject.AddComponent<SiteCrackMesh>();
        comp.Configure(morphology, mirror, lateralBend, bendPhase);
        return comp;
    }

    public void Configure(SiteEvolution.Morphology data, bool flipX = false, float bend = 0f, float phase = 0f)
    {
        filter = GetComponent<MeshFilter>();
        meshRenderer = GetComponent<MeshRenderer>();
        morphology = data;
        mirror = flipX;
        lateralBend = bend;
        bendPhase = phase;
        lastCount = -1;
        lastSx = lastSy = lastFraction = -1f;
        if (!mesh)
        {
            mesh = new Mesh { name = "SiteCrackMorphology", indexFormat = IndexFormat.UInt32 };
            mesh.MarkDynamic();
        }
        filter.sharedMesh = mesh;
        meshRenderer.sharedMaterial = SharedMaterial();
        meshRenderer.shadowCastingMode = ShadowCastingMode.Off;
        meshRenderer.receiveShadows = false;
    }

    public void Render(double seconds, Vector3 centre, float targetWidth, float targetHeight, float fraction)
    {
        if (!meshRenderer) meshRenderer = GetComponent<MeshRenderer>();
        if (!filter) filter = GetComponent<MeshFilter>();

        // Maintain exact envelope transform so bottom anchor & localScale.y stay compatible with all checks.
        var tr = transform;
        float clampedFrac = Mathf.Max(0f, fraction);
        tr.position = centre + tr.up * (targetHeight * (clampedFrac - 1f) * 0.5f);
        float sx = Mathf.Max(1e-4f, targetWidth);
        float sy = Mathf.Max(1e-4f, targetHeight * clampedFrac);
        tr.localScale = new Vector3(sx, sy, 1f);

        if (morphology == null || morphology.segments == null || clampedFrac <= 0f)
        {
            VisibleSegments = 0;
            VisibleBranchSegments = 0;
            meshRenderer.enabled = false;
            return;
        }

        int count = morphology.VisibleCount(seconds);
        VisibleSegments = count;
        VisibleBranchSegments = count > 0 ? morphology.VisibleBranchCount(seconds) : 0;
        meshRenderer.enabled = count > 0;
        if (count == 0) return;

        if (count == lastCount && Mathf.Abs(sx - lastSx) < 1e-5f &&
            Mathf.Abs(sy - lastSy) < 1e-5f && Mathf.Abs(clampedFrac - lastFraction) < 1e-4f)
            return;

        lastCount = count;
        lastSx = sx;
        lastSy = sy;
        lastFraction = clampedFrac;
        Rebuild(count, targetWidth, targetHeight, sx, sy, clampedFrac);
    }

    void Rebuild(int count, float targetWidth, float targetHeight, float sx, float sy, float fraction)
    {
        vertices.Clear();
        colors.Clear();
        triangles.Clear();

        float invSx = 1f / sx;
        float invSy = 1f / sy;
        // Map normalized CrackLab V4 coordinates isotropically into world metres anchored at local y = -0.5.
        float physicalSpan = Mathf.Max(0.1f, targetHeight);
        float baseHalf = Mathf.Clamp(targetHeight * 0.0088f, 0.0115f, 0.0155f);
        float ageGain = 0.82f + 0.34f * fraction;
        var segs = morphology.segments;

        // Pass 1: weathered dark halo behind core (local +Z points into wall).
        for (int i = 0; i < count; i++)
            AddSegment(segs[i], physicalSpan, targetWidth, baseHalf * 1.45f, ageGain, invSx, invSy, 0.0005f, HaloColor, true);

        // Pass 2: crisp dark fissure core in front.
        for (int i = 0; i < count; i++)
        {
            var c = segs[i].branch == 0 ? CoreColor : BranchColor;
            AddSegment(segs[i], physicalSpan, targetWidth, baseHalf, ageGain, invSx, invSy, 0f, c, false);
        }

        mesh.Clear(false);
        mesh.SetVertices(vertices);
        mesh.SetColors(colors);
        mesh.SetTriangles(triangles, 0);
        mesh.RecalculateBounds();
    }

    Vector2 ToWorldPlane(float u, float v, float physicalSpan, float targetWidth)
    {
        float x = (mirror ? -u : u) * physicalSpan;
        if (Mathf.Abs(lateralBend) > 1e-5f)
            x += lateralBend * targetWidth * Mathf.Sin(v * 6f + bendPhase);
        float y = v * physicalSpan;
        return new Vector2(x, y);
    }

    /// <summary>
    /// Computes the world-space position of a normalized CrackLab V4 locus (u, v) on this crack,
    /// invariant to current reveal fraction so coupled seepage remains physically anchored to the fissure.
    /// </summary>
    public Vector3 LocusWorldPosition(Vector3 centre, float targetWidth, float targetHeight, float locusU, float locusV)
    {
        var tr = transform;
        float physicalSpan = Mathf.Max(0.1f, targetHeight);
        Vector2 p = ToWorldPlane(locusU, locusV, physicalSpan, targetWidth);
        Vector3 bottom = centre - tr.up * (targetHeight * 0.5f);
        return bottom + tr.right * p.x + tr.up * p.y;
    }

    void AddSegment(SiteEvolution.Segment s, float physicalSpan, float targetWidth,
        float baseHalf, float ageGain, float invSx, float invSy, float localZ, Color32 color, bool halo)
    {
        Vector2 a = ToWorldPlane(s.ax, s.ay, physicalSpan, targetWidth);
        Vector2 b = ToWorldPlane(s.bx, s.by, physicalSpan, targetWidth);
        Vector2 diff = b - a;
        float len = diff.magnitude;
        if (len < 1e-5f) return;

        Vector2 dir = diff / len;
        Vector2 normal = new Vector2(-dir.y, dir.x);

        float openGain = Mathf.Clamp(s.opening / 0.003f, 0.72f, 1.45f);
        float branchScale = s.branch == 0 ? 1.0f : s.branch == 1 ? 0.68f : 0.48f;
        float halfA = baseHalf * openGain * ageGain * branchScale;
        float halfB = s.tip ? halfA * (halo ? 0.42f : 0.28f) : halfA * 0.94f;

        // Extend non-tip endpoints slightly so bent polylines and branch junctions join seamlessly.
        float capA = halfA * 0.45f;
        float capB = s.tip ? halfB * 0.15f : halfB * 0.45f;
        Vector2 pA = a - dir * capA;
        Vector2 pB = b + dir * capB;

        Vector2 v0 = pA - normal * halfA;
        Vector2 v1 = pA + normal * halfA;
        Vector2 v2 = pB + normal * halfB;
        Vector2 v3 = pB - normal * halfB;

        int k = vertices.Count;
        vertices.Add(new Vector3(v0.x * invSx, -0.5f + v0.y * invSy, localZ));
        vertices.Add(new Vector3(v1.x * invSx, -0.5f + v1.y * invSy, localZ));
        vertices.Add(new Vector3(v2.x * invSx, -0.5f + v2.y * invSy, localZ));
        vertices.Add(new Vector3(v3.x * invSx, -0.5f + v3.y * invSy, localZ));
        colors.Add(color);
        colors.Add(color);
        colors.Add(color);
        colors.Add(color);
        triangles.Add(k); triangles.Add(k + 1); triangles.Add(k + 2);
        triangles.Add(k); triangles.Add(k + 2); triangles.Add(k + 3);
    }

    void OnDestroy()
    {
        if (mesh)
        {
            if (Application.isPlaying) Destroy(mesh);
            else DestroyImmediate(mesh);
        }
    }
}
