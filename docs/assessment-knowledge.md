# 研判 V1｜知识采集与参考种子

本批只负责 `assessment/knowledge/**` 与本文档，不新增生产规则、正式条款或现场数据。所有内容均为待审资料或空白模板。

## 文件

| 文件 | 用途 |
|---|---|
| `assessment/knowledge/reference_seed.json` | 结构裂缝与渗漏两条 FMEA 参考种子（`FMEA-CRACK-CONC-STRUCT-01`、`FMEA-LEAK-CONC-CRACK-01`）。 |
| `assessment/knowledge/reference_seed.schema.json` | 种子 JSON Schema，供原型/规则侧校验与集成。 |
| `assessment/knowledge/source_register.json` | 来源登记：上游 FMEA、JTG 公路公告（非当前主线）、交运规〔2024〕9号候选摘录、CJJ/T 289-2018 线索；正式条款仍为空。 |
| `assessment/knowledge/metro_regulatory_candidates.json` | 地铁运维管理规章 8 条短摘录候选（未激活，详见 `docs/assessment-metro-sources.md`）。 |
| `assessment/knowledge/field_data_request.template.json` | 可填写的去标识成对现场数据申请模板，无任何现场数据。 |

## 使用边界

- 参考种子仅用于人工复核背景、缺证/复检提示和来源追溯，标记为 `reference_only: true`、`non_engineering: true`。
- 已删除上游 `thresholds` 及等级判定内容，不包含评级阈值、自动定级、自动维修选择或结构安全结论；指标中的 `source_codes` 只是来源描述性编码，不是判定标准。
- 上游来源：`Tunnel-DT2026` 提交 `521b0a75945ca1b9a055a508b80dd2257b3fc16b`，文件 `data/fmea_chains_aashto.json`（git blob `8135d4aaa1e1621f9d36db6939e5667bd27a1718`），MIT 许可，版权归 Mengqi Huang and contributors。底层 AASHTO DCRT 原文受版权保护且未随包再分发。上游“专家审核”不等于本项目已复核。
- 不得把参考种子中的国外经验写成国内正式条款、适用结论或确定成因。

## 工程类型修正（2026-12-28）

用户明确本版面向**地铁隧道**。JTG 公路规范只保留此前公告核查记录，不作为本项目默认正式依据；已查证官方政府公报的《城市轨道交通设施设备运行维护管理办法》（交运规〔2024〕9号）短摘录仅作待审核候选，尚未进入报告或正式检索。用户确认暂无 CJJ/T 289-2018 授权全文，具体技术条款待取得合法资料后人工审核。

## 来源登记与 JTG 5130-2026

- `SRC-JTG-5130-2026-NOTICE` 登记交通运输部公告链接；父代理已核对 `JTG 5130-2026` 名称、2026-09-01 施行及替代 JTG H12-2015，但它是公路规范，不应用于当前地铁目标。
- 该来源状态为 `pending_human_verification` / `pending_permission`，`formal_clause_use: false`，`clauses: []`，不允许全文上传或正式检索。
- 只有在人工确认版次、工程类型适用性、条款定位与文本、存储/检索/引用许可后，才可逐条登记条款；评估按评估基准日期选版，不按 Unity 仿真天数。父代理已从官方公告核对 JTG 名称和施行日期，但它不属于当前已明确的地铁主线。

## 成对现场数据申请模板

`field_data_request.template.json` 用于向养护单位、检测机构或合作方申请同一病害两期记录：

- 申请级：授权范围、授权人角色、图片共享与外部模型上传许可、留存/删除约定、去标识确认。
- 每条成对记录：匿名隧道/区段、部件或墙面、相对里程坐标、病害别名与类别；基准期和复查期分别记录日期、观测方法、覆盖、图像引用、带单位/误差/方法的测量值、标定或方法版本、有效性说明、复核依据。
- 期间信息：是否维修及维修记录引用、其他干预；成对复核：是否确认同一病害、可比性说明、复核角色与依据、不确定性说明。
- 未知值一律留 `null`，不得用 0 或猜测填充；模板 `pairs` 为空，不包含伪造现场记录。只有现象而无验证依据时不得写确定成因。

## 原型/规则集成草案

种子结构可用 JSON Schema 校验：顶层 `schema_version`、`seed_kind`、`usage_policy`、`source_attribution`、`chains[]`；每条链以 `chain_id` 和 `source_ids` 追溯，`reference_only/non_engineering` 恒为 `true`，`intervention_reference.not_auto_recommended` 恒为 `true`。规则或报告侧集成时应拒绝任何级 `thresholds/threshold/rating` 字段，并在输出中保留 `source_id` 引用；FMEA、法规候选和正式条款分开，未经人工审核及许可确认的条款不得进入正式检索。
