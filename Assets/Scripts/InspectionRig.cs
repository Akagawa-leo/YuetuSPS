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
    public AgvWheelLink Wheels { get; private set; }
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
    bool showFeeds=true, compact;
    public bool ShowFeeds { get=>showFeeds; set=>showFeeds=value; }
    Vector3 savedPosition;
    Quaternion savedRotation;
    readonly RenderTexture[] pair = new RenderTexture[2];
    bool comparing;
    float comparedAt;
    Texture2D alertPhoto;
    string shownHit,shownStop;
    int alertIndex;

    void Awake()
    {
        replay = GetComponent<ThreeDayReplay>();
        Detector=gameObject.AddComponent<PatrolDetection>();
        Wheels=gameObject.AddComponent<AgvWheelLink>();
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
        Active=true;
        Detector.PrepareSession();
        replay.Pause();
        if(!Scheduled || Elapsed>=Duration) replay.Seek(replay.Departure);
        if(!Application.isBatchMode) Detector.Begin();
        Aim();
    }
    public void Leave()
    {
        if(!Active || Detector.Saving) return;
        replay.Pause();
        Wheels.Disconnect();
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
    void AlertPanel()
    {
        var stop=Detector.ActiveAlert;
        int count=stop.observations.Count;
        if(shownStop!=stop.id) { shownStop=stop.id; alertIndex=0; }
        var hit=stop.observations[alertIndex];
        var box=hit.box;
        var sample=Detector.AlertFrame(hit);
        if(!alertPhoto) alertPhoto=new Texture2D(sample.width,sample.height,TextureFormat.RGB24,false);
        if(shownHit!=hit.id)
        {
            alertPhoto.LoadRawTextureData(sample.rgb[hit.channel]);
            alertPhoto.Apply(false);
            shownHit=hit.id;
        }
        string kind=PatrolArchive.Group(box.label)=="water"?"渗水":box.label=="crack"?"裂缝":"病害";
        string wall=box.wall=="left"?"左墙":box.wall=="right"?"右墙":"顶部";
        var color=GUI.color;
        GUI.color=new Color(.74f,.12f,.07f,.98f);
        GUI.DrawTexture(new Rect(0,0,336,36),Texture2D.whiteTexture);
        GUI.color=color;
        GUILayout.Label($"  巡检预警    疑似{kind}    ·    {wall} {box.point.z:F1} m",GUILayout.Height(32));
        GUILayout.BeginHorizontal();
        GUILayout.Label($"{views[hit.channel]}镜头   #{sample.frame}    目标 {alertIndex+1}/{count}");
        if(count>1 && GUILayout.Button("下一处")) alertIndex=(alertIndex+1)%count;
        GUILayout.EndHorizontal();
        Rect image=GUILayoutUtility.GetRect(320,180);
        GUI.DrawTexture(image,alertPhoto);
        float sx=image.width/sample.width, sy=image.height/sample.height;
        float x=image.x+box.x*sx, y=image.y+box.y*sy, w=box.w*sx, h=box.h*sy;
        GUI.color=new Color(1,.72f,.1f);
        GUI.DrawTexture(new Rect(x,y,w,2),Texture2D.whiteTexture);
        GUI.DrawTexture(new Rect(x,y+h-2,w,2),Texture2D.whiteTexture);
        GUI.DrawTexture(new Rect(x,y,2,h),Texture2D.whiteTexture);
        GUI.DrawTexture(new Rect(x+w-2,y,2,h),Texture2D.whiteTexture);
        GUI.color=color;
        GUILayout.Label($"已停车  {stop.stationaryMetres:F1} m    ·    {Detector.Status}");
        int selected=GUILayout.Toolbar((int)Current,views);
        if(selected!=(int)Current) Switch((View)selected);
        if(Detector.Held && GUILayout.Button("处理故障后重试",GUILayout.Height(36))) Detector.RetryHeld();
    }
    public void Panel()
    {
        if(replay.Bridge && replay.Bridge.ViewingArchiveComparison) return;
        if(Detector.ViewingArchive){Detector.HistoryPanel();return;}
        if(comparing)
        {
            float width=Mathf.Min((Screen.width-48)*.5f,(Screen.height-140)*16/9f);
            float x=Screen.width*.5f-width-6, y=Screen.height*.5f-width*9/32;
            GUI.Box(new Rect(x-9,y-55,width*2+30,width*9/16+115),
                $"同里程仿真对比   /   {comparedAt:F1} m   ·   {views[compareChannel]}镜头   ·   非检测记录");
            for(int i=0;i<2;i++)
            {
                float left=x+(width+12)*i;
                GUI.Label(new Rect(left,y-25,width,25),"第 "+(i+2)+" 天");
                GUI.DrawTexture(new Rect(left,y,width,width*9/16),pair[i]);
            }
            if(GUI.Button(new Rect(Screen.width/2-80,y+width*9/16+12,160,30),"返回巡检")) comparing=false;
            return;
        }
        if(Current<=View.Right && Detector.Running && Detector.Boxes && Detector.Latest!=null)
        {
            float width=Mathf.Min(Screen.width,Screen.height*16f/9f);
            float height=width*9/16;
            var old=GUI.color;
            GUI.color=Color.black;
            GUI.DrawTexture(new Rect(0,0,Screen.width,Screen.height),Texture2D.whiteTexture);
            GUI.color=old;
            Detector.Draw(new Rect((Screen.width-width)/2,(Screen.height-height)/2,width,height),(int)Current);
        }
        if(replay.Bridge) replay.Bridge.DrawOperatorOverlay(observer);
        float scale=Mathf.Clamp(Mathf.Min(Screen.width/980f,Screen.height/510f),.62f,1f);
        var originalMatrix=GUI.matrix;
        GUI.matrix=Matrix4x4.Scale(new Vector3(scale,scale,1));
        GUILayout.BeginArea(new Rect(10,10,336,compact && !Detector.Saving?65:465),GUI.skin.box);
        if(Detector.ActiveAlert!=null) AlertPanel();
        else PatrolControls();
        GUILayout.EndArea();
        GUI.matrix=originalMatrix;
        if(showFeeds) DrawFeeds();
        Wheels.Panel();
    }
    void PatrolControls()
    {
        bool previousEnabled=GUI.enabled;
        if(Detector.Held && GUILayout.Button("保持停车 · 处理故障后点击重试")) Detector.RetryHeld();
        GUI.enabled=!Detector.Saving;
        GUILayout.BeginHorizontal();
        GUILayout.Label($"巡检  /  第 {replay.Day} 天   ·   {Metres:F1} m   ·   {views[(int)Current]}");
        if(GUILayout.Button(compact?"展开":"收起",GUILayout.Width(54))) compact=!compact;
        GUILayout.EndHorizontal();
        GUILayout.BeginHorizontal();
        if(GUILayout.Button("退出巡检")) Leave();
        if(ThreeDayReplay.Long && GUILayout.Button("前一天")) { Detector.CancelPatrolTask(); replay.Seek(Math.Max(1,replay.Day-2)*ReplayGrowth.Day); }
        if(ThreeDayReplay.Long && GUILayout.Button("后一天")) { Detector.CancelPatrolTask(); replay.Seek(Math.Min(29,replay.Day)*ReplayGrowth.Day); }
        if(!ThreeDayReplay.Long && GUILayout.Button("第 2 天")) { Detector.CancelPatrolTask(); replay.Seek(ReplayGrowth.Day); }
        if(!ThreeDayReplay.Long && GUILayout.Button("第 3 天")) { Detector.CancelPatrolTask(); replay.Seek(2*ReplayGrowth.Day); }
        if(GUILayout.Button(replay.Playing?"暂停":Elapsed>=Duration?"再跑一次":"出发 / 继续"))
        {
            if(replay.Playing) { if(Detector.Running) Detector.StopAndSave(); else replay.Pause(); }
            else { if(Elapsed>=Duration) Scrub(0); replay.ResumePatrol(); }
        }
        GUILayout.EndHorizontal();
        var direction=Elapsed>=Duration?"已返回":Returning?"倒车返程":"去程";
        if(!compact || Detector.Saving)
        {
        GUILayout.Label($"{direction}    {Elapsed:F1} / {Duration} s    {(replay.Playing?Speed:0):F1} m/s    ·    单程 {Length} m");
        float cursor=GUILayout.HorizontalSlider(Elapsed,0,Duration);
        if(cursor!=Elapsed) Scrub(cursor);
        int selected=GUILayout.Toolbar((int)Current,views);
        if(selected!=(int)Current) Switch((View)selected);
        GUILayout.BeginHorizontal();
        rateIndex=GUILayout.Toolbar(rateIndex,rateNames);
        showFeeds=GUILayout.Toggle(showFeeds,"三路预览");
        GUILayout.EndHorizontal();
        GUILayout.BeginHorizontal();
        compareChannel=GUILayout.Toolbar(compareChannel,new[]{"前","左","右"});
        if(GUILayout.Button("仿真对比")) Compare(compareChannel);
        if(GUILayout.Button("历史档案")) Detector.OpenHistory();
        GUILayout.EndHorizontal();
        if(replay.Bridge)
        {
            GUILayout.BeginHorizontal();
            if(GUILayout.Button("档案双日对比(B)")) replay.Bridge.OpenArchiveComparison();
            if(GUILayout.Button("导出核验CSV(B)")) replay.Bridge.ExportInspectionReports();
            GUILayout.EndHorizontal();
            GUILayout.BeginHorizontal();
            replay.Bridge.ShowAnnotations=GUILayout.Toggle(replay.Bridge.ShowAnnotations,"辅助标注(A · 人眼专用)");
            Detector.VideoButton();
            GUILayout.EndHorizontal();
            if(!string.IsNullOrEmpty(replay.Bridge.LastReportStatus))
                GUILayout.Label(replay.Bridge.LastReportStatus);
        }
        Detector.Controls();
        }
        GUI.enabled=previousEnabled;
    }
    void DrawFeeds()
    {
        float w=Mathf.Min(280,Screen.width*.235f,Mathf.Max(0,Screen.height-106)*16/27);
        if(w<65) return;
        for(int i=0;i<3;i++)
        {
            float x=Screen.width-w-12,y=32+i*(w*9/16+33);
            GUI.Box(new Rect(x-2,y-24,w+4,w*9/16+26),views[i]+"镜头");
            var rect=new Rect(x,y,w,w*9/16);
            Detector.Draw(rect,i);
            if(GUI.Button(rect,GUIContent.none,GUIStyle.none)) Switch((View)i);
        }
    }
    void OnDestroy()
    {
        if(alertPhoto) Destroy(alertPhoto);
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
