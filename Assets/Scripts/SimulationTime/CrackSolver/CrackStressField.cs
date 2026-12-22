using System;

namespace Yuetu.SimulationTime
{
    /// <summary>Macro hoop/axial stress macro field for the 251 mm patch (CrackLab V3.1 stressField).</summary>
    internal static class CrackStressField
    {
        internal static double[][] Compute(
            double pressure,
            double asymmetry,
            double angleDegrees,
            int stressMode,
            double patchDegrees)
        {
            const int N = CrackLabModel.PatchSize;
            double[][] field = new double[N][];
            double thetaPatch = patchDegrees * Math.PI / 180.0;
            double angle = angleDegrees * Math.PI / 180.0;
            double c0 = pressure;
            double c1 = pressure * asymmetry * Math.Cos(2.0 * angle);
            double c2 = pressure * asymmetry * Math.Sin(2.0 * angle);
            double[] c = { c0, c1, c2 };
            double g33 = 3.3 * 3.3;
            double lam = -2.0 * g33 / (g33 - 3.0 * 3.0) * pressure;
            double[] basis = CrackStressBasis.Data;
            int entries = CrackStressBasis.Entries;

            for (int x = 0; x < N; x++)
            {
                double theta = thetaPatch + (x - 125) * 0.001 / 3.0;
                double position = ((theta / (2.0 * Math.PI) * 384.0) % 384.0 + 384.0) % 384.0;
                int k = (int)Math.Floor(position);
                double t = position - k;
                int kNext = (k + 1) % entries;
                double[] row = new double[2];

                if (stressMode == 1)
                {
                    row[0] = lam;
                    row[1] = 0.2 * lam;
                }
                else
                {
                    for (int j = 0; j < 2; j++)
                    {
                        double v = 0.0;
                        for (int h = 0; h < 3; h++)
                        {
                            double b = (1.0 - t) * basis[(k * 2 + j) * 3 + h]
                                     + t * basis[(kNext * 2 + j) * 3 + h];
                            v = v + c[h] * b;
                        }
                        row[j] = v;
                    }
                }
                field[x] = row;
            }
            return field;
        }
    }
}
