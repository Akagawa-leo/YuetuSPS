using System;
using System.IO;
using System.Threading.Tasks;
using UnityEngine;
using Process = System.Diagnostics.Process;
using ProcessStartInfo = System.Diagnostics.ProcessStartInfo;

public sealed partial class PatrolDetection : MonoBehaviour
{
    [Serializable] public class Box
    {
        public string label,gate,wall;
        public float score;
        public int x,y,w,h;
        public Vector3 point;
    }
    [Serializable] public class FeedResult { public int channel; public Box[] boxes; }
    [Serializable] public class Result
    {
        public int frame;
        public float threshold,nms,ms;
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
        public string model="YOLOv8 best.onnx / crack",origin="top-left / xywh pixels";
        public Pose[] poses=new Pose[3];
        public Result result;
        [NonSerialized] public byte[][] rgb=new byte[3][];
    }
    const double Interval=0.5/InspectionRig.Speed;
    static readonly string[] Names={"Front","Left","Right"};
    ThreeDayReplay replay;
    InspectionRig rig;
    readonly Texture2D[] previews=new Texture2D[3];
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
    public Sample Latest {get;private set;}
    public string LastFolder {get;private set;}
    public bool Saving => stopping;
    public string Root => Path.GetFullPath(Path.Combine(Application.dataPath,Application.isBatchMode?
        (Array.IndexOf(Environment.GetCommandLineArgs(),"-checkUnified")>=0?"../LocalData/验证记录/Unified":
        Array.IndexOf(Environment.GetCommandLineArgs(),"-checkC08")>=0?
            (Array.IndexOf(Environment.GetCommandLineArgs(),"-faultTest")>=0?"../LocalData/验证记录/C08重试":"../LocalData/验证记录/C08"):
        Array.IndexOf(Environment.GetCommandLineArgs(),"-checkC07")>=0?"../LocalData/验证记录/C07":
        Array.IndexOf(Environment.GetCommandLineArgs(),"-checkC06")>=0?"../LocalData/验证记录/C06":
        Array.IndexOf(Environment.GetCommandLineArgs(),"-faultTest")>=0?"../LocalData/验证记录/C05重试":
        Array.IndexOf(Environment.GetCommandLineArgs(),"-checkC05")>=0?"../LocalData/验证记录/C05":"../LocalData/验证记录/C04"):"../LocalData/检测记录"));
    void Awake()
    {
        replay=GetComponent<ThreeDayReplay>();
        rig=GetComponent<InspectionRig>();
        Announcements=new AnnouncementBus(Root);
        scratch=Buffer();
        for(int i=0;i<3;i++) previews[i]=Buffer();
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
        Failure=null; notice=""; Latest=null;
        try
        {
            var folder=Path.GetFullPath(Path.Combine(Application.dataPath,"../Detection"));
            var python=ResolvePython(folder);
            if(string.IsNullOrEmpty(python)||!File.Exists(Path.Combine(folder,"best.onnx"))||!File.Exists(Path.Combine(folder,"yolo_worker.py")))
                throw new FileNotFoundException("缺少 Python 环境（请配置 .venv 或 YUETU_PYTHON）或 Detection/best.onnx");
            var start=new ProcessStartInfo(python,"-B -u yolo_worker.py"){
                WorkingDirectory=folder,UseShellExecute=false,CreateNoWindow=true,
                RedirectStandardInput=true,RedirectStandardOutput=true,RedirectStandardError=true
            };
            worker=new Process {StartInfo=start};
            worker.ErrorDataReceived+=(s,e)=>{if(!string.IsNullOrEmpty(e.Data)) Debug.LogWarning("YOLO: "+e.Data);};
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
        if(pending!=null) pending.frame=-1;
    }
    // Limit motion to the next sampling point while an inference batch is outstanding.
    public double Limit(double current,double target)
    {
        if(!Running) return target;
        if(stopping) return current;
        var last=pending??Latest;
        if(last==null || last.frame<0) return current;
        return Math.Max(current,Math.Min(target,last.seconds+Interval));
    }
    void Submit()
    {
        var sample=new Sample {frame=++serial,unityFrame=Time.frameCount,seconds=replay.Seconds,
            day=replay.Day,metres=rig.Metres,returning=rig.Returning,capturedAt=Time.realtimeSinceStartupAsDouble};
        var active=RenderTexture.active;
        try
        {
            for(int i=0;i<3;i++)
            {
                var cam=rig.Feed(i);
                sample.poses[i]=new Pose {camera=Names[i],position=cam.transform.position,
                    rotation=cam.transform.rotation,projection=cam.projectionMatrix};
                cam.Render();
                RenderTexture.active=cam.targetTexture;
                scratch.ReadPixels(new Rect(0,0,960,540),0,0,false);
                sample.rgb[i]=scratch.GetRawTextureData();
            }
        }
        finally { RenderTexture.active=active; }
        pending=sample;
        started=Time.realtimeSinceStartupAsDouble;
        var p=worker;
        int frame=serial;
        job=Task.Run(()=>{
            var input=p.StandardInput.BaseStream;
            input.Write(BitConverter.GetBytes(frame),0,4);
            foreach(var rgb in sample.rgb) input.Write(rgb,0,rgb.Length);
            input.Flush();
            return p.StandardOutput.ReadLine()??throw new IOException("YOLO worker closed");
        });
    }
    void LateUpdate()
    {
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
                        foreach(var box in result.feeds[i].boxes) PatrolWall.Classify(pending,i,box);
                        previews[i].LoadRawTextureData(pending.rgb[i]);
                        previews[i].Apply(false);
                    }
                    pending.result=result;
                    pending.detectedAt=Time.realtimeSinceStartupAsDouble;
                    Latest=pending;
                    detectionRetried=false;
                    pending=null;
                    Classified?.Invoke(Latest);
                    if(stopping){FinishCheck(Latest);return;}
                    if(arriving && Latest.seconds==replay.Seconds) FinishPatrolTask();
                }
                pending=null;
            }
            if(!rig.Active) return;
            if(!stopping && Latest!=null) Evaluate(Latest);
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
    public void Controls()
    {
        StopPanel();
        GUILayout.BeginHorizontal();
        if(GUILayout.Button(Running?"关闭 YOLO":"开启 YOLO"))
        { if(Running) End();else Begin(); }
        Boxes=GUILayout.Toggle(Boxes,"候选框");
        if(Running && GUILayout.Button("停车留图")) StopAndSave();
        GUILayout.EndHorizontal();
        if(Failure!=null) GUILayout.Label(Failure);
        else if(!Running) GUILayout.Label("检测已关闭");
        else if(Latest==null) GUILayout.Label("正在读取三路画面…");
        else
        {
            var r=Latest.result;
            GUILayout.Label($"裂缝候选  前 {r.feeds[0].boxes.Length}  左 {r.feeds[1].boxes.Length}  右 {r.feeds[2].boxes.Length}   ·   {r.ms:F0} ms");
            GUILayout.Label(stopping || (notice!="" && !replay.Playing)?notice:$"检测帧 #{r.frame}    {Latest.metres:F2} m    阈值 {r.threshold:F2}");
        }
    }
    public void Draw(Rect rect,int i)
    {
        if(!Running || Latest==null) {GUI.DrawTexture(rect,rig.Feed(i).targetTexture);return;}
        GUI.DrawTexture(rect,previews[i]);
        if(!Boxes) return;
        var old=GUI.color;
        GUI.color=new Color(1,.78f,.12f);
        foreach(var box in Latest.result.feeds[i].boxes)
        {
            GUI.color=box.gate=="wall"?new Color(1,.78f,.12f):new Color(.65f,.74f,.8f,.65f);
            float x=rect.x+box.x*rect.width/960,y=rect.y+box.y*rect.height/540;
            float w=box.w*rect.width/960,h=box.h*rect.height/540;
            GUI.DrawTexture(new Rect(x,y,w,2),Texture2D.whiteTexture);
            GUI.DrawTexture(new Rect(x,y+h-2,w,2),Texture2D.whiteTexture);
            GUI.DrawTexture(new Rect(x,y,2,h),Texture2D.whiteTexture);
            GUI.DrawTexture(new Rect(x+w-2,y,2,h),Texture2D.whiteTexture);
            GUI.Label(new Rect(Mathf.Min(x,rect.xMax-44),Mathf.Max(y-19,rect.y),44,21),box.score.ToString("F2"));
        }
        GUI.color=old;
    }
    void OnDisable()=>End();
    void OnDestroy()
    {
        CloseHistory();
        if(scratch) Destroy(scratch);
        foreach(var t in previews) if(t) Destroy(t);
    }
}
