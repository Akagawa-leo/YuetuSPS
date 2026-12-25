using System;
using System.Collections.Generic;
using System.IO;
using UnityEngine;
using UnityEngine.Rendering;

/// <summary>Optional display-only importer; this component never calls a solver.</summary>
[DisallowMultipleComponent]
[AddComponentMenu("CrackLab/V4.3 Wall Preview")]
public sealed class CrackLabV43Wall : MonoBehaviour
{
    [Tooltip("Absolute local directory containing manifest.json and tiles. Local +X/+Y map to the wall.")]
    public string bundleDirectory;
    public bool loadOnStart = true;
    public Material overlayMaterial;
    public float normalOffsetM = 0.002f;
    public string WallId { get; private set; }
    public double TimeSec { get; private set; }

#pragma warning disable 0649 // DTO fields are populated by JsonUtility.
    [Serializable] private sealed class Manifest
    {
        public string schemaVersion, wallId;
        public double timeSec;
        public float widthMm, heightMm;
        public float[] wallOriginMm;
        public Tile[] tiles;
    }
    [Serializable] private sealed class Tile
    {
        public string file;
        public float xMm, yMm, widthMm, heightMm, contentX, contentY, contentWidth, contentHeight;
    }
#pragma warning restore 0649
    private sealed class Rendered
    {
        public Texture2D Texture;
        public Mesh Mesh;
        public byte[] Bytes;
    }
    private const float Mm = 0.001f;
    private GameObject display;
    private Material ownedMaterial;
    private Dictionary<string, Rendered> current = new Dictionary<string, Rendered>(StringComparer.Ordinal);

    private void Start() { if (loadOnStart) Reload(); }

    [ContextMenu("Reload V4.3 wall bundle")]
    public void Reload()
    {
        if (Application.isPlaying && !TryLoad(bundleDirectory, out string reason))
            Debug.LogWarning("[CrackLab V4.3] " + reason, this);
    }

    public bool TryLoad(string directory, out string reason)
    {
        var built = new Dictionary<string, Rendered>(StringComparer.Ordinal);
        GameObject staging = null;
        try
        {
            if (!Application.isPlaying) throw new InvalidOperationException("Load in Play mode.");
            if (string.IsNullOrWhiteSpace(directory) || !Path.IsPathRooted(directory))
                throw new InvalidDataException("Set an absolute local bundle directory.");
            string root = Path.GetFullPath(directory).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar) + Path.DirectorySeparatorChar;
            string manifestPath = Path.Combine(root, "manifest.json");
            if (new FileInfo(manifestPath).Length > 64 * 1024 * 1024) throw new InvalidDataException("Manifest too large.");
            var manifest = JsonUtility.FromJson<Manifest>(File.ReadAllText(manifestPath));
            if (manifest == null || manifest.schemaVersion != "4.3" || string.IsNullOrWhiteSpace(manifest.wallId) ||
                !Finite(manifest.widthMm) || !Finite(manifest.heightMm) || manifest.widthMm <= 0 || manifest.heightMm <= 0 ||
                double.IsNaN(manifest.timeSec) || double.IsInfinity(manifest.timeSec) || manifest.timeSec < 0 ||
                manifest.tiles == null || manifest.tiles.Length > 4096 || !Finite(normalOffsetM) ||
                manifest.wallOriginMm == null || manifest.wallOriginMm.Length != 2 ||
                !Finite(manifest.wallOriginMm[0]) || !Finite(manifest.wallOriginMm[1]))
                throw new InvalidDataException("Invalid V4.3 manifest.");
            Material material = overlayMaterial;
            if (material == null)
            {
                if (ownedMaterial == null)
                {
                    Shader shader = Shader.Find("CrackLab/WallPreviewV43");
                    if (shader == null) throw new InvalidOperationException("Missing CrackLab/WallPreviewV43 shader. Assign a material for standalone builds.");
                    ownedMaterial = new Material(shader);
                }
                material = ownedMaterial;
            }
            staging = new GameObject("CrackLab V4.3 — " + manifest.wallId);
            staging.SetActive(false);
            staging.transform.SetParent(transform, false);
            staging.layer = gameObject.layer;
            long totalBytes = 0;
            long totalPixels = 0;
            foreach (Tile tile in manifest.tiles)
            {
                if (tile == null || string.IsNullOrWhiteSpace(tile.file) || Path.IsPathRooted(tile.file) ||
                    !tile.file.EndsWith(".png", StringComparison.OrdinalIgnoreCase)) throw new InvalidDataException("Expected a relative PNG.");
                string path = Path.GetFullPath(Path.Combine(root, tile.file));
                if (!path.StartsWith(root, Path.DirectorySeparatorChar == '\\' ? StringComparison.OrdinalIgnoreCase : StringComparison.Ordinal) || built.ContainsKey(path))
                    throw new InvalidDataException("Duplicate or out-of-bundle tile path.");
                Size(tile, manifest);
                var item = new Rendered();
                built.Add(path, item);
                long bytes = new FileInfo(path).Length;
                if (bytes < 24 || bytes > 16 * 1024 * 1024 || (totalBytes += bytes) > 128 * 1024 * 1024)
                    throw new InvalidDataException("PNG byte budget exceeded.");
                item.Bytes = File.ReadAllBytes(path);
                byte[] data = item.Bytes;
                if (data.Length != bytes) throw new InvalidDataException("Tile changed during read.");
                if (data[0] != 137 || data[1] != 80 || data[2] != 78 || data[3] != 71 || data[12] != 73 || data[13] != 72 || data[14] != 68 || data[15] != 82)
                    throw new InvalidDataException("Invalid PNG header.");
                uint px = UInt32BE(data,16), py = UInt32BE(data,20);
                if (px == 0 || py == 0 || px > 4096 || py > 4096 || (totalPixels += (long)px * py) > 32L * 1024 * 1024)
                    throw new InvalidDataException("PNG pixel budget exceeded.");
                if (current.TryGetValue(path, out var old) && Same(old.Bytes, item.Bytes))
                    item.Texture = old.Texture;
                else
                {
                    item.Texture = new Texture2D(2, 2, TextureFormat.RGBA32, false);
                    if (!ImageConversion.LoadImage(item.Texture, item.Bytes, true)) throw new InvalidDataException("Could not decode tile " + tile.file);
                    item.Texture.wrapMode = TextureWrapMode.Clamp;
                    item.Texture.filterMode = FilterMode.Bilinear;
                }
                item.Mesh = Quad(tile, manifest.wallOriginMm, normalOffsetM);
                var child = new GameObject(tile.file);
                child.layer = gameObject.layer;
                child.transform.SetParent(staging.transform, false);
                child.AddComponent<MeshFilter>().sharedMesh = item.Mesh;
                var renderer = child.AddComponent<MeshRenderer>();
                renderer.sharedMaterial = material;
                renderer.shadowCastingMode = ShadowCastingMode.Off;
                renderer.receiveShadows = false;
                var properties = new MaterialPropertyBlock();
                properties.SetTexture("_MainTex", item.Texture);
                renderer.SetPropertyBlock(properties);
            }
            if (display != null) { display.SetActive(false); Destroy(display); }
            Release(current, built);
            current = built;
            display = staging;
            staging.SetActive(true);
            TimeSec = manifest.timeSec;
            WallId = manifest.wallId;
            reason = null;
            return true;
        }
        catch (Exception ex)
        {
            if (staging != null) Destroy(staging);
            Release(built, current);
            reason = ex.Message;
            return false;
        }
    }

    private static void Size(Tile t, Manifest m)
    {
        float[] all = {t.xMm,t.yMm,t.widthMm,t.heightMm,t.contentX,t.contentY,t.contentWidth,t.contentHeight};
        foreach (float f in all) if (!Finite(f)) throw new InvalidDataException("Non-finite tile bounds.");
        const float eps = .002f;
        if (t.widthMm <= 0 || t.heightMm <= 0 || t.contentWidth <= 0 || t.contentHeight <= 0 ||
            t.contentX < t.xMm - eps || t.contentY < t.yMm - eps || t.contentX < -eps || t.contentY < -eps ||
            t.contentX+t.contentWidth > Mathf.Min(t.xMm+t.widthMm, m.widthMm)+eps ||
            t.contentY+t.contentHeight > Mathf.Min(t.yMm+t.heightMm, m.heightMm)+eps)
            throw new InvalidDataException("Owned tile region lies outside the wall or gutter.");
    }
    private static Mesh Quad(Tile t, float[] origin, float z)
    {
        float x = (t.contentX + origin[0])*Mm, y = (t.contentY + origin[1])*Mm;
        float xx = x + t.contentWidth*Mm, yy = y + t.contentHeight*Mm;
        float u = (t.contentX-t.xMm)/t.widthMm, v = (t.contentY-t.yMm)/t.heightMm;
        float uu = u+t.contentWidth/t.widthMm, vv = v+t.contentHeight/t.heightMm;
        return new Mesh {
            vertices = new[] {new Vector3(x,y,z),new Vector3(xx,y,z),new Vector3(xx,yy,z),new Vector3(x,yy,z)},
            uv = new[] {new Vector2(u,v),new Vector2(uu,v),new Vector2(uu,vv),new Vector2(u,vv)},
            triangles = new[] {0,1,2,0,2,3}
        };
    }
    private static bool Finite(float x) => !float.IsNaN(x) && !float.IsInfinity(x);
    private static uint UInt32BE(byte[] b, int i) => ((uint)b[i]<<24)|((uint)b[i+1]<<16)|((uint)b[i+2]<<8)|b[i+3];
    private static bool Same(byte[] a, byte[] b)
    {
        if (a == null || a.Length != b.Length) return false;
        for (int i=0; i<a.Length; i++) if (a[i]!=b[i]) return false;
        return true;
    }
    private static void Release(Dictionary<string, Rendered> source, Dictionary<string, Rendered> keep)
    {
        foreach (var pair in source)
        {
            var item = pair.Value;
            if (item.Mesh != null) Destroy(item.Mesh);
            if (item.Texture != null && (!keep.TryGetValue(pair.Key, out var other) || other.Texture != item.Texture)) Destroy(item.Texture);
        }
    }
    private void OnDestroy()
    {
        Release(current, new Dictionary<string, Rendered>());
        if (ownedMaterial != null) Destroy(ownedMaterial);
    }
}
