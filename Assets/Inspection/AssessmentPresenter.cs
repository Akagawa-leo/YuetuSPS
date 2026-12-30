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
        bool atlasChecked, hasRenderer, hasVoices;
        string voice = AssessmentSpeech.PreferredVoice();
        AudioSource speaker;
        AudioListener temporaryListener;
        AssessmentSpeech.Recording recording;
        CancellationTokenSource cancel;
        Task<AssessmentSpeech.Recording> synthesis;
        bool queued, browser;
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
            temporaryListener = null;
            if (atlas) UnityEngine.Object.Destroy(atlas);
            atlas = null;
            atlasChecked = hasRenderer = hasVoices = false;
            recording = null;
            script = status = "";
        }

        static Texture2D LoadPatrolAvatar(string project)
        {
            byte[] png = AssessmentSpeech.ReadPatrolAtlas(project);
            if (png == null) return null;
            Texture2D image = null;
            try
            {
                image = new Texture2D(2, 2, TextureFormat.RGBA32, false) { wrapMode = TextureWrapMode.Clamp };
                if (image.LoadImage(png, true) && image.width == 1280 && image.height == 640)
                    return image;
            }
            catch (Exception e) when (e is UnityException || e is ArgumentException)
            {
                Debug.LogWarning("巡检员图集不可用，保留文字和语音汇报。");
            }
            if (image) UnityEngine.Object.Destroy(image);
            return null;
        }

        void Stop()
        {
            queued = browser = false;
            if (cancel != null)
            {
                cancel.Cancel();
                cancel.Dispose();
                cancel = null;
            }
            synthesis = null;
            if (speaker) speaker.Stop();
            if (temporaryListener) temporaryListener.enabled = false;
        }

        void SwitchVoice(bool resume)
        {
            Stop();
            if (speaker && speaker.clip)
            {
                var previous = speaker.clip;
                speaker.clip = null;
                UnityEngine.Object.Destroy(previous);
            }
            recording = null;
            voice = voice == "warm" ? "steady" : "warm";
            queued = resume;
            status = resume ? "" : "已切换音色";
        }

        void Play(Transform parent)
        {
            if (browser)
            {
                browser = false;
                try
                {
                    string path = recording.SavePage(Path.GetFullPath(Path.Combine(Application.dataPath, "..")), false);
                    Application.OpenURL(new Uri(path).AbsoluteUri);
                    status = "请在浏览器中播放";
                }
                catch (Exception) { status = "无法打开汇报页面，仍可在此播放"; }
                return;
            }
            try
            {
                StartPlayback(parent);
                if (!speaker.isPlaying) throw new InvalidOperationException();
                status = "";
            }
            catch (Exception)
            {
                Stop();
                status = "音频播放失败，请检查声音设备和 Unity 音频设置";
            }
        }

        void StartPlayback(Transform parent)
        {
            if (!speaker)
            {
                var host = new GameObject("研判语音");
                host.transform.SetParent(parent, false);
                speaker = host.AddComponent<AudioSource>();
                speaker.playOnAwake = false;
                speaker.spatialBlend = 0;
                speaker.ignoreListenerPause = true;
            }
            if (!speaker.clip)
            {
                float[] samples = recording.Samples;
                var clip = AudioClip.Create("研判汇报", samples.Length, 1, AssessmentSpeech.Rate, false);
                try
                {
                    if (!clip || !clip.SetData(samples, 0)) throw new InvalidOperationException();
                    speaker.clip = clip;
                }
                finally { if (clip && speaker.clip != clip) UnityEngine.Object.Destroy(clip); }
            }
            var listeners = UnityEngine.Object.FindObjectsByType<AudioListener>(FindObjectsSortMode.None);
            if (!Array.Exists(listeners, listener => listener.isActiveAndEnabled))
            {
                if (!temporaryListener) temporaryListener = speaker.gameObject.AddComponent<AudioListener>();
                temporaryListener.enabled = true;
            }
            speaker.Play();
        }

        public void Tick(Transform parent)
        {
            if (Application.isBatchMode || !Application.isPlaying || script.Length == 0) return;
            if (!atlasChecked)
            {
                atlasChecked = true;
                string root = Path.Combine(Application.dataPath, "..");
                atlas = LoadPatrolAvatar(root);
                hasRenderer = atlas && AssessmentSpeech.HasPatrolRenderer(root);
                hasVoices = voice != "system" && AssessmentSpeech.HasNeuralVoice(root);
            }
            if (temporaryListener && temporaryListener.enabled && (!speaker || !speaker.isPlaying))
                temporaryListener.enabled = false;
            if (queued)
            {
                queued = false;
                if (recording != null) { Play(parent); return; }
                if (Application.platform != RuntimePlatform.WindowsEditor &&
                    Application.platform != RuntimePlatform.WindowsPlayer)
                {
                    status = "语音合成需要 Windows 中文语音包";
                    return;
                }
                string project = Path.GetFullPath(Path.Combine(Application.dataPath, ".."));
                string text = script;
                string selectedVoice = voice;
                cancel = new CancellationTokenSource();
                CancellationToken token = cancel.Token;
                synthesis = Task.Run(() => AssessmentSpeech.Synthesize(project, text, selectedVoice, token), token);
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
                browser = false;
                status = "语音不可用，请检查离线音色或 Windows 中文语音包";
                return;
            }
            recording = finished.Result;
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
                int mouth = speaking ? AssessmentSpeech.Mouth(recording.Samples, speaker.timeSamples) : 0;
                float eyes = (Time.unscaledTime % 3.81f) < .13f ? 0 : .5f;
                GUI.DrawTextureWithTexCoords(portrait, atlas, new Rect(mouth * .25f, eyes, .25f, .5f));
            }
            GUILayout.BeginVertical();
            GUILayout.BeginHorizontal();
            GUILayout.Label((atlas ? "地铁巡检员小优  ·  模型作者 2b" : "中文语音汇报") + "    " +
                (speaking ? "正在播报" : status), label);
            if (hasVoices)
            {
                string tone = recording != null && recording.Voice == "system" ? "系统" :
                    voice == "warm" ? "温和" : "沉稳";
                if (GUILayout.Button("音色 · " + tone, GUILayout.Width(90)))
                {
                    SwitchVoice(busy);
                    speaking = false;
                }
            }
            if (hasRenderer && GUILayout.Button("浏览器 3D 汇报", GUILayout.Width(126)))
            {
                // A request during synthesis reuses the pending voice. Never play twice.
                if (speaking) Stop();
                browser = true;
                queued = synthesis == null;
            }
            if (GUILayout.Button(busy ? "停止播报" : "语音播报", GUILayout.Width(92)))
            {
                if (busy) { Stop(); status = "已停止"; }
                else { browser = false; queued = true; }
            }
            GUILayout.EndHorizontal();
            GUILayout.Label(script, label);
            // Audio can finish between Layout and Repaint. Keep the control count stable.
            Rect bar = GUILayoutUtility.GetRect(1, 3, GUILayout.ExpandWidth(true));
            if (speaking && Event.current.type == EventType.Repaint)
            {
                bar.width *= (float)speaker.timeSamples / recording.Samples.Length;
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
