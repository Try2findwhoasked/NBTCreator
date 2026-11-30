"""Parametric roof skins, including curved hip profiles and lifted eave corners."""
import math
from nbt_model import AIR_NAMES,state
from nbt_geometry.placement import finish_plan


def roof_bounds(op):
    lo, hi = op['lo'], op['hi']
    (x0, z0), (x1, z1) = op.get('footprint', [[lo[0], lo[2]], [hi[0], hi[2]]])
    eaves = op.get('eaves', 0)
    return x0-eaves, z0-eaves, x1+eaves, z1+eaves


def _half_gable_profile(span, rise, base_y):
    """Fit a mirrored linear section using the upper faces of real slabs and stairs."""
    width = span - 1
    if not 0 < rise <= width / 2 or not (rise * 2).is_integer():
        raise ValueError('Half-step gable rise must be in half blocks and fit the span')
    rise = int(rise * 2)
    peak = 1 + rise
    bevel_preference = 2 * width**2
    # Each state is the inner half's elevation, with the lowest-error way of
    # arriving there. Use integer errors so matching profiles break ties stably.
    stages = []
    states = {0: (0, 0, 0)}
    for column in range((span + 1) // 2):
        offset = 2 * column
        center = offset == width
        next_states = {}
        for previous, (cost, _, _) in states.items():
            for low in (previous, previous + 1):
                if not 1 <= low <= peak:
                    continue
                # The lower half of a bottom stair starts at an odd elevation.
                # The center column of an odd span must be flat for symmetry.
                for high in (low, low + 1) if low % 2 and not center and low < peak else (low,):
                    left = (low - 1) * width - offset * rise
                    right = (high - 1) * width - min(offset + 1, width) * rise
                    # A real stair bevel is worth a small fitting error. This
                    # avoids replacing every incline with flat, wider courses.
                    bevel = bevel_preference if high > low else 0
                    candidate = (cost + 4 * (left**2 + right**2) - bevel, low, previous)
                    if high not in next_states or candidate < next_states[high]:
                        next_states[high] = candidate
        states = next_states
        stages.append(states)
    if peak not in states:
        raise ValueError('Half-step gable cannot reach the requested ridge within this span')
    left = []
    high = peak
    for stage in reversed(stages):
        _, low, previous = stage[high]
        left.append((2 * base_y + low, 2 * base_y + high))
        high = previous
    left.reverse()
    return left + [(high, low) for low, high in reversed(left[:span // 2])]


def _roof_materials(op):
    from nbt_registry import effective
    from nbt_collision import FULL_CUBES, collision_cells

    cube = state(op.get('state', 'stone_bricks'))
    slab = state(op.get('slab_state', 'stone_brick_slab[type=bottom,waterlogged=false]'))
    if effective(cube)[0].removeprefix('minecraft:') not in FULL_CUBES:
        raise ValueError('Roof base material must have full-cube collision')
    cells, reason = collision_cells(slab)
    if reason or set(cells) != {(x, 0, z) for x in (0, 1) for z in (0, 1)}:
        raise ValueError('Roof slab must be a supported bottom slab')
    stair = effective(state(op.get('stair_state', 'stone_brick_stairs')))
    if not stair[0].endswith('_stairs'):
        raise ValueError('Roof stair material must be stairs')
    return cube, slab, stair


def _roof_palette(material, directions, half='bottom'):
    from nbt_registry import effective

    cube, slab, (stair, props) = material
    slopes = tuple(state(dict(Name=stair, Properties=dict(props, facing=facing,
                         half=half, shape='straight', waterlogged='false'))) for facing in directions)
    if half == 'top':
        name, props = effective(slab)
        slab = state(dict(Name=name, Properties=dict(props, type='top', waterlogged='false')))
    return cube, slab, *slopes


def _lining_state(a, b, depth, palette):
    low = min(a, b) - depth
    cube, slab, forward, reverse = palette
    # A top stair's lowest half sits on its facing side. Point it
    # downslope to translate the exterior section down by a fixed depth.
    if a != b:
        return low // 2, reverse if a < b else forward
    return low // 2, slab if low % 2 else cube


def hip_slab_bevels(model, surface, slab_state, stair_state):
    """Bevel lower-slab courses against the next higher half-block course.

    Surface maps each roof column to the Y of its top block. The complete
    footprint supplies cardinal and diagonal context at hips and valleys.
    Existing lower halves and all backing are preserved. Every accepted stair
    must keep its resolved profile under a horizontal neighbour update.
    """
    from nbt_building.stair_states import CARDINAL
    from nbt_collision import collision_cells
    from nbt_registry import effective

    slab = state(slab_state)
    slab_signature = effective(slab)
    bottom = {(x, 0, z) for x in (0, 1) for z in (0, 1)}
    slab_cells, reason = collision_cells(slab)
    stair_name, properties = effective(state(stair_state))
    if reason or set(slab_cells) != bottom or not stair_name.endswith('_stairs'):
        raise ValueError('Hip bevels require a lower slab and a stair material')
    tiles = {}
    for facing in CARDINAL:
        for shape in ('straight', 'outer_left', 'outer_right', 'inner_left', 'inner_right'):
            value = state(dict(Name=stair_name, Properties=dict(properties, facing=facing,
                                 half='bottom', shape=shape, waterlogged='false')))
            cells, reason = collision_cells(value)
            if reason or not bottom <= set(cells):
                raise ValueError('Hip bevels require an exact bottom stair shape')
            tiles[facing, shape] = value, frozenset((x, z) for x, y, z in cells if y)

    tops, heights = {}, {}
    for (x, z), y in surface.items():
        pos = (x, y, z)
        cells, reason = collision_cells(model.get(pos))
        if reason or not cells or not model.in_bounds(pos):
            raise ValueError(f'Hip roof surface lacks exact geometry at {pos}')
        tops[x, z] = {(sx, sz): 2*y + sy + 1 for sx, sy, sz in sorted(cells, key=lambda cell: cell[1])}
        heights[x, z] = max(tops[x, z].values())

    targets = {}
    for (x, z), y in surface.items():
        pos = (x, y, z)
        if effective(model.get(pos)) != slab_signature:
            continue
        level = heights[x, z]
        raised, safe = set(), set()
        for sx in (0, 1):
            for sz in (0, 1):
                nx, nz = x + 2*sx - 1, z + 2*sz - 1
                adjacent = heights.get((nx, z), level), heights.get((x, nz), level)
                # At a valley, a higher course on one axis can sit across a
                # lower edge on the other. Do not create a full-block riser.
                if (tops.get((nx, z), {}).get((1-sx, sz), level) >= level and
                        tops.get((x, nz), {}).get((sx, 1-sz), level) >= level):
                    safe.add((sx, sz))
                    if level + 1 in (*adjacent, heights.get((nx, nz))):
                        raised.add((sx, sz))
        if 0 < len(raised) < 4:
            targets[pos] = raised, safe
    return _fit_hip_caps(model, targets, tiles)


def _fit_hip_caps(model, targets, tiles):
    from nbt_building.stair_states import CARDINAL, neighbours, stair_direction, stair_shape

    adjacency = {p: neighbours(p) for p in targets}
    halo = {q for sides in adjacency.values() for q in sides.values() if q not in targets}
    fixed = {p: direction for p in halo if (direction := stair_direction(model.get(p))) is not None}
    adjacency.update({p: neighbours(p) for p in fixed})
    original = {q: stair_direction(model.get(q)) for sides in adjacency.values() for q in sides.values()}
    original.update(fixed)
    facing_at = {p: next((facing for (facing, _), (_, upper) in tiles.items() if upper == wanted), None)
                 for p, (wanted, _) in targets.items()}

    def joined(p, direction, assignments):
        return stair_shape(direction, {side: ((assignments[q], 'bottom') if assignments[q] else None)
                          if q in assignments else original[q] for side, q in adjacency[p].items()})

    prior = {p: joined(p, direction, {}) for p, direction in fixed.items()}

    def tile(p):
        facing = facing_at[p]
        return tiles[facing, joined(p, (facing, 'bottom'), facing_at)] if facing else (None, frozenset())

    def cost(p):
        if p in fixed:
            return int(joined(p, fixed[p], facing_at) != prior[p]), 0, 0
        wanted, safe = targets[p]
        _, upper = tile(p)
        return int(not upper <= safe), len(upper ^ wanted), -len(upper & wanted)

    # A change of facing affects at most this cap and its four neighbours.
    # Only accept strict improvements, so ties and iteration order are stable.
    affected = {p: [p, *(q for q in adjacency[p].values() if q in adjacency)] for p in targets}
    while True:
        improved = False
        for p in sorted(targets):
            initial = best = facing_at[p]
            score = tuple(map(sum, zip(*(cost(q) for q in affected[p]))))
            for facing in (*CARDINAL, None):
                if facing == initial:
                    continue
                facing_at[p] = facing
                trial = tuple(map(sum, zip(*(cost(q) for q in affected[p]))))
                if trial < score:
                    best, score = facing, trial
            facing_at[p] = best
            improved |= best != initial
        if not improved:
            break

    # Locally tied arrangements can strand an unsafe junction. Drop the caps
    # at that junction and recheck their neighbours until every edge is safe.
    while bad := {p for p in adjacency if cost(p)[0]}:
        remove = (bad & targets.keys()) | {q for p in bad & fixed.keys() for q in adjacency[p].values() if q in targets}
        for p in remove:
            facing_at[p] = None
    return {p: tile(p)[0] for p, facing in facing_at.items() if facing}


def _half_gable_edits(op, bounds, materials, thickness):
    x0, z0, x1, z1 = bounds
    along_z = op.get('ridge_axis', 'z') == 'z'
    cross_min, cross_max, along_min, along_max = (x0, x1, z0, z1) if along_z else (z0, z1, x0, x1)
    span = cross_max - cross_min + 1
    section = _half_gable_profile(span, float(op.get('rise', 4)), op['lo'][1] + thickness - 1)
    verge = op.get('verge_materials', {})
    material_fields = ('state', 'slab_state', 'stair_state')
    if not isinstance(verge, dict) or verge.keys() - set(material_fields):
        raise ValueError('Invalid verge materials')
    edge_materials = _roof_materials({key: op[key] for key in material_fields if key in op} | verge) if verge else materials
    lining = None
    if 'lining_materials' in op:
        request = op['lining_materials']
        if not isinstance(request, dict) or request.keys() - set(material_fields):
            raise ValueError('Invalid lining materials')
        lining = _roof_materials(dict(state='spruce_planks', slab_state='spruce_slab',
                                     stair_state='spruce_stairs') | request)

    directions = ('east', 'west') if along_z else ('south', 'north')

    field = _roof_palette(materials, directions)
    edges = _roof_palette(edge_materials, directions) if verge else field
    lining_palette = _roof_palette(lining, directions, 'top') if lining else None
    depth = 2 * thickness - 1
    levels = [(max(pair) - 1) // 2 for pair in section]
    edits = {}
    for index, (a, b) in enumerate(section):
        y = levels[index]
        # Some half steps cross an integer Y boundary. The lower backing of the
        # higher column makes those tiles share a face and closes the seam.
        bottom = min(y - thickness + 1, *levels[max(0, index-1):index+2])
        if lining_palette:
            bottom, underside = _lining_state(a, b, depth, lining_palette)
        for along in range(along_min, along_max + 1):
            cube, slab, forward, reverse = edges if along in (along_min, along_max) else field
            if a != b:
                value = forward if a < b else reverse
            else:
                value = slab if a % 2 else cube
            cross = cross_min + index
            x, z = (cross, along) if along_z else (along, cross)
            edits[x, y, z] = value
            if lining_palette:
                edits[x, bottom, z] = underside
            for level in range(bottom + int(lining_palette is not None), y):
                edits[x, level, z] = cube
    profile = dict(eave_top=min(min(pair) for pair in section) / 2,
                   ridge_top=max(max(pair) for pair in section) / 2, maximum_step=0.5,
                   verge_materials_applied=bool(verge))
    if lining_palette:
        profile['lining'] = dict(eave_bottom=profile['eave_top'] - depth / 2,
                                 ridge_bottom=profile['ridge_top'] - depth / 2,
                                 vertical_thickness=depth / 2, maximum_step=0.5)
    return edits, profile


def roof_surface(op):
    """Top height at a plan cell, shared by the generator and design checks."""
    x0,z0,x1,z1=roof_bounds(op)
    if op.get('finish') == 'half_steps':
        along_z = op.get('ridge_axis', 'z') == 'z'
        span = (x1-x0 if along_z else z1-z0) + 1
        section = _half_gable_profile(span, float(op.get('rise', 4)), op['lo'][1] + op.get('thickness', 1) - 1)
        return lambda x, z: max(section[x-x0 if along_z else z-z0]) / 2 if x0 <= x <= x1 and z0 <= z <= z1 else None
    cx,cz=(x0+x1+1)/2,(z0+z1+1)/2;rx,rz=(x1-x0+1)/2,(z1-z0+1)/2
    kind=op.get('roof','gable');axis=op.get('ridge_axis','z');rise=op.get('rise',4)
    floor=op['lo'][1]+1;scale=2 if op.get('finish','slabs')=='slabs' else 1
    power=op.get('curve_power',2);lift=op.get('eave_lift',0);corner=op.get('corner_lift',0)
    bf,bh=op.get('break_fraction',.5),op.get('break_height',.75)
    def top(x,z):
        nx,nz=abs((x+.5-cx)/rx),abs((z+.5-cz)/rz)
        if kind=='curved_hip':
            nx,nz=abs((x+.5-cx)/(rx-.5)),abs((z+.5-cz)/(rz-.5))
            edge=max(nx,nz)
            height=floor+rise*(1-edge)**power+lift*edge**4+corner*(nx*nz)**4
        elif kind=='dome':
            distance=nx*nx+nz*nz
            if distance>1:return None
            height=floor+rise*math.sqrt(max(0,1-distance))
        else:
            t=1-(max(nx,nz) if kind=='hip' else nx if axis=='z' else nz)
            if kind=='gambrel':t=t/bf*bh if t<=bf else bh+(t-bf)/(1-bf)*(1-bh)
            height=floor+rise*t
        return math.ceil(height*scale)/scale
    return top


def roof_plan(model,op,protected=()):
    from nbt_tools import xyz
    lo,hi=xyz(op['lo'],True),xyz(op['hi'],True)
    footprint=op.get('footprint',[[lo[0],lo[2]],[hi[0],hi[2]]])
    if not isinstance(footprint,list) or len(footprint)!=2 or any(not isinstance(p,list) or len(p)!=2 or any(type(v) is not int for v in p) for p in footprint):raise ValueError('Roof footprint needs two integer XZ corners')
    eaves=op.get('eaves',0);thickness=op.get('thickness',1);rise=op.get('rise',4);axis=op.get('ridge_axis','z');kind=op.get('roof','gable');finish=op.get('finish','slabs')
    if type(eaves) is not int or not 0<=eaves<=8 or type(thickness) is not int or not 1<=thickness<=8 or type(rise) not in (int,float) or not math.isfinite(rise) or rise<=0:raise ValueError('Invalid roof eaves/thickness/rise')
    if axis not in ('x','z') or kind not in ('gable','hip','gambrel','dome','curved_hip') or finish not in ('blocks','slabs','stairs','half_steps'):raise ValueError('Invalid roof profile or finish')
    if finish == 'half_steps' and kind != 'gable':
        raise ValueError('Half-step finish requires a gable roof')
    if 'verge_materials' in op and finish != 'half_steps':
        raise ValueError('Verge materials require a half-step gable')
    if 'lining_materials' in op and (finish != 'half_steps' or thickness < 2):
        raise ValueError('Roof lining requires a half-step gable with thickness of at least 2')
    curve_power = op.get('curve_power', 2)
    eave_lift = op.get('eave_lift', 0)
    corner_lift = op.get('corner_lift', 0)
    for name, value, minimum, maximum in (
        ('curve_power', curve_power, 1, 4), ('eave_lift', eave_lift, 0, 8),
        ('corner_lift', corner_lift, 0, 8),
    ):
        if type(value) not in (int, float) or not math.isfinite(value) or not minimum <= value <= maximum:
            raise ValueError('Invalid curved roof parameter: ' + name)
    if kind != 'curved_hip' and any(key in op for key in ('curve_power', 'eave_lift', 'corner_lift')):
        raise ValueError('Curved eave parameters require curved_hip')
    x0,z0=footprint[0];x1,z1=footprint[1]
    if x0>=x1 or z0>=z1:raise ValueError('Roof footprint must have positive area')
    x0-=eaves;z0-=eaves;x1+=eaves;z1+=eaves
    if x0<lo[0] or z0<lo[2] or x1>hi[0] or z1>hi[2]:raise ValueError('Roof eaves exceed selection')
    materials = _roof_materials(op)
    bf=op.get('break_fraction',.5);bh=op.get('break_height',.75)
    if any(type(v) not in (int,float) or not math.isfinite(v) or not 0<v<1 for v in (bf,bh)):raise ValueError('Gambrel break parameters must be (0,1)')
    if finish == 'half_steps':
        edits, profile = _half_gable_edits(op, (x0, z0, x1, z1), materials, thickness)
        return _finish_roof(model, op, protected, lo, hi, edits, kind, finish, axis, profile=profile)
    cube, slab, (stair_name, stair_props) = materials
    cx,cz=(x0+x1+1)/2,(z0+z1+1)/2
    top_at=roof_surface(op)
    tops={(x,z):height for x in range(x0,x1+1) for z in range(z0,z1+1)
          if (height:=top_at(x,z)) is not None}
    edits={};directions=[('north',0,-1),('east',1,0),('south',0,1),('west',-1,0)]
    for (x,z),top in tops.items():
        y=math.ceil(top)-1;value=cube if top==int(top) else slab
        if finish=='stairs':
            higher=[i for i,(_,dx,dz) in enumerate(directions) if tops.get((x+dx,z+dz),top)>top]
            if kind=='hip' and not higher:
                dx=1 if x+.5<cx else -1;dz=1 if z+.5<cz else -1
                if tops.get((x+dx,z+dz),top)>top:
                    higher=[1 if dx>0 else 3,2 if dz>0 else 0]
            if len(higher)==1 or len(higher)==2 and (higher[0]-higher[1])%2:
                index=higher[0];shape='straight'
                if len(higher)==2:shape='outer_left' if higher[1]==(index-1)%4 else 'outer_right'
                value=state(dict(Name=stair_name,Properties=dict(stair_props,facing=directions[index][0],half='bottom',shape=shape,waterlogged='false')))
        edits[x,y,z]=value
        bottom = y - thickness + 1
        if kind == 'curved_hip':
            # Join adjacent roof columns at their real occupied Y. A thin
            # sampled shell can otherwise leave gaps on steep profile steps.
            adjacent = [tops[x+dx,z+dz] for _,dx,dz in directions if (x+dx,z+dz) in tops]
            bottom = min(bottom, math.ceil(min(adjacent))-1)
        for level in range(bottom,y):edits[x,level,z]=cube
    return _finish_roof(model, op, protected, lo, hi, edits, kind, finish, axis)


def _finish_roof(model, op, protected, lo, hi, edits, kind, finish, axis, **evidence):
    if any(any(not lo[i]<=p[i]<=hi[i] for i in range(3)) for p in edits):raise ValueError('Complete roof exceeds selection height')
    overwrite=op.get('overwrite',False)
    if type(overwrite) is not bool:raise ValueError('Roof overwrite must be boolean')
    if not overwrite and any(model.get(p) not in (v,*AIR_NAMES) for p,v in edits.items()):raise ValueError('Roof destination occupied')
    return finish_plan(model, op, edits, protected, eligible=len(edits), roof=kind, finish=finish,
                       ridge_axis_applied=axis if kind in ('gable', 'gambrel') else None,
                       runtime_verified=False, structural_support_verified=False, **evidence)
