# NBTCreator 细部生成引擎调研

## 摘要

细部诊断可以指出窗套偏移或檐口缺段。要主动提高建筑效果，引擎还需要生成新的构造组合，处理同一位置的多项约束，并在失败后改选做法。本文比较分层建筑语法、有限域约束求解、局部模型合成、多样性搜索和学习式提案。建议在现有 Python 编译器上建立一层构造搜索。它从宿主、开口、材料角色与连接意图生成局部构造，联合选择构件和姿态，回读 Minecraft Java 1.20.1 方块后给出可安装候选或具体冲突。先在有转角和净空约束的一小段立面验证生成与修复，再决定算法和应用范围。

## 1. 问题与项目基线

1. **RQ1** 什么表示能让窗台、窗套、过梁、檐口和转角在共享条件下组合出可修改的细部？
2. **RQ2** 怎样让引擎在有限预算内自主找到合法、构造有实质差异的候选，并修复已出现的失接？
3. **RQ3** 怎样量出相对固定配方、随机搜索及图片反馈的真实净收益？

本地 `main` 的 `a438107` 已有正交房间布局搜索、语境立面、参数化构件、具名半格接口、关系锁、局部候选和回读。现有语境立面会按已定义的开间、入口和边界布置部件。具名接触面可以验证放好的构件是否真正接上。另一个本地开发工作树正在把正交图片、深度和方块索引用于细节程度和位置诊断。相关先导试验记录中，两栋留出立面的各组在相同预算内都修复了两个预设问题。这个结果支持继续保留诊断和对照，生成能力还需用从空白开始的任务独立检验。 [既有建筑效果调研与试验](BUILDING_QUALITY_RESEARCH.md#8-先试做细部生成与浮空定位) · [现有窗跨和半格接口](../../.agents/skills/minecraft-nbt-modeler/references/architectural-bays.md)

## 2. 检索与证据范围

2026 年 11 月 28 日并行检索三条路线。第一条从程序化建筑、分层构造语法搜到联合布局和可求解的形状程序。第二条从 WFC、三维局部合成搜到生成中的碰撞约束与质量多样性。第三条从 Minecraft 建造、人工偏好和 PCG 指标搜到可执行验收与反例。按论文题名再查出版记录或作者稿，核对方法、任务与可支持的结果。正文纳入 15 篇原始工作，覆盖 2007–2026 年。三维家具、积木和二维关卡只提供相关机制证据。没有复现文献实验，现有项目也还没有直接检验下文的组合方案。

## 3. 生成链路中的方法分工

| 决策 | 可迁移方法 | 本项目需要补全的环节 |
| --- | --- | --- |
| 定义可以建什么 | 形状语法、带接口的构造图 | 同一宿主可选多套做法，记录依赖、端头、开口与保护 |
| 判断如何装进去 | 整数约束、传播与回溯、局部改写 | 在确定姿态前同时考虑接点、净空、转角和锁定边界 |
| 找出多种有效设计 | 局部合成、按构造特征保留候选、多样性搜索 | 找到窗洞和檐下做法有区别的成品，衡量每个候选的成本 |
| 验证收益 | 生成与故障回放、回读、同机位盲评 | 既量化合法性和修复效率，也检验效果能否被人采纳 |

学习模型可以提议构造图、参数或排序。按其承担的决策复用相同验证，便于测它带来的增量。

## 4. 用带接口的构造图表达细部

Bao 等人先分层描述立面，再用用户约束计算部件排布的变化。CGA++ 能让分别派生的形体协调共享条件，例如同步连桥两端标高。Co-Layout 把房间、家具及走廊连通放在同一网格整数问题，显示联合约束在其单层室内案例中有用，也需要由低分辨率解引导细网格。ShapeAssembly 则把连接与对称关系写成三维部件程序，并在家具数据上检验生成。四者共同指向可编辑的部件关系。立面研究侧重布置，室内布局研究采用单层网格，家具研究以长方体表示构件，Minecraft 的楼梯与半砖仍需原生几何回读。 [1][e1] [2][e2] [3][e3] [4][e4]

| 研究路线 | 可以借用 | 需要补足 |
| --- | --- | --- |
| 立面分层与 CGA++ | 开间与重复节奏，端头与跨构件同步 | 真实楼梯形态、净空、内外接头 |
| 网格联合优化 | 同时求构件选型、位置与可达性，先粗后细 | 三维宿主、跨层和端部，相应的搜索成本 |
| 三维结构程序 | 装配接口、对称、可单独修改的部件 | 半格、精细方块和已有模型的保护边界 |

**建议的表示。** 节点表示宿主、开口、窗台、侧框、窗顶、窗棂、檐段、端头或转角。边表达具名接触、共享标高、对齐或必须留空。每个节点引用现有配方、可用构件和一小组可选尺寸、材料角色、朝向及半砖状态。构造操作优先复用已有压边、分格、重复、轮廓和接件能力。可选件由上下文生成。例如坡地一侧可用侧墙挂接的窗台，靠近入口一侧可以把窗套做浅以保护转角净空。这样同一窗口可产生多个可执行方案，首轮可使用现有对象图和接口承载数据，待证明表达不足才扩展公共格式。

将硬条件与可取舍的设计目标写清。有效的方块状态、不越出写区、保留开口和必要通路，以及明确声明的接点属于硬条件。窗台伸出、窗洞内退、开间节奏、留白和材料面积属于设计取舍。接点有部位、面向和所需接触，孤立、挂接与有意浮空可有不同约定。真实接触是 Minecraft 几何检查，实际游戏行为与工程承载有各自的证据范围。

## 5. 生成时约束，编译后定向修复

Merrell 的三维 Model Synthesis 通过带固定外部环境的重叠小区域生成更大的组合。Karth 与 Smith 发现 WFC 的局部传播在原始例子中很有效，加入全局条件后，只重启的做法在一个样例中超时，回溯能继续求解。Design for Descent 以连续和离散混合的形状程序说明，小范围、可逆、可修复的改写有利于搜索。积木装配预印本 BriConstrain 可以直接比较只约束格式、反复抽样和生成时检查接头。其 BrickNet 数据中，格式与目录约束将可解析率从 94.2% 提高到 99.5%，无碰撞率未提升。加入实际接头与宿主选择约束后，无碰撞率为 90.8%，高于试八次的拒绝采样的 74.3%。研究对象是积木拼装，另一测试中的部分视觉代理指标下降。它支持把能确定的约束前移，建筑外观仍需单独验证。 [5][e5] [6][e6] [7][e7] [8][e8]

| 阶段 | 引擎执行 | 返回证据 |
| --- | --- | --- |
| 读取宿主 | 绑定 SNBT 源与保护，生成候选连接面、供放置的空间及空气保留区 | 源版本，实际 XYZ，已知和未覆盖的形态 |
| 缩小候选 | 用半格标高、朝向、可用尺寸和预计算接点筛去明显装不进去的配方组合 | 每个变量的剩余选项，确定被排除的原因 |
| 联合搜索 | 用约束传播与有预算回溯，必要时允许替代构件、改半砖状态或改用另一接点 | 首个可用解，互斥的关系，耗尽预算的范围 |
| 编译回读 | 调用现有编译器生成真实方块，复验精确占用、具名接触、保护和必要路线 | 实际方块状态、失败坐标、关联节点与影响范围 |
| 局部修复 | 锁定已确认构造，在受影响的构造图内重新求解并比较最小修改量 | 可预览补丁、实际差异和复验结果 |

首版可以用项目现有 Python 和有限域传播，固定节点数量、候选数和耗时。全建筑每一方块都建变量会放大求解成本。跨节点数量增长、拆分失效或复杂的全局约束造成实测瓶颈时，用相同样本再比较整数 CP-SAT 原型。粗网格可以先筛，精确回读具有最终几何约束的证据。一个候选确定失败后可以排除该候选。只有可复验的局部证据证明某组取值足以引起冲突，才把那组取值用于剪枝。超时、未知形态和确证无解各自返回状态。 [OR-Tools CP-SAT 官方说明](https://developers.google.com/optimization/cp/cp_solver)

**以半砖失接为例。** 窗台上半砖试图侧接同高度的下半砖时，两者沿侧面没有正面积重叠。搜索器先排除这个组合。若允许窗台落半格，生成下半砖候选。若窗台顶标高已锁，换到同标高的实际接头、采用端部托件，或报告此域内无解。锁住窗洞、出口路线和宿主后，补丁可以只包含一段窗台与对应接头。修复再跑同一输入时，应识别已满足的关系并结束。

## 6. 让有效候选真正有区别

MAP-Elites 按用户关注的特征保留不同区域的优秀候选。Gram-Elites 将更符合局部语法的变化用于二维关卡，在三个游戏中比对照更快找到更多可生成且能完成的片段。两者支持保存结构上不同的可行解。Dream-Cubed 则能基于已有 Minecraft 方块进行填补，公开研究的原生训练块是 32³，压缩数据去掉按钮、活板门等细部，人评比较自然地形。这个结果支持把学习式填补放到可控候选生成的试验中，对 1.20.1 建筑节点的兼容与视觉收益仍要检验。 [9][e9] [10][e10] [11][e11]

先用少量能解释的构造轴保存候选，例如窗洞退深、上部是过梁或拱、是否跨转角连续收边、檐底有无分层。相同轮廓和接点的候选可按相似度归并，换材只有在任务要求材料方案时作为独立维度。优先用现有渲染器出少量通过硬约束的代表解。预算应同时计模型调用、编译、回读、渲染和人工选择。比较同预算随机参数、规则传播和分桶搜索各自是否增加可用解。学习式提案如果要引入，先让它输出构造图或有限参数，再用同一个校验器复查。后续保持能由用户直接指定特殊造型的入口。

## 7. 验收与失败样本

MineCEraft 证明 Minecraft 的自然语言施工任务可以配程序化条件。3D-Craft 以人工搭建序列评估连续动作及纠错，适合回放已知正确序列。BASALT 中的建村屋任务允许多种同风格做法，并把已有村落的破坏、用材、风格和外观分开评估。GDMC 的探索性指标研究在十个生成器上发现，密度与评委审美评价的关系很弱。结合起来，修复任务可以查明确的预期结果，开放生成任务要允许多个解，并单独问人是否愿意采用。 [12][e12] [13][e13] [14][e14] [15][e15]

| 测试 | 给定输入 | 主要观测 |
| --- | --- | --- |
| 开放生成 | 同一空白节点和宿主，只给开口、目标、材料范围及保护 | 所有尝试的合法率，在相同预算内有几种构造被真人接受，首次可用耗时 |
| 受约束修复 | 失接、错误端头、被保护通路与明确编辑范围 | 恢复目标接触，锁区逐格状态和墙层，必要通路，方块改动数，重复运行结果 |
| 应当通过与不可满足 | 合法悬挑、明确例外、矛盾的标高或接点，以及未知形状 | 误报、漏报，区分证据不足、耗尽预算、确证无解 |
| 视觉比较 | 相同分辨率和材质环境的同机位实图，代表性侧视与玩家眼位 | 支持平局。分别问用途和构造是否读得出来、风格是否合适、是否愿意采用 |

第一组样例可以是入口旁窗组与外墙转角，另外留出屋檐收尾和跨层平台的样本。现有固定配方加既有诊断作为基线，再增加同预算随机参数和联合求解组。先比较是否可安装和可修复，然后对通过的候选做遮蔽分组的实图盲评。报告所有尝试的分母和筛选原因，同时按预算记录图片数、重试数和实际耗时。只有合法率或生成成本单项改善时，结论限定在该项。局部的视觉收益在不同宿主和风格上复跑后再扩到整栋。

## 8. 工程顺序与仍需验证的条件

第一阶段增添一个试验用的构造图求解入口，让已有配方和接口能竞争同一个宿主。最小闭环只做窗组加转角，从空白生成几个结构不同的候选，再用同一表示修复一处半砖失接。候选不能满足的关系直接给坐标、涉及节点、尝试预算及实际约束。复用原有从候选到制作版的验证和预览。

第二阶段用留出立面测规模、冲突定位和肉眼采纳率。将搜索范围扩大到相邻檐段和室内开口时，缓存可重用的配方占用和接口，并以宿主、配方和方块形状签名核对有效性。修改连到另一侧墙或直达路线时扩大独立复验范围。测试必须包含离开应用常用机位仍可见的问题与新风格。未知细形状要保留明确的验证状态。

第三阶段由数据决定是否加入大型求解器、示例学习或体素模型。主要未决问题是连接规则如何覆盖足够多的风格，细部密度与留白怎样从作者选择中校准，以及不同规模下预计算、搜索、编译与渲染各自占多少成本。真人采纳、游戏实测和正式批准沿用项目原流程。

## 9. 结论

- **RQ1** 带具名接口的构造图能表达同一宿主内的可变构造及相互依赖。现有配方和半格接头可作为第一批原语。
- **RQ2** 在生成阶段联合约束可选部件与姿态，在编译后用真实方块排查余下冲突。以小域回溯、局部修复与构造差异保留起步，再按实测引入更复杂的搜索或学习。
- **RQ3** 将开放生成与受约束修复作为两个验收任务，分别报告全部尝试的合法性和成本、可采纳且有实质差异的候选数，以及锁区和通路回归。

## 参考文献

1. Fan Bao, Michael Schwarz, Peter Wonka, “Procedural Facade Variations from a Single Layout,” ACM Transactions on Graphics, 2013. [作者稿][e1]
2. Michael Schwarz, Pascal Müller, “Advanced Procedural Modeling of Architecture,” ACM Transactions on Graphics, 2015. [作者论文页][e2]
3. Chucheng Xiang, Ruchao Bao, et al., “Co-Layout: LLM-Driven Co-Optimization for Interior Layout,” AAAI, 2026. [作者论文页][e3]
4. R. Kenny Jones, Theresa Barton, et al., “ShapeAssembly: Learning to Generate Programs for 3D Shape Structure Synthesis,” ACM Transactions on Graphics, 2020. [作者稿][e4]
5. Paul Merrell, “Example-Based Model Synthesis,” I3D, 2007. [作者稿][e5]
6. Isaac Karth, Adam M. Smith, “WaveFunctionCollapse is Constraint Solving in the Wild,” FDG, 2017. [作者稿][e6]
7. Milin Kodnongbua, Zihan Jack Zhang, et al., “Design for Descent: What Makes a Shape Grammar Easy to Optimize?” SIGGRAPH Asia, 2025. [论文][e7]
8. Nadav Magar, Amir Hertz, et al., “BriConstrain: Geometrically Constrained Decoding for Autoregressive Brick Assembly Generation,” arXiv:2611.33135, 2026. [预印本][e8]
9. Jean-Baptiste Mouret, Jeff Clune, “Illuminating Search Spaces by Mapping Elites,” arXiv:1504.04909, 2015. [预印本][e9]
10. Colan F. Biemer, Alejandro Hervella, Seth Cooper, “Gram-Elites: N-Gram Based Quality-Diversity Search,” FDG, 2021. [作者稿][e10]
11. Tim Merino, Sam Earle, et al., “Dream Cubed: Controllable Generative Modeling in Minecraft by Training on Billions of Cubes,” arXiv:2604.22847, 2026. [作者稿][e11]
12. Sewoong Lee, Risham Sidhu, et al., “MineCEraft: Evaluating Language Models as Construction Engineers in the World of Minecraft,” Findings of EMNLP, 2026. [论文集][e12]
13. Zhuoyuan Chen, Demi Guo, et al., “Order-Aware Generative Modeling Using the 3D-Craft Dataset,” ICCV, 2019. [论文集][e13]
14. Stephanie Milani, Anssi Kanervisto, et al., “BEDD: The MineRL BASALT Evaluation and Demonstrations Dataset for Training and Benchmarking Agents that Solve Fuzzy Tasks,” NeurIPS, 2023. [作者稿][e14]
15. Jean-Baptiste Hervé, Christoph Salge, “Comparing PCG Metrics with Human Evaluation in Minecraft Settlement Generation,” FDG, 2021. [作者稿][e15]

[e1]: https://michael-schwarz.com/research/publ/files/facade-tog13.pdf
[e2]: https://michael-schwarz.com/research/publ/2015/cgapp/
[e3]: https://xccelephant.github.io/paper/co-layout/
[e4]: https://rkjones4.github.io/pdf/shapeAssembly.pdf
[e5]: https://paulmerrell.org/wp-content/uploads/2022/03/model_synthesis.pdf
[e6]: https://adamsmith.as/papers/wfc_is_constraint_solving_in_the_wild.pdf
[e7]: https://www.computationaldesign.group/publications/design-for-descent
[e8]: https://arxiv.org/html/2611.33135v1
[e9]: https://arxiv.org/abs/1504.04909
[e10]: https://bi3mer.github.io/pdf/2021_gram_elites.pdf
[e11]: https://arxiv.org/html/2604.22847v1
[e12]: https://aclanthology.org/2026.findings-emnlp.130/
[e13]: https://openaccess.thecvf.com/content_ICCV_2019/html/Chen_Order-Aware_Generative_Modeling_Using_the_3D-Craft_Dataset_ICCV_2019_paper.html
[e14]: https://arxiv.org/html/2312.02405
[e15]: https://arxiv.org/html/2107.02457
