using System;
using System.IO;
using System.Linq;
using UnityEngine;

namespace Yuetu.Inspection
{
    public sealed class ComparisonPanel : MonoBehaviour
    {
        public string experiment = "demo", archive = "A-day2", earlier = "2026-01-02", later = "2026-01-03";
        public string basePath;
        public Font labelFont;
        public Action onClose;
        public Source source;
        public bool visible = true;
        public string[] completedDays = new string[0];
        public string LastMessage => message;
        public bool HasImage(int index) => index >= 0 && index < 2 && images[index] != null;
        readonly Texture2D[] images = new Texture2D[2];
        readonly Observation[] rows = new Observation[2];
        readonly string[] captions = new string[2];
        string message;
        Vector2 scroll;
        bool advanced;
        Observation[] choices;
        int choice;
        public void SetChoices(Observation[] records)
        {
            choices=records;
            advanced=false;
            scroll=Vector2.zero;
            choice=0;
            if(records.Length>0) Pick(0);
        }

        void Pick(int index)
        {
            choice=index;
            archive=choices[index].archive;
            string[] dates=new Archive(basePath,experiment).All()
                .Where(o=>o.source==source && o.archive==archive)
                .Select(o=>o.day).Distinct().OrderBy(d=>d).ToArray();
            if(dates.Length>=2)
            {
                earlier=dates[0];
                later=dates[dates.Length-1];
            }
            else if(dates.Length==1)
            {
                var other=completedDays.LastOrDefault(d=>d!=dates[0]);
                if (string.IsNullOrEmpty(other))
                {
                    var replay = GetComponent<ThreeDayReplay>();
                    int total = replay ? replay.TotalDays : 3;
                    string alt = total >= 3 ? UnifiedPatrolBridge.VirtualDay(3) : UnifiedPatrolBridge.VirtualDay(1);
                    other = dates[0] == alt ? UnifiedPatrolBridge.VirtualDay(Math.Min(2, total)) : alt;
                }
                bool first=string.CompareOrdinal(dates[0],other)<0;
                earlier=first?dates[0]:other;
                later=first?other:dates[0];
            }
        }

        void Browse()
        {
            if(choices.Length==0)
                GUILayout.Label("暂无可对比的档案。返回行车控制，分别在两个日期完成巡检并保存同一处病害。");
            else
            {
                var item=choices[choice];
                string side=item.camera=="left"?"左墙":item.camera=="right"?"右墙":"前方";
                string type=item.category=="crack"?"裂缝":"渗水";
                GUILayout.BeginHorizontal();
                if(GUILayout.Button("上一处",GUILayout.Width(84)))
                { Pick((choice+choices.Length-1)%choices.Length); Refresh(); }
                GUILayout.Label($"{choice+1} / {choices.Length}    {side}   {Number(item.zM)} m    {type}");
                if(GUILayout.Button("下一处",GUILayout.Width(84)))
                { Pick((choice+1)%choices.Length); Refresh(); }
                GUILayout.EndHorizontal();
            }
        }

        public static Archive Open(string experiment)
        {
            return new Archive(Path.Combine(Application.persistentDataPath, "Inspection"), experiment);
        }

        void Start() { Refresh(); }
        void OnDestroy() { Clear(); }

        void Clear()
        {
            for (int i = 0; i < 2; ++i)
            {
                if (images[i]) Destroy(images[i]);
                images[i] = null;
                rows[i] = null;
                captions[i] = "";
            }
        }

        public void Refresh()
        {
            Clear();
            try
            {
                Archive.CheckDay(earlier);
                Archive.CheckDay(later);
                if (string.CompareOrdinal(earlier, later) >= 0 || string.IsNullOrWhiteSpace(archive))
                    throw new ArgumentException("请填写档案号，右侧日期须晚于左侧");
                var store = string.IsNullOrWhiteSpace(basePath) ? Open(experiment) : new Archive(basePath, experiment);
                var history = store.All().Where(r => r.archive == archive && r.source == source).ToList();
                for (int i = 0; i < 2; ++i)
                {
                    string day = i == 0 ? earlier : later;
                    var r = rows[i] = history.FirstOrDefault(o => o.day == day);
                    captions[i] = day + "   ";
                    if (r == null)
                    {
                        captions[i] += completedDays.Contains(day) ? "未检出" : "无巡检完成记录";
                        continue;
                    }
                    var camera = r.camera=="left"?"左侧镜头":r.camera=="right"?"右侧镜头":"前方镜头";
                    captions[i] += camera+"    "+TimeSpan.FromSeconds(r.capturedSec).ToString(@"hh\:mm\:ss");
                    if (File.Exists(store.Photo(r.id)))
                    {
                        var texture = new Texture2D(2, 2);
                        if (texture.LoadImage(File.ReadAllBytes(store.Photo(r.id)))) images[i] = texture;
                        else Destroy(texture);
                    }
                    if (!images[i]) captions[i] += "  缺图";
                }
                var a = rows[0];
                var b = rows[1];
                message = a == null || b == null ? "缺少当日观测" :
                    string.IsNullOrWhiteSpace(a.coverage) || a.coverage != b.coverage || a.camera != b.camera
                    ? "镜头或覆盖范围不可比" : "变化量    " + Values(b.lengthMm - a.lengthMm,
                        b.widthMm - a.widthMm, b.areaCm2 - a.areaCm2);
            }
            catch (Exception e) { Clear(); message = e.Message; }
        }

        static string Values(double? length, double? width, double? area)
        {
            return "长 " + Number(length) + " mm   宽 " + Number(width) + " mm   面积 " + Number(area) + " cm²";
        }

        static string Number(double? v) { return v.HasValue ? v.Value.ToString("0.###") : "—"; }

        static void Field(string label,ref string value)
        {
            GUILayout.BeginHorizontal();
            GUILayout.Label(label,GUILayout.Width(84));
            value=GUILayout.TextField(value);
            GUILayout.EndHorizontal();
        }

        void OnGUI()
        {
            if (!visible) return;
            var replay=GetComponent<ThreeDayReplay>();
            var ui=replay ? replay.Interface : null;
            ui?.BeginSheet(labelFont);
            var oldFont = GUI.skin.font;
            if (labelFont) GUI.skin.font = labelFont;
            GUILayout.BeginArea(new Rect(10,10,Screen.width-20,Screen.height-20), GUI.skin.box);

            GUILayout.BeginHorizontal();
            GUILayout.Label("实拍归档对比   /   双日检测照片");
            if (onClose != null && GUILayout.Button("返回记录与对比  Esc", ui?.Primary ?? GUI.skin.button, GUILayout.Width(156))) onClose();
            GUILayout.EndHorizontal();
            GUILayout.Label("数据来源：小车巡检实拍归档观测（不修改原始记录）。", ui?.Caption ?? GUI.skin.label);
            scroll = GUILayout.BeginScrollView(scroll);
            if(choices!=null)
            {
                if(!advanced) Browse();
                if(GUILayout.Button(advanced?"返回已有档案":"高级查询   /   手动填写编号和日期"))
                {
                    advanced=!advanced;
                    if(!advanced) GetComponent<ThreeDayReplay>().Bridge.OpenArchiveComparison();
                }
            }
            if(advanced || choices==null)
            {
                Field("实验编号",ref experiment);
                Field("档案编号",ref archive);
                Field("起始日",ref earlier);
                Field("截止日",ref later);
                if(GUILayout.Button("查询两天的照片")) Refresh();
            }
            if(choices==null || choices.Length>0 || advanced)
            {
                GUILayout.Label(message);
                if(rows[0]!=null && rows[1]!=null)
                    GUILayout.Label("对比值来自照片中的可见部分，视角和遮挡会影响测量。");
                GUILayout.BeginHorizontal();
                for (int i = 0; i < 2; ++i)
                {
                    GUILayout.BeginVertical(GUILayout.Width(Mathf.Max(110,(Screen.width-84)*.5f)));
                    GUILayout.Label(captions[i]);
                    if(images[i])
                    {
                        Rect box = GUILayoutUtility.GetRect(10, Mathf.Min(Screen.height*.45f,(Screen.width-84)*.28125f), GUILayout.ExpandWidth(true));
                        GUI.DrawTexture(box,images[i],ScaleMode.ScaleToFit);
                    }
                    var r = rows[i];
                    if (r != null) GUILayout.Label(Values(r.lengthMm, r.widthMm, r.areaCm2) + "\n" + r.missingReason);
                    GUILayout.EndVertical();
                }
                GUILayout.EndHorizontal();
            }
            GUILayout.EndScrollView();
            GUILayout.EndArea();
            GUI.skin.font = oldFont;
            ui?.EndSheet();
        }
    }
}
