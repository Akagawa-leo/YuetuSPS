using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
using UnityEngine;
using static PatrolDetection;

// Each stop carries its own immutable archive entries alongside the original images.
// A manual decision is a small separate file. Neither changes the detection result.
public sealed class PatrolArchive
{
    [Serializable] public class Observation
    {
        public string experiment,stop,observation,archive,decision,wall,label,group,photo;
        public string method;
        public string[] candidates;
        public int day,channel,frame;
        public double seconds;
        public float vehicleMetres,confidence;
        public Vector3 point,lower,upper;
        public bool span,confirmed;
        public CrackLength length;
        [NonSerialized] public string folder;
    }
    [Serializable] public class Batch { public List<Observation> rows=new List<Observation>(); }
    readonly List<Observation> rows=new List<Observation>();
    public IReadOnlyList<Observation> Rows => rows;
    public string Experiment {get;}
    public PatrolArchive(string key) { Experiment=key; }
    public static string Group(string label)
    {
        switch(label)
        {
            case "seepage": case "leak": case "leakage": case "water":
            case "渗水": case "漏水": return "water";
            default: return label;
        }
    }
    static bool Located(Observation o) =>
        (o.wall=="right" || o.wall=="left" || o.wall=="crown") &&
        float.IsFinite(o.point.sqrMagnitude) && o.point.sqrMagnitude>0;

    static bool Match(Observation a,Observation b)
    {
        if(Vector3.Distance(a.point,b.point)<=.20f) return true;
        if(a.method=="wall-change" && b.method==a.method &&
            Mathf.Abs(a.point.z-b.point.z)<.35f && Mathf.Abs(a.point.y-b.point.y)<.43f) return true;
        // Growing cracks can shift the box centre. Require both a stable base
        // and substantial overlap of the projected vertical spans.
        if(a.group!="crack" || !a.span || !b.span || a.wall=="crown" ||
            Mathf.Abs(a.point.z-b.point.z)>.20f || Vector3.Distance(a.lower,b.lower)>.20f) return false;
        float shorter=Mathf.Min(a.upper.y-a.lower.y,b.upper.y-b.lower.y);
        float overlap=Mathf.Min(a.upper.y,b.upper.y)-Mathf.Max(a.lower.y,b.lower.y);
        return shorter>.01f && overlap>=.6f*shorter;
    }
    public void Assign(Observation o)
    {
        if(o.experiment!=Experiment) throw new InvalidDataException("Mixed experiments");
        o.group=Group(o.label);
        o.decision="review"; o.archive=""; o.candidates=Array.Empty<string>();
        if(!Located(o)) return;
        var history=rows.Where(a=>!string.IsNullOrEmpty(a.archive) && a.wall==o.wall && a.group==o.group)
            .GroupBy(a=>a.archive).Select(g=>g.OrderBy(a=>Math.Abs(a.day-o.day)).First()).ToList();
        var matches=history.Where(a=>Match(a,o)).ToList();
        var near=history.Where(a=>matches.Contains(a)||Vector3.Distance(a.point,o.point)<=.30f).ToList();
        o.candidates=near.Select(a=>a.archive).ToArray();
        if(!o.confirmed || near.Count>1 || matches.Count!=near.Count) return;
        if(matches.Count==0)
        {
            o.archive=NewId(o);
            o.decision="new";
        }
        else if(!Taken(matches[0].archive,o.day))
        {
            o.archive=matches[0].archive;
            o.decision="matched";
        }
    }
    bool Taken(string id,int day) => rows.Any(a=>a.archive==id && a.day==day);
    static string NewId(Observation o) => (o.group=="water"?"W-":"C-")+o.observation;
    public Batch Build(StopRecord entry,Sample trigger,Sample stopped)
    {
        var batch=new Batch();
        foreach(var h in entry.observations)
        {
            var source=h.frame==entry.triggerFrame?trigger:stopped;
            var o=new Observation{experiment=entry.experiment,stop=entry.id,day=entry.day,
                observation=h.id,channel=h.channel,frame=h.frame,wall=h.box.wall,label=h.box.label,
                point=h.box.point,confidence=h.box.score,confirmed=h.confirmed,method=h.box.method,
                seconds=source.seconds,vehicleMetres=source.metres,
                photo=(source==trigger?"trigger-":"stopped-")+source.poses[h.channel].camera+".png"};
            o.span=PatrolWall.Span(source,h.channel,h.box,out o.lower,out o.upper);
            Assign(o);
            batch.rows.Add(o);
        }
        // Two distinct objects must not silently claim the same daily slot.
        foreach(var clash in batch.rows.Where(o=>o.archive!="").GroupBy(o=>o.archive).Where(g=>g.Count()>1).ToList())
            foreach(var o in clash){o.archive="";o.decision="review";}
        foreach(var o in batch.rows.Where(r=>r.label=="crack"))
        {
            var h=entry.observations.First(item=>item.id==o.observation);
            var source=h.frame==entry.triggerFrame?trigger:stopped;
            var rgb=source.rgb!=null && h.channel<source.rgb.Length?source.rgb[h.channel]:null;
            var previous=rows.LastOrDefault(r=>r.archive==o.archive && r.day==o.day-1);
            o.length=CrackLength.Track(o,previous,source,h.box,rgb);
        }
        return batch;
    }
    public void Publish(Batch batch,string folder)
    {
        foreach(var o in batch.rows)
        {
            if(o.experiment!=Experiment || rows.Any(a=>a.observation==o.observation)) continue;
            o.folder=folder;
            if(!string.IsNullOrEmpty(o.archive) && Taken(o.archive,o.day))
            {
                o.candidates=new[]{o.archive};o.decision="review";o.archive="";
            }
            rows.Add(o);
        }
    }
    public static void Stage(Batch batch,string folder)
    {
        string path=Path.Combine(folder,"archive.json");
        File.WriteAllText(path,JsonUtility.ToJson(batch,true));
        var check=JsonUtility.FromJson<Batch>(File.ReadAllText(path));
        if(check.rows.Count!=batch.rows.Count || check.rows.Any(o=>!File.Exists(Path.Combine(folder,o.photo))))
            throw new IOException("Archive or photograph missing");
    }
    static string DecisionPath(Observation o) => Path.Combine(o.folder,"review-"+o.observation+".txt");
    public bool CanResolve(Observation o,string id) => rows.Contains(o) && o.decision=="review" &&
        Located(o) && (id==NewId(o) || o.candidates.Contains(id)) && !Taken(id,o.day);
    public void Resolve(Observation o,string id)
    {
        if(string.IsNullOrEmpty(id)) id=NewId(o);
        if(!CanResolve(o,id)) throw new InvalidOperationException("该档案当日已有记录或位置无效");
        var path=DecisionPath(o);
        File.WriteAllText(path+".tmp",id);
        File.Move(path+".tmp",path);
        o.archive=id;o.decision="manual";
    }
    public void Restore(string root,Action<StopRecord> onStop)
    {
        if(!Directory.Exists(root)) return;
        foreach(string dir in Directory.GetDirectories(root).OrderBy(x=>x,StringComparer.Ordinal))
        {
            string path=Path.Combine(dir,"stop.json");
            if(dir.EndsWith(".pending",StringComparison.Ordinal) || !File.Exists(path)) continue;
            try
            {
                var entry=JsonUtility.FromJson<StopRecord>(File.ReadAllText(path));
                if(entry.experiment!=Experiment || !entry.automatic || entry.savedAt<=0) continue;
                string file=Path.Combine(dir,"archive.json");
                var batch=File.Exists(file)?JsonUtility.FromJson<Batch>(File.ReadAllText(file)):
                    Build(entry,Read(dir,"trigger"),Read(dir,"stopped"));
                Publish(batch,dir);
                foreach(var h in entry.observations) h.centre=h.box.point;
                onStop?.Invoke(entry);
            }
            catch(Exception ex){Debug.LogWarning("无法读回停车记录 "+dir+" "+ex.Message);}
        }
        foreach(var o in rows.Where(a=>a.decision=="review"))
        {
            if(!Guid.TryParseExact(o.observation,"N",out _) || !File.Exists(DecisionPath(o))) continue;
            var id=File.ReadAllText(DecisionPath(o));
            if(CanResolve(o,id)){o.archive=id;o.decision="manual";}
        }
    }
    static Sample Read(string dir,string name) =>
        JsonUtility.FromJson<Sample>(File.ReadAllText(Path.Combine(dir,name+".json")));
}
