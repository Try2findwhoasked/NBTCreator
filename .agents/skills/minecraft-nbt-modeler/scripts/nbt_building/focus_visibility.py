"""Sample declared faces from verified player-height perspective views."""

import math
from collections import Counter
from functools import lru_cache
from itertools import pairwise, product

from nbt_building.detail_use import _pose, _pose_cells
from nbt_building.intent import _location_shape, trace_segment
from nbt_collision import PLAYER_WIDTH, _Space
from nbt_composition.scene_interfaces import FACES
from nbt_composition.working_model import point
from nbt_model import state
from nbt_project.authoring_runs import identifier
from nbt_registry import effective


def _dot(a, b):
    return sum(x*y for x,y in zip(a,b))


def _axes(eye, target):
    delta = tuple(b-a for a,b in zip(eye,target))
    length = math.hypot(*delta)
    horizontal = math.hypot(delta[0],delta[2])
    if horizontal<1e-6:
        raise ValueError('Focus visibility needs a nonvertical view direction')
    forward = tuple(v/length for v in delta)
    right = (delta[2]/horizontal,0,-delta[0]/horizontal)
    up = (forward[1]*right[2],forward[2]*right[0]-forward[0]*right[2],-forward[1]*right[0])
    return forward,right,up


def compile_focus_target(row,size):
    if not isinstance(row,dict) or row.keys()-{'state'}!={'id','position','face','min_percent'}:
        raise ValueError('Focus target requires id, position, face and min_percent')
    name,pos = identifier(row['id']),point(row['position'])
    face,percentage = row['face'],row['min_percent']
    if (not all(0<=v<n for v,n in zip(pos,size)) or not isinstance(face,str) or face not in FACES
            or type(percentage) is not int or not 1<=percentage<=100):
        raise ValueError('Focus targets need unique in-bounds faces and a percentage from 1 to 100')
    target = dict(id=name,position=pos,face=face,min_percent=percentage)
    if 'state' in row:
        target['state'] = state(row['state'])
    return target


def compile_focus_visibility(spec, size):
    if not isinstance(spec,dict) or spec.keys()!={'views','targets'}:
        raise ValueError('Focus visibility requires views and targets')
    views, targets, probes = [],[],[]
    seen = set()
    if not isinstance(spec['targets'],list) or not 1<=len(spec['targets'])<=12:
        raise ValueError('Focus visibility requires 1 to 12 target faces')
    for row in spec['targets']:
        target = compile_focus_target(row,size)
        name,pos = target['id'],target['position']
        if name in seen:
            raise ValueError('Focus targets need unique in-bounds faces and a percentage from 1 to 100')
        seen.add(name)
        targets.append(target)
        probes.extend((pos[0],y,pos[2]) for y in range(max(0,pos[1]-1),min(size[1],pos[1]+2)))
    seen.clear()
    if not isinstance(spec['views'],list) or not 1<=len(spec['views'])<=4:
        raise ValueError('Focus visibility requires 1 to 4 views')
    for row in spec['views']:
        if not isinstance(row,dict) or not {'id','feet','look_at','fov'}<=row.keys()<={'id','feet','look_at','fov','aspect'}:
            raise ValueError('Focus view needs id, feet, look_at, fov and optional aspect')
        key = identifier(row['id'])
        feet, look_at = _pose(row['feet'],size),_pose(row['look_at'],size)
        fov,aspect = row['fov'],row.get('aspect',1.5)
        if (key in seen or type(fov) not in (int,float) or not 15<=fov<=100
                or type(aspect) not in (int,float) or not .5<=aspect<=3):
            raise ValueError('Focus view needs a unique ID and a supported perspective frame')
        seen.add(key)
        eye = (feet[0],feet[1]+1.62,feet[2])
        if any(math.dist(eye,target['position'])>24 for target in targets):
            raise ValueError('Focus targets must be local to every declared view')
        probes.extend(_pose_cells(feet,PLAYER_WIDTH/2))
        vertical = math.tan(math.radians(fov/2))
        views.append(dict(id=key,feet=feet,eye=eye,axes=_axes(eye,look_at),vertical=vertical,horizontal=vertical*aspect))
    scope = [list(map(min,zip(*probes))),list(map(max,zip(*probes)))]
    if any(a<0 or b>=n for a,b,n in zip(*scope,size)):
        raise ValueError('Focus view and complete standing pose exceed the model')
    return dict(views=views,targets=targets,read_box=scope)


@lru_cache(maxsize=512)
def _face_samples(value, face):
    boxes, reason = _location_shape(value)
    if reason or not boxes:
        return ()
    axis, sign = FACES[face]
    u,v = (i for i in range(3) if i!=axis)
    cuts = [sorted({b[index+3*side] for b in boxes for side in (0,1)}) for index in (u,v)]
    samples = []
    for (a,b),(c,d) in product(*(pairwise(coords) for coords in cuts)):
        middle_u,middle_v = (a+b)/2,(c+d)/2
        stack = [box for box in boxes if box[u]<middle_u<box[u+3] and box[v]<middle_v<box[v+3]]
        if not stack:
            continue
        lateral = max(stack,key=lambda box:sign*box[axis+3*int(sign>0)])
        boundary = lateral[axis+3*int(sign>0)]
        # Aim just inside the owning shape so the actual boundary can be hit.
        inward = min(1e-4,(lateral[axis+3]-lateral[axis])/4)
        for fu,fv in product((.25,.75),repeat=2):
            sample = [0.,0.,0.]
            sample[axis] = boundary-sign*inward
            sample[u],sample[v] = a+(b-a)*fu,c+(d-c)*fv
            samples.append((tuple(sample),(b-a)*(d-c)/4))
    return tuple(samples)


def _measure(model, view, target, *, blocker_limit=6):
    position = target['position']
    face = target['face']
    value = model.get(position)
    if 'state' in target and effective(value)!=effective(target['state']):
        return dict(target=target['id'],position=list(position),face=face,visible_percent=0.,samples=0,
                    reasons={'target_state_changed':1},expected=target['state'],actual=value)
    samples = _face_samples(value,face)
    if not samples:
        return dict(target=target['id'],position=list(position),face=face,visible_percent=0.,samples=0,
                    reasons={'target_surface_unverified':1})
    forward,right,up = view['axes']
    eye = view['eye']
    covered, total, reasons, blockers = 0.,0.,Counter(),Counter()
    for local, weight in samples:
        total += weight
        aim = tuple(a+b for a,b in zip(position,local))
        delta = tuple(b-a for a,b in zip(eye,aim))
        depth = _dot(delta,forward)
        if (depth<=0 or abs(_dot(delta,right))>depth*view['horizontal']
                or abs(_dot(delta,up))>depth*view['vertical']):
            reasons['outside_frame'] += 1
            continue
        hit = trace_segment(model,eye,aim,through_glass=False,include_overhang=True)
        if hit['uncertain']:
            reasons['unverified_ray'] += 1
        elif hit['blocker']!=list(position):
            reasons['occluded'] += 1
            if hit['blocker'] is not None:
                blockers[tuple(hit['blocker'])] += 1
        elif hit['hit_face']!=face:
            reasons['other_face'] += 1
        else:
            covered += weight
    return dict(target=target['id'],position=list(position),face=face,visible_percent=round(100*covered/total,6),
                samples=len(samples),reasons=dict(reasons),
                blockers=[dict(position=list(pos),samples=count) for pos,count in blockers.most_common(blocker_limit)])


def verify_focus_visibility(model, effect):
    space = _Space(model)
    proof, failed = [], []
    for view in effect['views']:
        if not space.standing(view['feet']):
            return None,dict(code='FOCUS_VIEW_UNSUPPORTED',view=view['id'],feet=list(view['feet']))
        for target in effect['targets']:
            row = dict(view=view['id'],min_percent=target['min_percent'],**_measure(model,view,target))
            proof.append(row)
            if row['visible_percent']<row['min_percent']:
                failed.append(row)
    if failed:
        return None,dict(code='FOCUS_VISIBILITY_TOO_LOW',failures=failed)
    return dict(measurements=proof,use_stops=[dict(id=view['id'],feet=list(view['feet']))
                        for view in effect['views']]),None
