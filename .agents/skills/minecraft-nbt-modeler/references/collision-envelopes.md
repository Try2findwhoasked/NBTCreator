# Java 1.20.1 细件的保守通路证明

`nbt_collision.check_routes` 使用已验证的细件碰撞盒或障碍上包络，支撑来自已支持的完整块、半砖和楼梯。用上包络时，石墙和栅栏占 1×1.5×1 格，其余接纳细件占单格。玩家包络为 0.6×1.8 格，沿半格采样图检查扫掠和连续支撑。上包络可能排除实际能走的窄缝。

## 版本与证据

规则版本为 `minecraft-java-1.20.1-bounded-obstacles-v6`。名单是固定的原版方块名，不按运行时名字后缀推断，也不接纳模组同名方块；每个状态继续通过1.20.1注册表校验。

v6 允许用单格限制含水的灵魂灯笼。v5 将已放置的原版水方块整格排除在静态步行路线之外。普通道路和梯段仍能通过干地检查，水格既不能进入也不提供站立支撑。报告列出实际水状态。水流、游泳、含水状态和邻接更新按各自的支持范围验证。

v4 增加 lantern 的单格保守包络，已核对 LanternBlock 的两种形状均在单格内。allium 和 lilac 单列为空碰撞花植，依据 Blocks 中的 noCollission 构造设置及 FlowerBlock、TallFlowerBlock 到 BlockBehaviour 的碰撞继承关系。两种花植不提供支撑。核对使用同一下方指纹的 Java 1.20.1 服务端，证据保存在本次藤袴创作项目的 `nbt_models/_workspaces/fujibakama/collision-evidence/`。植物存活条件、邻块更新、灯光和流体行为继续按实际游戏环境验证。

v3 核对 Mojang Java 1.20.1 服务端经 VanillaGradle 官方映射的类字节码：先从 `Blocks` 构造器核对具体方块所属类，再检查继承、碰撞方法、形状常量与偏移。映射后服务端 SHA256 为 `35a85fd83ec0054b602a73079918b46d669027ba5b26ea27818a98c119746aac`。本次证据保存在 `build/goal-collision-evidence/`，包括类检查日志、来源版本及方块到类的表；不作为运行依赖，也不分发 Minecraft 类。

| 类与实际接纳范围 | 保守上包络依据 |
| --- | --- |
| WallBlock，22种原版石墙 | `collisionShapeByIndex` 的柱与所有 low/tall 连接臂均使用 Y0～24像素，X/Z在单格内；不能按可见模型的16像素高度处理。 |
| FenceBlock，12种原版木栅栏/下界砖栅栏 | 传入 CrossCollisionBlock 的碰撞高度为24像素；所有连接状态联合仍在1×1.5×1内。 |
| IronBarsBlock、StainedGlassPaneBlock，18种玻璃板/铁栏杆 | 高度16像素，中央柱及水平连接不越出单格；染色玻璃板继承该形状且未覆盖碰撞。 |
| TrapDoorBlock，12种原版活版门 | 关闭顶/底板与四向打开板均为单格内3像素薄板。 |
| SnowLayerBlock，snow | 各层的形状不越出单格，碰撞使用 layers-1 项；不能把可见高度当成精确支撑高度。 |
| CarpetBlock、WoolCarpetBlock，17种地毯 | 形状为单格内1像素薄层；WoolCarpetBlock未覆盖该碰撞形状。 |
| PressurePlateBlock、WeightedPressurePlateBlock，15种压力板 | 未触发和触发形状的高度为1或0.5像素，均在单格内；不模拟红石或实体触发。 |
| EndRodBlock、ChainBlock | 六向末地烛、三轴链条的静态形状均在单格内；不把发光或纹理效果视为碰撞证明。 |
| pointed_dripstone | 各厚度形状水平2～14像素，最大水平偏移2像素，含偏移后仍在单格内；不模拟掉落、伤害与生长。 |
| lever、stone_button | 无实体碰撞，仍保守占用单格；不允许以它们充当地板。 |

普通门、砧、箱子及其他未接纳类型继续作为未知形状拒绝证明。新增类型需要核对所有状态的碰撞、偏移与方块类；仅有模型预览或合法状态不足以扩展名单。

## 阅览家具的碰撞形状

`minecraft-java-1.20.1-dry-fixtures-v3` 将干燥活板门的 3/16 格薄板和讲台的底板、中央支柱纳入精确通行净空。活板门的开合、上下半、朝向均随状态计算。含水活板门保留单格保守包络。原版木桶的六向开闭状态采用完整立方体。用 `tests/acceptance/detail-engine-archive-lower-roof.py` 回放原版盒子和实际阅览席靠背接面。

## 栅栏的实体净空

`minecraft-java-1.20.1-dry-fixtures-v4` 为四向连接均已登记的干燥原版栅栏使用中央柱与横臂碰撞盒。它们在净空检查中高 1.5 格，玩家扫掠会检查从下方一格伸入的碰撞。用于视线和局部接触的轮廓高一格。含水和隐式连接的栅栏仍用 1×1.5×1 格的上包络。

`capabilities --block-state <状态>` 会将这些经过验证的细件净空报告为 `route_collision=exact`。细件仍不提供半格接触或站立支撑，分别由 `exact_contact` 与 `support_geometry` 表明。外缘护栏复验使用 Java 1.20.1 的碰撞盒、选择轮廓及加载原版标签后的横臂更新。

## 空炼药锅的内腔和盆脚

`minecraft-java-1.20.1-dry-fixtures-v5` 按原版盒子表示空炼药锅的盆口、底板和脚间空隙。通路扫掠使用实际盒子，承托复核可以把盆脚追溯到正下方地面。内腔和盆口不提供步行支撑。含水、熔岩或细雪的锅目前保留未核实状态。折岸西檐的雨链实测同时核对盆体选择轮廓与玩家净空。

`minecraft-java-1.20.1-dry-fixtures-v6` 增加栏杆门。关闭时的碰撞按朝向横跨一格，厚 4/16 格，高 1.5 格。打开时通行碰撞为空。选择轮廓独立按 1 格或嵌墙时的 13/16 格高度表示，栏杆门不提供站立支撑。

## 石墙的墙柱、接臂与净空

`minecraft-java-1.20.1-dry-fixtures-v7` 为 22 种原版石墙建模。干态且显式登记墙柱和四侧接臂时，扫掠使用实际墙柱和方向接臂的并集。墙柱和低、高接臂的碰撞都高 1.5 格。用于视线的选择轮廓按墙柱、高臂 1 格和低臂 14/16 格分别计算。含水、隐式连接及无柱无臂的状态仍用原有上包络。石墙形状按保存的状态复核，邻块更新与站立支撑仍沿用各自的检查范围。

监理的薄件占用量可记录同一块位增减墙柱或接臂时的跨格差异。相邻方块已有的占用按并集计。低臂和高臂的碰撞相同，选形轮廓仍体现高度差。

## 报告边界

- `passed=true` 仅证明返回的静态步行路径，不证明游戏加载、光照、伤害或全部构件可达。
- `collision_mode=bounded_obstacles_exact_support` 表示路线避开了已核实的包围障碍，支撑来自原有精确形状。
- `conservative_obstacles`、`obstacle_envelope_version` 列出实际使用的代理状态、数量和规则版本。
- 只要存在保守代理，`geometry_supported`、`exact_geometry_supported` 均为 false；不能改写成“细件精确碰撞通过”。
- `route_geometry_supported` 表示所有障碍都有受支持形状或已验证包络；任何真正未知/无效状态仍阻止 passed。
- `support_from_proxies_allowed=false`：代理从不提供站立、跨缝或步进支撑。

`conservative_obstacles=False` 保留严格模式，尚无精确净空形状的细件继续作为未知形状拒绝通过。低层 `collision_cells` 仍返回 unsupported，避免把上包络当成混材等价、接触接口或可靠地面。

半格搜索未到达站位时，引擎会尝试在精确脚位之间验证直线或一次直角转弯的同层路径，也可从至多 16 个已到达的同层网格站位接入这类路径。每一段都须通过连续身体扫掠和地面支撑检查。回执的 `path_method` 记录连续路径的来源，输出点仍按不超过半格的间距取样。网格达到声明的搜索上限时，未解决站位仍报告未证实。需要更多转向或更复杂的离网走法时，搜索可能仍找不到路线。

从项目根目录运行 `mise exec -- python -B tests/engine/fine-collision-envelopes.py`，覆盖全部接纳状态、1.5格高度、不可支撑、绕行、偏心平路及严格拒绝。正式工作模型、refine和网页转换沿用同一检查报告，不将代理路线证明写成游戏实测。

## 灯具与玻璃板的实际净空

`minecraft-java-1.20.1-dry-fixtures-v2` 记录未含水的灯笼、灵魂灯笼和三轴锁链的原版碰撞盒，并加入四向连接均显式登记的干燥玻璃板。半格图仍负责选脚位和确认连续地面，额外的碰撞盒用于站姿及整段扫掠，包括严格模式。可见的灯具轮廓和地面承托能力分别判断。含水细件和隐式连接的玻璃板沿用单格限制。

`exact_clearance_details` 逐个状态记录实际使用的细件形状。报告中的 `exact_shapes` 表示净空同时使用半格和细件碰撞盒。如果其他方块仍使用上包络，会保留 `bounded_obstacles_exact_support`。通路叠图按细件的实际盒子标红，诊断回执带坐标范围。

原版回放用官方 1.20.1 服务端的方块状态解析及 `VoxelShape.toAabbs`。`tests/acceptance/detail-engine-vanilla-routes.py` 从保存稿核对实际块状态、路线与连续支承。它复核 14 种灯具状态，并拿 0.625 格灯间距复跑 0.6 格与 1.2 格的净宽要求。验收回放不加载完整世界。
