using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using UnityEngine;

public partial class ThreeDayReplay
{
    public void DailyTaskChanged(PatrolTaskRecord current,PatrolTaskRecord finished)
    {
        dailyPanel?.OnTask(current,finished);
    }

#if UNITY_EDITOR
    public void ReviewHistory(string keyword) => dailyPanel.ReviewHistory(keyword);
    public PatrolTrends ReviewPeriod(PatrolHistoryIndex.Entry archive,TrendUnit unit,string id="",int drill=-1)
        => dailyPanel.ReviewPeriod(archive,unit,id,drill);
    public string ReviewExport() => dailyPanel.ReviewExport();
    public PatrolTrends ReviewVisibleTrends => dailyPanel?.ReviewVisible;
    public void ReviewCloseDaily() => CloseDaily();
#endif
    sealed partial class DailyPanel
    {
#if UNITY_EDITOR
        public PatrolTrends ReviewVisible => view;
        public void ReviewHistory(string keyword)
        {
            search=keyword;
            History();
        }
        public PatrolTrends ReviewPeriod(PatrolHistoryIndex.Entry archive,TrendUnit unit,string id,int drill)
        {
            if(archive!=null)
            {
                Switch(archive.root,archive.key,archive.total,archive.name);
                target=id;
                Refresh();
            }
            if(drill>=0) Drill(view.periods[drill]);
            else Range(1,total,unit);
            return view;
        }
        public string ReviewExport()
        {
            Export();
            if(exportDir=="") throw new IOException(status);
            return exportDir;
        }
#endif
        public void OnTask(PatrolTaskRecord current,PatrolTaskRecord finished)
        {
            if(data==null || dirty || !IsCurrent) return;
            data.UpdateTask(current,finished);
            newStop=true;
        }

        static string Local => Path.GetFullPath(Path.Combine(Application.dataPath,"../LocalData"));
        static readonly string[] units={"自动","日","周","月"};
        TrendUnit requested;
        PatrolTrends view;
        bool history,drilled;
        TrendUnit previousUnit;
        int previousStart,previousEnd;
        Vector2 historyScroll;
        string search="",status="",exportDir="",historyError="",displayName;
        List<PatrolHistoryIndex.Entry> entries;
        int skipped;
        bool IsCurrent => key==owner.placement.PatrolKey &&
            string.Equals(Path.GetFullPath(root),Path.GetFullPath(owner.Rig.Detector.Root),StringComparison.OrdinalIgnoreCase);
        string Source => Path.GetRelativePath(Local,root);
        void Aggregate()
        {
            view=new PatrolTrends(days,start,end,requested,target,walls[wall],groups[kind]);
        }
        string fromText,toText;
        void DateFields()
        {
            GUI.Label(new Rect(240,48,26,32),"从",muted);
            fromText=GUI.TextField(new Rect(266,48,112,32),fromText??PatrolTrends.Date(start),10);
            GUI.Label(new Rect(386,48,26,32),"至",muted);
            toText=GUI.TextField(new Rect(412,48,112,32),toText??PatrolTrends.Date(end),10);
            if(GUI.Button(new Rect(531,48,64,32),"查询",button))
            {
                if(PatrolTrends.TryRange(fromText,toText,total,out int a,out int b))
                {drilled=false;Range(a,b,requested);}
                else
                {
                    status=$"日期范围无效。输入 1 至 {total} 的模拟日或 yyyy-MM-dd 日期，起日不能晚于止日。";
                    exportDir="";
                }
            }
        }
        void Range(int a,int b,TrendUnit unit)
        {
            fromText=toText=null;
            start=a;end=b;requested=unit;details=0;scroll=Vector2.zero;
            status="";exportDir="";
            Aggregate();
            FocusRecords();
        }
        void Drill(PatrolTrends.Period p)
        {
            previousUnit=requested;previousStart=start;previousEnd=end;
            drilled=true;
            Range(p.from,p.to,TrendUnit.Daily);
        }
        void Up()
        {
            drilled=false;
            Range(previousStart,previousEnd,previousUnit);
        }
        void Switch(string path,string id,int length,string title)
        {
            Release();
            root=path;key=id;total=Math.Max(1,length);displayName=title;
            start=1;end=total;fromText=toText=null;target="";wall=kind=details=0;
            requested=TrendUnit.Auto;
            history=drilled=false;
            scroll=photos=Vector2.zero;
            status=error=exportDir="";
            data=null;dirty=true;
        }
        void History()
        {
            history=true;
            historyError="";
            historyScroll=Vector2.zero;
            try {entries=PatrolHistoryIndex.Discover(Local,owner.Rig.Detector.Root,out skipped);}
            catch(Exception e) {entries=new List<PatrolHistoryIndex.Entry>();historyError=e.Message;}
        }
        void Browse(float w,float h)
        {
            PatrolUI.Fill(new Rect(0,52,w,64),card);
            GUI.Label(new Rect(16,66,238,34),"实验名称、编号、任务号或目录",label);
            string term=GUI.TextField(new Rect(260,68,w-566,32),search,120);
            if(term!=search){search=term;historyScroll=Vector2.zero;}
            if(GUI.Button(new Rect(w-296,68,72,31),"清除",button)){search="";historyScroll=Vector2.zero;}
            if(GUI.Button(new Rect(w-214,68,90,31),"重新查找",button)) History();
            if(GUI.Button(new Rect(w-114,68,100,31),"当前实验",primary))
            {Switch(owner.Rig.Detector.Root,owner.placement.PatrolKey,owner.TotalDays,null);return;}
            var found=entries.Where(e=>e.Matches(search)).ToList();
            string note=skipped==0?"":$"    {skipped} 份异常任务文件已跳过";
            GUI.Label(new Rect(4,125,w-10,36),historyError!=""?historyError:
                $"找到 {found.Count} 组本地档案    ·    只读查询，不切换实验或更改巡检进度。{note}",muted);
            string[] heads={"实验与编号","存档目录","已完成天数","最后记录"};
            float[] pos={.01f,.37f,.61f,.71f,.86f};
            for(int i=0;i<heads.Length;i++) GUI.Label(new Rect(pos[i]*w,168,200,30),heads[i],label);
            historyScroll=GUI.BeginScrollView(new Rect(0,206,w,h-215),historyScroll,new Rect(0,0,w-20,found.Count*70));
            for(int i=0;i<found.Count;i++)
            {
                var e=found[i];
                float y=i*70;
                if(y+68<historyScroll.y || y>historyScroll.y+h-205) continue;
                PatrolUI.Fill(new Rect(0,y,w-20,66),i%2==0?card:alt);
                GUI.Label(new Rect(pos[0]*w,y+5,.35f*w,27),e.name,label);
                GUI.Label(new Rect(pos[0]*w,y+32,.35f*w,26),e.key,muted);
                GUI.Label(new Rect(pos[1]*w,y+16,.23f*w,34),new GUIContent(e.source,e.source),muted);
                GUI.Label(new Rect(pos[2]*w,y+16,.09f*w,34),e.completed.Count+" 天",label);
                GUI.Label(new Rect(pos[3]*w,y+16,.15f*w,34),e.updated.ToString("yy-MM-dd HH:mm"),muted);
                if(GUI.Button(new Rect(pos[4]*w,y+17,.14f*w-34,32),"查看数据",primary))
                    Switch(e.root,e.key,e.total,e.name);
            }
            GUI.EndScrollView();
            if(found.Count==0 && historyError=="") GUI.Label(new Rect(10,216,w-30,44),"没有匹配的任务。清除条件，或完成一次自动巡检后再查找。",label);
        }
        void Export()
        {
            exportDir="";
            try
            {
                exportDir=PatrolTrendCsv.Export(Path.Combine(Local,"UI07Exports"),data,view,Source);
                status="已导出趋势汇总和观测明细   /   LocalData/UI07Exports/"+Path.GetFileName(exportDir);
            }
            catch(Exception e){status="导出失败  "+e.Message;}
        }
        void HeaderActions(float w)
        {
            if(history || selected!=null) return;
            if(GUI.Button(new Rect(w-470,2,112,32),"历史查询",button)) History();
            if(error=="" && GUI.Button(new Rect(w-350,2,120,32),"导出 CSV",primary))
            {
                if((fromText!=null && fromText!=PatrolTrends.Date(start)) || (toText!=null && toText!=PatrolTrends.Date(end)))
                {status="日期尚未应用，请先点击「查询」再导出。";exportDir="";}
                else Export();
            }
            if(GUI.Button(new Rect(w-222,2,76,32),"刷新",button)){ dirty=true;status=exportDir=""; }
        }
        void Foot(float w,float h)
        {
            string text=data.errors>0?$"有 {data.errors} 份任务文件无法读取，请检查后刷新":status!=""?status:
                "确认数按档案去重，停车统计全部自动停车。状态栏空白表示没有该裂缝的观测，未检出不代表病害消失。";
            GUI.Label(new Rect(0,h-32,w-165,30),text,muted);
            if(exportDir!="" && GUI.Button(new Rect(w-153,h-33,150,31),"打开导出目录",button))
                Application.OpenURL(new Uri(exportDir+Path.DirectorySeparatorChar).AbsoluteUri);
        }
        void PeriodTable(float w,float h)
        {
            bool single=target!="";
            string[] heads=single?new[]{"日期范围","有记录","取值日","末次 (mm)","最小 (mm)","最大 (mm)","测量状态"}:
                new[]{"日期范围","有记录","裂缝","渗水","首次发现","待复核","停车","完整测量","部分可见","不可测"};
            float[] cols=single?new[]{0f,.21f,.36f,.48f,.58f,.68f,.78f,.9f}:new[]{0f,.20f,.34f,.39f,.44f,.51f,.57f,.62f,.72f,.82f,.9f};
            float width=w-18;
            float X(int i)=>cols[i]*width+9;
            PatrolUI.Fill(new Rect(0,370,w,34),alt);
            for(int i=0;i<heads.Length;i++) GUI.Label(new Rect(X(i),370,140,34),heads[i],muted);
            scroll=GUI.BeginScrollView(new Rect(0,406,w,h-446),scroll,new Rect(0,0,width,44*view.periods.Count));
            int irow=0;
            foreach(var p in view.periods)
            {
                float y=irow++*44;
                PatrolUI.Fill(new Rect(0,y,width,42),card);
                string Num(int n)=>p.HasData?n.ToString():"—";
                string[] values=single?new[]{p.Range,p.Coverage,p.point==null?"—":PatrolTrends.Date(p.point.day),
                    p.value?.ToString("F1")??"—",p.minimum?.ToString("F1")??"—",p.maximum?.ToString("F1")??"—",p.Quality}:
                    new[]{p.Range,p.Coverage,kind==2?"—":Num(p.cracks),kind==1?"—":Num(p.water),Num(p.first),Num(p.pending),Num(p.stops),kind==2?"—":Num(p.fullCount),kind==2?"—":Num(p.PartialCount),kind==2?"—":Num(p.UnavailableCount)};
                for(int i=0;i<values.Length;i++)
                    Cell(new Rect(X(i),y,X(i+1)-X(i),42),values[i],single,i,6,7,p.representative);
                if(GUI.Button(new Rect(X(heads.Length),y+5,width*.09f-8,32),"看每日",button) ||
                    GUI.Button(new Rect(0,y,X(heads.Length)-4,42),"",GUIStyle.none))
                {Drill(p);break;}
            }
            GUI.EndScrollView();
            Foot(w,h);
        }
    }
}
