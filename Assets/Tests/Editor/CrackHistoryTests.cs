using System.IO;
using NUnit.Framework;
using UnityEngine;
using Yuetu.SimulationTime;

public sealed class CrackHistoryTests
{
    [Test]
    public void ExampleCanBeReadForwardAndBackwardAtFractionalSeconds()
    {
        var demo = Resources.Load<TextAsset>("CrackLab/DemoHistory");
        Assert.IsNotNull(demo);
        var history = CrackHistory.Parse(demo.text);
        Assert.AreEqual(180, history.Duration);
        Assert.AreEqual(0, history.VisibleCount(0));
        Assert.AreEqual(0, history.VisibleCount(0.28));
        Assert.Greater(history.VisibleCount(0.3), 0);
        Assert.AreEqual(7, history.VisibleCount(1));
        Assert.AreEqual(33, history.VisibleCount(20));
        Assert.AreEqual(38, history.VisibleCount(180));
        Assert.AreEqual(7, history.VisibleCount(1));
    }

    [Test]
    public void ViewShowsOnlyTheSelectedPrefixAndCanResumeFollowingClock()
    {
        var parent = new GameObject("Crack view test");
        try
        {
            var view = CrackHistoryView.Create(parent.transform);
            view.Load(Resources.Load<TextAsset>("CrackLab/DemoHistory").text);
            var renderer = view.GetComponent<MeshRenderer>();
            var mesh = view.GetComponent<MeshFilter>().sharedMesh;
            Assert.IsFalse(renderer.enabled);
            view.RenderAt(180);
            Assert.IsTrue(renderer.enabled);
            Assert.AreEqual(38 * 6, mesh.GetIndexCount(0));
            view.PreviewAt(1);
            Assert.AreEqual(7 * 6, mesh.GetIndexCount(0));
            view.RenderAt(160);
            Assert.AreEqual(7, view.DisplayedEdges);
            view.FollowClock(20);
            Assert.AreEqual(33 * 6, mesh.GetIndexCount(0));
            view.PreviewAt(0);
            Assert.IsFalse(renderer.enabled);
        }
        finally { Object.DestroyImmediate(parent); }
    }

    [TestCase("{\"version\":\"3.0\",\"timeSec\":1,\"edges\":[]}")]
    [TestCase("{\"version\":\"3.1\",\"timeSec\":1,\"edges\":[{\"from\":[0,0],\"to\":[0,1],\"timeSec\":2}]}")]
    [TestCase("{\"version\":\"3.1\",\"timeSec\":1,\"edges\":[{\"from\":[0,0],\"to\":[250,1],\"timeSec\":1}]}")]
    public void InvalidExportsAreRejected(string json) => Assert.Throws<InvalidDataException>(() => CrackHistory.Parse(json));
}
