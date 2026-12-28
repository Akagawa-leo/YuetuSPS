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

    static readonly string[] Days = { "第 1 天", "第 2 天", "第 3 天" };
    public static int ChooseDay(int current, int total)
    {
        if (total == 3) return 1 + GUILayout.Toolbar(current - 1, Days);
        GUILayout.BeginHorizontal();
        if (GUILayout.Button("首日")) current = 1;
        if (GUILayout.Button("前一天")) current--;
        GUILayout.Label($"第 {current} 天", GUILayout.Width(68));
        if (GUILayout.Button("后一天")) current++;
        if (GUILayout.Button("末日")) current = total;
        GUILayout.EndHorizontal();
        return Mathf.Clamp(current, 1, total);
    }
}
