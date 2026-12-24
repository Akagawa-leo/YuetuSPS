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

## 真实数据与模型接口（目前未训练）

- `python v43/dataset.py prepare --help`：只使用 dacl10k / TACK Tunnel Data（`tack_tunnel_data`）本地官方数据及元数据。选与实际本地数据吻合的 `coco`、`index_mask` 或 `yolo` 输入格式，填写官方版本、标注、分类/裂缝 ID 映射和源划分/区段组；找不到映射不推断类别。可生成质量报告、掩膜、骨架叠图和 `pairs.jsonl`。目前仅用明确标记的测试夹具验证，未生成真实数据集标签清单、可用样本统计或真实骨架叠图。
- `python v43/shape.py <pairs.jsonl> <output> --validate-only` 检查数据契约及组/图片泄漏。去掉 `--validate-only`，安装 PyTorch 后可实验训练带粗线基线的 1D Conv。闭环由数据处理保留，但不用于此开放路径模型。像素偏移未经物理尺度标定，不用于生产显示。
- `python v43/appearance.py handoff` 提供 ControlNet 训练交接配置；`run_localized(...)` 提供局部离线推理接口，只允许明确提供本地模型和独立测量可见掩膜，生成失败退回宽度控制图。当前无生成权重、无外观训练运行结果，也未把实验推理打开到默认导出链路；默认输出不使用学习细化或生成外观。
- `python v43/evaluate.py <control.png> <独立可见掩膜.png> --radius-px 1` 报告对齐后的像素 IoU、容差召回/精确率和面积比；这不是盲评真实感、分支/宽度评价、四组 A–D 对照，或 YOLO 增强验证。当前只完成 A 组物理宽度显示的演示，不报告 B/C/D 结果。

## 本机验证

- `python -m pytest v43 -q`：38 项通过。`node test.cjs --no-browser`：V4.0/V3.1 回归 10 项通过，浏览器检查跳过。`node tunnel42/test.cjs`：水网测试通过。
- 用真实 V4.0 求解器离线生成 1、3、4 秒快照：裂段数 40 → 108 → 108，当前最大开度约 0.00932 → 0.01015 → 0 mm。增长、卸载快照均可恢复，旧缓存只重写受影响的瓦片；本机演示目录 `D:\UnityTestCache\v43-demo\loaded`、`D:\UnityTestCache\v43-demo\closed`。
- 新 Unity C# 脚本用 Unity 自带 Roslyn 和工程现有引用独立编译通过；项目已被另一个 Unity 实例打开，批处理导入被拒绝（退出码 21），没有关闭该实例，着色器与墙面 Play 模式仍待验证。
- 本机未找到 TTD/dacl10k 正式图像与标注，也没有为该工程加载训练模型。未用其他数据集替代、未下载训练产物。
