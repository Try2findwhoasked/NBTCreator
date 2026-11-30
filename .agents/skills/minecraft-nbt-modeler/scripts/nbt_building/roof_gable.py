"""Measure fixed-edge gable roofs and fit monotone cross sections."""

from collections import defaultdict
from itertools import groupby, product


def compile_gable(spec, footprint):
    optional = {'max_lane_step','preserve_join_along','max_flat_tread'}
    if (not isinstance(spec, dict) or spec.keys()-optional != {'ridge_axis', 'max_slope_step'}
            or spec['ridge_axis'] not in ('x', 'z')
            or type(spec['max_slope_step']) is not int or not 1 <= spec['max_slope_step'] <= 4):
        raise ValueError('Gable requires ridge_axis x or z and max_slope_step from 1 to 4 half blocks')
    if 'max_lane_step' in spec and (type(spec['max_lane_step']) is not int or not 0<=spec['max_lane_step']<=4):
        raise ValueError('Gable max_lane_step must be from 0 to 4 half blocks')
    if 'max_flat_tread' in spec and (type(spec['max_flat_tread']) is not int or spec['max_flat_tread']<1):
        raise ValueError('Gable max_flat_tread must be a positive number of half blocks')
    axis = int(spec['ridge_axis'] == 'x')
    across, along = sorted({p[axis] for p in footprint}), sorted({p[1-axis] for p in footprint})
    width = len(across)
    if (width < 5 or len(along) < 3 or width * len(along) != len(footprint)
            or across[-1]-across[0]+1 != width or along[-1]-along[0]+1 != len(along)):
        raise ValueError('Gable balance requires a rectangular roof at least 5 by 3 columns')
    ridge = set(across[(width-1)//2:width//2+1])
    gable = dict(spec, across=across, along=along, ridge=ridge)
    if 'preserve_join_along' in spec:
        interior_interval(gable,spec['preserve_join_along'])
    return gable


def roof_xz(gable, across, along):
    return (across, along) if gable['ridge_axis'] == 'z' else (along, across)


def _location(p):
    return [(x+.5)/2 for x in p]


def slope_is_valid(delta, edge_index, width, limit):
    if abs(delta) > limit:
        return False
    if edge_index < width-1:
        return delta >= 0
    if edge_index > width-1:
        return delta <= 0
    return True


def slope_edges(gable):
    across,along = gable['across'],gable['along']
    for v in range(2*along[0],2*along[-1]+2):
        for index,u in enumerate(range(2*across[0],2*across[-1]+1)):
            yield index,roof_xz(gable,u,v),roof_xz(gable,u+1,v)


def gable_tread_runs(gable,height,lanes=None):
    """Keep equal-height intervals on each side of the ridge separate."""
    across,along = gable['across'],gable['along']
    ridge = sorted(gable['ridge'])
    sides = (range(2*across[0],2*ridge[0]),range(2*(ridge[-1]+1),2*(across[-1]+1)))
    active_lanes = range(2*along[1],2*along[-1]) if lanes is None else lanes
    for lane in active_lanes:
        for side in sides:
            row = (roof_xz(gable,u,lane) for u in side)
            for _,flat in groupby(row,key=height):
                yield tuple(flat)


def gable_tread_windows(gable,height,lanes=None):
    length = gable['max_flat_tread']+1
    return {run[i:i+length] for run in gable_tread_runs(gable,height,lanes)
            for i in range(len(run)-length+1)}


def _tread_proof(gable,heights):
    runs = list(gable_tread_runs(gable,heights.__getitem__))
    longest = max(map(len,runs),default=0)
    overlong = [run for run in runs if len(run)>gable['max_flat_tread']]
    examples = [dict(ends_xz=[_location(run[0]),_location(run[-1])],
                      height_y=heights[run[0]]/2,length_half_blocks=len(run))
                for run in sorted(overlong,key=lambda run:(-len(run),run[0]))[:8]]
    return dict(longest_half_blocks=longest,overlong_treads=len(overlong),examples=examples)


def lane_edges(gable):
    across,along = gable['across'],gable['along']
    for u,v in product(range(2*across[1],2*across[-1]),range(2*along[1],2*along[-1]-1)):
        yield roof_xz(gable,u,v),roof_xz(gable,u,v+1)


def interior_interval(gable,interval):
    along = gable['along']
    if (not isinstance(interval,list) or len(interval)!=2 or any(type(v) is not int for v in interval)
            or not along[1]<=interval[0]<=interval[1]<=along[-2]):
        raise ValueError('Roof refinement interval must be two ordered interior columns along the ridge')
    return list(range(interval[0],interval[1]+1))


def join_edges(gable,lanes):
    for u in gable['across']:
        for offset in (0,1):
            for inside,outside in ((2*lanes[0],2*lanes[0]-1),(2*lanes[-1]+1,2*lanes[-1]+2)):
                yield u,offset,roof_xz(gable,2*u+offset,inside),roof_xz(gable,2*u+offset,outside)


def _join_proof(gaps):
    return dict(edges=len(gaps),riser_area=sum(gaps)/4,max_step_half_blocks=max(gaps,default=0))


def verify_gable_joins(before,after,gable,lanes):
    prior,current = [],[]
    for _,_,a,b in join_edges(gable,lanes):
        old_gap,new_gap = abs(before[a]-before[b]),abs(after[a]-after[b])
        if new_gap>old_gap:
            return None,dict(code='ROOF_REFINEMENT_JOIN_WORSENED',along=[lanes[0],lanes[-1]],
                             edge_xz=[_location(a),_location(b)],before_half_blocks=old_gap,after_half_blocks=new_gap)
        prior.append(old_gap)
        current.append(new_gap)
    return dict(ridge_axis=gable['ridge_axis'],along=[lanes[0],lanes[-1]],
                joins_before=_join_proof(prior),joins_after=_join_proof(current)),None


def _step_violation(code, edges, axis, limit):
    runs, strips = [],defaultdict(list)
    for a,b,h1,h2 in edges:
        strips[a[axis],h1,h2].append((a,b))
    for (_,h1,h2), strip in sorted(strips.items()):
        lanes = sorted(strip,key=lambda edge:edge[0][1-axis])
        for _, consecutive in groupby(enumerate(lanes),key=lambda row:row[1][0][1-axis]-row[0]):
            run = [edge for _,edge in consecutive]
            runs.append(dict(first_edge_xz=[_location(p) for p in run[0]],last_edge_xz=[_location(p) for p in run[-1]],
                             heights_y=[h1/2,h2/2],length=len(run)/2))
    a,b,h1,h2 = edges[0]
    runs.sort(key=lambda run:(-run['length'],run['first_edge_xz'],run['heights_y']))
    return dict(code=code,ends_xz=[_location(a),_location(b)],heights_y=[h1/2,h2/2],limit_half_blocks=limit,
                problem_edges=len(edges),affected_runs=len(runs),runs=runs[:16])


def verify_gable(before, after, gable):
    across, along = gable['across'], gable['along']
    width = len(across)
    perimeter = {(u,v) for u,v in product(across,along) if u in (across[0],across[-1]) or v in (along[0],along[-1])}
    ridge = set(product(gable['ridge'],along)) - perimeter
    for zone, positions in (('perimeter',perimeter),('ridge',ridge)):
        for u,v in sorted(positions):
            for a,b in product((0,1),repeat=2):
                p = roof_xz(gable,2*u+a,2*v+b)
                if before[p] != after[p]:
                    return None, dict(code='ROOF_GABLE_ANCHOR_CHANGED', zone=zone, position_xz=_location(p),
                                      before_y=before[p]/2, after_y=after[p]/2)
    max_jump, max_joint = 0, 0
    slope_errors = []
    for index,a,b in slope_edges(gable):
        delta = after[b]-after[a]
        if not slope_is_valid(delta,index,width,gable['max_slope_step']):
            slope_errors.append((a,b,after[a],after[b]))
        max_jump = max(max_jump,abs(delta))
        if index % 2:
            max_joint = max(max_joint,abs(delta))
    across_axis = int(gable['ridge_axis']=='x')
    if slope_errors:
        return None,_step_violation('ROOF_GABLE_SLOPE',slope_errors,across_axis,gable['max_slope_step'])
    proof = dict(ridge_axis=gable['ridge_axis'],sections=2*len(along),ridge_samples=4*len(ridge),
                 perimeter_samples=4*len(perimeter),max_step_half_blocks=max_jump,
                 max_block_seam_half_blocks=max_joint)
    if 'max_flat_tread' in gable:
        tread = dict(before=_tread_proof(gable,before),after=_tread_proof(gable,after),
                     limit_half_blocks=gable['max_flat_tread'])
        if tread['after']['overlong_treads']:
            return None,dict(code='ROOF_GABLE_FLAT_TREAD',**tread)
        proof['flat_treads'] = tread
    if 'max_lane_step' in gable:
        max_lane, lane_errors = 0,[]
        for a,b in lane_edges(gable):
            delta = abs(after[b]-after[a])
            max_lane = max(max_lane,delta)
            if delta>gable['max_lane_step']:
                lane_errors.append((a,b,after[a],after[b]))
        if lane_errors:
            return None,_step_violation('ROOF_GABLE_LANE_STEP',lane_errors,1-across_axis,gable['max_lane_step'])
        proof['max_lane_step_half_blocks'] = max_lane
    if 'preserve_join_along' in gable:
        joins,issue = verify_gable_joins(before,after,gable,interior_interval(gable,gable['preserve_join_along']))
        if issue:
            return None,issue
        proof['preserved_joins'] = joins
    return proof,None
