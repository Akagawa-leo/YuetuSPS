using System;
using System.Collections.Generic;
using UnityEngine;
using static PatrolDetection;

// Only observations whose evidence was committed (and confirmed) can suppress a later stop.
public sealed class WallLedger
{
    [Serializable] public class Hit
    {
        public int day, channel, frame, confirmFrames;
        public string id, reason;
        public Box box;
        public bool confirmed;
        [NonSerialized] public Vector3 centre;
        public Vector3 lower, upper;
    }

    readonly List<Hit> saved = new List<Hit>();
    public int Count => saved.Count;
    public int CountDay(int day) => saved.FindAll(h => h.day == day).Count;

    public void Commit(List<Hit> items)
    {
        if (items == null) return;
        foreach (var item in items)
            if (item != null) saved.Add(item);
    }

    static float Overlap(Box a, Box b)
    {
        int w = Math.Max(0, Math.Min(a.x + a.w, b.x + b.w) - Math.Max(a.x, b.x));
        int h = Math.Max(0, Math.Min(a.y + a.h, b.y + b.h) - Math.Max(a.y, b.y));
        return (float)(w * h) / Math.Max(1, a.w * a.h + b.w * b.h - w * h);
    }

    static bool IsStopEligible(Box b)
    {
        if (b == null) return false;
        if (!string.IsNullOrEmpty(b.status)) return b.status == PatrolWall.StatusConfirmed;
        return b.gate == "wall";
    }

    static bool CanCorroborate(Box b)
    {
        if (b == null) return false;
        if (!string.IsNullOrEmpty(b.status))
            return b.status == PatrolWall.StatusConfirmed || b.status == PatrolWall.StatusPending;
        return b.gate == "wall" || b.gate == "weak";
    }

    static bool Same(Hit h, Sample s, int channel, Box b)
    {
        if (h.day != s.day || PatrolArchive.Group(h.box.label) != PatrolArchive.Group(b.label) || h.box.wall != b.wall)
            return false;
        float dist = Vector3.Distance(h.centre, b.point);
        if (dist <= .20f) return true;
        if ((b.method == "wall-change" || h.box.method == "wall-change") &&
            Mathf.Abs(h.box.point.z - b.point.z) < .35f && Mathf.Abs(h.box.point.y - b.point.y) < .43f)
            return true;
        // Unified crack vertical-span dedup across all modes (D01/D06: no ThreeDayReplay.Long split).
        if (h.box.label == "crack" && b.label == "crack" &&
            Mathf.Abs(h.box.point.z - b.point.z) < .20f && dist < .55f &&
            PatrolWall.Span(s, channel, b, out var lo, out var hi) &&
            PatrolWall.SharedSpan(h.lower, h.upper, lo, hi))
            return true;
        return dist <= .30f && channel == h.channel && s.frame >= h.frame &&
            s.frame - h.frame <= 3 && Overlap(h.box, b) >= .5f;
    }

    public int Collect(Sample s, List<Hit> batch, bool stationary)
    {
        int repeats = 0;
        if (s?.result?.feeds == null) return 0;
        foreach (var feed in s.result.feeds)
        {
            if (feed?.boxes == null) continue;
            foreach (var b in feed.boxes)
            {
                bool eligible = IsStopEligible(b);
                if (!eligible && !(stationary && CanCorroborate(b))) continue;

                var active = batch.Find(h => Same(h, s, feed.channel, b));
                if (active != null)
                {
                    if (stationary) active.confirmed = true;
                    continue;
                }
                if (!eligible) continue;

                var previous = saved.Find(h => Same(h, s, feed.channel, b));
                if (previous != null)
                {
                    var origin = previous.box.point;
                    previous.centre = origin + Vector3.ClampMagnitude(Vector3.Lerp(previous.centre, b.point, .4f) - origin, .12f);
                    repeats++;
                    continue;
                }

                Vector3 lower = default, upper = default;
                if (b.label == "crack")
                    PatrolWall.Span(s, feed.channel, b, out lower, out upper);
                batch.Add(new Hit
                {
                    lower = lower,
                    upper = upper,
                    day = s.day,
                    frame = s.frame,
                    channel = feed.channel,
                    confirmFrames = b.confirmFrames,
                    reason = b.reason,
                    box = b,
                    centre = b.point,
                    id = Guid.NewGuid().ToString("N"),
                    confirmed = stationary
                });
            }
        }
        return repeats;
    }
}
