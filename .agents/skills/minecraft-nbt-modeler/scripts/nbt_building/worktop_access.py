"""Walk each shared worktop approach with the other signed stations occupied."""

from math import prod

from nbt_building.detail_use import MAX_ROUTE_POSES, _box, _contains, _pose, _pose_cells, _size
from nbt_building.operation_route import operation_room
from nbt_building.worktop_seat import SEATED_HEIGHT, SEATED_RADIUS
from nbt_collision import EPS, PLAYER_HEIGHT, RADIUS, check_routes, path_clearance_profiles


def compile_occupied_access(spec,stations,size):
    if not stations or not isinstance(spec,dict) or spec.keys()!={'room','arrivals'}:
        raise ValueError('Occupied access requires named stations, a room and one arrival per station')
    room = _box(spec['room'])
    if any(a<0 or b>=n for a,b,n in zip(*room,size,strict=True)) or prod(_size(room))>32768:
        raise ValueError('Occupied worktop access room exceeds the model or local read limit')
    raw = spec['arrivals']
    if not isinstance(raw,dict) or raw.keys()!=stations.keys():
        raise ValueError('Occupied worktop arrivals must match the signed station IDs')
    arrivals = {name:_pose(raw[name],size) for name in stations}
    fixed = [station['feet'] for station in stations.values() if 'feet' in station]
    if any(not _contains(room,_pose_cells(feet,RADIUS)) or abs(2*feet[1]-round(2*feet[1]))>EPS
           for feet in (*arrivals.values(),*fixed)):
        raise ValueError('Occupied worktop routes need complete poses and half-grid floors inside the room')
    return dict(room=room,arrivals=arrivals)


def _body(x,y,z,radius,height):
    return (x-radius,y,z-radius,x+radius,y+height,z+radius)


def _pose_boxes(pose):
    """Occupied envelope and the boxes swept while moving into this seated pose."""
    fx,fy,fz = pose['approach_feet']
    if pose['posture']=='standing':
        return (_body(fx,fy,fz,RADIUS,PLAYER_HEIGHT),),()
    x,_,z = pose['eye']
    y = pose['seat_y']
    knees = tuple(v for corner in pose['knee_box'] for v in corner)
    seated = _body(x,y,z,SEATED_RADIUS,SEATED_HEIGHT)
    transfer = (min(x,fx)-SEATED_RADIUS,y,min(z,fz)-SEATED_RADIUS,
                max(x,fx)+SEATED_RADIUS,y+SEATED_HEIGHT,max(z,fz)+SEATED_RADIUS)
    return (seated,knees),(transfer,knees)


def _overlap(a,b):
    return all(min(a[i+3],b[i+3])-max(a[i],b[i])>EPS for i in range(3))


def verify_occupied_access(model,effect,poses):
    room = effect['room']
    origin = room[0]
    occupied,transfers = {},{}
    for name,pose in poses.items():
        hold,move = _pose_boxes(pose)
        if (not _contains(room,_pose_cells(pose['approach_feet'],RADIUS))
                or any(any(a<lo-EPS or b>hi+1+EPS for a,b,lo,hi in zip(box[:3],box[3:],*room,strict=True))
                       for box in (*hold,*move))):
            return None,dict(code='WORK_SURFACE_OCCUPIED_SCOPE',station=name)
        occupied[name],transfers[name] = hold,move

    def local(point):
        return [p-o for p,o in zip(point,origin,strict=True)]

    def world(point):
        return [p+o for p,o in zip(point,origin,strict=True)]

    scoped = operation_room(model,room)
    legs = []
    for name,pose in poses.items():
        arrival = effect['arrivals'][name]
        feet = pose['approach_feet']
        held = {other:boxes for other,boxes in occupied.items() if other!=name}
        leg = dict(station=name,arrival_feet=list(arrival),approach_feet=feet,held_roles=list(held))
        for other,boxes in held.items():
            if any(_overlap(a,b) for a in transfers[name] for b in boxes):
                return None,dict(leg,code='WORK_SURFACE_OCCUPIED_TRANSFER_BLOCKED',blocking_role=other)
        local_boxes = [local(box[:3])+local(box[3:]) for boxes in held.values() for box in boxes]
        route = check_routes(scoped,local(arrival),{name:local(feet)},max_poses=MAX_ROUTE_POSES,
                             clearance_boxes=local_boxes)
        target, = route['targets']
        if not route['passed']:
            unverified = not route['route_geometry_supported'] or route['search_limit_reached']
            code = 'WORK_SURFACE_OCCUPIED_ROUTE_UNVERIFIED' if unverified else 'WORK_SURFACE_OCCUPIED_ROUTE_BLOCKED'
            return None,dict(leg,code=code,reason=route.get('failure') or target.get('reason'),held_boxes=held)
        path = target['path']
        profile, = path_clearance_profiles(scoped,[path if len(path)>1 else path*2],clearance_boxes=local_boxes)
        witness = profile['bottleneck']
        for key in ('feet_from','feet_to'):
            witness[key] = world(witness[key])
        if blocker := witness['blocker']:
            if 'position' in blocker:
                blocker['position'] = world(blocker['position'])
            if 'box' in blocker:
                blocker['box'] = world(blocker['box'][:3])+world(blocker['box'][3:])
            if blocker['kind']=='reserved_clearance':
                for other,boxes in held.items():
                    if any(all(abs(a-b)<=EPS for a,b in zip(box,blocker['box'],strict=True)) for box in boxes):
                        blocker['station'] = other
                        break
            if blocker['kind']=='boundary':
                axis = 'xyz'.index(blocker['axis'])
                blocker['plane'] = origin[axis] if blocker['side']=='low' else room[1][axis]+1
        length = sum(abs(a[0]-b[0])+abs(a[2]-b[2]) for a,b in zip(path,path[1:]))
        legs.append(dict(leg,path=[world(p) for p in path],length=round(length,6),
                         minimum_width=round(profile['minimum_width'],10),bottleneck=witness))
    return dict(room=[list(p) for p in room],occupied_boxes={name:[list(box) for box in boxes] for name,boxes in occupied.items()},
                routes=legs,total_length=round(sum(leg['length'] for leg in legs),6),
                minimum_width=min(leg['minimum_width'] for leg in legs)),None
