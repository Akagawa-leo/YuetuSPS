# 虚拟隧道三方统一主流程（A + B + C · Unity 6000.7.1f1）

本分支 `integration/stage1` 将 A（演化/时钟/人工标注/感知框架）、B（车辆控制/本地档案/双日对比面板/核验 CSV）、C（三维添加/实车模型与三路视角/真实 YOLO 自动停车/定位归档/测长/语音播报）整合进同一套 **Unity `6000.7.1f1`** 工程与统一主流程。

## 基础流程（无 -jointV2 参数）

联合模式的检测来源、记录路径和回归入口见[三方联调说明](stage1-merge.md)。

本修复版保持三路裂缝 YOLO，并在左右相机原始分辨率上额外筛选细线和水迹。打开“虚拟小车巡检”后，从第 2 天出发，等车辆返回并写完报表，再切到第 3 天。点击历史档案可核对原图。用户记录和自动测试记录分开保存。

### 如何解读结果

- `Detection/appearance.py` 只接收 RGB 像素。它在虚拟混凝土背景上寻找局部高对比、相邻且共线的细线，以及低饱和的蓝灰色不规则深色斑块。侧面画幅边缘的规则候选只用于复核，仍由原来的墙面射线和去重流程决定停车。
- `archive.json` 的 method 分别为 yolo、fine-line、stain。后两者的分数是规则评分。水迹只作疑似渗水提示，无法据此判断漏水量。换材质、灯光或真实相机后需要重新验证。W001 使用 seepage 类别并在核验时归入 water 组。
- 任务结束后，在 LocalData/检测记录/Inspection 下按实验查阅三份 CSV。每个已完成任务单独核验。incomplete 表示有观测但没有对应完成记录，保留原始照片和编号，指标留空。not_run 表示未安排巡检。判断预期目标只用内置样例清单，额外手动布置的目标需另行核实。旧任务若未记录动态裂缝开关，只能按导出时的场景推定目标清单。
- 运行时不加载工作区外层的渲染基线。它们训练的是外观生成，不能直接用于推理裂缝或水迹。

1. **Unity**：`6000.7.1f1`
2. **Python**（启用 YOLO 推理与 `perception` 感知服务时）：
   ```bash
   pip install -r Detection/requirements.txt
   ```
   Unity 自动按 `YUETU_PYTHON` → 仓库/上级 `.venv` → 系统 `PATH` 定位 Python 解释器。

## 在 Unity 中体验统一主流程

1. 用 Unity `6000.7.1f1` 打开仓库根目录。
2. 菜单栏点击 **Demo → Play Unified Patrol (A+B+C)**（打开 `Assets/Scenes/ThreeDayReplay.unity` 并进入 Play）：
   - **回放阶段**：可切换第 1/2/3 天、开启 **添加病害（C01/C02）**、同步查看右侧 22 m 处 **A 的 CrackLab V3.1 裂缝随统一时钟生长**、开关 **辅助标注（A · 人眼专用）**，或一键开启 A 的 Node 全隧道求解。
   - **自动巡检阶段**：点击 **虚拟小车巡检**，由 **B 的 `InspectionVehicle` + `Trip`** 驱动 C 的实车外观与前/左/右三路干净镜头，依次运行第 2、3 天往返：
     - 触发 **C04–C08**：真实 YOLO 裂缝检测、自动停车复核、跨日档案、裂缝可见长度估算、中文语音播报日志；
     - 同步写入 **B 的 `Yuetu.Inspection.Archive`**，并在每次任务完成后自动导出 **B 的三张核验 CSV**（`observations.csv`、`evaluation.csv`、`summary.csv`）；
     - 点击巡检面板中的 **档案双日对比(B)**，可直接在 Unity 内并排查看真实归档原图、测量长度与变化量；开启 **辅助标注(A)** 仅叠加在人眼画面，不影响 YOLO 三路输入。
3. 所有运行输出统一落在仓库根目录 `LocalData/`（已被 `.gitignore` 忽略），原始独立演示场景 `Assets/Scenes/SampleScene.unity`（A 全隧道）与 `Assets/Inspection/RoundTrip.unity`（B 独立小车）仍完整保留。
