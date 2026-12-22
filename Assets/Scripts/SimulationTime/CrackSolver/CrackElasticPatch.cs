using System;

namespace Yuetu.SimulationTime
{
    /// <summary>
    /// 10 mm plane-stress continuum over the 250 mm patch with cracked-cell stiffness loss.
    /// Direct port of CrackLab V3.1 ElasticPatch (25 x 25 bilinear cell grid, 2 triangles/cell).
    /// </summary>
    internal sealed class CrackElasticPatch
    {
        private const int M = CrackLabModel.CoarseSize;
        private const int Q = CrackLabModel.CoarseNodes;
        private const int ND = CrackLabModel.CoarseNodeDofs;
        private const int TriangleCount = M * M * 2;
        private const double Nu = 0.2;
        private const double Young = 30000.0;

        private static readonly double[] MatD =
        {
            Young / (1.0 - Nu * Nu),
            Young * Nu / (1.0 - Nu * Nu),
            Young / (2.0 * (1.0 + Nu))
        };

        private readonly double[] damage = new double[M * M];
        private readonly byte[] free = new byte[ND];
        private readonly double[] displacement = new double[ND];
        private readonly double[] residualVector = new double[ND];
        private readonly double[] zVector = new double[ND];
        private readonly double[] pVector = new double[ND];
        private readonly double[] apVector = new double[ND];
        private readonly double[] diagonal = new double[ND];
        private readonly double[] cells = new double[M * M * 3];

        private readonly double[] bMatrix = new double[TriangleCount * 18];
        private readonly double[] kMatrix = new double[TriangleCount * 36];
        private readonly int[] triangleIndex = new int[TriangleCount * 6];
        private readonly int[] triangleCell = new int[TriangleCount];

        internal double Residual { get; private set; }
        internal int Iterations { get; private set; }
        internal double[] Cells { get { return cells; } }

        internal CrackElasticPatch()
        {
            for (int i = 0; i < ND; i++) free[i] = 1;
            for (int j = 0; j < Q; j++)
            {
                for (int i = 0; i < Q; i++)
                {
                    if (i == 0 || j == 0 || i == M || j == M)
                    {
                        int a = 2 * (j * Q + i);
                        free[a] = 0;
                        free[a + 1] = 0;
                    }
                }
            }

            int triangle = 0;
            for (int y = 0; y < M; y++)
            {
                for (int x = 0; x < M; x++)
                {
                    int a = y * Q + x;
                    int b = a + 1;
                    int c = a + Q;
                    int d = c + 1;
                    int cell = y * M + x;
                    BuildTriangle(triangle++, a, b, d, cell);
                    BuildTriangle(triangle++, a, d, c, cell);
                }
            }
        }

        private void BuildTriangle(int triangle, int n0, int n1, int n2, int cell)
        {
            int[] px = { 10 * (n0 % Q), 10 * (n1 % Q), 10 * (n2 % Q) };
            int[] py = { 10 * (n0 / Q), 10 * (n1 / Q), 10 * (n2 / Q) };
            int bBase = triangle * 18;
            int kBase = triangle * 36;
            int iBase = triangle * 6;

            for (int i = 0; i < 3; i++)
            {
                int j = (i + 1) % 3;
                int k = (i + 2) % 3;
                double gx = (py[j] - py[k]) / 100.0;
                double gy = (px[k] - px[j]) / 100.0;
                bMatrix[bBase + i * 2] = gx;
                bMatrix[bBase + 6 + i * 2 + 1] = gy;
                bMatrix[bBase + 12 + i * 2] = gy;
                bMatrix[bBase + 12 + i * 2 + 1] = gx;
            }

            for (int i = 0; i < 6; i++)
            {
                for (int j = 0; j < 6; j++)
                {
                    double value = 50.0 * (
                        bMatrix[bBase + i] * (MatD[0] * bMatrix[bBase + j] + MatD[1] * bMatrix[bBase + 6 + j])
                        + bMatrix[bBase + 6 + i] * (MatD[1] * bMatrix[bBase + j] + MatD[0] * bMatrix[bBase + 6 + j])
                        + bMatrix[bBase + 12 + i] * MatD[2] * bMatrix[bBase + 12 + j]);
                    kMatrix[kBase + i * 6 + j] = value;
                }
            }

            triangleIndex[iBase] = 2 * n0;
            triangleIndex[iBase + 1] = 2 * n0 + 1;
            triangleIndex[iBase + 2] = 2 * n1;
            triangleIndex[iBase + 3] = 2 * n1 + 1;
            triangleIndex[iBase + 4] = 2 * n2;
            triangleIndex[iBase + 5] = 2 * n2 + 1;
            triangleCell[triangle] = cell;
        }

        internal int Cell(double x, double y)
        {
            int iy = (int)Math.Floor(y / 10.0);
            if (iy < 0) iy = 0;
            else if (iy > M - 1) iy = M - 1;
            int ix = (int)Math.Floor(x / 10.0);
            if (ix < 0) ix = 0;
            else if (ix > M - 1) ix = M - 1;
            return iy * M + ix;
        }

        internal void Crack(int u, int v, double len)
        {
            int ax = u % CrackLabModel.PatchSize;
            int ay = u / CrackLabModel.PatchSize;
            int bx = v % CrackLabModel.PatchSize;
            int by = v / CrackLabModel.PatchSize;
            int cell = Cell((ax + bx) / 2.0, (ay + by) / 2.0);
            damage[cell] = Math.Min(0.92, damage[cell] + 0.09 * len);
        }

        private void Apply(double[] x, double[] output)
        {
            Array.Clear(output, 0, ND);
            for (int t = 0; t < TriangleCount; t++)
            {
                double scale = 1.0 - damage[triangleCell[t]];
                int kBase = t * 36;
                int iBase = t * 6;
                for (int i = 0; i < 6; i++)
                {
                    double value = 0.0;
                    int rowBase = kBase + i * 6;
                    for (int j = 0; j < 6; j++)
                    {
                        value += kMatrix[rowBase + j] * x[triangleIndex[iBase + j]];
                    }
                    output[triangleIndex[iBase + i]] += scale * value;
                }
            }
        }

        internal void Solve(double sx, double sy)
        {
            double ex = (sx - Nu * sy) / Young;
            double ey = (sy - Nu * sx) / Young;

            for (int j = 0; j < Q; j++)
            {
                for (int i = 0; i < Q; i++)
                {
                    int k = 2 * (j * Q + i);
                    displacement[k] = ex * (10 * i - 125);
                    displacement[k + 1] = ey * (10 * j - 125);
                }
            }

            Apply(displacement, apVector);

            Array.Clear(diagonal, 0, ND);
            for (int t = 0; t < TriangleCount; t++)
            {
                double scale = 1.0 - damage[triangleCell[t]];
                int kBase = t * 36;
                int iBase = t * 6;
                for (int i = 0; i < 6; i++)
                {
                    int index = triangleIndex[iBase + i];
                    diagonal[index] += scale * kMatrix[kBase + i * 6 + i];
                }
            }

            Array.Clear(residualVector, 0, ND);
            Array.Clear(zVector, 0, ND);
            Array.Clear(pVector, 0, ND);

            double rz = 0.0;
            double rr = 0.0;
            for (int i = 0; i < ND; i++)
            {
                if (free[i] == 0) continue;
                residualVector[i] = -apVector[i];
                zVector[i] = pVector[i] = residualVector[i] / diagonal[i];
                rz += residualVector[i] * zVector[i];
                rr += residualVector[i] * residualVector[i];
            }

            double initial = Math.Sqrt(rr);
            double tolerance = Math.Max(1e-7, initial * 1e-8);
            int iterations = 0;

            while (Math.Sqrt(rr) > tolerance && iterations < 500)
            {
                Apply(pVector, apVector);
                double pap = 0.0;
                for (int i = 0; i < ND; i++)
                {
                    if (free[i] != 0) pap += pVector[i] * apVector[i];
                }
                if (!(pap > 0.0)) break;

                double alpha = rz / pap;
                rr = 0.0;
                double next = 0.0;
                for (int i = 0; i < ND; i++)
                {
                    if (free[i] == 0) continue;
                    displacement[i] += alpha * pVector[i];
                    residualVector[i] -= alpha * apVector[i];
                    rr += residualVector[i] * residualVector[i];
                    zVector[i] = residualVector[i] / diagonal[i];
                    next += residualVector[i] * zVector[i];
                }
                double beta = next / rz;
                for (int i = 0; i < ND; i++)
                {
                    if (free[i] != 0) pVector[i] = zVector[i] + beta * pVector[i];
                }
                rz = next;
                iterations++;
            }

            if (Math.Sqrt(rr) > tolerance) throw new InvalidOperationException("局部有限元未收敛");

            Residual = Math.Sqrt(rr);
            Iterations = iterations;
            Array.Clear(cells, 0, cells.Length);

            for (int t = 0; t < TriangleCount; t++)
            {
                int cell = triangleCell[t];
                double scale = 1.0 - damage[cell];
                int bBase = t * 18;
                int iBase = t * 6;
                double exx = 0.0;
                double eyy = 0.0;
                double gamma = 0.0;
                for (int j = 0; j < 6; j++)
                {
                    double value = displacement[triangleIndex[iBase + j]];
                    exx += bMatrix[bBase + j] * value;
                    eyy += bMatrix[bBase + 6 + j] * value;
                    gamma += bMatrix[bBase + 12 + j] * value;
                }
                double q0 = scale * (MatD[0] * exx + MatD[1] * eyy);
                double q1 = scale * (MatD[1] * exx + MatD[0] * eyy);
                double q2 = scale * MatD[2] * gamma;
                int cBase = cell * 3;
                cells[cBase] += q0 / 2.0;
                cells[cBase + 1] += q1 / 2.0;
                cells[cBase + 2] += q2 / 2.0;
            }
        }

        internal void At(double x, double y, out double z0, out double z1, out double z2)
        {
            double a = Math.Max(0.0, Math.Min(M - 1.0, x / 10.0 - 0.5));
            double b = Math.Max(0.0, Math.Min(M - 1.0, y / 10.0 - 0.5));
            int i = (int)Math.Floor(a);
            int j = (int)Math.Floor(b);
            double u = a - i;
            double v = b - j;

            int k0 = i < M - 1 ? i : M - 1;
            int k1 = i + 1 < M - 1 ? i + 1 : M - 1;
            int l0 = j < M - 1 ? j : M - 1;
            int l1 = j + 1 < M - 1 ? j + 1 : M - 1;
            int b00 = (l0 * M + k0) * 3;
            int b10 = (l0 * M + k1) * 3;
            int b01 = (l1 * M + k0) * 3;
            int b11 = (l1 * M + k1) * 3;

            z0 = (1.0 - v) * ((1.0 - u) * cells[b00] + u * cells[b10])
               + v * ((1.0 - u) * cells[b01] + u * cells[b11]);
            z1 = (1.0 - v) * ((1.0 - u) * cells[b00 + 1] + u * cells[b10 + 1])
               + v * ((1.0 - u) * cells[b01 + 1] + u * cells[b11 + 1]);
            z2 = (1.0 - v) * ((1.0 - u) * cells[b00 + 2] + u * cells[b10 + 2])
               + v * ((1.0 - u) * cells[b01 + 2] + u * cells[b11 + 2]);
        }
    }
}
