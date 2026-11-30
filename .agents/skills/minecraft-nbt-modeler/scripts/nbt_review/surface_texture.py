"""Measure block texture on a common first-surface mask and retain original evidence."""

import numpy as np

from nbt_review.detail_diagnostics import shared_projected_levels
from nbt_review.detail_level import PROJECTED_SCALES, qualified_block_samples, retained_block_samples


def texture_profiles(rgb,owners,baseline,common,footprint,scale,clipped,bands,minimum,*,anchor=None):
    luma = [image @ np.array([.2126,.7152,.0722])/255 for image in rgb]
    basis = dict(basis='same_render_lighting',clipped=clipped)
    allowed = list(zip(PROJECTED_SCALES,PROJECTED_SCALES[1:]))
    indices = [allowed.index(tuple(band)) for band in bands]
    baseline_masks = []
    baseline_luma = luma if anchor is None else (luma[0],luma[anchor])
    shared_projected_levels(baseline_luma,baseline,footprint,scale,masks_out=baseline_masks,**basis)
    initial = {}
    for index in indices:
        baseline_masks[index],initial[index] = qualified_block_samples(owners,baseline_masks[index])
    masks = []
    profiles,_ = shared_projected_levels(luma,common,footprint,scale,owners=owners,placement_bands=bands,
        baseline_masks=baseline_masks,masks_out=masks,include_block_errors=True,**basis)
    result = []
    for band,index in zip(bands,indices,strict=True):
        entries = [profile['bands'][index] for profile in profiles]
        support,_,reason = retained_block_samples(owners,baseline_masks[index],initial[index],masks[index],minimum)
        if reason is None:
            for entry in entries:
                placement = entry.get('placement',{})
                if placement.get('mean_absolute_delta') is None:
                    reason = placement.get('coverage_gap',entry.get('coverage_gap','unmeasured_band'))
                    break
        result.append(dict(band=band,support=dict(support,reason=reason),
                           profiles=[entry.get('placement',{}) for entry in entries]))
    return result
