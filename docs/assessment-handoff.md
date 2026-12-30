# 病害研判 V1｜接手说明与 TODO

供后续 agent 使用。**先读 [方向调整前交接](assessment-handoff-current.md)**：那里是最新状态、验证口径和新方向的待决事项。本文保留原计划及详细 TODO，不代表下一阶段已确定要继续做这些事项。

## 1. 当前位置和边界

- 开发目录：`D:\UnityProjects\YuetuSPS-Assessment-Dev`；分支 `feature/assessment-v1`；从 Stage 1 提交 `0009d62` 建立。尚未提交或推送。
- `D:\UnityProjects\YuetuSPS-Stage1-Latest` 是只读核对基准，`D:\UnityProjects\YuetuSPS-Upgrade` 是原 V5；不要覆盖它们。
- 开发代码在 `assessment/`、`Assets/Inspection/AssessmentRunner.cs` 和 `ComparisonPanel.cs`；OpenCV 版本上限修改在 `Detection/requirements.txt`。
- 设计、来源和报告的副本位于 `D:\UnityProjects\YuetuSPS-Assessment-V1`。后续新增设计应进入开发仓库，避免只写聊天或只留外部目录。
- 巡检档案和报告保存在 Git 忽略的 `LocalData/`，不要强行加入版本控制。

**已完成的是离线规则研判，不是完整智能诊断。** 当前用既有裂缝长度和观测条件，做可比性、缺证与复查提示。没有重新识别图片、正式安全评级、物理反演、预测或自动维修。报告已接入参考语料的直接词法检索；独立的 LightRAG 比较模块仍不作为报告依赖。可选的 OpenAI 兼容 API 预设仅用于排序已知复查建议，不生成病因、测量或等级，默认关闭；本机 Ollama 路径已移除。

## 2. 实际运行与数据路径

- Unity：`D:\Unity\Editor\6000.7.1f1\Editor\Unity.exe`。启动脚本必须传 `-Editor`；默认 E 盘路径不可用。
- 独立 Windows Python：`LocalData\AssessmentEnv\Scripts\python.exe`。使用官方 PyPI 的 OpenCV 4.11.0.86、NumPy 2.3.1、ONNX Runtime 1.32.0；旧验收 venv 的 OpenCV 5.1 缺少 `cv2.ml`，不能用于 Joint3。
- 最新验收日志：`LocalData\MergeChecks\Joint3-82631-12-20261228-201229.log`、`EditMode-82631-12-20261228-210519.log`、`PanelHarness-20261228-214500.log`。
- 最新仿真档案：`LocalData\验证记录\JointV2\Inspection\exp-60e760d3bbaa4ead9036338b440cf6bd`；任务目录 `LocalData\验证记录\JointV2\tasks`。
- 跨日裂缝档案：`A-d13123b6d4eb497baeb449ba5ee0b862`、`A-597ce22bf9f941ad9893787cb18bf24c`，日期 2026-01-02 / 2026-01-03。这里 B 侧编号是 `A-...`，不是 C 侧 `C-...`。
- 渗漏档案：`A-7fb412b9063d44ac908cd87442c873e6`，只有 2026-01-03 的观测。
- 可复用旧 V5 档案：`D:\UnityProjects\TunnelAudit\ThreeDayReplay-Acceptance-20261226\Project\LocalData\验证记录\Unified`。仅作兼容性验证，不是实地数据。

## 3. 已实现、已验证

1. **CLI**：`python -m assessment.cli` 支持严格 JSON 和 B 侧档案输入，输出 `input.json`、`result.json`、`status.json`。禁止未知字段及仿真真值，读取受目录白名单限制，不读核验 CSV。
2. **判读**：仅按同一实验和档案关联历史；检查墙面、相机、位置、任务执行、覆盖、单位、测量值和标定。覆盖 partial 时可保留原始差值但不判趋势；覆盖未知时不计算差值。未检出不等于消失或修复。
3. **参考知识**：两条 FMEA 链已进报告，明确仅供参考。种子变更会改变报告 ID，旧报告保留。正式条款数量为 **0**；24 条参考条目已在独立 LightRAG 1.5.7 环境建立本地词面向量索引（不是语义或图谱检索），见 `assessment-lightrag.md`；另有 8 条地铁运维管理短摘录候选，已核对官方原文但未激活，见 `assessment-metro-sources.md`。
4. **Unity**：双日对比可手动触发后台 CLI、显示摘要和路径；两期 partial 会提示不可比。存在符合布局的 `tasks/` 时才传任务目录。
5. **测试**：Python 127 项（默认环境 126 通过、1 可选集成跳过；在 LightRAG 环境曾另验 3/3），Unity EditMode 39/39（含新增 8 项研判测试）、档案检查 16/16；审查修正后的 Unity 程序化面板回环通过：覆盖不可比、未判增长、阻塞标定缺证与参考提示区分、UI 摘要显示原始差值。原面板已由用户实际点击并确认关键结果；接口切换后的目标服务尚无独立回包证据。审查项见 `assessment-review.md`；证据见工作日志。
6. **巡检**：修复独立环境后 Joint3 通过：388 批、1164 路相机样本、5 次停车、35 张照片。仅代表内置仿真样例。

两条跨日裂缝的可见长度差分别是 506.8 mm 和 106.9 mm，均因部分覆盖和缺标定不判增长。渗漏无面积且只有单期，不判趋势。报告 `partial` 可以表示证据不足，不等于程序失败。

## 4. TODO：按依赖执行

### A. 条款库（下一主线）

- [ ] **A1 部分完成** 工程类型已由用户确认为**地铁隧道**（2026-12-28）；评估日期及运营单位适用规则仍待人工确认。官方来源已核对交运规〔2024〕9号、并保留 CJJ/T 289-2018 线索；JTG 公路规范不作为默认主线。
- [ ] **A2 部分完成** 交运规〔2024〕9号已核原文并整理 8 条候选摘录，确认暂无 CJJ/T 289—2018 授权全文。**候选未激活；裂缝、渗漏具体测量、评价及复查技术条款仍缺，需授权资料与专业审核。** 详见 `assessment-metro-sources.md`。
- [x] **A3** 建立版本化正式条款清单，与 FMEA 参考种子分开。已实现严格校验与按评估日期/目标范围筛选接口（`assessment/formal_clauses.py`、`assessment/knowledge/formal_clauses.json`、schema、测试与 `docs/assessment-clause-registry.md`）。当前 `clauses: []`，零条批准条款；尚未接入检索/LLM/报告/CLI，也未修改 `source_register.json` 或候选包。

### B. 测量与验证（可与 A 并行）

- [x] **B1 合成验证完成** 固定裂缝的 24 组诊断已运行：相同输入一致；微抖动和视角变化误差范围见 `assessment-measurement.md`。只证明简化合成夹具表现，未激活正式容差或自动趋势；现场误差仍依赖 B2。
- [ ] **B2** 用 `assessment/knowledge/field_data_request.template.json` 申请同一病害两期脱敏现场记录。需授权和人工复核；没有就标为待外部提供。
- [x] **B3 人工面板主流程** 用户实际点击后确认可完整看到 `+506.8 mm`、不可比/不判趋势和标定缺证提示；详见 `assessment-worklog.md`。这次未留新截图，也未独立复核原档哈希。

### C. 专业知识库与模型（知识库优先）

- [x] **K1 最小参考语料**：裂缝、渗漏共 24 条（16 条 FMEA、8 条论文摘要），带定位与出处；待审规章仍隔离。
- [ ] **K2 部分完成**：参考语料已结构化；正式文档的解析、条/表/页定位与人工审核流程仍待有样本时验收。
- [ ] **K3 部分完成**：已安装官方 LightRAG 1.5.7 并验证本地词面向量索引（3 个正例、3 个无匹配题）；尚未验证语义排序、图谱检索与正式条款检索。12 题测评的两个已知同义漏项已补，两种方式均 8/8 前三命中；LightRAG 4/4 未覆盖题仍返回空，见 `assessment-worklog.md`。这是小样本修正，非泛化成绩。可追溯参考出处已通过直接词法检索接到报告；语义模型仍待评估。
- [ ] **C2 最小模型接入已实现，待目标接口验收**：参考出处进入 `result.json`，模型排序单独保存 `model_review.json`。先前本机 Ollama 路径已替换为默认关闭的 HTTPS OpenAI 兼容预设；已通过模拟 API 回归与 C# 编译，尚无指定真实服务/密钥做联调，也未复验新面板。不生成自由病因或正式评级。

### D. 集成与扩展（闭环稳定后）

- [ ] 巡检完成后自动研判、人工改档后重算、历史报告版本、随机月度回归、重复事件去重。
- [ ] 光照和声音须先核实传感器、基准和适用知识。跨任务检索有实际需要时再引入 SQLite；当前 JSON 足够。
- [ ] 不做物理反演、预测或自动维修；真实案例与仿真/合成样本分开。

## 5. 给后续 agent 的工作规则

1. 先查工作树和最近日志，不要假设测试仍然通过，也不要重做已有工作。
2. 每完成一项，更新本文件对应勾选项，并在 `docs/assessment-worklog.md` 追加一条：时间、目标、改动文件、命令、结果、证据路径、未完成/阻塞、下一步。不要把计划写成完成。
3. 不把临时测试 harness、旧报告、Python 环境或现场隐私数据提交到仓库。
4. 不覆盖 `UnifiedPatrolBridge.cs` 等现有巡检主流程，不把本地 V5 改动混进本次提交。不要直接推送或合并主分支。
5. 完成 `partial` 报告前先看原因。区分仿真巡检、合成测试夹具、实地案例；仿真真值仅供独立评测。
