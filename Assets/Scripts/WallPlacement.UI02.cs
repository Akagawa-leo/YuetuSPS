using System;
using UnityEngine;

public sealed partial class WallPlacement
{
    static readonly string[] Tabs = { "方案清单", "添加病害" };
    static readonly string[] Methods = { "输入坐标", "点击墙面" };
    int tab, method;
    int PlanDays => replay ? replay.TotalDays : ThreeDayReplay.ActiveTotalDays;
    PatrolUI UI => replay.Interface;

    public void OpenPlan()
    {
        replay.Pause();
        Open = true;
        SetTab(0);
    }

    public void ClosePlan()
    {
        Open = false;
        SetTab(0);
    }

    public void OpenAddForm() { if (!Locked) SetTab(1); }

    void SetTab(int value)
    {
        picking = confirming = false;
        scroll = Vector2.zero;
        tab = value;
    }

    internal void CheckStarts(Action<int,string> check)
    {
        foreach (var r in config.items)
        {
            check(r.growth[0].second, r.id + " " + r.type);
            if (r.seepage?.Length > 0) check(r.seepage[0].second, r.id + " 渗水");
        }
    }

    internal void DrawMarkerToggle()
    {
        labels = GUILayout.Toggle(labels, "显示手动病害编号");
    }

    void OnGUI()
    {
        if (!Open) return;
        var layout = PatrolLayout.Current(610);
        replay.ActivePanelRect = layout.Pixels;
        var e = Event.current;
        if (e.type == EventType.KeyDown && e.keyCode == KeyCode.Escape)
        {
            if (picking || confirming) picking = confirming = false;
            else ClosePlan();
            e.Use();
        }
        if (!Open) return;
        if (picking && !Locked && e.type == EventType.MouseDown && e.button == 0 &&
            !layout.Pixels.Contains(e.mousePosition))
        {
            var p = e.mousePosition;
            Click(replay.lens.ScreenPointToRay(new Vector3(p.x, Screen.height - p.y, 0)));
            e.Use();
        }

        UI.Begin(layout, replay.labelFont, "病害管理", Locked ? "方案已锁定" : $"手动添加  /  {Count} 处");
        GUILayout.BeginHorizontal();
        if (GUILayout.Button("返回回放")) ClosePlan();
        if (GUILayout.Button("隧道概览")) replay.ShowOverview();
        GUILayout.EndHorizontal();
        if (!Locked && !confirming)
        {
            int selected = GUILayout.Toolbar(tab, Tabs);
            if (selected != tab) SetTab(selected);
        }
        scroll = GUILayout.BeginScrollView(scroll);
        if (confirming)
        {
            UI.Section("锁定前确认");
            GUILayout.Label($"将保存 {Count} 处手动病害的位置、出现日期和演化曲线。锁定后需复制草稿才能修改。");
            if (GUILayout.Button("保存并锁定", UI.Primary) && Confirm(DirectoryPath)) SetTab(0);
            if (GUILayout.Button("继续编辑")) confirming = false;
            if (message.StartsWith("保存失败")) GUILayout.Label(message);
            DrawItems(true);
        }
        else if (Locked || tab == 0) DrawSummary();
        else DrawForm();
        GUILayout.EndScrollView();
        UI.End();
    }

    void DrawSummary()
    {
        if (Locked)
        {
            GUILayout.Label(config.experiment, UI.Caption);
            if (GUILayout.Button("复制为新草稿"))
            {
                config.experiment = null;
                draftKey = Guid.NewGuid().ToString("N");
                message = "已复制，原方案仍保留在本地。";
            }
        }
        else if (Count > 0)
        {
            if (GUILayout.Button("确认并锁定手动方案", UI.Primary)) confirming = true;
        }
        else if (GUILayout.Button("读取上次锁定的手动方案")) LoadLatest(DirectoryPath);
        if (message != InitialHint) GUILayout.Label(message, UI.Caption);
        UI.Section("固定点位    /    查看时跳到首次出现时间");
        replay.DrawPlan(true);
        GUILayout.Label("预设点位不可移除。显示比例用于模拟演化。", UI.Caption);
        if (!Locked)
        {
            bool coupledFixed = GUILayout.Toggle(replay.FixedCrackCoupled, "启用 C001 裂缝渗水物理联动");
            if (coupledFixed != replay.FixedCrackCoupled) replay.SetFixedCrackCoupled(coupledFixed);
        }
        if (ThreeDayReplay.SolverLab && !Locked && replay.Bridge.CrackLabView)
        {
            bool include = GUILayout.Toggle(replay.Bridge.CrackLabEnabled, "启用 22 m 处分叉裂缝");
            if (include != replay.Bridge.CrackLabEnabled) replay.Bridge.SetCrackLabEnabled(include);
        }
    }

    internal void DrawItems(bool managing)
    {
        if (Count == 0) return;
        UI.Section(Locked ? "手动病害   /   已锁定" : "手动病害   /   草稿");
        int remove = -1;
        for (int i = Count - 1; i >= 0; i--)
        {
            var r = config.items[i];
            string state = r.graphic.activeSelf ? Describe(r,replay.Seconds) : "未出现";
            if (replay.PlanCard(r.id + "   " + r.type, r.wall, r.metres, r.growth[0].second, state, managing))
                Focus(r.position, (Surface)Array.IndexOf(sides,r.wall));
            if (!managing) continue;
            GUILayout.BeginHorizontal();
            string axis = r.wall == sides[2] ? "横向 X" : "高度";
            string leak = "";
            if (r.seepage?.Length > 0)
            {
                leak = r.coupling != null && r.coupling.enabled
                    ? $"   ·   耦合渗水 {ReplayPlan.When(r.seepage[0].second)} (水头 {r.coupling.headM:0.0} m · {r.coupling.peakPressurePa/1000f:0.0} kPa)"
                    : "   ·   渗水 " + ReplayPlan.When(r.seepage[0].second);
            }
            GUILayout.Label(axis + " " + F(r.heightOrX) + " m" + leak, UI.Caption);
            if (!Locked && !confirming && GUILayout.Button("移除", GUILayout.Width(56))) remove = i;
            GUILayout.EndHorizontal();
        }
        if (remove >= 0) Remove(remove);
    }

    void DrawForm()
    {
        UI.Section("病害类型");
        kind = GUILayout.Toolbar(kind, types);
        if (kind == 0)
        {
            delayed = GUILayout.Toggle(delayed, "裂缝发展后物理联动渗水（水力耦合）");
            if (delayed) GUILayout.Label("按裂缝开度、分叉与当地地下水头计算突破时刻及湿化反馈。", UI.Caption);
        }
        UI.Section("首次出现日期   /   当天 00:00");
        first = Mathf.Clamp(first, 1, PlanDays);
        int d = ReplayPlan.ChooseDay(first, PlanDays);
        if (d != first) Select(kind == 1, d);
        UI.Section("添加方式");
        int selected = GUILayout.Toolbar(method, Methods);
        if (method != selected) { picking = false; method = selected; message = InitialHint; }
        if (method == 1)
        {
            GUILayout.Label("右键拖动转向，WASD / QE 移动，滚轮前后。");
            if (GUILayout.Button(picking ? "结束点选  /  Esc" : "开始点选墙面", UI.Primary))
            {
                picking = !picking;
                message = picking ? "点击面板外的墙面，可连续添加。" : "已结束点选";
            }
        }
        else
        {
            int next = GUILayout.Toolbar(side, sides);
            if (next != side) { side = next; offset = side == 2 ? "0" : "3.2"; }
            z = Field("里程 Z (m)", z);
            offset = Field(side == 2 ? "横向 X (m)" : "高度 Y (m)", offset);
            GUILayout.Label("里程 0–" + F(end) + " m    /    " + (side == 2 ? "横向 −6 至 6 m" : "高度 0–10 m"), UI.Caption);
            GUILayout.BeginHorizontal();
            if (GUILayout.Button("定位预览")) Coordinates((Surface)side,z,offset,true);
            if (GUILayout.Button("添加到方案", UI.Primary) && Coordinates((Surface)side,z,offset))
                Focus(config.items[Count-1].position,(Surface)side);
            GUILayout.EndHorizontal();
        }
        if (message != InitialHint) GUILayout.Label(message);
        if (Count > 0 && GUILayout.Button($"查看并确认方案   ·   已添加 {Count} 处")) SetTab(0);
    }

    const string InitialHint = "选择点选模式，或输入坐标后添加";
}
