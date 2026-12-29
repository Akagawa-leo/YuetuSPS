using System;
using System.IO;
using UnityEngine;

public partial class ThreeDayReplay
{
    bool moreTools;
    internal static readonly bool SolverLab = Array.IndexOf(Environment.GetCommandLineArgs(), "-fullTunnelLab") >= 0;
    int WaterStart => Long ? MonthEvolution.Onset + 1 :
        ReplayPlan.Start(1 + Array.FindIndex(data.days, d => d.seepage));

    void DrawTimeline()
    {
        int total = EndTime / ReplayPlan.Day + 1;
        var layout = PatrolLayout.Current(624);
        ActivePanelRect = layout.Pixels;
        string mode = Bridge.FullTunnelActive ? "全隧道实验" : Month != null ? $"预生成方案  ·  {Month.seed}" : $"固定方案  /  {total} 天";
        Interface.Begin(layout, labelFont, "病害回放", mode);
        bool draft = placement.Count > 0 && !placement.Locked;
        GUILayout.BeginHorizontal();
        if (Month == null && GUILayout.Button(draft ? "确认病害方案" : "病害管理")) placement.OpenPlan();
        bool enabledBefore = GUI.enabled;
        GUI.enabled = enabledBefore && !draft && !Bridge.FullTunnelActive;
        if (GUILayout.Button("进入小车巡检", Interface.Primary)) Rig.Enter();
        GUI.enabled = enabledBefore;
        GUILayout.EndHorizontal();
        if (draft) GUILayout.Label("请先锁定手动病害，再开始巡检。", Interface.Caption);
        else if (!Bridge.FullTunnelActive)
            GUILayout.Label(Month==null?"病害管理可布置病害，小车巡检可识别并拍照。":"小车巡检会沿轨道识别并记录病害。",Interface.Caption);
        scroll = GUILayout.BeginScrollView(scroll);

        GUILayout.BeginHorizontal();
        GUILayout.Label(ReplayPlan.When((int)Seconds), Interface.Clock, GUILayout.Height(36));
        GUILayout.Label(Playing ? "播放中" : Seconds >= EndTime ? "已结束" : "已暂停", Interface.Value);
        GUILayout.EndHorizontal();
        int target = ReplayPlan.ChooseDay(day, total);
        if (target != day) Seek(ReplayPlan.Start(target));
        int start = ReplayPlan.Start(day);
        float within = Mathf.Min(ReplayPlan.Day - 1, (float)(Seconds - start));
        float value = GUILayout.HorizontalSlider(within, 0, ReplayPlan.Day - 1);
        if (value != within) Seek(start + Math.Round(value));
        GUILayout.BeginHorizontal();
        GUILayout.Label("00:00", Interface.Caption);
        GUILayout.Label("当日时间轴   ·   23:59:59", Interface.Value);
        GUILayout.EndHorizontal();
        GUILayout.BeginHorizontal();
        if (GUILayout.Button("− 1 小时")) Seek(Seconds - 3600);
        if (GUILayout.Button(Playing ? "暂停" : Seconds >= EndTime ? "重新播放" : "播放", Interface.Primary))
        {
            if (Playing) Pause(); else PlayAt(speed, adaptive);
        }
        if (GUILayout.Button("+ 1 小时")) Seek(Seconds + 3600);
        GUILayout.EndHorizontal();
        speed = GUILayout.Toolbar(speed, captions);
        adaptive = GUILayout.Toggle(adaptive, "接近病害出现时间时减速");

        int next = NextAppearance(out string upcoming);
        if (next <= EndTime)
        {
            if (GUILayout.Button("跳至 " + upcoming + "   ·   " + ReplayPlan.When(next))) Seek(next);
        }
        else GUILayout.Label("所有预设病害均已出现", Interface.Caption);

        GUILayout.BeginHorizontal();
        Interface.Section("病害清单");
        if (GUILayout.Button("隧道概览", GUILayout.Width(88))) Look(2);
        GUILayout.EndHorizontal();
        DrawPlan(false);
        Bridge.ShowAnnotations = GUILayout.Toggle(Bridge.ShowAnnotations, "显示病害位置标注");
        if (placement.Count > 0) placement.DrawMarkerToggle();
        if (Month == null)
        {
            bool coupledFixed = GUILayout.Toggle(FixedCrackCoupled, "C001 裂缝渗水物理联动");
            if (coupledFixed != FixedCrackCoupled) SetFixedCrackCoupled(coupledFixed);
            if (GUILayout.Button(Bridge.FullTunnelActive ? "停止全隧道求解" : "启动全隧道求解"))
                Bridge.ToggleFullTunnel();
            GUILayout.Label("开启后独立计时，可能新增裂缝。关闭后可巡检。", Interface.Caption);
        }
        if ((!Long || placement.Count > 0) && GUILayout.Button(moreTools ? "收起导出选项" : "导出数据与样图")) moreTools = !moreTools;
        if (moreTools) ExportTools();
        GUILayout.EndScrollView();
        Interface.End();
    }

    public int NextAppearance() => NextAppearance(out _);

    int NextAppearance(out string upcoming)
    {
        int next = EndTime + 1;
        string name = "";
        void Check(int s, string title)
        {
            if (s <= Seconds || s >= next) return;
            next = s;
            name = title;
        }
        if (Month != null)
        {
            foreach (var site in Month.sites) Check(site.FirstVisible, site.id);
        }
        else
        {
            if (FixedCrackCoupled && FixedCrackSeepage != null && FixedCrackSeepage.Length > 0)
                Check(FixedCrackSeepage[0].second, data.crack.id + " 联动渗水");
            Check(WaterStart, data.water.id + " 渗水");
            if (Bridge.CrackLabEnabled) Check(Bridge.FirstCrackSecond, "CL-001 起裂");
            placement.CheckStarts(Check);
        }
        upcoming = name;
        return next;
    }

    internal void DrawPlan(bool managing)
    {
        if (Month != null)
        {
            foreach (var site in Month.sites)
            {
                string side = site.wall == "left" ? "左墙" : "右墙";
                string type = site.category == "water" ? "渗水" : "裂缝";
                if (PlanCard(site.id + "   " + type, side, site.z, site.FirstVisible,
                    site.surface.enabled ? "已出现" : "未出现", managing))
                    FocusSite(site.centre, side == "左墙" ? -1 : 1);
            }
            return;
        }
        string crackMeta = fixedCrackMesh && fixedCrackMesh.VisibleSegments > 0
            ? $"{fixedCrackMesh.VisibleSegments}段 · {fixedCrackMesh.VisibleBranchSegments}分叉"
            : $"显示 {Mathf.RoundToInt(fraction*100)}%";
        if (FixedCrackCoupled && FixedCrackCoupling != null && FixedCrackCoupling.enabled)
        {
            float cWet = ReplayGrowth.At(FixedCrackSeepage, Seconds);
            crackMeta += cWet > 0f
                ? $" · 联动渗水 {Mathf.RoundToInt(cWet*100)}%"
                : (FixedCrackCoupling.breakthroughSecond >= 0 ? " · 渗水待突破" : "");
        }
        if (PlanCard(data.crack.id + "   裂缝", "右墙", data.crack.metres, 0, crackMeta, managing)) Look(0);
        if (Bridge.CrackLabEnabled && Bridge.CrackLabView)
        {
            int count = Bridge.CrackLabView.DisplayedEdges;
            if (PlanCard("CL-001   分叉裂缝", "右墙", UnifiedPatrolBridge.CrackLabMileageM,
                Bridge.FirstCrackSecond, count > 0 ? "已出现" : "未出现", managing))
                FocusSite(new Vector3(0, UnifiedPatrolBridge.CrackLabHeightM, UnifiedPatrolBridge.CrackLabMileageM), 1);
        }
        if (PlanCard(data.water.id + "   渗水", "右墙", data.water.metres, WaterStart,
            water.enabled ? "已出现" : "未出现", managing)) Look(1);
        placement.DrawItems(managing);
    }

    void FocusSite(Vector3 point, int side)
    {
        lens.transform.SetPositionAndRotation(new Vector3(side * 3, point.y, point.z),
            Quaternion.Euler(0, side * 90, 0));
    }

    internal bool PlanCard(string title, string wall, float metres, int onset, string state, bool managing)
    {
        GUILayout.BeginHorizontal(Interface.Card);
        GUILayout.BeginVertical();
        GUILayout.BeginHorizontal();
        GUILayout.Label(title);
        GUILayout.Label(state, Interface.Value);
        GUILayout.EndHorizontal();
        GUILayout.Label($"{wall} {metres:0.##} m   ·   {ReplayPlan.When(onset)}", Interface.Caption);
        GUILayout.EndVertical();
        bool focus = GUILayout.Button(managing ? "查看" : "定位", GUILayout.Width(56));
        GUILayout.EndHorizontal();
        if (focus && managing) { Seek(onset); placement.ClosePlan(); }
        return focus;
    }

    void ExportTools()
    {
        if (placement.Count > 0 && GUILayout.Button("导出手动病害逐小时演化"))
        {
            try { placement.Offline(Path.Combine(Output,"../演化记录")); status="已保存至 LocalData / 演化记录"; }
            catch(Exception e) { Debug.LogException(e); status="导出失败"; }
        }
        if (!Long && GUILayout.Button("导出原始三天样图（不含手动病害）"))
        {
            try { Export(); status = "已导出至 LocalData / 采图结果"; }
            catch (Exception e) { Debug.LogException(e); status = "导出失败，请查看控制台"; }
        }
        GUILayout.Label("右键转向   ·   WASD / QE 移动   ·   滚轮前后", Interface.Caption);
        if (status.Length > 0) GUILayout.Label(status);
    }
}
