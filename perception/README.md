# 隧道环境基础识别 V1.0

个人副本新增[三路联合感知](../../三路联合感知说明.md)。使用 config.v2.json 可启用共享 V2 双类推理；不传该配置时仍走下文的原检测器。两个配置都支持按 run_id、camera_id、sample_id 查询对应相机最新帧及叠加图。每路仅保存一个最新样本，最多保留 12 路。多相机调用必须指明相机，不能把不带相机参数的全局最近结果用于停车。下文为原版说明。

在 `Akagawa-leo/YuetuSPS` 的 `main@6eef017` 上新增可选感知框架：**原有裂缝 ONNX 检测**、渗水后处理、相对光照判断、声音特征。裂缝部分复用原源码包 `FlawRecognition/Recognition.py` 使用的 `best.onnx`（原样放入 `models/crack/`），保留原来的 640 拉伸缩放、归一化、置信度过滤和 NMS 数值流程；只把原采集卡循环改成由服务接收同一帧输入。**未训练新模型、未改权重、无识别准确率声明**。既有 Unity 模拟与 `HttpPinger` 不变；程序不会读取场景里的裂缝、水浸、灯光或声音故障标签作为识别结果。实测命令、已通过项和待实机联调清单见 [VALIDATION.md](VALIDATION.md)。

## 启动

在仓库根目录，用 Python 3.10+ 安装依赖并启动。Unity 从 Windows 运行时，推荐也在 Windows 上启动 Python，以免依赖 WSL 的端口转发。

```powershell
python -m pip install -r perception/requirements.txt
python -m perception.service --config perception/config.example.json
```

打开 `http://127.0.0.1:8890/health` 和 `http://127.0.0.1:8890/perception/latest`。刚启动时四个模块均为 `no_input`。示例配置会加载自带裂缝 `best.onnx`，收到图像后裂缝返回 `ready`、真实框列表（是否 `detected` 取决于模型）；未配置渗水模型时为 `not_ready`、无光照基准时为 `uncalibrated`；收到完整声音窗口但未加载声音模型时为 `not_ready`，仍可读到特征。未知结论为 JSON `null`，不是“正常”。裂缝推理不依赖场景模拟裂缝标签。

## 离线验证

```powershell
python -m unittest discover -s perception/tests -v
python -m perception.cli --config perception/config.example.json image 'Assets/Data/Flaw/Crack/裂缝12.png'
python -m perception.cli image 'Assets/Data/Flaw/Water/水渍1.png'
python -m perception.cli wav Assets/Data/Sound/fan.wav
```

可以用 `python -m perception.cli image <图像> --test-mask <二值掩膜PNG> --overlay <输出PNG>` 测试掩膜后处理。夹具模式离线显式启用，输出标记 `is_test_fixture: true`；有效区域不代表真实水害。可单独使用 `perception.cli.publish_frame(frame, meta)` 给现存采集程序接入同一张**未标注**的 BGR 图像：在采样时记录元数据，给限频后台消费者传一份拷贝，不另开同一个采集卡、不阻塞现有裂缝推理。外部裂缝 Python/权重不在此远端 Git 树中，本升级不改动它们。

### 光照基准

正常巡检时在一致的相机、曝光等成像配置和 ROI 下采样干净图像，记录当时的位置和时间。对每张正常图像执行以下命令（修改为该图像的采样值；基准文件应放在工程外或 `perception/.local/`）。该命令只在明确确认正常的独立流程中更新文件，在线检测不会学习或覆盖基准。

```powershell
python -m perception.cli record-reference normal.png --confirm-normal --reference-file normals.json --position-m 20 --camera-id left --imaging-profile tunnel-fixed --timestamp-s 12.5
```

在配置 `light.reference_file` 中指向该文件后重启服务。当前用矩形 ROI 近似墙面，请在现场排除黑边、UI、地面和遮挡，改变视角、曝光、分辨率或 ROI 后采集新基准。结果是图像相对亮度，不是照度 lux；示例的 0.8/1.2 比值阈值及连续三帧规则均未标定。

也可使用操作者自行提供的参考 JSON（`reference_version` 必须为 `1.0`）。记录必须匹配检测器的网格、ROI、图像分辨率、`camera_id` 与 `imaging_profile`；每个单元格至少有 `row`、`col`、有限数值 `mean_brightness`（0–255）。手写文件可省略 `valid_pixels`/`valid_ratio`，此时显式给出的亮度视为有效观测；`record-reference` 写出的文件则包含实测有效像素数、比例、时间戳和样本标识。最小示例：

```json
{"reference_version":"1.0","records":[{"camera_id":"left","imaging_profile":"tunnel-fixed","position_m":20.0,"image_shape":[360,640],"grid":{"rows":4,"cols":4},"cells":[{"row":0,"col":0,"mean_brightness":92.0}]}]}
```

（实际记录应覆盖全部 `rows × cols` 个单元格；缺少的单元格不会被比值判定。）检测器配置与参考网格/ROI 不同会返回 `grid_mismatch`/`roi_mismatch`，不会强行比较。

### 渗水 / 声音后续接入

- 渗水需要按实际权重规格实现 YOLO-seg ONNX 预处理、张量解码和类别选择，再把标准掩膜交给既有后处理；不能复用裂缝的框解码。已提供可配置权重位置和注入适配器，不附带数据集或权重。
- 声音用真实混合 PCM 或已有 WAV 计算 RMS、Log-Mel、MFCC。后续把特征顺序、标准化参数和异常模型作为同一套版本化契约接入，另用数据标定阈值；缺模型时不计算异常分数。离线 WAV 无车辆位姿。只加载自己信任的权重及适配器。

## 传输契约（`1.0`）

| 入口 | 内容 |
| --- | --- |
| `GET /health` | 服务是否运行，不代表模型已就绪 |
| `GET /perception/latest?run_id=…` | 最新测量；图像元数据在顶层，声音窗口元数据在 `results[type=sound].sample` |
| `POST /perception/frame` | 原始 JPEG/PNG，查询参数见下 |
| `POST /perception/audio` | `application/octet-stream`，归一化 little-endian float32 交错 PCM，查询参数另含 `sample_rate`、`channels`；每次最多 1 秒 |
| `GET /perception/overlay?run_id=…&sample_id=…` | 当前原图坐标的叠加 PNG：渗水掩膜与裂缝检测框合并；没有可显示内容时 404，JSON 不带大图。旧路径 `/perception/water-overlay` 保留为别名 |

两个 POST 均需 `run_id`、`sample_id`、`timestamp_s`、`clock_type`，可选 `position_m`；视觉另带 `camera_id`、`imaging_profile`。声音时间戳是该 PCM 块首样本时间，音窗不能借用视觉帧的时间/位置；音窗的位姿取窗口起点所在 PCM 块的采样元数据，缺失为 `null`。`clock_type` 为 `local_capture`（标明是本地采样时间）、`simulation` 或 `file_relative`。服务仅绑定回环，默认支持一组活动采样端；不要对公网暴露。图像失联或没有完成音频窗口，超过 `stale_s` 会返回 `no_input`。
