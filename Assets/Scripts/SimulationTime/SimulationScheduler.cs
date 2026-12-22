using System;
using System.Collections.Generic;
using System.Linq;

namespace Yuetu.SimulationTime
{
    public sealed class SimulationScheduler
    {
        private sealed class Entry
        {
            internal IEnvironmentModel model;
            internal ModelState data;
        }

        public SimulationClock Clock { get; }
        public SimulationMode Mode { get; private set; }
        public int Seed { get; private set; }
        public long Revision { get; private set; }
        public long ShortStep { get; private set; }
        public long LongStep { get; private set; }
        private long nextEventId = 1;
        private decimal budget;
        private long? pumpTarget;
        private bool executing;
        private readonly List<Entry> entries = new List<Entry>();
        private readonly SortedSet<SimulationEvent> events = new SortedSet<SimulationEvent>(Comparer<SimulationEvent>.Create(
            (a, b) => a.tick != b.tick ? a.tick.CompareTo(b.tick) : a.id.CompareTo(b.id)));
        private readonly List<EventRecord> history = new List<EventRecord>();

        public SimulationScheduler(double start = 0, double shortStep = .1, double longStep = 60, int seed = 42)
        {
            Clock = new SimulationClock(start);
            ShortStep = PositiveTicks(shortStep);
            LongStep = PositiveTicks(longStep);
            Seed = seed;
        }

        public void Register(string id, IEnvironmentModel model, double shortPeriod, double? longPeriod = null)
        {
            CheckIdle();
            if (string.IsNullOrWhiteSpace(id) || entries.Any(e => e.data.id == id)) throw new ArgumentException("Model IDs must be nonempty and unique.", nameof(id));
            if (!(model is IStepModel || model is IAdvanceModel || model is IEvaluateModel || model is IEventModel))
                throw new ArgumentException("Model must implement at least one update interface.", nameof(model));
            if (model is IAdvanceModel && !(model is IStepModel || model is IEvaluateModel))
                throw new ArgumentException("A long-term model also needs Step or Evaluate for short-term mode.", nameof(model));
            var data = new ModelState { id = id, shortPeriod = PositiveTicks(shortPeriod), longPeriod = longPeriod.HasValue ? PositiveTicks(longPeriod.Value) : 0, lastTick = Clock.CurrentTick };
            var entry = new Entry { model = model, data = data };
            data.nextTick = NextAfter(data.lastTick, Period(entry));
            data.state = RunReadOnly(() => model.InitialState(Seed));
            entries.Add(entry);
        }

        public ModelState Read(string id) => entries.FirstOrDefault(e => e.data.id == id)?.data.Copy();

        public void ChangeMode(SimulationMode mode)
        {
            CheckIdle();
            ValidateMode(mode);
            if (mode == Mode) return;
            ApplyUpdates(Clock.CurrentTick, true);
            ChangeModeInternal(mode);
        }

        public long Schedule(double atSeconds, string kind, string target = null, string payload = null, bool switchToShortTerm = false)
        {
            CheckIdle();
            long tick = SimulationClock.SecondsToTicks(atSeconds);
            if (tick < Clock.CurrentTick) throw new ArgumentOutOfRangeException(nameof(atSeconds), "Cannot schedule an event in the past.");
            if (string.IsNullOrWhiteSpace(kind)) throw new ArgumentException("Event kind is required.", nameof(kind));
            if (!string.IsNullOrEmpty(target) && !entries.Any(e => e.data.id == target)) throw new ArgumentException("Unknown target.", nameof(target));
            long id = nextEventId;
            nextEventId = checked(id + 1);
            events.Add(new SimulationEvent { id = id, tick = tick, kind = kind, target = target, payload = payload, switchToShortTerm = switchToShortTerm });
            return id;
        }

        public bool Cancel(long id)
        {
            CheckIdle();
            var item = events.FirstOrDefault(e => e.id == id);
            if (item == null) return false;
            events.Remove(item);
            Record(item, "Cancelled");
            return true;
        }

        // Wall input only chooses how many fixed simulation quanta may be consumed. It never becomes model dt.
        public void Pump(double realSeconds, int maxSlices = 256)
        {
            CheckIdle();
            CheckSliceLimit(maxSlices);
            if (double.IsNaN(realSeconds) || double.IsInfinity(realSeconds) || realSeconds < 0) throw new ArgumentOutOfRangeException(nameof(realSeconds));
            if (Clock.Paused) return;
            budget += (decimal)realSeconds * (decimal)Clock.Rate * SimulationClock.TicksPerSecond;
            if (!RunTowards(Clock.CurrentTick, false, ref maxSlices)) return;
            while (maxSlices > 0)
            {
                if (!pumpTarget.HasValue)
                {
                    long quantum = Quantum;
                    // Tiny tolerance only covers double->decimal frame input rounding, not simulation ticks.
                    if (budget + 0.000001m < quantum) break;
                    pumpTarget = checked(Clock.CurrentTick + quantum);
                    budget = Math.Max(0, budget - quantum);
                }
                if (!RunTowards(pumpTarget.Value, false, ref maxSlices)) break;
                pumpTarget = null;
            }
        }

        public void AdvanceTo(double targetSeconds)
        {
            while (!AdvanceTowards(targetSeconds, 4096)) { }
        }

        // An explicit target is a barrier: every model catches up, even between regular deadlines.
        // Returns false only when more work is needed; call again with the same target.
        public bool AdvanceTowards(double targetSeconds, int maxSlices = 256)
        {
            CheckIdle();
            CheckSliceLimit(maxSlices);
            long target = SimulationClock.SecondsToTicks(targetSeconds);
            if (target < Clock.CurrentTick) throw new ArgumentOutOfRangeException(nameof(targetSeconds), "Forward only; restore a snapshot to go back.");
            budget = 0;
            pumpTarget = null;
            return RunTowards(target, true, ref maxSlices);
        }

        public void Reset()
        {
            CheckIdle();
            var initial = RunReadOnly(() => entries.Select(e => e.model.InitialState(Seed)).ToArray());
            Clock.Restore(Clock.StartTick, 1, true);
            Mode = SimulationMode.ShortTerm;
            budget = 0;
            pumpTarget = null;
            nextEventId = 1;
            events.Clear();
            history.Clear();
            for (int i = 0; i < entries.Count; ++i)
            {
                var data = entries[i].data;
                data.state = initial[i];
                data.lastTick = Clock.StartTick;
                data.nextTick = NextAfter(data.lastTick, Period(entries[i]));
            }
            ++Revision;
        }

        public EnvironmentState Capture() => new EnvironmentState {
            seed = Seed, startTick = Clock.StartTick, currentTick = Clock.CurrentTick,
            shortStep = ShortStep, longStep = LongStep, nextEventId = nextEventId,
            rate = Clock.Rate, paused = Clock.Paused, mode = Mode,
            pendingBudget = SimulationClock.FormatBudget(budget), pendingPumpTarget = pumpTarget ?? -1,
            models = entries.Select(e => e.data.Copy()).ToList(),
            events = events.Select(e => e.Copy()).ToList(), eventHistory = history.Select(e => e.Copy()).ToList()
        };

        public void Restore(EnvironmentState snapshot)
        {
            CheckIdle();
            if (snapshot == null || snapshot.version != 1 || snapshot.startTick != Clock.StartTick || snapshot.currentTick < snapshot.startTick ||
                snapshot.shortStep <= 0 || snapshot.longStep <= 0 || snapshot.nextEventId <= 0 ||
                !(snapshot.rate > 0 && snapshot.rate <= 1000000) || snapshot.models == null || snapshot.events == null || snapshot.eventHistory == null ||
                (snapshot.pendingPumpTarget != -1 && snapshot.pendingPumpTarget < snapshot.currentTick) ||
                !SimulationClock.TryParseBudget(snapshot.pendingBudget, out var pending) || pending < 0)
                throw new ArgumentException("Invalid or incompatible simulation snapshot.", nameof(snapshot));
            ValidateMode(snapshot.mode);
            if (snapshot.models.Count != entries.Count) throw new ArgumentException("Registered model IDs do not match snapshot.");
            var models = new Dictionary<string, ModelState>(StringComparer.Ordinal);
            foreach (var m in snapshot.models)
            {
                if (m == null || string.IsNullOrEmpty(m.id) || m.lastTick < snapshot.startTick || m.lastTick > snapshot.currentTick ||
                    m.nextTick < snapshot.currentTick || m.nextTick <= m.lastTick || m.shortPeriod <= 0 || m.longPeriod < 0 || models.ContainsKey(m.id))
                    throw new ArgumentException("Invalid model snapshot.");
                models.Add(m.id, m);
            }
            if (entries.Any(e => !models.TryGetValue(e.data.id, out var m) || e.data.shortPeriod != m.shortPeriod || e.data.longPeriod != m.longPeriod))
                throw new ArgumentException("Registered model IDs or periods do not match snapshot.");
            var seen = new HashSet<long>();
            foreach (var item in snapshot.events)
            {
                if (!ValidEvent(item) || item.tick < snapshot.currentTick || !seen.Add(item.id)) throw new ArgumentException("Invalid pending event.");
            }
            foreach (var record in snapshot.eventHistory)
            {
                if (record == null || !ValidEvent(record.item) || !seen.Add(record.item.id) || record.recordedAt < snapshot.startTick ||
                    record.recordedAt > snapshot.currentTick || (record.status != "Triggered" && record.status != "Cancelled")) throw new ArgumentException("Invalid event history.");
            }
            bool ValidEvent(SimulationEvent item) => item != null && item.id > 0 && item.id < snapshot.nextEventId &&
                !string.IsNullOrWhiteSpace(item.kind) && (string.IsNullOrEmpty(item.target) || models.ContainsKey(item.target));

            foreach (var e in entries) e.data = models[e.data.id].Copy();
            events.Clear();
            foreach (var item in snapshot.events) events.Add(item.Copy());
            history.Clear();
            history.AddRange(snapshot.eventHistory.Select(e => e.Copy()));
            Seed = snapshot.seed;
            ShortStep = snapshot.shortStep;
            LongStep = snapshot.longStep;
            nextEventId = snapshot.nextEventId;
            Mode = snapshot.mode;
            budget = pending;
            pumpTarget = snapshot.pendingPumpTarget == -1 ? (long?)null : snapshot.pendingPumpTarget;
            Clock.Restore(snapshot.currentTick, snapshot.rate, snapshot.paused);
            ++Revision;
        }

        private long Quantum => Mode == SimulationMode.ShortTerm ? ShortStep : LongStep;
        private long Period(Entry e) => Mode == SimulationMode.LongTerm && (e.model is IAdvanceModel || e.model is IEvaluateModel) && e.data.longPeriod > 0
            ? e.data.longPeriod : e.data.shortPeriod;
        private static long NextAfter(long tick, long period) => tick > long.MaxValue - period ? long.MaxValue : tick + period;
        private static double Seconds(long ticks) => ticks / (double)SimulationClock.TicksPerSecond;
        private static long PositiveTicks(double seconds)
        {
            long ticks = SimulationClock.SecondsToTicks(seconds);
            if (ticks < 1) throw new ArgumentOutOfRangeException(nameof(seconds), "A period must be at least one microsecond.");
            return ticks;
        }
        private static void CheckSliceLimit(int count) { if (count <= 0) throw new ArgumentOutOfRangeException(nameof(count)); }
        private static void ValidateMode(SimulationMode mode) { if (mode != SimulationMode.ShortTerm && mode != SimulationMode.LongTerm) throw new ArgumentOutOfRangeException(nameof(mode)); }
        private void CheckIdle() { if (executing) throw new InvalidOperationException("Models must return results, not mutate the scheduler from a callback."); }
        private T RunReadOnly<T>(Func<T> action) { CheckIdle(); executing = true; try { return action(); } finally { executing = false; } }

        private bool RunTowards(long target, bool flushAtTarget, ref int remaining)
        {
            while (true)
            {
                long now = Clock.CurrentTick;
                var item = events.Min;
                if (item != null && item.tick == now)
                {
                    if (remaining == 0) return false;
                    --remaining;
                    Dispatch(item);
                    continue;
                }
                if (now == target)
                {
                    if (flushAtTarget) ApplyUpdates(now, true);
                    return true;
                }
                if (remaining == 0) return false;
                --remaining;
                long next = Math.Min(target, NextAfter(now, Quantum));
                if (item != null) next = Math.Min(next, item.tick);
                foreach (var e in entries) next = Math.Min(next, e.data.nextTick);
                ApplyUpdates(next, (item != null && item.tick == next) || (flushAtTarget && next == target));
                Clock.CurrentTick = next;
            }
        }

        private void ApplyUpdates(long tick, bool barrier)
        {
            var due = entries.Where(e => e.data.lastTick < tick && (barrier || e.data.nextTick == tick)).ToArray();
            if (due.Length == 0) return;
            var view = entries.ToDictionary(e => e.data.id, e => e.data.state, StringComparer.Ordinal);
            var results = RunReadOnly(() => due.Select(e => Calculate(e, tick, view)).ToArray());
            for (int i = 0; i < due.Length; ++i)
            {
                var d = due[i].data;
                d.state = results[i];
                d.lastTick = tick;
                if (d.nextTick == tick) d.nextTick = NextAfter(tick, Period(due[i]));
            }
            ++Revision;
        }

        private string Calculate(Entry e, long tick, IReadOnlyDictionary<string, string> view)
        {
            var context = new ModelContext(e.data.state, Seed, view);
            double t = Seconds(e.data.lastTick), dt = Seconds(tick - e.data.lastTick);
            if (Mode == SimulationMode.LongTerm && e.model is IAdvanceModel advanced) return advanced.Advance(context, t, dt);
            if (e.model is IEvaluateModel evaluate) return evaluate.Evaluate(context, Seconds(tick));
            if (e.model is IStepModel step) return step.Step(context, t, dt);
            return e.data.state;
        }

        private void Dispatch(SimulationEvent item)
        {
            ApplyUpdates(Clock.CurrentTick, true);
            var recipients = entries.Where(e => e.model is IEventModel && (string.IsNullOrEmpty(item.target) || item.target == e.data.id)).ToArray();
            var view = entries.ToDictionary(e => e.data.id, e => e.data.state, StringComparer.Ordinal);
            var results = RunReadOnly(() => recipients.Select(e => ((IEventModel)e.model).OnEvent(new ModelContext(e.data.state, Seed, view), item.Copy())).ToArray());
            for (int i = 0; i < recipients.Length; ++i) recipients[i].data.state = results[i];
            events.Remove(item);
            Record(item, "Triggered");
            ++Revision;
            if (item.switchToShortTerm) ChangeModeInternal(SimulationMode.ShortTerm);
        }

        private void Record(SimulationEvent item, string status) => history.Add(new EventRecord { item = item.Copy(), status = status, recordedAt = Clock.CurrentTick });
        private void ChangeModeInternal(SimulationMode newMode)
        {
            if (newMode == Mode) return;
            var previous = entries.Select(Period).ToArray();
            Mode = newMode;
            for (int i = 0; i < entries.Count; ++i)
            {
                long interval = Period(entries[i]);
                if (interval != previous[i]) entries[i].data.nextTick = NextAfter(Clock.CurrentTick, interval);
            }
        }
    }
}
