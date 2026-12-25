using System;
using System.Globalization;
using System.Linq;
using NUnit.Framework;
using UnityEngine;
using Yuetu.SimulationTime;
using SimulationMode = Yuetu.SimulationTime.SimulationMode;

public sealed class SimulationTimelineTests
{
    // Synthetic counters only. They do not represent tunnel physics.
    private class Counter : IStepModel, IEventModel
    {
        public virtual string InitialState(int seed) => "0";
        public virtual string Step(ModelContext context, double t, double dt) => Add(context.State, SimulationClock.SecondsToTicks(dt));
        public string OnEvent(ModelContext context, SimulationEvent item) => Add(context.State, long.Parse(item.payload, CultureInfo.InvariantCulture));
        protected static string Add(string text, long by) => (long.Parse(text, CultureInfo.InvariantCulture) + by).ToString(CultureInfo.InvariantCulture);
    }
    private sealed class LongCounter : Counter, IAdvanceModel
    {
        public string Advance(ModelContext context, double t, double duration) => Step(context, t, duration);
    }
    private sealed class Observes : IEvaluateModel
    {
        private readonly string other;
        public Observes(string other) { this.other = other; }
        public string InitialState(int seed) => "initial";
        public string Evaluate(ModelContext snapshot, double t) => snapshot.Read(other);
    }
    private sealed class SeededCounter : IStepModel
    {
        public string InitialState(int seed) => (unchecked((uint)seed) | 1u).ToString(CultureInfo.InvariantCulture);
        public string Step(ModelContext context, double t, double dt)
        {
            uint state = uint.Parse(context.State, CultureInfo.InvariantCulture);
            state ^= state << 13; state ^= state >> 17; state ^= state << 5;
            return state.ToString(CultureInfo.InvariantCulture);
        }
    }

    [TestCase(30)]
    [TestCase(60)]
    [TestCase(144)]
    public void FramesPauseResumeRateAndResetAreDeterministic(int fps)
    {
        var s = new SimulationScheduler(start: 5, shortStep: 0.05);
        s.Register("counter", new Counter(), 0.1);
        s.Pump(1);
        Assert.AreEqual(5_000_000, s.Clock.CurrentTick);
        s.Clock.Resume();
        s.Clock.SetRate(2);
        for (int i = 0; i < fps; ++i) s.Pump(1d / fps);
        Assert.AreEqual(7_000_000, s.Clock.CurrentTick);
        Assert.AreEqual("2000000", s.Read("counter").state);
        s.Clock.Pause(); s.Pump(10);
        Assert.AreEqual(7_000_000, s.Clock.CurrentTick);
        s.Clock.Resume(); s.Pump(.5);
        Assert.AreEqual(8_000_000, s.Clock.CurrentTick);
        s.Reset();
        Assert.AreEqual(5_000_000, s.Clock.CurrentTick);
        Assert.IsTrue(s.Clock.Paused);
        Assert.AreEqual(1, s.Clock.Rate);
        Assert.AreEqual("0", s.Read("counter").state);
    }

    [Test]
    public void SeparateDeadlinesAndSameTimeUpdatesReadOneSnapshot()
    {
        var s = new SimulationScheduler(shortStep: .05);
        s.Register("fast", new Counter(), .25);
        s.Register("slow", new Observes("fast"), .5);
        s.Clock.Resume(); s.Pump(.5);
        Assert.AreEqual("250000", s.Read("slow").state); // Reads before fast's .5-second result is committed.
        Assert.AreEqual("500000", s.Read("fast").state);
        Assert.AreEqual(750_000, s.Read("fast").nextTick);
        Assert.AreEqual(1_000_000, s.Read("slow").nextTick);
    }

    [Test]
    public void LongModeUsesFallbackAndProcessesEventsInTimeAndRegistrationOrder()
    {
        var s = new SimulationScheduler(longStep: 30);
        s.Register("aggregate", new LongCounter(), .1, 10);
        s.Register("fallback", new Counter(), .25, 60); // Must not skip its .25-second deadlines.
        s.AdvanceTo(.1);
        s.ChangeMode(SimulationMode.LongTerm);
        Assert.AreEqual(100_000, s.Clock.CurrentTick);
        Assert.AreEqual("100000", s.Read("fallback").state);
        Assert.AreEqual(250_000, s.Read("fallback").nextTick);
        long first = s.Schedule(4.25, "first", null, "10");
        long second = s.Schedule(4.25, "refine", "aggregate", "20", true);
        long cancelled = s.Schedule(2, "cancelled", null, "100");
        Assert.IsTrue(s.Cancel(cancelled));
        Assert.IsFalse(s.Cancel(cancelled));
        s.AdvanceTo(8.37);
        Assert.AreEqual(SimulationMode.ShortTerm, s.Mode);
        Assert.AreEqual("8370030", s.Read("aggregate").state);
        Assert.AreEqual("8370010", s.Read("fallback").state);
        Assert.AreEqual(8_370_000, s.Read("fallback").lastTick);
        var triggered = s.Capture().eventHistory.Where(x => x.status == "Triggered").ToArray();
        CollectionAssert.AreEqual(new[] { first, second }, triggered.Select(x => x.item.id));
        Assert.IsTrue(triggered.All(x => x.recordedAt == 4_250_000));
    }

    [Test]
    public void SnapshotRestoresSeedsModelMemoryEventsAndPendingFrameBudget()
    {
        SimulationScheduler Setup(int seed)
        {
            var s = new SimulationScheduler(shortStep: .1, seed: seed);
            s.Register("random-demo", new SeededCounter(), .1);
            s.Register("counter", new Counter(), .1);
            return s;
        }
        var a = Setup(42);
        a.Schedule(.25, "future", "counter", "17");
        a.Clock.Resume();
        a.Pump(.19);
        var b = Setup(1);
        b.Restore(JsonUtility.FromJson<EnvironmentState>(JsonUtility.ToJson(a.Capture())));
        Assert.AreEqual(42, b.Seed);
        a.Pump(.22); b.Pump(.22);
        Assert.AreEqual(400_000, b.Clock.CurrentTick);
        Assert.AreEqual(a.Read("random-demo").state, b.Read("random-demo").state);
        Assert.AreEqual(a.Read("counter").state, b.Read("counter").state);
        Assert.AreEqual(1, b.Capture().eventHistory.Count);
        Assert.Throws<ArgumentOutOfRangeException>(() => b.AdvanceTo(.1));
    }

    [Test]
    public void DueNowEventsFireWithoutWaitingForWallClockQuantum()
    {
        var s = new SimulationScheduler(start: 10);
        s.Register("counter", new Counter(), 0.1);
        s.Schedule(10, "now", "counter", "2");
        s.Pump(0);
        Assert.AreEqual("0", s.Read("counter").state);
        s.Clock.Resume();
        s.Pump(0);
        Assert.AreEqual("2", s.Read("counter").state);
        Assert.AreEqual(10_000_000, s.Clock.CurrentTick);
        Assert.AreEqual(1, s.Capture().eventHistory.Count);
    }

    [Test]
    public void SliceBudgetResumeDoesNotSkipEventsOrRecomputeIntervals()
    {
        var s = new SimulationScheduler(shortStep: .1);
        s.Register("counter", new Counter(), .03);
        s.Schedule(.045, "marker", "counter", "1");
        s.Clock.Resume();
        s.Pump(.1, 1);
        Assert.AreEqual(30_000, s.Clock.CurrentTick);
        var restored = new SimulationScheduler(shortStep: .1);
        restored.Register("counter", new Counter(), .03);
        restored.Restore(JsonUtility.FromJson<EnvironmentState>(JsonUtility.ToJson(s.Capture())));
        restored.Pump(0);
        Assert.AreEqual(100_000, restored.Clock.CurrentTick);
        Assert.AreEqual("90001", restored.Read("counter").state);
        Assert.IsFalse(restored.AdvanceTowards(.2, 1));
        restored.AdvanceTo(.2);
        Assert.AreEqual("200001", restored.Read("counter").state);
        Assert.AreEqual(1, restored.Capture().eventHistory.Count);
    }
}
