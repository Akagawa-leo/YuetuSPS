using System;
using System.Collections.Generic;
using System.IO;
using UnityEngine;

public sealed partial class WallPlacement
{
    public enum PlanPage { Home, Add, RandomPreview, Restore, More }

    static readonly string[] Methods = { "点墙面", "输入坐标" };
    static readonly string[] SizeLabels = { "小 (0.75×)", "标准 (1.0×)", "大 (1.35×)" };
    static readonly float[] SizeValues = { 0.75f, 1.0f, 1.35f };

    PlanPage page = PlanPage.Home;
    int method = 1; // default coordinate input; user can switch to click-wall cleanly
    bool exitDraftConfirm, clearDraftConfirm, regenConfirm;
    string pendingDeletePath = "", pendingDeleteLabel = "";

    // Random preview state (UI05.2)
    string randSeedInput = "82631", randCountInput = "12", randNotice = "";
    RandomMonth.PreviewSummary randPreview;

    // Restore state (UI05.3)
    List<SavedManualConfigSummary> savedConfigs;
    string restoreNotice = "";

    // More / file import state (UI05.4)
    string importPathInput = "", importError = "", importNotice = "";
    PlanFileImporter.ImportPreview importPreview;

    public PlanPage CurrentPage => page;
    public RandomMonth.PreviewSummary CurrentRandomPreview => randPreview;
    public PlanFileImporter.ImportPreview CurrentImportPreview => importPreview;
    public string LastImportError => importError;
    public string LastRestoreNotice => restoreNotice;
    public bool ShowingExitDraftConfirm => exitDraftConfirm;
    public bool ShowingSaveConfirm => confirming;
    public bool IsPicking => picking;

    int PlanDays => replay ? replay.TotalDays : ThreeDayReplay.ActiveTotalDays;
    PatrolUI UI => replay.Interface;

    public void OpenPlan()
    {
        replay.Pause();
        Open = true;
        SetPage(PlanPage.Home);
    }

    public void ClosePlan()
    {
        Open = false;
        ClearModals();
        ClearPreviewMarker();
        page = PlanPage.Home;
        scroll = Vector2.zero;
    }

    public void OpenAddForm()
    {
        if (!Open) OpenPlan();
        if (!Locked) SetPage(PlanPage.Add);
    }

    public void OpenRandomPreview()
    {
        if (!Open) OpenPlan();
        SetPage(PlanPage.RandomPreview);
    }

    public void OpenRestoreView()
    {
        if (!Open) OpenPlan();
        SetPage(PlanPage.Restore);
    }

    public void OpenMoreView()
    {
        if (!Open) OpenPlan();
        SetPage(PlanPage.More);
    }

    void ClearModals()
    {
        picking = confirming = exitDraftConfirm = clearDraftConfirm = regenConfirm = false;
        pendingDeletePath = "";
        pendingDeleteLabel = "";
    }

    void SetPage(PlanPage target)
    {
        ClearModals();
        scroll = Vector2.zero;
        page = target;
        if (target == PlanPage.Home)
        {
            ClearPreviewMarker();
        }
        else if (target == PlanPage.RandomPreview)
        {
            randSeedInput = (replay.Month != null ? replay.Month.seed : 82631).ToString();
            randCountInput = (replay.Month != null ? replay.Month.defectCount : 12).ToString();
            randNotice = "";
            RefreshRandomPreview();
        }
        else if (target == PlanPage.Restore)
        {
            restoreNotice = "";
            savedConfigs = ExperimentCatalog.ListManualConfigs(DirectoryPath);
        }
        else if (target == PlanPage.More)
        {
            importError = "";
            importNotice = "";
            importPreview = null;
        }
    }

    public void RequestRandomPreview(int seed, int count)
    {
        randSeedInput = Math.Max(1, seed).ToString();
        randCountInput = Math.Clamp(count, 4, 20).ToString();
        RefreshRandomPreview();
    }

    public void RefreshRandomPreview()
    {
        if (!int.TryParse((randSeedInput ?? "").Trim(), out int s) || s < 1)
        {
            randNotice = "随机种子需为正整数（如 82631）。";
            randPreview = null;
            return;
        }
        if (!int.TryParse((randCountInput ?? "").Trim(), out int c) || c < 4 || c > 20)
        {
            randNotice = "病害数量需在 4–20 处之间。";
            randPreview = null;
            return;
        }
        randPreview = RandomMonth.ComputePreview(this, s, c, PlanDays);
        randNotice = $"已生成种子 #{s} 的分布预览（尚未改动当前隧道）。";
    }

    public void CancelRandomPreview()
    {
        randPreview = null;
        regenConfirm = false;
        SetPage(PlanPage.Home);
        message = "已取消随机预览，原方案保持不变。";
    }

    public bool ConfirmApplyRandomPreview()
    {
        if (randPreview == null) RefreshRandomPreview();
        if (randPreview == null) return false;
        int s = randPreview.seed;
        int c = Math.Clamp(randPreview.totalCount, 4, 20);
        replay.ApplyRandomPreservingManual(s, c);
        randPreview = null;
        regenConfirm = false;
        SetPage(PlanPage.Home);
        message = Count > 0
            ? $"已应用随机方案（#{s} · {c} 处），同时保留了 {Count} 处手动布置。"
            : $"已应用随机方案（#{s} · {c} 处）。";
        return true;
    }

    public bool ValidateImportPath(string path)
    {
        importPathInput = path ?? "";
        importNotice = "";
        bool ok = PlanFileImporter.ValidateFile(
            importPathInput, PlanDays,
            (w, m, h) => Resolve((Surface)w, m, h, out _),
            out importPreview, out importError);
        return ok;
    }

    public bool ConfirmImportValidated()
    {
        if (importPreview == null) return false;
        bool ok = LoadFromValidatedImport(importPreview.filePath, out string err);
        if (ok)
        {
            importPreview = null;
            importError = "";
            SetPage(PlanPage.Home);
            message = "已从文件恢复病害方案。";
        }
        else
        {
            importError = err;
        }
        return ok;
    }

    /// <summary>
    /// UI05.5 Esc step-by-step back navigation:
    /// 1) cancel wall picking -> 2) close active modal -> 3) return from sub-page to Home ->
    /// 4) if unsaved draft exists on Home, prompt explicit choice; else close Defect Management.
    /// </summary>
    public void BackStep()
    {
        if (picking)
        {
            picking = false;
            message = "已取消点选墙面，停留在添加页。";
            return;
        }
        if (confirming || exitDraftConfirm || clearDraftConfirm || regenConfirm || !string.IsNullOrEmpty(pendingDeletePath))
        {
            ClearModals();
            return;
        }
        if (page != PlanPage.Home)
        {
            if (page == PlanPage.RandomPreview) CancelRandomPreview();
            else SetPage(PlanPage.Home);
            return;
        }
        if (Count > 0 && !Locked)
        {
            exitDraftConfirm = true;
            return;
        }
        ClosePlan();
    }

    internal void CheckStarts(Action<int, string> check)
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
        DrawPreviewOverlay();
        var layout = PatrolLayout.Current(648);
        replay.ActivePanelRect = layout.Pixels;
        var e = Event.current;
        if (e.type == EventType.KeyDown && e.keyCode == KeyCode.Escape)
        {
            e.Use();
            BackStep();
            return;
        }
        if (!Open) return;
        if (picking && !Locked && page == PlanPage.Add && e.type == EventType.MouseDown && e.button == 0 &&
            !layout.Pixels.Contains(e.mousePosition))
        {
            var p = e.mousePosition;
            Click(replay.lens.ScreenPointToRay(new Vector3(p.x, Screen.height - p.y, 0)));
            e.Use();
        }

        string title, location, purpose, backLabel;
        switch (page)
        {
            case PlanPage.Add:
                title = "手动添加病害";
                location = "主操作台 > 病害管理 > 手动添加";
                purpose = "按三步选类型、定位置、设出现日期与大小，可先预览再添加。";
                backLabel = "← 返回病害列表  Esc";
                break;
            case PlanPage.RandomPreview:
                title = "随机生成预览";
                location = "主操作台 > 病害管理 > 随机生成";
                purpose = "预览随机点位的数量、左右分布和尺寸，确认后再应用，取消不改场景。";
                backLabel = "← 取消并返回列表  Esc";
                break;
            case PlanPage.Restore:
                title = "恢复上次手动布置";
                location = "主操作台 > 病害管理 > 恢复布置";
                purpose = "查看本机最近保存的手动布置预览，确认后恢复（不覆盖未保存草稿）。";
                backLabel = "← 返回病害列表  Esc";
                break;
            case PlanPage.More:
                title = "更多与数据说明";
                location = "主操作台 > 病害管理 > 更多";
                purpose = "区分方案、停车记录与导出数据表，并支持从兼容 JSON 文件恢复方案。";
                backLabel = "← 返回病害列表  Esc";
                break;
            default:
                title = "病害管理";
                location = "主操作台 > 病害管理";
                purpose = "先查看当前已有病害，再按需要选固定方案、随机生成或手动添加。";
                backLabel = "← 返回主操作台  Esc";
                break;
        }

        string badge = Locked ? "方案已保存并使用" : Count > 0 ? $"草稿 · {Count} 处手动" : (replay.Month != null ? $"随机 · #{replay.Month.seed}" : "固定方案");
        UI.Begin(layout, replay.labelFont, title, badge);

        // UI05.5 persistent header: location, 1-line purpose, explicit return target.
        GUILayout.BeginVertical(UI.Card);
        GUILayout.Label(location, UI.Caption, GUILayout.Height(18));
        GUILayout.Space(2);
        GUILayout.Label(purpose, UI.Caption);
        GUILayout.Space(2);
        GUILayout.BeginHorizontal();
        if (GUILayout.Button(backLabel)) BackStep();
        if (GUILayout.Button("隧道概览", GUILayout.Width(82))) replay.ShowOverview();
        GUILayout.EndHorizontal();
        GUILayout.EndVertical();

        scroll = GUILayout.BeginScrollView(scroll, false, false, GUIStyle.none, GUI.skin.verticalScrollbar);

        if (exitDraftConfirm) DrawExitDraftModal();
        else if (confirming) DrawSaveConfirmModal();
        else if (clearDraftConfirm) DrawClearDraftModal();
        else if (!string.IsNullOrEmpty(pendingDeletePath)) DrawDeleteConfigModal();
        else if (regenConfirm) DrawRegenConfirmModal();
        else if (page == PlanPage.Add) DrawAddPage();
        else if (page == PlanPage.RandomPreview) DrawRandomPreviewPage();
        else if (page == PlanPage.Restore) DrawRestorePage();
        else if (page == PlanPage.More) DrawMorePage();
        else DrawHomePage();

        GUILayout.EndScrollView();
        UI.End();
    }

    void DrawHomePage()
    {
        // UI05.1: Only 3 top-level creation/mode choices on Home
        GUILayout.BeginVertical(UI.Card);
        GUILayout.BeginHorizontal();
        bool isFixed = replay.Month == null;
        if (GUILayout.Button(isFixed ? "使用固定方案 ✓" : "使用固定方案", isFixed ? UI.Primary : GUI.skin.button))
        {
            if (!isFixed)
            {
                replay.ApplyFixedPreservingManual();
                message = Count > 0 ? $"已切换为固定方案，已保留 {Count} 处手动布置。" : "已切换为固定方案。";
            }
        }
        if (GUILayout.Button(isFixed ? "随机生成" : "随机生成 ✓", !isFixed ? UI.Primary : GUI.skin.button))
            SetPage(PlanPage.RandomPreview);
        bool prevEn = GUI.enabled;
        GUI.enabled = prevEn && !Locked;
        if (GUILayout.Button("手动添加", !Locked && Count == 0 ? UI.Primary : GUI.skin.button))
            SetPage(PlanPage.Add);
        GUI.enabled = prevEn;
        GUILayout.EndHorizontal();

        // Save / Copy / Restore / More bar (UI05.3 & UI05.4)
        if (Locked)
        {
            GUILayout.Label("当前手动布置已保存并使用。修改已用方案请点「复制后编辑」，不会篡改旧观测。", UI.Caption);
            GUILayout.BeginHorizontal();
            if (GUILayout.Button("复制后编辑", UI.Primary)) CopyToEditableDraft();
            if (GUILayout.Button("恢复上次手动布置")) SetPage(PlanPage.Restore);
            if (GUILayout.Button("更多", GUILayout.Width(58))) SetPage(PlanPage.More);
            GUILayout.EndHorizontal();
        }
        else if (Count > 0)
        {
            GUILayout.BeginHorizontal();
            if (GUILayout.Button($"保存并使用（{Count} 处手动）", UI.Primary)) confirming = true;
            if (CanUndoLastAdd && GUILayout.Button("撤销上次", GUILayout.Width(76))) UndoLastAdd();
            GUILayout.EndHorizontal();
            GUILayout.BeginHorizontal();
            if (GUILayout.Button("恢复上次手动布置")) SetPage(PlanPage.Restore);
            if (GUILayout.Button("更多（数据说明）")) SetPage(PlanPage.More);
            GUILayout.EndHorizontal();
        }
        else
        {
            GUILayout.BeginHorizontal();
            if (GUILayout.Button("恢复上次手动布置")) SetPage(PlanPage.Restore);
            if (GUILayout.Button("更多（数据说明 / 文件恢复）")) SetPage(PlanPage.More);
            GUILayout.EndHorizontal();
        }

        if (message != InitialHint) GUILayout.Label(message, UI.Caption);
        GUILayout.EndVertical();

        // UI05.1: Immediately show current defects labeled by source (固定 / 随机 / 手动)
        replay.DrawManagedDefectList(this);

        if (replay.Month == null && !Locked)
        {
            bool coupledFixed = GUILayout.Toggle(replay.FixedCrackCoupled, "启用预设裂缝 C001 渗水物理联动");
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
        if (Count == 0)
        {
            if (managing)
            {
                UI.Section("手动布置   /   暂无");
                GUILayout.Label("当前没有手动添加的病害。点击上方「手动添加」或「恢复上次手动布置」即可补充。", UI.Caption);
            }
            return;
        }
        string sourceBadge = Locked ? "手动·已保存" : "手动·草稿";
        UI.Section(Locked ? $"手动布置   /   已保存并使用（{Count} 处）" : $"手动布置   /   未保存草稿（{Count} 处）");
        int remove = -1;
        for (int i = Count - 1; i >= 0; i--)
        {
            var r = config.items[i];
            int onset = r.growth != null && r.growth.Length > 0 ? r.growth[0].second : (r.firstDay - 1) * ReplayGrowth.Day;
            bool outOfHorizon = onset > replay.PlanEndTime;
            bool visibleNow = r.graphic && r.graphic.activeSelf;
            string state = outOfHorizon ? "超出周期" : visibleNow ? Describe(r, replay.Seconds) : "尚未出现";
            string axis = r.wall == sides[2] ? $"横向 {F(r.heightOrX)}m" : $"高 {F(r.heightOrX)}m";
            float sz = r.sizeScale > 0.05f ? r.sizeScale : 1f;
            string szNote = Math.Abs(sz - 1f) < 0.02f ? "" : $" · {sz:0.##}×";

            if (managing)
            {
                var action = DrawManagedCard(sourceBadge, r.type, r.wall, r.metres, axis, r.firstDay, state + szNote, !Locked && !confirming);
                if (action == 1)
                {
                    Focus(r.position, (Surface)Array.IndexOf(sides, r.wall));
                    if (!visibleNow) SetPreviewMarker(r.position + r.normal * 0.04f, $"[尚未出现] {r.type} · 第 {r.firstDay} 天出现");
                    else ClearPreviewMarker();
                }
                else if (action == 2)
                {
                    ClearPreviewMarker();
                    replay.Seek(Math.Min(onset, replay.PlanEndTime));
                    Focus(r.position, (Surface)Array.IndexOf(sides, r.wall));
                }
                else if (action == 3)
                {
                    remove = i;
                }
                if (r.seepage?.Length > 0)
                {
                    string leak = r.coupling != null && r.coupling.enabled
                        ? $"   联动渗水 {ReplayPlan.When(r.seepage[0].second)}（水头 {r.coupling.headM:0.0} m · {r.coupling.peakPressurePa / 1000f:0.0} kPa）"
                        : "   联动渗水 " + ReplayPlan.When(r.seepage[0].second);
                    GUILayout.Label(leak, UI.Caption);
                }
            }
            else
            {
                if (replay.PlanCard($"[手动] {r.type}", r.wall, r.metres, onset, state, false))
                    Focus(r.position, (Surface)Array.IndexOf(sides, r.wall));
            }
        }
        if (remove >= 0) Remove(remove);
    }

    // Returns: 0 = none, 1 = locate wall, 2 = jump to first appearance, 3 = remove
    internal int DrawManagedCard(string sourceTag, string typeName, string wall, float metres, string heightDesc,
        int appearDay, string state, bool canRemove)
    {
        int result = 0;
        GUILayout.BeginVertical(UI.Card);
        GUILayout.BeginHorizontal();
        if (GUILayout.Button($"[{sourceTag}] {typeName} · {wall} {metres:0.##}m ({heightDesc})", GUI.skin.label))
            result = 1;
        GUILayout.Label(state, UI.Value, GUILayout.ExpandWidth(false));
        GUILayout.EndHorizontal();
        GUILayout.BeginHorizontal();
        GUILayout.Label($"第 {appearDay} 天 ({ReplayPlan.DateText(appearDay)})", UI.Caption);
        if (GUILayout.Button("定位墙面", GUILayout.Width(72))) result = 1;
        if (GUILayout.Button("首次出现", GUILayout.Width(72))) result = 2;
        if (canRemove && GUILayout.Button("移除", GUILayout.Width(48))) result = 3;
        GUILayout.EndHorizontal();
        GUILayout.EndVertical();
        return result;
    }

    void DrawAddPage()
    {
        // Step 1: Type (UI05.2)
        GUILayout.BeginVertical(UI.Card);
        UI.Section("第 1 步   /   选择病害类型");
        kind = GUILayout.Toolbar(kind, types);
        if (kind == 0)
        {
            delayed = GUILayout.Toggle(delayed, "裂缝发展后物理联动渗水（水力耦合）");
            if (delayed) GUILayout.Label("按裂缝开度、分叉与当地地下水头计算突破时刻及湿化反馈。", UI.Caption);
        }
        GUILayout.EndVertical();

        // Step 2: Position (Click wall OR Input coordinates with units, range, preview)
        GUILayout.BeginVertical(UI.Card);
        UI.Section("第 2 步   /   选择位置（点墙面 或 输入坐标）");
        int selected = GUILayout.Toolbar(method, Methods);
        if (method != selected) { picking = false; method = selected; ClearPreviewMarker(); message = InitialHint; }
        if (method == 0)
        {
            GUILayout.Label("右键拖动转向，WASD / QE 移动，滚轮前后。按 Esc 可先退出点选。", UI.Caption);
            if (GUILayout.Button(picking ? "结束点选墙面  /  Esc" : "开始点选隧道墙面", UI.Primary))
            {
                picking = !picking;
                message = picking ? "直接点击面板外的隧道内壁即可添加（避开地面和设备）。" : "已结束点选墙面。";
            }
        }
        else
        {
            int next = GUILayout.Toolbar(side, sides);
            if (next != side) { side = next; offset = side == 2 ? "0" : "3.2"; ClearPreviewMarker(); }
            z = Field("里程 Z (m)", z);
            offset = Field(side == 2 ? "横向 X (m)" : "高度 Y (m)", offset);
            GUILayout.Label("有效范围：里程 0–" + F(end) + " m   ·   " + (side == 2 ? "顶部横向 −6 至 6 m" : "侧墙高度 0–10 m"), UI.Caption);
            if (GUILayout.Button("定位并预览位置（不写入）")) Coordinates((Surface)side, z, offset, true);
        }
        GUILayout.EndVertical();

        // Step 3: Appearance day & Size (UI05.2)
        GUILayout.BeginVertical(UI.Card);
        UI.Section("第 3 步   /   选择首次出现日期与大小");
        first = Mathf.Clamp(first, 1, PlanDays);
        int d = ReplayPlan.ChooseDay(first, PlanDays);
        if (d != first) Select(kind == 1, d);
        GUILayout.Label($"首次出现：第 {first} 天 ({ReplayPlan.DateText(first)}) 00:00", UI.Caption);

        int presetIdx = Mathf.Abs(sizeScale - 0.75f) < 0.05f ? 0 : Mathf.Abs(sizeScale - 1.35f) < 0.05f ? 2 : Mathf.Abs(sizeScale - 1.0f) < 0.05f ? 1 : -1;
        int chosenPreset = GUILayout.Toolbar(presetIdx, SizeLabels);
        if (chosenPreset >= 0 && chosenPreset != presetIdx) sizeScale = SizeValues[chosenPreset];
        GUILayout.BeginHorizontal();
        GUILayout.Label($"大小倍率 {sizeScale:0.00}×", GUILayout.Width(108));
        sizeScale = Mathf.Round(GUILayout.HorizontalSlider(sizeScale, 0.5f, 2.0f) * 20f) / 20f;
        GUILayout.EndHorizontal();
        string estDims = kind == 0
            ? $"范围 0.50×–2.00×  ·  参考尺度约 {0.33f * sizeScale:0.00} m 宽 × {1.00f * sizeScale:0.00} m 长"
            : $"范围 0.50×–2.00×  ·  参考尺度约 {0.88f * sizeScale:0.00} m 宽 × {0.75f * sizeScale:0.00} m 高";
        GUILayout.Label(estDims, UI.Caption);
        GUILayout.EndVertical();

        if (message != InitialHint) GUILayout.Label(message, UI.Caption);

        // Primary confirm / undo / cancel actions
        GUILayout.BeginHorizontal();
        if (method == 1 && GUILayout.Button("添加到方案", UI.Primary) && Coordinates((Surface)side, z, offset))
            Focus(config.items[Count - 1].position, (Surface)side);
        if (CanUndoLastAdd && GUILayout.Button("撤销上次添加")) UndoLastAdd();
        GUILayout.EndHorizontal();
        GUILayout.BeginHorizontal();
        if (GUILayout.Button("取消并返回病害列表")) SetPage(PlanPage.Home);
        if (Count > 0 && GUILayout.Button($"去保存并使用（{Count} 处）")) { confirming = true; page = PlanPage.Home; }
        GUILayout.EndHorizontal();
    }

    void DrawRandomPreviewPage()
    {
        GUILayout.BeginVertical(UI.Card);
        UI.Section("01   随机参数（可复现）");
        GUILayout.BeginHorizontal();
        GUILayout.Label("随机种子", GUILayout.Width(64));
        randSeedInput = GUILayout.TextField(randSeedInput, 10, GUILayout.Width(96));
        if (GUILayout.Button("随机换种"))
        {
            randSeedInput = UnityEngine.Random.Range(10000, 99999).ToString();
            RefreshRandomPreview();
        }
        GUILayout.EndHorizontal();
        GUILayout.BeginHorizontal();
        GUILayout.Label("数量 (4–20 处)", GUILayout.Width(104));
        randCountInput = GUILayout.TextField(randCountInput, 2, GUILayout.Width(52));
        if (GUILayout.Button("更新预览")) RefreshRandomPreview();
        GUILayout.EndHorizontal();
        if (!string.IsNullOrEmpty(randNotice)) GUILayout.Label(randNotice, UI.Caption);
        GUILayout.EndVertical();

        if (randPreview != null)
        {
            GUILayout.BeginVertical(UI.Card);
            UI.Section("02   分布与形态预览");
            GUILayout.Label($"共 {randPreview.totalCount} 处  ·  左墙 {randPreview.leftCount} 处 / 右墙 {randPreview.rightCount} 处");
            GUILayout.Label($"类型：裂缝 {randPreview.crackCount} 处 / 渗水 {randPreview.waterCount} 处  ·  可复现种子 #{randPreview.seed}", UI.Caption);
            GUILayout.Label($"大小形态：裂缝高 {randPreview.minCrackHeight:0.00}–{randPreview.maxCrackHeight:0.00} m（真实弯曲分叉） · 渗水宽 {randPreview.minWaterWidth:0.00}–{randPreview.maxWaterWidth:0.00} m", UI.Caption);
            GUILayout.Label($"首次出现：第 {randPreview.minDay}–{randPreview.maxDay} 天（适配当前 {PlanDays} 天周期）", UI.Caption);
            for (int i = 0; i < Math.Min(6, randPreview.siteLines.Count); i++)
                GUILayout.Label(" · " + randPreview.siteLines[i], UI.Caption);
            if (randPreview.siteLines.Count > 6)
                GUILayout.Label($" … 其余 {randPreview.siteLines.Count - 6} 处", UI.Caption);
            GUILayout.EndVertical();
        }

        GUILayout.BeginVertical(UI.Card);
        UI.Section("03   影响范围说明");
        string impact = replay.Month != null
            ? $"重新生成将替换当前随机点位（#{replay.Month.seed}）；已有的 {Count} 处手动布置会完整保留，历史巡检档案不受影响。"
            : $"确认后将切换为随机生成点位（替换固定预设点位）；已有的 {Count} 处手动布置会完整保留。";
        GUILayout.Label(impact, UI.Caption);
        GUILayout.BeginHorizontal();
        bool prev = GUI.enabled;
        GUI.enabled = prev && randPreview != null;
        if (GUILayout.Button("确认应用随机方案", UI.Primary))
        {
            if (replay.Month != null) regenConfirm = true;
            else ConfirmApplyRandomPreview();
        }
        GUI.enabled = prev;
        if (GUILayout.Button("取消预览")) CancelRandomPreview();
        GUILayout.EndHorizontal();
        GUILayout.EndVertical();
    }

    void DrawRestorePage()
    {
        bool hasDraft = Count > 0 && !Locked;
        if (hasDraft)
        {
            GUILayout.BeginVertical(UI.Card);
            UI.Section("当前有未保存草稿 · 禁止直接覆盖");
            GUILayout.Label($"您当前有 {Count} 处未保存的手动草稿。恢复旧布置前，请先保存当前草稿，或明确放弃草稿。", UI.Caption);
            GUILayout.BeginHorizontal();
            if (GUILayout.Button("先保存当前草稿", UI.Primary)) { confirming = true; page = PlanPage.Home; }
            if (GUILayout.Button("放弃当前草稿")) clearDraftConfirm = true;
            GUILayout.EndHorizontal();
            GUILayout.EndVertical();
        }

        if (!string.IsNullOrEmpty(restoreNotice)) GUILayout.Label(restoreNotice, UI.Caption);

        if (savedConfigs == null || savedConfigs.Count == 0)
        {
            GUILayout.BeginVertical(UI.Card);
            UI.Section("暂无可恢复的手动布置");
            GUILayout.Label("原因：本机还没有保存过手动布置记录。\n请先返回病害管理添加手动病害并点击「保存并使用」，之后即可随时在此预览并恢复。", UI.Caption);
            if (GUILayout.Button("返回病害管理添加", UI.Primary)) SetPage(PlanPage.Home);
            GUILayout.EndVertical();
            return;
        }

        string activeLocked = Locked && !string.IsNullOrEmpty(SavedConfigPath) ? Path.GetFullPath(SavedConfigPath) : "";
        for (int i = 0; i < savedConfigs.Count; i++)
        {
            var cfg = savedConfigs[i];
            bool inUse = !string.IsNullOrEmpty(activeLocked) &&
                string.Equals(cfg.filePath, activeLocked, StringComparison.OrdinalIgnoreCase);
            GUILayout.BeginVertical(UI.Card);
            GUILayout.BeginHorizontal();
            GUILayout.Label((i == 0 ? "最近一次 · " : "") + $"{cfg.savedAt}   ({cfg.itemCount} 处)");
            if (inUse) GUILayout.Label("使用中", UI.Value, GUILayout.Width(54));
            GUILayout.EndHorizontal();
            for (int k = 0; k < Math.Min(4, cfg.previewLines.Count); k++)
                GUILayout.Label(" · " + cfg.previewLines[k], UI.Caption);
            if (cfg.previewLines.Count > 4)
                GUILayout.Label($" … 其余 {cfg.previewLines.Count - 4} 处", UI.Caption);

            GUILayout.BeginHorizontal();
            bool prev = GUI.enabled;
            GUI.enabled = prev && !hasDraft && !inUse;
            if (GUILayout.Button(inUse ? "当前正在使用" : "恢复这份布置", i == 0 && !hasDraft && !inUse ? UI.Primary : GUI.skin.button))
            {
                if (LoadFromFile(cfg.filePath, allowReplaceLocked: true))
                    SetPage(PlanPage.Home);
                else
                    restoreNotice = message;
            }
            GUI.enabled = prev && !inUse;
            if (GUILayout.Button("删除", GUILayout.Width(56)))
            {
                pendingDeletePath = cfg.filePath;
                pendingDeleteLabel = $"{cfg.savedAt}（{cfg.itemCount} 处病害）";
            }
            GUI.enabled = prev;
            GUILayout.EndHorizontal();
            GUILayout.EndVertical();
        }
    }

    void DrawMorePage()
    {
        // UI05.4: Clearly distinguish the 3 local data categories
        GUILayout.BeginVertical(UI.Card);
        UI.Section("01   三类数据说明（日常无需手动选文件）");
        GUILayout.Label("1. 病害方案：用于布置隧道病害点位。日常请直接用「恢复上次手动布置」。", UI.Caption);
        GUILayout.Label("2. 停车记录：小车巡检时拍下的照片与测量，请到「小车巡检 → 记录与对比」查看。", UI.Caption);
        GUILayout.Label("3. 导出数据表：CSV 统计与核验表格，仅用于报表分析，不可导入为病害方案。", UI.Caption);
        GUILayout.EndVertical();

        GUILayout.BeginVertical(UI.Card);
        UI.Section("02   从文件恢复病害方案");
        GUILayout.Label("仅接收兼容的病害方案 JSON（.json）。检测 CSV、照片图片、模型权重会被自动拒绝并提示原因。", UI.Caption);
        if (Count > 0 && !Locked)
            GUILayout.Label($"提示：当前有 {Count} 处未保存草稿，需先保存或放弃草稿后才能从文件恢复。", UI.Caption);

        GUILayout.BeginHorizontal();
        if (GUILayout.Button("浏览选择方案 JSON…", UI.Primary))
        {
            var picked = SFB.StandaloneFileBrowser.OpenFilePanel(
                "从文件恢复病害方案（仅支持兼容 JSON）",
                Directory.Exists(DirectoryPath) ? DirectoryPath : "",
                new[] { new SFB.ExtensionFilter("病害方案 JSON", "json"), new SFB.ExtensionFilter("所有文件", "*") },
                false);
            if (picked != null && picked.Length > 0 && !string.IsNullOrEmpty(picked[0]))
                ValidateImportPath(picked[0]);
        }
        GUILayout.EndHorizontal();

        GUILayout.BeginHorizontal();
        importPathInput = GUILayout.TextField(importPathInput ?? "", 260, GUILayout.Width(246));
        if (GUILayout.Button("检查文件", GUILayout.Width(76))) ValidateImportPath(importPathInput);
        GUILayout.EndHorizontal();

        if (!string.IsNullOrEmpty(importError))
            GUILayout.Label(importError, UI.Caption);
        if (!string.IsNullOrEmpty(importNotice))
            GUILayout.Label(importNotice, UI.Caption);

        if (importPreview != null)
        {
            GUILayout.BeginVertical(UI.Card);
            GUILayout.Label($"格式检查通过：{importPreview.itemCount} 处病害（保存于 {importPreview.savedAt}）");
            for (int i = 0; i < Math.Min(5, importPreview.itemSummaries.Count); i++)
                GUILayout.Label(" · " + importPreview.itemSummaries[i], UI.Caption);
            if (importPreview.itemSummaries.Count > 5)
                GUILayout.Label($" … 其余 {importPreview.itemSummaries.Count - 5} 处", UI.Caption);
            bool prev = GUI.enabled;
            GUI.enabled = prev && !(Count > 0 && !Locked);
            if (GUILayout.Button("确认从此文件恢复方案", UI.Primary)) ConfirmImportValidated();
            GUI.enabled = prev;
            GUILayout.EndVertical();
        }
        GUILayout.EndVertical();
    }

    void DrawSaveConfirmModal()
    {
        GUILayout.BeginVertical(UI.Card);
        UI.Section("保存并使用前确认");
        GUILayout.Label($"将保存 {Count} 处手动病害的位置、出现日期、大小和演化曲线，并启用为当前巡检方案。", UI.Caption);
        GUILayout.Label("保存后如需修改，可点「复制后编辑」，原方案与旧观测不会被篡改。", UI.Caption);
        if (GUILayout.Button("确认保存并使用", UI.Primary) && Confirm(DirectoryPath)) SetPage(PlanPage.Home);
        if (GUILayout.Button("继续编辑  Esc")) confirming = false;
        if (message.StartsWith("保存失败")) GUILayout.Label(message, UI.Caption);
        GUILayout.EndVertical();
        DrawItems(true);
    }

    void DrawExitDraftModal()
    {
        GUILayout.BeginVertical(UI.Card);
        UI.Section("离开病害管理前确认");
        GUILayout.Label($"当前还有 {Count} 处未保存的手动病害草稿（进入小车巡检前需先「保存并使用」）。", UI.Caption);
        if (GUILayout.Button("留下来继续编辑  Esc", UI.Primary)) exitDraftConfirm = false;
        if (GUILayout.Button("立即保存并使用")) { exitDraftConfirm = false; confirming = true; }
        if (GUILayout.Button("暂存草稿返回主操作台")) ClosePlan();
        if (GUILayout.Button("明确放弃全部草稿并返回")) { ClearAll(true); ClosePlan(); }
        GUILayout.EndVertical();
    }

    void DrawClearDraftModal()
    {
        GUILayout.BeginVertical(UI.Card);
        UI.Section("确认放弃当前未保存草稿");
        GUILayout.Label($"将清除当前未保存的 {Count} 处手动草稿，以便恢复历史布置。", UI.Caption);
        if (GUILayout.Button("确认放弃草稿", UI.Primary))
        {
            ClearAll(true);
            clearDraftConfirm = false;
            restoreNotice = "已放弃当前草稿，现在可恢复历史布置。";
        }
        if (GUILayout.Button("取消  Esc")) clearDraftConfirm = false;
        GUILayout.EndVertical();
    }

    void DrawDeleteConfigModal()
    {
        GUILayout.BeginVertical(UI.Card);
        UI.Section("确认删除已保存手动配置");
        GUILayout.Label($"将永久删除本机保存的配置：{pendingDeleteLabel}。已归档的巡检照片不受影响。", UI.Caption);
        if (GUILayout.Button("确认删除", UI.Primary))
        {
            string activePath = Locked ? SavedConfigPath : "";
            bool ok = ExperimentCatalog.DeleteManualConfig(DirectoryPath, pendingDeletePath, activePath, out string err);
            restoreNotice = ok ? "已删除选中的保存配置。" : err;
            pendingDeletePath = "";
            pendingDeleteLabel = "";
            savedConfigs = ExperimentCatalog.ListManualConfigs(DirectoryPath);
        }
        if (GUILayout.Button("取消  Esc")) { pendingDeletePath = ""; pendingDeleteLabel = ""; }
        GUILayout.EndVertical();
    }

    void DrawRegenConfirmModal()
    {
        GUILayout.BeginVertical(UI.Card);
        UI.Section("重新生成随机方案确认");
        GUILayout.Label($"将替换当前随机点位，生成新种子 #{randPreview?.seed}（{randPreview?.totalCount} 处）。", UI.Caption);
        GUILayout.Label($"已有的 {Count} 处手动布置将完整保留，历史归档记录不受影响。", UI.Caption);
        if (GUILayout.Button("确认重新生成", UI.Primary)) ConfirmApplyRandomPreview();
        if (GUILayout.Button("取消  Esc")) regenConfirm = false;
        GUILayout.EndVertical();
    }

    const string InitialHint = "可先查看当前列表，或点击上方添加/恢复";
}
