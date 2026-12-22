using System;
using System.Linq;
using NUnit.Framework;
using UnityEngine;

public class SimulationParameterTests
{
    private GameObject decalPrefab;
    private GameObject soundZonePrefab;
    private GameObject tunnelPrefab;
    private GameObject cameraGroup;
    private Camera testCamera;

    [SetUp]
    public void SetUp()
    {
        SimulationRuntime.ResetRuntime(true);
        Config.ResetToDefault();

        decalPrefab = new GameObject("TestDecalPrefab");
        decalPrefab.transform.localScale = new Vector3(2f, 2f, 2f);
        decalPrefab.AddComponent<MeshFilter>();
        decalPrefab.AddComponent<MeshRenderer>();
        decalPrefab.AddComponent<DecalObject>();

        soundZonePrefab = new GameObject("TestSoundZonePrefab");
        soundZonePrefab.AddComponent<AudioSource>();
        soundZonePrefab.AddComponent<BoxCollider>();
        soundZonePrefab.AddComponent<AudioZone>();

        tunnelPrefab = new GameObject("TestTunnelPrefab");
        tunnelPrefab.tag = "SuiDao";

        cameraGroup = new GameObject("TestCameraGroup");
        var cameraObject = new GameObject("TestCamera");
        cameraObject.transform.SetParent(cameraGroup.transform);
        testCamera = cameraObject.AddComponent<Camera>();

        SimulationRuntime.SetBindings(
            decalPrefab,
            soundZonePrefab,
            tunnelPrefab,
            new[] { testCamera },
            cameraGroup);
    }

    [TearDown]
    public void TearDown()
    {
        SimulationRuntime.ResetRuntime(true);
        Config.ResetToDefault();
        DestroyImmediateSafe(decalPrefab);
        DestroyImmediateSafe(soundZonePrefab);
        DestroyImmediateSafe(tunnelPrefab);
        DestroyImmediateSafe(cameraGroup);
    }

    private static void DestroyImmediateSafe(UnityEngine.Object obj)
    {
        if (obj != null)
        {
            UnityEngine.Object.DestroyImmediate(obj);
        }
    }

    private static Config CreateValidConfig()
    {
        var config = Config.CreateDefault();
        config.name = "testConfig";
        config.interval = 0.25f;
        config.luminance = 2.0;
        config.length = 2;
        config.cameraHeight = 3.5;
        config.cameraAngle = 10.0;
        config.cameraFocal = 50.0;
        config.flawList.flaws.Add(new Flaw("crack1", "裂缝", 4f, 2.5f, 1.5f, "Crack/裂缝01.png"));
        config.flawList.flaws.Add(new Flaw("water1", "渗水", 9f, 1.25f, 2f, "Water/水渍2.png"));
        config.soundList.sounds.Add(new Sound("fan1", "非法声音", 2f, 8f, 0.35f, "fan.wav"));
        return config;
    }

    [Test]
    public void ApplyConfig_UpdatesDecalsSoundsTunnelAndCameraImmediately()
    {
        Config config = CreateValidConfig();

        SimulationRuntime.ApplyConfig(config);

        Assert.AreEqual(2, SimulationRuntime.SpawnedDecals.Count);
        Assert.AreEqual(1, SimulationRuntime.SpawnedSoundZones.Count);
        Assert.AreEqual(2, SimulationRuntime.SpawnedTunnelSegments.Count);
        Assert.AreEqual(2, Config.Instance.flawList.flaws.Count);

        // Flaw X is metres along the tunnel (world Z), Y is height (world Y).
        var crackObject = SimulationRuntime.SpawnedDecals[0];
        Assert.AreEqual(6.75f, crackObject.transform.position.x, 0.0001f);
        Assert.AreEqual(2.5f, crackObject.transform.position.y, 0.0001f);
        Assert.AreEqual(4f, crackObject.transform.position.z, 0.0001f);
        var crack = crackObject.GetComponent<DecalObject>();
        Assert.IsNotNull(crack);
        Assert.IsNotNull(crack.decalTexture);
        // Crack/裂缝01.png is 182x547 (portrait). Longest side = 2 * 1.5 = 3.
        Assert.AreEqual(3f, crack.transform.localScale.y, 0.001f);
        Assert.AreEqual(182f / 547f, crack.transform.localScale.x / crack.transform.localScale.y, 0.001f);
        Assert.AreEqual(3f, crack.transform.localScale.z, 0.001f);

        var waterObject = SimulationRuntime.SpawnedDecals[1];
        Assert.AreEqual(9f, waterObject.transform.position.z, 0.0001f);
        Assert.AreEqual(1.25f, waterObject.transform.position.y, 0.0001f);
        var water = waterObject.GetComponent<DecalObject>();
        // Water/水渍2.png is 527x482 (landscape). Longest side = 2 * 2 = 4.
        Assert.AreEqual(4f, water.transform.localScale.x, 0.001f);
        Assert.AreEqual(482f / 527f, water.transform.localScale.y / water.transform.localScale.x, 0.001f);

        // Sound size is mapped directly to normalized AudioSource.volume.
        var zone = SimulationRuntime.SpawnedSoundZones[0].GetComponent<AudioZone>();
        Assert.IsNotNull(zone);
        Assert.AreEqual(2f, zone.startX, 0.0001f);
        Assert.AreEqual(8f, zone.endX, 0.0001f);
        Assert.AreEqual(2f, zone.transform.position.z, 0.0001f);
        Assert.AreEqual(0.35f, zone.audioSource.volume, 0.0001f);

        Assert.AreEqual(3.5f, testCamera.transform.position.y, 0.0001f);
        Assert.AreEqual(10f, Mathf.DeltaAngle(0f, testCamera.transform.eulerAngles.x), 0.01f);
        float expectedFov = Mathf.Rad2Deg * (2f * Mathf.Atan(12f / 50f));
        Assert.AreEqual(expectedFov, testCamera.fieldOfView, 0.001f);
    }

    [Test]
    public void AnnotationTracksCommittedDecalsAcrossUpdatesAndImports()
    {
        SimulationRuntime.ApplyConfig(CreateValidConfig());
        var old = SimulationRuntime.SpawnedDecals[0].GetComponent<DecalObject>();
        Assert.AreEqual("裂缝 · crack1 · 4 m", OperatorAnnotations.ReadLabel(old));
        Assert.AreEqual("渗水 · water1 · 9 m", OperatorAnnotations.ReadLabel(SimulationRuntime.SpawnedDecals[1].GetComponent<DecalObject>()));

        string saved = SimulationRuntime.ExportJson();
        SimulationRuntime.SetFlawParameters("crack1", 12f, 4f, 2f);
        var replacement = SimulationRuntime.SpawnedDecals[0].GetComponent<DecalObject>();
        Assert.IsNull(OperatorAnnotations.ReadLabel(old));
        Assert.AreEqual("裂缝 · crack1 · 12 m", OperatorAnnotations.ReadLabel(replacement));
        Assert.AreEqual(4f, replacement.transform.position.y, 0.001f);
        Assert.AreEqual(4f, replacement.transform.localScale.y, 0.001f);

        SimulationRuntime.ImportJson(saved);
        Assert.IsNull(OperatorAnnotations.ReadLabel(replacement));
        Assert.AreEqual(2, SimulationRuntime.SpawnedDecals.Count);
        Assert.AreEqual("裂缝 · crack1 · 4 m", OperatorAnnotations.ReadLabel(SimulationRuntime.SpawnedDecals[0].GetComponent<DecalObject>()));
        Assert.AreEqual("渗水 · water1 · 9 m", OperatorAnnotations.ReadLabel(SimulationRuntime.SpawnedDecals[1].GetComponent<DecalObject>()));
    }

    [Test]
    public void ApplyConfig_Twice_DoesNotDuplicateObjectsOrConfigEntries()
    {
        Config config = CreateValidConfig();
        SimulationRuntime.ApplyConfig(config);
        SimulationRuntime.ApplyConfig(config);

        Assert.AreEqual(2, Config.Instance.flawList.flaws.Count);
        Assert.AreEqual(1, Config.Instance.soundList.sounds.Count);
        Assert.AreEqual(2, SimulationRuntime.SpawnedDecals.Count);
        Assert.AreEqual(1, SimulationRuntime.SpawnedSoundZones.Count);
        Assert.AreEqual(2, SimulationRuntime.SpawnedTunnelSegments.Count);

        int decalObjectCount = 0;
        foreach (var decal in UnityEngine.Object.FindObjectsOfType<DecalObject>(true))
        {
            if (decal.gameObject != decalPrefab)
            {
                decalObjectCount++;
            }
        }
        int audioZoneCount = 0;
        foreach (var zone in UnityEngine.Object.FindObjectsOfType<AudioZone>(true))
        {
            if (zone.gameObject != soundZonePrefab)
            {
                audioZoneCount++;
            }
        }
        Assert.AreEqual(2, decalObjectCount);
        Assert.AreEqual(1, audioZoneCount);
    }

    [Test]
    public void RuntimeParameterUpdates_RecomputeImmediatelyAndRejectInvalidAtomically()
    {
        SimulationRuntime.ApplyConfig(CreateValidConfig());

        SimulationRuntime.SetFlawParameters("crack1", 12f, 4f, 0.5f);
        var crackObject = SimulationRuntime.SpawnedDecals[0];
        Assert.AreEqual(12f, Config.Instance.GetFlawByName("crack1").xpos, 0.0001f);
        Assert.AreEqual(4f, Config.Instance.GetFlawByName("crack1").ypos, 0.0001f);
        Assert.AreEqual(12f, crackObject.transform.position.z, 0.0001f);
        Assert.AreEqual(4f, crackObject.transform.position.y, 0.0001f);
        var crack = crackObject.GetComponent<DecalObject>();
        Assert.AreEqual(1f, Mathf.Max(crack.transform.localScale.x, crack.transform.localScale.y), 0.001f);
        Assert.AreEqual(182f / 547f, crack.transform.localScale.x / crack.transform.localScale.y, 0.001f);

        GameObject crackObjectBefore = crackObject;
        Assert.Throws<SimulationValidationException>(() => SimulationRuntime.SetFlawParameters("crack1", -1f, 4f, 1f));
        Assert.AreEqual(12f, Config.Instance.GetFlawByName("crack1").xpos, 0.0001f);
        Assert.AreSame(crackObjectBefore, SimulationRuntime.SpawnedDecals[0]);

        SimulationRuntime.SetSoundParameters("fan1", 3f, 6f, 1f);
        var zone = SimulationRuntime.SpawnedSoundZones[0].GetComponent<AudioZone>();
        Assert.AreEqual(3f, zone.startX, 0.0001f);
        Assert.AreEqual(6f, zone.endX, 0.0001f);
        Assert.AreEqual(1f, zone.audioSource.volume, 0.0001f);

        Assert.Throws<SimulationValidationException>(() => SimulationRuntime.SetSoundParameters("fan1", 3f, 6f, 1.5f));
        Assert.AreEqual(1f, Config.Instance.GetSoundByName("fan1").rate, 0.0001f);

        Assert.AreEqual(2, SimulationRuntime.SpawnedTunnelSegments.Count);
        GameObject[] segmentsBefore = SimulationRuntime.SpawnedTunnelSegments.ToArray();
        SimulationRuntime.SetSceneParameters(0.2f, 3.0, 3, 4.5, 5.0, 40.0);
        Assert.AreEqual(3, SimulationRuntime.SpawnedTunnelSegments.Count);
        // The bound source prefab must survive ApplyConfig/rebuild, and the
        // rebuild must replace the 2 existing segments with 3 fresh instances.
        Assert.IsNotNull(tunnelPrefab);
        foreach (var current in SimulationRuntime.SpawnedTunnelSegments)
        {
            Assert.IsNotNull(current);
            Assert.AreNotSame(tunnelPrefab, current);
        }
        foreach (var previous in segmentsBefore)
        {
            Assert.IsTrue(previous == null, "Previous runtime tunnel segment should be destroyed on rebuild.");
        }
        Assert.AreEqual(4.5f, testCamera.transform.position.y, 0.0001f);
        Assert.AreEqual(3, Config.Instance.length);
    }

    [Test]
    public void InvalidInputs_AreRejectedUniformly()
    {
        Assert.IsFalse(SimulationParameterRules.TryParseFloat("", out _));
        Assert.IsFalse(SimulationParameterRules.TryParseFloat("NaN", out _));
        Assert.IsFalse(SimulationParameterRules.TryParseFloat("Infinity", out _));
        Assert.IsFalse(SimulationParameterRules.TryParseFloat("abc", out _));
        Assert.IsFalse(SimulationParameterRules.TryParseInt("1.5", out _));
        Assert.IsTrue(SimulationParameterRules.TryParseFloat("1.25", out float parsed));
        Assert.AreEqual(1.25f, parsed, 0.0001f);

        SimulationRuntime.ApplyConfig(CreateValidConfig());
        Config baseline = SimulationRuntime.CaptureConfig();
        int decalCount = SimulationRuntime.SpawnedDecals.Count;

        Action<Config>[] invalidMutations =
        {
            c => c.interval = 0f,
            c => c.length = 0,
            c => c.cameraFocal = 0.0,
            c => c.flawList.flaws[0].xpos = float.NaN,
            c => c.flawList.flaws[0].ypos = -1f,
            c => c.flawList.flaws[0].rate = 0f,
            c => c.flawList.flaws[0].name = "",
            c => c.flawList.flaws.Add(new Flaw("crack1", "裂缝", 1f, 1f, 1f, "Crack/裂缝02.png")),
            c => c.flawList.flaws[0].imageUrl = "../outside.png",
            c => c.soundList.sounds[0].endpos = c.soundList.sounds[0].startpos,
            c => c.soundList.sounds[0].rate = 1.01f,
            c => c.soundList.sounds.Add(new Sound("fan1", "非法声音", 1f, 2f, 0.5f, "fan.wav")),
        };

        foreach (var mutate in invalidMutations)
        {
            Config invalid = SimulationRuntime.CaptureConfig();
            mutate(invalid);
            Assert.IsFalse(SimulationRuntime.Validate(invalid).IsValid);
            Assert.Throws<SimulationValidationException>(() => SimulationRuntime.ApplyConfig(invalid));
            Assert.AreEqual(baseline.interval, Config.Instance.interval, 0.0001f);
            Assert.AreEqual(baseline.flawList.flaws.Count, Config.Instance.flawList.flaws.Count);
            Assert.AreEqual(decalCount, SimulationRuntime.SpawnedDecals.Count);
        }

        Assert.Throws<ArgumentOutOfRangeException>(() => SimulationParameterRules.NormalizeSoundVolume(1.2f));
        var decal = SimulationRuntime.SpawnedDecals[0].GetComponent<DecalObject>();
        Assert.Throws<ArgumentOutOfRangeException>(() => decal.SetScaleFactor(0f));
        var zone = SimulationRuntime.SpawnedSoundZones[0].GetComponent<AudioZone>();
        Assert.Throws<ArgumentOutOfRangeException>(() => zone.SetRange(5f, 5f));
        Assert.Throws<ArgumentOutOfRangeException>(() => zone.SetVolume(-0.1f));
    }

    [Test]
    public void JsonImportExport_RoundTripsAndRestoresTransactionallyWithoutDuplicates()
    {
        Config original = CreateValidConfig();
        SimulationRuntime.ApplyConfig(original);
        string exported = SimulationRuntime.ExportJson(true);
        Config snapshot = SimulationRuntime.CaptureConfig();

        // Change runtime state to something else.
        SimulationRuntime.SetSceneParameters(0.5f, 1.0, 1, 2.0, 0.0, 30.0);
        SimulationRuntime.RemoveFlaw("water1");
        Assert.AreEqual(1, SimulationRuntime.SpawnedDecals.Count);
        Assert.AreNotEqual(snapshot.length, Config.Instance.length);

        // Invalid JSON/mutations must leave current config and runtime objects intact.
        GameObject decalBefore = SimulationRuntime.SpawnedDecals[0];
        Assert.Throws<SimulationValidationException>(() => SimulationRuntime.ImportJson("{ broken"));
        Assert.IsFalse(SimulationRuntime.TryImportJson("{}", out string error));
        Assert.IsFalse(string.IsNullOrEmpty(error));
        Config invalidSnapshot = SimulationRuntime.CaptureConfig();
        invalidSnapshot.length = 0;
        Assert.Throws<SimulationValidationException>(() => SimulationRuntime.RestoreState(invalidSnapshot));

        Assert.AreEqual(1, Config.Instance.length);
        Assert.AreEqual(1, SimulationRuntime.SpawnedDecals.Count);
        Assert.AreSame(decalBefore, SimulationRuntime.SpawnedDecals[0]);
        Assert.IsTrue(decalBefore.activeSelf);

        // Restoring exported JSON returns to the captured state exactly.
        SimulationRuntime.ImportJson(exported);
        Assert.AreEqual(snapshot.length, Config.Instance.length);
        Assert.AreEqual(snapshot.cameraHeight, Config.Instance.cameraHeight, 0.0001);
        Assert.AreEqual(snapshot.flawList.flaws.Count, Config.Instance.flawList.flaws.Count);
        Assert.AreEqual(snapshot.soundList.sounds.Count, Config.Instance.soundList.sounds.Count);
        Assert.AreEqual(2, SimulationRuntime.SpawnedDecals.Count);
        Assert.AreEqual(1, SimulationRuntime.SpawnedSoundZones.Count);
        Assert.AreEqual(2, SimulationRuntime.SpawnedTunnelSegments.Count);
        Assert.AreEqual(exported, SimulationRuntime.ExportJson(true));

        // Importing the same payload again must not duplicate anything.
        SimulationRuntime.ImportJson(exported);
        Assert.AreEqual(2, Config.Instance.flawList.flaws.Count);
        Assert.AreEqual(2, SimulationRuntime.SpawnedDecals.Count);
        Assert.AreEqual(1, SimulationRuntime.SpawnedSoundZones.Count);

        // Explicit snapshot restore also works.
        SimulationRuntime.RestoreState(snapshot);
        Assert.AreEqual(exported, SimulationRuntime.ExportJson(true));
    }
}
