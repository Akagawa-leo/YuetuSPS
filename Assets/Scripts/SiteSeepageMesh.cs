using System.Collections.Generic;
using UnityEngine;
using UnityEngine.Rendering;

/// <summary>
/// A02 fracture-conformal coupled seepage renderer.
/// Renders damp concrete seepage radiating directly from open CrackLab V4 crack segments
/// and expanding outward/downward from the physical breakthrough locus while preserving
/// exact transform localScale invariants required by verification checks.
/// </summary>
[RequireComponent(typeof(MeshFilter), typeof(MeshRenderer))]
public sealed class SiteSeepageMesh : MonoBehaviour
{
    static Material sharedMaterial;

    Mesh mesh;
    MeshFilter filter;
    MeshRenderer meshRenderer;
    SiteEvolution.Morphology morphology;
    SiteEvolution.CouplingInfo coupling;
    uint seed;

    int lastVisCount = -1;
    float lastWet = -1f, lastSx = -1f, lastSy = -1f;

    readonly List<Vector3> vertices = new List<Vector3>();
    readonly List<Vector2> uvs = new List<Vector2>();
    readonly List<Color32> colors = new List<Color32>();
    readonly List<int> triangles = new List<int>();

    public bool HasGeometry => mesh != null && mesh.vertexCount > 0 && meshRenderer && meshRenderer.enabled;

    static Material SharedMaterial()
    {
        if (sharedMaterial) return sharedMaterial;
        Shader shader = Resources.Load<Shader>("CrackLab/SiteSeepage");
        if (!shader) shader = Resources.Load<Shader>("CrackLab/SiteCrack");
        if (!shader) shader = Shader.Find("Sprites/Default");
        sharedMaterial = new Material(shader) { name = "SiteSeepageSharedMat" };
        return sharedMaterial;
    }

    public static SiteSeepageMesh Attach(Renderer renderer, SiteEvolution.Morphology morphology,
        SiteEvolution.CouplingInfo coupling, uint seed = 42u)
    {
        if (!renderer) return null;
        var comp = renderer.GetComponent<SiteSeepageMesh>();
        if (!comp) comp = renderer.gameObject.AddComponent<SiteSeepageMesh>();
        comp.Configure(morphology, coupling, seed);
        return comp;
    }

    public void Configure(SiteEvolution.Morphology morph, SiteEvolution.CouplingInfo info, uint siteSeed = 42u)
    {
        filter = GetComponent<MeshFilter>();
        meshRenderer = GetComponent<MeshRenderer>();
        morphology = morph;
        coupling = info;
        seed = siteSeed;
        lastVisCount = -1;
        lastWet = lastSx = lastSy = -1f;
        if (!mesh)
        {
            mesh = new Mesh { name = "SiteCoupledSeepage", indexFormat = IndexFormat.UInt32 };
            mesh.MarkDynamic();
        }
        filter.sharedMesh = mesh;
        meshRenderer.sharedMaterial = SharedMaterial();
        meshRenderer.shadowCastingMode = ShadowCastingMode.Off;
        meshRenderer.receiveShadows = false;
    }

    public void Render(double seconds, Vector3 crackCentre, float targetWidth, float targetHeight,
        float wetFraction, Vector3 baseScale, Vector3 wallNormal, SiteCrackMesh crackMesh, bool sideWall)
    {
        if (!meshRenderer) meshRenderer = GetComponent<MeshRenderer>();
        if (!filter) filter = GetComponent<MeshFilter>();

        float w = Mathf.Max(0f, wetFraction);
        if (w <= 0f || coupling == null || !coupling.enabled || morphology == null || morphology.segments == null)
        {
            meshRenderer.enabled = false;
            return;
        }

        float scale = Mathf.Sqrt(w);
        float sx = Mathf.Max(1e-4f, baseScale.x * scale);
        float sy = Mathf.Max(1e-4f, baseScale.y * scale);
        var tr = transform;
        tr.localScale = new Vector3(sx, sy, baseScale.z);

        // Anchor transform right at the crack's physical breakthrough locus, 6 mm behind the crack fissure.
        Vector3 locusWorld = crackMesh
            ? crackMesh.LocusWorldPosition(crackCentre, targetWidth, targetHeight, coupling.locusU, coupling.locusV)
            : crackCentre;
        tr.position = locusWorld - wallNormal * 0.006f;
        meshRenderer.enabled = true;

        int visCount = morphology.VisibleCount(seconds);
        if (visCount <= 0) visCount = Mathf.Min(1, morphology.segments.Length);

        if (visCount == lastVisCount && Mathf.Abs(w - lastWet) < 0.008f &&
            Mathf.Abs(sx - lastSx) < 1e-4f && Mathf.Abs(sy - lastSy) < 1e-4f)
            return;

        lastVisCount = visCount;
        lastWet = w;
        lastSx = sx;
        lastSy = sy;
        Rebuild(visCount, targetHeight, w, scale, sx, sy, sideWall);
    }

    void Rebuild(int visCount, float targetHeight, float wetFraction, float sqrtW, float sx, float sy, bool sideWall)
    {
        vertices.Clear();
        uvs.Clear();
        colors.Clear();
        triangles.Clear();

        float invSx = 1f / sx;
        float invSy = 1f / sy;
        float span = Mathf.Max(0.1f, targetHeight);
        float locusPx = coupling.locusU * span;
        float locusPy = coupling.locusV * span;

        // Wet concrete sRGB coloration: dark cool-slate moisture tint (B > R) matching natural concrete seepage.
        byte coreAlpha = (byte)Mathf.RoundToInt(Mathf.Lerp(108f, 182f, sqrtW));
        byte midAlpha = (byte)Mathf.RoundToInt(coreAlpha * 0.56f);
        byte ribbonCoreAlpha = (byte)Mathf.RoundToInt(coreAlpha * 0.72f);
        var coreColor = new Color32(22, 40, 54, coreAlpha);
        var midColor = new Color32(34, 52, 66, midAlpha);
        var edgeColor = new Color32(44, 62, 76, 0);
        var ribbonCore = new Color32(20, 38, 52, ribbonCoreAlpha);
        var ribbonEdge = new Color32(40, 58, 72, 0);

        // Layer 1: Organic seepage plume + gravity trickle centered at physical breakthrough locus.
        float baseRadius = span * (0.075f + 0.23f * sqrtW);
        float phase = (seed % 360u) * Mathf.Deg2Rad;
        AddOrganicPlume(0f, 0f, baseRadius, phase, sqrtW, sideWall, invSx, invSy, 0.0004f, coreColor, midColor, edgeColor);

        // Secondary slight gravity lobe below locus on side walls once seepage matures.
        if (sideWall && wetFraction > 0.18f)
        {
            float dripDrop = baseRadius * (0.48f + 0.35f * sqrtW);
            float dripR = baseRadius * (0.58f + 0.16f * sqrtW);
            var dripCore = new Color32(26, 44, 58, (byte)Mathf.RoundToInt(coreAlpha * 0.74f));
            var dripMid = new Color32(38, 56, 70, (byte)Mathf.RoundToInt(midAlpha * 0.68f));
            AddOrganicPlume(baseRadius * 0.06f * Mathf.Sin(phase), -dripDrop, dripR, phase + 1.9f, sqrtW, true,
                invSx, invSy, 0.0005f, dripCore, dripMid, edgeColor);
        }

        // Layer 2: Fracture-conformal wet bleed ribbons along active open CrackLab V4 segments.
        float spreadR = Mathf.Max(0.18f, baseRadius * 1.65f);
        float invTwoSigmaSq = 1f / (2f * spreadR * spreadR);
        var segs = morphology.segments;
        for (int i = 0; i < visCount; i++)
        {
            var s = segs[i];
            float ax = s.ax * span - locusPx;
            float ay = s.ay * span - locusPy;
            float bx = s.bx * span - locusPx;
            float by = s.by * span - locusPy;
            float mx = 0.5f * (ax + bx);
            float my = 0.5f * (ay + by);
            float d2 = mx * mx + my * my;
            float prox = Mathf.Exp(-d2 * invTwoSigmaSq);
            if (prox < 0.06f) continue;

            float openGain = Mathf.Clamp(s.opening / 0.003f, 0.72f, 1.50f);
            float branchGain = s.branch == 0 ? 1.0f : 0.72f;
            float halfW = span * (0.028f + 0.088f * sqrtW) * (0.30f + 0.70f * prox) * openGain * branchGain;
            byte segAlpha = (byte)Mathf.RoundToInt(ribbonCore.a * (0.38f + 0.62f * prox));
            var segCore = new Color32(ribbonCore.r, ribbonCore.g, ribbonCore.b, segAlpha);
            AddFeatheredSegment(ax, ay, bx, by, halfW, invSx, invSy, 0.0002f, segCore, ribbonEdge);
        }

        mesh.Clear(false);
        mesh.SetVertices(vertices);
        mesh.SetUVs(0, uvs);
        mesh.SetColors(colors);
        mesh.SetTriangles(triangles, 0);
        mesh.RecalculateBounds();
    }

    void AddOrganicPlume(float cx, float cy, float radius, float phase, float sqrtW, bool sideWall,
        float invSx, float invSy, float localZ, Color32 core, Color32 mid, Color32 edge)
    {
        const int spokes = 24;
        int centerIdx = vertices.Count;
        vertices.Add(new Vector3(cx * invSx, cy * invSy, localZ));
        uvs.Add(new Vector2(cx + 0.5f, cy + 0.5f));
        colors.Add(core);

        int midStart = vertices.Count;
        int outerStart = midStart + spokes;
        for (int i = 0; i < spokes; i++)
        {
            float a = i * (Mathf.PI * 2f / spokes);
            float ca = Mathf.Cos(a);
            float sa = Mathf.Sin(a);
            float lobe = 1f
                + 0.18f * Mathf.Sin(3f * a + phase)
                + 0.11f * Mathf.Cos(5f * a - phase * 1.4f)
                + 0.07f * Mathf.Sin(2f * a + 0.8f);
            if (sideWall && sa < 0f) lobe *= 1f + 0.36f * (-sa) * sqrtW;
            float rOuter = radius * lobe;
            float rMid = rOuter * 0.56f;

            float mx = cx + ca * rMid;
            float my = cy + sa * rMid;
            vertices.Add(new Vector3(mx * invSx, my * invSy, localZ));
            uvs.Add(new Vector2(mx + 0.5f, my + 0.5f));
            colors.Add(mid);
        }
        for (int i = 0; i < spokes; i++)
        {
            float a = i * (Mathf.PI * 2f / spokes);
            float ca = Mathf.Cos(a);
            float sa = Mathf.Sin(a);
            float lobe = 1f
                + 0.18f * Mathf.Sin(3f * a + phase)
                + 0.11f * Mathf.Cos(5f * a - phase * 1.4f)
                + 0.07f * Mathf.Sin(2f * a + 0.8f);
            if (sideWall && sa < 0f) lobe *= 1f + 0.36f * (-sa) * sqrtW;
            float rOuter = radius * lobe;

            float ox = cx + ca * rOuter;
            float oy = cy + sa * rOuter;
            vertices.Add(new Vector3(ox * invSx, oy * invSy, localZ));
            uvs.Add(new Vector2(ox + 0.5f, oy + 0.5f));
            colors.Add(edge);
        }

        for (int i = 0; i < spokes; i++)
        {
            int next = (i + 1) % spokes;
            int m0 = midStart + i, m1 = midStart + next;
            int o0 = outerStart + i, o1 = outerStart + next;
            triangles.Add(centerIdx); triangles.Add(m0); triangles.Add(m1);
            triangles.Add(m0); triangles.Add(o0); triangles.Add(o1);
            triangles.Add(m0); triangles.Add(o1); triangles.Add(m1);
        }
    }

    void AddFeatheredSegment(float ax, float ay, float bx, float by, float halfW,
        float invSx, float invSy, float localZ, Color32 core, Color32 edge)
    {
        float dx = bx - ax, dy = by - ay;
        float len = Mathf.Sqrt(dx * dx + dy * dy);
        if (len < 1e-4f) return;
        float tx = dx / len, ty = dy / len;
        float nx = -ty, ny = tx;

        float cap = halfW * 0.45f;
        float pax = ax - tx * cap, pay = ay - ty * cap;
        float pbx = bx + tx * cap, pby = by + ty * cap;
        float innerHalf = halfW * 0.34f;

        int k = vertices.Count;
        void AddV(float px, float py, Color32 c)
        {
            vertices.Add(new Vector3(px * invSx, py * invSy, localZ));
            uvs.Add(new Vector2(px + 0.5f, py + 0.5f));
            colors.Add(c);
        }

        // 4 transverse vertices at A (left outer, left core, right core, right outer)
        AddV(pax - nx * halfW, pay - ny * halfW, edge);
        AddV(pax - nx * innerHalf, pay - ny * innerHalf, core);
        AddV(pax + nx * innerHalf, pay + ny * innerHalf, core);
        AddV(pax + nx * halfW, pay + ny * halfW, edge);

        // 4 transverse vertices at B
        AddV(pbx - nx * halfW, pby - ny * halfW, edge);
        AddV(pbx - nx * innerHalf, pby - ny * innerHalf, core);
        AddV(pbx + nx * innerHalf, pby + ny * innerHalf, core);
        AddV(pbx + nx * halfW, pby + ny * halfW, edge);

        for (int strip = 0; strip < 3; strip++)
        {
            int a0 = k + strip, a1 = k + strip + 1;
            int b0 = k + 4 + strip, b1 = k + 4 + strip + 1;
            triangles.Add(a0); triangles.Add(a1); triangles.Add(b1);
            triangles.Add(a0); triangles.Add(b1); triangles.Add(b0);
        }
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
