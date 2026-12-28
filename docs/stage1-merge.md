# 三方巡检接口与合并说明

## 运行

推荐 Unity 6000.7.1f1，Node.js 24，64 位 Python 3.12。Windows PowerShell 在仓库根目录执行。配置 `YUETU_PYTHON` 指向含有 Detection/requirements.txt 依赖的 Python 解释器，或在项目根目录安装到 .venv。模型使用 ONNX 算子集 22，纹理检测依赖 OpenCV 4 的 cv2.ml。脚本默认使用 E 盘的 Unity，可用 `-Editor` 指定 Unity.exe。运行前关闭同一副本的编辑器。联合模式走本地进程管道，不需要另启 HTTP 服务。

```powershell
./tools/Stage1.ps1 -Mode Demo
```

选“虚拟小车巡检”，从第 2 天出发。交互记录在 LocalData/联合感知记录。第 1 天只演化，内置样例第 2 天检查两处裂缝，第 3 天再增加一处渗水。

### 架空实车联动

参见[实车接入和离线验收](agv-wheel-link.md)。默认只运行虚拟车。根目录启动器提供离线模拟、车轮架空直连和旧 AGV 服务三种接入方式，按一次往返同步前进、停车、后退。

### 自动停车与预警

保持 YOLO 和“发现病害自动停车”开启。首次有效检出时，小车和仿真时钟暂停，左侧显示红色预警、墙面位置、镜头和带框的触发图。多处目标可点“下一处”，仍可切换视角。每次保存触发与停稳两组三路原图，共 6 张 PNG。stop.json 中的 taskId 对应本次往返，resume.json 记录恢复时间。交互预警从触发起至少显示 2 秒，保存成功后至少留出半秒再自动行驶。已返回起点则结束任务。复核或保存失败自动重试一次，再次失败保持停车，排障后点“处理故障后重试”。手动停车依旧由操作员恢复。

同次往返中，同类同墙目标按墙面定位去重。去程已保存的裂缝在返程不会再次停车，同处新增渗水仍触发预警。当天点“再跑一次”会重新预警并保存独立证据，同日同档案的第二条观测按既有规则进入待复核。使用 Unity 批处理参数 `-batchmode -executeMethod ReplaySetup.CheckPlayback -checkC05 -checkRepeatTrip` 可对第 2 天基础样例连续跑两趟，成功日志含 `REPEAT_TRIP_OK`。

以下命令每次只启动一个批处理。使用同一个 Python 环境运行复查。每次生成独立日志，脚本输出其路径。演示入口不会自动运行验收。

```powershell
./tools/Stage1.ps1 -Mode EditMode
./Tests/Inspection/Run.ps1
node tools/cracklab-v4/multiscale/unity-bridge-test.cjs
& $env:YUETU_PYTHON -B -m unittest discover -s perception/tests
$log = ./tools/Stage1.ps1 -Mode Joint3
& $env:YUETU_PYTHON -B Detection/check_joint.py $log
```

三天批测写入 LocalData/验证记录/JointV2。核对 388 个采样批次、1164 个摄像头样本、5 次停车、35 张照片和 3 个跨日档案。重跑后按最新实验目录配对日志。感知并发实拍测试需要仓库外的 TACK 数据，未提供时会跳过。V4.3 验收和 DaclReview 的训练工具另用含 PyTorch、Pillow、NumPy、pytest 的环境。

## 月度模式

```powershell
./tools/Stage1.ps1 -Mode Reference
./tools/Stage1.ps1 -Mode RandomDemo -Seed 82631 -Count 12
```

先采集左右墙各 97 张无病害图，保存在 LocalData/WallReference。换路线、相机、渲染配置后需要重采。手动演示结束并退出 Unity 后，可独立跑月度批测。

```powershell
./tools/Stage1.ps1 -Mode Random30 -Seed 82631 -Count 12
& $env:YUETU_PYTHON -B Detection/check_random_month.py Random30-82631-12
& $env:YUETU_PYTHON -B Detection/random_report.py Random30-82631-12
```

结果在 LocalData/验证记录/Random30-82631-12/Inspection。定点测试需要先跑 Reference 和 `./tools/Stage1.ps1 -Mode Probe -Seed 73127`，再执行 `Detection/test_wall_change.py`。长期曲线来自 tools/cracklab-v4/longterm/month.cjs。各处病害以不同病龄和速率读取同一组曲线，尺寸和渗水面积未经现场标定。月度模式的注册成功侧摄按墙面变化停车，模型候选记录辅助来源。前摄保留识别结果。无参考图时应先生成参考库，单帧无法配准时侧摄回退到模型判断。整帧缓存按相机隔离，另有 V2 灰度输入缓存。对照条件下的联合指标不能当作实拍模型准确率。

## 接口归属

| 边界 | 主流程 | 避免重复的处理 |
|---|---|---|
| 时间与演化 | A 的 SimulationScheduler 推进，C 的 ThreeDayReplay 选择时刻和显示映射 | 参数和标注分支已集成。FullTunnel 的 Node 求解演示按需开启，不同时驱动巡检时钟。 |
| 模型与画面 | A 的 PerceptionState 配合 C 的 yolo_worker，每帧按 run_id、camera_id、sample_id 查结果 | 三路同时采图，按采集位姿投影。原 HTTP 面板保留给独立调试，按运行和相机查询最新结果，叠加图还核对样本号。V4.3 的 19 类渲染器用于生成外观，DaclReview 直接导入同一份算法。 |
| 控车 | B 的 Trip 和 InspectionVehicle 管理运动，C 的 InspectionRig 提供镜头、停车和恢复 | 不同时启动 B 的 InspectionDemo 或旧 AGV 控制器。CameraSwitch 的 Camera3 跳转属于全隧道演示，不接管三摄。 |
| 去重与匹配 | C 的 WallLedger 对本次往返已保存的墙面点去重，PatrolArchive 处理跨日匹配和待审 | 单帧框去重、单次往返停车去重与跨日匹配使用不同范围。任务、观测和档案编号分别保留。 |
| 档案与报表 | C 保存触发、停稳三摄原图与任务记录，UnifiedPatrolBridge 将观测和选中照片同步给 B 的 Archive | 保留 B 的单日去重。遇到不同观测号指向同档案同日，另存为待审，不用旧编号覆盖本次证据。相同编号重试幂等。Report.Export 两参数接口保留，三参数模式可导出 incomplete。 |
| 统计 | B 的 Report 导出 observations、evaluation 和 summary，C 的检查脚本独立复查 | 渲染目标只用于事后统计。未出车、未完成、有命中和无命中分开。语音只输出接口事件。 |

## 合并范围

从 integration/stage1 的 eb64cf9 出发，接入 feature/full-tunnel-preferred-core 的 b3b107d 和 feature/cracklab-v4.3 的 77917b2。zzh/virtual-inspection 的 54d9b7f、upgrade/tunnel-perception-v1 的 e505a7c 均已是基线祖先。

不要再叠加 feature/unity6-upgrade 的 c2bde70。它的脚本与 b3b107d 一致，但编辑器为 6000.3.31f1，包含不同的 TMP、URP、包锁和工程设置。codex/agv-unity-integration 的 8226fef 是独立的实车与前后端功能，第一阶段不纳入。原有公共场景和项目包配置不改动。
