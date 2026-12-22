using NUnit.Framework;
using TMPro;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;
using UnityEngine.UI;

public sealed class OperatorAnnotationsTests
{
    private GameObject root;
    private Camera camera;

    [SetUp]
    public void Setup()
    {
        root = new GameObject("Test camera");
        camera = root.AddComponent<Camera>();
        camera.orthographic = true;
        camera.orthographicSize = 1;
        camera.aspect = 1;
        camera.farClipPlane = 20;
    }

    [TearDown]
    public void Cleanup() => Object.DestroyImmediate(root);

    private static Vector3[] Quad(float left, float right, float z) => new[] {
        new Vector3(left, -0.5f, z), new Vector3(right, -0.5f, z),
        new Vector3(right, 0.5f, z), new Vector3(left, 0.5f, z)
    };

    [Test]
    public void ProjectionClampsPartiallyVisibleBox()
    {
        Assert.IsTrue(OperatorAnnotations.TryProject(camera, Quad(0, 2, 3), new Rect(0, 0, 1, 1), out var box));
        Assert.That(box.xMin, Is.EqualTo(0.5f).Within(0.001f));
        Assert.That(box.xMax, Is.EqualTo(1f).Within(0.001f));
        Assert.That(box.yMin, Is.EqualTo(0.25f).Within(0.001f));
    }

    [Test]
    public void ProjectionRejectsOffscreenBehindAndOutOfDepth()
    {
        var uv = new Rect(0, 0, 1, 1);
        Assert.IsFalse(OperatorAnnotations.TryProject(camera, Quad(2, 3, 3), uv, out _));
        Assert.IsFalse(OperatorAnnotations.TryProject(camera, Quad(-0.5f, 0.5f, -3), uv, out _));
        Assert.IsFalse(OperatorAnnotations.TryProject(camera, Quad(-0.5f, 0.5f, 30), uv, out _));
    }

    [Test]
    public void OverlayIsOptInAndOnlyAttachedToHumanUiWithoutReplacingFeeds()
    {
        var controller = root.AddComponent<CameraSwitch>();
        var primary = NewScreen(0);
        var secondary = NewScreen(1);
        var capture = new RenderTexture(16, 16, 0);
        try
        {
            camera.targetTexture = capture;
            primary.texture = secondary.texture = capture;
            Assert.IsNull(OperatorAnnotations.Attach(controller, primary, primary, null));
            var overlay = OperatorAnnotations.Attach(controller, primary, secondary, null);
            Assert.IsNotNull(overlay);
            Assert.AreEqual(RenderMode.ScreenSpaceOverlay, overlay.OperatorCanvas.renderMode);
            Assert.AreEqual(0, overlay.OperatorCanvas.targetDisplay);
            Assert.IsNull(overlay.OperatorCanvas.worldCamera);
            Assert.IsNull(overlay.OperatorCanvas.transform.parent);
            var layer = overlay.OperatorCanvas.transform.Find("Primary camera image area/Operator fault markers").gameObject;
            Assert.IsFalse(layer.activeSelf);
            var toggle = overlay.OperatorCanvas.GetComponentInChildren<Button>();
            toggle.onClick.Invoke();
            Assert.IsTrue(layer.activeSelf);
            Assert.AreSame(capture, camera.targetTexture);
            Assert.AreSame(capture, primary.texture);
            Assert.AreSame(capture, secondary.texture);
            Assert.AreEqual(0, secondary.transform.childCount);
            Assert.AreEqual(0, primary.transform.childCount);
            toggle.onClick.Invoke();
            Assert.IsFalse(layer.activeSelf);
        }
        finally
        {
            camera.targetTexture = null;
            Object.DestroyImmediate(capture);
        }
    }

    [Test]
    public void SampleSceneBindsAFontWithChineseAnnotationGlyphs()
    {
        const string path = "Assets/Scenes/SampleScene.unity";
        var scene = SceneManager.GetSceneByPath(path);
        bool openedForTest = !scene.isLoaded;
        if (openedForTest) scene = EditorSceneManager.OpenScene(path, OpenSceneMode.Additive);
        try
        {
            CameraSwitch controller = null;
            foreach (var sceneRoot in scene.GetRootGameObjects())
            {
                controller = sceneRoot.GetComponentInChildren<CameraSwitch>(true);
                if (controller) break;
            }
            Assert.IsNotNull(controller);
            var field = new SerializedObject(controller).FindProperty("annotationFont");
            var fontSource = field.objectReferenceValue as Font;
            Assert.IsNotNull(fontSource, "The annotation UI needs an explicit Chinese font in SampleScene.");
            var overlay = OperatorAnnotations.Attach(controller, NewScreen(0), NewScreen(1), null, fontSource);
            Assert.IsNotNull(overlay);
            var label = overlay.OperatorCanvas.GetComponentInChildren<TextMeshProUGUI>(true);
            Assert.AreEqual("辅助标注：关", label.text);
            const string text = "辅助标注：关辅助标注：开裂缝渗水测试裂缝测试渗水 · 6.5 m";
            bool supported = label.font.HasCharacters(text, out uint[] missing, true, true);
            Assert.IsTrue(supported, "Missing code points: " + string.Join(",", missing ?? new uint[0]));
        }
        finally { if (openedForTest) EditorSceneManager.CloseScene(scene, true); }
    }

    private RawImage NewScreen(int targetDisplay)
    {
        var go = new GameObject("Test Canvas", typeof(RectTransform), typeof(Canvas));
        go.transform.SetParent(root.transform);
        go.GetComponent<Canvas>().targetDisplay = targetDisplay;
        var raw = new GameObject("Test image", typeof(RectTransform), typeof(RawImage));
        raw.transform.SetParent(go.transform);
        return raw.GetComponent<RawImage>();
    }
}
