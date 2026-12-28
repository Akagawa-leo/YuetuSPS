# 架空实车与 Unity 同步

只用于车轮架空演示。先固定车体、隔离旋转部件，核实独立急停有效。直连版只包含原实训项目的心跳、前进、后退和停车接口，**不包含旧后端的人员靠近停车、传感器联动或数据库**。依赖这些功能的场合应保留旧后端。不要在地面用虚拟隧道里程控制实车。软件无法保证断网、断电或控制器故障时停车。

## 快速启动

Windows 安装 Unity 6000.7.1f1 和 64 位 Python 3.12。先关闭同一工程的 Unity 编辑器。双击仓库根目录的 **Start-Patrol.cmd**，按数字选择。第一次建议在可联网的环境选 4，完成后再切换到车载网络。

| 选项 | 作用 | PowerShell 等效命令 |
| --- | --- | --- |
| 1 | 内置模拟车，全程不访问车辆网络 | `./Start-Patrol.ps1` |
| 2 | 架空实车直连，不用启动 Java、数据库和前端 | `./Start-Patrol.ps1 -Mode Stand` |
| 3 | 离线运行联动、运动和存档测试，无需 Unity | `./Start-Patrol.ps1 -Mode Check` |
| 4 | 在项目 .venv 安装检测依赖并打开模拟演示 | `./Start-Patrol.ps1 -Setup` |

脚本会查找常见 Unity Hub 安装路径。找不到时按提示粘贴 Unity.exe 完整路径，也可通过 `-Editor` 或环境变量 UNITY_EDITOR 指定。多版本 Python 电脑可用 `./Start-Patrol.ps1 -Setup -Python "D:\Python312\python.exe"` 指定解释器。若系统限制运行 PowerShell 脚本，请按所在单位的脚本执行策略操作。

## 联动步骤

1. 先在模拟模式进入“虚拟小车巡检”，保持暂停，点“连接内置模拟车”及“连接并检查停车”。看到“已停车”后点“出发 / 继续”。核对出发、停车拍照、自动恢复、换向和到站。测试后关闭 Unity。
2. 实车模式下只允许一个控制端。连接车载网络，选 2，按提示输入原实训配置 vehicle-api-base-url 中的私网 IPv4 地址，只填 IP。可把地址单独写入本机 `LocalData/agv-host.txt` 下次复用，该目录不会提交。临时覆盖可用 `-VehicleHost`。启动 Unity 不会自动发车。
3. 进入巡检，点“连接架空实车”，核对界面中的目标 IP 和现场状态。点“连接并检查停车”后先查询心跳并发停车请求。看到“架空实车 · 已停车”且确认车轮确实已停，再点“出发 / 继续”。
4. 车辆前进，病害预警时停车，保存成功后按原方向恢复。终点先停车再倒车，回到起点停车。虚拟车等检测时也会请求停车。切换视角不改变方向，拖动时间轴不发运动指令。手动暂停需手动恢复。
5. 保持 Unity 游戏窗口获得焦点。失焦、暂停应用、退出巡检或关闭程序会尝试停车并断开。演示结束点“停车并断开联动”，核实车轮停止后再退出。异常时查看 Console 内 AGV 消息，若未停车或无法确认，使用独立急停。排障后重新连接。

## 兼容旧后端

需要保留旧系统时，按原实训工程的 README-REAL-AGV-INTEGRATION.md 启动数据库及后端，配置 agv.mock-mode=false、agv.control-mode=http 和正确的 vehicle-api-base-url。本仓库运行 `./Start-Patrol.ps1 -Mode Gateway`，点“连接实车后端”。该模式只访问 127.0.0.1:8088，检查外层 code、data.connectionMode 和 data.upstream.code，不会自动切换到直连。原来的 `tools/Stage1.ps1 -Mode Demo` 也保留此行为。

需要调试旧 mock 协议时，可单独运行 `./.venv/Scripts/python.exe -B Tests/Inspection/test_agv_link.py --serve`，另开终端执行 `./tools/Stage1.ps1 -Mode Demo -AgvMock -Editor "你的Unity.exe路径"`。确认端口 8088 未被占用。普通离线演示直接选 1。

## 接口和验证范围

Unity 启动 tools/agv_link.py，使用标准输入输出同步状态。直连模式采用原车载服务的 HTTP 80 端口和 /prod-api 前缀。GET /agv/movement/heartbeat，POST /agv/movement/forward、/backward、/stop，均不带请求体。要求 code 为 200，心跳 data.isRunning 为布尔值，运动时 data.direction 为 forward 或 backward。接口不设置速度，不能保证虚实里程一致。

每次启动和换向前核对停车回执，收到运动心跳后才推进虚拟车。Unity 每 0.1 秒发送状态，转发进程约每 0.25 秒查一次设备。Unity 超过 0.8 秒无消息、管道关闭或运行中接口报错时，转发进程中止联动并最多尝试三次停车。HTTP 套接字超时为 0.4 秒。以上参数不代表机械制动时间，仍需实测。

10 项联动测试和 16 项原有检查均在离线环境完成。直连接口使用本机回环替身核对路径、请求方法、换向和错误处理。未在 Unity 场景和实体小车上验证车端回包、转向、停车延迟及失联保护。
