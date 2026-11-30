# 测试导航

所有命令从 **NBTCreator 仓库根目录**执行，通过 `mise run <task>` 或 `mise exec -- <command>` 启动。环境安装见[开发指南](../docs/development/DEVELOPMENT.md)。

使用 `mise run test -- --list` 列出套件。例如 `mise run test -- workspace` 运行工作区契约，`mise run test -- retrieval` 运行知识库回归。已有 `model:test`、`ui:test` 等 mise 入口和 `npm run test:<套件>` 继续可用。

## 目录职责

| 目录 | 放什么 | 执行方式 |
| --- | --- | --- |
| `engine/` | Python 引擎、工作区契约、建模与资产回归，另含基准和审计脚本 | 以 mise 套件或指定 Python 文件运行 |
| `node/` | Node 逻辑、接口与服务回归 | `*.test.cjs`、`*.test.mjs` 使用 `node --test`；其余脚本按下文说明执行 |
| `desktop/` | Electron 旅程、浏览器渲染、生产前端与便携包集成检查 | 前端相关检查先 `build:web`，再执行指定脚本或组合任务 |
| `support/` | 合成模型生成器、HTTP 模拟服务、最小化截图等共享辅助代码 | 由测试导入或调用，不作为独立测试集合运行 |
| `acceptance/` | 产品验收与 Agent 模拟，保存日志和结果 | `mise run test -- product` 或 `mise run test -- agent-simulation` |

按执行环境分层，文件继续按功能命名。例如资产库的 Python 回归在 `engine/asset-libraries.py`，桌面流程在 `desktop/unified-assets-desktop.mjs`。使用 `rg --files tests` 搜索同名功能即可查看相关层。

## 常用入口

以下是按功能选择的检查。用例顺序和构建步骤见 [tests/suites.mjs](suites.mjs)。

| 要验证的内容 | 命令 |
| --- | --- |
| API、AI 本地协议与引擎会话 | `mise run test -- api` |
| 内部 Agent 起草、润色和提示词交接 | `mise run test -- prompt-archive` |
| 桌面冒烟 | `mise run test -- desktop` |
| 整栋规划、锁定搜索、SNBT 回读与桌面平面剖面 | `mise run test -- whole-building-planning` |
| 整栋建筑质量评分、归卷阁真实出图与桌面报告 | `mise run test -- building-quality` |
| 整栋生成与修改基准 | `mise run test -- building-generation-benchmark` |
| 工作区契约与路径选择 | `mise run test -- workspace` |
| 可移植引擎合成回归 | `mise run nbt -- regress --output <新目录>` |
| 建模工具与操作参数 | `mise run test -- modelling` |
| 参数化构件与几何回归 | `mise run test -- parametric` |
| 二维 FFT 找周期、带洞平面、圆柱及开放曲面的方块和半格回读 | `mise run test -- pattern-repeat` |
| 主模型、对象关系与接口 | `mise run test -- model-workflow` |
| 梁架节奏、同谱异位、约束与显式采用 | `mise run test -- beam-rhythm` |
| 单开间檐底小波移植、真实方块回读、轮廓与接缝拒绝 | `mise run test -- wavelet-eave` |
| 大型组装、四片楼梯冲突、恢复及同机位渲染 | `mise run test -- large-assembly` |
| 三视配准、回投影与匿名审阅绑定 | `mise run test -- reference-views` |
| 分区制作、受限会话、旧值补丁、原子合模 | `mise run test -- authoring-run`、`authoring-delegation`、`authoring-merge` |
| 三级包内会话、证据复验、正式提交及窗套与檐口试验 | `mise run test -- authoring-supervision`、`facade-supervision` |
| 合成旅店和工业桥廊实图、桌面恢复和保存 | `mise run test -- authoring-review`、`authoring-workflow` |
| 同机位窗套和檐口的缺失、位移、光照、纹理及失效证据 | `mise run test -- detail-diagnostics` |
| 曲面实际宿主、分层叠放、纹样、背衬与候选回放 | `mise run test -- curved-surface` |
| 自由曲面样点拟合、锁边、壳体体素化与 CLI 预览装配 | `mise run test -- freeform-surfaces` |
| 曲面构件切片、来源绑定与离线回放 | `mise run test -- curve-components` |
| 曲面 UV 模板、端部、方向与配方编译 | `mise run test -- curve-stencils` |
| 偏心曲面代表样段、四个材质机位、保护拒绝及审阅绑定 | `mise exec -- python -B tests/engine/curved-surface-review.py` |
| 建筑方案闭环、空间图与实际通路反例 | `mise run test -- architecture-workflow` |
| 公共入口、归卷阁粗布局候选与真实审阅图 | `mise run test -- architecture-preview` |
| 建筑活动失败回放、差分缩减和源保护 | `mise run test -- building-failure-replay` |
| 单栋联合选址、固定位置对照、河面桥接与续编 | `mise run test -- terrain-site-selection` |
| 入口亭立面排窗、门洞通行与同机位真实出图 | `mise run test -- contextual-facade-preview` |
| 模块化对象、结构杆件与窗框 | `mise run test -- modular` |
| 外部资产库的离线、完整性与回滚 | `mise run test -- asset-libraries` |
| 外部资产库桌面流程 | `mise run test -- unified-assets` |
| 工作台旅程、焦点与窗口布局 | `mise run test -- studio-redesign` |

整栋评分的留出样例使用归卷院和折角铜顶展馆。从源码根目录先执行 `mise run ci:build`，再执行 `mise exec -- node tests/desktop/building-quality.mjs --held-out` 生成制作源、审阅包和真实渲染。在读取图像后，用 `review-record` 的量表观察字段登记评审。

加上 `--output <全新目录>` 保留失败回放回归的隔离工作区和 `results.json`。堵梯口和错站柜台侧的包均可用各自的 `replay.json` 从普通 CLI 复跑。用法见[建筑活动失败回放](../.agents/skills/minecraft-nbt-modeler/references/architecture-workflow.md#建筑活动失败回放)。

入口亭立面套件派生 9、19、31 格三种面宽及 6 格拒绝用例，在 `build/contextual-facade-*` 留下输入、SNBT、回读证据和同机位纹理 PNG。验收索引为 `results.json`，出图依赖锁定的 Playwright 浏览器。

风格量化专项可在构建前端后运行 `mise exec -- node tests/desktop/building-quality.mjs --style`。命令生成四个已落盘的梁架对照，核对 CLI 与桌面结果，写出 `style-results.json` 和桌面截图。

### 细部引擎原型

从仓库根目录运行，输出目录须不存在。

- 运行 `mise run test -- detail-search` 验证半格接触、明确删除范围、确定性候选和失接状态。
- 运行 `mise run test -- detail-candidate-review` 验证公共可见及可读样本。被遮挡或过暗的候选应降低证据覆盖。
- 运行 `mise run ci:build` 后，用 `mise exec -- python -B tests/acceptance/detail-engine-study.py --case generate --output build/detail-engine-generate` 从现有空白窗跨和檐角生成候选。把 `--case` 改为 `repair` 或 `building` 并指定新的输出目录，可跑受控失接修复或整栋阅览馆。

实测试件由脚本构造宿主并冻结目标。搜索使用已声明的方块状态或构件配方候选。固定正视与侧视下对最多三个不同构造实际出图，用共同有效像素重算既有卷积频带。候选在正式派工提交前单独预览，结果经现有三级提案、检查点、证据、监理、合模和技术初稿保存。查看 `trial.json`、`search-result.json` 和 `candidate-comparison.json`，整栋实图位于 `building-preview/`。技术初稿需要独立视觉与游戏验收。整栋用例还运行两个正式检查点。首轮合法构造的卷积报告驱动第二轮 `supervision_detail_search`，`feedback-rounds.json` 留存公共掩模下的差值和旧证据拒绝复验。整栋跑完后，可用 `mise exec -- node tests/desktop/authoring-workflow.mjs --supervised-workspace <整栋试验工作区> --detail-candidate` 从制作批次核对提交后候选、频带表和两条已解决的监理意见。

用 `mise exec -- python -B tests/acceptance/detail-engine-factorial.py --output build/detail-engine-factorial` 运行留出窄窗生成和长檐修复。每个宿主分别比较固定配方池及联合搜索池，每个池内共用图、参考与裁框，记录首个合格方案和卷积选择的方案。两池的公共掩模可以不同，原始分数只在同一池内比较。输出含两组顺序互换的匿名实图。用官方 `reference review-record` 按 `blind-<fixed|search>[-reversed]-human.json` 登记真人观察，程序观察使用 `-agent.json`。同一试验可用 `mise exec -- python -B tests/acceptance/detail-engine-factorial.py --audit <试验目录>` 复验图、记录及顺序交换，并分别汇总，不生成缺席的投票。`mise run test -- detail-study-events` 复验模型试验采集器对传输回退和额外工具事件的区别。

用 `mise exec -- python -B tests/acceptance/detail-engine-facade.py --output build/detail-engine-facade` 生成完整立面初稿。两种构造共用同一个壳体与机位，八跨窗、入口、四面连檐和前后山墙收边统一选型。输入和候选预览分别在 `previews/baseline`、`previews/flat`、`previews/layered`。默认将分层方案提交技术监理并保存可回读初稿，可用 `--profile flat` 走同一流程。`convolution-comparison.json` 是相对原壳体的分区变化，`trial.json` 关联实际方块、逐面接触、路线验证及初稿实图。

用 `mise exec -- python -B tests/acceptance/detail-engine-interior.py --output build/detail-engine-interior` 实测阅览馆室内候选。四套组合先通过原有接触与整模通路，再用顾客、员工、阅览桌和书架的实际操作面筛选。试验经监理检查点、提案、合模和制作版回读复核四处站位，输出 `trial.json`、`guided-search.json` 和同机位实图。`mise run test -- detail-search` 另外检查走得通却够不到、站到错误一侧、跨越授权读区以及半砖高度反例。

用 `mise exec -- python -B tests/acceptance/detail-engine-diversity.py --output build/detail-engine-diversity` 对照三个候选预览名额下的默认排序与几何多样选图。两组用相同半格屋面、窗组、四面檐口、入口型库和相机。每组回读实际候选，记录搜索状态数、最小半格形状距离、各构造的选型覆盖和耗时。另用相同合格池大小复验默认搜索再做多样选图的结果。输出整栋和入口同机位拼图，`trial.json` 关联每张预览使用的模型与相机。几何距离用于说明候选区别，美术采纳另审。

用 `mise exec -- python -B tests/acceptance/detail-engine-composition.py --output build/detail-engine-composition` 对照三份自由搭配与三份按建筑意图搭配的整栋实图。两组都使用多样选图、相同半格顶和同一套构件变化。记录各候选命中的搭配、实际掉出的分支和相机指纹。保存石套样例后回读检查点、原有路线和重复搜索。`trial.json` 保存搭配证据，选样和保存用于技术验收。

用 `mise exec -- python -B tests/acceptance/detail-engine-window-bays.py --output build/detail-engine-window-bays` 实测按窗口尺寸生成窗套。八处窗跨覆盖四个墙面、三种开口宽度，通过包内租约直接生成三套方案，保留原玻璃、墙归属和静态路线。输出宽窗近景、整栋同机位图、生成记录和保存后的制作版复验回执。

用 `mise exec -- python -B tests/acceptance/detail-engine-eave-runs.py --output build/detail-engine-eave-runs` 实测 L 形档案廊的三种连续檐带。三组共用墙线、屋面和机位，各保留一个内凹角与五个外凸角。选中样例保存前后回读六段真实接面、逐列背衬和静态通路，并保存整栋图与院角仰视。细部搜索回归另覆盖狭窄凹口、无承托直段、间断背衬、已有相邻楼梯和越权读区。

在已有档案廊试验目录的基础上，用 `mise exec -- python -B tests/acceptance/detail-engine-archive-transfer.py --source build/detail-engine-eave-runs --output build/detail-engine-archive-transfer` 验证雨檐、借还台、桌席和书柜的组合迁移。脚本按源哈希将档案廊克隆到新工作区，用四个独立工作包进行候选、检查点、固定机位渲染和合模。整栋保存回读后从入口逐一验证操作点。输出 `trial.json`、`whole-route-audit.json`、合模记录和整体及细部同机位图。

档案廊的 `window-join/audit.json` 另记录同一窗台交接的两次装配。分包分别提交直楼梯时应在合模检出内角变形。两个支托按联合形状提交后应通过合模，并从保存后的制作版复核楼梯与路线。

用 `mise exec -- python -B tests/acceptance/detail-engine-archive-bearing.py --source build/detail-engine-archive-runtime-review --output build/detail-engine-archive-bearing-review` 复验真实北窗雨眉的半格承托。两包各自改动有接面，合模后七块半砖共同悬空。调整后保留三个接点，再保存回读并生成三组同机位渲染。

加 `--compare-repairs` 可重放合模回执自动给出的三种方案，生成高分辨率同机位对照及共享卷积和深度评分。脚本用与原窗带最大卷积分频偏差最小的方案走原工作包提交与保存流程，回读模型指纹须与修复回执一致。

室内顶构可用 `mise exec -- python -B tests/acceptance/detail-engine-archive-ceiling.py --source build/detail-engine-archive-repair-selected --layout build/detail-engine-archive-runtime-review/trial.json --output build/detail-engine-archive-ceiling-review` 实测。两个叶子工作包安装两翼梁架和短吊链，验证梁端接面、灯下净空、反向缺件和保存后操作位。脚本输出入口、两室近景和整栋剖视的同机位对照。

`tests/acceptance/detail-engine-reading-hall-ceiling.py` 在第二栋馆验证声明式梁架搜索、同批组合、监理及保存。`--source` 接受入口雨檐试验的 `result.json`，`--source-workspace` 指向原制作工作区，`--activity-receipts` 使用借还台、阅览桌席和书墙的三个 `result.json`。脚本复验新旧梁位实际间距及保存后的站位证据。

`tests/acceptance/detail-engine-support-audit.py` 通过公开 `model` 动作扫描已保存的两栋建筑。`--reading` 和 `--archive` 分别指向各自的顶构审阅工作区。脚本另在独立副本拿掉两处实际北窗背衬，按扫描回执自动把七块断开的半砖区域标到同机位图上。

用 `mise exec -- python -B tests/acceptance/detail-engine-reference-bearing.py --scan build/detail-engine-support-audit-review --output build/detail-engine-reference-bearing-review` 走通已保存悬空稿的历史承托恢复。先通过 `support_audit.reference` 生成候选，再通过普通补丁动作复跑并比较保存稿的全模型指纹与先前制作稿。

用 `mise exec -- python -B tests/acceptance/detail-engine-synthesized-bearing.py --scan build/detail-engine-support-audit-review --output build/detail-engine-synthesized-bearing-compared` 只从当前受控断开的模型拟合半砖和阶托。在同机位比较两类两处补接方案，默认保存阶托试验稿，并核对整栋扫描及候选指纹。

用 `mise exec -- python -B tests/acceptance/detail-engine-reading-hall-floor.py --source build/detail-engine-reading-ceiling-review --output build/detail-engine-reading-floor-composed` 验证栖雨阅览馆的齐平嵌地，每次运行选用新的输出目录。脚本对照两种材质，并用保存版复核十四条离散路径和正交深度捕获，输出五组同机位图。

`tests/acceptance/detail-engine-local-light-review.py` 在固定视角下测量保存模型的灯具预览溢光。`--before` 指向原铺地工作区，`--after` 指向新铺地工作区，`--output` 使用新目录。脚本量化亮斑，核对恢复默认的像素结果，再用同一选定比例输出铺地前后图。

用 `mise exec -- python -B tests/acceptance/detail-engine-archive-finish.py --source build/detail-engine-archive-transfer --output build/detail-engine-archive-finish` 继续验证低坡屋面和室内细化。脚本复核屋面半格接面、四盏吊灯、八项使用站位及窗边两项 1.2 格净宽要求，并输出相同相机下的整栋、剖视、借还台和阅览区对照。

可将上一版和当前版的 `trial.json` 交给 `detail-engine-vanilla-stairs.py`，使用 Java 17 和 [Mojang Java 1.20.1 官方 server.jar](https://www.minecraft.net/en-us/article/minecraft--java-edition-1-20-1) 复验楼梯。脚本校验 JAR 后调用原版横向邻块更新，核对四邻组合以及档案廊中的干燥云杉、深色橡木和暗海晶石楼梯。该探针在内存中运行。

```powershell
mise exec java@17 -- python -B tests/acceptance/detail-engine-vanilla-stairs.py --server-jar <server.jar> --before <上一版trial.json> --after <当前版trial.json> --output <新报告.json>
```

用 `mise exec -- python -B tests/acceptance/detail-engine-hierarchy.py --output build/detail-engine-hierarchy` 对照建筑主次筛选前后的三份整栋预览。固定半格屋面与通檐，按实际半格形状核对主门罩的持续宽度、相对窗套的高度和出挑、檐下分缝。试验保留低门框、孤立凸饰和齐檐重冠等反例，并回读通过方案的制作版、同机位预览和规则证据。

用 `mise exec -- python -B tests/acceptance/detail-engine-study.py --case building --relief-feedback --output build/detail-engine-relief` 实测檐口深度反馈。再用 `mise exec -- python -B tests/acceptance/detail-engine-relief-controls.py --workspace build/detail-engine-relief` 比较独立目标、只换材质、初稿和修复方案，输出同机位实图与公共采样报告。可加 `--window-fixture build/detail-engine-window-bays` 并提供一个新 `--workspace`，在六格宽窗上复核深度证据。监理桌面用例可对制作版传 `--relief-evidence` 检查「几何起伏」列。

用 `mise exec -- python -B tests/acceptance/detail-engine-study.py --case building --multiview-feedback --output build/detail-engine-multiview` 复验同一检查点的正视与侧视报告在指定尺度上补足证据。试验分别记录只用侧视与联合调用的排序结果，同时核对重复机位、误绑参考图、窜改深度和同名异界的拒绝行为。对六格宽窗的独立摄影对照可给 `detail-engine-relief-controls.py` 的窗跨模式追加 `--oblique`。桌面监理用例追加 `--multiview-evidence` 检查两个机位面板。

用 `mise exec -- python -B tests/acceptance/detail-engine-relief-controls.py --view-conflict --workspace build/detail-engine-multiview-conflict` 从实图复验同一构件在两个方向上出现增、减反向证据时停止优先排序。`trial.json` 保存原机位报告和分尺度状态。

### 等预算试验验收

从源码根目录运行 `mise exec -- python -B tests/support/building-quality-trial.py <试验目录>/coordinator.json` 校验已经冻结的两组输入。各组应共用制作源、技术回执、机位和修改预算。技术回执使用 `plan-check` 中的技术检查结果，两组分别追加房间评分与整栋评分。试验协调文件保留分组和验收目标，供协调员核对。

加入 `--records <试验目录>/rounds.json` 可汇总独立修改和盲评。该 JSON 顶层按样例 ID 分组。每例有两个字段。

- `rounds` 按组 ID 记录 `input_sha256`、`agent`、独立的 `run_id`、`rounds: 1`、`elapsed_seconds` 和 `outcome`。后者采用 `quality-check` 的请求对象。续版直接来自共同初稿，检查用回读的方块与墙层计算实际改动量。
- `blind` 由协调员记录 `reviewer_knew_groups: false` 及 `votes`。每条投票写 `reviewer`，并使用 `{path, sha256}` 分别绑定本轮 `reference review-prepare` 的私有 `binding` 和 `review-record` 的 `record`。两种路径都以创作工作区为准。用户与独立 Agent 分别投票。用交换顺序后的匿名包再请同一评审 Agent 作答，同时把该盲审评审的分项等级转记到各制作版的 `architect review-record`。

输出保留同机位修复率、用户与 Agent 偏好、平局、交换顺序的一致性、必要路线回归和修改成本。缺回执、不同条件或超出改动预算时可查验收缺项。替换默认反馈还需在整栋专项回归中通过必要路线和操作面反例。

固定自然语言任务、脚本化复验、外部布局候选和待评图包见[整栋生成与修改基准](../docs/development/BUILDING_GENERATION_BENCHMARK.md)。

单独运行一个检查：

```powershell
mise exec -- node --test tests/node/app-settings.test.cjs
mise exec -- python -B tests/engine/roof-curves.py
mise exec -- python -B .agents/skills/minecraft-nbt-modeler/scripts/fixtures/run.py check_collision_fixtures.py --output build/collision-regression.json
mise run build:web
mise exec -- node tests/desktop/default-preview-desktop.mjs
```

`engine/` 沿用原来的文件名和独立运行方式。多数 Python 文件使用连字符命名，不符合默认 `unittest discover` 的 `test*.py` 模式。`mise run test -- modelling` 通过 `engine/modelling-suite.py` 显式枚举 `modelling-*.py`。

已有生产前端构建时，`mise run test -- --prebuilt retrieval` 跳过套件内的构建步骤。CI 在设置 `NBTCREATOR_TEST_EXE` 后使用 `mise run test -- --desktop-only retrieval`，只执行套件中的桌面脚本。套件名之后的参数传给最后一个执行步骤，例如 `mise run test -- portable --directory dist/full-folder`。

`node/` 中 `component-move.mjs`、`prompt-creation.mjs` 和 `workspace-resolution.cjs` 也使用 `node --test`；`feedback-evidence.mjs` 是直接执行的断言脚本。`task-cancel.mjs` 会启动真实 Python 工作，需要显式传入尚不存在的输出目录：

```powershell
mise exec -- node tests/node/task-cancel.mjs --output build/task-cancel-check
```

## 特殊前置条件

从仓库根目录运行 `mise run test -- detail-diagnostics --output build/detail-diagnostics-example`，可在尚不存在的目录保留窗跨与檐口的实图、合成对比图以及定位报告。

从仓库根目录运行 `mise run test -- facade-supervision --output build/facade-supervision-example`，可保留窗套与檐口的两轮实图、报告与正式提交回执。执行者和监理在该集成测试中由固定脚本调用，适用于验证工作流行为。

概念图外部验收在 `tests/acceptance/`。从仓库根目录通过 mise 运行这些脚本，所有输出均使用新目录。四组对照和真实监理依赖已登录的 Codex CLI，可用 `--codex` 指定可执行文件。

| 脚本 | 输入与输出 |
| --- | --- |
| `concept-facade.py` | 指定木石校准图和输出目录。保存固定锚点、五种候选和定位对比。 |
| `facade-supervision-study.py` | 指定含 `sandstone.png` 与 `industrial.png` 的目录及输出目录。执行四组、保存预算和实际用量。 |
| `summarize-facade-study.py` | 指定已完成的试验目录。审计预算，保存交换顺序的匿名对比及可读报告。 |
| `live-facade-supervision.py` | 指定工业概念图和输出目录。真实模型审阅，分别指导两个受限会话，复验后由三级登记正式候选。 |

三个实图的标点基于验收样本的固定像素位置。换图时需要重新登记该样本的标注和基线。四组试验测量已知动作范围内的修复表现，真实模型调用及盲评独立于常规自动回归。

- 桌面检查使用隔离的合成工作区，窗口默认最小化。保留现有截图辅助代码，不触发已记录的全屏问题。
- `desktop/production-server.mjs` 等生产前端检查需要先构建网页；`desktop/project-performance.mjs` 还需要其配置的 Playwright 浏览器。按所属任务及脚本要求准备环境。
- `desktop/portable-smoke.mjs` 和产品验收需要已生成的便携包或完整目录，见[构建与发布](../docs/development/CI_CD.md)及[产品验收](../docs/development/PRODUCT_ACCEPTANCE.md)。
- `desktop/ai-live-desktop.mjs` 会调用指定配置的真实 API；普通回归使用本机模拟服务。真实 API 的调用方法见[使用指南](../docs/guides/USER_GUIDE.md#ai-与-agent-协作)。
- `mise run gpu:test` 要求可选 GPU 环境；`mise run ornate:test` 要求相邻的 `NBTCreator-AssetLibrary` 仓库。
- 基准、复杂场景及现有工作区审计需按脚本参数显式运行，例如 `engine/fitting-shapes-benchmark.py`、`engine/fitting-shapes-complex.py`、`engine/workspace-library-audit.py`。
- 大型组装验收生成约 38 万方块并执行真实材质渲染，耗时和内存明显高于普通回归；结果保存在 `build/large-assembly-scale-*`，静态走测和截图不代表游戏内验证。
- 曲面引擎回归覆盖偏心退台宿主、凸饰转角、凹槽背衬、跨层支承及素材绑定。另有可选的代表样段检查，生成约 25 万块宿主，在同一候选中核对斜搭板、双暗窗、切槽和开口卷纹。它使用生产渲染器输出正面、斜面、剖面和远景，运行前需构建前端。结果保存在 `build/curve-review-*`，从 `acceptance.json` 可找到候选、保护拒绝、成对渲染和审阅清单。视觉结论由人工查看这些图像后记录。
- 用 `mise exec -- python -B tests/engine/pattern-repeat.py --output build/pattern-repeat-review --render` 在全新的目录保留周期纹样候选、回执和材质预览。生产渲染需先构建前端。

## 新增或移动测试

1. 根据执行环境选择目录；可复用的辅助代码放在 `support/`，合成数据和输出写入隔离临时目录或被忽略的 `build/`。
2. 逻辑回归优先沿用 `*.test.cjs` / `*.test.mjs`；Electron 旅程沿用 `*-desktop.mjs`；Python 沿用所在模块的独立脚本方式。
3. 将新增测试加入 [套件清单](suites.mjs) 中合适的套件。新套件会出现在 `mise run test -- --list`，无需新增 npm 或 mise 别名。按需在 CI 中调用该套件，或将用例加入产品验收。
4. 移动时同步检查相对导入、仓库根目录推导、fixture 调用、套件、验收和当前文档。

[CI 工作流](../.github/workflows/portable.yml)与[产品验收清单](../config/product-acceptance.json)是不同范围的显式执行清单。`docs/archive/` 保留当时的历史路径和结果，不作为当前命令入口。

## 创作模式回归

在仓库根目录运行 `mise run test -- creation-workflows`。引擎回归使用临时创作工作区、冻结 CLI 和 Chromium 实际出图，覆盖强模型升级、局部失败、原请求重试、A/B 比选和制作版回传。桌面回归通过本机模拟接口核对模型档位及提示词入口。模型回复和观察记录为测试数据。

## 细部引擎实测步骤

屋面瓦阶排布可用 `mise exec -- python -B tests/acceptance/detail-engine-archive-roof-courses.py --source build/detail-engine-archive-ceiling-review --original build/detail-engine-archive-access --runtime build/detail-engine-archive-runtime-review/trial.json --output build/detail-engine-archive-course-review-demo` 复跑。试验固定两端高程，评估各候选的实几何落差和连续跨度，经监理与合模保存，再从同机位核对整栋和屋谷。正交深度卷积回执和八项室内操作位的复验收录在 `trial.json`。

有经过哈希校验的原版 Java 1.20.1 服务端包时，可以在仓库根目录复跑两栋保存稿的实形状通路验收。

```powershell
mise exec -- python -B tests/acceptance/detail-engine-vanilla-routes.py --server-jar build/vanilla-stair-oracle-1201/official-server.jar --archive build/detail-engine-archive-course-reviewed --reading build/detail-engine-reading-floor-composed --output build/detail-engine-fixture-clearance-demo
```

脚本只在输出路径的临时目录提取依赖类。通过原版碰撞盒复查 14 种干湿灯具状态、窄灯间的两种通行宽度、两栋共 25 条路线及两种受控故障。实例模型与包保持原哈希，详见 `report.json`。

折岸档案廊凹庭的薄窗可用下面的验收脚本复跑，两翼已装窗各走一个监理工作包。保存后回查原版侧向连接、窗板实际净空和八项室内操作位。正交卷积回执和原版碰撞盒测试附在 `trial.json`。

```powershell
mise exec -- python -B tests/acceptance/detail-engine-archive-glazing.py --source build/detail-engine-archive-course-reviewed --runtime build/detail-engine-archive-runtime-review/trial.json --server-jar build/vanilla-stair-oracle-1201/official-server.jar --output build/detail-engine-archive-courtyard-glazing-demo
```

透明窗量测复验使用 `mise exec -- python -B tests/acceptance/detail-engine-glazing-buffers.py --glazed build/detail-engine-archive-window-refinement --original build/detail-engine-archive-course-reviewed --output build/detail-engine-glazing-depth-demo`。脚本比较两组原有材质 PNG 和常规图层的哈希，对两处实际窗跨输出相同机位下的玻璃起伏与颜色卷积。专项 `mise run test -- detail-diagnostics` 另验证遮挡、薄玻璃的实际进深、缺失图层及哈希篡改。

栖雨阅览馆四面窗的实测用 `tests/acceptance/detail-engine-reading-glazing.py`。只传 `--source build/detail-engine-reading-floor-composed --output <新目录>` 可生成清薄窗、浅灰薄窗，以及四格宽窗中梃的同机位对照。另加 `--server-jar build/vanilla-stair-oracle-1201/official-server.jar --choose gray gray gray gray` 时，经北、南、西、东四组工作包保存技术审阅稿。八扇窗的实际连接、原版碰撞盒和既有路径复验写入 `trial.json`。

栖雨阅览馆两端山墙的高窗验收使用 `mise exec -- python -B tests/acceptance/detail-engine-reading-gable.py --source build/detail-engine-reading-glazing-reviewed --floor build/detail-engine-reading-floor-composed --server-jar build/vanilla-stair-oracle-1201/official-server.jar --output build/detail-engine-reading-gable-demo`。脚本走两组监理，验证外木框背面、横梁脚下和窗头两端的半格接面，回读十四项既有路线，并保存前后整栋、前后山墙和厅内机位。 `trial.json` 收录玻璃几何卷积、受控断接和原版玻璃邻块更新记录。

### 山墙高窗的原版光照回放

在仓库根目录执行。需要 Java 17 或更高版本，以及已有的官方 Java 1.20.1 服务端包。脚本按哈希校验输入包并在临时目录提取其类。

```powershell
mise exec -- python -B tests/acceptance/detail-engine-native-light.py --server-jar build/vanilla-stair-oracle-1201/official-server.jar --before build/detail-engine-reading-glazing-reviewed --after build/detail-engine-reading-gable-refined --floor build/detail-engine-reading-floor-composed --output build/detail-engine-reading-skylight-demo
```

用 `trial.json` 查看 0 至 15 的天空光、方块光和两者最大值。保存稿另与封回高窗但保留新木框的副本对比。场景是实际 SNBT 加固定平坦地台与空白周边，发布文件含区域边界、前后模型哈希、两个加载边界的复核和受控试件结果。 `levels.csv` 保留逐格数据，`skylight-section.png` 为中轴剖面。

阅览馆分区补灯使用 `mise exec -- python -B tests/acceptance/detail-engine-reading-light.py --source build/detail-engine-reading-gable-refined --light-audit build/detail-engine-reading-skylight-audit --floor build/detail-engine-reading-floor-composed --server-jar build/vanilla-stair-oracle-1201/official-server.jar --output build/detail-engine-reading-task-lights-demo`。脚本用原版光照比较六种移挂、降高与新增组合，保护测量到的通道和低位室内亮度，验证保存后的挂点、吊灯原版存活及 14 条路线。输出包括同机位室内照片及 `trial.json` 的原版光照与支承回执。

保存稿换向复验用 `mise exec -- python -B tests/acceptance/detail-engine-native-orientation.py --reading build/detail-engine-reading-task-light-reviewed --archive build/detail-engine-archive-window-refinement --floor build/detail-engine-reading-floor-composed --server-jar build/vanilla-stair-oracle-1201/official-server.jar --output build/detail-engine-orientation-demo`。来自真实构件放置入口的四分之一转与镜像组合由原版块状态、StructureTemplate 坐标和碰撞盒交叉验证。转角形态另外走原版邻块更新，雕纹书架保留各个槽位状态，玻璃、吊灯与既有路线在全部组合复验。输出 `trial.json` 和两栋实际换向图。

折岸档案廊的低屋脊、借还台和窗边阅览席可从仓库根目录同时复跑。沿用上一版屋面与室内机位，要求已生成的输入工作目录和官方 Java 1.20.1 服务端包。

```powershell
mise exec -- python -B tests/acceptance/detail-engine-archive-lower-roof.py --source build/detail-engine-archive-window-refinement --original build/detail-engine-archive-access --courses build/detail-engine-archive-course-reviewed --runtime build/detail-engine-archive-runtime-review --cameras build/detail-engine-archive-whole-comparison/cameras.json --server-jar build/vanilla-stair-oracle-1201/official-server.jar --output build/detail-engine-archive-roof-interior-demo
```

挑选低半格屋脊时传 `--peak-drop 1`。脚本保存各组瓦阶候选、安全接缝复验、屋面深度卷积和整栋原版静态通路回放，并生成匹配机位的整栋、屋谷、借还台、阅览席和两张剖视图。

折岸两翼瓦面交接复验使用 `mise exec -- python -B tests/acceptance/detail-engine-archive-valley.py --source build/detail-engine-archive-roof-interior-lined --server-jar build/vanilla-stair-oracle-1201/official-server.jar --output build/detail-engine-archive-valley-demo`。它使用现有屋面求解真实瓦阶状态，回读接地、檐脊、封闭低洼与原版路线，再输出整栋、屋谷、交接特写和深度卷积记录。

折岸档案廊窗边查阅架以 `mise exec -- python -B tests/acceptance/detail-engine-archive-reading-stand.py --source build/detail-engine-archive-valley-refined --output build/detail-engine-archive-reading-station-demo --server-jar build/vanilla-stair-oracle-1201/official-server.jar` 复跑。桌端用 `--end start` 或 `--end end` 选择。用 `trial.json` 查看两种候选的支座、从实际站位到板面的视线首个交点、查阅架原版轮廓与原路线。脚本输出窗边站位、主廊和整栋的匹配机位图。

折岸档案廊后柜的操作验证使用 `mise exec -- python -B tests/acceptance/detail-engine-archive-service-case.py --source build/detail-engine-archive-reading-station --output build/detail-engine-archive-service-case-demo --server-jar build/vanilla-stair-oracle-1201/official-server.jar`。从原版方块选取轮廓回放三种器具的命中面、玻璃遮挡反例和整栋路线，并输出后台、主廊和整栋的同机位对照。

薄件支承和断链补丁可从项目根目录用 `mise exec -- python -B tests/acceptance/detail-engine-fixture-support.py --archive build/detail-engine-archive-service-case --reading build/detail-engine-reading-task-light-reviewed --server-jar build/vanilla-stair-oracle-1201/official-server.jar --output build/detail-engine-fixture-support-demo` 复跑。脚本在各自制作副本切除上段链条，先记录原版直接挂点，再生成参考补丁并回读整栋接地。附同机位的折岸试件图和两栋的原版碰撞盒证据。

在完整折岸保存稿上复核断链拦截与监理保存，运行 `mise exec -- python -B tests/acceptance/detail-engine-fixture-supervision.py --source build/detail-engine-archive-service-case --output build/detail-engine-fixture-supervision-demo`。回执包含完整检查点拒绝、受限读区提交拒绝、参考补丁复验、合模与源几何核对。两座远端承托各自合格而合模断接的反例在 `mise run test -- authoring-merge`。

折岸入口地台实测用 `mise exec -- python -B tests/acceptance/detail-engine-archive-entry-landing.py --source build/detail-engine-archive-service-case --output build/detail-engine-archive-entry-demo --server-jar build/vanilla-stair-oracle-1201/official-server.jar`。在同一机位比较两种踏面进深，默认保存两格踏面版。保存稿回放低平台到柜台、原有路线和柱灯的原版留置条件，并附整栋、街侧及新脚位图片。还可传 `--choose compact` 复跑一格踏面版。

折岸背墙的高侧窗与石墙脚使用 `mise exec -- python -B tests/acceptance/detail-engine-archive-rear-reveals.py --source build/detail-engine-archive-entry-reviewed --output build/detail-engine-archive-rear-demo --server-jar build/vanilla-stair-oracle-1201/official-server.jar` 复跑。默认选择连续玻璃，也可传 `--choose mullion` 查看中梃版本。脚本记录原版玻璃窗连边、坐实的柱础、门廊至借还台及背墙通行，并输出整栋、外侧、室内和正交深度对照。

折岸凹庭的铺地、种植池和外圈连接可用 `mise exec -- python -B tests/acceptance/detail-engine-archive-courtyard.py --source build/detail-engine-archive-rear-reviewed --output build/detail-engine-archive-courtyard-demo --server-jar build/vanilla-stair-oracle-1201/official-server.jar` 复跑。默认选择低叶簇，可传 `--choose layered` 看两段高低变化。庭院单独合模的断路反例、接通台沿后的重新合模、正式路线与新增站位的原版碰撞回放均写入 `trial.json`。另生成整栋、庭院、凳前以及外圈转角同机位图。

凹庭脚位与整圈地台选区由 `route_repair` 自动计算补铺方案。原凹庭复跑命令可另传 `--reference build/detail-engine-archive-courtyard-reviewed`，核对选用方角版后的完整几何、墙层和上次人工核对版一致。所有补铺备选与花池组合后都重走街面到凳前，原版证据及转角匹配机位回执由 `trial.json` 引用。

在当前屋顶和室内稿上复跑东翼护边，用 `mise exec -- python -B tests/acceptance/detail-engine-archive-edge-guard.py --source build/detail-engine-archive-roof-interior-v2 --route-reference build/detail-engine-archive-courtyard-auto/trial.json --output build/detail-engine-archive-edge-guard-demo --server-jar build/vanilla-stair-oracle-1201/official-server.jar`。两案分别走同一批屋内外路径，木栏和矮石边的技术复验及造型比较写入报告。控制样本保留台沿和柱础，移除一格护边，再用原版重放同一路径。用 `--choose parapet` 可保存矮石边备选。

窗套竖框和窗台端头用 `mise exec -- python -B tests/acceptance/detail-engine-archive-sill-seats.py --source build/detail-engine-archive-edge-guard-reviewed --output build/detail-engine-archive-sill-seat-demo --server-jar build/vanilla-stair-oracle-1201/official-server.jar` 复跑。六跨比较齐平双半砖与阶形石座，默认保存齐平案，也可选择 `--choose stepped`。监理读回绑定的正交图层，原版回放上下接面、楼梯更新和原走线。正面像素须分别归属石座上半面和外沿下半砖。

西檐落水细部用 `mise exec -- python -B tests/acceptance/detail-engine-archive-rain-chain.py --source <六跨窗台实测目录> --output build/detail-engine-archive-rain-chain-demo --server-jar build/vanilla-stair-oracle-1201/official-server.jar`。默认 `recessed` 保留内收落点，可用 `--choose end` 对照端头落点。脚本核对两案及保存稿的原版静态走线、空盆净空和选择轮廓，也验证移除旧梁侧向接面时监理会定位该处。

折岸书架和阅览区照明实测用 `mise exec -- python -B tests/acceptance/detail-engine-archive-task-light.py --source <西檐落水实测目录> --output build/detail-engine-archive-task-light-demo --server-jar build/vanilla-stair-oracle-1201/official-server.jar`。比较四种墙挂候选和三种阅览灯布局，按 Java 1.20.1 方块光检验站位、走线上眼高和室内空气层。回读保存稿，核对实挂点、原路线和日夜同机位图。

折岸两翼木衬顶用 `mise exec -- python -B tests/acceptance/detail-engine-archive-ceiling-lining.py --source <书架照明实测目录> --output build/detail-engine-archive-ceiling-lining-demo --server-jar build/vanilla-stair-oracle-1201/official-server.jar`。默认保存深木收边版，可用 `--choose continuous` 选连续云杉。回读逐块上下接面、原照明采样、原版灯具留置及路线，并保留室内仰视同机位图。

折岸门内的翻页纹样用 `mise exec -- python -B tests/acceptance/detail-engine-archive-entry-inlay.py --source <木衬顶实测目录> --output build/detail-engine-archive-entry-inlay-demo --server-jar build/vanilla-stair-oracle-1201/official-server.jar`。默认陶瓦版，可用 `--choose walnut` 选暖木色。脚本核对实际空白格、原地板所有权、地面几何和 Java 1.20.1 选择射线，再复跑既有走线和照明采样。

自动补拍实测用 `mise exec -- python -B tests/acceptance/detail-engine-archive-followup-camera.py --source <翻页实测目录> --sight-audit <窗台半格可见性实测的 trial.json> --output build/detail-engine-archive-followup-demo --server-jar build/vanilla-stair-oracle-1201/official-server.jar`。用真实渲染重测自动选出的脚位，分别核对漏拍的两格地饰和两个窗台半格。

薄件补拍的端到端回归在 `mise run test -- detail-diagnostics`。它从受遮挡活板门的绑定报告提取新增差异盒，由同一个入口选取可达脚位、成对渲染和复核。剖切或预览快照的图层标记排除目标时，回执保留未解决坐标并跳过拍摄。只切掉挡板时，验收会在原来被挡的脚位补拍并核实薄件。仅能到原遮挡侧、绑定另一侧的制作源、目标盒超出实际占用和报告被篡改也有对照。

同一套件比较分散薄件的单中心构图和局部构图。走廊对照含相距 31 格的两个目标，预算为一张时保留一个未解决点，允许两张时复算两处实图。 `detail-candidate-review` 另覆盖相距六格但需要朝不同方向的两个目标。

`detail-search` 验证同块位薄件从参考恢复形状并保留当前材料，覆盖预算不足、受保护块位和参考连接与实际邻块冲突。玻璃板的邻块推导对照在同一块位同时加回缺臂、移除多臂，并核对未知方向与未授权方向的状态和回执。`detail-diagnostics` 核对监理从绑定制作源复算薄件体积，并拒绝伪造数值。

围栏邻块推导也在 `detail-search`。对照核对木围栏与下界砖围栏的相邻类型、上方碰撞按并集计量、上方读区缺失，以及闭合接臂会阻断必经窄通道时的拒绝回执。细形状碰撞回归检查栏杆门关闭时拦截、打开时通行。

细形状碰撞回归也验证显式石墙让真实窄缝通过，高度 1.5 格的碰撞仍有效，加入墙柱会阻断窄缝。 `detail-candidate-review` 核对石墙接臂在上方世界格的占用量，并区分低臂与高臂的轮廓变化和碰撞体积。

偏心路径对照用 `fitting-shapes` 复跑。测试覆盖宽 0.66 格、偏移 1/32 格的水平通道，核对有地板时通过、断地板或加墙柱时失败，以及经过半格台阶后接入偏心水平段。默认操作路线返回连续路径方法与最窄净宽。

`authoring-merge` 和 `authoring-supervision` 覆盖石墙的两类邻块更新。上方覆盖改变接臂高低，柱位覆盖标签改变墙柱。两个独立通过的编辑合并后新增接臂时，合模退回具体块位。分次检查点先记录暂定结果，齐套后重新验算。

`detail-search` 另验证从邻块推导联动石墙修复，覆盖两层作为同一写入预算组、保护下层、限定上层写区和无碰撞差异的低臂转高臂。

`detail-search` 验证从实际邻块修复楼梯外角，覆盖只读取能决定转角的邻块、缺少关键读区、保留原有非形状属性，以及按已签发接缝退回会挖断半格接触的候选。

`detail-search` 另覆盖楼梯改形触发玻璃板断臂、围栏接臂及上下层石墙更新，以及独立楼梯在部分预算下仍可修、保护位置和修复范围限制。

`detail-search` 核对楼梯修复在一次试算预算下的可行候选、共用石墙的去重计费、签发接缝失败后的回退，以及联动预算截断。

`detail-search` 验证明示楼梯迁移和旋转生成完整补丁，涵盖旧端与新端转角、两类邻件、墙层迁移、陈旧输入、保护区、读区脱敏及签发接缝退回。

`detail-search` 验证从范围搜索楼梯落点时跳过占用、保护和悬空位置，保留更近与更少写入的取舍，并覆盖预试预算、正式试算预算和签发净空退回。

`detail-search` 验证为既有悬空半砖合成跨层承托，覆盖精确半格接面、已登记的净空、保护位、写入下界和有限搜索。

`detail-search` 验证两处独立悬空半砖能在统一预算内共用跨层支撑，并覆盖逐目标回读、共享位置去重和签发净空拒绝后改选路径。

`detail-search` 还验证区域扫描能区分已接地、已确认悬空、读区外、湿态和未知接面，验证范围内可修的部分仍能生成候选。

`detail-search` 也验证承托路径的最小半格接面、已有窄接面的加固、授权范围和签发检查退回。

`detail-search` 验证签发接面直接引导承托搜索，覆盖一次正式试算、局部锚点、已接地细件的加固、区域发现与两条签发路径合并。

`detail-diagnostics` 对自动裁框验证 0.5–1 格卷积的投影覆盖分母，区分跨度、可见面、亮度和取景条件，并验证监理拒绝篡改的采样数。

`detail-diagnostics` 也验证裁切补拍的正交方向、原采样密度、画幅上限、近远裁面、剖切与图层继承，以及成对实图和监理回读。已经完整入画和旧屏幕掩模均有回归。

`authoring-supervision` 验证在保留必拍机位时绑定另一对实图的补拍报告，以及重名、错配检查点、重复登记和实图变化的提交拦截。

`authoring-merge` 验证两个围栏工作包分别提交成功、混合后的连接被拒绝、更新候选后保存回执保留围栏核验结果。`authoring-supervision` 验证仅有部分提案时记录暂定差异，齐套后复核材料类别。

折岸屋面连续性用 `mise exec -- python -B tests/acceptance/detail-engine-archive-roof-continuity.py --source <屋顶与室内精修审阅目录> --output build/detail-engine-archive-roof-continuity` 复跑。输入目录的 `trial.json` 绑定同一栋建筑的前后 SNBT。脚本验证监理退回旧屋面长立沿，核对新屋面保留的檐边半格，绑定实际同机位卷积回执，并保存回读通过的屋面。

在同一命令追加 `--repair drop` 或 `--repair raise` 可复测自动候选，分别选用降低半格和保留最高点。两次应使用不同的输出目录。脚本将监理搜索补丁直接提交给原工作包，验证写入预算不足的反例，并输出同机位整栋对照。

人字坡修复用 `mise exec -- python -B tests/acceptance/detail-engine-reading-gable-repair.py --source build/detail-engine-reading-gable-refined --output build/detail-engine-reading-gable-repair`。脚本只在副本制造超高瓦带，验证坡向与原脊线，比较候选后提交改动最少的方案。输出整栋与瓦带同机位图、诊断卷积和保存回读。

折岸连续台面用 `mise exec -- python -B tests/acceptance/detail-engine-archive-work-surface.py --source <屋顶与室内精修审阅目录> --output build/detail-engine-archive-work-surface`。服务台和阅览桌分别比较两个可装配方案。脚本验证签发的桌面约束在搜索和完整检查点都能退回错误朝向或割裂桌面的方案，再保存两处通过的候选及同机位对照。

折岸台面薄收边用 `mise exec -- python -B tests/acceptance/detail-engine-archive-worktop-trim.py --source <连续台面审阅目录> --output build/detail-engine-archive-worktop-trim`。从两处实块收边出发，比较搜索自动生成的方向、长度、厚度及剩余可用面积，再经过同机位卷积、监理和合模保存。

折岸柜员动线用 `mise exec -- python -B tests/acceptance/detail-engine-archive-operation-route.py --source <薄收边审阅目录> --output build/detail-engine-archive-operation-route`。同一低分拣柜在两个位置均允许局部操作，签发的循环路线预算退回横插布置。输出分拣柜前后和两种布局的同机位图、重新计算的四段路线及通过稿。

折岸贴墙陈列用 `mise exec -- python -B tests/acceptance/detail-engine-archive-display-wall.py --source <柜员动线审阅目录> --output build/detail-engine-archive-display-wall`。比较两处不同开间的稠密书列、卷柜、留白和带实体灯座的陈列，保存入口西侧灯龛及侧墙低柜。复验背墙、柜门站位、原借还面和旧柜员循环，输出同机位卷积和整栋剖视。

折岸陈列视线用 `mise exec -- python -B tests/acceptance/detail-engine-archive-focus-visibility.py --source <贴墙陈列审阅目录> --output build/detail-engine-archive-focus-visibility`。比较两种端柜位置。两案有原地面承托，中央案挡住已有灯龛，在候选搜索和完整检查点退回。输出实际脚位同机位图、面积加权的逐目标面结果和通过稿。

屋面修复、薄收边和陈列视线脚本均可追加 `--tradeoffs` 验证非支配比较。屋面需同时使用 `--repair drop` 或 `--repair raise`。试验复跑现有约束后才量测目标，核对保脊与改动量、台面面积与收边长度的真实取舍，并验证挡住灯龛的候选未参与比较。

折岸接缝用 `mise exec -- python -B tests/acceptance/detail-engine-archive-contact-seam.py --source <陈列视线审阅目录> --output build/detail-engine-archive-contact-seam`。只在副本引入屋面与木衬的直接接面缺口，比较等面积的连续与分散缺口，复验完整闭合的保存稿。报告随正交卷积证据与三个剖切对照保存。

同一接缝命令追加 `--auto-repair` 可复核自动组合。从四处已知上半砖缺接出发，仅给出两条精确状态替换规则，由引擎生成并验证补丁。另检查一块预算的不可行结果和试算截断回执。双侧都缺时的联补和保护已有接面由 `detail-search` 套件覆盖。

高侧窗的窄接面用 `mise exec -- python -B tests/acceptance/detail-engine-archive-precise-window-joint.py --source <陈列视线审阅目录> --output build/detail-engine-archive-precise-window-joint`。原窗台底边和板间接面均登记在 1/16 栅格上，试验副本分别引入窗台承托不足与玻璃板的断连，再用自动补丁恢复原稿并回读。

高侧窗脚本可加 `--template <参考接面回执.json>`，回执由 `mise run nbt -- --workspace <陈列视线审阅目录> reference seam-template --request <JSON>` 生成。折岸的粗选底面是 `[8,6,25]` 到 `[11,6,26]`，方向 `up`、沿 `x`。粗选板间面是 `[10,6,25]` 到 `[10,7,26]`，方向 `east`、沿 `y`。回执从这两组整格范围提取窄接面，再通过正常自动修复验收。

参考请求加 `preserve_voids: true` 并把生成的回执交给高侧窗脚本，再追加 `--try-solid-glass`，可比较同一次修复中的整块玻璃和薄玻璃板。整块玻璃能恢复接合面，空面检查会量出新增占入并退回。脚本保存薄玻璃板和原窗台恢复后的同机位斜视对照。

把 `--try-solid-glass` 换成 `--repair-solid-glass`，并用新的输出目录，可测试主动恢复留空。副本只改一块为整块玻璃，保留原接合。搜索定位侵占块，并从薄玻璃板和空气中筛出能保住接合的替换件，经监理、合模和回读，输出同机位剖切。

高侧窗脚本可加 `--use-reference`，将工作区内的原始 SNBT 和哈希作为候选来源。在双块缺接和单块填堵两种副本上分别复跑。脚本同时核对哈希失效与平移错位时拒绝搜索。相同错误状态按不同位置恢复为上半砖与下半砖由 `detail-search` 套件覆盖。

高侧窗脚本可改用 `--match-reference` 验收第二个窗跨。参考搜索区保留两个接面全等的窗跨，脚本先复核两解，再用只读窗下半砖唯一定位。无匹配、锚点误取待修块及最后的合模回读都纳入验收。镜像后自动对位、未知几何让唯一性无法确认的情形由 `detail-search` 套件覆盖。

转向参考用 `mise exec -- python -B tests/acceptance/detail-engine-archive-rotated-seam.py --source <陈列视线审阅目录> --output <新的验收目录>`。将完整折岸建筑转 90°，以原朝向 SNBT 同时派生高侧窗和檐下木衬的接面处方，经过监理和合模恢复。报告包含两份签发回执、整栋和两个局部的同机位渲染。镜像、非方形画布与整格平移的组合由 `detail-search` 套件覆盖。

转向参考命令加 `--long-run` 可验收 18 格连续屋面缺接。工作包只给一次试算，检查候选池是否仍完整，并用 17 格写入预算验证搜索下界。允许短间断的 Pareto 对照仍用折岸接缝命令加 `--auto-repair` 复跑。

折岸双层操作面用 `mise exec -- python -B tests/acceptance/detail-engine-archive-stepped-worktops.py --source <陈列视线审阅目录> --output <新的验收目录>`。借还台与阅览桌各比较窄案和延伸案，并在搜索和监理退回两面单独可用但没有共同连续边的候选。保存稿复走四个登记站位并输出同机位整栋、剖视和两处台面图。

双层操作面脚本加 `--auto`，让同一已签发台面从两个材质组合和实测足迹生成方案。用缩小写入预算和撤回允许清理的旧面板复核边界。去掉承托后即使有可用表面也会被退回的反例由 `detail-search` 套件覆盖。

折岸等长净宽比较用 `mise exec -- python -B tests/acceptance/detail-engine-archive-operation-clearance.py --source <自动双层操作面的审阅目录> --output <新的验收目录>`。相同的薄木板试装在分拣柜的两个外侧，两案柜员循环长度相同，最窄净宽分别为 0.625 和 1 格。脚本用实际扫掠余量排序，记录 0.75 格要求的对照，并在监理与合模复验折岸的借还和阅览台面。

同一实测加 `--optimize-paths` 可检查先取最短、再取最宽、最后减少转向的策略。两案净宽均达到 1 格，通道侧与端面方案的柜员循环分别需要 4、2 次转向。回执同时保留原搜索顺序的路径供对照。

同形檐缘换材用 `mise exec -- python -B tests/acceptance/detail-engine-roof-edge-finish.py --fixture <archive|reading> --source <对应建筑的审阅目录> --output <新的验收目录>`。折岸样本覆盖 L 形凹角，栖雨样本覆盖带脊线的双坡。两者走同一候选搜索、卷积、监理和回读。去掉表面下的半格仍能通过顶面检查时，签发的檐缘占用检查须将其退回，该反例由 `roof-curves` 套件覆盖。

逐块定位跨样本回归用 `mise exec -- python -B tests/acceptance/detail-engine-seam-localization.py --archive <折岸同形换材目录> --reading <栖雨同形换材目录> --output <回执.json>`。每栋冻结两个窗跨，回放原稿、合法换色、分散的缺接与侵占、两处独立缺接、同一接面两侧缺接及未知形状同场的六种情况，逐项核对坐标、面向和面积。计算直接读取方块状态，试验在内存副本运行。

同一命令加 `--repair-search` 会同时复验逐块修复原因。两栋分别执行正常修复、写区不足、保护位、缺失规则、预算不足、侵占留空及仍留下半段缺口的替换反例。

跨样本定位命令加 `--joint-search` 会比较两条接缝分别搜索与联合搜索。正式窗跨验收命令加 `--split-seams --use-reference` 并传入保护空面的模板，可以在同一窗台与玻璃板上分别签发两条检查。联合补丁经监理、合模和回读，两条均须通过。

跨样本命令加 `--joint-match` 可复核两条接缝分别对位时均有多解、联合对位时唯一的情况。栖雨同时用真实的两条直角窗缝生成转向与平移对照。正式窗跨验收可在 `--split-seams --use-reference` 上再加 `--auto-align`，验证从自动对位到监理合模的正常入口。

转向参考脚本加 `--orientation-search --turns 1` 或 `--orientation-search --turns 3`，用四个候选朝向分别自动对齐高侧窗及檐下木衬。正式窗跨脚本也可在 `--split-seams --use-reference --auto-align` 上加 `--orientation-search`，验收两条检查共用一个自动求得的朝向。镜像多解、等价变换和总预算由 `detail-search` 覆盖。

用 `mise exec -- python -B tests/acceptance/detail-engine-appearance-feedback.py --output <验收目录>` 复验等形重绘。真实卷积仍测得外观差异，正式工作包搜索在当前与旧格式证据下均优先保形方案。新报告篡改区域占用会被监理退回，该反例由 `authoring-supervision` 覆盖。

跨样本窗缝命令加 `--geometry-transitions`，会比较实际薄玻璃板的两种几何修复。两栋样本中，修好一处却拆掉另一处正确窗板的候选，虽总误差下降，仍须标出新增差异。用 `mise exec -- python -B tests/acceptance/detail-engine-study.py --case building --geometry-feedback --output <验收目录>` 复验该几何门槛在正常监理搜索中的优先权。

跨样本命令加 `--world-occupancy`，会对折岸两向真实围栏验证上方格的占用并集，并对栖雨薄窗验证普通玻璃板对上一格的占用。需要下方模型证据时，收窄读区须得到待复核结论。
