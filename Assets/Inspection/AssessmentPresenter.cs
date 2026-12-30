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
        bool atlasChecked, localAvatar, hasRenderer;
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
            if (localAvatar && atlas) UnityEngine.Object.Destroy(atlas);
            atlas = null;
            atlasChecked = localAvatar = hasRenderer = false;
            recording = null;
            script = status = "";
        }

        // Validate the PNG signature and IHDR dimensions before allowing a decoder allocation.
        static readonly byte[] AtlasHeader = {
            137,80,78,71,13,10,26,10, 0,0,0,13,73,72,68,82, 0,0,5,0, 0,0,2,128
        };

        static Texture2D LoadLocalAvatar()
        {
            Texture2D image = null;
            try
            {
                string path = Path.Combine(Application.dataPath, "..", "LocalData", "AssessmentAvatar", "xiaoyou.png");
                if (!File.Exists(path)) return null;
                using (var file = File.OpenRead(path))
                using (var reader = new BinaryReader(file))
                {
                    if (file.Length < 57 || file.Length > 5 * 1024 * 1024) return null;
                    byte[] png = reader.ReadBytes((int)file.Length);
                    if (png.Length != file.Length) return null;
                    for (int i = 0; i < AtlasHeader.Length; i++)
                        if (png[i] != AtlasHeader[i]) return null;
                    image = new Texture2D(2, 2, TextureFormat.RGBA32, false) { wrapMode = TextureWrapMode.Clamp };
                    if (image.LoadImage(png, true) && image.width == 1280 && image.height == 640)
                        return image;
                }
            }
            catch (Exception e) when (e is IOException || e is UnauthorizedAccessException ||
                e is UnityException || e is ArgumentException)
            {
                Debug.LogWarning("本地图集不可用，改用内置讲解员。");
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
                atlas = LoadLocalAvatar();
                localAvatar = atlas != null;
                hasRenderer = localAvatar && File.Exists(Path.Combine(Application.dataPath, "..",
                    "LocalData", "AssessmentAvatar", "xiaoyou.js"));
                if (!localAvatar) atlas = Resources.Load<Texture2D>("AssessmentPresenter");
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
                browser = false;
                status = "语音不可用，请检查 Windows 中文语音包及脚本权限";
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
            GUILayout.Label((localAvatar ? "小优  ·  模型作者 2b" : "巡检讲解员") + "    " +
                (speaking ? "正在播报" : status), label);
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
