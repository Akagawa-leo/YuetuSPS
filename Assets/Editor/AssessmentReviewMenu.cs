using System.IO;
using UnityEditor;
using UnityEngine;
using Yuetu.Inspection;

// Local acceptance shortcut. Uses the same panel and saved archive as the review checklist.
public static class AssessmentReviewMenu
{
    const string MenuPath = "Demo/Review Saved Assessment";
    const string ObjectName = "Assessment Review (local sample)";
    const string Experiment = "60e760d3bbaa4ead9036338b440cf6bd";
    const string ArchiveId = "A-d13123b6d4eb497baeb449ba5ee0b862";

    [MenuItem(MenuPath, true)]
    static bool CanOpen() => EditorApplication.isPlaying && !Application.isBatchMode;

    [MenuItem(MenuPath)]
    static void Open()
    {
        if (!CanOpen()) return;
        var store = Path.GetFullPath(Path.Combine(Application.dataPath,
            "../LocalData/验证记录/JointV2/Inspection"));
        if (!Directory.Exists(Path.Combine(store, "exp-" + Experiment)))
        {
            EditorUtility.DisplayDialog("缺少审阅样例", "未找到本次 Joint3 验收保存的档案。不会创建空档案。", "确定");
            return;
        }
        if (GameObject.Find(ObjectName)) return;

        var host = new GameObject(ObjectName);
        var panel = host.AddComponent<ComparisonPanel>();
        panel.basePath = store;
        panel.labelFont = AssetDatabase.LoadAssetAtPath<Font>("Assets/Font/MSYH.TTC");
        panel.source = Source.Inference;
        panel.experiment = Experiment;
        panel.archive = ArchiveId;
        panel.earlier = "2026-01-02";
        panel.later = "2026-01-03";
        panel.onClose = () => Object.Destroy(host);
    }
}
