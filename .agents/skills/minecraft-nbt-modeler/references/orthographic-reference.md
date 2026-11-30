# 三视参考与回投影

`reference` 在创作工作区中登记三视图、锚点及其依据，输出可重复的 `geometry.loft` 截面，并以用户提供的轮廓掩模检查实际方块投影。图源、掩模、模型和输出均保留 SHA256；登记、拟合、回投影与用户实际看图确认是不同步骤。

## 登记视图和锚点

从创作项目根目录执行 `mise run nbt -- reference register --request reference-request.json`。请求包含：

- `output`：`nbt_models/_workspaces/reference-views/` 下尚不存在的目录。
- `views`：恰好包含 `front`、`side`、`top`；每项有工作区内图片 `image`、小写 `sha256`、来源类别 `origin_type`（`original`、`generated` 或 `derived`）、文字依据 `basis`、像素原点 `origin: [u,v]`、`pixels_per_block`、`u_axis` 和 `v_axis`。轴使用 `x`、`-x`、`y`、`-y`、`z`、`-z`；正视使用 X/Y，侧视使用 Z/Y，俯视使用 X/Z。轴的符号描述屏幕正方向，俯视 Z 方向须明确。三图使用相同方块尺度。
- `anchors`：每项有稳定 `id`、`part`、世界 `world: [x,y,z]`、文字 `basis`、`confidence`（`measured`、`estimated` 或 `generated`）、以方块为单位的 `uncertainty`，以及 `views` 中实际量读到的像素坐标。锚点在各图的像素与同一世界坐标必须在声明的不确定范围内对齐。
- `assumptions`：文字数组，记录遮挡、不可见深度、生成图和其他推定；空数组表示未登记推定，不证明没有推定。

图片应为 PNG、JPEG 或 WebP，单张不超过 64 MiB。输出保存图像副本和 `reference.json`；原图不覆盖。回执的 `manifest` 和 `manifest_sha256` 用于后续步骤。输出公开前会校验原图与副本，读取时重新校验登记图像。

## 从锚点拟合截面

`mise run nbt -- reference fit --request fit-request.json --output nbt_models/_workspaces/reference-fits/tower.json`。请求包含 `reference`、`reference_sha256`、`part`、`sample_step`（1～128 格）、`vertices`（8～128 且为 4 的倍数）及 `rows`。每行的 `x_min`、`x_max`、`z_min`、`z_max` 是已登记锚点 ID；四个锚点必须属于指定构件、处于同一高度，各行高度严格递增。真实尖角或台阶接点可在该行设置 `corner: true`，保留两侧独立坡度。

输出包含每段贝塞尔侧向控制值、采样高度和 `geometry: {"shape":"loft","sections":[...]}`。各截面为相同顶点顺序的椭圆多边形，四条边界的手柄约束在相邻锚点范围内；不会自动表达孔洞、壳厚、平台或支承，需单独建模和检查。把 `geometry` 放进现有 `model` 局部几何操作，并提供操作范围、材质和墙层；拟合本身不写模型，也不自动批准粗模。

拟合回执包含结果文件的 `sha256`。运行 `mise run nbt -- reference verify-fit --fit <拟合JSON> --sha256 <回执哈希>` 会重新读取登记图像和锚点并重算截面，核对结果与同一输入一致；任何输入或结果变化均拒绝通过。

## 登记材质正交相机

`mise run nbt -- reference cameras --request camera-request.json` 接收 `source`、`source_sha256`、`reference`、`reference_sha256` 和 `output`，其中输出为 `nbt_models/_workspaces/reference-cameras/` 下的新目录。工具从登记图的屏幕轴、原点、尺度和实际模型深度生成三个正交相机，每个视图回执含相机 JSON 文件、SHA256 及匹配原图的宽高。`reference verify-cameras --bundle <cameras.json> --sha256 <清单哈希>` 重新核对模型、组装分区、登记图和相机参数。

实际出图时使用回执中某一视图的相机文件，并同时提供 `render --camera-bundle <cameras.json> --camera-bundle-sha256 <清单哈希>`；`--width` 和 `--height` 须等于该视图回执的尺寸。渲染前后都会复核登记相机绑定，报告保存清单、参考图和相机哈希。可用同一相机文件渲染不同模型候选，但相机清单所绑定的原模型与参考图必须仍然有效。

相机请求可选 `lighting_options`。自定义日光时同时给出非零 `direction: [x,y,z]`、`temperature_kelvin`（1000～40000）、`background: [r,g,b]`（每项 0～1）和 `exposure`（0.1～4）。背景使用统一天空色，色温用 6500 K 白点近似。`emissive_scale` 可单独设置或与日光参数共用，范围为 0 至 2。相机文件和图片元数据会记录这些字段，候选对照共用相同光照设置。

## 轮廓回投影

`mise run nbt -- reference compare --request compare-request.json`。请求字段为：

- `source`、`source_sha256`：当前 SNBT、NBT、压缩主稿或组装清单及其哈希。
- `reference`、`reference_sha256`：登记清单及其哈希。
- `masks`：恰好包含三个视图；每项提供工作区内掩模 `file`、`sha256` 和 1～255 的灰度 `threshold`。大于等于阈值是参考轮廓内部。可另提供 `ignore_file` 和 `ignore_sha256`，用同一阈值标记遮挡或不参与评分的像素。
- `regions`：可为空；局部项含 `id`、`view`、`lo` 和 `hi`，范围为图像内包含上下界的像素坐标。
- `output`：`nbt_models/_workspaces/reference-reviews/` 下尚不存在的新目录。

报告分别列出制作画布、实际占据包围盒、每视图和局部区域的轮廓交并比，以及参考轮廓到模型、模型到参考轮廓的双向一格容差覆盖率。容差以配准尺度换算像素，使用方形邻域；没有参考轮廓时相应覆盖率为 `null`。叠图中绿色为重合、蓝色为参考独有、红色为模型独有、黄色为排除区域。原图、掩模和制作源均不修改。

投影使用静态碰撞半格形状；完整块、半砖和支持的楼梯按碰撞形状处理，不支持或无碰撞的可见形状采用近似并列入 `approximate_states`。这不是材质正交渲染，也不证明遮挡背面或视觉风格。用 `mise run nbt -- reference verify --report <comparison.json> --sha256 <回执哈希>` 可重查绑定文件和叠图；该检查不重新计算分数，也不授予视觉批准。实际图片、斜视、必要通路及游戏内状态仍需分别审阅。

## 同机位构件细节诊断

在创作工作区为参考模型和候选模型调用 `render --source <SNBT> --cameras <JSON> --width 352 --height 288 --detail-buffers --output <新目录>`。取相同正交机位、画幅、画质、图层和剖切。图片每轴最多 512 像素，`画幅高度 / ortho_height` 须在 2 至 21.33 像素/格之间。光照可以不同，用来检查外观变化。每个机位随材质图输出有哈希的深度、法线和方块索引。

用 `mise run nbt -- reference detail-compare --request <JSON>` 比较两份渲染。请求字段如下。

- `reference` 和 `candidate` 各提供 `{ "manifest": "渲染清单路径", "sha256": "清单 SHA256" }`。
- `view` 为两个清单共同的正交机位 ID。
- `regions` 提供 1 至 32 个构件。每个包括唯一 `id` 和两端都包含的全局 XYZ 方块范围 `bounds: [[x0,y0,z0],[x1,y1,z1]]`。两份真实渲染可以省略半开像素框 `crop: [左, 上, 右, 下]`，由正交机位投影方块范围的八个外角生成。为可能移动的构件留足边距。概念图模式仍须明确填写 `crop`。
- 可选 `ignore: { "file": "PNG 路径", "sha256": "掩模 SHA256" }`。图像应和渲染同画幅，灰度达到 128 的像素排除。
- `output` 为 `nbt_models/_workspaces/reference-reviews/` 下的新目录。

自动裁框报告保留取整后的 `projected_crop` 和画幅内的 `crop`。超出画幅或相机深度范围的部分以 `projection_clipped` 标记，此机位的该区域仅供复核。完全离开画幅或深度范围的请求会给出错误。自动裁框的卷积评分只使用两份渲染中都能看到、且都属于登记世界坐标范围的方块表面。

自动裁框另附 `projected_detail_level`。它按世界范围的投影计算各频带最多可用的卷积采样中心，比较实际共有的可见表面，从 0.5–1 格频带开始给出量测、样本数和覆盖。跨度不足时可登记更大的构件范围。共有可见面不足时可换角度或剖切。报告还区分亮度不足、照明不一致和裁切。监理以绑定实图重新计算这些量，局部频带变化用于观察细节差异。

成对模型报告的 `change_visibility` 核对范围内方块的占用增减。新增格在候选图计数，移除格在原稿图计数。至少有一个带该坐标的表面像素落在裁框内且未被掩模排除，才计为入镜。报告列出两类变动各自的总数、入镜数及最多八个未入镜坐标。

`shape_visibility` 核对同一格内干燥原版半砖和楼梯的变化，也适用于与支持半格划分的实块互换。从正交深度和法线反推首个表面，再用方块索引确认像素归属。每个变化单元是边长半格的小立方体，`half: [x,y,z]` 为该格内的三个 0/1 坐标。看到未改变的半面不会计入。掩模、落在半格棱线附近的像素以及未核实形状分别排除或留为待查。换材而占用形状相同的方块不产生半格差异。

一类实际变动全部未入镜，且可见几何给出匹配或仅外观差异时，区域几何标记为证据不足。用同样两份模型和范围换机位或调整剖切可以复验。报告给的是实际入镜覆盖，位于内部的半格可能需要另一角度或剖切。

## 从实脚位求补拍机位

`mise run nbt -- reference followup-cameras --request <JSON>` 读取 `source`、`source_sha256`、`anchors` 及补拍目标。直接指定时提供 XYZ 范围 `bounds: [[x0,y0,z0],[x1,y1,z1]]` 和最多 64 个 `targets`。整格目标只需 `position`。半格目标加格内三个 0/1 坐标 `half`。薄件目标加 `box: [x0,y0,z0,x1,y1,z1]`，各轴使用 0 至 1 的格内坐标，精度为 1/32 格。源模型必须能证实盒内的占用。

也可用 `fixture_diagnostic: {report, sha256, region, change}` 代替 `bounds` 和 `targets`。给出成对诊断报告路径、报告 SHA256、区域 ID，以及 `change: "added"` 或 `"removed"`。新增绑定候选制作源，移除绑定参考制作源。半砖或楼梯的半格差异传 `channel: "half"`，石墙可见轮廓传 `channel: "wall_outline"`。这两类都沿用报告的几何表面模式。引擎从原深度、法线、方块图层和遮挡掩模复算差异，取最多 64 个尚未入镜的半格或差异盒作为目标。回执同时给出超出这批目标的数量及待核实位置数。

缺件用 `channel: "missing"` 和参考侧的 `change: "removed"`。按缺件修复规则排除整体移位后，针对最多 64 个尚未入镜的参考方块规划补拍。几何暂无可核实轮廓的位置保留在回执，其他位置照常规划。每个新增证据需要该块实际成为首个命中方块。

半格、石墙轮廓和薄件也可用 `change: "both"` 一次规划参考侧和候选侧。此时 `source` 和 `source_sha256` 指原诊断的候选制作源，参考几何从已绑定的诊断读取。两侧共用 64 个目标额度与 `max_views`。入选机位按各自模型的真实首表面复验，双侧结果见 `measurement.by_change`。

候选侧多余块可用 `channel: "excess"` 和 `change: "added"` 补拍。当前制作源须绑定候选侧。引擎按移除提案的规则排除已识别的整体移位，再验证候选首表面是否实际命中待确认块位。

要在一个机位额度内复核多种差异，在 `fixture_diagnostic` 中传二至五个不同的 `channels` 和 `change: "both"`。例如 `channels: ["missing", "excess"]` 分别确认参考缺件和候选多余块。共用目标额度优先在各通道及两侧分配。同一机位只渲染一次成对模型，按通道独立复算证据，结果见 `measurement.by_channel`。

`anchors` 给出最多 16 个可尝试复走的 XYZ 脚位，从制作源声明的入口开始。对薄件，引擎比较覆盖全区的构图与针对分散目标的局部构图。各构图轮流取样，在总共最多 64 个脚位与朝向组合内核对正交像素射线。每条射线从自身在近裁面上的位置出发。可用 `max_views` 设一至四张，默认两张。返回在本次取样中覆盖最多目标、并使用最少机位的组合，及尚未覆盖的坐标。 `selection[].framing_bounds` 可查看每个入选机位的构图参考范围，`route.checked_views` 给出实际试算数。

把返回的 `cameras` 数组保存为相机 JSON，再用 `frame_width` 与 `frame_height` 渲染。每个机位的 `estimated_targets` 是按已核实盒体首表面得到的预测。按回执的 `geometry_surface` 选择渲染参数，`glazing` 使用 `--glazing-buffers`，`atlas` 使用 `--detail-buffers`，再用同一模式运行细节诊断。单独核查补拍目标时可用回执的 `capture_bounds`。多机位联合证据须保留原诊断区域边界。实际覆盖率以绑定渲染的复算结果为准。

绑定 `fixture_diagnostic` 时可同时给出 `output`，使用 `nbt_models/_workspaces/reference-reviews/` 下的新目录。命令将在所选机位渲染原来的两份模型，沿用各自光照、剖切、图层与画质，逐机位生成可独立复验的诊断。它保存 `followup-report.json` 及哈希。 `measurement` 提供原未入镜数、本次实测新增数、剩余数与示例坐标。新增数按差异盒去重，预测可能入镜但实图未看到的盒单独列出。缺少可用机位或目标已经入镜时也会保存结果，`measured_by_render` 为 `false`。正式监理可复验回执指向的渲染清单及标准诊断。

薄件补拍在试算时沿用原诊断的剖切与 `all`、`body` 或 `walls` 图层。射线检查使用渲染快照的墙体标记，剖切和图层按方块归属移除目标与遮挡物。步行仍在完整制作源上验证。回执中的 `fixture_diagnostic.capture_filter` 记录限制，`filtered_targets` 和 `filtered_examples` 记录因此无法拍到的目标。这些目标保留为待复核差异，剖切和图层也会写入返回的相机配置。

### 重取被裁切的投影范围

用同一命令提交 `projection_diagnostic: {report, sha256, region}`。引擎从绑定的成对诊断复算裁切和频带证据，沿原正交视角平移取景，先保留采样密度，再按 512 像素单轴上限调整画幅及比例。该模式使用虚拟检查机位。区域完整时返回 `already_framed`，旧屏幕掩模需要按新机位登记时返回 `pixel_mask_needs_rebinding`。

可另给 `output`，在参考审阅目录下执行一次成对补拍，继续使用原来两份制作源的光照、剖切、图层和画质。回执区分投影是否完整、哪些频带恢复量测，以及各未恢复频带的原因。监理可复验 `renders` 和 `measurement.diagnostic`，区域沿用原世界范围。

补拍可以和原必拍机位一起登记为同一检查点的证据。将该次补拍的渲染清单绑定到对应的 `diagnostics` 条目。[监理绑定方法](authoring-workflow.md)

局部位移的补拍可用 `alignment_diagnostic: {report, sha256, region}`，再选填 `max_views` 与 `output`。引擎先复算原实图，围绕尚未确认的整格位移构件拟合正交机位。原方向无法投影出位移时试算侧向机位。排序优先采用两端都能观察、投影位移接近整像素的机位。给定输出目录时才会成对渲染和实测，补拍诊断沿用原区域的世界范围。`measurement.views` 为每个机位提供独立的 `renders`、`diagnostic` 与确认的构件编号。原报告带像素遮挡掩模时，命令返回 `pixel_mask_needs_rebinding`。

报告优先读 `detail_alignment` 和每个区域的 `detail_level`。在区域内部对共同可见像素做多尺度高斯差分，按局部亮度归一化，再统计共同可读样本的局部对比度。从约 1–2、2–4、4–8 格的三个频带判断细节偏少、偏多、尺度分布不同或匹配。分尺度支持不足时保留待核验项。可用 `feedback` 以及分频带差值确定哪一尺度适合加、减或调整。细节指数衡量局部亮度变化的量和强度，取值 0–1。整体曝光缩放可由归一化抵消，局部阴影、材质和透视绘制仍会影响测量。已知只有同一模型的渲染光照变化时，以相同方块模型作为匹配依据。不同模型且渲染光照不同，需要同光照补拍。

两个有绑定深度图层的正交渲染还会输出各区域 `relief`。它在共同可见、属于登记区域的完整水平或竖直采样线上，取中心深度与两端平均深度之差的绝对值。该量以方块为单位，整体平移和线性斜面会抵消。每个尺度列出实际采样跨度、覆盖率、差值和样本数。有超出容差的变化时，`location` 给出代表性像素及参考和候选的可见方块，便于找到复查部位。采样线经过遮挡或离开区域时整线排除。证据不足的尺度保留 `inconclusive`。颜色与光照属于独立的 `detail_level` 通道，概念图没有可供比较的真实深度。

`fine_relief` 单独报告 0.25–0.5 格和 0.5–1 格的几何起伏。两侧深度都须有效，采样半径至少两个像素。回执记录实际像素取整后的格数跨度，并分别说明像素分辨率不足、投影跨度不足或共同样本不足。这些近尺度结果沿用相同的方块单位，不并入外观卷积分值。

参考模型已经确定起伏位置时，可为 `reference detail-compare` 加 `"relief_objective": "reference_placement"`。报告的 `fine_relief.bands[].placement` 逐条比较同一条采样线的带符号残差。等量错位和同处的凸凹反向都能产生误差。它给出平均绝对误差、偏差超过 1/32 格的采样线数，以及偏差最大的采样线。该线三个采样点各附像素坐标、深度差和两侧命中的方块。照明与纯换材由原外观通道解释。监理从绑定的深度与遮挡掩模复算此项。

跨机位筛选用 `reference detail-cohort --request <JSON>`。用 `reference` 和 `baseline` 绑定参考及改前渲染，用 `candidates: [{id, render}]` 绑定一至两个备选。改前和候选的清单须包含全部指定正交机位，所有参与比较的机位须附细节缓冲。`views: [{id, regions, ignore?, reference?}]` 登记两至三个机位的区域。可另登记遮挡掩模或该机位的目标清单。每个机位至少列一条 `criteria: [{view, region, metric, band}]`，其中 `relief_placement` 使用 `[0.25, 0.5]` 或 `[0.5, 1]` 的逐线深度残差，`appearance_level` 使用 `[1, 2]`、`[2, 4]` 或 `[4, 8]` 的相对外观卷积程度。

先用每个候选和同一参考、改前渲染查证据。任一指定项缺证的候选标为 `screening_only`，进入 `support_screen` 时会保留该项的原因、样本数和掩模哈希。证据齐备的候选共用样本重新取数，标为 `eligible_common`。两阶段均按像素或射线位置核对，须保留参考与改前比较时至少 80% 的原有样本。即使各案单独达标，交集不足时仍按缺证处理。

候选在共同证据的每个指定项都须达到改前水平，且至少一项改善，才可进入非支配比较。`output` 使用 `reference-reviews` 下的新目录，保存联合回执和常规成对报告，供绑定对应工作包后复核。

当工作包为每个机位授权单独的目标图时，可用 `views[].reference` 绑定该机位的清单。全部目标都须来自与根 `reference` 相同的制作源和几何。各机位的成对报告沿用实际使用的目标绑定。

候选组缺证可用 `reference followup-cameras --request <JSON>` 提交 `cohort_diagnostic: {report, sha256, candidate, view, region, metric?, band}`。指标默认为 `relief_placement`，可指定 `appearance_level` 并选择原回执已登记的卷积频带。命令从成对渲染复算原缺证，沿用原世界区域和 80% 共同采样门槛。逐案预筛缺证时只补拍该候选。公共比较缺证时，同一新机位需要参考、改前及原公共比较的全部候选。仅制定计划时不写入文件，指定新 `output` 才执行。可用 `max_views` 将试拍限制为一至四个机位。原诊断使用像素遮挡掩模时返回 `pixel_mask_needs_rebinding`。

默认 `strategy: "geometry_first"` 从原模型的方块形状、剖切和图层估计各角度的可读表面。每个机位从完整模型筛出可能与目标投影相交的方块，包括区域以外的前景遮挡和外伸构件，方块数和投影预算按机位独立核算。未知形状采用保守遮挡估计。回执的 `preflight.views` 提供预计共同样本、区域覆盖、保留率和各模型的方块统计。某个机位超限时，优先选择已完成估算的机位。全部超限时沿原邻近角度顺序尝试。

按预筛顺序重拍完整模型，直至实图满足全部量测门槛或用完试拍额度。`strategy: "best_measured"` 沿用四个原邻近角度，拍完额度内的机位后按实测共同样本保留率和样本数选择。

外观预筛用几何可见性估算高斯卷积覆盖，并增加沿世界轴取景的方向，以便紧凑地框住测区。实际取数还须检查亮度。原渲染光照不一致时，补拍沿用参考图的光照预设和灯具亮度倍率，在原方向的预估覆盖足够时优先沿该方向重拍。回执的 `appearance_lighting` 记录原照明设置和本次采用的设置。只有实际光照一致且共同像素达标，才输出外观分值。

回执中的 `cohort_diagnostic.before` 保存原机位的缺证，`measurement.views` 保存实际拍摄机位的量测结论、渲染清单和可供监理复算的成对报告。选中机位表示获得可比较证据。指定指标的误差改善或退步由该机位的量测另行记录。原机位及候选组的判定维持在原回执中。

同一原机位、区域和候选范围的两个至五个已登记频带可联合补拍。在 `cohort_diagnostic` 中用 `criteria: [{metric, band}]` 代替顶层 `metric` 和 `band`。引擎复用每个角度的首表面估算与实际渲染，在实拍额度内优先覆盖缺证项。已量测的项使用原机位证据。

联合回执的 `measurement.criteria` 逐项登记 `original_measured`、`recovered` 或 `unresolved`。每个恢复项使用其全部候选共用的一份机位证据。需要不同机位时，`selected_views` 列出覆盖已恢复项所需的最少机位。实拍只恢复一部分时返回 `partial`，并保留各次实拍未达标的原因和各项原始单位。

内部候选审阅 `review_detail_candidates` 接受同一选项。各候选必须使用同一参考机位，两个尺度分别登记整组共有的采样线掩模哈希。区域双频带齐备时，`relief_placement_scope.regions[].frontier` 列出未被支配的候选。另一案在两个频带都不差且至少一个更好时，才排除该候选。裁切、已被诊断标记为不可见的构造变动或任一频带证据不足时，回执保留原因和已获得的量测。成对监理报告各自使用两侧共同采样线，跨案比较使用整组共同采样线的结果。重取投影范围或补拍近尺度频带时沿用已绑定的比较选项。

### 用同一批样本比较材质候选

`reference compare-materials --request <JSON>` 使用 `reference` 和 `candidates: [{id, render}]` 的渲染清单绑定。再给同一 `view` 和自动投影的 `regions: [{id, bounds}]`。候选一至三个，`bands` 默认 `[[0.5, 1]]`，可从投影频带显式选择。可在 `reference-reviews` 下指定新 `output` 保存回执。

用 `objective: "color"` 比较色差并省略 `bands`。共同首表面上的同一像素用于计算 ΔEOK，按方块给出样本数和色差，再报告区域均值。几何、灯光和墙层检查仍按相同的材质比较规则执行。样本和掩模见 `color_scope`。

`objective: "joint"` 同时量测色差和指定卷积频带的纹理位置误差。`color_scope` 和 `texture_scopes` 各自记录样本和掩模。各项误差保持原单位，`frontier` 列出在各项上未被其他候选支配的方案。

排序前逐块核对全模型占用和已知薄件轮廓，并核对墙层及照明。共用样本要求第一命中方块相同、深度差在 1/32 格内、各侧均有可读亮度。几何变化和其他不适合比较的候选保留理由。排序回执列出每个频带与参考的绝对误差和非支配候选。共同证据不足时保留缺证状态。

需要核对纹理详略的位置时，设置 `objective: "placement"`。各频带先按共同首命中方块求候选减参考的平均响应，再按样本数加权统计各块的绝对偏差。正负响应因此只在同一方块内抵消。每块至少有 16 个样本，合格方块合计覆盖至少 25% 的共同可读样本才参与位置排序。回执同时列出区域平均误差 `absolute_errors`、位置误差 `placement_errors` 和各频带的热点位置、正负差值、样本数及两侧方块状态。卷积会跨越相邻方块，状态相同的热点也可帮助定位受周边影响的位置。默认目标 `level` 继续按区域平均响应排序。

近尺度频带缺证时，用 `reference followup-cameras` 提交 `relief_diagnostic: {report, sha256, region, band}`。其中 `band` 为 `[0.25, 0.5]` 或 `[0.5, 1]`。命令在原视角附近试算一至四个虚拟正交机位，默认四个。像素分辨率不足时先试同方向放大。给新 `output` 后才会用两侧原模型、照明、剖切和图层出图并实测。优先选达到原覆盖门槛且共同样本覆盖最高的机位，回执保留每个机位的频带、渲染和诊断。旧像素掩模须重新登记。

自动裁框的起伏覆盖率以投影轮廓内可完整放下的采样线 `eligible_samples` 为分母，整框覆盖率仍列为 `frame_coverage`。例如窄而长的檐口可沿水平方向量测长跨度，垂直方向放不下的采样线不计入分母。有效样本至少 16 条且覆盖率达到 25% 才给出结论。若可布置的采样线不足，`coverage_gap` 为 `insufficient_span`，若缺少共同可见表面，则为 `insufficient_shared_surface`。手工裁框和旧报告按其原有分母解释，监理按报告记录的算法复算。

输出包括 `detail-report.json`、输入副本 `reference.png` 和 `candidate.png`，以及 `detail-level.png`、`geometry.png` 和 `appearance.png`。细节程度图按区域着色，蓝色表示偏少、琥珀色表示偏多、紫色表示尺度分布不同、绿色表示匹配、灰色表示证据不足。构件边缘仍通过方向梯度核 `[-1, 1]` 从轮廓、深度跳变和法线变化提取，提供位移及可见方块定位作为旁证。

还可把 `reference` 换成独立立面图。候选仍用同向正交相机和 `--detail-buffers`。原图上的锚点、轮廓和边缘都按原图像素填写。用状态稳定的墙角等部位标定，把参与质量比较的构件留给边缘诊断。

- `kind` 填 `concept`，`image` 填 `{file, sha256}`。
- `anchors` 至少给三个不共线的 `fit` 点和一个不同的 `check` 点。每点含 `world: [x,y,z]`、`pixel: [u,v]` 和 `use`，世界点在同一平面。工具拟合两个图像轴各自的平移和尺度，复核残差上限为 0.25 格，两轴缩放比例最大相差 20%。
- `foreground` 为用于外观比较的前景多边形。需要构件定位时，可通过 `parts` 按区域 ID 提供 `{edges, complete}`，其中每条边为像素折线。只比较细节程度时可省略 `parts`。部分标注用 `complete: false`，引擎只根据已标出的边缘判断，候选多出的边缘留给看图复验。

概念图报告给出原图到正交机位的变换、复核锚点误差、分方向边缘覆盖与像素位置。只有一个方向支持位移时报告该方向及残余待查边缘。缺失表示可比较的标注轮廓有实图反证。仍可确认构件局部、其余边缘依据不足时，报告证据不足。图面标注无法提供独立参考深度，参考方块位置保持空值。

半透明位置取采样到的最近表面，复杂混合、遮挡与跨视图一致性仍需实际看图。试验阈值随报告保存。结果用于复查构件，用户看图确认与通路检查各走现有流程。

## 同机位匿名 A/B 审阅

先用两个模型分别运行 `render`，确保相机文件、光照、输出宽高、质量和图层一致。使用登记相机时，两次均提供同一个相机清单及哈希。渲染清单必须包含相机路径和图片元数据哈希；较早的不完整清单需重新出图。

审阅清单和单张图片的元数据上限为 4 MiB，含体素的渲染快照上限为 64 MiB。快照与清单分别校验哈希，适用于同一机位下的大型原稿及候选。

`mise run nbt -- reference review-prepare --request review-request.json` 接收 `renders`（两个 `{manifest, sha256}`）、`scope`（此次实际比较范围）、`crop`（`[左,上,右,下]` 像素边界，右和下不包含；`null` 表示全图）和 `output`（`nbt_models/_workspaces/reference-reviews/` 下的新目录）。工具检查两个渲染的源、分区、机位、光照、画幅、快照、图片和元数据，并随机分配 A/B。输出 `public/` 只含去除 PNG 元数据的匿名图片、差异图和 `review.json`；差异图将 RGB 绝对差放大 4 倍并截到 255，透明度差异用洋红标出，变化像素数按原始 RGBA 非零差计算。`private/binding.json` 保存来源映射，应留给协调方。需要盲评时只向审阅者提供 `public/`，不要同时提供私有绑定，也不要在 `scope` 中写入会暴露来源的名称。

实际看图后，`reference review-record --request <JSON>` 使用 `public`、`public_sha256`、`decision`（`A`、`B`、`tie` 或 `inconclusive`）、`actor`（`human` 或 `agent`）、`observations` 和 `output` 保存新记录。每条观察含匿名 `view`（如 `view-01`）、`note` 和未解决项 `remaining`；可选的 `part`、`reference_region`、`expected` 和 `recheck` 分别用文字记录部位、参考区域、预期关系及复核条件。参考区域文字本身不是图源坐标或哈希绑定。`actor` 是记录标签，不证明身份；这一步不核验来源是否仍有效，也不构成用户批准。

需要绑定具体参考区域时，可在观察中另加 `reference`：`{"manifest":"<登记清单>","sha256":"<清单哈希>","view":"front","lo":[x0,y0],"hi":[x1,y1]}`。`view` 为 `front`、`side` 或 `top`，`lo` 和 `hi` 是包含上下界的整数像素坐标。保存时核对区域范围、登记清单和三张登记图，并将清单路径改为工作区相对路径；后续审阅核验会重新检查它们。自由文字 `reference_region` 仍可描述区域意图，两者作用不同。盲评期间避免在文字或参考区域信息中泄露匿名候选身份。

协调方使用 `reference review-verify --request <JSON>`，提供 `binding`、`binding_sha256`，以及可选的 `record`、`record_sha256`。核对会重新检查来源、分区、相机、光照、图片和裁切，确认匿名图像像素及差异图与原渲染一致；任一输入变化即失败。核对通过仍只证明证据绑定，不能代替实际观察、用户明确确认、通路检查或游戏实测。

### 玻璃几何

已有透明窗或玻璃板时，可对参考与候选各用 `render --glazing-buffers`。该选项同时输出同一材质 PNG、常规可见性图层和三份 `glazing-*.rgba`。额外图层取同一场景深度最近的网格面。清玻璃、染色玻璃、遮光玻璃和玻璃板的完整网格进入量测，其余材质仍使用纹理透明度，例如树叶的镂空。

两份清单都带额外图层时，可给 `reference detail-compare` 请求加 `"geometry_surface": "glazing"`。轮廓、位置及几何起伏使用玻璃图层。颜色卷积继续用常规材质图与可见性图层。省略该字段时沿用常规几何量测。监理回放从原清单核验模式、文件哈希与两路量测。
