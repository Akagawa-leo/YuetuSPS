using System;
using System.Collections.Generic;

namespace Yuetu.SimulationTime
{
    // Models are stateless functions: put all mutable model data in State and return new state.
    public interface IEnvironmentModel
    {
        string InitialState(int seed);
    }
    public interface IStepModel : IEnvironmentModel
    {
        string Step(ModelContext context, double t, double dt);
    }
    public interface IAdvanceModel : IEnvironmentModel
    {
        string Advance(ModelContext context, double t, double duration);
    }
    public interface IEvaluateModel : IEnvironmentModel
    {
        string Evaluate(ModelContext context, double t);
    }
    public interface IEventModel : IEnvironmentModel
    {
        string OnEvent(ModelContext context, SimulationEvent item);
    }

    public sealed class ModelContext
    {
        private readonly IReadOnlyDictionary<string, string> states;
        public string State { get; }
        public int Seed { get; }
        internal ModelContext(string state, int seed, IReadOnlyDictionary<string, string> states)
        { State = state; Seed = seed; this.states = states; }

        public string Read(string modelId) => states.TryGetValue(modelId, out var value) ? value : null;
    }

    [Serializable]
    public sealed class SimulationEvent
    {
        public long id, tick;
        public string kind, target, payload;
        public bool switchToShortTerm;
        public double TimeSeconds => tick / (double)SimulationClock.TicksPerSecond;
        internal SimulationEvent Copy() => (SimulationEvent)MemberwiseClone();
    }

    [Serializable]
    public sealed class ModelState
    {
        public string id, state;
        public long lastTick, nextTick, shortPeriod, longPeriod;
        internal ModelState Copy() => (ModelState)MemberwiseClone();
    }

    [Serializable]
    public sealed class EventRecord
    {
        public SimulationEvent item;
        public string status;
        public long recordedAt;
        internal EventRecord Copy() => new EventRecord { item = item.Copy(), status = status, recordedAt = recordedAt };
    }

    [Serializable]
    public sealed class EnvironmentState
    {
        public int version = 1, seed;
        public long startTick, currentTick, shortStep, longStep, nextEventId;
        public long pendingPumpTarget = -1;
        public double rate;
        public bool paused;
        public SimulationMode mode;
        public string pendingBudget;
        public List<ModelState> models = new List<ModelState>();
        public List<SimulationEvent> events = new List<SimulationEvent>();
        public List<EventRecord> eventHistory = new List<EventRecord>();
    }
}
