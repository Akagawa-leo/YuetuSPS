using System;
using System.IO;
using System.Threading;
using UnityEngine;

public static class AnnouncementCheck
{
    sealed class Disconnected : IAnnouncementSink
    {
        public int calls;
        public void Publish(Announcement message)
        {
            Interlocked.Increment(ref calls);
            throw new IOException("C08 simulated disconnected receiver");
        }
    }
    static Disconnected device;
    static bool Enabled => Array.IndexOf(Environment.GetCommandLineArgs(),"-checkC08")>=0;
    static void Check(bool ok,string name)
    {
        if(!ok) throw new Exception("C08 FAIL "+name);
        Debug.Log("C08 PASS "+name);
    }
    public static void Begin(PatrolDetection ai)
    {
        if(!Enabled) return;
        Check(ai.Announcements.Device==null && ai.Announcements.Logged.IsCompleted,"default silent");
        ai.OpenHistory();ai.CloseHistory();
        Check(ai.Announcements.Logged==System.Threading.Tasks.Task.CompletedTask,"history silent");
        var task=new PatrolTaskRecord{taskId="fixture",day=3};
        var stop=new PatrolDetection.StopRecord{automatic=true,id="S01"};
        for(int i=0;i<3;i++) stop.observations.Add(new WallLedger.Hit{confirmed=i!=2,box=new PatrolDetection.Box()});
        Check(task.Confirm(stop)==null,"not saved");
        stop.savedAt=1;
        var msg=task.Confirm(stop);
        Check(task.confirmed==2 && msg.text.Contains("2 处") && task.Confirm(stop)==null,"merged and deduplicated");
        var folder=Path.Combine(ai.Root,"fixtures",Guid.NewGuid().ToString("N"));
        var bus=new AnnouncementBus(folder);
        bus.Send(msg);bus.Send(msg);
        Check(bus.Logged.Wait(3000) && File.ReadAllLines(Path.Combine(folder,"announcements","fixture.jsonl")).Length==1,"same event logged once");
        ai.Announcements.Device=device=new Disconnected();
    }
    public static void Finish(PatrolDetection ai)
    {
        if(!Enabled) return;
        Check(ai.Announcements.Logged.Wait(3000) && device.calls>0,"receiver disconnected and log saved");
        Debug.Log("C08_OK");
    }
}
