# CrackLab V3.1 裂缝演化预览

## 在 Unity 看效果

1. 用 Unity `2021.3.21f1c1` 打开 `D:\UnityProjects\YuetuSPS-CrackLab`，运行 `Assets/Scenes/SampleScene.unity`。
2. 在 Game 左下展开 **Time controls**，点 **Load example**，或点 **Import JSON** 选取 CrackLab V3.1 导出的演化 JSON。
3. 切到巡线车视图，按 `3` 看侧墙。示例贴在里程 6 m 附近、高度 4 m；车组可走到约 10 m，再前后微调。
4. 拖动裂缝时间滑块，墙上裂段立即按选中时刻显示，往回拖会撤去较晚出现的裂段。示例在 0 秒没有裂段，1 秒 7 条，20 秒 33 条，60–180 秒 38 条；后半程不变是示例数据本身如此。可以调整 **Mileage / height / patch size (m)** 改动墙上位置和显示尺寸。
5. 点 **Follow simulation clock** 退出预览。正常播放、加速、向前推进时，裂缝改为跟随统一仿真时钟。拖动只预览裂缝，不倒带全局事件或其他状态。

## 范围与实现

`CrackHistory` 读取导出的 `timeSec` 和 `edges[].from/to/timeSec`，按小数秒二分查找可见前缀。`CrackHistoryView` 把 250 mm 局部坐标映射到墙面的显示区域；只改变网格的可见索引范围，不重新求解，也不在每帧重建网格。显示线宽和显示区域大小不代表实测裂缝开口。裂缝属于场景几何，不是人工标注 UI；已有人工标注仍是独立第一屏叠加层。本版没有为这条演化裂缝添加人工标注条目，不把加载的历史和预览选择写进时间轴或静态故障存档。变更载荷仍需在 CrackLab 重算后重新导入。

Windows Unity EditMode：23 项通过，其中新增 5 项验证示例时刻、向后拖动、回到时钟、网格可见索引及非法输入；18 项既有测试通过。报告 `D:\UnityTestCache\results\cracklab-history.xml`。尚未在 Game 视图手动验收墙面效果和滑块交互。
