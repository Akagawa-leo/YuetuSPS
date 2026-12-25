using System;
using System.Collections.Generic;
using System.IO;
using UnityEngine;

/// <summary>
/// UI-independent runtime API for simulation parameters. All mutations are
/// validated first and applied immediately (no AI, physics or time-based
/// simulation). Applying or restoring a configuration replaces runtime
/// generated objects instead of appending them, so repeated applies do not
/// produce duplicates. If validation or object creation fails the previous
/// configuration and generated objects remain untouched.
/// </summary>
public static class SimulationRuntime
{
    private static GameObject decalPrefab;
    private static GameObject soundZonePrefab;
    private static GameObject tunnelSegmentPrefab;
    private static GameObject cameraGroup;
    private static Transform generatedRoot;
    private static readonly List<Camera> registeredCameras = new List<Camera>();

    private static readonly List<GameObject> spawnedDecals = new List<GameObject>();
    private static readonly List<GameObject> spawnedSoundZones = new List<GameObject>();
    private static readonly List<GameObject> spawnedTunnelSegments = new List<GameObject>();

    public static IReadOnlyList<GameObject> SpawnedDecals
    {
        get { return spawnedDecals; }
    }

    public static IReadOnlyList<GameObject> SpawnedSoundZones
    {
        get { return spawnedSoundZones; }
    }

    public static IReadOnlyList<GameObject> SpawnedTunnelSegments
    {
        get { return spawnedTunnelSegments; }
    }

    private sealed class PendingState
    {
        public List<GameObject> decals = new List<GameObject>();
        public List<GameObject> soundZones = new List<GameObject>();
        public List<GameObject> tunnelSegments = new List<GameObject>();
        public bool replaceDecals;
        public bool replaceSoundZones;
        public bool replaceTunnel;
    }

    #region Scene bindings (called by existing scene controls or code/tests)

    public static void RegisterDecalPrefab(GameObject prefab)
    {
        if (prefab != null)
        {
            decalPrefab = prefab;
        }
    }

    public static void RegisterSoundZone(GameObject prefab, GameObject cameraGroupObject)
    {
        if (prefab != null)
        {
            soundZonePrefab = prefab;
        }
        if (cameraGroupObject != null)
        {
            cameraGroup = cameraGroupObject;
        }
    }

    public static void RegisterTunnelPrefab(GameObject prefab)
    {
        if (prefab != null)
        {
            tunnelSegmentPrefab = prefab;
        }
    }

    public static void RegisterCameras(Camera[] cameras)
    {
        registeredCameras.Clear();
        if (cameras != null)
        {
            for (int i = 0; i < cameras.Length; i++)
            {
                if (cameras[i] != null)
                {
                    registeredCameras.Add(cameras[i]);
                }
            }
        }
    }

    /// <summary>
    /// Explicitly sets all runtime bindings. Passing null clears a binding.
    /// Useful for code/tests that do not rely on the scene UI components.
    /// </summary>
    public static void SetBindings(
        GameObject decalPrefabObject,
        GameObject soundZonePrefabObject,
        GameObject tunnelSegmentPrefabObject,
        Camera[] cameras,
        GameObject cameraGroupObject,
        Transform root = null)
    {
        decalPrefab = decalPrefabObject;
        soundZonePrefab = soundZonePrefabObject;
        tunnelSegmentPrefab = tunnelSegmentPrefabObject;
        cameraGroup = cameraGroupObject;
        generatedRoot = root;
        RegisterCameras(cameras);
    }

    /// <summary>
    /// Destroys runtime generated objects and clears bindings/static state.
    /// Intended for tests and scene shutdown.
    /// </summary>
    public static void ResetRuntime(bool destroyGeneratedObjects = true)
    {
        if (destroyGeneratedObjects)
        {
            var all = new List<GameObject>();
            all.AddRange(spawnedDecals);
            all.AddRange(spawnedSoundZones);
            all.AddRange(spawnedTunnelSegments);
            DestroyObjects(all);
        }
        spawnedDecals.Clear();
        spawnedSoundZones.Clear();
        spawnedTunnelSegments.Clear();
        registeredCameras.Clear();
        decalPrefab = null;
        soundZonePrefab = null;
        tunnelSegmentPrefab = null;
        cameraGroup = null;
        generatedRoot = null;
    }

    #endregion

    #region Validation, capture, apply, JSON

    public static SimulationValidationResult Validate(Config config)
    {
        return SimulationParameterValidator.Validate(config);
    }

    /// <summary>
    /// Returns a deep copy of the currently active configuration.
    /// </summary>
    public static Config CaptureConfig()
    {
        return CloneConfig(Config.Instance);
    }

    public static Config CaptureState()
    {
        return CaptureConfig();
    }

    public static string ExportJson(bool pretty = true)
    {
        return JsonUtility.ToJson(Config.Instance, pretty);
    }

    /// <summary>
    /// Parses, validates and transactionally applies a JSON configuration.
    /// Invalid JSON or invalid parameters throw
    /// <see cref="SimulationValidationException"/> and leave the previous
    /// state unchanged.
    /// </summary>
    public static void ImportJson(string json)
    {
        if (string.IsNullOrWhiteSpace(json))
        {
            throw new SimulationValidationException("Config JSON must not be empty.");
        }

        Config parsed;
        try
        {
            parsed = JsonUtility.FromJson<Config>(json);
        }
        catch (Exception ex)
        {
            throw new SimulationValidationException("Invalid config JSON: " + ex.Message);
        }
        if (parsed == null)
        {
            throw new SimulationValidationException("Invalid config JSON: parsed config is null.");
        }

        ApplyConfig(parsed);
    }

    public static bool TryImportJson(string json, out string error)
    {
        try
        {
            ImportJson(json);
            error = null;
            return true;
        }
        catch (Exception ex)
        {
            error = ex.Message;
            return false;
        }
    }

    /// <summary>
    /// Validates and transactionally applies a full configuration, rebuilding
    /// runtime objects (tunnel, decals, sound zones, cameras) immediately.
    /// </summary>
    public static void ApplyConfig(Config config)
    {
        if (config == null)
        {
            throw new SimulationValidationException("Config must not be null.");
        }

        Config candidate = CloneConfig(config);
        NormalizeLists(candidate);
        SimulationParameterValidator.ThrowIfInvalid(candidate);

        PendingState pending = BuildPendingState(candidate);
        try
        {
            Commit(pending, candidate);
        }
        catch
        {
            DestroyObjects(pending.decals);
            DestroyObjects(pending.soundZones);
            DestroyObjects(pending.tunnelSegments);
            throw;
        }
    }

    public static void RestoreState(Config snapshot)
    {
        ApplyConfig(snapshot);
    }

    public static void RestoreState(string json)
    {
        ImportJson(json);
    }

    #endregion

    #region Public runtime parameter updates

    public static void AddFlaw(Flaw flaw)
    {
        if (flaw == null)
        {
            throw new SimulationValidationException("Flaw must not be null.");
        }
        Config candidate = CaptureConfig();
        NormalizeLists(candidate);
        candidate.flawList.flaws.Add(CloneFlaw(flaw));
        ApplyConfig(candidate);
    }

    public static void UpdateFlaw(string name, Flaw updated)
    {
        if (updated == null)
        {
            throw new SimulationValidationException("Flaw must not be null.");
        }
        Config candidate = CaptureConfig();
        NormalizeLists(candidate);
        int index = FindFlawIndex(candidate, name);
        candidate.flawList.flaws[index] = CloneFlaw(updated);
        ApplyConfig(candidate);
    }

    public static void SetFlawParameters(string name, float xpos, float ypos, float rate)
    {
        Config candidate = CaptureConfig();
        NormalizeLists(candidate);
        int index = FindFlawIndex(candidate, name);
        var flaw = candidate.flawList.flaws[index];
        flaw.xpos = xpos;
        flaw.ypos = ypos;
        flaw.rate = rate;
        ApplyConfig(candidate);
    }

    public static void RemoveFlaw(string name)
    {
        Config candidate = CaptureConfig();
        NormalizeLists(candidate);
        int index = FindFlawIndex(candidate, name);
        candidate.flawList.flaws.RemoveAt(index);
        ApplyConfig(candidate);
    }

    public static void AddSound(Sound sound)
    {
        if (sound == null)
        {
            throw new SimulationValidationException("Sound must not be null.");
        }
        Config candidate = CaptureConfig();
        NormalizeLists(candidate);
        candidate.soundList.sounds.Add(CloneSound(sound));
        ApplyConfig(candidate);
    }

    public static void UpdateSound(string name, Sound updated)
    {
        if (updated == null)
        {
            throw new SimulationValidationException("Sound must not be null.");
        }
        Config candidate = CaptureConfig();
        NormalizeLists(candidate);
        int index = FindSoundIndex(candidate, name);
        candidate.soundList.sounds[index] = CloneSound(updated);
        ApplyConfig(candidate);
    }

    public static void SetSoundParameters(string name, float startpos, float endpos, float normalizedVolume)
    {
        Config candidate = CaptureConfig();
        NormalizeLists(candidate);
        int index = FindSoundIndex(candidate, name);
        var sound = candidate.soundList.sounds[index];
        sound.startpos = startpos;
        sound.endpos = endpos;
        sound.rate = normalizedVolume;
        ApplyConfig(candidate);
    }

    public static void RemoveSound(string name)
    {
        Config candidate = CaptureConfig();
        NormalizeLists(candidate);
        int index = FindSoundIndex(candidate, name);
        candidate.soundList.sounds.RemoveAt(index);
        ApplyConfig(candidate);
    }

    public static void SetSceneParameters(
        float interval,
        double luminance,
        int length,
        double cameraHeight,
        double cameraAngle,
        double cameraFocal)
    {
        Config candidate = CaptureConfig();
        candidate.interval = interval;
        candidate.luminance = luminance;
        candidate.length = length;
        candidate.cameraHeight = cameraHeight;
        candidate.cameraAngle = cameraAngle;
        candidate.cameraFocal = cameraFocal;
        ApplyConfig(candidate);
    }

    #endregion

    #region Tunnel and camera helpers for existing scene controls

    /// <summary>
    /// Rebuilds only tunnel segments from the current configuration, replacing
    /// existing runtime segments (no duplicates).
    /// </summary>
    public static void RebuildTunnel()
    {
        if (tunnelSegmentPrefab == null)
        {
            return;
        }
        Config config = CloneConfig(Config.Instance);
        NormalizeLists(config);
        SimulationParameterValidator.ThrowIfInvalid(config);
        var fresh = new List<GameObject>();
        try
        {
            BuildTunnelSegments(fresh, config);
        }
        catch
        {
            DestroyObjects(fresh);
            throw;
        }
        ReplaceTunnelSegments(fresh);
    }

    public static void ApplyCameraSettings(Camera[] cameras, Config config)
    {
        if (config == null)
        {
            throw new SimulationValidationException("Config must not be null.");
        }
        SimulationParameterValidator.ThrowIfInvalid(config);
        ApplyCameraSettingsInternal(cameras, config);
    }

    public static Vector3 ComputeDecalWorldPosition(float xpos, float ypos)
    {
        return SimulationParameterRules.ComputeDecalWorldPosition(xpos, ypos);
    }

    public static Vector3 ComputeDecalScale(Vector3 nativeScale, float scaleFactor, int textureWidth, int textureHeight)
    {
        return SimulationParameterRules.ComputeDecalScale(nativeScale, scaleFactor, textureWidth, textureHeight);
    }

    public static float NormalizeSoundVolume(float volume)
    {
        return SimulationParameterRules.NormalizeSoundVolume(volume);
    }

    #endregion

    #region Implementation details

    private static PendingState BuildPendingState(Config candidate)
    {
        var pending = new PendingState();
        pending.replaceDecals = decalPrefab != null;
        pending.replaceSoundZones = soundZonePrefab != null;
        pending.replaceTunnel = tunnelSegmentPrefab != null;

        if (pending.replaceTunnel)
        {
            BuildTunnelSegments(pending.tunnelSegments, candidate);
        }
        if (pending.replaceDecals)
        {
            BuildDecalObjects(pending.decals, candidate);
        }
        if (pending.replaceSoundZones)
        {
            BuildSoundZones(pending.soundZones, candidate);
        }
        return pending;
    }

    private static void Commit(PendingState pending, Config candidate)
    {
        ApplyCameraSettingsInternal(registeredCameras.ToArray(), candidate);
        Config.Instance = candidate;

        if (pending.replaceDecals)
        {
            ReplaceTracked(spawnedDecals, pending.decals);
            // Register only committed, textured instances. UI adds, API updates and JSON imports all reach here.
            for (int i = 0; i < spawnedDecals.Count; i++)
            {
                var decal = spawnedDecals[i].GetComponent<DecalObject>();
                var flaw = candidate.flawList.flaws[i];
                if (decal != null && decal.decalTexture != null)
                    OperatorAnnotations.Track(decal, flaw.name, flaw.type == "渗水", flaw.xpos);
            }
        }
        if (pending.replaceSoundZones)
        {
            ReplaceTracked(spawnedSoundZones, pending.soundZones);
        }
        if (pending.replaceTunnel)
        {
            ReplaceTunnelSegments(pending.tunnelSegments);
        }
    }

    private static void ReplaceTracked(List<GameObject> tracked, List<GameObject> fresh)
    {
        var old = new List<GameObject>(tracked);
        tracked.Clear();
        tracked.AddRange(fresh);
        DestroyObjects(old);
    }

    private static void ReplaceTunnelSegments(List<GameObject> fresh)
    {
        var newSet = new HashSet<GameObject>(fresh);
        var old = new List<GameObject>(spawnedTunnelSegments);
        try
        {
            foreach (var tagged in GameObject.FindGameObjectsWithTag("SuiDao"))
            {
                if (tagged == null || tagged == tunnelSegmentPrefab)
                {
                    continue;
                }
                if (!newSet.Contains(tagged) && !old.Contains(tagged))
                {
                    old.Add(tagged);
                }
            }
        }
        catch (UnityException)
        {
            // The project tag is normally present; if not, tracked segments are
            // still replaced correctly.
        }

        spawnedTunnelSegments.Clear();
        spawnedTunnelSegments.AddRange(fresh);
        DestroyObjects(old);
    }

    private static void BuildTunnelSegments(List<GameObject> target, Config config)
    {
        for (int i = 0; i < config.length; i++)
        {
            var position = new Vector3(0f, 0f, i * SimulationParameterRules.TunnelSegmentLength);
            GameObject item = InstantiateAt(tunnelSegmentPrefab, position, Quaternion.identity);
            Light[] lights = item.GetComponentsInChildren<Light>(true);
            for (int j = 0; j < lights.Length; j++)
            {
                lights[j].intensity = (float)config.luminance;
            }
            target.Add(item);
        }
    }

    private static void BuildDecalObjects(List<GameObject> target, Config config)
    {
        string baseFolder = ResolveFlawBaseFolder();
        var flaws = config.flawList != null && config.flawList.flaws != null
            ? config.flawList.flaws
            : new List<Flaw>();

        for (int i = 0; i < flaws.Count; i++)
        {
            var flaw = flaws[i];
            Vector3 position = SimulationParameterRules.ComputeDecalWorldPosition(flaw.xpos, flaw.ypos);
            GameObject item = InstantiateAt(decalPrefab, position, Quaternion.Euler(0f, 90f, 0f));
            item.name = "Flaw_" + flaw.name;

            var decal = item.GetComponent<DecalObject>();
            if (decal == null)
            {
                decal = item.AddComponent<DecalObject>();
            }

            Texture2D texture = TryLoadFlawTexture(baseFolder, flaw.imageUrl);
            if (texture != null)
            {
                decal.SetDecalTexture(texture);
            }
            decal.SetScaleFactor(flaw.rate);
            target.Add(item);
        }
    }

    private static void BuildSoundZones(List<GameObject> target, Config config)
    {
        string baseFolder = ResolveSoundBaseFolder();
        var sounds = config.soundList != null && config.soundList.sounds != null
            ? config.soundList.sounds
            : new List<Sound>();

        for (int i = 0; i < sounds.Count; i++)
        {
            var sound = sounds[i];
            GameObject item = InstantiateAt(soundZonePrefab, Vector3.zero, Quaternion.identity);
            item.name = "Sound_" + sound.name;

            var zone = item.GetComponent<AudioZone>();
            if (zone == null)
            {
                zone = item.AddComponent<AudioZone>();
            }

            zone.SetRange(sound.startpos, sound.endpos);
            zone.SetCameraGroup(cameraGroup);
            zone.SetVolume(sound.rate);

            AudioClip clip = TryLoadAudioClip(baseFolder, sound.soundUrl);
            if (clip != null)
            {
                zone.EnsureInitialized();
                if (zone.audioSource != null)
                {
                    zone.audioSource.clip = clip;
                }
            }
            target.Add(item);
        }
    }

    private static GameObject InstantiateAt(GameObject prefab, Vector3 position, Quaternion rotation)
    {
        GameObject item = generatedRoot != null
            ? UnityEngine.Object.Instantiate(prefab, position, rotation, generatedRoot)
            : UnityEngine.Object.Instantiate(prefab, position, rotation);
        item.transform.position = position;
        item.transform.rotation = rotation;
        return item;
    }

    private static void ApplyCameraSettingsInternal(Camera[] cameras, Config config)
    {
        if (cameras == null)
        {
            return;
        }
        for (int i = 0; i < cameras.Length; i++)
        {
            Camera cam = cameras[i];
            if (cam == null)
            {
                continue;
            }
            Vector3 position = cam.transform.position;
            cam.transform.position = new Vector3(position.x, (float)config.cameraHeight, position.z);
            Vector3 euler = cam.transform.rotation.eulerAngles;
            cam.transform.rotation = Quaternion.Euler((float)config.cameraAngle, euler.y, euler.z);
            float radian = 2f * Mathf.Atan(12f / (float)config.cameraFocal);
            cam.fieldOfView = Mathf.Rad2Deg * radian;
        }
    }

    private static string ResolveFlawBaseFolder()
    {
        if (FlawImageManager.Instance != null && !string.IsNullOrEmpty(FlawImageManager.Instance.baseFolder))
        {
            return FlawImageManager.Instance.baseFolder;
        }
#if UNITY_EDITOR
        return Path.Combine(Application.dataPath, "Data/Flaw");
#else
        return Path.Combine(Environment.CurrentDirectory, "Data/Flaw");
#endif
    }

    private static string ResolveSoundBaseFolder()
    {
        if (SoundManager.Instance != null && !string.IsNullOrEmpty(SoundManager.Instance.soundFolderPath))
        {
            return SoundManager.Instance.soundFolderPath;
        }
#if UNITY_EDITOR
        return Path.Combine(Application.dataPath, "Data/Sound");
#else
        return Path.Combine(Environment.CurrentDirectory, "Data/Sound");
#endif
    }

    private static Texture2D TryLoadFlawTexture(string baseFolder, string relativePath)
    {
        try
        {
            string path = Path.Combine(baseFolder, relativePath.Replace('/', Path.DirectorySeparatorChar));
            if (!File.Exists(path))
            {
                Debug.LogWarning("SimulationRuntime: flaw image not found: " + path);
                return null;
            }
            byte[] fileData = File.ReadAllBytes(path);
            var texture = new Texture2D(2, 2);
            if (!texture.LoadImage(fileData))
            {
                Debug.LogWarning("SimulationRuntime: failed to decode flaw image: " + path);
                return null;
            }
            return texture;
        }
        catch (Exception ex)
        {
            Debug.LogWarning("SimulationRuntime: failed to load flaw image: " + ex.Message);
            return null;
        }
    }

    private static AudioClip TryLoadAudioClip(string baseFolder, string relativePath)
    {
        // Avoid blocking the editor during EditMode operations. In play mode
        // SoundManager loads clips through UnityWebRequest as before.
        if (!Application.isPlaying || SoundManager.Instance == null)
        {
            return null;
        }
        try
        {
            string path = Path.Combine(baseFolder, relativePath.Replace('/', Path.DirectorySeparatorChar));
            if (!File.Exists(path))
            {
                Debug.LogWarning("SimulationRuntime: sound file not found: " + path);
                return null;
            }
            return SoundManager.Instance.LoadAudioClip(path);
        }
        catch (Exception ex)
        {
            Debug.LogWarning("SimulationRuntime: failed to load sound: " + ex.Message);
            return null;
        }
    }

    private static void DestroyObjects(List<GameObject> objects)
    {
        if (objects == null)
        {
            return;
        }
        for (int i = 0; i < objects.Count; i++)
        {
            GameObject obj = objects[i];
            if (obj == null)
            {
                continue;
            }
            // Retirement must clear markers immediately, even for inactive decals that never receive OnDestroy.
            if (obj.TryGetComponent<DecalObject>(out var decal)) OperatorAnnotations.Untrack(decal);
            obj.SetActive(false);
            if (Application.isPlaying)
            {
                UnityEngine.Object.Destroy(obj);
            }
            else
            {
                UnityEngine.Object.DestroyImmediate(obj);
            }
        }
    }

    private static int FindFlawIndex(Config config, string name)
    {
        if (config.flawList == null || config.flawList.flaws == null)
        {
            throw new SimulationValidationException("Flaw '" + name + "' was not found.");
        }
        for (int i = 0; i < config.flawList.flaws.Count; i++)
        {
            var flaw = config.flawList.flaws[i];
            if (flaw != null && flaw.name == name)
            {
                return i;
            }
        }
        throw new SimulationValidationException("Flaw '" + name + "' was not found.");
    }

    private static int FindSoundIndex(Config config, string name)
    {
        if (config.soundList == null || config.soundList.sounds == null)
        {
            throw new SimulationValidationException("Sound '" + name + "' was not found.");
        }
        for (int i = 0; i < config.soundList.sounds.Count; i++)
        {
            var sound = config.soundList.sounds[i];
            if (sound != null && sound.name == name)
            {
                return i;
            }
        }
        throw new SimulationValidationException("Sound '" + name + "' was not found.");
    }

    private static void NormalizeLists(Config config)
    {
        if (config == null)
        {
            return;
        }
        if (config.flawList == null)
        {
            config.flawList = new FlawList();
        }
        if (config.flawList.flaws == null)
        {
            config.flawList.flaws = new List<Flaw>();
        }
        if (config.soundList == null)
        {
            config.soundList = new SoundList();
        }
        if (config.soundList.sounds == null)
        {
            config.soundList.sounds = new List<Sound>();
        }
    }

    private static Config CloneConfig(Config source)
    {
        if (source == null)
        {
            return null;
        }
        var copy = new Config();
        copy.url = source.url;
        copy.interval = source.interval;
        copy.name = source.name;
        copy.luminance = source.luminance;
        copy.length = source.length;
        copy.cameraHeight = source.cameraHeight;
        copy.cameraAngle = source.cameraAngle;
        copy.cameraFocal = source.cameraFocal;
        copy.flawList = new FlawList();
        copy.flawList.flaws = new List<Flaw>();
        if (source.flawList != null && source.flawList.flaws != null)
        {
            for (int i = 0; i < source.flawList.flaws.Count; i++)
            {
                var flaw = source.flawList.flaws[i];
                copy.flawList.flaws.Add(flaw == null ? null : CloneFlaw(flaw));
            }
        }
        copy.soundList = new SoundList();
        copy.soundList.sounds = new List<Sound>();
        if (source.soundList != null && source.soundList.sounds != null)
        {
            for (int i = 0; i < source.soundList.sounds.Count; i++)
            {
                var sound = source.soundList.sounds[i];
                copy.soundList.sounds.Add(sound == null ? null : CloneSound(sound));
            }
        }
        return copy;
    }

    private static Flaw CloneFlaw(Flaw flaw)
    {
        return new Flaw(flaw.name, flaw.type, flaw.xpos, flaw.ypos, flaw.rate, flaw.imageUrl);
    }

    private static Sound CloneSound(Sound sound)
    {
        return new Sound(sound.name, sound.type, sound.startpos, sound.endpos, sound.rate, sound.soundUrl);
    }

    #endregion
}
