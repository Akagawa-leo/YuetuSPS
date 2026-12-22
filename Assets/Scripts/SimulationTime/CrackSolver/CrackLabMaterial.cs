using System;
using System.Collections.Generic;

namespace Yuetu.SimulationTime
{
    /// <summary>Deterministic 251 x 251 mm aggregate / interface / mortar map from CrackLab V3.1.</summary>
    internal static class CrackLabMaterial
    {
        private const int N = CrackLabModel.PatchSize;
        private const int S = CrackLabModel.CellCount;
        private const int MaxAttempts = 25000;

        private struct Circle
        {
            public int X;
            public int Y;
            public int R;
        }

        internal static byte[] Create(int seed, double percent)
        {
            uint state = unchecked((uint)seed);
            byte[] material = new byte[S];
            List<Circle> circles = new List<Circle>();
            int count = 0;
            double limit = (double)S * percent / 100.0;

            for (int t = 0; t < MaxAttempts && count < limit; t++)
            {
                int r = 4 + (int)Math.Floor(Next(ref state) * 10.0);
                int x = r + 2 + (int)Math.Floor(Next(ref state) * (N - 4 - 2 * r));
                int y = r + 2 + (int)Math.Floor(Next(ref state) * (N - 4 - 2 * r));

                bool overlaps = false;
                for (int c = 0; c < circles.Count; c++)
                {
                    Circle o = circles[c];
                    int dx = x - o.X;
                    int dy = y - o.Y;
                    int reach = r + o.R + 1;
                    if (dx * dx + dy * dy < reach * reach)
                    {
                        overlaps = true;
                        break;
                    }
                }
                if (overlaps) continue;

                circles.Add(new Circle { X = x, Y = y, R = r });
                int outer = r + 1;
                int r2 = r * r;
                int outer2 = outer * outer;
                for (int j = y - r - 1; j <= y + r + 1; j++)
                {
                    for (int i = x - r - 1; i <= x + r + 1; i++)
                    {
                        int dx = x - i;
                        int dy = y - j;
                        int d = dx * dx + dy * dy;
                        int k = j * N + i;
                        if (d <= r2)
                        {
                            material[k] = 2;
                            count++;
                        }
                        else if (d <= outer2 && material[k] == 0)
                        {
                            material[k] = 1;
                        }
                    }
                }
            }
            return material;
        }

        private static double Next(ref uint state)
        {
            // Math.imul(1664525, state) + 1013904223 modulo 2^32, then / 2^32.
            state = unchecked(1664525u * state + 1013904223u);
            return state / 4294967296.0;
        }
    }
}
