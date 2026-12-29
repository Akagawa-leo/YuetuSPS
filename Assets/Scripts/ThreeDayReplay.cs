using System;
using System.IO;
using UnityEngine;
using Yuetu.SimulationTime;

public partial class ThreeDayReplay : MonoBehaviour
{
    [Serializable] public class Site { public string id; public float metres, height; }
    [Serializable] public class Snapshot { public int day; public bool scheduled, seepage; }
    [Serializable] public class Scenario { public Site crack, water; public Snapshot[] days; }
    [Serializable] class Frame
    {
        public int frame, day, width, height, simulationSeconds;
        public string experimentId = "REPLAY-03D-01";
        public string file, camera, purpose = "scene_sample";
        public float verticalFovDeg, near, far;
        public Vector3 positionMetres;
        public Quaternion rotation;
        public Matrix4x4 projection;
    }

    public TextAsset fixture;
    public Camera lens;
    public Renderer crack, water;
    public Font labelFont;
    public UnifiedPatrolBridge Bridge { get; private set; }
    Scenario data;
    int day = 1, view;
    readonly SimulationScheduler timeline = new SimulationScheduler(shortStep:3600, longStep:3600);
    public double Seconds => timeline.Clock.ElapsedSeconds;
    public bool Playing => !timeline.Clock.Paused;
    int speed = 1;
    static readonly int[] rates = {1,3600,21600,43200};
    static readonly string[] captions = {"1×","1小时/秒","6小时/秒","12小时/秒"};
    bool adaptive;
    Vector2 scroll;
    MaterialPropertyBlock mask;
    float fraction;
    string status = "";
    Vector3 lastMouse;
    bool rotating;
    float roamYaw, roamPitch;
    public Rect ActivePanelRect { get; set; }
    public string Output => Path.GetFullPath(Path.Combine(Application.dataPath, "../LocalData/采图结果"));
    public void ShowOverview() => Look(2);

    WallPlacement placement;
    public InspectionRig Rig { get; private set; }
    public int Departure => TotalDays >= 2 ? ReplayGrowth.Day : 0;
    public void Pause()
    {
        timeline.Clock.Pause();
        if (Rig && Rig.Vehicle && Rig.Vehicle.State != null) Rig.Vehicle.Stop();
    }
    public void ResumePatrol()
    {
        if(Rig && Rig.Detector.Saving) return;
        if(Rig && Rig.Active) Rig.Detector.StartPatrolTask();
        if(Rig && Rig.Vehicle && Rig.Vehicle.State != null) Rig.Vehicle.Resume();
        timeline.Clock.Resume();
    }
    public int Day => day;
    public RandomMonth Month {get;private set;}
    public static ThreeDayReplay ActiveInstance { get; private set; }
    public static readonly bool Long = RandomMonth.Active || Array.IndexOf(Environment.GetCommandLineArgs(),"-long30")>=0;
    public static readonly bool Soak = Long ||
        Array.IndexOf(Environment.GetCommandLineArgs(),"-soak30")>=0;
    public static int ActiveTotalDays =>
        ActiveInstance && ActiveInstance.TotalDays > 0 ? ActiveInstance.TotalDays : (Soak ? 30 : 3);
    public static int EndTime => ActiveTotalDays * ReplayGrowth.Day - 1;
    public int TotalDays { get; private set; } = 3;
    public int PlanEndTime => TotalDays * ReplayGrowth.Day - 1;
    public bool UsesLongCurve => TotalDays > 3;
    public string ExperimentId { get; private set; } = "";
    public string ExperimentName { get; private set; } = "";
    public PatrolSchedule Schedule { get; private set; } = new PatrolSchedule(30, true);
    public string ExperimentsDir => Path.GetFullPath(Path.Combine(Application.dataPath, "../LocalData/Experiments"));
    Vector3 waterSize;
    public Vector3 WaterSize => waterSize;
    public ReplayGrowth.Key[] FixedCrack {get; private set;}
    public SiteEvolution.Morphology FixedCrackMorphology {get; private set;}
    public ReplayGrowth.Key[] FixedCrackSeepage {get; private set;}
    public SiteEvolution.CouplingInfo FixedCrackCoupling {get; private set;}
    public bool FixedCrackCoupled {get; private set;}
    public Renderer FixedCrackDamp => fixedCrackDamp;
    public SiteCrackMesh FixedCrackMesh => fixedCrackMesh;
    public ReplayGrowth.Key[] FixedWater {get; private set;}
    SiteCrackMesh fixedCrackMesh;
    Renderer fixedCrackDamp;
    SiteSeepageMesh fixedCrackSeepageMesh;
    public static readonly bool CoupledCrackArg =
        Array.IndexOf(Environment.GetCommandLineArgs(),"-coupledCrack")>=0;
    public bool SuppressFixedDefects {get; set;}
    public float VisibleFraction => fraction;
    string initializationError;

    void Awake()
    {
        ActiveInstance = this;
    }

    static int ResolveInitialDays()
    {
        var args = Environment.GetCommandLineArgs();
        int idx = Array.IndexOf(args, "-days");
        if (idx >= 0 && idx + 1 < args.Length && int.TryParse(args[idx + 1], out int parsed) && parsed >= 1 && parsed <= 30)
            return parsed;
        if (Array.IndexOf(args, "-demo3") >= 0) return 3;
        if (Long || Soak) return 30;
        if (Application.isBatchMode) return 3;
        bool legacyUiReview = (Array.IndexOf(args, "-ui01Review") >= 0 ||
                               Array.IndexOf(args, "-ui02Review") >= 0 ||
                               Array.IndexOf(args, "-ui03Review") >= 0) &&
                              Array.IndexOf(args, "-ui04Review") < 0;
        if (legacyUiReview) return 3;
        return 30;
    }

    void Start()
    {
        try { InitializePlan(); }
        catch (Exception ex)
        {
            Debug.LogException(ex);
            initializationError="病害演化初始化失败。请检查 Node.js、算法文件与 Unity 控制台。";
            if(Application.isBatchMode) Application.Quit(2);
        }
    }

    void InitializePlan()
    {
        ActiveInstance = this;
        data = JsonUtility.FromJson<Scenario>(fixture.text);
        waterSize = water.transform.localScale;
        TotalDays = ResolveInitialDays();
        ExperimentId = RandomMonth.Active
            ? "RAND-" + RandomMonth.Key
            : ExperimentCatalog.NewId("EXP");
        ExperimentName = RandomMonth.Active
            ? $"随机方案 #{RandomMonth.Seed} · {RandomMonth.Count} 处"
            : TotalDays == 3 ? "3 天快速演示（固定方案）" : $"固定方案 · {TotalDays} 天";
        Schedule = new PatrolSchedule(TotalDays, selectDefaultRange: true);

        if (!RandomMonth.Active || RandomMonth.Mixed)
        {
            bool coupleFixed = CoupledCrackArg && !RandomMonth.Active;
            SolveFixedCrack(coupleFixed);
            FixedWater = SiteEvolution.Solve(0, data.water.metres, data.water.height, WaterStart, true, 1f, TotalDays);
        }
        placement = gameObject.AddComponent<WallPlacement>();
        Rig = gameObject.AddComponent<InspectionRig>();
        Bridge = gameObject.AddComponent<UnifiedPatrolBridge>();
        if(RandomMonth.Active)
        {
            SuppressFixedDefects = !RandomMonth.Mixed;
            Bridge.SetCrackLabEnabled(false);
            Month=new RandomMonth(this,placement);
        }
        InitUi04Defaults();
        Show(1, 0);
        if(Array.IndexOf(Environment.GetCommandLineArgs(),"-cartPreview")>=0) Rig.Enter();
    }

    public void Show(int number, int station)
    {
        data ??= JsonUtility.FromJson<Scenario>(fixture.text);
        int limit = TotalDays > 0 ? TotalDays : (Long ? 30 : 3);
        if (number<1 || number>limit || station < 0 || station > 2)
            throw new InvalidDataException("Invalid replay state");
        Seek((number-1)*ReplayGrowth.Day);
        Look(station);
    }
    void Look(int station)
    {
        view = station;
        var site = station == 1 ? data.water : data.crack;
        lens.transform.SetPositionAndRotation(
            station == 2 ? new Vector3(0, 3.2f, 10) : new Vector3(3, site.height, site.metres),
            Quaternion.Euler(0, station == 2 ? 25 : 90, 0));
    }

    static Vector3 Position(Site site) =>
        SimulationParameterRules.ComputeDecalWorldPosition(site.metres, site.height) - Vector3.right * .26f;

    public void Seek(double second)
    {
        if(Rig && Rig.Detector.Saving) return;
        if(Rig) Rig.InvalidateDetection();
        timeline.Clock.Pause();
        second = Math.Clamp(second, 0, PlanEndTime);
        if (second < Seconds) timeline.Reset();
        timeline.AdvanceTo(second);
        RenderTime();
    }
    void SolveFixedCrack(bool coupled)
    {
        var solvedCrack = SiteEvolution.SolveDetailed(0, data.crack.metres, data.crack.height, 0, false, 1f, coupled, TotalDays);
        FixedCrackCoupled = coupled;
        FixedCrack = solvedCrack.keys;
        FixedCrackMorphology = solvedCrack.morphology;
        FixedCrackSeepage = coupled ? (solvedCrack.seepageKeys ?? Array.Empty<ReplayGrowth.Key>()) : Array.Empty<ReplayGrowth.Key>();
        FixedCrackCoupling = coupled ? solvedCrack.coupling : null;
        fixedCrackMesh = SiteCrackMesh.Attach(crack, FixedCrackMorphology);
        if (coupled && FixedCrackSeepage.Length > 0 && water)
        {
            if (!fixedCrackDamp)
            {
                var patch = new GameObject(data.crack.id + "-wet");
                patch.transform.SetParent(transform, false);
                patch.transform.SetPositionAndRotation(Position(data.crack) + Vector3.right * .006f, water.transform.rotation);
                patch.AddComponent<MeshFilter>();
                fixedCrackDamp = patch.AddComponent<MeshRenderer>();
                fixedCrackDamp.enabled = false;
            }
            fixedCrackSeepageMesh = SiteSeepageMesh.Attach(fixedCrackDamp, FixedCrackMorphology, FixedCrackCoupling, solvedCrack.seed);
        }
        else if (!coupled && fixedCrackDamp)
        {
            fixedCrackDamp.enabled = false;
        }
    }

    public void SetFixedCrackCoupled(bool enabled)
    {
        if (Month != null || data == null || FixedCrackCoupled == enabled) return;
        SolveFixedCrack(enabled);
        if (Rig) Rig.InvalidateDetection();
        RenderTime();
    }

    void RenderTime()
    {
        double t = Seconds;
        day = Math.Clamp(1 + (int)(t / ReplayGrowth.Day), 1, Math.Max(1, TotalDays));
        // Day 1 is evolution-only by default; Days 2..TotalDays support patrol dispatch.
        bool dayScheduled = day >= 2;
        if (FixedCrack!=null && !SuppressFixedDefects)
        {
            Vector3 crackCentre = Position(data.crack);
            fraction=ReplayGrowth.At(FixedCrack,t);
            if (fixedCrackMesh)
                fixedCrackMesh.Render(t, crackCentre, 1.8f*182/547, 1.8f, fraction);
            else
            {
                mask ??= new MaterialPropertyBlock();
                ReplayGrowth.Reveal(crack,mask,crackCentre,1.8f*182/547,1.8f,fraction);
            }
            if (fixedCrackDamp)
            {
                float wetFrac = FixedCrackCoupled ? ReplayGrowth.At(FixedCrackSeepage, t) : 0f;
                if (FixedCrackCoupled && fixedCrackSeepageMesh)
                {
                    fixedCrackSeepageMesh.Render(t, crackCentre, 1.8f * 182 / 547, 1.8f, wetFrac,
                        waterSize, -Vector3.right, fixedCrackMesh, true);
                }
                else
                {
                    fixedCrackDamp.enabled = false;
                }
            }
            float scale=FixedWater != null ? ReplayGrowth.At(FixedWater,t) : 0f;
            water.transform.position=Position(data.water);
            water.transform.localScale=new Vector3(waterSize.x*scale,waterSize.y*scale,waterSize.z);
            water.enabled=scale>0;
        }
        else
        {
            crack.enabled=water.enabled=false;
            if (fixedCrackDamp) fixedCrackDamp.enabled=false;
        }
        Month?.Display(t);
        if (placement) placement.DisplayTime(t);
        if (Bridge) Bridge.SyncTime(t);
        if (Rig) Rig.SetTime(t, dayScheduled);
    }
    public void PlayAt(int index, bool slowAtEvents)
    {
        speed=index; adaptive=slowAtEvents;
        if(Seconds>=PlanEndTime) Seek(0);
        timeline.Clock.Resume();
    }
    public void Advance(double delta)
    {
        if (!Playing) return;
        if (Rig && Rig.Active)
        {
            timeline.Clock.SetRate(Rig.Rate);
            double arrival=(day-1)*ReplayGrowth.Day+InspectionRig.Duration;
            timeline.AdvanceTo(Rig.Detector.Limit(Seconds,Math.Min(arrival,Seconds+delta*Rig.Rate)));
            RenderTime();
            if (Seconds>=arrival) { Pause(); Rig.Detector.Arrived(); }
            return;
        }
        int rate = rates[speed];
        if (adaptive && (placement.NearOnset(Seconds) || Math.Abs(Seconds - WaterStart) < 1800))
            rate = Math.Min(rate,900);
        timeline.Clock.SetRate(rate);
        timeline.AdvanceTo(Math.Min(PlanEndTime,Seconds+delta*timeline.Clock.Rate));
        RenderTime();
        if (Seconds>=PlanEndTime) timeline.Clock.Pause();
    }
    void Update()
    {
        if(initializationError!=null) return;
        Advance(Time.unscaledDeltaTime);
        if(dailyPanel==null) FreeRoam();
    }

    void FreeRoam()
    {
        if (Application.isBatchMode || !lens || (Rig && Rig.Active)) { rotating = false; return; }
        var guiMouse = new Vector2(Input.mousePosition.x, Screen.height - Input.mousePosition.y);
        bool overPanel = ActivePanelRect.Contains(guiMouse);

        if (Input.GetMouseButtonDown(1) && !overPanel)
        {
            rotating = true;
            lastMouse = Input.mousePosition;
            var f = lens.transform.forward;
            roamYaw = Mathf.Atan2(f.x, f.z) * Mathf.Rad2Deg;
            roamPitch = -Mathf.Asin(Mathf.Clamp(f.y, -1f, 1f)) * Mathf.Rad2Deg;
            GUIUtility.keyboardControl = 0;
        }
        if (Input.GetMouseButtonUp(1) || !Input.GetMouseButton(1))
            rotating = false;

        if (rotating)
        {
            var delta = Input.mousePosition - lastMouse;
            lastMouse = Input.mousePosition;
            roamYaw += delta.x * 0.25f;
            roamPitch = Mathf.Clamp(roamPitch - delta.y * 0.25f, -80f, 80f);
            lens.transform.rotation = Quaternion.Euler(roamPitch, roamYaw, 0f);
        }

        bool canMoveKeys = rotating || GUIUtility.keyboardControl == 0;
        Vector3 move = Vector3.zero;
        if (canMoveKeys)
        {
            if (Input.GetKey(KeyCode.W) || Input.GetKey(KeyCode.UpArrow)) move += lens.transform.forward;
            if (Input.GetKey(KeyCode.S) || Input.GetKey(KeyCode.DownArrow)) move -= lens.transform.forward;
            if (Input.GetKey(KeyCode.D) || Input.GetKey(KeyCode.RightArrow)) move += lens.transform.right;
            if (Input.GetKey(KeyCode.A) || Input.GetKey(KeyCode.LeftArrow)) move -= lens.transform.right;
            if (Input.GetKey(KeyCode.E)) move += Vector3.up;
            if (Input.GetKey(KeyCode.Q)) move -= Vector3.up;
        }
        float speedScale = (Input.GetKey(KeyCode.LeftShift) || Input.GetKey(KeyCode.RightShift)) ? 14f : 6f;
        if (move.sqrMagnitude > 0.0001f)
            lens.transform.position += move.normalized * (speedScale * Time.unscaledDeltaTime);

        float wheel = Input.mouseScrollDelta.y;
        if (!overPanel && Mathf.Abs(wheel) > 0.01f)
            lens.transform.position += lens.transform.forward * (wheel * 1.4f);

        if (move.sqrMagnitude > 0.0001f || (!overPanel && Mathf.Abs(wheel) > 0.01f))
        {
            var p = lens.transform.position;
            lens.transform.position = new Vector3(
                Mathf.Clamp(p.x, -5.8f, 5.8f),
                Mathf.Clamp(p.y, 0.8f, 9.4f),
                Mathf.Clamp(p.z, -4f, 62f));
        }
    }

    internal readonly PatrolUI Interface = new PatrolUI();
    void OnDestroy()
    {
        if (ActiveInstance == this) ActiveInstance = null;
        Month?.Dispose();
        dailyPanel?.Release();
        Interface.Release();
    }

    void OnGUI()
    {
        if(initializationError!=null)
        {
            GUI.Box(new Rect(12,12,Mathf.Min(580,Screen.width-24),70), initializationError,
                new GUIStyle(GUI.skin.box){font=labelFont,wordWrap=true});
            return;
        }
        if (dailyPanel!=null) { dailyPanel.Draw(); return; }
        if (!placement || placement.Open) return;
        var previous = GUI.skin.font;
        GUI.skin.font = labelFont;
        if (Rig && Rig.Active)
        {
            Rig.Panel();
            GUI.skin.font=previous;
            return;
        }
        placement.Markers();
        if (Bridge) Bridge.DrawOperatorOverlay(lens);
        DrawTimeline();
        GUI.skin.font = previous;
    }

    public void Export()
    {
        if (Rig && Rig.Active) throw new InvalidOperationException("请先返回病害回放");
        Directory.CreateDirectory(Output);
        int savedDay = day, savedView = view;
        double savedSeconds=Seconds;
        bool resume=Playing;
        var savedPosition = lens.transform.position;
        var savedRotation = lens.transform.rotation;
        var oldTarget = lens.targetTexture;
        var oldActive = RenderTexture.active;
        var rt = RenderTexture.GetTemporary(1280, 720, 24);
        var tex = new Texture2D(rt.width, rt.height, TextureFormat.RGB24, false);
        try
        {
            if (Rig) Rig.Cart.gameObject.SetActive(false);
            if (Month==null && Bridge && Bridge.CrackLabView) Bridge.CrackLabView.gameObject.SetActive(false);
            lens.targetTexture = rt;
            for (int d = 1; d <= Math.Min(3, TotalDays); d++)
            for (int v = 0; v < 3; v++)
            {
                Show(d, v);
                if (placement) placement.DisplayTime(-1);
                lens.Render();
                RenderTexture.active = rt;
                tex.ReadPixels(new Rect(0, 0, rt.width, rt.height), 0, 0);
                tex.Apply();
                int id = (d - 1) * 3 + v + 1;
                string name = $"frame_{id:000}";
                var info = new Frame {frame=id, day=d, file=name+".png", camera=lens.name,
                    simulationSeconds=(d-1)*86400,
                    width=rt.width, height=rt.height, verticalFovDeg=lens.fieldOfView,
                    near=lens.nearClipPlane, far=lens.farClipPlane, positionMetres=lens.transform.position,
                    rotation=lens.transform.rotation, projection=lens.projectionMatrix};
                File.WriteAllBytes(Path.Combine(Output, info.file), tex.EncodeToPNG());
                File.WriteAllText(Path.Combine(Output, name+".json"), JsonUtility.ToJson(info, true));
            }
        }
        finally
        {
            if (Rig) Rig.Cart.gameObject.SetActive(true);
            if (Month==null && Bridge && Bridge.CrackLabView) Bridge.CrackLabView.gameObject.SetActive(Bridge.CrackLabEnabled);
            lens.targetTexture = oldTarget;
            RenderTexture.active = oldActive;
            RenderTexture.ReleaseTemporary(rt);
            if (Application.isPlaying) Destroy(tex); else DestroyImmediate(tex);
            Show(savedDay, savedView);
            Seek(savedSeconds);
            if(resume) timeline.Clock.Resume();
            lens.transform.SetPositionAndRotation(savedPosition, savedRotation);
        }
    }
}
