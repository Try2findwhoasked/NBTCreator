"""Compile supported service counters with distinct visitor and staff faces."""
from nbt_collision import collision_cells
from nbt_composition.working_model import point
from nbt_model import state
from nbt_registry import effective


FACES = {'north': (0, -1), 'south': (0, 1), 'west': (-1, 0), 'east': (1, 0)}
OPPOSITE = {'north': 'south', 'south': 'north', 'west': 'east', 'east': 'west'}
DEFAULT_MATERIALS = dict(post='stripped_dark_oak_log[axis=y]', base='spruce_planks',
                         worktop='dark_oak_slab', recess='spruce_stairs',
                         insert='chiseled_bookshelf')


def _box(points):
    return [list(map(min, zip(*points))), list(map(max, zip(*points)))]


def _face_insert(value, face):
    name, properties = effective(value)
    if properties.get('facing') in FACES:
        return state(dict(Name=name, Properties=dict(properties, facing=face)))
    return value



def _rear_case(spec, start, direction, along, face, return_length, palette):
    roles = ('archive', 'returns', 'register', 'catalog')
    if not isinstance(spec, dict) or spec.keys() != {'offset', 'bays'}:
        raise ValueError('Counter rear_case requires offset and bays')
    offset, bays = spec['offset'], spec['bays']
    if (type(offset) is not int or not return_length+2 <= offset <= 16 or
            not isinstance(bays, list) or not 2 <= len(bays) <= 16 or
            any(not isinstance(role,str) or role not in roles for role in bays)):
        raise ValueError('Counter rear case needs a clear staff aisle and supported bay roles')
    blocks, installed = [], []
    x0, y, z0 = start
    vx, vz = direction
    for i, role in enumerate(bays):
        x, z = x0-offset*vx+i*along[0], z0-offset*vz+i*along[1]
        if role == 'archive':
            stack = [palette['post'], 'bookshelf', palette['worktop']]
        elif role == 'returns':
            stack = [f'barrel[facing={face},open=false]', palette['worktop']]
        elif role == 'catalog':
            stack = [f'chiseled_bookshelf[facing={face}]', 'spruce_slab[type=bottom]']
        else:
            stack = [palette['base'], f'lectern[facing={face},has_book=false,powered=false]']
        blocks.extend(([x,y+j,z],state(value)) for j,value in enumerate(stack))
        bay = dict(role=role, footing=[x,y-1,z], base=[x,y,z])
        if role != 'archive':
            bay['fixture'] = [x,y+int(role == 'register'),z]
        if role == 'register':
            bay['clearance'] = [x,y+2,z]
        installed.append(bay)
    return blocks, dict(face=face, offset=offset, bays=installed)


def counter_rear_reads(effect):
    return [bay[key] for bay in effect.get('rear_case', {}).get('bays', ())
            for key in ('footing', 'clearance') if key in bay]


def verify_counter_rear(model, effect):
    rear = effect.get('rear_case')
    if not rear:
        return {}, None
    for bay in rear['bays']:
        support = [bay['footing']]
        if 'clearance' in bay:
            support.append(bay['base'])
            above = bay['clearance']
            occupied, reason = collision_cells(model.get(tuple(above)))
            if reason or any(y == 0 for _,y,_ in occupied):
                return None, dict(code='COUNTER_REGISTER_TOP_BLOCKED', position=above)
        for pos in support:
            occupied, reason = collision_cells(model.get(tuple(pos)))
            if reason or sum(y == 1 for _,y,_ in occupied) != 4:
                return None, dict(code='COUNTER_REAR_UNBACKED', position=pos)
    return dict(rear_case=rear), None


def compile_counter_run(spec):
    required = {'start', 'end', 'visitor_face'}
    optional = {'profile', 'return_length', 'return_end', 'low_span', 'raised_end', 'materials', 'rear_case'}
    if not isinstance(spec, dict) or not required <= spec.keys() <= required | optional:
        raise ValueError('Invalid counter_run fields')
    start, end = point(spec['start']), point(spec['end'])
    x0, y, z0 = start
    dx, dy, dz = (b - a for a, b in zip(start, end))
    face = spec['visitor_face']
    if not isinstance(face, str) or face not in FACES:
        raise ValueError('Counter visitor_face must be horizontal')
    vx, vz = FACES[face]
    span = abs(dx) + abs(dz) + 1
    if dy or (dx and dz) or dx * vx + dz * vz or not 3 <= span <= 24:
        raise ValueError('Counter endpoints need a level run of 3 to 24 cells perpendicular to visitor_face')
    profile = spec.get('profile', 'recessed')
    return_length, return_end = spec.get('return_length', 0), spec.get('return_end', 'end')
    raised_end = spec.get('raised_end')
    if (profile not in ('recessed', 'panelled') or type(return_length) is not int or not 0 <= return_length <= 6
            or return_end not in ('start', 'end') or raised_end not in (None, 'start', 'end')):
        raise ValueError('Invalid counter profile, return, or raised end')
    low = spec.get('low_span')
    if 'low_span' in spec and (not isinstance(low, list) or len(low) != 2 or
            any(type(value) is not int for value in low) or not 1 <= low[0] <= low[1] < span - 1):
        raise ValueError('Counter low_span needs inclusive offsets between the end posts')

    materials = spec.get('materials', {})
    if not isinstance(materials, dict) or materials.keys() - DEFAULT_MATERIALS.keys():
        raise ValueError('Invalid counter materials')
    palette = {key: state(value) for key, value in (DEFAULT_MATERIALS | materials).items()}
    for name in ('post', 'base', 'insert'):
        occupied, reason = collision_cells(palette[name])
        if reason or len(occupied) != 8:
            raise ValueError('Counter posts, case and inserts require exact full-block shapes')
    occupied, reason = collision_cells(palette['worktop'])
    if reason or set(occupied) != {(x, 0, z) for x in (0, 1) for z in (0, 1)}:
        raise ValueError('Counter worktop requires a lower slab')
    recess, props = effective(palette['recess'])
    if not recess.endswith('_stairs'):
        raise ValueError('Counter recess material must be stairs')
    staff = OPPOSITE[face]
    recessed = state(dict(Name=recess, Properties=dict(props, facing=staff,
                             half='top', shape='straight', waterlogged='false')))
    visitor_insert = _face_insert(palette['insert'], face)

    horizontal = (dx // (span - 1), dz // (span - 1))
    ends = {'start': 0, 'end': span - 1}
    blocks, worktops, lowered = [], [], []
    for offset in range(span):
        x, z = x0 + offset * horizontal[0], z0 + offset * horizontal[1]
        pos = [x, y, z]
        if low and low[0] <= offset <= low[1]:
            blocks.append([pos, palette['base']])
            lowered.append(pos)
            continue
        at_end = offset in ends.values()
        base = palette['post'] if at_end else palette['base']
        if not at_end and profile == 'recessed':
            base = visitor_insert if offset == span // 2 else recessed
        cap = palette['post'] if offset == ends.get(raised_end) else palette['worktop']
        blocks.extend(([pos, base], [[x, y + 1, z], cap]))
        if cap == palette['worktop']:
            worktops.append([x, y + 1, z])

    corner = start if return_end == 'start' else end
    inward = horizontal if return_end == 'start' else tuple(-step for step in horizontal)
    return_face = next(name for name, direction in FACES.items() if direction == inward)
    storage = None
    for depth in range(1, return_length + 1):
        x, z = corner[0] - depth * vx, corner[2] - depth * vz
        base = palette['post'] if depth == return_length else palette['base']
        if profile == 'recessed' and depth == 1 and return_length >= 2:
            base = _face_insert(palette['insert'], return_face)
            storage = dict(position=[x, y, z], face=return_face)
        blocks.extend(([[x, y, z], base], [[x, y + 1, z], palette['worktop']]))
    result = dict(blocks=blocks, profile=profile, visitor_face=face, staff_face=staff, span=span,
                  return_length=return_length, front_worktops=worktops,
                  low_face_box=_box(lowered) if lowered else None, return_storage=storage)
    if 'rear_case' in spec:
        rear, result['rear_case'] = _rear_case(spec['rear_case'], start, (vx,vz), horizontal, face, return_length, palette)
        blocks.extend(rear)
    return result
