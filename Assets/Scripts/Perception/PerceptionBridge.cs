using System;
using System.Collections;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.Text;
using UnityEngine;
using UnityEngine.Networking;
using Debug = UnityEngine.Debug;

/// <summary>
/// Opt-in Unity bridge for the tunnel perception service (schema 1.0).
/// Attach to CaremaController (or any scene object) and press Play:
///   - GET  /health and /perception/latest, displayed in an IMGUI status panel.
///   - POST /perception/frame with bounded JPEG RGB from the selected camera's
///     clean output (never includes the panel or perception overlay).
///   - POST /perception/audio from mixed audio via OnAudioFilterRead on the
///     active AudioListener, without blocking the main or audio thread.
/// Metadata (position, camera/view, imaging profile, clock) is sampled when the
/// frame/chunk is captured, not when the upload completes.
/// </summary>
[AddComponentMenu("Perception/Perception Bridge")]
[DisallowMultipleComponent]
public sealed class PerceptionBridge : MonoBehaviour
{
    private const int FrameLimitBytes = 4 * 1024 * 1024;   // service limit
    private const int AudioLimitBytes = 512 * 1024;        // service limit

    [Header("Service (loopback only by default)")]
    [Tooltip("Base URL of the Python perception service. Loopback only unless allowNonLoopback is enabled.")]
    public string serviceBaseUrl = "http://127.0.0.1:8890";
    public bool allowNonLoopback = false;

    [Tooltip("Auto-generated at start when empty.")]
    public string runId = "";

    [Tooltip("local_capture = monotonic local capture clock started with this bridge; simulation = Unity Time.timeAsDouble.")]
    public string clockType = "local_capture";

    [Header("Frame capture (optional, bounded RGB)")]
    public bool enableFrameCapture = true;
    public float frameIntervalSeconds = 1.0f;

    [Tooltip("Optional explicit camera. When null and autoFollowDisplayedCamera is on, the camera shown by CameraSwitch is used.")]
    public Camera selectedCamera;
    public bool autoFollowDisplayedCamera = true;

    [Tooltip("Bounded capture size; the clean camera output is downscaled to fit.")]
    public int maxCaptureWidth = 640;
    public int maxCaptureHeight = 360;
    [Range(10, 95)]
    public int jpegQuality = 75;
    [Tooltip("Bounded payload cap (service rejects frames over 4 MiB).")]
    public int maxFrameBytes = 2 * 1024 * 1024;

    [Tooltip("Overrides the camera_id query value. Empty uses the selected camera's name.")]
    public string cameraIdOverride = "";
    [Tooltip("Imaging profile for light reference matching. Change it when camera height/angle/focal/exposure/luminance changes.")]
    public string imagingProfile = "unity-default";

    [Header("Audio capture (optional mixed output)")]
    public bool enableAudioCapture = true;
    public bool autoAttachAudioTap = true;
    [Tooltip("Duration of each PCM upload chunk. Service accepts at most 1 second per request.")]
    public float audioChunkSeconds = 0.25f;
    [Range(1, 10)]
    public float audioMaxBufferedSeconds = 4f;

    [Header("Status polling and panel")]
    public float latestPollSeconds = 1.0f;
    public float healthPollSeconds = 2.0f;
    public bool showPanel = true;
    public KeyCode togglePanelKey = KeyCode.F8;
    [Tooltip("Show water masks and/or crack boxes in the panel only; never sent to the service.")]
    public bool displayWaterOverlay = true;

    [Header("Metadata sources (optional overrides)")]
    [Tooltip("When false, position_m is omitted (sent as null by the service).")]
    public bool sendPosition = true;
    [Tooltip("Transform whose world Z is reported as position_m (1 Unity unit = 1 m). Auto-finds CameraMovement when empty.")]
    public Transform positionSource;

    // ---- internal state exposed to PerceptionPanel ----
    internal string configError = "";
    internal bool serviceHealthy;
    internal string healthStatus = "unknown";
    internal string latestStatus = "waiting";
    internal string latestError = "";
    internal bool latestStatusIsError;
    internal string frameStatus = "idle";
    internal bool frameStatusIsError;
    internal int frameSentCount;
    internal int frameSkippedCount;
    internal string lastFrameSampleId = "";
    internal string lastFrameSize = "";
    internal string audioStatus = "idle";
    internal bool audioStatusIsError;
    internal int audioSentCount;
    internal long audioCallbacks;
    internal long audioFramesSeen;
    internal int audioRate;
    internal int audioChannels;
    internal string lastAudioSampleId = "";
    internal Dictionary<string, object> latest;
    internal Texture2D overlayTexture;
    internal string overlayStatus = "";

    private sealed class PositionSample
    {
        public double t;
        public float m;
    }

    private readonly List<PositionSample> positionHistory = new List<PositionSample>();

    private bool started;
    private bool running;
    private Stopwatch sessionClock;

    private CameraSwitch cameraSwitch;
    private Camera fallbackCamera;
    private string cachedCameraId = "";
    private float nextCameraRefresh;

    private Texture2D captureTexture;
    private int frameSequence;
    private int audioSequence;
    private double? lastFrameTimestamp;
    private string lastFrameCameraId = "";

    private AudioListener audioListener;
    private PerceptionAudioTap audioTap;
    private bool ownedAudioTap;
    private double audioAnchorClock;
    private double lastAudioEnd;
    private bool hasLastAudioEnd;

    private bool overlayInFlight;
    private string lastOverlaySampleId;

    private bool loggedHealthOffline;
    private bool loggedLatestOffline;

    internal string EffectiveClockType
    {
        get { return clockType == "simulation" ? "simulation" : "local_capture"; }
    }

    private void Start()
    {
        started = true;
        Begin();
    }

    private void OnEnable()
    {
        if (started) Begin();
    }

    private void OnDisable()
    {
        Shutdown();
    }

    private void OnDestroy()
    {
        Shutdown();
    }

    private void Begin()
    {
        if (running) return;
        running = true;

        if (sessionClock == null) sessionClock = Stopwatch.StartNew();
        else sessionClock.Start();

        runId = string.IsNullOrEmpty(runId) ? "" : runId.Trim();
        if (runId.Length > 128) runId = runId.Substring(0, 128);
        if (string.IsNullOrEmpty(runId))
            runId = "unity-" + DateTime.UtcNow.ToString("yyyyMMdd-HHmmss", CultureInfo.InvariantCulture);

        configError = ValidateConfig();
        ResolvePositionSource();
        RefreshDisplayCamera();
        ResetState();

        StartCoroutine(FrameLoop());
        StartCoroutine(AudioSetupAndLoop());
        StartCoroutine(HealthLoop());
        StartCoroutine(LatestLoop());

        if (!string.IsNullOrEmpty(configError))
            Debug.LogWarning("[PerceptionBridge] Configuration error: " + configError);
        else
            Debug.Log("[PerceptionBridge] Started: service=" + serviceBaseUrl + " run_id=" + runId
                + " clock_type=" + EffectiveClockType + " camera=" + GetDisplayCameraId()
                + " imaging_profile=" + GetEffectiveImagingProfile());
    }

    private void Shutdown()
    {
        if (!running) return;
        running = false;
        StopAllCoroutines();

        if (ownedAudioTap && audioTap != null) Destroy(audioTap);
        audioTap = null;
        ownedAudioTap = false;

        if (overlayTexture != null)
        {
            Destroy(overlayTexture);
            overlayTexture = null;
        }
        lastOverlaySampleId = null;
        overlayInFlight = false;

        if (captureTexture != null)
        {
            Destroy(captureTexture);
            captureTexture = null;
        }

        if (sessionClock != null) sessionClock.Stop();
    }

    private void ResetState()
    {
        frameSentCount = 0;
        frameSkippedCount = 0;
        audioSentCount = 0;
        audioCallbacks = 0;
        audioFramesSeen = 0;
        lastFrameSampleId = "";
        lastAudioSampleId = "";
        lastFrameSize = "";
        latest = null;
        latestError = "";
        latestStatusIsError = false;
        latestStatus = "waiting";
        healthStatus = "unknown";
        serviceHealthy = false;
        overlayStatus = "";
        lastOverlaySampleId = null;
        overlayInFlight = false;
        lastFrameTimestamp = null;
        lastFrameCameraId = "";
        hasLastAudioEnd = false;
        lastAudioEnd = 0;
        positionHistory.Clear();
        loggedHealthOffline = false;
        loggedLatestOffline = false;
        frameStatusIsError = false;
        audioStatusIsError = false;

        if (enableFrameCapture) SetFrameStatus("idle", false);
        else SetFrameStatus("disabled", false);
        if (enableAudioCapture) SetAudioStatus("initializing", false);
        else SetAudioStatus("disabled", false);
    }

    private void Update()
    {
        if (Input.GetKeyDown(togglePanelKey)) showPanel = !showPanel;
        if (!running) return;

        SamplePositionHistory();
        if (Time.unscaledTime >= nextCameraRefresh)
        {
            nextCameraRefresh = Time.unscaledTime + 0.3f;
            RefreshDisplayCamera();
        }
    }

    private void OnGUI()
    {
        if (!running || !showPanel) return;
        PerceptionPanel.Draw(this);
    }

    // ---------------------------------------------------------------------
    // Configuration / metadata
    // ---------------------------------------------------------------------

    private string ValidateConfig()
    {
        if (string.IsNullOrEmpty(serviceBaseUrl)) return "serviceBaseUrl is empty";
        Uri uri;
        if (!Uri.TryCreate(serviceBaseUrl.Trim(), UriKind.Absolute, out uri)
            || (uri.Scheme != "http" && uri.Scheme != "https"))
            return "serviceBaseUrl must be an absolute http(s) URL";
        if (!allowNonLoopback && !IsLoopbackHost(uri.Host))
            return "serviceBaseUrl must be loopback (127.0.0.1/localhost/::1); set allowNonLoopback to override";
        if (EffectiveClockType != clockType)
            return "clockType must be local_capture or simulation";
        return "";
    }

    private static bool IsLoopbackHost(string host)
    {
        if (string.IsNullOrEmpty(host)) return false;
        string h = host.Trim().ToLowerInvariant();
        return h == "127.0.0.1" || h == "localhost" || h == "::1" || h == "[::1]";
    }

    private double ClockNow()
    {
        if (EffectiveClockType == "simulation") return Time.timeAsDouble;
        return sessionClock != null ? sessionClock.Elapsed.TotalSeconds : 0.0;
    }

    internal string GetEffectiveImagingProfile()
    {
        string value = string.IsNullOrEmpty(imagingProfile) ? "unity-default" : imagingProfile.Trim();
        if (value.Length > 128) value = value.Substring(0, 128);
        return value;
    }

    private string EffectiveCameraId(Camera cam)
    {
        string id = !string.IsNullOrEmpty(cameraIdOverride) ? cameraIdOverride.Trim() : (cam != null ? cam.name : "");
        if (string.IsNullOrEmpty(id)) id = "camera";
        if (id.Length > 128) id = id.Substring(0, 128);
        return id;
    }

    internal string GetDisplayCameraId()
    {
        return string.IsNullOrEmpty(cachedCameraId) ? "none" : cachedCameraId;
    }

    private void ResolvePositionSource()
    {
        if (positionSource != null) return;
        CameraMovement movement = FindObjectOfType<CameraMovement>();
        if (movement != null)
        {
            positionSource = movement.transform;
            return;
        }
        if (selectedCamera != null) positionSource = selectedCamera.transform;
    }

    private void EnsurePositionSource()
    {
        if (positionSource != null) return;
        ResolvePositionSource();
        if (positionSource == null)
        {
            Camera cam = ResolveSelectedCamera();
            if (cam != null) positionSource = cam.transform;
        }
        if (positionSource == null) positionSource = transform;
    }

    private bool TryGetCurrentPosition(out float meters)
    {
        if (!sendPosition)
        {
            meters = 0f;
            return false;
        }
        EnsurePositionSource();
        if (positionSource == null)
        {
            meters = 0f;
            return false;
        }
        meters = positionSource.position.z;
        return !float.IsNaN(meters) && !float.IsInfinity(meters);
    }

    internal string GetCurrentPositionText()
    {
        float meters;
        if (!TryGetCurrentPosition(out meters)) return "n/a";
        return meters.ToString("0.###", CultureInfo.InvariantCulture);
    }

    private void SamplePositionHistory()
    {
        float meters;
        if (!TryGetCurrentPosition(out meters)) return;
        double t = ClockNow();
        int count = positionHistory.Count;
        if (count > 0 && positionHistory[count - 1].t == t)
        {
            positionHistory[count - 1].m = meters;
            return;
        }
        positionHistory.Add(new PositionSample { t = t, m = meters });
        if (positionHistory.Count > 1200) positionHistory.RemoveRange(0, 600);
    }

    private bool TryLookupPosition(double time, out float meters)
    {
        for (int i = positionHistory.Count - 1; i >= 0; i--)
        {
            if (positionHistory[i].t <= time)
            {
                meters = positionHistory[i].m;
                return true;
            }
        }
        if (positionHistory.Count > 0)
        {
            meters = positionHistory[0].m;
            return true;
        }
        meters = 0f;
        return false;
    }

    // ---------------------------------------------------------------------
    // Camera selection and bounded clean capture
    // ---------------------------------------------------------------------

    private Camera ResolveSelectedCamera()
    {
        if (selectedCamera != null) return selectedCamera;

        if (autoFollowDisplayedCamera)
        {
            if (cameraSwitch == null) cameraSwitch = FindObjectOfType<CameraSwitch>();
            if (cameraSwitch != null && cameraSwitch.mainDisplay != null)
            {
                Texture shown = cameraSwitch.mainDisplay.texture;
                if (shown != null)
                {
                    Camera[] cameras = FindObjectsOfType<Camera>();
                    for (int i = 0; i < cameras.Length; i++)
                    {
                        Camera cam = cameras[i];
                        if (cam != null && cam.isActiveAndEnabled && cam.targetTexture == shown) return cam;
                    }
                }
            }
        }

        if (fallbackCamera == null || !fallbackCamera.isActiveAndEnabled)
        {
            fallbackCamera = Camera.main;
            if (fallbackCamera == null)
            {
                Camera[] cameras = FindObjectsOfType<Camera>();
                for (int i = 0; i < cameras.Length; i++)
                {
                    if (cameras[i] != null && cameras[i].isActiveAndEnabled)
                    {
                        fallbackCamera = cameras[i];
                        break;
                    }
                }
            }
        }
        return fallbackCamera;
    }

    private void RefreshDisplayCamera()
    {
        Camera cam = ResolveSelectedCamera();
        string selected = EffectiveCameraId(cam);
        if (cachedCameraId == selected) return;
        cachedCameraId = selected;
        latest = null;
        ClearOverlay("camera changed");
    }

    private bool TryCaptureJpeg(Camera cam, out byte[] jpeg, out int width, out int height, out string error)
    {
        jpeg = null;
        width = 0;
        height = 0;
        error = null;

        if (cam == null || !cam.isActiveAndEnabled)
        {
            error = "no active selected camera";
            return false;
        }

        Texture source = cam.targetTexture;
        int srcW = source != null ? source.width : cam.pixelWidth;
        int srcH = source != null ? source.height : cam.pixelHeight;
        if (srcW <= 0 || srcH <= 0)
        {
            error = "invalid camera output size";
            return false;
        }

        int capW = Mathf.Clamp(maxCaptureWidth, 16, 1920);
        int capH = Mathf.Clamp(maxCaptureHeight, 16, 1080);
        float scale = Mathf.Min(1f, (float)capW / srcW, (float)capH / srcH);
        int w = Mathf.Max(2, Mathf.RoundToInt(srcW * scale));
        int h = Mathf.Max(2, Mathf.RoundToInt(srcH * scale));

        RenderTexture temp = RenderTexture.GetTemporary(w, h, 0, RenderTextureFormat.ARGB32, RenderTextureReadWrite.sRGB);
        RenderTexture previousActive = RenderTexture.active;
        RenderTexture previousTarget = null;
        bool swappedTarget = false;

        try
        {
            if (source != null)
            {
                // Existing cameras render into their own RenderTexture; read that clean output.
                Graphics.Blit(source, temp);
            }
            else
            {
                // No target texture: render once into our bounded temporary target and restore.
                previousTarget = cam.targetTexture;
                cam.targetTexture = temp;
                swappedTarget = true;
                cam.Render();
                cam.targetTexture = previousTarget;
                swappedTarget = false;
            }

            RenderTexture.active = temp;
            if (captureTexture == null || captureTexture.width != w || captureTexture.height != h)
            {
                if (captureTexture != null) Destroy(captureTexture);
                captureTexture = new Texture2D(w, h, TextureFormat.RGBA32, false);
            }
            captureTexture.ReadPixels(new Rect(0, 0, w, h), 0, 0, false);
            captureTexture.Apply(false, false);
            jpeg = captureTexture.EncodeToJPG(Mathf.Clamp(jpegQuality, 10, 95));
            width = w;
            height = h;
            if (jpeg == null || jpeg.Length == 0)
            {
                error = "JPEG encode failed";
                return false;
            }
            return true;
        }
        catch (Exception ex)
        {
            error = "capture failed: " + ex.GetType().Name;
            jpeg = null;
            return false;
        }
        finally
        {
            if (swappedTarget && cam != null) cam.targetTexture = previousTarget;
            RenderTexture.active = previousActive;
            RenderTexture.ReleaseTemporary(temp);
        }
    }

    // ---------------------------------------------------------------------
    // HTTP helpers and status setters
    // ---------------------------------------------------------------------

    private static string BuildUrl(string baseUrl, string path, List<KeyValuePair<string, string>> query)
    {
        StringBuilder sb = new StringBuilder(baseUrl.Trim().TrimEnd('/'));
        sb.Append(path);
        bool first = true;
        if (query != null)
        {
            for (int i = 0; i < query.Count; i++)
            {
                if (query[i].Value == null) continue;
                sb.Append(first ? '?' : '&');
                first = false;
                sb.Append(UnityWebRequest.EscapeURL(query[i].Key));
                sb.Append('=');
                sb.Append(UnityWebRequest.EscapeURL(query[i].Value));
            }
        }
        return sb.ToString();
    }

    private static string Truncate(string text, int max)
    {
        if (string.IsNullOrEmpty(text)) return "";
        text = text.Replace('\n', ' ').Replace('\r', ' ');
        return text.Length <= max ? text : text.Substring(0, max - 3) + "...";
    }

    private static string InterpretPostResponse(UnityWebRequest req, out bool accepted)
    {
        accepted = false;
        long code = req.responseCode;
        string body = req.downloadHandler != null ? req.downloadHandler.text : "";
        if (code == 202)
        {
            accepted = true;
            return "accepted (202)";
        }
        if (code == 409)
            return "rejected 409 (duplicate/out-of-order or stream reset)";
        if (code > 0)
            return "HTTP " + code + " " + Truncate(body, 100);
        return "network error: " + Truncate(req.error ?? body, 100);
    }

    private void SetFrameStatus(string status, bool error)
    {
        if (error && !frameStatusIsError) Debug.LogWarning("[PerceptionBridge] frame: " + status);
        else if (!error && frameStatusIsError) Debug.Log("[PerceptionBridge] frame: " + status);
        frameStatus = status;
        frameStatusIsError = error;
    }

    private void SetAudioStatus(string status, bool error)
    {
        if (error && !audioStatusIsError) Debug.LogWarning("[PerceptionBridge] audio: " + status);
        else if (!error && audioStatusIsError) Debug.Log("[PerceptionBridge] audio: " + status);
        audioStatus = status;
        audioStatusIsError = error;
    }

    private void SetHealthStatus(string status, bool healthy)
    {
        if (!healthy && !loggedHealthOffline)
        {
            loggedHealthOffline = true;
            Debug.LogWarning("[PerceptionBridge] health: " + status);
        }
        else if (healthy && loggedHealthOffline)
        {
            loggedHealthOffline = false;
            Debug.Log("[PerceptionBridge] health: ok");
        }
        healthStatus = status;
        serviceHealthy = healthy;
    }

    // ---------------------------------------------------------------------
    // Frame loop
    // ---------------------------------------------------------------------

    private IEnumerator FrameLoop()
    {
        while (running)
        {
            if (!enableFrameCapture)
            {
                if (frameStatus != "disabled") SetFrameStatus("disabled", false);
                yield return new WaitForSecondsRealtime(0.5f);
                continue;
            }

            yield return new WaitForEndOfFrame();
            if (!enableFrameCapture) continue;

            yield return StartCoroutine(CaptureAndSendFrame());
            float interval = Mathf.Max(0.1f, frameIntervalSeconds);
            float waitUntil = Time.unscaledTime + interval;
            while (running && enableFrameCapture && Time.unscaledTime < waitUntil) yield return null;
        }
    }

    private IEnumerator CaptureAndSendFrame()
    {
        if (!string.IsNullOrEmpty(configError))
        {
            SetFrameStatus("config error: " + configError, true);
            yield break;
        }

        Camera cam = ResolveSelectedCamera();
        if (cam == null)
        {
            frameSkippedCount++;
            SetFrameStatus("skipped: no active camera", true);
            yield break;
        }

        string cameraId = EffectiveCameraId(cam);
        double timestamp = ClockNow();
        if (timestamp < 0) timestamp = 0;

        if (lastFrameTimestamp.HasValue && cameraId == lastFrameCameraId && timestamp <= lastFrameTimestamp.Value)
        {
            frameSkippedCount++;
            SetFrameStatus("skipped: clock not advancing", true);
            yield break;
        }

        float positionMeters;
        bool hasPosition = TryGetCurrentPosition(out positionMeters);

        byte[] jpeg;
        int width;
        int height;
        string captureError;
        if (!TryCaptureJpeg(cam, out jpeg, out width, out height, out captureError))
        {
            frameSkippedCount++;
            SetFrameStatus("skipped: " + captureError, true);
            yield break;
        }

        int limit = Mathf.Clamp(maxFrameBytes, 1024, FrameLimitBytes);
        if (jpeg.Length > limit)
        {
            frameSkippedCount++;
            SetFrameStatus("skipped: JPEG " + jpeg.Length + " B exceeds limit " + limit + " B", true);
            yield break;
        }

        string sampleId = "frame_" + (++frameSequence).ToString("D4", CultureInfo.InvariantCulture);
        string imaging = GetEffectiveImagingProfile();
        var query = new List<KeyValuePair<string, string>>
        {
            new KeyValuePair<string, string>("run_id", runId),
            new KeyValuePair<string, string>("sample_id", sampleId),
            new KeyValuePair<string, string>("timestamp_s", timestamp.ToString("R", CultureInfo.InvariantCulture)),
            new KeyValuePair<string, string>("clock_type", EffectiveClockType),
            new KeyValuePair<string, string>("camera_id", cameraId),
            new KeyValuePair<string, string>("imaging_profile", imaging)
        };
        if (hasPosition)
            query.Add(new KeyValuePair<string, string>("position_m", positionMeters.ToString("R", CultureInfo.InvariantCulture)));

        string url = BuildUrl(serviceBaseUrl, "/perception/frame", query);
        lastFrameTimestamp = timestamp;
        lastFrameCameraId = cameraId;

        using (UnityWebRequest req = new UnityWebRequest(url, "POST"))
        {
            req.uploadHandler = new UploadHandlerRaw(jpeg);
            req.downloadHandler = new DownloadHandlerBuffer();
            req.SetRequestHeader("Content-Type", "image/jpeg");
            req.useHttpContinue = false;
            req.timeout = 3;
            yield return req.SendWebRequest();

            bool accepted;
            string outcome = InterpretPostResponse(req, out accepted);
            if (accepted)
            {
                frameSentCount++;
                lastFrameSampleId = sampleId;
                lastFrameSize = width + "x" + height + " " + Mathf.Max(1, jpeg.Length / 1024) + "KB";
                SetFrameStatus("accepted", false);
            }
            else
            {
                SetFrameStatus(outcome, true);
            }
        }
    }

    // ---------------------------------------------------------------------
    // Audio loop
    // ---------------------------------------------------------------------

    private static int ChannelsForSpeakerMode(AudioSpeakerMode mode)
    {
        switch (mode)
        {
            case AudioSpeakerMode.Mono: return 1;
            case AudioSpeakerMode.Stereo: return 2;
            case AudioSpeakerMode.Quad: return 4;
            case AudioSpeakerMode.Mode5point1: return 6;
            case AudioSpeakerMode.Mode7point1: return 8;
            default: return 2;
        }
    }

    private IEnumerator AudioSetupAndLoop()
    {
        if (!enableAudioCapture)
        {
            SetAudioStatus("disabled", false);
            yield break;
        }

        audioListener = FindObjectOfType<AudioListener>();
        if (audioListener == null)
        {
            SetAudioStatus("no active AudioListener", true);
            yield break;
        }

        audioTap = audioListener.GetComponent<PerceptionAudioTap>();
        if (audioTap == null)
        {
            if (!autoAttachAudioTap)
            {
                SetAudioStatus("no PerceptionAudioTap on AudioListener (auto attach disabled)", true);
                yield break;
            }
            audioTap = audioListener.gameObject.AddComponent<PerceptionAudioTap>();
            ownedAudioTap = true;
            Debug.Log("[PerceptionBridge] Added PerceptionAudioTap to AudioListener object '" + audioListener.name + "'");
        }

        AudioConfiguration cfg = AudioSettings.GetConfiguration();
        int rate = AudioSettings.outputSampleRate;
        if (rate < 8000 || rate > 192000) rate = cfg.sampleRate;
        if (rate < 8000 || rate > 192000)
        {
            SetAudioStatus("unsupported output sample rate " + rate, true);
            yield break;
        }

        int channels = ChannelsForSpeakerMode(cfg.speakerMode);
        audioTap.Configure(rate, channels, Mathf.RoundToInt(Mathf.Clamp(audioMaxBufferedSeconds, 1f, 10f)));
        audioRate = audioTap.SampleRate;
        audioChannels = audioTap.Channels;
        audioAnchorClock = ClockNow();
        hasLastAudioEnd = false;
        SetAudioStatus("waiting for real mixed audio (tap on '" + audioListener.name + "')", false);

        yield return StartCoroutine(AudioUploadLoop());
    }

    private IEnumerator AudioUploadLoop()
    {
        while (running && enableAudioCapture && audioTap != null)
        {
            yield return new WaitForSecondsRealtime(0.05f);

            if (!string.IsNullOrEmpty(configError))
            {
                SetAudioStatus("config error: " + configError, true);
                continue;
            }

            int observed = audioTap.ObservedChannels;
            if (audioTap.HasCallback && observed >= 1 && observed <= PerceptionAudioTap.MaxSupportedChannels
                && observed != audioTap.Channels)
            {
                int newRate = AudioSettings.outputSampleRate;
                if (newRate < 8000 || newRate > 192000) newRate = audioTap.SampleRate;
                audioTap.Configure(newRate, observed, Mathf.RoundToInt(Mathf.Clamp(audioMaxBufferedSeconds, 1f, 10f)));
                audioAnchorClock = hasLastAudioEnd ? Math.Max(ClockNow(), lastAudioEnd + 0.05) : ClockNow();
                SetAudioStatus("reconfigured audio tap to observed " + observed + " channels", false);
            }

            int rate = audioTap.SampleRate;
            int channels = audioTap.Channels;
            audioRate = rate;
            audioChannels = channels;
            if (rate < 8000 || rate > 192000 || channels < 1 || channels > PerceptionAudioTap.MaxSupportedChannels)
                continue;

            long callbacks;
            long framesSeen;
            long framesDropped;
            int queued;
            audioTap.GetStats(out callbacks, out framesSeen, out framesDropped, out queued);
            audioCallbacks = callbacks;
            audioFramesSeen = framesSeen;

            if (!audioTap.HasCallback)
            {
                SetAudioStatus("waiting for real mixed audio (no OnAudioFilterRead callback yet)", false);
                continue;
            }

            int maxFramesByRate = rate; // at most 1 second per request (service limit)
            int maxFramesByBytes = AudioLimitBytes / (4 * channels);
            float chunkSeconds = Mathf.Clamp(audioChunkSeconds, 0.05f, 1f);
            int chunkFrames = Mathf.Max(1, Mathf.Min(
                Mathf.RoundToInt(chunkSeconds * rate),
                Mathf.Min(maxFramesByRate, maxFramesByBytes)));

            if (queued < chunkFrames) continue;

            var samples = new float[chunkFrames * channels];
            int framesRead;
            long firstFrameIndex;
            if (!audioTap.TryReadFrames(samples, chunkFrames, out framesRead, out firstFrameIndex) || framesRead <= 0)
                continue;

            double chunkStart = audioAnchorClock + (double)firstFrameIndex / rate;
            if (chunkStart < 0) chunkStart = 0;
            if (hasLastAudioEnd && chunkStart < lastAudioEnd - 0.0001)
            {
                audioAnchorClock += (lastAudioEnd + 0.05) - chunkStart;
                chunkStart = lastAudioEnd + 0.05;
            }

            bool sanitized;
            byte[] payload = EncodePcmLittleEndian(samples, framesRead * channels, out sanitized);
            float positionMeters = 0f;
            bool hasPosition = false;
            if (sendPosition) hasPosition = TryLookupPosition(chunkStart, out positionMeters);

            string sampleId = "audio_" + (++audioSequence).ToString("D4", CultureInfo.InvariantCulture);
            var query = new List<KeyValuePair<string, string>>
            {
                new KeyValuePair<string, string>("run_id", runId),
                new KeyValuePair<string, string>("sample_id", sampleId),
                new KeyValuePair<string, string>("timestamp_s", chunkStart.ToString("R", CultureInfo.InvariantCulture)),
                new KeyValuePair<string, string>("clock_type", EffectiveClockType),
                new KeyValuePair<string, string>("sample_rate", rate.ToString(CultureInfo.InvariantCulture)),
                new KeyValuePair<string, string>("channels", channels.ToString(CultureInfo.InvariantCulture))
            };
            if (hasPosition)
                query.Add(new KeyValuePair<string, string>("position_m", positionMeters.ToString("R", CultureInfo.InvariantCulture)));

            string url = BuildUrl(serviceBaseUrl, "/perception/audio", query);
            lastAudioEnd = chunkStart + (double)framesRead / rate;
            hasLastAudioEnd = true;

            using (UnityWebRequest req = new UnityWebRequest(url, "POST"))
            {
                req.uploadHandler = new UploadHandlerRaw(payload);
                req.downloadHandler = new DownloadHandlerBuffer();
                req.SetRequestHeader("Content-Type", "application/octet-stream");
                req.useHttpContinue = false;
                req.timeout = 3;
                yield return req.SendWebRequest();

                bool accepted;
                string outcome = InterpretPostResponse(req, out accepted);
                if (accepted)
                {
                    audioSentCount++;
                    lastAudioSampleId = sampleId;
                    string status = "streaming mixed audio (real PCM)";
                    if (framesDropped > 0) status += "; dropped " + framesDropped + " frames under backpressure";
                    if (sanitized) status += "; clamped out-of-range samples";
                    SetAudioStatus(status, false);
                }
                else
                {
                    SetAudioStatus(outcome, true);
                }
            }
        }
    }

    private static byte[] EncodePcmLittleEndian(float[] samples, int count, out bool sanitized)
    {
        sanitized = false;
        byte[] bytes = new byte[count * 4];
        for (int i = 0; i < count; i++)
        {
            float v = samples[i];
            if (float.IsNaN(v) || float.IsInfinity(v)) { v = 0f; sanitized = true; }
            else if (v > 1f) { v = 1f; sanitized = true; }
            else if (v < -1f) { v = -1f; sanitized = true; }
            samples[i] = v;
        }
        if (BitConverter.IsLittleEndian)
        {
            Buffer.BlockCopy(samples, 0, bytes, 0, count * 4);
            return bytes;
        }
        for (int i = 0; i < count; i++)
        {
            byte[] tmp = BitConverter.GetBytes(samples[i]);
            int offset = i * 4;
            bytes[offset] = tmp[3];
            bytes[offset + 1] = tmp[2];
            bytes[offset + 2] = tmp[1];
            bytes[offset + 3] = tmp[0];
        }
        return bytes;
    }

    // ---------------------------------------------------------------------
    // Polling and optional composite overlay (panel only)
    // ---------------------------------------------------------------------

    private IEnumerator HealthLoop()
    {
        while (running)
        {
            if (!string.IsNullOrEmpty(configError))
            {
                SetHealthStatus("config error", false);
            }
            else
            {
                string url = BuildUrl(serviceBaseUrl, "/health", null);
                using (UnityWebRequest req = UnityWebRequest.Get(url))
                {
                    req.timeout = 2;
                    yield return req.SendWebRequest();
                    if (req.result == UnityWebRequest.Result.Success && req.responseCode == 200)
                    {
                        try
                        {
                            Dictionary<string, object> obj = PerceptionJson.AsObject(PerceptionJson.Deserialize(req.downloadHandler.text));
                            string status = PerceptionJson.GetString(obj, "status");
                            if (status == "ok") SetHealthStatus("ok", true);
                            else SetHealthStatus("unexpected: " + PerceptionJson.FormatScalar(status), false);
                        }
                        catch (Exception ex)
                        {
                            SetHealthStatus("bad JSON: " + ex.Message, false);
                        }
                    }
                    else
                    {
                        SetHealthStatus(req.responseCode > 0 ? "HTTP " + req.responseCode : "offline", false);
                    }
                }
            }
            yield return new WaitForSecondsRealtime(Mathf.Max(0.5f, healthPollSeconds));
        }
    }

    private IEnumerator LatestLoop()
    {
        while (running)
        {
            if (!string.IsNullOrEmpty(configError))
            {
                latestStatus = "config error";
                latestStatusIsError = true;
                latestError = configError;
            }
            else
            {
                RefreshDisplayCamera();
                string requestedCamera = cachedCameraId;
                string requestedRun = runId;
                string url = BuildUrl(serviceBaseUrl, "/perception/latest",
                    new List<KeyValuePair<string, string>> {
                        new KeyValuePair<string, string>("run_id", requestedRun),
                        new KeyValuePair<string, string>("camera_id", requestedCamera) });
                using (UnityWebRequest req = UnityWebRequest.Get(url))
                {
                    req.timeout = 2;
                    yield return req.SendWebRequest();
                    if (req.result == UnityWebRequest.Result.Success && req.responseCode == 200)
                    {
                        try
                        {
                            Dictionary<string, object> parsed = PerceptionJson.AsObject(PerceptionJson.Deserialize(req.downloadHandler.text));
                            RefreshDisplayCamera();
                            if (requestedCamera != cachedCameraId || requestedRun != runId)
                            {
                                latestStatus = "waiting for selected camera";
                            }
                            else if (parsed != null && !string.IsNullOrEmpty(PerceptionJson.GetString(parsed, "sample_id")) &&
                                (PerceptionJson.GetString(parsed, "camera_id") != requestedCamera ||
                                 PerceptionJson.GetString(parsed, "run_id") != requestedRun))
                            {
                                latest = null;
                                ClearOverlay("stream mismatch");
                                latestStatus = "stream mismatch";
                                latestStatusIsError = true;
                            }
                            else if (parsed != null)
                            {
                                latest = parsed;
                                latestError = "";
                                latestStatusIsError = false;
                                latestStatus = "ok";
                                if (loggedLatestOffline)
                                {
                                    loggedLatestOffline = false;
                                    Debug.Log("[PerceptionBridge] latest poll recovered");
                                }
                                HandleWaterOverlay(parsed);
                            }
                            else
                            {
                                latestStatus = "parse error";
                                latestStatusIsError = true;
                                latestError = "latest response is not a JSON object";
                            }
                        }
                        catch (Exception ex)
                        {
                            latestStatus = "parse error";
                            latestStatusIsError = true;
                            latestError = ex.Message;
                        }
                    }
                    else
                    {
                        latestStatus = "unavailable";
                        latestStatusIsError = true;
                        latestError = req.responseCode > 0 ? "HTTP " + req.responseCode : (req.error ?? "offline");
                        if (!loggedLatestOffline)
                        {
                            loggedLatestOffline = true;
                            Debug.LogWarning("[PerceptionBridge] latest poll failed: " + latestError);
                        }
                    }
                }
            }
            yield return new WaitForSecondsRealtime(Mathf.Max(0.25f, latestPollSeconds));
        }
    }

    private void HandleWaterOverlay(Dictionary<string, object> envelope)
    {
        if (!displayWaterOverlay)
        {
            if (overlayTexture != null) ClearOverlay("disabled");
            return;
        }

        string sampleId = PerceptionJson.GetString(envelope, "sample_id");
        if (string.IsNullOrEmpty(sampleId))
        {
            ClearOverlay("no current frame");
            return;
        }

        bool hasWater = false;
        bool hasCrackBoxes = false;
        List<object> results = PerceptionJson.GetList(envelope, "results");
        if (results != null)
        {
            for (int i = 0; i < results.Count; i++)
            {
                Dictionary<string, object> r = PerceptionJson.AsObject(results[i]);
                if (r == null || PerceptionJson.GetString(r, "status") != "ready") continue;
                string type = PerceptionJson.GetString(r, "type");
                if (type == "water") hasWater = true;
                else if (type == "crack")
                {
                    object detected = PerceptionJson.GetField(r, "detected");
                    if (detected is bool && (bool)detected) hasCrackBoxes = true;
                }
            }
        }

        if (!hasWater && !hasCrackBoxes)
        {
            ClearOverlay("no ready water mask or crack boxes");
            return;
        }
        if (overlayInFlight || sampleId == lastOverlaySampleId) return;

        string run = PerceptionJson.GetString(envelope, "run_id");
        if (string.IsNullOrEmpty(run)) run = runId;
        overlayInFlight = true;
        StartCoroutine(FetchOverlay(sampleId, run, cachedCameraId));
    }

    private void ClearOverlay(string reason)
    {
        if (overlayTexture != null)
        {
            Destroy(overlayTexture);
            overlayTexture = null;
        }
        lastOverlaySampleId = null;
        overlayStatus = reason;
    }

    private IEnumerator FetchOverlay(string sampleId, string run, string camera)
    {
        string url = BuildUrl(serviceBaseUrl, "/perception/overlay", new List<KeyValuePair<string, string>>
        {
            new KeyValuePair<string, string>("run_id", run),
            new KeyValuePair<string, string>("camera_id", camera),
            new KeyValuePair<string, string>("sample_id", sampleId)
        });
        using (UnityWebRequest req = UnityWebRequest.Get(url))
        {
            req.timeout = 2;
            yield return req.SendWebRequest();
            RefreshDisplayCamera();
            if (run != runId || camera != cachedCameraId || latest == null ||
                PerceptionJson.GetString(latest, "sample_id") != sampleId)
            {
                overlayInFlight = false;
                yield break;
            }
            if (req.result == UnityWebRequest.Result.Success && req.responseCode == 200)
            {
                byte[] data = req.downloadHandler != null ? req.downloadHandler.data : null;
                if (data != null && data.Length > 0)
                {
                    Texture2D tex = new Texture2D(2, 2, TextureFormat.RGBA32, false);
                    if (tex.LoadImage(data))
                    {
                        tex.wrapMode = TextureWrapMode.Clamp;
                        string currentSample = latest != null ? PerceptionJson.GetString(latest, "sample_id") : null;
                        if (currentSample != sampleId)
                        {
                            Destroy(tex);
                            lastOverlaySampleId = null;
                        }
                        else
                        {
                            if (overlayTexture != null) Destroy(overlayTexture);
                            overlayTexture = tex;
                            lastOverlaySampleId = sampleId;
                            overlayStatus = "loaded for " + sampleId;
                        }
                    }
                    else
                    {
                        Destroy(tex);
                        lastOverlaySampleId = sampleId;
                        overlayStatus = "PNG decode failed for " + sampleId;
                    }
                }
            }
            else if (req.responseCode == 404)
            {
                if (overlayTexture != null)
                {
                    Destroy(overlayTexture);
                    overlayTexture = null;
                }
                lastOverlaySampleId = sampleId;
                overlayStatus = "none for " + sampleId + " (404)";
            }
            else
            {
                overlayStatus = "fetch failed: " + (req.responseCode > 0 ? "HTTP " + req.responseCode : "network error");
            }
        }
        overlayInFlight = false;
    }
}
