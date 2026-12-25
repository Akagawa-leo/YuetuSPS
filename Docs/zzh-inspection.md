# zzh 第一阶段交接

基线为 YuetuSPS main 的 6eef017。模块位于 Assets/Inspection，命名空间为 Yuetu.Inspection。无需 Web 服务。公共场景由 C 接入。

## 复跑

1. Windows 仓库根目录执行 `./Tests/Inspection/Run.ps1`。使用系统 .NET Framework 编译器，测试数据写入随机临时目录，结束后清理。16 项检查包含 30 天重复提交、两日重读、缺图、样例隔离和模拟核验。核验夹具只在临时目录中使用。
2. 用 Unity 2021.3.21f1c1 打开工程。执行菜单 Tools → Inspection → Check vehicle，预期 Console 输出 `Inspection vehicle checks passed`。
3. 运行 `Assets/Inspection/RoundTrip.unity`。预期速度 2 m/s，到 4 m 停 2 s，8 m 处倒车，约 10 s 后位置 0 m、累计 16 m。点击“重新运行”复跑。
4. 点击“双日期对比”。实验 demo 的 A-day2 在 2026-01-02、03 分别为 20、30 mm，差值 10 mm。照片是测试场景总览，数值为接口样例。Console 显示保存目录。重开场景沿用原样例。三个 CSV 中只有 observations.csv 含两条样例，两个评估文件应只有表头。

## 车辆与时钟

将 InspectionVehicle.prefab 拖入场景。模型到位后作为 VisualRoot 子物体，车头朝本地 +Z，Y 向上，根节点在地面，1 单位为 1 米。只调模型子物体的缩放、旋转和偏移。Front、Left、Right 挂相机并按实车校准。临时外观只在独立场景的 VisualRoot 为空时生成。

```csharp
car.Begin(start.position, end.position, 2f);
car.Advance(deltaSimulationSeconds);
car.Stop();
car.Resume();
```

Begin 在任务开始调用一次，固定直线路径。Advance 由 A 的时钟逐步驱动，传入本步仿真秒数。跨采样点时 C 应在采样位置切分步长。Stop 立即停稳，停车期间可继续传入时钟增量，恢复时不补走。State.Position 为距起点米数，Travelled 为累计米数，Direction 为 1、-1 或结束时 0，Stopped 独立表示暂停。ReachedEnd 表示已经到过远端，Finished 表示已返回。测试场景的 InspectionDemo 不挂入公共场景。

## 观测与匹配

```csharp
var store = ComparisonPanel.Open("exp01");
var history = store.Candidates("crack", 86412, Source.Sample);
var saved = store.Save(new Observation {
    task = "T2", id = "o2", day = "2026-01-02", frame = "F12",
    camera = "left", category = "crack", capturedSec = 86412, stoppedSec = 2,
    source = Source.Sample, decision = Decision.New, coverage = "left-wall-01",
    xM = -3, yM = 2, zM = 14, lengthMm = 20
}, photo.EncodeToPNG());
Debug.Log(saved.archive);
```

- 文件在 Application.persistentDataPath/Inspection/exp-exp01/obs-o2 下。编号使用 1 到 80 位英文字母、数字、下划线或短横线，避免仅大小写不同。day 取出发日期，跨午夜不改变。capturedSec 是相对实验起点的仿真时间，stoppedSec 是停车时长。长度、宽度为 mm，面积为 cm²。未测量字段用 null，可填 missingReason。
- Candidates 按来源、类别和早于采集时刻过滤，每档只取最新一条。A 确认唯一匹配后传 Decision.Matched 和已有 archive。新建返回 A-o2。歧义用 Decision.Review，保留记录且不合档。历史坐标缺失时由 A 或 C 判断是否待复核。
- Save 同步返回落盘记录。按观测编号重试，已匹配的同档同日返回首条。异常时 C 保持停车，按约定重试一次。新建请求必须复用同一编号，跨镜头识别由上游去重。按单个 Unity 写入进程使用。图片传完整 PNG，写入端检查文件首尾，未做完整解码校验。
- 将 ComparisonPanel 挂到游戏对象，设置 experiment、archive、source 和 completedDays，数据更新后调用 Refresh()。两次覆盖标识 coverage 相同且非空、镜头相同时才计算测量差。未提供任务完成日期时不推断漏检。

## 事后核验

调用 `Report.Export(store, audits)`，传入本实验所有已完整核验任务的 Opportunity 集合。每次覆盖生成全量文件。仅真实推理使用 Source.Inference，同时标记观测和核验行。未完成复核的任务暂不传。每个任务每个有效目标一行，target 为事后真值编号，onsetSec 为产生时刻，observation 填正确命中的观测编号，漏检留空。无目标任务传一行空 target，未巡检设 executed=false。禁止将真值编号用于检测和在线匹配。

- observations.csv 列出全部观测、图片相对路径和测量值。
- evaluation.csv 按目标列出首次命中时刻减产生时刻的秒数、模拟值、漏检和未执行状态。已核验任务中未关联真值的推理观测单列为误检。
- summary.csv 按任务统计目标数、命中、误检和漏检。未执行任务统计栏留空。测试夹具 T2 预期 2 个目标、1 命中、1 误检、1 漏检，首次延迟 50 s。

本机已跑核心测试和资源引用静态检查。Unity 编辑器运行、队友模型校准、统一时钟和真实推理联调仍待验证。30 天测试仅覆盖本地归档。
