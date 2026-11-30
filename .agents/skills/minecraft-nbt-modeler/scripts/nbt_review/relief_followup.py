"""Recover missing fine-depth evidence by comparing actual paired captures."""
from math import atan2, cos, hypot, radians, sin
from pathlib import Path

import numpy as np

from nbt_composition.large_assembly import _workspace_path
from nbt_composition.object_scene import atomic
from nbt_review.blind_review import _json, _render
from nbt_review.detail_diagnostics import (
    GEOMETRY_SCOPES, _destination, _scale, _valid_pixels, compare_detail, projected_footprint, verified_regions,
)
from nbt_review.detail_relief import FINE_METHOD, fine_relief, placement_options
from nbt_review.fixture_followup import _capture_pair, _encode
from nbt_review.followup_camera import _paired_captures
from nbt_review.projection_followup import MAX_FRAME_SIDE, _fit, _verify_inputs
from nbt_review.reference_views import IDENTIFIER, _hash


METHOD = 'bound-orthographic-fine-relief-view-search-v1'
ANGLES = ((-24,0),(24,0),(0,18),(0,-18))


def validate_fine_band(band):
    if (not isinstance(band,list) or any(type(value) not in (int,float) for value in band)
            or band not in FINE_METHOD['scale_ranges_blocks']):
        raise ValueError('近尺度补拍须选择 0.25–0.5 格或 0.5–1 格频带')


def _poses(view,bounds,limit,gap,reserved,*,angles=ANGLES):
    camera = view['camera']
    center = (np.asarray(bounds[0])+np.asarray(bounds[1])+1)/2
    dx,dy,dz = np.asarray(camera['eye'])-np.asarray(camera['target'])
    yaw,pitch = atan2(dz,dx),atan2(dy,hypot(dx,dz))
    distance = float(np.linalg.norm([dx,dy,dz]))
    scale = max(20,_scale(view))
    side = MAX_FRAME_SIDE
    # Pixel limits are recoverable by magnifying in the same direction.
    angles = ((0,0),*angles) if gap=='insufficient_pixel_span' else angles
    seen,poses = set(),[]
    names = (f'relief_{i}' for i in range(1,len(angles)+len(reserved)+1))
    names = (name for name in names if name not in reserved)
    for rotate,tilt in angles:
        a = yaw+radians(rotate)
        p = min(radians(82),max(radians(-82),pitch+radians(tilt)))
        direction = np.array([cos(a)*cos(p),sin(p),sin(a)*cos(p)])
        key = tuple(np.round(direction,8))
        if key in seen:
            continue
        seen.add(key)
        up = camera['up']
        if np.linalg.norm(np.cross(direction,up))<.01:
            up = [0,1,0] if abs(direction[1])<.95 else [0,0,1]
        basis = dict(camera,eye=(center+direction*distance).tolist(),target=center.tolist(),
                     up=up,ortho_height=side/scale)
        pose,_,_ = _fit(dict(view,camera=basis,width=side,height=side),bounds)
        if pose is None:
            continue
        poses.append(dict(pose,id=next(names),role='近尺度几何复验'))
        if len(poses)==limit:
            break
    return poses


def _band(profile,scale):
    return next(row for row in profile['bands'] if row['scale_blocks']==scale)


def relief_followup(workspace,request,*,baseline_capture=None,reserved_views=()):
    binding = request['relief_diagnostic']
    limit = request.get('max_views',4)
    if (request.keys()-{'relief_diagnostic','max_views','output'}
            or type(limit) is not int or not 1<=limit<=4 or not isinstance(binding,dict)
            or set(binding)!={'report','sha256','region','band'} or not isinstance(binding['region'],str)
            or not IDENTIFIER.fullmatch(binding['region'])):
        raise ValueError('近尺度补拍须绑定诊断、区域与已知频带，试拍额度为一至四个机位')
    validate_fine_band(binding['band'])
    destination = _destination(workspace,request) if 'output' in request else None
    path = _workspace_path(workspace,binding['report'])
    report = _json(path,binding['sha256'])
    if (not isinstance(report,dict) or report.get('kind')!='nbtcreator-detail-diagnostics'
            or report.get('schema_version')!=1 or report.get('approval_created') is not False
            or report.get('fine_relief_method')!=FINE_METHOD):
        raise ValueError('近尺度补拍需要带真实深度的成对模型诊断')
    surface = report.get('geometry_surface','atlas')
    if not isinstance(surface,str) or surface not in GEOMETRY_SCOPES or report.get('geometry_scope')!=GEOMETRY_SCOPES[surface]:
        raise ValueError('近尺度补拍的几何表面模式无效')
    captures,checks,inputs = _paired_captures(workspace,report,include_blocks=False,recapture=True)
    (reference,view,_),(candidate,_,_) = captures
    width,height = report['size']
    regions = verified_regions(report['regions'],width,height,reference.size,view=view)
    selected = [(region,row) for region,row in zip(regions,report['regions'],strict=True) if region['id']==binding['region']]
    if len(selected)!=1 or 'projected_crop' not in selected[0][0]:
        raise ValueError('近尺度补拍须使用自动裁框的诊断区域')
    region,row = selected[0]
    ignore = {'ignore':report['ignore']} if report.get('ignore') is not None else {}
    valid,_ = _valid_pixels(workspace,ignore,width,height,checks)
    options = placement_options(report)
    current = fine_relief((reference,candidate),valid,region,_scale(view),
                          footprint=projected_footprint(region,view),placement=bool(options))
    if current!=row.get('fine_relief'):
        raise ValueError('近尺度起伏与原绑定深度实图重新计算结果不一致')
    band = _band(current,binding['band'])
    cameras = []
    if band['status']!='inconclusive' and not region['projection_clipped']:
        status = 'already_measured'
    elif ignore:
        status = 'pixel_mask_needs_rebinding'
    else:
        reserved = set(reserved_views)|{report['view']}
        cameras = _poses(view,region['bounds'],limit,band.get('coverage_gap'),reserved)
        status = 'planned' if cameras else 'no_suitable_view'
    plan = dict(kind='nbtcreator-followup-cameras',method=METHOD,status=status,geometry_surface=surface,
        frame_width=MAX_FRAME_SIDE,frame_height=MAX_FRAME_SIDE,cameras=cameras,measured_by_render=False,
        approval_created=False,relief_diagnostic=dict(binding,report=path.relative_to(workspace).as_posix(),
            source_view=report['view'],bounds=region['bounds'],before=band),**options)
    if destination is None:
        _verify_inputs(workspace,binding,path,inputs,checks)
        return plan
    return _execute(workspace,destination,plan,region,binding,path,inputs,checks,baseline_capture)


def _execute(workspace,destination,plan,region,binding,path,inputs,checks,baseline_capture):
    destination.mkdir(parents=True)
    views,renders = [],{}
    if plan['cameras']:
        for camera in plan['cameras']:
            view = camera['id']
            # A separate set of manifests keeps the chosen angle directly bindable.
            folder = destination/'captures'/view
            folder.mkdir(parents=True)
            bindings = _capture_pair(workspace,folder,dict(plan,cameras=[camera]),inputs)
            compared = compare_detail(workspace,dict(**bindings,view=view,geometry_surface=plan['geometry_surface'],
                regions=[{key:region[key] for key in ('id','bounds')}],output=str(destination/'diagnostics'/view),
                relief_objective=plan.get('relief_objective')))
            row, = compared['regions']
            diagnostic = dict(report=Path(compared['report']).relative_to(workspace).as_posix(),
                              sha256=compared['report_sha256'])
            views.append(dict(view=view,band=_band(row['fine_relief'],binding['band']),
                              projection_clipped=row['projection_clipped'],diagnostic=diagnostic,
                              renders=bindings,contributed_fine_band=False))
        for row in views:
            for render in row['renders'].values():
                _render(workspace,render)
            _json(workspace/row['diagnostic']['report'],row['diagnostic']['sha256'])
    eligible = [row for row in views if not row['projection_clipped'] and row['band']['status']!='inconclusive']
    selected = max(eligible,key=lambda row:(row['band']['coverage'],row['band']['samples']),default=None)
    if selected:
        if baseline_capture is not None:
            camera = next(row for row in plan['cameras'] if row['id']==selected['view'])
            folder = destination/'baseline'/selected['view']
            folder.mkdir(parents=True)
            # The baseline is needed only for the view attached to supervision.
            extra = _capture_pair(workspace,folder,dict(plan,cameras=[camera]),dict(baseline=baseline_capture))
            _render(workspace,extra['baseline'])
            selected['renders'].update(extra)
        selected['contributed_fine_band'] = True
        renders = selected['renders']
    status = 'complete' if selected else 'unresolved' if views else plan['status']
    measurement = dict(status=status,selected_view=selected['view'] if selected else None,views=views)
    _verify_inputs(workspace,binding,path,inputs,checks)
    record = dict(plan,schema_version=1,measured_by_render=bool(views),renders=renders,measurement=measurement)
    receipt = destination/'followup-report.json'
    raw = _encode(record)
    atomic(receipt,raw)
    return dict(record,report=receipt.relative_to(workspace).as_posix(),report_sha256=_hash(raw))
