using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Threading.Tasks;
using UnityEngine;
using UnityEngine.SceneManagement;

// Synchronized full-tunnel front-end. The preferred fracture core (v4-core.js) stays unchanged
// in a local Node process; Unity advances the shared clock, picks the camera window and renders
// the evolving fine cracks that are currently visible on the wall.
public sealed class FullTunnelLodBridge : MonoBehaviour
{
    [Serializable] public class GridInfo { public float length; public int spans, sectors; public float outerRadius; }
    [Serializable] public class Candidate { public int cell; public float z, y, theta, probability; public string crackId; public Endpoint[] coarseEdges; }
    [Serializable] public class Endpoint { public float[] from, to; public float lengthMm; }
    [Serializable] public class Refined { public string id, localStatus; public Candidate anchor; public int localSeed, edgeCount; public float lengthMm, centerDistMm; public Endpoint[] edges; }
    [Serializable] public class Reply
    {
        public bool ok, finished; public string error; public int time, coarseCells, coarseCracks, potentialCells;
        public float meanModelProbability; public string coreHash;
        public GridInfo grid; public Candidate[] candidates; public float[] probability; public Refined[] refined, fineStates;
    }

    private Process process;
    private Reply current;
    private Texture2D probabilityTexture;
    private readonly Dictionary<string, GameObject> detailObjects = new Dictionary<string, GameObject>();
    private readonly Dictionary<string, int> detailCounts = new Dictionary<string, int>();
    private readonly List<Candidate> usable = new List<Candidate>();
    private int chosen;
    private Task<string> pending;
    private float nextTickAt;
    private const float TickInterval = 0.35f;
    private bool paused, playing, expanded;
    private float requestedLength;
    private string status = "正在启动原版裂缝核心...";
    private string visibleStatus = "等待裂缝计算";
    private bool annotationsOn;

    [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.AfterSceneLoad)]
    private static void Install()
    {
        if (SceneManager.GetActiveScene().name == "SampleScene" && FindObjectOfType<FullTunnelLodBridge>() == null)
            new GameObject("Full Tunnel LOD (preferred core)").AddComponent<FullTunnelLodBridge>();
    }

    private void Start()
    {
        try
        {
            string tools = Path.GetFullPath(Path.Combine(Application.dataPath, "..", "tools", "cracklab-v4"));
            string script = Path.Combine(tools, "multiscale", "unity-bridge.cjs");
            string node = Environment.GetEnvironmentVariable("FULL_TUNNEL_NODE");
            if (string.IsNullOrEmpty(node)) node = @"D:\nodejs\node.exe";
            if (!File.Exists(node)) node = "node";
            if (!File.Exists(script)) throw new FileNotFoundException("Missing bridge script", script);
            var info = new ProcessStartInfo
            {
                FileName = node, Arguments = "\"" + script + "\"", WorkingDirectory = tools,
                UseShellExecute = false, RedirectStandardInput = true, RedirectStandardOutput = true,
                RedirectStandardError = true, CreateNoWindow = true, StandardOutputEncoding = Encoding.UTF8
            };
            process = new Process { StartInfo = info };
            process.Start();
            BeginAsyncReader();
            playing = true;
            InitializeTunnel();
        }
        catch (Exception ex)
        {
            status = "启动失败: " + ex.Message;
            UnityEngine.Debug.LogError("[FullTunnelLod] " + ex);
        }
    }

    private void BeginAsyncReader()
    {
        // stderr must be drained so a Node diagnostic can never block the pipe.
        process.ErrorDataReceived += (s, e) => { };
        process.BeginErrorReadLine();
    }

    private void UpdateUsable()
    {
        string id = usable.Count == 0 ? null : usable[chosen % usable.Count].crackId;
        usable.Clear();
        if (current == null) return;
        foreach (Candidate c in current.candidates ?? new Candidate[0])
            if (!string.IsNullOrEmpty(c.crackId)) usable.Add(c);
        if (usable.Count == 0) chosen = 0;
        else
        {
            int previous = usable.FindIndex(c => c.crackId == id);
            chosen = previous >= 0 ? previous : chosen % usable.Count;
        }
    }

    private static float TunnelLength()
    {
        int count = SimulationRuntime.SpawnedTunnelSegments.Count;
        return (count > 0 ? count : Config.Instance.length) * SimulationParameterRules.TunnelSegmentLength;
    }

    private void InitializeTunnel()
    {
        requestedLength = TunnelLength();
        Request("{\"cmd\":\"init\",\"lengthM\":" + requestedLength.ToString(System.Globalization.CultureInfo.InvariantCulture) + "}");
    }

    private void Request(string line)
    {
        // One in-flight request: if the solver is busy, the simulation clock slows down, not the UI.
        Process node = process;
        pending = Task.Run(() =>
        {
            node.StandardInput.WriteLine(line);
            node.StandardInput.Flush();
            return node.StandardOutput.ReadLine() ?? throw new EndOfStreamException("Node 计算进程已退出");
        });
        nextTickAt = Time.unscaledTime + TickInterval;
    }

    private void BuildProbabilityTexture(Reply reply)
    {
        if (reply == null || reply.grid == null || reply.probability == null) return;
        if (probabilityTexture != null) Destroy(probabilityTexture);
        int w = reply.grid.sectors, h = reply.grid.spans;
        probabilityTexture = new Texture2D(w, h, TextureFormat.RGBA32, false);
        probabilityTexture.filterMode = FilterMode.Point;
        for (int r = 0; r < h; r++)
            for (int j = 0; j < w; j++)
            {
                float p = Mathf.Clamp01(reply.probability[r * w + j]);
                Color c = Color.Lerp(new Color(0.86f, 0.94f, 0.98f), new Color(0.95f, 0.35f, 0.10f), p);
                probabilityTexture.SetPixel(j, h - 1 - r, c);
            }
        probabilityTexture.Apply();
    }

    private void LookAtChosen()
    {
        if (usable.Count == 0) return;
        Candidate c = usable[chosen % usable.Count];
        CameraSwitch cameras = FindObjectOfType<CameraSwitch>();
        if (cameras == null || !cameras.SelectCamera(3)) return;
        Camera cam = cameras.GetCamera(3);
        if (cam == null) return;
        foreach (ChangeView view in FindObjectsOfType<ChangeView>(true))
        {
            if (view.objectA == null || view.objectA.name != "CarView" || view.objectB == null) continue;
            if (!view.objectA.activeSelf) view.Toggle();
            break;
        }
        // One camera coordinate convention: move the rig root along the tunnel and keep Camera3
        // in its original local side-view transform relative to the wall's height.
        Vector3 wall = WallPosition(c);
        const float cameraLocalZ = -4.44f;
        cameras.transform.position = new Vector3(0f, 0f, wall.z - cameraLocalZ);
        cam.transform.localPosition = new Vector3(0f, wall.y, cameraLocalZ);
        cam.transform.localRotation = Quaternion.LookRotation(Vector3.right, Vector3.up);
    }

    private static Vector3 WallPosition(Candidate c) =>
        SimulationRuntime.ComputeDecalWorldPosition(c.z, c.y) - Vector3.right * 0.015f;

    private void ApplyReply(Reply reply)
    {
        if (reply == null || !reply.ok) throw new InvalidDataException(reply?.error ?? "Node 未返回结果");
        current = reply;
        UpdateUsable();
        BuildProbabilityTexture(current);
        ShowCracks(current.refined);
        visibleStatus = "隧道裂缝 " + usable.Count + " 条";
        status = "时间 " + (current.time / 3600f).ToString("0.00") + " h | 裂缝 " + current.coarseCracks +
            " | 高风险单元 " + current.potentialCells;
    }

    private void ShowCracks(Refined[] refined)
    {
        var fineById = new Dictionary<string, Refined>();
        if (refined != null)
            foreach (Refined fine in refined)
                if (fine != null && !string.IsNullOrEmpty(fine.id) && fine.edges != null && fine.edges.Length > 0)
                    fineById[fine.id] = fine;

        var live = new HashSet<string>();
        foreach (Candidate anchor in usable)
        {
            string id = anchor.crackId;
            bool isFine = fineById.TryGetValue(id, out Refined fine);
            Endpoint[] edges = isFine ? fine.edges : anchor.coarseEdges;
            if (edges == null || edges.Length == 0) continue;
            live.Add(id);
            Vector3 position = WallPosition(anchor);
            int meshKey = isFine ? edges.Length : -edges.Length;
            if (detailObjects.TryGetValue(id, out GameObject existing) && existing != null &&
                existing.transform.position == position && detailCounts.TryGetValue(id, out int key) && key == meshKey) continue;
            DestroyDetail(id);
            GameObject obj = new GameObject((isFine ? "Fine crack " : "Coarse crack ") + id);
            obj.transform.position = position;
            obj.AddComponent<MeshFilter>().sharedMesh = BuildCrackMesh(edges, isFine);
            var renderer = obj.AddComponent<MeshRenderer>();
            Shader shader = Resources.Load<Shader>("CrackLab/CrackHistoryLine");
            if (shader == null) shader = Shader.Find("Sprites/Default");
            renderer.sharedMaterial = new Material(shader) { color = new Color(0.24f, 0.035f, 0.015f, 1f) };
            string label = "裂缝 · " + id + " · " + anchor.z.ToString("0.0") + " m";
            OperatorAnnotations.TrackMesh(obj, label, new Color(1f, 0.81f, 0.30f));
            detailObjects[id] = obj;
            detailCounts[id] = meshKey;
        }
        var stale = new List<string>();
        foreach (string id in detailObjects.Keys) if (!live.Contains(id)) stale.Add(id);
        foreach (string id in stale) DestroyDetail(id);
    }

    private static Mesh BuildCrackMesh(Endpoint[] edges, bool isFine)
    {
        const float fineScale = 2.0f / 250f, half = 0.014f;
        Vector2 WallOffset(float[] p) => isFine
            ? new Vector2((p[0] - 125f) * fineScale, (125f - p[1]) * fineScale)
            : new Vector2(p[0], p[1]);
        var vertices = new List<Vector3>();
        var triangles = new List<int>();
        foreach (Endpoint e in edges)
        {
            Vector2 a = WallOffset(e.from), b = WallOffset(e.to);
            Vector2 d = (b - a).normalized, n = new Vector2(-d.y, d.x) * half;
            int k = vertices.Count;
            float ay0 = a.y - n.y, ay1 = a.y + n.y, by0 = b.y - n.y, by1 = b.y + n.y;
            vertices.Add(new Vector3(0f, ay0, a.x - n.x));
            vertices.Add(new Vector3(0f, ay1, a.x + n.x));
            vertices.Add(new Vector3(0f, by1, b.x + n.x));
            vertices.Add(new Vector3(0f, by0, b.x - n.x));
            triangles.AddRange(new[] { k, k + 1, k + 2, k, k + 2, k + 3 });
        }
        Mesh mesh = new Mesh { name = "Preferred-core evolving crack geometry" };
        mesh.SetVertices(vertices); mesh.SetTriangles(triangles, 0); mesh.RecalculateBounds();
        return mesh;
    }

    private void DestroyDetail(string id)
    {
        if (!detailObjects.TryGetValue(id, out GameObject obj)) return;
        if (obj != null)
        {
            OperatorAnnotations.UntrackMesh(obj);
            Destroy(obj.GetComponent<MeshFilter>().sharedMesh);
            Destroy(obj.GetComponent<MeshRenderer>().sharedMaterial);
            Destroy(obj);
        }
        detailObjects.Remove(id); detailCounts.Remove(id);
    }

    private void DestroyAllDetails()
    {
        foreach (string id in new List<string>(detailObjects.Keys)) DestroyDetail(id);
    }



    private void Update()
    {
        if (!annotationsOn)
        {
            OperatorAnnotations annotation = FindObjectOfType<OperatorAnnotations>();
            if (annotation != null) { annotation.SetVisible(true); annotationsOn = true; }
        }
        if (!playing) return;
        if (pending != null)
        {
            if (!pending.IsCompleted) return;
            Task<string> completed = pending;
            pending = null;
            try { ApplyReply(JsonUtility.FromJson<Reply>(completed.GetAwaiter().GetResult())); }
            catch (Exception ex)
            {
                playing = false;
                status = "计算错误: " + ex.Message;
                UnityEngine.Debug.LogError("[FullTunnelLod] " + ex);
                return;
            }
        }
        if (TunnelLength() != requestedLength)
        {
            InitializeTunnel();
            return;
        }
        if (!paused && current != null && !current.finished && Time.unscaledTime >= nextTickAt)
            Request("{\"cmd\":\"tick\"}");
    }

    public bool DockRight { get; set; }
    public bool Ready => current != null && current.ok;

    private void OnGUI()
    {
        float width = Mathf.Min(430, Screen.width - 16);
        float panelWidth = expanded ? width : 205;
        float left = DockRight ? Screen.width - panelWidth - 8 : 8;
        GUILayout.BeginArea(new Rect(left, 44, panelWidth, expanded ? 215 : 27), GUI.skin.box);
        bool showControls = expanded;
        string time = current == null ? "" : " · " + (current.time / 3600f).ToString("0.00") + " h";
        if (GUILayout.Button((showControls ? "▾" : "▸") + " 全隧道时间" + time)) expanded = !expanded;
        if (!showControls) { GUILayout.EndArea(); return; }
        if (current != null && current.ok)
        {
            GUILayout.BeginHorizontal();
            if (probabilityTexture != null) GUILayout.Label(probabilityTexture, GUILayout.Width(82), GUILayout.Height(98));
            GUILayout.BeginVertical();
            GUILayout.Label(status, GUILayout.Width(250));
            GUILayout.Label("求解范围 0–" + current.grid.length.ToString("0.#") + " m · " + current.coarseCells + " 格", GUILayout.Width(250));
            Candidate c = usable.Count > 0 ? usable[chosen % usable.Count] : null;
            if (c != null)
            {
                GUILayout.Label(c.crackId + " · " + c.z.ToString("0.0") + " m" +
                    " (" + ((chosen % usable.Count) + 1) + "/" + usable.Count + ")", GUILayout.Width(250));
            }
            GUILayout.Label(visibleStatus + (current.finished ? " | 已完成" : paused ? (pending == null ? " | 已暂停" : " | 本步后暂停") : ""), GUILayout.Width(250));
            GUILayout.BeginHorizontal();
            if (GUILayout.Button("对准")) LookAtChosen();
            if (GUILayout.Button("下一个") && usable.Count > 0)
            {
                chosen = (chosen + 1) % usable.Count;
                LookAtChosen();
            }
            if (GUILayout.Button("最远处") && usable.Count > 0)
            {
                chosen = 0;
                for (int i = 1; i < usable.Count; i++) if (usable[i].z > usable[chosen].z) chosen = i;
                LookAtChosen();
            }
            if (playing && !current.finished && GUILayout.Button(paused ? "继续" : "暂停")) paused = !paused;
            GUILayout.EndHorizontal();
            GUILayout.EndVertical();
            GUILayout.EndHorizontal();
        }
        else GUILayout.Label(status);
        GUILayout.EndArea();
    }

    private void OnDestroy()
    {
        Process node = process;
        process = null;
        try { if (node != null && !node.HasExited) node.Kill(); } catch (InvalidOperationException) { }
        catch (System.ComponentModel.Win32Exception) { }
        if (pending == null) node?.Dispose();
        else _ = pending.ContinueWith(t => { _ = t.Exception; node?.Dispose(); }, TaskScheduler.Default);
        if (probabilityTexture != null) Destroy(probabilityTexture);
        DestroyAllDetails();
    }
}
