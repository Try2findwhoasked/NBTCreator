"""Conservative, explicit-scope connector resolution on a complete author model."""
from functools import lru_cache

from nbt_registry import effective, normalize, registry

DIRECTIONS = dict(north=(0, 0, -1), east=(1, 0, 0), south=(0, 0, 1), west=(-1, 0, 0))
# Only ordinary opaque full-side blocks; never infer this from a rendering model.
FULL_FACES = set('stone granite polished_granite diorite polished_diorite andesite polished_andesite '
                 'cobblestone mossy_cobblestone stone_bricks mossy_stone_bricks cracked_stone_bricks '
                 'chiseled_stone_bricks deepslate cobbled_deepslate polished_deepslate deepslate_bricks '
                 'deepslate_tiles bricks mud_bricks sandstone red_sandstone quartz_block smooth_quartz '
                 'blackstone polished_blackstone polished_blackstone_bricks nether_bricks red_nether_bricks '
                 'end_stone end_stone_bricks dirt grass_block bedrock obsidian'.split())
FULL_FACES.update(name.removeprefix('minecraft:') for name in registry()['blocks'] if name.endswith('_planks'))


def family(name):
    short = name.removeprefix('minecraft:')
    if short == 'iron_bars' or short == 'glass_pane' or short.endswith('_stained_glass_pane'):
        return 'pane'
    if short == 'nether_brick_fence':
        return 'nether_fence'
    if short.endswith('_fence'):
        return 'wood_fence'
    return None


@lru_cache(maxsize=4096)
def explicit_dry_pane(value):
    """Return authored connections for glass panes or bars with four explicit sides."""
    return _explicit_dry_arms(value,('pane',))


@lru_cache(maxsize=4096)
def explicit_dry_fence(value):
    return _explicit_dry_arms(value,('wood_fence','nether_fence'))


def _explicit_dry_arms(value,families):
    raw_name, _, tail = value.partition('[')
    if family(raw_name) not in families:
        return None
    keys = {item.split('=', 1)[0] for item in tail.rstrip(']').split(',')}
    if not DIRECTIONS.keys() <= keys:
        return None
    _, props = effective(value)
    if props['waterlogged'] == 'false':
        return tuple(props[side] == 'true' for side in DIRECTIONS)
    return None


@lru_cache(maxsize=4096)
def pane_attachment(value, side):
    """Known 1.20.1 horizontal support as viewed from the pane toward its neighbour."""
    from nbt_collision import WOODS, collision_cells

    name, _ = effective(value)
    short = name.removeprefix('minecraft:')
    timber = short.removeprefix('stripped_').rsplit('_',1)
    if (family(name) == 'pane' or short in FULL_FACES or
            len(timber) == 2 and timber[0] in WOODS and timber[1] in ('log','wood','stem','hyphae')):
        return True
    if short in ('air','cave_air','void_air','water','lava','chain','lantern','soul_lantern'):
        return False
    if short.endswith(('_slab','_stairs')):
        occupied, reason = collision_cells(value)
        if reason is None:
            dx, _, dz = DIRECTIONS[side]
            axis, face = (0 if dx else 2), int(dx+dz < 0)
            return sum(cell[axis] == face for cell in occupied) == 4
    return None


@lru_cache(maxsize=4096)
def fence_attachment(host, material, side):
    """Known 1.20.1 horizontal contacts for wood and nether brick fences."""
    group = family(host.partition('[')[0])
    if group in ('wood_fence','nether_fence'):
        return group==family(effective(material)[0])
    if group=='pane':
        return False
    return common_rail_attachment(host,side)


@lru_cache(maxsize=4096)
def common_rail_attachment(host,side):
    """Known gate and ordinary block faces shared by walls and fences."""
    name,props = effective(host)
    short = name.removeprefix('minecraft:')
    if short.endswith('_fence_gate'):
        return (props['facing'] in ('north','south')) != (side in ('north','south'))
    if short.endswith('_leaves'):
        return False
    if short in ('glass','tinted_glass') or short.endswith('_stained_glass'):
        return True
    return pane_attachment(host,side)


def _audit_connector_updates(before,after,changes,explicit,resolve,visible,*,family_matters=False):
    changed = {pos for pos in changes if before.get(pos) != after.get(pos)}
    active = changed | {tuple(a+b for a,b in zip(pos,delta)) for pos in changed for delta in DIRECTIONS.values()}
    findings, omitted, tested, unknown = [], False, 0, 0
    for pos in sorted(active):
        value = after.get(pos)
        authored = explicit(value)
        if authored is None:
            continue
        old_value = before.get(pos)
        prior = explicit(old_value)
        if prior and family_matters and family(old_value.partition('[')[0])!=family(value.partition('[')[0]):
            prior = None
        for (side, delta), saved, previous in zip(DIRECTIONS.items(), authored, prior or (None,)*4):
            neighbour = tuple(a+b for a,b in zip(pos,delta))
            if previous == saved and neighbour not in changed:
                continue
            readable = visible is None or (visible(pos) and (not after.in_bounds(neighbour) or visible(neighbour)))
            host = after.get(neighbour)
            resolved = resolve(host,value,side)
            if resolved is None:
                unknown += int(readable)
                continue
            tested += int(readable)
            if resolved == saved:
                continue
            if previous == saved and resolve(before.get(neighbour),old_value,side)==resolved:
                continue
            if not readable:
                omitted = True
                continue
            name, props = effective(value)
            props[side] = str(resolved).lower()
            findings.append(dict(position=list(pos), owner=changes.get(pos), direction=side,
                                 neighbour=list(neighbour), neighbour_owner=changes.get(neighbour),
                                 neighbour_state=host, saved_connection=saved, resolved_connection=resolved,
                                 suggested_state=normalize(dict(Name=name, Properties=props))))
            if len(findings)==16:
                return None, dict(findings=findings, outside_read_scope=omitted)
    if findings or omitted:
        return None, dict(findings=findings, outside_read_scope=omitted)
    if tested or unknown:
        return dict(checked_sides=tested, unverified_sides=unknown,
                    scope='affected_neighbourhoods' if visible is None else 'granted_neighbourhoods'), None
    return None, None


def audit_pane_updates(before,after,changes,*,visible=None):
    """Replay sides of explicit panes and bars affected by edits."""
    return _audit_connector_updates(before,after,changes,explicit_dry_pane,
                                    lambda host,material,side: pane_attachment(host,side),visible)


def audit_fence_updates(before,after,changes,*,visible=None):
    """Replay fence arms affected by host changes or a fence-family change."""
    return _audit_connector_updates(before,after,changes,explicit_dry_fence,fence_attachment,visible,
                                    family_matters=True)


def _enforce_updates(before,after,changes,read_boxes,audit,code,message):
    from nbt_agent import protocol
    from nbt_composition.object_scene import inside

    visible = None if read_boxes is None else lambda pos: any(inside(pos, box) for box in read_boxes)
    proof, failure = audit(before,after,changes,visible=visible)
    if failure:
        protocol.error(code,message,details=failure)
    return proof


def enforce_pane_updates(before,after,changes,*,read_boxes=None):
    return _enforce_updates(before,after,changes,read_boxes,audit_pane_updates,
                            'PANE_UPDATE_DRIFT','横向邻块更新会改变玻璃板或铁栏连接')


def enforce_fence_updates(before,after,changes,*,read_boxes=None):
    return _enforce_updates(before,after,changes,read_boxes,audit_fence_updates,
                            'FENCE_UPDATE_DRIFT','横向邻块更新会改变围栏接臂')


def resolve_connections(model, wall_positions=()):
    """Fill missing connector fields only; explicit fields are retained as authored.

    Ambiguous neighbours require an explicit field or a game-backed extension.
    Plan all writes first so a failed resolution leaves source and wall mask intact.
    Run before sealing, after geometry; never independently on already-cut pieces.
    """
    if model.stage != 'design':
        raise ValueError('Resolve on the complete design before sealing/freezing')
    walls = set(map(tuple, wall_positions))
    changes, unresolved = [], []
    for p, value in sorted(model.blocks.items()):
        name, effective_props = effective(value)
        group = family(name)
        if group is None:
            continue
        _, _, tail = normalize(value).partition('[')
        authored = dict(item.split('=') for item in tail.rstrip(']').split(',') if item)
        props = dict(authored)
        for direction, delta in DIRECTIONS.items():
            if direction in authored:
                continue
            q = tuple(p[i] + delta[i] for i in range(3))
            other, _ = effective(model.get(q))
            other_group = family(other)
            short = other.removeprefix('minecraft:')
            if short in FULL_FACES or other_group == group:
                connected = True
            elif other_group is not None or short in ('air', 'cave_air', 'void_air', 'water', 'lava'):
                connected = False
            else:
                unresolved.append(dict(position=list(p), direction=direction, neighbour=other))
                continue
            props[direction] = str(connected).lower()
        props.setdefault('waterlogged', effective_props['waterlogged'])
        after = normalize(dict(Name=name, Properties=props))
        if after != value:
            changes.append(dict(position=list(p), before=value, after=after))
    if unresolved:
        raise ValueError('Unsupported neighbour connections; explicitly author these fields: ' + str(unresolved[:20]))
    for change in changes:
        model.put(change['position'], change['after'])
    # If WallMask is active, mark these same-owner state-only writes again.
    return dict(changed_blocks=len(changes), changes=changes,
                wall_positions=sorted(walls), explicit_fields_preserved=True,
                scope='missing horizontal pane/bar/fence fields; no stairs, walls, gates, fluids or runtime updates')
