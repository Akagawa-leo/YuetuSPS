using System.IO;
using UnityEngine;
using UnityEditor;
using UnityEditor.SceneManagement;

public static class ReplaySetup
{
    const string ScenePath = "Assets/Scenes/ThreeDayReplay.unity";
    static T Load<T>(string path) where T : Object =>
        AssetDatabase.LoadAssetAtPath<T>("Assets/" + path) ?? throw new FileNotFoundException(path);

    static Renderer Make(string id, string image, string shader, Color tint)
    {
        var quad = GameObject.CreatePrimitive(PrimitiveType.Quad);
        quad.name = id;
        Object.DestroyImmediate(quad.GetComponent<Collider>());
        quad.transform.rotation = Quaternion.Euler(0, 90, 0);
        quad.transform.localScale = new Vector3(1.25f, 1.47f, 1);
        string path = "Assets/Data/" + id + ".mat";
        var mat = AssetDatabase.LoadAssetAtPath<Material>(path);
        if (!mat)
        {
            mat = new Material(Shader.Find(shader));
            AssetDatabase.CreateAsset(mat, path);
        }
        mat.shader = Shader.Find(shader);
        mat.mainTexture = Load<Texture2D>("Data/Flaw/" + image);
        if (mat.HasProperty("_Color")) mat.color = tint;
        EditorUtility.SetDirty(mat);
        var renderer = quad.GetComponent<Renderer>();
        renderer.sharedMaterial = mat;
        return renderer;
    }

    public static void Generate()
    {
        var scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
        RenderSettings.ambientMode = UnityEngine.Rendering.AmbientMode.Flat;
        RenderSettings.ambientLight = new Color(.55f,.55f,.55f);
        var prefab = Load<GameObject>("Prefab/SuiDao.prefab");
        for (int i = 0; i < 4; i++)
        {
            var section = (GameObject)PrefabUtility.InstantiatePrefab(prefab);
            section.transform.position = Vector3.forward * (i * SimulationParameterRules.TunnelSegmentLength);
            PrefabUtility.RecordPrefabInstancePropertyModifications(section.transform);
        }
        var replay = new GameObject("Replay").AddComponent<ThreeDayReplay>();
        replay.fixture = Load<TextAsset>("Data/ThreeDays.json");
        replay.labelFont = Load<Font>("Font/MSYH.TTC");
        replay.lens = new GameObject("SampleCamera").AddComponent<Camera>();
        replay.lens.tag = "MainCamera";
        replay.lens.fieldOfView = 45;
        replay.lens.clearFlags = CameraClearFlags.SolidColor;
        replay.lens.backgroundColor = new Color(.09f,.11f,.13f);
        replay.crack = Make("C001", "Crack/裂缝01.png", "Replay/Crack", Color.white);
        replay.water = Make("W001", "Water/水渍1.png", "Sprites/Default", new Color(.09f,.14f,.16f,.62f));
        replay.Show(1,0);
        AssetDatabase.SaveAssets();
        if (!EditorSceneManager.SaveScene(scene, ScenePath)) throw new IOException(ScenePath);
        EditorSceneManager.OpenScene(ScenePath);
        var loaded = Object.FindFirstObjectByType<ThreeDayReplay>();
        loaded.Export();
        Debug.Log("REPLAY_EXPORT_OK " + loaded.Output);
    }

    const string CheckKey = "Replay.BatchCheck";
    public static void CheckPlayback()
    {
        if (!Application.isBatchMode) return;
        Launch();
    }

    public static void Launch()
    {
        // Let the editor finish startup and search indexing before the domain reload.
        double ready = EditorApplication.timeSinceStartup + 2;
        void WhenReady()
        {
            if (EditorApplication.timeSinceStartup < ready || EditorApplication.isUpdating ||
                EditorApplication.isCompiling) return;
            EditorApplication.update -= WhenReady;
            if (Application.isBatchMode) SessionState.SetBool(CheckKey, true);
            Play();
        }
        EditorApplication.update += WhenReady;
    }

    [InitializeOnLoadMethod]
    static void ResumeCheck()
    {
        if (!Application.isBatchMode || !SessionState.GetBool(CheckKey, false)) return;
        int step = 0;
        EditorApplication.update += () =>
        {
            if (!EditorApplication.isPlaying || Time.frameCount < 5) return;
            try
            {
                var replay = Object.FindFirstObjectByType<ThreeDayReplay>();
                if (!replay.Bridge) throw new System.InvalidOperationException("Replay initialization failed");
                if (System.Array.IndexOf(System.Environment.GetCommandLineArgs(), "-captureA04Train") >= 0)
                {
                    A04TrainingCapture.Run(replay);
                    SessionState.SetBool(CheckKey, false);
                    EditorApplication.Exit(0);
                    return;
                }
                if (System.Array.IndexOf(System.Environment.GetCommandLineArgs(), "-captureA03") >= 0)
                {
                    A03SeepageCheck.CaptureSamples(replay);
                    SessionState.SetBool(CheckKey, false);
                    EditorApplication.Exit(0);
                    return;
                }
                if (System.Array.IndexOf(System.Environment.GetCommandLineArgs(), "-captureCalibration") >= 0)
                {
                    CalibrationCapture.Run(replay);
                    SessionState.SetBool(CheckKey,false);
                    EditorApplication.Exit(0);
                    return;
                }
                if (System.Array.IndexOf(System.Environment.GetCommandLineArgs(), "-verifyModes") >= 0)
                {
                    if(ThreeDayReplay.Soak) UnifiedIntegrationCheck.VerifySaved(replay.Rig.Detector.Root);
                    StageModeCheck.Run(replay);
                    SessionState.SetBool(CheckKey,false);
                    EditorApplication.Exit(0);
                    return;
                }
                if (System.Array.IndexOf(System.Environment.GetCommandLineArgs(), "-rebuildReports") >= 0)
                {
                    replay.Show(2,0);
                    if(RandomMonth.Mixed) RandomMonthCheck.RecheckMixed(replay);
                    else foreach(var dir in Directory.GetDirectories(replay.Bridge.StoreBase,"exp-*"))
                        Debug.Log("REBUILT "+replay.Bridge.ExportInspectionReports(Path.GetFileName(dir).Substring(4)));
                    SessionState.SetBool(CheckKey,false);
                    EditorApplication.Exit(0);
                    return;
                }
                if (System.Array.IndexOf(System.Environment.GetCommandLineArgs(), "-d08Mode") >= 0)
                {
                    if (!D08PatrolSuite.Tick(replay)) return;
                    SessionState.SetBool(CheckKey, false);
                    EditorApplication.Exit(0);
                    return;
                }
                if (System.Array.IndexOf(System.Environment.GetCommandLineArgs(), "-checkUnified") >= 0)
                {
                    if (!UnifiedIntegrationCheck.Tick(replay)) return;
                    SessionState.SetBool(CheckKey, false);
                    EditorApplication.Exit(0);
                    return;
                }
                if (System.Array.IndexOf(System.Environment.GetCommandLineArgs(), "-lengthTests") >= 0)
                {
                    if(step++==0)
                    {
                        LengthCheck.Run(replay);
                        if(System.Array.IndexOf(System.Environment.GetCommandLineArgs(), "-auditLength")>=0)
                            VisibleLengthAudit.Run(replay);
                    }
                    if (System.Array.IndexOf(System.Environment.GetCommandLineArgs(), "-checkC05") < 0)
                    {
                        SessionState.SetBool(CheckKey,false);
                        EditorApplication.Exit(0);
                        return;
                    }
                }
                if (System.Array.IndexOf(System.Environment.GetCommandLineArgs(), "-archiveRules") >= 0)
                {
                    ArchiveCheck.Run(replay);
                    SessionState.SetBool(CheckKey,false);
                    EditorApplication.Exit(0);
                    return;
                }
                if (System.Array.IndexOf(System.Environment.GetCommandLineArgs(), "-checkC05") >= 0)
                {
                    bool fault=System.Array.IndexOf(System.Environment.GetCommandLineArgs(),"-faultTest")>=0;
                    if (!(fault?StopFailureCheck.Tick(replay):AutoStopCheck.Tick(replay))) return;
                    SessionState.SetBool(CheckKey,false);
                    EditorApplication.Exit(0);
                    return;
                }
                if (System.Array.IndexOf(System.Environment.GetCommandLineArgs(), "-checkC04") >= 0)
                {
                    if (!DetectionCheck.Tick(replay)) return;
                    SessionState.SetBool(CheckKey, false);
                    EditorApplication.Exit(0);
                    return;
                }
                int d = new[] {1, 2, 3, 1}[step];
                replay.Show(d, 1);
                if (!replay.labelFont || replay.water.enabled != (d == 3) ||
                    Mathf.Abs(replay.crack.transform.localScale.y - 1.8f * ReplayGrowth.At(replay.FixedCrack,replay.Seconds)) > .001f)
                    throw new System.Exception("Replay state mismatch");
                if (++step < 4) return;
                if (System.Array.IndexOf(System.Environment.GetCommandLineArgs(), "-checkC01") >= 0)
                    PlacementCheck.Run(replay);
                else if (System.Array.IndexOf(System.Environment.GetCommandLineArgs(), "-checkC02") >= 0)
                    GrowthCheck.Run(replay);
                else if (System.Array.IndexOf(System.Environment.GetCommandLineArgs(), "-checkA02") >= 0)
                    A02CoupledCheck.Run(replay);
                else if (System.Array.IndexOf(System.Environment.GetCommandLineArgs(), "-checkC03") >= 0)
                {
                    CartCheck.Run(replay);
                    PlacementCheck.Run(replay);
                }
                else replay.Export();
                Debug.Log("REPLAY_PLAYMODE_OK");
                SessionState.SetBool(CheckKey, false);
                EditorApplication.Exit(0);
            }
            catch (System.Exception ex)
            {
                Debug.LogException(ex);
                SessionState.SetBool(CheckKey, false);
                EditorApplication.Exit(1);
            }
        };
    }

    [MenuItem("Demo/Play Unified Patrol (A+B+C)")]
    [MenuItem("Demo/Play Three Day Replay")]
    public static void Play()
    {
        if (EditorApplication.isPlayingOrWillChangePlaymode ||
            !EditorSceneManager.SaveCurrentModifiedScenesIfUserWantsTo()) return;
        EditorSceneManager.OpenScene(ScenePath);
        EditorApplication.EnterPlaymode();
    }
}
