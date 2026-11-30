"""Guard local geometry repairs against appearance drift on untouched surfaces."""

from math import isfinite

import numpy as np

from nbt_review.color_distance import block_color_errors
from nbt_review.detail_cohort_review import MIN_RETAINED_SUPPORT
from nbt_review.detail_diagnostics import _scale, projected_footprint
from nbt_review.detail_level import (
    MAX_LEVEL_DIFFERENCE, MIN_COVERAGE, PROJECTED_SCALES, lighting_basis,
    qualified_block_samples as _qualified_samples, retained_block_samples as _support_details,
)
from nbt_review.local_alignment import owned_pixels
from nbt_review.material_review import shared_material_hits
from nbt_review.surface_texture import texture_profiles


METHOD = 'unchanged-first-surface-texture-placement-v1'
COLOR_METHOD = 'unchanged-first-surface-mean-deltae-ok-v1'
BANDS = list(zip(PROJECTED_SCALES,PROJECTED_SCALES[1:]))


def appearance_guard(raw,views):
    if not isinstance(raw,dict) or set(raw)-{'bands','views','max_regression','max_color_regression'}:
        raise ValueError('外观复核须使用已有频带或色差退步上限')
    bands = raw.get('bands',[])
    color = 'max_color_regression' in raw
    if (not isinstance(bands,list) or len(bands)>len(BANDS) or (not bands and not color)
            or any(not isinstance(band,list) or any(type(v) not in (int,float) for v in band)
                   or tuple(band) not in BANDS for band in bands)
            or len({tuple(band) for band in bands})!=len(bands)):
        raise ValueError('外观复核频带须受支持且各不相同')
    selected = raw.get('views',views)
    if (not isinstance(selected,list) or not selected or any(not isinstance(view,str) or view not in views for view in selected)
            or len(set(selected))!=len(selected)):
        raise ValueError('外观复核只能使用本次登记试拍的机位')
    limit = raw.get('max_regression',MAX_LEVEL_DIFFERENCE)
    if type(limit) not in (int,float) or not isfinite(limit) or not 0<=limit<=1:
        raise ValueError('外观退步上限须介于 0 与 1')
    result = dict(method=METHOD,bands=bands,views=selected,max_regression=limit,
                  minimum_retained_support=MIN_RETAINED_SUPPORT)
    if color:
        tolerance = raw['max_color_regression']
        if type(tolerance) not in (int,float) or not isfinite(tolerance) or not 0<=tolerance<=1:
            raise ValueError('色差退步上限须介于 0 与 1')
        result.update(color_method=COLOR_METHOD,max_color_regression=tolerance)
    return result


def _texture_bands(rgb,owners,baseline,common,footprint,scale,clipped,guard):
    measured = texture_profiles(rgb,owners,baseline,common,footprint,scale,clipped,guard['bands'],
                                guard['minimum_retained_support'],anchor=1)
    result = []
    for row in measured:
        before,after = row['profiles']
        support = row['support']
        reason = support['reason']
        old_error,new_error = before.get('mean_absolute_delta'),after.get('mean_absolute_delta')
        increase = None if old_error is None or new_error is None else round(new_error-old_error,4)
        offsets = [dict(position=b['position'],samples=b['samples'],before_error=a['error'],after_error=b['error'],
                        error_increase=round(b['error']-a['error'],4))
                   for a,b in zip(before.get('block_errors',[]),after.get('block_errors',[]),strict=True)]
        worst = max((row['error_increase'] for row in offsets),default=None)
        regressions = [row for row in offsets if row['error_increase']>guard['max_regression']]
        status = ('incomplete_common_evidence' if reason else
                  'regressed' if regressions else 'within_limit')
        result.append(dict(support,band=row['band'],
                           status=status,reason=reason,before_error=old_error,after_error=new_error,
                           error_increase=increase,worst_block_increase=worst,regressed_blocks=len(regressions),
                           regressions=sorted(regressions,key=lambda row:(-row['error_increase'],row['position']))[:12]))
    return result


def _color_gate(rgb,owners,baseline,common,footprint,clipped,guard):
    original,original_counts = _qualified_samples(owners,baseline)
    report,kept,reason = _support_details(owners,original,original_counts,common&original,
                                         guard['minimum_retained_support'])
    area = int(footprint.sum())
    coverage = int(kept.sum())/area if area else 0.
    if clipped:
        reason = 'projection_clipped'
    elif reason is None and coverage<MIN_COVERAGE:
        reason = 'insufficient_shared_surface'
    report.update(method=COLOR_METHOD,coverage=round(coverage,4),reason=reason)
    if reason:
        return dict(report,status='incomplete_common_evidence')
    positions,counts,((old,old_block),(new,new_block)) = block_color_errors(rgb,owners,kept)
    increases = np.round(new_block-old_block,4)
    regressions = [dict(position=positions[i].tolist(),samples=int(counts[i]),before_error=round(float(old_block[i]),4),
                        after_error=round(float(new_block[i]),4),error_increase=float(increases[i]))
                   for i in np.flatnonzero(increases>guard['max_color_regression'])]
    return dict(report,status='regressed' if regressions else 'within_limit',
                before_error=round(old,4),after_error=round(new,4),
                worst_block_increase=float(increases.max()),regressed_blocks=len(regressions),
                regressions=sorted(regressions,key=lambda row:(-row['error_increase'],row['position']))[:12])


def inspect_repair_appearance(frames,metas,valid,region,positions,guard):
    """Use identical target, checkpoint and trial texels on the same blocks."""
    if any(lighting_basis(metas[0],meta)!='same_render_lighting' for meta in metas[1:]):
        return dict(status='incomplete_common_evidence',reason='lighting_mismatch',bands=[])
    view = metas[0]
    pictures = [frame.visual or frame for frame in frames]
    x0,y0,x1,y1 = region['crop']
    crop = np.s_[y0:y1,x0:x1]
    footprint = projected_footprint(region,view)
    outside_repairs = ~owned_pixels(pictures[0],positions,crop,valid)
    baseline = shared_material_hits(pictures[:2],valid,region,footprint) & outside_repairs
    common = shared_material_hits(pictures,valid,region,footprint) & outside_repairs
    owners = pictures[0].blocks[crop]
    rgb = [frame.rgb[crop] for frame in pictures]
    clipped = region['projection_clipped']
    bands = _texture_bands(rgb,owners,baseline,common,footprint,_scale(view),clipped,guard) if guard['bands'] else []
    statuses = {entry['status'] for entry in bands}
    color = None
    if 'max_color_regression' in guard:
        color = _color_gate(rgb,owners,baseline,common,footprint,clipped,guard)
        statuses.add(color['status'])
    outcome = ('regressed' if 'regressed' in statuses else
               'incomplete_common_evidence' if 'incomplete_common_evidence' in statuses else 'within_limit')
    result = dict(status=outcome,bands=bands)
    if color is not None:
        result['color'] = color
    return result
