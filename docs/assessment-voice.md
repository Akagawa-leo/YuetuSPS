# 数字人语音汇报

## 在 Windows 试听

双击仓库根目录的 [Start-Patrol.cmd](../Start-Patrol.cmd)，首次联网选择 **6** 安装自然音色并试听，以后选择 **5** 离线生成试听页。在浏览器中点击播放，可以暂停、拖动进度条、切换语速或重播。需要 64 位 Python 3.10 或更高版本和 Windows PowerShell 5.1。播放无需启动 Unity、连接实车或配置模型密钥。

默认使用**温和**女声。每个完整句子一次合成，数字和单位连读。温和版沿用原来的音色，节奏和语调参考了沉稳版。合成时只缩短短语内部过长的静音，保留标点附近的停顿，最后再加入句间换气时间。复核提醒和趋势限制后会多停一会儿。两种音色共用同一份研判结果。Unity 中点击「音色 · 温和」或「音色 · 沉稳」可切换。播放中切换会中止旧音频并从头朗读，暂停状态下切换后可点「语音播报」。

选项 6 在项目的 `.venv` 中安装 NumPy、ONNX Runtime，并从 [sherpa-onnx 的 Kokoro v1.1 中文模型发布页](https://k2-fsa.github.io/sherpa/onnx/tts/pretrained_models/kokoro.html) 下载约 147 MB 的压缩包。安装脚本校验 SHA256 后，提取需要的权重、词典和许可证到 `LocalData/AssessmentVoice`。两种音色对应[说话人列表](https://k2-fsa.github.io/sherpa/onnx/tts/all/Chinese-English/kokoro-multi-lang-v1_1.html)中的 zf_032 和 zf_083。安装后合成只使用本机 CPU，研判文字和声音不会发往外部服务。语音权重不随 Git 同步。

已有同一版本模型压缩包和依赖时，可执行 `powershell.exe -NoProfile -File ./tools/Install-AssessmentVoice.ps1 -Archive "D:\资料\kokoro-int8-multi-lang-v1_1.tar.bz2"` 离线安装。在终端执行下列任一命令可以单独试听，命令会覆盖样例页面及音频。

```powershell
powershell.exe -NoProfile -File ./tools/Preview-Assessment.ps1 -Voice warm
powershell.exe -NoProfile -File ./tools/Preview-Assessment.ps1 -Voice steady
powershell.exe -NoProfile -File ./tools/Preview-Assessment.ps1 -Voice warm -Snapshot ./assessment/examples/snapshot_not_detected_and_review.json
```

加上 `-Snapshot` 可以用其他巡检快照试听。输入采用 [研判样例](../assessment/examples/README.md) 的 JSON 格式，预览会根据观测类别选择裂缝或渗漏讲稿。实际研判和预览都按当次报告重新合成。新术语、多音字和很长的句子仍可能影响听感。

启动前设置环境变量 `YUETU_VOICE` 可指定初始音色，支持 `warm`、`steady` 或 `system`。模型缺失、遇到词典外字符、合成失败或超过 30 秒时，程序会尝试用 Windows 中文桌面语音朗读完整讲稿。预览命令的 `Voice` 行显示本次实际使用的声音。两种引擎都不可用时，Unity 仍显示文字报告。

也可以执行 `powershell.exe -NoProfile -File ./tools/Preview-Assessment.ps1`，再打开 `LocalData/VoicePreview/index.html`。样例由本地研判规则读取 [模拟裂缝观测](../assessment/examples/snapshot_crack_gap.json) 生成。页面、音频、讲稿及样例报告保留在 `LocalData/VoicePreview`。样例中的两次观测覆盖范围不同，讲解员会说明原始差值不能用来判断趋势。

## 在 Unity 中播报当前报告

1. 在 Unity 6000.7.1f1 中运行巡检演示，进入“档案双日对比(B)”。选择检测识别来源的档案和两个日期，点击“查询”。
2. 开启“自动语音汇报”，点击“生成研判”。报告成功返回后，讲解员自动播报一次。点击“停止播报”可中断，点击“语音播报”可重播。关闭自动汇报后仍可手动播放。
3. 点击“浏览器 3D 汇报”，再在打开的页面点击播放。此操作会停止 Unity 当前播报。浏览器使用同一份讲稿和音频，之后可独立控制。页面保存在 `LocalData/VoicePreview/current.html`，下次打开其他档案的 3D 汇报时会覆盖此文件。已打开的标签页仍保留原汇报，使用完请关闭。
4. 切换档案、修改日期、重新查询或离开面板时，Unity 停止旧播报并取消尚未完成的合成。批量验收静默。语音不可用时仍可查看文字报告。

本地规则决定结论，可选模型只对既有建议排序。讲稿使用报告摘要、缺证原因和首条可读建议，保留“不判趋势”等限制。巡检过程中的 C08 事件仍走原有通道。启用系统混音采集时，播放声音可能进入声学输入，请在演示前检查音源。

## 随仓库提供的巡检员资源

拉取分支后可直接使用地铁巡检员小优，无需源 ZIP、Node.js、GPU 服务或原教学项目。使用 Edge 或 Chrome 打开试听页。请保留项目目录结构，单独传输 HTML 会缺少实时 3D 渲染脚本。

- [runtime/xiaoyou.js](../tools/avatar/runtime/xiaoyou.js) 内含完整的 VRM 模型、动作库、渲染器和依赖。浏览器在本地使用 WebGL 2 驱动模型、点头、眨眼和口型。
- [runtime/xiaoyou-patrol.png](../tools/avatar/runtime/xiaoyou-patrol.png) 是 1280×640 巡检员图集，包含四档嘴形和睁眼、闭眼两种状态。Unity 面板和缺少 WebGL 的浏览器使用这张图集。图集也不可用时仍可查看文字和播放语音。
- 本机已有 `LocalData/AssessmentAvatar` 中的同名资源时优先使用本机文件。生成的报告、旁白和车端配置仍留在 `LocalData`，不会随代码提交。
- 小优来自团队提供的 YouJiaoXue-Team 的 `feature-digital-human` 分支，VRM 名称为 5，版本为 2，作者为 **2b**。保留原模型元数据及[第三方组件声明](../tools/avatar/runtime/NOTICE.txt)。

## 可选的本机重新导入

只有重新构建本机资源时才需要本节。源包和团队离线包都可用于下列导入命令。导入依赖 Node.js、Edge 和 playwright-core。第一条命令只在缺少 playwright-core 时需要。将示例路径替换为实际 ZIP 路径。

```powershell
npm.cmd install --prefix ./LocalData/AssessmentAvatar --no-save --ignore-scripts playwright-core
python -B ./tools/avatar/import_xiaoyou.py "D:\资料\YouJiaoXue-Team-feature-digital-human.zip"
powershell.exe -NoProfile -File ./tools/Preview-Assessment.ps1
```

- 导入器只读取 `xiaoyou-course` 内的 VRM、动作库、渲染器和必要的 Three.js 模块，核对已检查版本的文件摘要。其他分支和未知版本会被拒绝。请勿跳过校验。导入不需要部署 GPU 服务、运行 Android 应用或连接原项目后端。
- 本机重新导入会将 `xiaoyou.js` 和 `xiaoyou-patrol.png` 写入 `LocalData/AssessmentAvatar`，不会覆盖仓库自带的文件。

## 更新巡检员图集

巡检工装适用于小优的半身汇报视角。[工装脚本](../tools/avatar/patrol-uniform.js) 将头灯、安全帽和耳麦挂在头部骨骼上，工装、反光背心、胸牌和对讲机跟随上身。原始 VRM 文件保持不变。

在仓库根目录运行 `node tools/avatar/render_xiaoyou.cjs` 即可用本机或仓库自带的模型生成巡检员图集。需要 Edge 和 playwright-core，无需再次解压。重开 Unity 对比面板并重新生成研判，或从启动菜单选 5 更新试听页。此前已打开的浏览器页面需要刷新。

## 验证

| 检查 | 命令 |
|---|---|
| 中文语音、单位、覆盖限制、异常静默、PCM 和口型 | `powershell.exe -NoProfile -File ./Tests/Inspection/CheckVoice.ps1` |
| 温和版连读、复核提醒分句、静音长度和发音保留 | `.\.venv\Scripts\python.exe -B -m unittest discover -s Tests/Inspection -p test_assessment_voice.py` |
| 生成试听页后，验证离线播放、嘴形、拖动、变速、重播和 WebGL 降级，需要 Edge 和 playwright-core | `node ./Tests/Inspection/check_avatar.cjs` |
| 研判回归 | `python -B -m unittest discover -s assessment/tests -t . -q` |

在 Unity 编辑器内还应分别生成裂缝和渗漏报告，检查只自动播报一次、停止和重播有效、切换档案时没有旧语音、双日照片和报告仍可滚动查看。浏览器与编辑器共用 C# 讲稿、语音和口型计算，浏览器测试无法验证编辑器音频设备和面板布局。
