# 研判 V1｜LightRAG 本地参考检索

本轮只接**参考条目检索**，不生成报告，不启用正式条款。仅将 `reference_corpus.json` 的 24 条已整理材料导入：16 条 FMEA 参考知识和 8 条论文摘要。待审地铁规章、正式条款文件、巡检照片与档案均不送入这个索引。

## 运行

在开发工程根目录（Windows PowerShell）：

```powershell
$py = '.\LocalData\ReferenceKBEnv\Scripts\python.exe'
# 已有此环境可跳过安装；首次用 Windows Python 创建独立 venv
& $py -m pip install -r assessment/requirements-lightrag.txt
& $py -X utf8 -B -m assessment.lightrag_reference build
& $py -X utf8 -B -m assessment.lightrag_reference query '渗漏湿润状态及流量'
& $py -X utf8 -B -m unittest assessment.tests.test_lightrag_reference -q
```

索引在 `LocalData/ReferenceLightRAG/` 下按语料哈希与表示版本分目录。新索引在临时目录建好再发布；相同版本可复用。清单与当前语料不符时拒绝查询，不自动读取旧索引。并行使用共享索引尚未验收，先按单用户串行运行。

## 能做什么与不能做什么

- 实际调用官方 `lightrag-hku` 1.5.7 导入知识片段，使用 `naive` 向量检索；词与汉字二元组映射为本地固定向量，**不是语义模型**。没有生成 LLM、云端调用或图谱边；词面相似不等于工程适用。
- 检索结果用片段 ID 和内容回验当前语料，只输出已登记的正文、来源、定位和 `reference_only: true`；普通词面没有交集时不被哈希碰撞带入结果。本轮测试的无关题与 CJJ/T 289—2018 编号题返回 `no_match`，不代表所有超范围问题都会自动拒绝。
- 验证命中裂缝位移监测、渗漏湿润状态和盾构接缝机理；裂缝位移题的正确条目在前三名，但不是第一，表明还需要检索评测或调整排序。测试不是泛化准确率。
- 独立 CLI 仍可使用 `python -m assessment.reference_kb --query '裂缝位移'` 运行不依赖 LightRAG 的词面基线。Unity 与既有规则报告没有接上此检索。

实际安装版验收见 `LocalData/lightrag-build.json`、`LocalData/lightrag-query.log` 和 `LocalData/lightrag-tests.log`。后续先扩大问题集、比较词面排序与本地语义检索，再决定是否接人工审核后的关系或模型报告。
