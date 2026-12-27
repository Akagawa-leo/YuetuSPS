using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
using UnityEngine;

public static class RandomMonthCheck
{
    static double start;
    static bool running;
    static void Capture(ThreeDayReplay replay,string root)
    {
        string dir=RandomMonth.Reference?Path.GetFullPath(Path.Combine(Application.dataPath,"../LocalData/WallReference")):Path.Combine(root,"probe");
        Directory.CreateDirectory(dir);
        var tex=new Texture2D(400,440,TextureFormat.RGB24,false);
        var old=RenderTexture.active;
        try
        {
            foreach(int day in RandomMonth.Reference?new[]{2}:new[]{2,7,15,30})
            for(int i=0;i<=96;i++)
            {
                replay.Seek((day-1)*ReplayGrowth.Day+i*.5/InspectionRig.Speed);
                for(int channel=1;channel<=2;channel++)
                {
                    var cam=replay.Rig.Feed(channel);
                    cam.Render();
                    RenderTexture.active=cam.targetTexture;
                    tex.ReadPixels(new Rect(280,50,400,440),0,0);
                    tex.Apply();
                    File.WriteAllBytes(Path.Combine(dir,$"{day}-{channel}-{i}.png"),tex.EncodeToPNG());
                }
            }
        }
        finally {RenderTexture.active=old;UnityEngine.Object.Destroy(tex);}
    }
    public static bool Tick(ThreeDayReplay replay)
    {
        var rig=replay.Rig;
        var ai=rig.Detector;
        if(!running)
        {
            running=true;
            start=Time.realtimeSinceStartupAsDouble;
            Directory.CreateDirectory(ai.Root);
            if(!RandomMonth.Reference)
            {
                File.WriteAllText(Path.Combine(ai.Root,"scenario.json"),JsonUtility.ToJson(replay.Month,true));
                var rows=new List<string>{"hour,id,visible,width,height"};
                for(int h=0;h<=720;h++)
                foreach(var s in replay.Month.sites)
                {
                    var v=s.State(h*3600);
                    rows.Add(FormattableString.Invariant($"{h},{s.id},{v.reveal:R},{v.width:R},{v.height:R}"));
                }
                File.WriteAllLines(Path.Combine(ai.Root,"growth.csv"),rows);
            }
            replay.Show(2,0);
            rig.Enter();
            if(RandomMonth.Reference || RandomMonth.Probe)
            {
                Capture(replay,ai.Root);
                rig.Leave();
                Debug.Log("RANDOM_CAPTURE_OK "+RandomMonth.Key);
                return true;
            }
            ai.Begin();
            replay.ResumePatrol();
            return false;
        }
        if(ai.Failure!=null || Time.realtimeSinceStartupAsDouble-start>14400) throw new Exception("Random patrol error "+ai.Failure);
        if(ai.Held) throw new Exception("Unexpected hold");
        if(ai.Saving) return false;
        replay.Advance(1);
        if(ai.Latest==null || ai.Latest.seconds!=(replay.Day-1)*ReplayGrowth.Day+InspectionRig.Duration) return false;
        if(!rig.Vehicle.State.Finished || rig.Vehicle.State.Position!=0 || rig.Vehicle.State.Direction!=0)
            throw new Exception("Incomplete round trip");
        Debug.Log($"DAY {replay.Day} saved={ai.Today} frames={ai.Latest.frame} time={Time.realtimeSinceStartupAsDouble-start:F1}");
        if(replay.Day<30)
        {
            replay.Seek(replay.Day*ReplayGrowth.Day);
            replay.ResumePatrol();
            return false;
        }
        var dir=replay.Bridge.ExportInspectionReports();
        if(!ai.Announcements.Logged.Wait(5000)) throw new Exception("Announcement flush");
        rig.Leave();
        var restored=new PatrolArchive(Path.GetFileName(dir).Substring(4));
        restored.Restore(ai.Root,null);
        if(restored.Rows.Count!=ai.Archive.Rows.Count) throw new Exception("Reload mismatch");
        Debug.Log("RANDOM30_COMPLETE "+dir+" restored="+restored.Rows.Count);
        return true;
    }
}
