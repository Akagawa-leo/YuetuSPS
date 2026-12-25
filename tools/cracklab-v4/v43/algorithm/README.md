# V4.3 两阶段算法：物理走势 → 映射 → 真实裂缝图样

这套算法只做**显示层**，不修改物理求解器、损伤、开度、裂段位置和连接关系。核心分工：

```text
物理端输出（只读）
  ├─ 裂段坐标 from/to、root、时间、当前 opening、墙体坐标
        │
        ▼
阶段一：走势提取与映射                        阶段二：基于走势渲染图样
  真实数据掩膜 → 中心线 → 粗/细配对            宽度控制图（当前 opening）
  物理骨架 → 局部坐标 → 细骨架映射              + 显示骨架 + 允许区域
  → 端点/分叉/方向/禁止区约束                   → 按 (数据集,类别) 调用的局部图样模型
  → 显示骨架 + 宽度控制                           → 独立可见掩膜验收/失败回退
        └────────────── 只读缓存 → Unity ──────────────┘
```

## 阶段一：提取走势、构造映射规律

代码：`stage1_trend.py`、`taxonomy.py`。

### 1. 数据走势单元

- 单元主键：`(dataset, raw_class_id)`。TTD 的 `40/160/200` 和 dacl10k 的 19 类各自独立，不合并同名类别，不跨数据集共享模型或划分。
- 每类只取自己的二值掩膜；dacl10k 的多标签保留，缺标注记未知，不当负样本。
- 骨架提取流程：单类掩膜 → 单像素中心线 → 保留端点/分叉/闭环并拆路径 → 沿弧长重采样 → 多尺度平滑/降采样得到粗骨架控制与真实细骨架配对。闭环样本不进入开放路径基线。
- 官方 train/val/test 原样保留；没有官方划分时才按隧道/区段组划分，同图/同骨架不能跨 split。TTD 官方划分里已有相机贴片组跨 split，必须显式报告而不是假装独立。

### 2. 物理走势读取

`physical_trend_from_manifest()` 只读 `manifest.segments`（上游 V4 快照／显示缓存已有稳定 `segmentId`、`branchId`、物理端点、当前开度和时间）：

1. 按 `branchId` 建图，沿端点/邻接边顺序拼成折线；
2. 记录每条边对应的物理裂段 ID、当前开度、时间、根编号和类别键；
3. 不读 `maxOpening` 作为当前渲染宽度，不改写任何物理字段。

### 3. 映射规律

对每个类别的训练模型 `M_(dataset,class)`：

1. 取物理骨架顶点 `p_wall`，平移到起点并旋转到局部主应力/路径坐标系（`to_principal_frame`）；
2. 模型只预测每个顶点的法向偏移 `δ_i`（mm）；无获批模型时 `δ_i = 0`，即直接用物理骨架；
3. 还原到墙面坐标：`p_display = p_wall + n_i · δ_i`（`from_principal_frame` 反变换）；
4. 物理硬约束：端点固定、整体方向固定、最大相邻转角、端点切向、净总转角、非相邻线段不相交、图像/墙体边界、可选 `allowed_mask/forbidden_mask`；违规时偏移按比例回退直到通过，最后退回零偏移物理骨架；
5. 开度不经过形态模型：`w_display = opening`（当前物理开度，mm），`maxOpening` 只作历史信息。

当前参考实现：`IdentityTrendMapper`（安全默认）和按类别注册的 `TrendMapperRegistry`。前两轮 A1/A2/A3 是阶段一的实验模型；因未通过完整验收，未注册为默认映射。

## 阶段二：按走势映射渲染真实图样

代码：`stage2_render.py`。

### 1. 宽度控制图

对每个类别的显示骨架，把每条边按**当前物理开度**画到墙面固定纹理网格上：

- `texel_mm` 为每像素代表的墙毫米数；
- 半宽像素 `r_px = opening_mm / (2·texel_mm)`；
- 像素中心到线段距离 `d_px`，法向条带盒式覆盖近似：
  `alpha = clip(r_px + 0.5 - d_px, 0, min(1, 2·r_px))`，并结合端点切向覆盖；
- 亚像素 `opening` 不会强制变成一个像素宽；`opening=0` 时 alpha 为 0；
- 积分面积 `Σ alpha · texel_mm² ≈ opening_mm × length_mm`（测试和使用真实 manifest 的演示均已检查）。

### 2. 局部图样渲染

- 固定墙面坐标分块，每块带重叠边界；PNG 只绘制内容区，重叠区用于上下文采样，跨块拼接不断线。
- 每一类单独路由：`PatternRendererRegistry.resolve((dataset,class))`；没有该类获批模型就用 `DeterministicWidthRenderer`，**不会拿其他类模型或水渍/剥落模型顶替**。
- 图样模型接口接收该块的控制图、墙体/瓦片坐标、`texel`、物理类别键，返回 `RGBA` 或 `{rgb, mask, modelVersion, classKey}`；模型只能在离线阶段运行，Unity 只读缓存。
- 验收（`composite_patch`）：模型必须给独立可见掩膜/alpha，不能拿控制图冒充；计算可见覆盖控制支撑的覆盖率≥0.60、精度≥0.85、超出膨胀支撑的额外可见像素必须为 0；失败/异常/形状不符直接回退到确定性宽度渲染。
- 最终 alpha 限制在控制支撑的容差范围内，支撑以外透明，原墙面像素保持不变；不得自动添加未启用的类别。

### 3. 当前状态

- **算法和可执行基线已有**：阶段一真实 manifest 读取、局部坐标/约束、映射注册；阶段二亚像素宽度控制、分块、按类别渲染注册、独立掩膜验收、失败回退和 PNG/manifest 导出，全部有测试。
- **按数据集×官方类别分别训练的图样模型还没有**：TTD 只有裂缝正样本子集，dacl10k 官方下载当前不可用；`appearance.py` 保留模型 B 的离线接口，但没有生成权重。默认所有类别走确定性宽度渲染；训练好且通过验收的模型才允许注册到 `PatternRendererRegistry`。
- 真实测试样例：`/mnt/d/UnityTestCache/v43-algorithm-demo/manifest.json` 可由现有 `v43-demo/loaded/manifest.json` 通过本算法导出（11 条分支、108 个物理裂段、16 个瓦片，其中 6 个有可见裂缝）；输出字段与现有 V4.3 Unity 墙面读取器兼容。

## 最小调用示例

```python
import json
from algorithm.stage1_trend import physical_trend_from_manifest, map_physical_trend, TrendMapperRegistry
from algorithm.stage2_render import PatternRendererRegistry, render_trend_bundle

manifest = json.load(open('D:/UnityTestCache/v43-demo/loaded/manifest.json'))
physical = physical_trend_from_manifest(manifest)
display = map_physical_trend(physical, TrendMapperRegistry())  # 无获批模型：物理骨架
result = render_trend_bundle(display, 'D:/UnityTestCache/v43-algorithm-demo',
                             PatternRendererRegistry(), tile_mm=64, overlap_mm=8)
```

## 当前未解决的问题

- 阶段一模型 A 尚无通过全部形态验收的权重（见 `round2/EXPERIMENTS.md`），因此默认映射为恒等。
- 阶段二每个 `(dataset, class)` 的图样渲染模型未训练；需要官方全集（尤其 dacl10k 与 TTD 其他类别）和 GPU 训练，且需要独立可见掩膜验收。
- TTD 不含材料禁止区掩膜，只有图像边界/转角/自交等几何约束；物理 mm↔像素标定需上游提供统一墙面标尺。
- 本算法目前不写历史增量缓存复用；现有 `display.py` 的稳定 ID/历史复用仍负责确定性物理控制图，待学习图样模型通过验收后可接在同一缓存接口上。
