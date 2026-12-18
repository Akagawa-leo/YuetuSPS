# YuetuSPS · 虚实融合的隧道巡线机器人

第 49 组的原版 Unity 工程保留在仓库根目录。`frontend` 是 Vue 3 巡检控制台，`backend` 是 Java 17 和 Spring Boot 巡检服务。两端借助原工程已有的 `FileController` 配置导入和 `HttpPinger` 文字轮询连接。无需修改 Unity 场景、模型或 C# 脚本。

## 启动本机演示

在 Windows 上准备 Java 17、Maven、Node.js 和 npm。本机验证使用 Node.js 24。在仓库根目录的 PowerShell 中运行以下命令。

```powershell
.\demo.ps1
```

首次启动会构建后端、安装前端依赖。更新后端代码或依赖后可运行 `.\demo.ps1 -Rebuild`。按 Ctrl+C 关闭服务。脚本启动时把车辆控制固定为模拟模式。H2 演示库在内存中，后端重启后会恢复为两条待巡视任务。

1. 打开 `http://127.0.0.1:5173/`。复制 `backend/data/admin.key` 的内容进入管理端。`backend/data/viewer.key` 仅允许查看当前任务，适合在另一个浏览器窗口演示。两份文件仅在本机生成，请勿分享或提交。
2. 完成自检，进入任务列表，启动 `SPS-001`。单车一次只巡视一项任务。点击前进、停止或后退，观察位置和速度。点击温度、人员靠近等模拟输入，可查看环境读数和自动停车结果。尚未采集的障碍物信息显示为未知。
3. 在故障位置填写距起点的米数，选择线缆脱落、墙壁裂痕、渗水或照明失效。控制台的复位按钮只清除本次任务的模拟故障。故障处置、确认、复盘和上传沿用原巡检流程。
4. 点击 **导出 Unity 配置**，将 `Yuetu-任务ID.json` 保存到仓库外。它含有仅限该任务的本机读取凭证，请勿发布。
5. 在同一台电脑用 Unity `2021.3.21f1c1` 打开仓库根目录，运行 `Assets/Scenes/SampleScene.unity`。使用场景已有的导入按钮选择 JSON。导入会把运行时配置切换到此任务，原有参数需要保留时可先使用场景导出按钮备份。
6. 控制台收到轮询后显示“Unity 正在读取”。这个标志表示后端最近 5 秒收到有效请求。任务结束、后端重启或凭证过期（最长 8 小时）后须重新导出当前任务配置。

## 原版 Unity 支持的联动范围

| 数据 | 联动方式 |
| --- | --- |
| 运行状态、距离、速度、障碍物、环境和最近四条故障 | 导入后的 `url` 指向后端本机 `/tea`，原脚本每 0.5 秒读取文字。原始默认地址 `localhost:8888/tea` 保持原样。 |
| 裂缝和渗水 | 配置中的 `flawList.flaws` 引用原资源 `Crack/裂缝01.png` 和 `Water/水渍1.png`。里程直接写入 `xpos`。每节模型长 16 米，导出时按任务长度预留末端。 |
| 线缆脱落、照明失效 | 控制台可定位、记录和复位。Unity 轮询文字反映事件。 |
| 车载视角和动态特效 | 沿用原场景控制。原 HTTP 脚本只更新文本，车辆里程不会驱动摄像机。暂未实现实时贴图增删、线缆下垂、裂缝延伸、水流或灯光控制。 |

贴图是导出当时的快照。原场景的批量导入会追加对象，更新贴图建议重新进入播放模式后导入新配置。运行独立播放器时，原程序从工作目录的 `Data/Flaw` 读取资源，需保留相同目录结构。项目没有新增三维模型或扫描数据。

## 服务与外部接口

服务默认仅监听 `127.0.0.1:8088`。Vite 转发 `/api`，访问后端 API 使用 `Authorization: Bearer <访问码>`。本机角色码可以用 `YUETU_ADMIN_TOKEN`、`YUETU_VIEWER_TOKEN` 替换，两个值应不同且不少于 24 个字符。此配置供本机联调使用。

| 方法和路径 | 用途 |
| --- | --- |
| `GET /agv/simulation/state` | 管理员和只读用户可查询当前任务。返回 `active`、`taskId`、`position`（米）、`speed`（米/秒）、`running`、`direction`、`obstacle`、`environment`、`faults` 和 `unityMode` 等字段。 |
| `POST /agv/simulation/faults` | 管理员写入 `taskId`、`type` 和 `distance`。类型为 `cable`、`crack`、`water`、`light`。 |
| `DELETE /agv/simulation/faults/{id}` | 管理员复位模拟故障。 |
| `POST /agv/simulation/unity/{id}` | 管理员生成配置，响应的 `data` 是 Unity 文件内容。 |
| `GET /tea?ticket=…` | 仅凭有效的任务凭证读取当前任务的文字摘要。 |

- 联合交付平台可使用只读账号查询。若接收方支持 JSON POST，可配置 `YUETU_REPORT_URL` 和 `YUETU_REPORT_TOKEN`。默认不上报。开启后约每 3 秒发送一次状态快照，任务结束后发送一次空闲状态。地址支持 HTTPS 或本机 `http://127.0.0.1`，外部接收方的字段和认证需对照实际协议验证。
- Dify 通过 `DIFY_BASE_URL` 和 `DIFY_API_KEY` 配置。现场问答、任务复盘、故障研判采用不同的提示与会话范围。切换任务、所选故障或场景会清除聊天窗口。传感器面板中的指令框接受文字，尚未接入麦克风识别。
- 现场视频按需使用 `frontend/public/libs/easyplayer` 目录下的本地播放器和 `frontend/.env.local` 中的 `VITE_WEBRTC_BASE_URL`。后端摄像头列表服务由 `EASY_API_BASE_URL`、`EASY_API_AUTHORIZATION` 配置。播放器、实拍数据、历史数据库和原始密钥均排除在 Git 之外。
- 如需使用已有 MySQL 或金仓库，单独启动后端，选择 `mysql` 或 `kingbase` Spring profile，设置 `DB_USERNAME`、`DB_PASSWORD` 和相应数据源 URL。金仓构建另需本机安装 `com.kingbase:kingbase8:9.0.0` 并启用 Maven `-Pkingbase`。这两个 profile 不自动建表或写入演示数据。首页自检开关只影响自检流程，车辆控制由服务端 `agv.control-mode` 决定。

## 分别启动与验证

在 `backend` 目录运行 `mvn test` 或 `mvn spring-boot:run`，在 `frontend` 目录运行 `npm ci`、`npm run test`、`npm run build` 或 `npm run dev`。任务联动集成测试位于 `backend/src/test/java/com/example/agv/TunnelIntegrationTest.java`。Unity 画面、真实设备与外部平台需要在各自运行环境中另行验收。
