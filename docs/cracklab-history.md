# CrackLab V3.1 裂缝演化预览

## 在 Unity 看效果

1. 用 Unity `2021.3.21f1c1` 打开 `D:\UnityProjects\YuetuSPS-CrackLab`，运行 `Assets/Scenes/SampleScene.unity`。
2. 在 Game 左下展开 **Time controls**。**只想看裂缝自动生成和演化时，直接点三个示例按钮之一**：`0.05 MPa`、`0.10 MPa`、`0.15 MPa`。它们固定使用种子 `42`、时长 `180 s`、墙面里程 `6 m`、高度 `4 m`，自动开始真实求解并把巡线车移到 Camera3 侧墙观察位置；时间轴从头以 2 倍速播放，到 180 s 约为 90 秒真实时间。可用 **Pause / Reset / Advance to (s)** 或滑块查看。已有未保存配置会随之重置，原来的手工参数不会被加载。

   要自定义工况，填写 **Pressure (MPa) / Seed / Duration (s)**，点 **New calculation**；这是从当前仿真秒开始的恒载计算。也可点 **Load bundled replay**（内置示例为 0.10 → 卸载 → 0.10 MPa）或 **Import JSON** 回放保存的历史。修改载荷后点 **New calculation** 会重新开始一个工况。
3. 切到巡线车视图，按 `3` 看侧墙。示例贴在里程 6 m 附近、高度 4 m；车组可走到约 10 m，再前后微调。
4. 拖动裂缝时间滑块。已算过的时刻立即显示；拖到未计算的时刻，后台 C# 求解器继续向前算，面板显示已算到的秒数。往回拖只隐藏较晚出现的裂段，不重新求解。内置回放示例在 0 秒没有裂段，1 秒 7 条，20 秒 33 条，60–180 秒 38 条。可调整 **Mileage / height / patch size (m)** 改动墙上位置和显示尺寸。
5. 点 **Follow simulation clock** 退出预览。正常播放、加速、向前推进时，裂缝改为跟随统一仿真时钟。拖动只预览裂缝，不倒带全局事件或其他状态。

内置恒载示例（C# 求解器与 CrackLab 原版逐条核对）：

| 载荷（MPa，恒定） | 种子 | 20 s 裂段 | 60 s 裂段 | 180 s 裂段 |
|---|---:|---:|---:|---:|
| 0.05 | 42 | 7 | 10 | 20 |
| 0.10 | 42 | 33 | 38 | 38 |
| 0.15 | 42 | 44 | 158 | 226 |

## 范围与实现

`CrackLabSolver` 是从 CrackLab V3.1 移植的纯 C# 模块，包含随机材料、应力计算、局部损伤与裂段事件。`AdvanceTo(seconds, pressureMpa)` 的载荷从上次计算终点起生效；接口支持分段给载，当前 Unity 面板只提供恒载工况，并未把载荷变更接入全局事件队列。`CrackLabRun` 在后台推进求解，并向 Unity 主线程交付裂段快照。

`CrackHistory` 对裂段出现时刻二分查找；`CrackHistoryView` 将局部坐标映射到墙面。只拖动已计算的历史时，调整网格可见索引，不重算物理。显示线宽不等于实际开口。这是裂缝几何而不是人工标注；本版不把求解器或历史写入全局时间快照，也不用于工程安全判断。

Windows Unity EditMode：29 项通过。种子 42、`0.1 MPa → 0 → 0.1 MPa` 三段各 60 秒的结果，与原版导出逐条对照：38 条裂段的起止坐标全部一致，出现时间误差不超过 `1e-5 s`。另有三个内置恒载示例的裂段数对照、裂段与 Camera3 的对齐及原功能回归测试。报告 `D:\UnityTestCache\results\cracklab-examples-all.xml`。尚未手动验收 Game 视图交互。
