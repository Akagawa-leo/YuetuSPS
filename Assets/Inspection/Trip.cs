using System;

namespace Yuetu.Inspection
{
    public sealed class Trip
    {
        public readonly double Length;
        public readonly double Speed;
        public double Travelled { get; private set; }
        public bool Stopped { get; private set; }
        public bool ReachedEnd { get { return Travelled >= Length; } }
        public bool Finished { get { return Travelled >= 2 * Length; } }
        public int Direction { get { return Finished ? 0 : ReachedEnd ? -1 : 1; } }
        public double Position { get { return ReachedEnd ? 2 * Length - Travelled : Travelled; } }

        public Trip(double metres, double metresPerSecond)
        {
            if (!(metres > 0 && metres <= double.MaxValue / 2 &&
                  metresPerSecond > 0 && metresPerSecond < double.PositiveInfinity))
                throw new ArgumentOutOfRangeException();
            Length = metres;
            Speed = metresPerSecond;
        }

        public void Stop() { Stopped = true; }
        public void Resume() { Stopped = false; }

        public void Advance(double simulationSeconds)
        {
            if (!(simulationSeconds >= 0 && simulationSeconds < double.PositiveInfinity))
                throw new ArgumentOutOfRangeException("simulationSeconds");
            if (!Stopped && !Finished)
                Travelled = Math.Min(2 * Length, Travelled + Speed * simulationSeconds);
        }
    }
}
