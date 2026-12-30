using System;
using System.IO;
using System.Threading;
using System.Threading.Tasks;
using UnityEngine;

namespace Yuetu.Inspection
{
    // Plain owner object. Only Tick and Play touch Unity audio; drawing never starts a process.
    internal sealed class AssessmentPresenter
    {
        const int Size = 128;
        Texture2D atlas;
        AudioSource speaker;
        float[] samples;
        CancellationTokenSource cancel;
        Task<float[]> synthesis;
        bool queued;
        string status = "";
        string script = "";
        public bool Automatic = true;

        public void Show(AssessmentResult result, string category)
        {
            Clear();
            script = AssessmentSpeech.Script(result, category);
            queued = Automatic && script.Length > 0;
        }

        public void Clear()
        {
            Stop();
            if (speaker)
            {
                if (speaker.clip) UnityEngine.Object.Destroy(speaker.clip);
                UnityEngine.Object.Destroy(speaker.gameObject);
            }
            speaker = null;
            samples = null;
            script = status = "";
        }

        void Stop()
        {
            queued = false;
            if (cancel != null)
            {
                cancel.Cancel();
                cancel.Dispose();
                cancel = null;
            }
            synthesis = null;
            if (speaker) speaker.Stop();
        }

        void Play(Transform parent)
        {
            if (!speaker)
            {
                var host = new GameObject("研判语音");
                host.transform.SetParent(parent, false);
                if (!UnityEngine.Object.FindFirstObjectByType<AudioListener>())
                    host.AddComponent<AudioListener>();
                speaker = host.AddComponent<AudioSource>();
                speaker.playOnAwake = false;
                speaker.spatialBlend = 0;
                speaker.ignoreListenerPause = true;
            }
            if (!speaker.clip)
            {
                speaker.clip = AudioClip.Create("研判汇报", samples.Length, 1, AssessmentSpeech.Rate, false);
                speaker.clip.SetData(samples, 0);
            }
            speaker.Play();
            status = "";
        }

        public void Tick(Transform parent)
        {
            if (Application.isBatchMode || !Application.isPlaying || script.Length == 0) return;
            if (!atlas) atlas = Resources.Load<Texture2D>("AssessmentPresenter");
            if (queued)
            {
                queued = false;
                if (samples != null) { Play(parent); return; }
                if (Application.platform != RuntimePlatform.WindowsEditor &&
                    Application.platform != RuntimePlatform.WindowsPlayer)
                {
                    status = "语音合成需要 Windows 中文语音包";
                    return;
                }
                string project = Path.GetFullPath(Path.Combine(Application.dataPath, ".."));
                string text = script;
                cancel = new CancellationTokenSource();
                CancellationToken token = cancel.Token;
                synthesis = Task.Run(() => AssessmentSpeech.Synthesize(project, text, token), token);
                synthesis.ContinueWith(t => { var ignored = t.Exception; }, TaskContinuationOptions.OnlyOnFaulted);
                status = "正在合成中文语音…";
            }
            if (synthesis == null || !synthesis.IsCompleted) return;
            var finished = synthesis;
            synthesis = null;
            cancel.Dispose();
            cancel = null;
            if (finished.IsFaulted || finished.IsCanceled)
            {
                status = "语音不可用，请检查 Windows 中文语音包及脚本权限";
                return;
            }
            samples = finished.Result;
            Play(parent);
        }

        public void Draw(GUIStyle label)
        {
            if (script.Length == 0) return;
            bool speaking = speaker && speaker.isPlaying;
            bool busy = speaking || synthesis != null || queued;
            GUILayout.BeginHorizontal(GUI.skin.box);
            if (atlas)
            {
                Rect portrait = GUILayoutUtility.GetRect(Size, Size, GUILayout.Width(Size), GUILayout.Height(Size));
                int mouth = speaking ? AssessmentSpeech.Mouth(samples, speaker.timeSamples) : 0;
                float eyes = (Time.unscaledTime % 3.81f) < .13f ? 0 : .5f;
                GUI.DrawTextureWithTexCoords(portrait, atlas, new Rect(mouth * .25f, eyes, .25f, .5f));
            }
            GUILayout.BeginVertical();
            GUILayout.BeginHorizontal();
            GUILayout.Label("巡检讲解员    " + (speaking ? "正在播报" : status), label);
            if (GUILayout.Button(busy ? "停止播报" : "语音播报", GUILayout.Width(92)))
            {
                if (busy) { Stop(); status = "已停止"; }
                else queued = true;
            }
            GUILayout.EndHorizontal();
            GUILayout.Label(script, label);
            if (speaking)
            {
                Rect bar = GUILayoutUtility.GetRect(1, 3, GUILayout.ExpandWidth(true));
                bar.width *= (float)speaker.timeSamples / samples.Length;
                Color old = GUI.color;
                GUI.color = new Color(.21f,.81f,.76f);
                GUI.DrawTexture(bar, Texture2D.whiteTexture);
                GUI.color = old;
            }
            GUILayout.EndVertical();
            GUILayout.EndHorizontal();
        }
    }
}
