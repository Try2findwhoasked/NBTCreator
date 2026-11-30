"""Measure a destination face along the actual signed approach path."""
from itertools import pairwise
from math import ceil, radians, tan

from nbt_building.detail_use import _contains
from nbt_building.focus_visibility import _axes, _measure, compile_focus_target
from nbt_collision import EPS


def compile_approaches(raw,size,room,leg_count):
    if not isinstance(raw,list) or not 1<=len(raw)<=leg_count:
        raise ValueError('Declare at most one visible destination per route leg')
    approaches,seen = [],set()
    required = {'leg','target','look_back','min_run'}
    for row in raw:
        if not isinstance(row,dict) or not required<=row.keys()<=required|{'fov','aspect'}:
            raise ValueError('Route approach needs a leg, target, look_back and min_run')
        leg = row['leg']
        if type(leg) is not int or not 1<=leg<=leg_count or leg in seen:
            raise ValueError('Route approach legs must be unique one-based indexes')
        seen.add(leg)
        distance,minimum = row['look_back'],row['min_run']
        if (any(type(value) not in (int,float) for value in (distance,minimum))
                or not .5<=minimum<=distance<=12 or any(2*value%1 for value in (distance,minimum))):
            raise ValueError('Route approach distances must be half-block increments up to twelve blocks')
        fov,aspect = row.get('fov',70),row.get('aspect',1.5)
        if (type(fov) not in (int,float) or not 15<=fov<=100
                or type(aspect) not in (int,float) or not .5<=aspect<=3):
            raise ValueError('Route approach needs a supported perspective frame')
        target = compile_focus_target(row['target'],size)
        x,y,z = target['position']
        if not _contains(room,[(x,y-1,z),(x,y+1,z)]):
            raise ValueError('Route focus and its vertical collision margin must be inside the route room')
        vertical = tan(radians(fov/2))
        approaches.append(dict(leg=leg,target=target,look_back=distance,min_run=minimum,
                               vertical=vertical,horizontal=vertical*aspect))
    return sorted(approaches,key=lambda row:row['leg'])


def _intervals(path,look_back):
    segments = [(a,b,abs(b[0]-a[0])+abs(b[2]-a[2])) for a,b in pairwise(path)]
    remaining = sum(length for _,_,length in segments)
    for a,b,length in segments:
        end = remaining-length
        if length>EPS and end<look_back-EPS:
            reach = min(remaining,look_back)
            count = ceil(2*(reach-end)-EPS)
            step = (reach-end)/count
            axes = _axes((0,0,0),(b[0]-a[0],0,b[2]-a[2]))
            for i in range(count):
                far,near = reach-i*step,reach-(i+1)*step
                poses = [tuple(x+(y-x)*(remaining-d)/length for x,y in zip(a,b,strict=True))
                         for d in (far,(far+near)/2,near)]
                yield far,near,poses,axes
        remaining = end


def verify_route_approaches(model,paths,approaches,origin,*,blocker_counts=None):
    def world(pos):
        return [round(value+base,10) for value,base in zip(pos,origin,strict=True)]

    records,failures = [],[]
    for approach in approaches:
        source = approach['target']
        target = dict(source,position=tuple(value-base for value,base in zip(source['position'],origin,strict=True)))
        cached,intervals = {},[]
        longest = run = 0.
        first = None
        for far,near,poses,axes in _intervals(paths[approach['leg']-1],approach['look_back']):
            observations = []
            for feet in poses:
                key = (feet,axes)
                if key not in cached:
                    eye = (feet[0],feet[1]+1.62,feet[2])
                    cached[key] = _measure(model,dict(approach,eye=eye,axes=axes),target,
                                           blocker_limit=None if blocker_counts is not None else 6)
                    if blocker_counts is not None:
                        for row in cached[key].get('blockers',()):
                            pos = tuple(value+base for value,base in zip(row['position'],origin,strict=True))
                            blocker_counts[pos] += row['samples']
                observations.append((feet,cached[key]))
            weakest = min(observations,key=lambda item:item[1]['visible_percent'])
            percentage = weakest[1]['visible_percent']
            visible = percentage>=target['min_percent']
            unknown = any({'unverified_ray','target_surface_unverified'}&row['reasons'].keys() for _,row in observations)
            status = 'visible' if visible else 'unverified' if unknown else 'hidden'
            if visible:
                if first is None:
                    first = round(far,10)
                run += far-near
                longest = max(longest,run)
            else:
                run = 0.
            intervals.append(dict(distance=[round(far,10),round(near,10)],feet=world(weakest[0]),
                visible_percent=percentage,status=status,reasons=weakest[1]['reasons'],
                blockers=[dict(row,position=world(row['position'])) for row in weakest[1].get('blockers',())[:6]]))
        result = dict(leg=approach['leg'],target=source['id'],position=list(source['position']),face=source['face'],
                      min_percent=target['min_percent'],look_back=approach['look_back'],min_run=approach['min_run'],
                      longest_visible_run=round(longest,10),first_visible_distance=first,intervals=intervals)
        records.append(result)
        if longest+EPS<approach['min_run']:
            failures.append(result)
    if failures:
        uncertain = any(row['status']=='unverified' for result in failures for row in result['intervals'])
        return None,dict(code='OPERATION_APPROACH_UNVERIFIED' if uncertain else 'OPERATION_APPROACH_HIDDEN',
                         failures=failures)
    return records,None
