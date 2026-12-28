using NUnit.Framework;
using UnityEngine;
using Yuetu.SimulationTime;

public sealed class ReplayPlanTests
{
    [TestCase(0, "第 1 天 00:00:00")]
    [TestCase(86399, "第 1 天 23:59:59")]
    [TestCase(86400, "第 2 天 00:00:00")]
    [TestCase(2591999, "第 30 天 23:59:59")]
    public void ClockDisplaysTheCorrectDay(int second, string expected)
    {
        Assert.AreEqual(expected, ReplayPlan.When(second));
    }

    [TestCase(false)]
    [TestCase(true)]
    public void TimelineMatchesTheFirstRenderedEdge(bool month)
    {
        var history = CrackHistory.Parse(Resources.Load<TextAsset>("CrackLab/DemoHistory").text);
        double span = history[history.Count - 1].Seconds;
        int start = ReplayPlan.FirstVisible(history[0].Seconds, span, month);
        Assert.Greater(start, 0);
        Assert.Zero(history.VisibleCount(ReplayPlan.CrackProgress(start - 1,month) * span));
        Assert.Greater(history.VisibleCount(ReplayPlan.CrackProgress(start,month) * span), 0);
    }

    [TestCase(1)]
    [TestCase(3)]
    [TestCase(30)]
    public void ManualTracksRespectTheDateAndRewind(int day)
    {
        int start = ReplayPlan.Start(day);
        var crack = SiteEvolution.Solve(0,18,3.2f,start,false);
        var water = SiteEvolution.Solve(0,18,3.2f,start+43200,true);
        Assert.Zero(ReplayGrowth.At(crack, start-1));
        Assert.Greater(ReplayGrowth.At(crack, start), 0);
        Assert.Zero(ReplayGrowth.At(water, start + 43199));
        Assert.Greater(ReplayGrowth.At(water, start + 43200), 0);
        Assert.Greater(ReplayGrowth.At(crack,start+86400),ReplayGrowth.At(crack,start));
        Assert.Greater(ReplayGrowth.At(water,start+86400),ReplayGrowth.At(water,start+43200));
        Assert.Zero(ReplayGrowth.At(crack, start-1));
    }

    [Test]
    public void SitesUseSeparateMaterialAndClock()
    {
        var a=SiteEvolution.Solve(0,18,3.2f,0,false);
        var b=SiteEvolution.Solve(1,18,3.2f,0,false);
        var shifted=SiteEvolution.Solve(0,18,3.2f,86400,false);
        Assert.AreNotEqual(ReplayGrowth.At(a,86400),ReplayGrowth.At(b,86400));
        Assert.AreEqual(ReplayGrowth.At(a,86400),ReplayGrowth.At(shifted,172800));
        Assert.AreEqual(ReplayGrowth.At(a,86400),ReplayGrowth.At(SiteEvolution.Solve(0,18,3.2f,0,false),86400));
    }
}
