# V1.0 验证记录

- 基线：`Akagawa-leo/YuetuSPS` 的 `main`，提交 `6eef017a4f45091c28179eddb5a81b1e5ddc4e6e`；原脚本、场景、素材、模拟配置没有修改。
- 本次范围：复用原源码包裂缝检测模型 `best.onnx` 并接入同一服务，另含本地离线特征/后处理/规则、HTTP 状态协议、可选 Unity 附加组件。未训练新模型、未修改权重、无真实识别准确率结论。

## 已实际运行（2026-12-24，Linux Python 3.10.12；numpy 2.2.6、opencv-python-headless 4.14.0、onnxruntime 1.23.2 CPU）

| 检查 | 实际结果 |
| --- | --- |
| `python -m unittest discover -s perception/tests -v` | 53/53 通过（4 schema、16 audio、4 HTTP 服务、16 water/light、7 回归、6 crack）。测试只使用项目自带 `Assets/Data/Sound/fan.wav`、自带裂缝纹理/原权重、内存中显式夹具和临时文件。 |
| 裂缝识别合并 | 从原 `作业-2.rar` 的 `源码/裂缝识别/FlawRecognition/` 取出原有 `best.onnx` 保持字节不变；`perception/crack.py` 复用原脚本 RGB 640 拉伸缩放、/255、CHW、conf=0.25、NMS IoU=0.45 的数值步骤。模型元数据为单类别 `crack` 检测（输出 `[1,5,8400]`），不是分割。实测示例配置服务加载模型，POST `Assets/Data/Flaw/Crack/裂缝12.png`，`/perception/latest` 中 crack 为 `ready`、`detected=true`、`summary` 为 `detections 1; max confidence 0.758`；`/perception/overlay` 返回 200 PNG 叠加（框绘制与渗水掩膜合并已验证）。这是对项目自带贴图的接口/推理联调，不是现场识别精度评估。 |
| 独立审查后的补强 | 面板所需指标摘要（覆盖率/相对亮度/RMS/特征维度等，未知不造分数）；48 kHz→16 kHz 抽取先低通，12/18 kHz 高频音不折回 Mel 特征；WAV 严格验证帧对齐，24-bit 填充容器明确 `invalid_input`，不把错位数据当有效音频；可直接加载只有亮度均值的操作者参考 JSON，无效参考单元格给出具体原因；补测水掩膜 PNG 200/身份校验/过期 404、失联重置光照连续帧、声音时序缺口清理和陈旧流重建。 |
| 未知状态 | 无图像模型：`water/not_ready/model_missing`；无光照参考：`light/uncalibrated`；完整真实 WAV 窗口无模型：`sound/not_ready/model_missing`，仍返回 54 维特征；零装载入的音频返回 `no_input`。未知 `detected`/分数为 `null`。 |
| 服务入口 | 实际启动 `python -m perception.service --port 18890`，`GET /health` 为 200。用项目一张贴图作为离线图像载荷 POST 后，`/perception/latest` 保留采样时的 `sample_id/timestamp_s/position_m/camera_id`，结果状态诚实为不可判断。 |
| 项目 WAV 经 HTTP 流输入 | 分两次 POST 项目自带 `fan.wav` 的单声道 16 kHz、归一化 PCM。返回 202，完成 1 秒窗口，声音结果为 `not_ready/model_missing`，特征维度 54，`window_start_s=1.0`、`window_end_s=2.0`、`position_m=null`；顶层视觉元数据为 `null`，没有把视觉时间/位置套给音窗。 |
| 测试掩膜后处理 | 将项目 `水渍1.png` 作为人工指定的掩膜夹具（不是水害标注），输出 `is_test_fixture=true`，原图/输入映射可还原，掩膜面积 `129329`、有效像素 `248860`、覆盖率 `0.5196857670979668`，PNG 叠加已生成（临时目录，不入库）。这只验证掩膜坐标、并集面积和可视化。 |
| 光照规则 | 单元测试使用显式历史/参考输入验证基准确认、位置容差 0.5 m、相机/成像配置/分辨率/ROI/网格严格匹配、近零参考不判比值、连续 3 个有效帧才确认、无效/未判定帧打断该格连续计数、正常检测不更新基准。另以临时夹具运行 `record-reference` CLI 保存 JSON，再经 `build_state` 加载并在距基准 0.3 m 处查询，结果 `ready`、`detected=false`。示例比值阈值 0.8/1.2 与 3 帧仅用于演示，未做真实隧道标定。 |
| 模块隔离与集成 | HTTP 层故意令渗水模块抛错，渗水返回 `error`，光照和声音查询仍可用；独立 POST 视觉/音频，不共用采样时钟或互借位姿；超出陈旧窗口图像/声音为 `no_input`。静态核对新增文件全部位于 `perception/` 与 `Assets/Scripts/Perception/`，原工程受跟踪文件无改动。 |

## Unity 2021.3.21f1c1

Windows Unity 2021.3.21f1c1 冷导入并批量编译成功：初次退出码 0，`Tundra build success`，日志无 `error CS`，日志 `D:\UnityTestCache\logs\perception-baseline-2026-12-24.log`。合并裂缝叠加后再编译，退出码 0，`Tundra build success (2.62 seconds)`，日志无 `error CS`，日志 `D:\UnityTestCache\logs\perception-crack-2026-12-24.log`。四个新增脚本均在 `Assembly-CSharp.rsp` 中，产物 `Library/ScriptAssemblies/Assembly-CSharp.dll` 含 `PerceptionBridge`、`PerceptionAudioTap`、`PerceptionJson`、`PerceptionPanel` 及回调状态机类型。原工程已有的 StandaloneFileBrowser `WWW` 过时警告和包导入提示不属于本次改动。

可选 `PerceptionBridge` 附加后采样选中的相机目标纹理、向服务发送不带上层面板的 JPEG；混合音频通过 AudioListener 的可选 `PerceptionAudioTap` 采集；面板用 IMGUI。未修改/保存原场景。

**待实机联调（不能由单元测试或编译代替）**：Windows Unity Play 模式中真实相机采集和色彩、`CameraSwitch.mainDisplay` 选中目标、AudioListener 的真实 `OnAudioFilterRead` 回调、IMGUI 状态/叠加显示，以及完整 UI→服务→面板往返。音频无真实回调时不发送 PCM，不拿事件名字冒充声音；Unity 若不可运行，以可复现离线测试和服务契约作为交付，不宣称真实识别精度。

## 后续（本次未执行）

模型/权重/训练数据、正常隧道全巡检基准、特征标准化器和异常阈值标定、真实精度与误报率评估。所有演示阈值均需在授权真实样本上独立标定。
