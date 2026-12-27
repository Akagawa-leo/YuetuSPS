using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using System.Threading.Tasks;
using UnityEngine;

public interface IAnnouncementSink
{
    // Called on a worker thread. Device adapters must not call Unity scene APIs.
    void Publish(Announcement message);
}

[Serializable]
public sealed class Announcement
{
    public string eventId, taskId, type, text;
    public int day;
    [NonSerialized] public int? mileageM;

    public string ToJson()
    {
        string json=JsonUtility.ToJson(this);
        return mileageM.HasValue ? json.Substring(0,json.Length-1)+",\"mileageM\":"+mileageM.Value+"}" : json;
    }
}

public sealed class LocalAnnouncementSink : IAnnouncementSink
{
    readonly string folder;
    public LocalAnnouncementSink(string root) { folder=Path.Combine(root,"announcements"); }
    public void Publish(Announcement message)
    {
        Directory.CreateDirectory(folder);
        File.AppendAllText(Path.Combine(folder,message.taskId+".jsonl"),
            message.ToJson()+"\n",new UTF8Encoding(false));
    }
}

// The local log and the optional device have separate ordered queues.
public sealed class AnnouncementBus
{
    readonly HashSet<string> sent=new HashSet<string>();
    readonly LocalAnnouncementSink log;
    Task local=Task.CompletedTask, remote=Task.CompletedTask;
    int pending;
    public IAnnouncementSink Device {get;set;}
    public Task Logged => local;
    public AnnouncementBus(string root) { log=new LocalAnnouncementSink(root); }

    public void Send(Announcement message)
    {
        if(!sent.Add(message.eventId)) return;
        local=local.ContinueWith(_=>Deliver(log,message),TaskScheduler.Default);
        var sink=Device;
        if(sink==null || System.Threading.Volatile.Read(ref pending)>=32) return;
        var copy=new Announcement{eventId=message.eventId,taskId=message.taskId,day=message.day,
            type=message.type,text=message.text,mileageM=message.mileageM};
        System.Threading.Interlocked.Increment(ref pending);
        remote=remote.ContinueWith(_=>{
            try { Deliver(sink,copy); }
            finally { System.Threading.Interlocked.Decrement(ref pending); }
        },TaskScheduler.Default);
    }
    static void Deliver(IAnnouncementSink sink,Announcement message)
    {
        try { sink.Publish(message); }
        catch(Exception e) { Debug.LogWarning("C08 "+message.eventId+" "+e.Message); }
    }
}

[Serializable]
public sealed class PatrolTaskRecord
{
    public string taskId,experiment;
    public bool targetsRecorded, crackLabVisible;
    public int day,confirmed;
    public List<string> stops=new List<string>();

    public Announcement Event(string suffix,string type,string text,int? metres=null)
    {
        return new Announcement{eventId=taskId+"-"+suffix,taskId=taskId,day=day,
            type=type,text=text,mileageM=metres};
    }
    public Announcement Confirm(PatrolDetection.StopRecord stop)
    {
        if(!stop.automatic || stop.savedAt<=0 || stops.Contains(stop.id)) return null;
        stops.Add(stop.id);
        var items=stop.observations.FindAll(h=>h.confirmed);
        if(items.Count==0) return null;
        confirmed+=items.Count;
        var box=items[0].box;
        string side=box.wall=="right"?"右侧":box.wall=="left"?"左侧":"顶部";
        string kind=box.label=="crack"?"裂缝":box.label=="seepage"?"渗水":box.label=="leak"?"漏水":"病害";
        int m=Mathf.RoundToInt(box.point.z);
        if(items.Count==1)
            return Event(stop.id+"-confirmed","fault_confirmed",$"隧道{side} {m} 米处发现{kind}，已记录。",m);
        return Event(stop.id+"-confirmed","fault_confirmed",$"本次停车确认 {items.Count} 处病害，已记录。");
    }
}
