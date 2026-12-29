using System.Collections.Generic;
using NUnit.Framework;
using UnityEngine;
using static PatrolDetection;

public sealed class PatrolDecisionTests
{
    static Sample MakeSample(int day, int frame, double seconds, float metres, bool returning, params FeedResult[] feeds)
    {
        var poses = new PatrolDetection.Pose[3];
        for (int i = 0; i < 3; i++)
        {
            poses[i] = new PatrolDetection.Pose
            {
                camera = i == 0 ? "Front" : i == 1 ? "Left" : "Right",
                position = new Vector3(0f, 3.2f, metres),
                rotation = i == 0 ? Quaternion.identity : i == 1 ? Quaternion.Euler(0, -90, 0) : Quaternion.Euler(0, 90, 0),
                projection = Matrix4x4.Perspective(i == 0 ? 65f : 58f, 16f / 9f, 0.04f, 100f)
            };
        }
        return new Sample
        {
            day = day,
            frame = frame,
            seconds = seconds,
            metres = metres,
            returning = returning,
            poses = poses,
            result = new Result { frame = frame, feeds = feeds }
        };
    }

    static GameObject MakeWall(string name, Vector3 pos, Vector3 scale)
    {
        var go = GameObject.CreatePrimitive(PrimitiveType.Cube);
        go.name = name;
        go.transform.position = pos;
        go.transform.localScale = scale;
        return go;
    }

    [Test]
    public void ConfirmationTrackerRequiresTwoDistinctFramesAndRejectsSameFrameDoubleCount()
    {
        var tracker = new PatrolConfirmation();
        var b1 = new Box { label = "crack", wall = "right", method = "wall-change", point = new Vector3(6.8f, 3.2f, 16.0f), x = 440, y = 240, w = 24, h = 100 };
        var s1 = MakeSample(2, 10, 86410.0, 15.5f, false);
        tracker.BeginFrame(s1);
        var t1 = tracker.Observe(s1, 2, b1, true);
        Assert.AreEqual(1, t1.distinctFrames);

        // Re-observing the same frame must NEVER increment distinctFrames.
        var t1Dup = tracker.Observe(s1, 2, b1, true);
        Assert.AreEqual(1, t1Dup.distinctFrames);

        // Next distinct frame (even with 1 dropped frame: 10 -> 12) confirms.
        var s2 = MakeSample(2, 12, 86410.7, 16.0f, false);
        tracker.BeginFrame(s2);
        var b2 = new Box { label = "crack", wall = "right", method = "wall-change", point = new Vector3(6.8f, 3.22f, 16.03f), x = 475, y = 240, w = 24, h = 100 };
        var t2 = tracker.Observe(s2, 2, b2, true);
        Assert.AreEqual(2, t2.distinctFrames);

        // Day switch or time jump clears expired evidence cleanly.
        var sNextDay = MakeSample(3, 13, 172810.0, 16.0f, false);
        tracker.BeginFrame(sNextDay);
        Assert.AreEqual(0, tracker.ActiveTrackCount);
    }

    [Test]
    public void UnifiedPipelineFiltersStructuralDistractorsAndConfirmsMultiFrameRealDefects()
    {
        var rightWall = MakeWall("suizaobi_test_right", new Vector3(7.0f, 4.0f, 20.0f), new Vector3(0.4f, 12.0f, 60.0f));
        var leftWall = MakeWall("suizaobi_test_left", new Vector3(-7.0f, 4.0f, 20.0f), new Vector3(0.4f, 12.0f, 60.0f));
        Physics.SyncTransforms();
        try
        {
            var tracker = new PatrolConfirmation();

            // 1. Live field false positives: Front upper-left cable/seam & Right peripheral tall ring seams.
            // Even when registration failed / unavailable (registered = false), NONE may confirm or stop.
            for (int f = 1; f <= 3; f++)
            {
                var frontSeam = new Box { label = "crack", method = "yolo", score = 0.60f, x = 68, y = 96, w = 152, h = 64, changePx = -1 };
                var rightEdgeSeam = new Box { label = "crack", method = "yolo", score = 0.64f, x = 902, y = 26, w = 44, h = 346, changePx = -1 };
                var rightLeftEdgeSeam = new Box { label = "crack", method = "yolo", score = 0.65f, x = 109, y = 28, w = 23, h = 341, changePx = -1 };
                var s = MakeSample(2, f, 86400 + f * 0.33, 15.0f + f * 0.5f, true,
                    new FeedResult { channel = 0, camera = "Front", registered = false, regStatus = "no_reference", boxes = new[] { frontSeam } },
                    new FeedResult { channel = 1, camera = "Left", registered = false, regStatus = "registration_failed", boxes = new Box[0] },
                    new FeedResult { channel = 2, camera = "Right", registered = false, regStatus = "registration_failed", boxes = new[] { rightEdgeSeam, rightLeftEdgeSeam } });
                PatrolWall.EvaluateSample(s, tracker, false);

                Assert.AreEqual(PatrolWall.StatusExcluded, frontSeam.status, "Front oblique/pipe box must be excluded");
                Assert.AreEqual(PatrolWall.StatusExcluded, rightEdgeSeam.status, "Right tall ring seam must be excluded");
                Assert.AreEqual(PatrolWall.StatusExcluded, rightLeftEdgeSeam.status, "Left-edge tall ring seam must be excluded");
            }

            // 2. Registered clean wall vetoes central single-model false positive (changePx == 0).
            tracker.Clear();
            for (int f = 10; f <= 12; f++)
            {
                var centralNoise = new Box { label = "crack", method = "yolo", score = 0.72f, x = 460, y = 230, w = 30, h = 90, changePx = 0 };
                var s = MakeSample(2, f, 86410 + f * 0.33, 15.0f + (f - 10) * 0.5f, false,
                    new FeedResult { channel = 0, camera = "Front", boxes = new Box[0] },
                    new FeedResult { channel = 1, camera = "Left", registered = true, regStatus = "registered_clean", boxes = new Box[0] },
                    new FeedResult { channel = 2, camera = "Right", registered = true, regStatus = "registered_clean", boxes = new[] { centralNoise } });
                PatrolWall.EvaluateSample(s, tracker, false);
                Assert.AreEqual(PatrolWall.StatusExcluded, centralNoise.status);
                Assert.AreEqual("excluded-registered-clean", centralNoise.reason);
            }

            // 3. Real wall-change crack: Frame 1 in ROI stays pending, Frame 2 in central stop zone confirms.
            // Moving +0.5m forward shifts a static right-wall target ~48px to the right (420 -> 468 -> same 3D z=16.0m).
            tracker.Clear();
            var wc1 = new Box { label = "crack", method = "wall-change", score = 0.90f, x = 420, y = 220, w = 24, h = 100, changePx = 180 };
            var sWc1 = MakeSample(2, 20, 86420.0, 15.5f, false,
                new FeedResult { channel = 0, camera = "Front", boxes = new Box[0] },
                new FeedResult { channel = 1, camera = "Left", registered = true, regStatus = "registered_clean", boxes = new Box[0] },
                new FeedResult { channel = 2, camera = "Right", registered = true, regStatus = "registered_change", boxes = new[] { wc1 } });
            PatrolWall.EvaluateSample(sWc1, tracker, false);
            Assert.AreEqual(PatrolWall.StatusPending, wc1.status, "Single frame must stay pending");
            Assert.AreEqual(1, wc1.confirmFrames);

            var wc2 = new Box { label = "crack", method = "wall-change", score = 0.91f, x = 468, y = 220, w = 24, h = 100, changePx = 190 };
            var sWc2 = MakeSample(2, 21, 86420.33, 16.0f, false,
                new FeedResult { channel = 0, camera = "Front", boxes = new Box[0] },
                new FeedResult { channel = 1, camera = "Left", registered = true, regStatus = "registered_clean", boxes = new Box[0] },
                new FeedResult { channel = 2, camera = "Right", registered = true, regStatus = "registered_change", boxes = new[] { wc2 } });
            PatrolWall.EvaluateSample(sWc2, tracker, false);
            Assert.AreEqual(PatrolWall.StatusConfirmed, wc2.status, "Second distinct frame in stop zone must confirm");
            Assert.AreEqual("confirmed-wall-change", wc2.reason);
            Assert.AreEqual(2, wc2.confirmFrames);

            // 4. Hairline crack (CL-001 style): ttd-sim + changePx >= 8 confirms on 2nd distinct frame.
            tracker.Clear();
            var hl1 = new Box { label = "crack", method = "ttd-sim", score = 0.76f, x = 417, y = 200, w = 10, h = 55, changePx = 18 };
            var sHl1 = MakeSample(2, 30, 86430.0, 21.5f, false,
                new FeedResult { channel = 0, camera = "Front", boxes = new Box[0] },
                new FeedResult { channel = 1, camera = "Left", registered = true, regStatus = "registered_clean", boxes = new Box[0] },
                new FeedResult { channel = 2, camera = "Right", registered = true, regStatus = "registered_clean", boxes = new[] { hl1 } });
            PatrolWall.EvaluateSample(sHl1, tracker, false);
            Assert.AreEqual(PatrolWall.StatusPending, hl1.status);

            var hl2 = new Box { label = "crack", method = "ttd-sim", score = 0.85f, x = 465, y = 200, w = 10, h = 55, changePx = 15 };
            var sHl2 = MakeSample(2, 31, 86430.33, 22.0f, false,
                new FeedResult { channel = 0, camera = "Front", boxes = new Box[0] },
                new FeedResult { channel = 1, camera = "Left", registered = true, regStatus = "registered_clean", boxes = new Box[0] },
                new FeedResult { channel = 2, camera = "Right", registered = true, regStatus = "registered_clean", boxes = new[] { hl2 } });
            PatrolWall.EvaluateSample(sHl2, tracker, false);
            Assert.AreEqual(PatrolWall.StatusConfirmed, hl2.status);
            Assert.AreEqual("confirmed-hairline-change", hl2.reason);
        }
        finally
        {
            Object.DestroyImmediate(rightWall);
            Object.DestroyImmediate(leftWall);
            Physics.SyncTransforms();
        }
    }

    [Test]
    public void WallLedgerEnforcesConfirmedOnlyStopsSameDayDedupAdjacentSeparationAndNextDayReset()
    {
        var ledger = new WallLedger();
        var pendingBox = new Box { label = "crack", wall = "right", method = "wall-change", status = PatrolWall.StatusPending, gate = "weak", point = new Vector3(6.8f, 3.2f, 16.0f), w = 24, h = 100 };
        var excludedBox = new Box { label = "crack", wall = "right", method = "yolo", status = PatrolWall.StatusExcluded, gate = "structural-seam", point = new Vector3(6.8f, 4.3f, 20.0f), w = 30, h = 340 };
        var confirmedA = new Box { label = "crack", wall = "right", method = "wall-change", status = PatrolWall.StatusConfirmed, gate = "wall", point = new Vector3(6.8f, 3.2f, 16.0f), w = 24, h = 100, confirmFrames = 2, reason = "confirmed-wall-change" };
        var confirmedNearB = new Box { label = "crack", wall = "right", method = "wall-change", status = PatrolWall.StatusConfirmed, gate = "wall", point = new Vector3(6.8f, 3.2f, 17.5f), w = 24, h = 100, confirmFrames = 2, reason = "confirmed-wall-change" };

        // Pending & excluded boxes must NOT trigger a stop.
        var hits0 = new List<WallLedger.Hit>();
        ledger.Collect(MakeSample(2, 1, 86401, 15.5f, false,
            new FeedResult { channel = 2, boxes = new[] { pendingBox, excludedBox } }), hits0, false);
        Assert.AreEqual(0, hits0.Count);

        // Confirmed A triggers; stationary corroboration confirms it; failed stationary recheck does not confirm.
        var hitsA = new List<WallLedger.Hit>();
        ledger.Collect(MakeSample(2, 2, 86402, 16.0f, false,
            new FeedResult { channel = 2, boxes = new[] { confirmedA } }), hitsA, false);
        Assert.AreEqual(1, hitsA.Count);
        Assert.IsFalse(hitsA[0].confirmed);

        // Excluded box at stationary recheck must NOT corroborate!
        ledger.Collect(MakeSample(2, 3, 86402, 16.0f, false,
            new FeedResult { channel = 2, boxes = new[] { new Box { label = "crack", wall = "right", method = "yolo", status = PatrolWall.StatusExcluded, gate = "structural-seam", point = new Vector3(6.8f, 3.2f, 16.0f), w = 24, h = 100 } } }), hitsA, true);
        Assert.IsFalse(hitsA[0].confirmed, "Excluded box must not corroborate stationary recheck");

        // Genuine confirmed box at stationary recheck corroborates and commits.
        ledger.Collect(MakeSample(2, 4, 86402, 16.0f, false,
            new FeedResult { channel = 2, boxes = new[] { confirmedA } }), hitsA, true);
        Assert.IsTrue(hitsA[0].confirmed);
        ledger.Commit(hitsA);

        // Same-day return pass suppresses A, while adjacent distinct target B (1.5 m away) is NOT merged.
        var hitsRet = new List<WallLedger.Hit>();
        int repeats = ledger.Collect(MakeSample(2, 120, 86450, 16.5f, true,
            new FeedResult { channel = 2, boxes = new[] { confirmedA, confirmedNearB } }), hitsRet, false);
        Assert.AreEqual(1, repeats);
        Assert.AreEqual(1, hitsRet.Count);
        Assert.AreEqual(17.5f, hitsRet[0].box.point.z, 1e-3f);

        // Next day (Day 3): A is eligible to be inspected again.
        var hitsDay3 = new List<WallLedger.Hit>();
        ledger.Collect(MakeSample(3, 200, 172810, 16.0f, false,
            new FeedResult { channel = 2, boxes = new[] { confirmedA } }), hitsDay3, false);
        Assert.AreEqual(1, hitsDay3.Count);
    }

    [Test]
    public void EarlySmallAreaSeepageConfirmsAcrossTwoFramesWhileCleanNoiseStaysExcluded()
    {
        var leftWall = MakeWall("suizaobi_test_left_a03", new Vector3(-7.0f, 4.0f, 36.0f), new Vector3(0.4f, 12.0f, 30.0f));
        Physics.SyncTransforms();
        try
        {
            var tracker = new PatrolConfirmation();

            // 1. M002 Day-2 small-area wall-change seepage (6x10 px, 24-30 changePx):
            // Frame 1 at z=35.0m (x=573, ROI entry) stays pending; Frame 2 at z=35.5m (x=525, stop zone) confirms.
            var m1 = new Box { label = "seepage", method = "wall-change", score = 0.52f, x = 573, y = 280, w = 5, h = 8, changePx = 24 };
            var s1 = MakeSample(2, 70, 86423.33, 35.0f, false,
                new FeedResult { channel = 0, camera = "Front", boxes = new Box[0] },
                new FeedResult { channel = 1, camera = "Left", registered = true, regStatus = "registered_change", boxes = new[] { m1 } },
                new FeedResult { channel = 2, camera = "Right", registered = true, regStatus = "registered_clean", boxes = new Box[0] });
            PatrolWall.EvaluateSample(s1, tracker, false);
            Assert.AreEqual(PatrolWall.StatusPending, m1.status, "Frame 1 early seepage must stay pending");
            Assert.AreEqual(1, m1.confirmFrames);

            var m2 = new Box { label = "seepage", method = "wall-change", score = 0.58f, x = 525, y = 280, w = 6, h = 10, changePx = 30 };
            var s2 = MakeSample(2, 71, 86423.67, 35.5f, false,
                new FeedResult { channel = 0, camera = "Front", boxes = new Box[0] },
                new FeedResult { channel = 1, camera = "Left", registered = true, regStatus = "registered_change", boxes = new[] { m2 } },
                new FeedResult { channel = 2, camera = "Right", registered = true, regStatus = "registered_clean", boxes = new Box[0] });
            PatrolWall.EvaluateSample(s2, tracker, false);
            Assert.AreEqual(PatrolWall.StatusConfirmed, m2.status, "Frame 2 early seepage in stop zone must confirm");
            Assert.AreEqual("confirmed-wall-change", m2.reason);
            Assert.AreEqual(2, m2.confirmFrames);

            // 2. v2-strict early seepage corroborated by registered changePx >= 8 confirms on 2nd frame,
            //    while uncorroborated v2-strict seepage on a clean registered wall (changePx == 0) is excluded.
            tracker.Clear();
            var vClean = new Box { label = "seepage", method = "v2-strict", score = 0.72f, x = 470, y = 270, w = 16, h = 16, changePx = 0 };
            var sClean = MakeSample(2, 80, 86430.0, 36.0f, false,
                new FeedResult { channel = 0, camera = "Front", boxes = new Box[0] },
                new FeedResult { channel = 1, camera = "Left", registered = true, regStatus = "registered_clean", boxes = new[] { vClean } },
                new FeedResult { channel = 2, camera = "Right", registered = true, regStatus = "registered_clean", boxes = new Box[0] });
            PatrolWall.EvaluateSample(sClean, tracker, false);
            Assert.AreEqual(PatrolWall.StatusExcluded, vClean.status, "Clean wall must veto uncorroborated v2-strict seepage");

            var v1 = new Box { label = "seepage", method = "v2-strict", score = 0.65f, x = 524, y = 278, w = 12, h = 14, changePx = 11 };
            var sv1 = MakeSample(2, 90, 86435.0, 35.5f, false,
                new FeedResult { channel = 0, camera = "Front", boxes = new Box[0] },
                new FeedResult { channel = 1, camera = "Left", registered = true, regStatus = "registered_clean", boxes = new[] { v1 } },
                new FeedResult { channel = 2, camera = "Right", registered = true, regStatus = "registered_clean", boxes = new Box[0] });
            PatrolWall.EvaluateSample(sv1, tracker, false);
            Assert.AreEqual(PatrolWall.StatusPending, v1.status);

            var v2 = new Box { label = "seepage", method = "v2-strict", score = 0.68f, x = 475, y = 278, w = 12, h = 14, changePx = 12 };
            var sv2 = MakeSample(2, 91, 86435.33, 36.0f, false,
                new FeedResult { channel = 0, camera = "Front", boxes = new Box[0] },
                new FeedResult { channel = 1, camera = "Left", registered = true, regStatus = "registered_clean", boxes = new[] { v2 } },
                new FeedResult { channel = 2, camera = "Right", registered = true, regStatus = "registered_clean", boxes = new Box[0] });
            PatrolWall.EvaluateSample(sv2, tracker, false);
            Assert.AreEqual(PatrolWall.StatusConfirmed, v2.status);
            Assert.AreEqual("confirmed-hairline-change", v2.reason);
        }
        finally
        {
            Object.DestroyImmediate(leftWall);
            Physics.SyncTransforms();
        }
    }

    [Test]
    public void StandaloneNeuralProjectsThroughForegroundPipeOntoSideWallAndConfirmsWithoutReference()
    {
        var leftWall = MakeWall("suizaobi_test_left_a04", new Vector3(-7.0f, 4.0f, 20.0f), new Vector3(0.4f, 12.0f, 40.0f));
        // Foreground cable pipe directly in front of the Left wall at y=3.2m (same ray as defect centre).
        var pipe = MakeWall("cable_pipe_blocker", new Vector3(-6.2f, 3.2f, 20.0f), new Vector3(0.18f, 0.18f, 40.0f));
        Physics.SyncTransforms();
        try
        {
            var tracker = new PatrolConfirmation();

            // Standalone mode (registered = false, no WallReference): ttd-sim detects a crack behind the pipe
            // across 2 consecutive distinct frames -> must project onto suizaobi_* behind pipe and confirm!
            var b1 = new Box { label = "crack", method = "ttd-sim", score = 0.94f, x = 515, y = 240, w = 18, h = 65, changePx = -1 };
            var s1 = MakeSample(2, 40, 86415.0, 19.5f, false,
                new FeedResult { channel = 0, camera = "Front", registered = false, regStatus = "no_reference", boxes = new Box[0] },
                new FeedResult { channel = 1, camera = "Left", registered = false, regStatus = "no_reference", boxes = new[] { b1 } },
                new FeedResult { channel = 2, camera = "Right", registered = false, regStatus = "no_reference", boxes = new Box[0] });
            PatrolWall.EvaluateSample(s1, tracker, false);
            Assert.AreEqual("left", b1.wall);
            Assert.AreEqual(PatrolWall.StatusPending, b1.status);
            Assert.AreEqual(1, b1.confirmFrames);

            var b2 = new Box { label = "crack", method = "ttd-sim", score = 0.95f, x = 468, y = 240, w = 18, h = 65, changePx = -1 };
            var s2 = MakeSample(2, 41, 86415.33, 20.0f, false,
                new FeedResult { channel = 0, camera = "Front", registered = false, regStatus = "no_reference", boxes = new Box[0] },
                new FeedResult { channel = 1, camera = "Left", registered = false, regStatus = "no_reference", boxes = new[] { b2 } },
                new FeedResult { channel = 2, camera = "Right", registered = false, regStatus = "no_reference", boxes = new Box[0] });
            PatrolWall.EvaluateSample(s2, tracker, false);
            Assert.AreEqual("left", b2.wall);
            Assert.AreEqual(PatrolWall.StatusConfirmed, b2.status);
            Assert.AreEqual("confirmed-fallback-multiframe", b2.reason);
            Assert.AreEqual(2, b2.confirmFrames);
            Assert.Less(b2.point.x, -6.5f, "Projected point must lie on suizaobi_* wall behind the foreground pipe");
        }
        finally
        {
            Object.DestroyImmediate(pipe);
            Object.DestroyImmediate(leftWall);
            Physics.SyncTransforms();
        }
    }
}
