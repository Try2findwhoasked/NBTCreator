"""Measure an ordered sequence of operations inside a declared walking area."""

from math import prod

from nbt_assembly import Volume
from nbt_building.detail_use import MAX_ROUTE_POSES, _box, _contains, _pose, _pose_cells, _size
from nbt_building.operation_paths import optimize_operation_paths, route_turns
from nbt_building.operation_visibility import compile_approaches, verify_route_approaches
from nbt_collision import EPS, PLAYER_WIDTH, check_routes, clearance_radius, path_clearance_profiles
from nbt_project.authoring_runs import identifier


def compile_operation_route(spec, size):
    required = {'room', 'stops', 'order', 'max_length'}
    if not isinstance(spec, dict) or not required <= spec.keys() <= required | {'clearance_width','path_selection','approaches'}:
        raise ValueError('Operation route requires room, stops, order and max_length')
    room = _box(spec['room'])
    if any(lo < 0 or hi >= limit for lo, hi, limit in zip(*room, size)) or prod(_size(room)) > 32768:
        raise ValueError('Operation route room exceeds the model or local read limit')
    width = spec.get('clearance_width', PLAYER_WIDTH)
    if type(width) not in (float, int) or not PLAYER_WIDTH <= width <= 2:
        raise ValueError('Operation route clearance width must be between 0.6 and 2 blocks')
    path_selection = spec.get('path_selection','first')
    if path_selection not in ('first','shortest_widest'):
        raise ValueError('Operation route path_selection must be first or shortest_widest')
    radius = clearance_radius(width)
    raw = spec['stops']
    if not isinstance(raw, dict) or not 2 <= len(raw) <= 12:
        raise ValueError('Operation route needs 2 to 12 named stops')
    stops = {identifier(key): _pose(value, size) for key, value in raw.items()}
    if any((2*feet[1])%1 or not _contains(room,_pose_cells(feet,radius)) for feet in stops.values()):
        raise ValueError('Operation route stops need half-grid floor heights and complete standing poses inside the room')
    if path_selection=='shortest_widest' and any((2*value)%1 for feet in stops.values() for value in feet):
        raise ValueError('Shortest-widest route selection requires half-grid stops')
    if len(set(stops.values())) != len(stops):
        raise ValueError('Operation route stops must have distinct poses, use the same name to revisit a stop')
    order = spec['order']
    if (not isinstance(order, list) or not 2 <= len(order) <= 12
            or any(not isinstance(key, str) for key in order) or set(order) != stops.keys()
            or any(a == b for a, b in zip(order, order[1:]))):
        raise ValueError('Operation order must visit each named stop, with no duplicate adjacent visits')
    limit = spec['max_length']
    if type(limit) not in (int, float) or not .5 <= limit <= 256 or (2*limit) % 1:
        raise ValueError('Operation route length limit must be a positive half-block increment up to 256')
    effect = dict(room=room,stops=stops,order=tuple(order),max_length=limit,clearance_width=width,
                  path_selection=path_selection)
    if 'approaches' in spec:
        effect['approaches'] = compile_approaches(spec['approaches'],size,room,len(order)-1)
    return effect


def operation_room(model, room):
    origin = room[0]
    scoped = Volume(_size(room))
    scoped.blocks = {tuple(v-base for v,base in zip(pos,origin,strict=True)):value
                     for pos,value in model.blocks.items() if _contains(room,(pos,))}
    return scoped


def verify_operation_route(model, effect):
    origin = effect['room'][0]

    def local(pos):
        return tuple(v-base for v, base in zip(pos, origin))

    def world(pos):
        return [v+base for v,base in zip(pos,origin,strict=True)]

    scoped = operation_room(model,effect['room'])
    order = effect['order']
    poses = effect['stops']
    width = effect['clearance_width']
    path_selection = effect.get('path_selection','first')
    methods = {}

    def failure(index,reason,unknown):
        start,end = order[index:index+2]
        return dict(index=index+1,start=start,end=end,
                    code='OPERATION_ROUTE_UNVERIFIED' if unknown else 'OPERATION_ROUTE_BLOCKED',
                    reason=reason,start_feet=list(poses[start]),end_feet=list(poses[end]))

    if path_selection=='shortest_widest':
        paths,issue = optimize_operation_paths(scoped,[local(poses[name]) for name in order],
                                               width=width,max_poses=MAX_ROUTE_POSES)
        if issue:
            return None,failure(issue['index'],issue['reason'],issue['unverified'])
    else:
        paths = []
        for index,(start,end) in enumerate(zip(order,order[1:])):
            report = check_routes(scoped,local(poses[start]),{end:local(poses[end])},
                                  max_poses=MAX_ROUTE_POSES,clearance_width=width)
            route, = report['targets']
            if not report['passed']:
                unknown = report['search_limit_reached'] or not report['route_geometry_supported']
                return None,failure(index,report.get('failure') or route.get('reason'),unknown)
            paths.append(route['path'])
            if 'path_method' in route:
                methods[index] = route['path_method']

    legs = []
    for index,path in enumerate(paths):
        start,end = order[index:index+2]
        length = sum(abs(a[0]-b[0])+abs(a[2]-b[2]) for a,b in zip(path,path[1:]))
        leg = dict(index=index+1,start=start,end=end,length=length,segments=len(path)-1,turns=route_turns(path))
        if index in methods:
            leg['path_method'] = methods[index]
        legs.append(leg)
    total = sum(row['length'] for row in legs)
    proof = dict(order=list(order),length=total,max_length=effect['max_length'],clearance_width=width,legs=legs,
                 path_selection=path_selection,turns=sum(row['turns'] for row in legs))
    if total > effect['max_length']+EPS:
        return None, dict(proof, code='OPERATION_ROUTE_TOO_LONG')
    if 'approaches' in effect:
        approaches,issue = verify_route_approaches(scoped,paths,effect['approaches'],origin)
        if issue:
            return None,dict(issue,length=total)
        proof['approaches'] = approaches
    profiles = path_clearance_profiles(scoped,paths)
    for leg,path,profile in zip(legs,paths,profiles,strict=True):
        bottleneck = dict(profile['bottleneck'])
        for key in ('feet_from','feet_to'):
            bottleneck[key] = world(bottleneck[key])
        if blocker := bottleneck['blocker']:
            if 'position' in blocker:
                blocker['position'] = world(blocker['position'])
                box = blocker['box']
                blocker['box'] = world(box[:3])+world(box[3:])
            else:
                axis = 'xyz'.index(blocker['axis'])
                blocker['plane'] = origin[axis] if blocker['side']=='low' else effect['room'][1][axis]+1
        minimum = profile['minimum_width']
        leg.update(path=[world(p) for p in path],segment_widths=profile['widths'],minimum_width=minimum,
                   clearance_margin=round(minimum-width,10),bottleneck=bottleneck)
    tightest = min(legs,key=lambda leg:leg['minimum_width'])
    proof.update(minimum_width=tightest['minimum_width'],clearance_margin=tightest['clearance_margin'],
                 bottleneck=dict(tightest['bottleneck'],leg=tightest['index']),
                 width_cap=profiles[0]['width_cap'],conservative_clearance=profiles[0]['conservative'])
    proof['use_stops'] = [dict(id=key, feet=list(feet), clearance_width=effect['clearance_width'])
                          for key,feet in poses.items()]
    return proof, None
