using System;
using UnityEngine;
using static PatrolDetection;

/// <summary>
/// D01/D02/D03/D04 unified wall projection, structural distractor filtering, reference arbitration,
/// and multi-frame confirmation gate shared identically across interactive, batch, fixed, and random modes.
/// </summary>
public static class PatrolWall
{
    public const string StatusConfirmed = "confirmed";
    public const string StatusPending = "pending";
    public const string StatusExcluded = "excluded";

    const float WallChangeStopHalfWidthPx = 68f;
    const float SideCentralHalfWidthPx = 160f;
    const float SideFallbackStopHalfWidthPx = 124f;
    const float FrontMaxDepthM = 12f;
    const float FrontMinIncidenceCos = 0.45f;
    const int MinHairlineChangePx = 8;

    static bool Cast(Sample s, int channel, Box box, float u, float v, out RaycastHit hit) =>
        Pixel(s, channel, box.x + box.w * u, box.y + box.h * v, out hit);

    static bool PixelThroughPipes(Sample s, int channel, float px, float py, out RaycastHit best)
    {
        best = default;
        var p = s.poses[channel];
        var ray = RayDirection(s, channel, px, py);
        float nearest = 14f;
        bool found = false;
        foreach (var hit in Physics.RaycastAll(p.position, ray, 14f, Physics.DefaultRaycastLayers, QueryTriggerInteraction.Ignore))
        {
            if (!hit.collider.name.StartsWith("suizaobi_", StringComparison.Ordinal) || hit.distance >= nearest) continue;
            best = hit;
            nearest = hit.distance;
            found = true;
        }
        return found;
    }

    static bool CastThroughPipes(Sample s, int channel, Box box, float u, float v, out RaycastHit hit) =>
        PixelThroughPipes(s, channel, box.x + box.w * u, box.y + box.h * v, out hit);

    public static bool Pixel(Sample s, int channel, float px, float py, out RaycastHit hit)
    {
        var pose = s.poses[channel];
        float x = 2 * px / s.width - 1 + pose.projection.m02;
        float y = 1 - 2 * py / s.height + pose.projection.m12;
        var dir = pose.rotation * new Vector3(x / pose.projection.m00, y / pose.projection.m11, 1).normalized;
        return Physics.Raycast(pose.position, dir, out hit, 90, Physics.DefaultRaycastLayers, QueryTriggerInteraction.Ignore)
            && hit.collider.name.StartsWith("suizaobi_", StringComparison.Ordinal);
    }

    static Vector3 RayDirection(Sample s, int channel, float px, float py)
    {
        var pose = s.poses[channel];
        float x = 2 * px / s.width - 1 + pose.projection.m02;
        float y = 1 - 2 * py / s.height + pose.projection.m12;
        return (pose.rotation * new Vector3(x / pose.projection.m00, y / pose.projection.m11, 1)).normalized;
    }

    public static bool Span(Sample sample, int channel, Box box, out Vector3 lower, out Vector3 upper)
    {
        lower = upper = default;
        if (box.wall == "crown" || sample?.poses == null || channel < 0 || channel >= sample.poses.Length ||
            sample.poses[channel] == null ||
            !Cast(sample, channel, box, .5f, .98f, out var bottom) ||
            !Cast(sample, channel, box, .5f, .02f, out var top))
            return false;
        lower = bottom.point;
        upper = top.point;
        return upper.y > lower.y && Mathf.Sign(lower.x) == Mathf.Sign(box.point.x)
            && Mathf.Sign(upper.x) == Mathf.Sign(box.point.x);
    }

    public static bool SharedSpan(Vector3 lo, Vector3 hi, Vector3 bottom, Vector3 top)
    {
        float shorter = Mathf.Min(hi.y - lo.y, top.y - bottom.y);
        return shorter > .25f && Mathf.Min(hi.y, top.y) - Mathf.Max(lo.y, bottom.y) >= .70f * shorter;
    }

    public static bool RepeatedCrack(Sample prev, Sample now, int channel, Box b)
    {
        if (channel == 0 || b.method != "v2-strict" || b.label != "crack" || b.gate != "weak" ||
            prev?.result == null || prev.day != now.day || prev.frame + 1 != now.frame ||
            prev.returning != now.returning || Mathf.Abs(prev.metres - now.metres) < .1f ||
            !Span(now, channel, b, out var lo, out var hi)) return false;
        foreach (var a in prev.result.feeds[channel].boxes)
        {
            if (a.method == b.method && a.label == b.label && a.wall == b.wall &&
                (a.gate == "weak" || a.gate == "wall") && Mathf.Max(a.score, b.score) >= .5f &&
                Mathf.Abs(a.point.z - b.point.z) < .15f && Vector3.Distance(a.point, b.point) < .25f &&
                Span(prev, channel, a, out var bottom, out var top) && SharedSpan(lo, hi, bottom, top)) return true;
        }
        return false;
    }

    static bool IsTallVerticalRingSeam(Box b)
    {
        // Tunnel segment ring joints on side views appear as tall narrow vertical shadows spanning
        // from the upper cable band (y <= 48) down across >54% of the wall height (h >= 240, y+h >= 310).
        return b.label == "crack" && b.h >= 240 && b.w <= b.h * 0.25f && b.y <= 48 && (b.y + b.h) >= 310;
    }

    static float BoxOverlapRatio(Box a, Box b)
    {
        int ox = Math.Max(0, Math.Min(a.x + a.w, b.x + b.w) - Math.Max(a.x, b.x));
        int oy = Math.Max(0, Math.Min(a.y + a.h, b.y + b.h) - Math.Max(a.y, b.y));
        int inter = ox * oy;
        if (inter <= 0) return 0f;
        int minArea = Math.Max(1, Math.Min(a.w * a.h, b.w * b.h));
        return (float)inter / minArea;
    }

    static bool HasWallChangeOverlap(FeedResult feed, Box box)
    {
        if (feed?.boxes == null) return false;
        string grp = PatrolArchive.Group(box.label);
        foreach (var other in feed.boxes)
        {
            if (other == box || other.method != "wall-change") continue;
            if (PatrolArchive.Group(other.label) != grp) continue;
            if (BoxOverlapRatio(other, box) > 0.25f) return true;
        }
        return false;
    }

    public static void Classify(Sample s, int channel, Box b) => Classify(s, channel, b, null);

    /// <summary>
    /// Stage-1 single-frame geometric, structural (D02), and reference (D04) classification.
    /// Does not branch on RandomMonth.Active, ThreeDayReplay.Long, or Application.isBatchMode.
    /// </summary>
    public static void Classify(Sample s, int channel, Box b, FeedResult feed)
    {
        b.gate = "non-wall";
        b.status = StatusExcluded;
        b.reason = "excluded-non-wall";
        b.confirmFrames = 0;

        float cx = b.x + b.w * .5f;
        float cy = b.y + b.h * .5f;

        // Unified side-wall registered change path (applies equally in interactive, fixed, batch, and random modes).
        if (b.method == "wall-change" && channel != 0)
        {
            // A pipe may hide the centre of a changed region. Project onto the wall
            // behind it only after the image comparison has found visible pixels.
            var p = s.poses[channel];
            var ray = RayDirection(s, channel, cx, cy);
            float nearest = 14f;
            bool hitWall = false;
            foreach (var hit in Physics.RaycastAll(p.position, ray, 14f, Physics.DefaultRaycastLayers, QueryTriggerInteraction.Ignore))
            {
                if (!hit.collider.name.StartsWith("suizaobi_", StringComparison.Ordinal) || hit.distance >= nearest) continue;
                b.point = hit.point;
                nearest = hit.distance;
                b.wall = b.point.x < 0 ? "left" : "right";
                hitWall = true;
            }
            if (!hitWall) return;
            bool inStopZone = Mathf.Abs(cx - s.width * .5f) <= WallChangeStopHalfWidthPx;
            b.gate = inStopZone ? "wall" : "weak";
            b.status = StatusPending;
            b.reason = inStopZone ? "eligible-wall-change" : "pending-roi-entry";
            return;
        }

        bool allowPipeThrough = b.method == "ttd-sim" && channel != 0;
        RaycastHit centre;
        bool hitCentre = Cast(s, channel, b, .5f, .5f, out centre);
        if (!hitCentre && allowPipeThrough)
            hitCentre = CastThroughPipes(s, channel, b, .5f, .5f, out centre);
        if (!hitCentre || centre.point.y < 0) return;
        b.point = centre.point;
        b.wall = b.point.y > 9f ? "crown" : b.point.x < 0 ? "left" : "right";
        var pose = s.poses[channel];
        float depth = Vector3.Dot(b.point - pose.position, pose.rotation * Vector3.forward);
        if (2 * depth * b.w / (s.width * pose.projection.m00) > 3f)
        {
            b.gate = "wide-structure";
            b.status = StatusExcluded;
            b.reason = "excluded-wide-structure";
            return;
        }
        if (b.x <= 3 || b.y <= 3 || b.x + b.w >= s.width - 3 || b.y + b.h >= s.height - 3)
        {
            b.gate = "clipped";
            b.status = StatusExcluded;
            b.reason = "excluded-clipped";
            return;
        }

        int supported = 0;
        for (int k = 0; k < 4; k++)
        {
            float u = k < 2 ? .5f : (k == 2 ? .15f : .85f);
            float v = k >= 2 ? .5f : (k == 0 ? .15f : .85f);
            bool hitEdge = Cast(s, channel, b, u, v, out var edge);
            if (!hitEdge && allowPipeThrough)
                hitEdge = CastThroughPipes(s, channel, b, u, v, out edge);
            if (hitEdge && Vector3.Distance(centre.point, edge.point) < 1.5f) supported++;
        }
        if (supported < 3)
        {
            b.gate = "poor-support";
            b.status = StatusExcluded;
            b.reason = "excluded-poor-support";
            return;
        }
        if (b.method == "ttd-sim" && b.h < 4)
        {
            b.gate = "insufficient-pixels";
            b.status = StatusExcluded;
            b.reason = "excluded-insufficient-pixels";
            return;
        }

        // D02 Front-camera structural & oblique grazing filter.
        if (channel == 0)
        {
            var rayDir = RayDirection(s, channel, cx, cy);
            float cosInc = Mathf.Abs(Vector3.Dot(rayDir, centre.normal));
            bool horizontalPipeBand = b.label == "crack" && b.w > b.h * 1.75f;
            bool upperCableZone = b.wall != "crown" && b.point.y > 5.4f;
            if (cosInc < FrontMinIncidenceCos || depth > FrontMaxDepthM || upperCableZone || horizontalPipeBand)
            {
                b.gate = "structural";
                b.status = StatusExcluded;
                b.reason = "excluded-front-structure";
                return;
            }
            // Side-wall defects are observed orthogonally by Left/Right cameras; Front-only side candidates
            // stay pending for operator review. Near-field crown targets may enter multi-frame confirmation.
            if (b.wall == "crown" && b.score >= 0.60f)
            {
                b.gate = "weak";
                b.status = StatusPending;
                b.reason = "eligible-front-crown";
            }
            else
            {
                b.gate = "weak";
                b.status = StatusPending;
                b.reason = "pending-front-review";
            }
            return;
        }

        // D02 Side-camera structural vertical ring-joint seam filter (unless corroborated by wall-change).
        bool overlapsChange = HasWallChangeOverlap(feed, b);
        if (!overlapsChange && IsTallVerticalRingSeam(b))
        {
            b.gate = "structural-seam";
            b.status = StatusExcluded;
            b.reason = "excluded-structural-seam";
            return;
        }

        // D02 Unified side-camera peripheral edge filter (applies equally in 3-day and 30-day modes).
        float centerOffset = Mathf.Abs(cx - s.width * .5f);
        bool peripheral = centerOffset > SideCentralHalfWidthPx;
        if (peripheral)
        {
            b.gate = "weak";
            b.status = StatusPending;
            b.reason = "pending-peripheral-edge";
            return;
        }

        // D04 Reference-aware arbitration for side cameras.
        bool registered = feed != null && feed.registered;
        if (registered)
        {
            if (overlapsChange)
            {
                // Primary detection is carried by wall-change; keep secondary model box as corroborating pending.
                b.gate = "candidate";
                b.status = StatusPending;
                b.reason = "pending-corroborating-wall-change";
                return;
            }
            // Fine hairline cracks (e.g. CL-001) and early small-area seepage may fall below wall-change
            // blob minimum yet still produce genuine change pixels absent from the clean wall reference.
            if ((b.method == "ttd-sim" || (b.method == "v2-strict" && b.label == "seepage")) &&
                b.changePx >= MinHairlineChangePx && centerOffset <= SideFallbackStopHalfWidthPx)
            {
                b.gate = "wall";
                b.status = StatusPending;
                b.reason = "eligible-hairline-change";
                return;
            }
            // Clean registered wall disagrees with raw single-model network box -> veto static structure false positive.
            b.gate = "candidate";
            b.status = b.changePx >= 5 ? StatusPending : StatusExcluded;
            b.reason = b.changePx >= 5 ? "pending-low-change" : "excluded-registered-clean";
            return;
        }

        // D04 Conservative fallback when reference library is missing or registration failed:
        // Never allow single-frame YOLO to stop; require central view + structural clearance + multi-frame confirmation.
        bool eligibleFallback =
            (b.method == "ttd-sim" && centerOffset <= SideFallbackStopHalfWidthPx) ||
            (b.method == "v2-strict" && b.score >= 0.58f && centerOffset <= SideFallbackStopHalfWidthPx) ||
            (b.method == "yolo" && b.score >= 0.58f && centerOffset <= SideFallbackStopHalfWidthPx);
        if (eligibleFallback)
        {
            b.gate = "weak";
            b.status = StatusPending;
            b.reason = "eligible-fallback";
        }
        else
        {
            b.gate = "weak";
            b.status = StatusPending;
            b.reason = "pending-low-confidence";
        }
    }

    static bool IsEligibleForTracking(Box b) =>
        b.reason == "eligible-wall-change" ||
        b.reason == "pending-roi-entry" ||
        b.reason == "eligible-hairline-change" ||
        b.reason == "eligible-fallback" ||
        b.reason == "eligible-front-crown";

    static bool IsInStopZone(Sample s, Box b)
    {
        float cx = b.x + b.w * .5f;
        float offset = Mathf.Abs(cx - s.width * .5f);
        if (b.reason == "eligible-wall-change") return offset <= WallChangeStopHalfWidthPx;
        if (b.reason == "eligible-hairline-change") return offset <= SideFallbackStopHalfWidthPx;
        if (b.reason == "eligible-fallback") return offset <= SideFallbackStopHalfWidthPx;
        if (b.reason == "eligible-front-crown") return true;
        return false;
    }

    /// <summary>
    /// Unified single entry point for interactive and batch sample evaluation (D01 + D02 + D03 + D04).
    /// Classifies all boxes, updates multi-frame confirmation on moving samples, and assigns final
    /// confirmed / pending / excluded status + gate + reason identically across all modes.
    /// </summary>
    public static void EvaluateSample(Sample sample, PatrolConfirmation tracker, bool stationary)
    {
        if (sample?.result?.feeds == null) return;

        // Pass 1: single-frame geometric, structural, and reference classification.
        for (int i = 0; i < sample.result.feeds.Length; i++)
        {
            var feed = sample.result.feeds[i];
            if (feed?.boxes == null) continue;
            for (int j = 0; j < feed.boxes.Length; j++)
                Classify(sample, feed.channel, feed.boxes[j], feed);
        }

        // Stationary recheck: do not advance or double-count moving multi-frame tracks.
        // Promote valid non-excluded evidence so WallLedger stationary confirmation can corroborate active hits.
        if (stationary)
        {
            for (int i = 0; i < sample.result.feeds.Length; i++)
            {
                var feed = sample.result.feeds[i];
                if (feed?.boxes == null) continue;
                foreach (var b in feed.boxes)
                {
                    if (!IsEligibleForTracking(b)) continue;
                    b.status = StatusConfirmed;
                    b.gate = "wall";
                    b.confirmFrames = Math.Max(1, b.confirmFrames);
                    b.reason = b.reason == "eligible-wall-change" || b.reason == "pending-roi-entry"
                        ? "confirmed-stationary-wall-change"
                        : b.reason == "eligible-hairline-change"
                            ? "confirmed-stationary-hairline"
                            : "confirmed-stationary-fallback";
                }
            }
            return;
        }

        // Moving frame: update D03 multi-frame confirmation tracker (process primary wall-change first).
        if (tracker == null) return;
        tracker.BeginFrame(sample);

        for (int pass = 0; pass < 2; pass++)
        {
            for (int i = 0; i < sample.result.feeds.Length; i++)
            {
                var feed = sample.result.feeds[i];
                if (feed?.boxes == null) continue;
                foreach (var b in feed.boxes)
                {
                    bool isWallChange = b.method == "wall-change";
                    if ((pass == 0) != isWallChange) continue;
                    if (!IsEligibleForTracking(b)) continue;

                    bool regEvidence = b.reason == "eligible-wall-change" || b.reason == "pending-roi-entry" || b.reason == "eligible-hairline-change";
                    var track = tracker.Observe(sample, feed.channel, b, regEvidence);
                    b.confirmFrames = track.distinctFrames;

                    if (track.distinctFrames >= PatrolConfirmation.DefaultRequiredFrames && IsInStopZone(sample, b))
                    {
                        b.status = StatusConfirmed;
                        b.gate = "wall";
                        b.reason = b.reason == "eligible-wall-change"
                            ? "confirmed-wall-change"
                            : b.reason == "eligible-hairline-change"
                                ? "confirmed-hairline-change"
                                : b.reason == "eligible-front-crown"
                                    ? "confirmed-front-crown"
                                    : "confirmed-fallback-multiframe";
                    }
                    else
                    {
                        b.status = StatusPending;
                        b.gate = "weak";
                        b.reason = track.distinctFrames < PatrolConfirmation.DefaultRequiredFrames
                            ? "pending-awaiting-multiframe"
                            : "pending-outside-stop-zone";
                    }
                }
            }
        }
    }
}
