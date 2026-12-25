using System.Collections.Generic;
using UnityEngine;

/// <summary>
/// IMGUI status panel for PerceptionBridge. Drawn on screen only; never part of
/// the clean camera capture sent to the service.
/// </summary>
internal static class PerceptionPanel
{
    private const float PanelWidth = 640f;
    private const float Pad = 10f;
    private const float PanelX = 12f;
    private const float PanelY = 12f;

    private struct Line
    {
        public string text;
        public Color color;
    }

    private static Texture2D background;
    private static GUIStyle labelStyle;

    private static readonly Color Header = new Color(0.85f, 0.93f, 1f, 1f);
    private static readonly Color Normal = new Color(0.88f, 0.9f, 0.92f, 1f);
    private static readonly Color Dim = new Color(0.65f, 0.7f, 0.75f, 1f);
    private static readonly Color Good = new Color(0.55f, 0.95f, 0.65f, 1f);
    private static readonly Color Warn = new Color(0.95f, 0.83f, 0.4f, 1f);
    private static readonly Color Bad = new Color(0.96f, 0.5f, 0.5f, 1f);

    public static void Draw(PerceptionBridge bridge)
    {
        if (bridge == null || Screen.height <= 0 || Screen.width <= 0) return;

        EnsureStyles();
        float scale = Mathf.Clamp(Screen.height / 1080f, 0.75f, 2.5f);
        Matrix4x4 previousMatrix = GUI.matrix;
        GUI.matrix = Matrix4x4.TRS(Vector3.zero, Quaternion.identity, new Vector3(scale, scale, 1f));

        var lines = BuildLines(bridge);
        float contentWidth = PanelWidth - Pad * 2f;
        float contentHeight = 0f;
        for (int i = 0; i < lines.Count; i++)
        {
            contentHeight += labelStyle.CalcHeight(new GUIContent(lines[i].text), contentWidth) + 2f;
        }

        Texture2D overlay = bridge.overlayTexture;
        float overlayHeight = 0f;
        if (overlay != null)
        {
            overlayHeight = Mathf.Min(200f, contentWidth * overlay.height / Mathf.Max(1, overlay.width));
            overlayHeight += 6f;
        }

        float panelHeight = contentHeight + overlayHeight + Pad * 2f;
        float maxHeight = Screen.height / scale - PanelY * 2f;
        if (panelHeight > maxHeight) panelHeight = Mathf.Max(60f, maxHeight);

        Color previousColor = GUI.color;
        GUI.color = new Color(0.03f, 0.05f, 0.08f, 0.82f);
        GUI.DrawTexture(new Rect(PanelX, PanelY, PanelWidth, panelHeight), background);
        GUI.color = previousColor;

        float y = PanelY + Pad;
        float bottom = PanelY + panelHeight - Pad;
        labelStyle.normal.textColor = Normal;
        for (int i = 0; i < lines.Count && y < bottom; i++)
        {
            labelStyle.normal.textColor = lines[i].color;
            float h = labelStyle.CalcHeight(new GUIContent(lines[i].text), contentWidth);
            GUI.Label(new Rect(PanelX + Pad, y, contentWidth, h), lines[i].text, labelStyle);
            y += h + 2f;
        }

        if (overlay != null && y + overlayHeight - 6f <= bottom + 2f)
        {
            float imageHeight = overlayHeight - 6f;
            float imageWidth = Mathf.Min(contentWidth, imageHeight * overlay.width / Mathf.Max(1, overlay.height));
            GUI.DrawTexture(new Rect(PanelX + Pad, y + 4f, imageWidth, imageHeight), overlay, ScaleMode.ScaleToFit, true);
        }

        GUI.matrix = previousMatrix;
    }

    private static List<Line> BuildLines(PerceptionBridge b)
    {
        var lines = new List<Line>();
        Add(lines, "Perception V1 bridge (opt-in)   [toggle panel: " + b.togglePanelKey + "]", Header);
        Add(lines, "service: " + b.serviceBaseUrl + "  |  health: " + (b.healthStatus ?? "unknown"),
            b.serviceHealthy ? Good : Bad);
        if (!string.IsNullOrEmpty(b.configError))
            Add(lines, "config: " + b.configError, Bad);

        Add(lines, "run_id: " + b.runId + "  |  clock_type: " + b.EffectiveClockType, Normal);
        Add(lines, "camera_id: " + b.GetDisplayCameraId() + "  |  imaging_profile: " + b.GetEffectiveImagingProfile(), Normal);
        Add(lines, "position_m: " + b.GetCurrentPositionText() + "  (Unity world +Z; 1 unit = 1 m)", Normal);

        string frameLine = "frame tx: " + (b.frameStatus ?? "idle")
            + "  |  sent: " + b.frameSentCount + "  |  skipped: " + b.frameSkippedCount;
        if (!string.IsNullOrEmpty(b.lastFrameSampleId))
            frameLine += "  |  last: " + b.lastFrameSampleId + " (" + b.lastFrameSize + ")";
        Add(lines, frameLine, b.frameStatusIsError ? Bad : Normal);

        string audioLine = "audio mix: " + (b.audioStatus ?? "disabled")
            + "  |  rate: " + b.audioRate + " Hz  |  ch: " + b.audioChannels
            + "  |  callbacks: " + b.audioCallbacks + "  |  frames: " + b.audioFramesSeen
            + "  |  sent: " + b.audioSentCount;
        if (!string.IsNullOrEmpty(b.lastAudioSampleId))
            audioLine += "  |  last: " + b.lastAudioSampleId;
        Add(lines, audioLine, b.audioStatusIsError ? Bad : Normal);

        string latestLine = "latest poll: " + (b.latestStatus ?? "waiting");
        Add(lines, latestLine, b.latestStatusIsError ? Bad : Dim);
        if (!string.IsNullOrEmpty(b.latestError))
            Add(lines, "latest error: " + b.latestError, Bad);

        Dictionary<string, object> latest = b.latest;
        if (latest == null)
        {
            Add(lines, "waiting for /perception/latest ...", Dim);
            return lines;
        }

        string schema = Safe(PerceptionJson.GetString(latest, "schema_version"));
        string topSample = Safe(PerceptionJson.GetString(latest, "sample_id"));
        string topTs = PerceptionJson.FormatScalar(PerceptionJson.GetField(latest, "timestamp_s"));
        string topPos = PerceptionJson.FormatScalar(PerceptionJson.GetField(latest, "position_m"));
        string topRun = Safe(PerceptionJson.GetString(latest, "run_id"));
        string fixture = PerceptionJson.FormatScalar(PerceptionJson.GetField(latest, "is_test_fixture"));
        Add(lines, "latest [" + schema + "]: run=" + topRun + " sample=" + topSample
            + " timestamp_s=" + topTs + " position_m=" + topPos + " is_test_fixture=" + fixture, Header);

        List<object> results = PerceptionJson.GetList(latest, "results");
        if (results == null || results.Count == 0)
        {
            Add(lines, "results: none in payload", Dim);
            return lines;
        }

        for (int i = 0; i < results.Count; i++)
        {
            Dictionary<string, object> result = PerceptionJson.AsObject(results[i]);
            if (result == null)
            {
                Add(lines, "  result[" + i + "]: malformed", Bad);
                continue;
            }
            string type = Safe(PerceptionJson.GetString(result, "type"));
            string status = Safe(PerceptionJson.GetString(result, "status"));
            string detected = PerceptionJson.FormatScalar(PerceptionJson.GetField(result, "detected"));
            string score = null;
            if (result.ContainsKey("confidence"))
                score = "confidence=" + PerceptionJson.FormatScalar(PerceptionJson.GetField(result, "confidence"));
            else if (result.ContainsKey("anomaly_score"))
                score = "anomaly_score=" + PerceptionJson.FormatScalar(PerceptionJson.GetField(result, "anomaly_score"));
            string reason = Safe(PerceptionJson.GetString(result, "reason"));
            string fixtureFlag = PerceptionJson.FormatScalar(PerceptionJson.GetField(result, "is_test_fixture"));

            string head = "  " + type + ": " + status + "  detected=" + detected;
            if (score != null) head += "  " + score;
            if (reason != "null") head += "  reason=" + reason;
            if (fixtureFlag == "true") head += "  [TEST FIXTURE]";
            Add(lines, head, StatusColor(status));

            Dictionary<string, object> metrics = PerceptionJson.GetObject(result, "metrics");
            if (metrics != null && metrics.Count > 0)
            {
                string summary = PerceptionJson.GetString(metrics, "summary");
                if (string.IsNullOrEmpty(summary))
                {
                    summary = PerceptionJson.Serialize(metrics);
                    if (summary.Length > 220) summary = summary.Substring(0, 217) + "...";
                }
                Add(lines, "    metrics: " + summary, Dim);
            }

            if (type == "sound")
            {
                Dictionary<string, object> sample = PerceptionJson.GetObject(result, "sample");
                if (sample != null)
                {
                    Add(lines, "    sound sample (own metadata, not visual): "
                        + "sample_id=" + Safe(PerceptionJson.GetString(sample, "sample_id"))
                        + " timestamp_s=" + PerceptionJson.FormatScalar(PerceptionJson.GetField(sample, "timestamp_s"))
                        + " window=[" + PerceptionJson.FormatScalar(PerceptionJson.GetField(sample, "window_start_s"))
                        + ", " + PerceptionJson.FormatScalar(PerceptionJson.GetField(sample, "window_end_s")) + "] s"
                        + " position_m=" + PerceptionJson.FormatScalar(PerceptionJson.GetField(sample, "position_m")), Dim);
                }
                else
                {
                    Add(lines, "    sound sample: null (no recent audio window)", Dim);
                }
            }
        }

        if (b.overlayTexture != null)
            Add(lines, "visual overlay: water mask and/or crack boxes (panel only; never in clean capture): " + (b.overlayStatus ?? ""), Good);
        else if (!string.IsNullOrEmpty(b.overlayStatus))
            Add(lines, "visual overlay: " + b.overlayStatus, Dim);

        return lines;
    }

    private static Color StatusColor(string status)
    {
        switch (status)
        {
            case "ready": return Good;
            case "uncalibrated": return Warn;
            case "not_ready": return new Color(0.95f, 0.72f, 0.45f, 1f);
            case "no_input": return Dim;
            case "invalid_input":
            case "error": return Bad;
            default: return Normal;
        }
    }

    private static string Safe(string value)
    {
        return string.IsNullOrEmpty(value) ? "null" : value;
    }

    private static void Add(List<Line> lines, string text, Color color)
    {
        lines.Add(new Line { text = text, color = color });
    }

    private static void EnsureStyles()
    {
        if (background == null)
        {
            background = new Texture2D(1, 1, TextureFormat.RGBA32, false);
            background.SetPixel(0, 0, Color.white);
            background.Apply();
            background.hideFlags = HideFlags.HideAndDontSave;
        }
        if (labelStyle == null)
        {
            labelStyle = new GUIStyle(GUI.skin.label);
            labelStyle.wordWrap = true;
            labelStyle.richText = false;
            labelStyle.fontSize = 13;
            labelStyle.alignment = TextAnchor.UpperLeft;
            labelStyle.clipping = TextClipping.Clip;
            labelStyle.padding = new RectOffset(0, 0, 0, 0);
            labelStyle.margin = new RectOffset(0, 0, 0, 0);
        }
    }
}
