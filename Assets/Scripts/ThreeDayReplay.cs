using System;
using System.IO;
using UnityEngine;
using Yuetu.SimulationTime;

public class ThreeDayReplay : MonoBehaviour
{
    [Serializable] public class Site { public string id; public float metres, height; }
    [Serializable] public class Snapshot { public int day; public bool scheduled, seepage; public float visibleFraction; }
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
    public int Departure => Array.FindIndex(data.days,s=>s.scheduled)*ReplayGrowth.Day;
    public void Pause()
    {
        timeline.Clock.Pause();
        if(Rig && Rig.Wheels) Rig.Wheels.StopWheels();
        if (Rig && Rig.Vehicle && Rig.Vehicle.State != null) Rig.Vehicle.Stop();
    }
    public void ResumePatrol()
    {
        if(Rig && (Rig.Detector.Saving || (Rig.Active && !Rig.Wheels.Ready))) return;
        if(Rig && Rig.Active) Rig.Detector.StartPatrolTask();
        if(Rig && Rig.Vehicle && Rig.Vehicle.State != null) Rig.Vehicle.Resume();
        timeline.Clock.Resume();
    }
    public int Day => day;
    public RandomMonth Month {get;private set;}
    public static readonly bool Long = RandomMonth.Active || Array.IndexOf(Environment.GetCommandLineArgs(),"-long30")>=0;
    public static int EndTime => Soak ? ReplayGrowth.Day*30-1 : ReplayGrowth.End;
    Vector3 waterSize;
    public float VisibleFraction => fraction;
    public static readonly bool Soak = Long ||
        Array.IndexOf(Environment.GetCommandLineArgs(),"-soak30")>=0;
    void Start()
    {
        waterSize = water.transform.localScale;
        placement = gameObject.AddComponent<WallPlacement>();
        Rig = gameObject.AddComponent<InspectionRig>();
        Bridge = gameObject.AddComponent<UnifiedPatrolBridge>();
        if(RandomMonth.Active)
        {
            Bridge.SetCrackLabEnabled(false);
            Month=new RandomMonth(this,placement);
        }
        Show(1, 0);
        if(Array.IndexOf(Environment.GetCommandLineArgs(),"-cartPreview")>=0) Rig.Enter();
    }

    public void Show(int number, int station)
    {
        data ??= JsonUtility.FromJson<Scenario>(fixture.text);
        if (number<1 || number>(Long?30:3) || station < 0 || station > 2)
            throw new InvalidDataException("Invalid replay state");
        Seek((number-1)*ReplayGrowth.Day);
        Look(station);
    }
    int focusSite=-1;
    void FocusNext(string category)
    {
        if(Month==null) { Look(category=="water"?1:0); return; }
        for(int i=0;i<Month.sites.Count;i++)
        {
            focusSite=(focusSite+1)%Month.sites.Count;
            var s=Month.sites[focusSite];
            if(s.category!=category) continue;
            Vector3 target=s.surface.enabled?s.surface.bounds.center:s.centre;
            int sign=s.wall=="left"?-1:1;
            lens.transform.SetPositionAndRotation(new Vector3(sign*3,target.y,target.z),Quaternion.Euler(0,sign*90,0));
            return;
        }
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
        Pause();
        second = Math.Clamp(second,0,EndTime);
        if (second < Seconds) timeline.Reset();
        timeline.AdvanceTo(second);
        RenderTime();
    }
    void RenderTime()
    {
        double t = Seconds;
        day = 1 + (int)(t / ReplayGrowth.Day);
        // Days 3..30 share a patrol schedule.
        var state = data.days[Math.Min(day,3)-1];
        fraction = Mathf.Lerp(state.visibleFraction,data.days[Math.Min(day,2)].visibleFraction,
            (float)((t % ReplayGrowth.Day)/ReplayGrowth.Day));
        if(Long)
        {
            var model=MonthEvolution.At(t);
            fraction=model.progress<.34f ? Mathf.Lerp(.35f,.68f,model.progress/.34f)
                : Mathf.Lerp(.68f,1,(model.progress-.34f)/.66f);
            water.transform.localScale=new Vector3(waterSize.x*model.water,waterSize.y*model.water,waterSize.z);
        }
        mask ??= new MaterialPropertyBlock();
        ReplayGrowth.Reveal(crack,mask,Position(data.crack),1.8f*182/547,1.8f,fraction);
        water.transform.position = Position(data.water);
        water.enabled = Long ? t>MonthEvolution.Onset : state.seepage;
        if(Month!=null)
        {
            crack.enabled=water.enabled=false;
            Month.Display(t);
        }
        if (placement) placement.DisplayTime(t);
        if (Bridge) Bridge.SyncTime(t);
        if (Rig) Rig.SetTime(t,state.scheduled);
    }
    public void PlayAt(int index, bool slowAtEvents)
    {
        if(Rig && Rig.Detector.Saving) return;
        speed=index; adaptive=slowAtEvents;
        if(Seconds>=EndTime) Seek(0);
        timeline.Clock.Resume();
    }
    public void Advance(double delta)
    {
        if (!Playing) return;
        if (Rig && Rig.Active)
        {
            timeline.Clock.SetRate(Rig.Rate);
            double arrival=(day-1)*ReplayGrowth.Day+InspectionRig.Duration;
            double target=Rig.Detector.Limit(Seconds,Math.Min(arrival,Seconds+delta*Rig.Rate));
            if(Rig.Wheels.Linked)
            {
                // Seeking and comparisons never pass through this live motion gate.
                if(!Rig.Scheduled || target<=Seconds)
                {
                    Rig.Wheels.StopWheels();
                    return;
                }
                double turn=arrival-InspectionRig.Duration/2;
                if(Seconds<turn) target=Math.Min(target,turn);
                target=Math.Min(target,arrival);
                if(!Rig.Wheels.AllowStep(Seconds<turn?1:-1)) return;
            }
            timeline.AdvanceTo(target);
            RenderTime();
            if(Rig.Wheels.Linked && Seconds==arrival-InspectionRig.Duration/2)
                Rig.Wheels.StopWheels();
            if (Seconds>=arrival) { Pause(); Rig.Detector.Arrived(); }
            return;
        }
        int rate = rates[speed];
        if (adaptive && (placement.NearOnset(Seconds) || Math.Abs(Seconds-(Long?MonthEvolution.Onset:172800))<1800))
            rate = Math.Min(rate,900);
        timeline.Clock.SetRate(rate);
        timeline.AdvanceTo(Math.Min(EndTime,Seconds+delta*timeline.Clock.Rate));
        RenderTime();
        if (Seconds>=EndTime) timeline.Clock.Pause();
    }
    void Update()
    {
        Advance(Time.unscaledDeltaTime);
        FreeRoam();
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

    void OnGUI()
    {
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
        var panelRect = new Rect(12,12,324,Mathf.Min(Screen.height-24,480+placement.Count*26));
        ActivePanelRect = panelRect;
        GUILayout.BeginArea(panelRect, GUI.skin.box);
        scroll=GUILayout.BeginScrollView(scroll);
        if (GUILayout.Button("虚拟小车巡检 · 三路镜头 / 跟随 / 俯视")) Rig.Enter();
        if (Month==null && GUILayout.Button(placement.Locked ? "查看病害配置 · 已锁定" : "添加病害 · 点击墙面或输入坐标"))
        {
            timeline.Clock.Pause();
            placement.Open = true;
        }
        var time = TimeSpan.FromSeconds(Seconds);
        GUILayout.Label($"第 {day} 天   {time.Hours:00}:{time.Minutes:00}:{time.Seconds:00}     ·    环境演化示意");
        float slider = GUILayout.HorizontalSlider((float)Seconds,0,EndTime);
        if (slider != (float)Seconds) Seek(Math.Round(slider));
        GUILayout.BeginHorizontal();
        for (int i = 1; i <= 3; i++)
            if (GUILayout.Button("第 " + i + " 天")) Seek((i-1)*ReplayGrowth.Day);
        if (GUILayout.Button(Playing ? "暂停" : "播放"))
        {
            if (Playing) timeline.Clock.Pause(); else PlayAt(speed,adaptive);
        }
        GUILayout.EndHorizontal();
        speed = GUILayout.Toolbar(speed,captions);
        adaptive = GUILayout.Toggle(adaptive,"病害出现前后自动减速");
        GUILayout.BeginHorizontal();
        if (GUILayout.Button(Month==null?data.crack.id+" 裂缝":"下一处裂缝")) FocusNext("crack");
        if (GUILayout.Button(Month==null?data.water.id+" 渗水点":"下一处渗水")) FocusNext("water");
        if (GUILayout.Button("隧道概览")) Look(2);
        GUILayout.EndHorizontal();
        GUILayout.Label("右键拖拽转视角 · WASD/QE 移动 · 滚轮前后");
        var s = data.days[Math.Min(day,3)-1];
        if(Month!=null)
        {
            GUILayout.Label($"种子 {Month.seed}  ·  已出现 {Month.sites.FindAll(d=>d.surface.enabled).Count}/{Month.sites.Count}");
            if(focusSite>=0)
            {
                var f=Month.sites[focusSite];
                GUILayout.Label($"{f.id}  {(f.wall=="left"?"左墙":"右墙")}  {f.z:F2} m  {(f.surface.enabled?"已出现":"尚未出现")}");
            }
            Bridge.ShowAnnotations=GUILayout.Toggle(Bridge.ShowAnnotations,"病害位置标注");
        }
        else GUILayout.Label("C001 显示 " + Mathf.RoundToInt(fraction * 100) + "%    W001 " + (water.enabled ? "已出现" : "未出现"));
        if (Month==null && Bridge && Bridge.CrackLabView)
        {
            GUILayout.BeginHorizontal();
            bool clOn = GUILayout.Toggle(Bridge.CrackLabEnabled, $"CrackLab(A) · {Bridge.CrackLabView.DisplayedEdges}段");
            if (clOn != Bridge.CrackLabEnabled) Bridge.SetCrackLabEnabled(clOn);
            Bridge.ShowAnnotations = GUILayout.Toggle(Bridge.ShowAnnotations, "辅助标注(A)");
            GUILayout.EndHorizontal();
            if (GUILayout.Button(Bridge.FullTunnelActive ? "关闭全隧道求解(A)" : "开启全隧道求解(A · Node)"))
                Bridge.ToggleFullTunnel();
        }
        placement.ListAt(Seconds);
        if (placement.Count>0 && GUILayout.Button("离线导出手动病害演化 · 每小时"))
        {
            try { placement.Offline(Path.Combine(Output,"../演化记录")); status="已保存至 LocalData / 演化记录"; }
            catch(Exception e) { Debug.LogException(e); status="导出失败"; }
        }
        if (GUILayout.Button("导出原始三天样图（不含手动病害）"))
        {
            try { Export(); status = "已导出至 LocalData / 采图结果"; }
            catch (Exception e) { Debug.LogException(e); status = "导出失败，请查看控制台"; }
        }
        GUILayout.Label(status);
        GUILayout.EndScrollView();
        GUILayout.EndArea();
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
            for (int d = 1; d <= 3; d++)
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
