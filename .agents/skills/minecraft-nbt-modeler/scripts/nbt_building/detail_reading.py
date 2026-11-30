"""Compile a supported reading desk and the bench that serves it."""
from nbt_collision import FACING, collision_cells
from nbt_composition.working_model import point
from nbt_model import state
from nbt_registry import effective


DEFAULT_MATERIALS = dict(post='stripped_dark_oak_log[axis=y]', tabletop='spruce_slab',
                         edge='dark_oak_slab', brace='spruce_stairs', seat='spruce_stairs',
                         arm='dark_oak_stairs')


def _stair(value, facing, half):
    name, properties = effective(value)
    if not name.endswith('_stairs'):
        raise ValueError('Reading bay braces, seats and arms require stair materials')
    return state(dict(Name=name, Properties=dict(properties, facing=facing, half=half,
                                                  shape='straight', waterlogged='false')))


def compile_reading_bay(spec):
    required = {'start', 'end', 'seat_side'}
    optional = {'seat_gap', 'lamp_end', 'lectern_end', 'materials'}
    if not isinstance(spec, dict) or not required <= spec.keys() <= required | optional:
        raise ValueError('Invalid reading_bay fields')
    start, end = point(spec['start']), point(spec['end'])
    x0, y, z0 = start
    dx, dy, dz = (b - a for a, b in zip(start, end))
    side = spec['seat_side']
    if not isinstance(side, str) or side not in FACING:
        raise ValueError('Reading bay seat_side must be horizontal')
    sx, sz = FACING[side]
    span = abs(dx) + abs(dz) + 1
    if dy or (dx and dz) or dx*sx + dz*sz or not 3 <= span <= 7:
        raise ValueError('Reading bay desk needs a level run of 3 to 7 cells perpendicular to seat_side')
    gap, lamp_end = spec.get('seat_gap', 1), spec.get('lamp_end')
    if type(gap) is not int or not 1 <= gap <= 3 or lamp_end not in (None, 'start', 'end'):
        raise ValueError('Reading bay needs a seat gap of 1 to 3 cells and an optional lamp end')
    lectern_end = spec.get('lectern_end')
    if ('lectern_end' in spec and lectern_end not in ('start', 'end')) or (
            lectern_end and lectern_end == lamp_end):
        raise ValueError('Reading bay lectern needs a distinct desk end')
    materials = spec.get('materials', {})
    if not isinstance(materials, dict) or materials.keys() - DEFAULT_MATERIALS.keys():
        raise ValueError('Invalid reading bay materials')
    palette = {key: state(value) for key, value in (DEFAULT_MATERIALS | materials).items()}
    occupied, reason = collision_cells(palette['post'])
    if reason or len(occupied) != 8:
        raise ValueError('Reading bay centre support requires a full block')
    for role in ('tabletop', 'edge'):
        cells, reason = collision_cells(palette[role])
        if reason or set(cells) != {(x, 0, z) for x in (0, 1) for z in (0, 1)}:
            raise ValueError('Reading bay tabletop and edges require lower slabs')
    tx, tz = dx // (span - 1), dz // (span - 1)
    along = next(face for face, direction in FACING.items() if direction == (tx, tz))
    against = next(face for face, direction in FACING.items() if direction == (-tx, -tz))
    toward_desk = next(face for face, direction in FACING.items() if direction == (-sx, -sz))
    seat = _stair(palette['seat'], side, 'bottom')
    end_faces = {0: along, span - 1: against}
    lamp_index = {'start': 0, 'end': span - 1}.get(lamp_end)
    lectern_index = {'start': 0, 'end': span - 1}.get(lectern_end)
    lectern = None
    blocks, footwell, passage, seats = [], [], [], []
    for index in range(span):
        x, z = x0 + index*tx, z0 + index*tz
        inward = end_faces.get(index)
        if inward:
            blocks.append([[x, y, z], _stair(palette['brace'], inward, 'top')])
        elif span >= 6 and index == span // 2:
            blocks.append([[x, y, z], palette['post']])
        else:
            footwell.append([x, y, z])
        top = palette['edge'] if inward else palette['tabletop']
        if index == lamp_index:
            top = _stair(palette['arm'], inward, 'top')
        if index == lectern_index:
            position = [x, y + 1, z]
            top = state(f'lectern[facing={side},has_book=false,powered=false]')
            lectern = dict(position=position, support=[x,y,z], above=[x,y+2,z], face=side, state=top)
        blocks.append([[x, y + 1, z], top])
        bench = [x + sx*(gap + 1), y, z + sz*(gap + 1)]
        blocks.append([bench, _stair(palette['arm'], inward, 'top') if inward else seat])
        if not inward:
            seats.append(bench)
        passage.extend([x + sx*depth, y + height, z + sz*depth]
                       for depth in range(1, gap + 1) for height in (0, 1))
    bay = dict(blocks=blocks, span=span, seat_side=side, seat_face=toward_desk, seat_gap=gap,
               footwell=footwell, passage=passage, seats=seats)
    if lectern:
        bay['lectern'] = lectern
    return bay


def reading_clearance_points(bay):
    points = bay['footwell'] + bay['passage']
    if 'lectern' in bay:
        points += [bay['lectern']['above']]
    return points


def verify_reading_clearance(model, bay):
    for area in ('footwell', 'passage'):
        for position in bay[area]:
            value = model.get(tuple(position))
            occupied, reason = collision_cells(value)
            if occupied or reason:
                return None, dict(code='READING_CLEARANCE_BLOCKED', area=area, position=position, state=value)
    proof = dict(footwell_cells=len(bay['footwell']), passage_cells=len(bay['passage']))
    if lectern := bay.get('lectern'):
        base = tuple(lectern['support'])
        occupied, reason = collision_cells(model.get(base))
        if reason or sum(y == 1 for _,y,_ in occupied) != 4:
            return None, dict(code='READING_LECTERN_UNBACKED', position=list(base))
        above = tuple(lectern['above'])
        value = model.get(above)
        occupied, reason = collision_cells(value)
        if reason or any(y == 0 for _,y,_ in occupied):
            return None, dict(code='READING_LECTERN_TOP_BLOCKED', position=list(above), state=value)
        proof['lectern'] = dict(position=lectern['position'], face=lectern['face'], support_half_faces=4)
    return proof, None
