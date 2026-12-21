using System;
using System.Collections.Generic;
using System.Globalization;
using UnityEngine;

/// <summary>
/// Result of validating a <see cref="Config"/> instance. All validation entry
/// points share this result so UI, JSON import and runtime APIs reject the same
/// invalid inputs.
/// </summary>
public sealed class SimulationValidationResult
{
    private readonly List<string> errors;

    public SimulationValidationResult(List<string> errors)
    {
        this.errors = errors ?? new List<string>();
    }

    public bool IsValid
    {
        get { return errors.Count == 0; }
    }

    public IReadOnlyList<string> Errors
    {
        get { return errors; }
    }

    public string ErrorMessage
    {
        get { return errors.Count == 0 ? string.Empty : string.Join("; ", errors.ToArray()); }
    }
}

/// <summary>
/// Thrown when a simulation parameter or JSON payload is rejected.
/// </summary>
public class SimulationValidationException : Exception
{
    private readonly List<string> errors;

    public SimulationValidationException(string message) : base(message)
    {
        errors = new List<string> { message };
    }

    public SimulationValidationException(IEnumerable<string> messages)
        : base(JoinErrors(messages))
    {
        errors = new List<string>(messages ?? new string[0]);
    }

    public IReadOnlyList<string> Errors
    {
        get { return errors; }
    }

    private static string JoinErrors(IEnumerable<string> messages)
    {
        if (messages == null)
        {
            return "Invalid simulation parameters.";
        }
        var list = new List<string>(messages);
        return list.Count == 0 ? "Invalid simulation parameters." : string.Join("; ", list.ToArray());
    }
}

/// <summary>
/// Shared units, ranges and deterministic mapping helpers for simulation
/// parameters. No Unity scene/UI object is referenced here.
/// </summary>
public static class SimulationParameterRules
{
    // Tunnel geometry: one tunnel segment is 16 m long; the wall decal plane is
    // at local X = 6.75 m, matching DecalQuad.prefab and the original scene.
    public const float TunnelSegmentLength = 16f;
    public const float DecalWallX = 6.75f;

    // Scene parameters.
    public const float MinIntervalSeconds = 0.01f;
    public const float MaxIntervalSeconds = 3600f;
    public const double MinLuminance = 0.0;
    public const double MaxLuminance = 100.0;
    public const int MinTunnelSegments = 1;
    public const int MaxTunnelSegments = 1000;
    public const double MinCameraHeight = 0.0;
    public const double MaxCameraHeight = 100.0;
    public const double MinCameraAngle = -90.0;
    public const double MaxCameraAngle = 90.0;
    public const double MinCameraFocal = 1.0;
    public const double MaxCameraFocal = 1000.0;

    // Flaw/decal parameters.
    public const float MinFlawHeight = 0.0f;
    public const float MaxFlawHeight = 10.0f;
    public const float MinDecalScale = 0.01f;
    public const float MaxDecalScale = 100.0f;

    // Sound zone parameters.
    public const float MinSoundVolume = 0.0f;
    public const float MaxSoundVolume = 1.0f;

    public static bool IsFinite(float value)
    {
        return !float.IsNaN(value) && !float.IsInfinity(value);
    }

    public static bool IsFinite(double value)
    {
        return !double.IsNaN(value) && !double.IsInfinity(value);
    }

    public static bool TryParseFloat(string text, out float value)
    {
        value = 0f;
        if (string.IsNullOrWhiteSpace(text))
        {
            return false;
        }

        float parsed;
        if (!float.TryParse(text.Trim(), NumberStyles.Float, CultureInfo.InvariantCulture, out parsed))
        {
            return false;
        }
        if (!IsFinite(parsed))
        {
            return false;
        }

        value = parsed;
        return true;
    }

    public static bool TryParseInt(string text, out int value)
    {
        value = 0;
        if (string.IsNullOrWhiteSpace(text))
        {
            return false;
        }
        return int.TryParse(text.Trim(), NumberStyles.Integer, CultureInfo.InvariantCulture, out value);
    }

    /// <summary>
    /// Converts a flaw X (metres along the tunnel, world Z) and Y (height,
    /// world Y) into the wall decal world position.
    /// </summary>
    public static Vector3 ComputeDecalWorldPosition(float xpos, float ypos)
    {
        if (!IsFinite(xpos) || !IsFinite(ypos))
        {
            throw new ArgumentOutOfRangeException("Decal position must be finite.");
        }
        return new Vector3(DecalWallX, ypos, xpos);
    }

    /// <summary>
    /// Computes the decal scale from the prefab's native scale and a uniform
    /// magnification factor. If a texture is present the texture's native
    /// aspect ratio is preserved while the longest side equals the prefab's
    /// longest native side multiplied by <paramref name="scaleFactor"/>.
    /// </summary>
    public static Vector3 ComputeDecalScale(Vector3 nativeScale, float scaleFactor, int textureWidth, int textureHeight)
    {
        if (!IsFinite(scaleFactor) || scaleFactor < MinDecalScale || scaleFactor > MaxDecalScale)
        {
            throw new ArgumentOutOfRangeException("scaleFactor", scaleFactor, "Decal scale must be within the configured range.");
        }

        float nativeWidth = Mathf.Abs(nativeScale.x);
        float nativeHeight = Mathf.Abs(nativeScale.y);
        if (nativeWidth <= 0f)
        {
            nativeWidth = 1f;
        }
        if (nativeHeight <= 0f)
        {
            nativeHeight = 1f;
        }

        float width;
        float height;
        if (textureWidth > 0 && textureHeight > 0)
        {
            float baseSize = Mathf.Max(nativeWidth, nativeHeight) * scaleFactor;
            float aspect = (float)textureWidth / (float)textureHeight;
            if (aspect >= 1f)
            {
                width = baseSize;
                height = baseSize / aspect;
            }
            else
            {
                height = baseSize;
                width = baseSize * aspect;
            }
        }
        else
        {
            width = nativeWidth * scaleFactor;
            height = nativeHeight * scaleFactor;
        }

        float signX = nativeScale.x < 0f ? -1f : 1f;
        float signY = nativeScale.y < 0f ? -1f : 1f;
        float depth = nativeScale.z * scaleFactor;
        return new Vector3(signX * width, signY * height, depth);
    }

    /// <summary>
    /// Validates that a sound volume is already normalized in [0, 1] before it
    /// is assigned to AudioSource.volume.
    /// </summary>
    public static float NormalizeSoundVolume(float volume)
    {
        if (!IsFinite(volume) || volume < MinSoundVolume || volume > MaxSoundVolume)
        {
            throw new ArgumentOutOfRangeException("volume", volume, "Sound volume must be a normalized value in [0, 1].");
        }
        return volume;
    }
}

/// <summary>
/// Uniform validation for all simulation parameters. Every invalid field is
/// reported instead of mutating or clamping the input.
/// </summary>
public static class SimulationParameterValidator
{
    public static SimulationValidationResult Validate(Config config)
    {
        var errors = new List<string>();
        if (config == null)
        {
            errors.Add("Config must not be null.");
            return new SimulationValidationResult(errors);
        }

        ValidateScene(config, errors);
        ValidateFlaws(config, errors);
        ValidateSounds(config, errors);
        return new SimulationValidationResult(errors);
    }

    public static void ThrowIfInvalid(Config config)
    {
        var result = Validate(config);
        if (!result.IsValid)
        {
            throw new SimulationValidationException(result.Errors);
        }
    }

    private static void ValidateScene(Config config, List<string> errors)
    {
        if (string.IsNullOrWhiteSpace(config.url))
        {
            errors.Add("url must be a non-empty string.");
        }
        if (string.IsNullOrWhiteSpace(config.name))
        {
            errors.Add("name must be a non-empty string.");
        }
        if (!SimulationParameterRules.IsFinite(config.interval)
            || config.interval < SimulationParameterRules.MinIntervalSeconds
            || config.interval > SimulationParameterRules.MaxIntervalSeconds)
        {
            errors.Add(string.Format(CultureInfo.InvariantCulture,
                "interval must be within [{0}, {1}] seconds.",
                SimulationParameterRules.MinIntervalSeconds, SimulationParameterRules.MaxIntervalSeconds));
        }
        if (!SimulationParameterRules.IsFinite(config.luminance)
            || config.luminance < SimulationParameterRules.MinLuminance
            || config.luminance > SimulationParameterRules.MaxLuminance)
        {
            errors.Add(string.Format(CultureInfo.InvariantCulture,
                "luminance must be within [{0}, {1}].",
                SimulationParameterRules.MinLuminance, SimulationParameterRules.MaxLuminance));
        }
        if (config.length < SimulationParameterRules.MinTunnelSegments
            || config.length > SimulationParameterRules.MaxTunnelSegments)
        {
            errors.Add(string.Format(CultureInfo.InvariantCulture,
                "length must be within [{0}, {1}] tunnel segments.",
                SimulationParameterRules.MinTunnelSegments, SimulationParameterRules.MaxTunnelSegments));
        }
        if (!SimulationParameterRules.IsFinite(config.cameraHeight)
            || config.cameraHeight < SimulationParameterRules.MinCameraHeight
            || config.cameraHeight > SimulationParameterRules.MaxCameraHeight)
        {
            errors.Add(string.Format(CultureInfo.InvariantCulture,
                "cameraHeight must be within [{0}, {1}] metres.",
                SimulationParameterRules.MinCameraHeight, SimulationParameterRules.MaxCameraHeight));
        }
        if (!SimulationParameterRules.IsFinite(config.cameraAngle)
            || config.cameraAngle < SimulationParameterRules.MinCameraAngle
            || config.cameraAngle > SimulationParameterRules.MaxCameraAngle)
        {
            errors.Add(string.Format(CultureInfo.InvariantCulture,
                "cameraAngle must be within [{0}, {1}] degrees.",
                SimulationParameterRules.MinCameraAngle, SimulationParameterRules.MaxCameraAngle));
        }
        if (!SimulationParameterRules.IsFinite(config.cameraFocal)
            || config.cameraFocal < SimulationParameterRules.MinCameraFocal
            || config.cameraFocal > SimulationParameterRules.MaxCameraFocal)
        {
            errors.Add(string.Format(CultureInfo.InvariantCulture,
                "cameraFocal must be within [{0}, {1}] millimetres.",
                SimulationParameterRules.MinCameraFocal, SimulationParameterRules.MaxCameraFocal));
        }
    }

    private static void ValidateFlaws(Config config, List<string> errors)
    {
        if (config.flawList == null || config.flawList.flaws == null)
        {
            return;
        }

        float maxX = Mathf.Max(0, config.length) * SimulationParameterRules.TunnelSegmentLength;
        var names = new HashSet<string>(StringComparer.Ordinal);
        for (int i = 0; i < config.flawList.flaws.Count; i++)
        {
            var flaw = config.flawList.flaws[i];
            string prefix = string.Format(CultureInfo.InvariantCulture, "flawList.flaws[{0}]", i);
            if (flaw == null)
            {
                errors.Add(prefix + " must not be null.");
                continue;
            }
            if (string.IsNullOrWhiteSpace(flaw.name))
            {
                errors.Add(prefix + ".name must be non-empty.");
            }
            else if (!names.Add(flaw.name))
            {
                errors.Add(prefix + ".name '" + flaw.name + "' is duplicated.");
            }
            if (string.IsNullOrWhiteSpace(flaw.type))
            {
                errors.Add(prefix + ".type must be non-empty.");
            }
            if (!ValidateRelativeAssetPath(flaw.imageUrl))
            {
                errors.Add(prefix + ".imageUrl must be a non-empty relative path without '..'.");
            }
            if (!SimulationParameterRules.IsFinite(flaw.xpos) || flaw.xpos < 0f || flaw.xpos > maxX)
            {
                errors.Add(prefix + ".xpos must be within [0, " + maxX.ToString(CultureInfo.InvariantCulture) + "] metres along the tunnel.");
            }
            if (!SimulationParameterRules.IsFinite(flaw.ypos)
                || flaw.ypos < SimulationParameterRules.MinFlawHeight
                || flaw.ypos > SimulationParameterRules.MaxFlawHeight)
            {
                errors.Add(prefix + ".ypos must be within [" + SimulationParameterRules.MinFlawHeight.ToString(CultureInfo.InvariantCulture)
                    + ", " + SimulationParameterRules.MaxFlawHeight.ToString(CultureInfo.InvariantCulture) + "] metres.");
            }
            if (!SimulationParameterRules.IsFinite(flaw.rate)
                || flaw.rate < SimulationParameterRules.MinDecalScale
                || flaw.rate > SimulationParameterRules.MaxDecalScale)
            {
                errors.Add(prefix + ".rate must be a decal scale factor within ["
                    + SimulationParameterRules.MinDecalScale.ToString(CultureInfo.InvariantCulture) + ", "
                    + SimulationParameterRules.MaxDecalScale.ToString(CultureInfo.InvariantCulture) + "].");
            }
        }
    }

    private static void ValidateSounds(Config config, List<string> errors)
    {
        if (config.soundList == null || config.soundList.sounds == null)
        {
            return;
        }

        float maxX = Mathf.Max(0, config.length) * SimulationParameterRules.TunnelSegmentLength;
        var names = new HashSet<string>(StringComparer.Ordinal);
        for (int i = 0; i < config.soundList.sounds.Count; i++)
        {
            var sound = config.soundList.sounds[i];
            string prefix = string.Format(CultureInfo.InvariantCulture, "soundList.sounds[{0}]", i);
            if (sound == null)
            {
                errors.Add(prefix + " must not be null.");
                continue;
            }
            if (string.IsNullOrWhiteSpace(sound.name))
            {
                errors.Add(prefix + ".name must be non-empty.");
            }
            else if (!names.Add(sound.name))
            {
                errors.Add(prefix + ".name '" + sound.name + "' is duplicated.");
            }
            if (string.IsNullOrWhiteSpace(sound.type))
            {
                errors.Add(prefix + ".type must be non-empty.");
            }
            if (!ValidateRelativeAssetPath(sound.soundUrl))
            {
                errors.Add(prefix + ".soundUrl must be a non-empty relative path without '..'.");
            }
            if (!SimulationParameterRules.IsFinite(sound.startpos) || sound.startpos < 0f || sound.startpos > maxX)
            {
                errors.Add(prefix + ".startpos must be within [0, " + maxX.ToString(CultureInfo.InvariantCulture) + "] metres along the tunnel.");
            }
            if (!SimulationParameterRules.IsFinite(sound.endpos) || sound.endpos < 0f || sound.endpos > maxX)
            {
                errors.Add(prefix + ".endpos must be within [0, " + maxX.ToString(CultureInfo.InvariantCulture) + "] metres along the tunnel.");
            }
            if (SimulationParameterRules.IsFinite(sound.startpos)
                && SimulationParameterRules.IsFinite(sound.endpos)
                && sound.endpos <= sound.startpos)
            {
                errors.Add(prefix + ".endpos must be greater than startpos.");
            }
            if (!SimulationParameterRules.IsFinite(sound.rate)
                || sound.rate < SimulationParameterRules.MinSoundVolume
                || sound.rate > SimulationParameterRules.MaxSoundVolume)
            {
                errors.Add(prefix + ".rate must be a normalized volume within ["
                    + SimulationParameterRules.MinSoundVolume.ToString(CultureInfo.InvariantCulture) + ", "
                    + SimulationParameterRules.MaxSoundVolume.ToString(CultureInfo.InvariantCulture) + "].");
            }
        }
    }

    private static bool ValidateRelativeAssetPath(string path)
    {
        if (string.IsNullOrWhiteSpace(path))
        {
            return false;
        }
        string normalized = path.Replace('\\', '/');
        if (normalized.StartsWith("/", StringComparison.Ordinal) || normalized.IndexOf(':') >= 0)
        {
            return false;
        }
        var parts = normalized.Split('/');
        for (int i = 0; i < parts.Length; i++)
        {
            if (parts[i] == "..")
            {
                return false;
            }
        }
        return true;
    }
}
