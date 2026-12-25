using System;
using System.IO;
using System.Collections.Generic;
using System.Globalization;
using UnityEngine;

public sealed partial class WallPlacement : MonoBehaviour
{
    public enum Surface { Right, Left, Crown }
    [Serializable] public class Item
    {
        public string id, type, wall;
        public float metres, heightOrX;
        public int firstDay;
        public ReplayGrowth.Key[] growth, seepage;
        [NonSerialized] public Renderer main, damp;
        public Vector3 position, normal;
        [NonSerialized] public GameObject graphic;
    }
    [Serializable] class Config
    {
        public string experiment;
        public int nextId = 1;
        public List<Item> items = new List<Item>();
    }
    Config config = new Config();
    readonly HashSet<Collider> walls = new HashSet<Collider>();
    ThreeDayReplay replay;
    public bool Open { get; set; }
    public bool Locked => !string.IsNullOrEmpty(config.experiment);
    public int Count => config.items.Count;
    string draftKey=Guid.NewGuid().ToString("N");
    public string PatrolKey => Locked?config.experiment:draftKey;
    public void Select(bool water, int day)
    {
        if (Locked || day < 1 || day > 3) return;
        kind = water ? 1 : 0;
        first = day;
        PreviewDay(day);
    }
    public string DirectoryPath => Path.GetFullPath(Path.Combine(Application.dataPath, "../LocalData/病害配置"));
    static readonly string[] sides = {"右墙", "左墙", "顶部"};
    static readonly string[] types = {"裂缝", "渗水"};
    static readonly string[] days = {"第 1 天", "第 2 天", "第 3 天"};
    static readonly CultureInfo Inv = CultureInfo.InvariantCulture;
    int side, kind, first = 1;
    bool picking, confirming;
    string z = "18", offset = "3.2", message = "选择点选模式，或输入坐标后添加";
    Vector2 scroll;
    float end;

    void Awake()
    {
        replay = GetComponent<ThreeDayReplay>();
        foreach (var mesh in FindObjectsByType<MeshFilter>(FindObjectsSortMode.None))
        {
            bool wall = mesh.name.StartsWith("suizaobi_", StringComparison.Ordinal);
            if (!wall && mesh.name != "sanjian" && mesh.name != "Mhq" &&
                !mesh.name.StartsWith("dimian_", StringComparison.Ordinal)) continue;
            var shape = mesh.GetComponent<MeshCollider>();
            if (!shape) shape = mesh.gameObject.AddComponent<MeshCollider>();
            if (!wall) continue;
            walls.Add(shape);
            end = Mathf.Max(end, mesh.GetComponent<Renderer>().bounds.max.z);
        }
        end = Mathf.Round(end);
        Physics.SyncTransforms();
    }

    static float Round(float n) => Mathf.Round(n * 1000) / 1000;
    static string F(float n) => n.ToString("0.###", Inv);
    static bool Parse(string s, out float f) =>
        float.TryParse(s, NumberStyles.Float, Inv, out f) && float.IsFinite(f);

    // Side walls use world Y. At the crown use signed world X, measured from the centre.
    public bool Resolve(Surface s, float m, float h, out RaycastHit hit)
    {
        hit = default;
        if (!float.IsFinite(m) || !float.IsFinite(h) || m < 0 || m > end) return false;
        bool top = s == Surface.Crown;
        if (top ? Mathf.Abs(h) > 6 : h < 0 || h > 10) return false;
        var origin = top ? new Vector3(h, 6, m) : new Vector3(0, h, m);
        var direction = top ? Vector3.up : s == Surface.Left ? Vector3.left : Vector3.right;
        return Physics.Raycast(origin, direction, out hit, 14, Physics.DefaultRaycastLayers, QueryTriggerInteraction.Ignore)
            && walls.Contains(hit.collider) && Vector3.Dot(hit.normal, direction) < -.45f;
    }

    public bool Click(Ray ray)
    {
        if (Locked) return false;
        if (!Physics.Raycast(ray, out var raw, 90) || !walls.Contains(raw.collider))
            return Fail("请点击隧道内壁，避开地面和设备");
        var p = raw.point;
        var s = p.y > 9 ? Surface.Crown : p.x < 0 ? Surface.Left : Surface.Right;
        float m = Round(p.z), h = Round(s == Surface.Crown ? p.x : p.y);
        if (!Resolve(s, m, h, out var hit) || Vector3.Distance(hit.point, p) > .02f)
            return Fail("该处被遮挡或靠近接缝，请换一点");
        side = (int)s;
        z = F(m);
        offset = F(h);
        return Add(s, m, h, hit);
    }

    public bool Coordinates(Surface s, string metres, string value, bool preview = false)
    {
        if (Locked) return false;
        if (!Parse(metres, out var m) || !Parse(value, out var h))
            return Fail("请输入有效数字，小数点用 .");
        if (!Resolve(s, Round(m), Round(h), out var hit))
            return Fail("坐标超界或被设备遮挡，请调整位置");
        if (!preview) return Add(s, Round(m), Round(h), hit);
        Focus(hit.point, s);
        message = "镜头已对准该点，尚未添加";
        return true;
    }

    bool Fail(string why) { message = why; if (Application.isBatchMode) Debug.Log("C01 rejected " + why); return false; }
    bool Add(Surface s, float m, float h, RaycastHit hit)
    {
        if (Locked) return false;
        foreach (var existing in config.items)
            if (existing.type == types[kind] && Vector3.Distance(existing.position, hit.point) < .005f)
                return Fail("同一位置已有此类病害");
        var item = new Item { id = "M" + config.nextId++.ToString("000"), type = types[kind],
            wall = sides[(int)s], firstDay = first, metres = m, heightOrX = h,
            position = hit.point, normal = hit.normal };
        SetTracks(item, kind == 0 && delayed);
        PreviewDay(first);
        config.items.Add(item);
        draftKey=Guid.NewGuid().ToString("N");
        Draw(item);
        message = item.id + " 已添加 · " + item.wall + " " + F(m) + " m";
        return true;
    }

    void Draw(Item item)
    {
        bool wet = item.type == types[1];
        var source = wet ? replay.water : replay.crack;
        var go = new GameObject(item.id);
        go.transform.SetParent(transform, false);
        go.AddComponent<MeshFilter>().sharedMesh = source.GetComponent<MeshFilter>().sharedMesh;
        item.main = go.AddComponent<MeshRenderer>();
        item.main.sharedMaterial = source.sharedMaterial;
        go.transform.SetPositionAndRotation(item.position + item.normal * .035f,
            Quaternion.LookRotation(-item.normal, Mathf.Abs(item.normal.y) > .8f ? Vector3.forward : Vector3.up));
        go.transform.localScale = wet ? new Vector3(.88f,.75f,1) : new Vector3(.33f,1,1);
        item.graphic = go;
        if (item.seepage != null && item.seepage.Length > 0)
        {
            var patch = new GameObject(item.id + "-wet");
            patch.transform.SetParent(transform,false);
            patch.transform.SetPositionAndRotation(item.position + item.normal * .029f,go.transform.rotation);
            patch.AddComponent<MeshFilter>().sharedMesh = source.GetComponent<MeshFilter>().sharedMesh;
            item.damp = patch.AddComponent<MeshRenderer>();
            item.damp.sharedMaterial = replay.water.sharedMaterial;
        }
        Apply(item,replay.Seconds);
    }
    void PreviewDay(int day)
    {
        replay.Seek((day-1)*ReplayGrowth.Day);
    }
    void Focus(Vector3 point, Surface s)
    {
        // Use the same line of sight as Resolve, including around pipes.
        var axis = s == Surface.Crown ? Vector3.up : s == Surface.Left ? Vector3.left : Vector3.right;
        var up = s == Surface.Crown ? Vector3.forward : Vector3.up;
        replay.lens.transform.SetPositionAndRotation(point - axis * 4, Quaternion.LookRotation(axis, up));
    }
    public bool Remove(int i)
    {
        if (Locked || i < 0 || i >= Count) return false;
        var item = config.items[i];
        item.graphic.SetActive(false);
        Destroy(item.graphic);
        if (item.damp) { item.damp.gameObject.SetActive(false); Destroy(item.damp.gameObject); }
        config.items.RemoveAt(i);
        draftKey=Guid.NewGuid().ToString("N");
        message = item.id + " 已移除";
        return true;
    }
    public bool Confirm(string folder)
    {
        if (Locked) return false;
        try
        {
            Directory.CreateDirectory(folder);
            config.experiment = "C01-" + DateTime.Now.ToString("yyyyMMdd-HHmmss-fff") + "-" + Guid.NewGuid().ToString("N").Substring(0,6);
            string path = Path.Combine(folder, config.experiment + ".json");
            using (var writer = new StreamWriter(new FileStream(path, FileMode.CreateNew, FileAccess.Write)))
                writer.Write(JsonUtility.ToJson(config,true));
            picking = confirming = false;
            message = "已保存到 LocalData / 病害配置";
            return true;
        }
        catch (Exception ex)
        {
            config.experiment = null;
            return Fail("保存失败，仍可编辑 · " + ex.Message);
        }
    }

    public bool LoadLatest(string folder)
    {
        if (Locked || Count != 0) return false;
        try
        {
            var paths = Directory.Exists(folder) ? Directory.GetFiles(folder,"C01-*.json") : Array.Empty<string>();
            if (paths.Length == 0) return Fail("还没有已确认的配置");
            Array.Sort(paths, StringComparer.Ordinal);
            var loaded = JsonUtility.FromJson<Config>(File.ReadAllText(paths[paths.Length-1]));
            if (loaded == null || string.IsNullOrEmpty(loaded.experiment) || loaded.items == null)
                return Fail("配置格式无效");
            foreach (var item in loaded.items)
            {
                int index = Array.IndexOf(sides,item.wall);
                if (index < 0 || Array.IndexOf(types,item.type) < 0 || item.firstDay < 1 || item.firstDay > 3 ||
                    !Resolve((Surface)index,item.metres,item.heightOrX,out var hit) ||
                    Vector3.Distance(hit.point,item.position) > .02f)
                    return Fail("配置与当前隧道不匹配");
                item.position = hit.point;
                item.normal = hit.normal;
                if (item.growth == null || item.growth.Length == 0) SetTracks(item,false);
                int start = (item.firstDay-1)*ReplayGrowth.Day;
                if (!ReplayGrowth.Valid(item.growth,start) || item.growth[0].second != start ||
                    (item.seepage != null && item.seepage.Length > 0 &&
                    (item.type != types[0] || !ReplayGrowth.Valid(item.seepage,start))))
                    return Fail("演化时间或比例无效");
            }
            config = loaded;
            foreach (var item in config.items) Draw(item);
            picking = confirming = false;
            message = "已读入最近一次锁定的配置";
            return true;
        }
        catch (Exception ex) { return Fail("读取失败 · " + ex.Message); }
    }

    void OnGUI()
    {
        if (!Open) return;
        var panel = new Rect(10, 10, Mathf.Min(324, Screen.width - 20), Mathf.Min(545, Screen.height - 20));
        replay.ActivePanelRect = panel;
        var e = Event.current;
        if (e.type == EventType.KeyDown && e.keyCode == KeyCode.Escape)
        { picking = confirming = false; e.Use(); }
        if (picking && !Locked && e.type == EventType.MouseDown && e.button == 0 && !panel.Contains(e.mousePosition))
        {
            var p = e.mousePosition;
            Click(replay.lens.ScreenPointToRay(new Vector3(p.x, Screen.height - p.y, 0)));
            e.Use();
        }
        var old = GUI.skin.font;
        GUI.skin.font = replay.labelFont;
        GUILayout.BeginArea(panel, GUI.skin.box);
        GUILayout.BeginHorizontal();
        GUILayout.Label(Locked ? "病害配置 · 已锁定" : "病害配置 · 草稿");
        if (GUILayout.Button("隧道概览", GUILayout.Width(72))) replay.ShowOverview();
        if (GUILayout.Button("返回回放", GUILayout.Width(76))) { Open = picking = confirming = false; }
        GUILayout.EndHorizontal();
        GUILayout.Label("右键拖拽转视角 · WASD/QE 移动 · 滚轮前后");
        scroll = GUILayout.BeginScrollView(scroll);
        if (!Locked && !confirming)
        {
            kind = GUILayout.Toolbar(kind, types);
            if (kind == 0) delayed = GUILayout.Toggle(delayed,"示意演化 · 起裂 12 小时后出现渗水");
            GUILayout.Label("首次出现日期");
            int d = GUILayout.Toolbar(first-1, days)+1;
            if (d != first) Select(kind==1,d);
            if (GUILayout.Button(picking ? "正在点选 · 点此结束或按 Esc" : "开启鼠标点选 · 点击墙面直接添加"))
            {
                picking = !picking;
                message = picking ? "点击面板外的墙面，可连续添加" : "已结束点选";
            }
            GUILayout.Space(5);
            int next = GUILayout.Toolbar(side, sides);
            if (next != side) { side = next; offset = side == 2 ? "0" : "3.2"; }
            z = Field("里程 Z (m)", z);
            offset = Field(side == 2 ? "横向 X (m)" : "高度 Y (m)", offset);
            GUILayout.Label("里程 0–" + F(end) + " m　" + (side == 2 ? "横向 −6 至 6 m" : "高度 0–10 m"));
            GUILayout.BeginHorizontal();
            if (GUILayout.Button("定位预览")) Coordinates((Surface)side,z,offset,true);
            if (GUILayout.Button("按坐标添加") && Coordinates((Surface)side,z,offset))
            {
                var last = config.items[Count-1];
                Focus(last.position,(Surface)side);
            }
            GUILayout.EndHorizontal();
            if (GUILayout.Button("确认实验并锁定")) { confirming = true; picking = false; }
            if (Count == 0 && GUILayout.Button("读取最近一次已确认的配置")) LoadLatest(DirectoryPath);
        }
        else if (confirming)
        {
            GUILayout.Label("确认后本次实验不可增删病害，配置会另存为 JSON。");
            if (GUILayout.Button("确认保存并锁定")) Confirm(DirectoryPath);
            if (GUILayout.Button("继续编辑")) confirming = false;
        }
        else
        {
            GUILayout.Label(config.experiment);
            if (GUILayout.Button("复制为新实验草稿"))
            {
                config.experiment = null;
                draftKey=Guid.NewGuid().ToString("N");
                message = "已复制，原配置保留";
            }
        }
        GUILayout.Label(message);
        GUILayout.Label("手动病害  /  " + Count + " 处");
        for (int i = Count-1; i >= 0; i--)
        {
            var r = config.items[i];
            GUILayout.BeginHorizontal();
            if (GUILayout.Button(r.id+" "+r.type+" "+r.wall+" · 第"+r.firstDay+"天"))
            {
                replay.Show(r.firstDay, 2);
                side = Array.IndexOf(sides,r.wall);
                Focus(r.position,(Surface)side);
                z = F(r.metres); offset = F(r.heightOrX);
            }
            if (!Locked && !confirming && GUILayout.Button("移除",GUILayout.Width(54))) Remove(i);
            GUILayout.EndHorizontal();
            GUILayout.Label("Z "+F(r.metres)+" m    "+(r.wall==sides[2]?"X ":"Y ")+F(r.heightOrX)+" m");
            GUILayout.Label(Describe(r,replay.Seconds));
        }
        GUILayout.EndScrollView();
        GUILayout.EndArea();
        GUI.skin.font = old;
    }
    static string Field(string title,string value)
    {
        GUILayout.BeginHorizontal();
        GUILayout.Label(title,GUILayout.Width(94));
        string result = GUILayout.TextField(value,14);
        GUILayout.EndHorizontal();
        return result;
    }
}
