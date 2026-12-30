# 研判 V1｜参考知识语料库与离线词法检索基线（K1/K2）

本文件说明 `assessment/reference_kb.py` 及版本化参考语料 `assessment/knowledge/reference_corpus.json`。目标是完成裂缝/渗漏参考知识的最小可追溯闭环：**参考知识只作背景与检索命中，不是正式条款、不是评级、不是自动诊断或维修建议**。本次为离线词法基线，不是 LightRAG / 向量检索 / 知识图谱，也未接入报告或模型。

## 文件

| 文件 | 用途 |
|---|---|
| `assessment/reference_kb.py` | 语料严格校验、`load_reference_corpus(path=None)`、`build_reference_corpus(reference=None)`、`corpus_content_hash(corpus)`、`search_reference_corpus(corpus, query, *, limit=None)`，以及可选 CLI `python -m assessment.reference_kb`。 |
| `assessment/knowledge/reference_corpus.json` | 版本化参考语料本体：16 条 FMEA 链原子 + 8 条经核验 CC BY 4.0 文献的转述型（paraphrase_summary）研究参考原子，共 24 条。当前 `corpus_version: 1.0.0`。 |
| `assessment/knowledge/reference_corpus.schema.json` | 语料 JSON Schema（draft-07），与代码校验一致禁止未知字段并固定边界常量。 |
| `assessment/tests/test_reference_kb.py` | 真实语料验证、确定性重建/修订、真实查询与无命中、非法语料拒收门控、CLI 与子进程调用测试。 |

未修改 `reference_seed.json`、`source_register.json`、`metro_regulatory_candidates.json`、`formal_clauses.json` 或其他文档；`formal_clauses.json` 保持 `clauses: []`，8 条管理规章候选未激活。

## 语料结构

顶层必填字段（全部白名单校验，拒绝未知字段、重复 JSON 键、`NaN`/`Infinity`）：

- `schema_version`（固定 `1.0.0`）、`corpus_kind`（固定 `reference_knowledge_corpus`）、`corpus_version`（非空版本号）、`last_updated`（合法 ISO 日期）。
- `usage_policy`：`reference_only: true`、`non_engineering: true`、`formal_clause_corpus: false`、`separate_from_formal_clauses: true`、`contains_formal_clauses: false`、`contains_rating_thresholds: false`、`contains_auto_recommendations: false`、`research_reference_layer: true`、`retrieval_mode: "offline_lexical_baseline"`、`review_status`。
- `source_attribution`：FMEA 上游归属与许可元数据，取自现有种子/上游：`source_id: SRC-AASHTO-DCRT-CH16-VIA-TUNNEL-DT2026`、上游仓库 `Tunnel-DT2026`、提交 `521b0a75…`、git blob `8135d4aa…`、MIT 许可（Copyright (c) 2026 Mengqi Huang and contributors）、底层 AASHTO DCRT 原文受版权保护未再分发、适配说明。
- `research_references`：3 条经核验的开放获取 CC BY 4.0 文献元数据（见下节）；每条含标题、作者、年份、期刊、DOI、DOI URL、许可与核验说明、访问日期、核验定位、权利状态、用途范围、`verbatim_excerpts_stored: false`、`numeric_thresholds_ingested: false`、权利备注。
- `build_provenance`：`seed_file`、`seed_schema_version`、`seed_content_hash`（等于当前 `reference_seed.json` 文件字节 sha256）、`chain_ids`、`source_ids`、`research_source_ids`（均要求排序去重并与原子一致）、`builder`、`builder_version`、`build_mode`。
- `atoms`：16 条 FMEA 链原子，只来自现有两条精选链（`FMEA-CRACK-CONC-STRUCT-01`、`FMEA-LEAK-CONC-CRACK-01`），覆盖 component / mechanism / defect / 各 indicator / cause / intervention_reference 共 16 个链字段定位。
- `research_atoms`：8 条研究参考转述原子，`content_mode` 恒为 `paraphrase_summary`，不含逐字摘录、数字阈值或预测。

### FMEA 原子字段

每条 `atoms[]`：

| 字段 | 约束 |
|---|---|
| `atom_id` | 唯一稳定 ID，`KB-...`（裂缝链 `KB-CRACK-*`，渗漏链 `KB-LEAK-*`）。 |
| `chain_id` / `category` | 仅两条精选链；`category` 必须与链对应（`crack` / `water`）。 |
| `topic` / `locator` | `topic` 为 component/mechanism/defect/indicator/cause/intervention；`locator = {chain_id, field, item_id}` 必须与 topic、链及实体 ID 前缀（`COMP-`/`MECH-`/`DEF-`/`IND-`/`CAUSE-`/`INT-`）一致，且每个链字段只允许一条原子。 |
| `title` / `content` | 只由种子链字段拼合的简明转述（名称、摘要、测量方式、来源编码、影响因素、注意事项等）；测试逐条核对内容片段必须来自种子字段，不写入自造研究文本。 |
| `keywords` | 非空、无重复字符串；由链字段名称/编号/术语派生。 |
| `source_ids` | 非空、无重复，且必须能在 `source_attribution` 中找到（丢失归属直接拒收）。 |
| `reference_only` / `formal_clause` | 恒为 `true` / `false`。 |

### 研究参考层（3 篇 CC BY 4.0，2026-12-28 核验）

仅收录以下三篇，均以摘要/结论级**转述摘要**入库，不存逐字段落、不存表格、不存数值阈值或预测值：

| source_id | 文献 | DOI | 许可与核验 | 入库内容范围 |
|---|---|---|---|---|
| `SRC-RESEARCH-CHEN-2022-FRONTIERS` | Chen et al. 2022, *Numerical simulation and analysis of crack disease in tunnel lining structure*, Frontiers in Materials | `10.3389/fmats.2022.1007855` | CC BY 4.0；出版社文章页与 Crossref 核验（2026-12-28） | 拱顶/拱肩/边墙裂缝分布部位；裂缝宽度/深度对应力集中与变形/内力分布的数值模拟结论。**明确排除其数值分级/阈值表与全部数值工况。** |
| `SRC-RESEARCH-ZHANG-2019-CEJ` | Zhang et al. 2019, *Analysis and Study on Crack Characteristics of Highway Tunnel Lining*, Civil Engineering Journal | `10.28991/cej-2019-03091316` | CC BY 4.0；文章 license 标签与 Crossref 核验（2026-12-28）；期刊页脚另含通用模板许可文字，已以文章级许可为准并在元数据中注明 | 摘要级裂缝走向分类（环向/纵向/斜向）与数量、长度、开裂程度、结构安全影响程度的**描述性**结论；标注为公路隧道描述性参考，不等同地铁依据；未核实的成因段未纳入。 |
| `SRC-RESEARCH-WANG-2020-APPLSCI` | Wang et al. 2020, *Multiscale Analytical Method and Its Parametric Study for Lining Joint Leakage of Shield Tunnel*, Applied Sciences | `10.3390/app10238528` | CC BY 4.0；出版社文章页与 Crossref 核验（2026-12-28） | 盾构管片接缝渗漏多发于接缝且环向接缝占比更高；Persson 接触力学模型考虑的接缝间隙/错台/粗糙度/服役时间/地下水压力等因素及模型假设下的相对影响；模型局限说明（用于理解过程与因素规律而非精确预测）。 |

排除范围：**Scientific Reports 的 CC BY-NC-ND 文章未入库**，未保存其任何段落、表格或衍生内容；本语料也未列入该类非 CC BY 许可来源（仅允许 `CC-BY-4.0` 的核验元数据条目，`verbatim_excerpts_stored` 与 `numeric_thresholds_ingested` 必须为 `false`）。

每条 `research_atoms[]` 含：唯一 `atom_id`（`KB-RES-...`）、`category`（crack/water）、`topic`（mechanism/indicator/cause）、`title`、`content`（转述摘要，测试校验不含任何数字）、`keywords`、`source_ids`（必须指向 `research_references`）、`locator = {source_id, section, detail}`（对应核验过的摘要/章节位置）、`content_mode: "paraphrase_summary"`、`reference_only: true`、`formal_clause: false`。

## 严格校验（fail closed）

`load_reference_corpus(path=None)` 对缺失/不可读/非 UTF-8/畸形 JSON/重复键或任何校验失败一律抛出 `ContractError`（`reference_corpus_missing` / `reference_corpus_unreadable` / `invalid_reference_corpus`），不会降级为可用语料。拒收门控包括：

- **正式条款/阈值/评级防激活**：任意层级出现 `threshold(s)/rating(s)/score(s)/severity/grade/grading/clause(s)/formal_clauses/recommendation(s)/auto_recommend*` 键即拒收；每条原子 `formal_clause` 必须为 `false`、`reference_only` 必须为 `true`；`usage_policy.formal_clause_corpus`、`contains_formal_clauses`、`contains_rating_thresholds`、`contains_auto_recommendations` 必须为 `false`；研究参考必须 `verbatim_excerpts_stored: false`、`numeric_thresholds_ingested: false`。
- **未知字段/结构**：所有层级字段白名单；重复 `atom_id`、重复 FMEA 定位、重复研究参考、重复作者/关键词、缺少必填字段均拒收。
- **丢失来源/溯源**：`source_ids` 必须解析到 `source_attribution`（FMEA 原子）或 `research_references`（研究原子）；`build_provenance` 的链 ID、FMEA 来源 ID、研究来源 ID 必须与原子集合一致且排序去重；种子哈希必须为 64 位小写十六进制；上游提交/blob 必须为 40 位十六进制；研究文献必须为 DOI 格式且 URL 与 DOI 一致、许可只能是已核验的 `CC-BY-4.0`、访问日期合法。
- **目录只允许两条精选链**：`chain_id` 必须是 `FMEA-CRACK-CONC-STRUCT-01` 或 `FMEA-LEAK-CONC-CRACK-01`，`category` 与之匹配，且两条链都必须有原子覆盖。

## 构建与修订

```python
from assessment.reference_kb import build_reference_corpus, load_reference_corpus

corpus = build_reference_corpus()          # 默认读取 reference_seed.json，确定性生成并自校验
assert corpus == load_reference_corpus()   # 仓库语料与确定性重建一致
```

- 语料确定性：原子顺序、关键词、编号、排序与哈希均可复现；`corpus_content_hash(corpus)` 对校验后的语料做 canonical JSON（`sort_keys=True`、`ensure_ascii=False`、紧凑分隔符）sha256。
- 种子变更需显式重建：`build_provenance.seed_content_hash` 固定记录种子哈希；种子内容变了但未重建语料会被来源校验发现。
- 修订版本时更新 `corpus_version`（或相应内容），内容哈希随之变化，检索结果会回带当前 `corpus_version` 与 `content_hash`。

## 检索接口与 CLI（离线词法基线）

```python
from assessment.reference_kb import load_reference_corpus, search_reference_corpus

corpus = load_reference_corpus()
result = search_reference_corpus(corpus, "裂缝宽度", limit=5)
```

- 分词：NFKC 归一化 + casefold；拉丁/数字按 `[a-z0-9]+` 子串匹配（长度 ≥2），中文按连续汉字滑动二元组（单字查询直接匹配）；`query` 必须为非空可检索字符串，否则抛 `invalid_query`；`limit` 必须为正整数。
- 打分：每个命中词取所在字段最高权重——`title=4`、`keywords=3`、`content=2`、元数据（ID/定位/来源 ID）=1；按总分降序、`atom_id` 升序排序，输出确定性。
- 返回：`status`（`ok`/`no_match`）、`query`、`terms`、`corpus_version`、`schema_version`、`content_hash`、`match_count`、`hits[]`。无命中时 `hits: []`、`match_count: 0`，不返回任何补造内容。
- 命中条目可追溯：`atom_id`、`origin`（`fmea_chain` / `research_reference`）、`chain_id`（研究原子为 `null`）、`category`、`topic`、`title`、`content`、`content_mode`、`source_ids`、`locator`（链字段定位或 `{source_id, section, detail}`）、`reference_only: true`、`formal_clause: false`、`score`、`matched_terms`。
- 检索前重新校验语料（fail closed）；返回条目为拷贝，不修改入参。

CLI（JSON 输出到 stdout；错误以 JSON 输出到 stderr，退出码 2）：

```bash
python -m assessment.reference_kb --check
python -m assessment.reference_kb --query "裂缝宽度" --query "环向接缝" --limit 5
python -m assessment.reference_kb --corpus path/to/reference_corpus.json --query "渗漏"
```

## 测试与结果（2026-12-28）

- `python3 -m unittest assessment.tests.test_reference_kb -v`：**31/31 通过**。
- `python3 -m unittest discover -s assessment/tests -t . -q`：**121/121 通过**（含既有 90 项；未改动既有模块）。
- `jsonschema` 3.2.0 `Draft7Validator.check_schema` 通过，真实语料与确定性重建语料均通过 schema 校验。
- 覆盖内容：真实语料 16 条 FMEA 原子与 8 条研究原子加载及边界标志；FMEA 原子定位与种子字段逐条一致且内容片段均来自种子；研究文献 DOI/许可/访问日期/元数据与无数字转述检查；确定性重建与内容哈希；修订版本改变哈希并在检索回显；真实裂缝/渗漏/研究查询与置顶命中、可追溯字段；未知查询无命中；非法查询与 limit；语料不得变；阈值/评级/正式条款/未知字段/丢失溯源/研究许可违规等拒收门控；坏文件加载错误；CLI 查询/`--check`/错误退出码与 `python -m` 子进程调用。

## 限制与未完成

- 仅为**离线词法基线**：不做中文分词、同义词扩展、语义向量、图谱或 LightRAG 混合检索；多词查询只要命中任一词即返回（按字段权重排序），可能出现部分词匹配或排序并非语义最优；不含持久化索引。
- 语料规模小且来源单一：FMEA 16 条来自同一上游参考链；研究层仅 3 篇 CC BY 文献的摘要/结论级转述，不等同系统综述，也未覆盖地铁隧道全部机理与检测方法。
- 研究参考原子是**转述摘要**而非原文摘录，不含逐字引用、页码级引文定位或数值阈值/预测；具体引用时需回查 DOI 原文与版次。
- Zhang 2019 为公路隧道现场检测的描述性参考，不能直接当地铁隧道结论；Wang 2020 为盾构管片接缝解析模型，模型假设与工程差异已注明。
- **未接入报告、规则、LLM 或 C1/C2**；`formal_clauses.json` 仍为零条正式条款，`metro_regulatory_candidates.json` 仍为未激活候选；本语料不提供正式条文依据、评级、诊断或自动维修建议。
