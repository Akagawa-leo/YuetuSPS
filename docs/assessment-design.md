# YuetuSPS 研判 V1 实施结构（初版设计，已实现部分以 handoff/worklog 为准）

基线：YuetuSPS-Stage1-Latest @ 0009d62；实施前从该提交新建开发分支，保留 Upgrade/V5。依据 Tunnel_Assessment_V1_Agent.md 和融合实施方案。目标：一次巡检完成后，用户从档案打开一处病害，查看可复核的变化、证据缺口、候选解释与复检建议。不是逐帧推理、结构安全定级、预测或自动维修。

## 1. 最小工作流

1. 双日对比选中实验、档案、基准日和复查日。Unity 从同一 Archive 读取选中历史和已完成任务信息，导出只含允许字段的输入快照；先用命令行运行，后接面板。未归入档案的 review 观测进入待复核清单，不自动作为历史事实。
2. 后台 Python 按请求处理，不在停车、检测或存档调用栈里运行。首次只处理一份快照，不启用常驻服务。一个请求对应一份报告；重复提交相同快照和相同配置版本可直接复用成功结果。
3. 报告写入 LocalData/Assessment/<experimentKey>/<assessmentId>/，包含 input.json、result.json、status.json；键由程序生成或校验，临时文件写完再原子替换。报告只引用原照片，不改原档。原档人工改判、观测更新或规则/模型换版后保留旧报告，标明需重算。
4. 在档案页查看事实、变化、待复核项和依据；点观测号回原图。后续从 RecordTaskCompleted 在存档完成后投递批量请求，不依赖 CSV 导出是否成功。按档案和日期去重。Web 如需要，再封装 POST /assessments 与 GET /assessments/{id}，共用相同处理逻辑。

## 2. 工程改动

|位置|改动|
|---|---|
|Assets/Inspection/ComparisonPanel.cs|沿用实验/档案/日期选择，增加生成、查看、重新研判；UI 不算规则。|
|实际实现：assessment/archive_adapter.py|Python 只读适配 B 侧 Archive 和任务目录，白名单过滤来源、日期、档案和单位；无需先改 Unity 数据格式。|
|实际实现：Assets/Inspection/AssessmentRunner.cs|从现有双日面板异步调用 CLI、读取状态和报告，失败可重试。|
|Assets/Scripts/UnifiedPatrolBridge.cs|保留 SyncStop 和 SaveEvidence。自动批处理阶段才增加任务完成通知。不向研判传递 ExportInspectionReports 的 opportunities。|
|assessment/contracts.py|输入、报告和状态格式及版本校验。|
|assessment/history.py|档案关联检查、覆盖、可比性、误差和变化判读。|
|assessment/rules.py + knowledge/|FMEA 适用条件、缺证、规则执行；条款与版本清单。|
|assessment/retrieval.py|官方 LightRAG 适配；索引离线构建，返回来源 ID、原文及适用范围。|
|assessment/report.py|单模型生成候选解释与建议；校验来源、单位和事实一致性；不可用时生成确定性简报。|
|assessment/cli.py + tests/|统一入口 python -m assessment.cli --input ... --out ...；测试夹具和端到端验收。|

## 3. 数据约定

- 请求：schema_version、experiment_id、archive_id、baseline_day、review_day、tasks[]、observations[]。实验与档案号组合标识病害，单独的任务 ID 不能跨日指代病害。时间使用仿真日 + 日内秒，另记报告生成时间。
- 主数据取 B 侧 Archive 的 Source.Inference，字段白名单：id、task、day、capturedSec、camera、category、archive、decision、xM/yM/zM、confidence、lengthMm、coverage、missingReason、原图引用。仅从允许的档案根目录解析引用。原始 C 侧 PatrolArchive 的编号不等于 B 侧编号。要取触发/停稳六图时由导出端显式补 observation ↔ stop ↔ 原图索引；无法核对时只显示已有一张，不伪造关联。一次停车多图计一次事件。
- 补充字段：覆盖证据、标定版本、测量误差、宽度、渗水面积、相机状态。未记录时为 null/unknown；缺值不填 0。新增光照/声音输入时保留传感器、基准、有效性、时间和位置；亮度不是照度，未就绪不判断异常。
- 禁止传入：预设目标、模拟器隐藏参数、CrackLab 真值、evaluation/summary、样例判分信息。模型只收经过筛选的结构化事实，不可自行读取整个工程。
- 报告：assessment_id、experiment_id、archive_id、observation_ids、observed_facts、changes、rule_results、candidate_causes、missing_evidence、followup_actions、sources、versions、status，以及确定性生成的 overall_analysis（总体分析）与 future_risk（条件性未来风险分支）；同时输出可读 report.md。候选解释必须列支持、反证和待验证项；引用只能指向快照、规则或实际检索条款。程序计算字段禁止模型覆盖；模型仍只能排序已知引用和已有复查建议。

## 4. 判读顺序

1. 任务是否执行、检测是否有效、目标区域是否覆盖？分别记录，已完成任务不代表该处一定拍到。无覆盖证据为未知，确认覆盖且识别有效才可写未检出。未检出不等于修复。
2. 是否同一档案？跨实验、不同墙面、类别不兼容、位置冲突、多解均暂停自动比较。沿用现有匹配与人工复核，不另起一套编号。首次观测称首次记录，不断言新发。
3. 数据是否可比？镜头和覆盖标记相同只是必要检查之一。partial、范围不明、单位或标定不一致均不给确定变化。有效数值可显示原始差值；误差阈值未标定只显示差值，不判增长或稳定。
4. 配置经验证的变化容差后，按指标与观测条件判读。可见长度减小不代表病害修复。单日仍可列证据缺口和复检建议。
5. 规则记录适用且满足、适用但不满足、不适用、缺证不可判四态。知识、规则冲突转人工复核。任务状态 queued/running/done/failed 与报告可用性 complete/partial/needs_review 分开。

## 5. 复用与资料

从源码摘取包保留 LICENSE、source_manifest 与修改清单。先取 fmea_chains_aashto.json 的结构裂缝和渗漏两链；借用 fmea_chain.py 缺证结构、fmea_evaluator.py 判定流程、change_report.py 变化类别。不上游一维里程匹配、关键词评级及固定阈值。治理与本体按需抽取，不加载演示案例。国外知识仅作参考。国内条文需核实来源授权、适用场景、版次、条款/页码、生效状态。无可用条文就写未覆盖。LightRAG 与 LLM 均可关闭；不另建数据库或复制上游 UI。

## 6. 实施与验收

- P0：跑 Stage 1 三天样例，定位一次跨日档案、照片和任务完整性；无实际输出则先用标记夹具。核验当前 coverage、partial、编号映射及可用测量字段。收集同一静态目标重复采样，建立误差评估计划。
- P1：只实现输入快照、history、规则简报、CLI 和人工入口。验收：同里程异墙不合并；同一次停车不重复计数；缺尺寸、无覆盖、未执行、未检出、待复核正确区分；没有模型也能完成。仿真真值字段注入测试应拒绝。
- P2：裂缝和渗漏两链 + 真实条款检索 + 单模型报告。验收：按来源 ID 回查原文；伪造引用或冲突不发布为确定结论；模型或检索断线保留事实与规则结果。
- P3：面板回看、任务完成批处理、人工更正后重算，扩展光照与声音状态输入。验证重复运行、超时、旧报告过期、不阻塞巡检。三天样例做端到端复核，随机月度做回归。独立评估程序才能读取真值。
