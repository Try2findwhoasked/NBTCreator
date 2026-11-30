"""Propose supplemental orthographic captures from verified walking positions."""
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from heapq import nsmallest
from itertools import combinations, product
from math import atan2, ceil, dist, floor, isfinite, tau

import numpy as np

from nbt_assembly import Volume
from nbt_building.detail_occupancy import world_box_owners
from nbt_building.excess_detail_repair import excess_positions
from nbt_building.intent import _segment_box, _world_box, trace_segment
from nbt_building.missing_detail_repair import missing_positions
from nbt_collision import check_routes, collision_cells, fixture_outline_boxes
from nbt_composition.large_assembly import _workspace_path, require_creative_workspace
from nbt_composition.working_model import WorkingModel, point
from nbt_model import AIR
from nbt_registry import effective
from nbt_review.blind_review import _camera_matches, _json
from nbt_review.detail_diagnostics import (
    GEOMETRY_SCOPES, MAX_SHIFT_BLOCKS, VISIBILITY_METHOD, _camera_axes, _capture, _destination, _scale, _valid_pixels,
    change_visibility, occupancy_changes, verified_regions,
)
from nbt_review.fixture_shape_visibility import (
    LEGACY_METHOD as LEGACY_DIAGNOSTIC_METHOD, METHOD as DIAGNOSTIC_METHOD, WALL_OUTLINE_METHOD,
    fixture_changes, measure_fixture, wall_outline_changes,
)
from nbt_review.half_shape_visibility import METHOD as HALF_DIAGNOSTIC_METHOD, measure as measure_half, same_block_changes
from nbt_review.local_alignment import translated_components


FRAME = (512,320)
MAX_STANDS = 64
EYE_HEIGHT = 1.62
NEAR = .01
FACES = {'west':(0,-1),'east':(0,1),'down':(1,-1),'up':(1,1),'north':(2,-1),'south':(2,1)}
OFFSETS = ((0,0),(-.14,-.14),(-.14,.14),(.14,-.14),(.14,.14))
MAX_TARGETS = 64
LOCAL_FRAME_SPAN = 8
ORDINARY_METHOD = 'route-foot-orthographic-first-surface-v1'
FIXTURE_METHOD = 'route-foot-orthographic-fixture-first-surface-v4'
HALF_METHOD = 'route-foot-orthographic-half-change-first-surface-v1'
MISSING_METHOD = 'route-foot-orthographic-missing-block-first-surface-v1'
EXCESS_METHOD = 'route-foot-orthographic-excess-block-first-surface-v1'
JOINT_METHOD = 'route-foot-orthographic-mixed-change-first-surface-v1'
CHANGES = ('removed','added')


@dataclass(frozen=True)
class DiagnosticChannel:
    method_field: str
    coverage_field: str
    methods: tuple
    changes: Callable | None
    sample_field: str
    evidence_field: str
    coordinate: str | None = 'box'
    units: str = 'boxes'
    fixed_side: str | None = None

    def samples(self, points, *, limit):
        selected = nsmallest(limit,points)
        if self.coordinate is None:
            return [dict(position=list(pos)) for pos in selected]
        return [dict(position=list(pos),**{self.coordinate:list(part)}) for pos,part in selected]

    def point(self, row):
        pos = tuple(row['position'])
        return pos if self.coordinate is None else (pos,tuple(row[self.coordinate]))


DIAGNOSTIC_CHANNELS = {
    'fixture': DiagnosticChannel('fixture_visibility_method','fixture_visibility',
        (LEGACY_DIAGNOSTIC_METHOD,DIAGNOSTIC_METHOD),fixture_changes,'fixture_samples','visible_fixtures'),
    'wall_outline': DiagnosticChannel('wall_outline_method','wall_outline_visibility',
        (WALL_OUTLINE_METHOD,),wall_outline_changes,'outline_samples','visible_outlines'),
    'half': DiagnosticChannel('shape_visibility_method','shape_visibility',
        (HALF_DIAGNOSTIC_METHOD,),same_block_changes,'half_samples','visible_shapes','half','half_cells'),
    'missing': DiagnosticChannel('visibility_method','change_visibility',
        (VISIBILITY_METHOD,),None,'block_samples','visible_reference',None,'blocks','removed'),
    'excess': DiagnosticChannel('visibility_method','change_visibility',
        (VISIBILITY_METHOD,),None,'block_samples','visible_additions',None,'blocks','added'),
}


def requested_channels(binding, *, default=None):
    """Resolve one channel or an explicitly ordered list with a shared camera budget."""
    if 'channels' in binding:
        names = binding['channels']
        if ('channel' in binding or binding.get('change')!='both' or not isinstance(names,list)
                or not 2<=len(names)<=len(DIAGNOSTIC_CHANNELS)):
            raise ValueError('A mixed follow-up needs two or more channels and change=both')
    else:
        names = [binding.get('channel',default)]
    if any(not isinstance(name,str) or name not in DIAGNOSTIC_CHANNELS for name in names) or len(set(names))!=len(names):
        raise ValueError('Unknown or duplicate follow-up channel')
    channels = {name:DIAGNOSTIC_CHANNELS[name] for name in names}
    if len(channels)==1:
        name,entry = next(iter(channels.items()))
        if entry.fixed_side and binding.get('change')!=entry.fixed_side:
            raise ValueError(f'{name} block follow-up needs change={entry.fixed_side}')
    return channels


def requested_sides(channel,direction):
    fixed = DIAGNOSTIC_CHANNELS[channel].fixed_side
    return (fixed,) if fixed else CHANGES if direction=='both' else (direction,)


@dataclass(frozen=True)
class Target:
    position: tuple
    half: tuple | None = None
    samples: tuple = ()
    box: tuple | None = None
    owners: frozenset = frozenset()
    outline: bool = False

    @property
    def center(self):
        if self.box is not None:
            return tuple(p+(self.box[i]+self.box[i+3])/2 for i,p in enumerate(self.position))
        offsets = (.5,)*3 if self.half is None else tuple(v*.5+.25 for v in self.half)
        return tuple(p+offset for p,offset in zip(self.position,offsets,strict=True))


@dataclass(frozen=True)
class BoundFixtureDiagnostic:
    channels: dict
    region: dict
    rows: list
    provenance: dict
    targets: list
    missed: dict
    priority_positions: dict
    inputs: dict
    checks: list
    sights: dict
    settings: dict


def _capture_filter(size,cuts,layer,walls):
    """Apply viewer filters to block owners, including fixtures that overhang."""
    lo,hi = [0,0,0],list(size)
    for cut in cuts:
        axis = 'xyz'.index(cut['axis'])
        if cut['removed_side']=='above':
            hi[axis] = min(hi[axis],cut['position'])
        else:
            lo[axis] = max(lo[axis],cut['position'])
    bounds = tuple(zip(lo,hi,strict=True))

    def includes(pos):
        return (all(lo<=p<hi for (lo,hi),p in zip(bounds,pos,strict=True))
                and (layer=='all' or ((pos in walls)==(layer=='walls'))))
    return includes


class _CaptureGeometry:
    def __init__(self,model,cuts,layer,walls):
        self.includes = _capture_filter(model.size,cuts,layer,walls)
        self.model = model

    def get(self,pos):
        return self.model.get(pos) if self.includes(pos) else AIR


def _local_box(box):
    if (not isinstance(box,list) or len(box)!=6
            or any(type(v) not in (int,float) or not 0<=v<=1 or not float(v*32).is_integer() for v in box)
            or any(lo>=hi for lo,hi in zip(box[:3],box[3:],strict=True))):
        raise ValueError('Camera target box needs six local coordinates on a thirty-second grid')
    return tuple(box)


def _outline_samples(pos, boxes):
    for box in boxes:
        center = [(lo+hi)/2 for lo,hi in zip(box[:3],box[3:],strict=True)]
        spans = [(hi-lo)/.5 for lo,hi in zip(box[:3],box[3:],strict=True)]
        for axis,sign in FACES.values():
            u,v = tuple(i for i in range(3) if i!=axis)
            for a,b in OFFSETS:
                p = np.array(center)+pos
                p[axis] = pos[axis]+box[axis+3*(sign>0)]
                p[u] += a*spans[u]
                p[v] += b*spans[v]
                yield p,axis,sign


def _verified_block_target(value):
    if effective(value)[1].get('waterlogged')=='true':
        return False
    cells,reason = collision_cells(value)
    return bool(fixture_outline_boxes(value) or cells and not reason)


def _targets(model, bounds, rows, owners_by_position=None, *, for_block_change=False):
    if not isinstance(rows,list) or not 1<=len(rows)<=MAX_TARGETS:
        raise ValueError('Camera plan requires one to sixty-four target cells')
    targets, seen = [], set()
    for raw in rows:
        if (not isinstance(raw,dict) or 'position' not in raw or raw.keys()-{'position','half','box'}
                or 'half' in raw and 'box' in raw):
            raise ValueError('Camera target needs a position and may state one occupied half or box')
        pos = point(raw['position'])
        if not model.in_bounds(pos) or not all(a<=p<=b for a,p,b in zip(bounds[0],pos,bounds[1])):
            raise ValueError('Camera target outside its region')
        half = point(raw['half']) if 'half' in raw else None
        box = _local_box(raw['box']) if 'box' in raw else None
        key = pos,half,box
        if key in seen or half is not None and any(v not in (0,1) for v in half):
            raise ValueError('Camera targets must be unique and use local half coordinates of zero or one')
        seen.add(key)
        if box is not None:
            owners = world_box_owners(model.get,pos,box)
            if owners_by_position is not None:
                owners &= owners_by_position[pos]
            if not owners:
                raise ValueError(f'Camera target box is not fully covered by verified occupancy at {pos}')
            targets.append(Target(pos,box=box,owners=owners))
            continue
        value = model.get(pos)
        if for_block_change and (outline:=fixture_outline_boxes(value)):
            targets.append(Target(pos,samples=tuple(_outline_samples(pos,outline)),outline=True))
            continue
        cells, reason = collision_cells(value)
        if reason or not cells or effective(value)[1].get('waterlogged')=='true' or (
                half is not None and half not in cells):
            raise ValueError(f'Camera target lacks verified dry half-grid geometry at {pos}')
        samples = []
        for cell in cells if half is None else (half,):
            for axis,sign in FACES.values():
                adjacent = tuple(v+sign if i==axis else v for i,v in enumerate(cell))
                if adjacent in cells:
                    continue
                u,v = tuple(i for i in range(3) if i!=axis)
                for x,z in OFFSETS:
                    p = [base+offset*.5+.25 for base,offset in zip(pos,cell)]
                    p[axis] += sign*.25
                    p[u] += x
                    p[v] += z
                    samples.append((np.array(p),axis,sign))
        targets.append(Target(pos,half,tuple(samples)))
    return targets


def _camera(foot, target, corners):
    eye = np.array(foot)+[0,EYE_HEIGHT,0]
    delta = np.asarray(target)-eye
    length = np.linalg.norm(delta)
    if not 1.25<=length<=24:
        return None
    up = [0,0,-1] if abs(delta[1])/length>.97 else [0,1,0]
    camera = dict(eye=eye.tolist(),target=target,up=up,projection='orthographic')
    axes = _camera_axes(camera)
    forward,right,down = axes
    if np.any((corners-eye)@forward<=NEAR):
        return None
    screen = corners - target
    width,height = FRAME
    ortho = max(16, 2*np.max(np.abs(screen@down))+.5, (2*np.max(np.abs(screen@right))+.5)*height/width)
    if ortho>height/2:
        return None
    camera['ortho_height'] = round(float(ortho),5)
    return camera,axes


def _trace_target(model, camera, axes, target):
    if target.box is not None:
        return _trace_fixture(model,camera,axes,target)
    pos,half,samples = target.position,target.half,target.samples
    forward,right,down = axes
    eye = np.asarray(camera['eye'])
    width,height = FRAME
    scale = height/camera['ortho_height']
    for sample,axis,sign in samples:
        if sign*forward[axis]>=-1e-7:
            continue
        offset = sample-eye
        depth = float(offset@forward)
        if depth<=NEAR:
            continue
        u = floor(float(offset@right)*scale+width/2)
        v = floor(float(offset@down)*scale+height/2)
        if not (0<=u<width and 0<=v<height):
            continue
        origin = (eye+forward*NEAR+right*((u+.5-width/2)/scale)
                  +down*((v+.5-height/2)/scale))
        end = origin+forward*(depth-NEAR+.02)
        approach = trace_segment(model,eye,origin,through_glass=False)
        if approach['blocker'] is not None or approach['uncertain']:
            continue
        hit = trace_segment(model,origin,end,through_glass=False,include_overhang=target.outline)
        if hit['blocker']!=list(pos) or hit['uncertain'] or hit['hit_face'] not in FACES:
            continue
        if half is None:
            return True
        normal,side = FACES[hit['hit_face']]
        local = [point-base for point,base in zip(hit['hit_position'],pos)]
        local[normal] -= side*1e-5
        if tuple(floor(v*2) for v in local)==half:
            return True
    return False


def _trace_fixture(model,camera,axes,target):
    """Search the actual orthographic pixel grid across a thin difference box."""
    forward,right,down = axes
    eye = np.asarray(camera['eye'])
    width,height = FRAME
    scale = height/camera['ortho_height']
    world = _world_box(target.position,target.box)
    corners = np.array(list(product(*zip(world[:3],world[3:],strict=True))))-eye
    far = max(corners@forward)
    if far<=NEAR:
        return False
    x = (corners@right)*scale+width/2-.5
    y = (corners@down)*scale+height/2-.5
    u = range(max(0,ceil(min(x))),min(width,floor(max(x))+1))
    v = range(max(0,ceil(min(y))),min(height,floor(max(y))+1))
    center = float(x.mean()),float(y.mean())
    rays = sorted(product(u,v),key=lambda p:(p[0]-center[0])**2+(p[1]-center[1])**2)
    ray = forward*(far-NEAR+.02)
    for col,row in rays:
        origin = (eye+forward*NEAR+right*((col+.5-width/2)/scale)
                  +down*((row+.5-height/2)/scale))
        expected = _segment_box(origin,ray,world)
        if expected is None or expected[1] not in FACES:
            continue
        # Each orthographic pixel has its own origin. Check whether its
        # near clip crosses geometry along the ray rather than across the frame.
        near_clip = trace_segment(model,origin-forward*NEAR,origin,through_glass=False,include_overhang=True)
        if near_clip['blocker'] is not None or near_clip['uncertain']:
            continue
        hit = trace_segment(model,origin,origin+ray,through_glass=False,include_overhang=True)
        if (hit['blocker'] is None or tuple(hit['blocker']) not in target.owners
                or hit['uncertain'] or hit['hit_face']!=expected[1]):
            continue
        axis,sign = FACES[hit['hit_face']]
        point = hit['hit_position']
        epsilon = 1e-6
        if (abs(point[axis]-world[axis+3*(sign>0)])<=epsilon
                and all(world[i]+epsilon<point[i]<world[i+3]-epsilon for i in range(3) if i!=axis)):
            return True
    return False


def _pick(rows, limit, total, *, priority_masks=(), ready_masks=(), channel_masks=()):
    best, score = (), (0,0,0,0)
    for length in range(1,min(len(rows),limit)+1):
        for group in combinations(rows,length):
            mask = 0
            for row in group:
                mask |= row['mask']
            rank = (sum(bool(mask & channel) for channel in channel_masks),
                    sum(all(mask & side for side in group) for group in ready_masks),
                    sum(bool(mask & priority) for priority in priority_masks),mask.bit_count())
            if rank>score:
                best,score = group,rank
                if rank[-1]==total:
                    return best
    return best


def _feet(rows):
    if not isinstance(rows,list) or not 1<=len(rows)<=16:
        raise ValueError('Camera plan needs one to sixteen route anchors')
    if any(not isinstance(row,list) or len(row)!=3 or any(type(v) not in (int,float) or not isfinite(v) for v in row)
           for row in rows):
        raise ValueError('Route anchors need finite XYZ foot positions')
    return rows


def _paired_captures(workspace, report, *, include_blocks, recapture):
    """Bind the two frames to their model hashes, matched camera and render settings."""
    surface = report.get('geometry_surface','atlas')
    if not isinstance(surface,str) or surface not in GEOMETRY_SCOPES:
        raise ValueError('Unknown diagnostic surface')
    captures,checks = [],[]
    inputs = {}
    for name in ('reference','candidate'):
        record = report[name+'_input']
        manifest = {key:record[key] for key in ('manifest','sha256')}
        capture_source = {}
        frame,view,layer_checks = _capture(workspace,manifest,report['view'],surface=surface,
                                           include_blocks=include_blocks,capture_source=capture_source)
        if (any(view.get(key)!=record.get(key) for key in ('source_sha256','geometry_sha256','lighting','lighting_options'))
                or not _camera_matches(view['camera'],report['camera'])
                or report['size']!=[view['width'],view['height']]
                or report['pixels_per_block']!=_scale(view)):
            raise ValueError('Diagnostic source, camera or capture settings changed')
        captures.append((frame,view,capture_source['wall_positions']))
        checks.extend(layer_checks)
        if recapture:
            capture_source.update({key:view[key] for key in ('source_sha256','geometry_sha256','quality')})
            capture_source['settings'] = {key:view['requested_view'][key]
                                          for key in ('lighting','lighting_options','cuts','layer')
                                          if key in view['requested_view']}
            inputs[name] = capture_source
    (reference,view,_),(candidate,other,_) = captures
    if (reference.size!=candidate.size or any(view.get(key)!=other.get(key)
            for key in ('width','height','quality','pixel_ratio','cuts','layer'))):
        raise ValueError('Diagnostic needs matched captures')
    return captures,checks,inputs


def _diagnostic_targets(work, binding, *, recapture=False, known_visible=(), per_position=False):
    required = {'report','sha256','region','change'}
    if (not isinstance(binding,dict) or not required<=binding.keys() or binding.keys()-required-{'channel','channels'}
            or binding['change'] not in (*CHANGES,'both') or not isinstance(binding['region'],str)):
        raise ValueError('Fixture diagnostic needs a report binding, region and signed change')
    channels = requested_channels(binding,default='fixture')
    mixed = len(channels)>1
    path = _workspace_path(work.workspace,binding['report'])
    report = _json(path,binding['sha256'])
    if (not isinstance(report,dict) or report.get('kind')!='nbtcreator-detail-diagnostics'
            or report.get('schema_version')!=1
            or any(report.get(entry.method_field) not in entry.methods for entry in channels.values())):
        raise ValueError('Fixture diagnostic needs a paired fixture visibility report')
    captures,checks,inputs = _paired_captures(work.workspace,report,include_blocks=True,recapture=recapture)
    (reference,view,_),(candidate,_,_) = captures
    surface = report.get('geometry_surface','atlas')
    direction = binding['change']
    source_side = 'removed' if direction=='removed' else 'added'
    frames = dict(zip(CHANGES,captures,strict=True))
    frame,meta,_ = frames[source_side]
    if (meta['source_sha256']!=work.source_sha256 or tuple(work.model.size)!=tuple(frame.size)
            or frame.block_states!=work.model.blocks):
        raise ValueError('Camera source must match the selected side of the fixture diagnostic')
    width,height = report['size']
    regions = verified_regions(report['regions'],width,height,reference.size,view=view)
    selected = [(region,row) for region,row in zip(regions,report['regions'],strict=True)
                if region['id']==binding['region']]
    if len(selected)!=1:
        raise ValueError('Fixture diagnostic region was not found')
    region,row = selected[0]
    mask = {'ignore':report['ignore']} if report.get('ignore') is not None else {}
    valid,_ = _valid_pixels(work.workspace,mask,width,height,checks)
    if not mixed:
        name, = channels
        by_side = (known_visible or {}) if direction=='both' else {direction:known_visible}
        known_visible = {name:by_side}
    known_visible = known_visible or {}
    cuts,layer = meta.get('cuts',[]),meta.get('layer','all')
    settings = dict(cuts=cuts,layer=layer) if cuts or layer!='all' else {}
    models = {source_side:work.model}
    if direction=='both':
        models['removed'] = Volume(reference.size)
        models['removed'].blocks = reference.block_states
    sights = {}
    for side,model in models.items():
        _,_,walls = frames[side]
        if layer!='all' and walls is None:
            raise ValueError('Fixture diagnostic is missing the bound render layer membership')
        sights[side] = _CaptureGeometry(model,cuts,layer,walls) if settings else model

    scopes,unknown = {},0
    for name,entry in channels.items():
        changes,exact,measured_unknown = _followup_coverage(entry,region,reference,candidate,view,valid,report,row)
        unknown += measured_unknown
        for side in requested_sides(name,direction):
            scopes[(name,side)] = _signed_scope(entry,models[side],sights[side],settings,side,exact[side],changes,
                known_visible.get(name,{}).get(side,()),per_position)
    limits = _share_target_budget({key:len(s['eligible']) for key,s in scopes.items()})
    rows,targets = [],[]
    for key,scope in scopes.items():
        name,side = key
        entry = channels[name]
        batch = _batch_samples(entry,scope['eligible'],scope['priority'],limits[key])
        values = _targets(models[side],region['bounds'],batch,scope['owners'],
                          for_block_change=entry.coordinate is None) if batch else []
        rows.extend(_labeled_samples(batch,key,mixed,direction=='both'))
        targets.extend((key,target) for target in values)
    provenance = dict(binding, report=path.relative_to(work.workspace).as_posix(), source_view=report['view'],
                      source_geometry_surface=surface,
                      previously_unseen=sum(len(s['missed']) for s in scopes.values()),
                      deferred_targets=sum(len(s['eligible']) for s in scopes.values())-len(rows),
                      unverified_positions=unknown+sum(len(s['unsupported']) for s in scopes.values()))
    unsupported = set().union(*(scope['unsupported'] for scope in scopes.values()))
    if unsupported:
        provenance['unverified_examples'] = [list(pos) for pos in nsmallest(8,unsupported)]
    if settings:
        filtered = [row for key,s in scopes.items() for row in _labeled_samples(
                    channels[key[0]].samples(s['filtered'],limit=8),key,mixed,direction=='both')]
        provenance.update(capture_filter=settings,filtered_targets=sum(len(s['filtered']) for s in scopes.values()),
                          filtered_examples=filtered[:8])
    return BoundFixtureDiagnostic(channels,region,rows,provenance,targets,
        {key:s['missed'] for key,s in scopes.items()},{key:s['priority'] for key,s in scopes.items()},
        inputs,checks,sights,settings)


def _followup_coverage(entry,region,reference,candidate,view,valid,report,row):
    exact = {}
    if entry.coordinate is None:
        changes = occupancy_changes(reference,candidate)
        measured = change_visibility(region,reference,candidate,valid,changes,exact=exact)
        bounds = region['bounds']
        source,after = reference.block_states,candidate.block_states
        if entry.fixed_side=='removed':
            eligible = missing_positions(source,after,bounds,MAX_SHIFT_BLOCKS)
        else:
            moved = translated_components(source,after,bounds,MAX_SHIFT_BLOCKS)
            eligible = excess_positions(source,after,bounds,moved)
        changed,observed = exact[entry.fixed_side]
        exact[entry.fixed_side] = changed&eligible,observed
    else:
        changes = entry.changes(reference.block_states,candidate.block_states)
        args = region,reference,candidate,valid,changes,view,_camera_axes(view['camera']),_scale(view)
        measured = (measure_half(*args,exact=exact) if entry.coordinate=='half'
                    else measure_fixture(*args,exact=exact,method=report[entry.method_field]))
    if measured!=row.get(entry.coverage_field):
        raise ValueError('Fixture visibility does not match the bound render evidence')
    return changes,exact,measured.get('unverified_positions',0)


def _labeled_samples(samples,key,mixed,signed):
    name,side = key
    if mixed:
        return [dict(row,channel=name,change=side) for row in samples]
    return [dict(row,change=side) for row in samples] if signed else samples


def _share_target_budget(capacity):
    limits = dict.fromkeys(capacity,0)
    remaining = MAX_TARGETS
    while remaining:
        pending = [key for key,available in capacity.items() if limits[key]<available]
        if not pending:
            break
        for key in pending[:remaining]:
            limits[key] += 1
        remaining -= min(remaining,len(pending))
    return limits


def _signed_scope(entry,model,sight,settings,direction,samples,changes,known,per_position):
    changed,observed = samples
    by_block = entry.coordinate is None
    by_half = entry.coordinate=='half'
    confirmed = observed|set(known)
    missed = changed-confirmed
    confirmed_positions = {pos for pos,_ in confirmed} if by_half else set()
    if by_half and per_position:
        # The repair gate needs one real changed half per block and side.
        missed = {sample for sample in missed if sample[0] not in confirmed_positions}
    owners = ({pos:source for pos,(_,source) in changes[direction].items()} if entry.coordinate=='box' else None)
    eligible = missed
    if settings and by_block:
        eligible = {pos for pos in missed if sight.includes(pos)}
    elif settings and by_half:
        eligible = {point for point in missed if sight.includes(point[0])}
    elif settings:
        visible = {pos:{owner for owner in source if sight.includes(owner)} for pos,source in owners.items()}
        eligible = {(pos,box) for pos,box in missed if visible[pos] and (
            visible[pos]==owners[pos] or world_box_owners(model.get,pos,box)&visible[pos])}
        owners = visible
    filtered = missed-eligible
    unsupported = {pos for pos in eligible if not _verified_block_target(model.get(pos))} if by_block else set()
    eligible = eligible-unsupported
    priority = frozenset(missed) if by_block else frozenset(
        {pos for pos,_ in missed}-confirmed_positions if by_half else ())
    return dict(owners=owners,missed=missed,eligible=eligible,unsupported=unsupported,priority=priority,filtered=filtered)


def _batch_samples(entry,eligible,priority,limit):
    if priority and len(eligible)>limit:
        anchors = {}
        for sample in sorted(eligible):
            if sample[0] in priority:
                anchors.setdefault(sample[0],sample)
        first = list(anchors.values())[:limit]
        eligible = first+nsmallest(limit-len(first),eligible-set(first))
    return entry.samples(eligible,limit=limit)


def _rank_stands(locator,center,fractional):
    nearest = sorted(locator,key=lambda p:(dist((p[0],p[1]+EYE_HEIGHT,p[2]),center),p))
    if not fractional:
        return nearest[:MAX_STANDS]
    # Closest stands can crowd out a view from the far side of a long room.
    # Interleave occupied azimuth sectors, preserving distance order within each.
    counts = [0]*8
    ranked = []
    for foot in nearest:
        angle = atan2(foot[2]-center[2],foot[0]-center[0])
        sector = floor((angle%tau)*len(counts)/tau)%len(counts)
        ranked.append((counts[sector],len(ranked),foot))
        counts[sector] += 1
    return [foot for _,_,foot in nsmallest(MAX_STANDS,ranked)]


def _bounds(targets):
    columns = tuple(zip(*(target.position for target in targets),strict=True))
    return tuple(min(axis) for axis in columns),tuple(max(axis) for axis in columns)


def _frame_groups(targets):
    """Separate distant target sets while retaining the option of one wide shot."""
    stack = [targets]
    local = []
    while stack:
        group = stack.pop()
        lo,hi = _bounds(group)
        spans = tuple(b-a+1 for a,b in zip(lo,hi,strict=True))
        axis = max(range(3),key=spans.__getitem__)
        if spans[axis]<=LOCAL_FRAME_SPAN:
            local.append(group)
            continue
        order = sorted(group,key=lambda target:target.center[axis])
        # Prefer cutting empty space. Balance the groups where distances tie.
        split = max(range(1,len(order)),key=lambda i:(
            order[i].center[axis]-order[i-1].center[axis],min(i,len(order)-i)))
        stack.extend((order[split:],order[:split]))
    frames = local+[targets] if len(local)>1 else list(local)
    # Nearby faces can open to different sides of a doorway. Keep separate
    # aims available even when their positions fit in a single local frame.
    for group in local:
        positions = {}
        for target in group:
            positions.setdefault(target.position,[]).append(target)
        if len(positions)>1:
            frames.extend(positions.values())
    return frames


def _framed_stands(locator,targets,bounds,fractional):
    center = [sum(values)/len(targets) for values in zip(*(target.center for target in targets),strict=True)]
    corners = np.array(list(product(*((a,b+1) for a,b in zip(*bounds,strict=True)))))
    for foot in _rank_stands(locator,center,fractional):
        prepared = _camera(foot,center,corners)
        yield foot,bounds,prepared


def _view_probes(locator,targets,bounds,fractional):
    if not targets:
        return [],0
    if not fractional:
        return list(_framed_stands(locator,targets,bounds,False)),1
    groups = _frame_groups(targets)
    pending = [_framed_stands(locator,group,_bounds(group),True) for group in groups]
    # Share the same ray-tracing budget across local and overview compositions.
    # An invalid camera pose has no rays to check and consumes no probe.
    active = deque(((foot,box,pose) for foot,box,pose in group if pose is not None) for group in pending)
    probes = []
    while active and len(probes)<MAX_STANDS:
        group = active.popleft()
        probe = next(group,None)
        if probe is not None:
            probes.append(probe)
            active.append(group)
    return probes,len(groups)


def plan_camera_request(workspace, request, *, routing=None, allow_stand=None, known_visible=(),
                        reserved_views=(), baseline_capture=None):
    workspace = require_creative_workspace(workspace)
    if isinstance(request,dict) and 'alignment_diagnostic' in request:
        from nbt_review.alignment_followup import alignment_followup
        return alignment_followup(workspace,request)
    if isinstance(request,dict) and 'projection_diagnostic' in request:
        from nbt_review.projection_followup import reframe_request
        return reframe_request(workspace,request)
    if isinstance(request,dict) and 'relief_diagnostic' in request:
        from nbt_review.relief_followup import relief_followup
        return relief_followup(workspace,request)
    if isinstance(request,dict) and 'cohort_diagnostic' in request:
        from nbt_review.cohort_followup import cohort_followup
        return cohort_followup(workspace,request)
    required = {'source','source_sha256','anchors'}
    if (not isinstance(request,dict) or not required<=request.keys()
            or request.keys()-required-{'max_views'} not in (
                {'bounds','targets'},{'fixture_diagnostic'},{'fixture_diagnostic','output'})):
        raise ValueError('Invalid supplemental camera request fields')
    destination = _destination(workspace,request) if 'output' in request else None
    limit = request.get('max_views',2)
    if type(limit) is not int or not 1<=limit<=4:
        raise ValueError('Camera plan must allow one to four captures')
    source = _workspace_path(workspace,request['source'])
    supplied_hash = request['source_sha256']
    if not isinstance(supplied_hash,str) or len(supplied_hash)!=64 or any(c not in '0123456789abcdef' for c in supplied_hash):
        raise ValueError('Camera plan requires a source SHA256')
    work = WorkingModel.open(workspace,source,source_sha256=supplied_hash)
    diagnostic = None
    if 'fixture_diagnostic' in request:
        diagnostic = _diagnostic_targets(work,request['fixture_diagnostic'],recapture=destination is not None,
                                         known_visible=known_visible,per_position=baseline_capture is not None)
        bounds,rows = diagnostic.region['bounds'],diagnostic.rows
    else:
        bounds,rows = request['bounds'],request['targets']
    if not isinstance(bounds,list) or len(bounds)!=2:
        raise ValueError('Camera plan needs two XYZ region corners')
    lo,hi = map(point,bounds)
    if not all(work.model.in_bounds(p) for p in (lo,hi)) or any(a>b for a,b in zip(lo,hi)):
        raise ValueError('Camera region outside the source model')
    channels = diagnostic.channels if diagnostic else {}
    mixed = len(channels)>1
    if diagnostic:
        signed_targets = diagnostic.targets
        sights = diagnostic.sights
    else:
        signed_targets = [((None,None),target) for target in _targets(work.model,(lo,hi),rows)]
        sights = {None:work.model}
    targets = [target for _,target in signed_targets]
    anchors = _feet(request['anchors'])
    routing = work if routing is None else routing
    if routing.context.get('start') is None:
        raise ValueError('Camera planning requires a declared entrance foot position')
    walked = (check_routes(routing.model,routing.context['start'],anchors) if targets else
              dict(route_geometry_supported=True,targets=[],search_limit_reached=False))
    if not walked['route_geometry_supported']:
        raise ValueError('Camera planning requires verified walking collision geometry')
    reachable = [row for row in walked['targets'] if row['reachable']]
    locator = sorted({tuple(p) for row in reachable for p in row['path'] if allow_stand is None or allow_stand(p)})
    fractional = diagnostic is not None or any(target.box is not None for target in targets)
    settings = diagnostic.settings if diagnostic else {}
    probes,group_count = _view_probes(locator,targets,(lo,hi),fractional)
    views, unique = [], set()
    checked = []
    for foot,framing,prepared in probes:
        checked.append(foot)
        if prepared is None:
            continue
        camera, axes = prepared
        hits = [i for i,((_,side),target) in enumerate(signed_targets) if _trace_target(sights[side],camera,axes,target)]
        mask = sum(1<<i for i in hits)
        if mask and mask not in unique:
            unique.add(mask)
            views.append(dict(mask=mask,feet=list(foot),camera=camera,framing=framing))
            if fractional and len(hits)==len(targets):
                break
    priority_masks,channel_masks = {},{}
    if diagnostic:
        for i,((name,side),target) in enumerate(signed_targets):
            if mixed:
                channel_masks[name] = channel_masks.get(name,0)|(1<<i)
            if target.position in diagnostic.priority_positions[name,side]:
                key = name,side,target.position
                priority_masks[key] = priority_masks.get(key,0)|(1<<i)
    ready_masks = []
    if diagnostic and len(diagnostic.missed)>1:
        needed = {}
        for (name,side),positions in diagnostic.priority_positions.items():
            for pos in positions:
                needed.setdefault((name,pos),[]).append(priority_masks.get((name,side,pos),0))
        ready_masks = [group for group in needed.values() if all(group)]
    selected = _pick(views,limit,len(targets),priority_masks=tuple(priority_masks.values()),
                     ready_masks=ready_masks,channel_masks=tuple(channel_masks.values()))
    cameras, predicted = [], set()
    reserved = set(reserved_views)
    source_view = diagnostic.provenance['source_view'] if diagnostic else None
    reserved.add(source_view)
    names = (f'followup_{i}' for i in range(1,len(reserved)+len(selected)+1))
    for name,row in zip((name for name in names if name not in reserved),selected):
        cameras.append(dict(id=name,role='从原走线补拍局部变化',**row['camera'],**settings))
        hits = {i for i in range(len(targets)) if (row['mask']>>i)&1}
        predicted.update(hits)
    work._unchanged()
    if mixed:
        method = JOINT_METHOD
    elif 'missing' in channels:
        method = MISSING_METHOD
    elif 'excess' in channels:
        method = EXCESS_METHOD
    elif 'half' in channels:
        method = HALF_METHOD
    else:
        method = FIXTURE_METHOD if fractional else ORDINARY_METHOD
    result = dict(kind='nbtcreator-followup-cameras',source_sha256=supplied_hash,
                frame_width=FRAME[0],frame_height=FRAME[1],method=method,
                cameras=cameras,selection=[dict(view=camera['id'],feet=row['feet'],
                         estimated_targets=[rows[i] for i in range(len(targets))
                                            if (row['mask']>>i)&1])
                                        for camera,row in zip(cameras,selected,strict=True)],
                estimated_visible=len(predicted),unresolved=[target for i,target in enumerate(rows)
                                                              if i not in predicted],
                route=dict(reachable_anchors=len(reachable),anchors=len(anchors),stand_locations=len(locator),
                           checked_stands=len(set(checked)),
                           search_limit_reached=walked['search_limit_reached']),
                measured_by_render=False)
    if fractional:
        result['geometry_surface'] = (diagnostic.provenance['source_geometry_surface']
                                      if baseline_capture is not None or mixed or (
                                          diagnostic and diagnostic.provenance.get('channel') in (
                                              'wall_outline','half','missing','excess'))
                                      else 'glazing')
        result['route'].update(framing_groups=group_count,checked_views=len(checked))
        if targets:
            result['capture_bounds'] = [list(corner) for corner in _bounds(targets)]
        for selection,row in zip(result['selection'],selected,strict=True):
            selection['framing_bounds'] = [list(corner) for corner in row['framing']]
    if diagnostic is not None:
        result['fixture_diagnostic'] = diagnostic.provenance
    if destination is not None:
        from nbt_review.fixture_followup import recapture_fixtures
        return recapture_fixtures(work, destination, result, diagnostic, baseline_capture=baseline_capture)
    return result
