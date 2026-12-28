using System;
using System.IO;
using System.Collections.Generic;
using System.Text;
using UnityEngine;
using static PatrolDetection;

public static class AutoStopCheck
{
    static int stage,raw,accepted,front,frontAccepted,received;
    static double start;
    static string folder;
    static string firstTask;
    static readonly StringBuilder rows=new StringBuilder("day,frame,metres,returning,channel,score,gate,wall,x,y,z\n");
    static void Assert(bool ok,string why)
    {
        if(!ok) throw new Exception("C05 FAIL "+why);
        Debug.Log("C05 PASS "+why);
    }
    static void Log(Sample s)
    {
        received++;
        foreach(var f in s.result.feeds) foreach(var b in f.boxes)
        {
            raw++;
            if(f.channel==0) front++;
            if(b.gate=="wall") {accepted++;if(f.channel==0) frontAccepted++;}
            rows.AppendLine(FormattableString.Invariant($"{s.day},{s.frame},{s.metres:F3},{s.returning},{f.channel},{b.score:F4},{b.gate},{b.wall},{b.point.x:F3},{b.point.y:F3},{b.point.z:F3}"));
        }
        if(received%40==0) Debug.Log("C05 progress "+received+" day "+s.day+" "+s.metres);
    }
    static void Rules()
    {
        var log=new WallLedger();
        var hits=new List<WallLedger.Hit>();
        Box A(float z)=>new Box{label="crack",wall="right",point=new Vector3(6,3,z),gate="wall",w=20,h=100};
        var s=new Sample{day=2,frame=1,result=new Result{feeds=new[]{
            new FeedResult{channel=0,boxes=new[]{A(4)}},new FeedResult{channel=1,boxes=new[]{A(4.05f)}},
            new FeedResult{channel=2,boxes=new[]{A(4.1f)}}}}};
        log.Collect(s,hits,false);
        Assert(hits.Count==1,"three camera hits grouped");
        log.Commit(hits);hits=new List<WallLedger.Hit>();
        s.frame=101;s.returning=true;s.result.feeds[2].boxes=new[]{A(4),A(7)};
        log.Collect(s,hits,false);
        Assert(hits.Count==1 && hits[0].box.point.z==7,"return A ignored B accepted");
        log.Commit(hits);
        Assert(log.CountDay(2)==2,"two distinct daily observations");
        var wet=A(4);
        wet.label="seepage";
        s.result.feeds[1].boxes=new[]{wet};
        hits=new List<WallLedger.Hit>();
        log.Collect(s,hits,false);
        Assert(hits.Count==1 && hits[0].box==wet,"water beside a known crack still triggers");
        log.Commit(hits);
        hits=new List<WallLedger.Hit>();
        log.Collect(s,hits,false);
        Assert(hits.Count==0,"repeat water and crack ignored together");
    }
    public static bool Tick(ThreeDayReplay r)
    {
        var rig=r.Rig;
        var ai=rig.Detector;
        if(stage==0)
        {
            start=Time.realtimeSinceStartupAsDouble;
            Rules();rig.Enter();
            folder=ai.Root; Directory.CreateDirectory(folder);
            ai.Classified+=Log;
            AnnouncementCheck.Begin(ai);
            ai.Begin();r.ResumePatrol();stage++;
        }
        if(ai.Failure!=null || Time.realtimeSinceStartupAsDouble-start>240) throw new Exception("C05 timeout/error "+ai.Failure);
        if(ai.Held) throw new Exception("C05 unexpected hold");
        if(ai.Saving)
        {
            if(r.Playing || ai.ActiveAlert==null || ai.ActiveAlert.observations.Count==0)
                throw new Exception("C05 missing alert or moved during stop");
            return false;
        }
        r.Advance(1);
        var sample=ai.Latest;
        if(sample==null || sample.seconds!=(r.Day-1)*86400+64) return false;
        var recent=ai.Recent;
        File.WriteAllText(Path.Combine(folder,"route.csv"),rows.ToString());
        Debug.Log($"C05 day={r.Day} total={ai.StopCount} repeats={ai.DuplicateCount} raw={raw} accepted={accepted} front={front} frontAccepted={frontAccepted} batches={received}");
        bool repeat=Array.IndexOf(Environment.GetCommandLineArgs(),"-checkRepeatTrip")>=0;
        Assert(ai.StopCount==stage && ai.TaskTargets==1 && ai.Today==(repeat?stage:1) && recent.day==r.Day,
            "one automatic stop per trip on day "+r.Day);
        Assert(recent.requestedAt>=recent.detectedAt && recent.stationaryAt>recent.requestedAt &&
            recent.checkedAt>=recent.stationaryAt && recent.savedAt>=recent.checkedAt &&
            recent.resumedAt>=recent.savedAt && !r.Playing,"stop order and arrival");
        Assert(Directory.GetFiles(ai.LastFolder,"*.png").Length==6 && File.Exists(Path.Combine(ai.LastFolder,"resume.json")),"paired frames and resume");
        if(repeat)
        {
            if(stage==1)
            {
                firstTask=recent.taskId;
                stage++;
                rig.Scrub(0);
                r.ResumePatrol();
                Assert(ai.TaskTargets==0,"same-day restart clears only stop suppression");
                return false;
            }
            Assert(!string.IsNullOrEmpty(firstTask) && firstTask!=recent.taskId && ai.DuplicateCount>0,
                "fresh task and automatic warning on same-day rerun");
            rig.Leave();
            Debug.Log("REPEAT_TRIP_OK");
            return true;
        }
        if(stage==1){stage++;r.Seek(172800);r.ResumePatrol();return false;}
        Assert(front>0 && frontAccepted==0 && ai.DuplicateCount>0,"front false positives excluded, repeats skipped");
        if(Array.IndexOf(Environment.GetCommandLineArgs(),"-checkC06")>=0)
        {
            var rows=ai.Archive.Rows;
            Assert(rows.Count==2 && rows[0].decision=="new" && rows[1].decision=="matched" &&
                rows[0].archive==rows[1].archive && rows[0].observation!=rows[1].observation,"C06 one archive two observations");
            var disk=new PatrolArchive(ai.Archive.Experiment);
            disk.Restore(ai.Root,null);
            Assert(disk.Rows.Count==2 && disk.Rows[1].archive==rows[0].archive,"C06 reload");
            if(Array.IndexOf(Environment.GetCommandLineArgs(),"-checkC07")>=0)
                foreach(var row in disk.Rows)
                    Assert(row.length!=null && row.length.millimetres>0 && row.length.segments.Count>0,
                        "C07 measured day "+row.day+" "+row.length?.Summary);
            Debug.Log("C06_OK "+rows[0].archive);
        }
        AnnouncementCheck.Finish(ai);
        rig.Leave(); Debug.Log("C05_OK");return true;
    }
}
