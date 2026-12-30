# YuetuSPS · 三方统一巡检

**Windows 快速启动**　安装 Unity 6000.7.1f1 和 64 位 Python 3.12，双击根目录 [Start-Patrol.cmd](Start-Patrol.cmd)。首次选 4 安装依赖并打开模拟演示。之后选 1 离线模拟、2 架空实车直连、3 离线自检。直连无需部署旧 Java 工程或数据库，仅适用于车轮架空的演示，未接入旧后端的人员靠近停车功能。详见[实车联动与启动说明](docs/agv-wheel-link.md)。

**数字人语音汇报**　首次选 6 安装温和、沉稳两种中文女声并试听，以后选 5 离线播放。未安装自然音色时，选 5 使用 Windows 中文桌面语音。仓库自带完整的 3D 模型、动作和巡检工装图集。实际巡检时，在“档案双日对比(B)”查询同一档案的两期观测并选择“生成研判”，小优会播报结果、证据限制和复查建议。详见[数字人试听与验证](docs/assessment-voice.md)。

**整趟巡检视频**　联合巡检完成一次往返并归档后，后台自动生成 3–5 分钟的中文视频。点「研判视频」或「历史档案」查看进度、播放与更新。小优按本趟统计、重点病害历次照片、研判与处理建议依次播报。打开回放页可跳转章节，展开档案查看每次观测。已有旧环境请先选 4 补齐视频依赖。详见[巡检视频和复核说明](docs/patrol-video.md)。

**个人训练成果**　[19 类训练汇总](runs/dacl10k-ninja-baselines/SUMMARY.md) · [19 套权重](runs/dacl10k-ninja-baselines) · [V2 检测模型](Detection) · [PyTorch 检查点及使用说明](training/README.md)

使用 Unity 6000.7.1f1。正式联调从 PowerShell 运行 `./tools/Stage1.ps1 -Mode Demo`，载入三路 YOLO、V2 和侧摄分割。详见[三方接口与验收](docs/stage1-merge.md)。Unity 菜单 **Demo → Play Unified Patrol (A+B+C)** 保留[无启动参数的基础流程](docs/patrol-replay.md)。

## 全隧道演化演示

全隧道粗概率联动来自 `feature/full-tunnel-preferred-core`，见 `tools/cracklab-v4/multiscale/FULL_TUNNEL_PREFERRED.md`。

**成果演示：双击本目录的 [`index.html`](index.html)。** 页面离线可用，无需安装软件或登录；它回放真实求解器生成的背后水压、结构位移/内应力及局部墙块损伤数据。

本目录整合了已完成的阶段，不再需要分别进入旧分支：

| 阶段 | 位置 | 能看什么 |
|---|---|---|
| 多圆环结构、衬砌背后地下水与联合示例 | `tools/cracklab-v4/tunnel42/` | 正常/堵塞/疏通水压对照、差异沉降、水→结构→墙块单向联合算例。看 [说明](tools/cracklab-v4/tunnel42/README.md) 和 [验收](tools/cracklab-v4/tunnel42/VALIDATION.md)。 |
| 全域损伤与自主起裂 | `tools/cracklab-v4/multiscale/` | 各单元独立损伤、裂缝身份跨时刻保留、观测与物理解耦。看 [算法与验收](tools/cracklab-v4/multiscale/README.md)。 |
| 小时至天级长时间演化 | `tools/cracklab-v4/longterm/` | 0–24 小时徐变/退化对照、7 天载荷循环疲劳与宏步收敛实验；看 [说明与限制](tools/cracklab-v4/longterm/README.md)。 |
| V4.0 局部裂缝物理原型 | `tools/cracklab-v4/CrackLab.html` | 浏览器里改压力、推进模拟、切换损伤/应力/开口图层。说明见 `tools/cracklab-v4/README.md`。 |
| V4.3 离线显示与数据制备 | `tools/cracklab-v4/v43/` | 墙面显示预览、数据管线与渲染训练实验。工作区 runs 中的 19 类渲染基线没有作为检测权重加载。 |
| 讲解稿 | `docs/演示讲解.md` | 3 分钟讲解顺序、可以如实说的话和不能夸大的限制。 |

## 复跑

从本目录执行（Node.js 18+；浏览器自动验收入口需要 Python Playwright）：

```sh
node tools/cracklab-v4/tunnel42/test.cjs
node tools/cracklab-v4/tunnel42/structure-test.cjs
node tools/cracklab-v4/tunnel42/refinement.cjs
node tools/cracklab-v4/tunnel42/make-demo.cjs
node tools/cracklab-v4/multiscale/check.cjs --demo
python tools/cracklab-v4/tunnel42/demo-test.py
node tools/cracklab-v4/test.cjs --no-browser
node tools/cracklab-v4/serve.cjs 8080   # 若要交互使用 V4.0 页面，开 http://127.0.0.1:8080/CrackLab.html
```

`index.html` 的预计算数据已随仓库保留，通常不用重跑；`make-demo.cjs` 只在改模型后重新生成。要求更细的 V4.3 Python 测试、依赖及限制见 V4.3 目录内文档。

## Unity

Unity Hub 开本目录（Unity `2021.3.21f1c1`）与 `Assets/Scenes/SampleScene.unity`。其中保留原有隧道、三视角、参数控制、人工标注、统一时间轴和 C# 局部裂缝演化。Unity 目前不自动运行 V4.2 全隧道水-结构联合算法，也不把模拟水位当洞内水渍或 AI 识别真值。

## 边界

所有物理模型都是未标定的研究原型。当前结构为径向自由度简化环网，不是完整四节点壳；联合为水→结构→局部裂缝单向传递，局部裂缝不回写全隧道；不能用于真实隧道寿命、承载或安全判定。具体已做测试和未满足项在各目录 `VALIDATION.md` 中逐条列出，不把预计算演示当成实时重算。
