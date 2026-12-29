using System;
using UnityEngine;

// Simulation time is zero based. The displayed day is one based.
public static class ReplayPlan
{
    public const int Day = ReplayGrowth.Day;
    public static int Start(int day) => (day - 1) * Day;
    public static string When(int second) =>
        $"第 {1 + second / Day} 天 {second / 3600 % 24:00}:{second / 60 % 60:00}:{second % 60:00}";

    public static double CrackProgress(double seconds, bool month) => month
        ? MonthEvolution.At(seconds).progress
        : Math.Clamp(seconds / ReplayGrowth.End, 0.0, 1.0);

    // First whole simulation second when the existing history has a visible segment.
    public static int FirstVisible(double first, double span, bool month)
    {
        if (span <= 0 || first < 0 || first > span) return -1;
        int lo = 0, hi = month ? 30 * Day - 1 : ReplayGrowth.End;
        if (CrackProgress(hi,month) * span < first) return -1;
        while (lo < hi)
        {
            int mid = lo + (hi - lo) / 2;
            if (CrackProgress(mid,month) * span >= first) hi = mid;
            else lo = mid + 1;
        }
        return lo;
    }

    public static string DateText(int day) => UnifiedPatrolBridge.VirtualDay(Mathf.Max(1, day));
    public static string WhenWithDate(int second)
    {
        int d = 1 + second / Day;
        return $"第 {d} 天 ({DateText(d)}) {second / 3600 % 24:00}:{second / 60 % 60:00}:{second % 60:00}";
    }

    static GUIStyle centeredDay;
    static readonly string[] Days = { "第 1 天", "第 2 天", "第 3 天" };
    public static int ChooseDay(int current, int total)
    {
        total = Mathf.Clamp(total, 1, 30);
        current = Mathf.Clamp(current, 1, total);
        if (total == 1)
        {
            GUILayout.Label($"第 1 天   ·   {DateText(1)}（共 1 天）");
            return 1;
        }
        if (total == 3) return 1 + GUILayout.Toolbar(current - 1, Days);
        centeredDay ??= new GUIStyle(GUI.skin.label) { alignment = TextAnchor.MiddleCenter, wordWrap = false };
        GUILayout.BeginHorizontal();
        if (GUILayout.Button("首日", GUILayout.Width(44))) current = 1;
        if (GUILayout.Button("前一天")) current--;
        GUILayout.Label($"{current}/{total} 天", centeredDay, GUILayout.Width(62));
        if (GUILayout.Button("后一天")) current++;
        if (GUILayout.Button("末日", GUILayout.Width(44))) current = total;
        GUILayout.EndHorizontal();
        return Mathf.Clamp(current, 1, total);
    }

    public static int ChooseDayWithJump(int current, int total, ref string inputText, ref string errorText)
    {
        total = Mathf.Clamp(total, 1, 30);
        int chosen = ChooseDay(current, total);
        if (chosen != current)
        {
            inputText = chosen.ToString();
            errorText = "";
            return chosen;
        }
        GUILayout.BeginHorizontal();
        GUILayout.Label($"模拟日期 {DateText(current)}", GUILayout.ExpandWidth(true));
        GUILayout.Label("跳至第", GUILayout.Width(46));
        inputText = GUILayout.TextField(inputText ?? current.ToString(), 3, GUILayout.Width(42));
        GUILayout.Label("天", GUILayout.Width(20));
        bool submit = GUILayout.Button("跳转", GUILayout.Width(52));
        GUILayout.EndHorizontal();
        if (submit)
        {
            if (int.TryParse((inputText ?? "").Trim(), out int parsed) && parsed >= 1 && parsed <= total)
            {
                errorText = "";
                return parsed;
            }
            errorText = $"请输入 1–{total} 之间的整数天数。";
        }
        return current;
    }
}
