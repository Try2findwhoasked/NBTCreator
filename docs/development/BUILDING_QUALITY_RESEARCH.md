# 提升 NBTCreator 整栋建筑效果的研究与实验建议

## 摘要

这份调研关注 Minecraft Java 1.20.1 建筑生成。结合创作反馈，当前优先处理两项具体问题：入口、窗跨和檐口经常只有主体，半砖和其他细件的意外浮空又主要靠逐张看图发现。建议给代表节点生成实际可安装的细部，并从落盘方块状态核对它们与宿主的接点，把问题坐标、预期关系和可改范围直接交给制作 Agent。已有细节程度诊断适合辅助挑选检查部位，纹理图用来判断完成后的构造是否读得出来。整栋体量、剖面和沿路视线仍有独立价值。本文将这两项细部改动作为第一轮对照，建筑效果及时间收益待实测。

## 1. 现有能力与研究问题

本调查同时检查了当前工作树 `f0fec35` 和本地 `main` 的 `a438107`，以 `main` 的能力作为建议的基线。`main` 已有整栋规划与布局候选、语境立面、地形选址、物件关系锁、初稿双候选、推荐审阅机位、同机位匿名 A/B、失败回放及局部续版。局部配方也已能共享参数。例如 `bay_compile` 的拱形参数同时驱动窗框、拱套和券顶。已有能力见 `main` 上的 `docs/archive/releases/RELEASE_5.2.0.md`、`references/whole-building-planning.md` 与 `references/architectural-bays.md`，后两份文件位于活动引擎 Skill 下。

截至本次查阅，`main` 上 `docs/development/BUILDING_GENERATION_BENCHMARK.md` 的最新记录是 2026 年 11 月 24 日的归卷阁夹具回放。四条任务覆盖活动、梯口、错误操作侧和三格局部修改。两组脚本操作者最终均为 4/4，第一批四对图像逐像素相同。另一次回放成功生成有差异的候选，真人评审与真实 Agent 对照仍待实测。另有检查量表与人工审阅绑定的[整栋质量反馈设计](BUILDING_QUALITY_FEEDBACK.md)。

1. **RQ1** 怎样让初稿具有符合用途和构造的细部？主空间、剖面和立面可以提供哪些约束？
2. **RQ2** 怎样从实际方块状态定位浮空等缺陷，并在纠正时保住已有几何和用途？
3. **RQ3** 怎样分别验证细部是否更完整，几何问题是否更快定位和修复？

## 2. 检索与取证

检索于 2026 年 11 月 28 日完成。使用学术检索和网页检索，三条并行检索线分别关注建筑表达、修改反馈、验收方法。由 `procedural modeling / consistent buildings`、`Minecraft building / voxel editing / visibility`、`settlement judging / minimal-change evaluation` 起查，再追查相互引用、近期预印本及对常用代理指标的反证。纳入 17 篇原始研究，时间范围 2001–2026 年，核对作者、出版信息、摘要及关键结论的正文证据。保留案例演示、受控实验和竞赛分析各自的适用范围。检索是定向的，未建立穷尽性文献库，也未复现论文实验。

## 3. 按工作流中的决策区分方法

| 阶段 | 要作的决定 | 对应证据 | 优先检验的空缺 |
| --- | --- | --- | --- |
| 细部生成 | 每种空间中哪些部位需要做，采用什么构造 | 任务书、区域角色、节点配方、装配后的回读 | 已有诊断报出欠缺后，Agent 能否补出可安装且有作用的构件 |
| 设计初稿 | 哪里应突出，哪些几何关系由同一设计决定 | 体块、剖面、开口、跨部位依赖和编译回读 | 同等预算下，提前决定主次能否减少整栋返工 |
| 沿路体验 | 玩家在什么时候看见入口、下一站与主景 | 可走路线、有序视线采样、玩家眼位实图 | 两案都走得通时，玩家能否更早读懂去向，空间展开是否符合意图 |
| 精修 | 问题来自几何还是表现，哪些位置需要修改 | 局部剖面、方块与墙层差异、同机位前后图 | 问题解决后，接头与已经确认的路线能否一起通过复验 |
| 验收 | 建筑是否更符合任务、是否值得额外投入 | 硬性检查、匿名真人偏好、修订成本及诊断反例 | 改善能否跨用途与风格重现，评审能否指出具体理由 |

分类按每项研究直接支持的决策。视线也可用于验收，几何反馈也可指导初稿。下文按它们在项目中最早能减少返工的环节讨论。

## 4. 让主空间同时决定剖面和外观

Müller 等人的 CGA 从体量递进到立面与细部，Schwarz 与 Müller 的 CGA++ 进一步让分开生成的形体共享决定，例如连桥两端对齐楼层。Tutenel 等人把这类协调延伸到室内，以共享语义协调窗、隔墙、家具等模块。Creative Agents 在 Minecraft 创意建造中先产生文字或图像构想，再执行建造，实验支持前置构想在其任务中的价值。前两类方法示范了跨构件约束，Minecraft 实验考查了前置表示的作用。整栋建筑的内外一致性及盲评收益仍需在 NBTCreator 验证。[1][r1] [2][r2] [3][r3] [4][r4]

| 研究 | 共享的信息 | 结果可支持的判断 |
| --- | --- | --- |
| CGA | 体量、屋面与立面细分 | 由粗到细组织复杂外壳可行 |
| CGA++ | 多形体的关系与操作时序 | 相隔的构造可以在同一规则里协调 |
| Generating Consistent Buildings | 房间、外窗、室内家具及约束 | 专门生成模块可以受共同空间语义约束 |
| Creative Agents | 任务对应的文本或图像目标 | 在其 Minecraft 任务里，建造前形成目标有实验支持 |

**项目试验。** 先做两个低细节、可走查的方块体量方案，共用现有配方。举例说，山坡档案馆的一案把公用阅览厅布置为通高主厅，楼梯沿侧面展开。阅览厅顶界和窗洞带同时约束侧窗与外墙，楼梯平台标高同时约束回廊开口与栏杆，主厅和侧翼分别决定主、次屋面。另一案可将主厅与入口分置在错层，保留相同的功能要求。由同一批方块模型出远景、纵剖和入口图，先选空间决定，再投入装饰预算。临时调整主厅层高一格，回读窗、平台、屋面交接。对于应跟随的构件，检查是否随之更新或明确报告几何冲突。对于有意错位的构件，在方案中保留原因和复验机位。

与已有 `design_ref` 和单跨联动的差别在于，这次只试一条贯通独立配方的关系，让它直接约束候选生成及回读，例如让同一平台标高驱动开间、栏杆和室内收口。先用现有方案字段、参数与接口表达。记录每栋的内外矛盾、进入细化前的重选及最终修订时间。体量预选可能偏向规整构型，空间意图清楚的偏心或自由造型同样应能进入试验。

## 5. 沿玩家路线审查空间主次

Turner 等人用可见性图描述建筑各点间的视线关系。Salge 与 Hervé 把可视域计算移到 Minecraft，得到一些与竞赛评价相关的特征，同时其样本中的开敞程度与美观度并未呈正相关。Gath-Morad 等人的多层桌面 VR 实验进一步观察了人的行为。69 位参与者中，能否看到目的地与抵达扶梯前的犹豫和抬头搜索有关。合在一起，这些工作支持检查具体目标从何处可见，把是否引人去往下一站与是否带来预期的空间展开交给玩家验证。[5][r5] [6][r6] [7][r7]

| 方法 | 观察单位 | 适用证据 |
| --- | --- | --- |
| 可见性图 | 观察点之间的几何关系 | 比较视线关系和空间配置 |
| Minecraft 可视域 | 眼位周围可见体素 | 在原生方块环境中定位遮挡与开敞变化 |
| 多层 VR 寻路实验 | 人沿路线的视线和动作 | 观察目标可见性与转向、犹豫的关系 |

**项目试验。** 选一条已有的 `activities` 必经路线，登记两条有先后顺序的预期。比如“进门前能认出楼梯方向”“在第一段平台转弯后才看见完整阅览厅”。用落盘模型的可站位置和真实来向采样，记录首次可见处、连续可见段、是否在视场内及遮挡坐标。允许目标有意晚出现。用三到五张按顺序排列的玩家眼位实图复核拐点，把玻璃、栏杆、未知方块形态等需要人工判断的位置标出来。推荐机位回答已登记目标在哪里拍得清楚，沿路检查还回答玩家走到哪里时看得见它。先比较都可通行的两种走法或两版布局，再邀请人回答转弯前是否能判断下一站、有无预期的空间展开。设计预期可随建筑类别而异，例如公共服务入口与探索型遗迹可采用不同的显露时机。

## 6. 把视觉意见落到一次可复验的修改

SceneCritic 对室内摆放的实验中，图像反馈在部分方位判断上优于启发式反馈，符号检查同时给出了可追溯的对象关系。Long 等人控制是否展示几何差异报告，在 30 个室内重建任务上观察到三种模型中两种的首次到最终几何改进显著增加，第三种结果的置信区间包含零。PrEditor3D 用三维编辑范围与合并处理二维遮挡和边界接合。Dream-Cubed 则在 Minecraft 原生方块中演示固定已知格再补全，人工偏好实验使用自然地形块，建筑实验的压缩词表也丢失了按钮、活板门等细部。图像适合提问，原生几何适合检查改动范围，接头和功能需要用产物独立复验。[8][r8] [9][r9] [10][r10] [11][r11]

| 方法 | 能提供的证据 | 迁移限制 |
| --- | --- | --- |
| SceneCritic | 对象关系、方位和重叠等可追查的证据 | 室内布置，主要使用作者定义的空间量表 |
| Long 等人的差异报告 | 把偏差较大的对象与位置直接交给 Agent，匹配对照出现部分收益 | 同一数据集和评测环境，报告在这些房间上设计 |
| PrEditor3D | 三维区域控制和边界接合 | 研究对象是有限尺度的网格模型 |
| Dream-Cubed | 受固定方块条件约束的局部填充 | 以 32³ 块为生成单元，旧版压缩词表及自然地形偏好实验 |

**项目试验。** 复用问题 ID、制作源哈希、关系锁、保护和逐格差异，为每次修改明确一处可写构件及需要共同修改的接头。对“背檐看起来像贴条”，先把同机位材质图和带方块尺度的侧剖放在一起。剖面如果已有退深，就只比较一项材质或边缘处理。确有几何问题时，候选只改指定檐段与声明的转角接头。回读保留区内的方块状态及墙层，复验接头的连续性和受影响的路线，再看同机位实图及一个能看到接头的新角度。这样能区分“数值改到位”“看起来改到位”和“邻近部位跟着坏了”。已有候选、差异与失败回放可以作为输入和输出。[精修工作流](../../.agents/skills/minecraft-nbt-modeler/references/refinement.md) · [局部细节控制](../../.agents/skills/minecraft-nbt-modeler/references/detail-control.md) · [大型建筑复盘中的阴刻案例](LARGE_MODEL_ROADMAP.md)

## 7. 用真实对照判断建筑有没有变好

MineCEraft 用可程序验证的条件测施工要求，MineAnyBuild 同时测开放世界中的空间规划与创意，若干任务使用模型评审。GDMC 首年由评委进入世界看现场，报告的评分平均两两相关为 0.51，八名评委中七名同意总冠军。其后对评语的分析发现，评委会考虑用途是否清楚、主题是否连贯，以及与现实经验的联系。Hervé 与 Salge 对自动指标的研究只在特定统计量中得到一些与人评相关的结果。VisMin 则表明单独扰动相对位置等关系，可以构成针对视觉评审的受控题。把可执行条件、人的选择和定位对错放进同一试验，可以检验建筑产出及模型给出的审阅意见。[12][r12] [13][r13] [14][r14] [15][r15] [16][r16] [17][r17]

| 要判断的量 | 最小记录 | 建议的对照 |
| --- | --- | --- |
| 成品是否可用 | 必经路线、操作面、越界和明确保护项 | 两组按同一规则回读，保留失败与未验证状态 |
| 哪版更符合设计 | 真人盲评胜、平、负，附能指出位置的理由 | 同任务书、同机位及照明，打乱呈现顺序，按任务报告 |
| 审阅能否找到原因 | 判对、漏报、误报与证据不足 | 相同模型只制造一处关系错误，同时放入原样、合法变体和同源重复图 |
| 提升是否值得 | 生成与返工耗时、模型调用、重写方块数、首轮与最终证据 | 同候选、调用和人力预算，分别记录实际消耗 |

试验可沿用现有匿名图包和回放。可从自有优质建筑取一组最小差异题，例如只错开背檐转角一格，或只把玩家需要在岔口看见的梯口遮住，同时保持静态路线通过。加入一个设计明确允许的非对称变体。另留一处独立评审机位，测作者和 Agent 是否只优化了常用截图。真人填写偏好与原因，视觉模型提供待核实的位置，程序报告实际几何。各自按任务汇总。小样本报告逐例胜负与分歧，后续按建筑任务做重复试验。

## 8. 先试做细部生成与浮空定位

### 补足可安装的细部

截至 2026 年 11 月 28 日，现有 `spatial-detail-design.md` 已明确门窗、墙顶和功能节点的造型要求。另一个本地 `feat/detail-diagnostics` 工作树的未提交实现，已能在固定正交尺度下比较 1–2 格和 2–4 格的细节程度，并区分纯外观差异、轮廓缺失与错位。该工作树的试验记录中，砂岩与工业两组留出场景的四种反馈组合都修复了预设缺陷，未观察到修复率差异。这个结果适用于当时的两栋留出场景和回合预算。新的试验应直接给生成器提供可用的构造选择，并让诊断辅助定位。参见[空间与细部设计](../../.agents/skills/minecraft-nbt-modeler/references/spatial-detail-design.md)。

先从一跨窗、一段檐口和一处入口取三个代表节点。每项只写本任务需要的结构角色、可用深度、宿主和预期接点。例如窗跨有凹进窗洞、窗台和侧框，台沿接到窗下墙；檐口有主体、檐下收边和转角，托件接到檐底及墙身；入口按用途安排门套、门槛与站位，保留通行净空。已有参数化配方与资产安放可承担实际生成。首件检验尺寸、接点和通路合格后，再按需要铺到重复开间。端头和转角单独按几何处理。可在清单里写明哪些区域有意留白，复核时允许完整、局部实现和缺失三种结果。墙面较平时先问窗台、分层或连接是否缺失。纹理频带可供定位，复杂度仍按实际构造及视觉取舍判断。

### 从 SNBT 回读定位浮空

活动引擎的 `collision_cells` 已能解析整块、上下半砖和按朝向及形态变化的楼梯，用 `state_support` 可区分精确接触与未知形态。`main` 的对象图也已有 `attach`、具名接口与关系锁。优先在已有构件契约和局部续版中复用它们。新增能力是从候选读回状态，统一给 Agent 定位**指定接点失效**，并提示编辑范围内可能遗漏声明的孤立细件。无需等到出图才能检查这两类问题。[跨间构件与真实接触](../../.agents/skills/minecraft-nbt-modeler/references/architectural-bays.md)

例子中，`(8, 7, 12)` 的上半砖预期接到左侧 `(7, 7, 12)` 的下半砖。两格在网格中相邻，实体分居上下半层，侧面实际接触面积为零。回执应给出部位 ID、两侧坐标及完整状态、预期接触方向、实测接触面积和当前候选版本。根据窗口轮廓与许可范围，可以试改半砖上下型、移动细件或改用合适的接头。每个候选回读原问题，检查受影响的接头、保护区和路线。悬挑可以沿水平方向接到宿主，吊饰可以从上方连接。对明确声明的必要接点，证实失接应阻止该候选进入后续审阅。未声明接点的孤立件作为待核查项。有意浮空的造型按局部意图放行。遇到未知碰撞形态、无法追到锚点的读取边界或不足的邻域范围，报告证据不足，并给局部补图或扩大读取范围的依据。

编辑时先验改动方块与相邻接点。候选碰到连续饰带或接触链延伸出局部范围时，再查到已声明宿主或者保留待核查状态。检查通过后，使用已有局部渲染绑定生成实图。常规问题可直接按坐标定位和复验，图片集中看整体构图、材料层次、接头的可读性以及几何无法确认的部位。

### 在同一段立面上验证两项收益

| 对照组 | 细部生成 | 浮空定位 |
| --- | --- | --- |
| A | 按现行要求制作 | 按现有审阅流程修正 |
| B | 增加节点清单与可直接安装的配方 | 按现有审阅流程修正 |
| C | 按现行要求制作 | 增加落盘接触诊断和坐标化返工 |
| D | 增加节点清单与可直接安装的配方 | 增加落盘接触诊断和坐标化返工 |

所有组从同一粗稿、需求、可用资产与固定机位起步，给同一模型、相同调用和人工时间上限。已有的细节程度提示如使用，应提供给所有组。先测一段真实立面，再在不同风格的留出立面复跑。窗台或檐口的实验用例包含正确变体、单个浮空半砖、彼此连着却整体失接的一组半砖、半砖方向错配，以及允许的壁挂、悬挑和有意浮空。B 对 A 主要看代表节点有多少达到预期及真人同机位偏好。C 对 A 主要看准确定位、必要缺陷修复率、误报、发给 Agent 的图片数和总用时。D 用于观察补出的细节能否通过接触复验，同时保持原通路和写入边界。另保留图像与纯几何证据分歧的样例，便于排查遮挡或未知形态。

体量与剖面预选、沿路视线可在后续的多层或复合建筑另做对照。正式制作版仍沿用真实缩略图确认、精修和明确手动定稿流程。

## 9. 结论

- **RQ1** 先保证代表性的窗跨、檐口和入口有实际可安装的细部。任务书和主空间用来确定构造角色、宿主与可用尺寸，首件安装后核对实际几何和可见效果。
- **RQ2** 先从实际方块状态核对半格接触，给出失接位置与预期宿主。局部修改后复查接头、保护和路线，实图用于检查可读性和遮挡等表现。
- **RQ3** 用四组同预算对照分别测细部达成、真人偏好、浮空定位及修复、图片数量与用时。另用正确变体和失接反例检验误报与漏报。

这份研究提出的共同改动是让细部在生成前有明确做法，落盘后可以从模型直接找到失接位置。对照仍待实施，本次未运行新的生成、真人评审或 Minecraft 游戏实测。

## 参考文献

1. Pascal Müller, Peter Wonka, et al., “Procedural Modeling of Buildings,” ACM Transactions on Graphics, 2006. [原文][r1]
2. Michael Schwarz, Pascal Müller, “Advanced Procedural Modeling of Architecture,” ACM Transactions on Graphics, 2015. [作者论文页][r2]
3. Tim Tutenel, Ruben M. Smelik, et al., “Generating Consistent Buildings: A Semantic Approach for Integrating Procedural Techniques,” IEEE Transactions on Computational Intelligence and AI in Games, 2011. [作者稿][r3]
4. Penglin Cai, Chi Zhang, et al., “Creative Agents: Empowering Agents with Imagination for Creative Tasks,” UAI, 2025. [论文集][r4]
5. Alasdair Turner, Maria Doxa, et al., “From Isovists to Visibility Graphs: A Methodology for the Analysis of Architectural Space,” Environment and Planning B, 2001. [作者稿][r5]
6. Christoph Salge, Jean-Baptiste Hervé, “Automated Isovist Computation for Minecraft,” FDG, 2022. [出版记录][r6-pub] · [作者稿][r6]
7. Michal Gath-Morad, Tyler Thrash, et al., “Visibility Matters during Wayfinding in the Vertical,” Scientific Reports, 2021. [原文][r7]
8. Kathakoli Sengupta, Kai Ao, Paola Cascante-Bonilla, “SceneCritic: A Symbolic Evaluator for 3D Indoor Scene Synthesis,” arXiv:2604.13035, 2026. [预印本][r8]
9. Ziyang Long, Yen-Liang Lin, et al., “Looking Right Is Not Being Right: Evaluating the Geometry of Agent-Built 3D Scenes,” arXiv:2611.26937, 2026. [预印本][r9]
10. Ziya Erkoç, Can Gümeli, et al., “PrEditor3D: Fast and Precise 3D Shape Editing,” CVPR, 2025. [作者稿][r10]
11. Tim Merino, Sam Earle, et al., “Dream-Cubed: Controllable Generative Modeling in Minecraft by Training on Billions of Cubes,” arXiv:2604.22847, 2026. [作者稿][r11]
12. Sewoong Lee, Risham Sidhu, et al., “MineCEraft: Evaluating Language Models as Construction Engineers in the World of Minecraft,” Findings of EMNLP, 2026. [论文集][r12]
13. Ziming Wei, Bingqian Lin, et al., “MineAnyBuild: Benchmarking Spatial Planning for Open-world AI Agents,” NeurIPS, 2025. [论文集][r13]
14. Christoph Salge, Michael Cerny Green, et al., “The AI Settlement Generation Challenge in Minecraft: First Year Report,” KI – Künstliche Intelligenz, 2020. [作者稿][r14]
15. Jean-Baptiste Hervé, Christoph Salge, Henrik Warpefelt, “An Examination of the Hidden Judging Criteria in the Generative Design in Minecraft Competition,” IEEE Transactions on Games, 2023 年在线发表. [作者稿][r15]
16. Jean-Baptiste Hervé, Christoph Salge, “Comparing PCG Metrics with Human Evaluation in Minecraft Settlement Generation,” FDG, 2021. [作者稿][r16]
17. Rabiul Awal, Saba Ahmadi, et al., “VisMin: Visual Minimal-Change Understanding,” NeurIPS, 2024. [论文集][r17]

[r1]: https://doi.org/10.1145/1179352.1141931
[r2]: https://michael-schwarz.com/research/publ/2015/cgapp/
[r3]: https://publications.graphics.tudelft.nl/papers/491
[r4]: https://proceedings.mlr.press/v286/cai25a.html
[r5]: https://discovery.ucl.ac.uk/id/eprint/160/
[r6]: https://arxiv.org/html/2204.03752
[r6-pub]: https://researchprofiles.herts.ac.uk/en/publications/automated-isovist-computation-for-minecraft/
[r7]: https://www.nature.com/articles/s41598-021-98439-1
[r8]: https://arxiv.org/html/2604.13035
[r9]: https://arxiv.org/html/2611.26937v1
[r10]: https://arxiv.org/abs/2412.06592
[r11]: https://arxiv.org/html/2604.22847v1
[r12]: https://aclanthology.org/2026.findings-emnlp.130/
[r13]: https://proceedings.neurips.cc/paper_files/paper/2025/hash/8048e2b9b631b15e1158f36275d8fc11-Abstract-Datasets_and_Benchmarks_Track.html
[r14]: https://arxiv.org/html/2103.14950
[r15]: https://uhra.herts.ac.uk/id/eprint/10728/1/Minecraft_Judge_Comments_1_.pdf
[r16]: https://arxiv.org/html/2107.02457
[r17]: https://proceedings.nips.cc/paper_files/paper/2024/hash/c3070c3388552a08a3326f0d28dc2af9-Abstract-Conference.html
