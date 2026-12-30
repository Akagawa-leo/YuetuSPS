# 病害研判 V1｜执行记录

追加记录，不改写历史。完整状态见 `assessment-handoff.md`。

## 2026-12-28｜明确地铁隧道适用范围

- **目标**：完成 A1 的工程对象确认，为正式条款库选定正确标准体系。
- **输入**：用户选择「地铁隧道」。
- **改动**：`assessment/knowledge/source_register.json` 增加目标类型，保留 JTG 公告核查但标为不作为当前地铁默认依据；更新 `assessment-knowledge.md`、`assessment-handoff.md`。
- **结果**：工程类型已明确；评估日期、具体标准版本及运营单位规则仍未确认。
- **执行中**：外部官方来源研究，重点核查城市轨道交通隧道结构检查、养护及裂缝/渗漏测量与复查依据。
- **边界**：没有把公路条款或任何未审核地铁条款加入正式检索。
- **下一步**：记录核验后的官方来源，再决定可合法索引的首批条款。

## 2026-12-28｜建立接手记录

- **目标**：把已有代码、数据、测试证据和后续任务沉淀到开发仓库，便于后续 agent 接手。
- **改动**：新增 `docs/assessment-handoff.md`、本文件。原有设计、知识和快速启动文档仍在 `docs/`；外部副本在 `D:\UnityProjects\YuetuSPS-Assessment-V1`。
- **状态核对**：`feature/assessment-v1` 有未提交改动，未推送；不存在 `Temp/UnityLockfile`；`git diff --check` 无输出。Python 测试 68/68 通过。
- **证据**：此前运行日志和报告路径见接手说明，不重复复制为已执行结果。
- **未完成**：正式条款库、LightRAG、LLM、真实案例、Unity 鼠标交互验收。
- **下一步**：推进 B1 测量重复性；条款适用性需要人工确认工程类型与资料权限。

## 2026-12-28｜此前开发结果归档

以下为实际发生的开发批次摘要，不是本次重跑：

- **P1**：实现严格数据契约、历史判读、规则简报和档案 CLI；随后接入两条 FMEA 参考链及版本化报告。Python 测试 68/68。
- **Unity 面板**：实现后台 CLI 与结果回读；修正两期 partial 仍显示差值、遗漏任务目录的问题。档案测试 16/16，Unity EditMode 31/31，面板程序化回环通过，未模拟鼠标点击。
- **巡检环境**：发现 OpenCV 5.1 缺少 `cv2.ml`；独立环境使用 OpenCV 4.11.0.86 后 Joint3 通过，依赖声明已限制 `<5`。没有改动用户原环境。
- **数据**：用新 Stage 1 档案验证两条跨日裂缝和一处渗漏；覆盖不足和缺标定时不判趋势。旧 V5 档案仅用于兼容性验证。
- **知识资料**：保留上游许可和来源；国内规范目前只有公告登记，正式条款为零，不生成正式评级。压缩包中的案例是合成数据，不作为现场验证。

## 2026-12-28｜B1 测量重复性诊断（合成夹具）

- **目标**：审查现有 `CrackLength.Estimate` 与 `LengthCheck`，用受控固定夹具比较相同采集与改变位姿/覆盖下的测量状态和误差，保持物理/检测输入与研判真值隔离。
- **改动文件**：新增 `Assets/Editor/AssessmentMeasurementHarness.cs` 及 Unity 生成的 `.meta`；新增 `docs/assessment-measurement.md`；追加本工作记录。未修改既有测量、检测、研判 Python/知识库/运行时、巡检主流程或其他共享文件。
- **实现**：新增独立编辑模式 harness，只调用公开 `CrackLength.Estimate` + `PatrolWall` 射线/位姿；用 `suizaobi_b1_fixture` 平面墙和程序绘制的斜裂缝/缺口/越界裂缝作为明确标注的合成夹具；覆盖 24 个样本（相同重复 5 次、微抖动 5 次、照明 2 种、低对比 1 种、偏航/距离/俯仰/滚转视角变化、越界裁剪与缺口部分覆盖），输出 `LocalData/Measurement/b1-<时间>/raw.csv` 与 `summary.json`，不提交 Git。
- **命令**：`powershell.exe -NoProfile -Command "& 'D:\Unity\Editor\6000.7.1f1\Editor\Unity.exe' -batchmode -nographics -projectPath 'D:\UnityProjects\YuetuSPS-Assessment-Dev' -executeMethod AssessmentMeasurementHarness.Run -logFile 'D:\UnityProjects\YuetuSPS-Assessment-Dev\LocalData\MergeChecks\B1-20261228-125135.log' -quit"`；运行前确认无 `Temp/UnityLockfile`，未并发启动 Unity，未启动 GUI。
- **结果**：退出码 0，日志 `B1_MEASUREMENT_OK rows=24`，全部检查通过，无 `B1 FAIL`。合成真值 `1118.034 mm` 对角线：相同输入 5 次均 `1107.361 mm`/`estimated`（-0.955%）；微抖动范围 `1106.272~1122.096 mm`（-1.05%~+0.36%）；视角变化 -2.15%~+1.16% 均 `estimated`；低对比 `unavailable`；越界裁剪 `679.9998 mm`/`partial`/`clipped=true`（对合成可见 `700.5 mm`，-2.93%）；缺口 `780.0002 mm`/`partial`/`components=2`（对可见 `800 mm`，-2.50%）。
- **证据路径**：`LocalData/Measurement/b1-20261228-125135/raw.csv`、`LocalData/Measurement/b1-20261228-125135/summary.json`、`LocalData/MergeChecks/B1-20261228-125135.log`；首次运行曾因编辑模式未 `Physics.SyncTransforms()` 导致全部 `unavailable`，修正后重跑通过（旧运行目录保留未删）。`git diff --check` 无输出；`LocalData/` 仍由 `.gitignore` 忽略。
- **未完成/阻塞**：真实固定病害/现场数据未提供（依赖 B2 授权与脱敏记录）；简化合成夹具不含镜头畸变、纹理噪声、曲面与真实检测框误差；没有激活任何正式误差容限或自动趋势阈值。B3 鼠标交互验收仍待人工执行。
- **下一步**：等待 B2 现场记录和人工条款适用性确认；如需扩展，可在此 harness 上追加真实脱敏图像夹具，但须与合成结果分区保存，不改动研判规则。

## 2026-12-28｜B1 结果复核与状态同步

- **目标**：核实子任务结果，更新主 TODO，避免把合成诊断写成现场标定。
- **动作**：读取 `docs/assessment-measurement.md`、`LocalData/Measurement/b1-20261228-125135/summary.json` 和工作记录；核对 24 行检查均为通过，`git diff --check` 无输出。
- **改动**：`docs/assessment-handoff.md` 将 B1 标为合成验证完成，明确不启用正式阈值。
- **未完成**：真实相机标定、检测框扰动和曲面/畸变验证；当前结果不能替代 B2 现场数据。

## 2026-12-28｜Python 复审问题修复（L3/L4/L5）

- **目标**：修复复审发现的三项 Python 问题，保持严格无真值边界且不引入新架构。
- **改动文件**：`assessment/cli.py`、`assessment/contracts.py`、`assessment/archive_adapter.py`、`assessment/tests/test_archive_adapter.py`、本工作记录。未修改 C#、知识库、参考种子或其他文档。
- **实现**：L3 复用前将已有报告/状态与本次新生成结果（忽略 `generated_at`）逐字段比较，并要求 `result.json` 与 `status.json` 的 `generated_at` 一致；重写时清理报告目录内自身遗留的 `.tmp-*.json`，不触碰其他文件，保留确定性复用。L4 `load_json_file` 捕获 `UnicodeDecodeError` 并转换为 `ContractError("input_unreadable", ...)`，CLI 以退出码 2 输出结构化 JSON。L5 档案适配器对全部观测保留目录/ID 一致性和递归禁止真值字段检查，仅对选中日期/来源/档案范围执行完整未知字段白名单；新增 CLI 与适配器回归测试。
- **命令**：`python3 -m unittest discover -s assessment/tests -t . -v`。
- **结果**：76/76 通过（新增 8 项回归测试）；未提交。
- **未完成/阻塞**：无。
- **下一步**：按主接手说明继续条款库等其他主线；本次未触碰 C#/知识库/文档边界。

## 2026-12-28｜地铁隧道法规候选包（待专业复核）

- **目标**：为已确认的「地铁隧道」目标整理一份紧凑、可追溯、但未激活的法规候选资料。
- **改动文件**：新增 `assessment/knowledge/metro_regulatory_candidates.json`、`assessment/knowledge/metro_regulatory_candidates.schema.json`、`docs/assessment-metro-sources.md`；本文件追加记录。未修改 `source_register.json`，未修改任何 Python/C#，未提交。
- **来源核验**：2026-12-28 抓取 https://www.gov.cn/gongbao/2024/issue_11746/202412/content_6991646.html （HTTP 200，国务院公报 2024年第34号），读到通知与第一条至第三十四条正文：交通运输部《城市轨道交通设施设备运行维护管理办法》交运规〔2024〕9号，2024-11-09 印发，第三十四条自印发之日起施行并废止交运规〔2019〕8号。8 条摘录逐条与该页面文本比对一致。
- **候选内容**：8 条短摘录（最长 126 字），定位分别为第二条第一款、第二条第二款、第八条（二）、第八条末款（病害/不良地质/变形较大地段加密监测点与次数）、第十五条第三款（记录存档）、第十七条（仪器检查试验校准）、第二十九条（运行状态评估）、第三十四条（施行与废止，仅作版次追溯）。每条带 `excerpt_sha256`（对上文 `excerpt_zh` 原样 UTF-8 计算）、`assessment_relevance_zh`、`may_support`、`must_not_be_used_for`、`open_review_questions`。
- **边界**：全部标记 `candidate_only`，`active_in_report: false`、`formal_retrieval_eligible: false`、`review_status: pending_professional_review`；未存全文、未复制第三方文本；未把频率或「加密监测」改写成裂缝宽度/渗漏等级阈值或自动定级规则；权利状态保持 `pending_permission` / `not_assessed`。
- **线索**：`LEAD-CJJ-T-289-2018`（主技术标准线索：名称「城市轨道交通隧道结构养护技术标准」标 `title_verified: false`，公告 2018年第324号、发布 2018-12-18、施行 2019-05-01 为下发信息未二次核对；未取得官方公告深链与正文，仅登记门户 https://www.mohurd.gov.cn/ ，`clauses_registered: 0`，不断言现行有效或替代关系与许可）；`LEAD-GB-55033-2022`（低优先级未核验线索，官方页未核验、日期与适用范围为 `null`）。
- **校验**：`jsonschema` 3.2.0 `Draft7Validator.check_schema` 通过，候选包对 schema 0 错误；`excerpt_sha256`/`excerpt_chars` 自算一致；`source.candidate_ids` 与候选集合一致；`python -m pytest assessment/tests -q` 76 passed（既有测试未受影响）；`json.load` 可重新解析；`git diff --check` 无输出。新 schema 声明 draft-07（本环境仅提供 Draft7Validator），未改动兄弟 schema。
- **未完成/阻塞**：8 条摘录的适用性与许可待专业人员复核；CJJ/T 289-2018 缺官方公告页与正文（站内检索为脚本驱动）；GB 55033-2022 是否相关未核实。候选包尚未接入任何报告、规则或检索路径。
- **下一步**：人工复核候选摘录与许可；补齐 CJJ/T 289-2018 官方公告入口后再决定是否抽取条款级短摘录。


## 2026-12-28｜Unity 侧审查修正（M1/M2/M3/L1/L2/L7）

- **目标**：按 `docs/assessment-review.md` 修正 Unity 侧审查发现，不改 Python 与既有 API 兼容性。
- **改动文件**：
  - `Assets/Inspection/AssessmentRunner.cs`：M1 仅阻塞 `missing_evidence` 作为原因，始终显示变化摘要（优先趋势，其次受保护的原始差值+单位；渗水优先面积；无变化数据回退 notes）；L1 `BuildArguments` 增加可选 `projectRoot` 并在缺省 `outputRoot` 时真正传入 `LocalData/Assessment`，`Start` 使用同一解析结果；L2 启动后异常路径先终止子进程再释放。
  - `Assets/Inspection/ComparisonPanel.cs`：L7 无观测不再写“未检出”（改为覆盖未确认提示），非 `Source.Inference` 不开放研判且跟踪已加载来源；EditMode 下纹理清理用 `DestroyImmediate`。
  - `Assets/Editor/AssessmentMeasurementHarness.cs`：M2 `Run` 仅允许 `-batchmode`，交互 Editor 记录错误后直接返回，不退出编辑器。
  - 新增 `Assets/Tests/Editor/AssessmentRunnerTests.cs` 及 Unity 生成 `.meta`：M3 持久化 EditMode 测试 8 项（参数/中文空格引用/目录回退、`ResolveTasksDir`、坏 JSON/路径越界/退出码/复用、阻塞与非阻塞缺证原因与摘要、趋势/原始差值/渗水面积优先/notes 回退、`Refresh` 部分覆盖不可比、缺失观测标题与非 Inference 研判门控）。
- **命令与结果**：
  - `powershell.exe -NoProfile -ExecutionPolicy Bypass -File Tests/Inspection/Run.ps1`（修正前后各执行一次）：16 项全部 `PASS`，退出码 0。
  - `powershell.exe -NoProfile -ExecutionPolicy Bypass -File tools/Stage1.ps1 -Mode EditMode -Editor "D:\Unity\Editor\6000.7.1f1\Editor\Unity.exe"`：首次退出码 2，37/39 通过，2 项因 `ComparisonPanel.Clear` 在 EditMode 调用 `Destroy` 触发未处理错误；修正并清理无进程占用的残留 `Temp/UnityLockfile` 后重跑退出码 0，39/39 通过（`AssessmentRunnerTests` 8/8）。
- **证据路径**：`LocalData/MergeChecks/EditMode.xml`、`LocalData/MergeChecks/EditMode-82631-12-20261228-210519.log`；首次失败日志 `LocalData/MergeChecks/EditMode-82631-12-20261228-210410.log`。运行前确认无 Unity 编辑器进程和 `Temp/UnityLockfile`，未并发启动 Unity。`git diff --check` 无输出。
- **未完成/边界**：未改 Python（L3–L6 由其他修正处理）、未改审查清单与接手说明；未提交 Git；未做实际鼠标点击验收。B1 harness 验证未重跑（本次仅加批处理门控）。

## 2026-12-28｜A3 版本化正式条款清单（最小实现，零批准条款）

- **目标**：建立与 FMEA 参考种子分离的版本化正式条款清单及严格校验/筛选接口，保持真实清单零条批准条款、不接入检索/LLM/报告/CLI。
- **改动文件**：新增 `assessment/formal_clauses.py`、`assessment/knowledge/formal_clauses.json`、`assessment/knowledge/formal_clauses.schema.json`、`assessment/tests/test_formal_clauses.py`、`docs/assessment-clause-registry.md`；`docs/assessment-handoff.md` 勾选 A3 并注明当前无正式条款；本工作记录追加此条。未修改 `source_register.json`、`metro_regulatory_candidates.json`、候选 schema、`assessment/cli.py`、`assessment/report.py`、检索或 C#；未提交。
- **实现**：`load_formal_clauses(path=None)` 严格校验顶层常量、版本 `1.0.0`、`clauses` 唯一 ID 与每条必填字段；要求 `source_id`/`clause_id`、`source_version`、`locator`、合法 `effective_from`/`effective_until`、目标类型 `scope.target_types`、人工批准记录（`status: approved` + `approved_by_human: true` + 复核人/日期）、已确认权利（`status: confirmed` + 存储/检索/引用三项许可 + 依据/确认日期）、文本模式（≤240 字符原始短摘录及匹配 sha256，或 `reference_only` 定位引用且 `full_text_stored: false`）。拒绝未知字段、重复 JSON 键、畸形/非 UTF-8 文件、重复条款 ID、伪批准、未确认或不一致权利、缺失/错误日期、缺失哈希或超长摘录等。`eligible_clauses(registry, as_of_date, scope)` 为纯函数，过滤待审/拒绝/撤回、未授权、未来生效、已过期（边界含端点）及错误工程类型，并按 `clause_id` 排序返回深拷贝。
- **真实清单**：`assessment/knowledge/formal_clauses.json` 的 `clauses` 为空数组，零条已批准条款；`eligible_clauses` 对任何日期/范围返回 `[]`。未加入任何实际标准正文、摘录或候选激活；候选包与 JTG/CJJ 线索仍未成为正式依据。
- **测试**：`assessment/tests/test_formal_clauses.py` 使用明确 `TEST-FIXTURE`/`CL-TEST-*` 标记的合成夹具（仅内存或临时目录，不写入知识库），覆盖真实空清单、筛选边界、深拷贝、短摘录/引用模式、schema 校验及非法输入拒绝路径。
- **命令与结果**：`python3 -m unittest discover -s assessment/tests -t . -v` → 90/90 通过（含新增 14 项）；独立 `jsonschema` 3.2.0 `Draft7Validator.check_schema` 与真实空清单校验通过（`clauses` 长度 0）；`git diff --check` 无输出。
- **未完成/阻塞**：尚无经人工复核适用性/版次并确认文本权利的实际条款，正式条款数量保持 0；本模块未接入 LightRAG/检索、LLM、规则、报告或 CLI。后续补充须按 `docs/assessment-clause-registry.md` 完成人工批准与许可登记，不能把候选包直接复制进正式清单。
- **下一步**：在获得合法资料与人工复核前继续保持空清单；后续 C1 检索接入只应读取该清单的 `eligible_clauses` 结果并保留来源/定位引用。

## 2026-12-28｜审查修正后最终评估与交接同步

- **目标**：核对最终程序化面板复测，并记录与正式条款注册完成后的整体验证状态。
- **动作**：Unity 最终程序化面板回环 `PanelHarness-20261228-214500.log` 返回 `ASSESSMENT_HARNESS_PASS`；面板提示「镜头或覆盖范围不可比」，两期任务已完成且照片均可读，三组指标均未判趋势；阻塞原因为标定缺证，非阻塞 FMEA 提示不冒充原因；UI 摘要显示 `长 +506.8 mm（仅原始差值，不可比，不判趋势）`；来源哈希挂接一致；报告只写入 `LocalData/Assessment`，临时 harness 已删。
- **验证**：在条款注册改动后重新执行 `python -m unittest discover -s assessment/tests -t . -q`，**90/90 通过**；`git diff --check` 无输出。先前已记录 Unity EditMode **39/39** 与档案检查 **16/16** 通过。
- **改动文件**：更新 `docs/assessment-handoff.md`、`docs/assessment-review.md` 和本工作记录；没有新增生产代码或真实数据。
- **边界/未完成**：未实际鼠标点击 Unity 界面；无现场两期案例、无授权 CJJ/T 289—2018 技术条款；正式条款清单为 0 条，8 条管理规章候选未激活。C1 检索、C2 大模型均未接入。
- **下一步**：需外部授权资料/专业人员复核后填充正式条款；技术主线保持原地待证，不用模拟或未审文本补齐。

## 2026-12-28｜知识库建设思路与 TODO 调整

- **目标**：吸收四类知识资源、文档解析至审核建索引、持续更新与质量验证的思路；修正此前把参考知识检索等同正式规范检索的门槛。
- **改动**：新增 `docs/assessment-kb-build-plan.md`；更新 `docs/assessment-handoff.md` 的 C 部分，把知识库建设设为后续优先事项，先建裂缝/渗漏参考知识集合，正式条款另行补证；检索（K3）后再接模型（C2）。
- **现状说明**：LightRAG 尚无需声称已安装；上游本体/查询只有资料未部署图服务；FMEA 为参考知识，现场案例仍未收集。工程阈值和专业关系不直接由 LLM 解析后正式入库。
- **下一步**：以已有 FMEA、公开可用机理资料和管理摘录建设可追溯的参考层，并准备检索测试；正式库继续等待合法原文与专业审核。

## 2026-12-28｜K1/K2 参考知识语料与离线词法检索基线

- **目标**：按 `assessment-kb-build-plan.md` 建立裂缝/渗漏参考知识最小闭环：版本化结构化语料（含来源/定位/许可/审核状态）、严格校验门控与确定性离线词法检索基线；不接入正式条款、管理规章候选、报告或 LLM。
- **改动文件**：新增 `assessment/reference_kb.py`、`assessment/knowledge/reference_corpus.json`、`assessment/knowledge/reference_corpus.schema.json`、`assessment/tests/test_reference_kb.py`、`docs/assessment-reference-kb.md`；仅追加本工作记录。未修改 `reference_seed.json`、`source_register.json`、`metro_regulatory_candidates.json`、`formal_clauses.json`、`assessment/cli.py` 或其他文档；未提交 Git。
- **语料内容**：版本 `1.0.0`，共 24 条原子。16 条 FMEA 链原子只来自现有两条精选链（`FMEA-CRACK-CONC-STRUCT-01`、`FMEA-LEAK-CONC-CRACK-01`）的 component/mechanism/defect/各 indicator/cause/intervention 字段，每条有稳定 ID、category/topic、仅由种子字段拼合的转述、`source_ids: SRC-AASHTO-DCRT-CH16-VIA-TUNNEL-DT2026`、精确 `{chain_id, field, item_id}` 定位、`reference_only: true`、`formal_clause: false`；保留 MIT 上游归属、提交/blob、版权与适配说明。8 条研究参考原子为 3 篇已核验 CC BY 4.0 文献的 `paraphrase_summary`（Chen 2022 `10.3389/fmats.2022.1007855`：拱顶/肩/边墙分布与宽度/深度应力集中、变形结论，排除其数值分级表；Zhang 2019 `10.28991/cej-2019-03091316`：摘要级裂缝走向分类与描述性影响，标注公路隧道描述性参考；Wang 2020 `10.3390/app10238528`：盾构管片接缝渗漏以环向接缝为主、影响因素与模型局限），均带 DOI/许可核验说明/访问日期 `2026-12-28`/章节定位，`verbatim_excerpts_stored: false`、`numeric_thresholds_ingested: false`、内容不含数字。Scientific Reports CC BY-NC-ND 文章未入库、未保存任何段落/表格/衍生内容。
- **校验与检索**：`load_reference_corpus(path=None)` 严格白名单并 fail-closed 拒收未知字段、重复键、阈值/评级/等级/条款/自动建议键、伪正式条款、丢失归属/溯源、非两条精选链、非 CC BY 4.0 研究许可、研究逐字摘录或数值阈值标记等；`build_reference_corpus()` 确定性重建并记录 `seed_content_hash`；`corpus_content_hash()` 为 canonical JSON sha256；`search_reference_corpus(corpus, query, *, limit=None)` 使用拉丁子串 + 中文二元组、字段权重（title 4/keywords 3/content 2/meta 1）排序（分数降序、`atom_id` 升序），返回可追溯命中（atom_id/origin/source_ids/locator/reference_only/formal_clause/score/matched_terms）与 `corpus_version`/`content_hash`，未知查询返回空 `hits`；CLI `python -m assessment.reference_kb --query ...`（可重复、`--limit`、`--check`、`--corpus`）输出 JSON，错误退出码 2。
- **命令与结果**：`python3 -m unittest assessment.tests.test_reference_kb -v` → **31/31 通过**；`python3 -m unittest discover -s assessment/tests -t . -q` → **121/121 通过**（含既有 90 项）；`jsonschema` 3.2.0 `Draft7Validator.check_schema` 与真实/重建语料校验通过；`git diff --check` 无输出。研究文献元数据经 Crossref API 与出版社文章页（Frontiers / Civil Engineering Journal / MDPI）于 2026-12-28 复核许可与 DOI；Zhang 2019 期刊页脚另有通用模板许可文字，已按文章级 CC BY 4.0 license 标签并在元数据中注明。
- **边界/未完成**：仅为离线词法基线，非 LightRAG/向量/图谱，无中文分词/同义词/语义排序，未接入报告或 C1/C2；正式条款仍 0 条，8 条管理规章候选未激活；研究层为小样本转述摘要，不含逐字摘录、数值阈值、预测、诊断或自动维修建议。
- **下一步**：在获得人工复核与合法地铁技术条款后扩充正式条款库；检索验证（K3）可在此基线上用裂缝/渗漏问题检验命中、错误引用与无资料未覆盖，再决定是否引入 LightRAG。

## K3｜官方 LightRAG 参考索引小规模实测

- **改动**：新增 `assessment/lightrag_reference.py`、`assessment/requirements-lightrag.txt`、`assessment/tests/test_lightrag_reference.py`、`docs/assessment-lightrag.md`；同步主 TODO 和建设方案。没有改现有 Unity/研判报告。
- **环境**：Linux venv 缺 ensurepip；改用独立 Windows venv `LocalData/ReferenceKBEnv`，从官方 PyPI 安装 `lightrag-hku==1.5.7`，导入通过。原 Detection 环境与系统环境不变。
- **运行**：`LocalData/ReferenceKBEnv/Scripts/python.exe -X utf8 -B -m assessment.lightrag_reference build`；24 条参考知识成功导入。查询走官方 `naive` 检索，采用本地词面哈希向量，返回片段与原语料核对后才输出出处，未生成或推断关系。
- **结果**：裂缝位移、渗漏湿润和盾构接缝三题目标条目进前三；裂缝位移不是第一。天气、票价、CJJ/T 289-2018 编号三题均无匹配。证据在 `LocalData/lightrag-build.json`、`LocalData/lightrag-query.log`。默认全量 Python 124 项中通过 123、跳过 1 个可选依赖测试；独立环境 `-m unittest assessment.tests.test_lightrag_reference -q` 3/3 通过，日志 `LocalData/lightrag-tests.log`。Windows 全量首跑的子进程未继承 `-X utf8`，12 项既有 CLI 测试出现解码错误；向 Windows 子进程传递 `PYTHONUTF8=1` 后重跑 124 项中通过 122、跳过 2 个可选 schema 校验（该环境未装 jsonschema），日志 `LocalData/lightrag-full-utf8-tests.log`。
- **边界**：不依赖网络模型，不含语义嵌入、图谱边、待审规章、正式条款、巡检档案；未接 Unity 报告，无工程定级。下一步扩展检索评测，比较词法和本地语义模型；模型报告后做。

## 2026-12-29｜人工走查准备与 12 题检索测评

- **改动**：`assessment/kb_review.py` 对比现有两个检索方式；`Assets/Editor/AssessmentReviewMenu.cs` 和 Unity 生成的 `.meta` 增加仅 Play 模式可用的保存档案入口；`docs/assessment-walkthrough.md` 记录实际操作和核对项。既有研判规则、语料和检索排序未变。
- **检索**：独立 venv 执行 `-X utf8 -B -m assessment.kb_review`，8 道有目标题，两种方式均 6/8 前三命中；首位 5/8（直接词法）和 3/8（LightRAG 词面向量）；4 道未覆盖题分别 2/4、4/4 为空。两种方式都漏掉两道同义问法，未启用报告联动。逐题证据 `LocalData/kb-review.json`，运行日志 `LocalData/kb-review.log`。
- **Unity**：`tools/Stage1.ps1 -Mode EditMode -Editor 'D:\Unity\Editor\6000.7.1f1\Editor\Unity.exe'`，39/39 通过；`LocalData/MergeChecks/EditMode-82631-12-20261229-091918.log`，核对本次 XML 日期与通过状态；保存档案目录存在；`git diff --check` 无输出。
- **未完成**：等待与用户实际点击走查，不能用编译或 EditMode 替代 B3；截屏和实际观察随后追加。
- **走查反馈**：用户未看到研判按钮；核对到当前编辑器确实是 Assessment-Dev，打开的是 `SampleScene`。该场景不会直接显示研判按钮。快捷入口注册在 Unity 顶部菜单，须在 Play 模式执行后才会加载面板；未亲眼确认菜单显示，B3 仍未完成。
- **巡线车版本复核**：`git ls-remote origin` 确认 Stage 1 与 patrol-training-v2 远端当前同为 `0009d62`，与本地研判开发基线一致；`ThreeDayReplay.unity`、`VirtualCart.prefab`、`InspectionRig.cs` 和 `UnifiedPatrolBridge.cs` 无本地差异。`InspectionRig` 运行时实例化巡线车模型。用户之前打开的是 `SampleScene`，新增的 `Review Saved Assessment` 只是档案验收快捷入口，不代表原巡检交互被替换。
- **人工走查进展**：用户报告点出了研判；在 `LocalData/Assessment/0885c98ba65f4acfb0a32d48065aa3d3/AS-8cca9f65672d7335dd273744/` 核对到输入档案为 `A-none`、`observations: []`、`tasks: []`，只证实点击能生成空观测报告，未完成带观测样例的 B3。界面仍允许 `A-none` 触发生成，列为待修可用性问题；下一步通过 `Demo → Review Saved Assessment` 试有证据的预存档案。
- **遮挡反馈与修正**：用户实际看到研判文字被遮挡。`ComparisonPanel.cs` 改为前层不透明面板，置顶展示换行后的结论和原因，长路径改为按钮复制；两期都无观测时禁用生成，单期仍可用。已在 `AssessmentRunnerTests.cs` 增加相应断言。`git diff --check` 通过；现有 Unity 实例锁定工程，未强退、未重跑本次 EditMode，也未完成实屏复验。
- **实屏反馈（部分）**：用户读出了标定缺证提示。源码原句为「标定版本未记录（null/unknown），不判增长或稳定」。尚未确认同屏能完整读到差值及不可比提示，不勾选 B3。
- **用户复验**：随后用户确认能完整看到 `+506.8 mm（仅原始差值，不可比，不判趋势）`，此前也读出了标定缺证原因。人工面板主流程通过；未截新图、未独立复核原档哈希。

## K3｜自然问法检索修正

- **改动**：`assessment/reference_query.py` 为两种检索提供小范围中文别名：裂缝是否还在活动或张开 → 位移监测、复测；湿斑或潮湿且未见流水 → 湿润状态。后者不把否定表达改成流水事实；规范阈值与评级题不加别名。未修改语料、索引内容、Unity 或报告规则。
- **比较**：用同一 12 题重跑 `-m assessment.kb_review`（结果 `LocalData/kb-review-alias.json`）。两种检索的前 3 命中均由 6/8 到 8/8；直接词法首位 5/8 → 7/8，LightRAG 首位 3/8 → 5/8；无匹配题分别仍为 2/4、4/4。命中提升来自针对已知漏项的修正，不是泛化成绩。
- **补测**：另外用还在张开、潮湿未见明显滴水、只有水印和确实流水四种问法验证；在两种方式中相应证据均进前三。已有 124 项 Python 测试（123 通过、1 个可选集成跳过），独立环境三项 LightRAG 测试通过（含新问法，日志 `LocalData/lightrag-alias-tests.log`），`git diff --check` 通过。
- **遗留**：直接词法在部分定级题仍只命中参考背景，不能据此回答规范或等级；语义/图谱未接入。下一步把经筛选的参考出处接入研判报告，规则结论继续独立生成。

## 2026-12-29｜报告出处与本机模型同时接入

- **改动**：`assessment/report_context.py` 把词法检索所得参考语料正文、出处定位、链接写入版本化规则报告，验收时档案无可用知识则为空；`assessment/{report,contracts,cli}.py` 记录知识版本，模型响应单独存 `model_review.json`。Unity Runner 与面板新增复查建议、来源和模型状态展示。模型只返回已知引用 ID 和已有复查建议的排序，不接受诊断或任意文本、不外传图像或记录。只允许本机回环端口。
- **真实验证**：Windows CLI 用 `LocalData/AssessmentEnv` 读取原 Joint3 裂缝档案 A-d13123b6d4eb497baeb449ba5ee0b862，通过本机 Ollama `/api/chat` 调用 `qwen3.5:4b`；返回补录标定、复测和补测宽度的排序。报告 `AS-a8cb61b6033ca6cf6839bef9` 仍为 `partial`，长度原始差值 506.8 mm、趋势 null；两条资料出处分别为 FMEA 位移监测、裂缝走向论文。证据 `LocalData/assessment-model-smoke.json`。OpenAI 兼容路径首次未返回可用结果，实际验证使用 Ollama 原生 JSON 模式。已经用忽略文件 `LocalData/AssessmentModel.json` 为此机 Unity 配好模型。
- **测试**：默认 Python 127 项（126 通过、1 个可选 LightRAG 测试跳过）；本次补单测覆盖出处、无模型、拒绝非本机网址、伪引用、越界字段、断线回退。Unity 正在打开，未并发运行；使用 Unity Roslyn 及现有 Assembly-CSharp 编译参数、输出重定向 `LocalData/AssessmentCompile`，独立 C# 编译退出 0，日志 `check.log`。`git diff --check` 通过。
- **边界**：新 Unity UI 尚未实屏核对；不生成自由病因推断、正式评级或维修指令。正式地铁技术条款和授权现场两期记录仍未提供。

## 模型切换｜OpenAI 兼容接口预设

- 移除本机 Ollama 默认路径和旧配置读取；新增 `assessment/examples/AssessmentModelPreset.example.json`，本机 `LocalData/AssessmentModelPreset.json` 初始关闭。只连接显式配置的 HTTPS `chat/completions` 接口，不跟随重定向，密钥只从指定环境变量读。未配置、失败或返回内容违规时仍出规则报告。
- 发送最小化状态、候选复查建议和参考片段，不发原始档案、图像、位置或档案 ID。响应只能选择允许的参考 ID 和建议编号。无真实接口/密钥，不执行外网请求。
- 测试：Python 127 项（126 通过，1 项可选 LightRAG 跳过），包括模拟 HTTPS、缺密钥、旧模式不启用、明文拒绝、重定向不跟随、断线回退；独立 Unity C# 编译通过（`LocalData/AssessmentCompile/preset-check.log`），`git diff --check` 通过。第一次测试用到了 Windows/新 Python 的 unittest 辅助方法，已换为兼容环境的 `addCleanup` 并重跑。目标服务真实联调、新面板复验仍待完成。
- **用户反馈**：用户自行跑过一遍，反馈「应该没问题」，但认为界面交互多、不想重复完整流程。尚未核对该次的真实模型返回或完整验收证据。后续建议以保存档案做快速复核，区分演示最小链路和进阶操作。

## 方向调整前交接归档

- 汇总 `docs/assessment-handoff-current.md`：当前交付、复核入口、接口与知识边界、已验证与待确认事项、用户的界面反馈。原 TODO 和外部目录 `00-请先阅读.md` 已指向最新入口。
- 查验当前分支 `feature/assessment-v1`、`HEAD 0009d62`，研判仍为未提交工作区改动。只整理文档，没有改功能或重跑验收，不替用户确定新方向。

### 追加｜研判 V1 档案验收

- 用公开 `assessment.cli --archive-store` 读取 JointV2 的两条裂缝和一条渗漏原档，每案生成、复跑各一次。裂缝原始差值分别为 +506.8 / +106.9 mm，均不可比不判趋势；渗漏仅后一日有记录，面积空缺，前期未检出未经验证。三个报告的原图、复查建议和参考出处可追溯。
- 六次 CLI 调用成功，复跑报告哈希一致；19 个输入文件前后哈希不变。既有 Python 研判测试 126 通过、1 个可选 LightRAG 跳过。证据和复跑命令见 [研判 V1 验收](assessment-acceptance-v1.md)；新增 13 项合成黑盒测试及 23 个子用例通过。这是已保存仿真档案的离线验收，本轮不验 Unity UI、在线模型或工程安全评级。

## 2026-12-30｜每次研判固定生成总体分析与条件性未来风险

- **目标**：把「开头总体分析 + 原有具体研判 + 结尾未来风险」做成每次生成研判的固定能力；未声称 Unity 实屏验收。
- **Python 实现**：新增 `assessment/outlook.py` 确定性生成 `overall_analysis` 与 `future_risk`（按当前档案病害组选择 S0 现状延续、S1 受力条件变化、S3 排水条件不利、证据不足保守分支；纯裂缝不生成排水分支，纯渗漏不生成裂缝受力分支），包含支持事实、未知、可跟踪条件、复查与升级条件、档案范围限制；不把差值当增长、缺观测当无病害，不给概率/安全等级/数值预测/物理模拟，不把候选受力/排水成因写成已证实。`assessment/report.py` 接入新字段并追加说明。
- **Schema/版本/缓存**：`assessment/contracts.py` 将报告/状态 schema 升至 `1.1`、引擎版本升至 `assessment-p1/1.1`、合约版本 `1.1`，`versions.report_schema` 纳入版本与 `assessment_id`；严格校验新结构键集合、分支状态/ID/重复与类型。旧 schema/缺字段/旧版本缓存不再复用。模型接口仍只排序已知引用与复查建议，不覆盖总体分析、未来风险或既有规则结果。
- **可读报告与 CLI**：新增 `assessment/report_markdown.py` 由同一结构化结果确定性渲染 `report.md`（按总体分析、已有具体研判信息、未来风险顺序）；`assessment/cli.py` 原子写入 `input.json`/`result.json`/`status.json`/`report.md`，stdout `files` 明确给出 `report_md` 路径；缓存复用校验 `report.md` 一致，缺失/篡改或旧报告会重算，清理自身 `.tmp-*.md/.json`。
- **Unity**：`Assets/Inspection/AssessmentRunner.cs` 可选解析 `overall_analysis`、`future_risk` 与 `files.report_md`，旧报告/异常可选字段容错；`Assets/Inspection/ComparisonPanel.cs` 在既有滚动结果区按「总体分析 → 既有具体信息 → 未来风险（条件性分支）」顺序展示，其余既有行为保留。`Assets/Tests/Editor/AssessmentRunnerTests.cs` 新增新旧报告解析与异常字段容错测试；本环境无可用 Unity/C# 编译器，未运行 Unity EditMode/实屏，需由有 Unity 的机器复跑。
- **测试**：新增 `assessment/tests/test_overall_future_risk.py`（裂缝/渗漏分支选择、混合冲突、空观测、未检出与待复核、夹具趋势确定性、严格 schema、Markdown 顺序、无模型回退、CLI 临时目录写入/report.md 缓存修复/旧结果重算）；更新既有 CLI 目录断言包含 `report.md`。全部新测试使用临时目录，未写已有档案或旧 `LocalData` 报告，未联网，未提交推送。
- **文档**：更新 `docs/assessment-quickstart.md`、`docs/assessment-handoff-current.md`、`docs/assessment-design.md`。
- **限制/下一步**：未运行 Unity 测试/前台操作，未做现场工程安全判定；Unity 端需在可运行环境编译并复跑 `AssessmentRunnerTests` 与真实面板顺序/长内容滚动核对。

## 2026-12-30｜P2 本机/官方 API 试行与结构化提示修正

- **新任务书**：按用户下载的 `Tunnel_Assessment_P2_Agent.md` 在现有研判上开发，保持一级章节为总体分析、具体研判、条件性未来风险。调研、审查决断、工具查询、正式报告和下游交接分别实现；正式条款仍为 0 条获批，待审摘录不作为正式依据，参考知识仅为参考。
- **真实模型**：本机 Ollama `qwen3.5:9b` 在首轮 P2 请求中因上下文不足被拒绝；调整 `num_ctx` 后多次在 35/65/120 秒测试上限超时并整份回退 1.1。官方 DeepSeek HTTPS 接口 `api.deepseek.com/v1/chat/completions`、`deepseek-flash` 随后排除了额度问题并可正常返回结构化结果（`deepseek-v4-pro` 也返回过 decide 结果，其纠错超时）。真实请求仅用合成四期夹具测试；`report.assessment_id` 原始规则结果保持不变，P2 结果单独落盘。
- **发现并修正的提示/回传缺口**：DeepSeek 首次输出结构不符合 P2 的严格字段约束（别名、额外键、未带必需主 `claim_id`）；补充输出字段约定后，进一步发现模型把观察 ID 当作档案 ID、使用了不存在的 `relation` 枚举值。已在 stage1 schema/参数约定中明确档案 ID、允许的 `relation` 值与日期约定；工具调用由此真实到达 `query_nearby_defects`，有/无邻近证据分别返回 `ok`(2条) 与 `no_records`。这些是提示合同修正，不是放宽引用或事实校验。
- **验收状态（未全通过）**：DeepSeek 两组都真实调用了相邻查询、测量查询和历史查询，正确保留原始 +0.08 mm 与不可比限制，但最终复查排序仍以 C16/C17（统一标定、补误差容差）在前，没有按样例要求把“先核查标定并复测对照点”作为首选；两组均因个别条件语句被判 `unfounded_growth_claim` 而进入 `partial_fallback`（规则原文保留、相关条目待人工复核）。因此真实模型的核心证据影响决断验收尚未通过，不记为 AI 成功。模拟测试只证明校验和工具链可以产生对应效果，不代替真实模型验收。
- **接口**：新增官方 `assessment/p2_deepseek.py`（仅 `https://api.deepseek.com/v1/chat/completions`，模型限定 `deepseek-flash`/`deepseek-v4-pro`，密钥只读 `DEEPSEEK_API_KEY`），CLI `--model-mode review --p2-provider deepseek --p2-model deepseek-flash` 已通过临时夹具真实冒烟；默认仍为本机 Ollama、未改任何正式预设或旧报告。专项单元测试（含新提示合同与传输错误）通过；Unity/前端及正式条款、规划求解器、真实视频未在本次验收。P2 已单独提交到本地分支，尚未推送。

### 追加｜证据使用门与最终 DeepSeek 成对结果

- 程序新增 `_evidence_gate_errors`：同批次对照返回同向原始变化且复查建议全部原样采纳时，触发一次有界纠错；纠错仍未产生有效改写则整份回退 1.1 并记录 `evidence_not_acted_on`，不能把排序变化标成 AI 审查成功。互补性模拟测试覆盖“仅改排序被拒”和“有依据修正后可发布”。
- 真实 DeepSeek `deepseek-flash` 两组均 HTTP 200，实际调用 3 次（review/decide/correct），四期夹具原始宽度差 +0.08 mm 保持不可比、不判增长。有邻近证据组查询到 2 条同批次对照记录，正式复查清单第 3 项改为「优先统一标定并交叉复测目标与同批次对照 N1、N2」，第 4 项将单独配置容差标为「暂缓」；无邻近证据组复查建议全部保留规则原文。两组发布状态为 `partial_fallback`（个别正确建议被严格语义校验拦回，保留规则原文待人工复核），不是无降级全部通过。产物保存于 `LocalData/AssessmentExamples/P2-DeepSeek-Pair-Gated-20261230/`（本地忽略目录）。
- 本轮未交完整三版实测统计、规划求解器验收或 Unity 实屏验收；Unity/Runner 已补 P2 结果解析、决断与降级展示、路径回查与显式调用选项，但未重编译/运行 EditMode。不得把本记录当作完整 P2 验收。
