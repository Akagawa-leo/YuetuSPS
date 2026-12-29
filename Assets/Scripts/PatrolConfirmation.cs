using System;
using System.Collections.Generic;
using UnityEngine;
using static PatrolDetection;

/// <summary>
/// D03 multi-frame confirmation tracker.
/// Associates detections across consecutive distinct frames by wall, defect group, and 3D spatial proximity.
/// Prevents single-frame noise from triggering automatic stops while handling returning passes,
/// cross-camera duplicates, brief occlusions (up to MaxFrameGap), and clean resets on seek/day/plan change.
/// </summary>
public sealed class PatrolConfirmation
{
    public const int DefaultRequiredFrames = 2;
    public const int MaxFrameGap = 4;
    public const double MaxSecondsGap = 8.0;

    public sealed class Track
    {
        public int day;
        public string wall;
        public string group;
        public Vector3 point;
        public Vector3 lower;
        public Vector3 upper;
        public bool hasSpan;
        public int firstFrame;
        public int lastFrame;
        public double firstSeconds;
        public double lastSeconds;
        public float firstMetres;
        public float lastMetres;
        public int distinctFrames;
        public bool hasRegisteredEvidence;
        public readonly HashSet<string> methods = new HashSet<string>(StringComparer.Ordinal);
    }

    readonly List<Track> tracks = new List<Track>();
    int lastSeenDay = -1;
    int lastSeenFrame = -1;
    double lastSeenSeconds = -1;

    public int ActiveTrackCount => tracks.Count;

    public void Clear()
    {
        tracks.Clear();
        lastSeenDay = -1;
        lastSeenFrame = -1;
        lastSeenSeconds = -1;
    }

    public void BeginFrame(Sample sample)
    {
        if (sample == null) return;
        // Clear expired history on day switch, rewind/seek, or restart.
        if (lastSeenDay >= 0 && (sample.day != lastSeenDay ||
            sample.frame < lastSeenFrame ||
            sample.seconds < lastSeenSeconds - 0.01 ||
            sample.seconds - lastSeenSeconds > MaxSecondsGap))
        {
            tracks.Clear();
        }
        else
        {
            for (int i = tracks.Count - 1; i >= 0; i--)
            {
                var tr = tracks[i];
                if (tr.day != sample.day ||
                    sample.frame - tr.lastFrame > MaxFrameGap ||
                    Math.Abs(sample.seconds - tr.lastSeconds) > MaxSecondsGap)
                {
                    tracks.RemoveAt(i);
                }
            }
        }
        lastSeenDay = sample.day;
        lastSeenFrame = sample.frame;
        lastSeenSeconds = sample.seconds;
    }

    static bool Matches(Track tr, Sample s, int channel, Box b, Vector3 lo, Vector3 hi, bool hasSpan)
    {
        string grp = PatrolArchive.Group(b.label);
        if (tr.day != s.day || tr.wall != b.wall || tr.group != grp) return false;
        if (s.frame - tr.lastFrame > MaxFrameGap || Math.Abs(s.seconds - tr.lastSeconds) > MaxSecondsGap) return false;

        float dist = Vector3.Distance(tr.point, b.point);
        if (dist <= 0.32f) return true;
        if (Mathf.Abs(tr.point.z - b.point.z) <= 0.35f && Mathf.Abs(tr.point.y - b.point.y) <= 0.45f) return true;
        if (grp == "crack" && tr.hasSpan && hasSpan &&
            Mathf.Abs(tr.point.z - b.point.z) <= 0.22f && dist <= 0.65f &&
            PatrolWall.SharedSpan(tr.lower, tr.upper, lo, hi))
            return true;
        return false;
    }

    /// <summary>
    /// Records one eligible candidate observation into the tracker.
    /// Never increments distinctFrames more than once per frame ID (prohibits double-counting same frame).
    /// </summary>
    public Track Observe(Sample s, int channel, Box b, bool registeredEvidence)
    {
        Vector3 lo = default, hi = default;
        bool hasSpan = b.label == "crack" && PatrolWall.Span(s, channel, b, out lo, out hi);

        Track match = null;
        float bestDist = float.MaxValue;
        for (int i = 0; i < tracks.Count; i++)
        {
            var tr = tracks[i];
            if (!Matches(tr, s, channel, b, lo, hi, hasSpan)) continue;
            float d = Vector3.Distance(tr.point, b.point);
            if (d < bestDist)
            {
                bestDist = d;
                match = tr;
            }
        }

        if (match == null)
        {
            match = new Track
            {
                day = s.day,
                wall = b.wall,
                group = PatrolArchive.Group(b.label),
                point = b.point,
                lower = lo,
                upper = hi,
                hasSpan = hasSpan,
                firstFrame = s.frame,
                lastFrame = s.frame,
                firstSeconds = s.seconds,
                lastSeconds = s.seconds,
                firstMetres = s.metres,
                lastMetres = s.metres,
                distinctFrames = 1,
                hasRegisteredEvidence = registeredEvidence
            };
            if (!string.IsNullOrEmpty(b.method)) match.methods.Add(b.method);
            if (!string.IsNullOrEmpty(b.support)) match.methods.Add(b.support);
            tracks.Add(match);
            return match;
        }

        // Strict monotonic distinct-frame check: repeated observations in the same frame enrich methods
        // and smooth position, but NEVER increment distinctFrames.
        if (s.frame > match.lastFrame)
        {
            match.distinctFrames++;
            match.lastFrame = s.frame;
            match.lastSeconds = s.seconds;
            match.lastMetres = s.metres;
            match.point = Vector3.Lerp(match.point, b.point, 0.45f);
            if (hasSpan)
            {
                match.lower = lo;
                match.upper = hi;
                match.hasSpan = true;
            }
        }

        if (registeredEvidence) match.hasRegisteredEvidence = true;
        if (!string.IsNullOrEmpty(b.method)) match.methods.Add(b.method);
        if (!string.IsNullOrEmpty(b.support)) match.methods.Add(b.support);
        return match;
    }
}
