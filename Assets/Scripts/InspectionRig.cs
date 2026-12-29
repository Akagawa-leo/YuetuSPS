using System;
using System.Collections.Generic;
using UnityEngine;
using Yuetu.Inspection;

public sealed class InspectionRig : MonoBehaviour
{
    public enum View { Front, Left, Right, Follow, Overhead, Route }
    public const float Length = 48, Speed = 1.5f, Duration = 2*Length/Speed;
    public const float RailY = .52624f;
    public bool Active { get; private set; }
    public View Current { get; private set; } = View.Follow;
    public InspectionVehicle Vehicle { get; private set; }
    public Transform Cart => Vehicle ? Vehicle.transform : null;
    public float Metres { get; private set; }
    public float Elapsed { get; private set; }
    public bool Scheduled { get; private set; }
    public bool Returning => Elapsed >= Duration/2 && Elapsed < Duration;
    public Camera Feed(int index) => cams[index];
    public PatrolDetection Detector { get; private set; }
    public void InvalidateDetection() { if(Active && Detector) Detector.Invalidate(); }
    public int Rate => rates[rateIndex];
    readonly Camera[] cams = new Camera[3];
    readonly List<Transform> wheels = new List<Transform>();
    readonly string[] mounts = {"Front","Left","Right"};
    readonly string[] views = {"前方","左侧","右侧","跟随","俯视","全线"};
    readonly int[] rates = {1,2,4};
    readonly string[] rateNames = {"1×","2×","4×"};
    ThreeDayReplay replay;
    Camera observer;
    int rateIndex,compareChannel=2;
    Vector2 panelScroll;
    bool showFeeds=true, compact;
    public bool ShowFeeds { get=>showFeeds; set=>showFeeds=value; }
    Vector3 savedPosition;
    Quaternion savedRotation;
    readonly RenderTexture[] pair = new RenderTexture[2];
    bool comparing;
    float comparedAt;

    void Awake()
    {
        replay = GetComponent<ThreeDayReplay>();
        Detector=gameObject.AddComponent<PatrolDetection>();
        observer = replay.lens;
        var host = new GameObject("UnifiedInspectionVehicle");
        Vehicle = host.AddComponent<InspectionVehicle>();
        var visual = Instantiate(Resources.Load<GameObject>("InspectionCart/VirtualCart"), host.transform, false);
        visual.name = "VisualRoot";
        visual.transform.localPosition = Vector3.zero;
        visual.transform.localRotation = Quaternion.identity;
        foreach (Transform part in visual.transform) if(part.name=="Wheel") wheels.Add(part);
        for(int i=0;i<3;i++)
        {
            var tr = visual.transform.Find(mounts[i]+"/OpticalCentre");
            if (i == 0) Vehicle.front = tr;
            else if (i == 1) Vehicle.left = tr;
            else Vehicle.right = tr;
            var cam = cams[i] = tr.gameObject.AddComponent<Camera>();
            cam.name=mounts[i]+"Camera";
            cam.fieldOfView = i==0?65:58;
            cam.nearClipPlane=.04f;
            cam.farClipPlane=100;
            cam.clearFlags=CameraClearFlags.SolidColor;
            cam.backgroundColor=observer.backgroundColor;
            cam.depth=-10+i;
            cam.targetTexture=Buffer(mounts[i]);
        }
        Vehicle.Begin(new Vector3(0, RailY, 0), new Vector3(0, RailY, Length), Speed);
        Vehicle.Stop();
    }
    static RenderTexture Buffer(string name)
    {
        var rt=new RenderTexture(960,540,24,RenderTextureFormat.ARGB32){name="C03 "+name};
        rt.Create();
        return rt;
    }
    public void SetTime(double second,bool scheduled)
    {
        Scheduled=scheduled;
        double targetElapsed = scheduled ? Math.Min(Duration, second % ReplayGrowth.Day) : 0.0;
        var startPos = new Vector3(0, RailY, 0);
        var endPos = new Vector3(0, RailY, Length);
        if (Vehicle.State == null || !scheduled || targetElapsed * Speed < Vehicle.State.Travelled - 1e-4)
            Vehicle.Begin(startPos, endPos, Speed);
        if (scheduled && targetElapsed > 0)
        {
            double delta = Math.Max(0.0, targetElapsed - Vehicle.State.Travelled / Speed);
            Vehicle.Resume();
            Vehicle.Advance(delta);
        }
        if (!scheduled || !replay.Playing || Detector.Saving || Vehicle.State.Finished)
            Vehicle.Stop();
        Elapsed = scheduled ? (float)(Vehicle.State.Travelled / Speed) : 0f;
        Metres = scheduled ? (float)Vehicle.State.Position : 0f;
        foreach(var wheel in wheels) wheel.localRotation=Quaternion.Euler(Metres/.215f*Mathf.Rad2Deg,0,0);
        if(Active) Aim();
    }
    public void Enter()
    {
        if(Active) return;
        savedPosition=observer.transform.position;
        savedRotation=observer.transform.rotation;
        compact=false;
        SelectModule(Module.Drive);
        Active=true;
        Detector.PrepareSession();
        replay.Pause();
        if(!Scheduled || Elapsed>=Duration) replay.Seek(replay.Departure);
        if(!Application.isBatchMode) Detector.Begin();
        Aim();
    }
    public void Leave()
    {
        if(!Active) return;
        replay.Pause();
        Active=comparing=false;
        if (replay.Bridge) replay.Bridge.CloseArchiveComparison();
        Detector.CloseHistory();
        Detector.End();
        observer.orthographic=false;
        observer.fieldOfView=45;
        observer.nearClipPlane=.3f;
        observer.transform.SetPositionAndRotation(savedPosition,savedRotation);
    }
    public void Switch(View view)
    {
        Current=view;
        if(Active) Aim();
    }
    void Aim()
    {
        var pos=Cart.position;
        observer.orthographic=Current==View.Overhead || Current==View.Route;
        observer.nearClipPlane=.04f;
        if(Current<=View.Right)
        {
            var cam=Feed((int)Current);
            observer.transform.SetPositionAndRotation(cam.transform.position,cam.transform.rotation);
            observer.fieldOfView=cam.fieldOfView;
        }
        else if(Current==View.Follow)
        {
            observer.fieldOfView=56;
            observer.transform.position=pos+new Vector3(-2.15f,3.55f,-5.2f);
            observer.transform.LookAt(pos+new Vector3(0,1.46f,.65f));
        }
        else if(Current==View.Overhead)
        {
            observer.orthographicSize=4.7f;
            observer.transform.SetPositionAndRotation(pos+Vector3.up*8,Quaternion.LookRotation(Vector3.down,Vector3.forward));
        }
        else
        {
            observer.orthographicSize=Mathf.Max(7,28/observer.aspect);
            observer.transform.SetPositionAndRotation(new Vector3(0,8,Length/2),Quaternion.LookRotation(Vector3.down,Vector3.left));
        }
    }
    public void Scrub(float seconds)
    {
        if(Active && !Detector.Saving) Detector.CancelPatrolTask();
        replay.Seek((replay.Day-1)*ReplayGrowth.Day+Mathf.Clamp(seconds,0,Duration));
    }
    public RenderTexture Comparison(int i) => pair[i];
    public void Compare(int channel)
    {
        // Freeze two simulated views at the same route offset. No observations are written.
        replay.Pause();
        double saved=replay.Seconds;
        comparedAt=Metres;
        double offset=Elapsed;
        var cam=Feed(channel);
        var live=cam.targetTexture;
        try
        {
            for(int i=0;i<2;i++)
            {
                if(!pair[i]) pair[i]=Buffer("day"+(i+2));
                replay.Seek((i+1)*ReplayGrowth.Day+offset);
                cam.targetTexture=pair[i];
                cam.Render();
            }
            comparing=true;
        }
        finally { cam.targetTexture=live; replay.Seek(saved); }
    }
    public enum Module { Drive, Detection, Records }
    static readonly string[] tabs={"行车控制","检测设置","记录与对比"};
    static readonly string[] cameras={"前方镜头","左侧镜头","右侧镜头"};
    public Module Page { get; private set; }
    public bool Focused => compact;
    double copiedUntil;
    public void SelectModule(Module page)
    {
        Page=page;
        panelScroll=Vector2.zero;
    }
    public void FocusView(bool focus) => compact=focus;
    public void Back()
    {
        if(replay.Bridge && replay.Bridge.ViewingArchiveComparison) replay.Bridge.CloseArchiveComparison();
        else if(Detector.ViewingArchive) Detector.CloseHistory();
        else if(comparing) comparing=false;
        else if(compact) compact=false;
        else if(Page!=Module.Drive) SelectModule(Module.Drive);
        else if(!Detector.Saving) Leave();
    }

    void ComparePanel(PatrolUI ui)
    {
        ui.BeginSheet(replay.labelFont);
        var safe=PatrolLayout.Safe;
        float w=(safe.width-36)/2;
        GUI.Label(new Rect(safe.x+14,safe.y+10,safe.width-170,36),
            $"仿真对比  /  {views[compareChannel]}镜头  ·  {comparedAt:F1} m");
        if(GUI.Button(new Rect(safe.xMax-154,safe.y+12,140,31),"返回记录  Esc",ui.Primary)) Back();
        GUI.Label(new Rect(safe.x+14,safe.y+50,safe.width-28,40),"同一位置的两天模拟画面。这里不会写入停车档案。",ui.Caption);
        for(int i=0;i<2;i++)
        {
            var space=new Rect(safe.x+12+i*(w+12),safe.y+122,w,safe.height-148);
            var image=PatrolLayout.FitVideo(space);
            GUI.Label(new Rect(image.x,image.y-33,w,30),$"第 {i+2} 天",ui.Clock);
            GUI.DrawTexture(image,pair[i]);
        }
        ui.EndSheet();
    }

    void ToggleMotion()
    {
        if(replay.Playing)
        {
            if(Detector.Running) Detector.StopAndSave();
            else replay.Pause();
        }
        else
        {
            if(Elapsed>=Duration) Scrub(0);
            replay.ResumePatrol();
        }
    }
    void Drive(PatrolUI ui)
    {
        GUILayout.BeginVertical(ui.Card);
        ui.Section("01   路线与时间");
        var direction=Elapsed>=Duration?"已返回":Returning?"返程":"去程";
        GUILayout.Label($"{direction}   {Elapsed:F1} / {Duration} 秒     单程 {Length} 米     {Rate}×");
        float cursor=GUILayout.HorizontalSlider(Elapsed,0,Duration);
        if(cursor!=Elapsed) Scrub(cursor);
        GUILayout.Label("拖动进度条或换日会暂停并重新定位。",ui.Caption);
        GUILayout.BeginHorizontal();
        if(GUILayout.Button(ThreeDayReplay.Long?"前一天":"第 2 天"))
        {
            Detector.CancelPatrolTask();
            replay.Seek((ThreeDayReplay.Long?Math.Max(1,replay.Day-2):1)*ReplayGrowth.Day);
        }
        if(GUILayout.Button(ThreeDayReplay.Long?"后一天":"第 3 天"))
        {
            Detector.CancelPatrolTask();
            replay.Seek((ThreeDayReplay.Long?Math.Min(29,replay.Day):2)*ReplayGrowth.Day);
        }
        rateIndex=GUILayout.Toolbar(rateIndex,rateNames,GUILayout.Width(156));
        GUILayout.EndHorizontal();
        GUILayout.EndVertical();
        GUILayout.BeginVertical(ui.Card);
        ui.Section("02   主画面");
        int selected=GUILayout.Toolbar((int)Current,views);
        if(selected!=(int)Current)
        {
            Switch((View)selected);
            if(selected<=2 && PatrolLayout.Current(624,showFeeds).MainArea(PatrolLayout.Safe,showFeeds).width<160)
                FocusView(true);
        }
        GUILayout.BeginHorizontal();
        showFeeds=GUILayout.Toggle(showFeeds,"三路预览");
        GUILayout.Label(showFeeds?"点击预览可切换主画面":"隐藏预览不关闭检测",ui.Value);
        GUILayout.EndHorizontal();
        GUILayout.Label("跟随看车身，俯视看位置，全线看往返路线。",ui.Caption);
        GUILayout.EndVertical();
        GUILayout.BeginVertical(ui.Card);
        ui.Section("03   识别与停车");
        GUILayout.Label(!Detector.Running?"识别已关，车辆不会自动停车。":
            Detector.Automatic?"发现新病害后自动停车、拍照并继续。":"识别已开，需手动停车留图。",ui.Caption);
        GUILayout.BeginHorizontal();
        if(GUILayout.Button("调整检测设置")) SelectModule(Module.Detection);
        bool enabled=GUI.enabled;
        GUI.enabled=enabled && Detector.Running;
        if(GUILayout.Button("停车留图")) Detector.StopAndSave();
        GUI.enabled=enabled;
        GUILayout.EndHorizontal();
        GUILayout.EndVertical();
    }

    void Records(PatrolUI ui)
    {
        GUILayout.Label("查看记录或对比会暂停小车，返回后可继续行车。",ui.Caption);
        GUILayout.BeginVertical(ui.Card);
        ui.Section("巡检档案   /   实际保存的照片");
        GUILayout.Label("查看每次停车的位置、照片和测量结果。",ui.Caption);
        if(GUILayout.Button("查看停车记录",ui.Primary)) Detector.OpenHistory();
        if(replay.Bridge)
        {
            GUILayout.Label("对比同一病害在两个巡检日的归档照片。",ui.Caption);
            if(GUILayout.Button("对比两天的档案")) replay.Bridge.OpenArchiveComparison();
        }
        GUILayout.EndVertical();
        GUILayout.BeginVertical(ui.Card);
        ui.Section("仿真对比   /   当前里程");
        GUILayout.Label("选择镜头，查看第 2 天和第 3 天的模拟画面。",ui.Caption);
        compareChannel=GUILayout.Toolbar(compareChannel,cameras);
        if(GUILayout.Button("打开仿真对比")) Compare(compareChannel);
        GUILayout.EndVertical();
        if(!replay.Bridge) return;
        GUILayout.BeginVertical(ui.Card);
        if(GUILayout.Button("导出观测、评估和汇总表  CSV")) replay.Bridge.ExportInspectionReports();
        if(!string.IsNullOrEmpty(replay.Bridge.LastExportDirectory))
        {
            GUILayout.BeginHorizontal();
            if(GUILayout.Button("打开导出文件夹"))
                Application.OpenURL(new Uri(replay.Bridge.LastExportDirectory).AbsoluteUri);
            if(GUILayout.Button(Time.realtimeSinceStartupAsDouble<copiedUntil?"路径已复制":"复制路径"))
            {
                GUIUtility.systemCopyBuffer=replay.Bridge.LastExportDirectory;
                copiedUntil=Time.realtimeSinceStartupAsDouble+2;
            }
            GUILayout.EndHorizontal();
        }
        GUILayout.EndVertical();
    }

    public void Panel()
    {
        var ev=Event.current;
        if(ev.type==EventType.KeyDown && ev.keyCode==KeyCode.Escape)
        {
            ev.Use();
            Back();
            return;
        }
        if(replay.Bridge && replay.Bridge.ViewingArchiveComparison) return;
        var ui=replay.Interface;
        if(Detector.ViewingArchive){Detector.HistoryPanel();return;}
        if(comparing){ComparePanel(ui);return;}
        bool focus=compact && !Detector.Held;
        var safe=PatrolLayout.Safe;
        var layout=PatrolLayout.Current(624,showFeeds && !focus);
        bool previews=showFeeds && !focus && layout.FeedWidth>=84;
        Rect stage=layout.MainArea(safe,previews);
        Rect? overlay=null;
        if(Current<=View.Right)
        {
            if(focus) stage=new Rect(safe.x,safe.y+58,safe.width,safe.height-58);
            if(stage.width>=160 || focus)
            {
                PatrolUI.Fill(new Rect(0,0,Screen.width,Screen.height),new Color32(6,14,29,255));
                var rect=PatrolLayout.FitVideo(stage);
                Detector.Draw(rect,(int)Current);
                overlay=rect;
            }
        }
        if(replay.Bridge) replay.Bridge.DrawOperatorOverlay(overlay.HasValue?Feed((int)Current):observer,overlay);
        string state=Detector.Held?"等待重试":Detector.Saving?"停车留图":
            replay.Playing?"巡检中":Elapsed>=Duration?"已返回":Elapsed>0?"已暂停":"待出发";
        string motion=replay.Playing?(Detector.Running?"暂停并留图":"暂停"):Elapsed>=Duration?"再跑一次":Elapsed>0?"继续":"出发";
        bool enabled=GUI.enabled;
        if(focus)
        {
            ui.BeginFocus(replay.labelFont,safe);
            if(GUILayout.Button("返回操作台  Esc",GUILayout.Width(140))) FocusView(false);
            GUILayout.Label($"{views[(int)Current]}  ·  {Metres:F1} m   {state}",ui.Value);
            GUI.enabled=enabled && !Detector.Saving;
            if(GUILayout.Button(motion,ui.Primary,GUILayout.Width(100))) ToggleMotion();
            GUI.enabled=enabled;
            GUILayout.EndHorizontal();
            ui.End();
            return;
        }
        ui.Begin(layout,replay.labelFont,"小车巡检",state);
        GUILayout.BeginHorizontal();
        GUILayout.Label($"第 {replay.Day} 天   /   {Metres:F1} m",ui.Clock);
        GUILayout.Label($"{views[(int)Current]}   ·   今日已存 {Detector.Today} 处",ui.Value);
        GUILayout.EndHorizontal();
        GUILayout.BeginHorizontal();
        GUI.enabled=enabled && !Detector.Saving;
        if(GUILayout.Button(Page==Module.Drive?"返回病害回放":"返回行车控制")) Back();
        if(GUILayout.Button("放大画面")) FocusView(true);
        if(GUILayout.Button(motion,ui.Primary)) ToggleMotion();
        GUILayout.EndHorizontal();
        GUI.enabled=enabled;
        if(Detector.Held && GUILayout.Button("保持停车 · 处理故障后点击重试")) Detector.RetryHeld();
        if(Detector.Failure!=null) GUILayout.Label("检测异常，请到检测设置查看详情。",ui.Caption);
        else GUILayout.Label(Detector.Saving?Detector.Status:Detector.Performance,ui.Caption);
        int page=GUILayout.Toolbar((int)Page,tabs);
        if(page!=(int)Page) SelectModule((Module)page);
        GUI.enabled=enabled && !Detector.Saving;
        panelScroll=GUILayout.BeginScrollView(panelScroll);
        if(Page==Module.Drive) Drive(ui);
        else if(Page==Module.Detection) Detector.Controls();
        else Records(ui);
        GUILayout.EndScrollView();
        GUI.enabled=enabled;
        if(layout.Panel.height>345)
        {
            GUILayout.BeginHorizontal();
            GUILayout.Label(Page==Module.Drive?"Esc  返回病害回放":"Esc  回到行车控制",ui.Caption);
            GUILayout.Label(!Detector.Running?"检测关闭":Detector.Automatic?"自动停车已开":"手动停车",ui.Value);
            GUILayout.EndHorizontal();
        }
        ui.End();
        if(overlay.HasValue && overlay.Value.y-stage.y>=40*layout.Scale)
        {
            var image=overlay.Value;
            var bar=new Rect(image.x,image.y-39*layout.Scale,image.width,39*layout.Scale);
            PatrolUI.Fill(bar,new Color32(21,38,65,255));
            bar.xMin+=10;
            GUI.Label(bar,"主画面   /   "+views[(int)Current]+"镜头",ui.Caption);
            if(bar.width>240 && GUI.Button(new Rect(bar.xMax-128,bar.center.y-15,122,30),"返回跟随视角",ui.Primary))
                Switch(View.Follow);
        }
        if(!previews) return;
        for(int i=0;i<3;i++)
        {
            var rect=layout.Feed(i);
            ui.FeedHeader(rect,layout.Scale,i,views[i],Current==(View)i);
            Detector.Draw(rect,i);
            rect.yMin-=30*layout.Scale;
            if(GUI.Button(rect,GUIContent.none,GUIStyle.none))
            {
                Switch((View)i);
                if(stage.width<160) FocusView(true);
            }
        }
    }
    void OnDestroy()
    {
        foreach(var cam in cams) if(cam)
        {
            var rt=cam.targetTexture;
            cam.targetTexture=null;
            if(rt) {rt.Release();Destroy(rt);}
        }
        foreach(var rt in pair) if(rt) {rt.Release();Destroy(rt);}
        if(Cart) Destroy(Cart.gameObject);
    }
}
