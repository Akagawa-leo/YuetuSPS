# 视频生成器｜小优数字人接入说明

**状态：数字人作为通用可选能力已写入主工程 `inspection_video/`。任意走该生成器的报告/视频都可显式启用；本轮不生产某支具体成片，也不改写或验收旁白。**

## 现在怎么用

在 `D:\UnityProjects\YuetuSPS-Assessment-Dev` 执行（`--out` 用尚未存在的新输出根目录）：

```bash
python3 -m inspection_video render \
  --report <V1.1 result.json> --asset-root <档案根> \
  --out LocalData/Video/V11-Avatar-<new> --duration 90 --speech system --planner deterministic \
  --avatar-renderer-config /mnt/d/UnityProjects/YuetuSPS-Assessment-Voice-Review/LocalData/AvatarVideoReview/generation/renderer.xiaoyou.json
```

省略 `--avatar-renderer-config` 时完全保留无数字人流程。

## 接入约束

- **同一条音轨**：每段旁白规范化成 48k 双声道 WAV，确定帧数 `ceil(duration×fps)` 并对齐到 `frames/fps`；同一个 WAV 既交给小优渲染器，也进入最终成片音轨，不使用第二条语音。结果在 `evidence_manifest.json` 记录 `wav_sha256`、`frame_sequence_sha256` 和总 `narration_wav_sha256`。
- **显式配置、硬失败**：未配置就不调用；配置后要求脚本可执行、成功退出、帧数完全相等、每帧尺寸正确、真实透明通道（至少透明和可见像素）、WAV 未被改动。缺失/模型错误/缺帧直接导致任务失败，不静默退回无人成片，也不伪造完成状态。需要 `--speech system` 等有声旁白；静音占位不驱动数字人。
- **布局**：仅支持 1920×1080。左侧卡缩至 1536×864（x=24,y=108），右侧 320 px 留给 300×300 小优透明帧（x=1586,y=250）；保留原高亮、警示与证据。人物不遮病害。
- **不覆盖**：配置数字人后，相同输出目录若已存在本次任务路径会拒绝覆盖；保留旧版和无数字人片。
- **模型和隐私**：配置指向本机 Voice-Review 的 `alpha-renderer/render-alpha.cjs`；渲染出的模型帧和 manifest 仅存本地 `LocalData`。不联网、不调用 GPU 服务，不上传模型或成片中的人脸素材。模型分发授权边界仍见 `avatar-video-generation-handoff.md`。
- **范围**：这不是旧片后期叠人物，也没有接旧 GPU `AvatarProvider`；旧 provider 保持禁用。中间三维示意仍是可选，当前标准 V1.1 单档案运行没自动加示意。

## 验证记录

- 回归测试 **26 项通过**。新增覆盖：外部 WAV 透传与哈希、透明帧校验、拒绝覆盖、非 RGBA 失败、缺帧失败、渲染器失败和改 WAV 失败、job 创建与回传、旧无数字人路径不变。
- 真实小优冒烟片：`LocalData/Video/AvatarIntegrationSmoke-20261230-161500/inspection_report.mp4`，1920×1080、13.7 秒、411 帧、单一 AAC 48k 双声道；仅取正式 V1.1 片 S002 段重渲染，用于验证接入，不是完整成片。
  - `evidence_manifest.json` 中 `avatar_status=connected_local_alpha`；最终 `narration_wav_sha256` 与该段小优 `wav_sha256` 相同（`a96b7e6dbd79b5a7d6a950f1a3f2eeb136efaaeacc345169c721490a8e78aaa0`）。
  - 目视抽帧：两期原图、差值高亮和小优均可见，右侧人物不遮挡左侧证据。
- **完整数字人示例**（用户另行要求生成）：`LocalData/Video/V11-Avatar-Demo-20261230-165925/JOB-5a2951ada0d52ed3bb25/inspection_report.mp4`，98.03 秒、1920×1080、30fps、2941 帧、单一 AAC 48k 双声道；5 段均由同一条规范化 WAV 驱动真实小优（`is_mock=false`），`avatar_status=connected_local_alpha`；从同一 V1.1 单档案报告经正式生成器产出，抽帧确认右侧人物不遮原图与高亮。它仍是单档案功能示例，不是多档案终片验收。

## 能力边界（不属于本次功能接入待办）

- 代码不绑定某份报告、某段样片或某个成片；小优配置路径、报告与输出目录都由调用参数传入。其他外部 WAV→透明帧渲染器只要满足同接口，也可通过配置替换。
- 13.7 秒视频只是接入冒烟证据，不是要交付的成片。本轮接入完成后不自动制作完整片，不启动旁白改写或新 TTS。
- 当前布局限制为 1920×1080 右侧人物栏；其他分辨率尚未实现。模型公开分发范围单独由项目负责人核对。
- 未来实际使用该功能生成视频时，应按既有规则保持同一音轨驱动、硬失败、不覆盖原输出。
