# 研判→风险推演／规划→视频 集中集成验收记录

**结论：离线 Python 链路已实际跑通并生成视频；Unity 编译通过，但 Unity EditMode／实屏验收因工程正被 Unity 进程占用而未执行。任务书未把这两项标记为通过。**

## 1. 已打通的链路

`P2 研判（规则原稿 + 模型审查记录 + 正式阅读报告） → 集成交接包 → 预防规划只读输入 → 视频源报告／视频交接 → inspection_video 规划与 MP4 合成`

- 新增 `assessment/p2_integration.py`：把正式阅读报告和审查记录转为现有 `p2_downstream` 的 reading report、hypothesis snapshot、planning handoff、video read-only handoff，以及校验后的 `video_source_report`。
- 未验证 AI 风险建议只进入 `H_ADV_*` 待验证假设，带 `epistemic_status=hypothesis`、`pending`、`not_confirmed_cause` 和风险标签；不进入正式结论、复查必做项、视频已批准结论。
- 规划交接单列 `scenario_comparison`，无求解器时为 `solver_unavailable`，仍保留观测驱动复查计划；不生成概率或模拟证据。
- `inspection_video/handoff.py` 已兼容报告 schema 1.2 的总体分析／未来风险章节；旧视频导出保持兼容。
- `assessment/cli.py` 在 `--model-mode review` 下写出 `reading_report.json`、`planning_handoff.json`、`video_handoff.json`、`hypothesis_snapshot.json`、`video_source_report.json`、`integration_bundle.json`；提供 `--video-asset-root` 时另写 `video_generation_handoff.json`。失败写 `integration_error.json` 并回退，不静默当成功。

## 2. 实际端到端结果（合成样例，非现场）

输入为四期宽度 `0.19 / 0.20 / 0.20 / 0.28 mm`、标定 `CAL-A/CAL-A/CAL-A/CAL-B` 的合成夹具，不是任何现场档案。真实调用 DeepSeek `deepseek-flash`；正式报告状态仍为 `partial_fallback`，C15 的 AI 风险建议仅作风险提示及待验证假设。

- CLI 实际输出目录：`LocalData/AssessmentExamples/P2-DeepSeek-E2E-20261230/output/exp-crack-4p/AS-4978e87c9dfecb4d9d6396ae/`。
- 审查运行：`p2_runs/e9248fbcebb8489b8c959ae7d52de7bf/`，包含规则原稿、审查记录、正式 publication、reading report、planning handoff、video handoff、hypothesis snapshot、video source report、integration bundle、video generation handoff。
- `video_generation_handoff.json`：13 条只读视频声明，风险区包含条件性分支；不含未验证 AI 建议文本。
- 确定性规划：`storyboard.json` 成功生成 6 段；v2 director 因 `required_claim_omitted` 回退到 v1.1 三章规划，`planning_log.json` 明确记录原因。
- 实际合成演示：用 160×90 合成占位图跑通 `inspection_video render`，任务 `JOB-08331f4cd1a9268207b2`，生成 `inspection_report.mp4`（1920×1080、107.33 秒、**silent-no-narration 无声占位**）。检查成片脚本中的旁白文本：未出现被拦风险建议，正式标定/对照复查建议已进入旁白。**这不是实机录屏、不是数字人成片，也不能替代最终 30–60 秒真实界面两期对照样片。**

## 3. 验证汇总

| 项目 | 结果 | 证据／边界 |
|---|---|---|
| Python 研判回归 | **232 项通过，1 项跳过** | `python3 -m unittest discover -s assessment/tests -t . -q`；跳过项为可选 LightRAG。 |
| 视频模块回归 | **31 项通过** | `python3 -m unittest discover -s inspection_video/tests -t . -q`。 |
| 新增集成桥测试 | **5 项通过** | `test_p2_integration.py`：正式/风险隔离、规划 solver_unavailable、视频源报告校验与导出、整份回退、CLI 异常回退输出。 |
| C# 生产代码与测试编译 | **通过（仅编译）** | 用 Unity 自带 Roslyn 离线编译 `Assembly-CSharp` 与 `AssessmentRunnerTests.cs` 成功，日志 `LocalData/AssessmentCompile/p2-check.log`、`p2-tests-check.log`；未启动第二个 Unity 编辑器，测试运行器未执行。 |
| Unity EditMode／实屏 | **未执行** | 当前 `Unity.exe` 正在运行且 `Temp/UnityLockfile` 存在；未抢焦点、未杀进程、未并行启动。需空闲后复跑 `AssessmentRunnerTests` 并实屏核对 P2／风险提示。 |
| 真实 DeepSeek 对照 | **通过核心证据变化，仍有部分降级** | 有邻近证据 6 条有效可见修改，无邻近证据 0 条；两组 `partial_fallback`，个别条目保留风险提示／规则原文。 |
| 正式条款／授权材料 | **未具备** | 获批条款 0 条；待审摘录未启用。 |
| 规划求解器 | **未实现／未验收** | 仅观测驱动计划与 `solver_unavailable` 明确降级；不把推演规划当已计算。 |
| 远端推送 | **已完成** | 集成提交已推送到 GitHub `feature/assessment-v1`；本次验收文档修订随最终提交一并推送。 |

## 4. 必做项与未通过项

- 未通过：Unity EditMode 测试、Unity 实屏、真实 Qwen 端到端模型验收、获批正式条款验证、实际规划求解器、真实 30–60 秒界面录屏的视频成片、远端推送。
- 已保留的安全边界：原始测值／规则报告不因模型改写；AI 风险建议与正式结论分离；规划不把模拟当实测；视频只读正式有效结论且未接数字人。
- 复跑命令见 `docs/assessment-p2-acceptance.md` 与本文件第 3 节；所有 `LocalData/` 产物在忽略区，不随 Git 提交。
