"""Compare rendered material variants on one shared, geometry-preserving footprint."""
import json

import numpy as np

from nbt_building.detail_occupancy import box_difference, equivalent_geometry
from nbt_collision import fixture_outline_boxes
from nbt_composition.large_assembly import require_creative_workspace
from nbt_composition.object_scene import atomic
from nbt_model import AIR
from nbt_review.blind_review import _camera_matches, _render
from nbt_review.color_distance import block_color_errors
from nbt_review.detail_cohort_review import MIN_RETAINED_SUPPORT
from nbt_review.detail_diagnostics import (
    GEOMETRY_SCOPES, _bytes, _capture, _destination, _regions, _scale, _valid_pixels,
    projected_footprint, region_pixels, shared_projected_levels,
)
from nbt_review.detail_level import (
    MIN_COVERAGE, PLACEMENT_METHOD, PROJECTED_METHOD, PROJECTED_SCALES, lighting_basis,
    qualified_block_samples, retained_block_samples,
)
from nbt_review.reference_views import IDENTIFIER, _hash
from nbt_review.surface_texture import texture_profiles


SURFACE_DEPTH_TOLERANCE = 1/32
COLOR_METRIC = 'shared-first-surface-mean-deltae-ok-v1'
JOINT_METRIC = 'joint-first-surface-color-texture-v1'


def checked_material_geometry(reference,candidate):
    """A changed block must preserve exact occupancy and any known fixture outline."""
    for pos in sorted(reference.keys()|candidate.keys()):
        old,new = reference.get(pos,AIR),candidate.get(pos,AIR)
        if old==new:
            continue
        equivalent = equivalent_geometry(old,new)
        if equivalent is not True:
            return 'shape_changed' if equivalent is False else 'unverified',list(pos)
        outlines = fixture_outline_boxes(old),fixture_outline_boxes(new)
        if outlines[0]!=outlines[1]:
            if not all(outlines):
                return 'unverified',list(pos)
            if box_difference(*outlines)!=((),()):
                return 'outline_changed',list(pos)
    return 'shape_equivalent',None


def shared_material_hits(frames,valid,region,footprint):
    x0,y0,x1,y1 = region['crop']
    crop = np.s_[y0:y1,x0:x1]
    common = region_pixels(frames,valid[crop],region) & footprint & frames[0].visible[crop]
    depth,owners = frames[0].depth[crop],frames[0].blocks[crop]
    for frame in frames[1:]:
        common &= frame.visible[crop]
        common &= np.all(frame.blocks[crop]==owners,axis=-1)
        common &= np.abs(frame.depth[crop]-depth)<=SURFACE_DEPTH_TOLERANCE
    return common


def pareto_frontier(scores):
    return [key for key,errors in scores.items() if not any(
        other!=errors and all(a<=b for a,b in zip(other,errors,strict=True)) for other in scores.values())]


def _cohort_color(pictures,rows,valid,region,view,checkpoint,targets,*,joint_bands=()):
    x0,y0,x1,y1 = region['crop']
    crop = np.s_[y0:y1,x0:x1]
    footprint = projected_footprint(region,view)
    owners = pictures[0].blocks[crop]
    common = shared_material_hits(pictures,valid,region,footprint)
    baseline = common
    anchor = None
    if checkpoint is not None:
        anchor = next((index for index,row in enumerate(rows,1) if row['id']==checkpoint),None)
        if anchor is None:
            return dict(region=region['id'],status='incomplete_common_evidence',profiles=[],frontier=[],
                        color_scope=dict(reason='baseline_unmeasured'))
        baseline = shared_material_hits((pictures[0],pictures[anchor]),valid,region,footprint)
    original,counts = qualified_block_samples(owners,baseline)
    scope,kept,reason = retained_block_samples(owners,original,counts,common&original,MIN_RETAINED_SUPPORT)
    eligible = int(footprint.sum())
    coverage = scope['shared_samples']/eligible if eligible else 0
    if region['projection_clipped']:
        reason = 'projection_clipped'
    elif reason is None and coverage<MIN_COVERAGE:
        reason = 'insufficient_shared_surface'
    scope.update(coverage=round(coverage,4),reason=reason,minimum_retained_support=MIN_RETAINED_SUPPORT)
    result = dict(region=region['id'],status='incomplete_common_evidence',profiles=[],frontier=[],color_scope=scope)
    rgb = [frame.rgb[crop] for frame in pictures]
    texture = []
    if joint_bands:
        texture = texture_profiles(rgb,owners,baseline,common,footprint,_scale(view),
            region['projection_clipped'],joint_bands,MIN_RETAINED_SUPPORT,anchor=anchor)
        result['texture_scopes'] = [dict(row['support'],band=row['band']) for row in texture]
    if reason or any(row['support']['reason'] for row in texture):
        return result
    positions,counts,measures = block_color_errors(rgb,owners,kept)
    scores = {}
    for index,(row,(error,errors)) in enumerate(zip(rows,measures,strict=True)):
        blocks = [dict(position=pos.tolist(),samples=int(samples),error=round(float(value),4))
                  for pos,samples,value in zip(positions,counts,errors,strict=True)
                  if checkpoint is not None or targets is None or tuple(pos) in targets]
        entry = dict(id=row['id'],color_error=round(error,4),block_errors=blocks)
        if texture:
            entry['texture'] = []
            for item in texture:
                profile = item['profiles'][index]
                observed = [block for block in profile['block_errors'] if checkpoint is not None
                            or targets is None or tuple(block['position']) in targets]
                entry['texture'].append(dict(band=item['band'],error=profile['mean_absolute_delta'],block_errors=observed))
        scores[row['id']] = (entry['color_error'],*(band['error'] for band in entry.get('texture',())))
        result['profiles'].append(entry)
    result.update(status='single_eligible_candidate' if len(rows)==1 else 'ranked',
                  frontier=pareto_frontier(scores))
    return result


def _cohort_measure(reference,frames,rows,valid,region,view,scale,bands,objective,*,placement_targets=None,checkpoint=None):
    eligible = [(frame,row) for frame,row in zip(frames,rows,strict=True) if row['eligible']]
    result = dict(region=region['id'],status='no_eligible_candidates',profiles=[],frontier=[],
                  shared_band_masks=[])
    if not eligible:
        if objective in ('color','joint'):
            result['color_scope'] = dict(reason='no_eligible_candidates')
        if objective=='joint':
            result['texture_scopes'] = []
        return result
    pictures = [frame.visual or frame for frame in (reference,*(frame for frame,_ in eligible))]
    if objective in ('color','joint'):
        combined = _cohort_color(pictures,[row for _,row in eligible],valid,region,view,checkpoint,placement_targets,
                                 joint_bands=bands if objective=='joint' else ())
        if objective=='joint':
            combined.setdefault('texture_scopes',[])
        return combined
    x0,y0,x1,y1 = region['crop']
    crop = np.s_[y0:y1,x0:x1]
    footprint = projected_footprint(region,view)
    common = shared_material_hits(pictures,valid,region,footprint)
    luma = [frame.rgb[crop] @ np.array([.2126,.7152,.0722])/255 for frame in pictures]
    profiles,masks = shared_projected_levels(luma,common,footprint,scale,
        basis='same_render_lighting',clipped=region['projection_clipped'],
        owners=pictures[0].blocks[crop] if objective=='placement' else None,placement_bands=bands,
        placement_targets=placement_targets)
    available = list(zip(PROJECTED_SCALES,PROJECTED_SCALES[1:]))
    indices = [available.index(tuple(band)) for band in bands]
    result['shared_band_masks'] = [dict(scale_blocks=bands[i],sha256=masks[index]) for i,index in enumerate(indices)]
    costs = {}
    for (frame,row),profile in zip(eligible,profiles,strict=True):
        selected = [profile['bands'][index] for index in indices]
        entry = dict(id=row['id'],bands=selected)
        if all(band['status']=='measured' for band in selected):
            entry['absolute_errors'] = [abs(band['delta']) for band in selected]
        if objective=='placement' and all(band.get('placement',{}).get('status')=='measured' for band in selected):
            entry['placement_errors'] = [band['placement']['mean_absolute_delta'] for band in selected]
        for band in selected:
            for hotspot in band.get('placement',{}).get('hotspots',()):
                pos = tuple(hotspot['position'])
                old,new = reference.block_states.get(pos,AIR),frame.block_states.get(pos,AIR)
                hotspot.update(reference_state=old,candidate_state=new,block_state_changed=old!=new)
        score = entry.get('placement_errors' if objective=='placement' else 'absolute_errors')
        if score is not None:
            costs[row['id']] = score
        result['profiles'].append(entry)
    if len(costs)!=len(eligible):
        result['status'] = 'incomplete_common_evidence'
    elif len(eligible)==1:
        result['status'] = 'single_eligible_candidate'
    else:
        result['status'] = 'ranked'
        result['frontier'] = [key for key,errors in costs.items()
                              if not any(other!=errors and all(a<=b for a,b in zip(other,errors,strict=True))
                                         for other in costs.values())]
    return result


def compare_materials(workspace,request,*,checkpoint=None,placement_targets=None):
    workspace = require_creative_workspace(workspace)
    required = {'reference','candidates','view','regions'}
    if not isinstance(request,dict) or not required<=request.keys()<=required|{
            'bands','output','ignore','geometry_surface','objective'}:
        raise ValueError('材质比较需要参考、候选渲染、机位与世界范围')
    objective = request.get('objective','level')
    if objective not in ('level','placement','color','joint'):
        raise ValueError('材质比较目标须为 level、placement、color 或 joint')
    proposed = request['candidates']
    collection_limit = 4 if checkpoint is not None else 3
    if (not isinstance(proposed,list) or not 1<=len(proposed)<=collection_limit
            or any(not isinstance(row,dict) or set(row)!={'id','render'} or not isinstance(row['id'],str)
                   or not IDENTIFIER.fullmatch(row['id']) for row in proposed)
            or len({row['id'] for row in proposed})!=len(proposed)):
        raise ValueError('材质比较需要一至三个唯一候选')
    allowed = [list(pair) for pair in zip(PROJECTED_SCALES,PROJECTED_SCALES[1:])]
    bands = [] if objective=='color' else request.get('bands',[[.5,1]])
    if objective=='color' and 'bands' in request:
        raise ValueError('色差目标直接使用共同像素，无须指定频带')
    if objective!='color' and (not isinstance(bands,list) or not bands
            or any(not isinstance(band,list) or any(type(n) not in (int,float) for n in band)
                   or band not in allowed for band in bands)
            or len({tuple(band) for band in bands})!=len(bands)):
        raise ValueError('材质比较须指定有效且不重复的投影频带')
    surface = request.get('geometry_surface','atlas')
    if not isinstance(surface,str) or surface not in GEOMETRY_SCOPES:
        raise ValueError('材质比较的几何表面模式无效')
    destination = _destination(workspace,request) if 'output' in request else None
    name = request['view']
    anchor = {}
    reference,view,checks = _capture(workspace,request['reference'],name,surface=surface,include_blocks=True,
                                     capture_source=anchor)
    width,height = view['width'],view['height']
    scale = _scale(view)
    regions = _regions(request['regions'],width,height,reference.size,view=view)
    if any('projected_crop' not in row for row in regions):
        raise ValueError('材质比较区域须使用世界范围自动裁框')
    valid,ignore = _valid_pixels(workspace,request,width,height,checks)
    captures = []
    for item in proposed:
        bound = {}
        candidate,meta,checked = _capture(workspace,item['render'],name,surface=surface,include_blocks=True,
                                           capture_source=bound)
        if (reference.size!=candidate.size or not _camera_matches(view['camera'],meta['camera'])
                or any(view.get(key)!=meta.get(key) for key in ('width','height','quality','pixel_ratio','cuts','layer'))):
            raise ValueError('材质比较须使用同一机位、画幅、剖切和图层')
        checks.extend(checked)
        captures.append((item,candidate,meta,bound))
    geometry,walls = reference.block_states,anchor['wall_positions']
    if checkpoint is not None:
        _,frame,_,bound = next(row for row in captures if row[0]['id']==checkpoint)
        geometry,walls = frame.block_states,bound['wall_positions']
    frames,rows = [],[]
    for item,candidate,meta,bound in captures:
        state,pos = checked_material_geometry(geometry,candidate.block_states)
        memberships = walls,bound['wall_positions']
        layers = ('unverified' if any(value is None for value in memberships) else
                  'equivalent' if memberships[0]==memberships[1] else 'changed')
        layers_match = layers=='equivalent' or (layers=='unverified' and view.get('layer','all')=='all')
        light = lighting_basis(view,meta)
        eligible = state=='shape_equivalent' and layers_match and light=='same_render_lighting'
        frames.append(candidate)
        rows.append(dict(item,source_sha256=meta['source_sha256'],geometry=state,first_changed_position=pos,
                         basis=light,wall_membership=layers,eligible=eligible))
    measurements = [_cohort_measure(reference,frames,rows,valid,region,view,scale,bands,objective,
                                   placement_targets=placement_targets,checkpoint=checkpoint) for region in regions]
    for binding in (request['reference'],*(row['render'] for row in rows)):
        _render(workspace,binding)
    for check in checks:
        _bytes(*check)
    method = dict(metric=COLOR_METRIC if objective=='color' else JOINT_METRIC) if objective in (
        'color','joint') else PROJECTED_METHOD
    result = dict(kind='nbtcreator-material-comparison',schema_version=1,method=method,
        approval_created=False,geometry_surface=surface,view=name,camera=view['camera'],reference=request['reference'],
        reference_source_sha256=view['source_sha256'],bands=bands,ignore=ignore,regions=regions,
        candidates=rows,measurements=measurements,shared_surface_depth_tolerance_blocks=SURFACE_DEPTH_TOLERANCE)
    if 'objective' in request:
        result['objective'] = objective
    if objective=='placement':
        result['placement_method'] = PLACEMENT_METHOD
    if checkpoint is not None:
        result['geometry_anchor'] = checkpoint
    if destination is None:
        return result
    raw = (json.dumps(result,ensure_ascii=False,indent=2)+'\n').encode('utf8')
    destination.mkdir(parents=True)
    report = destination/'material-report.json'
    atomic(report,raw)
    return dict(result,report=report.relative_to(workspace).as_posix(),report_sha256=_hash(raw))
