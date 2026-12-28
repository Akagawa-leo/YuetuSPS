# 个人训练成果与复核

在仓库根目录使用分支 `feature/patrol-training-v2`。本分支保留三方集成候选 0c75c08 的提交历史，包含队友的算法和接口。以下列出个人训练与标定的输出。

## 三摄巡检使用的检测模型

- [Detection](../Detection) 包含 ttd_best、ttd_residual、ttd_bn、ttd_sim 的 ONNX，纹理分类器和 [V2 配置](../Detection/ttd_v2.json)。原有 best.onnx 是基础检测器。V2 为组合模型，不能只替换 best.onnx。
- [TTD](TTD) 提供 PyTorch 权重、训练日志、[常规评估](TTD/v2_test.json)、[低误报评估](TTD/strict_test.json)和模拟域评估。best.pt 与 epoch24.pt 内容相同。检查点包含 weights 和 epoch，不含优化器。沿用训练脚本时将所需检查点复制到 LocalData/TTD。运行 Unity 直接使用 Detection 中的文件，见[启动说明](../docs/stage1-merge.md)。
- 实拍评估中常规裂缝命中 83、误报 36、漏检 21，低误报模式分别为 63、10、41。仿真中的墙面变化检测也参与停车，不能据仿真停车结果推算实拍准确率。

## dacl10k 外观渲染实验

[19 类目录](../runs/dacl10k-ninja-baselines) 每类含 renderer.npz、renderer.json 和 train_report.json，另附逐轮日志、[汇总](../runs/dacl10k-ninja-baselines/SUMMARY.md)及 [Unity 复核表](../runs/dacl10k-ninja-baselines/unity-review.csv)。用队友 A 的 [V4.3 算法](../tools/cracklab-v4/v43/algorithm)训练。这些权重输入轮廓生成外观，不承担巡检识别。全部保留 approved=false，验证集 RGB L1 超限且无独立测试样本。数据来源与许可见各类报告中的 attribution 和 license。

安装 PyTorch 和 NumPy 后，在仓库根目录运行 `python training/verify.py` 检查文件完整性并加载所有渲染权重与检测检查点。此检查不重跑训练。未附原始数据集、个人路径、Unity 缓存或生成的实验图库。完整复现 DaclReview 仍需要数据包、模拟配对数据和本地目录配置。
