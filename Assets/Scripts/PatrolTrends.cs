using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using Day = PatrolDaily.Day;
using Obs = PatrolArchive.Observation;

public enum TrendUnit { Auto, Daily, Weekly, Monthly }

// All views, including both CSV files, consume the same period boundaries and selected observations.
public sealed class PatrolTrends
{
    public sealed class Period
    {
        public int from, to, recorded, completed, cracks, water, first, pending, stops, measured;
        public bool clipped;
        public int fullCount;
        public int PartialCount => measured-fullCount;
        public int UnavailableCount => cracks-measured;
        // One representative per period. Only full samples supply weekly/monthly lengths.
        public Obs representative;
        public string axis;
        public List<Day> days;
        public Obs point;
        public double? minimum, maximum, value;
        public bool HasData => recorded!=0;
        public string Range => Date(from)+" – "+Date(to);
        public string Coverage => $"{recorded}/{to-from+1} 天"+(clipped?" · 非整期":"");
        public string Quality => days.Count==1 && !clipped ? days[0].Quality :
            point!=null ? "完整测量" :
            days.Any(d=>PatrolDaily.Measured(d.point)) ? "仅部分可见" :
            days.Any(d=>d.point!=null) ? "不可测" :
            completed>0 ? "未检出" : days.Any(d=>d.active || d.incomplete) ? "巡检未完成" : "未巡检";
    }
    public static readonly DateTime Epoch=DateTime.ParseExact(UnifiedPatrolBridge.VirtualDay(1),"yyyy-MM-dd",CultureInfo.InvariantCulture);
    public static string Date(int number) => Epoch.AddDays(number-1).ToString("yyyy-MM-dd",CultureInfo.InvariantCulture);
    public static bool TryRange(string first,string last,int total,out int a,out int b)
    {
        int DayOf(string s)
        {
            s=(s??"").Trim();
            if(int.TryParse(s,NumberStyles.None,CultureInfo.InvariantCulture,out int n)) return n;
            return DateTime.TryParseExact(s,"yyyy-MM-dd",CultureInfo.InvariantCulture,DateTimeStyles.None,out DateTime dt)
                ? (dt-Epoch).Days+1:0;
        }
        a=DayOf(first);b=DayOf(last);
        return a>=1 && b>=a && b<=total;
    }
    public static TrendUnit Resolve(TrendUnit unit,int count) => unit!=TrendUnit.Auto?unit:
        count<=31?TrendUnit.Daily:count<=180?TrendUnit.Weekly:TrendUnit.Monthly;
    public static bool Comparable(Obs a,Obs b) => PatrolDaily.Full(a) && PatrolDaily.Full(b) &&
        a.archive==b.archive && a.wall==b.wall && a.channel==b.channel && a.length.version==b.length.version;
    public bool Includes(Obs o) => target=="" || (PatrolDaily.Known(o) && o.archive==target);
    public readonly List<Period> periods=new List<Period>();
    public readonly int start,end;
    public readonly TrendUnit unit;
    public readonly string target,wall,group;
    public string Label => unit==TrendUnit.Weekly?"周":unit==TrendUnit.Monthly?"月":"日";
    public PatrolTrends(List<Day> days,int start,int end,TrendUnit requested,string target="",string wall="",string group="")
    {
        if(start<1 || end<start || end>days.Count) throw new ArgumentOutOfRangeException(nameof(start));
        this.start=start;this.end=end;this.target=target;this.wall=wall;this.group=group;
        unit=Resolve(requested,end-start+1);
        for(int i=start;i<=end;)
        {
            var date=Epoch.AddDays(i-1);
            DateTime begin=date, next=date.AddDays(1);
            if(unit==TrendUnit.Weekly)
            {
                begin=date.AddDays(-(((int)date.DayOfWeek+6)%7));
                next=begin.AddDays(7);
            }
            if(unit==TrendUnit.Monthly)
            {
                begin=new DateTime(date.Year,date.Month,1);
                next=begin.AddMonths(1);
            }
            int last=Math.Min(end,(next-Epoch).Days);
            var slice=days.GetRange(i-1,last-i+1);
            var p=new Period
            {
                from=i,to=last,days=slice,clipped=date!=begin || last<(next-Epoch).Days,
                axis=unit==TrendUnit.Daily?$"第{i}天":unit==TrendUnit.Weekly?date.ToString("MM/dd",CultureInfo.InvariantCulture):date.ToString("yy-MM",CultureInfo.InvariantCulture),
                recorded=slice.Count(d=>d.HasData),completed=slice.Count(d=>d.complete),
                first=slice.Sum(d=>d.first),pending=slice.Sum(d=>d.pending),stops=slice.Sum(d=>d.stops)
            };
            var archives=slice.SelectMany(d=>d.rows).Where(PatrolDaily.Known).GroupBy(o=>o.archive).ToList();
            p.cracks=archives.Count(g=>g.First().group=="crack");
            p.water=archives.Count(g=>g.First().group=="water");
            p.measured=archives.Count(g=>g.First().group=="crack" && g.Any(PatrolDaily.Measured));
            p.fullCount=archives.Count(g=>g.First().group=="crack" && g.Any(PatrolDaily.Full));
            if(target=="")
            {
                if(p.HasData) p.value=p.cracks+p.water;
            }
            else
            {
                p.point=unit==TrendUnit.Daily?slice[0].point:slice.Select(d=>d.point).LastOrDefault(PatrolDaily.Full);
                p.representative=p.point ?? slice.Select(d=>d.point).LastOrDefault(PatrolDaily.Measured)
                    ?? slice.Select(d=>d.point).LastOrDefault(o=>o!=null);
                if(PatrolDaily.Measured(p.point)) p.value=PatrolDaily.Mm(p.point);
                // Do not mix partial observations, camera angles or measurement versions.
                if(PatrolDaily.Full(p.point))
                {
                    var values=slice.Select(d=>d.point).Where(o=>Comparable(o,p.point)).Select(PatrolDaily.Mm).ToList();
                    p.minimum=values.Min(); p.maximum=values.Max();
                }
            }
            periods.Add(p);
            i=last+1;
        }
    }
}
