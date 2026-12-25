using System;
using System.IO;
using System.Linq;
using UnityEngine;

public static class ArchiveCheck
{
    static void Check(bool ok,string name)
    {
        if(!ok) throw new Exception("C06 FAIL "+name);
        Debug.Log("C06 PASS "+name);
    }
    public static void Run(ThreeDayReplay replay)
    {
        const string key="isolated-test";
        var store=new PatrolArchive(key);
        PatrolArchive.Observation Row(int day,float z,string label="crack",string wall="right") =>
            new PatrolArchive.Observation{experiment=key,observation=Guid.NewGuid().ToString("N"),day=day,
                point=new Vector3(6,3,z),label=label,wall=wall,confirmed=true};
        void Put(PatrolArchive.Observation o)
        {
            store.Assign(o);
            var b=new PatrolArchive.Batch();
            b.rows.Add(o);
            store.Publish(b,"");
            store.Publish(b,"");
        }
        var a=Row(2,10);var b=Row(2,10.36f);
        Put(a);Put(b);
        Check(store.Rows.Count==2 && a.archive!=b.archive,"separate nearby targets and idempotent replay");
        var c=Row(3,10.18f);Put(c);
        Check(c.decision=="review" && c.candidates.Length==2 && string.IsNullOrEmpty(c.archive),"ambiguous not merged");
        var wet=Row(2,10,"seepage"); Put(wet);
        var leak=Row(3,10,"leak"); Put(leak);
        Check(wet.archive!=a.archive && wet.archive==leak.archive && leak.label=="leak","water separate and changing state");
        var cross=Row(3,10,"crack","left");Put(cross);
        Check(cross.decision=="new","opposite wall not merged");
        var missing=Row(3,10);missing.point=Vector3.zero;Put(missing);
        Check(missing.decision=="review","unlocated pending");
        var same=Row(2,10);Put(same);
        Check(same.decision=="review" && !store.CanResolve(same,a.archive),"daily identity unique");
        var uncertain=Row(2,18);uncertain.confirmed=false;Put(uncertain);
        Check(uncertain.decision=="review","unconfirmed pending");
        var dir=Path.Combine(replay.Rig.Detector.Root,"review-tests",Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(dir);
        c.folder=dir;
        store.Resolve(c,a.archive);
        Check(c.decision=="manual" && File.Exists(Path.Combine(dir,"review-"+c.observation+".txt")),"manual decision saved");
        var other=new PatrolArchive("different");
        other.Restore(replay.Rig.Detector.Root,null);
        Check(other.Rows.Count==0,"experiment isolation");
        var first=Directory.GetDirectories(replay.Rig.Detector.Root)
            .Where(path=>File.Exists(Path.Combine(path,"archive.json"))).OrderBy(path=>path).First();
        var sample=JsonUtility.FromJson<PatrolArchive.Batch>(File.ReadAllText(Path.Combine(first,"archive.json")));
        var restored=new PatrolArchive(sample.rows[0].experiment);
        restored.Restore(replay.Rig.Detector.Root,null);
        restored.Restore(replay.Rig.Detector.Root,null);
        Check(restored.Rows.Count==2 && restored.Rows[0].archive==restored.Rows[1].archive &&
            restored.Rows[0].day!=restored.Rows[1].day,"new process reload and repeated read");
        foreach (var row in restored.Rows)
            Check(File.Exists(Path.Combine(row.folder,row.photo)),"original photo day "+row.day);
        string oldDir=Path.Combine(replay.Rig.Detector.Root,"../C05");
        var oldFile=Directory.GetFiles(oldDir,"stop.json",SearchOption.AllDirectories).OrderBy(p=>p).First();
        var legacy=new PatrolArchive(JsonUtility.FromJson<PatrolDetection.StopRecord>(File.ReadAllText(oldFile)).experiment);
        legacy.Restore(oldDir,null);
        Check(legacy.Rows.Count==2 && legacy.Rows[0].archive==legacy.Rows[1].archive,"legacy C05 reprojection");
        Debug.Log("C06_RULES_OK");
    }
}
