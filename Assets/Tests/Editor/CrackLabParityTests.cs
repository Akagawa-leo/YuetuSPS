using NUnit.Framework;
using UnityEngine;
using Yuetu.SimulationTime;

public sealed class CrackLabParityTests
{
    [Test]
    public void Seed42LoadUnloadReloadMatchesOriginalV31Export()
    {
        var expected = CrackHistory.Parse(Resources.Load<TextAsset>("CrackLab/DemoHistory").text);
        var solver = new CrackLabSolver(42);
        for (int second = 1; second <= 60; second++) solver.AdvanceTo(second, 0.1);
        Assert.AreEqual(expected.VisibleCount(60), solver.EdgeCount);
        int atUnload = solver.EdgeCount;
        for (int second = 61; second <= 120; second++) solver.AdvanceTo(second, 0);
        Assert.AreEqual(atUnload, solver.EdgeCount, "Unloading must not erase existing edges.");
        for (int second = 121; second <= 180; second++) solver.AdvanceTo(second, 0.1);
        var actual = CrackHistory.Parse(solver.ExportJson());
        Assert.AreEqual(expected.Duration, actual.Duration);
        Assert.AreEqual(expected.Count, actual.Count);
        for (int i = 0; i < expected.Count; i++)
        {
            Assert.AreEqual(expected[i].From, actual[i].From, $"Edge {i} start");
            Assert.AreEqual(expected[i].To, actual[i].To, $"Edge {i} end");
            Assert.That(actual[i].Seconds, Is.EqualTo(expected[i].Seconds).Within(1e-5), $"Edge {i} time");
        }
    }

    [Test]
    public void IncreasedPressureCanCreateNewEdgesAndNoPressureDoesNotStartAFreshCrack()
    {
        var solver = new CrackLabSolver(42);
        solver.AdvanceTo(10, 0);
        Assert.AreEqual(0, solver.EdgeCount);
        solver.AdvanceTo(70, 0.1);
        Assert.Greater(solver.EdgeCount, 0);
        int before = solver.EdgeCount;
        solver.AdvanceTo(130, 0.15);
        Assert.Greater(solver.EdgeCount, before);
    }
}
