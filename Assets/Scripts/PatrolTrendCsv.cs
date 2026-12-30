using System;
using System.IO;
using System.Text;
using System.Linq;
using System.Globalization;
using Obs = PatrolArchive.Observation;
using static PatrolTrends;

public static class PatrolTrendCsv
{
    static readonly CultureInfo Inv=CultureInfo.InvariantCulture;
    static string Cell(object value)
    {
        if(value==null) return "";
        string s=Convert.ToString(value,Inv);
        // Preserve numbers as numbers. Prevent imported labels from acting as spreadsheet formulas.
        string visible=s.TrimStart();
        if(value is string && visible.Length>0 && "=+-@".IndexOf(visible[0])>=0) s="'"+s;
        return "\""+s.Replace("\"","\"\"")+"\"";
    }
    static void Row(TextWriter w,params object[] fields) => w.WriteLine(string.Join(",",fields.Select(Cell)));
    static string Amount(double? v)=>v?.ToString("0.0",Inv);
    static string Reason(Obs o) => !PatrolDaily.Known(o)?"待复核":o.group=="water"?"渗水无裂缝长度":
        PatrolDaily.Measurement(o);

    // Use an unpublished sibling until both files are closed. Never replace an earlier export.
    public static string Export(string parent,PatrolDaily data,PatrolTrends view,string source)
    {
        if(data.errors>0) throw new InvalidDataException("任务记录有读取错误，请检查档案再导出");
        string name=DateTime.Now.ToString("yyyyMMdd-HHmmss",Inv)+"-"+view.Label+"-"+Guid.NewGuid().ToString("N").Substring(0,8);
        string folder=Path.Combine(parent,name),tmp=folder+".pending";
        Directory.CreateDirectory(tmp);
        var encoding=new UTF8Encoding(true);
        using(var summary=new StreamWriter(Path.Combine(tmp,"趋势汇总.csv"),false,encoding))
        using(var raw=new StreamWriter(Path.Combine(tmp,"观测明细.csv"),false,encoding))
        {
            Row(summary,"来源","实验编号","墙面筛选","类别筛选","档案编号","粒度","查询起日","查询止日","周期起日","周期止日",
                "非整期","有记录天数","完成天数","状态","确认裂缝(处)","确认渗水(处)","首次发现(处)","待复核(条)","全部自动停车(次)",
                "可测裂缝(处)","主值","单位","取值日","最小值(mm)","最大值(mm)","比较日","变化量(mm)","测量状态或缺失原因","任务号","完整测量(处)","部分可见(处)","不可测(处)");
            Row(raw,"来源","实验编号","查询起日","查询止日","周期起日","周期止日","日期","模拟日","任务号","停车事件","观测编号",
                "档案编号","归档决定","类别","墙面","里程(m)","镜头","可见长度(mm)","测量状态","原因","周期选用","照片相对路径","照片状态");
            foreach(var p in view.periods)
            {
                bool single=view.target!="";
                var day=p.days[0];
                bool daily=view.unit==TrendUnit.Daily;
                var point=p.point;
                object Count(int n)=>!single && p.HasData?(object)n:null;
                var state=daily?day.State:p.days.Any(d=>d.active)?"巡检中":
                    p.days.Any(d=>d.incomplete)?"含未完成任务":!p.HasData?"未巡检":p.completed==p.days.Count?"已完成":"部分日期有记录";
                bool compare=single && daily && day.prior!=null;
                Row(summary,source,data.experiment,view.wall,view.group,view.target,view.Label,Date(view.start),Date(view.end),
                    Date(p.from),Date(p.to),p.clipped?"是":"否",p.recorded,p.completed,state,
                    view.group=="water"?null:Count(p.cracks),view.group=="crack"?null:Count(p.water),Count(p.first),Count(p.pending),
                    Count(p.stops),view.group=="water"?null:Count(p.measured),single?Amount(p.value):p.value?.ToString("0",Inv),single?"mm":"处",
                    p.value.HasValue && point!=null?Date(point.day):null,Amount(p.minimum),Amount(p.maximum),
                    compare?Date(day.prior.day):null,compare?Math.Round(PatrolDaily.Mm(point)-PatrolDaily.Mm(day.prior),1):(double?)null,
                    single?(daily?day.Quality+(day.mismatch?" · 不可比":""):p.Quality):p.HasData?"":state,
                    point==null?string.Join("|",p.days.SelectMany(d=>d.tasks).Distinct()):data.TaskFor(point),
                    view.group=="water"?null:Count(p.fullCount),view.group=="water"?null:Count(p.PartialCount),
                    view.group=="water"?null:Count(p.UnavailableCount));
                foreach(var d in p.days)
                foreach(var o in d.rows)
                {
                    if(!view.Includes(o)) continue;
                    bool safe=!string.IsNullOrEmpty(o.folder) && !string.IsNullOrEmpty(o.photo) && Path.GetFileName(o.photo)==o.photo;
                    Row(raw,source,data.experiment,Date(view.start),Date(view.end),Date(p.from),Date(p.to),Date(d.number),d.number,
                        data.TaskFor(o),o.stop,o.observation,o.archive,o.decision,o.label,o.wall,o.point.z.ToString("0.000",Inv),
                        o.channel==0?"front":o.channel==1?"left":"right",PatrolDaily.Measured(o)?Amount(PatrolDaily.Mm(o)):null,
                        Reason(o),o.length?.reason,o==point?"是":"否",safe?Path.Combine(Path.GetFileName(o.folder),o.photo):null,
                        safe && File.Exists(Path.Combine(o.folder,o.photo))?"有照片":"缺图");
                }
            }
        }
        Directory.Move(tmp,folder);
        return folder;
    }
}
