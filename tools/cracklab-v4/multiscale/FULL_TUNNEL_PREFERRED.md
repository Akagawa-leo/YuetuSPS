# 全隧道粗概率 + 用户满意版核心局部生成

当前独立工作区分支：`feature/full-tunnel-preferred-core`，从 `1ea8f3e` 分出。**根目录当前工程和 `D:\UnityProjects\YuetuSPS-CrackLab` 没有修改。**

## 硬约束

`tools/cracklab-v4/v4-core.js` **字节级未改**：SHA-256 `789f99b53e6ead08ee3cfc3f6dce2eac437197606434e52e599eda16a506bdc4`，与 `1ea8f3e` 中相同。没有加入后来版本的 `sourcePoint`、方向锁定、长度截断或带符号 20° 转角限制。局部裂缝严格由这版能量束算法生成。

## 外围模块

`multiscale/full-tunnel.cjs`：

- 复用 `tunnel42` 的 20 m 环境/水网/简化环向结构与 `multiscale/field.cjs` 的粗危险度；
- `advanceTo(t)` 期间记录每条新粗裂缝的起裂时间、位置、方向和结构内表面三向应力；该记录进入 `capture().lodRegistry` 并随快照恢复；
- `observe(camera)` / 异步 `observe` 根据位置窗口和提前量触发局部块生成，不触发全局物理改变；`observe(null)` 释放局部缓存；
- 局部块调用原版 `CrackLabV4`：`farField` 传结构源应力，`pressure:0`，`maxSeeds:1`，`pathPolicy:'energy'`，固定局部种子；若首个种子未长出裂段，按固定偏移重试最多 4 个种子，取第一个有裂段的结果。粗裂缝 ID 与局部实例绑定；再次进入同区域同粗骨架状态时复用缓存，释放后重建得到相同裂段坐标；
- 粗细不严格逐点一致：粗层只决定是否有记录与何时触发、提供 ID/位置/应力作为输入；没有强制局部起点或长度。`no-local-crack-from-preferred` 时如实返回空裂段，不用假数据填充。

## 实际结果

命令：`node multiscale/full-tunnel-test.cjs`；预览：`full-tunnel-demo.html`（数据 `full-tunnel-validation.json`）。

- 20 m、480 粗单元、6 h：7 条粗裂缝，117 个潜在单元，危险度均值 0.244；
- `v4-core.js` SHA-256 与喜欢版一致；
- 摄像头路线扫描 vs 不调用摄像头：粗场逐值相同；
- 目标 `crack-81`：原版核固定种子 `-1379599720` 局部生成 **8 裂段 / 23.1 mm、中心距 22.8 mm**；缓存释放后重访、JSON 恢复后重访均保持相同 ID 和逐条坐标；
- 测试约 28 s；13 次实例化（包括不同粗状态/重访重算）中 3 次原版核未生成裂段，明确记录为无局部裂缝。粗细形态不一致是当前近似边界。

**限制**：不是 100 m 全时段精确跨尺度求解；粗层裂缝不代表精细模型必然在同一点起裂；局部源点/长度无强约束；概率代理未标定；未接 Unity 真实 Camera。不要用于工程安全或寿命预测。

## 人工核验流程

在 `tools/cracklab-v4` 下运行 `node multiscale/full-tunnel-inspect.cjs`：输出核心哈希、480 粗单元/8 条粗裂缝（含固定 demo-anchor）、前 5 个候选位置、跳转到 `crack-81` 后的原版精细结果（8 段/23.1 mm/中心距 22.8 mm）、离开缓存 0 和重访坐标一致。再运行 `full-tunnel-test.cjs` 做完整断言（约 1–2 分钟），或用 Edge 打开 `full-tunnel-demo.html` 看实际图（由 `full-tunnel-preview.cjs` 生成）。

## Unity 运行入口

`Assets/Scripts/FullTunnel/FullTunnelLodBridge.cs` 在 `SampleScene` 启动时自动挂载。它启动本机 `D:\nodejs\node.exe` 运行 `tools/cracklab-v4/multiscale/unity-bridge.cjs`（计算仍由未修改的 `v4-core.js` 完成）。

- 左上角 HUD 显示 20 m 粗概率缩略图、480 单元/8 条粗裂缝/117 个潜在单元与候选位置；
- 点击「查看精细裂缝」会切到 Camera3 并把镜头组移动到该候选位置，在侧墙生成原版核心返回的精细裂缝网格；
- 点击「下一个」切换粗裂缝 ID；点击「释放」删除局部网格并清空 Node 局部缓存；
- 只是编辑器/Windows 运行所需 Node 桥接，不是 Unity 内嵌 JS 引擎；脱离本机 Node 的独立播放器不能直接运行。

Unity 2021.3.21f1c1 批处理编译已通过（退出码 0）；HTML/Node 数字验证仍以上文命令为准。

## 同步演化模式（当前 Unity 窗口）

Unity `Update` 每约 0.35 秒推进仿真时间（演示 1200 仿真秒/真实秒，约 4 倍速度；观察窗口收窄以减轻 Node 单 tick 负担），向 `unity-bridge.cjs` 发送 `tick`，相机窗口使用 Camera3 当前聚焦粗裂缝的位置预取。Node 对窗口内的粗裂缝维护持续性的原版 `CrackLabV4` 实例，每个 tick 传入当前结构应力并调用 `step(dt)`；离开窗口时暂存其 JSON 状态并销毁活动网格，再进入恢复同一实例状态。Unity 只更新当前视野内的精细裂缝网格。HUD 实时显示时间、粗裂缝、候选、视野段数、缓存。此模式不修改 `v4-core.js`，仅由外围代码调用它的公开 API。


## 展示增强（外围，不改核心）

- 局部 `maxSeeds=3`，并在 preferred core 的公开选项里打开低速率徐变/退化原型；外围只调用原版选项，不修改 `v4-core.js`；
- 局部实例按粗裂缝 z、θ 放在圆柱墙面并按切向定向，Camera3 移到对应径向观察；
- 演示时钟约 1800 仿真秒/真实秒，局部驻留状态按 ticks 持续 step；观察窗口约0.7m覆盖邻近裂缝；
- 这些增强改变实际演化输入/时长/摆放与相机，核心算法仍原封不动；长时间结果仅原型。
