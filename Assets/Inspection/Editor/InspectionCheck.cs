using System;
using UnityEditor;
using UnityEngine;

namespace Yuetu.Inspection
{
    public static class InspectionCheck
    {
        [MenuItem("Tools/Inspection/Check vehicle")]
        public static void Run()
        {
            var prefab = AssetDatabase.LoadAssetAtPath<GameObject>("Assets/Inspection/InspectionVehicle.prefab");
            var instance = UnityEngine.Object.Instantiate(prefab);
            try
            {
                var car = instance.GetComponent<InspectionVehicle>();
                Require(car.front && car.left && car.right && car.transform.Find("VisualRoot"), "Mounts");
                Require(Vector3.Dot(car.left.forward, Vector3.left) > .999f &&
                        Vector3.Dot(car.right.forward, Vector3.right) > .999f &&
                        Vector3.Dot(car.front.forward, Vector3.forward) > .999f, "Camera directions");
                var start = new Vector3(1, 0, 3);
                car.Begin(start, start + 8 * Vector3.right, 2);
                var heading = car.transform.rotation;
                car.Advance(2);
                car.Stop();
                car.Advance(60);
                Require(car.transform.position == start + 4 * Vector3.right, "Stop");
                car.Resume();
                car.Advance(3);
                Require(car.State.Direction == -1 && car.transform.position == start + 6 * Vector3.right &&
                        car.transform.rotation == heading, "Reverse");
                car.Advance(3);
                Require(car.State.Finished && car.transform.position == start &&
                        car.transform.rotation == heading, "Return");
                Debug.Log("Inspection vehicle checks passed");
            }
            finally { UnityEngine.Object.DestroyImmediate(instance); }
        }

        static void Require(bool ok, string step)
        {
            if (!ok) throw new InvalidOperationException("Vehicle check failed: " + step);
        }
    }
}
