# 巡线车智能研判与视频交接｜本轮工作总结

**基线：`feature/assessment-v1`。** 本文件汇总本轮已交付、已实测、部分通过和未通过的边界。代码、提交与远端记录以 Git 为准；本文件不把未验收项写成完成。

## 1. 版本与提交

| 提交 | 内容 |
|---|---|
| `2fd2efe` | 研判 V1 / P1：两期规则对照、可比性检查、证据缺口、复查建议、可选模型排序。 |
| `a6f0454` | 研判 1.1：每次生成增加「总体分析」「条件性未来风险」，并输出 Markdown `report.md`；兼容旧报告。 |
| `0857153` | P2 核心：模型审查、受控证据工具、五种逐条决断、三章节正式报告、下游交接模块。 |
| `f3dfbcd` | 审查未通过的 AI 尝试保留为「AI建议 · 存在风险 · 仅供参考」，不进入正式结论。 |
| `85717bb` | 集成交接：P2 研判 → 规划交接 → 视频只读交接 → 现有视频模块；补充集成测试与验收记录。 |
| `0f2cd88` | 集成与验收结果文档更新。 |

上述提交已推送到 GitHub `feature/assessment-v1`。其后本汇总文件另作独立提交。

## 2. 当前链路

`规则研判（1.1）`
→ `可选 P2 模型审查（审查 → 查证 → 决断 → 一次纠错）`
→ 同一 `assessment_id` 下保留三份产物：原始规则报告 `result.json`、AI 审查记录 `review.json`、正式阅读报告 `publication.json` / `publication.md`
→ `p2_integration.py` 生成 `reading_report.json`、`planning_handoff.json`、`video_handoff.json`、`hypothesis_snapshot.json`、`video_source_report.json`、`integration_bundle.json`
→ 预防规划的观测驱动复查计划与独立的 `scenario_comparison`
→ `inspection_video` 导出 `video_generation_handoff.json`、分镜并合成 MP4。

**数据边界**

- 原始测值、标定/覆盖/误差字段、规则状态、必做项不可由模型覆盖；有争议的规则问题转人工。
- 正式结论与未验证 AI 风险建议独立。风险建议只保留在 `manual_review.pending_items[].ai_advisory` 和 Markdown 的风险区，并可作为带 `H_ADV_*` ID 的待验证假设进入规划；永远不是正式结论或已确认事实。
- 风险规划无求解器时明确 `solver_unavailable`，只输出观测驱动复查计划；模拟结果与实测证据分离。
- 视频只读正式有效结论、证据定位、限定语和禁止推论；未验证建议不进入视频。数字人未接入。

## 3. 已实际完成并验证

### 3.1 离线研判与模型对照

- 真实 DeepSeek `deepseek-flash` 双组：有邻近对照记录时查询到 2 条同批次记录，正式复查清单改写为优先统一标定并交叉复测目标与同批次对照 N1/N2（共 6 条有效可见修改）；移除邻近记录时返回 `no_records`，不产生对应修改。
- 两组都保留原始测值和 `+0.08 mm` 不可比限制，不把原始差值写成增长。两组发布状态为 `partial_fallback`：个别被严格校验拦回的条目进入风险提示区并保留规则原文，**不是无降级完整成功**。
- 真实模型样例与风险提示输出保存在 `LocalData/AssessmentExamples/P2-DeepSeek-Pair-Advisory-20261230/`（忽略区，不随 Git 提交）。
- 自动测试：研判 Python **232 项通过、1 项可选 LightRAG 跳过**；视频 Python **31 项通过**；含证据使用门、风险提示隔离、CLI 回退、规划交接、视频只读交接等回归。

### 3.2 端到端

- 实际命令链：`assessment.cli --model-mode review --p2-provider deepseek` 对合成四期夹具生成规则报告、P2 审查、风险提示、集成交接、规划交接和视频交接。
- 实际输出：`LocalData/AssessmentExamples/P2-DeepSeek-E2E-20261230/output/exp-crack-4p/AS-4978e87c9dfecb4d9d6396ae/`。
- `video_generation_handoff.json` 包含 13 条正式有效声明；风险条件分支进入视频；被拦 AI 风险建议文本未进入视频批准声明。
- 用 160×90 合成占位图实际跑通 `inspection_video render`：任务 `JOB-08331f4cd1a9268207b2`，生成 `inspection_report.mp4`（1920×1080，107.33 秒，**无声占位**）。该片用于验证链路，不是最终实机录屏、离线语音成片或数字人成片。

### 3.3 C# 编译

- 使用 Unity 自带 Roslyn 离线编译生产 C#（`Assembly-CSharp`）成功，日志 `LocalData/AssessmentCompile/p2-check.log`。
- `AssessmentRunnerTests.cs` 附加 NUnit 引用后离线编译成功，日志 `LocalData/AssessmentCompile/p2-tests-check.log`。
- 仅完成编译检查，**未运行 Unity EditMode 测试运行器，也未做 Unity 实屏验收**。

## 4. 尚未完成／未通过项

| 项目 | 状态 | 原因／边界 |
|---|---|---|
| Unity EditMode 测试与实屏验收 | **未执行** | 当前 `Unity.exe` 正运行且存在 `Temp/UnityLockfile`；未抢焦点、未杀进程、未并行启动第二个编辑器。 |
| 真实 Qwen 成对验收 | **超时未通过** | 本机 `qwen3.5:9b` 首轮上下文不足，调整后 35/65/120 秒超时并回退 1.1；实际跑通的是 DeepSeek。 |
| 两组真实模型无降级完整成功 | **未达到** | 两组均 `partial_fallback`；部分正确建议被严格语义校验拦到风险提示区，仍需人工复核。 |
| 获批正式条款检索 | **未具备** | 正式条款库 0 条获批；待审摘录未启用；国外案例／论文仅参考。 |
| 规划求解器与真实推演 | **未实现／未验收** | 现有交接只给观测驱动计划和 `solver_unavailable`，没有已验收的概率推演或排程求解器。 |
| 真实实机录屏视频 | **未做** | 当前仅合成占位素材测试片；真实 30–60 秒界面两期对照录屏、数字人、正式配音未完成。 |
| 工作区遗留 | **保留未提交** | `Assets/Editor/AssessmentReviewMenu.cs`、`ComparisonPanel.cs` 的既有 UI override、视频抓拍 C#、部分 video/avatar 文档和 `inspection_video` 的既有未提交改动保留原状，不与本轮汇总提交混入。 |

## 5. 关键文件入口

- 研判核心：`assessment/{report,history,rules,contracts,outlook,report_markdown}.py`
- P2 审查／工具／下游：`assessment/{p2_review,p2_tools,p2_downstream,p2_integration,p2_deepseek,formal_retrieval}.py`
- CLI：`assessment/cli.py`
- Unity 研判 UI：`Assets/Inspection/{AssessmentRunner,ComparisonPanel}.cs`、`Assets/Tests/Editor/AssessmentRunnerTests.cs`
- 视频模块：`inspection_video/`（交接、规划、渲染、测试）
- 验收详细记录：[P2 对照验收](assessment-p2-acceptance.md)、[集中集成验收](assessment-integration-acceptance.md)
- 本地实测样例（Git 忽略）：`LocalData/AssessmentExamples/P2-DeepSeek-Pair-Advisory-20261230/`、`LocalData/AssessmentExamples/P2-DeepSeek-E2E-20261230/`

## 6. 复跑命令

```bash
cd /mnt/d/UnityProjects/YuetuSPS-Assessment-Dev

# 研判回归
python3 -m unittest discover -s assessment/tests -t . -q

# 视频模块回归
python3 -m unittest discover -s inspection_video/tests -t . -q

# 单个集成桥验收
python3 -m unittest assessment.tests.test_p2_integration -v
```

Unity 空闲后（关闭所有占用该工程的 Unity 进程、确认无 `Temp/UnityLockfile`）再跑：

```powershell
tools\Stage1.ps1 -Mode EditMode -Editor "D:\Unity\Editor\6000.7.1f1\Editor\Unity.exe"
```

并在 Unity 界面核对 P2 正式结论、待人工复核风险区、规则原稿入口和降级提示。真实条款授权、真实 Qwen 服务验收、规划求解器、真实录屏视频仍需外部材料或环境条件。
