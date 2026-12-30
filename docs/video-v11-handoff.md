# 视频生成器 V1.1 三段编排交接

## 已落地

视频侧现在读取 V1.1 报告新增字段；不改 `assessment` 规则或报告结论。

| 阶段 | 实现 | 行为 |
|---|---|---|
| 报告交接 | `inspection_video/handoff.py` | 读取 `overall_analysis` 与 `future_risk`，生成有来源的报告卡片文本和条件分支；旧 schema 保持原流程。 |
| 分镜 | `inspection_video/planner.py` | `v11_three_part` 顺序：总体卡片 → 含两期原图与差值边界的 detail → 每支条件风险一张卡片。总体旁白读摘要和首条优先补查；风险卡逐支读分支条件；完整表格、信号、复查和转复核动作留在画面。 |
| 确定性 | `inspection_video/llm_planner.py` | V1.1 三段模式不交给可选模型重新排序。 |
| 渲染 | `inspection_video/render.py` | 新卡片样式与短时高亮框；差值高亮只圈完整原句（含“不可比，不判趋势”）。强调时间按段落比例，不绑定小样像素。 |
| 回归 | `inspection_video/tests/test_video.py` | 新增纯 V1.1 三段顺序、原文卡片和边界标签测试。当前 20 项通过。 |

`future_risk` 是条件分支，不是预测。中间的三维示意仍为**可选素材**：当前标准运行不自动取用与档案无关的示意片；已拒绝的 PL1 不进入生成器。需要时用既有 `--candidates` 提供标注齐全的示意素材，不将其当作观测原图或变化证据。

## 实际验证产物

- **正式生成器端到端成片**（98.0 秒、1920×1080、30fps、离线中文旁白，无数字人）：`LocalData/Video/V11-Generated-20261230-160647/JOB-5c25294abb4c26ed3316/inspection_report.mp4`
  - 用纯 `a6f0454` 生成的 JointV2 裂缝 A 报告，真实两期模拟巡检原图。
  - 高亮：总体段优先补查；具体段 `+506.8 mm` 整句；风险卡触发条件与转复核条件。
  - 本次无候选动态素材，所以中间段只有两期原图，没有三维示意；无音乐、未改原旁白或研判规则。
- **已确认风格的小样**：`LocalData/Video/V11-ThreePart-20261230-150221/V11-ThreePart-sample.mp4`（72 秒，保留）。
- **小样加标记版**：同目录 `V11-ThreePart-sample-marked.mp4`，由一次性 `mark_sample.py` 生成；保留原音轨、不覆盖原片。不属于正式生成器。

## 复跑

```bash
python3 -m inspection_video render \
  --report LocalData/Video/V11-ThreePart-20261230-150221/report/60e760d3bbaa4ead9036338b440cf6bd/AS-d9057a64a1a531fe8ba3ebb7/result.json \
  --asset-root 'LocalData/验证记录/JointV2/Inspection/exp-60e760d3bbaa4ead9036338b440cf6bd' \
  --out LocalData/Video/V11-Run-<new> \
  --duration 90 --speech system --planner deterministic
```

需要新输出目录或新报告目录，不能覆盖旧报告。新 V1.1 报告含三节，会走 `v11_three_part`；旧报告仍走原证据简报。

数字人接入为显式可选层：给 `render` 增加 `--avatar-renderer-config <Voice-Review renderer.xiaoyou.json>`，同一旁白 WAV 驱动透明帧并合成右侧 300×300，未配置则保留无数字人成片；13.7 秒真实冒烟已过。接口、校验、复跑和未完成项见 `docs/video-avatar-integration.md`。
