# P01–P07 巡检性能与复测

个人工作里的「打开UI02巡检.cmd」继续启动同一份 Unity 工程。在回放界面进入小车巡检，等待面板显示 CUDA 与首组结果后出发。推荐使用 1×。图像来自实时摄像头，候选框更新频率由推理速度决定。停稳时保留触发与复核两组证据。

## 改动

| 编号 | 行为 |
| --- | --- |
| P01 | 仅在巡检子进程加载 E 盘专用 ONNX Runtime GPU。YOLO 原模型 opset 22 在本机 ORT 1.22 上的 64 个卷积全部落在 CPU。转换器生成 opset 21 副本，强制检查节点、初始化权重和模型有效性。运行时核对两个文件的摘要，原权重不改动。 |
| P02 | 主画面与预览使用当前渲染纹理。车移动时将上一帧已定位的墙面点投影到当前画面，不画未定位或过期的框。显示位置为近似值，停车用原始帧坐标。 |
| P03 | 每次只处理一组三摄，推理期间允许车辆平滑行驶到下一个采样点。按近期端到端耗时限制倍率，采样间隔上限 0.5 米，不积压也不跳过位置。停车判定对齐采样边界，触发与复核分帧，完成存档后恢复。 |
| P04 | 支持时使用异步 GPU 回读，在后台去除透明通道。平台不支持时使用同步读回。 |
| P05 | 同步记录三路姿态、帧号与仿真时间，后台并行打包与推理，接收时核对三路身份。交互模式后台编码六张停车照片。在有完整空墙库且配准成功时补充侧墙变化检测，保留原模型候选。月度模式沿用原有配准停车规则。 |
| P06 | 面板显示 Unity FPS、推理设备、三路推理耗时和包含采集及传输的总延迟。倍率过高或机器繁忙时会降速保障采样密度。 |
| P07 | 交互基准采用第 3 天右视角，从 0 至 34 米。统计扣除首次模型启动，行驶 FPS 与空等时间另扣正常停车。用独立五趟混合巡检复核原 A01 的逐点证据。 |

## 本机环境与复现

使用 E 盘共享 Python 解释器，但 GPU 包和兼容模型放在副本的 LocalData/Perf。CUDA 12 与 cuDNN 9 动态库从本机 cracklab-v43-venv 的 torch/lib 加载，也可通过 YUETU_CUDA_LIB 指定。当前已准备好。新副本需准备相同基础 Python 依赖和动态库后执行以下命令。

```powershell
$env:YUETU_PYTHON=(Resolve-Path ../../.venv/Scripts/python.exe).Path
$env:TEMP=(New-Item -ItemType Directory -Force LocalData/Perf/Temp).FullName
$env:TMP=$env:TEMP
& $env:YUETU_PYTHON -m pip install --no-deps --no-cache-dir --target LocalData/Perf/ort onnxruntime-gpu==1.22.0
& $env:YUETU_PYTHON -m pip install --no-deps --no-cache-dir --target LocalData/Perf/convert onnx==1.18.0 protobuf==5.29.5 typing_extensions
& $env:YUETU_PYTHON -B Detection/prepare_patrol_gpu.py
```

缺少匹配模型或可用 CUDA 时，子进程可回退 CPU，面板会显示实际设备。手动对照可在启动前将 YUETU_DEVICE 设为 cpu。现场使用默认自动选择。不要用 CPU 模式覆盖已保存的 GPU 测试日志。

```powershell
& $env:YUETU_PYTHON -B Detection/prepare_patrol_gpu.py --verify-only
./tools/Stage1.ps1 -Mode PerfReview
./tools/Stage1.ps1 -Mode Perf5 -Seed 82631 -Count 8
& $env:YUETU_PYTHON -B Detection/check_patrol_perf.py
./tools/Stage1.ps1 -Mode EditMode
```

Perf5 需要已有的 194 张空墙基准图，缺失时先运行 Reference。对照脚本还需要本机 LocalData/Perf 的优化前 CPU 日志和 LocalData/验证记录 中原 A01 的 Mixed5-82631-8 存档。复测结果单独写入 LocalData/Perf。仅检验虚拟场景的联合系统，无法据此推断实车检测精度。

## 本次实测

使用 RTX 4060 Laptop，交互窗口 1704×866，右视角，三摄预览和候选框同时开启。CPU 日志为 CPU-20261229-103759，GPU 日志为 Fusion-20261229-105237。两个版本均完成 69 个采样点，首末采样里程为 0 和 34 米。

| 项目 | 原版本 | 优化后 |
| --- | ---: | ---: |
| 首次检测返回 | 3.61 秒 | 5.75 秒 |
| 热身后三路推理中位数 | 535 ms | 232 ms |
| 热身后端到端中位数 | 554 ms | 267 ms |
| 平均渲染 FPS | 113.7 | 125.8 |
| 行驶帧耗时 P95 | 14.5 ms | 12.4 ms |
| 排除正常停车的累计静止时间 | 14.60 秒 | 0.00 秒 |
| 含停车的路线耗时 | 39.42 秒 | 25.51 秒 |
| 采样最大间隔 | 0.50 米 | 0.50 米 |

交互测试的额外空墙证据使车辆在 16 米处也能停车，原来约 22 米处的裂缝仍成功确认。30 米处刚开始显示的细小湿区在两版中都未触发停车。首次启动更慢。帧率和延迟受机器负载影响，不能推断在更高倍率或其他显卡上也没有停顿。

独立五趟复测使用种子 82631、八处随机、两处固定和两处手动病害。原 A01 日志中的耗时为 560.7 秒，本次为 231.0 秒，均使用检查器的计时边界。970 组三摄、4868 个候选的框位置、类别及筛选结果一致。56 条确认记录的触发与停稳帧号、位置、六张对应照片均与基线相同。47 次停车，无误报、无重复停车。58 次应检中第 2 天的 M001、M002 仍漏检。确认记录中 33 条仅由墙面变化支持。
