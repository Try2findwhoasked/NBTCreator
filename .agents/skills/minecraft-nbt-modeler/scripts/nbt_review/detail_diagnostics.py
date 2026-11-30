"""Local appearance and geometry diagnostics for matched orthographic renders."""
from dataclasses import dataclass
from heapq import nsmallest
import io
from itertools import product
import json
import math
import os
from pathlib import Path
import tempfile

import numpy as np
from PIL import Image, ImageDraw

from nbt_composition.large_assembly import _workspace_path, require_creative_workspace
from nbt_pattern.spectral import smooth
from nbt_review.blind_review import MAX_IMAGE, _camera_matches, _child, _crop, _read, _render
from nbt_review.detail_level import (
    PROJECTED_METHOD as PROJECTED_DETAIL_METHOD, PROJECTED_SCALES, SCALES, band_activity,
    block_activity_samples, compare_level, lighting_basis, placement_error, projected_band, summarize,
)
from nbt_review.fixture_shape_visibility import (
    METHOD as FIXTURE_VISIBILITY_METHOD, VOLUME_METHOD as FIXTURE_VOLUME_METHOD, WALL_OUTLINE_METHOD,
    fixture_changes, fixture_volume, measure_fixture, wall_outline_changes,
)
from nbt_review.half_shape_visibility import METHOD as SHAPE_VISIBILITY_METHOD, measure, same_block_changes
from nbt_review.local_alignment import (
    MAX_WINDOWS as MAX_LOCAL_ALIGNMENT_WINDOWS, METHOD as LOCAL_ALIGNMENT_METHOD, contour_windows,
    owned_pixels, translated_components,
)
from nbt_review.reference_views import IDENTIFIER, _hash
from nbt_review.regional_geometry import METHOD as REGIONAL_GEOMETRY_METHOD, geometry_changes, measure_region


MAX_CODE = 16777215
DEPTH_THRESHOLD = .15
NORMAL_THRESHOLD = .30
APPEARANCE_THRESHOLD = .004
BAND_RESPONSE_THRESHOLD = .002
MIN_SHIFT_AGREEMENT = .85
MIN_SHIFT_RECOVERY = .60
MAX_SHIFT_BLOCKS = 2
VISIBILITY_METHOD = 'changed-occupancy-in-rendered-block-ids-v1'
GEOMETRY_SCOPES = {
    'atlas': 'First rendered mesh surface above the atlas alpha cutoff',
    'glazing': 'First rendered mesh surface with all glass mesh faces admitted; other materials use the atlas alpha cutoff',
}


@dataclass
class Frame:
    rgb: np.ndarray
    depth: np.ndarray
    normal: np.ndarray
    blocks: np.ndarray
    visible: np.ndarray
    size: tuple
    visual: 'Frame | None' = None
    block_states: dict | None = None


@dataclass
class Appearance:
    bands: list
    luma: list
    common: np.ndarray
    heat: np.ndarray
    radii: list

    def detail_level(self, region, basis, frames=()):
        x0, y0, x1, y1 = region['crop']
        crop = np.s_[y0:y1, x0:x1]
        common = region_pixels(frames, self.common[crop], region)
        if basis in ('same_model_different_lighting', 'different_render_lighting'):
            return compare_level([], common, basis)
        # Keep surrounding bricks, openings and eaves out of the area's score.
        levels = _smooth_levels([image[crop] for image in self.luma], common, self.radii, 'reflect')
        bands = [band_activity(low[0], high[0], common & low[1] & high[1])
                 for low, high in zip(levels, levels[1:])]
        return compare_level(bands, common, basis)

    def projected_level(self, region, basis, frames, footprint, pixels_per_block):
        x0, y0, x1, y1 = region['crop']
        crop = np.s_[y0:y1, x0:x1]
        common = region_pixels(frames, self.common[crop], region) & footprint
        profiles,_ = shared_projected_levels([image[crop] for image in self.luma],common,footprint,
            pixels_per_block,basis=basis,clipped=region['projection_clipped'])
        return profiles[0]


def shared_projected_levels(luma,common,footprint,pixels_per_block,*,basis,clipped,owners=None,
                            placement_bands=(),placement_targets=None,baseline_masks=None,masks_out=None,
                            include_block_errors=False):
    """Measure every variant on the same projected kernel and luminance support."""
    radii = [max(1,round(3*scale*pixels_per_block/4)) for scale in PROJECTED_SCALES]
    possible = _smooth_levels((),footprint,radii,'zero')
    levels = _smooth_levels(luma,common,radii,'zero')
    profiles = [dict(basis=basis,bands=[]) for _ in luma[1:]]
    masks = []
    for index,(low,high) in enumerate(zip(PROJECTED_SCALES,PROJECTED_SCALES[1:])):
        a,b = levels[index:index+2]
        eligible = footprint & possible[index][1] & possible[index+1][1]
        shared = eligible & common & a[1] & b[1]
        responses = [band_activity((a[0][0],aa),(b[0][0],bb),shared)
                     for aa,bb in zip(a[0][1:],b[0][1:],strict=True)]
        measured = np.logical_and.reduce([row[2] for row in responses])
        if baseline_masks is not None:
            measured &= baseline_masks[index]
        if masks_out is not None:
            masks_out.append(measured)
        masks.append(_hash(measured.tobytes()))
        blocks = None
        for profile,(reference,candidate,_) in zip(profiles,responses,strict=True):
            band = projected_band(low,high,eligible,shared,(reference,candidate,measured),basis,clipped)
            if owners is not None and [low,high] in placement_bands and band['status']=='measured':
                if blocks is None:
                    blocks = block_activity_samples(owners,measured)
                band['placement'] = placement_error(reference,candidate,measured,blocks,targets=placement_targets,
                                                     include_block_errors=include_block_errors)
            profile['bands'].append(band)
    return profiles,masks


def _bytes(path, sha256, limit):
    raw = _read(path, limit)
    if _hash(raw) != sha256:
        raise ValueError('细节诊断输入哈希不一致：' + path.name)
    return raw


def _rgb(raw, size):
    with Image.open(io.BytesIO(raw)) as image:
        if image.size != size:
            raise ValueError('细节诊断图片画幅不一致')
        return np.asarray(image.convert('RGB'))


def _unpack24(rgb):
    return rgb[..., :3].astype(np.int32) @ np.array([65536, 256, 1], dtype=np.int32)


def _frame_layers(workspace, directory, layers, dimensions, size, near, far, rgb, checks):
    width, height = dimensions
    if not isinstance(layers, dict) or set(layers) != {'depth', 'normal', 'block'}:
        raise ValueError('细节图层须包含深度、法线和方块')
    buffers = {}
    for name, layer in layers.items():
        path = _child(workspace, directory, layer['file'])
        checks.append((path, layer['sha256'], width * height * 4))
        raw = _bytes(*checks[-1])
        if len(raw) != width * height * 4:
            raise ValueError('细节图层字节数与画幅不一致')
        buffers[name] = np.frombuffer(raw, dtype=np.uint8).reshape(height, width, 4)
    alpha = buffers['block'][..., 3]
    if (not np.all((alpha == 0) | (alpha == 255))
            or any(not np.array_equal(alpha, layer[..., 3]) for layer in buffers.values())):
        raise ValueError('细节图层的可见表面不一致')
    visible = alpha == 255
    depth = near + _unpack24(buffers['depth']) * ((far - near) / MAX_CODE)
    normal = buffers['normal'][..., :3].astype(float) * (2 / 255) - 1
    normal[np.abs(normal) <= .004] = 0
    packed = _unpack24(buffers['block'])
    if np.any(packed[visible] >= math.prod(size)):
        raise ValueError('细节图层包含越界方块')
    sx, sy, _ = size
    blocks = np.stack((packed % sx, packed // sx % sy, packed // (sx * sy)), axis=-1)
    return Frame(rgb, depth, normal, blocks, visible, tuple(size))


def _capture(workspace, binding, view_id, *, surface='atlas', include_blocks=False, capture_source=None):
    if surface not in GEOMETRY_SCOPES:
        raise ValueError('未知细部几何表面模式')
    render = _render(workspace, binding, include_blocks=include_blocks)
    report = render['report']
    matches = [(item, entry) for item, entry in zip(render['images'], report['images'])
               if item['meta']['id'] == view_id]
    if len(matches) != 1:
        raise ValueError('找不到唯一细节诊断机位')
    item, entry = matches[0]
    view = item['meta']
    if capture_source is not None:
        capture_source.update(source=render['source'],preview_snapshot=render.get('preview_snapshot'),
                              preview_sha256=report['snapshot_sha256'],binding=binding,
                              wall_positions=render.get('wall_positions'))
    width, height = view['width'], view['height']
    if view['camera'].get('projection') != 'orthographic' or max(width, height) > 512:
        raise ValueError('细节诊断需要每轴最多 512 像素的正交机位')
    detail = view.get('detail_buffers')
    if not isinstance(detail, dict) or detail != entry.get('detail_buffers') or detail.get('encoding') != 'rgba8-top-left-v1':
        raise ValueError('需要经绑定的深度、法线和方块图层，请用 render --detail-buffers 出图')
    size = detail['size']
    near, far = detail['near'], detail['far']
    if (not isinstance(size, list) or len(size) != 3 or any(type(v) is not int or v < 1 for v in size)
            or math.prod(size) > MAX_CODE + 1 or not all(type(v) in (int, float) and math.isfinite(v) for v in (near, far))
            or not 0 < near < far):
        raise ValueError('细节图层尺寸或编码无效')
    rgb = _rgb(_bytes(item['image'], item['image_sha256'], MAX_IMAGE), (width, height))
    checks = []
    directory = render['manifest'].parent
    atlas_files = detail.get('files')
    args = (width, height), size, near, far, rgb, checks
    atlas = _frame_layers(workspace, directory, atlas_files, *args)
    if surface == 'atlas':
        atlas.block_states = render.get('block_states')
        return atlas, view, checks
    glazing_files = detail.get('glazing_files')
    if not isinstance(glazing_files, dict):
        raise ValueError('玻璃几何需要两个原始渲染都使用 render --glazing-buffers')
    names = [layer['file'] for layer in (*atlas_files.values(), *glazing_files.values())]
    if len(names) != len(set(names)):
        raise ValueError('玻璃几何与材质可见性图层须来自独立缓冲')
    geometry = _frame_layers(workspace, directory, glazing_files, *args)
    geometry.visual = atlas
    geometry.block_states = render.get('block_states')
    return geometry, view, checks


def visual_frames(reference, candidate):
    return reference.visual or reference, candidate.visual or candidate


def _camera_axes(camera):
    forward = np.subtract(camera['target'], camera['eye'], dtype=float)
    forward /= np.linalg.norm(forward)
    right = np.cross(forward, camera['up'])
    right /= np.linalg.norm(right)
    down = np.cross(forward, right)
    return forward, right, down


def _smooth_levels(luma, common, radii, boundary):
    def blur(array, radius):
        return smooth(array, 'gaussian', radius, boundary=boundary, method='spatial', backend='cpu')[0]

    weights = common.astype(float)
    pairs = []
    for radius in radii:
        support = blur(weights, radius)
        values = [np.divide(blur(channel * weights, radius), support, out=np.zeros_like(support), where=support > .01)
                  for channel in luma]
        pairs.append((values, support >= .5))
    return pairs


def _appearance(reference, candidate, valid, pixels_per_block):
    # A shared mask keeps sky and ignored pixels from leaking into the convolution.
    common = valid & reference.visible & candidate.visible
    luma = [frame.rgb.astype(float) @ np.array([.2126, .7152, .0722]) / 255
            for frame in (reference, candidate)]
    radii = [max(1, round(3 * scale * pixels_per_block / 4)) for scale in SCALES]
    pairs = _smooth_levels(luma, common, radii, 'zero')
    bands = []
    heat = np.zeros(common.shape, dtype=float)
    for low, high in zip(pairs, pairs[1:]):
        valid_band = common & low[1] & high[1]
        a, b = [np.abs(x - y) for x, y in zip(low[0], high[0])]
        bands.append((a, b, valid_band))
        heat = np.maximum(heat, np.where(valid_band, np.abs(a - b), 0))
    return Appearance(bands, luma, common, heat, radii)


def _edges(frame, membership, valid, axes, pixels_per_block):
    forward, right, down = axes
    edges = []
    # The directional difference kernel [-1, 1] is evaluated at each pair of
    # adjacent samples. A normal-plane residual removes the ramp on a sloped face.
    for previous, current, step in (
        ((slice(None), slice(None, -1)), (slice(None), slice(1, None)), right),
        ((slice(None, -1), slice(None)), (slice(1, None), slice(None)), down),
    ):
        a, b = frame.visible[previous], frame.visible[current]
        na, nb = frame.normal[previous], frame.normal[current]
        surface_delta = (frame.depth[current] - frame.depth[previous])[..., None] * forward + step / pixels_per_block
        residual = np.maximum(np.abs(np.sum(na * surface_delta, axis=-1)),
                              np.abs(np.sum(nb * surface_delta, axis=-1)))
        normal_jump = np.sum((na - nb) ** 2, axis=-1) >= NORMAL_THRESHOLD ** 2
        jump = (a ^ b) | (a & b & ((residual >= DEPTH_THRESHOLD) | normal_jump))
        result = np.zeros(valid.shape, dtype=bool)
        result[current] = (jump & valid[previous] & valid[current]
                           & (membership[previous] | membership[current]))
        edges.append(result)
    return np.stack(edges)


def _overlap_slices(width, height, dx, dy):
    x0, x1 = max(0, -dx), min(width, width - dx)
    y0, y1 = max(0, -dy), min(height, height - dy)
    return ((slice(None), slice(y0, y1), slice(x0, x1)),
            (slice(None), slice(y0 + dy, y1 + dy), slice(x0 + dx, x1 + dx)))


def _match(a, b, tolerance):
    missing, extra = a.copy(), b.copy()
    _, height, width = a.shape
    offsets = sorted((dx * dx + dy * dy, dx, dy)
                     for dx in range(-tolerance, tolerance + 1) for dy in range(-tolerance, tolerance + 1)
                     if dx * dx + dy * dy <= tolerance * tolerance and abs(dx) < width and abs(dy) < height)
    for _, dx, dy in offsets:
        source, target = _overlap_slices(width, height, dx, dy)
        matched = missing[source] & extra[target]
        missing[source] &= ~matched
        extra[target] &= ~matched
    return missing, extra


def _shift(reference, candidate, tolerance, pixels_per_block, axes, count_a, count_b):
    total_a, total_b = int(reference.sum()), int(candidate.sum())
    total = max(total_a, total_b)
    if min(total_a, total_b) / total < MIN_SHIFT_AGREEMENT:
        return None
    _, height, width = reference.shape
    shape = (2 * height - 1, 2 * width - 1)
    # Use the entire contours. Once the overlapping portion of a long ledge
    # has been claimed, its two unmatched ends alone no longer explain a shift.
    source = np.fft.rfft2(reference, s=shape, axes=(-2, -1))
    target = np.fft.rfft2(candidate, s=shape, axes=(-2, -1))
    overlap = np.rint(np.fft.irfft2(np.sum(np.conj(source) * target, axis=0), s=shape, axes=(-2, -1)))
    radius = round(MAX_SHIFT_BLOCKS * pixels_per_block)
    shifts = [(int(overlap[dy % shape[0], dx % shape[1]]), dx, dy)
              for dy in range(-min(radius, height - 1), min(radius, height - 1) + 1)
              for dx in range(-min(radius, width - 1), min(radius, width - 1) + 1)
              if tolerance ** 2 < dx * dx + dy * dy <= radius ** 2]
    if not shifts:
        return None
    best, dx, dy = max(shifts)
    recovered = best - (total_a - count_a)
    if best / total < MIN_SHIFT_AGREEMENT or recovered / max(count_a, count_b) < MIN_SHIFT_RECOVERY:
        return None
    # Repeating patterns can support distinct translations equally well.
    if any(count == best and (x - dx) ** 2 + (y - dy) ** 2 > tolerance ** 2
           for count, x, y in shifts):
        return None
    _, right, down = axes
    vector = (right * dx + down * dy) / pixels_per_block
    return dict(pixels=[dx, dy], world_blocks=[round(float(value), 3) for value in vector],
                agreement=round(best / total, 4))


def _locations(edges, frame, members, x0, y0):
    direction, y, x = np.where(edges)
    if not len(x):
        return None, None
    yy, xx = y + y0, x + x0
    pixel_box = [int(xx.min()), int(yy.min()), int(xx.max()) + 1, int(yy.max()) + 1]
    other_y = np.maximum(0, yy - (direction == 1))
    other_x = np.maximum(0, xx - (direction == 0))
    own = members[yy, xx]
    valid = own | members[other_y, other_x]
    positions = np.where(own[:, None], frame.blocks[yy, xx], frame.blocks[other_y, other_x])[valid]
    bounds = dict(lo=positions.min(axis=0).tolist(), hi=positions.max(axis=0).tolist()) if len(positions) else None
    return pixel_box, bounds


def _projected_region(bounds, view):
    camera = view['camera']
    width, height = view['width'], view['height']
    forward, right, down = _camera_axes(camera)
    corners = np.array(list(product(*zip(bounds[0], [stop + 1 for stop in bounds[1]]))))
    depth = (corners - camera['eye']) @ forward
    detail = view['detail_buffers']
    near, far = detail['near'], detail['far']
    if depth.max() <= near or depth.min() >= far:
        raise ValueError('构件方块范围在相机深度范围之外')
    points = (corners - camera['target']) @ np.stack((right, down)).T
    pixels = points * _scale(view) + [width / 2, height / 2]
    # Snap numerical noise at integer pixel boundaries before outward rounding.
    nearest = np.rint(pixels)
    pixels = np.where(np.abs(pixels - nearest) <= 1e-8, nearest, pixels)
    left, top = map(math.floor, pixels.min(axis=0))
    right, bottom = map(math.ceil, pixels.max(axis=0))
    projected = [left, top, right, bottom]
    crop = [max(0, left), max(0, top), min(width, right), min(height, bottom)]
    if not crop[0] < crop[2] or not crop[1] < crop[3]:
        raise ValueError('构件方块范围在相机画幅之外')
    clipped = crop != projected or depth.min() < near or depth.max() > far
    return dict(crop=crop, projected_crop=projected, projection_clipped=bool(clipped))


def _regions(records, width, height, size, *, view=None):
    if not isinstance(records, list) or not 1 <= len(records) <= 32:
        raise ValueError('细节诊断需要 1 至 32 个构件范围')
    result, seen = [], set()
    for row in records:
        required = {'id', 'bounds'}
        if not isinstance(row, dict) or not required <= row.keys() or row.keys() - required - {'crop'}:
            raise ValueError('构件范围须提供 id 和 bounds，可指定 crop')
        identifier, bounds = row['id'], row['bounds']
        if not isinstance(identifier, str) or not IDENTIFIER.fullmatch(identifier) or identifier in seen:
            raise ValueError('构件编号无效或重复')
        if (not isinstance(bounds, list) or len(bounds) != 2
                or any(not isinstance(point, list) or len(point) != 3 for point in bounds)
                or any(type(value) is not int for point in bounds for value in point)
                or any(not 0 <= lo <= hi < axis for lo, hi, axis in zip(*bounds, size))):
            raise ValueError('构件方块范围越界')
        if 'crop' in row and row['crop'] is not None:
            result.append(dict(row, crop=_crop(row['crop'], width, height)))
        elif 'crop' not in row and view is not None:
            result.append(dict(row, **_projected_region(bounds, view)))
        else:
            raise ValueError('构件须提供像素范围')
        seen.add(identifier)
    return result


def verified_regions(records, width, height, size, *, view):
    requests = []
    for row in records:
        entry = {key: row[key] for key in ('id', 'bounds')}
        if 'projected_crop' not in row and 'projection_clipped' not in row:
            entry['crop'] = row['crop']
        requests.append(entry)
    regions = _regions(requests, width, height, size, view=view)
    for region, record in zip(regions, records):
        if any(key not in record or type(value) is not type(record[key]) or value != record[key]
               for key, value in region.items()):
            raise ValueError('自动裁框与绑定相机重新投影的结果不一致')
    return regions


def region_pixels(frames, common, region):
    """Limit projected crops to surfaces inside the same world bounds in every frame."""
    if 'projected_crop' not in region:
        return common
    x0, y0, x1, y1 = region['crop']
    lo, hi = region['bounds']
    result = common.copy()
    for frame in frames:
        blocks = frame.blocks[y0:y1, x0:x1]
        result &= np.all((blocks >= lo) & (blocks <= hi), axis=-1)
    return result


def projected_footprint(region, view):
    """Intersect each pixel-centre sight line with the authorised world box."""
    if 'projected_crop' not in region:
        return None
    camera = view['camera']
    forward, right, down = _camera_axes(camera)
    x0, y0, x1, y1 = region['crop']
    scale = _scale(view)
    pixels_x = (np.arange(x0, x1)[None, :] + .5 - view['width'] / 2) / scale
    pixels_y = (np.arange(y0, y1)[:, None] + .5 - view['height'] / 2) / scale
    shape = (y1 - y0, x1 - x0)
    enter = np.full(shape, view['detail_buffers']['near'], dtype=float)
    exit = np.full(shape, view['detail_buffers']['far'], dtype=float)
    inside = np.ones(shape, dtype=bool)
    for eye, horizontal, vertical, step, lo, hi in zip(
            camera['eye'], right, down, forward, *region['bounds']):
        origin = eye + horizontal * pixels_x + vertical * pixels_y
        if step == 0:
            inside &= (origin >= lo) & (origin <= hi + 1)
            continue
        low = (lo - origin) / step
        high = (hi + 1 - origin) / step
        np.maximum(enter, np.minimum(low, high), out=enter)
        np.minimum(exit, np.maximum(low, high), out=exit)
    return inside & (enter <= exit)


def _classify(count_a, count_b, minimum, visible_edges, support, shift, shape_pixels, appearance_changed):
    if support < .25 or visible_edges < minimum:
        return 'inconclusive'
    if shift:
        return 'shifted'
    if count_a >= minimum and count_b < .60 * count_a:
        return 'missing'
    if count_b >= minimum and count_a < .60 * count_b:
        return 'extra'
    if max(count_a, count_b, shape_pixels) >= minimum:
        return 'geometry_changed'
    return 'appearance_only' if appearance_changed else 'matched'


def occupancy_changes(reference, candidate):
    return dict(added=candidate.block_states.keys() - reference.block_states.keys(),
                removed=reference.block_states.keys() - candidate.block_states.keys())


def visible_block_positions(region,frame,valid):
    x0,y0,x1,y1 = region['crop']
    crop = np.s_[y0:y1,x0:x1]
    visible = frame.visible[crop]&valid[crop]
    owners = np.unique(frame.blocks[crop][visible],axis=0)
    return set(map(tuple,owners.tolist()))


def change_visibility(region, reference, candidate, valid, changes, *, exact=None):
    """Count occupied cells with at least one eligible first-surface pixel."""
    lo, hi = region['bounds']
    groups = {}
    for name, frame in (('added', candidate), ('removed', reference)):
        points = {pos for pos in changes[name] if all(a <= p <= b for a, p, b in zip(lo, pos, hi))}
        unseen = points
        if points:
            unseen = points-visible_block_positions(region,frame,valid)
        if exact is not None:
            exact[name] = (points, points-unseen)
        groups[name] = dict(total=len(points), visible=len(points)-len(unseen),
                            unseen_examples=[list(p) for p in nsmallest(8, unseen)])
    total = sum(group['total'] for group in groups.values())
    seen = sum(group['visible'] for group in groups.values())
    status = 'unchanged' if not total else 'visible' if seen == total else 'partial' if seen else 'unseen'
    return dict(status=status, **groups)


def visibility_limits_status(status, *measurements, fixture=None, outline=None):
    return (status in ('matched', 'appearance_only')
            and (any(visibility[key]['total'] and not visibility[key]['visible']
                     for visibility in measurements for key in ('added', 'removed'))
                 or any(group is not None and fixture_visibility_limited(group) for group in (fixture,outline))))


def fixture_visibility_limited(fixture):
    return fixture['unverified_positions']>0 or any(
        fixture[key]['total'] and not fixture[key]['visible'] for key in ('added', 'removed'))


def hidden_changes(region):
    return (any(region.get(key, {}).get('status') == 'unseen' for key in ('change_visibility','shape_visibility'))
            or any(fixture_visibility_limited(region[key])
                   for key in ('fixture_visibility','wall_outline_visibility') if key in region))


def _region_contours(region,reference,candidate,valid,axes,pixels_per_block,tolerance):
    x0, y0, x1, y1 = region['crop']
    crop = np.s_[y0:y1, x0:x1]
    lo, hi = region['bounds']
    member = [frame.visible & np.all((frame.blocks >= lo) & (frame.blocks <= hi), axis=-1)
              for frame in (reference, candidate)]
    ref_edges, model_edges = [_edges(frame, mask, valid, axes, pixels_per_block)[:, crop[0], crop[1]]
                              for frame, mask in zip((reference, candidate), member)]
    missing, extra = _match(ref_edges, model_edges, tolerance)
    return member,ref_edges,model_edges,missing,extra


def _modeled_movement(offset,previous,current,region,reference,candidate,valid,axes,pixels_per_block):
    x0,y0,x1,y1 = region['crop']
    crop = np.s_[y0:y1,x0:x1]
    _,right,down = axes
    dx,dy = (round(float(np.dot(offset,axis))*pixels_per_block) for axis in (right,down))
    mask = valid[crop]
    location, edges = {},[]
    for name,frame,positions in (('reference',reference,previous),('candidate',candidate,current)):
        owned = owned_pixels(frame,positions,crop,valid)
        y,x = np.where(owned)
        location[name+'_pixels'] = [int(x.min())+x0,int(y.min())+y0,int(x.max())+x0+1,int(y.max())+y0+1] if x.size else None
        columns = tuple(zip(*positions,strict=True))
        location[name+'_blocks'] = dict(lo=list(map(min,columns)),hi=list(map(max,columns)))
        horizontal,vertical = np.zeros(mask.shape,dtype=bool),np.zeros(mask.shape,dtype=bool)
        horizontal[:,1:] = (owned[:,:-1]^owned[:,1:])&mask[:,:-1]&mask[:,1:]
        vertical[1:,:] = (owned[:-1,:]^owned[1:,:])&mask[:-1,:]&mask[1:,:]
        edges.append(np.stack((horizontal,vertical)))
    first,second = edges
    agreement = None
    height,width = mask.shape
    if max(int(first.sum()),int(second.sum())) and abs(dx)<width and abs(dy)<height:
        a,b = _overlap_slices(width,height,dx,dy)
        agreement = int((first[a]&second[b]).sum())/max(int(first.sum()),int(second.sum()))
    sight = ('confirmed' if dx or dy else 'screen_stationary') if agreement is not None and agreement>=MIN_SHIFT_AGREEMENT else (
        'unseen' if not any(location[name+'_pixels'] is not None for name in ('reference','candidate')) else 'partial')
    return dict(pixels=[dx,dy],world_blocks=list(offset),agreement=round(agreement,4) if agreement is not None else None,
                basis='modeled_blocks',visual_confirmation=sight,location=location)


def _alignment_result(translations,total,checked,tolerance,pixels_per_block):
    offsets = [row['world_blocks'] for row in translations]
    multiple = any(sum((a-b)**2 for a,b in zip(offset,prior,strict=True))>(tolerance/pixels_per_block)**2
                   for i,offset in enumerate(offsets) for prior in offsets[:i])
    return dict(candidate_windows=total,checked_windows=checked,truncated=total>MAX_LOCAL_ALIGNMENT_WINDOWS,
                multiple_offsets=multiple,translations=translations)


def local_alignment(region,reference,candidate,valid,axes,pixels_per_block,tolerance,*,contours=None):
    components = translated_components(reference.block_states or {},candidate.block_states or {},region['bounds'],MAX_SHIFT_BLOCKS)
    if components:
        moves = [_modeled_movement(*row,region,reference,candidate,valid,axes,pixels_per_block)
                 for row in components[:MAX_LOCAL_ALIGNMENT_WINDOWS]]
        return _alignment_result(moves,len(components),len(moves),tolerance,pixels_per_block)
    if contours is None:
        contours = _region_contours(region,reference,candidate,valid,axes,pixels_per_block,tolerance)
    member,ref_edges,model_edges,missing,extra = contours
    x0,y0,_,_ = region['crop']
    minimum = max(3,math.ceil(pixels_per_block*.35))
    translations,checked = [],0
    total = 0
    if min(int(missing.sum()),int(extra.sum()))>=minimum:
        windows,total = contour_windows(ref_edges,model_edges,missing,extra,pixels_per_block)
        for (left,top,right,bottom),mask in windows:
            crop = np.s_[:,top:bottom,left:right]
            if region.get('projection_clipped') and (x0+left==0 or y0+top==0
                    or x0+right==valid.shape[1] or y0+bottom==valid.shape[0]):
                continue
            if valid[y0+top:y0+bottom,x0+left:x0+right][mask].mean()<.8:
                continue
            a,b = ref_edges[crop]&mask,model_edges[crop]&mask
            lost,added = _match(a,b,tolerance)
            na,nb = int(lost.sum()),int(added.sum())
            if min(na,nb)<minimum:
                continue
            checked += 1
            move = _shift(a,b,tolerance,pixels_per_block,axes,na,nb)
            if move is None:
                continue
            location = {}
            for name,edges,frame,membership in zip(('reference','candidate'),(lost,added),(reference,candidate),member,strict=True):
                location[name+'_pixels'],location[name+'_blocks'] = _locations(edges,frame,membership,x0+left,y0+top)
            translations.append(dict(move,basis='visible_contour',visual_confirmation='confirmed',
                                     crop=[x0+left,y0+top,x0+right,y0+bottom],location=location))
    return _alignment_result(translations,total,checked,tolerance,pixels_per_block)


def _compare_region(region, reference, candidate, valid, axes, pixels_per_block, tolerance, appearance):
    x0,y0,x1,y1 = region['crop']
    crop = np.s_[y0:y1,x0:x1]
    contours = _region_contours(region,reference,candidate,valid,axes,pixels_per_block,tolerance)
    member,ref_edges,model_edges,missing,extra = contours
    count_a, count_b = int(missing.sum()), int(extra.sum())
    minimum = max(3, math.ceil(pixels_per_block * .35))
    shift = (_shift(ref_edges, model_edges, tolerance, pixels_per_block, axes, count_a, count_b)
             if min(count_a, count_b) >= minimum else None)
    alignment = local_alignment(region,reference,candidate,valid,axes,pixels_per_block,tolerance,contours=contours)
    if alignment['multiple_offsets']:
        shift = None
    shared = valid & reference.visible & candidate.visible & (member[0] | member[1])
    depth_changed = np.abs(reference.depth - candidate.depth) >= DEPTH_THRESHOLD
    normal_changed = np.sum((reference.normal - candidate.normal) ** 2, axis=-1) >= NORMAL_THRESHOLD ** 2
    changed = ((depth_changed | normal_changed) & shared)[crop]
    valid_fraction = float(valid[crop].mean())
    ref_pixels = int(ref_edges.sum())
    model_pixels = int(model_edges.sum())
    first, second = visual_frames(reference, candidate)
    metrics, appearance_changed = _appearance_metrics(first, second, crop, appearance, region)
    status = _classify(count_a, count_b, minimum, max(ref_pixels, model_pixels),
                       valid_fraction, shift, int(changed.sum()), appearance_changed)
    location_edges = (missing, extra)
    if status == 'geometry_changed' and max(count_a, count_b) < minimum:
        location_edges = (np.stack((changed, np.zeros_like(changed))),) * 2
    location = {}
    for name, edges, frame, mask in zip(('reference', 'candidate'), location_edges, (reference, candidate), member):
        location[name + '_pixels'], location[name + '_blocks'] = _locations(edges, frame, mask, x0, y0)
    result = dict(region, status=status, valid_fraction=round(valid_fraction, 4), location=location, shift=shift,
                  local_alignment=alignment,
                  appearance=metrics,
                  geometry=dict(reference_edges=ref_pixels, candidate_edges=model_pixels, reference_unmatched=count_a,
                                candidate_unmatched=count_b, changed_shared_pixels=int(changed.sum())))
    return result, (ref_edges & ~missing, missing, extra)


def _appearance_metrics(reference, candidate, crop, appearance, region):
    rgb_support = region_pixels((reference, candidate), appearance.common[crop], region)
    rgb_mae = (float(np.abs(reference.rgb[crop].astype(float) - candidate.rgb[crop])[rgb_support].mean() / 255)
               if rgb_support.any() else None)
    metrics = []
    for low, high, (a, b, support) in zip(SCALES, SCALES[1:], appearance.bands):
        sample = support[crop] & rgb_support
        first, second = a[crop][sample], b[crop][sample]
        metrics.append(dict(scale_blocks=[low, high], coverage=round(float(sample.mean()), 4),
                            reference_energy=round(float(first.mean()), 6) if first.size else None,
                            candidate_energy=round(float(second.mean()), 6) if second.size else None,
                            response_mae=round(float(np.abs(first - second).mean()), 6) if first.size else None))
    response = max(band['response_mae'] or 0 for band in metrics)
    changed = rgb_mae is not None and (
        rgb_mae >= APPEARANCE_THRESHOLD or (rgb_mae >= .001 and response >= BAND_RESPONSE_THRESHOLD))
    return dict(rgb_mae=round(rgb_mae, 6) if rgb_mae is not None else None, bands=metrics), changed


def _write_images(stage, reference, candidate, valid, appearance, overlays, regions):
    Image.fromarray(reference.rgb).save(stage / 'reference.png')
    Image.fromarray(candidate.rgb).save(stage / 'candidate.png')
    geometry = np.rint(candidate.rgb * .50).astype(np.uint8)
    for crop, masks in overlays:
        area = geometry[crop]
        for mask, color in zip(masks, ([103, 220, 149], [66, 161, 255], [255, 97, 78])):
            area[mask.any(axis=0)] = color
    geometry[~valid] = [112, 104, 79]
    geometry_image = Image.fromarray(geometry)
    arrows = ImageDraw.Draw(geometry_image)
    for region in regions:
        for move in region.get('local_alignment',{}).get('translations',[]):
            box = move['location']['reference_pixels']
            dx,dy = move['pixels']
            if box is None or not (dx or dy):
                continue
            x,y = (box[0]+box[2])/2,(box[1]+box[3])/2
            end = x+dx,y+dy
            length = math.hypot(dx,dy)
            u,v = dx/length,dy/length
            base = end[0]-5*u,end[1]-5*v
            color = (255,239,151) if move['visual_confirmation']=='confirmed' else (176,182,189)
            arrows.line([(x,y),end],fill=color,width=2)
            arrows.polygon([end,(base[0]-3*v,base[1]+3*u),(base[0]+3*v,base[1]-3*u)],fill=color)
    geometry_image.save(stage / 'geometry.png')
    strength = np.sqrt(np.clip(appearance.heat * 16, 0, 1))[..., None]
    heat = candidate.rgb * .35 * (1 - strength) + np.array([255, 165, 35]) * strength
    heat[~valid] = [112, 104, 79]
    Image.fromarray(np.rint(heat).astype(np.uint8)).save(stage / 'appearance.png')

    levels = Image.fromarray(np.rint(candidate.rgb * .45).astype(np.uint8))
    draw = ImageDraw.Draw(levels)
    colors = {'matched': (103, 220, 149), 'too_little': (90, 181, 255),
              'too_much': (255, 181, 54), 'different_scales': (221, 163, 255),
              'inconclusive': (198, 201, 206)}
    labels = dict(matched='matched', too_little='too little', too_much='too much',
                  different_scales='different scales', inconclusive='need evidence')
    for region in regions:
        x0, y0, x1, y1 = region['crop']
        status = region['detail_level']['status']
        color = colors[status]
        draw.rectangle((x0, y0, x1 - 1, y1 - 1), outline=color, width=2)
        label = region['id'] + ' / ' + labels[status]
        width = min(levels.width, int(draw.textlength(label)) + 10)
        x, y = min(x0, levels.width - width), max(0, y0 - 16)
        draw.rectangle((x, y, x + width - 1, y + 15), fill=(19, 28, 35))
        draw.text((x + 4, y + 2), label, fill=color)
    levels.save(stage / 'detail-level.png')


def _destination(workspace, request):
    destination = _workspace_path(workspace, request['output'])
    base = workspace / 'nbt_models/_workspaces/reference-reviews'
    if not destination.is_relative_to(base) or destination == base or destination.exists():
        raise ValueError('细节诊断输出须为 reference-reviews 下的新目录')
    return destination


def _scale(view):
    height = view['height']
    pixels_per_block = height / view['camera']['ortho_height']
    if not 2 <= pixels_per_block <= 128 / 6:
        raise ValueError('细节诊断需要每格 2 至 21.33 像素的采样尺度以评估四个卷积尺度')
    return pixels_per_block


def _valid_pixels(workspace, request, width, height, checks):
    valid = np.ones((height, width), dtype=bool)
    ignore_binding = None
    if 'ignore' in request:
        ignore = request['ignore']
        if not isinstance(ignore, dict) or set(ignore) != {'file', 'sha256'}:
            raise ValueError('遮挡掩模须提供文件及 SHA256')
        path = _workspace_path(workspace, ignore['file'])
        checks.append((path, ignore['sha256'], MAX_IMAGE))
        with Image.open(io.BytesIO(_bytes(*checks[-1]))) as image:
            if image.format != 'PNG' or image.size != (width, height):
                raise ValueError('遮挡掩模须为相同画幅的 PNG')
            valid = np.asarray(image.convert('L')) < 128
        ignore_binding = dict(ignore, file=path.relative_to(workspace).as_posix())
    return valid, ignore_binding


def compare_detail(workspace, request, *, fixture_samples=None, outline_samples=None, half_samples=None, block_samples=None):
    from nbt_review.detail_relief import (
        FINE_METHOD, METHOD as RELIEF_METHOD, PLACEMENT_METHOD, PLACEMENT_OBJECTIVE, PROJECTED_METHOD,
        fine_relief, shared_relief,
    )

    workspace = require_creative_workspace(workspace)
    required = {'reference', 'candidate', 'view', 'regions', 'output'}
    optional = {'ignore', 'geometry_surface', 'relief_objective'}
    if not isinstance(request, dict) or not required <= request.keys() or request.keys() - required - optional:
        raise ValueError('细节诊断请求字段无效')
    objective = request.get('relief_objective')
    if objective not in (None, PLACEMENT_OBJECTIVE):
        raise ValueError('未知几何起伏比较目标')
    surface = request.get('geometry_surface', 'atlas')
    if not isinstance(surface, str) or surface not in GEOMETRY_SCOPES:
        raise ValueError('未知细部几何表面模式')
    view_id = request['view']
    if not isinstance(view_id, str) or not IDENTIFIER.fullmatch(view_id):
        raise ValueError('细节诊断机位编号无效')
    destination = _destination(workspace, request)
    if isinstance(request['reference'], dict) and request['reference'].get('kind') == 'concept':
        if surface != 'atlas':
            raise ValueError('玻璃几何须比较两份模型渲染')
        if objective:
            raise ValueError('起伏位置须比较两份深度实图')
        from nbt_review.detail_concept import compare_concept
        return compare_concept(workspace, destination, request)
    reference, view, checks = _capture(workspace, request['reference'], view_id, surface=surface,
                                      include_blocks=True)
    candidate, other, candidate_checks = _capture(workspace, request['candidate'], view_id, surface=surface,
                                                 include_blocks=True)
    checks.extend(candidate_checks)
    if (not _camera_matches(view['camera'], other['camera']) or reference.size != candidate.size
            or any(view.get(key) != other.get(key) for key in ('width', 'height', 'quality', 'pixel_ratio', 'cuts', 'layer'))):
        raise ValueError('细节诊断需要相同相机、画幅、质量和模型画布')
    width, height = view['width'], view['height']
    pixels_per_block = _scale(view)
    regions = _regions(request['regions'], width, height, reference.size, view=view)
    relief_method = PROJECTED_METHOD if any('projected_crop' in region for region in regions) else RELIEF_METHOD
    valid, ignore_binding = _valid_pixels(workspace, request, width, height, checks)
    axes = _camera_axes(view['camera'])
    tolerance = max(1, round(.125 * pixels_per_block))
    visible = visual_frames(reference, candidate)
    appearance = _appearance(*visible, valid, pixels_per_block)
    basis = lighting_basis(view, other)
    changes = occupancy_changes(reference, candidate)
    shape_changes = same_block_changes(reference.block_states, candidate.block_states)
    fixtures = fixture_changes(reference.block_states, candidate.block_states)
    outlines = wall_outline_changes(reference.block_states,candidate.block_states)
    regional_changes = geometry_changes(reference.block_states,candidate.block_states)
    results, overlays = [], []
    measured_fixture_samples = {}
    measured_outline_samples = {}
    measured_half_samples = {}
    measured_block_samples = {}
    for region in regions:
        result, masks = _compare_region(region, reference, candidate, valid, axes, pixels_per_block, tolerance, appearance)
        block_exact = {} if block_samples is not None else None
        visibility = change_visibility(region, reference, candidate, valid, changes,exact=block_exact)
        if block_samples is not None:
            measured_block_samples[region['id']] = block_exact
        result['change_visibility'] = visibility
        half_exact = {} if half_samples is not None else None
        shape = measure(region, reference, candidate, valid, shape_changes, view, axes, pixels_per_block,exact=half_exact)
        if half_samples is not None:
            measured_half_samples[region['id']] = half_exact
        result['shape_visibility'] = shape
        exact = {}
        fixture = measure_fixture(region,reference,candidate,valid,fixtures,view,axes,pixels_per_block,exact=exact)
        if fixture_samples is not None:
            measured_fixture_samples[region['id']] = exact
        result['fixture_visibility'] = fixture
        result['fixture_volume'] = fixture_volume(exact,fixture['unverified_positions'])
        outline_exact = {} if outline_samples is not None else None
        outline = measure_fixture(region,reference,candidate,valid,outlines,view,axes,pixels_per_block,
                                  exact=outline_exact,method=WALL_OUTLINE_METHOD)
        if outline_samples is not None:
            measured_outline_samples[region['id']] = outline_exact
        result['wall_outline_visibility'] = outline
        result['regional_geometry'] = measure_region(region,regional_changes)
        if visibility_limits_status(result['status'], visibility, shape, fixture=fixture,outline=outline):
            result['visible_status'] = result['status']
            result['status'] = 'inconclusive'
        result['detail_level'] = appearance.detail_level(region, basis, visible)
        footprint = projected_footprint(region, view)
        if footprint is not None:
            result['projected_detail_level'] = appearance.projected_level(region,basis,visible,
                                                                          footprint,pixels_per_block)
        relief, _ = shared_relief((reference, candidate), valid, region, pixels_per_block, footprint=footprint)
        result['relief'] = relief[0]
        result['fine_relief'] = fine_relief((reference,candidate),valid,region,pixels_per_block,
                                           footprint=footprint,placement=bool(objective))
        results.append(result)
        x0, y0, x1, y1 = region['crop']
        overlays.append((np.s_[y0:y1, x0:x1], masks))
    record = dict(schema_version=1, kind='nbtcreator-detail-diagnostics', detail_alignment=summarize(results),
                  local_alignment_method=LOCAL_ALIGNMENT_METHOD,
                  relief_method=relief_method,fine_relief_method=FINE_METHOD,visibility_method=VISIBILITY_METHOD,
                  shape_visibility_method=SHAPE_VISIBILITY_METHOD,
                  fixture_visibility_method=FIXTURE_VISIBILITY_METHOD,
                  fixture_volume_method=FIXTURE_VOLUME_METHOD,
                  wall_outline_method=WALL_OUTLINE_METHOD,
                  regional_geometry_method=REGIONAL_GEOMETRY_METHOD,
                  view=view_id, camera=view['camera'],
                  size=[width, height], pixels_per_block=pixels_per_block, ignore=ignore_binding, regions=results,
                  geometry_scope=GEOMETRY_SCOPES[surface],
                  reference_input=dict(request['reference'], source_sha256=view['source_sha256'],
                                       geometry_sha256=view['geometry_sha256'], lighting=view['lighting'],
                                       lighting_options=view.get('lighting_options')),
                  candidate_input=dict(request['candidate'], source_sha256=other['source_sha256'],
                                       geometry_sha256=other['geometry_sha256'], lighting=other['lighting'],
                                       lighting_options=other.get('lighting_options')),
                  thresholds=dict(tolerance_pixels=tolerance, gaussian_radii_pixels=appearance.radii,
                                  max_shift_blocks=MAX_SHIFT_BLOCKS, min_shift_agreement=MIN_SHIFT_AGREEMENT,
                                  min_shift_recovery=MIN_SHIFT_RECOVERY, appearance_band_mae=BAND_RESPONSE_THRESHOLD,
                                  depth_blocks=DEPTH_THRESHOLD, normal_difference=NORMAL_THRESHOLD,
                                  appearance_rgb_mae=APPEARANCE_THRESHOLD),
                  approval_created=False)
    if surface != 'atlas':
        record['geometry_surface'] = surface
    if objective:
        record['fine_relief_placement_method'] = PLACEMENT_METHOD
    if relief_method == PROJECTED_METHOD:
        record['projected_detail_level_method'] = PROJECTED_DETAIL_METHOD
    report = _publish(workspace, destination, record, reference, candidate, valid, appearance, overlays,
                      [request['reference'], request['candidate']], checks)
    if fixture_samples is not None:
        fixture_samples.update(measured_fixture_samples)
    if outline_samples is not None:
        outline_samples.update(measured_outline_samples)
    if half_samples is not None:
        half_samples.update(measured_half_samples)
    if block_samples is not None:
        block_samples.update(measured_block_samples)
    return report


def _publish(workspace, destination, record, reference, candidate, valid, appearance, overlays, renders, checks):
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.detail-', dir=destination.parent) as temporary:
        stage = Path(temporary)
        _write_images(stage, reference, candidate, valid, appearance, overlays, record['regions'])
        files = {file.name: _hash(file.read_bytes()) for file in sorted(stage.glob('*.png'))}
        record['images'] = files
        report = stage / 'detail-report.json'
        raw = (json.dumps(record, ensure_ascii=False, indent=2) + '\n').encode('utf8')
        report.write_bytes(raw)
        for binding in renders:
            _render(workspace, binding)
        for check in checks:
            _bytes(*check)
        destination.mkdir()
        for name in files:
            os.rename(stage / name, destination / name)
        os.rename(report, destination / report.name)
    return dict(record, report=str(destination / report.name), report_sha256=_hash(raw))
