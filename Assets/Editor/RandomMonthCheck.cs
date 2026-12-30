using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
using UnityEngine;

public static class RandomMonthCheck
{
    static double start;
    static bool running;
    static void AddFixtures(ThreeDayReplay replay,bool restore=false)
    {
        var p=replay.GetComponent<WallPlacement>();
        string plans=Path.Combine(replay.Rig.Detector.Root,"plans");
        if(restore)
        {
            if(!p.LoadLatest(plans) || !p.Locked || p.Count!=2) throw new Exception("Missing mixed plan");
        }
        else
        {
            p.Select(false,1);
            if(!p.Coordinates(WallPlacement.Surface.Left,"9","3.4")) throw new Exception("Manual crack");
            p.Select(true,2);
            if(!p.Click(new Ray(new Vector3(0,3.4f,36),Vector3.left))) throw new Exception("Manual seepage");
            if(!p.Confirm(plans)) throw new Exception("Plan lock");
        }
        void Record(string id,string origin,string side,bool wet,float z,float y,float size,float width,
            Renderer renderer,ReplayGrowth.Key[] keys)
        {
            replay.Month.sites.Add(new RandomMonth.Site {id=id,origin=origin,wall=side,
                category=wet?"water":"crack",z=z,height=y,size=size,width=width,rate=1,
                onset=keys[0].second,track=keys,surface=renderer,centre=renderer.transform.position});
        }
        Record("C001","fixed","right",false,16,3.2f,1.8f,.6f,replay.crack,replay.FixedCrack);
        Record("W001","fixed","right",true,30,3.2f,replay.WaterSize.y,
            replay.WaterSize.x,replay.water,replay.FixedWater);
        foreach(var item in p.Items)
        {
            bool wet=item.type=="渗水";
            Record(item.id,"manual","left",wet,item.metres,item.heightOrX,wet?.75f:1,wet?.88f:.33f,item.main,item.growth);
        }
    }

    // Re-evaluate an existing experiment without running inference or changing observations.
    public static void RecheckMixed(ThreeDayReplay replay)
    {
        AddFixtures(replay,true);
        var root=replay.Rig.Detector.Root;
        var p=replay.GetComponent<WallPlacement>();
        string stored=File.ReadAllText(Path.Combine(root,"scenario.json"));
        if(JsonUtility.ToJson(replay.Month,true)!=stored) throw new Exception("Mixed scenario mismatch");
        var rows=File.ReadAllLines(Path.Combine(root,"growth.csv"));
        int index=1;
        for(int h=0;h<=720;h++)
        foreach(var site in replay.Month.sites)
        {
            var row=rows[index++].Split(',');
            if(row[1]!=site.id || Math.Abs(float.Parse(row[2],System.Globalization.CultureInfo.InvariantCulture)
                -site.State(h*3600).reveal)>1e-6f) throw new Exception("Growth mismatch "+h+" "+site.id);
        }
        if(index!=rows.Length) throw new Exception("Unexpected growth rows");
        var rendered=new List<string>{"day,id,visible,displayFraction,scaleX,scaleY"};
        foreach(int day in Enumerable.Range(2,RandomMonth.MixedDays).Concat(new[]{2}))
        {
            replay.Show(day,0);
            foreach(var site in replay.Month.sites)
            {
                bool shown=site.surface.gameObject.activeInHierarchy && site.surface.enabled;
                var state=site.State(replay.Seconds);
                var scale=site.surface.transform.localScale;
                rendered.Add(FormattableString.Invariant($"{day},{site.id},{shown},{state.reveal:R},{scale.x:R},{scale.y:R}"));
                if(shown!=(state.reveal>0) || (shown && Mathf.Abs(state.height-site.surface.transform.localScale.y)>.0001f))
                    throw new Exception("Render mismatch "+day+" "+site.id);
            }
        }
        var experiment=Path.Combine(replay.Bridge.StoreBase,"exp-"+p.PatrolKey);
        if(!File.Exists(Path.Combine(experiment,"summary.csv"))) throw new Exception("Unknown mixed experiment");
        string backup=Path.Combine(experiment,"before-recheck-"+Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(backup);
        foreach(string csv in Directory.GetFiles(experiment,"*.csv")) File.Copy(csv,Path.Combine(backup,Path.GetFileName(csv)));
        File.WriteAllLines(Path.Combine(root,"rendered-recheck.csv"),rendered);
        Debug.Log("MIXED_RECHECK_OK "+replay.Bridge.ExportInspectionReports(p.PatrolKey));
    }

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
                if(RandomMonth.Mixed) AddFixtures(replay);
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
            replay.Show(RandomMonth.FirstDay,0);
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
        if(replay.Day<RandomMonth.LastDay)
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
        Debug.Log((RandomMonth.Mixed?"MIXED"+RandomMonth.MixedDays+"_COMPLETE ":RandomMonth.RandomFifteen?"RANDOM15_COMPLETE ":"RANDOM30_COMPLETE ")+dir+" restored="+restored.Rows.Count);
        return true;
    }
}
