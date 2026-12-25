# CrackLab V4.3：物理快照到墙面显示

V4.3 **不修改力学求解器或 Unity 原场景**。本次接通 V4.0 快照 → 只读显示缓存 → 可选 Unity 墙面预览，并提供数据制备和模型实验接口。默认显示物理骨架与当前开度，不生成水渍或其他病害。V4.1 禁入区和 V4.2 圆环结构耦合尚未接通；V4.2 已有水网络继续独立运行，不作为贴图开关。Unity 原有 V3.1 回放不变。

## 复现本地演示

在 `tools/cracklab-v4` 下运行（Python 3.10+，制备时按需安装 PyYAML；训练才需要 PyTorch）：

```powershell
python -m pip install -r v43/requirements.txt
node v43/make-snapshots.cjs D:/UnityTestCache/v43-demo/snapshots
python v43/export.py D:/UnityTestCache/v43-demo/loaded D:/UnityTestCache/v43-demo/snapshots/growth.json D:/UnityTestCache/v43-demo/snapshots/loaded.json --wall-id demo-42 --verify-last
python v43/export.py D:/UnityTestCache/v43-demo/closed D:/UnityTestCache/v43-demo/snapshots/unloaded.json --wall-id demo-42 --verify-last
```

同目录顺序传入快照可复用历史缓存，输出目录始终保留最后一帧；要同时保留不同帧请分别导出到不同目录。`manifest.json` 保存原始/显示骨架、墙块及裂段/分支寻址、物理开度和时间；`history.json` 用于恢复显示状态，底层物理快照不变。时刻变更由调用方提供快照，非 Unity 内实时求解。图片为透明物理覆盖率图，裂缝可能很淡：亚纹素裂缝不会强制加粗，`maxOpening` 不用于当前渲染。

### Unity 接入

打开原工程和原场景，在想贴裂缝的墙面新建一个空物体，添加 **CrackLab → V4.3 Wall Preview**。该物体原点和朝向定义墙面坐标：本地 +X 向右、+Y 向上，单位米，默认沿本地 +Z 偏移 2 mm 避免 Z-fighting。建议缩放设为 1。`Bundle Directory` 填绝对路径 `D:\UnityTestCache\v43-demo\loaded` 后进入 Play。只绘制每个瓦片的内容区，邻接重叠边作为采样边界；同路径内容不变时复用纹理；切换时间由调用方以 `TryLoad(absoluteDirectory, out reason)` 载入另一个对应快照的目录。可自行给组件赋引用本项目 `CrackLab/WallPreviewV43` 着色器的材质（构建时防止着色器剔除）。默认不会附加到场景，也不会替换原时间轴。

## 真实数据与训练结果

- **TTD 已进行真实准备与模型 A 实验。** 只用官方 Hugging Face 数据 <https://huggingface.co/datasets/TACK-project/TACK_Tunnel_Data>（CC BY-NC 4.0）中 CSV 标为 `target=1` 的 758 个裂缝正样本：全部 758 可用，677 条线监督、70 条宽/区域掩膜只作外观参考，得到 6906 对骨架（4866/1266/774）。官方划分保留；133 个相机贴片组跨越官方划分，已报告而不掩盖。`prepare_ttd.py` 用索引掩膜 `40=Crack,160=Water,200=Leaching` 的原始映射制备数据。
- 在 RTX 4080 SUPER 上以 seed 43、30 epochs 实际训练轻量 1D Conv（`shape.py`），权重和报告在 `trained/ttd-official-positive-30ep/`。**验证/测试像素偏移 MAE 相对粗线改善约 7.2%/7.4%，但测试预测平均转角 3.79° 对真实细线 11.70°（粗线 2.58°），曲折度 1.033 对真实 1.063（粗线 1.028）。** 误差降低但几乎没学到真实细小曲折，因此实验 **未获准用于显示或生产**，默认导出仍用物理骨架。`eval_shape.py` 给出分隧道、转角与曲折度报告；官方划分存在组重叠，结果不是留一隧道测试。
- **第二轮 A0–A3 形态对照已完成**（`round2/EXPERIMENTS.md`）：实测 A1 统计采样、A2 升级损失 Conv、A3 条件 VAE，并复核同图/同骨架跨划分泄漏为 0、官方相机贴片组 121 组重叠已披露。独立测试集中 A2 转角 W1 从 A0 8.03° 降到 5.08°、曲折度误差 .0304→.0263，但自相关误差变差；A1/A3 各有取舍。物理约束缩回后残余违反率/自交均为 0，但**没有模型同时通过全部形态+物理验收，默认显示未接入任何学习模型**；权重、报告、对照图在 `trained/round2/`。
- **第三轮：按类别训练了轻量局部图样渲染器**（`algorithm/README.md`、`trained/round3/`）。TTD 全量 3774 对图像/掩膜已下载并验证；按官方 split 分别训练 Crack（20 epochs，test RGB L1≈0.10、掩膜 IoU≈0.9997，批准）、Water（RGB L1≈0.061，批准）、Leaching（RGB L1≈0.185，不批准）。Crack 在真实物理 manifest 的 6 个有裂缝瓦片全部由学习渲染器接受、0 回退；输出的物理覆盖率 alpha 不被模型改变。dacl10k 19 类仍未训练（官方 S3/GigaMove 不可用，未用第三方镜像）；TTD Water/Leaching 官方 split 样本很小，泛化未验证。
- **dacl10k 未下载/未训练。** 官方 toolkit 所列 AWS S3 下载地址实测返回 `AllAccessDisabled`；官方 README 链接的 Voxel51 第三方 HF 镜像许可标为 cc-by-4.0（与官方 CC BY-NC 4.0 不一致），未擅自用于训练。当前数据脚本支持 COCO/索引 PNG/YOLO，不直接解析官方 LabelMe 多边形；后续需补转换并用获授权官方包重试。
- `python v43/dataset.py prepare --help` 保留两套官方数据映射、质量报告、掩膜/叠图和 pair 导出；未把夹具或第三方镜像冒充真实数据集。
- `python v43/appearance.py handoff` 提供模型 B ControlNet 训练交接配置；`run_localized(...)` 提供局部离线推理/拒收接口。**外观模型 B 未训练**：无生成权重、无 B/C/D 对照、未把实验推理接入默认导出。
- `eval_shape.py` 对已保存模型报告像素误差/转角/曲折度；仅诊断，不写回求解器或显示。`python v43/evaluate.py` 对独立可见掩膜做像素 IoU/容差指标，不是准确率或真实感评分。
- `python v43/evaluate.py <control.png> <独立可见掩膜.png> --radius-px 1` 报告对齐后的像素 IoU、容差召回/精确率和面积比；这不是盲评真实感、分支/宽度评价、四组 A–D 对照，或 YOLO 增强验证。当前只完成 A 组物理宽度显示的演示，不报告 B/C/D 结果。

## 本机验证

- `python -m pytest v43 -q`：38 项通过（新增真实数据后本机 38 项；数据集专项 23 项另位于 `v43/tests/`）。`node test.cjs --no-browser`：V4.0/V3.1 回归 10 项通过，浏览器检查跳过。`node tunnel42/test.cjs`：水网测试通过。
- 用真实 V4.0 求解器离线生成 1、3、4 秒快照：裂段数 40 → 108 → 108，当前最大开度约 0.00932 → 0.01015 → 0 mm。增长、卸载快照均可恢复，旧缓存只重写受影响的瓦片；本机演示目录 `D:\UnityTestCache\v43-demo\loaded`、`D:\UnityTestCache\v43-demo\closed`。
- 新 Unity C# 脚本用 Unity 自带 Roslyn 和工程现有引用独立编译通过；项目已被另一个 Unity 实例打开，批处理导入被拒绝（退出码 21），没有关闭该实例，着色器与墙面 Play 模式仍待验证。
- TTD 真实子集已下载到 GPU 机 `/root/data/TTD` 并制备于 `/root/data/ttd-prepared`，模型 A 产物在 GPU 机 `/root/runs/v43-shape/`，本地副本见 `trained/`。dacl10k 官方包当前不可达，未用镜像替代。首次 HfApi 批次下载遇到镜像限流，最终仅通过官方 HF resolve 获取正样本子集（758 对）；其他负样本/水渍/溶出样本未下载，不作为已训练数据。
