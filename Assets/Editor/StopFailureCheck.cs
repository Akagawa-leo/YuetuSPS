using System;
using System.IO;
using UnityEngine;

public static class StopFailureCheck
{
    static int step,wait;
    static double start,seconds;
    static string id;
    static void Verify(bool condition,string text)
    {
        if(!condition) throw new Exception("C05 FAIL "+text);
        Debug.Log("C05 PASS "+text);
    }
    public static bool Tick(ThreeDayReplay r)
    {
        var rig=r.Rig;
        var ai=rig.Detector;
        if(step==0)
        {
            start=Time.realtimeSinceStartupAsDouble;
            rig.Enter();rig.Scrub(12/InspectionRig.Speed);
            ai.TestCheckFailures=2;ai.TestWriteFailures=2;
            AnnouncementCheck.Begin(ai);
            ai.Begin();r.ResumePatrol();step=1;
        }
        if(Time.realtimeSinceStartupAsDouble-start>55) throw new Exception("C05 fault test timeout "+step);
        if(ai.Held)
        {
            if(wait++==0){seconds=r.Seconds; if(step==1) id=ai.CurrentStopId;}
            r.ResumePatrol();r.Advance(1);
            if(r.Playing || r.Seconds!=seconds || ai.StopCount!=0 || ai.CurrentStopId!=id) throw new Exception("Premature resume");
            if(wait<10) return false;
            if(step==1) Verify(ai.TestCheckFailures==0 && ai.TestWriteFailures==2,"inference failed twice, held before save");
            else Verify(ai.TestWriteFailures==0 && File.Exists(Path.Combine(ai.Root,id+".pending","trigger.json")),"save failed twice, held");
            wait=0;step++;ai.RetryHeld();return false;
        }
        if(ai.StopCount>0 && !ai.Saving)
        {
            var e=ai.Recent;
            Verify(step==3 && r.Playing && e.checkRetries==1 && e.saveRetries==1 && e.id==id,"single retry per failed step, same ID, resumed");
            Verify(Directory.GetFiles(ai.LastFolder,"*.png").Length==6 && ai.Today==1,"one committed observation after recovery");
            AnnouncementCheck.Finish(ai);
            rig.Leave();Debug.Log("C05_FAULT_OK");return true;
        }
        if(!ai.Saving) r.Advance(1);
        return false;
    }
}
