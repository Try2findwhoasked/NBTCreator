"""Replay the known Java 1.20.1 stone-wall neighbour changes."""
from functools import lru_cache

from nbt_agent import protocol
from nbt_building.detail_occupancy import _boxes, above
from nbt_building.fixture_support import _covers
from nbt_collision import is_stone_wall as _is_wall
from nbt_composition.object_scene import inside
from nbt_connections import DIRECTIONS, common_rail_attachment, family
from nbt_registry import effective, normalize


FIELDS = (*DIRECTIONS,'up')
LO,HI = 7/16,9/16
POST_MASK = (LO,LO,HI,HI)
ARM_MASKS = dict(north=(LO,0,HI,HI),east=(LO,LO,1,HI),south=(LO,LO,HI,1),west=(0,LO,HI,HI))


def _short(value):
    return value.partition('[')[0].removeprefix('minecraft:')


@lru_cache(maxsize=4096)
def _explicit_wall(value):
    if not _is_wall(value):
        return None
    raw = value.partition('[')[2].rstrip(']')
    if not set(FIELDS) <= {pair.split('=',1)[0] for pair in raw.split(',')}:
        return None
    _,props = effective(value)
    return tuple(props[field] for field in FIELDS) if props['waterlogged']=='false' else None


@lru_cache(maxsize=4096)
def _connects(host,side):
    group = family(host.partition('[')[0])
    if _is_wall(host) or group=='pane':
        return True
    if group in ('wood_fence','nether_fence'):
        return False
    return common_rail_attachment(host,side)


@lru_cache(maxsize=4096)
def _ceiling(value):
    short = _short(value)
    override = (short in ('torch','soul_torch','redstone_torch','tripwire')
                or (short.endswith(('_pressure_plate','_sign','_banner'))
                    and not short.endswith('_hanging_sign')))
    if override:
        return (),True,False
    shape = _boxes(value)
    if shape is None:
        return None
    bottom = tuple((x0,z0,x1,z1) for x0,y0,z0,x1,_,z1 in shape if y0==0)
    post = _is_wall(value) and effective(value)[1]['up']=='true'
    return bottom,False,post


def _neighbors(pos):
    return {side:tuple(a+b for a,b in zip(pos,offset,strict=True)) for side,offset in DIRECTIONS.items()}


def _expected(model,saved,neighbors,changed_sides,ceiling_position,*,get=None):
    get = model.get if get is None else get
    connected = {side:saved[i]!='none' for i,side in enumerate(DIRECTIONS)}
    for side in changed_sides:
        attached = _connects(get(neighbors[side]),side)
        if attached is None:
            return None
        connected[side] = attached
    if not any(connected.values()):
        return dict.fromkeys(DIRECTIONS,'none')|{'up':'true'}
    ceiling = _ceiling(get(ceiling_position))
    if ceiling is None:
        return None
    bottom,override,post_above = ceiling
    arms = {side:('tall' if _covers(bottom,ARM_MASKS[side]) else 'low') if attached else 'none'
            for side,attached in connected.items()}
    pairs = (('north','south'),('east','west'))
    asymmetric = any(connected[a]!=connected[b] for a,b in pairs)
    tall_line = any(arms[a]==arms[b]=='tall' for a,b in pairs)
    post = post_above or asymmetric or (not tall_line and (override or _covers(bottom,POST_MASK)))
    return dict(arms,up=str(post).lower())


def resolve_generated_wall(model, pos):
    """Fill known connections for a newly generated wall against the host geometry."""
    value = model.get(pos)
    saved = _explicit_wall(value)
    if saved is None:
        return value
    expected = _expected(model, saved, _neighbors(pos), DIRECTIONS, above(pos))
    if expected is None:
        return value
    name, props = effective(value)
    return normalize(dict(Name=name, Properties=dict(props, **expected)))


def audit_wall_updates(before,after,changes,*,visible=None,require_proof=()):
    changed = {pos for pos in changes if before.get(pos)!=after.get(pos)}
    active = changed|{q for p in changed for q in _neighbors(p).values()}
    active |= {(x,y-1,z) for x,y,z in changed if y>0}
    required = set(require_proof)
    active |= required
    findings,omitted,checked,unknown = [],False,0,[]
    required_unknown = []
    required_outside_read = False
    for pos in sorted(active):
        authored = _explicit_wall(after.get(pos))
        if authored is None:
            if pos in required:
                required_unknown.append(list(pos))
            continue
        prior = _explicit_wall(before.get(pos))
        neighbors = _neighbors(pos)
        ceiling = above(pos)
        sides = tuple(side for side,q in neighbors.items() if pos in required or prior!=authored or q in changed)
        context = [pos,ceiling,*(neighbors[side] for side in sides)]
        readable = visible is None or all(not after.in_bounds(q) or visible(q) for q in context)
        if pos in required and not readable:
            required_outside_read = True
            continue
        expected = _expected(after,authored,neighbors,sides,ceiling)
        if expected is None:
            if readable:
                unknown.append(list(pos))
            if pos in required:
                required_unknown.append(list(pos))
            continue
        checked += int(readable)
        updates = {key:expected[key] for key,current in zip(FIELDS,authored,strict=True) if current!=expected[key]}
        if updates and prior is not None and pos not in required:
            old = _expected(before,prior,neighbors,sides,ceiling)
            if old is not None:
                updates = {name:target for name,target in updates.items()
                           if prior[FIELDS.index(name)]!=authored[FIELDS.index(name)] or old[name]!=target}
        if not updates:
            continue
        if not readable:
            omitted = True
            continue
        name,props = effective(after.get(pos))
        findings.append(dict(position=list(pos),owner=changes.get(pos),
                             saved={field:props[field] for field in updates},resolved=updates,
                             neighbours=[dict(position=list(q),owner=changes[q]) for q in context[1:] if q in changed],
                             suggested_state=normalize(dict(Name=name,Properties=dict(props,**updates)))))
        if len(findings)==16:
            break
    if findings or omitted:
        return None,dict(findings=findings,outside_read_scope=omitted)
    if required_unknown or required_outside_read:
        return None,dict(unverified_required_walls=required_unknown[:16],outside_read_scope=required_outside_read)
    if checked or unknown:
        return dict(checked_walls=checked,unverified_walls=len(unknown),unverified_examples=unknown[:8]),None
    return None,None


def enforce_wall_updates(before,after,changes,*,read_boxes=None,require_proof=()):
    visible = None if read_boxes is None else lambda pos:any(inside(pos,box) for box in read_boxes)
    proof,failure = audit_wall_updates(before,after,changes,visible=visible,require_proof=require_proof)
    if failure:
        if 'unverified_required_walls' in failure:
            protocol.error('WALL_UPDATE_UNVERIFIED','无法确认修形石墙在邻块更新后保持形状',details=failure)
        protocol.error('WALL_UPDATE_DRIFT','相邻方块更新会改变石墙的墙柱或接臂',details=failure)
    return proof
