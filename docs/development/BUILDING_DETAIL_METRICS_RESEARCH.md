# NBTCreator 建筑细节量化与修复候选评估

调研日期为 2026 年 11 月 29 日，适用范围为 Minecraft Java 1.20.1 建筑制作和审阅。

## 摘要

NBTCreator 已能在同机位测量局部外观、深度起伏和构件边缘变化，并用真实方块几何检查屋面、接缝、承托和台面。本文对照建筑形状文法、离散几何、多尺度信号处理、感知图像比较和偏好统计的原始研究，评估三种升级。已声明的构造关系可按实际缺口、偏位和通行余量量化。已通过约束的候选可按改动成本与设计目标的余量保留非支配选项。已有卷积适合定位和取证，其均值、复杂度与相似度均需按部位和参照解释。推荐先在折岸档案廊与栖雨阅览馆复用既有反例比较这些方法，再用其他建筑和独立真人盲评验证定位与编辑收益。

## 1. 两个当前评分入口

本工作区 `f0fec35` 的整栋报告 `building-quality-v1` 采用登记节点。设计稿将细节分为部件关系、交接收口、使用与可读性。活动代码接受清单中的自定义判据，每个适用细节判据必须登记机位，目前从绑定的 `review-record` 观察读取 0–4 档。节点内适用判据等权、登记节点间等权。以适用权重 `W`、已测权重 `M`、已得归一化分 `E` 计，覆盖率为 `100M/W`，部分覆盖时区间为 `[100E/W, 100(E+W−M)/W]`。这个区间表达缺项允许的分数范围。风格维度已有构件尺寸、位置、材质角色和沿 Z 轴频带的量测，回执可给出体素位置。 [当前整栋质量评分](../../.agents/skills/minecraft-nbt-modeler/references/building-quality.md) · [评分清单](../../.agents/skills/minecraft-nbt-modeler/scripts/nbt_building/quality_plan.py) · [聚合与证据消费](../../.agents/skills/minecraft-nbt-modeler/scripts/nbt_building/quality.py) · [风格量测](../../.agents/skills/minecraft-nbt-modeler/scripts/nbt_building/style_measurement.py)

用户提供的「探索高质量建筑新思路」会话还包含 `feat/detail-diagnostics` 在研工作区。本报告于调研当日只读核对了其中的实现、实现计划和案例记录。该工作区当时含未提交实现，下面用文件名定位观察点。两套入口在项目中的用途如下。

| 入口 | 已有能力 | 值得研究的决策缺口 |
| --- | --- | --- |
| `architect quality-check` | 把节点的视觉档位、适用性、覆盖率及问题绑定到方案和版本 | 哪些几何证据足以解释档位，哪些观察仍需真人看图 |
| `reference detail-compare` | `detail_level.py` 用相邻 Gaussian 尺度的相对亮度带通响应衡量外观细节量。`detail_relief.py` 用完整且共同可见的采样线测对称深度残差，输出 1–2、2–4、4–8 格尺度、有效样本及位置。`detail_diagnostics.py` 另做方向边缘、法线、方块定位和透明窗面比较 | 同样的平均起伏可来自正确重复、构件错位或噪声。计划已有窗套移一格时「程度匹配、位置错位」的对照 |
| 细部搜索与监理 | `detail_effect.py` 可用已绑定目标的半格占用或支持的细碰撞盒对称差检验候选。方案已有真实承托、屋面连续性、台面连续矩形、站位和通路检查。`detail_search.py` 的普通排序依次看首选变体命中数、改块量、变体 ID，并另有形状多样组选项。屋面和薄收边也各自记录专用指标 | 两个都合格的方案可能分别保住高程和减少改动，或分别扩大台面和保留收边。当前排序未提供这些目标之间的通用比较 |

三个研究问题面向维护细部引擎和审阅流程的开发者。

1. **RQ1。** 哪些量测能区分一个节点的真实缺陷、有意留白及无关装饰，并指出应检查的位置？
2. **RQ2。** 哪些方法可复用现有体素、图层和回执，把观察变成有依据的候选选择或档位证据？
3. **RQ3。** 怎样验证新量测能提升真人一致性、缺陷定位和固定预算内的修复成效？

## 2. 检索与证据边界

并行检索建筑多尺度、构件几何、视觉比较和评价统计，再针对在研候选排序补查优化研究。第一轮查方法族和任务，第二轮查具体论文、作者、引用链与反例。常用检索词包括 `shape grammar contact interface`、`distance transform`、`partial symmetry facade`、`cubical persistence`、`facade box counting grid placement`、`lacunarity same density`、`wavelet singularity white noise`、`perceptual difference rendered images local`、`short paths with clearance`、`L1 trend filtering`、`non-dominated sorting`、`Minecraft GDMC metric human evaluation`、`MineCEraft`、`pairwise comparisons ties`、`ordinal agreement`、`blocked cross-validation`。这是一份针对本项目的叙述性综述，共引用 33 项资料，发表年份覆盖 1970–2026 年。以原始论文、作者公开稿和作者方法说明为证据，只有摘要的结论限定在摘要明示的范围。

| 证据性质 | 可据此判断的内容 | 迁移边界 |
| --- | --- | --- |
| 数学与算法论文 | 给定邻接、采样域和参照后的可计算性、定位能力或复杂度 | 设计意图、玩家行为和人类档位需另测 |
| 建筑与图像感知实验 | 在规定刺激、观察方式和人群下，复杂度、结构差异与判断的关系 | 黑白立面、数字图像失真与 Minecraft 节点收口的目标不同 |
| Minecraft 原始研究 | 聚落审阅、玩家视域与声明式功能验证的直接经验 | 聚落分数、建造任务和本项目节点档位具有不同分析单元 |
| 本项目报告与样例 | 当前可读字段、案例反例、候选和回执能力 | 在研案例由另一会话运行，本次核对记录，尚缺多建筑、真人留出实验 |

## 3. 按所回答的问题划分数学工具

| 问题 | 输入与适用条件 | 证据或决策 |
| --- | --- | --- |
| 几何关系是否成立 | 已登记的构件、接口、站位和允许变体 | 接触缺口、偏位、净空余量及坐标 |
| 差异在何处、哪个尺度呈现 | 布局、固定机位或对齐参考、可见性与有效尺度 | 露出边缘、起伏、材料角色和局部结构的对照证据 |
| 合格候选的取舍是什么 | 同一任务内通过声明约束的候选 | 屋面形偏、工作面余量、改动成本与非支配选择 |
| 量化是否帮助审阅和编辑 | 独立人类评审、定位真值、受控编辑 | 档位一致性、定位召回、修复收益与不确定性 |

距离变换横跨构件模板和玩家空间两类问题，采用的场分别是构件表面和可站立姿态空间。小波和 Gaussian 带通均可表示尺度差异，只有带空间坐标、方向和覆盖的信息能说明哪处值得复查。实际工程中把源几何、图像和项目要求绑定到同一个节点 ID，便于复核这些信号是否指向同一问题。

## 4. 直接检查构造、位置和使用关系

CGA shape 用有上下文的规则表达建筑实体间的交互，Whiting 等用接口作为砌体静力求解的输入。前者提供登记部件语义和合法变体的建模思路，后者的共面接触表示可迁移到 Minecraft 的梁座、端头和托件。砌体模型的刚块、压缩和荷载假设只属于其原实验。NBTCreator 已有命名半格接口与承托检查，可扩展现有证据，在已声明的缝线上测量缺口、错向和连续性。薄板、玻璃板和栅栏需使用已有能识别该状态的细形状来源，形状未知时保留证据缺口。 [\[1\]][1] · [\[2\]][2] · [现有接口实现](../../.agents/skills/minecraft-nbt-modeler/scripts/nbt_composition/scene_interfaces.py)

令 `C₀` 为按接口角色和允许变体声明的必接触面，`C` 为支持形状的实际正面积接触面。对指定法向的接缝，报告 `|C₀∖C|/|C₀|`、最长连通缺口及其端点，面积按真实形状计。只要求端部落座的构件检查指定端子，允许留缝的节点检查所声明间隙。一个手算对照说明连续性为何有用。16 个相等接触样本缺 4 个，集中成一段或均匀分散的覆盖率均为 75%，但最长缺段分别为 4 和 1。报告同时给出这两项，评审能区分整段翘离与几个独立缺点。对单个缺陷同时触发承托、完成度和细节的情况，沿用稳定问题 ID 记录根因及关联条目。

精确栅格欧氏距离变换可把形状误差显示为两张距离图。预期面到实际面暴露缺失，反向暴露多出的凸起。Felzenszwalb 与 Huttenlocher 的变换在固定维数栅格上为线性时间，较适合有限局部区域。已知接口法向时仍先量法向间隙，欧氏最近点会把相邻窗跨或另一侧饰边吸进匹配。Mitra 等的部分对称发现与 Ceylan 等的立面重复重建提供了更好的同组对齐先验，适合已登记的同宽窗跨和等距梁组。后者原文也指出，重复少或变体大时线条重建方法的适用性下降。对窗头、转角及异形开间应用其声明的变体，禁止用自由平移把真实错位吸收掉。 [\[3\]][3] · [\[4\]][4] · [\[5\]][5]

连通分量和边界洪泛可直接定位承托断链或封闭低洼。Bleile 等说明同一离散数据的不同邻接构造可产生不同的持久同调结果，Stucki 等进一步用空间对应改善单纯 Betti 计数的定位不足。两项研究合起来支持一个具体取舍。先在构件半格上记录按面连通、空气连通与裁切边界条件。需要比较孔洞在多个尺度下是否保持、且有对齐真值时，再测试局部 Betti matching。两扇窗交换位置仍可有相同孔数，用连通数或整栋持久条码单独排序会漏掉这类错位。 [\[6\]][6] · [\[7\]][7]

工作面与路线也各有可量化的余量。折岸样例已经用最大连续矩形识破「可用半格数相近、连续写字面变窄」的问题。要区分两条均可达的柜员路线，可对登记的有序站位 `s₀…sₘ` 记录 `L = Σ shortest_length(sᵢ,sᵢ₊₁)`，另外记录满足可触及条件的路径瓶颈净空 `κ(P) = min clearance(q)` 及位置。Geraerts 在虚拟环境展示了长度和净空间的选择，距离变换适合生成局部候选净空场。应用时从 Java 1.20.1 碰撞、脚位、台阶和操作侧建立可用边，在边上核对扫掠净空，距离场可作为筛查近似。对拐弯操作和有意绕行的节点按已登记活动比较。 [\[3\]][3] · [\[8\]][8]

**这一组方法的增量是把已经能拒绝的缺陷变成可比较的、带位置的余量。**

| 工具 | 可新增的量化证据 | 优先试用位置 | 主要失效方式 |
| --- | --- | --- | --- |
| 接触面、缺口分量 | 缺面面积、最长缺段、首个断点 | 双端窗台、梁座、薄板收边 | 未知形状、意图未声明、面接触与视觉表面不同 |
| 双向距离变换、同组配准 | 缺件与多件分布、端头偏位 | 一组窗跨或托木、屋面断带 | 最近点跨节点，允许变体被当成偏差 |
| 离散拓扑 | 断链、闭合低洼、异常洞口 | 屋谷、已声明封闭围护 | 区域边界漏取、邻接定义改变结果 |
| 有序路径与净空瓶颈 | 全程距离、逐段余量、瓶颈坐标 | 借还、登记与分类动线 | 只在点上采样，漏掉步间碰撞或动态行为 |

## 5. 用尺度识别异常和保留设计层次

现行 `detail_level.py` 与 `detail_relief.py` 分开度量外观带通与几何深度，是后续对照的基础。值得优先做的改变是给局部信号加入目标方向和空间位置。Mallat 与 Hwang 的小波模极大值跟踪边缘与跨尺度演化，Kim 与 Tibshirani 的 trend filtering 分别支持从信号中估计分段线性和分段多项式趋势。前者负责找出局部突变，后者可为有规则的檐线或坡面提供基准曲线。现有 `wavelet_eave.py` 与在研人字坡专用搜索可作为低成本对照。 [\[9\]][9] · [\[10\]][10] · [\[11\]][11] · [已有檐线小波实现](../../.agents/skills/minecraft-nbt-modeler/scripts/nbt_building/wavelet_eave.py)

对登记的屋面横断面，先用檐高、脊高与坡向约束生成允许的分段线性轮廓 `h*`，再比较实测 `h` 的残差 `r = h−h*`。沿坡向与平行脊线分别报告残差的最大值、较高分位、超容差带的最长连通长度及其位置。例如 16 个采样点上的 4 个半格突起和 16 个 1/8 格偏移，平均绝对残差均为 1/8 格。最大残差与超容差位置能区分这两种情况。若需要从未标注的有噪测量估计轮廓，可试 `min_h Σ(zᵢ−hᵢ)²/2 + λ‖Δ²h‖₁`，将明确的檐脊、折点和允许造型作为约束。如果参照从缺陷样本自身拟合，长台阶可能被吸收，因此已声明的坡线和实际半格反坡检查优先。跨尺度持续性可提高检视优先级，单格缺瓦或半格断点仍由原分辨率检查兜底。若试用此方法，应先量测它能否提供现有人字坡剖面误差及精确内沿长度之外的定位收益。 [\[9\]][9] · [\[10\]][10] · [\[11\]][11]

建筑分形研究指出盒尺度和网格放置需要校准，随机模型在有限尺度也会呈现近似幂律。Lacunarity 用滑窗内质量 `Mₛ` 的相对二阶矩 `Λ(s)=E[Mₛ²]/E[Mₛ]²` 区分疏密分布，补足单一盒计数斜率。它依赖占用率和裁框。独立 Bernoulli 占用率为 `p`、窗口含 `n` 个格时，理论期望对应 `1+(1−p)/(np)`，全空时无定义。用相同占用率或同角色置换作对照才有解释力。材料直方图的 Shannon 熵对重排完全不变，规则棋盘和同配比随机贴面有相同的熵。方向邻接熵或自相关可描述排列，但规则的无关饰件仍可能产生强周期。 [\[12\]][12] · [\[13\]][13] · [\[14\]][14]

Beder 等控制部件数，在 79 人评审的 24 张黑白立面中观察到较低复杂度更受偏好。Aloshan 与 Sanad 在五座利雅得清真寺的立面上发现，细尺度分形维数与感知复杂度的关系强于粗尺度，整体结论受立面样本数和情境限制。两项实验分别观察偏好和复杂度，在它们的刺激范围内均不足以赋予「高复杂度」固定正分。对 NBTCreator，适合保留 1–2、2–4、4–8 格的尺度含义，盒计数和 lacunarity 仅作为已登记构件的探索性描述，用可见表面或角色掩膜，报告网格起点、空间范围及可用尺度。 [\[12\]][12] · [\[15\]][15] · [\[16\]][16]

| 多尺度工具 | 空间定位 | 对既有引擎的增量 | 建议用途 |
| --- | --- | --- | --- |
| 方向残差、Haar 或小波模极大值 | 可定位到檐线、瓦带、窗边的局部响应 | 将当前平均起伏分解到有方向的连续异常段 | 与真实断点配合做异常候选排序 |
| `L₁` 趋势滤波 | 拟合局部剖面并保留少量转折 | 为已声明规则但缺完整模板的剖面提供参照 | 小规模试验，先验证不同坡型与保留折点的行为 |
| 盒计数、熵、lacunarity | 池化后定位较弱，可用滑窗缩小位置 | 量测空间组织与疏密，发现与指定参考的差异 | 控制尺度和占用率的分析项，暂不参与修复排序或评分 |

## 6. 图像差异的可见性与几何证据

SSIM 比较局部亮度、对比与结构，原文的主观对照主要来自压缩图像。Nilsson 与 Akenine-Möller 的分析展示了反直觉的输出。FLIP 为交替观看两幅相同位置的渲染设计差异图，且显式使用观察条件中的每视觉度像素数。三者的比较区分了可复核的图像变化和对节点质量的判断。NBTCreator 如需增加一种视觉提示，可在同源图的固定小窗内试 FLIP，并与现有 RGB 差分、方向边缘及原图对照。输出应表达「这处变化在此视角可见」。参考和候选的差异大小本身不提供好坏方向。 [\[17\]][17] · [\[18\]][18] · [\[19\]][19]

DISTS 结合深层结构和纹理统计，允许一定的纹理重采样差异。Nehmé 等将图像特征比较移到带纹理网格的渲染补丁，验证主要使用压缩失真的模型，人工选主视角也影响结果。Feng 等在 2026 年的重建与生成失真任务中展示了小细节变化对 Chamfer 距离影响弱却能改变感知保真度的样例。这些证据支持用局部、有条件的对照测试感知度量，也揭示了全局距离的平均化风险。Minecraft 的同源材质换皮可能在 DISTS 中相近，但错用了设计指定的材料角色。精确检查材料角色，和估计该变化是否在图中可见，分别用方块状态与图像取证。带模型权重的距离暂宜作为离线盲评基线。 [\[20\]][20] · [\[21\]][21] · [\[22\]][22]

| 方法 | 有效输入 | 适用判断 | 主要限制 |
| --- | --- | --- | --- |
| SSIM 局部图 | 同机位同尺度，经过配准 | 图像结构发生变化的位置 | 局部强边缘、配准和亮度会改变数值 |
| FLIP | 同机位图像、可比的显示参数 | 差异对交替看图有多明显 | 光照、材质和几何都会触发，同分值没有设计语义 |
| DISTS、Graphics-LPIPS | 明确参考与局部渲染 | 有配套真人数据时对照结构与材质感知 | 项目域外训练，细长构件、纹理错配与匀色块仍需测 |
| 现有深度、法线及方块索引 | 绑定相机和模型，拥有足够可见覆盖 | 哪些登记的体素改动进入证据 | 被遮挡时需补拍、用真实几何或保留待评 |

目前已有正交 world ROI、节点方向投票、玻璃单独缓冲和多机位去重覆盖。最有价值的改进是将新信号写回已有节点与实际改动，不重复渲染同类证据。把源/目标变化与相机/配准变化分开。用稳定的世界点或已知改动 ID 合并不同机位的覆盖，同一几何事实可以有多张图作证。遮挡、跨度不足、参考配准不可靠和未知形状分别保留原因。独立概念图只提供注册区域的可见外观参照，几何符合性由实际模型、明确目标或已登记的可接受变体决定。

在研读数使用 25% 的最低覆盖和至少 16 个样本，外观带通与深度起伏分别采用 0.05 和 1/32 格的差异阈值。它们是当前的默认测量配置。可在冻结目标与捕获条件后做两步验证。先用几何未变、仅有允许渲染扰动的重复对照估计各节点类型、尺度和视角的测量波动，再根据能被真人复核的缺瓦、移位等反例设定设计可接受误差。两类阈值保留各自含义。覆盖足够但偏差接近阈值时，可用经对照验证的保守误差带提示补看。共享像素和相邻卷积尺度高度相关，样本数按覆盖解释，评估泛化时以建筑或独立节点组为单位。

## 7. 候选排序与档位证据

Deb 等的 NSGA-II 将非支配排序与多样性控制用于多目标搜索，Geraerts 的路径工作说明「更短」和「净空更大」可构成可见取舍。NBTCreator 的候选已经是离散、可独立验收的小集合，可直接对现有搜索产出的合格补丁做非支配筛选。对每个节点只选择与目标相关、单位明确的指标，例如屋面最大残差与保脊偏差、台面宽深余量、路线最窄余量、改动方块数。先检查保护区域、指定承托、邻块状态、最低操作要求和必要路线，只有合格且所比指标都有证据的候选参与这一轮比较。若 A 在所有适用目标至少和 B 一样好，并在一个目标更好，则 A 支配 B。按当前声明的优先级或改动预算从前沿中展示少量可读取舍。搜索截断时，结论限定在已枚举候选。已有明确偏好时，可用 Mavrotas 的 ε-constraint 思路直接表达，例如「在脊高偏差最多半格的所有可行方案中，选改块最少的一个」，并记录上限变化会使选择在哪些档位切换。 [\[8\]][8] · [\[23\]][23] · [\[24\]][24]

折岸屋面给出实际例子。记录中的两个方案都消除了旧 16 格内部立沿，并保留 87 列原檐边。降低最高点半格改 116 块，保留原最高点改 258 块。如果原最高点是硬要求，只能考虑通过该要求的方案。如果允许下调半格，两个候选在改块量和标高偏差上分别占优。对折岸借还台，已验的 3/16 格薄边将连续可用面从 0.5×2 格恢复到 1×2 格。排序可以显示工作面长宽、收边体积、位置和绑定证据。在声明中要求可见的高低层次时，再对相应的起伏范围做比较。这些项目个案来自在研验收记录，另核对了四份屋面或台面回执与对应落盘模型的 SHA-256。

| 证据状态 | 在候选搜索中的用途 | 在整栋细节报告中的用途 |
| --- | --- | --- |
| 可确定的关系计算 | 已声明的硬约束可拒绝，合格余量可协助排序 | 绑定同一个节点 ID、判据、测量单位、坐标和观察理由 |
| 有参考的局部差异 | 在可见且属于目标的样本上优先复核 | 关联原图、范围与缺证理由，帮助评审核对 0–4 档 |
| 无参考的描述量 | 作为提示或实验对照 | 解释构成或缺少覆盖，保留已有判据语义 |

先把量测作为 `details.<节点>.<判据>` 上的辅助证据。在研接口可带源与几何哈希、目标与方法版本、原版状态规则、节点范围、机位和有效样本信息。回执须能查出分母、发现位置和哪次复验支持结论。旧量表的覆盖率、图像共同采样覆盖率和真人一致性表达不同概念，分别报告。完成独立校准后，再试把部分明确的构造判据转换为机器档位。对「越小越好」的偏差，先由锚例验证单调方向。对落差、间隙、支承面积等有目标范围的量，先计算到允许区间的距离 `e = max(lo−x, 0, x−hi)`。可用 `Pr(Y ≤ g | e) = logistic(θg + βe)` 比较 0–4 有序档位，`g` 取 0 到 3，阈值 `θg` 按档位递增，且 `β ≥ 0` 表示偏差增大时低档概率上升。该模型是待验的本项目方案。仅当留出数据支持该方向、阈值稳定并预先选定错判代价时才输出机器档位，同时保留概率或估计区间及证据不足状态。

## 8. 用缺陷、盲评和修复任务验证收益

GDMC 首年用分别锚定的维度评审整座聚落，并讨论直接优化方块配置或熵的投机风险。Hervé 与 Salge 用聚落级指标与人评对照时，自定审美指标的 Spearman 相关为 0.32。随后在 GDMC 数据上用玩家视域限定抽样，可见方块多样性与聚落美学相关为 0.66。两项分析都是聚落级的探索性联系，后者增加了空间语境，也复用了同一研究场景。MineCEraft 的 2026 预印本把 723 条指令拆成可执行的任务约束，给「多种实现方式均满足设计」提供直接的体素任务先例，它的人类对照只覆盖精简题集。把声明关系与开放式审美分开看，有助于给节点选对真值。 [\[25\]][25] · [\[26\]][26] · [\[27\]][27] · [\[28\]][28]

### 8.1 缺陷与反例成对构造

先复用当前 `building-quality` 回归与在研验收中的源模型、坐标和绑定。为每个正控配一个等面积、等材料比例或等改块量反例，尽量单独扰动一个因素。下表中的既有结果用于构成回归或再核对材料，新增实验须保留独立缺陷标注和完整输入。

| 案例 | 对照 | 评价应能给出的证据 |
| --- | --- | --- |
| 折岸或栖雨屋面 | 同外框下的合法檐边、内瓦带抬高、拱起或有意折线 | 定位真实反坡、长沿和位置，并分辨只改变轮廓或只改变材质 |
| 前檐与回檐 | 同量起伏但托木错位，只缺前檐构件，保留完好的回檐 | 首个建议命中缺失节点。错位和缺量可分别报告。复验不引入邻节点变动 |
| 折岸借还台 | 受保护外沿的厚边、两处薄边、等可用块数但工作面被切开的候选 | 返回最大连续矩形、视线或可达差异和具体占用点 |
| 折岸有序操作路线 | 相同目的地均可达，柜位导致横向绕行或狭窄弯折 | 按步骤指出受影响路段，分别记录距离、站位和净空 |
| 窗台、玻璃与灯 | 允许半格留缝、漏接触、遮挡、纯换材、纯改照明 | 合法留缝不过报，真实漏接可定位，遮挡时标明未覆盖 |
| 留出新建筑 | 极简门槛、声明的偏轴入口、强重复窗跨、同配比乱材或规律堆饰 | 获得合法变体的误报率，并检验是否可用堆饰掩盖一处真实坏缝 |

### 8.2 分开验证档位、定位和改稿结果

1. **档位对齐。** 给真人相同的节点目标、0–4 锚例和实际图像。分别记录部件、收口与可读性档位。再做匿名、左右随机的同源 A/B，允许平局与无法判断。PieAPP 用成对判断学习有参考的视觉偏好，Davidson 在 Bradley–Terry 框架处理平局，两者可借鉴实验设计和胜平负建模。无法判断单独记录有效性原因。用 ordinal Krippendorff α、档位混淆矩阵和评审分歧描述一致性。候选排序报告胜平负预测、带平局的 Kendall τ-b 或配对误判率。 [\[29\]][29] · [\[30\]][30] · [\[31\]][31]
2. **缺陷定位。** 按固定复查预算比较真正缺陷的 `Recall@k`、每栋误报数，以及给定位容差后的区域命中率。接触类记录关系 ID 和世界点，连续面类补掩膜 IoU。给出不同区域、构件和风格的误报，以及有效覆盖和弃权率。校准、模型选择和最终测试按建筑与模板族切分，同源修改、材质变体、镜像和所有机位归同组。另留一种刻意不对称或极简风格检验外推。按建筑聚类报告配对差及区间，数量少时展示逐建筑结果和分歧。 [\[31\]][31] · [\[32\]][32]
3. **改稿收益。** 相同初稿质量、工具、时间或改块预算下，随机平衡当前诊断与新版证据的使用顺序。给同一参与者难度匹配的不同建筑，随后由不知道分组的评审核对「目标已修、设计意图保留、无新增必要路线回归」。主指标用固定预算内关键缺陷修复率，并记录首个有效修复时间、误改、所用证据和复验开销。Guzdial 等在相邻的关卡编辑实验发现，主观编辑容易程度、工具偏好和实测行为可以分离。 [\[32\]][32] · [\[33\]][33]

消融按现有卷积与规则、现有方案加有向接缝和距离证据、再加多目标候选、最后加图像感知信号逐组比较。报告低覆盖时可判定的子集和总样例结果，避免通过多弃权提高表面精度。固定搜索预算下比较候选池的首个合格解、优选方案命中率与重复方案比例。对局部计算记录 p50/p95 耗时、峰值内存和更新范围，变动节点及其邻域的增量结果与完整重算对照。主比较预先锁定「定位召回提升且无显著误报代价」和「固定预算内修复率提高」的具体阈值，再开始最终留出测试。

## 9. 工程优先级与尚待验证的问题

| 顺序 | 可做的最小试验 | 继续采用的证据 |
| --- | --- | --- |
| P0 | 直接复用接触、屋面与工作面回执，补 `缺口率 + 最长缺段 + 坐标`、连片超容差残差、操作余量。先跑前后檐、窗台和台面对照 | 真实缺陷在固定复查预算内更容易找，合法半格缝、短屋檐和极简节点的误报可控 |
| P1 | 把合格候选的工作面余量、屋脊偏差、路线余量和改动量放入现有候选比较，以非支配子集对照当前首选命中及改块排序 | 同预算下能更常提供实际选中的候选，审阅者清楚理解取舍，必要检查依旧能复算 |
| P2 | 用已有遮挡和深度缓冲对照方向小波、局部 FLIP 或参考图感知距离，保留窗口掩膜和已知机位 | 给 P0 和原图之外增加稳定的真人定位收益，尤其是难看到的断带和小型错位 |
| 探索 | 对开放风格建角色匹配的局部参考区间。试 lacunarity、分形或局部持久同调时同时报告占用率、邻接、起点和对照 | 先观察留出建筑上的增量定位或校准收益，再决定它们的产品用途 |

两个已审查案例含较多半格屋面、书架和室内使用节点。对浮空幻想构造、细长格栅、非周期立面及不同资源包，长度、支承和外观证据的适用域仍待验证。参考来自同一作者时，模型可能学会复制某个侧重。应把节点合法变体作为多真值，并记录正式审阅者的不同解释。本次检索范围内，Minecraft 直接文献主要是整座聚落、人类视域或明确建造指令。尚未检索到用真实 Minecraft Java 1.20.1 构造节点、多人锚定档位和固定预算修复结果联合公开验证的量表。这里的优先级来自现有数据接口、数学可解释性和相邻领域实验，本报告未在本工作区实施新量测或重跑在研案例。

## 10. 结论

**RQ1。** 明确的接口接触、方向连续性、连续工作面及有序路线最适合定位声明中的坏接头、断带和操作瓶颈。方向残差和受约束的局部配准可定位同组错位。复杂度与起伏曲线解释变化的尺度及分布，质量判断仍依赖节点角色、意图和合法变体。

**RQ2。** 第一轮把现有检查的缺口、余量和位置接到既有审阅回执。可行候选中的长宽、保脊、距离和改动量用非支配比较呈现取舍。正交差分和感知图像指标按参照、机位和覆盖充当局部观察。自动档位以真人留出校准为前提。

**RQ3。** 用等数量或等材料的受控缺陷和真实留出建筑比较当前方法、直接几何证据与新排序。明确考察坏点是否找准、真人档位是否一致、改稿后目标是否修好，再决定是否调整默认反馈。

## 参考文献

1. Pascal Müller, Peter Wonka, Simon Haegler, et al., “Procedural Modeling of Buildings,” ACM Transactions on Graphics, 2006.
2. Emily Whiting, John Ochsendorf, Fredo Durand, “Procedural Modeling of Structurally-Sound Masonry Buildings,” ACM Transactions on Graphics, 2009.
3. Pedro F. Felzenszwalb, Daniel P. Huttenlocher, “Distance Transforms of Sampled Functions,” Theory of Computing, 2012.
4. Niloy J. Mitra, Leonidas Guibas, Mark Pauly, “Partial and Approximate Symmetry Detection for 3D Geometry,” ACM Transactions on Graphics, 2006.
5. Duygu Ceylan, Niloy J. Mitra, Hao Li, et al., “Factored Facade Acquisition using Symmetric Line Arrangements,” Computer Graphics Forum, 2012.
6. Bea Bleile, Adélie Garin, Teresa Heiss, et al., “The Persistent Homology of Dual Digital Image Constructions,” Research in Computational Topology 2, 2022.
7. Nico Stucki, Johannes C. Paetzold, Suprosanna Shit, et al., “Topologically Faithful Image Segmentation via Induced Matching of Persistence Barcodes,” ICML, 2023.
8. Roland Geraerts, “Planning Short Paths with Clearance using Explicit Corridors,” IEEE ICRA, 2010.
9. Seung-Jean Kim, Kwangmoo Koh, Stephen Boyd, et al., “ℓ₁ Trend Filtering,” SIAM Review, 2009.
10. Ryan J. Tibshirani, “Adaptive Piecewise Polynomial Estimation via Trend Filtering,” Annals of Statistics, 2014.
11. Stéphane Mallat, Wen Liang Hwang, “Singularity Detection and Processing with Wavelets,” IEEE Transactions on Information Theory, 1992.
12. Michael J. Ostwald, “The Fractal Analysis of Architecture: Calibrating the Box-Counting Method Using Scaling Coefficient and Grid Disposition Variables,” Environment and Planning B, 2013.
13. Daniel Hamburger, Ofer Biham, David Avnir, “Apparent Fractality Emerging from Models of Random Distributions,” Physical Review E, 1996.
14. Roy E. Plotnick, Robert H. Gardner, William W. Hargrove, et al., “Lacunarity Analysis: A General Technique for the Analysis of Spatial Patterns,” Physical Review E, 1996.
15. Dilara Beder, Matthew Pelowski, Çağrı Imamoğlu, “Influence of Complexity and Gestalt Principles on Aesthetic Preferences for Building Façades: An Eye Tracking Study,” Journal of Eye Movement Research, 2024.
16. Mohammed A. Aloshan, Ehab Momin Mohammed Sanad, “An Integrated Framework for Architectural Visual Assessment: Validation of Visual Equilibrium Using Fractal Analysis and Subjective Perception,” Buildings, 2026.
17. Zhou Wang, Alan C. Bovik, Hamid R. Sheikh, et al., “Image Quality Assessment: From Error Visibility to Structural Similarity,” IEEE Transactions on Image Processing, 2004.
18. Jim Nilsson, Tomas Akenine-Möller, “Understanding SSIM,” arXiv:2006.13846, 2020.
19. Pontus Andersson, Jim Nilsson, Tomas Akenine-Möller, et al., “FLIP: A Difference Evaluator for Alternating Images,” Proceedings of the ACM on Computer Graphics and Interactive Techniques, 2020.
20. Keyan Ding, Kede Ma, Shiqi Wang, et al., “Image Quality Assessment: Unifying Structure and Texture Similarity,” IEEE Transactions on Pattern Analysis and Machine Intelligence, 2022.
21. Yana Nehmé, Johanna Delanoy, Florent Dupont, et al., “Textured Mesh Quality Assessment: Large-Scale Dataset and Deep Learning-based Quality Metric,” ACM Transactions on Graphics, 2023.
22. Xuelu Feng, Tianyu Luan, Zixin Zhu, et al., “Learning 3D Shape Fidelity Metric from Real-world Distortions,” CVPR, 2026.
23. Kalyanmoy Deb, Amrit Pratap, Sameer Agarwal, et al., “A Fast and Elitist Multiobjective Genetic Algorithm: NSGA-II,” IEEE Transactions on Evolutionary Computation, 2002.
24. George Mavrotas, “Effective Implementation of the ε-Constraint Method in Multi-Objective Mathematical Programming Problems,” Applied Mathematics and Computation, 2009.
25. Christoph Salge, Michael Cerny Green, Rodrigo Canaan, et al., “The AI Settlement Generation Challenge in Minecraft: First Year Report,” Künstliche Intelligenz, 2020.
26. Jean-Baptiste Hervé, Christoph Salge, “Comparing PCG Metrics with Human Evaluation in Minecraft Settlement Generation,” FDG, 2021.
27. Jean-Baptiste Hervé, Christoph Salge, “Automated Isovist Computation for Minecraft,” arXiv:2204.03752, 2022.
28. Sewoong Lee, Risham Sidhu, Julia Hockenmaier, et al., “MineCEraft: Evaluating Language Models as Construction Engineers in the World of Minecraft,” arXiv:2608.28884, 2026.
29. Ekta Prashnani, Hong Cai, Yasamin Mostofi, et al., “PieAPP: Perceptual Image-Error Assessment through Pairwise Preference,” CVPR, 2018.
30. Roger R. Davidson, “On Extending the Bradley-Terry Model to Accommodate Ties in Paired Comparison Experiments,” Journal of the American Statistical Association, 1970.
31. Klaus Krippendorff, “Computing Krippendorff’s Alpha-Reliability,” University of Pennsylvania, 2011，文献于 2013 年更新。
32. David R. Roberts, Volker Bahn, Simone Ciuti, et al., “Cross-validation Strategies for Data with Temporal, Spatial, Hierarchical, or Phylogenetic Structure,” Ecography, 2017.
33. Matthew Guzdial, Nathan Sturtevant, Carolyn Yang, “The Impact of Visualizing Design Gradients for Human Designers,” arXiv:2110.04147, 2021.

返回[文档导航](../README.md)。

[1]: https://course.khoury.northeastern.edu/cs5150f13/readings/muller_buildings.pdf
[2]: https://people.csail.mit.edu/ewhiting/resources/pubs/WhitingOchsendorfDurand-09.pdf
[3]: https://theoryofcomputing.org/articles/v008a019/
[4]: https://graphics.stanford.edu/~niloy/research/approx_symmetry/approx_symm_sig_06.html
[5]: https://www.hao-li.com/publications/papers/eg2012FFA.pdf
[6]: https://arxiv.org/abs/2102.11397
[7]: https://proceedings.mlr.press/v202/stucki23a.html
[8]: https://research-portal.uu.nl/en/publications/planning-short-paths-with-clearance-using-explicit-corridors/
[9]: https://web.stanford.edu/~boyd/papers/pdf/l1_trend_filter.pdf
[10]: https://arxiv.org/abs/1304.2986
[11]: https://www.di.ens.fr/~mallat/papiers/MallatSingDet92.pdf
[12]: https://journals.sagepub.com/doi/10.1068/b38124
[13]: https://journals.aps.org/pre/abstract/10.1103/PhysRevE.53.3342
[14]: https://www.geobabble.org/~hnw/plotnick.pdf
[15]: https://www.mdpi.com/1995-8692/17/2/10
[16]: https://www.mdpi.com/2075-5309/16/2/345
[17]: https://utw10503.utweb.utexas.edu/publications/2004/zwang_ssim_ieeeip2004.pdf
[18]: https://arxiv.org/abs/2006.13846
[19]: https://research.nvidia.com/sites/default/files/node/3260/FLIP_Paper.pdf
[20]: https://arxiv.org/abs/2004.07728
[21]: https://perso.liris.cnrs.fr/guillaume.lavoue/revue/TOG_2023.pdf
[22]: https://openaccess.thecvf.com/content/CVPR2026/papers/Feng_Learning_3D_Shape_Fidelity_Metric_from_Real-world_Distortions_CVPR_2026_paper.pdf
[23]: https://dynamics.org/~altenber/UH_ICS/EC_REFS/MULTI_OBJ/DebPratapAgarwalMeyarivan.pdf
[24]: https://www.sciencedirect.com/science/article/pii/S0096300309002574
[25]: https://arxiv.org/html/2103.14950
[26]: https://arxiv.org/html/2107.02457
[27]: https://arxiv.org/html/2204.03752
[28]: https://arxiv.org/html/2608.28884v1
[29]: https://arxiv.org/abs/1806.02067
[30]: https://www.tandfonline.com/doi/abs/10.1080/01621459.1970.10481082
[31]: https://www.asc.upenn.edu/sites/default/files/2021-03/Computing%20Krippendorff%27s%20Alpha-Reliability.pdf
[32]: https://www.biom.uni-freiburg.de/mitarbeiter/dormann/roberts-et-al-2017-ecography.pdf/at_download/file
[33]: https://arxiv.org/html/2110.04147
