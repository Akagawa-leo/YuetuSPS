using System;
using System.IO;
using System.Collections.Generic;
using System.Linq;
using UnityEngine;

// Read task headers only on explicit search. Never load a plan or switch the live experiment.
public static class PatrolHistoryIndex
{
    public sealed class Entry
    {
        public string root,key,name,source;
        public int total;
        public DateTime updated;
        public HashSet<int> completed=new HashSet<int>();
        public List<string> tasks=new List<string>();
        public bool Matches(string term)
        {
            term=(term??"").Trim();
            bool Has(string s)=>s!=null && s.IndexOf(term,StringComparison.OrdinalIgnoreCase)>=0;
            return term=="" || Has(key) || Has(name) || Has(source) || tasks.Any(Has);
        }
    }

    static IEnumerable<string> Roots(string dir,int levels)
    {
        if(!Directory.Exists(dir) || (File.GetAttributes(dir)&FileAttributes.ReparsePoint)!=0) yield break;
        if(Directory.Exists(Path.Combine(dir,"tasks"))) { yield return dir; yield break; }
        if(levels==0) yield break;
        foreach(string path in Directory.GetDirectories(dir))
        {
            string name=Path.GetFileName(path);
            if(name=="Inspection" || name=="UI07Exports" || name=="SiteEvolution" ||
                name=="WallReference" || name=="Experiments" || name.EndsWith(".pending",StringComparison.Ordinal)) continue;
            foreach(var root in Roots(path,levels-1)) yield return root;
        }
    }
    public static List<Entry> Discover(string local,string activeRoot,out int skipped)
    {
        var entries=new List<Entry>();
        skipped=0;
        foreach(string dir in new[]{activeRoot}.Concat(Roots(local,4)).Select(Path.GetFullPath).Distinct(StringComparer.OrdinalIgnoreCase))
        {
            var tasksDir=Path.Combine(dir,"tasks");
            if(!Directory.Exists(tasksDir)) continue;
            var map=new Dictionary<string,Entry>();
            foreach(var file in Directory.EnumerateFiles(tasksDir,"T*.json").Concat(Directory.EnumerateFiles(tasksDir,"T*.started")))
            {
                try
                {
                    var t=JsonUtility.FromJson<PatrolTaskRecord>(File.ReadAllText(file));
                    if(t==null || string.IsNullOrWhiteSpace(t.experiment) || string.IsNullOrEmpty(t.taskId) ||
                        t.day<1 || t.day>36525 || Path.GetFileNameWithoutExtension(file)!=t.taskId)
                    { skipped++; continue; }
                    if(!map.TryGetValue(t.experiment,out Entry e))
                    {
                        var rec=ExperimentCatalog.Load(Path.Combine(local,"Experiments"),t.experiment);
                        e=new Entry{root=dir,key=t.experiment,source=Path.GetRelativePath(local,dir),
                            name=rec?.name??Path.GetFileName(dir),total=rec!=null && rec.totalDays>=1 && rec.totalDays<=36525?rec.totalDays:1};
                        map.Add(t.experiment,e);
                    }
                    e.total=Math.Max(e.total,t.day);
                    if(Path.GetExtension(file)==".json") e.completed.Add(t.day);
                    if(!e.tasks.Contains(t.taskId)) e.tasks.Add(t.taskId);
                    DateTime stamp=File.GetLastWriteTime(file);
                    if(stamp>e.updated) e.updated=stamp;
                }
                catch(Exception ex) when(ex is IOException || ex is ArgumentException || ex is UnauthorizedAccessException)
                { skipped++; }
            }
            entries.AddRange(map.Values);
        }
        return entries.OrderByDescending(e=>e.updated).ToList();
    }
}
