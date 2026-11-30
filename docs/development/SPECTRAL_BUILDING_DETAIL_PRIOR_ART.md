# Minecraft 建筑频域细化的相关研究

检索截至 2026 年 11 月 29 日。

## 摘要

本文调查一种固定 Minecraft 方块网格的局部精修任务。给定白模、风格和构件锚点，对每个 `(x,y)` 沿局部 `Z` 轴编码占据或几何残差，生成可回写并复验的建筑细节。ArchComplete 已用条件扩散把粗体素建筑细化成真实 3D 几何。DECOLLAGE 已把不同建筑样例的细节按区域刷到粗白模。Diffusion-FOF 已将逐射线 Fourier 占据系数用于条件扩散，并测试直接在系数上扩散的版本。Minecraft 的 Dream-Cubed 和 Dirtflow 公开了方块级生成与受控编辑。本文对照各方法的输入约束与生成目标，提出检验频域表示能否改善构件落位和重复节奏的实验。

## 1. 研究问题

本文所说的白模 `B` 与精修版 `Y` 在同一位置和方块尺度对齐。局部坐标由开间、檐线或窗框定义，`Z` 可以沿重复构件排列的方向。核心提案是将 `Y−B` 或其频带编码为目标，用白模、风格、锚点和编辑掩膜做条件，采样多个可回写的候选。风格可以来自明确标签或样例，保护区要求原有完整方块状态逐格保留。单独讨论「从整栋精修样本抽高频后叠加」与「从配对模型学习有条件残差」，因为训练目标不同。

1. **RQ1。** 逐射线 1D Fourier 几何表示、频域扩散或残差扩散有哪些先例？它们在哪个表示上加噪、恢复什么？
2. **RQ2。** 现有建筑或 Minecraft 工作能从已有粗模型生成多少可控几何细节？怎样约束被保留的区域？
3. **RQ3。** 如果将这个方向做成可检验的研究，哪些主张会被现有工作覆盖，哪些比较能检验 FFT 带来的增量？

## 2. 检索与纳入范围

四个视角并行检索，随后按命中的论文题名、引用链及反例补查。建筑方向用 `3D architectural massing geometric detailization conditional diffusion`、`façade style transfer geometry`。几何方向用 `coarse voxel localized stylization detailization`、`wavelet domain 3D residual`。频域方向用 `Fourier occupancy field 1D diffusion`、`complex spectrum FFT conditioned geometry`、`high frequency residual diffusion`。Minecraft 方向用 `Minecraft voxel diffusion edit inpainting architecture white model`、`block state completion schematic style`，并查了 `体素 建筑 细节 频域 扩散`。优先核对作者全文、会议原文、机构存档及作者模型卡，共纳入 2006–2026 年的 26 项资料，包含正式论文、预印本和公开工程模型。检索规模适合回答本项目的近邻问题，覆盖范围以这些来源和检索式为限。

判定相似度时以方法和实验为准。先确定输入来自白模、图像还是噪声，再查加噪对象是空间体素、系数还是隐变量，最后查输出是否真改几何、保护是否可逐块复算。扩散模型用作 2D 教师、训练用频谱损失，以及直接在频谱上采样，分别注明。工程模型卡证明公开了哪些操作，样例展示和开发集自评的证据范围按其原评测说明。

## 3. 先例分布

| 分支 | 组织原则 | 直接可比较的点 |
| --- | --- | --- |
| 建筑粗到细 | 研究对象是建筑，输出房屋体素或建筑表面几何、图像 | 白模条件、真实 3D、开口与既定结构 |
| 可选风格的几何细化 | 主要任务是给已有 3D 形体增添样例或文字风格 | 逐部位控制、风格混合、保形与合法变体 |
| Fourier 与残差生成 | 主要贡献涉及表示、加噪域或细节生成机制 | 逐射线系数、实虚或正余弦、低高频与残差 |
| 原生 Minecraft 建模 | 输入或输出使用游戏的离散方块 | 同尺度编辑、掩膜保留、方块状态与游戏检查 |

按论文的主要贡献归类。ArchComplete 同时涉及建筑与体素扩散，DECOLLAGE 同时展示建筑样例与风格混合，Dirtflow 横跨几何和材料。调研重点是这些交叉点能否拼成同一项经过验证的任务。

## 4. 粗体素建筑细化已有直接先例

**ArchComplete 是建筑任务上最接近的已发表先例。** Rasoulzadeh 等先用 VQ 模型和自回归 Transformer 生成粗建筑，再把条件 DDPM 用在成对的粗细局部 3D 占据块上。训练时向高分辨率目标块加噪，并以低分辨率对应块作条件。整栋可分级从 `64³` 细化至 `512³`，也展示用户给出简化体素后的细化。正式发表资料还描述了重叠块的 3D Gaussian 加权去噪融合。该任务改变采样分辨率，输出是房屋几何占据。作者报告层级误差积累和偶发拓扑不一致，把文字等模态列为后续方向。Minecraft 同一个方块网格的逐块保留、独立风格切换与合法方块状态仍是不同条件。 [\[1\]][1] · [作者机构的正式发表记录](https://www.cg.tuwien.ac.at/research/publications/2025/rasoulzadeh-2025-archcomplete/)

与 ArchComplete 直接生成高分辨率体素相比，Tsai 等先用 2D 扩散逐立面生成外观，再在检测到的窗门等语义区域做 3D 几何细化。Pro-DG 也把建筑分层结构交给扩散，但输出是立面图像，图中可见的窗位重排并不等于写出了新窗洞。更早的 CGA shape 用上下文规则让窗门、露台与栏杆配合，为「现有生成器按锚点放构件」提供工作流对照。前三项的差别在于何时、由哪个模块改变几何，直接影响能否复用到体素写回。 [\[1\]][1] · [\[2\]][2] · [\[3\]][3] · [\[4\]][4]

| 先例 | 条件 | 被生成的量 | 与一跨局部精修的关键差异 |
| --- | --- | --- | --- |
| ArchComplete | 粗建筑体素及局部粗块 | 高分辨率体素占据 | 分级超采样，保形依赖条件；局部检查证据未覆盖方块状态 |
| 3D Synthesis for Architectural Design | 体量、渲染深度、文字 | 扩散生成立面图像，另行改窗门等几何 | 有 3D 输出，体素几何本身未接受扩散 |
| Pro-DG | 输入立面图和程序布局控制 | 编辑后的立面图像 | 可控语义布局，最终证据位于图像域 |
| CGA shape | 体量、形状文法及上下文 | 带构件的建筑几何 | 规则明确指定细节与放置位置，适合检验学习模型的增量 |

## 5. 可选风格和局部形体保留已被分别验证

DECOR-GAN 已展示用给定的粗体素和一个风格代码做局部几何细化。DECOLLAGE 将同一个输入的各部分分配不同样例风格，并让掩膜感知 Pyramid GAN 逐级细化。其训练样例包含建筑，论文与附件提供区域风格混合和保形对照。作者用降采样输出和输入的 Strict／Loose IoU 比较结构保留，仍允许生成形状与输入不同。其方块是二值占据，区域「风格刷子」和部件标签比通用文字更接近本项目的窗台、檐底和端头任务。 [\[5\]][5] · [\[6\]][6]

ART-DECO 与 GeoStyle 都利用文本或参考图像里的生成先验，但修改形体的机制不同。ART-DECO 用预训练多视图图像扩散作 score distillation（SDS）教师，训练一个可复用的 3D 细化网络，推理时由网络直接预测高分辨率密度和颜色。它展示了教堂、宫殿等建筑，其可生成支撑域受膨胀粗体素限制。不同文字风格需要训练相应细化器。GeoStyle 用风格参考图适配扩散先验，再优化现有三角网格的形变，可改变粗轮廓和细节，实验强调源身份和网格语义的保留。二者的约束分别作用在占据支撑域与网格形变，均有助于理解风格控制，但固定格点上的方块状态保护需另行明确。 [\[7\]][7] · [\[8\]][8]

SDFusion 把扩散直接用于三维 TSDF 的隐变量，可组合图像、文字和部分几何条件。相比 ART-DECO 从完整粗形体加细节，SDFusion 在 BuildingNet 的量化任务是按已给下半部补全欠缺形状。对建筑而言，补全和精修都可以输出合理新形体，前者的结果无法单独说明后者可以保住已给的墙、开口和指定方块。 [\[7\]][7] · [\[9\]][9]

| 先例 | 风格条件 | 结构保留的依据 | 与本题最接近的方面 |
| --- | --- | --- | --- |
| DECOR-GAN | 全局的样例风格代码 | 粗形体损失与局部补丁对抗训练 | 一份粗体素可在不同风格下细化 |
| DECOLLAGE | 各区域的样例与部件标签 | 结构损失及降采样占据对照 | 同一建筑可在不同部位混搭真实几何风格 |
| ART-DECO | 以文字定义并训练细化器 | 粗体素膨胀域和轮廓约束 | 可编辑粗建筑代理、多种结构复用同一风格 |
| GeoStyle | 风格参考图像 | 网格拓扑与形变正则 | 风格可体现在三维形状，而非仅颜色 |
| SDFusion | 部分形体、文字或图像等可组合条件 | 以已给几何作条件，测观察区保真 | BuildingNet 建筑补全已有空间隐变量基线 |

## 6. 逐射线 Fourier、系数扩散与残差都有先例

Feng 等的 **Fourier Occupancy Field（FOF）** 对每个 `(x,y)` 的深度占据函数取一维 Fourier 级数的前几项，将正余弦系数作为多通道 2D 场。原工作用网络从图像回归这些系数。**Diffusion-FOF** 则从正面图和预测背面图提取条件，对 FOF 的 `XY` 平面作 Haar 分解并在四个子带上去噪。论文表 4 的 W1／W2 消融还把不经 Haar 的 FOF 条件扩散纳入对比。这已经覆盖「保留 `XY` 邻域，沿 `Z` 表示占据，再学习条件扩散」的主要思路。FOF 取的是连续占据段的截断 Fourier 级数，和对离散方块串用 rFFT 的采样具体形式不同。两个任务都以生成人体几何为目标。 [\[10\]][10] · [\[11\]][11]

Joint2Human 把扩散放在低频 FOF 的 VAE 潜变量，再用确定性增强器补高频。这与 Hui 等早期的 3D 小波方案有共同经验。后者在截断有符号距离场（TSDF）的粗尺度小波系数上扩散，高频细节由粗带条件回归。进一步的 Make-A-Shape 可将选留的粗细小波系数打包进行生成，并展示粗占据体素条件下的整形细化。三者说明「先构整体，再恢复细部」的组织方式已有连续技术路线，细带是否值得随机采样仍取决于目标。同一个可接受窗跨需要多个不同托木或收口方案，可以直接用确定性预测作为基线。 [\[12\]][12] · [\[13\]][13] · [\[14\]][14]

DynamicTree 给定静态体素树形，对每个稀疏体素内的三轴位移沿**时间**做 1D FFT，将保留复数频率分量的实虚部作为条件扩散目标。这个实验支持「给定三维形体生成复谱」可行，其逆变换得到运动。图像超分的 SRDiff 已在低分辨率图上采样空间残差并回加，HDW-SR 在此类残差扩散中引入小波高频引导。它们接近提案的训练目标，但数据提供的是图像的粗细对照或运动场。建筑中的占据新增、方块状态、接面和净空还需对应的真值。 [\[15\]][15] · [\[16\]][16] · [\[17\]][17]

FrDiff 已在图像去雾中对 FFT **幅度残差**做条件扩散，另用注意力修正相位。Deka 等则给三维形状补全网络加入 3D FFT 的实虚特征变换，逆变换后把结果加回特征。这里分别覆盖「频谱残差采样」和「三维复谱残差处理」，实际任务分别是图像去雾与固定网络补全。Falck 等的预印本进一步改变逐频加噪强度，发现高频占优的合成数据有收益，标准图像基准总体相近。这说明调整频带是有依据的假设，收益取决于数据与评价指标。 [\[18\]][18] · [\[19\]][19] · [\[20\]][20]

| 先例 | 频率的轴或域 | 实际加噪／预测内容 | 如何理解与本题的距离 |
| --- | --- | --- | --- |
| FOF | 沿空间深度 `Z` 的逐射线 Fourier | 无扩散，回归截断系数 | 表示最接近，目标为整形重建 |
| Diffusion-FOF | `Z` Fourier，主方法另在 `XY` 做 Haar | 四个 Haar 子带，消融中有直接 FOF 扩散 | 表示与条件扩散都近，条件为视图，生成整形 |
| Joint2Human | 深度 Fourier 系数 | 低带潜变量扩散，高带确定性预测 | 能直接对照「高带也随机采样」的必要性 |
| NWD／Make-A-Shape | 3D TSDF 小波 | NWD 粗带扩散、细带回归，Make-A-Shape 扩散打包的粗细系数 | 可借作局部表示和粗形体细化基线 |
| DynamicTree | 体素内沿时间的位移 FFT | 给定静态树和频率，扩散位移复谱 | 谱实虚建模接近，物理量与轴不同 |
| SRDiff／HDW-SR | 空间图像残差，后者增加小波引导 | 基础预测与目标之间的残差 | 加回残差的先例，目标是图像超分 |
| FrDiff／Deka 等 | 图像特征的幅度谱／三维复数特征谱 | 前者扩散对齐后的幅度残差，后者确定性变换和叠加特征 | 频域残差与复谱形状处理均已有实例 |
| EqualSNR | 图像的 Fourier 域 | 逐频缩放噪声，去噪网络在空间域运行 | 高频收益需结合数据条件验证 |

## 7. Minecraft 已有原生生成与受控编辑

在 Minecraft 建筑风格上，SIGI 从样例建筑推断 3D 构件和文法规则，能重组局部相似的新建筑。Merino 等的结构／风格双码本则允许互换 Minecraft 地形的局部风格，展示了在一定程度上保留几何的着色和修改。两项工作分别把「风格」落在构件组合和地形特征上。前者能作为建筑案例先例，后者不能直接推及窗口、檐口的可执行细节。 [\[21\]][21] · [\[22\]][22]

Scaffold Diffusion 在 3D-Craft 的房屋上以输入二值占据为条件，只在已占位置预测离散方块类别。同一轮廓可以出多种方块配置，但无法靠该阶段增添几何凸出或挖走占据。Dream-Cubed 将离散或连续方块嵌入扩散用于区块生成及掩膜补全，可在已知区域注入或保留模型词表内的方块。其自然数据来自 Java 1.12.2，主要实验覆盖地形与生物群系，作者指出补全可能忽略上下文。两者给出了严格条件的不同做法。一个固定所有占据位置，另一个允许在可写区改变形状。 [\[23\]][23] · [\[24\]][24] · [Dream-Cubed 的 NeurIPS 目录](https://neurips.cc/Downloads/2026)

**Dirtflow v0 是操作方式上最接近的公开工程。** 模型卡记录了文字、既有完整方块状态和可写／只读区条件。两阶段 flow 先提议占据，再赋予 Java 1.21.11 的具体方块状态，包括楼梯方向。引擎还原选区外的原方块，组内补全／修补仍可改已有方块。其薄弱点在模型卡中有具体说明，例如材质偏离提示，开发样例的观察为小规模、非盲 AI 评审，合法状态也无法单独证明建筑可用。MineCEraft 给另一侧提供了更接近验收的证据。该预印本以规则自动核对 Minecraft 建造指令，包括所需几何、材料和出口可达。它的输入输出契约与可编程验证可以借鉴，本项目仍需专门的局部精修对照。 [\[25\]][25] · [\[26\]][26]

| Minecraft 先例 | 保留什么 | 生成什么 | 到檐口任务还缺的证据 |
| --- | --- | --- | --- |
| SIGI／地形双码本 | 局部构件规则或地形结构特征 | 新布局或换风格的区块 | NBT 白模的指定位置逐格保护与节点复验 |
| Scaffold Diffusion | 所有输入占据位置 | 对应位置的方块类别 | 允许增删占据时的风格几何控制 |
| Dream-Cubed | 按掩膜保留词表内的已知输入 | 缺失区块的合法词表项 | 能否沿着作者给出的窗轴、檐线和接面补细节 |
| Dirtflow v0 | 选区外完整状态，选区内允许改动 | 同尺度几何及完整的合法方块状态 | 已声明的选区内保护要求与频域增量验证 |
| MineCEraft | 由具体任务声明并检查 | 可验证的局部或整体建造结果 | 配对白模、风格变体和多人细节偏好数据 |

## 8. 哪些研究主张还站得住

**「给粗体素建筑加细节」「给局部赋风格」「沿 Z 编码再扩散」都有直接先例。** 目前核实的证据尚未覆盖下述完整组合。在 Minecraft Java 的固定方块网格上，从同源白模与精修样本学习、有明确构件锚点和逐格保护约束、用沿开间的复数 Fourier 残差采样候选，最后用接面、状态和位置验证并与空间域公平比较。这个结论限定在检索过的论文和项目。换用 Minecraft 或加入 FFT 只是问题设定和模型选项。只有比较结果能支持频域表示让跨开间节奏更准确、用更少样本达到同等合法率，或带来更丰富的合格风格变体。 [\[1\]][1] · [\[6\]][6] · [\[11\]][11] · [\[23\]][23] · [\[25\]][25]

高通假设可在训练前检验。对每条 `Z` 线，残差的直流分量正比于 `Σz(Y−B)`。例如白模里净添一块托木，该线的残差总和增加，完整残差就含直流。先把精修真值的高频原样回加，观察在连续场、阈值解码及约束检查各阶段能恢复多少真值细节。空间掩膜和离散写回会改变频谱。保护区逐格写回因而比冻结低频更能保证既有结构。全保留的实信号 rFFT 是可逆表示，半谱仍携带完整实值自由度。把 FFT 换入流程的增益要与截频、频率权重、方向条件和网络结构分开检验。方块 ID 是类别，几何可编码占据或有符号距离，材质及楼梯等状态宜在方块解码中处理。

| 最小对照 | 控制什么 | 可回答的问题 |
| --- | --- | --- |
| 项目已有参数化／样例放置 | 同入口锚点、可改范围和样例来源 | 扩散是否比部件搜索提供更多合格的风格变化 |
| 空间域条件残差扩散 | 同一批配对、掩膜、风格条件、相近参数与计算量 | 在这些预算下，FFT 是否增加样本效率或重复一致性 |
| 复数 rFFT 完整残差与高通残差 | 同一局部坐标及解码，分别保留全部频率或受控频带 | 增益来自频域、截频还是只在主导频点加重约束 |
| 局部 Haar 或空间残差加 FFT 损失 | 同一可编辑区、网络容量及评估 | 波形局部性或频率辅助损失是否已达到相同结果 |

可先从两种风格的直檐做起，以转角和未见开间作留出。以同一方案给定多个可接受精修为目标。统计保护区和必要开口改动、合法接面及真实状态比例、在相同候选数下的合格多样性。再匿名比较风格可辨识度和玩家近景是否能读出端部做法。报告按原建筑或模板族分组，并记录同方位、旋转到共同局部轴、跨方向三种条件。频谱损失和相似度是解释证据的一部分，实际方块差异及渲染需要能回查。 [建筑细节量测与盲评研究](BUILDING_DETAIL_METRICS_RESEARCH.md)

## 9. 结论

**RQ1。** FOF 和 Diffusion-FOF 已覆盖逐射线 Fourier 及系数条件扩散，Joint2Human 已对同表示做高低频分工，SRDiff 和 HDW-SR 已验证残差加回思路。原始提案的频域步骤有足够接近的复现参照。

**RQ2。** 建筑任务可直接比较 ArchComplete 的条件上采样和 DECOLLAGE 的局部风格刷子。Minecraft 中 Dirtflow 与 Scaffold Diffusion 分别提供选区外逐块保留、占据位置不变的先例。两类保留约束可作为验证基线。

**RQ3。** 在本次范围内尚无已核实工作给出「已登记锚点的同尺度建筑精修、频域与空间域配对对照、原版几何与状态复验」的完整证据。若要推进，首先测真实配对残差的频带可重建上限，然后检验同预算下合格候选是否更好。这里的差异是可检验的研究问题，目前没有实验结果支持性能或新颖性保证。

## 参考文献

1. Shervin Rasoulzadeh, Mathias Bank Stigsen, Iva Kovacic, et al., “ArchComplete: Autoregressive 3D Architectural Design Generation with Hierarchical Diffusion-Based Upsampling,” Computers & Graphics, 2025.
2. I-Ting Tsai, Bharath Hariharan, “3D Synthesis for Architectural Design,” WACV, 2025.
3. Aleksander Plocharski, Jan Swidzinski, Przemyslaw Musialski, “Pro-DG: Procedural Diffusion Guidance for Architectural Facade Generation,” Computer Graphics Forum, 2026.
4. Pascal Müller, Peter Wonka, Simon Haegler, et al., “Procedural Modeling of Buildings,” ACM Transactions on Graphics, 2006.
5. Zhiqin Chen, Vladimir G. Kim, Matthew Fisher, et al., “DECOR-GAN: 3D Shape Detailization by Conditional Refinement,” CVPR, 2021.
6. Qimin Chen, Zhiqin Chen, Vladimir G. Kim, et al., “DECOLLAGE: 3D Detailization by Controllable, Localized, and Learned Geometry Enhancement,” ECCV, 2024.
7. Qimin Chen, Yuezhi Yang, Yifan Wang, et al., “ART-DECO: Arbitrary Text Guidance for 3D Detailizer Construction,” SIGGRAPH Asia, 2025.
8. Changwoon Choi, Hyunsoo Lee, Clément Jambon, et al., “Image-Guided Geometric Stylization of 3D Meshes,” CVPR, 2026.
9. Yen-Chi Cheng, Hsin-Ying Lee, Sergey Tulyakov, et al., “SDFusion: Multimodal 3D Shape Completion, Reconstruction, and Generation,” CVPR, 2023.
10. Qiao Feng, Yebin Liu, Yu-Kun Lai, et al., “FOF: Learning Fourier Occupancy Field for Monocular Real-Time Human Reconstruction,” NeurIPS, 2022.
11. Yuanzhen Li, Fei Luo, Chunxia Xiao, “Diffusion-FOF: Single-View Clothed Human Reconstruction via Diffusion-Based Fourier Occupancy Field,” CVPR, 2024.
12. Muxin Zhang, Qiao Feng, Zhuo Su, et al., “Joint2Human: High-Quality 3D Human Generation via Compact Spherical Embedding of 3D Joints,” CVPR, 2024.
13. Ka-Hei Hui, Ruihui Li, Jingyu Hu, et al., “Neural Wavelet-domain Diffusion for 3D Shape Generation,” SIGGRAPH Asia, 2022.
14. Ka-Hei Hui, Aditya Sanghi, Arianna Rampini, et al., “Make-A-Shape: a Ten-Million-scale 3D Shape Model,” ICML, 2024.
15. Yaokun Li, Lihe Ding, Xiao Chen, et al., “DynamicTree: Interactive Real Tree Animation via Sparse Voxel Spectrum,” CVPR, 2026.
16. Haoying Li, Yifan Yang, Meng Chang, et al., “SRDiff: Single Image Super-Resolution with Diffusion Probabilistic Models,” Neurocomputing, 2022.
17. Chao Yang, Boqian Zhang, Jinghao Xu, et al., “HDW-SR: High-Frequency Guided Diffusion Model based on Wavelet Decomposition for Image Super-Resolution,” CVPR, 2026.
18. Chengxu Liu, Lu Qi, Jinshan Pan, et al., “Frequency Domain-Based Diffusion Model for Unpaired Image Dehazing,” ICCV, 2025.
19. Pallabjyoti Deka, Saumik Bhattacharya, Debashis Sen, et al., “3D Shape Completion using Multi-Resolution Spectral Encoding,” WACV, 2025.
20. Fabian Falck, Teodora Pandeva, Kiarash Zahirnia, et al., “A Fourier Space Perspective on Diffusion Models,” arXiv:2505.11278, 2025，核对 v1。
21. Gillis Hermans, Thomas Winters, Luc De Raedt, “Shape Inference and Grammar Induction for Example-based Procedural Generation,” arXiv:2109.10217, 2021.
22. Tim Merino, Yifan Zhang, Julian Togelius, “Procedural Content Generation in Minecraft via Disentangled Representation Learning Models,” EXAG/INT at AIIDE, 2025.
23. Justin Jung, “Scaffold Diffusion: Sparse Multi-Category Voxel Structure Generation with Discrete Diffusion,” SPIGM Workshop at NeurIPS, 2025，核对 arXiv v3。
24. Tim Merino, Sam Earle, Ryunosuke Iwai, et al., “Dream-Cubed: Controllable Generative Modeling in Minecraft by Training on Billions of Cubes,” NeurIPS Evaluations and Datasets Track, 2026，方法依据 arXiv v1。
25. IvanBanny, “Dirtflow v0,” 作者模型卡及公开实现，2026。
26. Sewoong Lee, Risham Sidhu, Julia Hockenmaier, et al., “MineCEraft: Evaluating Language Models as Construction Engineers in the World of Minecraft,” arXiv:2608.28884, 2026。

返回[文档导航](../README.md)。

[1]: https://arxiv.org/html/2412.17957v2#S4.SS3
[2]: https://openaccess.thecvf.com/content/WACV2025/papers/Tsai_3D_Synthesis_for_Architectural_Design_WACV_2025_paper.pdf
[3]: https://onlinelibrary.wiley.com/doi/10.1111/cgf.70487
[4]: https://course.khoury.northeastern.edu/cs5150f13/readings/muller_buildings.pdf
[5]: https://openaccess.thecvf.com/content/CVPR2021/papers/Chen_DECOR-GAN_3D_Shape_Detailization_by_Conditional_Refinement_CVPR_2021_paper.pdf
[6]: https://www.ecva.net/papers/eccv_2024/papers_ECCV/papers/05580.pdf
[7]: https://arxiv.org/html/2505.20431v3
[8]: https://openaccess.thecvf.com/content/CVPR2026/papers/Choi_Image-Guided_Geometric_Stylization_of_3D_Meshes_CVPR_2026_paper.pdf
[9]: https://arxiv.org/abs/2212.04493
[10]: https://arxiv.org/abs/2206.02194
[11]: https://openaccess.thecvf.com/content/CVPR2024/papers/Li_Diffusion-FOF_Single-View_Clothed_Human_Reconstruction_via_Diffusion-Based_Fourier_Occupancy_Field_CVPR_2024_paper.pdf
[12]: https://arxiv.org/abs/2312.08591
[13]: https://arxiv.org/abs/2209.08725
[14]: https://arxiv.org/html/2401.11067#S8.SS5
[15]: https://openaccess.thecvf.com/content/CVPR2026/papers/Li_DynamicTree_Interactive_Real_Tree_Animation_via_Sparse_Voxel_Spectrum_CVPR_2026_paper.pdf
[16]: https://arxiv.org/abs/2104.14951
[17]: https://arxiv.org/abs/2511.13175
[18]: https://arxiv.org/abs/2507.01275
[19]: https://openaccess.thecvf.com/content/WACV2025/papers/Deka_3D_Shape_Completion_using_Multi-Resolution_Spectral_Encoding_WACV_2025_paper.pdf
[20]: https://arxiv.org/html/2505.11278v1
[21]: https://arxiv.org/html/2109.10217
[22]: https://ceur-ws.org/Vol-4090/paper12.pdf
[23]: https://arxiv.org/html/2509.00062v3#S4
[24]: https://arxiv.org/html/2604.22847v1#S5
[25]: https://huggingface.co/IvanBanny/dirtflow-v0
[26]: https://arxiv.org/html/2608.28884v1#S4
