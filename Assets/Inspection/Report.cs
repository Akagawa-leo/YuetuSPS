using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text;

namespace Yuetu.Inspection
{
    public static class Report
    {
        static string Cell(object value)
        {
            string s = Convert.ToString(value, CultureInfo.InvariantCulture) ?? "";
            if (value is string && s.Length > 0 && "=+-@\t\r".Contains(s[0])) s = "'" + s;
            return "\"" + s.Replace("\"", "\"\"") + "\"";
        }

        static void Line(StreamWriter output, params object[] fields)
        {
            output.WriteLine(string.Join(",", fields.Select(Cell)));
        }

        // Pass only fully adjudicated tasks. An empty target represents a negative scene.
        public static void Export(Archive store, IEnumerable<Opportunity> audited)
        { Export(store, audited, false); }

        public static void Export(Archive store, IEnumerable<Opportunity> audited, bool includeUnfinished)
        {
            var rows = store.All();
            var truth = audited.Where(t => t.source == Source.Inference).ToList();
            var tasks = truth.GroupBy(t => new { t.task, t.day }).ToList();
            foreach (var task in tasks)
            {
                if (task.Select(t => t.executed).Distinct().Count() != 1 ||
                    task.Select(t => t.target).Distinct().Count() != task.Count() ||
                    (task.Count() > 1 && task.Any(t => string.IsNullOrEmpty(t.target))))
                    throw new ArgumentException("Conflicting task audit");
            }
            var hits = new Dictionary<string, Observation>();
            foreach (var t in truth)
            {
                Archive.CheckDay(t.day);
                if (string.IsNullOrEmpty(t.task) || t.onsetSec < 0)
                    throw new ArgumentException("Invalid task or onset");
                if (string.IsNullOrEmpty(t.observation)) continue;
                var r = rows.Single(o => o.id == t.observation && o.source == Source.Inference &&
                    o.task == t.task && o.day == t.day);
                if (!t.executed || string.IsNullOrEmpty(t.target) || r.capturedSec < t.onsetSec)
                    throw new ArgumentException("Invalid ground truth association");
                hits.Add(r.id, r);
            }

            var utf8 = new UTF8Encoding(true);
            using (var f = new StreamWriter(Path.Combine(store.Root, "observations.csv"), false, utf8))
            {
                Line(f,"task","day","id","archive","decision","source","category","frame","camera",
                    "captured_s","stopped_s","x_m","y_m","z_m","confidence","length_mm","width_mm",
                    "area_cm2","coverage","missing_reason","photo");
                foreach (var r in rows)
                    Line(f,r.task,r.day,r.id,r.archive,r.decision,r.source,r.category,r.frame,r.camera,
                        r.capturedSec,r.stoppedSec,r.xM,r.yM,r.zM,r.confidence,r.lengthMm,r.widthMm,
                        r.areaCm2,r.coverage,r.missingReason,
                        File.Exists(store.Photo(r.id)) ? "obs-" + r.id + "/photo.png" : "");
            }

            var detections = rows.Where(o => o.source == Source.Inference)
                .ToLookup(r => new { r.task, r.day });
            var unfinished = detections.Where(g => includeUnfinished && !tasks.Any(t => t.Key.Equals(g.Key))).ToList();
            using (var f = new StreamWriter(Path.Combine(store.Root, "summary.csv"), false, utf8))
            {
                Line(f,"task","day","status","expected","hits","false_positive","false_negative");
                foreach (var task in tasks.OrderBy(g => g.Key.day))
                {
                    if (!task.First().executed)
                    {
                        Line(f,task.Key.task,task.Key.day,"not_run",null,null,null,null);
                        continue;
                    }
                    int expected = task.Count(t => !string.IsNullOrEmpty(t.target));
                    int detected = task.Count(t => !string.IsNullOrEmpty(t.observation));
                    Line(f,task.Key.task,task.Key.day,"executed",expected,detected,
                        detections[task.Key].Count() - detected,expected - detected);
                }
                foreach(var g in unfinished)
                    Line(f,g.Key.task,g.Key.day,"incomplete",null,null,null,null);
            }
            using (var f = new StreamWriter(Path.Combine(store.Root, "evaluation.csv"), false, utf8))
            {
                Line(f,"task","day","target","observation","result","first_delay_s","false_positive",
                    "false_negative","sim_length_mm","sim_width_mm","sim_area_cm2");
                var found = new HashSet<string>();
                foreach (var t in truth.OrderBy(t => string.IsNullOrEmpty(t.observation)
                    ? double.PositiveInfinity : hits[t.observation].capturedSec))
                {
                    bool expected = !string.IsNullOrEmpty(t.target);
                    bool hit = !string.IsNullOrEmpty(t.observation);
                    double? delay = null;
                    if (hit && found.Add(t.target)) delay = hits[t.observation].capturedSec - t.onsetSec;
                    Line(f,t.task,t.day,t.target,t.observation,
                        !t.executed ? "not_run" : !expected ? "negative_scene" : hit ? "hit" : "miss",
                        delay,t.executed ? (int?)0 : null,t.executed ? (int?)(expected && !hit ? 1 : 0) : null,
                        t.lengthMm,t.widthMm,t.areaCm2);
                }
                foreach (var r in tasks.Where(g => g.First().executed)
                    .SelectMany(g => detections[g.Key]).Where(o => !hits.ContainsKey(o.id)))
                    Line(f,r.task,r.day,null,r.id,"false_positive",null,1,0,null,null,null);
                foreach(var g in unfinished)
                foreach(var r in g)
                    Line(f,r.task,r.day,null,r.id,"incomplete",null,null,null,null,null,null);
            }
        }
    }
}
