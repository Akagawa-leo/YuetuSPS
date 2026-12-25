using System;
using System.IO;
using UnityEngine;

public static class DetectionCheck
{
    static int stage,frame;
    static double start;
    static string right;
    static float metres;
    static int batches;
    static bool reversed;
    static readonly System.Text.StringBuilder rows=new System.Text.StringBuilder("frame,seconds,metres,returning,front,left,right,inference_ms\n");
    static void Check(bool ok,string name)
    {
        if(!ok) throw new Exception("C04 FAIL "+name);
        Debug.Log("C04 PASS "+name);
    }
    public static bool Tick(ThreeDayReplay replay)
    {
        var rig=replay.Rig;
        var ai=rig.Detector;
        if(stage==0)
        {
            start=Time.realtimeSinceStartupAsDouble;
            rig.Enter();
            ai.Automatic=false;
            rig.Scrub(16/InspectionRig.Speed);
            ai.Begin();
            stage++;
            return false;
        }
        if(ai.Failure!=null || Time.realtimeSinceStartupAsDouble-start>150) throw new Exception("C04 timeout/error stage "+stage+" "+ai.Failure);
        var s=ai.Latest;
        if(stage==5)
        {
            if(Time.frameCount<=frame+3) return false;
            Check(ai.Latest==null && !ai.Running,"disabled clears result");
            replay.Seek(2*86400);
            rig.ShowFeeds=true;ai.Boxes=true;rig.Switch(InspectionRig.View.Right);
            ai.Begin(); replay.ResumePatrol();
            stage=6;frame=0;metres=0;
            return false;
        }
        if(stage==6)
        {
            if(s!=null && frame!=s.frame)
            {
                if(s.day!=3 || Math.Abs(s.metres-metres)>.501f || s.result.feeds.Length!=3)
                    throw new Exception("Skipped batch");
                frame=s.frame;metres=s.metres;batches++;
                var f=s.result.feeds;
                rows.AppendLine(FormattableString.Invariant($"{frame},{s.seconds:F6},{metres:F4},{s.returning},{f[0].boxes.Length},{f[1].boxes.Length},{f[2].boxes.Length},{s.result.ms:F2}"));
                if(s.returning) reversed=true;
                if(batches%32==0) rig.Switch((InspectionRig.View)((batches/32)%6));
                if(s.seconds==2*86400+InspectionRig.Duration)
                {
                    Check(!replay.Playing && s.metres==0 && reversed && batches>=193,"complete route "+batches+" batches");
                    File.WriteAllText(Path.Combine(ai.LastFolder,"day3-route.csv"),rows.ToString());
                    rig.Leave();
                    Debug.Log("C04_OK "+ai.LastFolder);
                    return true;
                }
            }
            replay.Advance(1);
            return false;
        }
        if(s==null) return false;
        if(stage==1)
        {
            Check(s.result.feeds.Length==3 && s.poses.Length==3 && s.day==2,"three feeds day 2");
            for(int i=0;i<3;i++)
                Check(s.result.feeds[i].channel==i && s.rgb[i].Length==960*540*3 && s.poses[i].position==rig.Feed(i).transform.position,
                    s.poses[i].camera+" synchronized");
            Check(s.result.feeds[2].boxes.Length>0,"right candidate at 16m");
            right=JsonUtility.ToJson(s.result.feeds[2]);
            Debug.Log("C04 results "+JsonUtility.ToJson(s.result));
            frame=s.frame;
            ai.Boxes=false;rig.ShowFeeds=false;rig.Switch(InspectionRig.View.Route);
            rig.Scrub(16/InspectionRig.Speed);
            stage++;
        }
        else if(stage==2 && s.frame>frame)
        {
            Check(right==JsonUtility.ToJson(s.result.feeds[2]),"same result after hiding previews and boxes");
            ai.StopAndSave();
            stage++;
        }
        else if(stage==3 && !ai.Saving)
        {
            Check(Directory.GetFiles(ai.LastFolder,"*.png").Length==6 &&
                File.Exists(Path.Combine(ai.LastFolder,"trigger.json")) &&
                File.Exists(Path.Combine(ai.LastFolder,"stopped.json")) &&
                File.Exists(Path.Combine(ai.LastFolder,"stop.json")) &&
                !File.Exists(Path.Combine(ai.LastFolder,"resume.json")),"paired evidence and manual stop record");
            Check(!replay.Playing,"stationary capture");
            frame=s.frame;metres=s.metres;
            replay.ResumePatrol();stage++;
        }
        else if(stage==4 && s.frame>frame)
        {
            Check(s.metres>metres && s.metres-metres<.501f && s.result.feeds.Length==3,"motion sampling "+s.metres);
            metres=s.metres;frame=s.frame;
            if(metres<17.4) return false;
            replay.Pause();
            ai.End();
            frame=Time.frameCount;stage++;
        }
        return false;
    }
}
