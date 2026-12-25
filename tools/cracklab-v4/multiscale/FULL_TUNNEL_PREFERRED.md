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

- 「全隧道时间」默认折叠。展开可查看实际求解里程；「下一个」只选目标，「对准」切到 Camera3 并移动镜头，「最远处」直接查看当前最远的展示裂缝。这些按钮都不发计算请求。
- Unity 在右侧浅色展示位同时布置所有可显示的裂缝。有细裂段则画细网格，否则保留粗算起裂段。黄框只在人工画面叠加。
- 需本机 Node.js，也可用 `FULL_TUNNEL_NODE` 指定可执行文件。

## 当前 Unity：全隧道统一模拟

与上面的旧 HTML/窗口演示不同，Unity 的每次 `tick` 默认推进 630 仿真秒。Node 按粗裂缝 ID 为每条已登记裂缝维护原版 `CrackLabV4`，从各自的起裂时刻开始，按结构源点应力共同推进到本步末。显示位置和镜头都不参与计算，无浅色展示位的裂缝也照常演化。展示位只在起裂里程的同一环内选取，不再沿隧道搬移。结构应力按 `[环向, 轴向, 剪切] → [轴向, 环向, 剪切]` 接到细算网格，对应 Unity 的水平里程与向下环向坐标。

桥接只允许一个异步请求在途，未完成时保留上一帧结果；求解负载高时仿真时钟会变慢，不积压请求。「暂停」在当前步完成后生效。局部 `maxSeeds=3`、原版徐变/退化选项和未标定演示工况保留，不修改 `v4-core.js`。

Unity 以已生成的隧道段数乘每段 16 m 为求解长度（默认 160 m）；隧道长度变化会重新初始化模拟。三处局部沉降载荷按全长比例布置，粗损伤在全长网格上统一判定起裂，不预置自然裂缝。独立 Node 入参未指定长度时仍默认 20 m。`node multiscale/unity-bridge-test.cjs` 验证原版八方向算例一致、近中远段都有自然细裂缝，以及起裂里程与展示里程一致。
