# 小优巡检研判视频

## 首次使用

1. 在 Windows 上运行 [Start-Patrol.cmd](../Start-Patrol.cmd)，选择 4 配置巡检环境。已有旧环境也需要补装 Pillow 和 imageio-ffmpeg。安装前若已有 Node.js 和 npm，配置脚本会一并安装本地 playwright-core。完整 3D 形象使用本地 Edge 和仓库中的巡检员工装模型。缺少浏览器环境时使用同一形象的口型图集。
2. 建议选择 6 安装温和版中文语音。缺少自然音色时会自动改用 Windows 中文桌面语音。两种方式均不可用时，界面提示生成失败。安装说明见[数字人语音](assessment-voice.md)。
3. 进入联合巡检演示，启动并完成一次往返。任务文件保存成功即排队。中途停车、恢复、单独拍照或折返均不会提前生成。Unity 批量验收模式跳过自动生成。
4. 打开「研判视频」或「历史档案」。可以在上一趟和下一趟之间切换，查看进度、重试失败任务、播放或更新。点击「播放视频」打开本地页面，在章节列表跳转，展开下方病害档案可逐期查看原图。

渲染在独立进程中串行进行，巡检面板可继续使用。生成过程中请保留观测目录和原始照片。每趟成片时长 3–5 分钟，生成所需时间另计，取决于设备性能。无需启动实车、连接外部语音服务或提供模型密钥。

## 研判口径

- 本次范围由任务编号和实验编号确定。已建档裂缝、渗水及其他病害按档案去重。同一天的另一次往返单独统计。待确认归属的观测单列，空白任务提示核对覆盖范围。
- 读取巡检目录下的 `tasks` 和 `Inspection/exp-<实验编号>/obs-<观测编号>`。每张图都来自该观测的 `photo.png`。缺图、缺测、部分覆盖和某趟没有关联记录均保留原状。当前统一巡检采集的主要测值为裂缝可见长度，裂缝宽度和渗水面积需要档案中确有记录才能展示。
- 有历史记录时按已有研判模块生成双日规则报告。对照期取该档案最近的历史观测日。若存在同一输入且校验通过的正式 AI 审查结果，读取其发布版。自动合成不向外部发送照片或调用云端模型。未通过的建议不会用作正式结论。
- “测值增加”按有比较条件的主指标统计，裂缝优先取可见长度，缺失时可用宽度，渗水取面积。它只说明记录值的差异。“确认恶化”仅统计本趟有人工复核依据的点位，未提供有效意见时显示“待核”。页面同时标明已复核数。
- 视频优先详细讲解最多两处重点病害，优先已确认恶化、有图和测值增加的档案，并尽量兼顾裂缝与渗水。按日期展示历史照片和测值。时间线过密时保留首尾，画面明确标出抽帧数量。完整记录仍可在页面查阅。照片之间没有补造中间状态。
- 小优直接播报巡检结果、变化和处理建议。统计口径留在回放页供查阅。温和音色按短语组织读音，整句合成，数字和单位连读，句末保留换气。短稿优先为照片和时间线留出阅读时间，保持正常语速。
- 字幕、画面切换和数字人口型按最终音轨定时。口型按声音强弱和频谱近似驱动。现场处置需由专业人员确认。

## 补充人工复核

首次自动出片无需复核文件。收到复核意见后，可把 UTF-8 JSON 放到**巡检记录根目录**下的 `patrol_reviews/<任务编号>.json`，再在历史档案中点击「更新视频」。请使用当前任务的档案、观测和实验编号，具体编号可查回放页或 `evidence.json`。示例使用虚构编号。

```json
{
  "experiment": "demo",
  "task_id": "Tdemo",
  "reviewer": "示例复核人",
  "items": [
    {
      "archive_id": "A-demo",
      "observation_id": "obs-demo",
      "decision": "worsened",
      "basis": "示例，请填写实际复核依据"
    }
  ]
}
```

每个档案最多一项。`worsened` 表示复核确认恶化，`not_worsened` 表示复核未恶化。可只填已复核的档案。文件含重复项、缺少依据或编号不符时，忽略整份复核并在资料核对提示中说明。程序核对关联关系和格式，复核人身份和意见真实性由团队核实。

## 输出与手动重跑

默认输出在 `LocalData/PatrolVideos/<任务编号>/`。直接分享 `inspection_report.mp4` 即可播放。回放页 `index.html` 需要同目录视频，档案区按本机绝对路径引用原图。移动原始档案后需要从新路径重新生成。

| 文件 | 内容 |
| --- | --- |
| `status.json` | 排队、进度、完成或失败原因 |
| `evidence.json`、`reports/` | 任务统计、照片路径和散列、逐档研判结果 |
| `storyboard.json`、`narration.wav` | 分镜、播报稿、字幕时间和最终旁白 |
| `manifest.json` | 成片时长、照片和口型统计、音色、异常及降级说明 |

从项目根目录运行以下 PowerShell 命令可为已有任务补生成。将根目录改成相应巡检模式实际使用的目录，命令选择最近一次已完成任务。30 天动态模式通常使用 `LocalData/30天动态联合记录`，随机模式使用 `LocalData/随机巡检/<实验键>`。

```powershell
$root = 'LocalData/联合感知记录'
$task = Get-ChildItem -LiteralPath "$root/tasks" -Filter 'T*.json' -File |
    Sort-Object LastWriteTimeUtc -Descending | Select-Object -First 1
if (!$task) { throw '未找到已完成的巡检任务' }
& .\.venv\Scripts\python.exe -B -X utf8 -m inspection_video patrol --root $root --task-id $task.BaseName --out LocalData/PatrolVideos
```

默认沿用 `YUETU_VOICE` 或温和音色。可指定 `--voice warm`、`--voice steady`、`--voice system`。相同输入和音色会复用已验证的成片，重新制作可加 `--force`。自行搭建的模拟数据请加 `--sample`，会在视频、播报稿和页面中标明模拟样例。样片和每趟结果只保存在本机。

## 自检

```powershell
& .\.venv\Scripts\python.exe -B -X utf8 -m unittest discover -s inspection_video/tests -t . -q
& .\.venv\Scripts\python.exe -B -X utf8 -m unittest discover -s assessment/tests -t . -q
powershell.exe -NoProfile -File Tests/Inspection/CheckPatrolVideo.ps1
powershell.exe -NoProfile -File Tests/Inspection/CheckVoice.ps1
$env:YUETU_TEST_AVATAR = '1'
node --test Tests/Inspection/test_avatar_alpha.cjs
```
