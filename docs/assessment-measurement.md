# 病害研判 V1：B1 测量重复性诊断

本文件记录 B1「固定裂缝重复测量，比较固定与改变视角，记录覆盖、测量状态及条件，评估误差」的实现与证据。这里是**测量输入侧的诊断**，不是实地验证，也不改变既有测量、检测或研判规则。

## 1. 边界与真值

- 诊断只调用公开的 `CrackLength.Estimate(sample, channel, roi, rgb)` 和既有 `PatrolWall` 射线/位姿路径；不重写测量或检测，不在研判模块内耦合场景，不修改巡检档案。
- 样本是**明确标注的受控合成夹具**：平面虚拟墙面（`BoxCollider` 名为 `suizaobi_b1_fixture`）加程序绘制的深色裂缝线段，不是现场数据。
- 合成几何长度只在本诊断内部作为独立评估参考（`truth_kind=synthetic_geometry`），不进入 `assessment` CLI、巡检档案或报告，不激活任何标定容差或自动趋势规则。诊断中的 8% 仅作工程合理性检查，不是正式允许误差。
- 原始输出写入被 Git 忽略的 `LocalData/Measurement/<run>/`，不提交仓库。

## 2. 夹具与场景

- 相机/图像：`640×480`，投影矩阵 `Perspective(2*atan(0.6), 4/3, 0.1, 30)`，与现有 `LengthCheck` 的合成夹具一致。
- 基线目标：墙面局部坐标 `(-0.25,-0.5) -> (0.25,0.5)` 的斜裂缝，几何长度约 `1118.034 mm`；相机距目标 `4 m`。图像按 `PatrolWall.Pixel` 同一透视关系反投影绘制，检测框按绘制像素外包框生成。
- 场景矩阵（共 24 行）：
  1. `repeat_identical`：同一输入连续测量 5 次，检查确定性。
  2. `repeat_reacquire_jitter`：名义位姿不变，加入受控微抖动（偏航 `±0.20°`、位置 `±1~4 mm`）5 次，观察重复采集灵敏度。
  3. `condition_lighting`：背景灰度 `90` / `150`（基线 `120`），固定位姿与目标。
  4. `condition_low_contrast`：背景 `120`、裂缝灰度 `80`，用于记录低对比条件下的不可测状态。
  5. `viewpoint_yaw`：绕固定目标偏航 `15° / 30° / 38°`。
  6. `viewpoint_distance`：距离 `3 m / 5 m`。
  7. `viewpoint_pitch`：俯仰 `+10° / -10°`。
  8. `viewpoint_roll`：滚转 `+10° / -10°`。
  9. `coverage_partial_clip`：裂缝上段越出画面上边界，仅部分进入画面，预期 `partial` 且 `clipped=true`。
  10. `coverage_partial_gap`：裂缝中段留有缺口形成两段，预期 `partial` 且 `components=2`。
- 覆盖真值：完整与缺口场景为精确几何长度；越界裁剪场景的可见长度由同一投影采样数值积分得到（本夹具约 `700.5 mm`，理想半段附近），已标明来自合成几何采样，不能当作现场真值。

## 3. 运行与产物

编译并运行（Windows Unity 6000.7.1f1，批处理，不启动 GUI）：

```powershell
& 'D:\Unity\Editor\6000.7.1f1\Editor\Unity.exe' -batchmode -nographics `
  -projectPath 'D:\UnityProjects\YuetuSPS-Assessment-Dev' `
  -executeMethod AssessmentMeasurementHarness.Run `
  -logFile 'D:\UnityProjects\YuetuSPS-Assessment-Dev\LocalData\MergeChecks\B1-<时间>.log' -quit
```

- 运行前确认没有 `Temp/UnityLockfile`，不要并发启动 Unity。
- 编辑模式运行物理射线前调用 `Physics.SyncTransforms()`，并新建空场景隔离，避免已有场景碰撞体干扰。
- 输出目录 `LocalData/Measurement/b1-<UTC时间>/`：
  - `raw.csv`：每行一个测量样本，含场景、条件、覆盖标签、合成参考长度、估计值、误差、`status`/`reason`、`components`/`segments`/`skeleton_pixels`/`unprojected`/`clipped`/`threshold`、距离/偏航/俯仰/滚转/相机位置、背景与裂缝灰度。
  - `summary.json`：运行标识、真值边界声明和逐项检查结果。
- 日志出现 `B1_MEASUREMENT_OK rows=24 path=...` 且无 `B1 FAIL` 表示本批检查通过。

## 4. 本次结果（合成夹具）

原始证据：`LocalData/Measurement/b1-20261228-125135/raw.csv`、`summary.json`，日志 `LocalData/MergeChecks/B1-20261228-125135.log`。

- 相同输入 5 次完全一致：`1107.361 mm`，`estimated`，`-0.955%`，说明重复调用确定性稳定。
- 微抖动 5 次：`1106.272 ~ 1122.096 mm`（`-1.05% ~ +0.36%`），`estimated`；出现 21/30 分段数差异，显示像素骨架对亚像素重采样有影响。
- 照明：背景 `90` / `150` 均为 `1107.361 mm`、`estimated`，阈值随背景自适应。
- 低对比 `80/120`：`unavailable`（`骨架或有效墙面交点不足`），状态如实记录，不产出数值。
- 视角改变仍为 `estimated`：偏航 `15° / 30° / 38°` 为 `1130.956 / 1097.813 / 1109.078 mm`（`+1.16% / -1.81% / -0.80%`）；距离 `3 m / 5 m` 为 `1120.081 / 1100.854 mm`（`+0.18% / -1.54%`）；俯仰 `+10° / -10°` 为 `1100.816 / 1128.845 mm`（`-1.54% / +0.97%`）；滚转 `+10° / -10°` 为 `1093.987 / 1110.962 mm`（`-2.15% / -0.63%`）。
- 部分覆盖：越界裁剪 `679.9998 mm` 对合成可见 `700.5 mm`（`-2.93%`），`partial`、`clipped=true`；缺口为 `780.0002 mm` 对可见 `800.0 mm`（`-2.50%`），`partial`、`components=2`。两者按设计只累加可辨段，不能当作完整裂缝长度。
- 全部 24 行中，低对比对照只有 `unavailable`（且无数值误差），其余均为 `estimated` 或 `partial`，没有意外状态。

## 5. 局限与下一步

- 该结果只说明既有 `CrackLength.Estimate` 在简化平面合成夹具上的重复性与视角敏感度；没有模拟镜头畸变、纹理噪声、曝光变化、三维曲面、遮挡物语义或真实检测器框误差。
- 不能由本诊断推出正式误差容限、自动趋势阈值、现场评级或跨日增长结论；`partial` 仍按研判规则保留原始差值但不判趋势。
- 未完成/依赖：B2 真实脱敏现场两期记录（需授权与人工复核）、B3 Unity 交互界面鼠标点击验收；正式条款库仍需人工确认工程类型与资料权限。
