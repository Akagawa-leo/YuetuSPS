using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
using UnityEngine;
using Obs = PatrolArchive.Observation;
using Day = PatrolDaily.Day;

public partial class ThreeDayReplay
{
    DailyPanel dailyPanel;
    public void DailyDataChanged() { if(dailyPanel!=null && dailyPanel.CurrentSource) dailyPanel.dirty=true; }
    public void DailyStopSaved(PatrolDetection.StopRecord record,PatrolArchive.Batch batch)
    {
        dailyPanel?.OnStop(record,batch);
    }
    public void OpenDailyData()
    {
        if(!Rig.Active) Pause();
        dailyPanel=new DailyPanel(this,Rig.Detector.Root,placement.PatrolKey,TotalDays);
    }
    void CloseDaily()
    {
        dailyPanel.Release();
        dailyPanel=null;
    }

#if UNITY_EDITOR
    public void ReviewDaily(string root,string key,int days,string target="",int photoDay=0)
    {
        dailyPanel?.Release();
        dailyPanel=new DailyPanel(this,root,key,days);
        dailyPanel.Review(target,photoDay);
    }
#endif

    sealed partial class DailyPanel
    {
        readonly ThreeDayReplay owner;
        string root,key;
        int total;
        readonly string[] walls={"","left","right","crown"}, groups={"","crack","water"};
        readonly string[] sides={"全部墙面","左墙","右墙","顶部"}, kinds={"全部类别","裂缝","渗水"};
        readonly Color card=new Color32(20,42,75,255), alt=new Color32(26,53,91,255),
            blue=new Color32(88,186,255,255), gold=new Color32(255,194,81,255);
        PatrolDaily data;
        List<Day> days;
        List<Obs> targets;
        int wall,kind,start=1,end,details;
        string target="",error="";
        Vector2 scroll,photos;
        public bool dirty=true;
        public bool CurrentSource => IsCurrent;
        bool newStop;
        Obs selected,other;
        Texture2D photoA,photoB;
        bool lines=true;
        GUIStyle label,muted,heading,button,primary;
        public DailyPanel(ThreeDayReplay owner,string root,string key,int count)
        {
            this.owner=owner; this.root=root; this.key=key;
            total=end=Math.Max(1,count);
        }
        public void Review(string archive,int day)
        {
            target=archive;
            Refresh();
            if(day>0) Select(days[day-1].point);
        }
        public void OnStop(PatrolDetection.StopRecord record,PatrolArchive.Batch batch)
        {
            if(data==null || dirty || !IsCurrent) return;
            data.AddStop(record,batch);
            newStop=true;
        }
        void Refresh()
        {
            bool opening=data==null;
            dirty=false;
            error="";
            try { data=PatrolDaily.Read(root,key,IsCurrent?owner.Rig.Detector.ActiveTask:null); }
            catch(Exception ex)
            {
                error="档案读取失败，请检查文件后刷新。"+ex.Message;
                data=new PatrolDaily();
            }
            Filter(true);
            if(opening) FocusRecords();
        }
        void Filter(bool preserve=false)
        {
            targets=data.rows.Where(o=>o.day<=total && PatrolDaily.Known(o) && o.group=="crack" &&
                (wall==0 || walls[wall]==o.wall) && kind!=2)
                .GroupBy(o=>o.archive).Select(g=>g.First()).OrderBy(o=>o.point.z).ToList();
            if(!targets.Any(o=>o.archive==target)) target="";
            days=data.Build(total,walls[wall],groups[kind],target);
            Aggregate();
            if(!preserve){ FocusRecords(); details=0; status=exportDir=""; }
        }
        void FocusRecords()
        {
            scroll=Vector2.zero;
            if(view.unit!=TrendUnit.Daily) return;
            int first=view.periods.FindIndex(p=>target==""?p.HasData:p.representative!=null);
            if(first>0) scroll.y=first*40;
        }
        static string Side(Obs o) => o.wall=="right"?"右墙":o.wall=="left"?"左墙":o.wall=="crown"?"顶部":"未知位置";
        static string Name(Obs o) => $"{Side(o)} {o.point.z:F1} 米 · {(o.group=="water"?"渗水":"裂缝")}";
        static string Lens(Obs o) => o.channel==0?"前摄":o.channel==1?"左摄":"右摄";
        static string Value(Obs o) => PatrolDaily.Measured(o)?$"{PatrolDaily.Mm(o):F1} mm":"—";
        static string Quality(Obs o) => !PatrolDaily.Known(o)?"待复核":o.group=="water"?"已确认":
            PatrolDaily.Measurement(o);
        static Texture2D Load(Obs o)
        {
            if(o==null || string.IsNullOrEmpty(o.photo) || Path.GetFileName(o.photo)!=o.photo ||
                !o.photo.EndsWith(".png",StringComparison.OrdinalIgnoreCase)) return null;
            var path=Path.Combine(o.folder,o.photo);
            if(!File.Exists(path)) return null;
            var t=new Texture2D(2,2);
            try { if(t.LoadImage(File.ReadAllBytes(path))) return t; }
            catch(Exception e){Debug.LogWarning(e.Message);}
            UnityEngine.Object.Destroy(t);
            return null;
        }
        public void Release()
        {
            if(photoA) UnityEngine.Object.Destroy(photoA);
            if(photoB) UnityEngine.Object.Destroy(photoB);
            selected=other=null;
        }
        void Select(Obs row)
        {
            Release();
            if(row==null) return;
            selected=row; photos=Vector2.zero;
            photoA=Load(row);
            if(PatrolDaily.Known(row) && row.group=="crack")
            {
                other=days[row.day-1].prior;
                photoB=Load(other);
            }
        }
        static void Line(Vector2 a,Vector2 b,Color color,float thickness=2)
        {
            if(Event.current.type!=EventType.Repaint) return;
            var m=GUI.matrix;
            var v=b-a;
            GUIUtility.RotateAroundPivot(Mathf.Atan2(v.y,v.x)*Mathf.Rad2Deg,a);
            PatrolUI.Fill(new Rect(a.x,a.y-thickness/2,v.magnitude+.5f,thickness),color);
            GUI.matrix=m;
        }
        void Back()
        {
            if(history) history=false;
            else if(selected!=null) Release();
            else if(details!=0) details=0;
            else if(drilled) Up();
            else owner.CloseDaily();
        }
        public void Draw()
        {
            if(Event.current.type==EventType.KeyDown && Event.current.keyCode==KeyCode.Escape)
            { Event.current.Use(); Back(); return; }
            if(data==null || (dirty && selected==null && !history)) Refresh();
            else if(newStop && data!=null) Filter(true);
            newStop=false;
            var ui=owner.Interface;
            ui.BeginSheet(owner.labelFont);
            var safe=PatrolLayout.Safe;
            float scale=Mathf.Min(1f,safe.width/1040f,safe.height/610f);
            var matrix=GUI.matrix;
            GUI.matrix=matrix*Matrix4x4.TRS(safe.position,Quaternion.identity,new Vector3(scale,scale,1));
            float w=safe.width/scale-32,h=safe.height/scale-24;
            GUI.BeginGroup(new Rect(16,12,w,h));
            try
            {
                if(label==null)
                {
                    label=new GUIStyle(GUI.skin.label){fontSize=15,alignment=TextAnchor.MiddleLeft,wordWrap=false,clipping=TextClipping.Clip};
                    label.hover.textColor=label.normal.textColor;
                    muted=new GUIStyle(label){fontSize=14}; muted.normal.textColor=new Color32(170,197,231,255);
                    muted.hover.textColor=muted.normal.textColor;
                    heading=new GUIStyle(label){fontSize=22,fontStyle=FontStyle.Bold};
                    button=new GUIStyle(GUI.skin.button){fixedHeight=0};
                    primary=new GUIStyle(ui.Primary){fixedHeight=0};
                }
                GUI.Label(new Rect(0,0,195,36),history?"历史查询":selected==null?"检测数据":"实拍记录",heading);
                string saved=data==null || data.latest==default?"暂无保存记录":"最近保存  "+data.latest.ToString("MM-dd HH:mm:ss");
                string title=IsCurrent?owner.ExperimentName:displayName??"历史档案 · "+total+" 天";
                string activity=owner.Rig.Active && owner.Playing?"    ·    巡检中":"";
                GUI.Label(new Rect(143,0,w-620,36),new GUIContent(title+"    /    "+saved+activity,key+"   "+Source),muted);
                HeaderActions(w);
                if(GUI.Button(new Rect(w-138,2,138,32),history || selected!=null?"返回数据  Esc":details>0?"收起明细  Esc":drilled?"返回汇总  Esc":owner.Rig.Active?"返回巡检  Esc":"返回操作台  Esc",primary))
                { Back(); return; }
                if(history) {Browse(w,h);return;}
                if(error!="") {GUI.Label(new Rect(0,60,w,40),error,label);return;}
                if(selected!=null) Pictures(w,h);
                else Dashboard(w,h);
            }
            finally {GUI.EndGroup();GUI.matrix=matrix;ui.EndSheet();}
        }
        void Dashboard(float w,float h)
        {
            if(GUI.Button(new Rect(0,48,108,32),sides[wall]+"  ›",button)) {wall=(wall+1)%walls.Length; Filter();}
            if(GUI.Button(new Rect(116,48,108,32),kinds[kind]+"  ›",button)) {kind=(kind+1)%kinds.Length; Filter();}
            DateFields();
            if(GUI.Button(new Rect(602,48,90,32),"全部日期",button)){drilled=false;Range(1,total,requested);}
            for(int i=0;i<units.Length;i++)
                if(GUI.Button(new Rect(w-292+i*75,48,67,32),units[i],(int)requested==i?primary:button))
                {drilled=false;Range(start,end,(TrendUnit)i);}
            if(w>1200) GUI.Label(new Rect(710,48,w-1010,32),$"第 {start} – {end} 天   /   共 {total} 天",muted);

            PatrolUI.Fill(new Rect(0,94,227,235),card);
            if(GUI.Button(new Rect(10,104,207,32),"确认病害数量",target==""?primary:button)){target=""; Filter();}
            GUI.Label(new Rect(12,141,204,26),"选择裂缝查看可见长度",muted);
            if(targets.Count==0) GUI.Label(new Rect(12,176,202,34),"当前范围暂无确认裂缝",muted);
            photos=GUI.BeginScrollView(new Rect(8,169,216,152),photos,new Rect(0,0,192,targets.Count*38));
            for(int i=0;i<targets.Count;i++)
            {
                var t=targets[i];
                if(GUI.Button(new Rect(0,i*38,192,32),Name(t),target==t.archive?primary:button))
                {target=t.archive;Filter();}
            }
            GUI.EndScrollView();
            Plot(240,94,w-240,235);
            if(view.unit!=TrendUnit.Daily)
            {
                GUI.Label(new Rect(0,335,w,32),target==""?
                    "周期汇总    /    按档案去重。非整期表示查询日期只覆盖部分自然周或自然月。点击行或图上点查看每日记录。":
                    "周期汇总    /    取末次完整可见长度。极值只含同镜头、同墙面、同测量版本的完整观测。点击查看每日记录。",label);
                PeriodTable(w,h);return;
            }
            GUI.Label(new Rect(0,335,w,32),target==""?
                "每日巡检表    /    右侧按裂缝档案统计，优先计入完整测量。选择左侧裂缝看趋势，点击明细看照片。":
                "每日测量    /    仅连接相邻可比的完整测量。部分可见只计可见段，不可测不计长度。点击标记或行查看原图。",label);
            Table(w,h);
        }
        readonly Color coral=new Color32(255,141,151,255);
        Color Tint(int state)=>state==0?blue:state==1?gold:coral;
        static int StateOf(Obs o)=>PatrolDaily.Full(o)?0:PatrolDaily.Measured(o)?1:2;
        GUIStyle[] tones;
        GUIStyle Tone(int state)
        {
            if(tones==null)
            {
                tones=new GUIStyle[3];
                for(int i=0;i<3;i++)
                {
                    tones[i]=new GUIStyle(label){fontStyle=FontStyle.Bold};
                    tones[i].normal.textColor=tones[i].hover.textColor=Tint(i);
                }
            }
            return tones[state];
        }
        void Mark(float x,float y,int state)
        {
            if(state==2)
            {
                Line(new Vector2(x-4,y-4),new Vector2(x+4,y+4),coral,2.5f);
                Line(new Vector2(x-4,y+4),new Vector2(x+4,y-4),coral,2.5f);
                return;
            }
            PatrolUI.Fill(new Rect(x-5,y-5,10,10),Tint(state));
            if(state==1) PatrolUI.Fill(new Rect(x-3,y-3,6,6),card);
        }
        void Cell(Rect area,string text,bool single,int i,int quality,int counts,Obs sample)
        {
            if(single && i==quality && sample!=null)
            {
                int state=StateOf(sample);
                Mark(area.x+6,area.center.y,state);
                area.xMin+=19;
                GUI.Label(area,PatrolDaily.Measurement(sample),Tone(state));
            }
            else if(!single && i>=counts && text!="—" && text!="0")
            {
                Mark(area.x+6,area.center.y,i-counts);
                area.xMin+=19;
                GUI.Label(area,text,Tone(i-counts));
            }
            else GUI.Label(area,text,text=="—"?muted:label);
        }
        void Plot(float x,float y,float w,float h)
        {
            PatrolUI.Fill(new Rect(x,y,w,h),card);
            bool single=target!="";
            bool daily=view.unit==TrendUnit.Daily;
            var range=view.periods;
            float left=x+80,right=x+w-48,bottom=y+h-(single?62:36);
            float height=single?106:132;
            double peak=range.Max(p=>p.value)??0;
            double tick=single?Math.Pow(10,Math.Floor(Math.Log10(Math.Max(1,peak)/4))):1;
            double top=4*tick*Math.Max(1,Math.Ceiling(peak/(4*tick)));
            double floor=0;
            bool any=range.Any(p=>p.value.HasValue);
            if(single && any)
            {
                double low=range.Min(p=>p.value)??0;
                if(low>peak/2 && peak>low)
                {
                    // Leave headroom, including on series with very small daily changes.
                    double span=Math.Max(4,peak-low);
                    double unit=Math.Pow(10,Math.Floor(Math.Log10(span/3)));
                    double interval=Math.Ceiling(span/3/unit)*unit;
                    floor=Math.Max(0,Math.Floor((peak+low)/2/interval-1.5)*interval);
                    top=floor+4*interval;
                }
            }
            Vector2 mouse=Event.current.mousePosition;
            string title=single?Name(targets.First(t=>t.archive==target))+"   /   "+
                (daily?"可见长度":"按"+view.Label+"末次完整长度")+" (mm)":"按"+view.Label+"统计  /  确认病害数（处）   ·   按档案去重";
            if(floor>0) title+="   ·   局部纵轴";
            if(single)
            {
                for(int i=0;i<3;i++)
                {
                    float lx=x+w-310+102*i;
                    Mark(lx,y+21,i);
                    GUI.Label(new Rect(lx+12,y+7,88,28),i==0?"完整测量":i==1?"部分可见":"不可测",Tone(i));
                }
                PatrolUI.Fill(new Rect(x+8,bottom+9,w-16,22),alt);
                GUI.Label(new Rect(x+16,bottom+8,60,24),"状态",muted);
            }
            if(any) for(int i=0;i<=4;i++)
            {
                float yy=bottom-height*i/4;
                PatrolUI.Fill(new Rect(left,yy,right-left,1),alt);
                GUI.Label(new Rect(x+10,yy-13,68,26),(floor+(top-floor)*i/4).ToString("0.#"),muted);
            }
            Vector2? prev=null;
            float step=(right-left)/Math.Max(1,range.Count-1);
            int stride=Mathf.Max(1,Mathf.CeilToInt(64/step));
            float hitWidth=Mathf.Min(22,step);
            for(int j=0;j<range.Count;j++)
            {
                var d=range[j];
                float px=range.Count==1?(left+right)/2:left+j*step;
                if(j%stride==0)
                    GUI.Label(new Rect(px-24,y+h-32,72,28),d.axis,muted);
                var obs=d.representative;
                int state=single?StateOf(obs):0;
                var hit=new Rect(px-hitWidth/2,bottom+9,hitWidth,22);
                bool over=false,clicked=false;
                if(single && obs!=null)
                {
                    Mark(px,bottom+20,state);
                    over=hit.Contains(mouse);
                    clicked=GUI.Button(hit,"",GUIStyle.none);
                }
                if(d.value.HasValue)
                {
                    var p=new Vector2(px,bottom-height*(float)((d.value.Value-floor)/(top-floor)));
                    if(prev.HasValue && (!single || PatrolTrends.Comparable(d.point,range[j-1].point)))
                        Line(prev.Value,p,blue,3);
                    prev=state==0?p:(Vector2?)null;
                    Mark(px,p.y,state);
                    if(step>=76) GUI.Label(new Rect(px-20,p.y-27,72,26),d.value.Value.ToString("0.#"),label);
                    hit.y=p.y-11;
                    over|=hit.Contains(mouse);
                    clicked|=GUI.Button(hit,"",GUIStyle.none);
                }
                else prev=null;
                if(over)
                    title=d.axis+"    "+(single?PatrolDaily.Measurement(obs)+"    ":"")+
                        (d.value.HasValue?d.value.Value.ToString("0.#")+(single?" mm":" 处"):
                        daily?"无有效长度":"无完整测量")+"    ·    "+(daily?(single?"查看原图":"查看明细"):"查看每日");
                if(!clicked) continue;
                if(!daily){Drill(d);return;}
                if(!single){details=d.from;scroll.y=(details-start)*40;}
                else Select(obs);
                return;
            }
            GUI.Label(new Rect(x+18,y+7,w-(single?346:30),28),title,label);
            if(!any)
                GUI.Label(new Rect(left+18,y+91,w-124,44),!single?"暂无观测。开启检测和自动停车，完成巡检后查看记录。":
                    !range.Any(r=>r.representative!=null)?"所选日期没有这条裂缝的观测。":
                    daily?"没有有效长度。点击下方状态标记查看原图。":"本期没有完整测量。点击下方状态标记查看每日记录。",label);
        }
        void Table(float w,float h)
        {
            bool single=target!="";
            string[] headers=single?new[]{"模拟日","巡检状态","可见长度","变化量","测量状态","镜头","详情"}:
                new[]{"模拟日","巡检状态","裂缝","渗水","首次发现","待复核","停车","完整测量","部分可见","不可测","详情"};
            float[] fractions=single?new[]{0f,.14f,.29f,.44f,.69f,.82f,.90f}:new[]{0f,.09f,.24f,.30f,.36f,.45f,.53f,.60f,.71f,.82f,.90f};
            float width=w-18;
            float Col(int i)=>fractions[i]*width+10;
            PatrolUI.Fill(new Rect(0,370,w,34),alt);
            for(int i=0;i<headers.Length;i++)
                GUI.Label(new Rect(Col(i),370,140,34),headers[i],muted);
            var expanded=details>0?days[details-1]:null;
            var detailRows=expanded?.rows.Where(view.Includes).ToList();
            int extras=expanded==null?0:detailRows.Count+expanded.tasks.Length+1;
            scroll=GUI.BeginScrollView(new Rect(0,406,w,h-440),scroll,new Rect(0,0,width,40*(end-start+1)+36*extras));
            float y=0;
            for(int n=start;n<=end;n++)
            {
                var d=days[n-1];
                PatrolUI.Fill(new Rect(0,y,width,38),details==n?alt:card);
                string Num(int v)=>d.HasData?v.ToString():"—";
                string[] values=single?new[]{$"第 {n} 天",d.State,Value(d.point),d.Change,d.Quality,d.point==null?"—":Lens(d.point)}:
                    new[]{$"第 {n} 天",d.State,kind==2?"—":Num(d.cracks),kind==1?"—":Num(d.water),Num(d.first),Num(d.pending),Num(d.stops),kind==2?"—":Num(view.periods[n-start].fullCount),kind==2?"—":Num(view.periods[n-start].PartialCount),kind==2?"—":Num(view.periods[n-start].UnavailableCount)};
                for(int i=0;i<values.Length;i++)
                    Cell(new Rect(Col(i),y,Col(i+1)-Col(i),38),values[i],single,i,4,7,d.point);
                if(GUI.Button(new Rect(Col(values.Length),y+3,width*.09f-8,31),details==n?"收起":"明细",button)) details=details==n?0:n;
                if(GUI.Button(new Rect(0,y,Col(values.Length)-4,38),"",GUIStyle.none))
                { if(single && d.point!=null) Select(d.point); else details=details==n?0:n; }
                y+=40;
                if(expanded!=d) continue;
                GUI.Label(new Rect(18,y,width-24,34),UnifiedPatrolBridge.VirtualDay(n)+"    /    "+
                    (detailRows.Count==0?"当前筛选下暂无观测":$"{detailRows.Count} 条观测    ·    点击查看原图及中心线"),muted);
                y+=36;
                foreach(string t in d.tasks)
                {
                    GUI.Label(new Rect(18,y,width-30,34),"任务  "+t+(data.done.Any(a=>a.taskId==t)?"   已完成":"   未完成"),muted);
                    y+=36;
                }
                foreach(var o in detailRows)
                {
                    if(GUI.Button(new Rect(16,y,width-30,31),$"{(d.point==o?"本日选用   ":"")}{Name(o)}     {Lens(o)}     {Quality(o)}     {Value(o)}     {data.TaskFor(o)}",button)) Select(o);
                    y+=36;
                }
            }
            GUI.EndScrollView();
            Foot(w,h);
        }
        void Pictures(float w,float h)
        {
            GUI.Label(new Rect(0,48,w-230,34),Name(selected)+"     /     "+(selected.archive==""?"待复核":selected.archive),label);
            lines=GUI.Toggle(new Rect(w-205,51,200,32),lines,"叠加测量中心线");
            float half=(w-16)/2;
            Picture(selected,photoA,0,92,other==null?w:half,h-180);
            if(other!=null) Picture(other,photoB,half+16,92,half,h-180);
            GUI.Label(new Rect(0,h-78,w,30),"选择对照日期    ·    仅列同一档案的其他观测",muted);
            if(!PatrolDaily.Known(selected)) return;
            var choices=data.rows.Where(o=>o.observation!=selected.observation && PatrolDaily.Known(o) && o.archive==selected.archive).OrderBy(o=>o.day).ToList();
            if(choices.Count==0){GUI.Label(new Rect(0,h-44,w,30),"尚无其他可对照日期",label);return;}
            photos=GUI.BeginScrollView(new Rect(0,h-49,w,49),photos,new Rect(0,0,choices.Count*160,31));
            for(int i=0;i<choices.Count;i++)
            {
                var o=choices[i];
                if(GUI.Button(new Rect(i*160,0,153,30),$"第 {o.day} 天   {Value(o)}",other==o?primary:button))
                {
                    if(photoB) UnityEngine.Object.Destroy(photoB);
                    other=o;photoB=Load(o);
                }
            }
            GUI.EndScrollView();
        }
        void Picture(Obs o,Texture2D image,float x,float y,float w,float h)
        {
            PatrolUI.Fill(new Rect(x,y,w,h),card);
            GUI.Label(new Rect(x+14,y+8,w-28,30),$"第 {o.day} 天    {Lens(o)}    {Quality(o)}    {Value(o)}",label);
            GUI.Label(new Rect(x+14,y+38,w-28,26),data.TaskFor(o),muted);
            if(!image){GUI.Label(new Rect(x+14,y+85,w-28,40),"照片缺失，仍保留归档测量值。",label);return;}
            float scale=Mathf.Min((w-28)/image.width,(h-112)/image.height);
            var area=new Rect(x+(w-image.width*scale)/2,y+70,image.width*scale,image.height*scale);
            GUI.DrawTexture(area,image);
            if(lines && o.length?.segments!=null && Event.current.type==EventType.Repaint)
                foreach(var e in o.length.segments) Line(area.position+e.a*scale,area.position+e.b*scale,Color.cyan);
            GUI.Label(new Rect(x+14,y+h-36,w-28,30),o.length?.reason??"无长度测量",muted);
        }
    }
}
