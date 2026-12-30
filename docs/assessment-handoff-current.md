# YuetuSPS 研判 V1｜方向调整前交接

**当前版本可演示地铁隧道的「巡检档案 → 规则研判 → Unity 看结果」。** 裂缝和渗漏有参考资料可查；模型接口可选，不能改判读结论。这一版不做工程安全评级。本文记录现状，不把旧待办自动延续到下一阶段。

## 1. 接手位置

- 开发工程：`D:\UnityProjects\YuetuSPS-Assessment-Dev`，分支 `feature/assessment-v1`，`HEAD` 为 Stage 1 的 `0009d62`。**研判改动仍在此工作区，未提交、未推送；仅凭 GitHub 无法还原。** 本次只改交接文档，没有提交代码。
- 原始 Stage 1：`D:\UnityProjects\YuetuSPS-Stage1-Latest`；原本地 V5：`D:\UnityProjects\YuetuSPS-Upgrade`。不要覆盖或混入。研判开发使用 Stage 1 原巡线车和 `ThreeDayReplay` 场景。
- `LocalData/` 被 Git 忽略：包含本地环境、巡检档案、报告、测试日志和模型预设。换机器须单独准备；不要提交图片、私有现场数据或密钥。

## 2. 已经有什么

| 内容 | 当前行为 |
|---|---|
| **巡检与档案** | 原 Stage 1 三摄巡检、发现新目标停车、停稳复拍、跨日归档都保留。停车是 Unity 仿真，不是实车制动。 |
| **研判规则** | Python 读档案和任务状态，先判断是否同一病害、覆盖能否比较、标定是否齐全。部分覆盖时可显示原始差值，但不判增长；未测尺寸留空。未检出不等于修复。 |
| **Unity 窗口** | 双日对比可手动生成研判；结果区展示原因、差值、复查建议和参考出处。面板用了前层不透明底板和换行；两期都没有观测时禁用生成。 |
| **参考知识** | 24 条：16 条来自裂缝、渗漏的两条 FMEA 链，8 条来自 3 篇 CC BY 论文。规则报告用直接词法检索，引用可回查。LightRAG 1.5.7 有独立试验索引，用词面向量，未接报告；不等同语义检索或图谱。 |
| **模型接口** | 已由本机 Ollama 切换到**可配置的 HTTPS OpenAI 兼容接口**，默认关闭。模型只能选择已知引用 ID、排序已有复查建议；不写病因、测量值或评级。失败回退规则版。 |
| **正式条款** | 登记结构和适用日期/范围校验已实现。当前批准条款 **0 条**。8 条公开地铁运维管理摘录是待审候选，不是已启用规范依据。 |

## 3. 怎么快速复核

**不必重跑巡检。** 打开开发工程（Unity `6000.7.1f1`），进 Play，点 Unity 顶部 `Demo → Review Saved Assessment`，用已保存的两期裂缝档案生成研判。想看小车才走另一条入口：`Demo → Play Unified Patrol (A+B+C)` →「虚拟小车巡检」。`SampleScene` 本身不显示该巡检入口。完整命令见 [快速启动](assessment-quickstart.md) 和 [走查说明](assessment-walkthrough.md)；走查说明中的词法成绩是早期基线，后续结果在工作日志。

**已验证样例**：档案 `A-d13123b6d4eb497baeb449ba5ee0b862`，仿真日期 `2026-01-02`、`2026-01-03`。记录的可见长度差为 **+506.8 mm**；两期均为部分覆盖且缺标定，显示「不可比，不判趋势」。输出 `LocalData/Assessment/<实验>/<报告号>/`，规则报告为 `result.json`；启用模型后，模型排序另存 `model_review.json`。

**验收证据**：最近一次全量 Python 127 项：126 通过，1 项可选 LightRAG 集成跳过；LightRAG 曾在独立环境验过。Unity EditMode **39/39** 是较早批次；接口预设替换后做的是独立 C# 编译通过，不是重新运行完整 Unity 测试。用户已手动确认原窗口能完整读到 `+506.8 mm` 和不判趋势原因；之后反馈整体「能跑，但交互太多」，最新一轮没有独立核对真实接口回包。日志位置见 [工作记录](assessment-worklog.md)。

## 4. 代码和资料入口

- Unity：`Assets/Inspection/ComparisonPanel.cs`（窗口）、`AssessmentRunner.cs`（启动与回读）、`Assets/Editor/AssessmentReviewMenu.cs`（样例入口）。
- Python：`assessment/cli.py`（命令入口）、`archive_adapter.py`（只读档案）、`history.py` / `rules.py`（规则判读）、`report.py` / `report_context.py`（报告、参考出处和可选模型排序）。
- 知识与数据：`assessment/knowledge/reference_corpus.json`、`reference_seed.json`、`formal_clauses.json`；现场数据申请模板 `assessment/knowledge/field_data_request.template.json`。待审资料、参考知识、正式依据和验证数据不得混用，仿真真值只用于独立评测。
- 模型：`assessment/examples/AssessmentModelPreset.example.json` → `LocalData/AssessmentModelPreset.json`；密钥从预设指定的环境变量读，默认 `YUETU_ASSESSMENT_API_KEY`，不写进 JSON。向配置的接口只发必要状态、参考片段和候选建议；不发照片、原始档案、位置或档案号。旧 `AssessmentModel.json` 不再读取。

## 5. 留给新方向的决策

- **先确认要解决什么，再选旧待办。** 「快速审阅」是用户反馈衍生的建议，尚未做成产品界面；如新方向仍重视演示，可默认只展示结论、复查建议和出处，照片、日期、路径放进详情。已有样例快捷入口能避免每次完整跑巡检。
- **接口部署**：只有指定真实服务、模型及密钥后才做实连验收。当前模拟接口测试通过，不报告真实服务已经验收。无需为验证规则窗口先开模型。
- **工程应用**：真实两期现场档案与适用地铁技术条款仍待取得、授权和专业审核；合成测量结果不用于设现场阈值。
- **旧扩展暂不启动**：语义/图谱检索、巡检完自动研判、改档重算、月度回归、光照和声音。按新目标决定保留、延后还是删除；不作为基础窗口的完成条件。

接手 agent 先读本文、查 `git status --short --branch`，再根据用户的新方向决定改动。详细旧待办见 [原交接清单](assessment-handoff.md)。每批执行后在 [工作记录](assessment-worklog.md) 追加改动、命令、结果、证据和未完成项。不要把待办写成已验收，也不要把本次整理当成代码快照或提交。


## 6. 2026-12-30 增量：每次研判固定包含总体分析与条件性未来风险

- **长期功能**：每次通过 CLI 或 Unity「生成研判」都会在结构化结果中确定性生成 `overall_analysis`（开头总体分析）与 `future_risk`（结尾条件性未来风险分支），并额外写出可读 `report.md`；Unity 结果区按「总体分析 → 既有具体研判信息 → 未来风险（条件性分支）」展示，兼容没有新字段的旧报告。
- **分支与边界**：按当前档案病害组选择分支，纯裂缝不生成排水/渗漏分支，纯渗漏不生成裂缝受力分支；所有分支为 `conditional_unverified`，包含支持事实、未知、可跟踪条件、复查与升级条件及档案范围限制。原始差值不写作增长，缺观测不写作无病害，不虚构概率、安全等级、数值预测或物理模拟，不把候选受力/排水成因写成已证实。
- **Schema/缓存**：报告与状态 `schema_version` 升至 `1.1`，引擎版本 `assessment-p1/1.1`，`versions.report_schema` 纳入版本与报告 ID；旧缓存因字段/版本/`report.md` 校验不通过会重算。模型仍只排序已有引用/复查建议，不写总体分析、未来风险或既有规则结果。
- **验证边界**：Python 全量测试已跑并通过（见 [工作记录](assessment-worklog.md)）；本环境未运行 Unity EditMode/实屏，C# 新解析测试只写入 `AssessmentRunnerTests.cs`，需在有 Unity 的机器复跑。
