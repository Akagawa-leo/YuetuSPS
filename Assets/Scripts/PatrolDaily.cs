using System;
using System.Collections.Generic;
using System.Linq;
using System.IO;
using UnityEngine;
using Obs = PatrolArchive.Observation;

// Read-only projection of committed stops, including PatrolArchive's manual review decisions.
public sealed class PatrolDaily
{
    public sealed class Day
    {
        public int number, cracks, water, first, pending, measured, stops;
        public bool complete, active, incomplete;
        public string[] tasks;
        public List<Obs> rows;
        public Obs point, prior;
        public bool mismatch;
        public bool HasData => complete || stops > 0 || rows.Count > 0;
        public string State => active ? "巡检中" : incomplete ? (complete?"已完成 · 有中断":"巡检未完成") :
            complete ? "已完成" : "未巡检";
        public string Quality => point == null ? (complete && !incomplete ? "未检出" : State) :
            Measurement(point);
        public string Change => !Full(point) ? "—" : prior == null ? (mismatch?"不可比":"—") :
            $"较第 {prior.day} 天  {(Mm(point)-Mm(prior)):+0.0;-0.0;0.0} mm";
    }
    public static bool Known(Obs o) => o != null && !string.IsNullOrEmpty(o.archive) &&
        (o.decision=="new" || o.decision=="manual" || o.decision=="matched");
    public static bool Measured(Obs o) => o?.length != null && (o.length.status=="estimated" || o.length.status=="partial") && o.length.millimetres>0 && float.IsFinite(o.length.millimetres);
    public static bool Full(Obs o) => Measured(o) && o.length.status=="estimated" && !o.length.clipped && !o.length.occludedEnd;
    public static string Measurement(Obs o) => !Measured(o)?"不可测":Full(o)?"完整测量":"部分可见";
    public static double Mm(Obs o) => Math.Round(o.length.millimetres,1);
    public readonly List<Obs> rows = new List<Obs>();
    public readonly List<PatrolTaskRecord> done = new List<PatrolTaskRecord>();
    public readonly Dictionary<string,string> taskByStop = new Dictionary<string,string>();
    public readonly Dictionary<string,int> stops = new Dictionary<string,int>();
    public readonly Dictionary<string,int> started = new Dictionary<string,int>();
    public string experiment;
    public DateTime latest;
    public int live;
    public int errors;
    public string TaskFor(Obs o) => taskByStop.TryGetValue(o.stop??"",out var id) && !string.IsNullOrEmpty(id) ? id : "无任务号";
    void Stamp(string path)
    {
        var t=File.GetLastWriteTime(path);
        if(t>latest) latest=t;
    }

    public void UpdateTask(PatrolTaskRecord current,PatrolTaskRecord finished)
    {
        live=current!=null && current.experiment==experiment?current.day:0;
        if(live>0) started[current.taskId]=current.day;
        if(finished==null || finished.experiment!=experiment || done.Any(t=>t.taskId==finished.taskId)) return;
        done.Add(finished);
        latest=DateTime.Now;
    }

    public void AddStop(PatrolDetection.StopRecord stop,PatrolArchive.Batch batch)
    {
        if(stop.experiment!=experiment || !stop.automatic || stops.ContainsKey(stop.id)) return;
        stops[stop.id]=stop.day;
        taskByStop[stop.id]=stop.taskId;
        rows.AddRange(batch.rows.Where(o=>o.experiment==experiment));
        latest=DateTime.Now;
    }

    public static PatrolDaily Read(string root,string key,PatrolTaskRecord current)
    {
        var result=new PatrolDaily{experiment=key};
        result.UpdateTask(current,null);
        if(string.IsNullOrEmpty(key) || !Directory.Exists(root)) return result;
        var archive=new PatrolArchive(key);
        archive.Restore(root,s=>{
            result.stops[s.id]=s.day;
            result.taskByStop[s.id]=s.taskId;
            if(Path.GetFileName(s.id)==s.id) result.Stamp(Path.Combine(root,s.id,"stop.json"));
        });
        result.rows.AddRange(archive.Rows);
        foreach(var o in result.rows.Where(x=>x.decision=="manual"))
            result.Stamp(Path.Combine(o.folder,"review-"+o.observation+".txt"));
        string dir=Path.Combine(root,"tasks");
        if(Directory.Exists(dir))
        foreach(var file in Directory.GetFiles(dir,"T*.json").Concat(Directory.GetFiles(dir,"T*.started")))
        {
            try
            {
                var t=JsonUtility.FromJson<PatrolTaskRecord>(File.ReadAllText(file));
                if(t==null || t.experiment!=key || t.day<1 || string.IsNullOrEmpty(t.taskId)) continue;
                if(Path.GetFileName(file)==t.taskId+".started")
                {
                    result.started[t.taskId]=t.day;
                    continue;
                }
                if(Path.GetFileName(file)!=t.taskId+".json") continue;
                result.done.Add(t);
                result.Stamp(file);
                foreach(string stop in t.stops??new List<string>())
                {
                    result.taskByStop[stop]=t.taskId;
                    result.stops[stop]=t.day;
                }
            }
            catch(Exception e) when(e is IOException || e is ArgumentException || e is UnauthorizedAccessException)
            { result.errors++; }
        }
        return result;
    }

    public List<Day> Build(int days,string wall="",string group="",string target="")
    {
        var first=rows.Where(Known).GroupBy(o=>o.archive).ToDictionary(g=>g.Key,g=>g.Min(o=>o.day));
        var byDay=rows.Where(o=>(wall=="" || o.wall==wall) && (group=="" || o.group==group)).ToLookup(o=>o.day);
        var closed=new HashSet<string>(done.Select(t=>t.taskId));
        var stopCounts=stops.Values.GroupBy(d=>d).ToDictionary(g=>g.Key,g=>g.Count());
        var finished=done.ToLookup(t=>t.day,t=>t.taskId);
        var unfinished=started.Where(x=>!closed.Contains(x.Key)).ToLookup(x=>x.Value,x=>x.Key);
        var comparable=new Dictionary<(string wall,int channel,string version),Obs>();
        var output=new List<Day>();
        for(int d=1;d<=days;d++)
        {
            stopCounts.TryGetValue(d,out int eventCount);
            var tasks=finished[d].ToArray();
            var open=unfinished[d].ToArray();
            var list=byDay[d].ToList();
            var known=list.Where(Known).GroupBy(o=>o.archive).ToList();
            var day=new Day{number=d,rows=list,active=d==live,complete=tasks.Length>0,
                tasks=tasks.Concat(open).Distinct().ToArray(),
                incomplete=open.Length>0 || (tasks.Length==0 && (eventCount>0 || list.Count>0)),
                stops=eventCount,cracks=known.Count(g=>g.First().group=="crack"),
                water=known.Count(g=>g.First().group=="water"),first=known.Count(g=>first[g.Key]==d),
                pending=list.Count(o=>!Known(o)),measured=known.Count(g=>g.First().group=="crack" && g.Any(Measured))};
            // Restore iterates committed stop folders chronologically. Simulation time can rewind.
            var samples=list.Where(o=>Known(o) && o.archive==target && o.group=="crack").ToList();
            day.point=samples.LastOrDefault(Full)??samples.LastOrDefault(Measured)??samples.LastOrDefault();
            if(Full(day.point))
            {
                var k=(day.point.wall,day.point.channel,day.point.length.version);
                comparable.TryGetValue(k,out day.prior);
                day.mismatch=day.prior==null && comparable.Count>0;
                comparable[k]=day.point;
            }
            output.Add(day);
        }
        return output;
    }
}
