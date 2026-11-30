"""Reframe a clipped, hash-bound orthographic diagnostic and replay its bands."""
from itertools import product
from math import ceil
from pathlib import Path

import numpy as np

from nbt_composition.large_assembly import _workspace_path
from nbt_composition.object_scene import atomic
from nbt_review.blind_review import _json, _render
from nbt_review.detail_diagnostics import (
    GEOMETRY_SCOPES, _appearance, _bytes, _camera_axes, _destination, _scale, _valid_pixels,
    compare_detail, projected_footprint, verified_regions, visual_frames,
)
from nbt_review.detail_level import PROJECTED_METHOD, lighting_basis
from nbt_review.detail_relief import fine_relief, placement_options
from nbt_review.fixture_followup import _capture_pair, _encode
from nbt_review.followup_camera import _paired_captures
from nbt_review.reference_views import IDENTIFIER, _hash


METHOD = 'bound-orthographic-reframe-v1'
MARGIN_PIXELS = 2
MAX_FRAME_SIDE = 512


def _fit(view, bounds):
    """Keep the original view direction and retain its scale when the frame allows."""
    camera = view['camera']
    forward, right, down = _camera_axes(camera)
    lo, hi = np.asarray(bounds, dtype=float)
    center = (lo + hi + 1) / 2
    corners = np.array(list(product(*zip(lo, hi+1, strict=True)))) - center
    span_x, span_y = (float(np.ptp(corners @ axis)) for axis in (right, down))
    depth = float(np.max(np.abs(corners @ forward)))
    near, far = (view['detail_buffers'][key] for key in ('near','far'))
    min_distance, max_distance = near+depth+.5, far-depth-.5
    if min_distance > max_distance:
        return None, (view['width'],view['height']), 'depth_span_limit'
    distance = min(max(float((center-camera['eye'])@forward),min_distance),max_distance)

    scale = _scale(view)
    padding = 2*MARGIN_PIXELS
    width = min(MAX_FRAME_SIDE,max(view['width'],ceil(span_x*scale+padding)))
    height = min(MAX_FRAME_SIDE,max(view['height'],ceil(span_y*scale+padding)))
    ortho_height = max(height/scale, height*span_x/(width-padding), height*span_y/(height-padding))
    if ortho_height > height/2:
        return None, (width,height), 'framing_resolution_limit'
    pose = dict(camera, id='reframed_2' if view.get('id')=='reframed' else 'reframed',
                role='复验完整投影', eye=(center-forward*distance).tolist(),
                target=center.tolist(), ortho_height=ortho_height)
    return pose, (width,height), 'planned'


def _verify_inputs(workspace, binding, path, inputs, checks):
    for item in inputs.values():
        _render(workspace,item['binding'])
    for check in checks:
        _bytes(*check)
    _json(path,binding['sha256'])


def reframe_request(workspace, request):
    binding = request['projection_diagnostic']
    if (request.keys()-{'projection_diagnostic','output'} or not isinstance(binding,dict)
            or set(binding)!={'report','sha256','region'} or not isinstance(binding['region'],str)
            or not IDENTIFIER.fullmatch(binding['region'])):
        raise ValueError('投影补拍须绑定诊断报告、哈希和区域，可指定新输出目录')
    destination = _destination(workspace,request) if 'output' in request else None
    path = _workspace_path(workspace,binding['report'])
    report = _json(path,binding['sha256'])
    if (not isinstance(report,dict) or report.get('kind')!='nbtcreator-detail-diagnostics'
            or report.get('schema_version')!=1 or report.get('approval_created') is not False
            or report.get('projected_detail_level_method')!=PROJECTED_METHOD):
        raise ValueError('投影补拍需要带投影频带的成对模型诊断')
    surface = report.get('geometry_surface','atlas')
    if not isinstance(surface,str) or report.get('geometry_scope')!=GEOMETRY_SCOPES.get(surface):
        raise ValueError('投影补拍的几何表面模式无效')
    captures, checks, inputs = _paired_captures(workspace,report,include_blocks=False,recapture=True)
    (reference,view,_),(candidate,other,_) = captures
    width, height = report['size']
    regions = verified_regions(report['regions'],width,height,reference.size,view=view)
    selected = [(region,row) for region,row in zip(regions,report['regions'],strict=True)
                if region['id']==binding['region']]
    if len(selected)!=1 or 'projected_crop' not in selected[0][0]:
        raise ValueError('投影补拍须使用自动裁框的诊断区域')
    region, row = selected[0]
    ignore = {'ignore':report['ignore']} if report.get('ignore') is not None else {}
    valid, _ = _valid_pixels(workspace,ignore,width,height,checks)
    visible = visual_frames(reference,candidate)
    scale = _scale(view)
    appearance = _appearance(*visible,valid,scale)
    footprint = projected_footprint(region,view)
    original = appearance.projected_level(region,lighting_basis(view,other),visible,footprint,scale)
    if original!=row.get('projected_detail_level'):
        raise ValueError('投影频带与原绑定实图重新计算结果不一致')
    options = placement_options(report)
    if options and fine_relief((reference,candidate),valid,region,scale,footprint=footprint,
                               placement=True)!=row.get('fine_relief'):
        raise ValueError('近尺度起伏与原绑定深度实图重新计算结果不一致')

    camera = None
    if not region['projection_clipped']:
        status = 'already_framed'
    elif ignore:
        status = 'pixel_mask_needs_rebinding'
    else:
        camera, (width,height), status = _fit(view,region['bounds'])
    plan = dict(kind='nbtcreator-followup-cameras', method=METHOD, status=status,
                frame_width=width,frame_height=height,geometry_surface=surface,
                cameras=[camera] if camera else [],measured_by_render=False,approval_created=False,
                inputs={name:dict(binding=item['binding'],settings=item['settings'],quality=item['quality'])
                        for name,item in inputs.items()},
                projection_diagnostic=dict(binding,report=path.relative_to(workspace).as_posix(),
                    source_view=report['view'],bounds=region['bounds'],before=original,
                    projection_clipped=region['projection_clipped']),**options)
    if destination is None:
        _verify_inputs(workspace,binding,path,inputs,checks)
        return plan
    return _execute(workspace,destination,plan,region,binding,path,inputs,checks)


def _execute(workspace, destination, plan, region, binding, path, inputs, checks):
    destination.mkdir(parents=True)
    renders = {}
    measurement = dict(status=plan['status'])
    if plan['cameras']:
        renders = _capture_pair(workspace,destination,plan,inputs)
        camera, = plan['cameras']
        compared = compare_detail(workspace,dict(**renders,view=camera['id'],
            regions=[{key:region[key] for key in ('id','bounds')}],geometry_surface=plan['geometry_surface'],
            output=str(destination/'diagnostics'/camera['id']),relief_objective=plan.get('relief_objective')))
        new, = compared['regions']
        after = new['projected_detail_level']
        recovered = [band['scale_blocks'] for band in after['bands'] if band['status']=='measured']
        remaining = [dict(scale_blocks=band['scale_blocks'],reason=band['coverage_gap'])
                     for band in after['bands'] if band['status']=='inconclusive']
        status = 'complete' if not remaining else 'partial' if recovered else 'unresolved'
        diagnostic = dict(report=Path(compared['report']).relative_to(workspace).as_posix(),
                          sha256=compared['report_sha256'])
        measurement = dict(status=status,projection_clipped=new['projection_clipped'],after=after,
                           recovered_bands=recovered,remaining_bands=remaining,diagnostic=diagnostic)
        for render in renders.values():
            _render(workspace,render)
        _json(workspace/diagnostic['report'],diagnostic['sha256'])
    _verify_inputs(workspace,binding,path,inputs,checks)
    record = dict(plan,schema_version=1,measured_by_render=bool(renders),renders=renders,measurement=measurement)
    receipt = destination/'followup-report.json'
    raw = _encode(record)
    atomic(receipt,raw)
    return dict(record,report=receipt.relative_to(workspace).as_posix(),report_sha256=_hash(raw))
