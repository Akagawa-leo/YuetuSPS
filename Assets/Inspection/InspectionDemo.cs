using System;
using UnityEngine;

namespace Yuetu.Inspection
{
    public sealed class InspectionDemo : MonoBehaviour
    {
        public InspectionVehicle prefab;
        InspectionVehicle car;
        ComparisonPanel panel;
        Camera overview;
        bool tested;
        float wait;

        void Start()
        {
            car = Instantiate(prefab);
            car.Begin(Vector3.zero, Vector3.forward * 8, 2);
            var light = new GameObject("Sun").AddComponent<Light>();
            light.type = LightType.Directional;
            light.transform.rotation = Quaternion.Euler(45, -40, 0);
            overview = new GameObject("Overview").AddComponent<Camera>();
            overview.transform.position = new Vector3(6, 5, 1);
            overview.transform.LookAt(new Vector3(0, 0, 4));
            overview.clearFlags = CameraClearFlags.SolidColor;
            overview.backgroundColor = new Color(.08f,.12f,.18f);
            overview.orthographic = true;
            overview.orthographicSize = 3.5f;
            Block(new Vector3(0,-.06f,4), new Vector3(3,.1f,10), Color.gray);
            for (int z = 0; z <= 8; z++)
                Block(new Vector3(1,0,z), new Vector3(.6f,.02f,.06f), Color.yellow);
            var visual = car.transform.Find("VisualRoot");
            if (visual.childCount == 0)
            {
                Block(new Vector3(0,.26f,0), new Vector3(.58f,.24f,.86f),
                    new Color(1,.55f,.05f)).transform.SetParent(visual);
                Block(new Vector3(0,.44f,.3f), new Vector3(.42f,.14f,.2f),
                    Color.white).transform.SetParent(visual);
                foreach (int x in new[] {-1, 1})
                    foreach (int z in new[] {-1, 1})
                    {
                        var wheel = GameObject.CreatePrimitive(PrimitiveType.Cylinder);
                        wheel.transform.SetParent(visual);
                        wheel.transform.localPosition = new Vector3(.3f*x,.13f,.26f*z);
                        wheel.transform.localRotation = Quaternion.Euler(0,0,90);
                        wheel.transform.localScale = new Vector3(.26f,.05f,.26f);
                        wheel.GetComponent<Renderer>().material.color = Color.black;
                    }
            }

            WriteSample();
            panel = gameObject.AddComponent<ComparisonPanel>();
            panel.visible = false;
        }

        static GameObject Block(Vector3 position, Vector3 size, Color color)
        {
            var block = GameObject.CreatePrimitive(PrimitiveType.Cube);
            block.transform.position = position;
            block.transform.localScale = size;
            block.GetComponent<Renderer>().material.color = color;
            return block;
        }

        void WriteSample()
        {
            var store = ComparisonPanel.Open("demo");
            var previous = RenderTexture.active;
            var target = RenderTexture.GetTemporary(640, 360, 24);
            var photo = new Texture2D(640, 360, TextureFormat.RGB24, false);
            try
            {
                overview.targetTexture = target;
                for (int day = 2; day <= 3; ++day)
                {
                    car.transform.position = Vector3.forward * (day - 2);
                    overview.Render();
                    RenderTexture.active = target;
                    photo.ReadPixels(new Rect(0,0,640,360),0,0);
                    photo.Apply();
                    store.Save(new Observation {
                        id = "day" + day, day = "2026-01-0" + day, task = "T" + day,
                        frame = "F" + day, camera = "overview", category = "接口样例",
                        source = Source.Sample, coverage = "route", lengthMm = 10 * day,
                        capturedSec = (day - 1) * 86400, stoppedSec = 2,
                        decision = day == 2 ? Decision.New : Decision.Matched, archive = "A-day2"
                    }, photo.EncodeToPNG());
                }
                Report.Export(store, new Opportunity[0]);
                Debug.Log(store.Root);
            }
            finally
            {
                car.transform.position = Vector3.zero;
                overview.targetTexture = null;
                RenderTexture.active = previous;
                RenderTexture.ReleaseTemporary(target);
                Destroy(photo);
            }
        }

        void Update()
        {
            // Only the independent scene supplies a substitute clock.
            float dt = Time.deltaTime;
            if (!tested && car.State.Position + dt * 2 >= 4)
            {
                float toStop = (float)((4 - car.State.Position) / 2);
                car.Advance(Math.Max(0, toStop));
                dt -= toStop;
                car.Stop();
                tested = true;
                wait = 2;
            }
            if (wait > 0)
            {
                wait -= dt;
                if (wait > 0) return;
                dt = -wait;
                car.Resume();
            }
            car.Advance(dt);
        }

        void OnGUI()
        {
            if (!car || !panel) return;
            var t = car.State;
            GUI.Label(new Rect(12, 8, 560, 28), string.Format("{0}    位置 {1:F2} m    累计 {2:F2} m",
                t.Finished ? "已返回" : t.Stopped ? "停车" : t.ReachedEnd ? "倒车" : "去程", t.Position, t.Travelled));
            if (GUI.Button(new Rect(12, 38, 140, 32), "双日期对比")) panel.visible = !panel.visible;
            if (GUI.Button(new Rect(164, 38, 100, 32), "重新运行"))
            {
                tested = false;
                wait = 0;
                car.Begin(Vector3.zero, Vector3.forward * 8, 2);
            }
        }
    }
}
