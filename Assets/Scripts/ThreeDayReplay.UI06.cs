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
    public void DailyDataChanged() { if(dailyPanel!=null) dailyPanel.dirty=true; }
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

    sealed class DailyPanel
    {
        readonly ThreeDayReplay owner;
        readonly string root,key;
        readonly int total;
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
            if(data==null || dirty) return;
            data.AddStop(record,batch);
            newStop=true;
        }
        void Refresh()
        {
            dirty=false;
            error="";
            try { data=PatrolDaily.Read(root,key,owner.Rig.Detector.ActiveTask); }
            catch(Exception ex)
            {
                error="档案读取失败，请检查文件后刷新。"+ex.Message;
                data=new PatrolDaily();
            }
            Filter(true);
        }
        void Filter(bool preserve=false)
        {
            targets=data.rows.Where(o=>o.day<=total && PatrolDaily.Known(o) && o.group=="crack" &&
                (wall==0 || walls[wall]==o.wall) && kind!=2)
                .GroupBy(o=>o.archive).Select(g=>g.First()).OrderBy(o=>o.point.z).ToList();
            if(!targets.Any(o=>o.archive==target)) target="";
            days=data.Build(total,walls[wall],groups[kind],target);
            if(!preserve){ scroll=Vector2.zero; details=0; }
        }
        static string Side(Obs o) => o.wall=="right"?"右墙":o.wall=="left"?"左墙":o.wall=="crown"?"顶部":"未知位置";
        static string Name(Obs o) => $"{Side(o)} {o.point.z:F1} 米 · {(o.group=="water"?"渗水":"裂缝")}";
        static string Lens(Obs o) => o.channel==0?"前摄":o.channel==1?"左摄":"右摄";
        static string Value(Obs o) => PatrolDaily.Measured(o)?$"{PatrolDaily.Mm(o):F1} mm":"—";
        static string Quality(Obs o) => !PatrolDaily.Known(o)?"待复核":o.group=="water"?"已确认":
            !PatrolDaily.Measured(o)?"不可测":PatrolDaily.Full(o)?"完整可测":"部分可见";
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
            if(selected!=null) Release();
            else if(details!=0) details=0;
            else owner.CloseDaily();
        }
        public void Draw()
        {
            if(Event.current.type==EventType.KeyDown && Event.current.keyCode==KeyCode.Escape)
            { Event.current.Use(); Back(); return; }
            if(dirty && selected==null) Refresh();
            else if(newStop) Filter(true);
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
                GUI.Label(new Rect(0,0,195,36),selected==null?"检测数据":"实拍记录",heading);
                string saved=data.latest==default?"暂无保存记录":"最近保存  "+data.latest.ToString("MM-dd HH:mm:ss");
                GUI.Label(new Rect(160,0,w-400,36),$"{(key==owner.placement.PatrolKey?owner.ExperimentName:"历史档案 · "+total+" 天")}   /   {key}     ·     {saved}",muted);
                if(selected==null && GUI.Button(new Rect(w-222,2,76,32),"刷新",button)) dirty=true;
                if(GUI.Button(new Rect(w-138,2,138,32),selected!=null?"返回数据  Esc":details>0?"收起明细  Esc":owner.Rig.Active?"返回巡检  Esc":"返回操作台  Esc",primary))
                { Back(); return; }
                if(error!="") {GUI.Label(new Rect(0,60,w,40),error,label);return;}
                if(selected!=null) Pictures(w,h);
                else Dashboard(w,h);
            }
            finally {GUI.EndGroup();GUI.matrix=matrix;ui.EndSheet();}
        }
        void Dashboard(float w,float h)
        {
            if(GUI.Button(new Rect(0,48,130,32),sides[wall]+"  ›",button)) {wall=(wall+1)%walls.Length; Filter();}
            if(GUI.Button(new Rect(140,48,130,32),kinds[kind]+"  ›",button)) {kind=(kind+1)%kinds.Length; Filter();}
            int a=Picker(300,"从",start,1,end), b=Picker(508,"至",end,a,total);
            if(a!=start || b!=end){start=a;end=b;scroll=Vector2.zero;details=0;}
            if(GUI.Button(new Rect(710,48,90,32),"全部日期",button)){start=1;end=total;scroll=Vector2.zero;}
            GUI.Label(new Rect(816,48,w-816,32),data.errors>0?$"{data.errors} 份任务文件读取失败":owner.Rig.Active && owner.Playing?"巡检中 · 保存后自动更新":"当前实验 · 按模拟日统计",muted);

            PatrolUI.Fill(new Rect(0,94,227,235),card);
            if(GUI.Button(new Rect(10,104,207,32),"每日确认病害数",target==""?primary:button)){target=""; Filter();}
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
            GUI.Label(new Rect(0,335,w,32),target==""?
                "每日巡检表    /    首次发现按实验全期计算，停车为当天全部实际自动停车。点击明细查看任务和照片。":
                "单条裂缝    /    点行看原图，明细看各趟任务。变化量对照同镜头、同墙面、同测量版本的上次完整观测。",label);
            Table(w,h);
        }
        int Picker(float x,string title,int n,int lo,int hi)
        {
            GUI.Label(new Rect(x,48,30,32),title,muted);
            if(GUI.Button(new Rect(x+30,48,30,32),"−",button)) n--;
            GUI.Label(new Rect(x+69,48,78,32),$"第 {n} 天",label);
            if(GUI.Button(new Rect(x+145,48,30,32),"+",button)) n++;
            return Mathf.Clamp(n,lo,hi);
        }
        double? Y(Day d)
        {
            if(target!="") return PatrolDaily.Measured(d.point)?PatrolDaily.Mm(d.point):null;
            return d.HasData ? d.cracks+d.water : (double?)null;
        }
        void Plot(float x,float y,float w,float h)
        {
            PatrolUI.Fill(new Rect(x,y,w,h),card);
            GUI.Label(new Rect(x+18,y+7,w-30,28),target==""?"每日确认病害数（处）   ·   按档案去重":
                Name(targets.First(t=>t.archive==target))+"    /    可见长度（mm）    ·    实心为完整，空心为部分可见",label);
            var range=days.GetRange(start-1,end-start+1);
            double peak=range.Max(Y)??0;
            double tick=target==""?1:Math.Pow(10,Math.Floor(Math.Log10(Math.Max(1,peak)/4)));
            double top=4*tick*Math.Max(1,Math.Ceiling(peak/(4*tick)));
            float left=x+80,right=x+w-48,bottom=y+h-36;
            for(int i=0;i<=4;i++)
            {
                float yy=bottom-i*33;

                PatrolUI.Fill(new Rect(left,yy,right-left,1),alt);
                GUI.Label(new Rect(x+10,yy-13,68,26),(top*i/4).ToString("0.#"),muted);
            }
            Vector2? prev=null;
            bool onePoint=range.Count(r=>Y(r).HasValue)==1;
            float step=(right-left)/Math.Max(1,range.Count-1);
            int stride=Mathf.Max(1,Mathf.CeilToInt(64/step));
            foreach(var d in range)
            {
                float px=range.Count==1?(left+right)/2:left+(d.number-start)*step;
                if((d.number-start)%stride==0)
                    GUI.Label(new Rect(px-24,bottom+4,78,28),$"第{d.number}天",muted);
                double? val=Y(d);
                if(!val.HasValue) {prev=null;continue;}
                var p=new Vector2(px,bottom-132*(float)(val.Value/top));
                bool partial=target!="" && !PatrolDaily.Full(d.point);
                bool join=!partial && (target=="" || d.prior==days[Math.Max(0,d.number-2)].point);
                if(prev.HasValue && join) Line(prev.Value,p,blue,3);
                prev=partial?null:p;
                PatrolUI.Fill(new Rect(px-5,p.y-5,10,10),partial?gold:blue);
                if(partial) PatrolUI.Fill(new Rect(px-3,p.y-3,6,6),card);
                if(step>=76 || onePoint)
                    GUI.Label(new Rect(px-20,p.y-27,90,26),val.Value.ToString("0.#"),label);
                var hit=new Rect(px-10,p.y-10,20,20);
                if(step<76 && hit.Contains(Event.current.mousePosition))
                    GUI.Label(new Rect(x+w-163,y+6,160,28),$"第 {d.number} 天  {val:0.#}"+(target==""?" 处":" mm"),label);
                if(GUI.Button(hit,"",GUIStyle.none))
                {
                    if(target==""){details=d.number;scroll.y=(details-start)*40;}
                    else Select(d.point);
                }
            }
            if(!range.Any(r=>Y(r).HasValue))
                GUI.Label(new Rect(left+18,y+91,w-124,44),target==""?"暂无观测。开启检测和自动停车，完成巡检后查看记录。":"所选日期没有可测数据，请扩大日期范围或查看明细。",label);
        }
        void Table(float w,float h)
        {
            bool single=target!="";
            string[] headers=single?new[]{"模拟日","巡检状态","可见长度","变化量","测量质量","镜头","详情"}:
                new[]{"模拟日","巡检状态","裂缝","渗水","首次发现","待复核","停车","可测裂缝","详情"};
            float[] fractions=single?new[]{0f,.14f,.29f,.44f,.69f,.82f,.90f}:new[]{0f,.14f,.31f,.40f,.49f,.60f,.70f,.79f,.90f};
            float width=w-18;
            float Col(int i)=>fractions[i]*width+10;
            PatrolUI.Fill(new Rect(0,370,w,34),alt);
            for(int i=0;i<headers.Length;i++)
                GUI.Label(new Rect(Col(i),370,140,34),headers[i],muted);
            var expanded=details>0?days[details-1]:null;
            int extras=expanded==null?0:expanded.rows.Count+expanded.tasks.Length+1;
            scroll=GUI.BeginScrollView(new Rect(0,406,w,h-440),scroll,new Rect(0,0,width,40*(end-start+1)+36*extras));
            float y=0;
            for(int n=start;n<=end;n++)
            {
                var d=days[n-1];
                PatrolUI.Fill(new Rect(0,y,width,38),details==n?alt:card);
                string Num(int v)=>d.HasData?v.ToString():"—";
                string[] values=single?new[]{$"第 {n} 天",d.State,Value(d.point),d.Change,d.Quality,d.point==null?"—":Lens(d.point)}:
                    new[]{$"第 {n} 天",d.State,kind==2?"—":Num(d.cracks),kind==1?"—":Num(d.water),Num(d.first),Num(d.pending),Num(d.stops),kind==2?"—":Num(d.measured)};
                for(int i=0;i<values.Length;i++) GUI.Label(new Rect(Col(i),y,Col(i+1)-Col(i),38),values[i],label);
                if(GUI.Button(new Rect(Col(values.Length),y+3,width*.09f-8,31),details==n?"收起":"明细",button)) details=details==n?0:n;
                if(GUI.Button(new Rect(0,y,Col(values.Length)-4,38),"",GUIStyle.none))
                { if(single && d.point!=null) Select(d.point); else details=details==n?0:n; }
                y+=40;
                if(details!=n) continue;
                GUI.Label(new Rect(18,y,width-24,34),UnifiedPatrolBridge.VirtualDay(n)+"    /    "+
                    (d.rows.Count==0?"当前筛选下暂无观测":$"{d.rows.Count} 条观测    ·    点击查看原图及中心线"),muted);
                y+=36;
                foreach(string t in d.tasks)
                {
                    GUI.Label(new Rect(18,y,width-30,34),"任务  "+t+(data.done.Any(a=>a.taskId==t)?"   已完成":"   未完成"),muted);
                    y+=36;
                }
                foreach(var o in d.rows)
                {
                    if(GUI.Button(new Rect(16,y,width-30,31),$"{(d.point==o?"本日选用   ":"")}{Name(o)}     {Lens(o)}     {Quality(o)}     {Value(o)}     {data.TaskFor(o)}",button)) Select(o);
                    y+=36;
                }
            }
            GUI.EndScrollView();
            GUI.Label(new Rect(0,h-30,w,28),"— 表示没有适用数据。未检出不代表病害消失，可见长度变化不能直接推断裂缝实际生长或愈合。",muted);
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
            var choices=data.rows.Where(o=>o!=selected && PatrolDaily.Known(o) && o.archive==selected.archive).OrderBy(o=>o.day).ToList();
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
