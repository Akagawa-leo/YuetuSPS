# 虚拟隧道三天回放与自动巡检（C01–C08）

本分支基于 `feature/simulation-timeline`，升级工程至 **Unity `6000.7.1f1`**，新增独立演示场景 `Assets/Scenes/ThreeDayReplay.unity` 及 C01–C08 个人副本功能（病害双入口添加与锁定、手动演化回放、虚拟小车三路巡检、三路并发 YOLO 裂缝推理、自动停车与当日去重、墙面 Raycast 定位与跨日档案、单帧裂缝可见长度估算、单向语音播报接口）。

## 环境要求

1. **Unity**：`6000.7.1f1`
2. **Python**（启用 YOLO 推理时）：在仓库根目录创建 `.venv` 或使用已安装依赖的环境，并执行：
   ```bash
   pip install -r Detection/requirements.txt
   ```
   Unity 按以下顺序自动定位 Python 解释器：`YUETU_PYTHON` 环境变量 → 仓库/上级目录 `.venv` → 系统 `PATH` 中的 `python`。模型权重位于 `Detection/best.onnx`（当前仅包含 `crack` 类别）。

## 运行方式

1. 用 Unity `6000.7.1f1` 打开仓库根目录。
2. 菜单栏选择 **Demo → Play Three Day Replay**（或打开 `Assets/Scenes/ThreeDayReplay.unity` 点击 Play）。
3. 运行产物（病害配置、采图结果、演化记录、检测记录与播报日志）统一输出至仓库根目录下的 `LocalData/`（已被 `.gitignore` 忽略）。
4. 离线复核脚本：
   - 最近一次停车三路候选框：`python Detection/review.py`
   - 历史档案与裂缝可见长度汇总：`python Detection/archive_report.py`
