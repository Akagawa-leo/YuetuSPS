# 研判 V1｜人工验收走查

目标：验收现有规则报告。参考检索单独测试，**这版不会把 LightRAG 的论文结果自动写进报告**。

1. **打开样例。** 在 Windows PowerShell 从项目根运行下列命令。进入 Unity 后按 Play，点菜单 `Demo → Review Saved Assessment`。用 Game 窗口查看。菜单只在 Play 模式可用；它加载现成 Joint3 仿真档案，不重新跑巡检，也不写场景文件。

   ```powershell
   Set-Location 'D:\UnityProjects\YuetuSPS-Assessment-Dev'
   $env:YUETU_PYTHON = Join-Path $PWD 'LocalData\AssessmentEnv\Scripts\python.exe'
   & 'D:\Unity\Editor\6000.7.1f1\Editor\Unity.exe' -projectPath "$PWD"
   ```

   若同一工程已打开且 Python 设置可用，直接切到该窗口；不自动关闭用户正在使用的编辑器。
2. **先看证据，再点按钮。** 两张照片应正常显示；日期为 2026-01-02、2026-01-03（仿真日）；面板提示「镜头或覆盖范围不可比」。档案 `A-d13123b6d4eb497baeb449ba5ee0b862`。
3. **点「生成研判」。** 等摘要出现。预期 `+506.8 mm` 只作为原始差值，标明不可比、不判趋势。`partial` 表示证据不足；出现标定缺失或覆盖不足说明，而不是已确认病因/增长。
4. **核对并记录。** 对照面板返回路径下的 `input.json` / `result.json`：两期观测、覆盖、参考链来源和空趋势。记录实际按钮体验、问题及截图路径；最后再勾选 B3。自动化通过不等于人工点击通过。

## 参考检索基础测评（独立于上述走查）

`LocalData/ReferenceKBEnv/Scripts/python.exe -X utf8 -B -m assessment.kb_review` 比较两种已实现的词面检索。8 道库内题和 4 道未覆盖题，手工依据语料选目标项：

| 方式 | 首位命中 | 前三命中 | 未覆盖题返回空 |
|---|---:|---:|---:|
| 直接词法 | 5/8 | 6/8 | 2/4 |
| LightRAG 词面向量 | 3/8 | 6/8 | 4/4 |

两种方式都漏掉「裂缝还在活动」与「有湿斑但没流水」的目标证据。直接词法对票价、裂缝定级两题返回了参考条目，不能当作能回答该问题。保留结果作基线，不根据这几道题宣称泛化或更换报告默认行为。逐题结果见 `LocalData/kb-review.json`。
