# 数字人语音汇报

## 试听

Windows 安装 64 位 Python 3.12 和中文桌面语音后，双击仓库根目录 Start-Patrol.cmd，选择 5。在浏览器中点播放。样例使用 assessment/examples/snapshot_crack_gap.json，调用本地研判规则，不需要巡检照片、Unity、模型密钥或车载网络。

也可在仓库根目录执行 `./tools/Preview-Assessment.ps1`，生成的页面、音频、报告和讲稿都在 LocalData/VoicePreview。index.html 内嵌语音和讲解员图集，离线打开即可试听。演示使用模拟数据，不能据此判断现场病害趋势。

## Unity 接入

1. 运行 Unity 6000.7.1f1 的巡检演示，进入“档案双日对比(B)”。选择已有识别观测的档案和两个日期，点击“查询”。
2. 保持“自动语音汇报”开启，点击“生成研判”。当前选择对应的报告成功返回后，自动播报一次。点击“停止播报”可中断，点击“语音播报”可重播。关闭自动汇报后仍可手动播放。
3. 切换档案、修改日期、重新查询或离开对比面板，旧语音会停止。批量验收静默。语音加载失败时文字结果仍可查看。
4. 本地规则决定研判结论。可选模型只对既有建议排序。语音使用当前报告的摘要、缺证原因和首条可读的建议，保留“不判趋势”等限制，不朗读错误消息、文件路径、模型名称或接口配置。巡检时的 C08 事件仍走原来的独立通道。

## 实现和检查

- Assets/Inspection/AssessmentSpeech.cs 整理讲稿并调用 tools/assessment_voice.ps1。Windows PowerShell 5.1 使用 System.Speech 合成中文单声道 PCM，语音合成不联网。脚本需要可用的 Windows 中文桌面语音和脚本运行权限。
- Assets/Inspection/AssessmentPresenter.cs 负责 Unity 播放和动画。口型取决于当前语音的音量，按四档开合，不做逐音素对齐。Assets/Resources/AssessmentPresenter.png 为原创巡检讲解员，首行睁眼、次行闭眼，列从左到右为四种嘴形。矢量源文件位于 tools/avatar/presenter.svg。替换资源时保持 4×2 布局和资源名。重新渲染 SVG 需要 Node.js、playwright-core 和 Edge，运行 `node tools/avatar/render.cjs`。正常播放无需 Node.js。
- `powershell.exe -NoProfile -File ./Tests/Inspection/CheckVoice.ps1` 检查中文语音、单位、证据限制、错误静默、PCM 及口型数据。执行 `python -B -m unittest discover -s assessment/tests -t . -q` 回归研判模块。
- 浏览器预览与 Unity 共用 C# 讲稿、语音脚本和嘴形计算。浏览器试听不验证 Unity 的音频设备、界面层级或生命周期，需在编辑器中另测。
