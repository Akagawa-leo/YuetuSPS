using System;
using System.IO;
using System.Threading.Tasks;
using UnityEngine;
using Process = System.Diagnostics.Process;
using ProcessStartInfo = System.Diagnostics.ProcessStartInfo;

public sealed partial class PatrolDetection : MonoBehaviour
{
    public static bool Joint => Array.IndexOf(Environment.GetCommandLineArgs(),"-jointV2")>=0;
    public static bool Calibrated => Joint || Array.IndexOf(Environment.GetCommandLineArgs(),"-ttdModel")>=0;
    [Serializable] public class Box
    {
        public string label,gate,wall,method,support;
        public string visibleBits;
        public bool cropEdge;
        public string status,reason;
        public float score;
        public int x,y,w,h,changePx,confirmFrames;
        public Vector3 point;
    }
    [Serializable] public class FeedResult
    {
        public int channel,tiles,regShift;
        public bool cached,registered;
        public float regError;
        public string camera,sample,regStatus;
        public Box[] boxes;
    }
    [Serializable] public class Result
    {
        public int frame;
        public float threshold,nms,ms;
        public string device;
        public FeedResult[] feeds;
    }
    [Serializable] public class Pose
    {
        public string camera;
        public Vector3 position;
        public Quaternion rotation;
        public Matrix4x4 projection;
    }
    [Serializable] public class Sample
    {
        public int frame,unityFrame,day,width=960,height=540;
        public double seconds;
        public double capturedAt,detectedAt;
        public float metres;
        public bool returning;
        public string model=Joint?"Perception V1 + YOLO + V2 strict + TTD sim":Calibrated?"YOLOv8 + TTD Unity transfer":"YOLOv8 best.onnx + side-view fine-line/stain rules",origin="top-left / xywh pixels";
        public Pose[] poses=new Pose[3];
        public Result result;
        [NonSerialized] public byte[][] rgb=new byte[3][];
    }
    const double Interval=0.5/InspectionRig.Speed;
    static readonly string[] Names={"Front","Left","Right"};
    ThreeDayReplay replay;
    InspectionRig rig;

    Texture2D scratch;
    Process worker;
    Task<string> job;
    Sample pending,trigger;
    int serial;
    double started,stopSecond;
    bool stopping;
    string notice="";
    public string Failure {get;private set;}
    public bool Running {get;private set;}
    public bool Boxes=true;
    public bool DebugCandidates=false;
    public Sample Latest {get;private set;}
    public string LastFolder {get;private set;}
    public bool Saving => stopping;
    readonly PatrolConfirmation confirmation = new PatrolConfirmation();
    static string CustomRootArg()
    {
        var args=Environment.GetCommandLineArgs();
        int idx=Array.IndexOf(args,"-patrolRoot");
        return idx>=0 && idx+1<args.Length ? args[idx+1] : null;
    }
    public string Root => !string.IsNullOrEmpty(CustomRootArg()) ? Path.GetFullPath(CustomRootArg()) :
        Path.GetFullPath(Path.Combine(Application.dataPath,
        Array.IndexOf(Environment.GetCommandLineArgs(),"-perfValidation")>=0?"../LocalData/Perf/验证记录/"+RandomMonth.Key:
        Array.IndexOf(Environment.GetCommandLineArgs(),"-perfReview")>=0?"../LocalData/Perf/Review":Application.isBatchMode?
        (RandomMonth.Active?"../LocalData/验证记录/"+RandomMonth.Key:ThreeDayReplay.Long?"../LocalData/验证记录/Long30":Joint?"../LocalData/验证记录/JointV2":
        Calibrated && ThreeDayReplay.Soak?"../LocalData/验证记录/TTD30v2":
        Calibrated?"../LocalData/验证记录/TTD巡检":
        Array.IndexOf(Environment.GetCommandLineArgs(),"-rebuildReports")>=0?"../LocalData/验证记录/History":
        ThreeDayReplay.Soak?"../LocalData/验证记录/Standard30":
        Array.IndexOf(Environment.GetCommandLineArgs(),"-checkUnified")>=0?"../LocalData/验证记录/Unified":
        Array.IndexOf(Environment.GetCommandLineArgs(),"-checkC08")>=0?
            (Array.IndexOf(Environment.GetCommandLineArgs(),"-faultTest")>=0?"../LocalData/验证记录/C08重试":"../LocalData/验证记录/C08"):
        Array.IndexOf(Environment.GetCommandLineArgs(),"-checkC07")>=0?"../LocalData/验证记录/C07":
        Array.IndexOf(Environment.GetCommandLineArgs(),"-checkC06")>=0?"../LocalData/验证记录/C06":
        Array.IndexOf(Environment.GetCommandLineArgs(),"-faultTest")>=0?"../LocalData/验证记录/C05重试":
        Array.IndexOf(Environment.GetCommandLineArgs(),"-checkC05")>=0?"../LocalData/验证记录/C05":"../LocalData/验证记录/C04"):
        RandomMonth.Active?"../LocalData/随机巡检/"+RandomMonth.Key:ThreeDayReplay.Long?"../LocalData/30天动态联合记录":Joint?"../LocalData/联合感知记录":Calibrated?"../LocalData/标定版检测记录":"../LocalData/检测记录"));
    void Awake()
    {
        replay=GetComponent<ThreeDayReplay>();
        rig=GetComponent<InspectionRig>();
        Announcements=new AnnouncementBus(Root);
        scratch=Buffer();

    }
    static Texture2D Buffer()=>new Texture2D(960,540,TextureFormat.RGB24,false);
    static string ResolvePython(string folder)
    {
        var env=Environment.GetEnvironmentVariable("YUETU_PYTHON");
        if(!string.IsNullOrEmpty(env)&&File.Exists(env)) return env;
        string[] rels={
            "../.venv/Scripts/python.exe","../.venv/bin/python",
            "../../.venv/Scripts/python.exe","../../.venv/bin/python",
            "../../../.venv/Scripts/python.exe","../../../.venv/bin/python"
        };
        foreach(var rel in rels)
        {
            var candidate=Path.GetFullPath(Path.Combine(folder,rel));
            if(File.Exists(candidate)) return candidate;
        }
        var pathEnv=Environment.GetEnvironmentVariable("PATH")??"";
        bool win=Application.platform==RuntimePlatform.WindowsEditor||Application.platform==RuntimePlatform.WindowsPlayer;
        string[] names=win?new[]{"python.exe","python3.exe"}:new[]{"python3","python"};
        foreach(var dir in pathEnv.Split(Path.PathSeparator))
        {
            var trimmed=dir.Trim().Trim('"');
            if(string.IsNullOrEmpty(trimmed)) continue;
            foreach(var name in names)
            {
                try
                {
                    var candidate=Path.Combine(trimmed,name);
                    if(File.Exists(candidate)) return candidate;
                }
                catch {}
            }
        }
        return null;
    }
    public void Begin()
    {
        if(Running) return;
        Failure=null; notice=""; Latest=null; cost=0;
        confirmation.Clear();
        try
        {
            var folder=Path.GetFullPath(Path.Combine(Application.dataPath,"../Detection"));
            var python=ResolvePython(folder);
            if(string.IsNullOrEmpty(python)||!File.Exists(Path.Combine(folder,"best.onnx"))||!File.Exists(Path.Combine(folder,"yolo_worker.py")))
                throw new FileNotFoundException("缺少 Python 环境（请配置 .venv 或 YUETU_PYTHON）或 Detection/best.onnx");
            // D01: Unified reference library loading across interactive, batch, fixed, and random entrypoints.
            bool disableRef=Array.IndexOf(Environment.GetCommandLineArgs(),"-noWallReference")>=0;
            string args=Joint?" --joint":Calibrated?" --ttd":"";
            if(Joint && (ThreeDayReplay.Long || (replay && replay.UsesLongCurve))) args+=" --memo";
            if(Joint && !disableRef && ReferenceReady(folder))
                args+=" --wall-reference";
            var start=new ProcessStartInfo(python,"-B -u yolo_worker.py"+args){
                WorkingDirectory=folder,UseShellExecute=false,CreateNoWindow=true,
                RedirectStandardInput=true,RedirectStandardOutput=true,RedirectStandardError=true
            };
            worker=new Process {StartInfo=start};
            worker.ErrorDataReceived+=(s,e)=>{
                if(string.IsNullOrEmpty(e.Data))return;
                if(e.Data.StartsWith("PATROL_DEVICE")) Debug.Log("YOLO: "+e.Data);
                else Debug.LogWarning("YOLO: "+e.Data);
            };
            worker.Start();
            worker.BeginErrorReadLine();
            Running=true;
        }
        catch(Exception ex){if(stopping) StopError(ex); else Fail(ex);}
    }
    public void End()
    {
        CancelPatrolTask();
        stopping=false;phase=Phase.Idle;
        trigger=Latest=stationary=null;
        evidenceJob=null;
        confirmation.Clear();
        ReleaseWorker();
    }
    void ReleaseWorker()
    {
        bool pendingWrite=job!=null && !job.IsCompleted;
        Running=false;
        pending=null;
        if(job!=null) job.ContinueWith(t=>{var ignored=t.Exception;},TaskContinuationOptions.OnlyOnFaulted);
        job=null;
        var p=worker;worker=null;
        if(p==null) return;
        try { if(!p.HasExited) { if(pendingWrite) p.Kill(); else { p.StandardInput.BaseStream.Close(); if(!p.WaitForExit(120)) p.Kill(); } } }
        catch(Exception e) { Debug.LogWarning(e.Message); }
        finally { p.Dispose(); }
    }
    void Fail(Exception e)
    {
        if(taskRecord!=null && !detectionRetried)
        {
            detectionRetried=true;
            ReleaseWorker();
            Debug.LogWarning("C08 检测中断，重试一次 "+e.Message);
            Begin();
            return;
        }
        if(taskRecord!=null)
        {
            replay.Pause();
            TaskFailed("detection","检测失败，巡检已暂停。");
        }
        if(Automatic && rig.Active) replay.Pause();
        Debug.LogError("C04 "+e);
        End();Failure="检测失败，请检查 Console 后重试";
    }
    public void Invalidate()
    {
        Latest=null;
        confirmation.Clear();
        if(pending!=null) pending.frame=-1;
    }
    // Limit motion to the next sampling point while an inference batch is outstanding.
    public double Limit(double current,double target)
    {
        if(!Running) return target;
        if(stopping || (!Application.isBatchMode && Latest==null)) return current;
        var last=pending??Latest;
        if(last==null || last.frame<0) return current;
        // No catch-up jumps in interactive playback. Budget for the last complete
        // three-channel round trip, while keeping a hard 0.5 m sampling limit.
        if(!Application.isBatchMode && cost>0)
        {
            double budget=Interval/(cost*1.12);
            target=Math.Min(target,current+Time.unscaledDeltaTime*budget);
        }
        return Math.Max(current,Math.Min(target,last.seconds+Interval));
    }
    void Submit()
    {
        var sample=new Sample {frame=++serial,unityFrame=Time.frameCount,seconds=replay.Seconds,
            day=replay.Day,metres=rig.Metres,returning=rig.Returning,capturedAt=Time.realtimeSinceStartupAsDouble};
        var captured=CaptureFeeds(sample);
        pending=sample;
        started=Time.realtimeSinceStartupAsDouble;
        var p=worker;
        int frame=serial;
        job=Task.Run(async ()=>{
            await captured.ConfigureAwait(false);
            var input=p.StandardInput.BaseStream;
            input.Write(BitConverter.GetBytes(frame),0,4);
            foreach(var rgb in sample.rgb) input.Write(rgb,0,rgb.Length);
            input.Flush();
            return p.StandardOutput.ReadLine()??throw new IOException("YOLO worker closed");
        });
    }
    void LateUpdate()
    {
        TickFps();
        if(Held || (!Running && !stopping)) return;
        try
        {
            if(stopping && job==null){StopTick();return;}
            if(worker.HasExited) throw new IOException("YOLO process exited "+worker.ExitCode);
            if(job!=null)
            {
                if(!job.IsCompleted)
                {
                    if(Time.realtimeSinceStartupAsDouble-started>25) throw new TimeoutException("YOLO timeout");
                    return;
                }
                var result=JsonUtility.FromJson<Result>(job.GetAwaiter().GetResult());
                job=null;
                if(pending.frame>=0)
                {
                    if(result.frame!=pending.frame || result.feeds?.Length!=3) throw new IOException("Wrong batch");
                    for(int i=0;i<3;i++)
                    {
                        if(result.feeds[i].channel!=i || result.feeds[i].boxes==null) throw new IOException("Wrong channel");
                        var f=result.feeds[i];
                        if(Joint && (f.camera!=Names[i] || f.sample!=Names[i]+"-"+pending.frame || f.tiles!=1))
                            throw new IOException("Missing or mismatched V2 sample");
                    }
                    // D01/D02/D03/D04: Unified sample evaluation across interactive, batch, fixed, and random modes.
                    pending.result=result;
                    PatrolWall.EvaluateSample(pending,confirmation,stopping);
                    if(Joint && Application.isBatchMode) Debug.Log("JOINT_FRAME "+JsonUtility.ToJson(result));
                    pending.detectedAt=Time.realtimeSinceStartupAsDouble;
                    // Skip cold model loading and intentional stationary rechecks.
                    if(Latest!=null && !stopping)
                    {
                        double duration=Math.Min(2,pending.detectedAt-pending.capturedAt);
                        cost=cost==0?duration:cost*.72+duration*.28;
                    }
                    Latest=pending;
                    detectionRetried=false;
                    pending=null;
                    Classified?.Invoke(Latest);
                    if(stopping){FinishCheck(Latest);return;}
                    if(arriving && Latest.seconds==replay.Seconds) FinishPatrolTask();
                }
                pending=null;
            }
            if(!rig.Active || rig.Comparing) return;
            // Brake on a sampling boundary, just like the deterministic batch route.
            // Inference finishing early must not shift all future sampling positions.
            if(!stopping && Latest!=null && (Application.isBatchMode ||
                replay.Seconds-Latest.seconds>=Interval-.000002)) Evaluate(Latest);
            if(stopping) return;
            if(Latest==null || replay.Seconds-Latest.seconds>=Interval-.000002 ||
               (!replay.Playing && Math.Abs(replay.Seconds-Latest.seconds)>.000002)) Submit();
        }
        catch(Exception ex){if(stopping) StopError(ex);else Fail(ex);}
    }
    public void StopAndSave()
    {
        if(!Running || stopping || !rig.Active) return;
        Request(false,Latest,new System.Collections.Generic.List<WallLedger.Hit>());
    }
    void Save(string dir,string name,Sample s)
    {
        for(int i=0;i<3;i++)
        {
            scratch.LoadRawTextureData(s.rgb[i]);scratch.Apply(false);
            File.WriteAllBytes(Path.Combine(dir,name+"-"+Names[i]+".png"),scratch.EncodeToPNG());
        }
        File.WriteAllText(Path.Combine(dir,name+".json"),JsonUtility.ToJson(s,true));
    }
    static string FormatRegStatus(FeedResult left, FeedResult right)
    {
        string Label(FeedResult f) => f == null ? "无" :
            f.regStatus == "registered_change" ? "有变化" :
            f.regStatus == "registered_clean" ? "干净" :
            f.regStatus == "registration_failed" ? "配准失败" : "无参考";
        return $"空墙配准  左:{Label(left)}  右:{Label(right)}";
    }
    public void Controls()
    {
        var ui=replay.Interface;
        GUILayout.BeginVertical(ui.Card);
        ui.Section("01   三路识别");
        GUILayout.Label("YOLO 同步分析前、左、右镜头。关闭后只显示画面。",ui.Caption);
        if(GUILayout.Button(Running?"关闭 YOLO 检测":"开启 YOLO 检测",Running?GUI.skin.button:ui.Primary))
        { if(Running) End();else Begin(); }
        bool enabled=GUI.enabled;
        GUI.enabled=enabled && Running;
        StopPanel();
        GUILayout.Label("自动停车只对当天新确认的目标生效。",ui.Caption);
        if(GUILayout.Button("立即停车并保存三路照片")) StopAndSave();
        GUI.enabled=enabled;
        GUILayout.EndVertical();
        GUILayout.BeginVertical(ui.Card);
        ui.Section("02   画面显示   /   不影响停车判断");
        Boxes=GUILayout.Toggle(Boxes,"在画面上标出已确认目标（黄框）");
        GUI.enabled=enabled && Boxes;
        DebugCandidates=GUILayout.Toggle(DebugCandidates,"调试显示：待确认蓝框、已排除灰框");
        GUI.enabled=enabled;
        if(replay.Bridge)
            replay.Bridge.ShowAnnotations=GUILayout.Toggle(replay.Bridge.ShowAnnotations,"显示仿真病害位置（仅供人工核对）");
        GUILayout.EndVertical();
        ui.Section("03   本帧识别结果");
        if(Failure!=null) GUILayout.Label(Failure);
        else if(!Running) GUILayout.Label("检测已关闭");
        else if(Latest==null) GUILayout.Label("正在读取三路画面…");
        else
        {
            var r=Latest.result;
            int confirmedCount=0,pendingCount=0,excludedCount=0;
            foreach(var fd in r.feeds) if(fd?.boxes!=null) foreach(var b in fd.boxes)
            {
                if(b.status==PatrolWall.StatusConfirmed) confirmedCount++;
                else if(b.status==PatrolWall.StatusPending) pendingCount++;
                else excludedCount++;
            }
            GUILayout.Label($"已确认 {confirmedCount}  待复核 {pendingCount}  已排除 {excludedCount}   ·   {r.ms:F0} ms");
            GUILayout.Label(FormatRegStatus(r.feeds[1],r.feeds[2]));
            GUILayout.Label(stopping || (notice!="" && !replay.Playing)?notice:
                $"帧 #{r.frame}   {Latest.metres:F2} m   YOLO {r.threshold:F2}"+(Joint?" + V2 复核 + TTD":Calibrated?" + TTD 分割":""));
        }
    }
    public void Draw(Rect rect,int i)
    {
        var cam=rig.Feed(i);
        GUI.DrawTexture(rect,cam.targetTexture);
        if(!Running || Latest==null || !Boxes) return;
        // D05: Never display stale boxes across day switch, rewind/seek, or expired pause timestamps.
        if(Latest.day!=replay.Day || Math.Abs(Latest.seconds-replay.Seconds)>Interval+0.05) return;
        var pose=Latest.poses[i];
        bool moved=(cam.transform.position-pose.position).sqrMagnitude>.000001f;
        if(moved && (cam.transform.position-pose.position).sqrMagnitude>4f) return;
        var old=GUI.color;
        foreach(var box in Latest.result.feeds[i].boxes)
        {
            bool isConfirmed=box.status==PatrolWall.StatusConfirmed || (string.IsNullOrEmpty(box.status) && box.gate=="wall");
            bool isPending=box.status==PatrolWall.StatusPending || (string.IsNullOrEmpty(box.status) && box.gate=="weak");
            // D05: Default view highlights confirmed targets only; raw pending/excluded candidates visible in debug mode.
            if(!isConfirmed && !DebugCandidates) continue;
            GUI.color=isConfirmed?new Color(1f,.78f,.12f,1f):
                isPending?new Color(.32f,.82f,.98f,.78f):new Color(.62f,.68f,.74f,.45f);
            float x=rect.x+box.x*rect.width/960,y=rect.y+box.y*rect.height/540;
            float w=box.w*rect.width/960,h=box.h*rect.height/540;
            // Project the measured wall point, keeping evidence in capture coordinates.
            if(moved)
            {
                if(box.point==Vector3.zero)continue;
                var uv=cam.WorldToViewportPoint(box.point);
                if(uv.z<=0)continue;
                x=rect.x+uv.x*rect.width-w*.5f;
                y=rect.y+(1-uv.y)*rect.height-h*.5f;
                if(x<rect.x || x+w>rect.xMax || y<rect.y || y+h>rect.yMax)continue;
            }
            float thickness=isConfirmed?2f:1.5f;
            GUI.DrawTexture(new Rect(x,y,w,thickness),Texture2D.whiteTexture);
            GUI.DrawTexture(new Rect(x,y+h-thickness,w,thickness),Texture2D.whiteTexture);
            GUI.DrawTexture(new Rect(x,y,thickness,h),Texture2D.whiteTexture);
            GUI.DrawTexture(new Rect(x+w-thickness,y,thickness,h),Texture2D.whiteTexture);
            string kind=box.label=="seepage"?"疑似渗水":box.method=="fine-line"?"细线":"裂缝";
            if(box.method=="ttd-sim") kind="TTD "+kind;
            if(box.method=="v2-strict") kind="V2 "+kind;
            string tag=isConfirmed?"":isPending?" [待复核]":" [已排除]";
            GUI.Label(new Rect(Mathf.Min(x,rect.xMax-145),Mathf.Max(y-19,rect.y),145,21),kind+" "+box.score.ToString("F2")+tag);
        }
        GUI.color=old;
    }
    void OnDisable()=>End();
    void OnDestroy()
    {
        CloseHistory();
        if(scratch) Destroy(scratch);

    }
}
