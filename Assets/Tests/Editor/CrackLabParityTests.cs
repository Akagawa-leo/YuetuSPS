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

    [TestCase(0.05, 7, 10, 20)]
    [TestCase(0.10, 33, 38, 38)]
    [TestCase(0.15, 44, 158, 226)]
    public void BuiltInExamplesMatchReferenceEdgeCounts(double pressure, int at20, int at60, int at180)
    {
        var solver = new CrackLabSolver(CrackHistoryView.SampleSeed);
        solver.AdvanceTo(20, pressure);
        Assert.AreEqual(at20, solver.EdgeCount);
        solver.AdvanceTo(60, pressure);
        Assert.AreEqual(at60, solver.EdgeCount);
        solver.AdvanceTo(CrackHistoryView.SampleDuration, pressure);
        Assert.AreEqual(at180, solver.EdgeCount);
    }

    [Test]
    public void SamplePositionsCrackAndSideCameraAtTheSameTunnelMileage()
    {
        var cameras = new GameObject("Example camera group");
        var screen = new GameObject("Example screen", typeof(UnityEngine.UI.RawImage));
        var viewObject = new GameObject("Example crack view");
        try
        {
            cameras.transform.position = new Vector3(0, 4.2f, -12);
            var camera1 = new GameObject("Camera1").AddComponent<Camera>();
            camera1.transform.SetParent(cameras.transform, false);
            var camera2 = new GameObject("Camera2").AddComponent<Camera>();
            camera2.transform.SetParent(cameras.transform, false);
            var camera3 = new GameObject("Camera3").AddComponent<Camera>();
            camera3.transform.SetParent(cameras.transform, false);
            camera3.transform.localPosition = new Vector3(0, 0, -4);
            var switchView = cameras.AddComponent<CameraSwitch>();
            switchView.mainDisplay = screen.GetComponent<UnityEngine.UI.RawImage>();
            switchView.secondDisplay = switchView.mainDisplay;
            var view = CrackHistoryView.Create(viewObject.transform);
            view.ConfigureSample(0.10);
            Assert.AreSame(camera3, switchView.ActiveCamera);
            Assert.AreEqual(view.transform.position.z, camera3.transform.position.z, 0.0001f);
            Assert.AreEqual(6, view.transform.position.z, 0.0001f);
            view.RenderAt(0);
            Assert.AreEqual(0, view.DisplayedEdges);
        }
        finally
        {
            Object.DestroyImmediate(viewObject);
            Object.DestroyImmediate(cameras);
            Object.DestroyImmediate(screen);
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
