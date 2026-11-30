"""Regional visible detail at shared scales, independent of edge positions."""
from hashlib import sha256
import numpy as np


SCALES = (1, 2, 4, 8)
MIN_LUMA = .025
MIN_CONTRAST = .012
FULL_ACTIVITY_CONTRAST = .12
MIN_COVERAGE = .25
MIN_SAMPLES = 16
MAX_LEVEL_DIFFERENCE = .05

METHOD = dict(metric='mean_clipped_relative_band_contrast', scales_blocks=list(SCALES),
              min_luma=MIN_LUMA, min_relative_contrast=MIN_CONTRAST,
              full_activity_relative_contrast=FULL_ACTIVITY_CONTRAST,
              minimum_footprint_coverage=MIN_COVERAGE, minimum_samples=MIN_SAMPLES,
              max_level_difference=MAX_LEVEL_DIFFERENCE)

PROJECTED_SCALES = (.5, *SCALES)
PROJECTED_METHOD = dict(metric='projected_shared_gaussian_band_evidence_v1',
                        scales_blocks=list(PROJECTED_SCALES), kernel_support=.5,
                        minimum_footprint_coverage=MIN_COVERAGE, minimum_samples=MIN_SAMPLES,
                        min_luma=MIN_LUMA, min_relative_contrast=MIN_CONTRAST,
                        full_activity_relative_contrast=FULL_ACTIVITY_CONTRAST)

PLACEMENT_HOTSPOTS = 12
PLACEMENT_METHOD = dict(metric='sample_weighted_absolute_block_mean_band_delta_v1',
                        minimum_samples_per_block=MIN_SAMPLES,
                        minimum_supported_sample_fraction=MIN_COVERAGE, max_hotspots=PLACEMENT_HOTSPOTS)

FEEDBACK = dict(too_little='add_detail', too_much='reduce_detail',
                different_scales='rebalance_scales', matched='keep_detail_level',
                inconclusive='review_evidence')


def detail_radii(scales,pixels_per_block):
    return [max(1,round(3*scale*pixels_per_block/4)) for scale in scales]


def band_activity(low, high, support):
    """Use the same relative contrast scale for the reference and candidate."""
    values, readable = [], support.copy()
    for sharp, soft in zip(low, high):
        midpoint = (sharp + soft) * .5
        relative = np.abs(sharp - soft) / np.maximum(midpoint, MIN_LUMA)
        values.append(np.clip((relative - MIN_CONTRAST) / (FULL_ACTIVITY_CONTRAST - MIN_CONTRAST), 0, 1))
        readable &= midpoint >= MIN_LUMA
    return *values, readable


def projected_band(low, high, potential, shared, activity, basis, clipped):
    reference, candidate, sample = activity
    eligible = int(potential.sum())
    shared_count = int(shared.sum())
    count = int(sample.sum())
    coverage = count / eligible if eligible else 0.
    gap = None
    if clipped:
        gap = 'projection_clipped'
    elif basis != 'same_render_lighting':
        gap = 'lighting_mismatch'
    elif eligible < MIN_SAMPLES:
        gap = 'insufficient_span'
    elif shared_count < MIN_SAMPLES or shared_count / eligible < MIN_COVERAGE:
        gap = 'insufficient_shared_surface'
    elif count < MIN_SAMPLES or coverage < MIN_COVERAGE:
        gap = 'insufficient_luminance'
    row = dict(scale_blocks=[low, high], eligible_samples=eligible, shared_samples=shared_count,
               samples=count, coverage=round(coverage,4), status='inconclusive' if gap else 'measured',
               reference_level=None, candidate_level=None, delta=None)
    if gap:
        row['coverage_gap'] = gap
    else:
        before, after = float(reference[sample].mean()), float(candidate[sample].mean())
        row.update(reference_level=round(before,4), candidate_level=round(after,4),
                   delta=round(after-before,4))
    return row


def block_activity_samples(owners, sample):
    positions, groups, counts = np.unique(owners[sample], axis=0, return_inverse=True, return_counts=True)
    return positions, groups, counts, counts >= MIN_SAMPLES


def qualified_block_samples(owners,mask):
    if not mask.any():
        return mask.copy(),{}
    positions,groups,counts,supported = block_activity_samples(owners,mask)
    qualified = mask.copy()
    qualified[mask] = supported[groups]
    return qualified,{tuple(p):int(n) for p,n in zip(positions[supported],counts[supported],strict=True)}


def retained_block_samples(owners,baseline_mask,initial_counts,shared,minimum):
    kept,counts = qualified_block_samples(owners,shared)
    paired,sampled = int(baseline_mask.sum()),int(kept.sum())
    retained = sampled/paired if paired else 0
    lost = [dict(position=list(pos),paired_samples=count,shared_samples=counts.get(pos,0))
            for pos,count in initial_counts.items() if counts.get(pos,0)<count*minimum]
    reason = ('baseline_unmeasured' if not paired else 'insufficient_retained_support'
              if retained<minimum else 'insufficient_block_retained_support' if lost else None)
    detail = dict(paired_samples=paired,shared_samples=sampled,retained_support=round(retained,4),
                  paired_mask=sha256(baseline_mask.tobytes()).hexdigest(),
                  shared_mask=sha256(kept.tobytes()).hexdigest(),lost_blocks=len(lost),lost_examples=lost[:12])
    return detail,kept,reason


def placement_error(reference, candidate, sample, blocks, *, targets=None, include_block_errors=False):
    positions, groups, counts, supported = blocks
    count = int(counts[supported].sum())
    coverage = count / int(counts.sum())
    result = dict(status='inconclusive', blocks=int(supported.sum()), visible_blocks=len(positions),
                  samples=count, coverage=round(coverage,4), mean_absolute_delta=None, hotspots=[])
    if targets is not None:
        result['supported_positions'] = [dict(position=p.tolist(),samples=int(n))
            for p,n in zip(positions[supported],counts[supported],strict=True) if tuple(p) in targets]
    if coverage < MIN_COVERAGE:
        return dict(result, coverage_gap='insufficient_block_samples')

    sums = np.bincount(groups, weights=candidate[sample]-reference[sample], minlength=len(counts))
    means = sums / counts
    if include_block_errors:
        result['block_errors'] = [dict(position=pos.tolist(),samples=int(n),error=round(abs(float(value)),4))
                                  for pos,n,value in zip(positions[supported],counts[supported],means[supported],strict=True)]
    strongest = np.flatnonzero(supported & (np.abs(means)>=.00005))
    if targets is not None:
        strongest = [index for index in strongest if tuple(positions[index]) in targets]
    largest = sorted(strongest,key=lambda index: (-abs(means[index]), index))
    if targets is None:
        largest = largest[:PLACEMENT_HOTSPOTS]
    return dict(result, status='measured',
                mean_absolute_delta=round(float(np.abs(sums[supported]).sum()/count),4),
                hotspots=[dict(position=positions[index].tolist(), delta=round(float(means[index]),4),
                               samples=int(counts[index])) for index in largest])


def lighting_basis(reference, candidate):
    options = ('lighting', 'lighting_options')
    if all(reference.get(key) == candidate.get(key) for key in options):
        return 'same_render_lighting'
    if reference['geometry_sha256'] == candidate['geometry_sha256']:
        return 'same_model_different_lighting'
    return 'different_render_lighting'


def compare_level(bands, common, basis):
    shared = float(common.mean())
    if basis in ('same_model_different_lighting', 'different_render_lighting'):
        # A render setting can change localized contrast even after normalizing.
        status = 'matched' if shared >= MIN_COVERAGE and basis == 'same_model_different_lighting' else 'inconclusive'
        return dict(status=status, basis=basis, feedback=FEEDBACK[status],
                    common_coverage=round(shared, 4), bands=[])
    rows, measured = [], []
    for low, high, (a, b, sample) in zip(SCALES, SCALES[1:], bands):
        coverage = float(sample.mean())
        row = dict(scale_blocks=[low, high], coverage=round(coverage, 4),
                   status='inconclusive', reference_level=None, candidate_level=None, delta=None)
        if coverage >= MIN_COVERAGE and sample.sum() >= MIN_SAMPLES:
            ref, current = float(a[sample].mean()), float(b[sample].mean())
            difference = current - ref
            status = ('too_little' if difference < -MAX_LEVEL_DIFFERENCE else
                      'too_much' if difference > MAX_LEVEL_DIFFERENCE else 'matched')
            row.update(status=status, reference_level=round(ref, 4), candidate_level=round(current, 4),
                       delta=round(difference, 4))
            measured.append((ref, current))
        rows.append(row)
    differences = {row['status'] for row in rows}
    if {'too_little', 'too_much'} <= differences:
        status = 'different_scales'
    elif 'too_little' in differences:
        status = 'too_little'
    elif 'too_much' in differences:
        status = 'too_much'
    elif differences == {'matched'}:
        status = 'matched'
    else:
        status = 'inconclusive'
    result = dict(status=status, basis=basis, feedback=FEEDBACK[status],
                  common_coverage=round(shared, 4), bands=rows)
    if measured:
        ref, current = np.mean(measured, axis=0)
        result.update(reference_level=round(float(ref), 4), candidate_level=round(float(current), 4),
                      delta=round(float(current - ref), 4))
    return result


def summarize(regions):
    statuses = {row['detail_level']['status'] for row in regions}
    active = statuses - {'matched', 'inconclusive'}
    status = 'mixed_regions' if len(active) > 1 else next(iter(active), None)
    if status is None:
        status = 'inconclusive' if 'inconclusive' in statuses else 'matched'
    return dict(status=status, **METHOD, regions_to_review=[
        row['id'] for row in regions if row['detail_level']['status'] != 'matched'])
