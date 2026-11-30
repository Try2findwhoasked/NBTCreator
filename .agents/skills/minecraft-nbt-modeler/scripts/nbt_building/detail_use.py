"""Static operating faces and their approach routes on a complete detail candidate."""
from collections import defaultdict
from math import ceil, floor, isfinite, prod

from nbt_assembly import Volume
from nbt_building.intent import check_face_approach, trace_segment
from nbt_collision import PLAYER_HEIGHT, PLAYER_WIDTH, _Space, check_routes, clearance_radius
from nbt_composition.scene_interfaces import InterfaceError, compile_interfaces
from nbt_composition.working_model import point
from nbt_registry import effective


REQUIRED_FIELDS = {'id', 'part', 'box', 'face', 'feet', 'height', 'max_distance'}
STOP_FIELDS = REQUIRED_FIELDS | {'start', 'route_box', 'clearance_width', 'target_point'}
FIXTURE_FACES = {'minecraft:lectern', 'minecraft:barrel', 'minecraft:chiseled_bookshelf'}
MAX_ROUTE_POSES = 12000


def _contains(bounds, points):
    return all(all(lo <= p <= hi for p, lo, hi in zip(pos, *bounds)) for pos in points)


def _pose_cells(pos, radius):
    x, y, z = pos
    return [(floor(x-radius), ceil(y)-1, floor(z-radius)),
            (ceil(x+radius)-1, ceil(y+PLAYER_HEIGHT)-1, ceil(z+radius)-1)]


def _valid_number(value):
    return type(value) is int or type(value) is float and isfinite(value)


def _pose(value, size):
    if not isinstance(value, (list, tuple)) or len(value) != 3 or not all(
            _valid_number(number) and 0 <= number < limit for number, limit in zip(value, size)):
        raise ValueError('A detail use stop needs finite in-bounds XYZ feet and start')
    return tuple(value)


def use_stops(model, raw, nodes, grants, default_start):
    """Freeze the search's functional tests and their authorized room bounds."""
    if not isinstance(raw, list) or len(raw) > 16:
        raise ValueError('use_stops must contain at most 16 operating stops')
    if not raw:
        return []
    node_boxes = {row['id']: tuple(map(point, row['box'])) for row in nodes}
    grants = grants or [((0, 0, 0), tuple(n-1 for n in model.size))]
    stops, seen = [], set()
    for row in raw:
        if not isinstance(row, dict) or not REQUIRED_FIELDS <= row.keys() <= STOP_FIELDS:
            raise ValueError('Invalid detail use stop fields')
        identifier, part = row['id'], row['part']
        if not isinstance(identifier, str) or not identifier.strip() or len(identifier) > 64 or identifier in seen:
            raise ValueError('Detail use stop IDs must be unique, nonempty strings')
        if not isinstance(part, str) or part not in node_boxes or row['face'] not in ('north', 'south', 'west', 'east'):
            raise ValueError('A detail use stop needs a declared node and a vertical face')
        bounds = _box(row['box'])
        if not _contains(node_boxes[part], bounds):
            raise ValueError('Detail use face box exceeds the declared node')
        if 'target_point' in row:
            target = _pose(row['target_point'], model.size)
            if bounds[0] != bounds[1] or tuple(map(floor, target)) != bounds[0]:
                raise ValueError('A fixture use target must be inside the declared single-block box')
        feet, start = _pose(row['feet'], model.size), _pose(row.get('start', default_start), model.size)
        reach, height = row['max_distance'], row['height']
        if not _valid_number(reach) or reach <= 0 or not _valid_number(height) or not 0 <= height <= PLAYER_HEIGHT:
            raise ValueError('Detail use stops need a working height within the player envelope and a positive reach')
        radius = clearance_radius(row.get('clearance_width', PLAYER_WIDTH))
        covered = [*bounds, *_pose_cells(start, radius), *_pose_cells(feet, radius)]
        room = _box(row['route_box']) if 'route_box' in row else None
        if room:
            allowed = [room] if _contains(room, covered) and any(_contains(grant, room) for grant in grants) else []
        else:
            allowed = [grant for grant in grants if _contains(grant, covered)]
        if not allowed:
            raise ValueError('Detail use face and complete standing poses must share one read scope')
        room = max(allowed, key=lambda box: (prod(_size(box)), box))
        stops.append(dict(row, feet=feet, start=start, room=room, box=bounds))
        seen.add(identifier)
    return stops


def _box(value):
    if not isinstance(value, list) or len(value) != 2:
        raise ValueError('A detail use stop box needs two world-coordinate corners')
    bounds = tuple(map(point, value))
    if any(a > b for a, b in zip(*bounds)):
        raise ValueError('A detail use stop box has reversed corners')
    return bounds


def _size(bounds):
    return tuple(b-a+1 for a, b in zip(*bounds))


def _local(pos, origin):
    return tuple(value - base for value, base in zip(pos, origin))


def _fixture_use(scoped, values, row, feet, origin):
    position = row['box'][0]
    if position not in values:
        return dict(passed=False, reason='fixture_not_in_component')
    local = _local(position, origin)
    name, props = effective(scoped.get(local))
    if name not in FIXTURE_FACES:
        return dict(passed=False, reason='fixture_outline_unverified')
    if props['facing'] != row['face']:
        return dict(passed=False, reason='fixture_orientation_mismatch')
    eye = [feet[0], feet[1] + row['height'], feet[2]]
    aim = _local(row['target_point'], origin)
    hit = trace_segment(scoped, eye, aim, through_glass=False)
    if hit['uncertain']:
        return dict(passed=False, reason='fixture_ray_unverified')
    if hit['blocker'] is None:
        return dict(passed=False, reason='outside_working_face')
    if tuple(hit['blocker']) != local:
        blocker = [v + origin[i] for i,v in enumerate(hit['blocker'])]
        return dict(passed=False, reason='approach_obstructed', blocker=blocker, blocker_state=hit['blocker_state'])
    if hit['hit_face'] != row['face'] or hit['hit_distance'] <= 0:
        return dict(passed=False, reason='wrong_side')
    if hit['hit_distance'] > row['max_distance']:
        return dict(passed=False, reason='too_far')
    return dict(passed=True, distance=hit['hit_distance'], hit_face=hit['hit_face'], hit_block=list(position),
                hit_position=[v+origin[i] for i,v in enumerate(hit['hit_position'])],
                target_point=list(row['target_point']), scope='fixture_outline')


def _working_face(scoped, space, part_values, row, feet, origin):
    part, key = row['part'], row['id']
    lo, hi = (_local(pos, origin) for pos in row['box'])
    spec = dict(id=key, face=row['face'], lo=lo, hi=hi)
    values = {_local(pos, origin): value for pos,value in part_values.items()
              if _contains(row['room'], [pos]) and effective(value[0])[0] != 'minecraft:lectern'}
    try:
        face = compile_interfaces([spec], values, scoped.size, 0, [0, 0, 0], owner=part)[key]
    except InterfaceError as error:
        return dict(passed=False, reason='missing_or_unverified_interface', interface_code=error.code)
    result = check_face_approach(space, feet, face, row['height'], row['max_distance'])
    if not result['passed']:
        return dict(passed=False, reason=result['reason'])
    return dict(passed=True, distance=result['distance'],
                face_cell_half=[value+2*origin[i] for i,value in enumerate(result['face_cell_half'])])


def evaluate_use_stops(model, chosen, stops):
    rooms, spaces, paths = {}, {}, defaultdict(dict)
    records = []
    for row in stops:
        room = row['room']
        origin = room[0]
        if room not in rooms:
            scoped = Volume(_size(room))
            scoped.blocks = {_local(pos, origin): value for pos, value in model.blocks.items() if _contains(room, [pos])}
            rooms[room] = scoped
        scoped = rooms[room]
        width = row.get('clearance_width', PLAYER_WIDTH)
        if (room, width) not in spaces:
            spaces[room, width] = _Space(scoped, clearance_width=width)
        space = spaces[room, width]
        feet = _local(row['feet'], origin)
        part, key = row['part'], row['id']
        failed = dict(part=part, stop=key, variant=chosen[part]['id'], code='USE_FACE_FAILED')
        if width != PLAYER_WIDTH:
            failed['clearance_width'] = width
        if space.unknown:
            return [], dict(failed, code='USE_ROUTE_UNVERIFIED', reason='unsupported_collision_shape')
        if not space.standing(feet):
            return [], dict(failed, reason='invalid_standing_pose')
        values = chosen[part]['values']
        if 'target_point' in row:
            result = _fixture_use(scoped, values, row, feet, origin)
        else:
            result = _working_face(scoped, space, values, row, feet, origin)
        if not result.pop('passed'):
            return [], dict(failed, **result)
        paths[(room, row['start'], width)][key] = feet
        records.append(dict(id=key, part=part, face=row['face'], face_box=row['box'], feet=row['feet'],
                            start=row['start'], route_box=room, height=row['height'], max_distance=row['max_distance'],
                            passed=True, route_reachable=True, **result))
        if width != PLAYER_WIDTH:
            records[-1]['clearance_width'] = width

    for (room, start, width), targets in paths.items():
        report = check_routes(rooms[room], _local(start, room[0]), targets,
                              max_poses=MAX_ROUTE_POSES, clearance_width=width)
        if report['passed']:
            continue
        incomplete = report['search_limit_reached'] or not report['route_geometry_supported']
        failed = next((row['name'] for row in report['targets'] if not row['reachable']), next(iter(targets)))
        part = next(row['part'] for row in records if row['id'] == failed)
        failure = dict(code='USE_ROUTE_UNVERIFIED' if incomplete else 'USE_ROUTE_FAILED',
                       part=part, stop=failed, variant=chosen[part]['id'], reason=report.get('failure') or 'unreachable')
        if width != PLAYER_WIDTH:
            failure['clearance_width'] = width
        return [], failure
    return records, None
