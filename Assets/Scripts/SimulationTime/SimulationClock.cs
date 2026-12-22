using System;
using System.Globalization;

namespace Yuetu.SimulationTime
{
    public enum SimulationMode { ShortTerm, LongTerm }

    // Model time is an integer microsecond offset from Start, not Unity scene time.
    public sealed class SimulationClock
    {
        public const long TicksPerSecond = 1000000;
        public long StartTick { get; }
        public long CurrentTick { get; internal set; }
        public double ElapsedSeconds => (CurrentTick - StartTick) / (double)TicksPerSecond;
        public double Rate { get; private set; } = 1;
        public bool Paused { get; private set; } = true;

        public SimulationClock(double startSeconds = 0)
        {
            StartTick = SecondsToTicks(startSeconds);
            CurrentTick = StartTick;
        }

        public static long SecondsToTicks(double seconds)
        {
            if (double.IsNaN(seconds) || double.IsInfinity(seconds) || seconds < 0)
                throw new ArgumentOutOfRangeException(nameof(seconds));
            return checked((long)decimal.Round((decimal)seconds * TicksPerSecond, 0, MidpointRounding.AwayFromZero));
        }

        public void SetRate(double rate)
        {
            if (double.IsNaN(rate) || double.IsInfinity(rate) || rate <= 0 || rate > 1000000)
                throw new ArgumentOutOfRangeException(nameof(rate), "Rate must be in (0, 1000000].");
            Rate = rate;
        }

        public void Pause() => Paused = true;
        public void Resume() => Paused = false;

        internal void Restore(long tick, double rate, bool paused)
        {
            SetRate(rate);
            CurrentTick = tick;
            Paused = paused;
        }

        internal static string FormatBudget(decimal value) => value.ToString(CultureInfo.InvariantCulture);
        internal static bool TryParseBudget(string value, out decimal budget) =>
            decimal.TryParse(value, NumberStyles.Number, CultureInfo.InvariantCulture, out budget);
    }
}
