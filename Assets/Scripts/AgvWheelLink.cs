using System;
using System.IO;
using System.Threading.Tasks;
using UnityEngine;
using Process = System.Diagnostics.Process;
using ProcessStartInfo = System.Diagnostics.ProcessStartInfo;

// The separate relay watches the Unity main-thread heartbeat even during an editor stall.
public sealed class AgvWheelLink : MonoBehaviour
{
    ThreeDayReplay replay;
    Process relay;
    Task<string> response;
    string command="stop", confirmed, fault;
    int sequence, confirmedStop=-1;
    double sent, heard;
    bool closing, closedSafely, confirming;
    static double Now => Time.realtimeSinceStartupAsDouble;
    static string Mode
    {
        get
        {
            var args=Environment.GetCommandLineArgs();
            if(Array.IndexOf(args,"-agvSim")>=0) return "sim";
            if(Array.IndexOf(args,"-agvMock")>=0) return "mock";
            if(Array.IndexOf(args,"-agvStand")>=0) return "stand";
            return "http";
        }
    }
    static readonly string LinkMode=Mode;
    static bool Mock => LinkMode=="sim" || LinkMode=="mock";
    static string LinkName => LinkMode=="sim"?"内置模拟车":LinkMode=="mock"?"模拟接口":
        LinkMode=="stand"?"架空实车":"实车后端";
    public bool Linked => relay!=null;
    public bool Ready => !closing && fault==null && (!Linked ||
        (command=="stop" && confirmed=="stop" && confirmedStop==sequence));
    public bool WaitingForStop => Linked && !closing && fault==null && !Ready;

    void Awake() { replay=GetComponent<ThreeDayReplay>(); }

    void Connect()
    {
        confirming=false;
        if(Linked || replay.Playing || Application.isBatchMode || !Application.isFocused) return;
        closedSafely=false;
        var folder=Path.GetFullPath(Path.Combine(Application.dataPath,"../tools"));
        try
        {
            var python=PatrolDetection.ResolvePython(folder);
            if(string.IsNullOrEmpty(python) || !File.Exists(Path.Combine(folder,"agv_link.py")))
                throw new FileNotFoundException("请检查 Python 和 tools/agv_link.py");
            var info=new ProcessStartInfo(python,"-B -u agv_link.py --mode "+LinkMode){
                WorkingDirectory=folder,UseShellExecute=false,CreateNoWindow=true,
                RedirectStandardInput=true,RedirectStandardOutput=true
            };
            relay=Process.Start(info);
            closing=false;
            fault=confirmed=null;
            command="stop";
            sequence=0;
            confirmedStop=-1;
            heard=Now;
            response=relay.StandardOutput.ReadLineAsync();
            Send();
        }
        catch(Exception e) { Fail(e.Message); }
    }

    void Send()
    {
        relay.StandardInput.WriteLine(sequence+" "+command);
        relay.StandardInput.Flush();
        sent=Now;
    }

    void SetCommand(string next)
    {
        if(!Linked || closing || next==command) return;
        command=next;
        sequence++;
        confirmed=null;
        try { Send(); }
        catch(Exception e) { Fail(e.Message); }
    }

    public void StopWheels() { SetCommand("stop"); }

    public bool AllowStep(int direction)
    {
        if(closing || fault!=null) return false;
        if(!Linked) return true;
        string next=direction>0?"forward":direction<0?"backward":"stop";
        if(command!=next && command!="stop") StopWheels();
        if(command=="stop" && !Ready) return false;
        SetCommand(next);
        return confirmed==next && next!="stop";
    }

    void ReadStatus(string line)
    {
        var parts=line.Split(' ');
        if(line=="closed stopped") { closedSafely=true; return; }
        if(parts[0]=="fault") { Fail(line); return; }
        if(parts.Length!=2 || !int.TryParse(parts[1],out int id))
            throw new IOException("联动响应无效");
        heard=Now;
        if(parts[0]=="stop" && id==sequence && command=="stop")
        {
            confirmedStop=id;
            confirmed="stop";
        }
        // The relay confirms a running state. A physical controller may omit direction.
        else if(parts[0]==command && command!="stop" && id==confirmedStop)
            confirmed=command;
    }

    void Update()
    {
        if(!Linked) return;
        try
        {
            while(response!=null && response.IsCompleted)
            {
                string line=response.GetAwaiter().GetResult();
                if(line==null)
                {
                    if(!closing || !closedSafely) Fail("联动进程退出，停车未确认");
                    relay.Dispose();
                    relay=null;
                    closing=false;
                    return;
                }
                ReadStatus(line);
                response=relay.StandardOutput.ReadLineAsync();
            }
            if(closing) return;
            if(Now-heard>1.5) { Fail("联动超时"); return; }
            if(Now-sent>=.1) Send();
        }
        catch(Exception e)
        {
            Fail(e.Message);
            relay?.Dispose();
            relay=null;
            closing=false;
        }
    }

    void Fail(string reason)
    {
        fault=reason;
        Debug.LogWarning("AGV "+reason);
        Disconnect();
    }

    public void Disconnect()
    {
        confirming=false;
        if(Linked && !closing)
        {
            closing=true;
            // EOF makes the relay drop pending movement and send stop before exiting.
            try { relay.StandardInput.Close(); }
            catch(Exception e) { Debug.LogWarning(e.Message); }
        }
        if(replay && replay.Rig && replay.Rig.Active) replay.Pause();
    }

    void Interrupt()
    {
        if(Linked && !closing) Fail("联动已中断");
    }
    void OnApplicationFocus(bool focused) { if(!focused) Interrupt(); }
    void OnApplicationPause(bool paused) { if(paused) Interrupt(); }
    void OnDisable() { Interrupt(); }

    public void Panel()
    {
        if(Application.isBatchMode) return;
        var rect=new Rect(Screen.width*.5f-106,10,212,62);
        if(Linked)
        {
            var state=closing?"正在停车":
                confirmed=="forward"?(Mock?"前进":"运行中（指令前进）"):
                confirmed=="backward"?(Mock?"后退":"运行中（指令后退）"):
                Ready?"已停车":"同步中";
            GUI.Box(rect,LinkName+" · "+state);
            if(!closing && GUI.Button(new Rect(rect.x+6,35,200,30),"停车并断开联动")) Fail("已手动断开");
        }
        else if(fault!=null)
        {
            GUI.Box(rect,closedSafely?"已停止联动":"联动异常，请核实实车停车");
            if(!replay.Rig.Detector.Saving && GUI.Button(new Rect(rect.x+6,35,200,30),"已核实停车，返回虚拟模式"))
                fault=null;
        }
        else if(!replay.Playing && !replay.Rig.Detector.Saving)
        {
            if(!confirming)
            {
                if(GUI.Button(new Rect(rect.x,10,212,30),"连接"+LinkName)) confirming=true;
            }
            else
            {
                GUI.Box(rect,Mock?"仅模拟，不连接实车":"确认车轮架空、实车可急停");
                if(LinkMode=="stand")
                    GUI.Box(new Rect(rect.x,74,212,26),"目标 "+Environment.GetEnvironmentVariable("YUETU_AGV_HOST"));
                if(GUI.Button(new Rect(rect.x+5,35,135,30),Mock?"连接并检查停车":"已架空，连接验停")) Connect();
                if(GUI.Button(new Rect(rect.x+144,35,63,30),"取消")) confirming=false;
            }
        }
        else confirming=false;
    }
}
