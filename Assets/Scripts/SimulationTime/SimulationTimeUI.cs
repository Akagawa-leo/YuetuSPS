using System;
using System.Globalization;
using System.IO;
using UnityEngine;
using UnityEngine.SceneManagement;

namespace Yuetu.SimulationTime
{
    // The Unity adapter presents time and exposes committed state. The time module does not own scene objects.
    public sealed class SimulationTimeUI : MonoBehaviour
    {
        public static SimulationTimeUI Active { get; private set; }
        public SimulationScheduler Scheduler { get; private set; }
        public event Action<EnvironmentState> StateApplied;
        private double? target;
        private string rate = "1", goal = "60", status = "";
        private bool expanded;
        public bool ControlsExpanded => expanded;
        private Vector2 controlsScroll;
        private bool faulted;
        private double previousWallTime;
        private CrackHistoryView crackHistory;
        private string SavePath => Path.Combine(Application.persistentDataPath, "simulation-timeline.json");

        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.AfterSceneLoad)]
        private static void Install()
        {
            if (SceneManager.GetActiveScene().name == "SampleScene" && !Active)
                new GameObject("Simulation Time").AddComponent<SimulationTimeUI>();
        }

        private void Awake()
        {
            if (Active && Active != this) { Destroy(gameObject); return; }
            Active = this;
            Scheduler = new SimulationScheduler();
            crackHistory = CrackHistoryView.Create(transform);
            previousWallTime = Time.realtimeSinceStartupAsDouble;
        }

        private void OnDestroy() { if (Active == this) Active = null; }

        private void Update()
        {
            double now = Time.realtimeSinceStartupAsDouble;
            double wallDelta = Math.Max(0, now - previousWallTime);
            previousWallTime = now;
            if (Scheduler == null || faulted) return;
            long before = Scheduler.Clock.CurrentTick, revision = Scheduler.Revision;
            Try(() => {
                if (target.HasValue)
                {
                    if (Scheduler.AdvanceTowards(target.Value, 512)) { target = null; status = "Target reached"; }
                }
                else Scheduler.Pump(wallDelta);
                if (before != Scheduler.Clock.CurrentTick || revision != Scheduler.Revision) Publish();
                crackHistory.RenderAt(Scheduler.Clock.ElapsedSeconds);
            });
        }

        // Deliberate one-button demo: restart the clock, start the real solver and move the trolley to a side view.
        public void PlaySample(double pressure)
        {
            if (Array.IndexOf(CrackHistoryView.SamplePressures, pressure) < 0)
                throw new ArgumentOutOfRangeException(nameof(pressure));
            crackHistory.ConfigureSample(pressure);
            Scheduler.Reset();
            Scheduler.Clock.SetRate(2);
            rate = "2";
            goal = CrackHistoryView.SampleDuration.ToString(CultureInfo.InvariantCulture);
            target = null;
            faulted = false;
            crackHistory.RenderAt(0);
            Publish();
            Scheduler.Clock.Resume();
        }

        public string SaveStateJson() => JsonUtility.ToJson(Scheduler.Capture(), true);
        public void RestoreStateJson(string json)
        {
            Scheduler.Restore(JsonUtility.FromJson<EnvironmentState>(json));
            rate = Scheduler.Clock.Rate.ToString(CultureInfo.InvariantCulture);
            target = null;
            faulted = false;
            crackHistory.FollowClock(Scheduler.Clock.ElapsedSeconds);
            Publish();
        }

        // Optional adapters subscribe here and then call the existing SimulationRuntime parameter setters.
        private void Publish() => StateApplied?.Invoke(Scheduler.Capture());

        private void OnGUI()
        {
            if (Scheduler == null) return;
            // Small bottom-left panel: the collapsed pill does not cover the main top-left controls.
            float width = expanded ? Mathf.Min(420, Screen.width - 16) : 96;
            float height = expanded ? Mathf.Min(300, Screen.height - 16) : 27;
            GUILayout.BeginArea(new Rect(8, Screen.height - height - 8, width, height), GUI.skin.box);
            bool showControls = expanded;
            if (GUILayout.Button(showControls ? "Time ▾" : "Time ▸")) expanded = !expanded;
            if (showControls)
            {
                controlsScroll = GUILayout.BeginScrollView(controlsScroll);
                GUILayout.BeginHorizontal();
                for (int i = 0; i < CrackHistoryView.SamplePressures.Length; ++i)
                {
                    double choice = CrackHistoryView.SamplePressures[i];
                    if (GUILayout.Button($"{choice:0.00} MPa")) Try(() => PlaySample(choice));
                }
                GUILayout.EndHorizontal();
                var clock = Scheduler.Clock;
                string running = target.HasValue ? "Advancing to target" : clock.Paused ? "Paused" : "Running";
                GUILayout.Label($"t = {clock.ElapsedSeconds:0.000} s | {running} | {clock.Rate:0.###}x");
                GUILayout.BeginHorizontal();
                if (GUILayout.Button(target.HasValue ? "Stop" : clock.Paused ? "Continue" : "Pause"))
                    Try(() => { if (target.HasValue) { target = null; clock.Pause(); } else if (clock.Paused) clock.Resume(); else clock.Pause(); });
                if (GUILayout.Button("Reset")) Try(() => { Scheduler.Reset(); target = null; rate = "1"; crackHistory.FollowClock(Scheduler.Clock.ElapsedSeconds); Publish(); });
                if (GUILayout.Button(Scheduler.Mode == SimulationMode.ShortTerm ? "Short term" : "Long term"))
                    Try(() => { Scheduler.ChangeMode(Scheduler.Mode == SimulationMode.ShortTerm ? SimulationMode.LongTerm : SimulationMode.ShortTerm); Publish(); });
                GUILayout.EndHorizontal();
                GUILayout.BeginHorizontal();
                rate = GUILayout.TextField(rate);
                if (GUILayout.Button("Set rate", GUILayout.Width(100))) Try(() => clock.SetRate(Number(rate)));
                GUILayout.EndHorizontal();
                GUILayout.BeginHorizontal();
                goal = GUILayout.TextField(goal);
                if (GUILayout.Button("Advance to (s)", GUILayout.Width(120))) Try(() => {
                    double value = Number(goal);
                    if (SimulationClock.SecondsToTicks(value) < clock.CurrentTick) throw new ArgumentException("Target must be in the future.");
                    clock.Pause(); target = value;
                });
                GUILayout.EndHorizontal();
                GUILayout.BeginHorizontal();
                if (GUILayout.Button("Save snapshot")) Try(() => { File.WriteAllText(SavePath, SaveStateJson()); status = "Snapshot written"; });
                if (GUILayout.Button("Load snapshot")) Try(() => { RestoreStateJson(File.ReadAllText(SavePath)); status = "Snapshot loaded"; });
                GUILayout.EndHorizontal();
                GUILayout.Label(status);
                crackHistory.DrawControls(clock.ElapsedSeconds);
                GUILayout.EndScrollView();
            }
            GUILayout.EndArea();
        }

        private static double Number(string value)
        {
            if (!double.TryParse(value, NumberStyles.Float, CultureInfo.InvariantCulture, out var parsed)) throw new FormatException("Enter a decimal number, e.g. 2.5.");
            return parsed;
        }

        private void Try(Action action)
        {
            try { action(); faulted = false; }
            catch (Exception ex)
            {
                status = ex.Message;
                target = null;
                Scheduler.Clock.Pause();
                faulted = true;
            }
        }
    }
}
