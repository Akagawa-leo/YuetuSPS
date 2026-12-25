using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Text;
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
        public bool ok; public string error; public int time, cacheSize, released, coarseCells, coarseCracks, potentialCells, visibleCount;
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
    private float tickAccumulator;
    private float simulationRate = 1800f; // accelerated demo clock; coarse and fine share this dt
    private float tickInterval = 0.35f;
    private bool paused, playing;
    private string status = "正在启动原版裂缝核心...";
    private string visibleStatus = "视野内精细裂缝：0";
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
            current = Send("{\"cmd\":\"init\",\"startSeconds\":0}");
            if (current == null || !current.ok) throw new Exception(current != null ? current.error : "no response from Node bridge");
            UpdateUsable();
            ShowCracks(null);
            BuildProbabilityTexture(current);
            playing = true;
            if (usable.Count > 0) SendTick(0f);
            status = "同步仿真运行中 · 原版 v4-core.js 未修改";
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

    private Reply Send(string line)
    {
        if (process == null || process.HasExited) return null;
        process.StandardInput.WriteLine(line);
        process.StandardInput.Flush();
        string response = process.StandardOutput.ReadLine();
        if (string.IsNullOrEmpty(response)) return null;
        return JsonUtility.FromJson<Reply>(response);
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
        if (cameras == null) return;
        cameras.SelectCamera(3);
        Camera cam = cameras.ActiveCamera;
        if (cam == null) return;
        foreach (ChangeView view in FindObjectsOfType<ChangeView>(true))
        {
            if (view.objectA == null || view.objectA.name != "CarView" || view.objectB == null) continue;
            if (!view.objectA.activeSelf) view.Toggle();
            break;
        }
        Vector3 wall = WallPosition(c);
        cam.transform.position = wall - Vector3.right * 3f;
        cam.transform.rotation = Quaternion.LookRotation(Vector3.right, Vector3.up);
    }

    private static Vector3 WallPosition(Candidate c) =>
        SimulationRuntime.ComputeDecalWorldPosition(c.z, c.y) - Vector3.right * 0.015f;

    private string CameraJson()
    {
        if (usable.Count == 0) return "null";
        Candidate c = usable[chosen % usable.Count];
        return "{\"z\":" + c.z.ToString("R", System.Globalization.CultureInfo.InvariantCulture) +
            ",\"theta\":" + c.theta.ToString("R", System.Globalization.CultureInfo.InvariantCulture) +
            ",\"focusId\":\"" + c.crackId + "\",\"rangeM\":0.7,\"halfAngleRad\":0.20,\"lookaheadM\":0.15}";
    }

    private void SendTick(float dtSim)
    {
        if (process == null || process.HasExited) { status = "Node 计算进程已退出"; return; }
        string msg = "{\"cmd\":\"tick\",\"seconds\":" + dtSim.ToString("R", System.Globalization.CultureInfo.InvariantCulture) +
            ",\"camera\":" + CameraJson() + "}";
        Reply r = Send(msg);
        if (r == null || !r.ok) { if (r != null) status = "计算错误: " + r.error; return; }
        current = r;
        UpdateUsable();
        if (current.time == 0 || Mathf.Abs(dtSim) < 1e-6f) BuildProbabilityTexture(current);
        else if (Time.frameCount % 20 == 0) BuildProbabilityTexture(current);
        ShowCracks(current.refined);
        int totalEdges = 0, crackCount = 0;
        if (current.refined != null) foreach (Refined x in current.refined) if (x.edgeCount > 0) { totalEdges += x.edgeCount; crackCount++; }
        visibleStatus = "已布置 " + usable.Count + " 处 | 窗口细算 " + crackCount + " 条 / " + totalEdges + " 段";
        status = "时间 " + (current.time / 3600f).ToString("0.00") + " h | 粗裂缝 " + current.coarseCracks +
            " | 潜在 " + current.potentialCells + " | " + (paused ? "已暂停" : "运行中");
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
            string label = (isFine ? "细算裂缝" : "粗算裂缝") + " · " + id + " · " + anchor.z.ToString("0.0") + " m";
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

    private void ReleaseFine()
    {
        paused = true;
        ShowCracks(null);
        Send("{\"cmd\":\"release\"}");
        status = "已释放精细网格，保留粗算裂缝和标注";
        visibleStatus = "窗口细算裂缝：0";
    }

    private void Update()
    {
        if (!annotationsOn)
        {
            OperatorAnnotations annotation = FindObjectOfType<OperatorAnnotations>();
            if (annotation != null) { annotation.SetVisible(true); annotationsOn = true; }
        }
        if (!playing || current == null) return;
        if (!paused)
        {
            tickAccumulator += Time.unscaledDeltaTime;
            if (tickAccumulator >= tickInterval)
            {
                float dtSim = tickAccumulator * simulationRate;
                tickAccumulator = 0f;
                SendTick(dtSim);
            }
        }
    }

    private void OnGUI()
    {
        GUILayout.BeginArea(new Rect(8, 44, 365, 190), GUI.skin.box);
        GUILayout.Label("Full Tunnel LOD · preferred v4-core.js (unchanged)");
        if (current != null && current.ok)
        {
            GUILayout.BeginHorizontal();
            if (probabilityTexture != null) GUILayout.Label(probabilityTexture, GUILayout.Width(82), GUILayout.Height(98));
            GUILayout.BeginVertical();
            GUILayout.Label(status, GUILayout.Width(250));
            GUILayout.Label("粗单元 " + current.coarseCells + " · 粗裂缝 " + current.coarseCracks + " · 均值概率 " + current.meanModelProbability.ToString("0.000"), GUILayout.Width(250));
            Candidate c = usable.Count > 0 ? usable[chosen % usable.Count] : null;
            if (c != null)
            {
                bool fine = detailCounts.TryGetValue(c.crackId, out int count) && count > 0;
                GUILayout.Label((fine ? "细算 " : "粗算 ") + c.crackId + " · " + c.z.ToString("0.0") + " m" +
                    " (" + ((chosen % usable.Count) + 1) + "/" + usable.Count + ")", GUILayout.Width(250));
            }
            GUILayout.Label(visibleStatus + " | 细状态 " + (current.fineStates == null ? 0 : current.fineStates.Length), GUILayout.Width(250));
            GUILayout.BeginHorizontal();
            if (GUILayout.Button("对准")) LookAtChosen();
            if (GUILayout.Button("下一个")) { chosen++; SendTick(0f); }
            if (GUILayout.Button(paused ? "继续" : "暂停")) { paused = !paused; tickAccumulator = 0f; if (!paused) SendTick(0f); }
            if (GUILayout.Button("释放")) ReleaseFine();
            GUILayout.EndHorizontal();
            GUILayout.EndVertical();
            GUILayout.EndHorizontal();
        }
        else GUILayout.Label(status);
        GUILayout.EndArea();
    }

    private void OnDestroy()
    {
        try { if (process != null && !process.HasExited) { process.StandardInput.Close(); process.Kill(); } } catch { }
        process = null;
        if (probabilityTexture != null) Destroy(probabilityTexture);
        DestroyAllDetails();
    }
}
