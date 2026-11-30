
"""Re-score a cohort on fixed common evidence and retain the ordinary review reports."""
from hashlib import sha256

import numpy as np

from nbt_composition.large_assembly import require_creative_workspace
from nbt_review.blind_review import _camera_matches
from nbt_review.detail_diagnostics import (
    _bytes, _capture, _regions, _scale, _smooth_levels, _valid_pixels, compare_detail,
    hidden_changes, projected_footprint, region_pixels,
)
from nbt_review.detail_level import METHOD, SCALES, band_activity, compare_level, detail_radii, lighting_basis
from nbt_review.detail_relief import (
    FINE_MIN_RADIUS, FINE_SCALES, METHOD as RELIEF_METHOD, PLACEMENT_METHOD, PLACEMENT_OBJECTIVE,
    PROJECTED_METHOD, shared_relief,
)


RELIEF_ACTIONS = dict(less_relief='add_detail',more_relief='reduce_detail',different_scales='rebalance_scales')


def _review_actions(row,clipped):
    geometry = {region['id']:region for region in row['geometry_evidence']}
    unseen = {key for key,region in geometry.items() if hidden_changes(region)}
    excluded = clipped | unseen
    structure = [dict(region=score['id'],action=RELIEF_ACTIONS[score['status']],channel='relief',bands=score['bands'])
                 for score in row['relief']
                 if score['id'] not in excluded and score['status'] in RELIEF_ACTIONS
                 and geometry[score['id']]['regional_geometry']['status']=='shape_changed']
    appearance = [dict(region=score['id'],action='review_appearance',channel='appearance',bands=score['bands'],
                       modeled_geometry=geometry[score['id']]['regional_geometry']['status'])
                  for score in row['detail_level']
                  if score['id'] not in excluded and score['status'] not in ('matched','inconclusive')]
    return structure,appearance,unseen


def shared_detail_levels(frames,visible,scale,*,sample_counts=False,baseline_masks=None,masks_out=None):
    """Use one visible and readable mask per band for reference and every candidate."""
    common = visible.copy()
    for frame in frames:
        common &= frame.visible
    radius = detail_radii(SCALES,scale)
    luma = [frame.rgb @ np.array([.2126, .7152, .0722]) / 255 for frame in frames]
    levels = _smooth_levels(luma, common, radius, 'reflect')
    measured = [[] for _ in frames[1:]]
    masks = []
    for index,(low,high) in enumerate(zip(levels,levels[1:])):
        support = common & low[1] & high[1]
        bands = [band_activity((low[0][0], low_candidate), (high[0][0], high_candidate), support)
                 for low_candidate, high_candidate in zip(low[0][1:], high[0][1:])]
        shared = np.logical_and.reduce([band[2] for band in bands])
        if baseline_masks is not None:
            shared &= baseline_masks[index]
        if masks_out is not None:
            masks_out.append(shared)
        masks.append(sha256(shared.tobytes()).hexdigest())
        for result, (reference, candidate, _) in zip(measured, bands):
            result.append((reference, candidate, shared))
    profiles = [compare_level(bands, common, 'same_render_lighting') for bands in measured]
    if sample_counts:
        for profile,bands in zip(profiles,measured,strict=True):
            for row,(_,_,shared) in zip(profile['bands'],bands,strict=True):
                row['samples'] = int(shared.sum())
    return profiles,masks


def _placement_frontiers(regions, rows):
    hidden = {region['id'] for row in rows for region in row['geometry_evidence'] if hidden_changes(region)}
    frontiers = []
    for index, region in enumerate(regions):
        key = region['id']
        vectors = {row['id']: [band['placement']['mean_absolute_delta_blocks']
                              for band in row['fine_relief'][index]['bands']] for row in rows}
        result = dict(id=key, status='incomplete_common_evidence', frontier=[])
        if region.get('projection_clipped'):
            result['reason'] = 'projection_clipped'
        elif key in hidden:
            result['reason'] = 'hidden_geometry_changes'
        elif any(None in vector for vector in vectors.values()):
            result['reason'] = 'insufficient_band_evidence'
        else:
            result.update(status='comparable', frontier=sorted(
                name for name, own in vectors.items()
                if not any(all(a <= b for a, b in zip(other, own)) and other != own
                           for other in vectors.values())))
        frontiers.append(result)
    return frontiers


def prepare_detail_candidates(workspace, request, *, paired_baseline=False):
    """Capture a bound view and write its ordinary pair reports once."""
    workspace = require_creative_workspace(workspace)
    objective = request.get('relief_objective')
    if objective not in (None, PLACEMENT_OBJECTIVE):
        raise ValueError('Unknown detail relief objective')
    candidates = request['candidates']
    if not 1 <= len(candidates) <= 3 or len({row['id'] for row in candidates}) != len(candidates):
        raise ValueError('Expected 1 to 3 unique detail candidates')
    if any(not row.get('validation', {}).get('block_states') or not row['validation'].get('bounds')
           for row in candidates):
        raise ValueError('Detail comparison requires validated geometry candidates')
    view_id = request['view']
    reference, view, checks = _capture(workspace, request['reference'], view_id)
    width, height = view['width'], view['height']
    scale = _scale(view)
    valid, ignore = _valid_pixels(workspace, request, width, height, checks)
    regions = _regions(request['regions'], width, height, reference.size, view=view)
    frames, rows = [reference], []
    for row in candidates:
        frame, meta, candidate_checks = _capture(workspace, row['render'], view_id)
        if (reference.size != frame.size or not _camera_matches(view['camera'], meta['camera'])
                or any(view.get(key) != meta.get(key)
                       for key in ('width', 'height', 'quality', 'pixel_ratio', 'cuts', 'layer'))):
            raise ValueError('Detail cohort requires the same bound camera and render configuration')
        if row['source_sha256'] != meta['source_sha256']:
            raise ValueError('Detail candidate render source has changed')
        checks.extend(candidate_checks)
        frames.append(frame)
        args = dict(reference=request['reference'], candidate=row['render'], view=view_id, regions=request['regions'],
                    output=row['output'])
        if objective:
            args['relief_objective'] = objective
        if ignore:
            args['ignore'] = ignore
        report = compare_detail(workspace, args)
        rows.append(dict(id=row['id'], candidate_sha256=row['candidate_sha256'], shape_sha256=row['shape_sha256'],
                         basis=lighting_basis(view, meta), report=report['report'], report_sha256=report['report_sha256'],
                         geometry_evidence=[dict(id=item['id'], status=item['status'], location=item['location'],
                                                 change_visibility=item['change_visibility'],
                                                 shape_visibility=item['shape_visibility'],
                                                 fixture_visibility=item['fixture_visibility'],
                                                 regional_geometry=item['regional_geometry'])
                                            for item in report['regions']]))
        if paired_baseline:
            for geometry,item in zip(rows[-1]['geometry_evidence'],report['regions'],strict=True):
                if 'wall_outline_visibility' in item:
                    geometry['wall_outline_visibility'] = item['wall_outline_visibility']
    return dict(view_id=view_id,view=view,reference=request['reference'],regions=regions,scale=scale,
                valid=valid,ignore=ignore,objective=objective,paired_baseline=paired_baseline,
                frames=frames,rows=rows,checks=checks)


def verify_detail_capture(prepared):
    for check in prepared['checks']:
        _bytes(*check)


def score_detail_candidates(prepared, *, candidate_ids=None):
    """Recalculate evidence on the selected captures without rewriting the pair reports."""
    captured = prepared['rows']
    selected = set(row['id'] for row in captured) if candidate_ids is None else set(candidate_ids)
    if not selected or not selected<={row['id'] for row in captured}:
        raise ValueError('Detail comparison needs a nonempty subset of the captured candidates')
    paired_baseline = prepared['paired_baseline']
    if paired_baseline and captured[0]['id'] not in selected:
        raise ValueError('Detail evidence requires the captured baseline')
    frames = [prepared['frames'][0]]
    rows = []
    for row,frame in zip(captured,prepared['frames'][1:],strict=True):
        if row['id'] in selected:
            rows.append(dict(row,detail_level=[],relief=[]))
            frames.append(frame)
    regions,view,scale,valid = (prepared[key] for key in ('regions','view','scale','valid'))
    comparable = all(row['basis'] == 'same_render_lighting' for row in rows)
    scope = dict(view=prepared['view_id'],reference=prepared['reference'],regions=regions,method=METHOD,
                 ignore=prepared['ignore'],shared_band_masks={},status='comparable' if comparable else 'different_lighting')
    relief_method = PROJECTED_METHOD if any('projected_crop' in region for region in regions) else RELIEF_METHOD
    relief_scope = dict(method=relief_method, shared_ray_masks={})
    placement_scope = dict(method=PLACEMENT_METHOD, shared_ray_masks={}) if prepared['objective'] else None
    pair = dict(detail_level={},fine_relief={}) if paired_baseline else None
    if placement_scope is not None:
        for row in rows:
            row['fine_relief'] = []
    for region in regions:
        footprint = projected_footprint(region, view)
        scores, masks = shared_relief(frames, valid, region, scale, footprint=footprint)
        relief_scope['shared_ray_masks'][region['id']] = masks
        for row, score in zip(rows, scores):
            row['relief'].append(dict(id=region['id'], **score))
        if placement_scope is not None:
            scores, masks = shared_relief(frames, valid, region, scale, footprint=footprint,
                                          scales=FINE_SCALES, minimum_radius=FINE_MIN_RADIUS, placement=True)
            placement_scope['shared_ray_masks'][region['id']] = masks
            for row, score in zip(rows, scores):
                row['fine_relief'].append(dict(id=region['id'], **score))
            if pair is not None:
                baseline, original_masks = shared_relief(frames[:2],valid,region,scale,footprint=footprint,
                    scales=FINE_SCALES,minimum_radius=FINE_MIN_RADIUS,placement=True)
                pair['fine_relief'][region['id']] = dict(bands=baseline[0]['bands'],masks=original_masks)
    if comparable:
        for region in regions:
            x0, y0, x1, y1 = region['crop']
            crop = np.s_[y0:y1, x0:x1]
            bounded = [type(frame)(frame.rgb[crop], None, None, None, frame.visible[crop], frame.size) for frame in frames]
            baseline_masks = None
            if pair is not None:
                baseline_masks = []
                available = region_pixels(frames[:2],valid[crop],region)
                baseline,original_masks = shared_detail_levels(bounded[:2],available,scale,
                    sample_counts=True,masks_out=baseline_masks)
                pair['detail_level'][region['id']] = dict(bands=baseline[0]['bands'],masks=original_masks)
            scores, masks = shared_detail_levels(bounded,region_pixels(frames,valid[crop],region),scale,
                                                 sample_counts=paired_baseline,baseline_masks=baseline_masks)
            scope['shared_band_masks'][region['id']] = masks
            for row, score in zip(rows, scores):
                row['detail_level'].append(dict(id=region['id'], **score))
        if (any(region.get('projection_clipped') for region in regions) or
                any(band['status'] == 'inconclusive' for row in rows for score in row['detail_level']
                    for band in score.get('bands', []))):
            scope['status'] = 'incomplete_common_evidence'
    clipped = {region['id'] for region in regions if region.get('projection_clipped')}
    for row in rows:
        structure,appearance,unseen = _review_actions(row,clipped)
        if unseen and scope['status'] == 'comparable':
            scope['status'] = 'incomplete_common_evidence'
        row['suggested_actions'] = structure
        row['appearance_actions'] = appearance
    result = dict(candidates=rows, comparison_scope=scope, relief_scope=relief_scope, approval_created=False)
    if placement_scope is not None:
        placement_scope['regions'] = _placement_frontiers(regions, rows)
        result['relief_placement_scope'] = placement_scope
    if pair is not None:
        result['paired_baseline'] = pair
    return result


def review_detail_candidates(workspace,request,*,paired_baseline=False):
    """A trusted caller binds the cohort's manifests to its verified geometry candidates."""
    prepared = prepare_detail_candidates(workspace,request,paired_baseline=paired_baseline)
    result = score_detail_candidates(prepared)
    verify_detail_capture(prepared)
    return result
