using System;
using System.Collections.Generic;
using UnityEngine;
using Yuetu.Inspection;

public sealed class InspectionRig : MonoBehaviour
{
    public enum View { Front, Left, Right, Follow, Overhead, Route }
    public const float Length = 48, Speed = 1.5f, Duration = 2*Length/Speed;
    public const float RailY = .52624f;
    public bool Active { get; private set; }
    public View Current { get; private set; } = View.Follow;
    public InspectionVehicle Vehicle { get; private set; }
    public Transform Cart => Vehicle ? Vehicle.transform : null;
    public float Metres { get; private set; }
    public float Elapsed { get; private set; }
    public bool Scheduled { get; private set; }
    public bool Returning => Elapsed >= Duration/2 && Elapsed < Duration;
    public Camera Feed(int index) => cams[index];
    public PatrolDetection Detector { get; private set; }
    public void InvalidateDetection() { if(Active && Detector) Detector.Invalidate(); }
    public int Rate => rates[rateIndex];
    readonly Camera[] cams = new Camera[3];
    readonly List<Transform> wheels = new List<Transform>();
    readonly string[] mounts = {"Front","Left","Right"};
    readonly string[] views = {"前方","左侧","右侧","跟随","俯视","全线"};
    readonly int[] rates = {1,2,4};
    readonly string[] rateNames = {"1×","2×","4×"};
    ThreeDayReplay replay;
    Camera observer;
    int rateIndex,compareChannel=2;
    int compareDayA=2, compareDayB=3;
    string compareDayAInput="2", compareDayBInput="3", compareError="";
    string patrolDayJumpInput="2", patrolDayJumpError="";
    Vector2 panelScroll;
    bool showFeeds=true, compact;
    public bool ShowFeeds { get=>showFeeds; set=>showFeeds=value; }
    public bool Comparing => comparing;
    public int CompareDayA => compareDayA;
    public int CompareDayB => compareDayB;
    Vector3 savedPosition;
    Quaternion savedRotation;
    readonly RenderTexture[] pair = new RenderTexture[2];
    bool comparing;
    float comparedAt;

    void Awake()
    {
        replay = GetComponent<ThreeDayReplay>();
        Detector=gameObject.AddComponent<PatrolDetection>();
        Detector.TaskCompleted += OnPatrolTaskCompleted;
        Detector.TaskHeld += OnPatrolTaskHeld;
        observer = replay.lens;
        var host = new GameObject("UnifiedInspectionVehicle");
        Vehicle = host.AddComponent<InspectionVehicle>();
        var visual = Instantiate(Resources.Load<GameObject>("InspectionCart/VirtualCart"), host.transform, false);
        visual.name = "VisualRoot";
        visual.transform.localPosition = Vector3.zero;
        visual.transform.localRotation = Quaternion.identity;
        foreach (Transform part in visual.transform) if(part.name=="Wheel") wheels.Add(part);
        for(int i=0;i<3;i++)
        {
            var tr = visual.transform.Find(mounts[i]+"/OpticalCentre");
            if (i == 0) Vehicle.front = tr;
            else if (i == 1) Vehicle.left = tr;
            else Vehicle.right = tr;
            var cam = cams[i] = tr.gameObject.AddComponent<Camera>();
            cam.name=mounts[i]+"Camera";
            cam.fieldOfView = i==0?65:58;
            cam.nearClipPlane=.04f;
            cam.farClipPlane=100;
            cam.clearFlags=CameraClearFlags.SolidColor;
            cam.backgroundColor=observer.backgroundColor;
            cam.depth=-10+i;
            cam.targetTexture=Buffer(mounts[i]);
        }
        Vehicle.Begin(new Vector3(0, RailY, 0), new Vector3(0, RailY, Length), Speed);
        Vehicle.Stop();
    }
    static RenderTexture Buffer(string name)
    {
        var rt=new RenderTexture(960,540,24,RenderTextureFormat.ARGB32){name="C03 "+name};
        rt.Create();
        return rt;
    }
    public void SetTime(double second,bool scheduled)
    {
        Scheduled=scheduled;
        double targetElapsed = scheduled ? Math.Min(Duration, second % ReplayGrowth.Day) : 0.0;
        var startPos = new Vector3(0, RailY, 0);
        var endPos = new Vector3(0, RailY, Length);
        if (Vehicle.State == null || !scheduled || targetElapsed * Speed < Vehicle.State.Travelled - 1e-4)
            Vehicle.Begin(startPos, endPos, Speed);
        if (scheduled && targetElapsed > 0)
        {
            double delta = Math.Max(0.0, targetElapsed - Vehicle.State.Travelled / Speed);
            Vehicle.Resume();
            Vehicle.Advance(delta);
        }
        if (!scheduled || !replay.Playing || Detector.Saving || Vehicle.State.Finished)
            Vehicle.Stop();
        Elapsed = scheduled ? (float)(Vehicle.State.Travelled / Speed) : 0f;
        Metres = scheduled ? (float)Vehicle.State.Position : 0f;
        foreach(var wheel in wheels) wheel.localRotation=Quaternion.Euler(Metres/.215f*Mathf.Rad2Deg,0,0);
        if(Active) Aim();
    }
    public void Enter()
    {
        if(Active) return;
        savedPosition=observer.transform.position;
        savedRotation=observer.transform.rotation;
        compact=false;
        SelectModule(Module.Drive);
        Active=true;
        Detector.PrepareSession();
        if (replay.Bridge) replay.Schedule.SyncCompletedTasks(replay.Bridge.CompletedTasks);
        ClampCompareDays();
        replay.Pause();
        if (replay.TotalDays >= 2)
        {
            if (!Scheduled || Elapsed >= Duration)
            {
                int plannedFirst = replay.Schedule.FirstRunnableDay;
                replay.Seek(plannedFirst >= 2 ? ReplayPlan.Start(plannedFirst) : replay.Departure);
            }
        }
        else
        {
            replay.Seek(0);
        }
        patrolDayJumpInput = replay.Day.ToString();
        patrolDayJumpError = "";
        if(!Application.isBatchMode) Detector.Begin();
        Aim();
    }
    public void Leave()
    {
        if(!Active) return;
        replay.Pause();
        if (replay.Schedule != null && replay.Schedule.HasActiveOrPausedPlan)
        {
            replay.Schedule.InterruptCurrent(Elapsed, "已退出巡检界面，中断点与已完成日期已保存，可随时接续。");
            replay.SaveCurrentExperiment();
        }
        Active=comparing=false;
        if (replay.Bridge) replay.Bridge.CloseArchiveComparison();
        Detector.CloseHistory();
        Detector.End();
        observer.orthographic=false;
        observer.fieldOfView=45;
        observer.nearClipPlane=.3f;
        observer.transform.SetPositionAndRotation(savedPosition,savedRotation);
    }
    public void Switch(View view)
    {
        Current=view;
        if(Active) Aim();
    }
    void Aim()
    {
        var pos=Cart.position;
        observer.orthographic=Current==View.Overhead || Current==View.Route;
        observer.nearClipPlane=.04f;
        if(Current<=View.Right)
        {
            var cam=Feed((int)Current);
            observer.transform.SetPositionAndRotation(cam.transform.position,cam.transform.rotation);
            observer.fieldOfView=cam.fieldOfView;
        }
        else if(Current==View.Follow)
        {
            observer.fieldOfView=56;
            observer.transform.position=pos+new Vector3(-2.15f,3.55f,-5.2f);
            observer.transform.LookAt(pos+new Vector3(0,1.46f,.65f));
        }
        else if(Current==View.Overhead)
        {
            observer.orthographicSize=4.7f;
            observer.transform.SetPositionAndRotation(pos+Vector3.up*8,Quaternion.LookRotation(Vector3.down,Vector3.forward));
        }
        else
        {
            observer.orthographicSize=Mathf.Max(7,28/observer.aspect);
            observer.transform.SetPositionAndRotation(new Vector3(0,8,Length/2),Quaternion.LookRotation(Vector3.down,Vector3.left));
        }
    }
    public void Scrub(float seconds)
    {
        if (Detector.Saving) return;
        if (replay.Schedule != null && replay.Schedule.State == PatrolPlanState.Running)
            replay.Schedule.InterruptCurrent(Elapsed, "拖动进度条切换为单纯回看，原连续任务已中断（可接续）。");
        if (Active) Detector.CancelPatrolTask();
        replay.Seek((replay.Day-1)*ReplayGrowth.Day+Mathf.Clamp(seconds,0,Duration));
    }

    public void ViewDayForReview(int targetDay)
    {
        if (Detector.Saving) return;
        int clamped = Mathf.Clamp(targetDay, 1, Mathf.Max(1, replay.TotalDays));
        replay.Pause();
        if (replay.Schedule != null && replay.Schedule.HasActiveOrPausedPlan)
        {
            replay.Schedule.InterruptCurrent(Elapsed, $"已切换至第 {clamped} 天单纯回看，未完成任务已标记中断。");
            replay.SaveCurrentExperiment();
        }
        if (Active) Detector.CancelPatrolTask();
        replay.Seek(ReplayPlan.Start(clamped));
        patrolDayJumpInput = clamped.ToString();
        patrolDayJumpError = "";
    }

    public bool StartOrResumeScheduledPlan()
    {
        if (!Active || Detector.Saving) return false;
        if (Detector.Held) { Detector.RetryHeld(); return true; }
        if (!replay.Schedule.StartOrResumePlan(out int targetDay, out bool resumeInPlace))
            return false;
        if (!resumeInPlace)
        {
            Detector.CancelPatrolTask();
            replay.Seek(ReplayPlan.Start(targetDay));
        }
        else if (Elapsed >= Duration)
        {
            Detector.CancelPatrolTask();
            replay.Seek(ReplayPlan.Start(targetDay));
        }
        patrolDayJumpInput = replay.Day.ToString();
        if (!Application.isBatchMode && !Detector.Running) Detector.Begin();
        replay.ResumePatrol();
        replay.SaveCurrentExperiment();
        return true;
    }

    public void PauseScheduledPlan()
    {
        replay.Pause();
        replay.Schedule?.MarkPaused();
        replay.SaveCurrentExperiment();
    }

    public void EndScheduledPlan()
    {
        if (Detector.Saving && !Detector.Held) return;
        replay.Pause();
        if (Detector.Held) Detector.AbortHeld();
        else Detector.CancelPatrolTask();
        replay.Schedule?.InterruptCurrent(Elapsed, "已结束当前巡检计划，已完成日期与档案均保留。");
        replay.SaveCurrentExperiment();
    }

    public bool StartSingleDayRerun(int targetDay)
    {
        if (!Active || Detector.Saving) return false;
        if (!replay.Schedule.BeginSingleDayRerun(targetDay)) return false;
        Detector.CancelPatrolTask();
        replay.Seek(ReplayPlan.Start(targetDay));
        patrolDayJumpInput = targetDay.ToString();
        if (!Application.isBatchMode && !Detector.Running) Detector.Begin();
        SelectModule(Module.Drive);
        replay.ResumePatrol();
        replay.SaveCurrentExperiment();
        return true;
    }

    void OnPatrolTaskCompleted(PatrolTaskRecord task)
    {
        if (task == null || replay == null || replay.Schedule == null) return;
        replay.Schedule.MarkDayCompleted(task.day, task.taskId, out int nextDay);
        replay.SaveCurrentExperiment();
        if (nextDay >= 2 && Active && !Detector.Held && !Detector.Saving &&
            replay.Schedule.State == PatrolPlanState.Running)
        {
            // Advance ONLY after full round trip and successful disk commit.
            // Seeking to the new day cleanly resets daily dedup & confirmation state.
            replay.Seek(ReplayPlan.Start(nextDay));
            patrolDayJumpInput = nextDay.ToString();
            replay.ResumePatrol();
        }
    }

    void OnPatrolTaskHeld(string reason)
    {
        replay?.Schedule?.MarkHeld(reason);
        replay?.SaveCurrentExperiment();
    }

    public void ClampCompareDays()
    {
        int total = replay ? Math.Max(1, replay.TotalDays) : 3;
        if (total < 2)
        {
            compareDayA = 1;
            compareDayB = 1;
            compareDayAInput = "1";
            compareDayBInput = "1";
            return;
        }
        compareDayA = Mathf.Clamp(compareDayA, 1, total);
        compareDayB = Mathf.Clamp(compareDayB, 1, total);
        if (compareDayA == compareDayB)
        {
            compareDayA = total >= 3 ? 2 : 1;
            compareDayB = total >= 3 ? 3 : 2;
        }
        compareDayAInput = compareDayA.ToString();
        compareDayBInput = compareDayB.ToString();
    }

    public RenderTexture Comparison(int i) => pair[i];
    public void Compare(int channel)
    {
        ClampCompareDays();
        Compare(channel, compareDayA, compareDayB);
    }

    public bool Compare(int channel, int dayA, int dayB)
    {
        int total = replay ? Math.Max(1, replay.TotalDays) : 3;
        if (total < 2)
        {
            compareError = "当前实验仅 1 天，至少需要 2 个模拟日才能进行双日仿真对比。";
            return false;
        }
        if (dayA < 1 || dayA > total || dayB < 1 || dayB > total || dayA == dayB)
        {
            compareError = $"请选择两个不同的有效日期（1–{total} 天）。";
            return false;
        }
        // Freeze two simulated views at the same route offset. No observations are written.
        compareChannel = Mathf.Clamp(channel, 0, 2);
        compareDayA = dayA;
        compareDayB = dayB;
        compareDayAInput = dayA.ToString();
        compareDayBInput = dayB.ToString();
        compareError = "";
        replay.Pause();
        double saved=replay.Seconds;
        comparedAt=Metres;
        double offset=Elapsed;
        var cam=Feed(compareChannel);
        var live=cam.targetTexture;
        bool wasComparing = comparing;
        comparing = true;
        try
        {
            int[] targetDays = { dayA, dayB };
            for(int i=0;i<2;i++)
            {
                if(!pair[i]) pair[i]=Buffer("simDay"+i);
                replay.Seek((targetDays[i]-1)*ReplayGrowth.Day+offset);
                cam.targetTexture=pair[i];
                cam.Render();
            }
            return true;
        }
        catch
        {
            comparing = wasComparing;
            throw;
        }
        finally { cam.targetTexture=live; replay.Seek(saved); }
    }
    public enum Module { Drive, Plan, Detection, Records }
    static readonly string[] tabs={"行车控制","巡检计划","检测设置","记录与对比"};
    static readonly string[] cameras={"前方镜头","左侧镜头","右侧镜头"};
    public Module Page { get; private set; }
    public bool Focused => compact;
    double copiedUntil;
    public void SelectModule(Module page)
    {
        Page=page;
        panelScroll=Vector2.zero;
        if (page == Module.Records) ClampCompareDays();
    }
    public void FocusView(bool focus) => compact=focus;
    public void Back()
    {
        if(replay.Bridge && replay.Bridge.ViewingArchiveComparison) replay.Bridge.CloseArchiveComparison();
        else if(Detector.ViewingArchive) Detector.CloseHistory();
        else if(comparing) comparing=false;
        else if(compact) compact=false;
        else if(Page!=Module.Drive) SelectModule(Module.Drive);
        else if(!Detector.Saving) Leave();
    }

    void ComparePanel(PatrolUI ui)
    {
        ui.BeginSheet(replay.labelFont);
        var safe=PatrolLayout.Safe;
        float w=(safe.width-36)/2;
        GUI.Label(new Rect(safe.x+14,safe.y+8,safe.width-170,34),
            $"仿真预览对比  /  {views[compareChannel]}镜头  ·  {comparedAt:F1} m  ·  第 {compareDayA} 天 vs 第 {compareDayB} 天");
        if(GUI.Button(new Rect(safe.xMax-154,safe.y+10,140,31),"返回记录  Esc",ui.Primary)) Back();
        GUI.Label(new Rect(safe.x+14,safe.y+44,safe.width-28,28),
            "数据来源：离线仿真演化预览（非实拍归档，不会写入停车记录）。",ui.Caption);

        // Arbitrary two-day selector bar directly inside ComparePanel (UI04.2)
        GUILayout.BeginArea(new Rect(safe.x + 14, safe.y + 74, safe.width - 28, 42));
        GUILayout.BeginHorizontal();
        GUILayout.Label("左侧第", GUILayout.Width(48));
        if (GUILayout.Button("-", GUILayout.Width(28)))
        {
            int nextA = compareDayA - 1;
            if (nextA == compareDayB) nextA--;
            if (nextA >= 1) Compare(compareChannel, nextA, compareDayB);
        }
        compareDayAInput = GUILayout.TextField(compareDayAInput, 2, GUILayout.Width(36));
        if (GUILayout.Button("+", GUILayout.Width(28)))
        {
            int nextA = compareDayA + 1;
            if (nextA == compareDayB) nextA++;
            if (nextA <= replay.TotalDays) Compare(compareChannel, nextA, compareDayB);
        }
        GUILayout.Label("天   vs   右侧第", GUILayout.Width(96));
        if (GUILayout.Button("-", GUILayout.Width(28)))
        {
            int nextB = compareDayB - 1;
            if (nextB == compareDayA) nextB--;
            if (nextB >= 1) Compare(compareChannel, compareDayA, nextB);
        }
        compareDayBInput = GUILayout.TextField(compareDayBInput, 2, GUILayout.Width(36));
        if (GUILayout.Button("+", GUILayout.Width(28)))
        {
            int nextB = compareDayB + 1;
            if (nextB == compareDayA) nextB++;
            if (nextB <= replay.TotalDays) Compare(compareChannel, compareDayA, nextB);
        }
        GUILayout.Label("天", GUILayout.Width(20));
        if (GUILayout.Button("刷新双日画面", ui.Primary, GUILayout.Width(112)))
        {
            if (int.TryParse(compareDayAInput, out int a) && int.TryParse(compareDayBInput, out int b))
                Compare(compareChannel, a, b);
            else
                compareError = $"请输入 1–{replay.TotalDays} 的两个不同整数天数。";
        }
        if (!string.IsNullOrEmpty(compareError)) GUILayout.Label(compareError, ui.Caption);
        GUILayout.EndHorizontal();
        GUILayout.EndArea();

        int[] shownDays = { compareDayA, compareDayB };
        for(int i=0;i<2;i++)
        {
            var space=new Rect(safe.x+12+i*(w+12),safe.y+150,w,safe.height-172);
            var image=PatrolLayout.FitVideo(space);
            GUI.Label(new Rect(image.x,image.y-33,w,30),$"第 {shownDays[i]} 天 ({ReplayPlan.DateText(shownDays[i])})",ui.Clock);
            GUI.DrawTexture(image,pair[i]);
        }
        ui.EndSheet();
    }

    void ToggleMotion()
    {
        if (replay.TotalDays <= 1 || replay.Day == 1)
            return;
        if(replay.Playing)
        {
            if (replay.Schedule.HasActiveOrPausedPlan)
            {
                if(Detector.Running) Detector.StopAndSave();
                PauseScheduledPlan();
            }
            else if(Detector.Running) Detector.StopAndSave();
            else replay.Pause();
        }
        else
        {
            if (replay.Schedule.State == PatrolPlanState.Paused || replay.Schedule.State == PatrolPlanState.Interrupted)
            {
                StartOrResumeScheduledPlan();
                return;
            }
            if(Elapsed>=Duration) Scrub(0);
            replay.ResumePatrol();
        }
    }
    void Drive(PatrolUI ui)
    {
        var sched = replay.Schedule;
        // 00 Continuous patrol plan & task control (UI04.3 & UI04.4)
        GUILayout.BeginVertical(ui.Card);
        ui.Section("00   连续任务控制");
        if (sched.IsSingleDayNoPatrol)
        {
            GUILayout.Label("当前实验仅 1 个模拟日，第 1 天默认只演化，默认无巡检趟次。", ui.Caption);
        }
        else
        {
            string nextLabel = sched.NextPlannedDay >= 2
                ? $"第 {sched.NextPlannedDay} 天 ({ReplayPlan.DateText(sched.NextPlannedDay)})"
                : "无";
            GUILayout.Label($"计划状态：{PatrolSchedule.PlanStateLabel(sched.State, sched.ActiveSingleRerun)}   ·   当前第 {replay.Day} 天");
            GUILayout.Label($"已完成 {sched.CompletedInCurrentPlan} / {sched.PlannedTripCount} 趟（累计 {sched.CompletedTripCount} 趟）  ·  下一趟：{nextLabel}  ·  剩余 {sched.RemainingInCurrentPlan} 趟", ui.Caption);
            if (!string.IsNullOrEmpty(sched.LastNotice))
                GUILayout.Label(sched.LastNotice, ui.Caption);
            GUILayout.BeginHorizontal();
            if (sched.State == PatrolPlanState.Running)
            {
                if (GUILayout.Button("暂停当前任务")) PauseScheduledPlan();
                if (GUILayout.Button("结束计划")) EndScheduledPlan();
            }
            else
            {
                string primaryLabel = sched.State == PatrolPlanState.Paused ? "继续当前任务"
                    : sched.State == PatrolPlanState.Interrupted ? "接续中断计划"
                    : $"开始巡检计划 ({sched.PlannedTripCount}趟)";
                bool canStart = sched.State == PatrolPlanState.Paused || sched.PlannedTripCount > 0;
                bool prev = GUI.enabled;
                GUI.enabled = prev && canStart;
                if (GUILayout.Button(primaryLabel, ui.Primary)) StartOrResumeScheduledPlan();
                GUI.enabled = prev;
                if (sched.HasActiveOrPausedPlan && GUILayout.Button("结束计划", GUILayout.Width(82))) EndScheduledPlan();
            }
            GUILayout.EndHorizontal();
            GUILayout.BeginHorizontal();
            bool rerunAllowed = replay.Day >= 2;
            bool prevEn = GUI.enabled;
            GUI.enabled = prevEn && rerunAllowed;
            var dayEntry = sched.GetDay(replay.Day);
            if (GUILayout.Button(dayEntry != null && dayEntry.completedTrips > 0 ? $"重跑第 {replay.Day} 天" : $"单跑第 {replay.Day} 天"))
                StartSingleDayRerun(replay.Day);
            GUI.enabled = prevEn;
            if (GUILayout.Button("配置巡检日历…")) SelectModule(Module.Plan);
            GUILayout.EndHorizontal();
        }
        GUILayout.EndVertical();

        GUILayout.BeginVertical(ui.Card);
        ui.Section("01   路线与日期（单纯回看）");
        if (replay.Day == 1)
            GUILayout.Label("第 1 天为只演化日，不发车巡检（可切换至第 2 天及以上）。", ui.Caption);
        var direction=Elapsed>=Duration?"已返回":Returning?"返程":"去程";
        GUILayout.Label($"{direction}   {Elapsed:F1} / {Duration} 秒     单程 {Length} 米     {Rate}×");
        float cursor=GUILayout.HorizontalSlider(Elapsed,0,Duration);
        if(Mathf.Abs(cursor-Elapsed)>0.01f) Scrub(cursor);
        GUILayout.Label("拖动进度条或换日为单纯回看，暂停车辆且不写入观测。",ui.Caption);
        int chosenDay = ReplayPlan.ChooseDayWithJump(replay.Day, replay.TotalDays, ref patrolDayJumpInput, ref patrolDayJumpError);
        if (chosenDay != replay.Day) ViewDayForReview(chosenDay);
        if (!string.IsNullOrEmpty(patrolDayJumpError)) GUILayout.Label(patrolDayJumpError, ui.Caption);
        GUILayout.BeginHorizontal();
        GUILayout.Label("行车倍率", GUILayout.Width(64));
        rateIndex=GUILayout.Toolbar(rateIndex,rateNames);
        GUILayout.EndHorizontal();
        GUILayout.EndVertical();
        GUILayout.BeginVertical(ui.Card);
        ui.Section("02   主画面");
        int selected=GUILayout.Toolbar((int)Current,views);
        if(selected!=(int)Current)
        {
            Switch((View)selected);
            if(selected<=2 && PatrolLayout.Current(624,showFeeds).MainArea(PatrolLayout.Safe,showFeeds).width<160)
                FocusView(true);
        }
        GUILayout.BeginHorizontal();
        showFeeds=GUILayout.Toggle(showFeeds,"三路预览");
        GUILayout.Label(showFeeds?"点击预览可切换主画面":"隐藏预览不关闭检测",ui.Value);
        GUILayout.EndHorizontal();
        GUILayout.Label("跟随看车身，俯视看位置，全线看往返路线。",ui.Caption);
        GUILayout.EndVertical();
        GUILayout.BeginVertical(ui.Card);
        ui.Section("03   识别与停车");
        GUILayout.Label(!Detector.Running?"识别已关，车辆不会自动停车。":
            Detector.Automatic?"发现新病害后自动停车、拍照并继续。":"识别已开，需手动停车留图。",ui.Caption);
        GUILayout.BeginHorizontal();
        if(GUILayout.Button("调整检测设置")) SelectModule(Module.Detection);
        bool enabled=GUI.enabled;
        GUI.enabled=enabled && Detector.Running && replay.Day >= 2;
        if(GUILayout.Button("停车留图")) Detector.StopAndSave();
        GUI.enabled=enabled;
        GUILayout.EndHorizontal();
        GUILayout.EndVertical();
    }

    void Records(PatrolUI ui)
    {
        GUILayout.Label("检测数据可随车更新。查看停车照片或进入对比会暂停小车。",ui.Caption);
        GUILayout.BeginVertical(ui.Card);
        ui.Section("实拍归档   /   停车记录与照片对比");
        GUILayout.Label("数据来源：小车巡检实际保存的照片与测量记录。",ui.Caption);
        if(GUILayout.Button("检测数据  /  每日统计与裂缝趋势",ui.Primary)) replay.OpenDailyData();
        if(GUILayout.Button("查看停车记录",ui.Primary)) Detector.OpenHistory();
        if(replay.Bridge)
        {
            GUILayout.Label("对比同一病害在两个巡检日的实拍归档照片。",ui.Caption);
            if(GUILayout.Button("打开实拍归档对比")) replay.Bridge.OpenArchiveComparison();
        }
        GUILayout.EndVertical();
        GUILayout.BeginVertical(ui.Card);
        ui.Section("仿真预览对比   /   模拟画面（不写档案）");
        if (replay.TotalDays < 2)
        {
            GUILayout.Label("当前实验仅 1 天，至少需要 2 个模拟日才能进行仿真对比。", ui.Caption);
        }
        else
        {
            GUILayout.Label($"选择镜头与任意两个有效日期（1–{replay.TotalDays} 天）查看模拟画面变化。",ui.Caption);
            compareChannel=GUILayout.Toolbar(compareChannel,cameras);
            GUILayout.BeginHorizontal();
            GUILayout.Label("第", GUILayout.Width(18));
            compareDayAInput = GUILayout.TextField(compareDayAInput, 2, GUILayout.Width(40));
            GUILayout.Label("天  对比  第", GUILayout.Width(68));
            compareDayBInput = GUILayout.TextField(compareDayBInput, 2, GUILayout.Width(40));
            GUILayout.Label("天", GUILayout.Width(18));
            if (GUILayout.Button("打开仿真对比", ui.Primary))
            {
                if (int.TryParse(compareDayAInput, out int a) && int.TryParse(compareDayBInput, out int b))
                    Compare(compareChannel, a, b);
                else
                    compareError = $"请输入 1–{replay.TotalDays} 的两个不同整数天数。";
            }
            GUILayout.EndHorizontal();
            if (!string.IsNullOrEmpty(compareError)) GUILayout.Label(compareError, ui.Caption);
        }
        GUILayout.EndVertical();
        if(!replay.Bridge) return;
        GUILayout.BeginVertical(ui.Card);
        if(GUILayout.Button("导出观测、评估和汇总表  CSV")) replay.Bridge.ExportInspectionReports();
        if(!string.IsNullOrEmpty(replay.Bridge.LastExportDirectory))
        {
            GUILayout.BeginHorizontal();
            if(GUILayout.Button("打开导出文件夹"))
                Application.OpenURL(new Uri(replay.Bridge.LastExportDirectory).AbsoluteUri);
            if(GUILayout.Button(Time.realtimeSinceStartupAsDouble<copiedUntil?"路径已复制":"复制路径"))
            {
                GUIUtility.systemCopyBuffer=replay.Bridge.LastExportDirectory;
                copiedUntil=Time.realtimeSinceStartupAsDouble+2;
            }
            GUILayout.EndHorizontal();
        }
        GUILayout.EndVertical();
    }

    public void Panel()
    {
        var ev=Event.current;
        if(ev.type==EventType.KeyDown && ev.keyCode==KeyCode.Escape)
        {
            ev.Use();
            Back();
            return;
        }
        if(replay.Bridge && replay.Bridge.ViewingArchiveComparison) return;
        var ui=replay.Interface;
        if(Detector.ViewingArchive){Detector.HistoryPanel();return;}
        if(comparing){ComparePanel(ui);return;}
        bool focus=compact && !Detector.Held;
        var safe=PatrolLayout.Safe;
        var layout=PatrolLayout.Current(624,showFeeds && !focus);
        bool previews=showFeeds && !focus && layout.FeedWidth>=84;
        Rect stage=layout.MainArea(safe,previews);
        Rect? overlay=null;
        if(Current<=View.Right)
        {
            if(focus) stage=new Rect(safe.x,safe.y+58,safe.width,safe.height-58);
            if(stage.width>=160 || focus)
            {
                PatrolUI.Fill(new Rect(0,0,Screen.width,Screen.height),new Color32(6,14,29,255));
                var rect=PatrolLayout.FitVideo(stage);
                Detector.Draw(rect,(int)Current);
                overlay=rect;
            }
        }
        if(replay.Bridge) replay.Bridge.DrawOperatorOverlay(overlay.HasValue?Feed((int)Current):observer,overlay);
        string state=Detector.Held?"等待重试":Detector.Saving?"停车留图":
            replay.Playing?"巡检中":Elapsed>=Duration?"已返回":Elapsed>0?"已暂停":"待出发";
        string motion=replay.Playing?(Detector.Running?"暂停并留图":"暂停"):Elapsed>=Duration?"再跑一次":Elapsed>0?"继续":"出发";
        bool enabled=GUI.enabled;
        if(focus)
        {
            ui.BeginFocus(replay.labelFont,safe);
            if(GUILayout.Button("返回操作台  Esc",GUILayout.Width(140))) FocusView(false);
            GUILayout.Label($"{views[(int)Current]}  ·  {Metres:F1} m   {state}",ui.Value);
            GUI.enabled=enabled && !Detector.Saving;
            if(GUILayout.Button(motion,ui.Primary,GUILayout.Width(100))) ToggleMotion();
            GUI.enabled=enabled;
            GUILayout.EndHorizontal();
            ui.End();
            return;
        }
        ui.Begin(layout,replay.labelFont,"小车巡检",state);
        GUILayout.BeginHorizontal();
        GUILayout.Label($"第 {replay.Day}/{replay.TotalDays} 天  {Metres:F1} m",ui.Clock);
        GUILayout.Label($"{views[(int)Current]} · 已存 {Detector.Today} 处",ui.Value);
        GUILayout.EndHorizontal();
        GUILayout.BeginHorizontal();
        GUI.enabled=enabled && !Detector.Saving;
        if(GUILayout.Button(Page==Module.Drive?"返回操作台":"返回行车控制")) Back();
        if(GUILayout.Button("放大画面")) FocusView(true);
        GUI.enabled=enabled && !Detector.Saving && replay.Day >= 2;
        if(GUILayout.Button(replay.Day==1?"第1天只演化":motion,ui.Primary)) ToggleMotion();
        GUILayout.EndHorizontal();
        GUI.enabled=enabled;
        if(Detector.Held)
        {
            GUILayout.BeginHorizontal();
            if(GUILayout.Button("保持停车 · 重试保存并继续", ui.Primary)) Detector.RetryHeld();
            if(GUILayout.Button("结束计划", GUILayout.Width(86))) EndScheduledPlan();
            GUILayout.EndHorizontal();
        }
        if(Detector.Failure!=null) GUILayout.Label("检测异常，请到检测设置查看详情。",ui.Caption);
        else GUILayout.Label(Detector.Saving?Detector.Status:Detector.Performance,ui.Caption);
        int page=GUILayout.Toolbar((int)Page,tabs);
        if(page!=(int)Page) SelectModule((Module)page);
        GUI.enabled=enabled && !Detector.Saving;
        panelScroll=GUILayout.BeginScrollView(panelScroll);
        if(Page==Module.Drive) Drive(ui);
        else if(Page==Module.Plan) replay.DrawPatrolCalendar(inPatrolMode: true);
        else if(Page==Module.Detection) Detector.Controls();
        else Records(ui);
        GUILayout.EndScrollView();
        GUI.enabled=enabled;
        if(layout.Panel.height>345)
        {
            GUILayout.BeginHorizontal();
            GUILayout.Label(Page==Module.Drive?"Esc  返回操作台":"Esc  回到行车控制",ui.Caption);
            GUILayout.Label(!Detector.Running?"检测关闭":Detector.Automatic?"自动停车已开":"手动停车",ui.Value);
            GUILayout.EndHorizontal();
        }
        ui.End();
        if(overlay.HasValue && overlay.Value.y-stage.y>=40*layout.Scale)
        {
            var image=overlay.Value;
            var bar=new Rect(image.x,image.y-39*layout.Scale,image.width,39*layout.Scale);
            PatrolUI.Fill(bar,new Color32(21,38,65,255));
            bar.xMin+=10;
            GUI.Label(bar,"主画面   /   "+views[(int)Current]+"镜头",ui.Caption);
            if(bar.width>240 && GUI.Button(new Rect(bar.xMax-128,bar.center.y-15,122,30),"返回跟随视角",ui.Primary))
                Switch(View.Follow);
        }
        if(!previews) return;
        for(int i=0;i<3;i++)
        {
            var rect=layout.Feed(i);
            ui.FeedHeader(rect,layout.Scale,i,views[i],Current==(View)i);
            Detector.Draw(rect,i);
            rect.yMin-=30*layout.Scale;
            if(GUI.Button(rect,GUIContent.none,GUIStyle.none))
            {
                Switch((View)i);
                if(stage.width<160) FocusView(true);
            }
        }
    }
    void OnDestroy()
    {
        if (Detector)
        {
            Detector.TaskCompleted -= OnPatrolTaskCompleted;
            Detector.TaskHeld -= OnPatrolTaskHeld;
        }
        foreach(var cam in cams) if(cam)
        {
            var rt=cam.targetTexture;
            cam.targetTexture=null;
            if(rt) {rt.Release();Destroy(rt);}
        }
        foreach(var rt in pair) if(rt) {rt.Release();Destroy(rt);}
        if(Cart) Destroy(Cart.gameObject);
    }
}
