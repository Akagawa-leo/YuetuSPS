using System;
using System.Globalization;
using System.Text;

namespace Yuetu.SimulationTime
{
    /// <summary>
    /// Pure C# port of the CrackLab V3.1 event-driven fracture solver.
    /// A single instance owns its state and is advanced deterministically one pressure interval at a time.
    /// </summary>
    public sealed class CrackLabSolver
    {
        private const string Version = "3.1";
        private readonly CrackEvolution evolution;

        public CrackLabSolver(int seed = 42)
        {
            byte[] material = CrackLabMaterial.Create(seed, CrackLabModel.FracPercent);
            CrackLabOptions options = new CrackLabOptions();
            evolution = new CrackEvolution(material, options);
        }

        /// <summary>Number of crack edges currently present in the chronological history.</summary>
        public int EdgeCount
        {
            get { return evolution.EdgeCount; }
        }

        /// <summary>
        /// Advance the simulation to <paramref name="seconds"/>. The pressure applies at the
        /// previous current time, then evolution proceeds at that constant pressure.
        /// </summary>
        public void AdvanceTo(double seconds, double pressureMpa)
        {
            if (double.IsNaN(seconds) || double.IsInfinity(seconds))
                throw new ArgumentOutOfRangeException(nameof(seconds));
            if (double.IsNaN(pressureMpa) || double.IsInfinity(pressureMpa))
                throw new ArgumentOutOfRangeException(nameof(pressureMpa));
            if (seconds < evolution.Time)
                throw new ArgumentOutOfRangeException(nameof(seconds));

            evolution.SetPressure(pressureMpa);
            while (evolution.Time < seconds)
            {
                double remaining = seconds - evolution.Time;
                double dt = remaining > 1.0 ? 1.0 : remaining;
                evolution.Step(dt);
            }
        }

        /// <summary>Serialize the V3.1 version, timeSec and chronological edges.</summary>
        public string ExportJson()
        {
            StringBuilder json = new StringBuilder(256 + evolution.EdgeCount * 96);
            json.Append("{\"version\":\"");
            json.Append(Version);
            json.Append("\",\"timeSec\":");
            AppendNumber(json, evolution.Time);
            json.Append(",\"edges\":[");
            System.Collections.Generic.IList<CrackEdgeRecord> edges = evolution.Edges;
            for (int i = 0; i < edges.Count; i++)
            {
                if (i > 0) json.Append(',');
                CrackEdgeRecord edge = edges[i];
                json.Append("{\"from\":[");
                json.Append(edge.FromX);
                json.Append(',');
                json.Append(edge.FromY);
                json.Append("],\"to\":[");
                json.Append(edge.ToX);
                json.Append(',');
                json.Append(edge.ToY);
                json.Append("],\"timeSec\":");
                AppendNumber(json, edge.TimeSec);
                json.Append('}');
            }
            json.Append("]}");
            return json.ToString();
        }

        private static void AppendNumber(StringBuilder json, double value)
        {
            json.Append(value.ToString("R", CultureInfo.InvariantCulture));
        }
    }
}
