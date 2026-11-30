"""Estimate common depth support on bounded, geometry-only orthographic probes."""

from dataclasses import dataclass
from functools import lru_cache

import numpy as np

from nbt_collision import collision_cells, fixture_outline_boxes
from nbt_review.detail_cohort_review import APPEARANCE_METRIC, MIN_RETAINED_SUPPORT, RELIEF_METRIC
from nbt_review.detail_diagnostics import _camera_axes, _projected_region, _scale, _smooth_levels, projected_footprint
from nbt_review.detail_level import MIN_COVERAGE, MIN_SAMPLES, detail_radii
from nbt_review.detail_relief import FINE_MIN_RADIUS, _line_mask
from nbt_review.followup_camera import _capture_filter


METHOD = 'orthographic-local-box-first-surface-v2'
MAX_SCENE_BOXES = 12_000
MAX_PROJECTED_BOX_PIXELS = 3_000_000
UNIT = (0,0,0,1,1,1)


@dataclass(frozen=True)
class SceneOwners:
    blocks: dict
    positions: np.ndarray
    envelope: np.ndarray


@dataclass(frozen=True)
class SceneBoxes:
    centers: np.ndarray
    radii: np.ndarray
    regional: np.ndarray


@lru_cache(maxsize=4096)
def _shape(state):
    if boxes := fixture_outline_boxes(state):
        return boxes, True
    cells, reason = collision_cells(state)
    if reason or not cells:
        return (UNIT,), False
    if len(cells)==8:
        return (UNIT,), True
    if len(cells)==4 and len({cell[1] for cell in cells})==1:
        y = cells[0][1]/2
        return ((0,y,0,1,y+.5,1),), True
    return tuple(tuple((value+edge)/2 for edge in (0,1) for value in cell) for cell in cells), True


def scene_owners(frame,cuts,layer,walls):
    """Index captured owners once, before expanding their geometry per camera."""
    blocks = frame.block_states
    includes = _capture_filter(frame.size,cuts,layer,walls)
    positions = list(blocks) if not cuts and layer=='all' else [pos for pos in blocks if includes(pos)]
    # Every owner uses the same conservative envelope in the broad phase.
    # Include full cells and all supported overhangs before any camera culling.
    shapes = [UNIT,*[box for state in set(blocks.values()) for box in _shape(state)[0]]]
    shapes = np.asarray(shapes,dtype=float)
    envelope = np.stack((shapes[:,:3].min(axis=0),shapes[:,3:].max(axis=0)))
    return SceneOwners(blocks,np.asarray(positions,dtype=float).reshape(-1,3),envelope)


def _corridor(scene,view,region):
    """Select any owner that can meet a trial ray before the last regional surface."""
    camera = view['camera']
    forward,right,down = _camera_axes(camera)
    axes = np.stack((right,down,forward),axis=1)
    eye = np.asarray(camera['eye'])
    lo,hi = scene.envelope
    origin = (lo+hi)/2-eye
    radius = (hi-lo)/2@abs(axes)
    projection = scene.positions@axes + origin@axes
    roi_lo,roi_hi = np.asarray(region['bounds'])+scene.envelope
    far = ((roi_lo+roi_hi)/2-eye)@forward + (roi_hi-roi_lo)/2@abs(forward)
    clip = view['detail_buffers']
    x0,y0,x1,y1 = region['crop']
    offset = np.array([view['width'],view['height']])/2-.5
    scale = _scale(view)
    left,top = (np.array([x0,y0])-offset)/scale
    right_edge,bottom = (np.array([x1-1,y1-1])-offset)/scale
    minimum = np.array([left,top,clip['near']])-1e-7
    maximum = np.array([right_edge,bottom,min(far,clip['far'])])+1e-7
    overlaps = np.all((projection-radius<=maximum)&(projection+radius>=minimum),axis=1)
    return scene.positions[overlaps]


def _local_boxes(scene,view,region):
    local_owners = _corridor(scene,view,region)
    stats = dict(owners=len(local_owners))
    if len(local_owners)>MAX_SCENE_BOXES:
        return None,stats
    boxes,regional = [],[]
    unknown = 0
    for x,y,z in local_owners:
        pos = int(x),int(y),int(z)
        local,known = _shape(scene.blocks[pos])
        if len(boxes)+len(local)>MAX_SCENE_BOXES:
            return None,stats
        unknown += not known
        inside = known and all(lo<=p<=hi for p,lo,hi in zip(pos,*region['bounds'],strict=True))
        boxes.extend(tuple(value+pos[i%3] for i,value in enumerate(box)) for box in local)
        regional.extend([inside]*len(local))
    edges = np.asarray(boxes,dtype=float).reshape(-1,6)
    packed = SceneBoxes((edges[:,:3]+edges[:,3:])/2,(edges[:,3:]-edges[:,:3])/2,np.asarray(regional,dtype=bool))
    return packed,dict(stats,boxes=len(boxes),unknown_owners=unknown)


def _first_surfaces(scene,view,crop):
    camera = view['camera']
    eye = np.asarray(camera['eye'])
    forward,right,down = _camera_axes(camera)
    scale = _scale(view)
    x0,y0,x1,y1 = crop
    screen_axes = np.stack((right,down),axis=1)
    center = (scene.centers-eye)@screen_axes*scale + np.array([view['width'],view['height']])/2 - .5
    radius = scene.radii@abs(screen_axes)*scale
    lo = np.maximum(np.ceil(center-radius-1e-8).astype(int),[x0,y0])
    hi = np.minimum(np.floor(center+radius+1e-8).astype(int)+1,[x1,y1])
    sizes = np.maximum(hi-lo,0)
    areas = sizes[:,0]*sizes[:,1]
    if areas.sum()>MAX_PROJECTED_BOX_PIXELS:
        return None
    near,far = (view['detail_buffers'][key] for key in ('near','far'))
    hits = np.zeros((y1-y0,x1-x0),dtype=bool)
    depths = np.full(hits.shape,far,dtype=float)
    xx = (np.arange(x0,x1)+.5-view['width']/2)/scale
    yy = (np.arange(y0,y1)+.5-view['height']/2)/scale
    origins = eye+xx[None,:,None]*right+yy[:,None,None]*down
    lower,upper = scene.centers-scene.radii,scene.centers+scene.radii
    for i in np.flatnonzero(areas):
        # Clip each projected box before crossing its three depth slabs.
        left,top = lo[i]-[x0,y0]
        right_edge,bottom = hi[i]-[x0,y0]
        area = np.s_[top:bottom,left:right_edge]
        rays = origins[area]
        enter = np.full(rays.shape[:2],near,dtype=float)
        exit = np.full(rays.shape[:2],far,dtype=float)
        for axis,step in enumerate(forward):
            coord = rays[:,:,axis]
            minimum,maximum = lower[i,axis],upper[i,axis]
            if abs(step)<1e-12:
                exit[(coord<minimum)|(coord>maximum)] = -np.inf
            else:
                front,back = (minimum,maximum) if step>0 else (maximum,minimum)
                np.maximum(enter,(front-coord)/step,out=enter)
                np.minimum(exit,(back-coord)/step,out=exit)
        front_depth = depths[area]
        first = (enter<exit)&(enter<front_depth)
        front_depth[first] = enter[first]
        hits[area][first] = scene.regional[i]
    return hits


def _appearance_samples(visible,band,scale):
    """Project geometric kernel support; luminance needs actual renders."""
    low,high = _smooth_levels((),visible,detail_radii(band,scale),'reflect')
    return visible & low[1] & high[1]


def _probe(camera,scenes,bounds,side,clip):
    view = dict(camera=camera,width=side,height=side,detail_buffers=clip)
    region = dict(bounds=bounds,**_projected_region(bounds,view))
    masks,scene_stats = [],[]
    for scene in scenes:
        boxes,stats = _local_boxes(scene,view,region)
        scene_stats.append(stats)
        if boxes is None:
            return view,region,None,dict(view=camera['id'],status='local_box_budget_exceeded',scene_stats=scene_stats)
        hits = _first_surfaces(boxes,view,region['crop'])
        if hits is None:
            return view,region,None,dict(view=camera['id'],status='projected_pixel_budget_exceeded',scene_stats=scene_stats)
        masks.append(hits)
    return view,region,masks,dict(view=camera['id'],status='estimated',scene_stats=scene_stats)


def _estimate_band(view,region,masks,band,metric):
    scale = _scale(view)
    pair_mask = masks[0]&masks[1]
    common_mask = np.logical_and.reduce(masks)
    if metric==APPEARANCE_METRIC:
        baseline = _appearance_samples(pair_mask,band,scale)
        shared = _appearance_samples(common_mask,band,scale)&baseline
        eligible,paired,common = baseline.size,int(baseline.sum()),int(shared.sum())
        span = not region['projection_clipped']
    else:
        footprint = projected_footprint(region,view)
        radius = max(1,round(sum(band)*scale/4))

        def count(mask):
            return sum(int(_line_mask(mask,radius,axis).sum()) for axis in (0,1))

        eligible = count(footprint)
        paired = count(pair_mask&footprint)
        common = count(common_mask&footprint)
        span = radius>=FINE_MIN_RADIUS and not region['projection_clipped']
    coverage = common/eligible if eligible else 0.
    retention = common/paired if paired else 0.
    margin = min(coverage/MIN_COVERAGE,retention/MIN_RETAINED_SUPPORT,common/MIN_SAMPLES) if span else 0.
    estimate = dict(eligible_samples=eligible,paired_samples=paired,common_samples=common,coverage=round(coverage,4),
                    retained_support=round(retention,4),estimated_ready=margin>=1)
    return (estimate['estimated_ready'],retention if margin>=1 else margin,common),estimate


def _estimate(camera,scenes,bounds,band,side,clip,metric):
    view,region,masks,record = _probe(camera,scenes,bounds,side,clip)
    if masks is None:
        return None,dict(record,estimated_ready=False)
    rank,band_estimate = _estimate_band(view,region,masks,band,metric)
    return rank,dict(record,**band_estimate)


def forecast_views(cameras,scenes,bounds,band,side,clip,*,metric=RELIEF_METRIC):
    """Order poses by estimated sufficiency, keeping all poses available for verification."""
    estimates = [_estimate(camera,scenes,bounds,band,side,clip,metric) for camera in cameras]
    return [estimate for _,estimate in sorted(estimates,key=lambda row:row[0] or (False,-1,0),reverse=True)]


def forecast_joint_views(cameras,scenes,bounds,criteria,side,clip):
    """Reuse first hits from one projected crop across all requested bands."""
    estimates = []
    for camera in cameras:
        view,region,masks,record = _probe(camera,scenes,bounds,side,clip)
        if masks is None:
            estimates.append(((-1,()),dict(record,criteria=[],estimated_ready=False)))
            continue
        rows,support = [],[]
        for metric,band in criteria:
            rank,estimate = _estimate_band(view,region,masks,band,metric)
            rows.append(dict(estimate,metric=metric,band=band))
            support.append(rank[1])
        ready = sum(row['estimated_ready'] for row in rows)
        estimates.append(((ready,tuple(sorted(support))),dict(record,criteria=rows,estimated_ready=ready==len(rows))))
    return [row for _,row in sorted(estimates,key=lambda item:item[0],reverse=True)]
