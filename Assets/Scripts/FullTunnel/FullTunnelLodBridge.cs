using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Text;
using UnityEngine;
using UnityEngine.SceneManagement;

// Unity front-end for the full-tunnel experiment. The fracture core stays in the exact
// preferred v4-core.js and is invoked by a local Node process; this script only shows its
// committed results on a tunnel wall and handles camera-window cache release.
public sealed class FullTunnelLodBridge : MonoBehaviour
{
    [Serializable] public class GridInfo { public float length; public int spans, sectors; public float outerRadius; }
    [Serializable] public class Candidate { public int cell; public float z, theta, probability; public string crackId; }
    [Serializable] public class Coarse { public int cells, cracks, potentialCells; public float meanModelProbability, maxModelProbability; }
    [Serializable] public class Endpoint { public float[] from, to; }
    [Serializable] public class Refined { public string id, localStatus; public int localSeed, edgeCount; public float lengthMm, centerDistMm; public Endpoint[] edges; }
    [Serializable] public class Reply
    {
        public bool ok; public string error; public int time, cacheSize, released, coarseCells, coarseCracks, potentialCells; public float meanModelProbability;
        public GridInfo grid; public Candidate[] candidates; public float[] probability;
        public Refined[] refined; public string[] visibleIds;
    }

    private Process process;
    private Reply current;
    private Reply lastFine;
    private Texture2D probabilityTexture;
    private GameObject detailObject;
    private readonly List<Candidate> usable = new List<Candidate>();
    private int chosen;
    private string status = "正在启动原版裂缝核心...";
    private bool expectedExit;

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
            process.ErrorDataReceived += (s, e) => { };
            process.Start();
            process.BeginErrorReadLine();
            current = Send("{\"cmd\":\"init\"}");
            if (current == null || !current.ok) throw new Exception(current != null ? current.error : "no response from Node bridge");
            foreach (Candidate c in current.candidates ?? new Candidate[0])
                if (!string.IsNullOrEmpty(c.crackId) && c.crackId != "demo-anchor") usable.Add(c);
            if (usable.Count > 0) chosen = 0;
            BuildProbabilityTexture(current);
            status = usable.Count > 0 ? "粗场已算完，选择高风险点查看精细裂缝" : "未发现可用局部高风险点";
        }
        catch (Exception ex)
        {
            status = "启动失败: " + ex.Message;
            UnityEngine.Debug.LogError("[FullTunnelLod] " + ex);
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

    private void ViewChosen()
    {
        if (current == null || usable.Count == 0) { status = "没有可查看的高风险点"; return; }
        Candidate c = usable[chosen % usable.Count];
        try
        {
            CameraSwitch cameras = FindObjectOfType<CameraSwitch>();
            if (cameras == null) throw new Exception("场景缺少 CameraSwitch");
            cameras.SelectCamera(3);
            Camera cam = cameras.ActiveCamera;
            if (cam == null) throw new Exception("缺少 Camera3");
            cameras.transform.position += Vector3.forward * (c.z - cam.transform.position.z);
            string msg = "{\"cmd\":\"observe\",\"camera\":{\"z\":" + c.z.ToString("R", System.Globalization.CultureInfo.InvariantCulture) +
                ",\"theta\":" + c.theta.ToString("R", System.Globalization.CultureInfo.InvariantCulture) +
                ",\"rangeM\":0.35,\"halfAngleRad\":0.13,\"lookaheadM\":0}}";
            lastFine = Send(msg);
            if (lastFine == null || !lastFine.ok) throw new Exception(lastFine != null ? lastFine.error : "observe failed");
            ShowFine(lastFine, c);
        }
        catch (Exception ex) { status = "观察失败: " + ex.Message; UnityEngine.Debug.LogError(ex); }
    }

    private void ShowFine(Reply reply, Candidate c)
    {
        if (detailObject != null) Destroy(detailObject);
        if (reply.refined == null || reply.refined.Length == 0 || reply.refined[0].edges == null) { status = c.crackId + " 原版核心未生成局部裂段"; return; }
        Refined fine = reply.refined[0];
        if (fine.edgeCount == 0 || fine.edges.Length == 0) { status = fine.id + " 原版核心未生成局部裂段"; return; }
        detailObject = new GameObject("Fine crack " + fine.id);
        detailObject.transform.position = new Vector3(6.68f, 4.0f, c.z);
        Mesh mesh = BuildCrackMesh(fine.edges, 2.0f);
        detailObject.AddComponent<MeshFilter>().sharedMesh = mesh;
        MeshRenderer mr = detailObject.AddComponent<MeshRenderer>();
        Shader shader = Shader.Find("Sprites/Default");
        if (shader == null) shader = Shader.Find("Unlit/Color");
        Material mat = new Material(shader);
        mat.color = new Color(0.12f, 0.06f, 0.04f, 1f);
        mr.sharedMaterial = mat;
        status = fine.id + " | " + fine.edgeCount + " 段 / " + fine.lengthMm.ToString("0.0") + " mm | cache=" + reply.cacheSize;
    }

    private static Mesh BuildCrackMesh(Endpoint[] edges, float patchSizeMeters)
    {
        float s = patchSizeMeters / 250f, half = 0.008f;
        var vertices = new List<Vector3>();
        var triangles = new List<int>();
        foreach (Endpoint e in edges)
        {
            Vector2 a = new Vector2((e.from[0] - 125f) * s, (125f - e.from[1]) * s);
            Vector2 b = new Vector2((e.to[0] - 125f) * s, (125f - e.to[1]) * s);
            Vector2 d = (b - a).normalized, n = new Vector2(-d.y, d.x) * half;
            int k = vertices.Count;
            vertices.Add(new Vector3(0, a.y - n.y, a.x - n.x));
            vertices.Add(new Vector3(0, a.y + n.y, a.x + n.x));
            vertices.Add(new Vector3(0, b.y + n.y, b.x + n.x));
            vertices.Add(new Vector3(0, b.y - n.y, b.x - n.x));
            triangles.AddRange(new[] { k, k + 1, k + 2, k, k + 2, k + 3 });
        }
        Mesh mesh = new Mesh { name = "Preferred-core crack geometry" };
        mesh.SetVertices(vertices);
        mesh.SetTriangles(triangles, 0);
        mesh.RecalculateBounds();
        return mesh;
    }

    private void ReleaseFine()
    {
        if (detailObject != null) { Destroy(detailObject); detailObject = null; }
        Reply r = Send("{\"cmd\":\"observe\",\"camera\":null}");
        status = r != null && r.ok ? "已离开观察窗口，局部网格释放；cache=" + r.cacheSize : "释放请求失败";
    }

    private void OnGUI()
    {
        GUILayout.BeginArea(new Rect(8, 44, 345, 176), GUI.skin.box);
        GUILayout.Label("Full Tunnel LOD · preferred v4-core.js (unchanged)");
        if (current != null && current.ok)
        {
            GUILayout.BeginHorizontal();
            if (probabilityTexture != null) GUILayout.Label(probabilityTexture, GUILayout.Width(86), GUILayout.Height(100));
            GUILayout.BeginVertical();
            GUILayout.Label("20 m / " + current.coarseCells + " cells / coarse cracks: " + current.coarseCracks);
            GUILayout.Label(status, GUILayout.Width(238));
            if (usable.Count > 0)
            {
                Candidate c = usable[chosen % usable.Count];
                GUILayout.Label(c.crackId + "  z=" + c.z.ToString("0.0") + "m  p=" + c.probability.ToString("0.00") + "  (" + ((chosen % usable.Count) + 1) + "/" + usable.Count + ")");
                GUILayout.BeginHorizontal();
                if (GUILayout.Button("查看精细裂缝")) ViewChosen();
                if (GUILayout.Button("下一个")) chosen++;
                if (GUILayout.Button("释放")) ReleaseFine();
                GUILayout.EndHorizontal();
            }
            GUILayout.EndVertical();
            GUILayout.EndHorizontal();
        }
        else GUILayout.Label(status);
        GUILayout.EndArea();
    }

    private void OnDestroy()
    {
        expectedExit = true;
        try { if (process != null && !process.HasExited) { process.StandardInput.Close(); process.Kill(); } }
        catch { }
        process = null;
        if (probabilityTexture != null) Destroy(probabilityTexture);
        if (detailObject != null) Destroy(detailObject);
    }
}
