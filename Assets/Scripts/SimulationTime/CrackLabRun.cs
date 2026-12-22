using System;
using System.Threading;
using System.Threading.Tasks;

namespace Yuetu.SimulationTime
{
    // One worker owns the stateful solver. It shares only completed JSON snapshots with Unity.
    internal sealed class CrackLabRun : IDisposable
    {
        private readonly int seed;
        private readonly double pressure;
        private readonly CancellationTokenSource stop = new CancellationTokenSource();
        private readonly CancellationToken stopToken;
        private Task<string> pending;
        private CrackLabSolver solver;
        private int computed;
        private bool disposed;

        internal int CompletedSeconds { get; private set; }
        internal bool Busy => pending != null;

        internal CrackLabRun(int seed, double pressure)
        {
            this.seed = seed;
            this.pressure = pressure;
            stopToken = stop.Token;
        }

        internal void Request(int seconds)
        {
            if (disposed || Busy || seconds <= CompletedSeconds) return;
            pending = Task.Run(() =>
            {
                stopToken.ThrowIfCancellationRequested();
                if (solver == null) solver = new CrackLabSolver(seed);
                while (computed < seconds)
                {
                    stopToken.ThrowIfCancellationRequested();
                    solver.AdvanceTo(computed + 1, pressure);
                    computed++;
                }
                return solver.ExportJson();
            }, stopToken);
        }

        internal string TakeCompleted()
        {
            if (pending == null || !pending.IsCompleted) return null;
            var finished = pending;
            pending = null;
            string json = finished.GetAwaiter().GetResult();
            CompletedSeconds = computed;
            return json;
        }

        public void Dispose()
        {
            if (disposed) return;
            disposed = true;
            stop.Cancel();
            // A replaced run may still be finishing its current solver step. Observe faults without touching Unity objects.
            if (pending != null) _ = pending.ContinueWith(t => { _ = t.Exception; stop.Dispose(); }, TaskScheduler.Default);
            else stop.Dispose();
        }
    }
}
