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
                    captions[i] += r.category + "  " + r.camera + "  " + r.capturedSec + " s";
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

        void OnGUI()
        {
            if (!visible) return;
            var oldFont = GUI.skin.font;
            if (labelFont) GUI.skin.font = labelFont;
            GUILayout.BeginArea(new Rect(8, 84, Mathf.Min(840, Screen.width - 16), Screen.height - 92), GUI.skin.box);
            scroll = GUILayout.BeginScrollView(scroll);
            GUILayout.BeginHorizontal();
            GUILayout.Label("双日期对比    实验 / 档案 / 起始日 / 截止日    " + source);
            if (onClose != null && GUILayout.Button("返回巡检", GUILayout.Width(96))) onClose();
            GUILayout.EndHorizontal();
            GUILayout.BeginHorizontal();
            experiment = GUILayout.TextField(experiment);
            archive = GUILayout.TextField(archive);
            earlier = GUILayout.TextField(earlier);
            later = GUILayout.TextField(later);
            if (GUILayout.Button("查询")) Refresh();
            GUILayout.EndHorizontal();
            GUILayout.BeginHorizontal();
            for (int i = 0; i < 2; ++i)
            {
                GUILayout.BeginVertical(GUILayout.Width(Mathf.Min(390, Screen.width * .43f)));
                GUILayout.Label(captions[i]);
                Rect box = GUILayoutUtility.GetRect(10, 200, GUILayout.ExpandWidth(true));
                if (images[i]) GUI.DrawTexture(box, images[i], ScaleMode.ScaleToFit);
                var r = rows[i];
                if (r != null) GUILayout.Label(Values(r.lengthMm, r.widthMm, r.areaCm2) + "\n" + r.missingReason);
                GUILayout.EndVertical();
            }
            GUILayout.EndHorizontal();
            GUILayout.Label(message);
            GUILayout.EndScrollView();
            GUILayout.EndArea();
            GUI.skin.font = oldFont;
        }
    }
}
