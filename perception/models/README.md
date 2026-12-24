# 模型目录

## 裂缝：复用原项目的 `best.onnx`

`crack/best.onnx`（约 12 MB）来自原始源码包：

`作业-2.rar/源码/裂缝识别/FlawRecognition/best.onnx`

保持原文件字节不变，作为已存在的项目检测模型接入服务。它由原脚本 `Recognition.py` 配合使用：Ultralytics YOLOv8 检测任务导出，输入 `images [1,3,640,640]` float32，输出 `output0 [1,5,8400]`，5 = 4 个框坐标 + 1 个类别分数（`crack`），置信度阈值 0.25、NMS IoU 0.45。原脚本的采集卡循环未搬入服务；现在只接收 Unity/离线采样帧并按相同预处理解析框。模型的 ONNX 元数据标注许可证为 `AGPL-3.0 License (https://ultralytics.com/license)`；沿用原项目模型时请遵守其许可。

该模型是**检测框模型**，不是掩膜分割模型；原 `runs/segment` 权重和 `.pt` 训练文件不在此目录、也不需要用于推理。`perception/crack.py` 没有训练代码。这里只验证了模型可加载、能对项目自带裂缝纹理输出结构化框；未标定真实隧道识别准确率。

## 其他模块

`water.py` / `audio.py` 只保留接口和原则性说明，没有附带渗水或声学权重；训练和阈值标定需另行完成。不要提交未经授权的权重、原始数据或过大的训练产物。
