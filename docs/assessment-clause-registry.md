# 研判 V1｜版本化正式条款清单

本文件说明 A3 的最小实现：独立的版本化正式条款清单及严格校验/日期与适用范围筛选接口。**当前正式条款数量为 0，仓库中没有任何正式条款或正式证据。**

## 文件

| 文件 | 用途 |
|---|---|
| `assessment/formal_clauses.py` | 正式条款清单的严格校验、`load_formal_clauses(path=None)` 与 `eligible_clauses(registry, as_of_date, scope)`。 |
| `assessment/knowledge/formal_clauses.json` | 正式条款清单本体。初始 `clauses: []`，**零条已批准条款**；不含任何标准正文、摘录或待审候选。 |
| `assessment/knowledge/formal_clauses.schema.json` | 清单的 JSON Schema（draft-07），与代码校验一致地禁止未知字段并约束边界常量。 |
| `assessment/tests/test_formal_clauses.py` | 合成测试夹具与回归测试；所有非空夹具均为 `TEST-FIXTURE` 标记的测试专用数据，只存在于内存或临时目录，不写入知识库。 |

## 边界

- **与 FMEA 参考种子分离**：`assessment/knowledge/reference_seed.json` 仍是 `reference_only`、`non_engineering` 的未验证参考；本清单的 `usage_policy.formal_clause_registry: true`、`separate_from_fmea_reference_seed: true` 明确区分两者。参考种子不会自动成为正式条款。
- **与候选项分离**：`assessment/knowledge/metro_regulatory_candidates.json` 中的 8 条摘录仍是 `pending_professional_review` 候选；本实现**未修改** `source_register.json`、候选包或其 schema，也未把任何候选复制/激活进正式清单。
- **不接入检索、LLM、报告或 CLI**：本模块只提供纯函数加载与筛选；尚未接入 LightRAG/检索、模型、规则、报告或 `assessment.cli`。报告中的正式条款数仍为 0。
- **不存全文、不设阈值**：`text.full_text_stored` 恒为 `false`；仅允许最多 240 字符的原始短摘录（带 `excerpt_sha256`），或 `reference_only` 定位引用（不存摘录）。清单 schema/校验不提供阈值、等级或自动维修字段，也不得借此派生安全评级。
- **真实档案为空**：`assessment/knowledge/formal_clauses.json` 的 `clauses` 为空数组，`eligible_clauses` 对任何日期/范围都返回 `[]`。目前不存在已获人工批准且权利已确认的正式条款，因此不能声称存在任何正式条文依据；候选摘录、JTG 公告登记和 CJJ/T 289-2018 线索均不是正式条款。

## 单条条款的必填字段（严格校验）

所有层级拒绝未知字段、重复 JSON 键、`NaN`/`Infinity`、缺失字段与类型错误；顶层版本固定为 `1.0.0`，`registry_kind` 固定为 `formal_clause_registry`，`last_updated` 为合法 ISO 日期。

| 字段 | 约束 |
|---|---|
| `clause_id` | 唯一，非空，`CL-...` 标识。 |
| `source_id` | 非空，`SRC-...` 标识；用于按来源 ID 回查登记记录/原始出处。 |
| `source_version` | 非空版次/版本字符串（如标准编号与版次，不得留空）。 |
| `locator` | 非空条款/章节/表/页码定位。 |
| `effective_from` | 合法 `YYYY-MM-DD` 生效日期。 |
| `effective_until` | 合法 `YYYY-MM-DD` 失效日期或 `null`；非空时不得早于 `effective_from`。 |
| `scope` | `{ "target_types": [非空且不重复的工程类型] }`，例如 `urban_rail_transit_tunnel`。 |
| `review` | 人工批准记录：`status` 为 `pending_human_approval`/`approved`/`rejected`/`withdrawn`；`approved_by_human` 为布尔值；`reviewed_by` 与 `reviewed_on`。仅 `approved` 允许且必须 `approved_by_human: true`、非空复核人、合法复核日期；非 `approved` 必须 `approved_by_human: false`。 |
| `rights` | 文本权利：`status` 为 `confirmed`/`pending`/`not_assessed`/`denied`；`storage_permitted`、`retrieval_permitted`、`quotation_permitted`；`basis` 与 `confirmed_on`。仅 `confirmed` 允许且必须三项权限全为 `true`、非空依据、合法确认日期；其他状态不得三项全真且 `confirmed_on` 必须为 `null`。 |
| `text` | `content_mode` 为 `short_original_excerpt` 或 `reference_only`；`language` 非空；`full_text_stored` 恒为 `false`。短摘录模式要求非空、≤240 字符的 `excerpt`、与之匹配的小写 `excerpt_sha256`（对 `excerpt` 原样 UTF-8 计算），且 `reference_note` 为 `null`。引用模式要求 `excerpt` 与 `excerpt_sha256` 为 `null`，且 `reference_note` 非空。 |

`load_formal_clauses(path=None)` 读取并严格校验文件（默认 `assessment/knowledge/formal_clauses.json`）；缺失、不可读、非 UTF-8、畸形 JSON、重复键或任何字段违规都抛出 `ContractError`（`formal_clause_registry_missing` / `formal_clause_registry_unreadable` / `invalid_formal_clause_registry`），不会降级为可用清单。

## 可用条款筛选接口

```python
from assessment.formal_clauses import load_formal_clauses, eligible_clauses

registry = load_formal_clauses()
# scope 可为目标类型字符串，或 {"target_type": "urban_rail_transit_tunnel"}
clauses = eligible_clauses(registry, "2026-12-28", "urban_rail_transit_tunnel")
```

`eligible_clauses` 是纯函数（不读文件、不联网、不修改入参），先重新校验清单，再按以下条件过滤并返回按 `clause_id` 排序的深拷贝列表：

1. `review.status == "approved"` 且 `review.approved_by_human is True`（过滤待审核/拒绝/撤回）。
2. `rights.status == "confirmed"` 且存储、检索、引用三项权限均为 `true`（过滤未授权/待定权利）。
3. `effective_from <= as_of_date` 且 `effective_until` 为空或 `as_of_date <= effective_until`（过滤未来生效与已过期；边界日期包含）。
4. 请求的目标类型存在于条款 `scope.target_types` 中（过滤错误工程类型）。

`as_of_date` 必须是合法 ISO 日期；`scope` 必须是非空目标类型字符串或仅含 `target_type` 的对象，否则抛出 `ContractError`。评估日期由调用方显式传入，不由 Unity 仿真天数推断。

## 后续补充正式条款的最低流程

1. 人工核实来源身份、版次/状态、适用工程类型与评估基准日期、条款定位、原文短摘录及哈希；将复核人/角色和复核日期写入 `review`。
2. 确认存储、检索与引用许可，写入 `rights.basis` 与确认日期；未确认前只能保持非 `confirmed`（且不会被检索）。
3. 仅以最短原文摘录或 `reference_only` 定位引用登记；不存全文，不把频率/管理要求改写成裂缝宽度或渗漏等级阈值。
4. 运行 `python -m unittest assessment.tests.test_formal_clauses`，并用 `jsonschema` 核对 schema；当前真实清单必须保持 `clauses: []` 直至上述人工复核完成。

## 测试与验证边界

- 测试使用 `CL-TEST-*`、`SRC-TEST-FIXTURE-ONLY`、`TEST-FIXTURE-REVIEWER-NOT-REAL` 等明确标识的合成夹具，覆盖：真实清单为空且零批准条款；按日期/范围筛选（过期、未来、待审、拒绝、未授权、拒绝授权、错误类型、多类型匹配、边界日期）；不改写入参；短摘录哈希与最大长度；引用模式；以及缺失来源/定位/版次/日期、伪人工批准、未确认权利、错误哈希、存全文、未知字段、重复 ID、坏日期、坏 JSON/重复键/非 UTF-8 等拒绝路径。
- 这些测试只证明校验与筛选逻辑的边界，不代表任何实际标准内容、法律许可或现场适用性。
