using System;
using System.Collections.Generic;

namespace Yuetu.SimulationTime
{
    internal sealed class CrackLabOptions
    {
        internal double Pressure = CrackLabModel.InitialPressureMpa;
        internal double Asymmetry = CrackLabModel.Asymmetry;
        internal double Angle = CrackLabModel.AngleDegrees;
        internal int StressMode = CrackLabModel.StressMode;
        internal double Patch = CrackLabModel.PatchAngleDegrees;
        internal double Tau = CrackLabModel.TauSeconds;
        internal bool Branch = true;
        internal double MortarEnergy = CrackLabModel.MortarEnergy;
        internal double InterfaceEnergy = CrackLabModel.InterfaceEnergy;
        internal int MaxSeeds = CrackLabModel.MaxSeedsDefault;
    }

    internal sealed class CrackEdgeRecord
    {
        internal int FromX;
        internal int FromY;
        internal int ToX;
        internal int ToY;
        internal double TimeSec;
    }

    internal sealed class CrackEdgeCandidate
    {
        internal int U;
        internal int V;
        internal int I;
        internal int J;
        internal double Length;
        internal double Ratio;
        internal double Rate;
        internal long Id;
        internal CrackTip Tip;
        internal bool HasHit;
        internal int HitRoot;
    }

    internal sealed class CrackTip
    {
        internal readonly int U;
        internal readonly int I;
        internal readonly int J;
        internal readonly int Root;

        internal CrackTip(int u, int i, int j, int root)
        {
            U = u;
            I = i;
            J = j;
            Root = root;
        }
    }

    /// <summary>Event-driven crack evolution, damage accumulation, local stiffness loss and branching.</summary>
    internal sealed class CrackEvolution
    {
        private const int N = CrackLabModel.PatchSize;
        private const int S = CrackLabModel.CellCount;
        private const double SqrtOneHalf = 0.7071067811865476;
        private const double EventEpsilon = 1e-9;

        private static readonly int[][] Dirs =
        {
            new[] { 1, 0 }, new[] { 0, 1 }, new[] { -1, 0 }, new[] { 0, -1 },
            new[] { 1, 1 }, new[] { -1, 1 }, new[] { -1, -1 }, new[] { 1, -1 }
        };

        private static readonly int[][] Steps = BuildSteps();

        private readonly byte[] material;
        private readonly CrackLabOptions options;
        private readonly CrackElasticPatch elastic = new CrackElasticPatch();
        private readonly Func<CrackLabOptions, double[][]> fieldFactory;
        private readonly double[][] field;
        private readonly int[] siteNodes = new int[CrackLabModel.CoarseSize * CrackLabModel.CoarseSize];
        private readonly List<CrackEdgeRecord> edges = new List<CrackEdgeRecord>();
        private readonly List<CrackTip> tips = new List<CrackTip>();
        private readonly Dictionary<long, double> damage = new Dictionary<long, double>();
        private readonly HashSet<long> broken = new HashSet<long>();
        private readonly Dictionary<int, int> owner = new Dictionary<int, int>();
        private readonly HashSet<int> blocked = new HashSet<int>();

        private List<CrackEdgeCandidate> pending;
        private double time;
        private double length;
        private int roots;
        private int branches;
        private int joins;

        internal double Time { get { return time; } }
        internal double MaxStress { get; private set; }
        internal int EdgeCount { get { return edges.Count; } }
        internal double Length { get { return length; } }
        internal int Roots { get { return roots; } }
        internal int Branches { get { return branches; } }
        internal int Joins { get { return joins; } }
        internal IList<CrackEdgeRecord> Edges { get { return edges; } }

        internal CrackEvolution(byte[] material, CrackLabOptions options) : this(material, options, null)
        {
        }

        internal CrackEvolution(byte[] material, CrackLabOptions options, Func<CrackLabOptions, double[][]> fieldFactory)
        {
            this.material = material;
            this.options = options;
            this.fieldFactory = fieldFactory;
            for (int i = 0; i < siteNodes.Length; i++) siteNodes[i] = -1;

            double[] rank = new double[CrackLabModel.CoarseSize * CrackLabModel.CoarseSize];
            for (int i = 0; i < rank.Length; i++) rank[i] = double.PositiveInfinity;
            for (int y = 1; y < N - 1; y++)
            {
                for (int x = 1; x < N - 1; x++)
                {
                    int u = y * N + x;
                    int k = elastic.Cell(x, y);
                    if (material[u] == 2) continue;
                    double r = (1 - material[u]) * 100
                             + (x % 10 - 5) * (x % 10 - 5)
                             + (y % 10 - 5) * (y % 10 - 5);
                    if (r < rank[k])
                    {
                        rank[k] = r;
                        siteNodes[k] = u;
                    }
                }
            }

            field = BuildField(options);
            Rebalance();
        }

        private double[][] BuildField(CrackLabOptions source)
        {
            if (fieldFactory != null) return fieldFactory(source);
            return CrackStressField.Compute(
                source.Pressure, source.Asymmetry, source.Angle, source.StressMode, source.Patch);
        }

        private static int[][] BuildSteps()
        {
            int[][] steps = new int[16][];
            for (int i = 0; i < 8; i++) steps[i] = Dirs[i];
            steps[8] = new[] { 2, 1 };
            steps[9] = new[] { 2, -1 };
            steps[10] = new[] { -2, 1 };
            steps[11] = new[] { -2, -1 };
            steps[12] = new[] { 1, 2 };
            steps[13] = new[] { 1, -2 };
            steps[14] = new[] { -1, 2 };
            steps[15] = new[] { -1, -2 };
            return steps;
        }

        internal void SetPressure(double pressure)
        {
            if (pressure == options.Pressure) return;
            options.Pressure = pressure;
            double[][] next = BuildField(options);
            // Mirror the reference field replacement and rebalance at the previous current time.
            for (int x = 0; x < N; x++) field[x] = next[x];
            Rebalance();
        }

        private void Rebalance()
        {
            double[] center = field[125];
            elastic.Solve(center[0], center[1]);
            pending = null;
            double max = double.NegativeInfinity;
            double[] cells = elastic.Cells;
            for (int k = 0; k < CrackLabModel.CoarseSize * CrackLabModel.CoarseSize; k++)
            {
                double value = cells[k * 3];
                if (value > max) max = value;
            }
            MaxStress = max;
        }

        private static long Key(int u, int v)
        {
            int a = Math.Min(u, v);
            int b = Math.Max(u, v);
            return (long)a * S + b;
        }

        private static long Cross(int ax, int ay, int bx, int by, int cx, int cy)
        {
            return (long)(bx - ax) * (cy - ay) - (long)(by - ay) * (cx - ax);
        }

        private static int JsRound(double value)
        {
            return (int)Math.Floor(value + 0.5);
        }

        private bool Clear(int u, int i, int j)
        {
            int x = u % N;
            int y = u / N;
            int a = x + i;
            int b = y + j;
            if (a < 0 || b < 0 || a >= N || b >= N || material[u] == 2 || material[b * N + a] == 2) return false;
            if (i == 0 || j == 0) return true;
            if (Math.Abs(i * j) == 1)
            {
                return material[u + i] != 2 && material[u + j * N] != 2;
            }
            int h = Math.Abs(i) == 2 ? Math.Sign(i) : N * Math.Sign(j);
            return material[u + h] != 2 && material[b * N + a - h] != 2;
        }

        private CrackEdgeCandidate Edge(int u, int i, int j, CrackTip t)
        {
            if (!Clear(u, i, j)) return null;
            int x = u % N;
            int y = u / N;
            int v = u + i + N * j;
            long id = Key(u, v);
            int hitRoot;
            bool hasHit = owner.TryGetValue(v, out hitRoot);
            if (broken.Contains(id) || (hasHit && (t == null || hitRoot == t.Root))) return null;

            int vx = v % N;
            int vy = v / N;
            if (i != 0 && j != 0)
            {
                for (int h = 0; h < edges.Count; h++)
                {
                    CrackEdgeRecord existing = edges[h];
                    if (Math.Abs(existing.FromX - x) > 4 || Math.Abs(existing.FromY - y) > 4) continue;
                    long c1 = Cross(x, y, vx, vy, existing.FromX, existing.FromY);
                    long c2 = Cross(x, y, vx, vy, existing.ToX, existing.ToY);
                    if (c1 * c2 < 0)
                    {
                        long c3 = Cross(existing.FromX, existing.FromY, existing.ToX, existing.ToY, x, y);
                        long c4 = Cross(existing.FromX, existing.FromY, existing.ToX, existing.ToY, vx, vy);
                        if (c3 * c4 < 0) return null;
                    }
                }
            }

            double midX = x + i / 2.0;
            double midY = y + j / 2.0;
            double z0, z1, z2;
            elastic.At(midX, midY, out z0, out z1, out z2);
            double[] f = field[JsRound(midX)];
            double[] c = field[125];
            double l = Math.Sqrt(i * i + j * j);
            double normal = ((z0 + f[0] - c[0]) * j * j
                           + (z1 + f[1] - c[1]) * i * i
                           - 2.0 * z2 * i * j) / (l * l);
            double r = Math.Max(0.0, normal) / (4.0 - (material[u] + material[v]) / 2.0);
            double g = ((material[u] != 0 ? options.InterfaceEnergy : options.MortarEnergy)
                      + (material[v] != 0 ? options.InterfaceEnergy : options.MortarEnergy)) / 2.0;
            double excess = Math.Max(0.0, r - 1.0);
            double rate = 180.0 / g * (excess * excess) / (options.Tau * l);

            return new CrackEdgeCandidate
            {
                U = u,
                V = v,
                I = i,
                J = j,
                Length = l,
                Ratio = r,
                Rate = rate,
                Id = id,
                Tip = t,
                HasHit = hasHit,
                HitRoot = hitRoot
            };
        }

        private List<CrackEdgeCandidate> Candidates()
        {
            if (pending != null) return pending;

            List<CrackEdgeCandidate> list = new List<CrackEdgeCandidate>();
            HashSet<long> seen = new HashSet<long>();

            for (int ti = 0; ti < tips.Count; ti++)
            {
                CrackTip t = tips[ti];
                for (int si = 0; si < Steps.Length; si++)
                {
                    int i = Steps[si][0];
                    int j = Steps[si][1];
                    if (i * t.I + j * t.J < 0) continue;
                    AddCandidate(list, seen, Edge(t.U, i, j, t));
                }
            }

            if (roots < options.MaxSeeds)
            {
                for (int k = 0; k < siteNodes.Length; k++)
                {
                    int u = siteNodes[k];
                    if (u < 0 || blocked.Contains(u)) continue;
                    for (int di = 0; di < Dirs.Length; di++)
                    {
                        AddCandidate(list, seen, Edge(u, Dirs[di][0], Dirs[di][1], null));
                    }
                }
            }

            pending = list;
            return pending;
        }

        private static void AddCandidate(List<CrackEdgeCandidate> list, HashSet<long> seen, CrackEdgeCandidate e)
        {
            if (e == null || !(e.Rate > 0.0) || seen.Contains(e.Id)) return;
            seen.Add(e.Id);
            list.Add(e);
        }

        private void AddEdge(CrackEdgeCandidate e, int root)
        {
            int x = e.U % N;
            int y = e.U / N;
            int vx = e.V % N;
            int vy = e.V / N;
            edges.Add(new CrackEdgeRecord
            {
                FromX = x,
                FromY = y,
                ToX = vx,
                ToY = vy,
                TimeSec = time
            });

            owner[e.U] = root;
            if (!e.HasHit) owner[e.V] = root;
            broken.Add(e.Id);
            damage.Remove(e.Id);
            length += e.Length;

            if (roots < options.MaxSeeds)
            {
                for (int k = 0; k < siteNodes.Length; k++)
                {
                    int u = siteNodes[k];
                    if (u < 0) continue;
                    double dx = (u % N) - vx;
                    double dy = (u / N) - vy;
                    if (Math.Sqrt(dx * dx + dy * dy) < 30.0) blocked.Add(u);
                }
            }

            elastic.Crack(e.U, e.V, e.Length);

            if (e.HasHit)
            {
                joins++;
                for (int i = tips.Count - 1; i >= 0; i--)
                {
                    if (tips[i].U == e.V) tips.RemoveAt(i);
                }
            }
            else
            {
                tips.Add(new CrackTip(e.V, e.I, e.J, root));
            }
        }

        private void Fire(CrackEdgeCandidate e, List<CrackEdgeCandidate> ready)
        {
            if (e.Tip == null)
            {
                int root = ++roots;
                tips.Add(new CrackTip(e.U, -e.I, -e.J, root));
                AddEdge(e, root);
            }
            else
            {
                CrackTip tip = e.Tip;
                for (int i = tips.Count - 1; i >= 0; i--)
                {
                    if (ReferenceEquals(tips[i], tip)) tips.RemoveAt(i);
                }
                AddEdge(e, tip.Root);

                CrackEdgeCandidate q = null;
                for (int i = 0; i < ready.Count; i++)
                {
                    CrackEdgeCandidate b = ready[i];
                    if (!ReferenceEquals(b.Tip, tip) || b.HasHit || b.V == e.V) continue;
                    double dot = (double)(b.I * e.I + b.J * e.J);
                    if (dot / (b.Length * e.Length) <= SqrtOneHalf)
                    {
                        q = b;
                        break;
                    }
                }

                if (options.Branch && q != null && !e.HasHit && branches < 4)
                {
                    AddEdge(q, tip.Root);
                    branches++;
                }
            }
            Rebalance();
        }

        internal void Step(double dt)
        {
            if (double.IsNaN(dt) || double.IsInfinity(dt) || dt <= 0.0)
                throw new ArgumentException("无效时间步");
            double end = time + dt;
            while (time < end)
            {
                List<CrackEdgeCandidate> candidates = Candidates();
                double wait = double.PositiveInfinity;
                for (int i = 0; i < candidates.Count; i++)
                {
                    CrackEdgeCandidate e = candidates[i];
                    double d;
                    if (!damage.TryGetValue(e.Id, out d)) d = 0.0;
                    wait = Math.Min(wait, Math.Max(0.0, 1.0 - d) / e.Rate);
                }

                double remaining = end - time;
                double span = Math.Min(wait, remaining);
                for (int i = 0; i < candidates.Count; i++)
                {
                    CrackEdgeCandidate e = candidates[i];
                    double d;
                    if (!damage.TryGetValue(e.Id, out d)) d = 0.0;
                    damage[e.Id] = Math.Min(1.0, d + span * e.Rate);
                }

                bool fire = wait <= remaining;
                time = fire ? Math.Min(end, time + span) : end;
                if (!fire) break;

                List<CrackEdgeCandidate> ready = new List<CrackEdgeCandidate>();
                for (int i = 0; i < candidates.Count; i++)
                {
                    CrackEdgeCandidate e = candidates[i];
                    double d;
                    if (!damage.TryGetValue(e.Id, out d)) d = 0.0;
                    if (d >= 1.0 - EventEpsilon) ready.Add(e);
                }
                ready.Sort(CompareReady);
                if (ready.Count == 0) throw new InvalidOperationException("事件时间精度不足，请核查参数");
                Fire(ready[0], ready);
            }
        }

        private static int CompareReady(CrackEdgeCandidate a, CrackEdgeCandidate b)
        {
            double diff = b.Rate - a.Rate;
            if (diff < 0.0) return -1;
            if (diff > 0.0) return 1;
            return a.Id.CompareTo(b.Id);
        }
    }
}
