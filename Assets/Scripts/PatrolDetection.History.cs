using System;
using System.IO;
using UnityEngine;

public sealed partial class PatrolDetection
{
    bool viewing;
    bool showCentreline,showIdentifiers;
    int selected;
    Vector2 listScroll,detailScroll;
    Texture2D photo;
    string currentPhoto,reviewNote;
    public bool ViewingArchive => viewing;
    static string Short(string value) => string.IsNullOrEmpty(value)?"待复核":value.Substring(0,Math.Min(10,value.Length));
    static string Side(string wall) => wall=="left"?"左墙":wall=="right"?"右墙":wall=="crown"?"顶部":"未知";
    static string Decision(string d) => d=="matched"?"沿用档案":d=="new"?"新建档案":d=="manual"?"人工确认":"待复核";
    public void OpenHistory()
    {
        if(Saving) return;
        replay.Pause();
        selected=Math.Max(0,Archive.Rows.Count-1);
        viewing=true;reviewNote="";
    }
    public void CloseHistory()
    {
        viewing=false;
        if(photo) Destroy(photo);
        photo=null;currentPhoto=null;
    }
    void Choose(PatrolArchive.Observation row,string id)
    {
        try { Archive.Resolve(row,id);replay.DailyDataChanged();reviewNote="已保存复核决定"; }
        catch(Exception ex){reviewNote=ex.Message;}
    }
    public void HistoryPanel()
    {
        var ui=replay.Interface;
        ui.BeginSheet(replay.labelFont);
        GUILayout.BeginArea(new Rect(12,10,Screen.width-24,Screen.height-20));
        GUILayout.BeginHorizontal();
        GUILayout.Label("停车记录   /   实验 "+Short(session)+"   ·   "+Archive.Rows.Count+" 条观测");
        if(GUILayout.Button("返回记录  Esc",ui.Primary,GUILayout.Width(140))) CloseHistory();
        GUILayout.EndHorizontal();
        if(Archive.Rows.Count>0) GUILayout.Label("选择左侧记录，核对原图、位置和测量结果。返回后车辆保持暂停。",ui.Caption);
        if(Archive.Rows.Count==0)
            GUILayout.Label("还没有停车记录。返回行车控制，开启检测和自动停车，再出发。");
        else
        {
            GUILayout.BeginHorizontal();
            listScroll=GUILayout.BeginScrollView(listScroll,GUILayout.Width(Mathf.Min(260,Screen.width*.4f)));
            var entry=new GUIStyle(GUI.skin.button){fixedHeight=56};
            var activeEntry=new GUIStyle(ui.Primary){fixedHeight=56};
            for(int i=Archive.Rows.Count-1;i>=0;i--)
            {
                var row=Archive.Rows[i];
                var title=$"{(row.group=="water"?"渗水":"裂缝")}  ·  第 {row.day} 天\n{Side(row.wall)}  {row.point.z:F2} m   {Decision(row.decision)}";
                if(GUILayout.Button(title,i==selected?activeEntry:entry))
                { selected=i;reviewNote="";detailScroll=Vector2.zero; }
            }
            GUILayout.EndScrollView();
            var r=Archive.Rows[selected];
            detailScroll=GUILayout.BeginScrollView(detailScroll);
            GUILayout.Label($"第 {r.day} 天    {(r.group=="water"?"渗水":"裂缝")}    {Decision(r.decision)}   ·   {(r.confirmed?"停稳复核命中":"需核查")}");
            showIdentifiers=GUILayout.Toggle(showIdentifiers,"查看档案和观测编号");
            if(showIdentifiers) GUILayout.Label($"档案  {r.archive}\n观测  {r.observation}");
            GUILayout.Label($"{Side(r.wall)}   X {r.point.x:F2}    Y {r.point.y:F2}    Z {r.point.z:F2} m");
            GUILayout.Label($"采集里程 {r.vehicleMetres:F2} m   {new[]{"前","左","右"}[r.channel]}镜头   帧 {r.frame}   置信度 {r.confidence:F3}");
            if(r.method=="fine-line" || r.method=="stain")
                GUILayout.Label("虚拟场景图像规则 · "+(r.method=="fine-line"?"细线":"水迹")+" · 分数未经概率标定");
            if(r.method=="ttd-sim")
                GUILayout.Label("TTD 实拍预训练 · 虚拟场景微调 · 分割分数仅供复核");
            if(r.label=="crack")
                GUILayout.Label(r.length!=null && r.length.millimetres>0?r.length.Summary:
                    "不可测 · "+(string.IsNullOrEmpty(r.length?.reason)?"无测量数据":r.length.reason));
            if(r.decision=="review")
            {
                foreach(string id in r.candidates)
                    if(Archive.CanResolve(r,id) && GUILayout.Button("确认沿用 "+Short(id))) Choose(r,id);
                if(r.decision=="review" && GUILayout.Button("确认为独立新档案")) Choose(r,"");
            }
            if(!string.IsNullOrEmpty(reviewNote)) GUILayout.Label(reviewNote);
            string path=Path.Combine(r.folder,r.photo);
            if(viewing && currentPhoto!=path)
            {
                if(photo) Destroy(photo);
                currentPhoto=path;photo=null;
                if(Path.GetFileName(r.photo)==r.photo && File.Exists(path))
                {
                    try
                    {
                        photo=new Texture2D(2,2);
                        if(!photo.LoadImage(File.ReadAllBytes(path))) {Destroy(photo);photo=null;}
                    }
                    catch(Exception e){ if(photo) Destroy(photo);photo=null;Debug.LogWarning(e.Message); }
                }
            }
            if(photo)
            {
                float w=Mathf.Clamp(Screen.width-338,180,960);
                bool measured=r.length?.millimetres>0 && r.length.segments!=null;
                if(measured) showCentreline=GUILayout.Toggle(showCentreline,"显示测量中心线");
                float scale=w/photo.width;
                Rect area=GUILayoutUtility.GetRect(w,photo.height*scale,GUILayout.ExpandWidth(false));
                GUI.DrawTexture(area,photo);
                if(measured && showCentreline && Event.current.type==EventType.Repaint)
                {
                    var matrix=GUI.matrix;
                    var color=GUI.color;
                    GUI.color=Color.cyan;
                    foreach(var e in r.length.segments)
                    {
                        Vector2 a=area.position+e.a*scale,dir=(e.b-e.a)*scale;
                        GUIUtility.RotateAroundPivot(Mathf.Atan2(dir.y,dir.x)*Mathf.Rad2Deg,a);
                        GUI.DrawTexture(new Rect(a.x,a.y-1,dir.magnitude+0.5f,2),Texture2D.whiteTexture);
                        GUI.matrix=matrix;
                    }
                    GUI.color=color;
                }
            }
            else GUILayout.Label("原图缺失或无法读取");
            GUILayout.EndScrollView();
            GUILayout.EndHorizontal();
        }
        GUILayout.EndArea();
        ui.EndSheet();
    }
}
