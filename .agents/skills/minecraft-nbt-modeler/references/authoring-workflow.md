# 参考图与分区建模

独立家具从[构件或工作模型](parametric-components.md)出发。已有建筑中的一组家具可以用[选区编辑](selection-edit.md)读取宿主、保护支点和编译局部操作。多个空间共用楼板、梯洞、通道或装配接口，或者用户明确要求分工时，使用制作运行。

## 建立运行与分工

在创作工作区根目录，用 `mise run nbt -- batches create --request batch.json` 建立制作批次。用 `mise run nbt -- batches run --request attempt.json` 增加 `stage` 为 `authoring` 的尝试，传入批次 `id` 和当前 `revision`。后续调用传该 `batch_id` 和新尝试的 `run_id`。工作流和候选保存在该尝试目录，制作版仍随原建筑的版本链保存。

用 `mise run nbt -- machine --schema` 查询完整协议。`mise run nbt -- machine --request request.json` 接受如下请求。写请求使用唯一 `request_id`，重试保留原编号和参数。

```json
{
  "protocol_version": 1,
  "request_id": "synthetic-inn-create-01",
  "method": "authoring.create",
  "params": {
    "batch_id": "批次登记返回的 ID",
    "run_id": "批次尝试返回的 ID",
    "mode": "existing_draft",
    "task": "保留两层走线并完成旅店家具"
  }
}
```

1. `authoring.bind_reference` 登记工作区内 PNG 或 JPEG。每张图含 `id`、`path`、`sha256`、`kind`、`role` 和已知 `source`。裁片含 `id`、`role` 和 `[左, 上, 右, 下]` 原图半开像素范围。说明按 `observation`、`proposal`、`assumption` 或 `correction` 登记，校正须附依据。透视图没有尺度标定时只用于解释轮廓和布置。有标定的正交图继续用[三视图](orthographic-reference.md)，并可在 `calibration` 提交经校验的清单路径和哈希。
2. `authoring.bind_baseline` 冻结完整 SNBT 和源哈希。`spaces` 每项含唯一 `id`、`purpose` 与 `box`，建议同时交代用途所需的主件、配套和站位。`interfaces` 用 `id`、`box` 和两个空间 ID 指定共享接点。采用已有规划时传 `layout` 的路径和哈希。通路、禁改和预算沿用源建筑有效坐标上下文，普通独立整栋须有可验证的 `start` 和 `targets`。如无相邻坐标文件，在 `coordinates` 传入工作区内的文件路径和哈希。
3. 领取 `root` 后用 `authoring.issue` 把区域分给二级。二级可用一次命令签发多个三级工作包。每个叶子有独立写区，使用 `lo` 和 `hi` 的全局整数 XYZ，含两端。默认读区在写区外扩一格，并继承上级授权。可显式扩大读区以覆盖接口两侧。写区和保护不可越过上级，兄弟包的读区可交叠。三级可附加 write_selection。include 和 exclude 各接受至多 32 个盒。实际可写格是 include 的并集扣除 exclude，每个盒都必须落在一个授权写盒内。折形走廊或要保留门槛的墙面可以用这项限制，读区仍能覆盖支点和净空。
4. 每个叶子登记带 `id`、`position` 和 `intent` 的构件。`reference_refs` 可引用 `图片ID:裁片ID`，`expected_views` 保留必看机位。`authoring.context` 返回页内调色板、墙层、全局 `origin` 和 `page_receipt`。只在页内把未列出的坐标解释为空气。用 page 读取一个页，或用 pages 一次读取至多八个不同的页，依原顺序返回 contexts。两种请求的页回执相同。MCP 在同一只读工作进程复用上次已校验的基线。提交时传 `read_sha256`、必要 `page_receipts`、逐件结果和 `{pos,before:[state,wall],after:[state,wall]}` 补丁。空气用 `["minecraft:air",false]`。
5. 二级用 `authoring.report_region` 汇报覆盖和阻塞，仅引用本区叶子候选。二级制作的区域几何也通过独立叶子提交。叶子需要缩小读取页或返工时，二级可用 `authoring.reissue` 保留 ID 重新签发，生成新修订与邀请。父制作版已前进时，从当前制作版另建尝试并重签。

## 角色会话

经宿主中介调用同一 CLI。`authoring.issue` 返回的各项 `invitations` 分发给对应宿主。宿主把本包邀请写入自己的会话文件，领取成功后用返回的 `lease_token` 和 `lease.fence` 更新该文件。一级也可用已领取根包的 `batch_id`、`run_id`、`package_id`、`package_revision`、`lease_token` 和 `fence` 建立会话。

```powershell
mise run nbt -- machine --package-session <宿主会话文件> --schema
mise run nbt -- machine --package-session <宿主会话文件> --request <任务请求>
```

受限请求可省略会话已有的包和租约字段。`authoring.brief` 默认给当前层提示词及包摘要，`section=references` 按授权引用展开图片，`section=feedback` 展开本包或直接子包的回执。宿主只向代理暴露会话筛选后的动作和获准文件，不把邀请、租约文件或原始 `authoring.json` 加入提示词。文件与 shell 隔离由宿主负责。局部出图先由父级分享相关机位。

## 第三级包内监理

三级领取工作包后可用 `authoring.supervision_open` 开启包内协作。宿主使用原有 `machine --package-session` 入口，为监理与每个执行任务保存各自的会话文件。邀请绑定三级包修订和租约代次。续租延长会话有效期，重新领取或重新签发会使旧参与者失效。三级可用 `supervision_rotate` 替换指定参与者。正式签发、提交和合模权限沿用原有三级工作包。

1. **派工。** 每个 `tasks` 条目含 `id`、`components`、`write_box` 和 `read_box`，可附 `depends_on` 前置任务 ID。工作包登记的构件各归一个执行任务，写区互不相交。读取其他任务写区时声明依赖。没有依赖的任务可以并行。
2. **建议补丁。** 执行者用 `supervision_context` 获取自己的方块读区、提案修订及已领取的依赖补丁。用 `supervision_propose` 提交 `task_revision`、`depends_on` 的前置提案哈希表以及相对冻结基线的 `patches`。同一任务并发提交由修订保护。前置提案改变时重读并重提后续任务。
3. **做局部检查点。** 三级用 `supervision_checkpoint` 选择 `proposals` 的任务 ID 与提案哈希。空表可预览原始初稿。引擎在完整制作源上应用补丁并检查范围、保护、旧值、预算和已声明的必要路线。回执提供只含工作包读区方块的 `baseline` 与 `candidate` SNBT，保留全局坐标和整模画布。其中一个构件可先做样板，正式提交需要全部执行任务的完整检查点。
4. **绑定实图。** 为两个局部 SNBT 使用相同相机和设置出图。三级用 `supervision_evidence` 绑定 `checkpoint_sha256`、`manifests.baseline` 和 `manifests.candidate`。每份清单以 `{manifest, sha256}` 引用。若采用细节诊断，两个渲染使用 `--detail-buffers`，并附 `diagnostic: {report, sha256}`。和独立目标 SNBT 比较时，附 `target: {ref, manifest, sha256}`。和独立生成图比较时，附 `target: {ref}` 来核对概念图哈希和相机标定。两种写法中的 `ref` 都指工作包已授权的完整参考图 ID。监理通过 `supervision_status` 读取已授权参考和当前证据。[概念图配准与标注](orthographic-reference.md#同机位构件细节诊断)
5. **指导与复验。** 要对齐细节程度时，先读各部位的 `detail_level`，按有证据的频带给出加饰、简化或尺度调整建议。结合实图核对局部光照与色材影响。监理调用 `supervision_review`，提供 `checkpoint_sha256`、`evidence_sha256`、`status`、真实观察 `note` 与 `findings`。每条意见有稳定 `id`、全局 `pos`、`task_id`、`severity`、`state`、`note` 和 `recheck`。跨包意见填获准的 `interface_id` 与 `state=escalated`，交二级负责。执行者只能读取分配给自己的意见。二级用 `brief` 的 `feedback` 视图查看子包进展。候选或证据变化时，旧意见保留记录并标为需重新确认。

同一审阅区域的窗套或檐线可能各自位移。成对模型报告的 `local_alignment` 会记录独立的位移向量、参考及候选块位、证据来源和实图确认状态。制作源能证明同态方块移位时，以该构件的实图首表面另行核对，遮挡时保留模型记录并标明实图覆盖。不同位移同时成立时，区域使用多条局部记录。监理绑定时从方块和深度实图重新计算。

对已授权的独立目标 SNBT，可用 `search: {alignment_repair: {checkpoint_sha256, evidence_sha256, view, region, max_writes}}` 生成复位候选，并用 `task_map` 将诊断区域 ID 映射到写位所属的执行任务。搜索只采用制作源和实图都已确认的整格位移，整组核对写区、旧状态、占位和墙层，再做整栋检查。`max_writes` 计算相对当前检查点的修复写位。回执中的 `repair_patches` 解释这次复位，`task_patches` 是基于冻结源的替换提案，并保留原提案中无关的改动。已有其他任务时，`retained_proposals` 提供可沿用的提案指纹，`dependent_reproposal_required` 列出因依赖变动须重提的任务。

同一诊断区域需要分段补拍时，可用 `views` 代替 `view`，传入已绑定的一至四个机位。各机位须对应同一检查点、目标制作源和区域坐标。引擎按构件两端的世界范围和位移向量比对证据。每个要复位的构件至少需要一个机位完整确认，候选的 `movements[].confirmed_views` 记录对应机位。

整格缺件使用同形参数的 `missing_repair`。引擎按体素接面分组，从参考中读取当前为空的块，剔除同一区域已检出的移位原位置。每块待补位置至少在一个已绑定机位的参考首表面入镜。成功候选保留参考状态与墙层，并通过承托、整栋通行及已有签发检查。`missing_components` 记录组的世界范围、块数和每个机位覆盖数。写入预算仍以相对当前检查点的变动量为准。

半砖上下错误、楼梯朝向、干态玻璃板和同类围栏的接臂差异均可使用 `shape_repair`。引擎要求发生变化的参考侧、候选侧各有可区分的半格或薄件占用盒入镜，证据可来自不同机位。围栏的碰撞盒可以伸入上方格，修复始终写入所属方块。围栏的真实首个命中面落在差异盒内部时也可证明接臂入镜。补丁保留当前墙层，并沿用能表达目标几何的原材质。候选的 `shape_repairs` 记录位置、补回或移除的半格数或占用盒数，以及两侧确认机位。

干态石墙的接臂和中柱也可同格修形。诊断用 `wall_outline_visibility` 记录石墙轮廓差异，另保留通行碰撞结果。墙臂从 `low` 改到 `tall` 时，轮廓可变高 1/8 格，通行碰撞可保持一致。石墙修形要求已验证的轮廓入镜，候选记录轮廓差异盒数。四个水平邻块和上方方块须在授权读取范围内，且复算须确认修复状态在邻块更新后仍成立。

同一区域需同时复位、补齐和修形时，使用同形参数的 `reference_repair`。已确认的复位会腾出的格也可用于补件，前提是该位置的参考构造已入镜。引擎以最终状态合成一个补丁，共用写位计一次，整组复算承托、通行和签发要求。候选保留 `movements`、`missing_components` 和 `shape_repairs`。

移除已授权目标中没有的方块时，可用同形参数的 `excess_repair`，或在 `reference_repair` 中显式传 `remove_excess: true`。只检查指定区域内候选有块、目标为空的位置，仍由复位处理的移位件另行识别。每块须在至少一个已绑定机位的候选首表面得到确认，受保护位置、缺证位置或超出写位预算均会阻止整组提案。回执的 `excess_components` 记录接面连片及各机位确认数量。最终补丁还须保留其他方块已有的承托，并通过既有通行和签发检查。

在执行者提交前，可用 `authoring.supervision_reference_preview` 试拍上述参考修复。传当前检查点、证据哈希、`repair` 类型、`region`、`task_map`、`max_writes` 和一至四个已登记的 `views`。联合移除时仍使用 `remove_excess: true`。引擎在局部试拍源应用候选补丁，复用原机位、照明、剖切和遮挡掩模。每个写位须在至少一个机位的实图中恢复与目标一致的首表面，且各复核机位的测区不得出现新的错误首表面。回执列出逐机位确认的块位、改善与退步像素，以及可复算的渲染和诊断。只有通过试拍的候选才返回给执行者，仍需用正常提案和检查点流程提交。

同格修形和换材可选传 `finish: {palette, objective?, band?, views?}`，适用于 `shape_repair` 及 `reference_repair`。材质对使用**修形后状态**和目标状态，例如 `["spruce_slab[type=bottom]", "oak_slab[type=bottom]"]`。引擎只在实际修形的格内尝试授权材质对，合成后按原位置计一个写位。默认同时复核色差和纹理，亦可用 `objective: "color"` 单独复核色差。`views` 可从已登记机位选择外观证据较完整的子集。试拍先核对原几何，再用修形案的首表面作换材基线，并复验联合案的几何和周边约束。换材未通过时，符合条件的修形案仍可提案。回执的 `preview.finish` 给出取数机位、量测和采用状态。

需要保护测区中原有的可见纹理时，可传 `appearance_guard: {bands?, views?, max_regression?, max_color_regression?}`。至少指定卷积频带或色差上限。频带可用 `[0.5, 1]`、`[1, 2]`、`[2, 4]`、`[4, 8]`，`views` 默认采用本次所有试拍机位。引擎在参考、原检查点和试拍的同一首表面上量测，并排除本次写位。测区及每个已有外观证据的方块都须保留至少 80% 的原样本。任一有证据的方块，其纹理误差增量超过 `max_regression`（默认 `0.05`）时拦截候选。

传入 `max_color_regression` 后，另外计算逐块平均 Oklab 像素色差的退步量。例如 `max_color_regression: 0.02` 会拦截已验证方块中色差误差增量超过该值的候选。色差和纹理分别判定，也可只指定色差。灯光不一致或有效样本不足时返回外观缺证。每个机位的 `appearance` 给出样本、掩模、缺证和退步块位，色差量测见 `appearance.color`。[Oklab 变换](https://bottosson.github.io/posts/oklab/#converting-from-linear-srgb-to-oklab)

若已授权目标的纹理分布需要恢复，使用 `search: {material_repair: {checkpoint_sha256, evidence_sha256, view, region, palette, max_writes}}`。用 `task_map` 将区域映射到执行任务。机位须绑定独立目标 SNBT、同机位同照明渲染和自动投影区域。`palette` 列出允许的有向 `[当前状态, 目标状态]` 对，默认检测 `[0.5, 1]` 格频带，可传一个 `band`。搜索只采用共同首表面上测到偏差、模型状态确实不同且几何等效的授权位置，保留各块墙层。预算不足时优先完成强偏差所在的连片，未证、受保护和预算延期的数量各自回报。以候选补丁建立新检查点后，用 `reference compare-materials` 的 `placement` 目标同机位复测，再按监理流程审查。

同预算的换材落点可以交给 `authoring.supervision_material_preview` 自动试拍。将相同参数和 `task_map` 放在动作参数中，选填 `max_trials`（1–3，默认 3）。原检查点和试拍共用深度首表面及纹理采样。每个改动方块须保留至少一半原采样且达到最小样本数，误差严格下降才参与推荐。`selection.trials` 包含各案写位、量测和缺证位置，`candidates` 返回测得误差最低的改善案。几何与墙层以原检查点为核对基准，纹理以独立参考为目标。报告绑定试拍渲染及比较数据的哈希。采用候选仍通过执行者提案、新检查点和正式监理。

可用 `validation_views` 加入最多两个已登记的复核机位，每个机位须绑定同一检查点、独立目标制作源和同一世界范围。各机位分别计算同一批候选与改前的共同样本。额外机位须保留至少一半原区域样本，对原先有证据的改动也逐块核对。至少一个机位改善、全部机位均有足够证据且无退步的方案才参与推荐。按最弱机位的相对改善排序，平局比较平均相对改善，两处均相同则并列。基准误差为零且维持零的机位只参与检查。多机位回执在 `comparisons` 绑定各机位报告，在 `selection.trials[].views` 列出逐机位结果，包含原本可见的改动和流失样本的位置。

颜色偏差使用同一搜索或试拍入口，传 `objective: "color"` 并省略 `band`。候选仍须使用授权材质对，保留占用、薄件轮廓和墙层。引擎从共同首表面逐块量测平均 ΔEOK，按实图误差找换材落点。试拍对测区和每个已量测方块保留至少 80% 的原共同像素。主机位的每个写位须有实测改善，各复核机位均检查局部退步。回执分别提供各机位色差、样本掩模、写位未改善及周边退步的位置。

同时复核色差与纹理时，传 `objective: "joint"` 并可选填纹理 `band`。候选落点分别从色差和纹理偏差挑选。两类证据使用同一次渲染并保留各自的样本与误差。每个写位在主机位须有两类证据，且至少一类改善。各复核机位的任一通道出现局部或区域退步就拦截。推荐保留各机位、各指标的非支配候选，逐项结果见 `selection.trials[].views[].metrics`。

预算不足以完成整片换材时，可传 `layout: {face: "up"}`，也可指定其余五向可见表面。引擎从主机位实图逐半格核对同面、同标高的相邻边，忽略已被遮挡或无法验证的接触。测量参考的材质交接，在同预算内优先减少多出或缺失的半格边。小区域精确搜索，超出搜索额度时有限试摆。试拍从首表面复核原边，先通过原色差或纹理规则，再优先推荐实测错误边较少的候选。

错误总长相同时，优先截短连续长缝，再比较外观误差。报告的 `runs` 包含连续断缝数量、各长度的条数和最多八条最长断缝的起止坐标。坐标以半格为单位，缺采样处、水平台阶、不同朝向和不同错误类型分别断开。阴角转折线也独立测长。

连续饰面跨越拐角时，可传 `layout: {faces: ["north", "west"]}`。外凸角须在参考和检查点的主机位中确认同一半格的两面及相连的两侧接缝。室内阴角还可直接比较不同方块间的转折接缝，须验证两侧首表面、内侧背衬和外侧空位。阴角上的缺失或多余半格边在 `at_fold` 单独回报，并计入总长。

引擎会过滤未与拐角接通的区域。每块方块消耗一个写位，实拍须复验原有接缝和拐角证据。单面被遮挡或阴角缺少可验证背衬时会回报缺少转角证据。

一台机位无法看到两面时，可在 `layout.faces` 同级加 `views: ["side-view"]`。这里填已登记的辅助机位，与主机位合计最多三个。各机位须绑定同一参考和检查点制作源，并使用同一世界区域、几何表面模式与方块图层。引擎按世界半格坐标合并两面并去重。修改候选可由任一布局机位提供逐块外观证据，监理会自动复拍这些机位，在提供证据的机位验证该写位的改善，并继续检查其它机位的外观退步。
6. **选择正式候选。** 三级仍从 `authoring.context` 取得正式读页回执，按原流程 `authoring.submit`，另提供最新 `supervision_review_sha256`。引擎重验完整检查点、实图与实际补丁，回执关联正式候选。监理评议只记录内部复验。超时或分歧可由三级替换监理，或由三级实际看图并通过同一入口记录负责人的复验意见。

### 卷积反馈驱动的候选搜索

三级负责人可用当前租约调用只读动作 `authoring.supervision_detail_search`。提供 `search: {nodes, hosts, contacts, mode?, allow_material_variants?, match_variants?, use_stops?, selection?, compositions?, design_checks?}` 和 `task_map`。显式启用 `allow_material_variants` 时，保留具有共同几何指纹的不同材料候选。节点包含 `id`、全局 `box: [lo, hi]`、有限 `variants` 和可选的 `replace` 坐标。每个变体包含 `id` 和 `blocks`，每项为 `[坐标, 方块状态, 可选墙层布尔值]`。`hosts` 用 ID 指向读区内的宿主盒，`contacts` 提供 `{part, target, face, min_faces?}`。`face` 从构件指向接点，可用六个面或 `any`。`task_map` 把每个节点分配给一个已有执行任务。可选的 `limits` 控制搜索状态数、候选数、改动数和时限。

外窗套变体也可写为 `{id, window_bay: {opening, face, profile, frame_material?, head_material?, sill_material?, trim_material?, stair_material?}}`。`opening` 是已有玻璃或空气的一格厚世界坐标盒，宽和高最多 30 格。`face` 是窗的朝外方向。`profile` 可选 `lintel` 平梁、`cornice` 出檐和 `corbelled` 托肩。平梁向外一格，其余向外两格。窗台默认石砖下半砖，可明确使用上半砖。宽托肩窗的下半砖窗台会加对称中托。相邻构件仍由 `hosts` 和 `contacts` 指定，窗套接墙时，接点方向与朝外方向相反。

窗孔和窗前透视范围须同在一个授权读盒内。搜索自动保留其中的空气和玻璃，并从精确宿主接触中排除这一区域。开口现有遮挡时该变体报告 `WINDOW_APERTURE_OBSTRUCTED`。写盒较小时，越界变体报告 `WINDOW_BAY_OUT_OF_SCOPE`，其余变体继续检查。`generated_windows` 记录生成的尺寸、朝向、保护范围和方块数。展开后的方块与逐块传入的变体共用包内预算。

连续外檐可用 `{id, eave_run: {outline, y, profile, cap_material?, band_material?, corner_material?, stair_material?, spacing?, max_unbacked_span?}}`。`outline` 是沿墙体外边、顺时针或逆时针排列的整数世界 XZ 顶点。边 `[6,6]` 到 `[31,6]` 对应 25 格长的墙段。首点可以在末尾重复，轮廓其余部分须为无自交、相邻直边垂直的闭合折线。`y` 是上沿半砖所在的世界坐标层，`profile` 可选 `drip` 薄滴水、`fascia` 连续檐板和 `bracketed` 双层托檐。前两种出挑一格，双层托檐出挑两格。内角和外角用半砖或实体收口，楼梯托件放在直段，`spacing` 默认为四格。

台沿护边可用 `{id, edge_guard: {points, y, profile, materials?}}`。`points` 是两端均包含的整数世界 XZ 折线，直段沿轴排列，相邻直段以外的部位须留出间隙。`y` 是实底层。`baluster` 在直段放四向连接明确的原版栅栏，端点和转角落整柱和下半砖柱帽。`parapet` 用实体边墙和连续下半砖压顶。`materials` 可指定 `footing`、`newel`、`infill`、`cap`。工作包读区须包含折线两侧旧地台接面和可能改变横臂的邻位。

既有窗套用 `{id, sill_seat: {jambs, face, profile, sill_material?, stair_material?}}` 接实竖框下的半格缝。`jambs` 是同跨两端竖框最低块的世界 XYZ，`face` 是窗口朝外的方向。`solid` 将竖框脚下原下半砖升为同材双半砖，`stepped` 使底楼梯较高的一侧朝墙，`stair_material` 适用于后一案。用 `replace` 授权两格旧窗台的替换，读区须同时覆盖旧托脚、两端竖框和楼梯邻位。两端分别检查上下接面，中段窗台保持低位。

同一窗跨可在工作包中签发 `detail_checks: [{id, window_assembly: {surround, glazing}}]`。`surround` 使用同一个 `window_bay` 配方，`glazing` 可填 `material`、`mullions`、`mullion_material` 及 `sill_material`。玻璃所在面和朝向从窗套继承。完整检查点、提交和合模同时核对窗套剖面、两侧竖框接墙、玻璃接臂与上下框，以及薄窗外侧净空。多加的透明玻璃也会占用净空。等效窗套与玻璃用料可以保留。

使用 `search: {window_repair: {check, max_writes, replace?}}` 修复，并把检查 ID 映射到一个执行任务。已签发的检测范围可以大于实际写区。新补的位置采用配方用料，已有干态半砖和玻璃板优先保留原材，修正层位或接臂。已有块须在 `replace` 授权时才可替换，包括外侧净空中需要清除的块。候选按实际写位计预算，并复验邻块连接、通行和其他签发要求。

檐沿铜带、雨链和收水盆用 `{id, rain_chain: {gutter, mouth, floor_y, face, materials?}}`。`gutter` 是一个既有水平下半砖檐沿的两端坐标，`mouth` 是这条线上的落水点，`floor_y` 是下方实地所在方块层。朝外方向由 `face` 给出。可用 `materials.gutter` 指定下半砖，`materials.outlet` 指定整块挂座。写区覆盖铜带和挂座直到收水盆，读区另包含檐沿内侧旧构件和地面。工作包可用 `replace` 授权覆写这段旧檐沿。复验检查原标高、逐格旧檐接面、挂座贴梁和盆脚实地，构造按静态模型验证。

短壁挂灯用 `{id, wall_lamp: {backing, face, projection, drop?, light?, floor_y?, min_clearance?, beam?}}`。从 `backing` 的既有实墙或梁块沿水平 `face` 出挑一至三格，`drop` 是末端挂点下的链长。方向木材随横臂转正纹理。可读区同时包含既有背板、横臂、链和灯下方最近的实体。复验沿用吊灯的挂接和净空量测，实际工作位照明可另用原版区块光复查。

屋壳下的木衬用 `{id, ceiling_lining: {bays, y, field?, border?}}`。`bays` 由两端都包含的 XZ 矩形组成，相邻矩形沿侧边连通，`y` 是安装上半砖的方块层。`field` 和可选的 `border` 都用干燥上半砖，`border` 只铺在组合选区的外缘。搜索用 `replace` 登记要换材的既有上半砖。读区须包含正上方一层既有屋壳，每块衬板分别核对四个半格接面。

齐平图案可用 `{id, floor_inlay: {y, stencil: {origin, rows}, materials}}`。`origin` 给出首行首列的世界 XZ，行沿 Z 正向、列沿 X 正向。各行等长，最多 64×64。使用单个 ASCII 字母或数字指定整块材质，符号在忽略大小写时仍须唯一。点号沿用宿主铺地。复验逐格确认原地板和新地板的整块占用，监理可核对着色范围与实际齐平。

已有入口可用 `{id, door_hood: {opening, face, projection?, materials?, landing?}}` 生成半格坡雨檐。`opening` 是已有净空的一格厚门洞，宽和高为 2 至 8 格。`face` 指向室外，`projection` 为 2 至 4 格，默认两格。雨檐在门洞两边各加一格收边，用半砖与楼梯铺出半格坡。材质字段为 `roof_slab`、`roof_stair`、`edge_slab`、`edge_stair` 和 `bracket`。候选应用后检查门洞及雨檐下向外的完整通行带，左右托件须各自与原承托块有实际半格接面，并核对楼梯邻接。读区须包含门洞、承托位置和相邻楼梯，写区包含拟生成的雨檐与托件。

`landing: {apron?, tread_depth?, clearance_width?, materials?}` 沿雨檐方向增加门前地台。低平台 `apron` 与半格踏面 `tread_depth` 各支持一至三格，默认一格和两格。门洞脚位至少为 Y=2，给两级落差留出实底。回执列出低平台、半格踏面、高平台和门槛的脚位及每段路径。跨高差按 0.6 格玩家宽度检查，`clearance_width` 指等高门前段的净宽，默认 1.2 格。边柱石础前另有托座坐标 `sconce_mounts`，可交由 `pendant_lights` 核对接面与净空。材质可按 `foundation`、`path`、`edge`、`tread`、`plinth`、`plinth_cap`、`column`、`sconce` 覆盖。

室内服务台可用 `{id, counter_run: {start, end, visitor_face, profile?, return_length?, return_end?, low_span?, raised_end?, rear_case?, materials?}}`。起止点是同高、包含两端的 3 至 24 格世界 XYZ 主台底线，`visitor_face` 垂直于底线。可用 `recessed` 凹面托件或 `panelled` 平板柜身。侧柜向柜员侧延伸 0 至 6 格，默认从 `end` 端起接。 `low_span` 是从 `start` 开始数、位于端柱内侧的闭区间偏移，为主台留出低半格的服务面。 `raised_end` 可将 `start` 或 `end` 顶部做成实块安装座，便于后续布置灯具。

`materials` 可覆盖 `post`、`base`、`insert`、`worktop` 和 `recess`。前三项为支持精确碰撞的全块，台面为下半砖，凹面为倒置楼梯，生成器根据来客方向设置楼梯和可转向的嵌块。凹面柜体有至少两格侧柜时，侧柜内侧配一格面向柜员的嵌块。回执 `generated_counters` 列出高台面位置、低台面范围、双侧朝向和侧柜储物面的坐标与朝向。用 `contacts` 核对落地支承，再用 `use_stops` 核对各操作面的站位及通路。

`rear_case: {offset, bays}` 可在前台的柜员侧生成后柜。沿主台从起点到终点排列各格，`offset` 至少超过侧柜长度两格；`bays` 可用 `archive` 高书格、`returns` 归还桶、`register` 登记架和 `catalog` 分类柜。归还、登记、分类各有面向柜员通道的操作侧，回执列出器具、柱脚及登记架上方的净空检查。

成组阅览桌席可用 `{id, reading_bay: {start, end, seat_side, seat_gap?, lamp_end?, lectern_end?, materials?}}`。起止点为同高、包含两端的 3 至 7 格桌底线。长凳位于垂直于底线的 `seat_side` 一侧，并朝向桌面，中间留出 `seat_gap` 格宽的操作带，默认一格。桌面为下半砖，倒置楼梯作斜撑和低扶手。六格及以上的桌面增加中间支点。 `lamp_end: "start"` 或 `"end"` 可为另行安装的灯具保留完整接面。

`lectern_end: "start"` 或 `"end"` 把桌端换成朝向长凳的空查阅架，另一端仍可指定 `lamp_end`。查阅架底板落在倒置楼梯的四个半格顶面，凸进上方一格的部分须有净空，写区须覆盖查阅架且读区须覆盖上方。回执列出查阅架坐标、朝向与接面数，桌面和长凳的操作检查继续验证各自的结构接面。

`materials` 支持 `post` 实块、`tabletop` 与 `edge` 下半砖、`brace`、`seat` 与 `arm` 楼梯。回执 `generated_reading_bays` 列出桌下净空、桌凳之间的操作带及座面位置。搜索在应用候选补丁后检查这些净空。如果仍有方块占用则返回 `READING_CLEARANCE_BLOCKED`，请求可通过 `replace` 明确授权清理原件。用 `contacts` 验证支承，`use_stops` 分别验证桌面和凳前站位的实际触及与通路。

贴墙书柜可用 `{id, book_wall: {start, end, face, bays, post_projection?, projected_posts?, backing_distance?, materials?}}`。起止点为同高、包含两端的 3 至 24 格柜底线，`face` 指向取书侧。各开间填写 `{width, tiers}`。跨度等于所有开间宽度与间隔竖柱的总和。每开间底层为储物柜，`tiers` 为上方 0 至 4 层书格。可用 `post_projection: 1` 让竖柱前凸一格，再用 `projected_posts: "outer"` 只凸出外柱。`materials` 可设置 `post`、`storage`、`books` 和 `cap`。

`backing_distance` 默认一格，指定从柜面到背墙玻璃平面的距离。工作包读区须包含整个检查范围。搜索锁定模型中已有的玻璃，并在合并候选补丁后检查沿柜面法向的直线。旧柜残件和新增方块都可能触发 `BOOK_WALL_GLAZING_BLOCKED`。候选回执 `book_wall_glazing` 给出检查过的玻璃位置数量。

完整候选按真实半格接面逐段检查接墙，所读背衬和楼梯邻接位置必须在授权读区内。`eave_backing` 记录每段的接触量、接墙列数和最长无背衬跨度。可通过 `max_unbacked_span` 把跨度上限写进约束，例如 `0` 要求每列有真实接面。深出檐会封死凹口时报告 `EAVE_PINCH`，缺接面、超出跨度或楼梯邻接不确定分别报告相应原因。普通 `hosts` 和 `contacts` 仍参与完整组合验证。`generated_eaves` 记录生成的内外角和方块数，方块计入同一包内预算。

需要窗组、檐段或其他重复构造统一选型时，用 `match_variants` 提供若干互不重叠的节点组，例如 `[["left_window", "right_window"]]`。同一组内各节点使用共同的变体 ID，方块坐标、尺寸与朝向由各自变体明确给出。搜索只展开该组保有的共同选项，仍逐个核验每个成员的接触和权限。共同选项为空时回执列出 `NO_SHARED_VARIANT` 和对应节点。若复验过的证据优先指向某一成员的变体，优先级作用于该组的共同选项。

需要入口、窗套和檐口采用不同但相配的做法时，用 `compositions` 声明建筑意图。例如 `[{"id":"entrance_and_window","profiles":[{"id":"masonry","options":{"window":["stone_sill","stone_arch"],"entry":["stone_portal"]}},{"id":"timber","options":{"window":["wood_frame"],"entry":["wood_lintel"]}}]}]`。每条约束涵盖至少两个已声明节点，同一条的各个 profile 使用同一组节点。一个候选必须为每条约束满足至少一个 profile。可重叠声明，例如让入口另受檐口关系约束。重复窗组选任一成员作为规则入口，约束会沿同型组生效。搜索会在完整模型验证之前排除已不可能匹配的分支。候选 `composition_profiles` 与 `composition.policy_sha256` 记录匹配的 profile 和使用的规则指纹。规则内无可用 profile 时回执给出 `NO_COMPOSITION_PROFILE`，分支违反搭配时给出 `COMPOSITION_CONFLICT`。用材、比例和主次关系仍需实际看图。

立面主次可用 `design_checks` 配置实际半格测量。每项写 `{id, face, a, b?, min_half?, max_half?}`。`face` 是立面朝外的水平方向，`a` 和 `b` 各用 `{part, metric, box?, span_half?}` 指定构件及测量范围。`top` 量最高标高，`bottom` 量最低标高，`front` 量沿朝外方向的最前边界。`front` 在北或西立面使用负坐标，在南或东立面使用正坐标。`box` 须在该构件写盒内。`span_half` 默认为 1，可要求该标高或出挑在立面投影里持续一定的连续宽度。例如设为 6 时，单独一格凸饰不会代替三格宽的门罩。

搜索按 `a - b` 检查半格差值，省略 `b` 时比较绝对半格坐标。可组合要求入口顶高于窗套、门罩向前出挑且檐下保留分缝。用一条 `bottom` 减 `top` 的规则表达净距。规则在渲染前执行，变体实测不足时报告 `DESIGN_MEASUREMENT_EMPTY` 或 `DESIGN_RULE_CONFLICT`。通过方案的 `design_checks` 给出实际量测，`design.policy_sha256` 绑定输入规则。技术回执表明指定几何关系成立，图面主次和审美偏好仍由审阅者判断。

预览名额有限时可设置 `selection: "diverse"`。搜索在不同构造分支间交替取样，在声明的状态和时间预算内最多汇集 `min(32, 4 × limits.candidates)` 个合格方案。第一张保留合格方案中反馈优先、改动较少的结果。其余先选能覆盖更多未展示 profile 的候选，再按实际占用半格的差异择取。没有配置搭配规则时，只比较实际几何。同一组重复窗先求组内平均，檐口和入口各自参与比较。只换材的几何距离为零。回执 `selection` 记录实际合格池大小、池上限、预览之间的最小几何距离及适用时的 `profile_coverage`。默认 `"ranked"` 沿用原搜索顺序与预算。

合格候选的取舍用 `selection: "pareto"` 和 2 至 6 项 `objectives` 声明。每项填 `{metric, check?}`，度量方向与单位由回执提供。一案所有指标至少持平且至少一项更优时，才排除另一个候选。等值方案仍可并列。通用搜索汇集最多 32 个合格候选，再按 `limits.candidates` 给预览留出各项目标的极值。回执的 `entries` 按目标声明顺序记录量测值、可追溯的支配对照与预览状态。状态、时限或合格池截断后，`pool_complete` 为假，比较范围限于已评价结果。

通用搜索可比较 `changed_blocks` 和已引用检查的 `work_surface_area`、`work_surface_width`、`work_surface_depth`、`operation_length`、`focus_minimum_visible`。台面宽深按 XZ 方向记录，面积来自已验收的连续矩形。屋面修复可引用 `roof_peak_deviation` 或 `roof_interior_riser`，用实际碰撞表面计算。薄收边另可比较 `trim_length` 和 `trim_relief_volume`。屋面修复与薄收边将 `selection`、`objectives` 放在各自配方的同级，并返回所验池内所有非支配候选。

庭院种植池可用 `{id, courtyard_planter: {rectangle, y, seat_face?, planting?, materials?}}`。以包含边缘的 XZ 矩形和原地台高程生成下沉土底、低边和可选短凳。每个 `planting` 项填写内侧 `position`、`leaves` 与可选 `height`，高度为一或两格，生成持久叶簇。`materials` 可替换全格 `soil`、下半砖 `rim` 与 `seat`。读区须覆盖池边、土底和凳下的原地台，修改原铺地时须登记 `replace`。回执查验实际承托，并列出座面坐标与使用侧。

可在 `search.use_stops` 声明最多 16 个使用站位。每条提供 `{id, part, box, face, feet, height, max_distance, start?, route_box?, clearance_width?, target_point?}`。`part` 为节点，`box` 指定其操作面所在的世界坐标盒，`face` 用四个水平方向之一。`feet` 是全局玩家脚位，`height` 是脚位以上 0 至 1.8 格内的操作高度，`max_distance` 为调用者指定的最大水平距离。`start` 默认沿用宿主入口，也可为员工侧另设真实起点。操作面和两个站位的净空及脚下支撑须同在一个授权读盒内。可用 `route_box` 明确指定该读盒内的走查范围。省略时使用能够覆盖全部输入的最大授权读盒。

可为单个操作位指定 `clearance_width`，单位为格，默认 0.6，最小 0.6。该值用于站位和沿途的水平碰撞检查，脚下支承按玩家尺寸核对。局部读盒须覆盖加宽后的站位，合模也从整栋入口按登记净宽复验。

如填写 `target_point`，`box` 须是单块，目标坐标在该块内。检查以 `feet` 加 `height` 为射线起点，`max_distance` 改按实际斜向命中距离计算。借还桶、分类雕纹书架和登记架用已支持的原版选取轮廓，首次命中须落在登记方块、登记朝向一侧。取景可透看玻璃，操作射线会命中玻璃。回执记录 `hit_block`、`hit_face` 和 `hit_position`。普通台面仍用半格面检查。

搜索针对实际补丁检查站得住、在操作面的正确一侧、能接触到相应高度的真实半格面、手前方无遮挡，并且能从声明起点走到站位。可用候选的 `use_stops` 随候选指纹绑定。失败项用 `USE_FACE_FAILED`、`USE_ROUTE_FAILED` 或 `USE_ROUTE_UNVERIFIED` 指出站位及原因。该检查覆盖静态步行与操作净空。一个柜台可以为访客和员工分别登记站位，台面与路线都合格的方案才进入视觉比较。

要用上一轮视觉证据排序，提供 `feedback: {checkpoint_sha256, evidence_sha256, nodes}`。在 `nodes` 中，把节点关联到报告里的 `region`，并标注可优先尝试的变体。例如 `frame: {region: "window", variants: {rebated: {action: "add", bands: [[1, 2], [2, 4]]}}}`。当前检查点、参考图、图层、裁框、遮挡掩模及报告均重新核验。来自独立目标渲染的频带值会按相同裁框和掩模从原始实图复算，复算一致且光照可比时才调整候选顺序。概念图、光照不可比、覆盖不足或缺少目标的反馈仍可供审阅。变体必须通过半格接触、范围、保护和整模通路检查。

成对模型诊断的 `regional_geometry` 从原制作源复算区域内的构造占用。半砖、楼梯和有已知精确碰撞盒的薄件按实际形状比较。构造等形或仍未证实时，外观提示只能优先推荐与当前检查点等形的变体。旧报告用于外观反馈时也从绑定模型重新计算这一条件。候选组把 RGB 项列在 `appearance_actions`，由构造差异和可用深度起伏共同支持的修改列在 `suggested_actions`。

`regional-world-cell-occupancy-v2` 将已知碰撞体裁进声明范围内的世界格。围栏越过顶面进入上一格时，该部分与上一格已有实体取并集。报告区分状态变化的块位与实际占用变化的世界格，后者可位于改动块的上一格。搜索用同一量测复核几何反馈；当下方邻格缺少授权证据、无法确定其贡献时标记待复核。旧版区域量测按原算法校验，搜索使用当前世界格算法复算。

给某个变体提示加上 `channel: "relief"`，可依据真实几何起伏排序。例如加深檐底托件时，要求独立正交目标在指定尺度确实比当前候选有更多深度起伏。绑定证据会从原始深度和方块索引回读量测，伪造的起伏差值无法通过。默认 `channel: "appearance"` 沿用原有卷积分项。同一节点可以给不同变体指定不同通道。监理的「几何起伏」列分别显示尺度、覆盖、方块单位差值与代表性可见位置。

薄边和半格层次可使用 `channel: "fine_relief"`，对应 `bands: [[0.25, 0.5], [0.5, 1]]` 中实际需要的频带。它沿用独立目标、正交深度、共同入镜和证据复算要求，每条采样线的半径至少为两个像素。可用 `relief_scope: "node"` 限定在构件范围，并用 `verify_geometry: true` 要求优先候选实际向目标几何收敛。

监理同时复算两份模型在该机位的增减占用覆盖。轮廓一栏显示整格和同一格内变化半格的入镜数。一类变化全部未入镜时，候选建议和反馈排序跳过此机位的频带，量测仍可用于核对已见表面。换机位并绑定同一对制作源后再评估。

同一块位的玻璃板、活板门及其他有精确干态占用盒的薄件也参与入镜核对。`fixture_visibility` 分别记录新增、移除的差异盒及其入镜数量，示例给出世界格和格内坐标。盒的一个面与有效首表面射线吻合时该盒有了入镜证据，仍可能有其余表面被遮挡。监理用两份制作源、同机位深度、法线、方块 ID 和掩模复算。多机位按同一制作源对、同一几何表面模式和差异盒去重。水浸或占用未建模时列出待核实位置。有一类薄件变化全未入镜或有形状待核实时，此机位的卷积和起伏读数只供参考。使用旧格式报告排序时，引擎也会从其绑定证据复算薄件入镜。查玻璃遮挡时可用 `geometry_surface: "glazing"` 读取单独绑定的玻璃首表面缓冲。

薄件缺少入镜证据时，可把原诊断绑定到 `reference followup-cameras` 并提供新输出目录。该命令沿可达路线补拍并保存成对渲染、实测覆盖和标准诊断。监理仍按原有哈希绑定入口复算。

用 `search.fixture_repair` 从同坐标画布的实模参考生成薄件修复。请求填 `bounds: {lo, hi}`、`reference: {source, source_sha256}`、`max_writes`，可加 `max_trials`，并用 `task_map: {fixture_repair: "任务ID"}` 绑定唯一执行任务。搜索比较范围内同块位的同类干态玻璃板、活板门、锁链和灯笼，只改完成几何匹配所需的属性，并保留当前材质。受电活板门列为待复核。玻璃板改变连接前会检查获准读取的实际邻块。保护、写区、接触、承托及通行仍由正式候选验证复核。

玻璃板也可填 `derive: "pane_connections"` 来代替 `reference`。这一模式检查四侧已明确定义的干态玻璃板，按实际相邻方块的可核实连接条件补回缺臂、移除多臂。每项修改附有方向、邻块位置和状态、原连接值与推导值。超出读区或无法核实的方向保留现状，在 `issues` 列出。已知方向仍可产生局部修复候选，回执只量化有证据的误差。

`derive: "fence_connections"` 修复四侧显式定义的干态木围栏与下界砖围栏。两类围栏按各自原版连接规则判定，栏杆门按安装朝向判定。回执将高出围栏方块的半格碰撞裁进上方世界格，再与该格已有占用取并集。上方在读区外或几何无法证实时，该处待复核。通过邻块规则的方案仍须通过整体通路验证。通行按栏杆门保存的开合状态核对，打开时放行，关闭时使用 1.5 格高的准确碰撞。

`derive: "wall_connections"` 对范围内显式、干态且有实体的石墙按四侧与上方底面推导形状。搜索从上到下推导，依赖上层新状态的写入作为一组。某组受保护、超出写入预算或上方状态未证实时，回执保留具体阻碍；范围外由这次修改引发的墙形变化会在候选复验时拦下。只调整接臂高低的候选也可通过，`wall_state_effect` 记录已修及仍需修的属性量，`geometry_effect` 单列实体占用变化。候选仍须通过已签发的通路验证。

`derive: "stair_corners"` 按 Java 1.20.1 的邻块规则修复干态楼梯的内角、外角和直段。楼梯本身只修改 `shape`，每处 `shape_change` 记录原形状、推导形状及实际决定形状的邻块。能决定外角时可省略后方读区，缺少决定性邻块时回执标为待复核。

搜索也复算这次改形引发的显式干态玻璃板、铁栏、围栏和石墙变化。石墙的形态向下层继续复算，直至该候选的邻块状态稳定。每项连带修改给出属性前后值及直接触发位置。修复范围、保护区和写入预算适用于全部位置。回执在 `stair_shape_effect` 分别统计改正的楼梯和连带写入数。所有改形一并复验屋面、接缝、承托和通路。成对诊断用 `shape_visibility` 与 `fixture_visibility` 核对入镜证据。

楼梯搜索先核算每个转角和可能共用邻件的组合，再将互不牵连的修复按实际写入量组合。共用同一块邻件时只计一处写入。`planning` 记录预先复算的数量、超写入预算的数量及是否截断。`attempted` 记录进入几何和工程校验的候选数量，仍受 `max_trials` 限制。

挪动、旋转或更改楼梯上下半部时可用 `search: {stair_edit: {bounds, max_writes, edits}}` 和 `task_map: {stair_edit: "任务ID"}`。在 `edits` 内提供一组同时发生的 `{pos, before, after}`，前后值均为 `[方块状态, 墙层布尔值]`，块材限干态楼梯与空气。迁移由一处清空和一处放入组成。引擎先验证原状态和墙层，再按拟议布置推导新形状，补上受影响的现有楼梯及玻璃板、铁栏、围栏和石墙。范围和写入预算覆盖整组，`induced_changes` 给出连带修改和触发位置。候选沿用接缝、承托和通路复验，可交给执行任务通过正式监理。

需要引擎在区域中选落点时用 `search: {stair_relocation: {bounds, landing, source, max_writes}}` 和 `task_map: {stair_relocation: "任务ID"}`。`source` 用 `{pos, before}` 绑定一块干态楼梯，`landing` 是包含在修复范围内的 XYZ 盒。可指定允许的 `facings` 和 `halves`，省略时保持原朝向和上下半部。引擎跳过有方块和受保护的落点。它先算出连带写入并复验承托，再对可行计划复验已签发的接缝、通路和其他检查。结果按迁移格数和实际写入量保留最多三个非支配候选，并分别记录预试预算 `max_plans`、正式试算预算 `max_trials` 和截断状态。

修复回执给出属性、写入量，以及可修位置的已修、仍剩和新增误差。受写区、保护位和邻块限制的位置单列在 `issues`。试算中使用的体积单位是边长 0.5 格的立方体。成对监理诊断的 `fixture_volume` 分别列出薄件新增与移除占用，监理以绑定制作源重新计算该量，并单列几何待核实的位置数。

工作包登记两份及以上同源诊断后，「多机位入镜」按区域和测量类型汇总。新增和移除分别按实际坐标去重。同一个方块或半格出现在多张图里只计一次。面板列出合计入镜数、最多八个未入镜示例和保住当前覆盖的最少机位组合。每个机位旁的增量按所列顺序计算。分析使用至多四个已登记机位，分别处理原稿、独立目标和玻璃检测模式。

同一检查点可通过 `authoring.supervision_evidence` 的 `diagnostics` 登记最多四份机位报告，每项为 `{report, sha256, target?}`。它与原有单份 `diagnostic`、顶层 `target` 用法互斥。每个机位须在已绑定的候选渲染清单中存在。独立目标仍按单机位参考图授权，联合报告的独立渲染目标必须来自同一份制作源。不同机位的同名区域使用相同世界 `bounds`，各自的像素 `crop` 可随投影调整。监理面板分别展示各机位。

补拍条目可以附自己的 `manifests: {baseline, candidate}`，每侧仍为 `{manifest, sha256}`。从原稿与候选的补拍回执登记时，用 `measurement.diagnostic` 的报告和哈希，把 `renders.reference` 和 `renders.candidate` 分别填入补拍的 `baseline` 与 `candidate`。顶层主清单继续满足全部必拍机位。补拍使用新的机位编号，两侧使用同一检查点冻结的实际局部模型。监理会分别复验两对渲染，将同一区域的变化按坐标去重，并在面板标明补拍。补拍证据变化时，关联的监理决定也会变为待复验。

对独立目标 SNBT，先把主机位的直接目标绑定到当前检查点。补拍可使用 `target: {ref, manifest, sha256, from_view}` 沿用该目标。`ref` 与主机位原参考 ID 相同，`manifest` 与 `sha256` 指补拍目标渲染，`from_view` 指主机位编号。新证据中同时保留主机位的直接目标诊断和带独立 `manifests` 的补拍诊断。引擎复核两份目标渲染出自同一路径、同一源哈希和几何哈希的实际 SNBT。补拍沿用已登记的参考 ID。检查点更新后，重新绑定该检查点的主机位目标。

已有主机位的位移诊断时，三级可调用 `authoring.supervision_alignment_followup`，传入当前 `checkpoint_sha256`、`evidence_sha256`、`view`、`region` 和可选的 `max_views`。它把目标、基线和候选按同一补拍机位出图，只登记有新增实测确认的机位。返回中的 `views_added` 与 `evidence_sha256` 可用于后续复位搜索。渲染期间运行锁释放，写回前再次复核租约、检查点和证据。此操作登记证据，正式复位提案和采用仍由原流程处理。

半砖、楼梯、石墙或薄件的形状差异被遮挡时，三级可调用 `authoring.supervision_shape_followup`。除当前检查点、证据哈希、主机位、区域和可选的 `max_views`，还需传 `channel`（半格用 `half`，石墙轮廓用 `wall_outline`，薄件碰撞差异用 `fixture`）和 `change`（参考侧用 `removed`，候选侧用 `added`）。默认沿候选的入口和既有路线目标找机位，也可传一至十六个 `anchors` 脚位。机位的玩家占位须处于工作包授权读区。引擎渲染目标、基线和候选，只登记实际看到新差异的机位。半格补拍优先覆盖尚无证据的方块。同一侧的方块已有可区分的半格入镜时，后续补拍跳过该方块。使用返回的证据哈希和新增机位继续 `shape_repair` 或 `reference_repair`。

近尺度起伏缺证时，可调用 `authoring.supervision_relief_followup`，传当前检查点与证据哈希、主机位、区域及 `band`。该主机位须已经绑定独立模型目标。可选 `max_views` 控制试拍额度，默认四张。引擎用目标与候选成对试拍，选取通过覆盖检查且覆盖最高的一张，再补渲染同机位基线并登记到原检查点。后续复用现有合格证据。试拍期间检查点或原证据变化会使旧结果失去登记条件。

形状两侧都缺证时传 `change: "both"`。引擎按各自的模型表面模拟入镜，并在同一额度内选互补机位，默认最多两个。半格搜索优先覆盖足以生成修形候选的完整双侧证据。补拍后只登记有新增实际证据的机位，`measurement.by_change` 分别列出参考侧与候选侧的新增和剩余量。

补拍缺件时使用 `channel: "missing"` 和 `change: "removed"`。引擎按缺件修复的规则选取当前为空的目标块位，排除已识别的整体移位，并跳过其他机位已确认的块位。实际补拍须逐块看到参考首表面。使用新证据继续 `missing_repair`，由原检验复算承托、通行及写入预算。

补拍候选多余块使用 `channel: "excess"` 和 `change: "added"`。引擎沿当前候选的可达脚位，寻找仍缺少候选首表面证据的多余块。选中机位的首表面缓冲实际捕捉到的新方块才登记。将返回的证据哈希和已确认机位用于 `excess_repair`。

同一区域有多种差异时，可传 `channels: ["missing", "excess"]` 与 `change: "both"`，也可纳入半格、石墙或薄件通道。多通道共用补拍和机位额度。`measurement.by_channel` 保留每类每侧的实测和剩余量。用新回执和新增机位继续 `reference_repair`，需要一并移除多余块时显式传 `remove_excess: true`。

多机位反馈默认读取所有登记了该区域的报告，也可在节点映射中写 `views: ["front", "side"]`。判断按尺度收集够量的机位状态。一个机位样本不足时可由另一个补足。参与对比的机位对同一尺度分别给出增、减信号时，回执 `conflicting_views` 并保留各机位证据。`variant_decisions` 可追溯变体和尺度分别使用了哪些机位。深度差值保留在原报告中，未进入跨机位平均。

多个节点共用同一个报告区域时，可在节点映射写 `relief_scope: "node"`。这会从独立目标和候选的已验证图层重新计算该节点的几何起伏，要求采样线中心落在节点范围与报告区域的交集内。采样线可以借用构件周围的有效表面，经过节点外几何差异的采样线会排除。回执 `node_relief` 保留各机位的交集范围、覆盖率与分尺度结果。该模式需要自动裁框的新几何起伏报告，样本不足时给出待复核。省略该字段或选择 `"region"` 时使用整个报告区域的起伏量测。

当独立目标的方块几何也可作为核对依据，可在节点的起伏变体提示里同时提供 `channel: "relief"` 和 `verify_geometry: true`。通过起伏筛选后，引擎将已编译的变体补丁应用到制作基线，与当前检查点、独立目标在同一节点范围内逐块比较。几何优先权要求补丁消除一部分原有差异，并保住原已对齐的占用。回执的 `geometry_effect` 分别记录修复与新增差异的半格体积及位置；总误差下降但同时引入新缺陷时报告 `mixed_effect`。薄件按实际碰撞体并集计量，形状无法判定时标记待复核。变体继续参与常规搜索并接受接触、保护和通行验证。

回执包含 `task_patches`、`task_revisions` 以及获证据支持的候选优先项。搜索不写提案、不改变检查点。选定后执行者重新读各自 `supervision_context`，沿原 `supervision_propose` 提交对应补丁。有依赖时先处理前置任务。新检查点生成后，旧反馈无法驱动新的搜索。

区域负责人可在签发叶子工作包时登记 `detail_checks`。每项含唯一 `id` 和一项 `door_hood`、`reading_bay`、`book_wall`、`counter_run`、`ceiling_frame`、`floor_inlay`、`courtyard_planter` 或 `glazing_panel` 配方。配方确定该工作包承诺的实际方块状态，登记时校验写区及承托、净空或玻璃视线的读区。完整检查点、正式候选提交、合模和保存都会在实际模型上复验，过程中的局部检查点标为 `pending_components`。

既有屋面精修可登记 `{id, roof_continuity: {outline, y_range, max_interior_run, max_eave_step}}`。`outline` 是屋面边界的整数 XZ 正交多边形，支持 L 形。将轮廓内所有列以及两端均包含的 `y_range` 放入工作包读区，范围应覆盖原屋面和修改后的屋面。引擎在每列取该范围内最高方块的实际半格表面。两侧都位于屋面内圈的立沿按最长连续段复验，触及外缘一圈的立沿按最大高度复验。两个限值均以半格为单位。超限回执给出世界 XZ 端点和负、正坐标侧各自的高度。缺少瓦面或新增无法沿平缓或下行路线到达边缘的低洼也会退回。此检查项不写方块，也不接受 `use_stops`。

如果检查项要求 `max_interior_run: 0`，三级工作包负责人可调用 `supervision_detail_search` 生成同层修复。一次搜索对应一个执行任务，`task_map` 将屋面检查 ID 映射到任务 ID。请求以 `search: {roof_repair: {check, cube, slab, stairs, max_raise, max_drop, max_writes}}` 登记约束和瓦材。升降预算各为 0 或 1 个半格，写入预算按方块计。引擎在同层的每片连通屋面比较下半砖面和实块面，只替换允许范围内同一配色组的瓦片，直接保留檐边。候选依改动块数和占用半格位移排序，并复核承托、邻块更新、整栋通行及登记检查。候选绑定当前工作包和执行修订，仍须由执行者提交并经监理审阅。

矩形人字屋面可在 `roof_continuity` 加 `gable: {ridge_axis, max_slope_step, max_lane_step?}`。`ridge_axis` 取 `x` 或 `z`，`max_slope_step` 取 1 至 4 个半格。复验冻结周边一圈和中央脊线各半格的高度。两边由檐往脊不得反坡，相邻样点的高度差受限。可选的 `max_lane_step` 取 0 至 4 个半格，限制周边以内沿屋脊方向相邻样点的高差，取 0 时要求同一瓦带内各列等高。异常回执记录受影响的边数、分段长度、坐标和两侧高度。

`gable.max_flat_tread` 可签发每条内坡剖面中连续同高段的最大长度，单位为半格，填 `3` 即限制为 1.5 格。每侧坡面单独量测，檐口至第一处升高之间的同高段也计入。中央脊线和两端封边继续按原剖面核对。超限回执 `ROOF_GABLE_FLAT_TREAD` 提供数量、位置和标高，`roof_repair` 会把踏面长度纳入共同剖面和局部修复搜索。

同一个 `roof_repair` 请求拟合成组斜坡。原瓦片层内可选择底半砖、实块或顺坡楼梯。半格修复也可露出下一层同材质整瓦，或在同材质整瓦上方的可写空位加铺底半砖。候选包含从檐口到屋脊的拟合误差、跨块落差平方和以及实际改动列表。屋面已符合检查时搜索返回 `ROOF_ALREADY_CONTINUOUS`。

已通过签发检查的双坡屋面可选 `roof_repair.refine: true`。该模式拟合内坡的共同剖面，保留屋脊和整圈檐边，并遵守原升降及写入预算。候选须降低跨方块接缝落差的平方和，接缝立面面积、最大接缝落差和直坡拟合误差均不得增加。`roof_refinement` 记录两份真实屋面的逐横断面汇总。用 `selection: "pareto"` 可比较 `changed_blocks`、`roof_block_seam_area` 和 `roof_grade_error`。没有改进或搜索达到试算上限时，回执会分别说明。

多坡或带屋谷的屋面也可用 `roof_repair.refine: true`，采用已签发的 `roof_continuity`。引擎联合试排单块和一对邻近瓦块，并计入邻块楼梯形态产生的实际写入。保持外檐、原屋脊最高半格区域与所用瓦块的底部支承，只接受跨方块接缝立面面积下降且原有最大落差与长沿统计均不增加的方案。屋瓦朝向求解读取瓦块水平两格内的相邻块。引擎试算一块、约半数和全部写入预算，`refinement_search` 列出额度与受限位置。Pareto 可用 `changed_blocks` 与 `roof_block_seam_area` 比较试算所得，`pool_complete: false` 表示局部拟合的候选范围。

签发 `roof_continuity.preserve_peak_area: true` 后，正式监理和合模会同时核对最高标高与其全部半格位置。最高标高相同但屋脊被加宽或缩窄的改动也会退回。

多坡精修可设 `refine_priority: "long_risers"`。引擎按屋内实际半格立沿的长度和中段位置安排试排，再复算改动所影响的整条接缝。允许抬高半格时，也试排跨层接缝处相邻两块低实瓦上方的干态下半砖，再结合邻近楼梯过渡。`raised_cap_positions` 标出这类新增瓦。只保留最长内部立沿变短、跨块立面总面积及原最大落差均不增加的候选。新增满格台阶会随 `ROOF_HIP_TREAD_LIMIT` 报出。整圈檐边仍按原剖面保护。`roof_refinement` 同时给出最长内沿的长度、端点以及总接缝面积。可用 `roof_longest_interior_riser`、`roof_block_seam_area` 和 `changed_blocks` 比较局部拟合的取舍。默认 `refine_priority: "seam_area"` 优先削减跨块立面面积。

若有两至四条并列最长的跨层内沿，且每条都有授权的低实瓦作为支承，引擎还会组合同一次试排所需的下半砖。每条沿最多保留两种位置，组合后优先整理瓦带转折，再检查整屋可见的接缝与签发约束。`coordinated_risers` 标明参与联试的原立沿，新增瓦与楼梯共用一次写入预算。

设 `refine_priority: "contours"` 优先减少内沿的直角转折。转折在半格网格上计量，每对相交、互相垂直且跨越同一对标高的立沿计一次。设 `refine_priority: "pareto"` 并提供 Pareto 指标，可在一次搜索中联合试排面积、长沿和转折三种优先级。相同补丁只保留一项，回执记录产生它的策略。用 `roof_interior_turns` 比较这些候选。签发 `roof_continuity.max_added_interior_turns` 可为监理与合模规定相对原屋面的转折净增上限，超限时给出坐标和标高。要求转折总数不得增加时填 `0`。

`refine_priority: "short_returns"` 优先收顺最长两格的短折返。短折返沿同一对标高，两端各接一条朝同侧的直角边。反向错台和有分叉的交点各自保留原形判定。搜索可试移整面承托的两块干态下半砖，连同邻近楼梯一起拟合。接受前复算原最大落差、最长内沿、跨块立面面积和转折限制。回执列出新增和消失的折返坐标。将 `roof_short_returns` 加入 Pareto 目标时，联合搜索也会试排这一优先级。

签发 `roof_continuity.max_added_short_returns` 可约束短折返净增量。`max_interior_step` 可另设置内部立沿的最大半格高度，例如填 `1` 限制为半格。屋檐继续使用 `max_eave_step`。监理和合模都从最终方块几何复算，并定位超限立沿或新增折返。

相邻立沿的两侧标高不同，也可能在同一个半格高度层连成一段。`refine_priority: "exposed_bands"` 按相同标高层、朝向及直线位置量测这类连续段，优先缩短最长段。它保持原檐边和屋脊，约束最大落差与跨块接缝面积不得增加。可签发 `roof_continuity.max_exposed_band_run`，单位为半格，例如填 `10` 限制为五格。未另选优先级时，多坡精修会据此优先试排连续立沿。用 `roof_exposed_band_run` 可将这一长度与写位数等指标纳入 Pareto 比较。

### 檐口转角与截面

工作包可用 `detail_checks: [{id, eave_course: {outline, y, profile, ...}}]` 签发整圈檐口。配方与 `eave_run` 一致，读区须覆盖声明放置位置及背衬。检查在完整检查点、提交和合模时复算每个实占形状、直段墙面接合、每个内外角通往两侧檐带的实接面积，以及双层托檐下留出的空隙。相同剖面可以换材。

用 `search: {eave_repair: {check, max_writes, replace?}}` 生成修复，把检查 ID 用 `task_map` 映射到一个执行任务。搜索从签发剖面定位缺块、层位不符与被填的留空，并报告修复需要的块数。补空位使用配方状态。现有块只有在 `replace` 明确列出当前状态时才可替换或清除，调整干态半砖层位时优先保留原材。若有缺陷落在保护区或写区以外，完整修复案会返回阻碍坐标。结果沿用正式提案与审阅。

同一工作包的多个檐口和窗跨可用 `search: {profile_repair: {checks, max_writes, replace?}}` 从冻结基线联合修复。`checks` 提供 2 至 16 个已签发的 `eave_course` 或 `window_assembly` 检查 ID，`task_map` 将各检查映射到有写权的执行任务。所有方块共用一次预算。多个剖面要求同一个方块时，补丁须同时满足这些要求，由覆盖该位置的唯一执行任务写入，并在 `shared_writes` 列出共同检查。互斥的形态或留空要求给出 `PROFILE_REPAIR_CONFLICT`、坐标与相应状态。

联合候选的 `task_patches` 按执行任务列出写入。若某任务经核对确实无需编辑，可用 `supervision_propose` 提交 `patches: []` 和 `unchanged: true`。当前执行者、修订、依赖与正式检查点的复验继续生效。

局部精修可附 `refine_along: [起点, 终点]`，两端均为屋脊轴方向的整数方块坐标，含两端并排除山墙最外列。引擎只在这段拟合，并按接边逐半格确认与选区外瓦带的高差均不增加。需要在检查点、提交与合模继续强制复验时，可在签发的 `roof_continuity.gable` 填同范围的 `preserve_join_along`。选区的坡线指标和两端接边见 `roof_refinement`。

使用 `refine_along: "auto"` 时，引擎按连续相同的已量测横断面识别内坡瓦带。单段和多段方案共用写入预算，合成后重测整个内坡和各段两端。比较指标采用相同的内坡范围，`roof_refinement.runs` 列出候选实际包含的区间。超过试算或候选上限时回执会标记截断。

存在局部超差时，搜索也从失败接边组合少量瓦片改动。写入量相同的局部修法优先改善与相邻瓦面接边的高差，再比较实际高度改动量。少于整带修法的局部候选以 `fit_mode: local` 标记，回执给出改动列与沿脊高差总量变化。相邻已有的合法高差可保留，完整的屋脊、檐口、通行和其他签发要求仍复验。

签发 `roof_continuity.preserve_eave_profile: true` 会复核周边一圈在 `y_range` 内每个方块的半格占用，包含上表面以下的檐缘构造。换材可提交 `search: {roof_finish: {check, source_materials, palettes, max_writes}}`。`source_materials` 列出准许替换的原檐瓦材质，`palettes` 中每项为 `{id, cube, slab, stairs}`。候选继承原半砖层位、楼梯朝向及内外角形态，逐块核对几何并复查其他签发要求。超写区或预算的候选会被排除。通过的方案用同机位比较外观。

模型有已证实入口脚位时，候选搜索、完整检查点、提交与合模会复核薄件支承路径。已接地的灯链、窗板、靠背和查阅架失去支承证据，或新增细件被确认悬空时，回执为 `FIXTURE_SUPPORT_LOST`。回执给出受影响位置、原载体和能证实的断点坐标与工作包；读区外的细节只标为超出读区。局部检查点的暂时断接标为 `pending_components`。仅接到原有局部构造而未接到入口地台的新薄件计入独立字段 `local_only_new_fixtures`。

同一检查项可附 `use_stops`，按上文的操作位字段填报，`part` 由检查项提供。省略局部 `start` 时，在声明站位核对实际操作面的朝向和可触及性。合模与保存另外从制作源声明的入口 `start` 检查所有登记站位，回执 `detail_access` 记录入口和站位，跨区走不到时以 `DETAIL_ACCESS_FAILED` 退回。两个操作面允许共用一个站位。

连续桌面用 `{id, work_surface: {xz, y, clear_height, min_size, station?}}` 登记。坐标和尺寸以半格为步长，`xz` 是含下界、不含上界的两个世界 XZ 端点，`min_size` 依次为 X、Z 的最小长度。引擎逐半格核对 `y` 处的承载面与上方净空，找出满足最小长宽的最大连续矩形。可选 `station: {feet, max_reach}` 另要求玩家能站立、眼位到台面上表面的射线无遮挡并在触及距离内，合模时从入口回走该站。台面、视线和完整站位须在同一读区。局部搜索可在 `search.work_surface_checks` 指明当前工作包已登记的检查 ID，在候选进入渲染前应用同一要求。失败回执给出实测矩形尺寸和阻挡例点。

借还或共用桌面可用 `stations: {clerk: {...}, visitor: {...}}` 取代 `station`。登记两个至四个具名站位，各自可站立或按下节登记座位。实际可用矩形从各站位都能触及的半格中选取。用在低位面时，连续共边也按这块共用面计算。`stations` 回执记录各角色的触及量、最大单人矩形、是否各自达到最小尺寸和排除原因。共有矩形不足时返回 `WORK_SURFACE_SHARED_TOO_SMALL`。合模逐站复走，检查范围为固定模型中的单人使用姿势和共同可触及的台面。

同一台面可用 `use_zones: {区名: {xz, min_size, stations}}` 分区。各区使用半格坐标，须在签发台面内且互不重叠。每个区仅按其列出的站位验收，例如工作人员暂存区只列工作人员，交接区同时列工作人员与访客。主 `min_size` 在分区模式下核对连续实体工作面，所有达标分区须落在同一块可用矩形内。双层台面还要留足两层共边。检查点与合模给出各分区的实际矩形和角色，超限时定位分区或断开的台面。

需要验收有人使用时的来路，可在同一台面加 `occupied_access: {room, arrivals}`。用 `room: [[x0,y0,z0],[x1,y1,z1]]` 登记含边界的室内方块范围，用 `arrivals` 为每个 `stations` ID 登记一个实际脚位。其它角色在该轮按其实际测得站姿或坐姿占位。移动角色须从自己的入口步行到操作脚位，坐姿另复验移入座位的空间及膝部。走线、最窄净宽和占位盒随回执保存。合模还从建筑入口复走各入口脚位。检验采用静止的占用姿势和现有半格步行规则。

可用 `work_surface_occupied_length` 最小化所有已签发带占用来路的长度总和，用 `work_surface_occupied_clearance` 最大化这些来路中的最小净宽。两项都引用相应的 `work_surface` 检查 ID。

占用来路被挡时，可用 `search: {worktop_relocation: {check, source_box, destination_box, movable, max_writes, max_trials?}}` 试移单格家具。用 `task_map` 将共用台面检查映射到当前执行任务。两个区域都是闭合的 XYZ 方块盒，`movable` 列精确可移状态。引擎只暂时移去一块有授权的家具，记录能恢复来路的原位置和相交的扫掠段，再试摆到有完整底面承托的空格。一处移位占两个写位，最终方案复验整栋通行、承托和所有已签发检查。可搭配 `worktop_move_distance` 比较实际移距，达到试摆上限时用 `search_truncated` 标明覆盖。

`worktop_relocation` 也接受签发了 `use_zones` 的台面。分区净空不足或某个角色的操作射线被挡时，回执给出挡块、受影响半格及角色。搜索只试移明确授权且命中证据的家具，移除一层后会重查剩余遮挡。落位前核对实际底面，落位后重验各使用区、承托和通行。负责承载台面的方块不列为可移遮挡物。

分区本身高或低半格时，用 `search: {worktop_level: {check, materials, max_writes}}`。`materials` 明确列出一至十六对 `{cube, slab}`，各半砖采用干态下半砖。搜索只试排签发分区出现的实体高度误差，包括同层换半、补加下半砖及去掉盖在正确台面上的同材半砖。每步重测各角色的使用区，最终候选还复核原有承托及通行。回执列明改动坐标、目标标高和修法，可用 `max_source_probes` 限定试排次数。

若同一分区还被家具挡住，可在 `worktop_level` 加 `relocate: {source_box, destination_box, movable}`，或用 `assemblies` 指定已授权组块。调平与移位共用 `max_writes`，每次变更后重测分区再识别下一处误差。搜索优先验证写位较少的方案，并在最终模型上复核家具落点的真实底面接触。`repairs` 按实际试排顺序记录调平与移位。

用 `assemblies: [{id, blocks}]` 替换 `movable` 可整件平移家具。`blocks` 每项为 `[[dx,dy,dz], state]`，登记 2 至 16 块，须包含零偏移，并在实测半格几何上连续面接。完整家具都须落在各自的原址盒和新址盒内。引擎按精确状态找整件，尝试撤去整件复走后，再平移原块状态并核对最低层的实际承托。原位和新位可重叠，写入预算按平移后真正发生变化的块位计算。回执列出各成员相交的路线段及移动位置。

可用 `max_source_probes` 限制原位复走次数，范围为 1 至 128，默认 128。`max_trials` 限制后续摆位复验。两个阶段的预算分别记录，仍有合规输入待查时，相应的截断状态会同时反映在候选覆盖回执里。

多件家具共同挡路时，可设 `max_moved_items: 2` 或 `3`。原位复走从单件查到多件，联合记录须能定位每件家具相交的扫掠段。联合摆位可使用同案腾出的原位，各件新位置须互不相交并各有承托。候选回执的 `relocation.items` 列出逐件位置，`worktop_move_distance` 表示总移距。用 `max_layout_probes` 控制联合摆位枚举，默认 256，允许 1 至 1024。回执分别记录原位复走、联合摆位和完整候选复验的覆盖。

阅览位等静态坐姿可在 `station` 添加 `seat: {position, face}`。用实际座面方块的 XYZ 整格坐标，`face` 指坐者朝向。引擎核对座位前半幅的两块半格接触面、接地、座位入口和膝部空间，再从实际座面以上 1.10 格的眼高验证台面射线及触及距离。姿态计算用半格宽、1.35 格高的包络。`feet` 仍是邻近的站立接近点，用于从入口复验通行。成功回执单列座位坐标、实际座高、眼位和膝部范围。

坐姿也可用 `approach_box: [[x0,y0,z0],[x1,y1,z1]]` 代替 `feet`。两角都包含，坐标以半格为步长。引擎仅在这个盒内采样邻近脚位，先核对能否站立、接近座位及留出膝部空间，再从建筑入口一次复走通过的脚位。优先采用已验证路线较短的脚位，路线等长时优先靠近座位。回执记录采样数、排除原因、可达数和所用路线长度。所选脚位进入正式合模的通行检查。

相邻高低区可在 `work_surface` 增加 `step: {face, min_edge, surface}`。 `face` 是主台面朝向第二层的水平侧，`surface` 同样声明高度、足迹、净空、最小尺寸和可选站位。两层须在 XZ 投影上共边，实际可用矩形沿共边必须连续至少 `min_edge` 格。搜索与合模记录两层尺寸、实际高差和连续边长度，Pareto 可引用 `work_surface_step_area` 和 `work_surface_shared_edge`。全栋分别复走已登记站位。

需要核对接地和接面宽度时，使用 `step.support: {bounds, min_half_faces}`。沿用原承托盒的两个 XYZ 端点，每个半格面的面积为 0.25 平方格。托架须通过干态接面连到入口地台，复验托架时排除托盘自身。每块可用副台面须在托盘和合格托架之间达到门槛。搜索、检查点和合模的 `bearing` 证据包括接地托架、各片路径最小接面及对应块位。原二角坐标数组写法继续用于局部接面验证。

如需自动生成第二层，签发时给 `step` 增加 `support: [lo, hi]`，登记下方或侧边的闭区间承托。引擎沿实际半格接面核对托盘连接，回执列出接到承托的块位。监理、合模和保存会复算可用面、承托和站位。

使用 `search: {worktop_step: {check, palettes, replace, clear, max_writes, sizes?}}` 并将检查 ID 映射到执行任务。每个材质组合用 `{id, field, edge?}`，主台面相邻的边块可用朝内上半楼梯。可选 `sizes` 列出整格 XZ 尺寸，省略时从签发足迹和最小尺寸推导。最多枚举 64 个足迹与材质组合。 `replace` 和 `clear` 分别列出允许替换、允许为净空移除的精确旧状态，其余原件受保护。返回的候选包含可用面积、连续共边和实际补丁。

给 `worktop_step` 加上 `trim: {faces, lengths, slab, stair, panel, level?}` 可同时试排低位面与主台收边。收边基于已放置低位面的临时模型试排，合成后统一计算写入数量，并复验两级连续台面、共边、承托、操作位和通行。候选内的 `trim` 从合成几何复算长度、厚度和上方体积。旧低位面符合所选材质和签发条件时可沿用。Pareto 可使用台面面积、收边指标和 `changed_blocks`。达到联合候选上限时会报告 `search_truncated`。

单执行任务的工作包可用 `supervision_detail_search` 试排收边。请求写成 `search: {worktop_trim: {check, faces, lengths, slab, stair, panel, level, max_writes}}`，`task_map` 把台面检查 ID 映射到任务 ID。工作面须在下半砖高度，XZ 边界对齐整格。引擎沿 `faces` 的指定方向试排 `lengths` 列出的长度，比较阶形实边和旁格贴装的干燥薄板。仅 `level` 显式列出的同材质旧楼梯可被找平，旁格薄板只放入空气。候选依连续可用面积、有效长度和台面上方的实际体积排序，回执列出上沿最大厚度、完整工作面和经过的站位。候选仍须经监督检查点和保存复验。

有次序的室内操作可登记 `{id, operation_route: {room, stops, order, max_length, clearance_width?}}`。`room` 是两端都包含的 XYZ 方块读区，范围须完整位于同一签发读区。`stops` 将名字映射到实际脚位，地面高度以半格为单位。`order` 可以重复经过已登记的站位，由此计入返回段。引擎在房间内测量每一段，以横向格数合计对照 `max_length`。`clearance_width` 默认为 0.6 格。合模还会验证从制作源入口到各站位的通行。局部搜索用 `search.operation_route_checks` 引用本工作包已签发的检查 ID，可与台面要求同时使用。

通过的动线另记录路径每个扫掠段的 `segment_widths`、整条路径的 `minimum_width` 与扣除签发宽度的 `clearance_margin`。这是沿该条路径居中的身体包络净宽，按抬升、横移、落回三阶段测到 2 格为止。最窄处给出两端脚位与限制宽度的方块、精细构件或读区边界。使用了保守碰撞外包络的结果注明 `conservative_clearance`。Pareto 可同时比较 `operation_length` 与 `operation_clearance_margin`。

可选 `path_selection: "shortest_widest"` 要求半格站位，会在各段的全部最短走法中先最大化整条操作序列的共同净宽，再在这个净宽下减少总转向。转向按每段内水平移动的方向变化计数，各站之间独立累加，可作为 Pareto 的 `operation_turns`。默认 `"first"` 优先搜索半格网格，找不到时尝试验证同层的连续水平路线，支持偏心的水平脚位。成功使用连续路线的段会记录 `path_method`。搜索预算不足以验证完整最短路径集合时，返回未证实。

要从来路提前看见下一站，可在 `operation_route` 加 `approaches: [{leg, target, look_back, min_run, fov?, aspect?}]`。用从一开始的 `leg` 编号选一段，`target` 沿用焦点的 `id`、`position`、`face`、`min_percent` 和可选 `state`。末端 `look_back` 格内，按实际行向和玩家眼高采样；每个不超过半格的区间用两端与中点判定，三个采样都达到可见比例才计入连续行程。目标与其上下相邻层须纳入房间读区。`min_run` 是所需最短连续可见行程，视锥默认垂直 FOV 70°、宽高比 1.5。回执包含首次显露的距离、连续可见行程及遮挡坐标。可选 Pareto 指标 `operation_approach_run` 比较已签发接近段中最短的连续可见行程。

接近段可用 `search: {approach_repair: {check, replacements, max_writes, max_trials?}}` 自动生成降障候选。用 `task_map` 将已签发的动线检查映射到本执行任务。每条 `replacements` 为 `{from, to: [状态, ...]}`，替换须减少已知可见轮廓体积并保持或减少碰撞体积。引擎从实测首遮挡提出写位，每次试改重新追踪以发现后层遮挡。`blockers[].revealed_after` 记录发现该位置前的试改。正式候选还须保持原求解路径和各区段净宽，并复验承托及整个工作包的签发要求。可用 `operation_approach_run` 与 `changed_blocks` 作 Pareto 比较。试算默认 32 次，若达到上限且仍有待查方案，`search_truncated` 会标出比较范围。

贴墙陈列可用 `display_wall: {start, end, face, height, bays, materials?, light_bay?}`。水平开间宽 4 至 10 格，高 3 或 4 格。两侧留框，其余宽度按顺序分给 `books`、`drawers`、`display` 几种用途。三者可在候选中混排。层板与横帽用干燥下半砖，展示段保留可见的原墙和凹面。高四格时可把 `light_bay` 指向一个展示段的零基索引，生成有实体台座的一盏灯。背墙、近邻台座和留白均要纳入适用读区，玻璃、缺背板或堵住凹面会使方案失败。选定后在 `detail_checks` 用同一配方登记，可附实际柜门操作位。

可用 `{id, focus_visibility: {views, targets}}` 保护实际来路上的目标面。`views` 填 `{id, feet, look_at, fov, aspect?}`，以玩家脚位加 1.62 格为眼高，`fov` 是垂直视角，`aspect` 默认为 1.5。`targets` 填 `{id, position, face, min_percent, state?}`。登记的方向面按已知方块轮廓取面积加权样点，逐机位检查是否入框并且最先命中所选面。若填写 `state`，同时核对该方块状态。回执区分镜框外、其它面和有坐标的挡体。适用读区须覆盖目标、完整站位与视线，合模会复验入口到脚位的通行。候选搜索用 `search.focus_visibility_checks` 引用本工作包已签发的检查。

屋面、木衬或壁面的应贴合接口可登记 `{id, contact_seam: {strips, max_missing_area, max_gap}}`。每条面带填 `{lo, hi, face, along}`，世界坐标沿法线必须在同一整格块面，两个切向以半格为步长。面带含下界、不含上界，`face` 指从第一侧到第二侧，`along` 是量最长断段的切向轴。同一接面的相邻面带会合并连续缺口，预留洞口可从声明面带剔除。两侧都须在授权读区。回执分别记录已接合面积、缺口面积和形状未知面积，未知会使验收失败。搜索用 `search.contact_seam_checks` 引用签发的检查，Pareto 可读取 `seam_missing_area` 和 `seam_longest_gap`。

`contact_seam.resolution` 默认为 2。玻璃板、活板门等有已知窄接面的薄件可设为 16，两切向坐标和最长断段以 1/16 格为步长，面积用 1/256 平方格为步长。接口仍须落在整格块面。用实际支承轮廓而不是薄件的整格外包络测接触。轮廓无法精确对齐时，被检面记录为未证实。该分辨率同样约束 `seam_repair` 对每条候选替换的判断。

同一工作包可用 `search: {seam_repair: {check, replacements, max_writes, max_trials?}, objectives?}` 生成修复。单执行任务的 `task_map` 把接缝检查 ID 映射到任务 ID。每条 `replacements` 为 `{from, to}`，用精确状态声明允许替换的方块。引擎枚举授权范围内缺接或侵占空面的块位，列出必修的 `required_positions`，并为每个候选保留已有接面。只有替换规则显式允许 `air`，且该块侵占留空、移除后仍保有必要接面，搜索才会提出移除。通过局部几何的补丁随后复验承托、楼梯与其它邻块、通行及签发检查。默认目标是少改位置、少缺接面积和短连续断段。试算预算或 32 个合法候选的池上限截断搜索时，回执标出比较范围。返回补丁仍须进入原有提案与审阅流程。

同一工作包中有多条接缝相互影响时，用 `checks: [id, ...]` 替代 `check`，可联合搜索 2 至 4 条签发接缝。所有 ID 必须映射到同一个执行任务，总采样量最多 8192 面格。替换同时保留各条接缝已有接面和留空，即使分辨率不同或某条已经闭合。所有接缝共用一次写入预算，回执分别列出基线和接合下界，返回一份可提交的补丁。引用参考时，各条接缝使用同一个显式或自动对位。

已知参考稿可用 `reference seam-template --request <JSON>` 提取接面。提交工作区内的 `source`、`source_sha256` 和粗选的 `regions`，每个区域仍用 `{lo, hi, face, along}`。默认按 1/16 格扫描，支持显式 `resolution: 2`、整格 `translation` 和签发阈值。默认输出实际观察到两侧都贴合的小面。回执记录粗选面积、接合面积、空白面积、可签发的 `contact_seam` 及绑定的模板哈希。扫描遇到未证实的形状或面带超过签发容量时返回原因。提取入口只读，采用输出时沿用工作包读区和签发检查。

参考请求加 `preserve_voids: true` 后，`contact_seam` 会额外生成 `empty_strips`，把原来应空出的一侧写进同一检查。空面带用同样的坐标，再用 `side: "first" | "second" | "both"` 指定沿 `face` 的第一侧、第二侧或双侧。接合带与空面带不得重叠，合计受同一面积和条数上限约束。验收逐点检查空侧的实际轮廓是否伸到接面，记录占入面积和连续侵占段。签发后的自动修复和合模均复算这些空面。

接缝的 `block_defects` 按实际方块归并定位。每行给出世界坐标、当前状态和涉及的实际面，并细分已知缺接、侵占留空、接面未证实、空面未证实。全局面积按共享面格计，逐块面积按各块自己的面计，同一缺口两侧都失效时可定位到两块。列表最多返回 128 个位置，截断时 `complete` 为 false，位置总数及各类位置数仍按完整扫描记录。

已有完好制作源时，在 `seam_repair` 中可用 `reference: {source, source_sha256, translation?}` 替代 `replacements`。参考稿须在当前工作区，`translation` 是从参考坐标到待修坐标的整格平移，默认零。引擎复验映射后的参考稿完整满足签发的接面和留空，再从缺接、侵占块位取出对应的原始方块状态。同一种错误方块在不同位置可以恢复为不同状态。搜索回执记录参考路径、哈希、平移和复验面积。生成的补丁仍经过同一写区、构造和监理流程。

转向复用时，提取请求和修复的 `reference` 都填写相同的 `quarter_turns` 或 `mirror`。每一转沿水平面把北转向东，`mirror: "x"` 或 `"z"` 沿相应轴反转坐标。顺序为镜像、转向、整格平移，镜像与转向以参考画布为边界。细面坐标、接面法线、留空侧和方块朝向一起映射。参考方块遇到引擎还无法定向的状态会拒绝搜索，原来的读写区和监理约束继续生效。

不知道平移量时，在 `reference` 中改填 `match: {source_box: {lo, hi}, anchors?}`。引擎在参考稿给出的闭区间内找满足全部签发接面和留空的整格对位，沿用指定的转向与镜像。可选的 `anchors` 是待修模型中已确认的只读块位，引擎比较其精确方块状态，接面和锚点都须落在候选参考区。多解时回执列出匹配数量和位置，候选中仍有未知几何时回执记录未证实的位置数。只有匹配唯一并且证据完整时才生成修复候选。扫描上限为 4096 个偏移或 1,048,576 次面格及锚点检查。

联合自动对位要求所有检查共有同一个偏移。 `reference_match` 给出联合结果和各条检查在共同搜索范围内的匹配统计，`references_by_check` 给出各条检查复核的接面与留空面积。某一条的已知几何足以排除一个偏移时，其他检查在该偏移处的未知几何也随之排除。仍可能成立但无法证实的偏移会阻止自动选定。

朝向也未知时，可在 `match` 中提供 `orientations: [{quarter_turns, mirror?}, ...]`，列出最多八种几何上不同的朝向。每种朝向试算全部适用平移，所有朝向共用原搜索预算。回执逐朝向列出实际检查的偏移、成功和未证实的数量；所选候选绑定实际转向、镜像和平移。等价的镜像与转向组合会在输入阶段拒绝，两个真正成立的变换仍报告多解。采用此模式时，固定朝向字段由该列表提供。

接缝搜索在试算前用签发的缺接面积和连续断段上限排除必然失败的状态、漏修块位和写入数量。回执的 `contact_bounds` 记录即使各块取最有利状态仍消不掉的缺口、接合必修块位和排除的状态数。 `minimum_writes` 是这次搜索可证明的写入量下界，`required_positions` 同时包含接合和空面要求强制修改的块位。低于下界的写入预算直接返回原因。留下的候选仍逐一验证，允许残余短间断时继续比较改块数量、缺接面积和最长断段。

`repairability` 按块记录写区或保护限制、所缺的替换规则，以及通过或未通过局部几何检查的精确替换状态。替换会丢掉已有接面或侵占保护留空时，回执给出相应方块面和面积。`contact_bounds.unavoidable_positions` 标出当前规则与写区内无法消掉的逐块缺接，`contact_bounds.rejected_states` 列出采用指定状态时全缝仍必然留下的面积和最长断段。总数包含完整扫描，逐块和逐状态明细各最多列出 128 条。

细部搜索、完整监理检查点、提交、合模与保存会检查改动波及的楼梯。`STAIR_UPDATE_DRIFT` 表示 Java 1.20.1 的横向邻块更新会改变新写入的形状，或使邻近已存楼梯发生新的变形。回执列出保存形状、更新后形状、相邻写入及归属。`restoring_neighbours` 给出经局部反向复验的最小相邻坐标组，复验以该楼梯形状恢复为准。读取授权不足时只显示 `outside_read_scope`。部分监理检查点可返回 `pending_components`，齐套后重新判断。通过时 `stair_updates` 记入合模与保存回执。

上述环节同样复验显式、干态的围栏接臂。`FENCE_UPDATE_DRIFT` 会列出围栏位置、受影响方向、原连接、推导连接和两侧写入归属。围栏换成另一连接类别时，即使保留全部接臂属性，也会重新核对。部分检查点保留暂定结果，完整检查点与合模会重新求值。获准读取的方向给出该侧建议状态，越界只给 `outside_read_scope`。通过的 `fence_updates` 写入候选、合模和保存回执。

对显式干态石墙，`WALL_UPDATE_DRIFT` 会列出可能被改写的墙柱与低、高接臂属性、修改过的邻块和归属，以及建议状态。复核读取受影响的水平邻块和上方底面；新增墙或修改墙形时复查四侧。部分检查点记录暂定结果，范围外的冲突只报告 `outside_read_scope`。上方轮廓或邻块类型未知时列入 `unverified_walls`。合模和保存回执保留 `wall_updates`。

`detail_bearing` 沿实际半格接面复核半砖和楼梯。工作包内以冻结底稿各既有连通部分的最低实块层为承托基准。独立细部搜索也可采用其请求显式登记的局部宿主。新写入细件找不到承托，或编辑切断已存细件原有的承托时，返回 `DETAIL_UNANCHORED`。仅有未知形状接触时返回 `DETAIL_BEARING_UNVERIFIED`。授权范围内的回执列出受影响细件、断开接面的坐标与写入归属。这里验证几何连通。

悬空细件需要绕行或跨层承托时，使用 `search: {support_bridge: {target, bounds, max_writes}}` 和 `task_map: {support_bridge: "任务ID"}`。`target` 绑定一块现有干态半砖或楼梯，格式为 `{pos, before: [状态, 墙层]}`。`bounds` 控制可新增支撑的范围。引擎从声明入口的地台确认已接地面，只在可写空位选择上半砖、下半砖及双半砖，并保持原细件。可指定 `slab`、`allow_double`、`max_states` 和 `max_trials`。返回中包含实际接面、支撑路径、写入量和新增体积。候选仍须通过整栋通行及已签发的接缝和净空检查。

要在同一写入预算下修复多处细件，可用 `targets` 替代 `target`，提供至多八条相同格式的绑定。同一个悬空连通组只需接地一次。已接地的支撑可供其余目标使用。候选的 `support_paths` 逐目标从落盘前的模拟模型重算，`shared_positions` 列出共用写位。写入量和新增体积均按实际方块去重，整组仍需通过原签发检查。

也可用 `discover: {bounds, max_components?}` 替代 `target` 或 `targets`。这里的 `bounds` 是工作包读区内的扫描盒，外层 `support_bridge.bounds` 仍是新增承托的范围。扫描给每个确定悬空的连通组绑定一个代表位置，默认选取至多八组，优先影响更多细件的组。已接地、超读区、接面证据不足和留待下一轮的组在扫描回执中有单独记录。当前范围和预算只能修复部分时，仍可返回通过验证的候选，附 `remaining_targets`。候选比较回接的细件数、写入数及新增体积。

`support_bridge.min_half_faces` 可要求路径上每个接面具有 1 至 4 个半格面，省略时为 1。一个半格面的面积为四分之一平方格。引擎也可为已经接地但低于此门槛的细件寻找更宽的承托路径。

可在 `support_bridge.reseats` 中显式授权一至六块已有的干态单半砖。每项给出 `{pos, before: [状态, 墙层]}`，位置须在写区内。搜索可原位交换上下半，或与新增承托组合，保留材料、墙层和待修细件本身。每次换半占一个写位，不增加方块体积。候选复算入口地台、原有支承和所需接面宽度，并继续通过整栋通行和签发检查。区域扫描在接面门槛大于 1 时会区分真实悬空与接面偏窄，优先处理真实悬空。

承托多块细件时，引擎逐块计算到原已接地结构的最短合格接面步数，`contact_distribution` 汇总最远位置、总步数和各托点覆盖数量。相同写入和体积先试算最远路径更短的方案。预算有余时也会比较两个兼容托点的组合，保留写入、体积和承托距离之间的取舍。

`contact_distribution.single_support_failure` 保持其余方块及接面不变，逐一排除承托路径上的单块。入口地台及原有、全格接通的主体是固定边界，主体外的旧托件和新托件都纳入检查。报告最坏脱空数量、仍能确认接地的数量，以及影响最大的承托坐标。读区内无法追到固定主体时标记为证据不足。相同写入量和体积先比较失去一块承托时的接地覆盖，再比较路径远近。

在签发的 `support_contact` 中可加 `min_after_single_loss`，取 1 到目标总数之间的整数。它要求移除任一块主体外的承托后，至少仍有指定数量的目标满足原接面门槛。此时每个签发锚点必须从入口地台沿原全格主体接通，读区内的托件纳入单点检查。未达标时完整检查点、提交和合模会返回 `SUPPORT_CONTACT_SINGLE_LOSS`。承托搜索可依据发现的共用接头，为已经接地的目标寻找旁路。

也可签发 `max_face_steps`，取 1 到 4095 的整数。它限制每个目标在完整模型中、所有接面均达门槛时到签发锚点的最短步数。报告保留最宽路径的数据，另列最短达标步数。超限返回 `SUPPORT_CONTACT_TOO_LONG`，承托搜索直接在已签发范围及写入预算内找能满足步数上限的路径。

在 `detail_checks` 中可签发 `{id, support_contact: {bounds, targets, anchors, min_half_faces}}`。目标和锚点是范围内的 XYZ 坐标列表。锚点需保持原状态，并在编辑前后均可从制作源入口追溯接地。搜索、检查点、提交和合模复验指定范围内的最好接触路径，报告各目标的最窄接面、位置和面积。如果已确认的最好路径低于门槛，候选会被退回。

承托搜索也使用已签发的 `support_contact` 生成局部候选。它按各检查登记的区域、锚点和门槛预验，已知不合格的候选计入 `planning.signed_preflight_rejected`，正式试算预算留给通过预验的候选。已接地的细件若仍缺少签发的局部接面，可以从直接绑定或区域扫描进入加固搜索，结果以 `reinforced_targets` 列出。

多项接面要求共用可写区域时，搜索按合计写入量探索局部路径并复算全部要求。几何搜索受 `max_states` 限制，`max_trials` 控制完整候选的正式验证次数。多目标候选中的 `signed_support_paths` 标注各签发检查对应的新增路径，`shared_positions` 列出两个以上目标共用的新增支撑。

两个断口之间已有接面达标的干态构件时，搜索可沿用任务读区内的原构件，包括处于保护区的块。候选只写实际断口。`existing_relay_segments` 记录每段沿用构件的起止坐标，接面复验包含线上的原构件。

合模预检对可定位的承托断点附加 `repair`。它最多返回三种已复跑的候选。`restores` 列出应从原候选撤回的写入和冻结底稿值。`contact_distribution` 统计受影响细件到复位接点的最远及总接面步数，直接贴住接点的细件计零步。各方案沿用原制作源、候选、写入授权及整体核验，返回新的模型指纹。采用时重新签发并提交补丁，以新合模预检为准。

室内梁架在 `detail_checks` 登记 `ceiling_frame`。`start`、`end` 是同高且沿 X 或 Z 的梁端坐标。`beam` 默认深色橡木，可指定实块或明确上下半的半砖。实梁可用 `corbel` 指定两个向墙的倒置楼梯托件。可用 `lights` 登记梁下灯的 `{offset, drop}`，`offset` 从 `start` 沿梁数格，`drop` 是竖链数，`floor_y` 是灯下检查的最低方块层。两端及托件的相邻接面须纳入读区，梁与托件须纳入写区。完整回执复验实际梁端、吊链、灯具和净空。

细部搜索也接受 `{id, ceiling_frame: {...}}`。同一组合内允许将既有墙或同批生成的主梁作为次梁接点，实际接面列入 `ceiling_frame_checks`。声明 `lights` 时，搜索在候选模型中复验证实的灯具和吊链。新增或迁移吊灯可由同一工作包调用吊灯工具完成。

齐平嵌地使用 `floor_inlay`。填入方块层 `y`，以及整数 XZ 的 `rectangle: [[x0,z0],[x1,z1]]` 或 `ribbon: {points, width}`。带状 `points` 逐段正交，`width` 为 1、3、5 或 7 格。`materials` 登记实块材质 `field`、可选 `edge` 与 `corner`。搜索显式登记 `replace` 写区内允许重铺的格子。搜索及完整构件复核逐格核对旧地板和当前嵌地均为精确实块；没有旧地板的坐标返回 `FLOOR_INLAY_NO_FULL_SUBSTRATE`。

新场景的已装玻璃可以通过 `glazing_panel` 登记薄窗。`opening` 是既有窗玻璃范围的两个整数 XYZ 角点，`face` 是外立面方向。`material` 默认清玻璃板。`mullions` 是从窗开口的最小水平轴坐标起算的中梃列，第一列为 0，边缘与相邻中梃之间均须留至少一列玻璃。`mullion_material` 默认竖向去皮云杉原木。主动写入的坐标限于原玻璃洞口，四周相邻层放入读区。回放确认玻璃板只在窗面内接框，侧框、上下框和窗中梃具备实际接面。遇到窗框缺块、法向多出的连接或原玻璃变更时，回执定位到相邻方块。

合模检测到通路失联后可附 `diagnosis`。诊断优先核对原路线附近的几何改动，再按工作包对照。引擎在内存里还原部分方块并复跑全部登记站位和从入口已验过的整栋目标，返回通过反向验证的一组坐标和所属工作包。回执标明试验次数及坐标是否截断。找不到经验证的恢复组合时，保留原先的失联原因。

复验结果随候选和制作版记录保存。返回 `DETAIL_CHECK_FAILED` 时可按附带字段定位缺少的方块、托件失去的接面或实际挡住通道及玻璃的位置。读区变化按既有重签发流程处理。声明检查用于静态几何确认，候选的视觉审阅仍使用绑定的同机位图像。

制作批次中的「包内监理」显示当前已核验候选的改动格数。展开「细节证据」可以按区域查看轮廓状态、三个频带的差值与覆盖，以及比较使用的目标类型。引用图、候选源或报告失效时，面板将其标为证据变化。正式提交后的制作版仍可查当时的复验证据。

## 三级批量试摆和知识检查

领取叶子工作包并读取必需的 `authoring.context` 页后，用 `authoring.try_edit` 试摆一组相邻构件。传 `read_sha256`、`page_receipts` 和 `edit_groups`。每组的 `write_box` 是简报中写盒的零基编号。操作坐标相对该写盒的 `lo`，两端都包含。多组按提交次序执行，一次最多 8 组、共 32 个操作。支持 `box`、`frame`、`replace` 和带内联调色板的 `paste_component`，字段见 `capabilities --operation <kind>`。用 `box` 和 `state: "air"` 开洞，用 `classification` 指定墙层或主体。

```json
{
  "edit_groups": [{
    "write_box": 0,
    "operations": [
      {"kind":"frame","lo":[0,0,0],"hi":[6,3,0],"state":"stripped_spruce_wood","classification":"wall"},
      {"kind":"box","lo":[1,1,0],"hi":[5,2,0],"state":"air"},
      {"kind":"box","lo":[1,1,1],"hi":[5,2,1],"state":"light_blue_stained_glass","classification":"wall"}
    ]
  }]
}
```

试摆从冻结源执行，不写制作版。返回净变更格数、少量实际差异样本、知识检查结果及阻塞。需要更少或更多样本时传 `sample_limit`，范围为 0～8，默认 4。依据 `blockers` 调整操作后再试摆。提交时用 `edit_groups` 和可提交试摆的 `trial_sha256` 代替 `patches`，仍传逐件报告与页回执。引擎重算精确补丁，确认它与同一工作包修订及租约中的试摆一致。逐格补丁提交仍可用。试摆回执由本次调用返回，遇到上级才能处理的阻塞时随交接转发。

需要追踪知识要求时，一级先在外部检索工作流中选定[参考集合](reference-retrieval.md#无界面接口)，向二级签发时在区域规格中传 `knowledge_bundle: {workflow,id,sha256}`。二级在叶子规格中写入 `knowledge_checks`，每项含唯一 `id`、集合内的 `citation`（如 `R1`）、包内 `component_id` 和本次要落实的 `instruction`。用以下一种证据绑定实际结果。

- `cells` 填 1～32 个 `{pos,value:[state,wall]}`，全局坐标须在该包的必读页中。引擎按实际候选核对状态和墙层，回执分别给出通过状态、实际变化格数及少量失败格点。即使采用逐格补丁，任何未满足的格点要求也会阻止提交。
- `view` 指定 `expected_views` 中的一项。试摆和候选保持 `pending_visual`，要求会随固定机位进入一级审阅包。上级打开前后实图后记录所见。

叶子简报只展开本包选中的摘录。二级反馈可用候选哈希核对结果和来源，编入区域回执。引擎在提交和合模时复核集合及来源。格点通过说明签发人指定的状态条件已满足。整体构造意图继续由固定机位审阅确认。

## 按空间关系摆放家具

三级工作包可以一次试摆桌椅、书架和桌面物件。按 `authoring.brief` 领取构件 ID，用 `authoring.context` 取得必读页回执。将同一个 `read_sha256`、`page_receipts` 和下列形式的 `plan` 传给 `authoring.try_place`。

```json
{
  "surfaces": [
    {"id":"floor","lo":[2,0,1],"hi":[7,0,5],"face":"up"},
    {"id":"north-wall","lo":[9,1,0],"hi":[11,4,0],"face":"south"}
  ],
  "items": [
    {"id":"desk","object":{"kind":"table","size":[3,2,3],"style":"open","material":"spruce_planks","accent":"dark_oak_planks"},"relation":{"kind":"on","target":"floor"},"near":[4,2,3]},
    {"id":"seat","object":{"state":"spruce_stairs[facing=north]"},"relation":{"kind":"at_use_side","target":"desk","gap":1}},
    {"id":"light","object":{"state":"sea_lantern"},"relation":{"kind":"on","target":"desk"}},
    {"id":"books","object":{"kind":"shelf","size":[3,4,3],"material":"dark_oak_planks","accent":"bookshelf"},"relation":{"kind":"against","target":"north-wall"}}
  ]
}
```

坐标是全局 XYZ，搜索盒两端均包含，必须完整落在同一个必读页内。`on` 支持向上的宿主面及前面已摆好的对象顶部。`against` 让对象背面贴向指定墙面，底部仍须落在真实承托上。`at_use_side` 用目标的正面方向选择位置，再把摆件转向目标，`gap` 可留 0～3 格。单格方块用规范朝南的对象正面声明状态，试摆时会一起旋转方块属性。例如楼梯椅背在规范状态中应朝北。`near` 用于偏好一个候选中心。

回执最多给每件摆件两个替代位置，并说明跳过的占用等原因。搜索按数组顺序，后续构件放不下时会尝试前序构件的备选点。给定前序布置，每件最多检查 256 个整数位置，并最多保留 3 个可行位置。整组最多检查 2048 个位置。搜索受限时可调整 `near` 或关系再试。引擎核对半格接触、授权范围、写入预算、保留空间和已有静态通路。未知形状或实际接触缺失会阻塞。普通灯笼、栅栏等目前无法作为精确贴合的摆件使用。回执仍须经过合模和真实看图，现场交互和方块更新另验。

`ready_to_submit=true` 时，把同一 `plan` 与 `trial_sha256` 连同读页回执传给 `authoring.submit`，使用稳定写请求 ID。引擎按同一冻结源和租约重新计算补丁和构件回执。`patches` 与 `components` 用于传统逐格提交，语义提交时省略。二级可在子包反馈中查看真实位置、关系和接触数。

## 承托、接缝和路线复验

签发三级包时可登记 16 项 contact_checks。每项有 id、face、first、second 和 min_half_faces。两个全局 XYZ 格须在必读页中，并沿 face 直接相邻。桌脚承托用 face=down，窗套可用水平朝向。接触面数为 0 至 4，每个面占四分之一格面积。将最低面数设为 0 可记录允许留缝的状态。未知碰撞仍会阻塞。试摆、提交和合模都按实际候选计算，经核验后可在子包反馈中查两侧坐标、状态和接触量。

一级如遇合模通路失败，可用 authoring.plan_merge 传 diagnose_routes=true。回执尝试验证恢复哪些改点可让失败的声明路线重新通过，并指出坐标和工作包。诊断只分析当前失败路线，最多复跑 12 次。修订后的候选仍须重新合模并用共同机位看图。

## 合模、渲染与发布

一级提交候选 ID 与哈希，运行 `authoring.plan_merge`。预检用同一父源重新应用全部旧值补丁，并核对实际墙层、保护、去重变化预算与声明路线。只读邻域受其他候选改动时回执会带读包、写包和实际位置，先重新签发或处理共享接点。

`authoring.prepare_review` 从改点定位受影响空间和两侧共享面，写出共同机位文件。每项 `views` 含 `camera`，可附 `space`、`feet`、`route_start` 和 `use_face`。`use_face` 用 `position` 与垂直 `face` 核对实际操作侧，`focus` 可指定须在画面中可辨的局部点。实际脚位与机位相差 1.62 格。按回执的 `render_commands`，用相同的预构建前端、纹理、画面尺寸、质量与机位分别出图，输出选择两个新目录。

看过前后图后用 `authoring.record_observation` 登记照片清单路径及哈希、机位、所见和问题。允许以稳定问题 ID 复验此前问题。双方图像、站位与适用路线均核验后，`authoring.save_draft` 可用候选审阅回执发布。CLI 显式传 `technical_trial=pending_visual_review` 可保存技术试用版。桌面从「制作批次」读取 `authoring` 尝试、授权范围和证据，根包可领取且候选通过审阅时可保存。

正式展示再用 `target=draft` 为已保存 SNBT 生成或核验实际图像。候选观察、落盘版实图、用户看图授权精修和显式定稿各有自己的记录。静态路线与操作面通过后，游戏行为仍为待实测。[精修](refinement.md) · [手动定稿](snbt-authoring.md)

薄窗增加 `reveal: {depth, lining?, infill?}` 时，`opening` 定义外墙洞口。玻璃向室内退一至两格，洞壁用经核对的实心材质，默认石砖。需要从原实墙开洞时，用 `infill` 声明现有填充状态，并对搜索中需要清除的位置设置 `replace`。写区需覆盖外洞口、内玻璃和洞壁，读区还需包含原外框和玻璃两侧。回执的 `reveal` 记录外洞口、退深、净空数与洞壁数，`opening` 记录玻璃所在的内侧位置。

薄窗也可作为细部搜索节点的 `glazing_panel` 变体。一个节点的窗面位置和外立面方向保持一致，可比较 `material`、`mullions`、`sill_material` 和 `reveal`。清玻璃和浅灰薄玻璃的同形变体用 `allow_material_variants` 保留。候选报告的 `glazing_panel_checks` 记录真实框面复验。薄窗节点使用自身的窗框连接检查，其他构件继续走半格 `contacts`。只搜薄窗时填写 `hosts: {}` 和 `contacts: []`。

窗台按实际顶面复验。若下半砖在窗下留了半格空隙，可显式指定同材质干燥的双半砖，例如 `"sill_material": "stone_brick_slab[type=double]"`。窗台须进入节点写框和 `replace`。只有同材质原下半砖或已完成的双半砖允许这一路径，外侧已有的饰面及其他授权写位会保留。

山墙新增高窗使用 `gable_clerestory`。提供单平面 `opening` 的两个整数 XYZ 角点、朝外方向 `face` 和待替换的原实墙材质 `panel_material`。可指定玻璃板 `material`、外窗框 `frame`、横梁 `tie`、底半砖梁端 `tie_end` 与楼梯托件 `brace`。 `tie_extension` 为窗框每端外伸的格数，`end_steps` 为每端改用底半砖的格数。窗面落在原墙，外框在外侧一格，内窗头和两边原墙形成实际接面。工作包须覆盖窗格、内窗头、外框及相邻支承的读位。既有高处瓦、屋面木衬以及已占用的非本构件方块须避开。

工作包可以在 `detail_checks` 登记 `pendant_lights`。 `fixtures` 使用既有吊灯工具的 `mount`、`drop` 与 `light` 格式。 `floor_y` 指灯下验算的最低方块层，`min_clearance` 默认 2.5 格。读区从地面覆盖到实际梁底，写区覆盖吊链和灯。保存回放复核原占用、实际状态、完整梁底及灯下净空。
