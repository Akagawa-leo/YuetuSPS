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
        public SiteEvolution.Morphology morphology;
        public SiteEvolution.CouplingInfo coupling;
        [NonSerialized] public Renderer main, damp;
        [NonSerialized] public SiteCrackMesh crackMesh;
        [NonSerialized] public SiteSeepageMesh seepageMesh;
        public Vector3 position, normal;
        [NonSerialized] public GameObject graphic;
    }
    [Serializable] class Config
    {
        public string experiment, evolution;
        public int nextId = 1;
        public List<Item> items = new List<Item>();
    }
    public IReadOnlyList<Item> Items => config.items;
    Config config = new Config();
    readonly HashSet<Collider> walls = new HashSet<Collider>();
    ThreeDayReplay replay;
    public bool Open { get; set; }
    public bool Locked => !string.IsNullOrEmpty(config.experiment);
    public int Count => config.items.Count;
    public string SavedConfigPath { get; private set; }
    string draftKey=Guid.NewGuid().ToString("N");
    public string PatrolKey => Locked ? config.experiment : (!string.IsNullOrEmpty(replay?.ExperimentId) ? replay.ExperimentId : draftKey);
    public void Select(bool water, int day)
    {
        if (Locked || day < 1 || day > PlanDays) return;
        kind = water ? 1 : 0;
        first = day;
        PreviewDay(day);
    }
    public string DirectoryPath => Path.GetFullPath(Path.Combine(Application.dataPath, "../LocalData/病害配置"));
    static readonly string[] sides = {"右墙", "左墙", "顶部"};
    static readonly string[] types = {"裂缝", "渗水"};
    static readonly CultureInfo Inv = CultureInfo.InvariantCulture;
    int side, kind, first = 1;
    bool picking, confirming;
    string z = "18", offset = "3.2", message = InitialHint;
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
            wall = sides[(int)s], firstDay = Mathf.Clamp(first, 1, PlanDays), metres = m, heightOrX = h,
            position = hit.point, normal = hit.normal };
        try { SetTracks(item, kind == 0 && delayed, PlanDays); }
        catch (Exception ex) { Debug.LogException(ex); return Fail("求解失败，请检查 Node 与算法文件"); }
        PreviewDay(item.firstDay);
        config.items.Add(item);
        draftKey=Guid.NewGuid().ToString("N");
        Draw(item);
        message = item.id + " 已添加 · " + item.wall + " " + F(m) + " m";
        return true;
    }

    void Draw(Item item)
    {
        bool wet = item.type == types[1];
        var go = new GameObject(item.id);
        go.transform.SetParent(transform, false);
        go.transform.SetPositionAndRotation(item.position + item.normal * .035f,
            Quaternion.LookRotation(-item.normal, Mathf.Abs(item.normal.y) > .8f ? Vector3.forward : Vector3.up));
        if (wet)
        {
            go.AddComponent<MeshFilter>().sharedMesh = replay.water.GetComponent<MeshFilter>().sharedMesh;
            item.main = go.AddComponent<MeshRenderer>();
            item.main.sharedMaterial = replay.water.sharedMaterial;
            go.transform.localScale = new Vector3(.88f,.75f,1);
        }
        else
        {
            go.AddComponent<MeshFilter>();
            item.main = go.AddComponent<MeshRenderer>();
            item.crackMesh = SiteCrackMesh.Attach(item.main, item.morphology);
            go.transform.localScale = new Vector3(.33f,1,1);
        }
        item.graphic = go;
        if (item.seepage != null && item.seepage.Length > 0)
        {
            var patch = new GameObject(item.id + "-wet");
            patch.transform.SetParent(transform,false);
            patch.transform.SetPositionAndRotation(item.position + item.normal * .029f,go.transform.rotation);
            var mf = patch.AddComponent<MeshFilter>();
            item.damp = patch.AddComponent<MeshRenderer>();
            if (item.coupling != null && item.coupling.enabled && item.morphology != null)
            {
                item.seepageMesh = SiteSeepageMesh.Attach(item.damp, item.morphology, item.coupling, (uint)Math.Abs(item.id.GetHashCode()));
            }
            else
            {
                mf.sharedMesh = replay.water.GetComponent<MeshFilter>().sharedMesh;
                item.damp.sharedMaterial = replay.water.sharedMaterial;
            }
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
            config.evolution = "site-v1";
            config.experiment = "C01-" + DateTime.Now.ToString("yyyyMMdd-HHmmss-fff") + "-" + Guid.NewGuid().ToString("N").Substring(0,6);
            string path = Path.Combine(folder, config.experiment + ".json");
            using (var writer = new StreamWriter(new FileStream(path, FileMode.CreateNew, FileAccess.Write)))
                writer.Write(JsonUtility.ToJson(config,true));
            SavedConfigPath = path;
            picking = confirming = false;
            message = "手动方案已保存";
            if (replay) replay.OnManualConfigConfirmed(config.experiment, path);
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
        var paths = Directory.Exists(folder) ? Directory.GetFiles(folder, "C01-*.json") : Array.Empty<string>();
        if (paths.Length == 0) return Fail("还没有已确认的配置");
        Array.Sort(paths, StringComparer.Ordinal);
        return LoadFromFile(paths[paths.Length - 1]);
    }

    public bool LoadFromFile(string path)
    {
        if (Locked || Count != 0) return false;
        try
        {
            if (string.IsNullOrEmpty(path) || !File.Exists(path)) return Fail("找不到对应的配置文件");
            var loaded = JsonUtility.FromJson<Config>(File.ReadAllText(path));
            if (loaded == null || string.IsNullOrEmpty(loaded.experiment) || loaded.items == null)
                return Fail("配置格式无效");
            bool migrate=false;
            int requiredEnd = replay ? replay.PlanEndTime : ThreeDayReplay.EndTime;
            bool Same(ReplayGrowth.Key[] a,ReplayGrowth.Key[] b)
            {
                if((a?.Length??0)!=(b?.Length??0)) return false;
                for(int i=0;i<(a?.Length??0);i++)
                    if(a[i].second!=b[i].second || a[i].fraction!=b[i].fraction) return false;
                return true;
            }
            foreach (var item in loaded.items)
            {
                int index = Array.IndexOf(sides,item.wall);
                if (index < 0 || Array.IndexOf(types,item.type) < 0 || item.firstDay < 1 || item.firstDay > PlanDays ||
                    !Resolve((Surface)index,item.metres,item.heightOrX,out var hit) ||
                    Vector3.Distance(hit.point,item.position) > .02f)
                    return Fail("配置与当前隧道或周期不匹配");
                item.position = hit.point;
                item.normal = hit.normal;
                if (loaded.evolution!="site-v1" || item.growth == null || item.growth.Length == 0 ||
                    item.growth[^1].second < requiredEnd)
                {
                    var oldGrowth=item.growth;
                    var oldWater=item.seepage;
                    SetTracks(item,oldWater!=null && oldWater.Length>0, PlanDays);
                    migrate |= !Same(oldGrowth,item.growth) || !Same(oldWater,item.seepage);
                }
                int start = (item.firstDay-1)*ReplayGrowth.Day;
                bool hasSeepage = item.seepage != null && item.seepage.Length > 0;
                if (item.type == types[0] && hasSeepage && (item.coupling == null || !item.coupling.IsValid(start)))
                {
                    var oldGrowth = item.growth;
                    var oldWater = item.seepage;
                    SetTracks(item, true, PlanDays);
                    migrate |= !Same(oldGrowth, item.growth) || !Same(oldWater, item.seepage);
                }
                else if (item.type == types[0] && (item.morphology == null || !item.morphology.IsValid(start)))
                    item.morphology = SiteEvolution.SolveDetailed(index, item.metres, item.heightOrX, start, false, 1f, hasSeepage, PlanDays).morphology;
                if (!ReplayGrowth.Valid(item.growth,start) || item.growth[0].second != start ||
                    (item.seepage != null && item.seepage.Length > 0 &&
                    (item.type != types[0] || !ReplayGrowth.Valid(item.seepage,start))))
                    return Fail("演化时间或比例无效");
            }
            if(migrate) loaded.experiment=null;
            config = loaded;
            SavedConfigPath = migrate ? null : path;
            foreach (var item in config.items) Draw(item);
            picking = confirming = false;
            message = migrate ? "已用新算法重算为草稿，请重新锁定。原文件保留。" : "已读入最近一次锁定的配置";
            return true;
        }
        catch (Exception ex) { return Fail("读取失败 · " + ex.Message); }
    }

    public void ClearAll(bool resetKey = true)
    {
        foreach (var item in config.items)
        {
            if (item.graphic) { item.graphic.SetActive(false); Destroy(item.graphic); }
            if (item.damp) { item.damp.gameObject.SetActive(false); Destroy(item.damp.gameObject); }
        }
        config = new Config();
        SavedConfigPath = null;
        if (resetKey) draftKey = Guid.NewGuid().ToString("N");
        picking = confirming = false;
        first = Mathf.Clamp(first, 1, PlanDays);
        message = InitialHint;
    }

    public void EnsureHorizon(int totalDays)
    {
        int requiredEnd = Mathf.Clamp(totalDays, 1, 30) * ReplayGrowth.Day - 1;
        foreach (var item in config.items)
        {
            if (item.growth != null && item.growth.Length > 0 && item.growth[^1].second >= requiredEnd) continue;
            bool hasSeepage = item.seepage != null && item.seepage.Length > 0;
            SetTracks(item, hasSeepage, totalDays);
            if (item.type == types[0] && item.main)
            {
                item.crackMesh = SiteCrackMesh.Attach(item.main, item.morphology);
                if (item.damp && item.coupling != null && item.coupling.enabled && item.morphology != null)
                    item.seepageMesh = SiteSeepageMesh.Attach(item.damp, item.morphology, item.coupling, (uint)Math.Abs(item.id.GetHashCode()));
            }
        }
        first = Mathf.Clamp(first, 1, Mathf.Max(1, totalDays));
        if (replay) DisplayTime(replay.Seconds);
    }

    public List<Item> OutOfRangeItems(int newTotalDays)
    {
        int limit = Mathf.Clamp(newTotalDays, 1, 30);
        var list = new List<Item>();
        foreach (var item in config.items)
            if (item.firstDay > limit) list.Add(item);
        return list;
    }

    public void HandleShortenDrafts(int newTotalDays, bool clampToLastDay)
    {
        if (Locked) return;
        int limit = Mathf.Clamp(newTotalDays, 1, 30);
        for (int i = config.items.Count - 1; i >= 0; i--)
        {
            var item = config.items[i];
            if (item.firstDay <= limit) continue;
            if (clampToLastDay)
            {
                item.firstDay = limit;
                bool hasSeepage = item.seepage != null && item.seepage.Length > 0;
                SetTracks(item, hasSeepage, limit);
                if (item.type == types[0] && item.main)
                {
                    item.crackMesh = SiteCrackMesh.Attach(item.main, item.morphology);
                    if (item.damp && item.coupling != null && item.coupling.enabled && item.morphology != null)
                        item.seepageMesh = SiteSeepageMesh.Attach(item.damp, item.morphology, item.coupling, (uint)Math.Abs(item.id.GetHashCode()));
                }
            }
            else
            {
                Remove(i);
            }
        }
        first = Mathf.Clamp(first, 1, limit);
        if (replay) DisplayTime(replay.Seconds);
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
