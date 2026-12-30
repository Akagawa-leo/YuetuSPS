# 交接｜V1.1 视频生成器与小优数字人能力（2026-12-30）

**本窗口工作已结束，无正在运行的任务。新窗口先读本文，再按需读 `docs/video-v11-handoff.md`、`docs/video-avatar-integration.md`。不要把本文当新待办清单。**

## 1. 当前目标和边界

- 用户要的是**把能力写进正式视频生成器**，不是针对某支视频做一次性成片。
- 视频三段逻辑已确认：**总体分析卡片 → 带日期的两期原图（必要时立体示意）→ 条件风险卡片**，重点短时高亮。
- 数字人接入是**通用可选功能**，已按 `docs/avatar-video-generation-handoff.md` 接入。**本轮不生成完整数字人成片，不启动旁白改写或新 TTS**。13.7 秒片只是能力冒烟。
- 研判规则不改，不能把不可比差值剪成增长、缺测剪成消失、条件性风险剪成预测/概率/安全结论。
- **后台制作硬约束**：不抢焦点、不 `SetForegroundWindow`/Restore/点击/注入输入、不录用户桌面、不关闭用户 Unity。需要录制只能用隔离环境。本轮后期全部后台完成。
- 不 commit/push，不上传模型、档案、隐私、成片；`LocalData/` 和未提交文件不能靠 Git 恢复。

## 2. 先看什么

| 产物 | 路径 / 说明 |
|---|---|
| 72 秒已认可风格小样 | `LocalData/Video/V11-ThreePart-20261230-150221/V11-ThreePart-sample.mp4`，单档案三卡片段，中段含 5 秒独立仿真示意 |
| 小样带高亮版 | 同目录 `V11-ThreePart-sample-marked.mp4`，一次性 `mark_sample.py` 输出，不改原音轨/原片，不是正式生成器 |
| **正式生成器实际成片（无数字人）** | `LocalData/Video/V11-Generated-20261230-160647/JOB-5c25294abb4c26ed3316/inspection_report.mp4`，98.0 秒、1920×1080、30fps、离线中文旁白，结构：总体卡→两期原图/差值高亮→3 张风险卡 |
| **数字人接入真实冒烟** | `LocalData/Video/AvatarIntegrationSmoke-20261230-161500/inspection_report.mp4`，13.7 秒、411 帧；左侧证据卡缩小、右侧 300×300 小优，同一 WAV 校验通过。**不是交付成片** |
| 历史实机片（保留，不是当前风格） | `D:\UnityProjects\YuetuSPS-IsolatedRealUI-20261230-1125\output\RealUIWalkthrough_Isolated_1080p_final.mp4`，3:48.7，脚本驱动隔离 Player，不是人工点击 |
| 已弃用的三维补拍实验（用户说效果不好，只备份不采用） | `D:\UnityProjects\YuetuSPS-UI-Video-Review\LocalData\VideoVersionBackups\Unity-PL1-preserved-20261230-110343\Unity-PL1-experimental-version.zip` |

## 3. 已改的正式生成器

均位于 `D:\UnityProjects\YuetuSPS-Assessment-Dev\inspection_video\`（整个目录当前未被 Git 跟踪，改动本地保存）：

| 文件 | 改动 |
|---|---|
| `handoff.py` | 读取 V1.1 `overall_analysis` / `future_risk`，生成有原文出处的报告卡片；旧报告仍按旧流程。 |
| `planner.py` | 新 `v11_three_part` 模式：总体 → detail → 各风险分支；旁白简洁，完整表格/边界留在卡片；不混入 P2。 |
| `llm_planner.py` | V1.1 三段模式不交给可选模型重排。 |
| `render.py` | 新卡片样式、重点高亮框（差值永远连同“不可比、不判趋势”）；可选数字人层，左侧卡片 1536×864，右侧小优。 |
| `avatar.py` | 新增 `LocalAlphaAvatarRenderer`：配置外部 WAV→alpha PNG 渲染器；逐帧检查尺寸/帧数/真实 alpha，检查 WAV hash 不变，拒绝存在目录；旧 GPU `DisabledAvatar` 未启用。 |
| `jobs.py`、`cli.py` | `--avatar-renderer-config` 显式启用；不传保留无人流程；配置后失败硬报错、不覆盖旧任务；结果记录 avatar 帧哈希与 WAV hash。 |
| `tests/test_video.py`、`tests/test_avatar_integration.py` | 回归 **26 项通过**（含 V1.1 三段与数字人适配）。 |

**文档**：`docs/video-v11-handoff.md`（生成器/复跑/限制）、`docs/video-avatar-integration.md`（数字人功能/命令/边界）、`docs/project-handoff-current.md`（总交接，已更新到本轮状态）。`docs/avatar-config-handoff.md` 是较早“缺模型 ZIP”的记录，**已过时，不要照它找 ZIP**。

## 4. 复跑入口

### V1.1 无数字人

```bash
cd /mnt/d/UnityProjects/YuetuSPS-Assessment-Dev
python3 -m inspection_video render \
  --report LocalData/Video/V11-ThreePart-20261230-150221/report/60e760d3bbaa4ead9036338b440cf6bd/AS-d9057a64a1a531fe8ba3ebb7/result.json \
  --asset-root 'LocalData/验证记录/JointV2/Inspection/exp-60e760d3bbaa4ead9036338b440cf6bd' \
  --out LocalData/Video/V11-Run-<new> --duration 90 --speech system --planner deterministic
```

### 启用小优（可选）

在上一命令末尾加：

```bash
--avatar-renderer-config /mnt/d/UnityProjects/YuetuSPS-Assessment-Voice-Review/LocalData/AvatarVideoReview/generation/renderer.xiaoyou.json
```

`--out` 给全新目录。数字人要求有声旁白；静音会硬失败。当前数字人布局仅支持 1920×1080。渲染器路径在本机 Voice-Review，脚本参数契约见 `.../AvatarVideoReview/generation/AVATAR_RENDERER_INTERFACE.md`。

## 5. 小优与素材现状

- GitHub 分支已核对：`zzh/assessment-voice` 当前本地独立目录 `D:\UnityProjects\YuetuSPS-Assessment-Voice-Review` 已到 `c730afd`，**自带完整小优 runtime 模型/图集，不再需要队友模型 ZIP**。主工程未合并。
- 可用透明渲染器：`LocalData/AvatarVideoReview/alpha-renderer/render-alpha.cjs`；配置 `generation/renderer.xiaoyou.json`。Node/playwright 离线可用，不需要 GPU 服务/API 密钥。
- 验收旧片 `generation/runs/preview-s3-xiaoyou/V11-S3-generation-xiaoyou.mp4` 仅接入验证，旁白旧版曾被用户否定，不能当正式成片。
- 模型来源/第三方声明在 Voice-Review `tools/avatar/runtime/NOTICE.txt`；公开分发授权未核实，模型和图集不上传 Git。
- 备用独立仿真立体片：`LocalData/VideoBin/ThreeDayReplayCrack-Illustrative/ThreeDayReplayCrack-Illustrative.mp4`（5 秒、720p、24fps、无音）。**只能标“独立仿真示意、非历史重现、非变化证据”，不能用于长度/趋势证据；PL1 较暗片不采用。**

## 6. 已知限制 / 不要误认

1. **主生成器实际 98 秒成片没有自动插入三维示意**，因为标准 V1.1 单档案运行没配动态候选；小样里的 5 秒示意是手写分镜素材。若以后要自动嵌入立体段，应单独增加明确可选的示意段并验证，不要假装已经完成。
2. 自动生成器的 `duration` 是策划目标，不是硬裁切；实跑 98 秒 > 默认 90，内容完整优先。
3. 自动生成器正式片和数字人冒烟均无数字人/有数字人按参数分支；旧无数字人流程保留。26 项测试为本地生成器测试；Unity 侧展示未实屏验收，不把它们写成整机验收。
4. V1.1 口径：每次报告只针对所选档案/两日记录，不代表全线/现场安全；`future_risk` 是 `conditional_unverified` 分支，不提供概率、预测或安全等级。两条裂缝 `+506.8 mm`、`+106.9 mm` 仅原始差值，不可比，不判趋势。
5. V1.1 纯基线是隔离提交 `a6f0454`；当前工作区混有 P2 草稿，不能拿工作区混版当 V1.1 输出。报告生成时用了 `git archive a6f0454` 到独立目录。
6. 旧实机片、卡片旧长版、旧 `inspection_video` 版本均保留为历史内容；不要覆盖，也不要把不同风格混为“终片已验收”。

## 7. 用户最新明确边界

> “我不是针对某个视频生成数字人，我是想把功能加进去，真正生成视频不是这一步要考虑的。”

所以**无必须继续的工作**。未来用户如果要做某支成片，再按其目标确认讲稿、旁白、素材；不要自动启动数字人完整片或 TTS，不要重新问模型 ZIP。若用户要继续改能力，优先读两份专项交接与 26 项测试，再用全新输出目录验证；后台约束始终有效。
