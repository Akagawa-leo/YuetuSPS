# 统一仿真时间轴（第一版）

本分支基于 `feature/simulation-parameters`，不改变隧道和故障素材、已有参数界面或配置 JSON 格式。不包含 CrackLab 求解器、裂缝回放、物理公式、AI、训练或真实劣化预测。

## 在 Unity 使用

用 Unity `2021.3.21f1c1` 打开 `Assets/Scenes/SampleScene.unity`，按 Play，在 Game 第一屏左下角展开 **Time controls**。默认暂停、从 0 秒开始、1 倍速、短期模式。

- **Continue / Pause / Reset**：继续、暂停、重置。重置保持注册的模型和种子，重建初始状态并清空事件、恢复 1 倍速和短期暂停。
- **Set rate**：设置倍率，范围 `(0, 1000000]`。倍率改变的是墙钟预算，不放大模型时间步。
- **Short term / Long term**：切换模式；先结算旧模式至当前时刻，再用原状态和原时间继续。
- **Advance to (s)**：以仿真起始点为参照的绝对仿真秒（本场景从 0 开始），向前结算到目标。在场景 adapter 中分帧处理，完成后保持暂停。向后请加载早先存档或重置后重新推演。
- **Save snapshot / Load snapshot**：在 `Application.persistentDataPath/simulation-timeline.json` 保存、恢复时间轴快照。这是独立文件，不覆盖原来的隧道参数 JSON；若需要同时复现原始布置，还应保留原参数 JSON。

本阶段不会让原有裂缝、渗水、灯光或音量自行变化：只有将来接入模型和场景映射后，模型状态才可驱动画面。测试使用纯计数器和伪随机状态，无物理意义。

## 模块与接入接口

代码位于 `Assets/Scripts/SimulationTime/`，命名空间 `Yuetu.SimulationTime`。

| 模块 | 职责 |
|---|---|
| `SimulationClock` | 整数微秒时刻（`1 s = 1,000,000 ticks`），维护起点、当前时刻、暂停和倍率。 |
| `SimulationScheduler` | 注册与调度模型、步长预算、模式切换、事件队列、快照恢复。 |
| `EnvironmentState` | 快照、按模型分离的状态、随机种子、事件与审计记录；模型状态使用各自定义的字符串（推荐 JSON）。 |
| `SimulationTimeUI` | 读取 Unity 的独立墙钟输入、提供时间面板和可选 `StateApplied` 场景映射接口。 |

```csharp
var timeline = new SimulationScheduler(start: 0, shortStep: 0.1, longStep: 60, seed: 42);
// crackModel 是将来实现的模型，不随本分支提供。
timeline.Register("crack", crackModel, shortPeriod: 0.25, longPeriod: 30);
long eventId = timeline.Schedule(120, "load-change", "crack", "{...}", switchToShortTerm: true);
timeline.AdvanceTo(180);
ModelState state = timeline.Read("crack");
EnvironmentState snapshot = timeline.Capture();
```

- 每个模型实现 `IEnvironmentModel.InitialState(seed)`，并按需实现 `IStepModel.Step(context,t,dt)`、`IAdvanceModel.Advance(context,t,duration)`、`IEvaluateModel.Evaluate(context,t)`、`IEventModel.OnEvent(context,item)`。`t` 与增量均为秒。长期优先使用 `Advance`；直接函数型可用 `Evaluate`；只有 `Step` 的模型仍按原短期周期运行，不能因此跳过计算。长期聚合是否物理有效由模型作者负责。
- `ModelContext.State`/`Read(id)` 提供本次计算开始前的只读状态。同一时刻到期的更新先共读快照，再一起提交；同一时刻的**多个离散事件**按注册顺序分别提交，所以第二个事件能看见第一个事件的结果。事件前各模型先结算到事件时刻；显式目标也是全指标结算点，即使没有命中周期边界。
- 模型应是仅由输入决定的计算：不直接写 Unity 对象、不使用全局 PRNG、不在回调中修改调度器；随机数游标等内部状态要写在输出状态中。快照恢复要求注册同样的模型 ID 和周期；快照本身不会加载模型代码。
- `Pump(realSeconds)` 用固定仿真量进行墙钟推进，小于一个量的剩余预算保留；显示时间可能量化。离线跑长区间，使用 `AdvanceTowards(target, maxSlices)` 循环或按帧调用，控制前台负载；`AdvanceTo` 是同步便捷入口。只实现短期步进的模型需要逐步计算，不能保证长时间推演很快。
- 后续 Unity adapter 可订阅 `SimulationTimeUI.StateApplied`、比较所关心的模型状态，再调用现有 `SimulationRuntime` 的裂缝位置/大小、声音区间/音量、场景亮度接口。不要每个渲染帧全量重建场景；按指标增量应用，保持调度器不依赖场景表现。

## 测试

`Assets/Tests/Editor/SimulationTimelineTests.cs`：30/60/144 FPS、倍率和暂停重置、周期独立与同刻快照、长期兼容短期模块、定时事件/取消/自动切换、快照 JSON 与种子、分片推进。旧的 `SimulationParameterTests` 用来验证原参数功能没有回归。Unity 编辑器测试的最终结果以实际运行报告为准。
EOF