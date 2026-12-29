# 个人训练成果与复核

在仓库根目录使用分支 `feature/ui-optimization`。本分支沿用 `feature/patrol-training-v2` 的 19 类渲染权重与 V2 检测成果。

## 最新 A04 侧墙识别模型

- [最佳训练检查点](A04/sim_rgb_best.pt) 为第 24 轮 SegmenterRGB，使用 384 × 384 RGB 输入，包含 weights、epoch 和验证指标。[训练代码](../Detection/ttd_a04_train.py)与[标定代码](../Detection/ttd_a04_calibrate.py)随仓提供。旧版 TTD/sim.pt 仍保留。
- Unity 使用 [ttd_sim.onnx](../Detection/ttd_sim.onnx) 和 [ttd_sim.json](../Detection/ttd_sim.json)。[PyTorch 对照数据](A04/sim_parity.npz)用来核对导出结果。运行 `python training/verify.py` 可校验摘要并加载权重。
- [联合检测五趟记录](../docs/evidence/A04/Mixed5-82631-8-joint/summary.csv)和[关闭空墙辅助五趟记录](../docs/evidence/A04/Mixed5-82631-8-noref/summary.csv)使用同一模拟场景。跨种子与长周期结果以项目首页的后续验收为准。
- [GPU 兼容版](../LocalData/Perf/yolo21.onnx)由原 YOLO 基础模型转换而来。随仓提供对应摘要、194 张空墙参考图和回归样例。请按[环境说明](../docs/patrol-performance.md)配置 GPU 依赖。已附模型无需重复转换。训练用的原始配对数据、Python 环境、Unity 缓存和全部运行图库不随仓分发。

## 三摄巡检使用的检测模型

- [Detection](../Detection) 包含 ttd_best、ttd_residual、ttd_bn、ttd_sim 的 ONNX，纹理分类器和 [V2 配置](../Detection/ttd_v2.json)。原有 best.onnx 是基础检测器。V2 为组合模型，不能只替换 best.onnx。
- [TTD](TTD) 提供 PyTorch 权重、训练日志、[常规评估](TTD/v2_test.json)、[低误报评估](TTD/strict_test.json)和模拟域评估。best.pt 与 epoch24.pt 内容相同。检查点包含 weights 和 epoch，不含优化器。沿用训练脚本时将所需检查点复制到 LocalData/TTD。运行 Unity 直接使用 Detection 中的文件，见[启动说明](../docs/stage1-merge.md)。
- 实拍评估中常规裂缝命中 83、误报 36、漏检 21，低误报模式分别为 63、10、41。仿真中的墙面变化检测也参与停车，不能据仿真停车结果推算实拍准确率。

## dacl10k 外观渲染实验

[19 类目录](../runs/dacl10k-ninja-baselines) 每类含 renderer.npz、renderer.json 和 train_report.json，另附逐轮日志、[汇总](../runs/dacl10k-ninja-baselines/SUMMARY.md)及 [Unity 复核表](../runs/dacl10k-ninja-baselines/unity-review.csv)。用队友 A 的 [V4.3 算法](../tools/cracklab-v4/v43/algorithm)训练。这些权重输入轮廓生成外观，不承担巡检识别。全部保留 approved=false，验证集 RGB L1 超限且无独立测试样本。数据来源与许可见各类报告中的 attribution 和 license。

安装 PyTorch 和 NumPy 后，在仓库根目录运行 `python training/verify.py` 检查文件完整性并加载所有渲染权重与检测检查点。此检查不重跑训练。未附原始数据集、个人路径、Unity 缓存或生成的实验图库。完整复现 DaclReview 仍需要数据包、模拟配对数据和本地目录配置。
