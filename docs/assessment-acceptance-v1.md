# 研判 V1 验收｜已保存仿真档案

## 验收口径

验证公开入口 `assessment.cli` 能从已有巡检档案产生可追溯报告，在证据不全时正确降级，且不改输入。预期结果按档案中的记录值与研判规则事先确定；不要求缺证据的输入返回 `complete`。测试样本是仿真巡检产物，不是现场工程数据。默认模型预设关闭，不计入模型服务、Unity 界面或现场安全等级验收。

## 已保存档案：3/3 通过

使用 `JointV2` 实验 `60e760d3bbaa4ead9036338b440cf6bd`，仿真日期 2026-01-02 / 2026-01-03。

| 用例 | 验收门槛 | 实测 |
|---|---|---|
| 裂缝 A（档案 `A-d13123b6d4eb497baeb449ba5ee0b862`） | 1618.1 → 2124.9 mm，保留 +506.8 mm 原始差值；部分覆盖且无标定，不输出趋势 | `partial`，`raw_only_not_comparable`，趋势 `null` |
| 裂缝 B（`A-597ce22bf9f941ad9893787cb18bf24c`） | 284.6 → 391.5 mm，保留 +106.9 mm 原始差值；不串入另一条裂缝 | 两条观测都归本档案；`partial`，`raw_only_not_comparable`，趋势 `null` |
| 渗漏（`A-7fb412b9063d44ac908cd87442c873e6`） | 只有后一日有记录；面积、差值都保持 `null`；虽有已完成任务，前一日未检出仍未经覆盖与识别有效性证实 | `partial`，`insufficient_measurements`；前一日 `not_detected_unverified` |

三个案例均验证了原图引用可定位、复查建议与参考出处可取、模型关闭、未输出候选成因。分别首次生成和复跑，共六次 CLI 调用成功；复跑命中缓存，报告 SHA-256 相同；验收覆盖的 19 份档案/照片/任务输入前后路径及哈希逐项一致。

实测记录：`LocalData/AssessmentAcceptance/run-20261229-232002/archive_acceptance.json`（同目录有每次原始 stdout、报告和输入快照）。`LocalData/` 不入 Git。

## 合成对照：13 项测试、23 个子用例通过

通过同一生产 CLI 运行临时合成快照。合成值及容差仅用于验证规则，不是现场标定依据。

| 对照 | 实测结果 |
|---|---|
| 裂缝增长 vs 部分覆盖 | 完整覆盖、已标定夹具：1000 → 1012 mm 判长度增长，宽度稳定；只改覆盖为部分时保留 +12 mm，但不判趋势。 |
| 渗漏面积 | 已标定夹具中 250 → 290 cm² 判面积增长，不套用裂缝长度规则；部分覆盖时不判趋势。 |
| 未检出 vs 缺证据 | 任务完成、覆盖确认、检测有效时才记作未检出，不等同修复；覆盖或检测未确认时不作同样结论。 |
| 缺测量和关联冲突 | 尺寸缺失保留 `null`；墙侧、位置、类别或相机冲突以及多匹配时暂停比较，不任挑一对计算。 |
| 真值隔离与复跑 | 仿真真值和样本来源伪装被拒绝，无报告写出；相同快照复跑报告不变，修改快照生成新报告。 |

说明：完整覆盖但未标定、未配置容差或未标为测试夹具时，部分报告可能保留 `comparable=true`，但 `trend=null`，状态为 `raw_only_unconfigured`。判趋势必须看状态与 `trend`，不能只看 `comparable`。这是字段解读注意项，不是已验证的趋势误判。

复跑：`python -m pytest assessment/tests/test_acceptance_v1.py -q`（本次约 116 秒）。

## 既有回归

Python 既有研判测试：127 项，126 通过，1 项可选 LightRAG 集成跳过，0 失败。本轮未启用外部模型，也未做新的 Unity 界面操作或工程现场校准；以上证明的是离线规则研判链路在已验样本上的行为，不是泛化准确率或安全等级认证。

## 复跑示例（PowerShell，工程根目录）

```powershell
python -m assessment.cli --archive-store 'LocalData/验证记录/JointV2/Inspection' --tasks-dir 'LocalData/验证记录/JointV2/tasks' --experiment '60e760d3bbaa4ead9036338b440cf6bd' --archive 'A-d13123b6d4eb497baeb449ba5ee0b862' --baseline-day '2026-01-02' --review-day '2026-01-03' --out 'LocalData/AssessmentAcceptance/replay'
python -m unittest discover -s assessment/tests -t . -q
```
