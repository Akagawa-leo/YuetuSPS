using System;
using System.IO;
using UnityEngine;

public partial class ThreeDayReplay
{
    bool moreTools;
    internal static readonly bool SolverLab = Array.IndexOf(Environment.GetCommandLineArgs(), "-fullTunnelLab") >= 0;
    internal int WaterStart => UsesLongCurve ? MonthEvolution.Onset + 1 :
        ReplayPlan.Start(1 + Array.FindIndex(data.days, d => d.seepage));

    void DrawTimeline()
    {
        DrawUnifiedConsole();
    }

    public int NextAppearance() => NextAppearance(out _);

    int NextAppearance(out string upcoming)
    {
        int next = PlanEndTime + 1;
        string name = "";
        void Check(int s, string title)
        {
            if (s <= Seconds || s >= next || s > PlanEndTime) return;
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
                string st = site.FirstVisible > PlanEndTime ? "超出周期" : site.surface.enabled ? "已出现" : "未出现";
                if (PlanCard(site.id + "   " + type, side, site.z, site.FirstVisible, st, managing))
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
            string clState = Bridge.FirstCrackSecond > PlanEndTime ? "超出周期" : count > 0 ? "已出现" : "未出现";
            if (PlanCard("CL-001   分叉裂缝", "右墙", UnifiedPatrolBridge.CrackLabMileageM,
                Bridge.FirstCrackSecond, clState, managing))
                FocusSite(new Vector3(0, UnifiedPatrolBridge.CrackLabHeightM, UnifiedPatrolBridge.CrackLabMileageM), 1);
        }
        string waterState = WaterStart > PlanEndTime ? "超出周期" : water.enabled ? "已出现" : "未出现";
        if (PlanCard(data.water.id + "   渗水", "右墙", data.water.metres, WaterStart, waterState, managing)) Look(1);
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
        if (TotalDays <= 3 && Month == null && GUILayout.Button("导出原始三天样图（不含手动病害）"))
        {
            try { Export(); status = "已导出至 LocalData / 采图结果"; }
            catch (Exception e) { Debug.LogException(e); status = "导出失败，请查看控制台"; }
        }
        GUILayout.Label("右键转向   ·   WASD / QE 移动   ·   滚轮前后", Interface.Caption);
        if (status.Length > 0) GUILayout.Label(status);
    }
}
