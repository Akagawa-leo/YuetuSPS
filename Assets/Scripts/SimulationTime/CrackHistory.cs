using System;
using System.IO;
using UnityEngine;

namespace Yuetu.SimulationTime
{
    /// <summary>Deterministic random-access view of the crack edges emitted by CrackLab V3.1.</summary>
    public sealed class CrackHistory
    {
        public const int PatchMillimetres = 250;
        public const int MaxJsonChars = 16 * 1024 * 1024;
        public const int MaxEdges = 50000;
        [Serializable] private sealed class Export { public string version; public double timeSec; public RawEdge[] edges; }
        [Serializable] private sealed class RawEdge { public int[] from, to; public double timeSec; }
        public readonly struct Edge
        {
            public readonly Vector2 From, To;
            public readonly double Seconds;
            internal Edge(Vector2 from, Vector2 to, double seconds) { From = from; To = to; Seconds = seconds; }
        }
        private readonly Edge[] edges;
        public double Duration { get; }
        public int Count => edges.Length;
        public Edge this[int index] => edges[index];
        private CrackHistory(double duration, Edge[] edges) { Duration = duration; this.edges = edges; }

        public static CrackHistory Parse(string json)
        {
            if (string.IsNullOrWhiteSpace(json) || json.Length > MaxJsonChars) throw new InvalidDataException("Missing or oversized CrackLab JSON.");
            var data = JsonUtility.FromJson<Export>(json);
            if (data == null || data.version != "3.1" || !Finite(data.timeSec) || data.timeSec < 0 || data.timeSec > 3155760000d ||
                data.edges == null || data.edges.Length > MaxEdges) throw new InvalidDataException("Expected a valid CrackLab V3.1 export.");
            var result = new Edge[data.edges.Length];
            double previous = 0;
            for (int i = 0; i < result.Length; i++)
            {
                var edge = data.edges[i];
                if (edge == null || !Finite(edge.timeSec) || edge.timeSec < previous || edge.timeSec > data.timeSec ||
                    !Point(edge.from) || !Point(edge.to) || (edge.from[0] == edge.to[0] && edge.from[1] == edge.to[1]))
                    throw new InvalidDataException($"Invalid or out-of-order crack edge #{i + 1}.");
                previous = edge.timeSec;
                result[i] = new Edge(new Vector2(edge.from[0], edge.from[1]), new Vector2(edge.to[0], edge.to[1]), edge.timeSec);
            }
            return new CrackHistory(data.timeSec, result);
        }

        public int VisibleCount(double seconds)
        {
            if (!Finite(seconds)) throw new ArgumentOutOfRangeException(nameof(seconds));
            int lo = 0, hi = edges.Length;
            while (lo < hi)
            {
                int mid = lo + (hi - lo) / 2;
                if (edges[mid].Seconds <= seconds) lo = mid + 1;
                else hi = mid;
            }
            return lo;
        }

        private static bool Finite(double value) => !double.IsInfinity(value) && !double.IsNaN(value);
        private static bool Point(int[] p) => p != null && p.Length == 2 && p[0] >= 0 && p[1] >= 0 &&
            p[0] <= PatchMillimetres && p[1] <= PatchMillimetres;
    }
}
