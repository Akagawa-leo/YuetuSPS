# 仿真参数（Simulation Parameters）说明

本文档描述 `feature/simulation-parameters` 中统一后的参数单位、合法范围、运行时公开 API、JSON 导入/导出与事务性恢复行为，以及相对原工程的变更说明。

实现不依赖 UI，也不会引入 AI、物理仿真或按时间演化的逻辑：所有参数修改在调用时立即校验并确定性生效。

## 1. 参数单位与合法范围

校验入口统一为 `SimulationParameterValidator.Validate(Config)`（UI 输入、运行时 API、JSON 导入共用同一套规则）。非法输入一律整体拒绝并抛出 `SimulationValidationException`（直接调用底层组件时为 `ArgumentOutOfRangeException`），不会做静默截断或部分写入。

### 1.1 场景参数（Config）

| 字段 | 含义 / 单位 | 合法范围 | 备注 |
| --- | --- | --- | --- |
| `url` | 请求地址 | 非空字符串 | 预设 `http://localhost:8888/tea` |
| `interval` | 发送间隔，秒 | `[0.01, 3600]` | 必须为有限浮点数 |
| `name` | 配置名称 / 导出文件名 | 非空字符串 | 默认 `spsConfig` |
| `luminance` | 隧道灯光强度 | `[0, 100]` | 无量纲 |
| `length` | 隧道长度，段数 | `[1, 1000]` 的整数 | 每段 16 m，隧道总长 `length * 16` m |
| `cameraHeight` | 相机高度，米 | `[0, 100]` | 写入相机世界 Y |
| `cameraAngle` | 相机俯仰角，度 | `[-90, 90]` | 写入相机 X 欧拉角 |
| `cameraFocal` | 相机焦距，毫米 | `[1, 1000]` | FOV 由 `2 * atan(12 / focal)` 计算 |

### 1.2 裂缝 / 渗水贴花参数（`Config.flawList.flaws[]`）

| 字段 | 含义 / 单位 | 合法范围 | 映射到运行时 |
| --- | --- | --- | --- |
| `name` | 故障名称 | 非空且在缺陷列表中唯一 | 用于运行时查找/更新 |
| `type` | 类别 | 非空字符串 | 兼容 UI 的 `裂缝` / `渗水` 及 `Crack` / `Water` |
| `xpos` | 沿隧道方向位置，米（X 轴参数） | `[0, length * 16]` | 映射为世界坐标 **Z** |
| `ypos` | 高度，米（Y 轴参数） | `[0, 10]` | 映射为世界坐标 **Y** |
| `rate` | 放大比例（贴花缩放系数） | `[0.01, 100]` | 贴花统一缩放系数 |
| `imageUrl` | 相对 `Data/Flaw` 的图片路径 | 非空、相对路径、不得包含 `..` | 例如 `Crack/裂缝01.png` |

贴花位置固定在世界坐标 `X = 6.75`（与 `DecalQuad.prefab` 的原始墙面位置一致），即：

```
worldPosition = (6.75, ypos, xpos)
```

贴花尺寸规则（裂缝和渗水完全一致）：

- 以预制体原始 `localScale` 为原生尺寸基准（`DecalQuad.prefab` 为 `(2, 2, 2)`）。
- `rate` 作为统一放大比例作用于原生基准。
- 若存在贴图，则保持贴图原生宽高比，最长边等于 `原生最长边 * rate`；无贴图时直接按原生尺寸乘以 `rate`。
- 不再使用旧的 `localScale = (x, 1, z)` 压扁高度；旧 `SetSize(x, z)` 仅接受 `x == z` 的统一尺寸，否则拒绝。

### 1.3 声音参数（`Config.soundList.sounds[]`）

| 字段 | 含义 / 单位 | 合法范围 | 映射到运行时 |
| --- | --- | --- | --- |
| `name` | 声音名称 | 非空且在声音列表中唯一 | 用于运行时查找/更新 |
| `type` | 类别 | 非空字符串 | 保留原 `SoundMeta.type` |
| `startpos` | 起始位置，米 | `[0, length * 16]` | 导入时为 `AudioZone.startX`，区间沿世界 **Z** |
| `endpos` | 结束位置，米 | `[0, length * 16]`，且必须 `> startpos` | 导入时为 `AudioZone.endX` |
| `rate` | 声音大小（归一化音量） | `[0, 1]` | 直接写入 `AudioSource.volume` |
| `soundUrl` | 相对 `Data/Sound` 的音频路径 | 非空、相对路径、不得包含 `..` | 例如 `fan.wav` |

声音区间同样不静默交换或截断：`endpos <= startpos` 视为非法输入并拒绝。

## 2. 公开运行时 API（不依赖 UI）

命名空间为全局（与工程现有脚本一致），核心类型位于：

- `Assets/Scripts/Runtime/SimulationParameterRules.cs`
- `Assets/Scripts/Runtime/SimulationRuntime.cs`
- `Assets/Scripts/Config.cs`

主要入口：

### 2.1 校验与解析

```csharp
SimulationValidationResult result = SimulationRuntime.Validate(config);
if (!result.IsValid) { /* result.Errors / result.ErrorMessage */ }

SimulationParameterValidator.ThrowIfInvalid(config);
bool ok = SimulationParameterRules.TryParseFloat("1.5", out float value);
bool okInt = SimulationParameterRules.TryParseInt("10", out int length);
```

### 2.2 整体应用与状态捕获

```csharp
SimulationRuntime.ApplyConfig(config);      // 校验后在当前帧确定性重建运行时状态
Config snapshot = SimulationRuntime.CaptureConfig(); // 深拷贝当前配置
SimulationRuntime.RestoreState(snapshot);   // 事务性恢复配置快照
```

### 2.3 JSON 导入 / 导出与事务性恢复

```csharp
string json = SimulationRuntime.ExportJson(true);
SimulationRuntime.ImportJson(json);         // 解析 + 校验 + 事务性应用
SimulationRuntime.RestoreState(json);       // 同上
bool ok = SimulationRuntime.TryImportJson(json, out string error);
```

行为保证：

- 校验失败、JSON 解析失败或运行时对象创建异常时，`Config.Instance`、已生成贴花/声音区域/隧道段均保持原状态，不会出现半更新。
- 每次应用或恢复都会替换此前由运行时生成的贴花、声音区域和隧道段，不会累加重复对象；重复导入同一 JSON 不会增加配置条目或场景对象。
- 导入前会拒绝重复的故障名/声音名、非法数值（NaN/Infinity/越界）及非法资源路径。
- 合法 JSON 导出后再导入可完整还原字段（`JsonUtility` 字段顺序与值保持一致）。

### 2.4 单个参数更新 API

```csharp
SimulationRuntime.AddFlaw(flaw);
SimulationRuntime.UpdateFlaw("crack1", updatedFlaw);
SimulationRuntime.SetFlawParameters("crack1", xpos, ypos, rate);
SimulationRuntime.RemoveFlaw("crack1");

SimulationRuntime.AddSound(sound);
SimulationRuntime.UpdateSound("fan1", updatedSound);
SimulationRuntime.SetSoundParameters("fan1", startpos, endpos, normalizedVolume);
SimulationRuntime.RemoveSound("fan1");

SimulationRuntime.SetSceneParameters(
    interval, luminance, length, cameraHeight, cameraAngle, cameraFocal);
```

这些 API 每次都基于当前配置深拷贝、校验并整体应用；非法更新抛出 `SimulationValidationException` 且不改变已有状态。

### 2.5 组件级 API

```csharp
decal.SetScaleFactor(rate);   // 统一缩放并保持贴图宽高比
decal.SetSize(rate);          // 统一缩放重载
decal.SetDecalTexture(tex);

zone.SetRange(startpos, endpos); // 区间沿世界 Z，要求 end > start
zone.SetVolume(normalizedVolume); // [0, 1] -> AudioSource.volume
```

### 2.6 场景绑定（兼容现有场景控件）

现有场景中的 `FlawAdder`、`SoundAdder`、`ConfigController`、`TunnerController`、`CameraController` 保留原有组件和序列化字段；它们启动时向 `SimulationRuntime` 注册已有预制体/相机引用。非 UI 调用方或测试也可以显式绑定：

```csharp
SimulationRuntime.SetBindings(
    decalPrefab, soundZonePrefab, tunnelSegmentPrefab,
    cameras, cameraGroup, generatedRoot);
SimulationRuntime.ResetRuntime(true); // 清理生成对象与绑定（测试/退出使用）
```

## 3. 变更说明（相对初始工程）

修改/新增文件：

- 新增 `Assets/Scripts/Runtime/SimulationParameterRules.cs`：统一单位/范围、输入解析、贴花位置/缩放/归一化音量计算、`SimulationValidationResult` 与 `SimulationValidationException`。
- 新增 `Assets/Scripts/Runtime/SimulationRuntime.cs`：UI 无关的运行时参数 API、事务性应用/恢复、JSON 导入导出、生成对象去重替换与绑定管理。
- 修改 `Assets/Scripts/Config.cs`：补充默认构造函数（支持 `JsonUtility` 反序列化）、`CreateDefault()` / `ResetToDefault()`、空集合安全访问。
- 修改 `Assets/Scripts/Decal/DecalObject.cs`：记录原生缩放、统一按 `rate` 缩放并保持贴图原生宽高比，修正旧 `SetSize` 压扁 Y 的问题。
- 修改 `Assets/Scripts/Sound/AudioZone.cs`：增加 `SetVolume` 归一化音量映射，区间严格校验并沿隧道 Z 轴定位，`Update` 增加空引用保护。
- 修改 `Assets/Scripts/Flaw/FlawAdder.cs`：修复 `ypos` 与 `rate` 被忽略的问题，统一通过 `SimulationRuntime` 校验/添加，不再直接生成重复对象。
- 修改 `Assets/Scripts/Sound/SoundAdder.cs`：修复 `rate` 被忽略的问题，统一通过 `SimulationRuntime` 校验/添加并写入 `AudioSource.volume`。
- 修改 `Assets/Scripts/ConfigController.cs`：使用统一解析/校验/应用 API；非法输入不部分写入；不再使用 `new` 创建 MonoBehaviour 调用运行时逻辑。
- 修改 `Assets/Scripts/FileController.cs`：导入改为事务性 `SimulationRuntime.ImportJson`，失败保留原状态。
- 修改 `Assets/Scripts/TunnerController.cs`、`Assets/Scripts/CameraController.cs`：保留场景引用字段，注册绑定并调用运行时重建/相机应用，避免重复隧道段。
- 新增 `Assets/Tests/Editor/SimulationParameterTests.cs`：EditMode 可执行测试，覆盖运行时更新、非法输入拒绝、贴图宽高比、音量映射、重复应用去重、JSON 往返与事务恢复。
- 新增本文档。

未改动场景、预制体、材质、图片、音频资源及 UI 结构；未引入 AI、物理或时间演化逻辑。

## 4. 测试（Unity EditMode）

测试位于 `Assets/Tests/Editor/SimulationParameterTests.cs`，测试类型全名：`SimulationParameterTests`（无命名空间），覆盖：

- `ApplyConfig_UpdatesDecalsSoundsTunnelAndCameraImmediately`
- `ApplyConfig_Twice_DoesNotDuplicateObjectsOrConfigEntries`
- `RuntimeParameterUpdates_RecomputeImmediatelyAndRejectInvalidAtomically`
- `InvalidInputs_AreRejectedUniformly`
- `JsonImportExport_RoundTripsAndRestoresTransactionallyWithoutDuplicates`

实测：Windows 上使用 Unity `2021.3.21f1c1`、独立项目副本，对实现提交 `24fea05` 运行上述 EditMode 测试，**5 项通过、0 项失败、0 项跳过**，Unity 退出码 `0`。本机结果为 `D:\UnityTestCache\results\simulation-fixed.xml`。这些是对运行时接口及 Unity 对象的自动化验证，不等同于在主场景手动点击完整 UI 流程。

```powershell
Unity.exe -batchmode `
  -projectPath "<path-to-worktree>" `
  -runTests -testPlatform EditMode `
  -testFilter "SimulationParameterTests" `
  -testResults "<output-dir>\simulation-parameters-editmode.xml" `
  -logFile "<output-dir>\simulation-parameters.log"
```

上面是 Windows 批处理示例。`-runTests` 会在结束后自行退出，不要加 `-quit`。测试不依赖新增场景或预制体，均在测试内临时创建并在 `[TearDown]` 清理。
