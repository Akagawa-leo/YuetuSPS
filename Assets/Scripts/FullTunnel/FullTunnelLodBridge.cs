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
    [Serializable] public class Candidate { public int cell; public float z, theta, probability; public string crackId; }
    [Serializable] public class Endpoint { public float[] from, to; public float lengthMm; }
    [Serializable] public class Refined { public string id, localStatus; public int localSeed, edgeCount; public float lengthMm, centerDistMm; public Endpoint[] edges; }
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
        usable.Clear();
        if (current == null) return;
        foreach (Candidate c in current.candidates ?? new Candidate[0])
            if (!string.IsNullOrEmpty(c.crackId)) usable.Add(c);
        if (usable.Count == 0) chosen = 0;
        else chosen = Mathf.Clamp(chosen, 0, usable.Count - 1);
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
        GameObject carView = GameObject.Find("CarView");
        GameObject controllerView = GameObject.Find("ControllerView");
        if (carView != null && controllerView != null && !carView.activeSelf && controllerView.activeSelf)
        { carView.SetActive(true); controllerView.SetActive(false); }
        Vector3 radial = new Vector3(Mathf.Sin(c.theta), Mathf.Cos(c.theta), 0f).normalized;
        Vector3 tangent = Vector3.Cross(Vector3.forward, radial);
        if (tangent.sqrMagnitude < 1e-4f) tangent = Vector3.forward;
        tangent.Normalize();
        cam.transform.position = new Vector3(0f, 4.2f, c.z) - radial * 0.15f;
        cam.transform.rotation = Quaternion.LookRotation(radial, tangent);
    }

    private string CameraJson()
    {
        Candidate c = usable[chosen % Mathf.Max(1, usable.Count)];
        return "{\"z\":" + c.z.ToString("R", System.Globalization.CultureInfo.InvariantCulture) +
            ",\"theta\":" + c.theta.ToString("R", System.Globalization.CultureInfo.InvariantCulture) +
            ",\"rangeM\":1.2,\"halfAngleRad\":0.34,\"lookaheadM\":0.45}";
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
        Candidate sel = usable.Count > 0 ? usable[chosen % usable.Count] : null;
        ShowFine(current.refined, sel);
        int totalEdges = 0, crackCount = 0;
        if (current.refined != null) foreach (Refined x in current.refined) if (x.edgeCount > 0) { totalEdges += x.edgeCount; crackCount++; }
        visibleStatus = "视野内精细裂缝：" + crackCount + " 条 / " + totalEdges + " 段 | 缓存 " + current.cacheSize;
        status = "时间 " + (current.time / 3600f).ToString("0.00") + " h | 粗裂缝 " + current.coarseCracks +
            " | 潜在 " + current.potentialCells + " | " + (paused ? "已暂停" : "运行中");
    }

    private void ShowFine(Refined[] refined, Candidate selected)
    {
        var live = new HashSet<string>();
        if (refined != null)
        {
            foreach (Refined fine in refined)
            {
                if (fine == null || string.IsNullOrEmpty(fine.id) || fine.edgeCount == 0 || fine.edges == null || fine.edges.Length == 0) continue;
                live.Add(fine.id);
                Candidate anchor = usable.Find(c => c.crackId == fine.id);
                if (anchor == null) anchor = selected;
                if (anchor == null) continue;
                if (detailObjects.TryGetValue(fine.id, out GameObject existing) && existing != null && detailCounts.TryGetValue(fine.id, out int count) && count == fine.edgeCount) continue;
                DestroyDetail(fine.id);
                float theta = anchor.theta, zPos = anchor.z;
                Vector3 radial = new Vector3(Mathf.Sin(theta), Mathf.Cos(theta), 0f).normalized;
                Vector3 tangent = Vector3.Cross(Vector3.forward, radial);
                if (tangent.sqrMagnitude < 1e-4f) tangent = Vector3.forward;
                tangent.Normalize();
                GameObject obj = new GameObject("Fine crack " + fine.id);
                OperatorAnnotations.TrackMesh(obj, "裂缝 · " + fine.id + " · " + zPos.ToString("0.0") + " m", new Color(1f, 0.81f, 0.30f));
                obj.transform.position = new Vector3(0f, 4.0f, zPos) + radial * 6.68f;
                Mesh mesh = BuildCrackMesh(fine.edges, 2.0f, tangent);
                obj.AddComponent<MeshFilter>().sharedMesh = mesh;
                MeshRenderer mr = obj.AddComponent<MeshRenderer>();
                Shader shader = Shader.Find("Unlit/Color");
                if (shader == null) shader = Shader.Find("Sprites/Default");
                Material mat = new Material(shader);
                mat.color = new Color(0.24f, 0.035f, 0.015f, 1f);
                mr.sharedMaterial = mat;
                detailObjects[fine.id] = obj;
                detailCounts[fine.id] = fine.edgeCount;
            }
        }
        var stale = new List<string>();
        foreach (string id in detailObjects.Keys) if (!live.Contains(id)) stale.Add(id);
        foreach (string id in stale) DestroyDetail(id);
    }

    private static Mesh BuildCrackMesh(Endpoint[] edges, float patchSizeMeters, Vector3 tangent)
    {
        float s = patchSizeMeters / 250f, half = 0.014f;
        var vertices = new List<Vector3>();
        var triangles = new List<int>();
        foreach (Endpoint e in edges)
        {
            Vector2 a = new Vector2((e.from[0] - 125f) * s, (125f - e.from[1]) * s);
            Vector2 b = new Vector2((e.to[0] - 125f) * s, (125f - e.to[1]) * s);
            Vector2 d = (b - a).normalized, n = new Vector2(-d.y, d.x) * half;
            int k = vertices.Count;
            float ay0 = a.y - n.y, ay1 = a.y + n.y, by0 = b.y - n.y, by1 = b.y + n.y;
            vertices.Add(new Vector3(tangent.x * ay0, tangent.y * ay0, a.x - n.x));
            vertices.Add(new Vector3(tangent.x * ay1, tangent.y * ay1, a.x + n.x));
            vertices.Add(new Vector3(tangent.x * by1, tangent.y * by1, b.x + n.x));
            vertices.Add(new Vector3(tangent.x * by0, tangent.y * by0, b.x - n.x));
            triangles.AddRange(new[] { k, k + 1, k + 2, k, k + 2, k + 3 });
        }
        Mesh mesh = new Mesh { name = "Preferred-core evolving crack geometry" };
        mesh.SetVertices(vertices); mesh.SetTriangles(triangles, 0); mesh.RecalculateBounds();
        return mesh;
    }

    private void DestroyDetail(string id)
    {
        if (!detailObjects.TryGetValue(id, out GameObject obj)) return;
        if (obj != null) { OperatorAnnotations.UntrackMesh(obj); Destroy(obj); }
        detailObjects.Remove(id); detailCounts.Remove(id);
    }

    private void DestroyAllDetails()
    {
        foreach (string id in new List<string>(detailObjects.Keys)) DestroyDetail(id);
    }

    private void ReleaseFine()
    {
        paused = true;
        DestroyAllDetails();
        detailObjects.Clear(); detailCounts.Clear();
        Reply r = Send("{\"cmd\":\"release\"}");
        status = "已释放局部网格，保留粗场与节点暂存状态；点击继续恢复同步演化。";
        visibleStatus = "视野内精细裂缝：0 | 粗概率仍持续保存";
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
                GUILayout.Label("当前窗口 " + c.crackId + " z=" + c.z.ToString("0.0") + "m p=" + c.probability.ToString("0.00") +
                    " (" + ((chosen % usable.Count) + 1) + "/" + usable.Count + ")", GUILayout.Width(250));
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
