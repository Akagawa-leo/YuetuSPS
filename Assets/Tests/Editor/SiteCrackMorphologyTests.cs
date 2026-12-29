using NUnit.Framework;
using UnityEngine;

public sealed class SiteCrackMorphologyTests
{
    [Test]
    public void SolverExportsRealCurvedAndBranchedMorphology()
    {
        var result = SiteEvolution.SolveDetailed(0, 18f, 3.2f, 0, false);
        Assert.AreEqual("CrackLabV4", result.engine);
        Assert.IsNotNull(result.morphology);
        Assert.IsTrue(result.morphology.IsValid(0));
        Assert.GreaterOrEqual(result.morphology.segments.Length, 10);
        Assert.GreaterOrEqual(result.morphology.forks, 1, "Expected at least one branch junction from CrackLabV4");
        Assert.Greater(result.morphology.widthNorm, 0f, "Expected lateral bending");
        Assert.AreEqual(0, result.morphology.VisibleCount(-1));
        int day1 = result.morphology.VisibleCount(0);
        int day2 = result.morphology.VisibleCount(86400);
        int day3 = result.morphology.VisibleCount(259199);
        Assert.Greater(day1, 0);
        Assert.Greater(day2, day1);
        Assert.Greater(day3, day2);
        Assert.Greater(result.morphology.VisibleBranchCount(259199), 0);

        // Shift invariance and site independence
        var shifted = SiteEvolution.SolveDetailed(0, 18f, 3.2f, 86400, false);
        Assert.AreEqual(day1, shifted.morphology.VisibleCount(86400));
        Assert.AreEqual(0, shifted.morphology.VisibleCount(86399));
        var otherWall = SiteEvolution.SolveDetailed(1, 18f, 3.2f, 0, false);
        Assert.AreNotEqual(result.seed, otherWall.seed);
    }

    [Test]
    public void SiteCrackMeshGrowsRewindsAndPreservesAnchorAndWorldVertices()
    {
        var result = SiteEvolution.SolveDetailed(0, 18f, 3.2f, 86400, false);
        var host = new GameObject("A01TestCrack");
        try
        {
            host.transform.rotation = Quaternion.Euler(0, 90, 0);
            host.AddComponent<MeshFilter>();
            var renderer = host.AddComponent<MeshRenderer>();
            var crackMesh = SiteCrackMesh.Attach(renderer, result.morphology);
            Vector3 centre = new Vector3(6.5f, 3.2f, 18f);

            // Before onset: invisible, zero segments
            float f0 = ReplayGrowth.At(result.keys, 86399);
            crackMesh.Render(86399, centre, 0.33f, 1f, f0);
            Assert.IsFalse(renderer.enabled);
            Assert.AreEqual(0, crackMesh.VisibleSegments);

            // Onset Day 2
            float f1 = ReplayGrowth.At(result.keys, 86400);
            crackMesh.Render(86400, centre, 0.33f, 1f, f1);
            Assert.IsTrue(renderer.enabled);
            Assert.IsTrue(crackMesh.HasGeometry);
            int c1 = crackMesh.VisibleSegments;
            Vector3 anchor1 = host.transform.position - host.transform.up * (host.transform.localScale.y * 0.5f);
            Vector3 firstWorldVertAtDay2 = host.transform.TransformPoint(host.GetComponent<MeshFilter>().sharedMesh.vertices[0]);

            // Growth through Day 3 end
            float f2 = ReplayGrowth.At(result.keys, 259199);
            crackMesh.Render(259199, centre, 0.33f, 1f, f2);
            int c2 = crackMesh.VisibleSegments;
            Assert.Greater(c2, c1);
            Assert.Greater(crackMesh.VisibleBranchSegments, 0);
            Assert.AreEqual(f2, host.transform.localScale.y, 1e-4f);
            Vector3 anchor2 = host.transform.position - host.transform.up * (host.transform.localScale.y * 0.5f);
            Assert.Less(Vector3.Distance(anchor1, anchor2), 1e-4f, "Bottom anchor must stay fixed");

            // Check that the existing root crack vertex stayed in the same world spot (no rubber-band stretching)
            Vector3 firstWorldVertAtDay3 = host.transform.TransformPoint(host.GetComponent<MeshFilter>().sharedMesh.vertices[0]);
            Assert.Less(Vector3.Distance(firstWorldVertAtDay2, firstWorldVertAtDay3), 0.015f,
                "Existing crack path should remain anchored in world space while width widens modestly");

            // Rewind back to Day 2 onset
            crackMesh.Render(86400, centre, 0.33f, 1f, f1);
            Assert.AreEqual(c1, crackMesh.VisibleSegments);
            Assert.AreEqual(f1, host.transform.localScale.y, 1e-4f);
        }
        finally
        {
            Object.DestroyImmediate(host);
        }
    }
}
