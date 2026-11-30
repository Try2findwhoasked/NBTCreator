"""Check a seated worktop pose against real stair, slab and fixture geometry."""

from collections import Counter
from itertools import product
from math import ceil, floor, hypot

from nbt_building.detail_use import MAX_ROUTE_POSES
from nbt_building.support_audit import _component, footing
from nbt_building.support_contact import dry_contact_geometry
from nbt_collision import FACING, check_routes, collision_cells
from nbt_composition.working_model import point


# Design envelopes for block furniture, in world blocks.
SEATED_RADIUS = .25
SEATED_HEIGHT = 1.35
SEATED_EYE_HEIGHT = 1.10
APPROACH_RADIUS = 1.5


def _adjacent(seat,feet):
    x,z = seat['center']
    return ((floor(feet[0]),floor(feet[2]))!=(seat['position'][0],seat['position'][2])
            and hypot(feet[0]-x,feet[2]-z)<=APPROACH_RADIUS)


def compile_worktop_seat(spec,feet,size,*,approach_box=None):
    if (not isinstance(spec,dict) or set(spec)!={'position','face'} or not isinstance(spec['face'],str)
            or spec['face'] not in FACING):
        raise ValueError('Work surface seat needs a block position and a horizontal face toward the worktop')
    position = point(spec['position'])
    if not all(0<=p<n for p,n in zip(position,size,strict=True)):
        raise ValueError('Work surface seat must fit in the model')
    x,y,z = position
    dx,dz = FACING[spec['face']]
    center = x+.5+.25*dx,z+.5+.25*dz
    knees = x+.5+.75*dx,z+.5+.75*dz
    seat = dict(position=position,face=spec['face'],direction=(dx,dz),center=center,knees=knees)
    if feet is not None and not _adjacent(seat,feet):
        raise ValueError('Seated work surfaces need an adjacent standing approach')
    low,high = approach_box if approach_box is not None else (feet,feet)
    bounds = [(floor(min(center[0],knees[0],low[0])-SEATED_RADIUS),min(y,floor(low[1])),
               floor(min(center[1],knees[1],low[2])-SEATED_RADIUS)),
              (ceil(max(center[0],knees[0],high[0])+SEATED_RADIUS)-1,ceil(y+1+SEATED_HEIGHT)-1,
               ceil(max(center[1],knees[1],high[2])+SEATED_RADIUS)-1)]
    return seat,bounds


def _seat_height(model,seat,worktop_y):
    pos = seat['position']
    dx,dz = seat['direction']
    cells,reason = collision_cells(model.get(pos))
    front = {(x,z) for x in (0,1) for z in (0,1) if (2*x-1)*dx+(2*z-1)*dz>0}
    heights = {max((y+1 for a,y,b in cells if (a,b)==quadrant),default=0) for quadrant in front}
    if reason or not dry_contact_geometry(model.get(pos)) or len(heights)!=1 or 0 in heights:
        return None,dict(code='WORK_SURFACE_SEAT_SURFACE',position=list(pos),face=seat['face'])
    seat_y = pos[1] + heights.pop()/2
    if round(seat_y+SEATED_EYE_HEIGHT,6)<=worktop_y:
        return None,dict(code='WORK_SURFACE_SEAT_HEIGHT',position=list(pos),seat_y=seat_y,
                         worktop_y=worktop_y)
    return seat_y,None


def _approach_pose(model,space,seat,seat_y,feet,grounded,worktop_y):
    pos = seat['position']
    if not .5<=seat_y-feet[1]<=1:
        return None,dict(code='WORK_SURFACE_SEAT_HEIGHT',position=list(pos),seat_y=seat_y,
                         approach_y=feet[1],worktop_y=worktop_y)
    if not grounded & footing(model,feet,None):
        return None,dict(code='WORK_SURFACE_SEAT_UNSUPPORTED',position=list(pos))

    radius = SEATED_RADIUS
    x,z = seat['center']
    lo = min(feet[0],x)-radius,seat_y,min(feet[2],z)-radius
    hi = max(feet[0],x)+radius,seat_y+SEATED_HEIGHT,max(feet[2],z)+radius
    if not space.clear_box(lo,hi):
        return None,dict(code='WORK_SURFACE_SEAT_APPROACH_BLOCKED',position=list(pos),bounds=[list(lo),list(hi)])
    x,z = seat['knees']
    lo = x-radius,feet[1],z-radius
    hi = x+radius,seat_y+.25,z+radius
    if not space.clear_box(lo,hi):
        return None,dict(code='WORK_SURFACE_SEAT_KNEE_BLOCKED',position=list(pos),bounds=[list(lo),list(hi)])
    x,z = seat['center']
    eye = [x,round(seat_y+SEATED_EYE_HEIGHT,6),z]
    return dict(posture='seated',seat=list(pos),seat_y=seat_y,face=seat['face'],
                eye=eye,approach_feet=list(feet),knee_box=[list(lo),list(hi)]),None


def _nearby_poses(seat,seat_y,approach_box):
    low,high = approach_box
    x,z = seat['center']
    xs,zs = (range(ceil(2*max(low[i],center-APPROACH_RADIUS)),
                   floor(2*min(high[i],center+APPROACH_RADIUS))+1) for i,center in ((0,x),(2,z)))
    levels = [y for y in (seat_y-1,seat_y-.5) if low[1]<=y<=high[1]]
    for hx,y,hz in product(xs,levels,zs):
        feet = (hx/2,y,hz/2)
        if _adjacent(seat,feet):
            yield feet


def _find_approach(model,space,seat,seat_y,worktop_y,grounded,scope,start):
    poses,excluded = {},Counter()
    sampled = 0
    for feet in _nearby_poses(seat,seat_y,scope):
        sampled += 1
        if not space.standing(feet):
            excluded['WORK_SURFACE_STATION'] += 1
            continue
        pose,issue = _approach_pose(model,space,seat,seat_y,feet,grounded,worktop_y)
        if issue:
            excluded[issue['code']] += 1
            continue
        poses[str(sampled)] = pose
    result = dict(sampled_poses=sampled,local_usable_poses=len(poses),excluded=dict(excluded))
    if not poses:
        return None,dict(code='WORK_SURFACE_SEAT_APPROACH_UNAVAILABLE',position=list(seat['position']),
                         approach_search=result)
    routes = check_routes(model,start,{key:pose['approach_feet'] for key,pose in poses.items()},
                          max_poses=MAX_ROUTE_POSES)
    reached = []
    for route in routes['targets']:
        if route['reachable'] and routes['route_geometry_supported']:
            feet = route['feet']
            path = route['path']
            length = sum(hypot(b[0]-a[0],b[2]-a[2]) for a,b in zip(path,path[1:]))
            distance = hypot(feet[0]-seat['center'][0],feet[2]-seat['center'][1])
            reached.append((length,distance,feet,route['name']))
    result.update(reachable_poses=len(reached),route_search_truncated=routes['search_limit_reached'])
    if not reached:
        code = ('WORK_SURFACE_SEAT_APPROACH_UNVERIFIED' if not routes['route_geometry_supported']
                or routes['search_limit_reached'] or not routes['start_standing']
                else 'WORK_SURFACE_SEAT_APPROACH_UNREACHABLE')
        return None,dict(code=code,position=list(seat['position']),approach_search=result)
    length,_,_,name = min(reached)
    return dict(poses[name],approach_search=dict(result,route_length=round(length,6))),None


def verify_worktop_seat(model,space,seat,feet,worktop_y,*,approach_box=None,start=None):
    seat_y,issue = _seat_height(model,seat,worktop_y)
    if issue:
        return None,issue
    if approach_box is not None and start is None:
        return None,dict(code='WORK_SURFACE_SEAT_APPROACH_START_REQUIRED',position=list(seat['position']))

    def visible(p):
        return dry_contact_geometry(model.get(p))

    grounded,_ = _component(model,{seat['position']},set(),visible=visible)
    if approach_box is not None:
        return _find_approach(model,space,seat,seat_y,worktop_y,grounded,approach_box,start)
    return _approach_pose(model,space,seat,seat_y,feet,grounded,worktop_y)
