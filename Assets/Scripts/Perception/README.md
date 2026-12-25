# Unity Perception Bridge (opt-in, V1.0 schema)

Owned files only: `Assets/Scripts/Perception/`. No original script, scene, prefab or
asset is modified. The bridge is inert unless you add `PerceptionBridge` to a scene
object at runtime/edit time.

## Files

| File | Role |
| --- | --- |
| `PerceptionBridge.cs` | Attachable `MonoBehaviour`: polls `/health` + `/perception/latest`, posts bounded frames and mixed PCM, draws the status panel, optionally shows the composite water-mask/crack-box overlay in the panel. |
| `PerceptionAudioTap.cs` | `OnAudioFilterRead` ring buffer. Must live on the GameObject with the active `AudioListener`. `PerceptionBridge` auto-adds it when `autoAttachAudioTap` is true. |
| `PerceptionJson.cs` | Dependency-free JSON reader/writer used by the panel. |
| `PerceptionPanel.cs` | IMGUI panel renderer (screen-only; never part of camera capture). |

## Exact setup

1. Start the Python service on the same machine (loopback only):

   ```powershell
   python -m pip install -r perception/requirements.txt
   python -m perception.service --config perception/config.example.json
   ```

   Default endpoint: `http://127.0.0.1:8890`. When Unity runs on Windows, run
   Python on Windows too (avoid WSL port forwarding).

2. In Unity 2021.3.21f1c1, open `Assets/Scenes/SampleScene.unity`. Do not edit the
   scene: select `CaremaController` (it already holds `CameraMovement`,
   `CameraSwitch`, `CameraController`, the three child cameras and the active
   `AudioListener`), then **Add Component -> Perception -> Perception Bridge** and
   press Play. Nothing is saved to the scene unless you choose to save it.

   Defaults after adding the component:
   - `serviceBaseUrl = http://127.0.0.1:8890` (loopback enforced unless
     `allowNonLoopback` is checked)
   - `runId = ""` -> auto-generated `unity-yyyyMMdd-HHmmss` at start
   - `clockType = "local_capture"`
   - `enableFrameCapture = true`, `frameIntervalSeconds = 1.0`,
     `maxCaptureWidth = 640`, `maxCaptureHeight = 360`, `jpegQuality = 75`,
     `maxFrameBytes = 2 MiB`
   - `autoFollowDisplayedCamera = true` (follows the camera currently shown by the
     original `CameraSwitch`, i.e. its `mainDisplay.texture` -> matching camera
     `targetTexture`; key `1..9` still switches cameras as before)
   - `imagingProfile = "unity-default"` -> set a stable name such as
     `"tunnel-fixed"` and use the same value when recording light references; change
     it whenever camera height/angle/focal/exposure/luminance changes
   - `enableAudioCapture = true`, `autoAttachAudioTap = true`,
     `audioChunkSeconds = 0.25`, `audioMaxBufferedSeconds = 4`
   - `latestPollSeconds = 1.0`, `healthPollSeconds = 2.0`, `showPanel = true`,
     `togglePanelKey = F8`, `displayWaterOverlay = true`
   - `sendPosition = true`, `positionSource = null` -> auto-finds the
     `CameraMovement` transform

3. Watch the panel (top-left; `F8` toggles it). Expected progression:
   - `health: ok`
   - `frame tx: accepted` with `frame_NNNN` sample ids
   - `audio mix: streaming mixed audio (real PCM)` once Unity's audio DSP calls
     `OnAudioFilterRead`; if it stays `waiting for real mixed audio (no
     OnAudioFilterRead callback yet)`, no PCM is sent (nothing is fabricated) - see
     "Waiting for real validation" below.

4. Inspect the same results the panel shows:

   ```powershell
   curl "http://127.0.0.1:8890/health"
   curl "http://127.0.0.1:8890/perception/latest?run_id=<run_id from panel>"
   ```

### Optional manual audio tap

If automatic runtime `AddComponent` does not join the DSP chain on your platform,
add **Perception -> Perception Audio Tap** manually in the editor to the GameObject
that owns the active `AudioListener` (in this scene: `CaremaController`), then keep
or clear `autoAttachAudioTap` (the bridge reuses an existing tap component). An
existing tap is never destroyed by the bridge when it disables.

## Data contract sent to the service (schema 1.0)

| Request | Content | Notes |
| --- | --- | --- |
| `GET /health` | - | Panel shows `ok` / `HTTP n` / `offline`; does not imply models ready. |
| `GET /perception/latest?run_id=<run>` | - | Panel renders top-level frame metadata, every `results[]` entry (`type`, `status`, `detected`, `confidence`/`anomaly_score`, `reason`, `metrics.summary` or compact metrics) and the sound result's own `sample` metadata. `null` values are shown as `null`. |
| `POST /perception/frame` | `Content-Type: image/jpeg`, JPEG bytes | Query: `run_id`, `sample_id`, `timestamp_s`, `clock_type`, `position_m` (omitted when `sendPosition=false` or no source), `camera_id`, `imaging_profile`. `is_test_fixture` is never sent. Payload capped at `maxFrameBytes` (hard cap 4 MiB) and pixel output bounded by `maxCaptureWidth x maxCaptureHeight`. |
| `POST /perception/audio` | `Content-Type: application/octet-stream`, little-endian float32 interleaved PCM in [-1, 1] | Query: `run_id`, `sample_id`, `timestamp_s` (first PCM sample of the chunk), `clock_type`, `position_m` (optional), `sample_rate`, `channels`. Chunk <= `audioChunkSeconds` (clamped to 0.05..1 s by the bridge and further capped by the 1 s / 512 KiB service limits). |
| `GET /perception/overlay?run_id=&sample_id=` | optional PNG | Requested when the latest `water` is `ready` or `crack` is `ready` with `detected=true`, and `displayWaterOverlay` is on. The server composes the water mask and/or crack boxes. Shown only in the IMGUI panel; never drawn into the camera RenderTexture or uploaded as part of a frame. `/perception/water-overlay` remains a server-side compatibility alias. |

### Bounded clean camera capture

- Selected camera = explicit `selectedCamera` if assigned; otherwise the camera
  whose `targetTexture` equals `CameraSwitch.mainDisplay.texture`; otherwise
  `Camera.main`; otherwise the first active camera.
- Clean output = the camera's `targetTexture` (in this scene all three cameras
  render to their own `RenderTexture` assets). It is blitted into a bounded temporary
  target (default max 640x360, no upscaling), read back as RGBA and JPEG-encoded.
  The IMGUI panel and composite overlay are never in this path.
- If a camera has no `targetTexture`, one frame is rendered into the bounded
  temporary target with `cam.Render()` and `cam.targetTexture` is restored in
  `finally` (one extra render at `frameIntervalSeconds`, only for such cameras).
- Sampling of metadata happens at capture time: `position_m`, `camera_id`,
  `imaging_profile`, `timestamp_s`, `sample_id` are captured before the async POST
  starts; the upload is a coroutine (`UnityWebRequest`) and never blocks Update.
- Same-camera frames with a non-advancing clock (e.g. paused simulation clock) are
  skipped instead of being rejected by the service.

### Position and view metadata (explicit units)

- `position_m`: `positionSource.position.z` in metres, where **1 Unity world unit
  along the tunnel +Z axis = 1 m**. The value is signed and unclamped (the original
  UI clamps its display to >= 0, the bridge does not). Auto source is the
  `CameraMovement` transform (`CaremaController`); override with `positionSource`
  or disable with `sendPosition = false`.
- `camera_id`: `cameraIdOverride` when non-empty, else the selected camera's
  GameObject name (e.g. `Camera1`), truncated to 128 chars.
- `imaging_profile`: `imagingProfile` string (default `unity-default`), truncated to
  128 chars. It is the only imaging-profile identifier in the schema; keep it
  consistent with `record-reference --imaging-profile`.
- `run_id`: `runId` if set, else generated once per start. `sample_id`:
  monotonic `frame_NNNN` / `audio_NNNN`.

### Clock

There is no shared simulation clock in the original project. Default
`clockType = "local_capture"` uses a `Stopwatch` elapsed time in seconds started
when the bridge begins (monotonic, real-time, not `Time.time`). Setting
`clockType = "simulation"` uses `Time.timeAsDouble` and sends
`clock_type=simulation`. Both frame capture and the audio timeline anchor are
derived from this clock; each audio chunk's `timestamp_s` is
`audioAnchorClock + firstFrameIndex / sample_rate`, where `firstFrameIndex` is the
absolute frame index in the tap stream, so consecutive accepted chunks are
continuous. Frames and audio never share each other's metadata: audio results carry
their own `sample` window metadata from the service.

### Mixed audio path and thread safety

- `PerceptionAudioTap.OnAudioFilterRead` reads the final mix delivered to the
  AudioListener and **never modifies** `data`.
- The audio thread uses `Monitor.TryEnter(gate, 0)`: if the main thread holds the
  lock, the block is dropped and counted, never waited on. The ring buffer is
  bounded (`audioMaxBufferedSeconds`, 1..10 s); when full, the oldest frames are
  dropped and the frame index advances so timestamps still reflect real time (a
  gap, which the service resets its window on).
- The main thread drains exactly one chunk at a time and uploads it via an async
  coroutine, so neither thread blocks. If the device rate is above 192 kHz or the
  channel count exceeds 8, audio is disabled/reported instead of sending invalid
  data. Out-of-range/NaN samples are clamped/zeroed only if needed (the service
  rejects invalid PCM) and the panel notes it.
- Channel count comes from `AudioSettings.GetConfiguration().speakerMode`; if the
  actual `OnAudioFilterRead` channel count differs, the tap is reconfigured to the
  observed count and its timeline re-anchored forward.
- No OnAudioFilterRead callbacks -> no `/perception/audio` POSTs at all; the panel
  honestly shows waiting. Real silence (callbacks of zeros) is sent as real PCM.

## Waiting for real validation / known limitations

- Windows Unity 2021.3.21f1c1 batchmode cold import and script compilation
  succeeded (exit 0, zero `error CS`; all four scripts included in
  `Assembly-CSharp.rsp` and their types present in `Assembly-CSharp.dll`).
  Logs: `D:\UnityTestCache\logs\perception-baseline-2026-12-24.log`
  (initial) and `perception-crack-2026-12-24.log` (composite overlay update).
  The bridge was not run in Play mode, so real Play-mode validation is still
  required for:
  - whether `OnAudioFilterRead` attached to the active `AudioListener` (especially
    auto-added at runtime) receives the mixed output on your audio backend; use the
    manual tap setup above if not;
  - camera selection via `CameraSwitch.mainDisplay.texture` and
    `Graphics.Blit`/`ReadPixels`/`EncodeToJPG` output on the active graphics API
    and color space (light references must be recorded with the same Unity setup
    and `imagingProfile`);
  - actual loopback HTTP traffic with the Python service and window sizes
    (`audio.py` handles resampling/downmix from device rate/channels).
- The panel uses `OnGUI` on the main display; on multi-display setups it overlays
  the main display only. It never affects camera `targetTexture` output.
- Water model readiness, light reference calibration and sound scoring are
  Python-side; the Unity panel only displays statuses. `not_ready` /
  `uncalibrated` / `no_input` are shown with their raw status colors and are never
  presented as "normal".
- The bridge is loopback-only by default (`127.0.0.1`, `localhost`, `::1`); set
  `allowNonLoopback` only if you understand the service is not hardened for
  public exposure.
- No scene, prefab, original script, model weight or asset was added/modified in
  the original tree. No commit was created.
