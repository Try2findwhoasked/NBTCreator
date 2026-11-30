"""Compare a registered concept elevation with visible model geometry."""
from dataclasses import dataclass
import io
import math

import numpy as np
from PIL import Image, ImageDraw

from nbt_composition.large_assembly import _workspace_path
from nbt_review.blind_review import MAX_IMAGE
from nbt_review.detail_diagnostics import (
    MAX_SHIFT_BLOCKS, _appearance, _appearance_metrics, _bytes, _camera_axes, _capture,
    _edges, _locations, _match, _overlap_slices, _publish, _regions, _scale, _valid_pixels,
)
from nbt_review.detail_level import summarize


MAX_ANCHOR_ERROR_BLOCKS = .25
MAX_AXIS_SCALE_RATIO = 1.20
CONCEPT_TOLERANCE_BLOCKS = .50
MIN_CONTOUR_COVERAGE = .84
MIN_SHIFT_GAIN = .16
LOW_CONTOUR_COVERAGE = .55


@dataclass
class Concept:
    rgb: np.ndarray
    visible: np.ndarray
    structure: dict
    registration: dict


def _points(values, size, *, minimum, maximum):
    if not isinstance(values, list) or not minimum <= len(values) <= maximum:
        raise ValueError('概念图标点数量无效')
    for p in values:
        if (not isinstance(p, list) or len(p) != 2
                or any(type(v) not in (int, float) or not math.isfinite(v) or not 0 <= v < bound
                       for v, bound in zip(p, size))):
            raise ValueError('概念图标点超出原图')
    return np.asarray(values, dtype=float)


def _register(anchors, size, view):
    if not isinstance(anchors, list) or not 4 <= len(anchors) <= 32:
        raise ValueError('概念图需要至少四个独立立面锚点')
    if any(not isinstance(row, dict) or set(row) != {'world', 'pixel', 'use'}
           or row['use'] not in ('fit', 'check') or not isinstance(row['world'], list)
           or len(row['world']) != 3 or any(type(v) not in (int, float) or not math.isfinite(v)
                                           or abs(v) > 32768 for v in row['world']) for row in anchors):
        raise ValueError('锚点须声明 world、pixel 和 fit/check 用途')
    source = _points([row['pixel'] for row in anchors], size, minimum=4, maximum=32)
    world = np.array([row['world'] for row in anchors])
    fit = np.array([row['use'] == 'fit' for row in anchors])
    if (fit.sum() < 3 or fit.all() or len(set(map(tuple, source))) != len(source)
            or len(set(map(tuple, world))) != len(world)
            or np.linalg.matrix_rank(source[fit] - source[fit].mean(axis=0)) != 2):
        raise ValueError('需要三个不共线拟合点和至少一个不同的复核点')
    width, height = view['width'], view['height']
    ppb = _scale(view)
    forward, right, down = _camera_axes(view['camera'])
    if np.ptp(world @ forward) > .25:
        raise ValueError('配准锚点应位于同一平面')
    target = (world - view['camera']['target']) @ np.stack((right, down), axis=1) * ppb + [width / 2, height / 2]
    scale, offset = np.asarray([np.linalg.lstsq(
        np.column_stack((source[fit, i], np.ones(fit.sum()))), target[fit, i], rcond=None)[0]
        for i in range(2)]).T
    if np.any(scale <= 0) or max(scale) / min(scale) > MAX_AXIS_SCALE_RATIO:
        raise ValueError('概念图投影轴方向或比例不适合正交立面比较')
    errors = np.linalg.norm(source * scale + offset - target, axis=1) / ppb
    if max(errors) > MAX_ANCHOR_ERROR_BLOCKS:
        raise ValueError('概念图锚点残差超过 0.25 格，请先核对比例、透视或锚点')
    return scale, offset, dict(scale=scale.tolist(), offset=offset.tolist(),
                               fit_max_blocks=round(float(errors[fit].max()), 6),
                               check_max_blocks=round(float(errors[~fit].max()), 6),
                               orthographic_only=True)


def _read_concept(workspace, specification, view, regions):
    needed = {'kind', 'image', 'anchors', 'foreground'}
    if (not isinstance(specification, dict) or not needed <= specification.keys()
            or specification.keys() - needed - {'parts'} or specification['kind'] != 'concept'):
        raise ValueError('概念图参考须有图像、锚点和前景轮廓')
    image_binding = specification['image']
    if not isinstance(image_binding, dict) or set(image_binding) != {'file', 'sha256'}:
        raise ValueError('概念图须绑定文件和哈希')
    path = _workspace_path(workspace, image_binding['file'])
    checks = [(path, image_binding['sha256'], MAX_IMAGE)]
    with Image.open(io.BytesIO(_bytes(*checks[0]))) as image:
        size = image.size
        if image.format not in ('PNG', 'JPEG', 'WEBP') or max(size) > 8192 or math.prod(size) > 32_000_000:
            raise ValueError('概念图格式或尺寸无效')
        scale, offset, registration = _register(specification['anchors'], size, view)
        canvas = (view['width'], view['height'])
        # Crop the source with the inverse camera mapping and antialias large reductions.
        source_box = (-offset[0] / scale[0], -offset[1] / scale[1],
                      (canvas[0] - offset[0]) / scale[0], (canvas[1] - offset[1]) / scale[1])
        padding = (math.floor(min(0, source_box[0])), math.floor(min(0, source_box[1])),
                   math.ceil(max(size[0], source_box[2])), math.ceil(max(size[1], source_box[3])))
        if (padding[2] - padding[0]) * (padding[3] - padding[1]) > 32_000_000:
            raise ValueError('配准后概念图采样范围超限')
        padded = image.convert('RGB').crop(padding)
        cropped = tuple(value - padding[i % 2] for i, value in enumerate(source_box))
        rgb = np.asarray(padded.resize(canvas, Image.Resampling.LANCZOS, box=cropped))
    foreground = Image.new('1', canvas, 0)
    boundary = _points(specification['foreground'], size, minimum=3, maximum=128)
    ImageDraw.Draw(foreground).polygon([tuple(np.rint(p).astype(int)) for p in boundary * scale + offset], fill=1)
    parts, marked = specification.get('parts', {}), {}
    if not isinstance(parts, dict) or parts.keys() - {region['id'] for region in regions}:
        raise ValueError('概念图标注引用了未知诊断区')
    for region in regions:
        spec = parts.get(region['id'], dict(edges=[], complete=False))
        if not isinstance(spec, dict) or set(spec) != {'edges', 'complete'} or type(spec['complete']) is not bool:
            raise ValueError('构件标注须声明边缘和覆盖完整性')
        if not isinstance(spec['edges'], list) or len(spec['edges']) > 64:
            raise ValueError('每个构件可标注最多 64 条边缘')
        masks = [Image.new('1', canvas, 0), Image.new('1', canvas, 0)]
        drawers = [ImageDraw.Draw(mask) for mask in masks]
        left, top, right, bottom = region['crop']
        for polyline in spec['edges']:
            points = _points(polyline, size, minimum=2, maximum=128) * scale + offset
            if any(not left <= x < right or not top <= y < bottom for x, y in points):
                raise ValueError('概念图构件标注映射到该区域范围之外')
            for first, second in zip(points, points[1:]):
                if np.linalg.norm(first - second) < 1:
                    continue
                direction = int(abs(second[0] - first[0]) >= abs(second[1] - first[1]))
                drawers[direction].line([tuple(np.rint(p).astype(int)) for p in (first, second)], fill=1)
        marked[region['id']] = (np.stack([np.asarray(mask, dtype=bool) for mask in masks]), spec['complete'])
    record = dict(specification, image=dict(image_binding, file=path.relative_to(workspace).as_posix()))
    return Concept(rgb, np.asarray(foreground, dtype=bool), marked, registration), record, checks


def inspect_concept_binding(workspace, report, view):
    binding = report['reference_input']
    if (report['camera'] != view['camera'] or report['size'] != [view['width'], view['height']]
            or report['pixels_per_block'] != _scale(view)):
        raise ValueError('概念图报告与当前渲染机位不一致')
    # Revalidate the saved landmarks and annotations before accepting monitoring evidence.
    regions = [{key: row[key] for key in ('id', 'crop', 'bounds')} for row in report['regions']]
    concept, metadata, _ = _read_concept(workspace, binding['specification'], view, regions)
    if concept.registration != binding['registration'] or metadata != binding['specification']:
        raise ValueError('概念图配准或标注绑定不一致')
    return metadata['image']


def _nearby(candidate, tolerance):
    _, height, width = candidate.shape
    weighted = np.zeros(candidate.shape, dtype=float)
    for dy in range(-tolerance, tolerance + 1):
        for dx in range(-tolerance, tolerance + 1):
            distance = math.hypot(dx, dy)
            if distance <= tolerance and abs(dx) < width and abs(dy) < height:
                a, b = _overlap_slices(width, height, dx, dy)
                np.maximum(weighted[b], candidate[a] * (1 - distance / (tolerance + 1)), out=weighted[b])
    return weighted


def _estimated_shift(reference, candidate, tolerance, ppb, axes, base_coverage):
    _, height, width = reference.shape
    shape = (2 * height - 1, 2 * width - 1)
    source = np.fft.rfft2(reference, s=shape, axes=(-2, -1))
    target = np.fft.rfft2(_nearby(candidate, tolerance), s=shape, axes=(-2, -1))
    scores = np.fft.irfft2(np.sum(np.conj(source) * target, axis=0), s=shape, axes=(-2, -1))
    radius = round(MAX_SHIFT_BLOCKS * ppb)
    choices = [(round(float(scores[dy % shape[0], dx % shape[1]]), 4), dx, dy)
               for dy in range(-min(radius, height - 1), min(radius, height - 1) + 1)
               for dx in range(-min(radius, width - 1), min(radius, width - 1) + 1)
               if (round(CONCEPT_TOLERANCE_BLOCKS * ppb) ** 2 < dx * dx + dy * dy <= radius ** 2)]
    if not choices:
        return None
    score, dx, dy = max(choices, key=lambda item: (item[0], -item[1] ** 2 - item[2] ** 2))
    if any(value == score and (x - dx) ** 2 + (y - dy) ** 2 > tolerance ** 2
           for value, x, y in choices):
        return None
    a, b = _overlap_slices(width, height, dx, dy)
    shifted = np.zeros_like(reference)
    shifted[b] = reference[a]
    unpaired, _ = _match(shifted, candidate, tolerance)
    total = int(reference.sum())
    coverage = (int(shifted.sum()) - int(unpaired.sum())) / total
    if coverage < MIN_CONTOUR_COVERAGE or coverage - base_coverage < MIN_SHIFT_GAIN:
        return None
    _, right, down = axes
    world = (right * dx + down * dy) / ppb
    return dict(pixels=[dx, dy], world_blocks=[round(float(axis), 3) for axis in world],
                agreement=round(coverage, 4), evidence_direction='both')


def _directional_shift(reference, candidate, missing, tolerance, ppb, axes):
    # A partially labelled projecting rim can have two strong, parallel sides
    # and an unresolved top. Require support from both sides of the motion axis.
    _, height, width = reference.shape
    for axis, limit in enumerate((width, height)):
        label = reference[axis:axis + 1]
        observed = candidate[axis:axis + 1]
        normal_counts = label[0].sum(axis=0 if axis == 0 else 1)
        coordinates = np.flatnonzero(normal_counts)
        if (coordinates.size < 2 or coordinates[-1] - coordinates[0] <= 2 * tolerance
                or not observed.any()):
            continue
        total = int(label.sum())
        initial = (total - int(missing[axis].sum())) / total
        if initial >= MIN_CONTOUR_COVERAGE:
            continue
        radius = min(limit - 1, round(MAX_SHIFT_BLOCKS * ppb))
        support = _nearby(observed, tolerance)
        center = (coordinates[0] + coordinates[-1]) / 2
        half = np.arange(limit) <= center
        half = np.broadcast_to(half if axis == 0 else half[:, None], label.shape)
        side_sizes = int((label & half).sum()), int((label & ~half).sum())
        trials = []
        for offset in range(-radius, radius + 1):
            if abs(offset) <= tolerance:
                continue
            dx, dy = (offset, 0) if axis == 0 else (0, offset)
            a, b = _overlap_slices(width, height, dx, dy)
            mapped = label[a] * support[b]
            score = min(float(mapped[half[a]].sum()) / side_sizes[0],
                        float(mapped[~half[a]].sum()) / side_sizes[1])
            trials.append((score, dx, dy))
        if not trials:
            continue
        best, dx, dy = max(trials, key=lambda row: (row[0], -abs(row[1]) - abs(row[2])))
        if any(abs(value - best) <= 1e-6 and (x - dx) ** 2 + (y - dy) ** 2 > tolerance ** 2
               for value, x, y in trials):
            continue
        a, b = _overlap_slices(width, height, dx, dy)
        shifted = np.zeros_like(label)
        shifted[b] = label[a]
        unpaired, _ = _match(shifted, observed, tolerance)
        coverage = (int(shifted.sum()) - int(unpaired.sum())) / total
        if coverage < MIN_CONTOUR_COVERAGE or coverage - initial < MIN_SHIFT_GAIN:
            continue
        split = center + (dx if axis == 0 else dy)
        positions = np.arange(limit)
        sides = (positions <= split, positions > split)
        if axis == 1:
            sides = tuple(mask[:, None] for mask in sides)
        if any((shifted & side).sum() < round(ppb / 2) or
               (unpaired & side).sum() > (shifted & side).sum() * .25 for side in sides):
            continue
        _, right, down = axes
        world = (right * dx + down * dy) / ppb
        return dict(pixels=[dx, dy], world_blocks=[round(float(value), 3) for value in world],
                    agreement=round(coverage, 4), evidence_direction=('screen_x' if axis == 0 else 'screen_y'))
    return None


def _internal_break(reference, missing, ppb):
    minimum = max(4, round(.75 * ppb))
    for axis in range(2):
        expected, unpaired = reference[axis], missing[axis]
        if axis == 0:
            expected, unpaired = expected.T, unpaired.T
        for line, gaps in zip(expected, unpaired):
            paired = np.flatnonzero(line & ~gaps)
            if paired.size < 2:
                continue
            inner = line[paired[0]:paired[-1]] & gaps[paired[0]:paired[-1]]
            change = np.flatnonzero(np.diff(np.pad(inner.astype(np.int8), 1)))
            if np.any(change[1::2] - change[::2] >= minimum):
                return True
    return False


def _compare_region(region, concept, candidate, valid, axes, ppb, tolerance, appearance):
    x0, y0, x1, y1 = region['crop']
    crop = np.s_[y0:y1, x0:x1]
    lo, hi = region['bounds']
    members = candidate.visible & np.all((candidate.blocks >= lo) & (candidate.blocks <= hi), axis=-1)
    labels, complete = concept.structure[region['id']]
    ref = (labels & valid)[:, crop[0], crop[1]]
    actual = _edges(candidate, members, valid, axes, ppb)[:, crop[0], crop[1]]
    missing, extra = _match(ref, actual, tolerance)
    count, unmatched = int(ref.sum()), int(missing.sum())
    coverage = (count - unmatched) / count if count else None
    shift = None
    gap = False
    appearance_metrics, appearance_changed = _appearance_metrics(concept, candidate, crop, appearance, region)
    if count < max(4, round(ppb)) or valid[crop].mean() < .25:
        status = 'inconclusive'
    elif coverage < MIN_CONTOUR_COVERAGE:
        if actual.any():
            shift = _estimated_shift(ref, actual, tolerance, ppb, axes, coverage)
            if not shift:
                shift = _directional_shift(ref, actual, missing, tolerance, ppb, axes)
        gap = _internal_break(ref, ref & (_nearby(actual, tolerance) == 0), ppb)
        if shift:
            status = 'shifted'
        else:
            status = 'missing' if complete or coverage <= LOW_CONTOUR_COVERAGE or gap else 'inconclusive'
    elif complete and int(extra.sum()) >= max(4, round(ppb)) and extra.sum() / actual.sum() > .20:
        status = 'extra'
    else:
        status = 'appearance_only' if appearance_changed else 'matched'
    # For a partial annotation, show only displaced edges with an annotated counterpart.
    candidate_unpaired = extra if complete else np.zeros_like(extra)
    if shift and not complete:
        a, b = _overlap_slices(x1 - x0, y1 - y0, *shift['pixels'])
        shifted = np.zeros_like(ref)
        shifted[b] = ref[a]
        if shift['evidence_direction'] == 'screen_x':
            shifted[1] = False
        elif shift['evidence_direction'] == 'screen_y':
            shifted[0] = False
        _, unrelated = _match(shifted, actual, tolerance)
        candidate_unpaired = extra & ~unrelated
    directional_coverage = {
        name: round(1 - int(missing[axis].sum()) / int(ref[axis].sum()), 4) if ref[axis].any() else None
        for axis, name in enumerate(('screen_x', 'screen_y'))
    }
    _, rows, cols = np.where(missing)
    reference_pixels = [x0 + int(cols.min()), y0 + int(rows.min()), x0 + int(cols.max()) + 1,
                        y0 + int(rows.max()) + 1] if cols.size else None
    actual_pixels, actual_blocks = _locations(candidate_unpaired, candidate, members, x0, y0)
    return dict(region, status=status, valid_fraction=round(float(valid[crop].mean()), 4), shift=shift,
                appearance=appearance_metrics, location=dict(reference_pixels=reference_pixels, reference_blocks=None,
                    candidate_pixels=actual_pixels, candidate_blocks=actual_blocks),
                geometry=dict(reference_edges=count, reference_unmatched=unmatched, candidate_edges=int(actual.sum()),
                    candidate_unmatched=int(extra.sum()) if complete else None, annotated_contour_complete=complete,
                    reference_coverage=round(coverage, 4) if coverage is not None else None,
                    reference_directional_coverage=directional_coverage, visible_internal_break=gap)), (
                        ref & ~missing, missing, candidate_unpaired)


def compare_concept(workspace, destination, request):
    candidate, view, checks = _capture(workspace, request['candidate'], request['view'])
    width, height = view['width'], view['height']
    ppb = _scale(view)
    regions = _regions(request['regions'], width, height, candidate.size)
    concept, specification, concept_checks = _read_concept(workspace, request['reference'], view, regions)
    checks.extend(concept_checks)
    valid, ignore = _valid_pixels(workspace, request, width, height, checks)
    axes = _camera_axes(view['camera'])
    tolerance = max(1, round(CONCEPT_TOLERANCE_BLOCKS * ppb))
    appearance = _appearance(concept, candidate, valid, ppb)
    results, overlays = [], []
    for region in regions:
        result, masks = _compare_region(region, concept, candidate, valid, axes, ppb, tolerance, appearance)
        result['detail_level'] = appearance.detail_level(region, 'concept_lighting_unverified')
        results.append(result)
        x0, y0, x1, y1 = region['crop']
        overlays.append((np.s_[y0:y1, x0:x1], masks))
    record = dict(schema_version=1, kind='nbtcreator-detail-diagnostics', detail_alignment=summarize(results),
                  view=request['view'], camera=view['camera'],
                  size=[width, height], pixels_per_block=ppb, ignore=ignore, regions=results,
                  geometry_scope='Annotated concept edges. Reference depth is unknown; partial annotations only test coverage.',
                  reference_input=dict(kind='concept', specification=specification, registration=concept.registration),
                  candidate_input=dict(request['candidate'], source_sha256=view['source_sha256'],
                                       geometry_sha256=view['geometry_sha256'], lighting=view['lighting'],
                                       lighting_options=view.get('lighting_options')),
                  thresholds=dict(tolerance_pixels=tolerance, gaussian_radii_pixels=appearance.radii,
                                  maximum_anchor_error_blocks=MAX_ANCHOR_ERROR_BLOCKS,
                                  min_reference_coverage=MIN_CONTOUR_COVERAGE, max_shift_blocks=MAX_SHIFT_BLOCKS,
                                  min_shift_gain=MIN_SHIFT_GAIN, low_reference_coverage=LOW_CONTOUR_COVERAGE),
                  approval_created=False)
    return _publish(workspace, destination, record, concept, candidate, valid, appearance, overlays,
                    [request['candidate']], checks)
