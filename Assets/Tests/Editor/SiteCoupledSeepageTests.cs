using NUnit.Framework;
using UnityEngine;

public sealed class SiteCoupledSeepageTests
{
    [Test]
    public void CoupledSolverEstablishesTwoWayPhysicsAndElevationCausality()
    {
        var dry = SiteEvolution.SolveDetailed(0, 18f, 3.2f, 0, false, 1f, false);
        var mid = SiteEvolution.SolveDetailed(0, 18f, 3.2f, 0, false, 1f, true);
        var shifted = SiteEvolution.SolveDetailed(0, 18f, 3.2f, 86400, false, 1f, true);
        var low = SiteEvolution.SolveDetailed(0, 18f, 1.2f, 0, false, 1f, true);
        var high = SiteEvolution.SolveDetailed(0, 18f, 6.5f, 0, false, 1f, true);
        var crown = SiteEvolution.SolveDetailed(2, 18f, 1.0f, 0, false, 1f, true);
        var slow = SiteEvolution.SolveDetailed(0, 18f, 3.2f, 0, false, 0.5f, true);

        Assert.AreEqual("CrackLabV4+tunnel42", mid.engine);
        Assert.AreEqual(dry.seed, mid.seed);
        Assert.IsNotNull(mid.morphology);
        Assert.IsTrue(mid.morphology.IsValid(0));
        Assert.IsNotNull(mid.coupling);
        Assert.IsTrue(mid.coupling.IsValid(0));
        Assert.IsNotNull(mid.seepageKeys);
        Assert.Greater(mid.seepageKeys.Length, 10);
        Assert.AreEqual(43200, mid.coupling.breakthroughSecond);
        Assert.AreEqual(mid.coupling.breakthroughSecond, mid.seepageKeys[0].second);
        Assert.Greater(mid.coupling.peakConductanceGain, 1.5f);
        Assert.Greater(mid.coupling.peakPressurePa, 1000f);

        // Two-way feedback (Seepage -> Crack): wet softening accelerates crack severity
        Assert.Greater(mid.keys[^1].fraction, dry.keys[^1].fraction,
            "Hydro-mechanical moisture softening should increase crack evolution fraction over dry baseline");

        // Hydrostatic head monotonicity (Low -> Mid -> High -> Crown)
        Assert.Greater(low.coupling.headM, mid.coupling.headM);
        Assert.Greater(mid.coupling.headM, high.coupling.headM);
        Assert.Greater(high.coupling.headM, crown.coupling.headM);

        Assert.Less(low.coupling.breakthroughSecond, mid.coupling.breakthroughSecond);
        Assert.Less(mid.coupling.breakthroughSecond, high.coupling.breakthroughSecond);
        Assert.Less(high.coupling.breakthroughSecond, crown.coupling.breakthroughSecond);

        Assert.Greater(low.coupling.peakVolumePerArea, mid.coupling.peakVolumePerArea);
        Assert.Greater(mid.coupling.peakVolumePerArea, high.coupling.peakVolumePerArea);
        Assert.Greater(high.coupling.peakVolumePerArea, crown.coupling.peakVolumePerArea);

        Assert.Greater(low.coupling.peakPressurePa, mid.coupling.peakPressurePa);
        Assert.Greater(mid.coupling.peakPressurePa, crown.coupling.peakPressurePa);

        // Crack rate causality: slower crack growth delays hydraulic breakthrough
        Assert.Greater(slow.coupling.breakthroughSecond, mid.coupling.breakthroughSecond);
        Assert.Less(slow.coupling.peakVolumePerArea, mid.coupling.peakVolumePerArea);

        // Shift invariance
        Assert.AreEqual(mid.coupling.breakthroughSecond + 86400, shifted.coupling.breakthroughSecond);
        Assert.AreEqual(mid.coupling.locusU, shifted.coupling.locusU, 1e-4f);
        Assert.AreEqual(mid.coupling.locusV, shifted.coupling.locusV, 1e-4f);
        Assert.AreEqual(
            ReplayGrowth.At(mid.seepageKeys, 86400),
            ReplayGrowth.At(shifted.seepageKeys, 172800),
            1e-5f);
    }

    [Test]
    public void CoupledSeepageLocusStaysAnchoredToCrackAndRewindsCleanly()
    {
        var result = SiteEvolution.SolveDetailed(0, 16f, 3.2f, 0, false, 1f, true);
        int bt = result.coupling.breakthroughSecond;
        Assert.Greater(bt, 0);
        Assert.Zero(ReplayGrowth.At(result.seepageKeys, bt - 1));
        float atBt = ReplayGrowth.At(result.seepageKeys, bt);
        float atDay2 = ReplayGrowth.At(result.seepageKeys, 86400);
        float atDay3 = ReplayGrowth.At(result.seepageKeys, 259199);
        Assert.Greater(atBt, 0f);
        Assert.Greater(atDay2, atBt);
        Assert.Greater(atDay3, atDay2);
        Assert.Zero(ReplayGrowth.At(result.seepageKeys, 0));

        var host = new GameObject("A02LocusTestCrack");
        var dampHost = new GameObject("A02LocusTestSeepage");
        try
        {
            host.transform.rotation = Quaternion.Euler(0, 90, 0);
            host.AddComponent<MeshFilter>();
            var renderer = host.AddComponent<MeshRenderer>();
            var crackMesh = SiteCrackMesh.Attach(renderer, result.morphology);

            dampHost.transform.rotation = host.transform.rotation;
            dampHost.AddComponent<MeshFilter>();
            var dampRenderer = dampHost.AddComponent<MeshRenderer>();
            var seepageMesh = SiteSeepageMesh.Attach(dampRenderer, result.morphology, result.coupling, result.seed);

            Vector3 centre = new Vector3(6.5f, 3.2f, 16f);
            Vector3 baseScale = new Vector3(0.88f, 0.75f, 1f);

            // Before breakthrough: seepage mesh disabled
            seepageMesh.Render(bt - 1, centre, 0.6f, 1.8f, 0f, baseScale, -Vector3.right, crackMesh, true);
            Assert.IsFalse(seepageMesh.HasGeometry);

            crackMesh.Render(bt, centre, 0.6f, 1.8f, ReplayGrowth.At(result.keys, bt));
            Vector3 locusAtBt = crackMesh.LocusWorldPosition(centre, 0.6f, 1.8f, result.coupling.locusU, result.coupling.locusV);
            seepageMesh.Render(bt, centre, 0.6f, 1.8f, atBt, baseScale, -Vector3.right, crackMesh, true);
            Assert.IsTrue(seepageMesh.HasGeometry);
            Assert.AreEqual(atBt, Mathf.Pow(dampHost.transform.localScale.x / 0.88f, 2f), 1e-5f,
                "SiteSeepageMesh must preserve exact localScale.x invariant for StageModeCheck");
            float btExtent = dampRenderer.bounds.size.magnitude;

            crackMesh.Render(259199, centre, 0.6f, 1.8f, ReplayGrowth.At(result.keys, 259199));
            Vector3 locusAtEnd = crackMesh.LocusWorldPosition(centre, 0.6f, 1.8f, result.coupling.locusU, result.coupling.locusV);
            seepageMesh.Render(259199, centre, 0.6f, 1.8f, atDay3, baseScale, -Vector3.right, crackMesh, true);
            Assert.Greater(dampRenderer.bounds.size.magnitude, btExtent,
                "Fracture-conformal seepage halo should expand from breakthrough through Day 3");
            Assert.AreEqual(atDay3, Mathf.Pow(dampHost.transform.localScale.x / 0.88f, 2f), 1e-5f);

            Assert.Less(Vector3.Distance(locusAtBt, locusAtEnd), 1e-5f,
                "Breakthrough locus on crack must stay stationary as crack continues growing");
            Assert.Less(Vector3.Distance(locusAtBt, centre), 0.9f,
                "Breakthrough locus must stay within crack physical envelope");

            // Rewind hides seepage cleanly
            seepageMesh.Render(0, centre, 0.6f, 1.8f, 0f, baseScale, -Vector3.right, crackMesh, true);
            Assert.IsFalse(seepageMesh.HasGeometry);
        }
        finally
        {
            Object.DestroyImmediate(dampHost);
            Object.DestroyImmediate(host);
        }
    }
}
