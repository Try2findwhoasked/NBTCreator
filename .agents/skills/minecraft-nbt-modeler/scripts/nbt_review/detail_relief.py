"""Measure visible depth relief independently from surface color and light."""
from hashlib import sha256

import numpy as np

from nbt_review.detail_level import MIN_COVERAGE, MIN_SAMPLES, SCALES


BASIS = 'common_orthographic_depth'
TOLERANCE_BLOCKS = 1 / 32
METHOD = dict(metric='mean_absolute_symmetric_depth_residual', basis=BASIS,
              scale_ranges_blocks=[list(pair) for pair in zip(SCALES, SCALES[1:])],
              tolerance_blocks=TOLERANCE_BLOCKS, minimum_ray_coverage=MIN_COVERAGE,
              minimum_samples=MIN_SAMPLES)
PROJECTED_METHOD = dict(METHOD, projected_coverage_basis='complete_lines_in_world_box_projection')
FINE_SCALES = (.25,.5,1)
FINE_MIN_RADIUS = 2
FINE_METHOD = dict(METHOD,scale_ranges_blocks=[list(pair) for pair in zip(FINE_SCALES,FINE_SCALES[1:])],
                   coverage_basis='projected_complete_lines_or_explicit_crop',
                   minimum_radius_pixels=FINE_MIN_RADIUS,version='fine-orthographic-depth-v1')
PLACEMENT_METHOD = dict(FINE_METHOD, metric='mean_absolute_difference_of_paired_signed_depth_residuals',
                        version='fine-orthographic-depth-placement-v1', comparison_precision_decimals=4)
PLACEMENT_OBJECTIVE = 'reference_placement'


def placement_options(report):
    """Carry a recorded placement objective into a new capture."""
    if 'fine_relief_placement_method' not in report:
        return {}
    if report['fine_relief_placement_method'] != PLACEMENT_METHOD:
        raise ValueError('未知的起伏位置量测方法')
    return dict(relief_objective=PLACEMENT_OBJECTIVE)


def _line_mask(mask, radius, axis, centers=None):
    mask = np.moveaxis(mask, axis, -1)
    width = 2 * radius + 1
    if width > mask.shape[-1]:
        return np.zeros((0, 0), dtype=bool)
    prefix = np.pad(np.cumsum(mask, axis=-1, dtype=np.int32), ((0, 0), (1, 0)))
    supported = prefix[..., width:] - prefix[..., :-width] == width
    if centers is not None:
        supported &= np.moveaxis(centers, axis, -1)[..., radius:-radius]
    return supported


def _rays(mask, depths, radius, axis, centers):
    support = _line_mask(mask, radius, axis, centers)
    if not support.size:
        return support, [np.empty(support.shape) for _ in depths]
    values = []
    for depth in depths:
        line = np.moveaxis(depth, axis, -1)
        residual = line[..., radius:-radius] - (line[..., :-2*radius] + line[..., 2*radius:]) * .5
        values.append(residual)
    return support, values


def _location(differences, candidate, radius, origin, frames, *, include_axis=False):
    strongest = 0.0
    location = None
    for axis, (support, delta) in enumerate(differences):
        if not support.any():
            continue
        line, index = np.unravel_index(np.argmax(np.where(support, np.abs(delta), -1)), support.shape)
        value = float(delta[line, index])
        if abs(value) <= max(strongest, TOLERANCE_BLOCKS):
            continue
        strongest = abs(value)
        x, y = (line, index+radius) if axis == 0 else (index+radius, line)
        x, y = int(x+origin[0]), int(y+origin[1])
        location = dict(pixel=[x, y], delta_blocks=round(value, 4),
                        reference_block=frames[0].blocks[y, x].tolist(),
                        candidate_block=frames[candidate].blocks[y, x].tolist())
        if include_axis:
            location['ray_axis'] = ('screen_vertical', 'screen_horizontal')[axis]
            dx, dy = (0, radius) if axis == 0 else (radius, 0)
            reference, compared = frames[0], frames[candidate]
            location['ray_samples'] = [dict(
                pixel=[px, py], reference_block=reference.blocks[py, px].tolist(),
                candidate_block=compared.blocks[py, px].tolist(),
                depth_delta_blocks=round(float(compared.depth[py, px] - reference.depth[py, px]), 4))
                for px, py in ((x-dx, y-dy), (x, y), (x+dx, y+dy))]
    return location


def _placement(rays, candidate, count, radius, origin, frames):
    differences = [(support, residuals[candidate] - residuals[0]) for support, residuals in rays]
    errors = [np.abs(delta[support]) for support, delta in differences]
    return dict(mean_absolute_delta_blocks=round(sum(float(error.sum()) for error in errors) / count, 4),
                affected_samples=sum(int((error > TOLERANCE_BLOCKS).sum()) for error in errors),
                location=_location(differences, candidate, radius, origin, frames, include_axis=True))


def shared_relief(frames, valid, region, pixels_per_block, *,
                  footprint=None, centers=None, eligible_centers=None, scales=SCALES, minimum_radius=1,
                  placement=False):
    """Compare only complete regional rays visible in every bound orthographic view."""
    x0, y0, x1, y1 = region['crop']
    crop = np.s_[y0:y1, x0:x1]
    lo, hi = region['bounds']
    common = valid[crop].copy()
    for frame in frames:
        blocks = frame.blocks[crop]
        common &= frame.visible[crop] & np.all((blocks >= lo) & (blocks <= hi), axis=-1)
    if footprint is not None:
        common &= footprint
    depths = [frame.depth[crop] for frame in frames]
    totals = [[] for _ in frames[1:]]
    mask_hashes = []
    for low, high in zip(scales, scales[1:]):
        # Sample the midpoint of the scale range, expressed as a symmetric ray.
        radius = max(1, round((low + high) * pixels_per_block / 4))
        if radius<minimum_radius:
            mask_hashes.append(sha256(b'').hexdigest())
            for bands in totals:
                record = dict(scale_blocks=[low,high],span_blocks=round(2*radius/pixels_per_block,4),
                    coverage=0,samples=0,status='inconclusive',reference_level_blocks=None,
                    candidate_level_blocks=None,delta_blocks=None,location=None,coverage_gap='insufficient_pixel_span')
                if placement:
                    record['placement'] = dict(mean_absolute_delta_blocks=None, affected_samples=None, location=None)
                bands.append(record)
            continue
        rays = [_rays(common, depths, radius, axis, centers) for axis in (0, 1)]
        mask_hashes.append(sha256(b''.join(support.tobytes() for support, _ in rays)).hexdigest())
        count = sum(int(support.sum()) for support, _ in rays)
        frame_coverage = count / (2 * common.size)
        coverage, eligible = frame_coverage, None
        if footprint is not None:
            eligible = sum(int(_line_mask(footprint, radius, axis, eligible_centers).sum()) for axis in (0, 1))
            coverage = count / eligible if eligible else 0.0
        available = coverage >= MIN_COVERAGE and count >= MIN_SAMPLES
        levels = ([sum(np.abs(values[index][support]).sum() for support, values in rays) / count
                   for index in range(len(frames))] if available else [])
        for index, bands in enumerate(totals, 1):
            record = dict(scale_blocks=[low, high], span_blocks=round(2 * radius / pixels_per_block, 4),
                          coverage=round(coverage, 4), samples=count, status='inconclusive',
                          reference_level_blocks=None, candidate_level_blocks=None, delta_blocks=None, location=None)
            if eligible is not None:
                record.update(eligible_samples=eligible, frame_coverage=round(frame_coverage, 4))
                if not available:
                    record['coverage_gap'] = ('insufficient_span' if eligible < MIN_SAMPLES
                                              else 'insufficient_shared_surface')
            if available:
                change = float(levels[index] - levels[0])
                status = ('less_relief' if change < -TOLERANCE_BLOCKS else
                          'more_relief' if change > TOLERANCE_BLOCKS else 'matched')
                record.update(status=status, reference_level_blocks=round(float(levels[0]), 4),
                              candidate_level_blocks=round(float(levels[index]), 4), delta_blocks=round(change, 4))
                if status != 'matched':
                    differences = [(support, np.abs(values[index]) - np.abs(values[0])) for support, values in rays]
                    record['location'] = _location(differences, index, radius, (x0, y0), frames)
            if placement:
                record['placement'] = (_placement(rays, index, count, radius, (x0, y0), frames) if available else
                                       dict(mean_absolute_delta_blocks=None, affected_samples=None, location=None))
            bands.append(record)
    result = []
    for bands in totals:
        measured = {row['status'] for row in bands} - {'inconclusive'}
        changes = measured - {'matched'}
        status = 'different_scales' if len(changes) > 1 else next(iter(changes), None)
        result.append(dict(status=status or ('matched' if measured else 'inconclusive'), basis=BASIS,
                           common_coverage=round(float(common.mean()), 4), bands=bands))
    return result, mask_hashes


def fine_relief(frames,valid,region,pixels_per_block,*,footprint=None,placement=False):
    profiles,_ = shared_relief(frames,valid,region,pixels_per_block,footprint=footprint,
                              scales=FINE_SCALES,minimum_radius=FINE_MIN_RADIUS,placement=placement)
    return profiles[0]


def node_relief(reference, candidate, view, valid, region, bounds, *, fine=False):
    """Measure node-centred residuals with unchanged surrounding geometry as context."""
    from nbt_review.detail_diagnostics import _scale, projected_footprint

    footprint = projected_footprint(region, view)
    eligible = projected_footprint(dict(region, bounds=bounds), view)
    x0, y0, x1, y1 = region['crop']
    crop = np.s_[y0:y1, x0:x1]
    lo, hi = bounds
    owned = np.zeros(eligible.shape, dtype=bool)
    for frame in (reference, candidate):
        blocks = frame.blocks[crop]
        owned |= frame.visible[crop] & np.all((blocks >= lo) & (blocks <= hi), axis=-1)
    differences = np.abs(reference.depth[crop] - candidate.depth[crop])
    # Changes at a distant endpoint can otherwise change the centre residual
    # even when the node itself has identical depth in both captures.
    usable = valid.copy()
    usable[crop] &= owned | (differences <= TOLERANCE_BLOCKS)
    samples = dict(scales=FINE_SCALES,minimum_radius=FINE_MIN_RADIUS) if fine else {}
    scores, _ = shared_relief((reference, candidate), usable, region, _scale(view),
                              footprint=footprint, centers=owned & eligible, eligible_centers=eligible,**samples)
    return scores[0]
