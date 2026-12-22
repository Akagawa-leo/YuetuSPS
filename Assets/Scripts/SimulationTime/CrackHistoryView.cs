using System;
using System.Globalization;
using System.IO;
using SFB;
using UnityEngine;
using UnityEngine.Rendering;

namespace Yuetu.SimulationTime
{
    [RequireComponent(typeof(MeshFilter), typeof(MeshRenderer))]
    public sealed class CrackHistoryView : MonoBehaviour
    {
        private CrackHistory history;
        private Mesh mesh;
        private Material material;
        private MeshRenderer meshRenderer;
        private bool preview;
        private double previewTime;
        private float mileage = 6, height = 4, patchSize = 2;
        private string mileageText = "6", heightText = "4", sizeText = "2", status = "";
        public int DisplayedEdges { get; private set; }

        private void Awake()
        {
            meshRenderer = GetComponent<MeshRenderer>();
            meshRenderer.enabled = false;
        }

        public static CrackHistoryView Create(Transform parent)
        {
            var host = new GameObject("CrackLab history on tunnel wall");
            host.transform.SetParent(parent, false);
            return host.AddComponent<CrackHistoryView>();
        }

        public void Load(string json)
        {
            var next = CrackHistory.Parse(json);
            if (!meshRenderer) meshRenderer = GetComponent<MeshRenderer>();
            if (!material)
            {
                var shader = Resources.Load<Shader>("CrackLab/CrackHistoryLine");
                if (!shader) throw new InvalidOperationException("CrackLab line shader is missing.");
                meshRenderer.sharedMaterial = material = new Material(shader);
            }
            var nextMesh = MakeMesh(next);
            GetComponent<MeshFilter>().sharedMesh = nextMesh;
            Release(mesh);
            mesh = nextMesh;
            history = next;
            preview = false;
            DisplayedEdges = -1;
            Place();
            RenderAt(0);
        }

        public void RenderAt(double elapsedSeconds)
        {
            if (history == null) return;
            int count = history.VisibleCount(preview ? previewTime : elapsedSeconds);
            if (count == DisplayedEdges) return;
            if (history.Count > 0)
            {
                mesh.SetSubMesh(0, new SubMeshDescriptor(0, count * 6) { bounds = mesh.bounds },
                    MeshUpdateFlags.DontRecalculateBounds);
            }
            meshRenderer.enabled = count > 0;
            DisplayedEdges = count;
        }

        public void PreviewAt(double seconds)
        {
            if (history == null) throw new InvalidOperationException("Load a CrackLab history first.");
            if (double.IsNaN(seconds) || double.IsInfinity(seconds)) throw new ArgumentOutOfRangeException(nameof(seconds));
            previewTime = Math.Max(0, Math.Min(seconds, history.Duration));
            preview = true;
            RenderAt(0);
        }

        public void FollowClock(double elapsedSeconds)
        {
            preview = false;
            RenderAt(elapsedSeconds);
        }

        public void DrawControls(double elapsedSeconds)
        {
            GUILayout.Label("CrackLab V3.1 — evolution history");
            GUILayout.BeginHorizontal();
            if (GUILayout.Button("Load example")) Try(() => {
                var demo = Resources.Load<TextAsset>("CrackLab/DemoHistory");
                if (!demo) throw new InvalidOperationException("Bundled example is missing.");
                Load(demo.text); RenderAt(elapsedSeconds);
            });
            if (GUILayout.Button("Import JSON")) Try(() => {
                var paths = StandaloneFileBrowser.OpenFilePanel("Import CrackLab V3.1 history", "", "json", false);
                if (paths == null || paths.Length == 0) return;
                var file = new FileInfo(paths[0]);
                if (file.Length > CrackHistory.MaxJsonChars) throw new InvalidDataException("CrackLab export exceeds 16 MB.");
                Load(File.ReadAllText(file.FullName)); RenderAt(elapsedSeconds);
            });
            GUILayout.EndHorizontal();
            if (history != null)
            {
                double shown = preview ? previewTime : Math.Min(elapsedSeconds, history.Duration);
                GUILayout.Label($"{(preview ? "Preview" : "Following clock")}  {shown:0.00} / {history.Duration:0.00} s   |   {DisplayedEdges}/{history.Count} edges");
                if (history.Duration > 0)
                {
                    float old = (float)(shown / history.Duration);
                    float chosen = GUILayout.HorizontalSlider(old, 0f, 1f);
                    if (chosen != old) PreviewAt(chosen * history.Duration);
                }
                if (GUILayout.Button(preview ? "Follow simulation clock" : "Hold current time for preview"))
                {
                    if (preview) FollowClock(elapsedSeconds);
                    else PreviewAt(shown);
                }
                GUILayout.Label("Mileage / height / patch size (m)");
                GUILayout.BeginHorizontal();
                mileageText = GUILayout.TextField(mileageText);
                heightText = GUILayout.TextField(heightText);
                sizeText = GUILayout.TextField(sizeText);
                if (GUILayout.Button("Place")) Try(() => {
                    float z = Number(mileageText, 0, 10000), y = Number(heightText, 0, 20), size = Number(sizeText, 0.01f, 10);
                    mileage = z; height = y; patchSize = size; Place();
                });
                GUILayout.EndHorizontal();
            }
            if (!string.IsNullOrEmpty(status)) GUILayout.Label(status);
        }

        private void Place()
        {
            transform.position = SimulationRuntime.ComputeDecalWorldPosition(mileage, height) - Vector3.right * 0.005f;
            transform.rotation = Quaternion.Euler(0, 90, 0);
            transform.localScale = new Vector3(patchSize, patchSize, 1);
        }

        private static Mesh MakeMesh(CrackHistory history)
        {
            var vertices = new Vector3[4 * history.Count];
            var indices = new int[6 * history.Count];
            for (int i = 0; i < history.Count; ++i)
            {
                Vector2 a = WallPoint(history[i].From), b = WallPoint(history[i].To);
                Vector2 normal = new Vector2(-(b - a).y, (b - a).x).normalized * 0.0024f;
                // Extend ends by the line half-width to keep adjacent segments connected.
                Vector2 cap = (b - a).normalized * 0.0024f;
                a -= cap; b += cap;
                int v = i * 4, t = i * 6;
                vertices[v] = a - normal; vertices[v + 1] = a + normal;
                vertices[v + 2] = b + normal; vertices[v + 3] = b - normal;
                indices[t] = v; indices[t + 1] = v + 1; indices[t + 2] = v + 2;
                indices[t + 3] = v; indices[t + 4] = v + 2; indices[t + 5] = v + 3;
            }
            var result = new Mesh { name = "CrackLab temporal crack edges", indexFormat = IndexFormat.UInt32 };
            result.vertices = vertices;
            result.triangles = indices;
            return result;
        }

        private static Vector2 WallPoint(Vector2 p)
        {
            float patch = CrackHistory.PatchMillimetres;
            return new Vector2(Mathf.Lerp(-0.5f, 0.5f, (p.x + 0.5f) / patch), Mathf.Lerp(0.5f, -0.5f, (p.y + 0.5f) / patch));
        }

        private static float Number(string text, float min, float max)
        {
            if (!float.TryParse(text, NumberStyles.Float, CultureInfo.InvariantCulture, out var value) || !(value >= min && value <= max))
                throw new FormatException($"Enter a number between {min} and {max}.");
            return value;
        }

        private void Try(Action action) { try { action(); status = ""; } catch (Exception ex) { status = ex.Message; } }
        private static void Release(UnityEngine.Object obj)
        {
            if (!obj) return;
            if (Application.isPlaying) Destroy(obj); else DestroyImmediate(obj);
        }
        private void OnDestroy() { Release(mesh); Release(material); }
    }
}
