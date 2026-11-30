"""Reframe unconfirmed translations and verify each proposed view against paired renders."""
from itertools import product
from math import cos, floor, radians, sin
from pathlib import Path

import numpy as np

from nbt_assembly import Volume
from nbt_building.support_contact import dry_contact_geometry
from nbt_composition.large_assembly import _workspace_path
from nbt_composition.object_scene import atomic
from nbt_review.blind_review import _json
from nbt_review.detail_diagnostics import (
    GEOMETRY_SCOPES, MAX_SHIFT_BLOCKS, _camera_axes, _destination, _scale, _valid_pixels,
    compare_detail, local_alignment, verified_regions,
)
from nbt_review.fixture_followup import _capture_pair, _encode
from nbt_review.followup_camera import FRAME, _CaptureGeometry, _paired_captures, _targets, _trace_target
from nbt_review.local_alignment import METHOD as DIAGNOSTIC_METHOD, component_key, movement_key, translated_components
from nbt_review.projection_followup import _verify_inputs
from nbt_review.reference_views import IDENTIFIER, _hash


METHOD = 'bound-translation-framing-and-first-surface-v1'
VIEW_ANGLES = ((0,0),(-90,0),(90,0),(-40,0),(40,0),(-75,0),(75,0),(0,-32),(0,32),(180,0))


def _envelope(points):
    coordinates = tuple(zip(*points,strict=True))
    return tuple(map(min,coordinates)),tuple(map(max,coordinates))


def _corners(bounds):
    return np.array(list(product(*((lo,hi+1) for lo,hi in zip(*bounds,strict=True)))))


def _proposals(bounds,view):
    camera = view['camera']
    origin,side,down = _camera_axes(camera)
    corners = _corners(bounds)
    center = corners.mean(axis=0)
    old_distance = float(np.linalg.norm(np.subtract(camera['target'],camera['eye'])))
    near,far = (view['detail_buffers'][key] for key in ('near','far'))
    scale = _scale(view)
    width,height = FRAME
    for index,(yaw,pitch) in enumerate(VIEW_ANGLES):
        yaw,pitch = radians(yaw),radians(pitch)
        direction = (origin*cos(yaw)+side*sin(yaw))*cos(pitch)-down*sin(pitch)
        depth = max(abs((corners-center)@direction))
        minimum,maximum = near+depth+.5,far-depth-.5
        if minimum>maximum:
            continue
        distance = min(max(old_distance,minimum),maximum)
        up = camera['up'] if abs(float(direction@camera['up']))<.98 else side.tolist()
        pose = dict(eye=(center-distance*direction).tolist(),target=center.tolist(),up=up,projection='orthographic')
        axes = _camera_axes(pose)
        x,y = (float(np.ptp(corners@axis)) for axis in axes[1:])
        needed = max(height/scale,height*x/(width-8),height*y/(height-8))
        usable_scale = floor(height/needed+1e-8)
        if usable_scale>=2:
            pose['ortho_height'] = height/usable_scale
            yield index,pose,axes


def _representatives(model,points,bounds):
    extrema = {fn(points,key=lambda p:(p[axis],p)) for axis in range(3) for fn in (min,max)}
    rows = [dict(position=list(p)) for p in sorted(extrema) if dry_contact_geometry(model.get(p))]
    return _targets(model,bounds,rows) if rows else ()


def _plan_views(components,sights,view,limit,region,reserved):
    if not components:
        return [],[]
    bounds = {key:_envelope(old|new) for key,(_,old,new) in components.items()}
    sample = {key:tuple(_representatives(sight.model,points,region['bounds'])
                       for sight,points in zip(sights,(old,new),strict=True))
              for key,(_,old,new) in components.items()}
    frames = list(dict.fromkeys([*bounds.values(),_envelope(p for corners in bounds.values() for p in corners)]))
    proposals = []
    width,height = FRAME
    for framing in frames:
        for index,camera,axes in _proposals(framing,view):
            _,right,down = axes
            scale = height/camera['ortho_height']
            estimates = {}
            for key,box in bounds.items():
                shape = _corners(box)-camera['target']
                delta = scale*np.array([right@key[0],down@key[0]])
                if (max(abs(shape@right))*scale>width/2-2 or max(abs(shape@down))*scale>height/2-2
                        or np.linalg.norm(delta)<=max(1,round(.125*scale))):
                    continue
                fractions = [sum(_trace_target(sight,camera,axes,target) for target in group)/max(1,len(group))
                             for sight,group in zip(sights,sample[key],strict=True)]
                support = min(fractions)
                stable = support>0 and max(abs(delta-np.round(delta)))<=.12
                estimates[key] = stable,support
            if estimates:
                proposals.append((index,camera,estimates))
    remaining,selected,selection = set(components),[],[]
    names = (f"{view['id'][:45]}-alignment-{i}" for i in range(1,len(reserved)+limit+1))
    available_names = (name for name in names if name not in reserved)

    def rank(row):
        index,camera,estimates = row
        coverage = [value for key,value in estimates.items() if key in remaining]
        return (sum(stable for stable,_ in coverage),sum(amount>=.5 for _,amount in coverage),len(coverage),
                sum(amount for _,amount in coverage),-index,1/camera['ortho_height'])

    while proposals and remaining and len(selected)<limit:
        best = max(proposals,key=rank)
        proposals.remove(best)
        _,camera,estimates = best
        relevant = remaining&estimates.keys()
        if not relevant:
            break
        predicted = {key for key in relevant if estimates[key][0] or estimates[key][1]>=.5}
        covered = predicted or relevant
        remaining.difference_update(covered)
        name = next(available_names)
        selected.append(dict(camera,id=name,role='局部位移补拍'))
        selection.append((name,predicted,relevant))
    return selected,selection


def alignment_followup(workspace, request, *, known_confirmed=(), reserved_views=(), baseline_capture=None):
    binding = request['alignment_diagnostic']
    limit = request.get('max_views',2)
    if (request.keys()-{'alignment_diagnostic','max_views','output'} or type(limit) is not int or not 1<=limit<=4
            or not isinstance(binding,dict) or set(binding)!={'report','sha256','region'}
            or not isinstance(binding['region'],str) or not IDENTIFIER.fullmatch(binding['region'])):
        raise ValueError('位移补拍需要诊断哈希、区域与一至四张补拍额度')
    destination = _destination(workspace,request) if 'output' in request else None
    path = _workspace_path(workspace,binding['report'])
    report = _json(path,binding['sha256'])
    if (not isinstance(report,dict) or report.get('kind')!='nbtcreator-detail-diagnostics'
            or report.get('schema_version')!=1 or report.get('approval_created') is not False
            or report.get('local_alignment_method')!=DIAGNOSTIC_METHOD):
        raise ValueError('位移补拍需要成对模型的局部位移诊断')
    surface = report.get('geometry_surface','atlas')
    if not isinstance(surface,str) or report.get('geometry_scope')!=GEOMETRY_SCOPES.get(surface):
        raise ValueError('位移补拍的几何表面模式无效')
    captures,checks,inputs = _paired_captures(workspace,report,include_blocks=True,recapture=True)
    (reference,view,_),(candidate,_,_) = captures
    width,height = report['size']
    regions = verified_regions(report['regions'],width,height,reference.size,view=view)
    selected = [(region,row) for region,row in zip(regions,report['regions'],strict=True) if region['id']==binding['region']]
    if len(selected)!=1:
        raise ValueError('位移补拍缺少登记区域')
    region,row = selected[0]
    mask = {'ignore':report['ignore']} if report.get('ignore') is not None else {}
    valid,_ = _valid_pixels(workspace,mask,width,height,checks)
    scale = _scale(view)
    measured = local_alignment(region,reference,candidate,valid,_camera_axes(view['camera']),scale,max(1,round(.125*scale)))
    if measured!=row.get('local_alignment'):
        raise ValueError('局部位移与原绑定实图重新计算结果不一致')
    records = {movement_key(move):move for move in measured['translations'] if move['basis']=='modeled_blocks'}
    missing = {key for key,move in records.items() if move['visual_confirmation']!='confirmed'}-set(known_confirmed)
    exact = {component_key(*group):group for group in translated_components(
        reference.block_states,candidate.block_states,region['bounds'],MAX_SHIFT_BLOCKS)}
    components = {key:exact[key] for key in records if key in missing}
    order = {key:i+1 for i,key in enumerate(records)}
    cameras,selection = [],[]
    if not records or measured['truncated']:
        status = 'modeled_components_required'
    elif not missing:
        status = 'already_confirmed'
    elif mask:
        status = 'pixel_mask_needs_rebinding'
    else:
        sights = []
        for frame,meta,walls in captures:
            layer = meta.get('layer','all')
            if layer!='all' and walls is None:
                raise ValueError('位移补拍缺少原诊断的墙层归属')
            model = Volume(frame.size)
            model.blocks = frame.block_states
            sights.append(_CaptureGeometry(model,meta.get('cuts',[]),layer,walls))
        cameras,selection = _plan_views(components,sights,view,limit,region,set(reserved_views))
        status = 'planned' if cameras else 'no_suitable_view'
    plan = dict(kind='nbtcreator-followup-cameras',method=METHOD,status=status,geometry_surface=surface,
        frame_width=FRAME[0],frame_height=FRAME[1],cameras=cameras,measured_by_render=False,approval_created=False,
        alignment_diagnostic=dict(binding,report=path.relative_to(workspace).as_posix(),source_view=report['view']),
        unconfirmed_components=sorted(order[key] for key in missing),
        selection=[dict(view=name,estimated_components=sorted(order[key] for key in predicted),
                        framed_components=sorted(order[key] for key in framed)) for name,predicted,framed in selection])
    if destination is None:
        _verify_inputs(workspace,binding,path,inputs,checks)
        return plan

    destination.mkdir(parents=True)
    confirmed,views = set(),[]
    for camera in cameras:
        name = camera['id']
        # One manifest per target image also works with the supervisor's
        # separately registered reference-image binding for each view.
        folder = destination/'captures'/name
        folder.mkdir(parents=True)
        captures_to_render = dict(inputs,baseline=baseline_capture) if baseline_capture is not None else inputs
        renders = _capture_pair(workspace,folder,dict(plan,cameras=[camera]),captures_to_render)
        pair = {key:renders[key] for key in ('reference','candidate')}
        comparison = compare_detail(workspace,dict(**pair,view=name,geometry_surface=surface,
            regions=[{key:region[key] for key in ('id','bounds')}],output=str(destination/'diagnostics'/name)))
        seen = {movement_key(move) for move in comparison['regions'][0]['local_alignment']['translations']
                if move['basis']=='modeled_blocks' and move['visual_confirmation']=='confirmed'}
        recovered = seen&missing
        confirmed.update(recovered)
        views.append(dict(view=name,confirmed_components=sorted(order[key] for key in recovered),renders=renders,
            diagnostic=dict(report=Path(comparison['report']).relative_to(workspace).as_posix(),
                            sha256=comparison['report_sha256'])))
    remaining = missing-confirmed
    state = ('partial' if remaining else 'complete') if confirmed else ('unresolved' if cameras else status)
    _verify_inputs(workspace,binding,path,inputs,checks)
    record = dict(plan,schema_version=1,measured_by_render=bool(views),measurement=dict(status=state,
        new_confirmations=len(confirmed),remaining_components=sorted(order[key] for key in remaining),views=views))
    receipt = destination/'followup-report.json'
    raw = _encode(record)
    atomic(receipt,raw)
    return dict(record,report=receipt.relative_to(workspace).as_posix(),report_sha256=_hash(raw))
