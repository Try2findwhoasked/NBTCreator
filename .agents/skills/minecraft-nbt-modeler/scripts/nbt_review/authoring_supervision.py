"""Bind package-local renders and review issues to an explicit checkpoint."""

import math

from nbt_agent import protocol
from nbt_agent.authoring_tasks import boxes, fields
from nbt_composition.large_assembly import _workspace_path
from nbt_composition.object_scene import inside
from nbt_composition.working_model import point
from nbt_project.authoring_runs import identifier
from nbt_review.blind_review import MAX_IMAGE, _camera_matches, _child, _json, _pair, _read, _render
from nbt_review.joint_visibility import JointVisibility
from nbt_review.reference_views import _hash


def _checkpoint(team, request):
    checkpoint = team['checkpoint']
    if not checkpoint or request['checkpoint_sha256'] != checkpoint['sha256']:
        protocol.error('SUPERVISION_CHECKPOINT_CHANGED', '局部候选已变化，请等待新的检查点')
    return checkpoint


def _reject(message):
    protocol.error('EVIDENCE_INVALID', message)


def _relative_binding(workspace, entry, key):
    fields(entry, f'{key} sha256')
    path = _workspace_path(workspace, entry[key])
    return dict(entry, **{key: path.relative_to(workspace).as_posix()})


def _manifest_bindings(workspace, manifests):
    if not isinstance(manifests, dict) or set(manifests) != {'baseline', 'candidate'}:
        _reject('请提供基线和候选的局部渲染')
    return {key: _relative_binding(workspace, row, 'manifest') for key, row in manifests.items()}


def _target_render(workspace, package, target, *, anchor=None):
    binding = {key: target[key] for key in ('manifest', 'sha256')}
    render = _render(workspace, binding)
    if len(render['images']) != 1:
        _reject('目标渲染须与已授权的单机位参考图一致')
    if anchor is None:
        if render['images'][0]['image_sha256'] != target['image_sha256']:
            _reject('目标渲染须与已授权的单机位参考图一致')
    else:
        original = _render(workspace,{key:anchor[key] for key in ('manifest','sha256')})
        if (len(original['images'])!=1 or original['images'][0]['image_sha256']!=anchor['image_sha256']
                or original.get('preview_snapshot') is not None or render.get('preview_snapshot') is not None
                or original['source']!=render['source']
                or any(original['report'][key]!=render['report'][key] for key in ('source_sha256','geometry_sha256'))):
            _reject('补拍须使用主机位已绑定的同一目标制作源')
    source = render['source']
    if source.suffix.lower() != '.snbt':
        _reject('局部诊断目标须来自普通 SNBT')
    from nbt_refine import read_master
    model, _ = read_master(source)
    if any(not any(inside(pos, box) for box in package['read_boxes']) for pos in model.blocks):
        _reject('目标渲染的模型含工作包读区外的方块')
    return binding


def _diagnostic_bindings(evidence):
    entries = evidence.get('diagnostics')
    if entries is not None:
        return entries
    entry = evidence.get('diagnostic')
    return [dict(entry, target=evidence.get('target'))] if entry else []


def read_diagnostics(workspace, evidence):
    for entry in _diagnostic_bindings(evidence):
        path = _workspace_path(workspace, entry['report'])
        yield path, _json(path, entry['sha256']), entry.get('target'), entry.get('manifests')


def _direct_target(target):
    return target and target.get('kind')!='concept' and 'from_view' not in target


def _primary_target_anchors(rows):
    return {report['view']:target for _,report,target,supplemental in rows
            if supplemental is None and _direct_target(target)
            and isinstance(report,dict) and isinstance(report.get('view'),str)}


def _verified_anchor_for(target, supplemental, anchors):
    if not supplemental:
        _reject('只有补拍诊断可沿用主机位的已绑定目标')
    anchor = anchors.get(target['from_view'])
    if not anchor or any(target[key]!=anchor[key] for key in ('ref','image_sha256')):
        _reject('补拍必须引用同一参考 ID 的主机位目标')
    return anchor


def _checkpoint_pair(workspace, checkpoint, manifests):
    try:
        before, after = _pair(workspace, [manifests['baseline'], manifests['candidate']])
    except (OSError, ValueError, KeyError, TypeError) as error:
        _reject('局部渲染证据无效：' + str(error))
    for name, render in [('baseline', before), ('candidate', after)]:
        expected = checkpoint[name]
        if (render['source'] != _workspace_path(workspace, expected['source'])
                or render['report']['source_sha256'] != expected['source_sha256']):
            _reject('实图须来自当前检查点的授权局部源')
    return before, after


def check_evidence(workspace, package, checkpoint, evidence, *, verify_levels=False, projected_inputs=None,
                   joint_result=None, regional_results=None, visible_reference=None, visible_shapes=None,
                   visible_fixtures=None, visible_outlines=None, visible_additions=None):
    manifests = evidence['manifests']
    primary = _checkpoint_pair(workspace, checkpoint, manifests)
    checked_views = list(primary[1]['report']['views'])
    views = {view['id'] for view in checked_views}
    if not set(package.get('expected_views', ())) <= views:
        _reject('局部渲染缺少工作包声明的机位')
    joint = (JointVisibility() if len(evidence.get('diagnostics', ())) > 1
             and (joint_result is not None or 'joint_visibility' in evidence) else None)
    seen, target_sources, bounds, supplemental_pairs = set(), set(), {}, {}
    rows = list(read_diagnostics(workspace,evidence))
    anchors = _primary_target_anchors(rows)
    for path, report, target, supplemental in rows:
        if not isinstance(report, dict) or not isinstance(report.get('view'), str):
            _reject('细节报告格式无效')
        view = report['view']
        if view in seen:
            _reject('多机位证据不能重复登记同一个机位')
        registered = views
        if supplemental is not None:
            if view in views:
                _reject('补拍诊断须使用主渲染清单之外的机位编号')
            identity = tuple((supplemental[key]['manifest'], supplemental[key]['sha256'])
                             for key in ('baseline', 'candidate'))
            if identity not in supplemental_pairs:
                pair = _checkpoint_pair(workspace, checkpoint, supplemental)
                if any(render.get('preview_snapshot') is not None for render in (*primary, *pair)):
                    _reject('联合补拍须使用检查点的实际局部模型渲染')
                if any(old['report']['geometry_sha256'] != new['report']['geometry_sha256']
                       for old, new in zip(primary, pair, strict=True)):
                    _reject('补拍几何须与主渲染中的检查点模型一致')
                supplemental_pairs[identity] = {row['id']: row for row in pair[1]['report']['views']}
            auxiliary = supplemental_pairs[identity]
            if view not in auxiliary:
                _reject('补拍诊断的机位与补拍渲染清单不一致')
            checked_views.append(auxiliary[view])
            registered = auxiliary.keys()
        anchor = _verified_anchor_for(target,supplemental,anchors) if target and 'from_view' in target else None
        regional = {} if regional_results is not None else None
        reference_samples = {} if visible_reference is not None else None
        shape_samples = {} if visible_shapes is not None else None
        fixture_samples = {} if visible_fixtures is not None else None
        outline_samples = {} if visible_outlines is not None else None
        added_samples = {} if visible_additions is not None else None
        inputs = _check_diagnostic(workspace, package, supplemental or manifests, registered, path, report, target, verify_levels,
                                   joint=joint,regional_result=regional,target_anchor=anchor,
                                   reference_samples=reference_samples,shape_samples=shape_samples,
                                   fixture_samples=fixture_samples,outline_samples=outline_samples,added_samples=added_samples)
        seen.add(view)
        if projected_inputs is not None and inputs is not None:
            projected_inputs[view] = inputs
        if regional_results is not None:
            regional_results[view] = regional
        if visible_reference is not None:
            visible_reference[view] = reference_samples
        if visible_shapes is not None:
            visible_shapes[view] = shape_samples
        if visible_fixtures is not None:
            visible_fixtures[view] = fixture_samples
        if visible_outlines is not None:
            visible_outlines[view] = outline_samples
        if visible_additions is not None:
            visible_additions[view] = added_samples
        if target and target.get('kind') != 'concept':
            target_sources.add(report['reference_input']['source_sha256'])
        for row in report['regions']:
            if bounds.setdefault(row['id'], row['bounds']) != row['bounds']:
                _reject('同名诊断区域在不同机位须使用相同世界范围')
    if len(target_sources) > 1:
        _reject('联合诊断的独立目标渲染须来自同一份制作源')
    summary = joint.summarize() if joint else None
    if 'joint_visibility' in evidence and (not summary or not summary['regions']
                                           or summary != evidence['joint_visibility']):
        _reject('联合入镜覆盖率与各机位实图重新计算结果不一致')
    if joint_result is not None and summary and summary['regions']:
        joint_result.update(summary)
    return checked_views


def _check_diagnostic(workspace, package, manifests, views, path, report, target, verify_levels,*,
                      joint=None,regional_result=None,target_anchor=None,reference_samples=None,
                      shape_samples=None,fixture_samples=None,outline_samples=None,added_samples=None):
    if (not isinstance(report, dict) or report.get('kind') != 'nbtcreator-detail-diagnostics'
            or report.get('schema_version') != 1 or report.get('approval_created') is not False):
        _reject('细节报告格式无效')
    if report.get('view') not in views:
        _reject('细节报告的机位与本次预览不一致')
    from nbt_review.detail_diagnostics import (
        GEOMETRY_SCOPES, LOCAL_ALIGNMENT_METHOD, VISIBILITY_METHOD, _appearance, _camera_axes, _capture, _scale,
        _valid_pixels, change_visibility, local_alignment, occupancy_changes, projected_footprint, verified_regions,
        visibility_limits_status, visible_block_positions, visual_frames,
    )
    from nbt_review.detail_level import PROJECTED_METHOD as PROJECTED_DETAIL_METHOD, lighting_basis
    from nbt_review.detail_relief import (
        FINE_METHOD, METHOD as RELIEF_METHOD, PLACEMENT_METHOD, PROJECTED_METHOD, fine_relief, shared_relief,
    )
    from nbt_review.fixture_shape_visibility import (
        LEGACY_METHOD as LEGACY_FIXTURE_METHOD, METHOD as FIXTURE_METHOD, VOLUME_METHOD, WALL_OUTLINE_METHOD,
        fixture_changes, fixture_volume, measure_fixture, wall_outline_changes,
    )
    from nbt_review.half_shape_visibility import METHOD as SHAPE_METHOD, measure, same_block_changes
    from nbt_review.regional_geometry import (
        LEGACY_METHOD as LEGACY_GEOMETRY_METHOD, METHOD as REGIONAL_GEOMETRY_METHOD, geometry_changes, measure_region,
    )
    concept = report.get('reference_input', {}).get('kind') == 'concept'
    if concept != (target is not None and target.get('kind') == 'concept'):
        _reject('概念图诊断须绑定工作包的对应独立参考图')
    has_local_alignment = ('local_alignment_method' in report or any(
        'local_alignment' in row for row in report['regions']))
    if has_local_alignment and (concept or report.get('local_alignment_method')!=LOCAL_ALIGNMENT_METHOD):
        _reject('局部位移须使用已知的成对模型量测方法')
    has_visibility = ('visibility_method' in report or any(
        'change_visibility' in row or 'visible_status' in row for row in report['regions']))
    if has_visibility and (concept or report.get('visibility_method') != VISIBILITY_METHOD):
        _reject('方块入镜覆盖率须使用已知的成对模型量测方法')
    has_shape = ('shape_visibility_method' in report or any('shape_visibility' in row for row in report['regions']))
    if has_shape and (concept or report.get('shape_visibility_method') != SHAPE_METHOD):
        _reject('半格入镜覆盖率须使用已知的成对模型量测方法')
    fixture_method = report.get('fixture_visibility_method')
    has_fixture = ('fixture_visibility_method' in report or any('fixture_visibility' in row for row in report['regions']))
    if has_fixture and (concept or fixture_method not in (LEGACY_FIXTURE_METHOD,FIXTURE_METHOD)):
        _reject('薄件入镜覆盖率须使用已知的成对模型量测方法')
    has_volume = ('fixture_volume_method' in report or any('fixture_volume' in row for row in report['regions']))
    if has_volume and (not has_fixture or report.get('fixture_volume_method')!=VOLUME_METHOD):
        _reject('薄件占用体积须绑定薄件差异盒')
    compute_fixture = has_fixture or (regional_result is not None and not concept)
    has_outline = ('wall_outline_method' in report or any('wall_outline_visibility' in row for row in report['regions']))
    if has_outline and (concept or report.get('wall_outline_method')!=WALL_OUTLINE_METHOD):
        _reject('石墙轮廓须使用已知的成对模型量测方法')
    has_regional = ('regional_geometry_method' in report or any('regional_geometry' in row for row in report['regions']))
    regional_method = report.get('regional_geometry_method')
    if has_regional and (concept or regional_method not in (LEGACY_GEOMETRY_METHOD,REGIONAL_GEOMETRY_METHOD)):
        _reject('区域构造几何须使用已知的模型占用量测方法')
    compute_regional = has_regional or (regional_result is not None and not concept)
    surface = report.get('geometry_surface', 'atlas')
    if (not isinstance(surface, str) or surface not in GEOMETRY_SCOPES or (concept and surface != 'atlas')
            or (not concept and report.get('geometry_scope') != GEOMETRY_SCOPES[surface])):
        _reject('细节报告的几何表面模式未与证据一致')
    has_relief = 'relief_method' in report or any('relief' in row for row in report['regions'])
    method = report.get('relief_method')
    if has_relief and (concept or method not in (RELIEF_METHOD, PROJECTED_METHOD)):
        _reject('几何起伏须使用经绑定的正交深度与已知量测方法')
    has_fine = 'fine_relief_method' in report or any('fine_relief' in row for row in report['regions'])
    if has_fine and (concept or report.get('fine_relief_method')!=FINE_METHOD):
        _reject('近尺度起伏须使用经绑定的正交深度与已知量测方法')
    has_placement = 'fine_relief_placement_method' in report or any(
        'placement' in band for row in report['regions'] for band in row.get('fine_relief', {}).get('bands', []))
    if has_placement and (not has_fine or report.get('fine_relief_placement_method') != PLACEMENT_METHOD):
        _reject('起伏位置须使用经绑定的正交深度与已知量测方法')
    has_projected_detail = ('projected_detail_level_method' in report
                            or any('projected_detail_level' in row for row in report['regions']))
    if has_projected_detail and (concept or report.get('projected_detail_level_method')!=PROJECTED_DETAIL_METHOD):
        _reject('投影频带须使用已知的成对模型量测方法')
    bindings = [('candidate', manifests['candidate'])]
    if not concept:
        reference = _target_render(workspace,package,target,anchor=target_anchor) if target else manifests['baseline']
        bindings.append(('reference', reference))
    candidate_view, candidate_frame = None, None
    for name, binding in bindings:
        record = report[name + '_input']
        if _relative_binding(workspace, {key: record[key] for key in ('manifest', 'sha256')}, 'manifest') != binding:
            _reject('细节报告须比较原局部预览的两个渲染清单')
        try:
            frame, view, _ = _capture(workspace, binding, report['view'], surface=surface,
                                      include_blocks=has_visibility or has_shape or compute_fixture or has_outline
                                                     or compute_regional or has_local_alignment)
            if (any(record.get(key) != view.get(key) for key in
                    ('source_sha256', 'geometry_sha256', 'lighting', 'lighting_options'))
                    or not _camera_matches(report['camera'], view['camera'])
                    or report['size'] != [view['width'], view['height']]
                    or report['pixels_per_block'] != _scale(view)):
                _reject('细节报告的源模型、机位或照明与实图不一致')
            if name == 'candidate':
                candidate_view, candidate_frame = view, frame
            elif (frame.size != candidate_frame.size or any(view.get(key) != candidate_view.get(key)
                   for key in ('quality', 'pixel_ratio', 'cuts', 'layer'))):
                _reject('细节报告需要一致的模型画布和渲染设置')
        except (OSError, ValueError, KeyError, TypeError) as error:
            _reject('细节报告所用的渲染证据已失效：' + str(error))
    recompute = (verify_levels and target and not concept
                 and any('detail_level' in row for row in report['regions']))
    recompute_projected_detail = verify_levels and has_projected_detail
    recompute_relief = verify_levels and has_relief
    recompute_fine = verify_levels and has_fine
    try:
        width, height = candidate_view['width'], candidate_view['height']
        regions = verified_regions(report['regions'], width, height, candidate_frame.size,
                                   view=None if concept else view)
        if method == PROJECTED_METHOD and not any('projected_crop' in region for region in regions):
            _reject('投影采样覆盖率须绑定自动裁框')
        mask = {'ignore': report['ignore']} if report.get('ignore') is not None else {}
        if (mask or recompute or recompute_projected_detail or recompute_relief or recompute_fine or has_local_alignment
                or has_visibility or has_shape or compute_fixture or has_outline):
            valid, _ = _valid_pixels(workspace, mask, width, height, [])
    except (OSError, ValueError, KeyError, TypeError) as error:
        _reject('细节报告的裁框或遮挡掩模已失效：' + str(error))
    fixture_results = {}
    if has_local_alignment:
        scale = _scale(view)
        axes = _camera_axes(view['camera'])
        tolerance = max(1,round(.125*scale))
        for region,row in zip(regions,report['regions'],strict=True):
            measured = local_alignment(region,frame,candidate_frame,valid,axes,scale,tolerance)
            if measured!=row.get('local_alignment') or (measured['multiple_offsets'] and row.get('shift') is not None):
                _reject('局部位移与成对深度实图重新计算结果不一致：' + region['id'])
    if has_visibility or has_shape or compute_fixture or has_outline:
        changes = occupancy_changes(frame,candidate_frame) if has_visibility else None
        shapes = same_block_changes(frame.block_states,candidate_frame.block_states) if has_shape else None
        fixtures = fixture_changes(frame.block_states,candidate_frame.block_states) if compute_fixture else None
        outlines = wall_outline_changes(frame.block_states,candidate_frame.block_states) if has_outline else None
        axes = _camera_axes(view['camera'])
        scale = _scale(view)
        for region, row in zip(regions, report['regions']):
            measurements = []
            exact = {} if (joint is not None or has_volume or shape_samples is not None
                           or fixture_samples is not None or outline_samples is not None or added_samples is not None) else None
            if has_visibility:
                visibility = change_visibility(region,frame,candidate_frame,valid,changes,exact=exact)
                if visibility != row.get('change_visibility'):
                    _reject('方块入镜覆盖率与实图重新计算结果不一致：' + region['id'])
                measurements.append(visibility)
                if reference_samples is not None:
                    reference_samples[region['id']] = visible_block_positions(region,frame,valid)
                if added_samples is not None:
                    added_samples[region['id']] = exact['added'][1]
                if joint is not None:
                    joint.add(report,target,region,'block',visibility,exact)
            if has_shape:
                shape = measure(region,frame,candidate_frame,valid,shapes,view,axes,scale,exact=exact)
                if shape != row.get('shape_visibility'):
                    _reject('半格入镜覆盖率与实图重新计算结果不一致：' + region['id'])
                measurements.append(shape)
                if shape_samples is not None:
                    shape_samples[region['id']] = {direction:exact[direction][1] for direction in ('added','removed')}
                if joint is not None:
                    joint.add(report,target,region,'half',shape,exact)
            fixture = None
            if compute_fixture:
                measured = measure_fixture(region,frame,candidate_frame,valid,fixtures,view,axes,scale,
                                           exact=exact if has_fixture else None,method=fixture_method or FIXTURE_METHOD)
                fixture_results[region['id']] = measured
            if has_fixture:
                fixture = fixture_results[region['id']]
                if fixture != row.get('fixture_visibility'):
                    _reject('薄件入镜覆盖率与实图重新计算结果不一致：' + region['id'])
                if has_volume and fixture_volume(exact,fixture['unverified_positions'])!=row.get('fixture_volume'):
                    _reject('薄件占用体积与制作源重新计算结果不一致：' + region['id'])
                if fixture_samples is not None:
                    fixture_samples[region['id']] = {direction:exact[direction][1] for direction in ('added','removed')}
                if joint is not None:
                    joint.add(report,target,region,'fixture',fixture,exact)
            outline = None
            if has_outline:
                outline = measure_fixture(region,frame,candidate_frame,valid,outlines,view,axes,scale,
                                          exact=exact,method=WALL_OUTLINE_METHOD)
                if outline != row.get('wall_outline_visibility'):
                    _reject('石墙轮廓入镜覆盖率与实图重新计算结果不一致：' + region['id'])
                if outline_samples is not None:
                    outline_samples[region['id']] = {direction:exact[direction][1] for direction in ('added','removed')}
                if joint is not None:
                    joint.add(report,target,region,'wall_outline',outline,exact)
            if visibility_limits_status(row['status'], *measurements, fixture=fixture,outline=outline):
                _reject('入镜覆盖率与实图重新计算结果不一致：' + region['id'])
            if 'visible_status' in row and (row['status'] != 'inconclusive'
                                            or not visibility_limits_status(row['visible_status'], *measurements,
                                                                            fixture=fixture,outline=outline)):
                _reject('入镜覆盖率与可见几何结论不一致：' + region['id'])
    if compute_regional:
        occupancy = (geometry_changes(frame.block_states,candidate_frame.block_states)
                     if regional_method!=LEGACY_GEOMETRY_METHOD or regional_result is not None else None)
        recorded = (geometry_changes(frame.block_states,candidate_frame.block_states,method=LEGACY_GEOMETRY_METHOD)
                    if regional_method==LEGACY_GEOMETRY_METHOD else occupancy)
        for region,row in zip(regions,report['regions'],strict=True):
            if has_regional and measure_region(region,recorded)!=row.get('regional_geometry'):
                _reject('区域构造几何与制作源重新计算结果不一致：' + region['id'])
            if regional_result is not None:
                regional_result[region['id']] = measure_region(region,occupancy)
                regional_result[region['id']]['fixture_visibility'] = fixture_results[region['id']]
    if recompute or recompute_projected_detail:
        visible = visual_frames(frame, candidate_frame)
        scale = _scale(candidate_view)
        appearance = _appearance(*visible, valid, scale)
        basis = lighting_basis(view, candidate_view)
        for region, row in zip(regions, report['regions'], strict=True):
            if recompute and appearance.detail_level(region, basis, visible) != row.get('detail_level'):
                _reject('细节报告的频带与实图重新计算结果不一致：' + region['id'])
            if recompute_projected_detail:
                footprint = projected_footprint(region, view)
                if footprint is None:
                    if 'projected_detail_level' in row:
                        _reject('投影频带须绑定自动裁框：' + region['id'])
                elif appearance.projected_level(region,basis,visible,footprint,scale)!=row.get('projected_detail_level'):
                    _reject('投影频带的样本与实图重新计算结果不一致：' + region['id'])
    if recompute_relief:
        for region, row in zip(regions, report['regions']):
            footprint = projected_footprint(region, view) if method == PROJECTED_METHOD else None
            relief, _ = shared_relief((frame, candidate_frame), valid, region, _scale(candidate_view),
                                      footprint=footprint)
            if relief[0] != row.get('relief'):
                _reject('几何起伏与深度回读结果不一致：' + region['id'])
    if recompute_fine:
        for region,row in zip(regions,report['regions'],strict=True):
            measured = fine_relief((frame,candidate_frame),valid,region,_scale(candidate_view),
                                   footprint=projected_footprint(region,view),placement=has_placement)
            if measured!=row.get('fine_relief'):
                _reject('近尺度起伏与深度回读结果不一致：' + region['id'])
    if concept:
        from nbt_review.detail_concept import inspect_concept_binding
        try:
            bound = inspect_concept_binding(workspace, report, view)
        except (OSError, ValueError, KeyError, TypeError) as error:
            _reject('概念图或标注已失效：' + str(error))
        if bound != {'file': target['file'], 'sha256': target['image_sha256']}:
            _reject('概念图诊断与已授权的目标图片不一致')
    for region in report['regions']:
        lo, hi = region['bounds']
        boxes([dict(lo=lo, hi=hi)], package['read_boxes'])
    files = report['images']
    expected = {'reference.png', 'candidate.png', 'geometry.png', 'appearance.png'}
    if 'detail_alignment' in report:
        expected.add('detail-level.png')
    if set(files) != expected:
        _reject('细节报告缺少图像')
    for filename, expected in files.items():
        if _hash(_read(_child(workspace, path.parent, filename), MAX_IMAGE)) != expected:
            _reject('细节报告图像已变化')
    if recompute_relief and target and method == PROJECTED_METHOD:
        return frame, candidate_frame, view, valid


def detail_summary(workspace, evidence):
    """Return a bounded display projection from already verified image evidence."""
    views = []
    for _, report, target, supplemental in read_diagnostics(workspace, evidence):
        view = _detail_summary(report, target)
        if supplemental is not None:
            view['supplemental'] = True
        views.append(view)
    if not views:
        return None
    if len(views) == 1:
        return views[0]
    summary = dict(views=views)
    if 'joint_visibility' in evidence:
        summary['joint_visibility'] = evidence['joint_visibility']
    return summary


def _detail_summary(report, target):
    regions = []
    for row in report['regions'][:32]:
        level = row.get('detail_level') or {}
        bands = []
        for band in level.get('bands', [])[:3]:
            scale = band['scale_blocks']
            coverage, delta = band['coverage'], band['delta']
            if (scale not in ([1, 2], [2, 4], [4, 8])
                    or type(coverage) not in (int, float) or not 0 <= coverage <= 1
                    or (delta is not None and (type(delta) not in (int, float) or not math.isfinite(delta)))):
                raise ValueError('细节频带显示数据无效')
            bands.append(dict(scale_blocks=scale, status=band['status'], coverage=coverage, delta=delta))
        region = dict(id=identifier(row['id']), geometry=row['status'],
                      status=level.get('status', 'inconclusive'), basis=level.get('basis'), bands=bands)
        if 'local_alignment' in row:
            local = row['local_alignment']
            region['local_alignment'] = dict(multiple_offsets=local['multiple_offsets'],
                translations=[dict(world_blocks=move['world_blocks'],reference_blocks=move['location']['reference_blocks'],
                                   visual_confirmation=move['visual_confirmation'])
                              for move in local['translations'][:6]])
        if 'projected_crop' in row:
            region.update(projected_crop=row['projected_crop'], crop=row['crop'],
                          projection_clipped=row['projection_clipped'])
        if 'projected_detail_level' in row:
            region['projected_detail_level'] = [dict(
                scale_blocks=band['scale_blocks'], status=band['status'], delta=band['delta'],
                coverage=band['coverage'], samples=band['samples'], eligible_samples=band['eligible_samples'],
                **{key:band[key] for key in ('coverage_gap',) if key in band})
                for band in row['projected_detail_level']['bands'][:4]]
        for name in ('change_visibility','shape_visibility','fixture_visibility','wall_outline_visibility'):
            if name in row:
                coverage = row[name]
                region[name] = dict(status=coverage['status'], **{
                    key: {field: coverage[key][field] for field in ('total', 'visible')} for key in ('added', 'removed')
                })
                if name in ('fixture_visibility','wall_outline_visibility'):
                    unseen = coverage['added']['unseen_examples'] or coverage['removed']['unseen_examples']
                    region[name].update(unverified_positions=coverage['unverified_positions'],
                                        first_unseen_position=unseen[0]['position'] if unseen else None,
                                        first_unverified_position=next(iter(coverage['unverified_examples']), None))
        if 'fixture_volume' in row:
            region['fixture_volume'] = row['fixture_volume']
        for name in ('relief','fine_relief'):
            if name not in row:
                continue
            relief = row[name]
            region[name] = dict(status=relief['status'], bands=[dict(
                scale_blocks=band['scale_blocks'], status=band['status'], coverage=band['coverage'],
                delta_blocks=band['delta_blocks'], candidate_block=band['location']['candidate_block']
                if band['location'] else None, **{key: band[key] for key in
                    ('samples', 'eligible_samples', 'frame_coverage', 'coverage_gap', 'placement') if key in band})
                for band in relief['bands'][:3]])
        regions.append(region)
    summary = dict(view=report['view'], reference_kind=('baseline' if not target else
                   'concept' if target.get('kind') == 'concept' else 'target'), regions=regions)
    if target and 'from_view' in target:
        summary['target_from_view'] = target['from_view']
    if report.get('geometry_surface') == 'glazing':
        summary['geometry_surface'] = 'glazing'
    return summary


def _require_current_target_anchors(workspace,checkpoint,evidence):
    inherited = [entry for entry in _diagnostic_bindings(evidence) if 'from_view' in (entry.get('target') or {})]
    if not inherited:
        return
    previous = checkpoint.get('evidence')
    if not previous or previous['checkpoint_sha256']!=checkpoint['sha256']:
        _reject('请先为当前检查点绑定主机位的独立目标')
    primary_entries = [entry for entry in _diagnostic_bindings(previous)
                       if 'manifests' not in entry and _direct_target(entry.get('target'))]
    prior_anchors = _primary_target_anchors(read_diagnostics(workspace,dict(diagnostics=primary_entries)))
    anchors = _primary_target_anchors(read_diagnostics(workspace,evidence))
    for entry in inherited:
        target = entry['target']
        anchor = _verified_anchor_for(target,entry.get('manifests'),anchors)
        if prior_anchors.get(target['from_view'])!=anchor:
            _reject('补拍须沿用当前检查点已绑定的主机位目标')


def bind_evidence(workspace, run, package, team, request):
    checkpoint = _checkpoint(team, request)
    manifests = _manifest_bindings(workspace, request['manifests'])
    evidence = dict(manifests=manifests, checkpoint_sha256=checkpoint['sha256'])
    if 'diagnostics' in request:
        entries = request['diagnostics']
        if ('diagnostic' in request or 'target' in request or not isinstance(entries, list) or not 1 <= len(entries) <= 4):
            _reject('请为多机位证据独立登记一至四份报告及各自目标')
        normalized = []
        for row in entries:
            fields(row, 'report sha256 target manifests')
            entry = _relative_binding(workspace, {key: row[key] for key in ('report', 'sha256')}, 'report')
            if 'target' in row:
                entry['target'] = _bind_target(workspace, run, package, row['target'])
            if 'manifests' in row:
                entry['manifests'] = _manifest_bindings(workspace, row['manifests'])
            normalized.append(entry)
        evidence['diagnostics'] = normalized
    elif 'diagnostic' in request:
        evidence['diagnostic'] = _relative_binding(workspace, request['diagnostic'], 'report')
    if 'target' in request:
        if 'diagnostic' not in evidence:
            _reject('独立诊断目标需要工作包已授权的完整参考图和细节报告')
        evidence['target'] = _bind_target(workspace, run, package, request['target'])
    _require_current_target_anchors(workspace,checkpoint,evidence)
    joint = {}
    evidence['views'] = [view['id'] for view in check_evidence(workspace, package, checkpoint, evidence,
                                                               verify_levels=True,joint_result=joint)]
    if joint:
        evidence['joint_visibility'] = joint
    evidence['sha256'] = protocol.fingerprint('authoring_supervision_evidence', evidence)
    checkpoint['evidence'] = evidence
    return evidence


def _bind_target(workspace, run, package, target):
    fields(target, 'ref manifest sha256 from_view')
    source = next((image for image in (run['references'] or {}).get('images', [])
                   if image['id'] == target['ref'] and image['id'] in package['reference_refs']), None)
    if not source:
        _reject('独立诊断目标需要工作包已授权的完整参考图')
    if set(target) == {'ref'}:
        return dict(kind='concept', ref=source['id'], file=source['path'], image_sha256=source['sha256'])
    if not {'manifest','sha256'}<=target.keys():
        _reject('补拍和模型目标需要渲染清单及哈希')
    result = dict(_relative_binding(workspace,{key:target[key] for key in ('manifest','sha256')},'manifest'),
                  ref=source['id'],image_sha256=source['sha256'])
    if 'from_view' in target:
        result['from_view'] = identifier(target['from_view'])
    return result


def _finding(run, package, team, checkpoint, row):
    fields(row, 'id task_id interface_id pos state severity note recheck')
    key = identifier(row['id'])
    previous = team['issues'].get(key)
    state = row['state']
    if state not in ('open', 'resolved', 'inconclusive', 'escalated') or row['severity'] not in ('required', 'advisory'):
        raise ValueError('监理意见状态或严重度无效')
    if any(not isinstance(row[key], str) or not 1 <= len(row[key].strip()) <= 2000 for key in ('note', 'recheck')):
        raise ValueError('监理意见需要具体观察和复验条件')
    position = point(row['pos'])
    task_id, interface_id = row.get('task_id'), row.get('interface_id')
    if state == 'escalated' or interface_id:
        interface = next((item for item in run.get('interfaces', [])
                          if item['id'] == interface_id and interface_id in package.get('interfaces', [])), None)
        if (task_id or not interface or not inside(position, interface['box'])
                or not any(inside(position, box) for box in package['read_boxes'])):
            protocol.error('SUPERVISION_ISSUE_OUT_OF_SCOPE', '跨包意见须指向已授权的共享接口')
        owner = package['parent_id']
    else:
        task = team['tasks'].get(task_id)
        if not task or not inside(position, task['write_box']):
            protocol.error('SUPERVISION_ISSUE_OUT_OF_SCOPE', '局部意见须指向任务写区内的位置')
        owner = task_id
    if previous and (previous.get('task_id'), previous.get('interface_id')) != (task_id, interface_id):
        raise ValueError('同一意见 ID 的目标任务或接口必须一致')
    if state == 'resolved' and previous is None:
        raise ValueError('只可复验并关闭已登记的问题')
    return dict(row, owner=owner, revision=(previous or {}).get('revision', 0) + 1,
                checkpoint_sha256=checkpoint['sha256'], evidence_sha256=checkpoint['evidence']['sha256'])


def record_review(workspace, run, package, team, request, actor):
    checkpoint = _checkpoint(team, request)
    evidence = checkpoint.get('evidence')
    if not evidence or request['evidence_sha256'] != evidence['sha256']:
        _reject('监理意见需要当前候选的有效局部实图回执')
    check_evidence(workspace, package, checkpoint, evidence)
    status, note = request['status'], request['note']
    if status not in ('accepted', 'needs_changes', 'inconclusive') or not 1 <= len(note.strip()) <= 2000:
        raise ValueError('记录有效的监理决定和观察')
    if len(request['findings']) > 16 or len(team['reviews']) >= 64:
        raise ValueError('包内审阅轮次或单轮意见数超出上限')
    findings = [_finding(run, package, team, checkpoint, row) for row in request['findings']]
    ids = {row['id']: row for row in findings}
    if len(ids) != len(findings):
        raise ValueError('同轮意见 ID 必须唯一')
    issues = dict(team['issues'], **ids)
    if status == 'accepted' and any(row['severity'] == 'required' and row['state'] != 'resolved'
                                    for row in issues.values()):
        protocol.error('SUPERVISION_ISSUES_OPEN', '必做问题须落实或交由上级处理，当前候选不可接受')
    review = dict(status=status, note=note, actor=actor, findings=findings, checkpoint_sha256=checkpoint['sha256'],
                  evidence_sha256=evidence['sha256'], revision=len(team['reviews']) + 1, approval_created=False)
    review['sha256'] = protocol.fingerprint('authoring_supervision_review', review)
    team['issues'] = issues
    team['reviews'].append(review)
    return review
