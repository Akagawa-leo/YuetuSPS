using UnityEngine;

namespace Yuetu.Inspection
{
    public sealed class InspectionVehicle : MonoBehaviour
    {
        public Transform front, left, right;
        public Trip State { get; private set; }
        private Vector3 origin, axis;

        public void Begin(Vector3 start, Vector3 end, float metresPerSecond)
        {
            State = new Trip(Vector3.Distance(start, end), metresPerSecond);
            origin = start;
            axis = (end - start).normalized;
            transform.SetPositionAndRotation(origin, Quaternion.LookRotation(axis));
        }

        public void Stop() { State.Stop(); }
        public void Resume() { State.Resume(); }

        // The simulation clock supplies elapsed seconds, including zero when paused.
        public void Advance(double simulationSeconds)
        {
            State.Advance(simulationSeconds);
            transform.position = origin + axis * (float)State.Position;
        }
    }
}
