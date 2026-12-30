# 病害研判 V1：本地启动与验证

本模块只读已有的巡检档案。它不控制小车，不读取仿真真值或核验报表，不作正式安全评级。当前支持裂缝、渗漏的观测判读和 FMEA 参考提示，规则报告不依赖联网、LightRAG 或大模型；报告引用本地参考语料，且可选由预设的 OpenAI 兼容 HTTPS 接口排序复查建议。

## Unity 入口

1. 使用 Unity 6000.7.1f1 打开开发工程。需要运行三摄巡检时，确保 `YUETU_PYTHON` 指向含 `Detection/requirements.txt` 依赖的解释器。OpenCV 5.1 缺少此项目使用的 `cv2.ml`；Joint3 已用 4.11.0.86、NumPy 2.3.1、ONNX Runtime 1.32.0 验证。
2. 打开「档案双日对比(B)」，选实验、同一档案及两个日期，加载观测。
3. 点击「生成研判」。完成后查看面板摘要和 JSON 报告路径。结果默认保存到 `LocalData/Assessment/<实验>/<研判号>/`，不改原档。

## 不启动 Unity 也可运行

从工程根目录执行（路径为已经存在的巡检输出） ：

```powershell
python -m assessment.cli --archive-store 'LocalData/验证记录/JointV2/Inspection' --experiment '<实验标识，不含 exp->' --archive '<B侧档案号，如 A-...>' --baseline-day 2026-01-02 --review-day 2026-01-03 --tasks-dir 'LocalData/验证记录/JointV2/tasks' --out LocalData/Assessment
```

无巡检数据时可改用测试样例：`python -m assessment.cli --input assessment/examples/snapshot_crack_gap.json --out LocalData/Assessment`。运行 Python 测试：`python -m unittest discover -s assessment/tests -t . -q`。

- `input.json` 是本次输入快照；`result.json` 是研判结果；`status.json` 记录执行状态。
- `partial` 表示结论部分可用，不表示程序失败。例如只有部分裂缝进入画面，报告可以保留原始数值，不能据此判定增长。
- FMEA 和论文条目只提供参考及出处，不是病因、正式规范或维修指令。`result.json` 的 `knowledge_references` 含标题、来源、定位和链接。
- **模型接口预设**：将 `assessment/examples/AssessmentModelPreset.example.json` 复制为 `LocalData/AssessmentModelPreset.json`（该目录不入 Git）。填写 `endpoint`（完整 HTTPS `.../chat/completions` 地址）、`model`，将 `enabled` 设为 `true`。密钥只设为 `api_key_env` 指定的环境变量（默认 `YUETU_ASSESSMENT_API_KEY`），不要写进 JSON、日志或聊天。若编辑器启动时未带这个环境变量，从已配置环境重新启动 Unity。
- 旧 `LocalData/AssessmentModel.json` 和本机 Ollama 配置不再读取。未启用、缺密钥、接口断线或输出无效都会保留规则版。启用时只向指定接口发送必要状态和已知参考/候选建议，不发照片、原始档案、位置或档案编号。结果另存 `model_review.json`。
