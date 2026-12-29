using System;
using System.Collections.Generic;
using System.Linq;

public enum PatrolDayStatus
{
    EvolutionOnly = 0,
    Pending = 1,
    InProgress = 2,
    Completed = 3,
    Interrupted = 4
}

public enum PatrolPlanState
{
    Idle = 0,
    Running = 1,
    Paused = 2,
    Held = 3,
    Interrupted = 4,
    Finished = 5
}

/// <summary>
/// Manages the 1..30 day patrol calendar, day statuses, trip counts, continuous multi-day
/// execution, interruption/resume, single-day reruns, and out-of-range shortening checks.
/// Pure C# (no Unity runtime dependency) for deterministic EditMode & PlayMode testing.
/// </summary>
public sealed class PatrolSchedule
{
    public const int MinDays = 1;
    public const int MaxDays = 30;

    [Serializable]
    public sealed class DayEntry
    {
        public int day;
        public bool selected;
        public int status; // PatrolDayStatus
        public int completedTrips;
        public string lastTaskId = "";
        public double interruptedOffset = -1;
        public bool doneInRun;

        public PatrolDayStatus Status
        {
            get => (PatrolDayStatus)status;
            set => status = (int)value;
        }
    }

    [Serializable]
    public sealed class Snapshot
    {
        public int totalDays = 30;
        public int state;
        public int currentDay;
        public int rangeStart = 2;
        public int rangeEnd = 30;
        public List<DayEntry> days = new List<DayEntry>();
    }

    readonly List<DayEntry> days = new List<DayEntry>();
    public int TotalDays { get; private set; } = 30;
    public PatrolPlanState State { get; private set; } = PatrolPlanState.Idle;
    public int CurrentDay { get; private set; }
    public bool ActiveSingleRerun { get; private set; }
    public int RangeStart { get; private set; } = 2;
    public int RangeEnd { get; private set; } = 30;
    public string LastNotice { get; private set; } = "";

    public IReadOnlyList<DayEntry> Days => days;
    public bool IsSingleDayNoPatrol => TotalDays <= 1;

    public PatrolSchedule(int totalDays = 30, bool selectDefaultRange = true)
    {
        ResetForDays(totalDays, selectDefaultRange);
    }

    public static string StatusLabel(PatrolDayStatus status)
    {
        switch (status)
        {
            case PatrolDayStatus.EvolutionOnly: return "只演化";
            case PatrolDayStatus.Pending: return "待巡检";
            case PatrolDayStatus.InProgress: return "进行中";
            case PatrolDayStatus.Completed: return "已完成";
            case PatrolDayStatus.Interrupted: return "中断";
            default: return "只演化";
        }
    }

    public static string StatusShort(PatrolDayStatus status)
    {
        switch (status)
        {
            case PatrolDayStatus.EvolutionOnly: return "演";
            case PatrolDayStatus.Pending: return "待";
            case PatrolDayStatus.InProgress: return "行";
            case PatrolDayStatus.Completed: return "完";
            case PatrolDayStatus.Interrupted: return "断";
            default: return "演";
        }
    }

    public static string PlanStateLabel(PatrolPlanState state, bool singleRerun = false)
    {
        if (singleRerun && (state == PatrolPlanState.Running || state == PatrolPlanState.Paused || state == PatrolPlanState.Held))
            return state == PatrolPlanState.Held ? "单日重跑 · 等待重试" :
                   state == PatrolPlanState.Paused ? "单日重跑 · 已暂停" : "单日重跑中";
        switch (state)
        {
            case PatrolPlanState.Idle: return "待启动";
            case PatrolPlanState.Running: return "连续巡检中";
            case PatrolPlanState.Paused: return "已暂停";
            case PatrolPlanState.Held: return "保存失败 · 等待重试";
            case PatrolPlanState.Interrupted: return "已中断 · 可接续";
            case PatrolPlanState.Finished: return "计划已完成";
            default: return "待启动";
        }
    }

    public DayEntry GetDay(int day)
    {
        if (day < 1 || day > days.Count) return null;
        return days[day - 1];
    }

    public bool IsPatrolAllowed(int day) => day >= 2 && day <= TotalDays;

    public int PlannedTripCount => days.Count(d => d.day >= 2 && d.selected);

    public int CompletedTripCount => days.Sum(d => Math.Max(0, d.completedTrips));

    public int CompletedInCurrentPlan => days.Count(d => d.day >= 2 && d.selected && d.doneInRun);

    public int RemainingInCurrentPlan => days.Count(d => d.day >= 2 && d.selected && !d.doneInRun);

    public bool HasInterruptedDays => days.Any(d => d.day >= 2 && d.Status == PatrolDayStatus.Interrupted);

    public bool HasActiveOrPausedPlan =>
        State == PatrolPlanState.Running || State == PatrolPlanState.Paused || State == PatrolPlanState.Held;

    public int NextPlannedDay
    {
        get
        {
            foreach (var d in days)
            {
                if (d.day < 2 || !d.selected || d.doneInRun) continue;
                if (d.day == CurrentDay && (State == PatrolPlanState.Running || State == PatrolPlanState.Paused || State == PatrolPlanState.Held))
                    continue;
                return d.day;
            }
            return 0;
        }
    }

    public int FirstRunnableDay
    {
        get
        {
            if (State == PatrolPlanState.Paused || State == PatrolPlanState.Held)
                return CurrentDay >= 2 ? CurrentDay : 0;
            // Prioritize an interrupted selected day first when resuming a broken plan.
            var interrupted = days.FirstOrDefault(d => d.day >= 2 && d.selected && d.Status == PatrolDayStatus.Interrupted && !d.doneInRun);
            if (interrupted != null) return interrupted.day;
            var pending = days.FirstOrDefault(d => d.day >= 2 && d.selected && !d.doneInRun);
            if (pending != null) return pending.day;
            var anySelected = days.FirstOrDefault(d => d.day >= 2 && d.selected);
            return anySelected != null ? anySelected.day : 0;
        }
    }

    public List<int> RemainingDaysList()
    {
        var list = new List<int>();
        foreach (var d in days)
            if (d.day >= 2 && d.selected && !d.doneInRun) list.Add(d.day);
        return list;
    }

    public void ResetForDays(int totalDays, bool selectDefaultRange = true)
    {
        TotalDays = Math.Clamp(totalDays, MinDays, MaxDays);
        State = PatrolPlanState.Idle;
        CurrentDay = 0;
        ActiveSingleRerun = false;
        LastNotice = TotalDays == 1 ? "当前仅 1 个模拟日，第 1 天默认只演化，无默认巡检趟次。" : "";
        days.Clear();
        for (int d = 1; d <= TotalDays; d++)
        {
            bool select = selectDefaultRange && d >= 2;
            days.Add(new DayEntry
            {
                day = d,
                selected = select,
                Status = d == 1 ? PatrolDayStatus.EvolutionOnly :
                    (select ? PatrolDayStatus.Pending : PatrolDayStatus.EvolutionOnly)
            });
        }
        RangeStart = TotalDays >= 2 ? 2 : 1;
        RangeEnd = TotalDays;
    }

    public void ExtendToDays(int newTotalDays, bool selectAddedDays = false)
    {
        int clamped = Math.Clamp(newTotalDays, MinDays, MaxDays);
        if (clamped <= TotalDays) return;
        for (int d = TotalDays + 1; d <= clamped; d++)
        {
            bool select = selectAddedDays && d >= 2;
            days.Add(new DayEntry
            {
                day = d,
                selected = select,
                Status = select ? PatrolDayStatus.Pending : PatrolDayStatus.EvolutionOnly
            });
        }
        TotalDays = clamped;
        if (RangeStart < 2 && TotalDays >= 2) RangeStart = 2;
        if (RangeEnd < RangeStart) RangeEnd = TotalDays;
        LastNotice = "";
    }

    public List<DayEntry> FindOutOfRangeDays(int newTotalDays)
    {
        int clamped = Math.Clamp(newTotalDays, MinDays, MaxDays);
        var result = new List<DayEntry>();
        for (int i = clamped; i < days.Count; i++)
        {
            var e = days[i];
            if (e.selected || e.completedTrips > 0 ||
                e.Status == PatrolDayStatus.InProgress || e.Status == PatrolDayStatus.Interrupted)
            {
                result.Add(e);
            }
        }
        return result;
    }

    public void TruncateToDays(int newTotalDays)
    {
        int clamped = Math.Clamp(newTotalDays, MinDays, MaxDays);
        if (clamped >= TotalDays) return;
        days.RemoveRange(clamped, days.Count - clamped);
        TotalDays = clamped;
        if (CurrentDay > TotalDays)
        {
            CurrentDay = 0;
            ActiveSingleRerun = false;
            if (State == PatrolPlanState.Running || State == PatrolPlanState.Paused || State == PatrolPlanState.Held)
                State = HasInterruptedDays ? PatrolPlanState.Interrupted : PatrolPlanState.Idle;
        }
        RangeStart = TotalDays >= 2 ? Math.Clamp(RangeStart, 2, TotalDays) : 1;
        RangeEnd = TotalDays >= 2 ? Math.Clamp(RangeEnd, RangeStart, TotalDays) : 1;
        if (TotalDays == 1)
        {
            State = PatrolPlanState.Idle;
            LastNotice = "当前仅 1 个模拟日，第 1 天默认只演化，无默认巡检趟次。";
        }
    }

    public bool SelectSingleDay(int day)
    {
        if (day == 1)
        {
            LastNotice = "第 1 天默认只演化，不安排巡检；请选择第 2 天及以上。";
            return false;
        }
        if (day < 2 || day > TotalDays)
        {
            LastNotice = $"日期超出范围（可选第 2–{TotalDays} 天）。";
            return false;
        }
        foreach (var e in days)
        {
            if (e.day == 1) continue;
            e.selected = e.day == day;
            e.doneInRun = false;
            if (!e.selected && e.Status == PatrolDayStatus.Pending)
                e.Status = e.completedTrips > 0 ? PatrolDayStatus.Completed : PatrolDayStatus.EvolutionOnly;
            else if (e.selected && e.Status == PatrolDayStatus.EvolutionOnly)
                e.Status = PatrolDayStatus.Pending;
        }
        RangeStart = day;
        RangeEnd = day;
        if (State == PatrolPlanState.Finished) State = PatrolPlanState.Idle;
        LastNotice = $"已选择单日巡检：第 {day} 天（预计 1 趟）。";
        return true;
    }

    public bool ToggleDay(int day)
    {
        if (day == 1)
        {
            LastNotice = "第 1 天默认只演化，不安排巡检。";
            return false;
        }
        var entry = GetDay(day);
        if (entry == null) return false;
        if (entry.Status == PatrolDayStatus.InProgress)
        {
            LastNotice = $"第 {day} 天正在巡检中，请先暂停或结束计划。";
            return false;
        }
        entry.selected = !entry.selected;
        entry.doneInRun = false;
        if (entry.selected)
        {
            if (entry.Status == PatrolDayStatus.EvolutionOnly)
                entry.Status = PatrolDayStatus.Pending;
        }
        else
        {
            if (entry.Status == PatrolDayStatus.Pending)
                entry.Status = entry.completedTrips > 0 ? PatrolDayStatus.Completed : PatrolDayStatus.EvolutionOnly;
        }
        if (State == PatrolPlanState.Finished && entry.selected) State = PatrolPlanState.Idle;
        LastNotice = $"当前计划已选 {PlannedTripCount} 趟巡检。";
        return true;
    }

    public bool SelectRange(int startDay, int endDay)
    {
        if (TotalDays <= 1)
        {
            LastNotice = "当前仅 1 个模拟日，第 1 天默认只演化，无默认巡检趟次。";
            return false;
        }
        int lo = Math.Clamp(Math.Min(startDay, endDay), 2, TotalDays);
        int hi = Math.Clamp(Math.Max(startDay, endDay), 2, TotalDays);
        bool adjustedDay1 = startDay <= 1 || endDay <= 1;
        foreach (var e in days)
        {
            if (e.day == 1) continue;
            bool inRange = e.day >= lo && e.day <= hi;
            e.selected = inRange;
            e.doneInRun = false;
            if (inRange)
            {
                if (e.Status == PatrolDayStatus.EvolutionOnly)
                    e.Status = PatrolDayStatus.Pending;
            }
            else if (e.Status == PatrolDayStatus.Pending)
            {
                e.Status = e.completedTrips > 0 ? PatrolDayStatus.Completed : PatrolDayStatus.EvolutionOnly;
            }
        }
        RangeStart = lo;
        RangeEnd = hi;
        if (State == PatrolPlanState.Finished) State = PatrolPlanState.Idle;
        int trips = hi - lo + 1;
        LastNotice = adjustedDay1
            ? $"第 1 天默认只演化，已自动调整为第 {lo}–{hi} 天（预计 {trips} 趟）。"
            : $"已选择第 {lo}–{hi} 天连续巡检（预计 {trips} 趟）。";
        return true;
    }

    public void SelectDefaultAll()
    {
        if (TotalDays <= 1)
        {
            LastNotice = "当前仅 1 个模拟日，第 1 天默认只演化，无默认巡检趟次。";
            return;
        }
        SelectRange(2, TotalDays);
    }

    public void ClearSelection()
    {
        foreach (var e in days)
        {
            if (e.day == 1 || e.Status == PatrolDayStatus.InProgress) continue;
            e.selected = false;
            e.doneInRun = false;
            if (e.Status == PatrolDayStatus.Pending)
                e.Status = e.completedTrips > 0 ? PatrolDayStatus.Completed : PatrolDayStatus.EvolutionOnly;
        }
        LastNotice = "已清空待巡检选择（历史已完成记录保留）。";
    }

    public bool StartOrResumePlan(out int targetDay, out bool resumeInPlace)
    {
        targetDay = 0;
        resumeInPlace = false;
        if (TotalDays <= 1)
        {
            LastNotice = "当前仅 1 个模拟日，第 1 天默认只演化，默认无巡检任务。";
            return false;
        }
        if (State == PatrolPlanState.Paused && CurrentDay >= 2)
        {
            ActiveSingleRerun = false;
            var cur = GetDay(CurrentDay);
            if (cur != null) cur.Status = PatrolDayStatus.InProgress;
            State = PatrolPlanState.Running;
            targetDay = CurrentDay;
            resumeInPlace = true;
            LastNotice = $"继续执行第 {CurrentDay} 天任务。";
            return true;
        }
        if (PlannedTripCount == 0)
        {
            LastNotice = "请先在巡检日历中至少选择 1 个巡检日（第 2 天及以上）。";
            return false;
        }
        // If every selected day was already finished in a prior run, reset doneInRun to execute the newly requested plan.
        if (RemainingInCurrentPlan == 0)
        {
            foreach (var d in days)
                if (d.day >= 2 && d.selected) d.doneInRun = false;
        }
        int next = FirstRunnableDay;
        if (next < 2)
        {
            LastNotice = "没有可执行的待巡检日期。";
            return false;
        }
        ActiveSingleRerun = false;
        CurrentDay = next;
        var entry = GetDay(next);
        entry.Status = PatrolDayStatus.InProgress;
        entry.interruptedOffset = -1;
        State = PatrolPlanState.Running;
        targetDay = next;
        resumeInPlace = false;
        LastNotice = $"开始执行计划：第 {next} 天（剩余 {RemainingInCurrentPlan} 趟）。";
        return true;
    }

    public bool BeginSingleDayRerun(int day)
    {
        if (day < 2 || day > TotalDays)
        {
            LastNotice = day == 1 ? "第 1 天默认只演化，不支持巡检重跑。" : $"日期越界（可选 2–{TotalDays}）。";
            return false;
        }
        // Preserve any previously in-progress planned day as interrupted rather than dropping it.
        if (CurrentDay >= 2 && CurrentDay != day)
        {
            var prev = GetDay(CurrentDay);
            if (prev != null && prev.Status == PatrolDayStatus.InProgress)
                prev.Status = PatrolDayStatus.Interrupted;
        }
        var entry = GetDay(day);
        ActiveSingleRerun = true;
        CurrentDay = day;
        entry.Status = PatrolDayStatus.InProgress;
        entry.interruptedOffset = -1;
        State = PatrolPlanState.Running;
        LastNotice = entry.completedTrips > 0
            ? $"开始重跑第 {day} 天（保留已有 {entry.completedTrips} 趟历史记录，将生成新任务号）。"
            : $"开始执行单日巡检：第 {day} 天。";
        return true;
    }

    public void MarkDayRunningExternal(int day)
    {
        if (day < 2 || day > TotalDays) return;
        var entry = GetDay(day);
        if (entry == null) return;
        if (State == PatrolPlanState.Idle || State == PatrolPlanState.Finished || State == PatrolPlanState.Interrupted)
            return;
        CurrentDay = day;
        entry.Status = PatrolDayStatus.InProgress;
    }

    public void MarkPaused()
    {
        if (State == PatrolPlanState.Running)
        {
            State = PatrolPlanState.Paused;
            LastNotice = CurrentDay >= 2 ? $"已暂停第 {CurrentDay} 天任务，可随时继续。" : "已暂停巡检计划。";
        }
    }

    public void MarkHeld(string reason = null)
    {
        if (CurrentDay >= 2)
        {
            var entry = GetDay(CurrentDay);
            if (entry != null) entry.Status = PatrolDayStatus.InProgress;
        }
        if (State == PatrolPlanState.Running || State == PatrolPlanState.Paused || ActiveSingleRerun)
            State = PatrolPlanState.Held;
        LastNotice = string.IsNullOrEmpty(reason) ? "保存或复核失败，停留在当前日期等待重试。" : reason;
    }

    public void MarkResumedFromHold()
    {
        if (State == PatrolPlanState.Held)
        {
            State = PatrolPlanState.Running;
            LastNotice = $"重试已恢复，继续第 {CurrentDay} 天。";
        }
    }

    public void MarkDayCompleted(int day, string taskId, out int nextPlannedDay)
    {
        nextPlannedDay = 0;
        var entry = GetDay(day);
        if (entry != null && day >= 2)
        {
            entry.completedTrips++;
            entry.lastTaskId = taskId ?? "";
            entry.Status = PatrolDayStatus.Completed;
            entry.interruptedOffset = -1;
            if (entry.selected && !ActiveSingleRerun) entry.doneInRun = true;
        }

        if (ActiveSingleRerun)
        {
            ActiveSingleRerun = false;
            CurrentDay = 0;
            State = HasInterruptedDays ? PatrolPlanState.Interrupted : PatrolPlanState.Idle;
            LastNotice = $"第 {day} 天单日巡检/重跑已完成并落盘。";
            return;
        }

        if (State != PatrolPlanState.Running && State != PatrolPlanState.Held)
            return;

        // Advance to the next uncompleted selected day in the plan.
        var next = days.FirstOrDefault(d => d.day >= 2 && d.selected && !d.doneInRun);
        if (next != null)
        {
            nextPlannedDay = next.day;
            CurrentDay = next.day;
            next.Status = PatrolDayStatus.InProgress;
            next.interruptedOffset = -1;
            State = PatrolPlanState.Running;
            LastNotice = $"第 {day} 天已落盘，自动进入第 {next.day} 天（剩余 {RemainingInCurrentPlan} 趟）。";
        }
        else
        {
            CurrentDay = 0;
            State = PatrolPlanState.Finished;
            LastNotice = $"连续巡检计划已完成（共完成 {CompletedInCurrentPlan} 趟）。";
        }
    }

    public void InterruptCurrent(double offsetSeconds = -1, string reason = null)
    {
        if (CurrentDay >= 2)
        {
            var entry = GetDay(CurrentDay);
            if (entry != null && entry.Status == PatrolDayStatus.InProgress)
            {
                entry.Status = PatrolDayStatus.Interrupted;
                entry.interruptedOffset = offsetSeconds;
            }
        }
        bool wasActive = HasActiveOrPausedPlan || ActiveSingleRerun;
        ActiveSingleRerun = false;
        CurrentDay = 0;
        if (wasActive || HasInterruptedDays)
            State = HasInterruptedDays || RemainingInCurrentPlan > 0 ? PatrolPlanState.Interrupted : PatrolPlanState.Idle;
        LastNotice = !string.IsNullOrEmpty(reason) ? reason
            : State == PatrolPlanState.Interrupted ? "巡检计划已中断，已完成日期已保留，可随时接续剩余任务。" : "已结束当前巡检计划。";
    }

    public void SyncCompletedTasks(IEnumerable<PatrolTaskRecord> tasks)
    {
        if (tasks == null) return;
        var byDay = tasks.Where(t => t != null && t.day >= 2 && t.day <= TotalDays)
            .GroupBy(t => t.day)
            .ToDictionary(g => g.Key, g => g.OrderBy(t => t.taskId, StringComparer.Ordinal).ToList());
        foreach (var e in days)
        {
            if (e.day == 1) continue;
            if (!byDay.TryGetValue(e.day, out var list) || list.Count == 0) continue;
            if (list.Count > e.completedTrips) e.completedTrips = list.Count;
            e.lastTaskId = list[list.Count - 1].taskId;
            if (e.Status == PatrolDayStatus.EvolutionOnly || e.Status == PatrolDayStatus.Pending)
                e.Status = PatrolDayStatus.Completed;
        }
    }

    public Snapshot ToSnapshot()
    {
        var snap = new Snapshot
        {
            totalDays = TotalDays,
            // Persist Running/Paused/Held as Interrupted so reopening an experiment cleanly offers resume!
            state = (int)(HasActiveOrPausedPlan ? PatrolPlanState.Interrupted : State),
            currentDay = CurrentDay,
            rangeStart = RangeStart,
            rangeEnd = RangeEnd,
            days = new List<DayEntry>(days.Count)
        };
        foreach (var d in days)
        {
            var copyStatus = d.Status == PatrolDayStatus.InProgress ? PatrolDayStatus.Interrupted : d.Status;
            snap.days.Add(new DayEntry
            {
                day = d.day,
                selected = d.selected,
                status = (int)copyStatus,
                completedTrips = d.completedTrips,
                lastTaskId = d.lastTaskId,
                interruptedOffset = d.interruptedOffset,
                doneInRun = d.doneInRun
            });
        }
        return snap;
    }

    public void LoadSnapshot(Snapshot snap, int fallbackDays)
    {
        if (snap == null || snap.days == null || snap.days.Count == 0)
        {
            ResetForDays(fallbackDays, true);
            return;
        }
        TotalDays = Math.Clamp(snap.totalDays > 0 ? snap.totalDays : fallbackDays, MinDays, MaxDays);
        days.Clear();
        for (int d = 1; d <= TotalDays; d++)
        {
            var src = snap.days.FirstOrDefault(x => x.day == d);
            if (src != null)
            {
                var st = (PatrolDayStatus)src.status;
                if (d == 1) st = PatrolDayStatus.EvolutionOnly;
                else if (st == PatrolDayStatus.InProgress) st = PatrolDayStatus.Interrupted;
                days.Add(new DayEntry
                {
                    day = d,
                    selected = d >= 2 && src.selected,
                    Status = st,
                    completedTrips = Math.Max(0, src.completedTrips),
                    lastTaskId = src.lastTaskId ?? "",
                    interruptedOffset = src.interruptedOffset,
                    doneInRun = src.doneInRun
                });
            }
            else
            {
                days.Add(new DayEntry
                {
                    day = d,
                    selected = false,
                    Status = PatrolDayStatus.EvolutionOnly
                });
            }
        }
        ActiveSingleRerun = false;
        CurrentDay = 0;
        RangeStart = TotalDays >= 2 ? Math.Clamp(snap.rangeStart, 2, TotalDays) : 1;
        RangeEnd = TotalDays >= 2 ? Math.Clamp(snap.rangeEnd, RangeStart, TotalDays) : 1;
        var restoredState = (PatrolPlanState)snap.state;
        if (restoredState == PatrolPlanState.Running || restoredState == PatrolPlanState.Paused || restoredState == PatrolPlanState.Held)
            restoredState = PatrolPlanState.Interrupted;
        State = HasInterruptedDays ? PatrolPlanState.Interrupted : restoredState;
        LastNotice = State == PatrolPlanState.Interrupted ? "检测到上次未完成的巡检计划，可点击「接续中断计划」。" : "";
    }
}
