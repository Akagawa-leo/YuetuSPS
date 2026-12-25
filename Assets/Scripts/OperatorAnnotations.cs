using System.Collections.Generic;
using TMPro;
using UnityEngine;
using UnityEngine.UI;

// Operator UI only. No changes to the cameras, world renderers, or render textures.
public sealed class OperatorAnnotations : MonoBehaviour
{
    private struct Fault
    {
        public DecalObject Decal;
        public GameObject Target;
        public string Label;
        public Color Color;
    }

    private static readonly Dictionary<DecalObject, Fault> faults = new Dictionary<DecalObject, Fault>();
    private static readonly Dictionary<GameObject, Fault> meshFaults = new Dictionary<GameObject, Fault>();
    private readonly List<Marker> markers = new List<Marker>();
    private readonly Vector3[] corners = new Vector3[4];
    private readonly Vector3[] screenCorners = new Vector3[4];
    public Canvas OperatorCanvas { get; private set; }
    private RectTransform imageArea;
    private RectTransform layer;
    private RawImage screen;
    private CameraSwitch source;
    private TMP_FontAsset font;
    private TMP_FontAsset ownedFont;
    private TextMeshProUGUI buttonLabel;
    private bool enabledByOperator;

    public static void Track(DecalObject decal, string name, bool isWater, float mileage)
    {
        if (!decal) return;
        string kind = isWater ? "渗水" : "裂缝";
        faults[decal] = new Fault {
            Decal = decal,
            Label = string.IsNullOrWhiteSpace(name) ? $"{kind} · {mileage:0.##} m" : $"{kind} · {name.Trim()} · {mileage:0.##} m",
            Color = isWater ? new Color(0.34f, 0.87f, 1f) : new Color(1f, 0.81f, 0.30f)
        };
    }

    public static void Untrack(DecalObject decal) => faults.Remove(decal);
    public static void TrackMesh(GameObject target, string label, Color color)
    {
        if (!target) return;
        meshFaults[target] = new Fault { Target = target, Label = label, Color = color };
    }
    public static void UntrackMesh(GameObject target) { if (target) meshFaults.Remove(target); }

    public static string ReadLabel(DecalObject decal) =>
        faults.TryGetValue(decal, out var fault) ? fault.Label : null;

    public static OperatorAnnotations Attach(CameraSwitch source, RawImage primary, RawImage secondary, TMP_FontAsset fallback, Font chineseFont = null)
    {
        if (!source || !primary || primary == secondary) return null;
        var canvas = primary.GetComponentInParent<Canvas>(true);
        if (!canvas) return null;
        var rootCanvas = canvas.rootCanvas;
        var viewCamera = rootCanvas.worldCamera;
        if (rootCanvas.targetDisplay != 0 || (viewCamera && viewCamera.targetDisplay != 0)) return null;
        var overlay = primary.gameObject.AddComponent<OperatorAnnotations>();
        overlay.ownedFont = chineseFont ? TMP_FontAsset.CreateFontAsset(chineseFont) : null;
        overlay.Build(source, primary, overlay.ownedFont ? overlay.ownedFont : fallback);
        return overlay;
    }

    private void Build(CameraSwitch cameraSource, RawImage primary, TMP_FontAsset uiFont)
    {
        source = cameraSource;
        screen = primary;
        font = uiFont;
        var host = new GameObject("Operator-only display overlay", typeof(RectTransform), typeof(Canvas), typeof(CanvasScaler), typeof(GraphicRaycaster));
        OperatorCanvas = host.GetComponent<Canvas>();
        // This is a top-level overlay, not a child of either camera's canvas. Unity composites it only onto the monitor.
        OperatorCanvas.renderMode = RenderMode.ScreenSpaceOverlay;
        OperatorCanvas.targetDisplay = 0;
        OperatorCanvas.sortingOrder = 200;
        var scaler = host.GetComponent<CanvasScaler>();
        scaler.uiScaleMode = CanvasScaler.ScaleMode.ScaleWithScreenSize;
        scaler.referenceResolution = new Vector2(1280, 720);
        imageArea = NewRect("Primary camera image area", OperatorCanvas.transform as RectTransform);
        imageArea.anchorMin = imageArea.anchorMax = imageArea.pivot = Vector2.zero;
        layer = NewRect("Operator fault markers", imageArea);
        Stretch(layer, Vector2.zero, Vector2.one);

        var buttonRect = NewRect("Toggle operator annotations", imageArea);
        buttonRect.anchorMin = buttonRect.anchorMax = buttonRect.pivot = Vector2.one;
        buttonRect.anchoredPosition = new Vector2(-8, -8);
        buttonRect.sizeDelta = new Vector2(145, 30);
        var bg = buttonRect.gameObject.AddComponent<Image>();
        bg.color = new Color(0.08f, 0.12f, 0.15f, 0.93f);
        var button = buttonRect.gameObject.AddComponent<Button>();
        button.targetGraphic = bg;
        button.onClick.AddListener(() => SetVisible(!enabledByOperator));
        buttonLabel = NewText("Status", buttonRect, 16, TextAlignmentOptions.Center);
        Stretch(buttonLabel.rectTransform, Vector2.zero, Vector2.one);
        SetVisible(false);
        host.SetActive(isActiveAndEnabled);
    }

    private void OnEnable() { if (OperatorCanvas) OperatorCanvas.gameObject.SetActive(true); }
    private void OnDisable() { if (OperatorCanvas) OperatorCanvas.gameObject.SetActive(false); }

    private void OnDestroy()
    {
        if (OperatorCanvas) Release(OperatorCanvas.gameObject);
        if (!ownedFont) return;
        foreach (var atlas in ownedFont.atlasTextures) Release(atlas);
        Release(ownedFont.material);
        Release(ownedFont);
    }

    private static void Release(Object obj)
    {
        if (!obj) return;
        if (Application.isPlaying) Destroy(obj);
        else DestroyImmediate(obj);
    }

    public void SetVisible(bool visible)
    {
        enabledByOperator = visible;
        layer.gameObject.SetActive(visible);
        buttonLabel.text = visible ? "辅助标注：开" : "辅助标注：关";
    }

    private void LateUpdate()
    {
        if (!screen || !source || !OperatorCanvas) return;
        UpdateImageArea();
        if (!enabledByOperator) return;
        var camera = source.ActiveCamera;
        int used = 0;
        if (camera && camera.targetTexture && screen.texture == camera.targetTexture)
        {
            foreach (var fault in faults.Values)
            {
                if (!fault.Decal || !fault.Decal.isActiveAndEnabled) continue;
                var meshFilter = fault.Decal.GetComponent<MeshFilter>();
                var renderer = fault.Decal.GetComponent<MeshRenderer>();
                if (!meshFilter || !meshFilter.sharedMesh || !renderer || !renderer.enabled) continue;
                if ((camera.cullingMask & (1 << fault.Decal.gameObject.layer)) == 0) continue;
                var bounds = meshFilter.sharedMesh.bounds;
                var tr = meshFilter.transform;
                corners[0] = tr.TransformPoint(bounds.min.x, bounds.min.y, bounds.center.z);
                corners[1] = tr.TransformPoint(bounds.max.x, bounds.min.y, bounds.center.z);
                corners[2] = tr.TransformPoint(bounds.max.x, bounds.max.y, bounds.center.z);
                corners[3] = tr.TransformPoint(bounds.min.x, bounds.max.y, bounds.center.z);
                // Quad is single-sided: its original triangle winding determines the visible side.
                var normal = Vector3.Cross(corners[2] - corners[0], corners[1] - corners[0]);
                Vector3 eye = camera.orthographic ? -camera.transform.forward : camera.transform.position - corners[0];
                if (Vector3.Dot(normal, eye) <= 0f) continue;
                if (!TryProject(camera, corners, screen.uvRect, out Rect box)) continue;
                if (used == markers.Count) markers.Add(new Marker(this));
                markers[used++].Show(box, fault.Label, fault.Color, layer.rect.size);
            }
            foreach (var fault in meshFaults.Values)
            {
                var go = fault.Target;
                if (!go || !go.activeInHierarchy) continue;
                var renderer = go.GetComponent<MeshRenderer>();
                if (!renderer || !renderer.enabled) continue;
                if ((camera.cullingMask & (1 << go.layer)) == 0) continue;
                Bounds b = renderer.bounds;
                Vector3 min = b.min, max = b.max;
                Vector2 lo = new Vector2(float.PositiveInfinity, float.PositiveInfinity), hi = new Vector2(float.NegativeInfinity, float.NegativeInfinity);
                bool any = false;
                for (int k = 0; k < 8; k++)
                {
                    Vector3 p = new Vector3((k & 1) == 0 ? min.x : max.x, (k & 2) == 0 ? min.y : max.y, (k & 4) == 0 ? min.z : max.z);
                    Vector3 vp = camera.WorldToViewportPoint(p);
                    if (vp.z <= camera.nearClipPlane || vp.z >= camera.farClipPlane) continue;
                    Vector2 uv = new Vector2((vp.x - screen.uvRect.x) / screen.uvRect.width, (vp.y - screen.uvRect.y) / screen.uvRect.height);
                    lo = Vector2.Min(lo, uv); hi = Vector2.Max(hi, uv); any = true;
                }
                if (!any) continue;
                lo = Vector2.Max(lo, Vector2.zero); hi = Vector2.Min(hi, Vector2.one);
                if (hi.x - lo.x <= 0.0001f || hi.y - lo.y <= 0.0001f) continue;
                Rect box = Rect.MinMaxRect(lo.x, lo.y, hi.x, hi.y);
                if (used == markers.Count) markers.Add(new Marker(this));
                markers[used++].Show(box, fault.Label, fault.Color, layer.rect.size);
            }
        }
        for (int i = used; i < markers.Count; i++) markers[i].Root.gameObject.SetActive(false);
    }

    private void UpdateImageArea()
    {
        var sourceCanvas = screen.canvas.rootCanvas;
        Camera uiCamera = sourceCanvas.renderMode == RenderMode.ScreenSpaceOverlay ? null : sourceCanvas.worldCamera;
        var hostRect = (RectTransform)OperatorCanvas.transform;
        screen.rectTransform.GetWorldCorners(screenCorners);
        var lower = RectTransformUtility.WorldToScreenPoint(uiCamera, screenCorners[0]);
        var upper = RectTransformUtility.WorldToScreenPoint(uiCamera, screenCorners[2]);
        RectTransformUtility.ScreenPointToLocalPointInRectangle(hostRect, lower, null, out var bottomLeft);
        RectTransformUtility.ScreenPointToLocalPointInRectangle(hostRect, upper, null, out var topRight);
        imageArea.anchoredPosition = bottomLeft - hostRect.rect.min;
        imageArea.sizeDelta = topRight - bottomLeft;
    }

    // Clips each edge against the near plane, then maps the result to the RawImage's UV window.
    public static bool TryProject(Camera camera, Vector3[] quad, Rect uv, out Rect box)
    {
        box = default;
        if (!camera || quad == null || quad.Length != 4 || Mathf.Abs(uv.width) < 1e-6f || Mathf.Abs(uv.height) < 1e-6f) return false;
        float near = camera.nearClipPlane + 0.0001f;
        float far = camera.farClipPlane - 0.0001f;
        Vector3 origin = camera.transform.position;
        Vector3 forward = camera.transform.forward;
        Vector2 min = new Vector2(float.PositiveInfinity, float.PositiveInfinity);
        Vector2 max = new Vector2(float.NegativeInfinity, float.NegativeInfinity);
        bool any = false;
        for (int i = 0; i < 4; i++)
        {
            Vector3 a = quad[i], b = quad[(i + 1) % 4];
            float za = Vector3.Dot(a - origin, forward), zb = Vector3.Dot(b - origin, forward);
            if (za >= near && za <= far) Include(a);
            if ((za < near && zb > near) || (za > near && zb < near)) Include(Vector3.LerpUnclamped(a, b, (near - za) / (zb - za)));
            if ((za < far && zb > far) || (za > far && zb < far)) Include(Vector3.LerpUnclamped(a, b, (far - za) / (zb - za)));
        }
        if (!any) return false;
        min = Vector2.Max(min, Vector2.zero);
        max = Vector2.Min(max, Vector2.one);
        if (max.x - min.x <= 0.0001f || max.y - min.y <= 0.0001f) return false;
        box = Rect.MinMaxRect(min.x, min.y, max.x, max.y);
        return true;

        void Include(Vector3 point)
        {
            var p = camera.WorldToViewportPoint(point);
            var uvPoint = new Vector2((p.x - uv.x) / uv.width, (p.y - uv.y) / uv.height);
            min = Vector2.Min(min, uvPoint);
            max = Vector2.Max(max, uvPoint);
            any = true;
        }
    }

    private sealed class Marker
    {
        internal readonly RectTransform Root;
        private readonly Image[] edges = new Image[4];
        private readonly RectTransform caption;
        private readonly TextMeshProUGUI text;

        internal Marker(OperatorAnnotations owner)
        {
            Root = NewRect("Fault box", owner.layer);
            for (int i = 0; i < edges.Length; i++)
            {
                var edge = NewRect("Edge", Root);
                edges[i] = edge.gameObject.AddComponent<Image>();
                edges[i].raycastTarget = false;
                Stretch(edge, i == 0 ? Vector2.up : i == 1 ? Vector2.zero : i == 2 ? Vector2.zero : Vector2.right,
                    i == 0 ? Vector2.one : i == 1 ? Vector2.right : i == 2 ? Vector2.up : Vector2.one);
                edge.pivot = i == 0 ? new Vector2(0.5f, 1) : i == 1 ? new Vector2(0.5f, 0) : i == 2 ? new Vector2(0, 0.5f) : new Vector2(1, 0.5f);
                edge.sizeDelta = i < 2 ? new Vector2(0, 2) : new Vector2(2, 0);
                edge.anchoredPosition = Vector2.zero;
            }
            caption = NewRect("Caption background", Root);
            var bg = caption.gameObject.AddComponent<Image>();
            bg.color = new Color(0.04f, 0.05f, 0.06f, 0.9f);
            bg.raycastTarget = false;
            text = owner.NewText("Label", caption, 16, TextAlignmentOptions.MidlineLeft);
            Stretch(text.rectTransform, Vector2.zero, Vector2.one);
            text.margin = new Vector4(5, 0, 5, 0);
        }

        internal void Show(Rect box, string label, Color color, Vector2 size)
        {
            Root.gameObject.SetActive(true);
            Stretch(Root, box.min, box.max);
            foreach (var edge in edges) edge.color = color;
            text.text = label;
            text.color = color;
            float w = Mathf.Min(size.x, Mathf.Clamp(text.preferredWidth + 5, 84, 330));
            bool above = (1 - box.yMax) * size.y >= 24;
            caption.anchorMin = caption.anchorMax = Vector2.up;
            caption.pivot = above ? Vector2.zero : Vector2.up;
            caption.anchoredPosition = new Vector2(Mathf.Min(0, (1 - box.xMin) * size.x - w), above ? 2 : -2);
            caption.sizeDelta = new Vector2(w, 22);
        }
    }

    private static RectTransform NewRect(string name, RectTransform parent)
    {
        var rect = new GameObject(name, typeof(RectTransform)).GetComponent<RectTransform>();
        rect.SetParent(parent, false);
        return rect;
    }

    private static void Stretch(RectTransform rect, Vector2 min, Vector2 max)
    {
        rect.anchorMin = min;
        rect.anchorMax = max;
        rect.offsetMin = rect.offsetMax = Vector2.zero;
    }

    private TextMeshProUGUI NewText(string name, RectTransform parent, int size, TextAlignmentOptions alignment)
    {
        var text = NewRect(name, parent).gameObject.AddComponent<TextMeshProUGUI>();
        if (font) text.font = font;
        text.fontSize = size;
        text.alignment = alignment;
        text.textWrappingMode = TextWrappingModes.NoWrap;
        text.overflowMode = TextOverflowModes.Ellipsis;
        text.richText = false;
        text.raycastTarget = false;
        return text;
    }
}
