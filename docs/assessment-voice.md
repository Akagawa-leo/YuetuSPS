# 数字人语音汇报

## 在 Windows 试听

双击仓库根目录的 [Start-Patrol.cmd](../Start-Patrol.cmd)，选择 **5**，在浏览器中点击播放。可以暂停、拖动进度条、切换语速或重播。需要 64 位 Python 3.10 或更高版本、Windows PowerShell 5.1 和可用的中文桌面语音。播放无需启动 Unity、连接实车或配置模型密钥。

也可以执行 `powershell.exe -NoProfile -File ./tools/Preview-Assessment.ps1`，再打开 `LocalData/VoicePreview/index.html`。样例由本地研判规则读取 [模拟裂缝观测](../assessment/examples/snapshot_crack_gap.json) 生成。页面、音频、讲稿及样例报告保留在 `LocalData/VoicePreview`。样例中的两次观测覆盖范围不同，讲解员会说明原始差值不能用来判断趋势。

## 在 Unity 中播报当前报告

1. 在 Unity 6000.7.1f1 中运行巡检演示，进入“档案双日对比(B)”。选择检测识别来源的档案和两个日期，点击“查询”。
2. 开启“自动语音汇报”，点击“生成研判”。报告成功返回后，讲解员自动播报一次。点击“停止播报”可中断，点击“语音播报”可重播。关闭自动汇报后仍可手动播放。
3. 若本机已导入小优，点击“浏览器 3D 汇报”，再在打开的页面点击播放。此操作会停止 Unity 当前播报。浏览器使用同一份讲稿和音频，之后可独立控制。页面保存在 `LocalData/VoicePreview/current.html`，下次打开其他档案的 3D 汇报时会覆盖此文件。已打开的标签页仍保留原汇报，使用完请关闭。
4. 切换档案、修改日期、重新查询或离开面板时，Unity 停止旧播报并取消尚未完成的合成。批量验收静默。语音不可用时仍可查看文字报告。

本地规则决定结论，可选模型只对既有建议排序。讲稿使用报告摘要、缺证原因和首条可读建议，保留“不判趋势”等限制。巡检过程中的 C08 事件仍走原有通道。启用系统混音采集时，播放声音可能进入声学输入，请在演示前检查音源。

## 导入地铁巡检员小优

系统只显示棕色长发、白色头灯安全帽、深蓝工装和橙色反光背心的地铁巡检员小优。没有可用的巡检员图集时，汇报只显示文字并播放语音。

小优来自 YouJiaoXue-Team 的 `feature-digital-human` 分支，VRM 名称为 5，版本为 2，作者为 **2b**。包内模型元数据声明仅作者可用、要求署名、禁止修改及再分发。原工程也未声明开源许可。团队使用和演示前请向权利人确认授权。请勿把模型、源包、私有渲染脚本、生成图集或内嵌图集的 HTML 加入版本库或对外分发。

获得相应授权后，在仓库根目录用 PowerShell 执行以下命令。导入依赖 Node.js、Edge 和 playwright-core。第一条命令只在缺少 playwright-core 时需要，会从 npm 安装到已忽略的本机目录。将示例路径替换为实际 ZIP 路径。

```powershell
npm.cmd install --prefix ./LocalData/AssessmentAvatar --no-save --ignore-scripts playwright-core
python -B ./tools/avatar/import_xiaoyou.py "D:\资料\YouJiaoXue-Team-feature-digital-human.zip"
powershell.exe -NoProfile -File ./tools/Preview-Assessment.ps1
```

- 导入器只读取 `xiaoyou-course` 内的 VRM、动作库、渲染器和必要的 Three.js 模块，核对已检查版本的文件摘要。其他分支和未知版本会被拒绝。请勿跳过校验。导入不需要部署 GPU 服务、运行 Android 应用或连接原项目后端。
- `LocalData/AssessmentAvatar/xiaoyou.js` 保存本机渲染代码和未改动的模型。浏览器在本地使用 WebGL 2 驱动模型、点头、眨眼和口型。WebGL 不可用时显示随语音变化的图集。生成的页面通过相对路径引用同机脚本，请保持两个目录的相对位置。
- 导入时只生成 `LocalData/AssessmentAvatar/xiaoyou-patrol.png`，这张 1280×640 的透明图集有四档嘴形和睁眼、闭眼两种状态。Unity 面板和无法使用 WebGL 的浏览器共用这张图集，按音量驱动嘴形。正常播放无需 Node.js。

## 更新巡检员图集

巡检工装适用于小优的半身汇报视角。[工装脚本](../tools/avatar/patrol-uniform.js) 将头灯、安全帽和耳麦挂在头部骨骼上，工装、反光背心、胸牌和对讲机跟随上身。原始 VRM 文件保持不变。

本机已有 `xiaoyou.js` 时，在仓库根目录运行 `node tools/avatar/render_xiaoyou.cjs` 即可生成巡检员图集。需要 Edge 和 playwright-core，无需再次解压。重开 Unity 对比面板并重新生成研判，或从启动菜单选 5 更新试听页。此前已打开的浏览器页面需要刷新。

## 验证

| 检查 | 命令 |
|---|---|
| 中文语音、单位、覆盖限制、异常静默、PCM 和口型 | `powershell.exe -NoProfile -File ./Tests/Inspection/CheckVoice.ps1` |
| 生成试听页后，验证离线播放、嘴形、拖动、变速、重播和 WebGL 降级，需要 Edge 和 playwright-core | `node ./Tests/Inspection/check_avatar.cjs` |
| 研判回归 | `python -B -m unittest discover -s assessment/tests -t . -q` |

在 Unity 编辑器内还应分别生成裂缝和渗漏报告，检查只自动播报一次、停止和重播有效、切换档案时没有旧语音、双日照片和报告仍可滚动查看。浏览器与编辑器共用 C# 讲稿、语音和口型计算，浏览器测试无法验证编辑器音频设备和面板布局。
