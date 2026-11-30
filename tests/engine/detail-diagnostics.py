"""Real-render regression and reproducible evidence for the window/eave pilot."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest

import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'support'))
from detail_fixture import (
    ENGINE as SCRIPTS, EAVE, IMAGE_SIZE, VIEW, WINDOW, annotated_reference, model, render_source, sha, write_json,
)
from nbt_review.detail_concept import _directional_shift, _internal_break
from nbt_review.detail_candidate_review import review_detail_candidates
from nbt_review.detail_diagnostics import (
    _appearance, _camera_axes, _capture, _match, _regions, compare_detail, projected_footprint,
)
from nbt_snbt import save_snbt


WALL = dict(id='wall', crop=[80, 211, 272, 241], bounds=[[2, 1, 3], [15, 3, 3]])
LEVEL_LABELS = dict(too_little='细节偏少', too_much='细节偏多', different_scales='细节尺度不同',
                    matched='程度匹配', inconclusive='证据不足')


def render_fixture(workspace):
    inputs = workspace / 'inputs'
    inputs.mkdir()
    camera = inputs / 'front.json'
    night = inputs / 'front-night.json'
    write_json(camera, [VIEW])
    write_json(night, [dict(VIEW, lighting='night')])
    manifests = {}
    for case in ('reference', 'missing', 'shifted', 'lighting', 'texture', 'level_reference',
                 'sparse_detail', 'dense_detail', 'matched_detail'):
        source_case = 'reference' if case == 'lighting' else case
        source = workspace / 'nbt_models' / 'standalone' / 'facade' / source_case / 'master' / 'model.snbt'
        if not source.exists():
            source.parent.mkdir(parents=True)
            save_snbt(source, model(case), set())
        manifests[case] = render_source(workspace, source, night if case == 'lighting' else camera,
                                        workspace / 'renders' / case)
    return manifests


def compare_case(workspace, manifests, case, *, regions=None, ignored=None, reference='reference'):
    output = f'nbt_models/_workspaces/reference-reviews/{case}'
    request = dict(reference=manifests[reference], candidate=manifests[case],
                   view='front', regions=regions or [WINDOW, EAVE], output=output)
    if ignored is not None:
        request['ignore'] = ignored
    request_file = workspace / 'inputs' / f'{case}-request.json'
    write_json(request_file, request)
    run = subprocess.run([sys.executable, '-B', str(SCRIPTS / 'nbt_reference_views.py'),
                          'detail-compare', '--request', str(request_file)],
                         cwd=workspace, capture_output=True, text=True, encoding='utf8', timeout=60)
    if run.returncode:
        raise RuntimeError(run.stdout + run.stderr)
    return workspace / output, json.loads(run.stdout)


def overview(workspace, comparisons):
    columns = ('Reference', 'Candidate', 'Detail level', 'Geometry')
    first = comparisons[0][0] / 'reference.png'
    with Image.open(first) as image:
        width, height = image.size
    font = ImageFont.load_default(size=17)
    title = ImageFont.load_default(size=23)
    gutter, label, top, row_gap = 12, 112, 65, 14
    canvas = Image.new('RGB', (label + 4 * (width + gutter), top + len(comparisons) * (height + row_gap) + 35),
                       '#131b23')
    draw = ImageDraw.Draw(canvas)
    draw.text((14, 9), 'Window bay and eave | fixed orthographic view', font=title, fill='#eef4f9')
    for column, name in enumerate(columns):
        draw.text((label + column * (width + gutter), 42), name, font=font, fill='#dae4ec')
    for index, (folder, case) in enumerate(comparisons):
        y = top + index * (height + row_gap)
        draw.text((14, y + 8), case, font=font, fill='#dae4ec')
        for column, name in enumerate(('reference', 'candidate', 'detail-level', 'geometry')):
            with Image.open(folder / f'{name}.png') as image:
                canvas.paste(image, (label + column * (width + gutter), y))
    draw.text((14, canvas.height - 29),
              'Detail level: blue = too little, amber = too much, purple = different scales, green = matched.',
              font=font, fill='#dae4ec')
    canvas.save(workspace / 'comparison.png')


def summary(workspace, reports):
    labels = dict(missing='檐口缺段', shifted='窗套平移', lighting='只改光照', texture='只改纹理',
                  sparse_detail='墙面简化', dense_detail='墙面加饰', matched_detail='墙面程度重新对齐')
    parts = dict(window='窗套', eave='檐口', wall='墙面')
    statuses = dict(missing='缺失', shifted='错位', matched='在容差内一致', appearance_only='只有外观差异',
                    geometry_changed='几何变化', inconclusive='证据不足', extra='多出')
    rows = [
        '# 窗跨与檐口卷积诊断',
        '',
        '候选使用同一 SNBT 样件的受控变体和固定正交相机。参考图为样件的真实材质渲染。'
        '候选中的缺段和位移由实际方块改动产生。坐标使用模型全局 XYZ，范围包含两端。',
        '',
        '[细节程度与几何对比图](comparison.png)',
        '',
        '| 样例 | 部位 | 细节程度 | 有效频带均值（参考 → 候选） | 构件位置 |',
        '| --- | --- | --- | --- | --- |',
    ]
    for case, result in reports.items():
        report = Path(result['report']).relative_to(workspace).as_posix()
        for region in result['regions']:
            location = region['location']['reference_blocks']
            if region['shift']:
                location = f"位移 `{region['shift']['world_blocks']}` 格"
            elif location:
                location = f"`{location['lo']}` 至 `{location['hi']}`"
            else:
                location = '—'
            level = region['detail_level']
            average = (f"{level['reference_level']:.2f} → {level['candidate_level']:.2f}"
                       if 'reference_level' in level else '—')
            rows.append(f"| [{labels[case]}]({report}) | {parts[region['id']]} | {LEVEL_LABELS[level['status']]} | "
                        f"{average} | {statuses[region['status']]} {location} |")
    rows.extend([
        '',
        '细节指数度量区域内可见局部对比的密度与强度。颜色框表示区域需要增减还是调整细节尺度。'
        '每个 JSON 记录可见覆盖率、分尺度指数、补退建议和几何证据。亮度差异场景用同一模型作为依据。',
        '',
    ])
    (workspace / 'diagnostics.md').write_text('\n'.join(rows), encoding='utf8')


def exercise(workspace):
    manifests = render_fixture(workspace)
    comparisons = []
    reports = {}
    for case in ('missing', 'shifted', 'lighting', 'texture'):
        folder, result = compare_case(workspace, manifests, case)
        comparisons.append((folder, case.capitalize()))
        reports[case] = result
    for case, label in [('sparse_detail', 'Simplified'), ('dense_detail', 'Enriched'), ('matched_detail', 'Balanced')]:
        folder, result = compare_case(workspace, manifests, case, regions=[WALL], reference='level_reference')
        comparisons.append((folder, label))
        reports[case] = result
    overview(workspace, comparisons)
    summary(workspace, reports)
    write_json(workspace / 'report-index.json',
               {case: dict(report=result['report'], sha256=result['report_sha256']) for case, result in reports.items()})
    return manifests, reports


class DetailDiagnostics(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if OUTPUT is None:
            cls.temporary = tempfile.TemporaryDirectory(prefix='nbt-detail-')
            cls.addClassCleanup(cls.temporary.cleanup)
            cls.workspace = Path(cls.temporary.name).resolve()
        else:
            cls.workspace = OUTPUT.resolve()
            cls.workspace.mkdir(parents=True)
        cls.manifests, cls.reports = exercise(cls.workspace)

    def test_fine_relief_measures_short_changes_and_rejects_pixel_aliasing(self):
        from nbt_review.detail_relief import fine_relief

        y,x = np.indices((40,40))
        visible = np.ones(x.shape,dtype=bool)
        blocks = np.zeros((*x.shape,3),dtype=np.int32)
        reference = SimpleNamespace(visible=visible,blocks=blocks,depth=np.full(x.shape,2.0))
        candidate = SimpleNamespace(visible=visible,blocks=blocks,depth=2.0+(x//4%2)*.5)
        region = dict(crop=[0,0,40,40],bounds=[[0,0,0],[0,0,0]])
        exact = fine_relief((reference,candidate),visible,region,16,footprint=visible)
        self.assertEqual(exact['status'],'more_relief')
        self.assertEqual([row['scale_blocks'] for row in exact['bands']],[[.25,.5],[.5,1]])
        self.assertTrue(all(row['location'] and row['delta_blocks']>0 for row in exact['bands']))
        low = fine_relief((reference,candidate),visible,region,6,footprint=visible)
        self.assertEqual(low['bands'][0]['coverage_gap'],'insufficient_pixel_span')
        self.assertIsNone(low['bands'][0]['delta_blocks'])
        self.assertEqual(low['bands'][1]['status'],'more_relief')
        masked = fine_relief((reference,candidate),~visible,region,16,footprint=visible)
        self.assertEqual(masked['status'],'inconclusive')
        self.assertTrue(all(row['coverage_gap']=='insufficient_shared_surface' for row in masked['bands']))

    def test_fine_relief_followup_magnifies_pixel_limited_input_and_reserves_names(self):
        from nbt_review.relief_followup import _poses, validate_fine_band

        camera = dict(eye=[-12.,8.,9.],target=[5.,2.,7.],up=[0.,1.,0.],projection='orthographic',ortho_height=64)
        view = dict(camera=camera,width=384,height=384,detail_buffers=dict(near=.01,far=100))
        bounds = [[4,1,6],[6,3,8]]
        magnified = _poses(view,bounds,2,'insufficient_pixel_span',{'relief_1'})
        self.assertEqual([pose['id'] for pose in magnified],['relief_2','relief_3'])
        self.assertEqual(512/magnified[0]['ortho_height'],20)
        forward = _camera_axes(camera)[0]
        self.assertTrue(np.allclose(_camera_axes(magnified[0])[0],forward))
        self.assertFalse(np.allclose(_camera_axes(magnified[1])[0],forward))
        with self.assertRaises(ValueError):
            validate_fine_band([.5,True])

    def test_projected_world_box_includes_outer_corner_and_marks_viewport_clipping(self):
        camera = dict(eye=[4, 3, -10], target=[4, 3, 2], up=[0, 1, 0], ortho_height=8)
        view = dict(width=100, height=80, camera=camera, detail_buffers=dict(near=.01, far=50))
        region = dict(id='window', bounds=[[2, 1, 2], [4, 4, 3]])

        def project(view):
            return _regions([region], view['width'], view['height'], (8, 8, 8), view=view)[0]

        self.assertEqual(project(view), dict(region, crop=[40, 20, 70, 60],
                                             projected_crop=[40, 20, 70, 60], projection_clipped=False))
        rotated = project(dict(view, camera=dict(camera, up=[1, 0, 0])))
        self.assertEqual(rotated['crop'], [30, 30, 70, 60])
        narrow = project(dict(view, width=20))
        self.assertEqual(narrow['crop'], [0, 20, 20, 60])
        self.assertEqual(narrow['projected_crop'], [0, 20, 30, 60])
        self.assertTrue(narrow['projection_clipped'])
        near_clip = project(dict(view, camera=dict(camera, eye=[4, 3, 3], target=[4, 3, 5])))
        self.assertEqual(near_clip['crop'], near_clip['projected_crop'])
        self.assertTrue(near_clip['projection_clipped'])
        with self.assertRaisesRegex(ValueError, '画幅之外'):
            project(dict(view, camera=dict(camera, eye=[14, 3, -10], target=[14, 3, 2])))
        with self.assertRaisesRegex(ValueError, '深度范围之外'):
            project(dict(view, camera=dict(camera, eye=[4, 3, 10], target=[4, 3, 12])))
        with self.assertRaisesRegex(ValueError, '像素范围'):
            _regions([region], 100, 80, (8, 8, 8))

    def test_projected_crop_limits_convolution_to_both_visible_world_regions(self):
        y, x = np.indices((72, 96))
        inside = (x >= 20) & (x < 76)
        textured = np.where((x + y) % 14 < 7, 48, 224)
        rgb = np.repeat(textured[:, :, None], 3, axis=2)
        modified = np.where(inside[:, :, None], rgb, 140)
        mask = np.ones_like(inside)
        blocks = np.repeat(np.where(inside, 1, 7)[:, :, None], 3, axis=2)
        reference = SimpleNamespace(rgb=rgb, visible=mask, blocks=blocks)
        candidate = SimpleNamespace(rgb=modified, visible=mask, blocks=blocks)
        region = dict(id='bay', bounds=[[0, 0, 0], [2, 2, 2]], crop=[0, 0, 96, 72])
        appearance = _appearance(reference, candidate, mask, 3)
        explicit = appearance.detail_level(region, 'same_render_lighting', (reference, candidate))
        projected = appearance.detail_level(dict(region, projected_crop=region['crop']),
                                            'same_render_lighting', (reference, candidate))
        self.assertNotEqual(explicit['status'], 'matched')
        self.assertEqual(projected['status'], 'matched')
        self.assertLess(projected['common_coverage'], explicit['common_coverage'])

    def test_projected_footprint_excludes_empty_corners_when_the_camera_rolls(self):
        camera = dict(eye=[4, 3, -10], target=[4, 3, 2], up=[1, 1, 0], ortho_height=8)
        view = dict(width=100, height=80, camera=camera, detail_buffers=dict(near=.01, far=50))
        request = dict(id='rotated', bounds=[[3, 2, 2], [4, 3, 3]])
        region = _regions([request], 100, 80, (8, 8, 8), view=view)[0]
        x0, y0, x1, y1 = region['crop']
        expected = (np.abs(np.arange(y0, y1)[:, None] + .5 - 40)
                    + np.abs(np.arange(x0, x1)[None, :] + .5 - 50)) <= 10 * np.sqrt(2)
        np.testing.assert_array_equal(projected_footprint(region, view), expected)
        self.assertFalse(expected[0, 0])

    def test_projected_bands_distinguish_span_occlusion_light_and_framing(self):
        y,x = np.indices((80,96))
        footprint = np.abs(x-y-8)<=6
        rgb = np.repeat(np.where((x+y)%10<5,70,220)[:,:,None],3,axis=2)
        flat = np.full_like(rgb,145)
        member = np.full((80,96,3),1)
        region = dict(id='trim',bounds=[[0,0,0],[2,2,2]],crop=[0,0,96,80],
                      projected_crop=[0,0,96,80],projection_clipped=False)

        def bands(*, candidate=flat, seen=footprint, basis='same_render_lighting', clipped=False):
            ref = SimpleNamespace(rgb=rgb,visible=footprint,blocks=member)
            current = SimpleNamespace(rgb=candidate,visible=seen,blocks=member)
            appearance = _appearance(ref,current,np.ones_like(footprint),10)
            return appearance.projected_level(dict(region,projection_clipped=clipped),basis,
                                              (ref,current),footprint,10)['bands']

        full = bands()
        self.assertEqual(full[0]['scale_blocks'],[.5,1])
        self.assertEqual(full[0]['status'],'measured')
        self.assertEqual(full[0]['coverage'],1)
        self.assertLess(full[0]['delta'],0)
        self.assertEqual(full[-1]['coverage_gap'],'insufficient_span')
        self.assertEqual(bands(seen=footprint & (x<14))[0]['coverage_gap'],'insufficient_shared_surface')
        self.assertEqual(bands(candidate=np.zeros_like(rgb))[0]['coverage_gap'],'insufficient_luminance')
        self.assertEqual(bands(basis='different_render_lighting')[0]['coverage_gap'],'lighting_mismatch')
        self.assertEqual(bands(clipped=True)[0]['coverage_gap'],'projection_clipped')

    def test_projection_reframe_preserves_direction_and_reports_camera_limits(self):
        from nbt_review.projection_followup import _fit

        view = dict(id='cropped',width=128,height=96,detail_buffers=dict(near=.01,far=40),
                    camera=dict(eye=[1,5,4.75],target=[1,5,10],up=[1,1,0],
                                projection='orthographic',ortho_height=6))
        bounds = [[0,1,3],[9,7,8]]
        camera, (width,height), status = _fit(view,bounds)
        self.assertEqual(status,'planned')
        corrected = dict(view,camera=camera,width=width,height=height)
        np.testing.assert_allclose(_camera_axes(view['camera']),_camera_axes(camera))
        self.assertEqual(height/camera['ortho_height'],16)
        projected, = _regions([dict(id='wall',bounds=bounds)],width,height,(16,12,14),view=corrected)
        self.assertFalse(projected['projection_clipped'])
        self.assertGreater(width,view['width'])
        self.assertEqual(_fit(view,[[0,0,0],[340,340,1]])[-1],'framing_resolution_limit')
        self.assertEqual(_fit(view,[[0,0,0],[1,1,45]])[-1],'depth_span_limit')

    def test_projection_followup_recaptures_bound_pair_and_replays_supervision(self):
        from nbt_assembly import Volume
        from nbt_review.authoring_supervision import _check_diagnostic
        from nbt_review.followup_camera import plan_camera_request

        workspace = self.workspace
        folder = workspace/'projection-recapture'
        folder.mkdir()
        camera = folder/'cameras.json'
        write_json(camera,[dict(id='cropped',eye=[5,5,-9],target=[5,5,6],projection='orthographic',
                                ortho_height=6,layer='walls',cuts=[dict(axis='y',position=9,removed_side='above')])])
        bounds = [[3,2,6],[17,8,6]]
        wall = Volume((21,13,14))
        wall.box(*bounds,'stone_bricks')
        owner_mask = set(wall.blocks)
        renders = {}
        for role in ('baseline','candidate'):
            if role=='candidate':
                wall.box((9,4,6),(12,5,6),'spruce_planks')
            source = folder/f'{role}.snbt'
            save_snbt(source,wall,owner_mask)
            renders[role] = render_source(workspace,source,camera,folder/'renders'/role,size=(160,96))
        output = 'nbt_models/_workspaces/reference-reviews/projection-'
        request = dict(reference=renders['baseline'],candidate=renders['candidate'],view='cropped',
                       regions=[dict(id='wall',bounds=bounds)],relief_objective='reference_placement')
        before = compare_detail(workspace,dict(request,output=output+'cropped'))
        self.assertTrue(before['regions'][0]['projection_clipped'])
        binding = dict(report=before['report'],sha256=before['report_sha256'],region='wall')
        plan = plan_camera_request(workspace,dict(projection_diagnostic=binding))
        self.assertFalse(plan['measured_by_render'])
        self.assertEqual(plan['status'],'planned')
        result = plan_camera_request(workspace,dict(projection_diagnostic=binding,output=output+'followup'))
        self.assertTrue(result['measured_by_render'])
        self.assertEqual(result['cameras'],plan['cameras'])
        self.assertFalse(result['measurement']['projection_clipped'])
        self.assertIn([.5,1],result['measurement']['recovered_bands'])
        for name in ('reference','candidate'):
            new_manifest = json.loads((workspace/result['renders'][name]['manifest']).read_text('utf8'))
            old = renders['baseline' if name=='reference' else name]
            old_manifest = json.loads((workspace/old['manifest']).read_text('utf8'))
            self.assertEqual(new_manifest['source_sha256'],old_manifest['source_sha256'])
            self.assertEqual(new_manifest['views'][0]['cuts'],old_manifest['views'][0]['cuts'])
            self.assertEqual(new_manifest['views'][0]['layer'],'walls')
        diagnostic = result['measurement']['diagnostic']
        path = workspace/diagnostic['report']
        report = json.loads(path.read_text('utf8'))
        self.assertIn('fine_relief_placement_method',report)
        for band in report['regions'][0]['fine_relief']['bands']:
            self.assertEqual(band['placement']['mean_absolute_delta_blocks'],0)
        package = dict(read_boxes=[dict(lo=bounds[0],hi=bounds[1])])
        manifests = dict(baseline=result['renders']['reference'],candidate=result['renders']['candidate'])
        _check_diagnostic(workspace,package,manifests,{report['view']},path,report,None,True)
        complete = plan_camera_request(workspace,dict(projection_diagnostic=dict(diagnostic,region='wall')))
        self.assertEqual((complete['status'],complete['cameras']),('already_framed',[]))
        measured = plan_camera_request(workspace,dict(relief_diagnostic=dict(diagnostic,region='wall',band=[.5,1])))
        self.assertEqual((measured['status'],measured['cameras']),('already_measured',[]))

        forged = json.loads((Path(before['report'])).read_text('utf8'))
        forged['regions'][0]['projected_detail_level']['bands'][0]['samples'] += 1
        forged_path = folder/'forged.json'
        write_json(forged_path,forged)
        with self.assertRaisesRegex(ValueError,'投影频带'):
            plan_camera_request(workspace,dict(projection_diagnostic=dict(
                binding,report=str(forged_path),sha256=sha(forged_path))))
        forged['regions'][0]['fine_relief']['bands'][1]['samples'] += 1
        write_json(forged_path,forged)
        with self.assertRaisesRegex(ValueError,'近尺度起伏'):
            plan_camera_request(workspace,dict(relief_diagnostic=dict(
                binding,report=str(forged_path),sha256=sha(forged_path),band=[.5,1])))

        mask = folder/'ignore.png'
        Image.new('L',(160,96)).save(mask)
        masked = compare_detail(workspace,dict(request,output=output+'masked',
                                               ignore=dict(file=str(mask),sha256=sha(mask))))
        blocked = plan_camera_request(workspace,dict(projection_diagnostic=dict(
            binding,report=masked['report'],sha256=masked['report_sha256'])))
        self.assertEqual((blocked['status'],blocked['cameras']),('pixel_mask_needs_rebinding',[]))
        fine_blocked = plan_camera_request(workspace,dict(relief_diagnostic=dict(binding,band=[.5,1],
            report=masked['report'],sha256=masked['report_sha256'])))
        self.assertEqual((fine_blocked['status'],fine_blocked['cameras']),('pixel_mask_needs_rebinding',[]))

    def test_reference_command_accepts_world_bounds_without_pixel_crop(self):
        from nbt_agent.protocol import ProtocolError
        from nbt_review.authoring_supervision import _check_diagnostic, _detail_summary

        manifests = dict(self.manifests, projected_window=self.manifests['shifted'])
        requested = {key: WINDOW[key] for key in ('id', 'bounds')}
        _, report = compare_case(self.workspace, manifests, 'projected_window', regions=[requested])
        region = report['regions'][0]
        self.assertEqual(region['bounds'], WINDOW['bounds'])
        self.assertEqual(region['projected_crop'], region['crop'])
        self.assertFalse(region['projection_clipped'])
        self.assertEqual(region['projected_detail_level']['bands'][0]['scale_blocks'],[.5,1])
        bindings = dict(baseline=manifests['reference'],candidate=manifests['shifted'])
        package = dict(read_boxes=[dict(lo=region['bounds'][0],hi=region['bounds'][1])])
        args = self.workspace,package,bindings,{'front'},Path(report['report'])
        _check_diagnostic(*args,report,None,True)
        summary = _detail_summary(report,None)['regions'][0]
        self.assertEqual(summary['projected_detail_level'][0]['samples'],
                         region['projected_detail_level']['bands'][0]['samples'])
        forged = json.loads(json.dumps(report))
        forged['regions'][0]['projected_detail_level']['bands'][0]['eligible_samples'] += 1
        with self.assertRaisesRegex(ProtocolError,'投影频带的样本'):
            _check_diagnostic(*args,forged,None,True)
        del forged['projected_detail_level_method']
        del forged['regions'][0]['projected_detail_level']
        _check_diagnostic(*args,forged,None,True)


    def test_glazing_depth_uses_mesh_without_changing_optical_evidence(self):
        from nbt_agent.protocol import ProtocolError
        from nbt_assembly import Volume
        from nbt_review.authoring_supervision import _check_diagnostic
        from nbt_review.detail_diagnostics import MAX_CODE, _capture

        workspace = self.workspace
        camera = workspace/'inputs'/'glazing-front.json'
        write_json(camera, [dict(id='front', eye=[8, 6, -8], target=[8, 6, 5],
                                 projection='orthographic', ortho_height=14)])
        reference = Volume((16, 12, 12))
        reference.box((3, 2, 5), (13, 9, 5), 'stone_bricks')
        reference.box((4, 3, 5), (12, 8, 5), 'glass')
        reference.box((4, 3, 8), (12, 8, 8), 'spruce_planks')
        reference.put((9, 5, 4), 'stone_bricks')
        candidate = Volume(reference.size)
        candidate.blocks = dict(reference.blocks)
        candidate.box((4, 3, 5), (12, 8, 5), 'glass_pane[east=true,west=true,north=false,south=false]')
        captures = {}
        for name, model in (('thick', reference), ('thin', candidate)):
            source = workspace/'inputs'/f'{name}.snbt'
            save_snbt(source, model, set())
            captures[name] = render_source(workspace, source, camera, workspace/'renders'/name,
                                           size=(288, 240), glazing=True)
        standard = render_source(workspace, workspace/'inputs'/'thick.snbt', camera,
                                 workspace/'renders'/'thick-standard', size=(288, 240))
        manifests = [json.loads((workspace/item['manifest']).read_text('utf8')) for item in
                     (standard, captures['thick'])]
        first, second = [manifest['images'][0] for manifest in manifests]
        self.assertEqual(first['sha256'], second['sha256'])
        self.assertEqual(first['detail_buffers']['files'], second['detail_buffers']['files'])

        a, _, _ = _capture(workspace, captures['thick'], 'front', surface='glazing')
        b, _, _ = _capture(workspace, captures['thin'], 'front', surface='glazing')
        inner = (a.visible & b.visible & (a.blocks == [6,5,5]).all(axis=-1)
                 & (b.blocks == [6,5,5]).all(axis=-1))
        self.assertGreater(inner.sum(), 100)
        detail = first['detail_buffers']
        quantization = (detail['far'] - detail['near']) / MAX_CODE
        np.testing.assert_allclose(b.depth[inner]-a.depth[inner], .4375, atol=2*quantization)
        self.assertTrue(np.any((a.visual.blocks[inner] == [6,5,8]).all(axis=-1)))
        front = a.visible & (a.blocks == [9,5,4]).all(axis=-1)
        self.assertGreater(front.sum(), 100)
        np.testing.assert_array_equal(a.depth[front], b.depth[front])
        np.testing.assert_array_equal(a.depth[front], a.visual.depth[front])

        request = dict(reference=captures['thick'], candidate=captures['thin'], view='front',
                       regions=[dict(id='window', bounds=[[4,3,5],[12,8,5]])])
        prefix = 'nbt_models/_workspaces/reference-reviews/'
        optics = compare_detail(workspace, dict(request, output=prefix+'optical-test'))
        geometry = compare_detail(workspace, dict(request, geometry_surface='glazing', output=prefix+'glazing-test'))
        old, new = optics['regions'][0], geometry['regions'][0]
        self.assertEqual(old['appearance'], new['appearance'])
        self.assertEqual(old['detail_level'], new['detail_level'])
        self.assertGreater(new['relief']['common_coverage'], old['relief']['common_coverage']+.4)
        self.assertGreater(new['geometry']['changed_shared_pixels'], 200)
        self.assertEqual(geometry['images']['reference.png'], optics['images']['reference.png'])
        self.assertEqual(old['fixture_visibility']['added']['total'],0)
        self.assertEqual(new['fixture_visibility']['status'], 'partial')
        self.assertEqual(new['fixture_visibility']['removed']['total'],108)
        self.assertGreater(new['fixture_visibility']['removed']['visible'],45)

        package = dict(read_boxes=[dict(lo=[0, 0, 0], hi=[15, 11, 11])])
        bound = dict(baseline=captures['thick'], candidate=captures['thin'])
        path = Path(geometry['report'])
        _check_diagnostic(workspace, package, bound, {'front'}, path, geometry, None, True)
        with self.assertRaises(ProtocolError):
            _check_diagnostic(workspace, package, bound, {'front'}, path,
                              dict(geometry, geometry_surface='atlas'), None, True)
        with self.assertRaisesRegex(ValueError, 'glazing-buffers'):
            compare_detail(workspace, dict(request, reference=standard, geometry_surface='glazing',
                                           output=prefix+'missing-glazing-side'))

        raw = Path(workspace/captures['thick']['manifest']).parent / second['detail_buffers']['glazing_files']['block']['file']
        prior = raw.read_bytes()
        try:
            raw.write_bytes(bytes([prior[0]^1])+prior[1:])
            with self.assertRaisesRegex(ValueError, '哈希'):
                _capture(workspace, captures['thick'], 'front', surface='glazing')
        finally:
            raw.write_bytes(prior)

    def test_detects_missing_eave_and_shifted_window(self):
        missing = {item['id']: item for item in self.reports['missing']['regions']}
        shifted = {item['id']: item for item in self.reports['shifted']['regions']}
        self.assertEqual(missing['eave']['status'], 'missing')
        self.assertEqual(missing['window']['status'], 'matched')
        self.assertEqual(shifted['window']['status'], 'shifted')
        self.assertEqual(shifted['eave']['status'], 'matched')
        self.assertEqual(shifted['window']['shift']['world_blocks'], [1.0, 0.0, 0.0])
        self.assertEqual(shifted['window']['detail_level']['status'], 'matched')
        bounds = missing['eave']['location']['reference_blocks']
        self.assertEqual([bounds['lo'][0], bounds['hi'][0]], [7, 10])

    def test_independent_window_shifts_are_replayed_within_one_review_region(self):
        from copy import deepcopy
        from nbt_agent.protocol import ProtocolError
        from nbt_assembly import Volume
        from nbt_composition.working_model import WorkingModel
        from nbt_review.authoring_supervision import _check_diagnostic, _detail_summary
        from nbt_review.detail_diagnostics import local_alignment
        from nbt_review.followup_camera import _diagnostic_targets, plan_camera_request

        workspace = self.workspace
        inputs = workspace/'inputs'
        camera = inputs/'two-bays.json'
        view = dict(VIEW,eye=[14,6,-34],target=[14,6,3],ortho_height=16)
        write_json(camera,[view])
        manifests = {}
        for case, offsets in (('before',(0,0)), ('after',(1,-1))):
            volume = Volume((28,12,8))
            volume.box((1,1,4),(26,10,4),'stone_bricks')
            for (lo,hi),delta in zip(((3,8),(18,23)),offsets,strict=True):
                for x in range(lo,hi+1):
                    for y in range(3,9):
                        if x in (lo,hi) or y in (3,8):
                            volume.put((x+delta,y,3),'stripped_oak_log[axis=x]')
            source = inputs/f'two-bays-{case}.snbt'
            save_snbt(source,volume,set())
            manifests[case] = render_source(workspace,source,camera,workspace/'renders'/f'two-bays-{case}',
                                            size=(448,256))
        bounds = [[2,2,3],[24,9,4]]
        result = compare_detail(workspace,dict(view='front',reference=manifests['before'],candidate=manifests['after'],
            regions=[dict(id='both-windows',bounds=bounds)],output='nbt_models/_workspaces/reference-reviews/two-bays'))
        row, = result['regions']
        self.assertEqual(row['detail_level']['status'],'matched')
        self.assertEqual(row['status'],'geometry_changed')
        self.assertIsNone(row['shift'])
        self.assertTrue(row['local_alignment']['multiple_offsets'])
        moves = row['local_alignment']['translations']
        self.assertEqual({tuple(move['world_blocks']) for move in moves},{(-1,0,0),(1,0,0)})
        by_direction = {move['world_blocks'][0]:move for move in moves}
        self.assertLess(by_direction[1]['location']['reference_blocks']['hi'][0],12)
        self.assertGreater(by_direction[-1]['location']['reference_blocks']['lo'][0],16)
        ref, metadata, _ = _capture(workspace,manifests['before'],'front')
        cand, _, _ = _capture(workspace,manifests['after'],'front')
        contours = local_alignment(row,ref,cand,np.ones(ref.visible.shape,dtype=bool),
                                   _camera_axes(metadata['camera']),16,2)
        self.assertTrue(contours['multiple_offsets'])
        self.assertEqual({move['basis'] for move in contours['translations']},{'visible_contour'})

        package = dict(read_boxes=[dict(lo=[0,0,0],hi=[27,11,7])])
        paired = dict(baseline=manifests['before'],candidate=manifests['after'])
        args = workspace,package,paired,{'front'},Path(result['report'])
        _check_diagnostic(*args,result,None,True)
        shown = _detail_summary(result,None)['regions'][0]['local_alignment']
        self.assertEqual(len(shown['translations']),2)
        forged = deepcopy(result)
        forged['regions'][0]['local_alignment']['translations'][0]['world_blocks'][0] = 2
        with self.assertRaisesRegex(ProtocolError,'局部位移'):
            _check_diagnostic(*args,forged,None,True)
        ignored = inputs/'two-bays-ignore.png'
        mask = Image.new('L',(448,256))
        ImageDraw.Draw(mask).rectangle((0,0,223,255),fill=255)
        mask.save(ignored)
        masked = compare_detail(workspace,dict(view='front',reference=manifests['before'],candidate=manifests['after'],
            regions=[dict(id='both-windows',bounds=bounds)],output='nbt_models/_workspaces/reference-reviews/two-bays-masked',
            ignore=dict(file=str(ignored),sha256=sha(ignored))))
        cloaked = {m['world_blocks'][0]:m for m in masked['regions'][0]['local_alignment']['translations']}
        self.assertEqual(cloaked[1]['visual_confirmation'],'confirmed')
        self.assertEqual(cloaked[-1]['visual_confirmation'],'unseen')
        self.assertIsNone(cloaked[-1]['location']['reference_pixels'])
        self.assertGreater(masked['regions'][0]['change_visibility']['removed']['total'],
                           masked['regions'][0]['change_visibility']['removed']['visible'])
        source = inputs/'two-bays-before.snbt'
        working = WorkingModel.open(workspace,source,source_sha256=sha(source))
        missing = _diagnostic_targets(working,dict(report=masked['report'],sha256=masked['report_sha256'],
            region='both-windows',change='removed',channel='missing'))
        self.assertEqual(missing.rows,[])
        self.assertEqual(missing.provenance['previously_unseen'],0)

        close_camera = inputs/'two-bays-close.json'
        write_json(close_camera,[dict(VIEW,id='close',eye=[6.5,6,-34],target=[6.5,6,3],ortho_height=10)])
        close = {side:render_source(workspace,inputs/f'two-bays-{side}.snbt',close_camera,
                   workspace/'renders'/f'two-bays-close-{side}',size=(224,160)) for side in ('before','after')}
        initial = compare_detail(workspace,dict(view='close',reference=close['before'],candidate=close['after'],
            regions=[dict(id='both-windows',bounds=bounds)],output='nbt_models/_workspaces/reference-reviews/two-bays-close'))
        observed = initial['regions'][0]['local_alignment']['translations']
        self.assertEqual({m['visual_confirmation'] for m in observed},{'confirmed','unseen'})
        binding = dict(report=initial['report'],sha256=initial['report_sha256'],region='both-windows')
        proposal = plan_camera_request(workspace,dict(alignment_diagnostic=binding,max_views=1))
        self.assertFalse(proposal['measured_by_render'])
        self.assertEqual(len(proposal['cameras']),1)
        followup = plan_camera_request(workspace,dict(alignment_diagnostic=binding,max_views=1,
            output='nbt_models/_workspaces/reference-reviews/two-bays-alignment-followup'))
        self.assertTrue(followup['measured_by_render'])
        self.assertEqual(followup['measurement']['status'],'complete')
        captured, = followup['measurement']['views']
        self.assertEqual(captured['confirmed_components'],[2])
        reread = json.loads((workspace/captured['diagnostic']['report']).read_text('utf8'))
        self.assertEqual(reread['regions'][0]['bounds'],bounds)
        self.assertEqual(sha(workspace/captured['diagnostic']['report']),captured['diagnostic']['sha256'])

    def test_alignment_followup_rotates_when_displacement_is_along_sight(self):
        from nbt_assembly import Volume
        from nbt_review.followup_camera import plan_camera_request

        workspace = self.workspace
        inputs = workspace/'inputs'
        camera = inputs/'depth-shift.json'
        write_json(camera,[VIEW])
        captures = {}
        for role,z in (('reference',3),('candidate',4)):
            source = inputs/f'depth-shift-{role}.snbt'
            volume = Volume((18,15,8))
            volume.box((6,4,z),(7,6,z),'stripped_oak_log[axis=y]')
            save_snbt(source,volume,set())
            captures[role] = render_source(workspace,source,camera,workspace/'renders'/f'depth-shift-{role}')
        initial = compare_detail(workspace,dict(**captures,view='front',regions=[dict(id='depth',bounds=[[5,3,2],[8,7,5]])],
            output='nbt_models/_workspaces/reference-reviews/depth-shift'))
        move, = initial['regions'][0]['local_alignment']['translations']
        self.assertEqual(move['visual_confirmation'],'screen_stationary')
        request = dict(alignment_diagnostic=dict(report=initial['report'],sha256=initial['report_sha256'],region='depth'),
                       max_views=1,output='nbt_models/_workspaces/reference-reviews/depth-shift-followup')
        result = plan_camera_request(workspace,request)
        self.assertEqual(result['measurement']['status'],'complete')
        evaluated, = result['measurement']['views']
        final = json.loads((workspace/evaluated['diagnostic']['report']).read_text('utf8'))
        move, = final['regions'][0]['local_alignment']['translations']
        self.assertEqual(move['world_blocks'],[0,0,1])
        self.assertEqual(move['visual_confirmation'],'confirmed')

    def test_reports_hidden_edits_and_recounts_visibility_from_bound_evidence(self):
        from copy import deepcopy

        from nbt_agent.protocol import ProtocolError
        from nbt_review.authoring_supervision import _check_diagnostic

        workspace = self.workspace
        camera = workspace/'inputs/front.json'
        rear = workspace/'inputs/visibility-rear.json'
        write_json(rear, [dict(VIEW, eye=[9,7.5,36])])
        hidden, exposed = (4,5,4), (8,6,4)
        renders = dict(front_before=self.manifests['reference'])
        for label, points, cameras in (
                ('hidden', [hidden], [('front_hidden', camera)]),
                ('partial', [hidden, exposed], [('front_partial', camera), ('rear_after', rear)]),
                ('rear_baseline', [], [('rear_before', rear)])):
            volume = model('reference')
            for pos in points:
                volume.put(pos, 'bookshelf')
            source = workspace/f'visibility-{label}.snbt'
            save_snbt(source, volume, set())
            for name, camera_file in cameras:
                renders[name] = render_source(workspace, source, camera_file, workspace/'renders'/name)

        regions = [dict(id='fixture', bounds=[[3,4,3],[10,7,4]])]
        def compare(before, after, name, **extra):
            return compare_detail(workspace, dict(reference=renders[before], candidate=renders[after],
                view='front', regions=regions, output=f'nbt_models/_workspaces/reference-reviews/{name}', **extra))

        covered = compare('front_before', 'front_hidden', 'hidden-fixture')
        row = covered['regions'][0]
        self.assertEqual(row['status'], 'inconclusive')
        self.assertIn(row['visible_status'], ('matched', 'appearance_only'))
        self.assertEqual(row['change_visibility']['added'],
                         dict(total=1, visible=0, unseen_examples=[list(hidden)]))
        partial = compare('front_before', 'front_partial', 'partial-fixture')['regions'][0]['change_visibility']
        self.assertEqual(partial['status'], 'partial')
        self.assertEqual(partial['added'], dict(total=2, visible=1, unseen_examples=[list(hidden)]))
        exposed_row = compare('rear_before', 'rear_after', 'visible-fixtures')['regions'][0]
        self.assertEqual(exposed_row['change_visibility']['added'],
                         dict(total=2, visible=2, unseen_examples=[]))
        reversed_row = compare('front_partial', 'front_before', 'removed-fixtures')['regions'][0]
        self.assertEqual(reversed_row['change_visibility']['removed'], partial['added'])

        frame, _, _ = _capture(workspace, renders['front_partial'], 'front')
        mask = workspace/'inputs/hide-exposed-fixture.png'
        Image.fromarray((np.all(frame.blocks == exposed, axis=-1) & frame.visible).astype(np.uint8)*255).save(mask)
        ignored = compare('front_before', 'front_partial', 'ignored-fixture',
                          ignore=dict(file=str(mask), sha256=sha(mask)))['regions'][0]['change_visibility']
        self.assertEqual(ignored['status'], 'unseen')
        self.assertEqual(ignored['added']['unseen_examples'], [list(hidden), list(exposed)])

        package = dict(read_boxes=[dict(lo=[0,0,0], hi=[17,14,7])])
        bindings = dict(baseline=renders['front_before'], candidate=renders['front_hidden'])
        _check_diagnostic(workspace, package, bindings, {'front'}, Path(covered['report']), covered, None, True)
        forged = deepcopy(covered)
        forged['regions'][0]['change_visibility']['added']['visible'] = 1
        with self.assertRaisesRegex(ProtocolError, '入镜覆盖率'):
            _check_diagnostic(workspace, package, bindings, {'front'}, Path(covered['report']), forged, None, True)
        legacy = deepcopy(covered)
        del legacy['visibility_method'], legacy['regions'][0]['change_visibility']
        del legacy['shape_visibility_method'], legacy['regions'][0]['shape_visibility']
        del legacy['fixture_visibility_method'], legacy['regions'][0]['fixture_visibility']
        del legacy['fixture_volume_method'], legacy['regions'][0]['fixture_volume']
        legacy['regions'][0]['status'] = legacy['regions'][0].pop('visible_status')
        _check_diagnostic(workspace, package, bindings, {'front'}, Path(covered['report']), legacy, None, True)

    def test_same_block_shape_visibility_ignores_the_unchanged_visible_half(self):
        from copy import deepcopy

        from nbt_agent.protocol import ProtocolError
        from nbt_assembly import Volume
        from nbt_composition.working_model import WorkingModel
        from nbt_review.authoring_supervision import _check_diagnostic
        from nbt_review.followup_camera import _diagnostic_targets
        from nbt_review.half_shape_visibility import same_block_changes

        workspace = self.workspace
        frames = {}
        spot = (6,5,4)
        for view, depth in [('front',-24),('rear',26)]:
            camera = workspace/f'{view}-half-seat.json'
            write_json(camera,[dict(VIEW,id=view,eye=[6.5,5.5,depth],target=[6.5,5.5,4.5],ortho_height=16)])
            for side,kind in [('old','bottom'),('new','double')]:
                volume = Volume((12,10,8))
                volume.put((6,5,3),'stone_brick_slab[type=top]')
                volume.put(spot,f'stone_brick_slab[type={kind}]')
                source = workspace/f'half-{view}-{side}.snbt'
                save_snbt(source,volume,set())
                frames[view,side] = render_source(workspace,source,camera,workspace/'renders'/f'half-{view}-{side}',
                                                  size=(256,256))

        def compare(view, name, before='old', after='new', **extra):
            return compare_detail(workspace,dict(reference=frames[view,before],candidate=frames[view,after],
                 view=view,regions=[dict(id='seat',bounds=[[5,4,3],[7,6,4]])],
                 output=f'nbt_models/_workspaces/reference-reviews/{name}',**extra))

        for side in ('old','new'):
            frame,_,_ = _capture(workspace,frames['front',side],'front')
            self.assertGreater(np.count_nonzero(frame.visible & np.all(frame.blocks==spot,axis=-1)),40)
        hidden = compare('front','half-hidden')
        row, = hidden['regions']
        self.assertEqual(row['status'],'inconclusive')
        self.assertEqual(row['change_visibility']['status'],'unchanged')
        self.assertEqual(row['shape_visibility']['status'],'unseen')
        self.assertEqual(row['shape_visibility']['added']['total'],4)
        self.assertEqual(row['shape_visibility']['added']['visible'],0)
        source = workspace/'half-front-new.snbt'
        working = WorkingModel.open(workspace,source,source_sha256=sha(source))
        shape_binding = dict(report=hidden['report'],sha256=hidden['report_sha256'],
                             region='seat',change='added',channel='half')
        planned = _diagnostic_targets(working,shape_binding)
        self.assertEqual(len(planned.rows),4)
        self.assertTrue(all(row['half'][1]==1 for row in planned.rows))
        confirmed = {next(iter(planned.missed['half','added']))}
        self.assertEqual(len(_diagnostic_targets(working,shape_binding,known_visible=confirmed).rows),3)
        self.assertEqual(_diagnostic_targets(working,shape_binding,known_visible=confirmed,per_position=True).rows,[])
        revealed, = compare('rear','half-revealed')['regions']
        self.assertEqual(revealed['shape_visibility']['status'],'partial')
        self.assertEqual(revealed['shape_visibility']['added']['visible'],2)
        removed, = compare('rear','half-removed','new','old')['regions']
        self.assertEqual(removed['shape_visibility']['removed'],revealed['shape_visibility']['added'])
        mask = workspace/'half-no-rays.png'
        Image.new('L',(256,256),255).save(mask)
        obscured, = compare('rear','half-masked',ignore=dict(file=str(mask),sha256=sha(mask)))['regions']
        self.assertEqual(obscured['shape_visibility']['status'],'unseen')

        bounds = dict(read_boxes=[dict(lo=[0,0,0],hi=[11,9,7])])
        bindings = {key:frames['front',side] for key,side in [('baseline','old'),('candidate','new')]}
        _check_diagnostic(workspace,bounds,bindings,{'front'},Path(hidden['report']),hidden,None,True)
        forged = deepcopy(hidden)
        forged['regions'][0]['shape_visibility']['added']['visible'] = 4
        with self.assertRaisesRegex(ProtocolError,'半格入镜覆盖率'):
            _check_diagnostic(workspace,bounds,bindings,{'front'},Path(hidden['report']),forged,None,True)
        forged = deepcopy(hidden)
        forged['regions'][0]['fine_relief']['bands'][0]['delta_blocks'] = .25
        with self.assertRaisesRegex(ProtocolError,'近尺度起伏'):
            _check_diagnostic(workspace,bounds,bindings,{'front'},Path(hidden['report']),forged,None,True)
        separate = same_block_changes({spot:'minecraft:stone_brick_slab[type=bottom]'},
                                      {spot:'minecraft:stone_brick_slab[type=top,waterlogged=true]'})
        self.assertEqual(separate,dict(added=set(),removed=set(),unverified={spot}))
        paint = same_block_changes({spot:'minecraft:stone_brick_slab'},
                                   {spot:'minecraft:oak_slab[type=bottom]'})
        self.assertEqual(paint,dict(added=set(),removed=set(),unverified=set()))
        turned = same_block_changes({spot:'minecraft:stone_brick_stairs[facing=west]'},
                                    {spot:'minecraft:stone_brick_stairs[facing=east]'})
        self.assertEqual(turned['added'],{(spot,(1,1,z)) for z in (0,1)})
        self.assertEqual(turned['removed'],{(spot,(0,1,z)) for z in (0,1)})

    def test_replays_same_position_fixture_visibility_with_real_occlusion(self):
        from copy import deepcopy

        from nbt_agent.protocol import ProtocolError
        from nbt_assembly import Volume
        from nbt_review.authoring_supervision import _check_diagnostic, _detail_summary
        from nbt_review.detail_diagnostics import hidden_changes
        from nbt_review.fixture_shape_visibility import fixture_changes
        from nbt_review.joint_visibility import JointVisibility

        workspace = self.workspace
        spot = (6,5,4)
        frames = {}
        for view,depth in [('front',-24),('rear',26)]:
            camera = workspace/f'{view}-trapdoor.json'
            write_json(camera,[dict(VIEW,id=view,eye=[6.5,5.5,depth],target=[6.5,5.5,4.5],ortho_height=16)])
            for facing in ('south','north'):
                volume = Volume((12,10,8))
                volume.put((6,5,3),'stone_bricks')
                volume.put(spot,f'spruce_trapdoor[facing={facing},open=true]')
                source = workspace/f'trapdoor-{view}-{facing}.snbt'
                save_snbt(source,volume,set())
                frames[view,facing] = render_source(workspace,source,camera,
                    workspace/'renders'/f'trapdoor-{view}-{facing}',size=(256,256))

        def compare(view, name, **extra):
            return compare_detail(workspace,dict(reference=frames[view,'south'],candidate=frames[view,'north'],
                view=view,regions=[dict(id='screen',bounds=[[5,4,3],[7,6,4]])],
                output=f'nbt_models/_workspaces/reference-reviews/{name}',**extra))

        hidden = compare('front','fixture-hidden')
        row, = hidden['regions']
        self.assertEqual(row['status'],'inconclusive')
        self.assertEqual(row['change_visibility']['status'],'unchanged')
        self.assertEqual(row['shape_visibility']['status'],'unchanged')
        self.assertEqual(row['fixture_visibility']['status'],'unseen')
        self.assertEqual(row['fixture_volume'],dict(added_half_cells=1.5,removed_half_cells=1.5,unverified_positions=0))
        self.assertTrue(hidden_changes(row))
        self.assertEqual(row['fixture_visibility']['added'],dict(total=1,visible=0,unseen_examples=[
            dict(position=list(spot),box=[0,0,13/16,1,1,1])]))
        exposed = compare('rear','fixture-exposed')
        proof = exposed['regions'][0]['fixture_visibility']
        self.assertEqual(proof['status'],'visible')
        self.assertEqual(proof['added']['visible'],1)
        self.assertEqual(proof['removed']['visible'],1)

        mask = workspace/'fixture-no-rays.png'
        Image.new('L',(256,256),255).save(mask)
        masked = compare('rear','fixture-masked',ignore=dict(file=str(mask),sha256=sha(mask)))
        self.assertEqual(masked['regions'][0]['fixture_visibility'],row['fixture_visibility'])

        bounds = dict(read_boxes=[dict(lo=[0,0,0],hi=[11,9,7])])
        bindings = dict(baseline=frames['front','south'],candidate=frames['front','north'])
        _check_diagnostic(workspace,bounds,bindings,{'front'},Path(hidden['report']),hidden,None,True)
        forged = deepcopy(hidden)
        forged['regions'][0]['fixture_visibility']['added']['visible'] = 1
        with self.assertRaisesRegex(ProtocolError,'薄件入镜覆盖率'):
            _check_diagnostic(workspace,bounds,bindings,{'front'},Path(hidden['report']),forged,None,True)
        forged = deepcopy(hidden)
        forged['regions'][0]['fixture_volume']['added_half_cells'] = 2
        with self.assertRaisesRegex(ProtocolError,'薄件占用体积'):
            _check_diagnostic(workspace,bounds,bindings,{'front'},Path(hidden['report']),forged,None,True)
        summary = _detail_summary(hidden,None)['regions'][0]
        self.assertEqual(summary['fixture_visibility']['status'],'unseen')
        self.assertEqual(summary['fixture_volume'],row['fixture_volume'])
        legacy = deepcopy(hidden)
        del legacy['fixture_visibility_method'], legacy['regions'][0]['fixture_visibility']
        del legacy['fixture_volume_method'], legacy['regions'][0]['fixture_volume']
        legacy['regions'][0]['status'] = legacy['regions'][0].pop('visible_status')
        current = {}
        _check_diagnostic(workspace,bounds,bindings,{'front'},Path(hidden['report']),legacy,None,True,
                          regional_result=current)
        self.assertEqual(current['screen']['fixture_visibility'],row['fixture_visibility'])

        joint = JointVisibility()
        _check_diagnostic(workspace,bounds,bindings,{'front'},Path(hidden['report']),hidden,None,True,joint=joint)
        rear = dict(baseline=frames['rear','south'],candidate=frames['rear','north'])
        _check_diagnostic(workspace,bounds,rear,{'rear'},Path(exposed['report']),exposed,None,True,joint=joint)
        coverage, = joint.summarize()['regions']
        self.assertEqual(coverage['channel'],'fixture')
        self.assertEqual(coverage['added'],dict(total=1,visible=1,unseen_examples=[]))
        self.assertEqual(coverage['preferred_views'],[dict(view='rear',added=1,removed=1)])

        states = {spot:'minecraft:spruce_trapdoor[facing=south,open=true]'}
        paint = fixture_changes(states,{spot:'minecraft:oak_trapdoor[facing=south,open=true]'})
        self.assertEqual(paint,dict(added={},removed={},unverified=set()))
        wet = fixture_changes(states,{spot:'minecraft:spruce_trapdoor[waterlogged=true]'})
        self.assertEqual(wet,dict(added={},removed={},unverified={spot}))

    def test_wall_outline_has_independent_replayed_evidence(self):
        from copy import deepcopy

        from nbt_agent.protocol import ProtocolError
        from nbt_assembly import Volume
        from nbt_review.authoring_supervision import _check_diagnostic

        workspace = self.workspace
        camera = workspace/'wall-outline-camera.json'
        write_json(camera,[dict(VIEW,id='west',eye=[-24,4.5,4.5],target=[4,4.5,4.5],ortho_height=16)])
        region = dict(id='arms',bounds=[[4,4,4],[4,4,4]])
        frames = {}
        for name,arm in [('reference','tall'),('candidate','low')]:
            volume = Volume((9,8,9))
            volume.put((4,4,4),f'andesite_wall[east=none,north={arm},south={arm},up=false,west=none]')
            source = workspace/f'outline-{name}.snbt'
            save_snbt(source,volume,set())
            frames[name] = render_source(workspace,source,camera,workspace/'renders'/f'outline-{name}',size=(256,256))
        report = compare_detail(workspace,dict(**frames,view='west',regions=[region],
            output='nbt_models/_workspaces/reference-reviews/wall-outline'))
        row, = report['regions']
        self.assertEqual(row['regional_geometry']['status'],'shape_equivalent')
        self.assertEqual(row['fixture_visibility']['status'],'unchanged')
        self.assertEqual(row['wall_outline_visibility']['removed']['visible'],1)

        package = dict(read_boxes=[dict(lo=[0,0,0],hi=[8,7,8])])
        manifests = dict(baseline=frames['reference'],candidate=frames['candidate'])
        exact = {}
        _check_diagnostic(workspace,package,manifests,{'west'},Path(report['report']),report,None,True,
                          outline_samples=exact)
        self.assertEqual(exact['arms']['removed'],{((4,4,4),(5/16,14/16,0,11/16,1,1))})
        forged = deepcopy(report)
        forged['regions'][0]['wall_outline_visibility']['removed']['visible'] = 0
        with self.assertRaisesRegex(ProtocolError,'石墙轮廓入镜覆盖率'):
            _check_diagnostic(workspace,package,manifests,{'west'},Path(report['report']),forged,None,True)
        del report['wall_outline_method'],row['wall_outline_visibility']
        legacy = {}
        _check_diagnostic(workspace,package,manifests,{'west'},Path(report['report']),report,None,True,
                          outline_samples=legacy)
        self.assertEqual(legacy,{})

    def test_fence_rail_inside_collision_prism_is_visible_in_a_real_render(self):
        from nbt_assembly import Volume
        from nbt_review.authoring_supervision import _check_diagnostic
        from nbt_review.fixture_shape_visibility import LEGACY_METHOD

        workspace = self.workspace
        camera = workspace/'rail-camera.json'
        write_json(camera,[dict(VIEW,id='west',eye=[-24,4.5,4.5],target=[4,4.5,4.5],ortho_height=16)])
        frames = {}
        for name,north in [('reference','true'),('candidate','false')]:
            volume = Volume((9,8,9))
            volume.put((4,4,3),'stone_bricks')
            volume.put((4,4,4),f'oak_fence[east=false,north={north},south=false,west=false]')
            source = workspace/f'rail-{name}.snbt'
            save_snbt(source,volume,set())
            frames[name] = render_source(workspace,source,camera,workspace/'renders'/f'rail-{name}',size=(256,256))
        report = compare_detail(workspace,dict(**frames,view='west',regions=[dict(id='rail',bounds=[[4,4,4],[4,5,4]])],
            output='nbt_models/_workspaces/reference-reviews/rail-surface'))
        visibility = report['regions'][0]['fixture_visibility']
        self.assertEqual(visibility['removed']['total'],2)
        self.assertEqual(visibility['removed']['visible'],1)
        self.assertEqual(visibility['removed']['unseen_examples'][0]['position'],[4,5,4])

        package = dict(read_boxes=[dict(lo=[0,0,0],hi=[8,7,8])])
        manifests = dict(baseline=frames['reference'],candidate=frames['candidate'])
        exact = {}
        _check_diagnostic(workspace,package,manifests,{'west'},Path(report['report']),report,None,True,
                          fixture_samples=exact)
        self.assertEqual({p for p,_ in exact['rail']['removed']},{(4,4,4)})
        legacy = json.loads(json.dumps(report))
        legacy['fixture_visibility_method'] = LEGACY_METHOD
        legacy_visibility = legacy['regions'][0]['fixture_visibility']
        legacy_visibility['status'] = 'unseen'
        legacy_visibility['removed']['visible'] = 0
        legacy_visibility['removed']['unseen_examples'].insert(0,dict(position=[4,4,4],box=[.375,0,0,.625,1,.375]))
        _check_diagnostic(workspace,package,manifests,{'west'},Path(report['report']),legacy,None,True)

    def test_fixture_accumulates_only_the_changed_owners_world_occupancy(self):
        from nbt_review.fixture_shape_visibility import fixture_changes

        fence = (4,3,3)
        upper = (4,4,3)
        before = {fence:'minecraft:oak_fence[east=false,west=false,north=false,south=false]'}
        after = {fence:'minecraft:oak_fence[east=true,west=false,north=false,south=false]'}
        spill = fixture_changes(before,after)
        self.assertEqual(spill['added'][upper],(((10/16,0,6/16,1,.5,10/16),),{fence}))
        for solid in ('minecraft:stone_bricks','minecraft:stone_brick_slab[type=bottom]'):
            self.assertNotIn(upper,fixture_changes(dict(before)|{upper:solid},dict(after)|{upper:solid})['added'])
        unrelated = fixture_changes(dict(before)|{upper:'minecraft:stone_brick_slab[type=bottom]'},
                                    dict(after)|{upper:'minecraft:stone_bricks'})
        self.assertNotIn(upper,unrelated['added'])

    def test_half_followup_prioritizes_two_unconfirmed_blocks_over_one_large_change(self):
        from nbt_review.followup_camera import _pick, _share_target_budget, requested_channels

        close = dict(mask=0b01111)
        covers_two = dict(mask=0b10001)
        self.assertEqual(_pick([close,covers_two],1,5),(close,))
        self.assertEqual(_pick([close,covers_two],1,5,priority_masks=(0b01111,0b10000)),(covers_two,))
        reference_only = dict(mask=0b0101)
        candidate_only = dict(mask=0b1010)
        both_on_first = dict(mask=0b0011)
        needed_sides = ((0b0001,0b0010),(0b0100,0b1000))
        self.assertEqual(_pick([reference_only,candidate_only,both_on_first],1,4,
                               ready_masks=needed_sides),(both_on_first,))
        self.assertEqual(_pick([reference_only,candidate_only,both_on_first],2,4,
                               ready_masks=needed_sides),(reference_only,candidate_only))
        self.assertEqual(_share_target_budget({'missing':4,'half_removed':80,'half_added':80}),
                         {'missing':4,'half_removed':30,'half_added':30})
        self.assertEqual(_pick([close,covers_two],1,5,channel_masks=(0b01111,0b10000)),(covers_two,))
        with self.assertRaises(ValueError):
            requested_channels(dict(channels=['half','half'],change='both'))
        with self.assertRaises(ValueError):
            requested_channels(dict(channel='half',channels=['missing','half'],change='both'))

    def test_both_signed_followup_uses_complementary_room_views(self):
        from nbt_assembly import Volume
        from nbt_review.followup_camera import plan_camera_request

        workspace = self.workspace
        folder = workspace/'both-followup-sources'
        folder.mkdir()
        start,anchors = [7.5,1,3.5],[[8.5,1,8.5],[21.5,1,8.5]]
        write_json(folder/'coordinates.json',dict(mode='standalone',openings=[],start=start))
        camera = folder/'blocked.json'
        write_json(camera,[dict(VIEW,id='front',eye=[14,2,-24],target=[14,2,8],ortho_height=16)])
        current,target = (8,1,10),(21,1,10)
        extra_missing = (7,1,10)
        frames = {}
        for name,kinds in [('reference',('top','double')),('candidate',('double','bottom'))]:
            volume = Volume((28,8,18))
            volume.box((0,0,0),(27,0,17),'stone')
            for lo,hi in [((2,1,2),(25,5,2)),((2,1,15),(25,5,15)),((2,1,2),(2,5,15)),
                          ((25,1,2),(25,5,15)),((14,1,4),(14,5,15)),((2,1,4),(25,5,4))]:
                volume.box(lo,hi,'stone_bricks')
            for x in (6,23):
                volume.box((x,1,4),(x,2,4),'air')
            for pos,kind in zip((current,target),kinds,strict=True):
                volume.put(pos,f'stone_brick_slab[type={kind}]')
            if name=='reference':
                volume.put(extra_missing,'polished_andesite')
            source = folder/f'{name}.snbt'
            save_snbt(source,volume,set())
            frames[name] = render_source(workspace,source,camera,workspace/'renders'/f'both-hidden-{name}',size=(448,256))
        prefix = 'nbt_models/_workspaces/reference-reviews/'
        report = compare_detail(workspace,dict(**frames,view='front',regions=[
            dict(id='rooms',bounds=[[7,1,9],[22,2,11]])],output=prefix+'both-hidden'))
        self.assertEqual(report['regions'][0]['shape_visibility']['status'],'unseen')
        source = folder/'candidate.snbt'
        binding = dict(report=report['report'],sha256=report['report_sha256'],region='rooms',change='both',channel='half')
        request = dict(source=str(source),source_sha256=sha(source),fixture_diagnostic=binding,anchors=anchors)
        one = plan_camera_request(workspace,dict(request,max_views=1))
        self.assertEqual(len(one['cameras']),1)
        self.assertEqual(len({row['change'] for row in one['selection'][0]['estimated_targets']}),1)
        result = plan_camera_request(workspace,dict(request,max_views=2,output=prefix+'both-recovered'))
        self.assertEqual(len(result['cameras']),2)
        self.assertTrue(result['measured_by_render'])
        self.assertTrue(all(side['new_half_cells']>0 for side in result['measurement']['by_change'].values()))
        self.assertEqual({(row['change'],tuple(row['position'])) for row in result['measurement']['new_examples']},
                         {('added',current),('removed',target)})
        combined = dict(report=binding['report'],sha256=binding['sha256'],region=binding['region'],
                        change='both',channels=['missing','half'])
        mixed = plan_camera_request(workspace,dict(request,fixture_diagnostic=combined,max_views=2,
                                                   output=prefix+'mixed-recovered'))
        self.assertEqual(len(mixed['cameras']),2)
        measured = mixed['measurement']['by_channel']
        self.assertEqual(measured['missing']['removed']['new_blocks'],1)
        self.assertTrue(all(side['new_half_cells']>0 for side in measured['half'].values()))

    def test_followup_recovers_wall_outline_hidden_behind_a_solid_wall(self):
        from nbt_assembly import Volume
        from nbt_review.followup_camera import plan_camera_request

        workspace = self.workspace
        folder = workspace/'outline-followup-sources'
        folder.mkdir()
        start = [9.5,1,5.5]
        write_json(folder/'coordinates.json',dict(mode='standalone',openings=[],start=start))
        camera = folder/'blocked.json'
        write_json(camera,[dict(VIEW,id='west',eye=[-24,1.5,5.5],target=[6,1.5,5.5],ortho_height=16)])
        frames = {}
        for name,arm in [('reference','tall'),('candidate','low')]:
            volume = Volume((12,8,10))
            volume.box((0,0,0),(11,0,9),'stone')
            volume.box((2,1,4),(2,2,6),'stone_bricks')
            volume.put((5,1,4),'stone')
            volume.put((5,1,6),'stone')
            volume.put((5,2,5),'stone_slab[type=bottom]')
            volume.put((5,1,5),f'stone_brick_wall[east=none,north={arm},south={arm},up=false,west=none]')
            source = folder/f'{name}.snbt'
            save_snbt(source,volume,set())
            frames[name] = render_source(workspace,source,camera,workspace/'renders'/f'outline-hidden-{name}',size=(256,256))
        prefix = 'nbt_models/_workspaces/reference-reviews/'
        report = compare_detail(workspace,dict(**frames,view='west',regions=[
            dict(id='wall',bounds=[[5,1,5],[5,1,5]])],output=prefix+'outline-hidden'))
        self.assertEqual(report['regions'][0]['wall_outline_visibility']['status'],'unseen')
        binding = dict(report=report['report'],sha256=report['report_sha256'],region='wall',
                       change='removed',channel='wall_outline')
        source = folder/'reference.snbt'
        request = dict(source=str(source),source_sha256=sha(source),fixture_diagnostic=binding,anchors=[start])
        plan = plan_camera_request(workspace,request,reserved_views=['followup_1'])
        self.assertEqual([camera['id'] for camera in plan['cameras']],['followup_2'])
        self.assertEqual(plan['geometry_surface'],'atlas')
        recovered = plan_camera_request(workspace,dict(request,output=prefix+'outline-recovered'))
        self.assertTrue(recovered['measured_by_render'])
        self.assertEqual((recovered['measurement']['status'],recovered['measurement']['new_boxes']),('complete',1))

    def test_followup_replays_fixture_report_and_measures_the_selected_camera(self):
        from nbt_assembly import Volume
        from nbt_refine import read_master
        from nbt_review.followup_camera import plan_camera_request
        from nbt_task import inspect_source

        workspace = self.workspace
        folder = workspace/'fixture-followup-sources'
        folder.mkdir()
        start,rear = [6.5,1,3.5],[6.5,1,9.5]
        write_json(folder/'coordinates.json',dict(mode='standalone',openings=[],start=start))
        spot = (6,2,6)
        camera = folder/'blocked.json'
        write_json(camera,[dict(VIEW,eye=[6.5,2.5,-24],target=[6.5,2.5,6.5],ortho_height=16)])
        source,initial = {},{}
        for name,facing in [('reference','south'),('candidate','north')]:
            volume = Volume((12,8,12))
            volume.box((0,0,0),(11,0,11),'stone')
            volume.box((5,1,5),(7,3,5),'stone_bricks')
            volume.box((8,1,6),(8,3,6),'stone_bricks')
            volume.put(spot,f'spruce_trapdoor[facing={facing},open=true]')
            source[name] = folder/f'{name}.snbt'
            save_snbt(source[name],volume,set())
            render_input = source[name]
            if name=='candidate':
                master,_ = read_master(source[name])
                preview = inspect_source(source[name])
                preview.update(preview_only=True,master_blocks=[[list(pos),value]
                               for pos,value in sorted(master.blocks.items())])
                render_input = folder/'candidate-preview.json'
                write_json(render_input,preview)
            initial[name] = render_source(workspace,render_input,camera,workspace/'renders'/f'blocked-{name}',
                                          size=(256,256),glazing=True,preview=name=='candidate')
        prefix = 'nbt_models/_workspaces/reference-reviews/'
        regions = [dict(id='screen',bounds=[[2,0,2],[10,5,10]])]
        report = compare_detail(workspace,dict(**initial,view='front',regions=regions,
                                                geometry_surface='glazing',output=prefix+'fixture-followup-blocked'))
        self.assertEqual(report['regions'][0]['fixture_visibility']['status'],'unseen')
        binding = dict(report=report['report'],sha256=report['report_sha256'],region='screen',change='added')
        request = dict(source=str(source['candidate']),source_sha256=sha(source['candidate']),
                       fixture_diagnostic=binding,anchors=[start,rear])
        blocked = plan_camera_request(workspace,dict(request,anchors=[start]))
        self.assertFalse(blocked['cameras'])
        self.assertEqual(blocked['unresolved'],[dict(position=list(spot),box=[0,0,13/16,1,1,1])])
        planned = plan_camera_request(workspace,request)
        self.assertEqual(planned['estimated_visible'],1)
        self.assertEqual(planned['fixture_diagnostic']['previously_unseen'],1)
        self.assertEqual(planned['geometry_surface'],'glazing')
        self.assertEqual(planned['capture_bounds'],[list(spot)]*2)
        self.assertFalse(planned['measured_by_render'])
        self.assertGreaterEqual(len(planned['cameras']),1)
        with self.assertRaisesRegex(ValueError,'selected side'):
            plan_camera_request(workspace,dict(request,fixture_diagnostic=dict(binding,change='removed')))
        with self.assertRaisesRegex(ValueError,'verified occupancy'):
            plan_camera_request(workspace,dict(source=request['source'],source_sha256=request['source_sha256'],
                anchors=request['anchors'],bounds=regions[0]['bounds'],
                targets=[dict(position=list(spot),box=[0,0,0,1,1,1])]))
        forged = dict(report)
        forged['regions'][0]['fixture_visibility']['added']['visible'] = 1
        forged_path = folder/'forged.json'
        write_json(forged_path,forged)
        with self.assertRaisesRegex(ValueError,'bound render evidence'):
            plan_camera_request(workspace,dict(request,fixture_diagnostic=dict(binding,report=str(forged_path),
                                                                             sha256=sha(forged_path))))
        output = prefix+'fixture-followup-verified'
        result = plan_camera_request(workspace,dict(request,output=output))
        self.assertTrue(result['measured_by_render'])
        self.assertFalse(result['approval_created'])
        self.assertEqual(sha(workspace/result['report']),result['report_sha256'])
        measured = result['measurement']
        self.assertEqual((measured['status'],measured['new_boxes'],measured['remaining_boxes']),('complete',1,0))
        proof, = measured['views']
        self.assertEqual(proof['predicted_but_unseen'],[])
        frozen = (workspace/result['renders']['candidate']['manifest']).parent/'snapshot.json'
        self.assertEqual(sha(frozen),sha(folder/'candidate-preview.json'))
        verified = json.loads((workspace/proof['diagnostic']['report']).read_text('utf8'))
        coverage = verified['regions'][0]['fixture_visibility']
        self.assertEqual(coverage['added'],dict(total=1,visible=1,unseen_examples=[]))
        with self.assertRaisesRegex(ValueError,'新目录'):
            plan_camera_request(workspace,dict(request,output=output))
        done = plan_camera_request(workspace,dict(request,fixture_diagnostic=dict(binding,**proof['diagnostic']),
                                                  output=prefix+'fixture-followup-already-covered'))
        self.assertEqual((done['fixture_diagnostic']['previously_unseen'],done['cameras']),(0,[]))
        self.assertEqual(done['measurement']['status'],'already_covered')
        self.assertFalse(done['measured_by_render'])
        self.assertEqual(done['renders'],{})

        blocked_result = plan_camera_request(workspace,dict(request,anchors=[start],output=prefix+'fixture-no-camera'))
        self.assertEqual(blocked_result['measurement']['status'],'unresolved')
        self.assertEqual(blocked_result['measurement']['remaining_examples'],blocked['unresolved'])
        self.assertFalse(blocked_result['measured_by_render'])

        cut_camera = folder/'cut.json'
        write_json(cut_camera,[dict(VIEW,eye=[6.5,2.5,-24],target=[6.5,2.5,6.5],ortho_height=16,
                                    cuts=[dict(axis='y',position=1,removed_side='above')])])
        cut_pair = {name:render_source(workspace,item,cut_camera,workspace/'renders'/f'cut-fixture-{name}',
                                       size=(256,256),glazing=True) for name,item in source.items()}
        cut_initial = compare_detail(workspace,dict(**cut_pair,view='front',regions=regions,
            geometry_surface='glazing',output=prefix+'fixture-cut-initial'))
        cut_result = plan_camera_request(workspace,dict(request,fixture_diagnostic=dict(binding,
            report=cut_initial['report'],sha256=cut_initial['report_sha256']),output=prefix+'fixture-cut-recapture'))
        self.assertEqual(cut_result['estimated_visible'],0)
        self.assertEqual(cut_result['cameras'],[])
        self.assertFalse(cut_result['measured_by_render'])
        self.assertEqual(cut_result['measurement']['status'],'unresolved')
        self.assertEqual(cut_result['fixture_diagnostic']['filtered_examples'],blocked['unresolved'])
        self.assertEqual(cut_result['measurement']['remaining_examples'],blocked['unresolved'])
        self.assertEqual(cut_result['route']['checked_views'],0)

        exposed_camera = folder/'cut-obstacle.json'
        cuts = [dict(axis='z',position=6,removed_side='below')]
        write_json(exposed_camera,[dict(VIEW,eye=[24,2.5,6.5],target=[6.5,2.5,6.5],ortho_height=16,cuts=cuts)])
        exposed_pair = {name:render_source(workspace,item,exposed_camera,workspace/'renders'/f'cut-obstacle-{name}',
                                           size=(256,256),glazing=True) for name,item in source.items()}
        exposed_initial = compare_detail(workspace,dict(**exposed_pair,view='front',regions=regions,
            geometry_surface='glazing',output=prefix+'fixture-cut-obstacle-initial'))
        self.assertEqual(exposed_initial['regions'][0]['fixture_visibility']['added']['visible'],0)
        exposed_binding = dict(binding,report=exposed_initial['report'],sha256=exposed_initial['report_sha256'])
        exposed = plan_camera_request(workspace,dict(request,anchors=[start],fixture_diagnostic=exposed_binding,
            output=prefix+'fixture-cut-obstacle-recapture'))
        self.assertEqual(exposed['selection'][0]['feet'],start)
        self.assertEqual(exposed['cameras'][0]['cuts'],cuts)
        self.assertEqual(exposed['fixture_diagnostic']['filtered_targets'],0)
        self.assertEqual(exposed['measurement']['new_boxes'],1)
        through_wall = plan_camera_request(workspace,dict(request,anchors=[[6.5,1,5.5]],
                                                          fixture_diagnostic=exposed_binding))
        self.assertEqual(through_wall['route']['reachable_anchors'],0)
        self.assertEqual(through_wall['cameras'],[])

        body_camera = folder/'body.json'
        write_json(body_camera,[dict(VIEW,eye=[6.5,2.5,-24],target=[6.5,2.5,6.5],ortho_height=16,layer='body')])
        tagged = folder/'candidate-tagged-preview.json'
        write_json(tagged,dict(preview,wall_positions=[list(spot)]))
        body_pair = {
            'reference':render_source(workspace,source['reference'],body_camera,workspace/'renders/body-reference',
                                      size=(256,256),glazing=True),
            'candidate':render_source(workspace,tagged,body_camera,workspace/'renders/body-candidate',
                                      size=(256,256),glazing=True,preview=True),
        }
        body_initial = compare_detail(workspace,dict(**body_pair,view='front',regions=regions,
            geometry_surface='glazing',output=prefix+'fixture-body-initial'))
        body = plan_camera_request(workspace,dict(request,fixture_diagnostic=dict(binding,
            report=body_initial['report'],sha256=body_initial['report_sha256']),output=prefix+'fixture-body-recapture'))
        self.assertEqual(body['fixture_diagnostic']['filtered_targets'],1)
        self.assertEqual(body['fixture_diagnostic']['capture_filter'],dict(cuts=[],layer='body'))
        self.assertEqual(body['measurement']['remaining_boxes'],1)
        self.assertEqual(body['cameras'],[])

    def test_lighting_and_texture_are_appearance_only(self):
        for case in ('lighting', 'texture'):
            statuses = [item['status'] for item in self.reports[case]['regions']]
            self.assertIn('appearance_only', statuses)
            self.assertTrue(set(statuses) <= {'appearance_only', 'matched'})
            self.assertTrue(all(item['geometry']['reference_unmatched'] == 0 and
                                item['geometry']['candidate_unmatched'] == 0 and
                                item['geometry']['changed_shared_pixels'] == 0
                                for item in self.reports[case]['regions']))
        self.assertEqual(self.reports['lighting']['reference_input']['source_sha256'],
                         self.reports['lighting']['candidate_input']['source_sha256'])

    def test_distributed_fixture_followup_frames_and_measures_two_local_views(self):
        from unittest.mock import patch

        from nbt_assembly import Volume
        from nbt_review.followup_camera import plan_camera_request

        workspace = self.workspace
        folder = workspace/'distributed-fixtures'
        folder.mkdir()
        left,right = (5,2,6),(36,2,6)
        start = [20.5,1,6.5]
        write_json(folder/'coordinates.json',dict(mode='standalone',openings=[],start=start))
        camera = folder/'original.json'
        write_json(camera,[dict(VIEW,eye=[21,2.5,-30],target=[21,2.5,6.5],ortho_height=25)])
        manifests = {}
        for name,after in [('reference',False),('candidate',True)]:
            model = Volume((42,8,14))
            model.box((0,0,0),(41,0,13),'stone')
            for spot,facing in [(left,'west'),(right,'east')]:
                model.put((spot[0],2,5),'stone_bricks')
                model.put(spot,f'spruce_trapdoor[facing={facing if after else "north"},open=true]')
            source = folder/f'{name}.snbt'
            save_snbt(source,model,set())
            manifests[name] = render_source(workspace,source,camera,folder/f'original-{name}',
                                            size=(512,320),glazing=True)

        prefix = 'nbt_models/_workspaces/reference-reviews/'
        region = dict(id='corridor',bounds=[[4,2,5],[37,2,7]])
        report = compare_detail(workspace,dict(**manifests,view='front',regions=[region],
            geometry_surface='glazing',output=prefix+'distributed-original'))
        added = report['regions'][0]['fixture_visibility']['added']
        self.assertEqual((added['visible'],added['total']),(0,2))
        request = dict(source=str(source),source_sha256=sha(source),
            anchors=[[6.5,1,6.5],[35.5,1,6.5]],
            fixture_diagnostic=dict(report=report['report'],sha256=report['report_sha256'],
                                    region=region['id'],change='added'))

        # Every reachable eye is inside the common target envelope.
        with patch('nbt_review.followup_camera._frame_groups',side_effect=lambda targets:[targets]):
            common = plan_camera_request(workspace,dict(request,max_views=2))
        self.assertEqual(common['estimated_visible'],0)
        one = plan_camera_request(workspace,dict(request,max_views=1))
        self.assertEqual((one['estimated_visible'],len(one['unresolved'])),(1,1))
        result = plan_camera_request(workspace,dict(request,max_views=2,output=prefix+'distributed-local'))
        self.assertEqual(result['capture_bounds'],[list(left),list(right)])
        self.assertEqual(result['route']['framing_groups'],3)
        self.assertLessEqual(result['route']['checked_views'],64)
        self.assertEqual({tuple(row['framing_bounds'][0]) for row in result['selection']},{left,right})
        self.assertEqual(len(result['cameras']),2)
        self.assertEqual(result['estimated_visible'],2)
        self.assertEqual(result['measurement']['status'],'complete')
        self.assertEqual(result['measurement']['new_boxes'],2)
        self.assertEqual(result['measurement']['remaining_boxes'],0)
        self.assertEqual([v['contributed_boxes'] for v in result['measurement']['views']],[1,1])
        self.assertEqual(self.reports['lighting']['detail_alignment']['status'], 'matched')
        self.assertGreater(self.reports['texture']['regions'][0]['appearance']['bands'][0]['response_mae'], 0)
        for case in ('lighting', 'texture'):
            for region in self.reports[case]['regions']:
                self.assertNotIn(region['relief']['status'], ('less_relief', 'more_relief', 'different_scales'))
                self.assertTrue(all(band['delta_blocks'] in (None, 0) for band in region['relief']['bands']))

    def test_detail_level_detects_simpler_and_richer_surfaces_with_same_geometry(self):
        for case, expected in [('sparse_detail', 'too_little'), ('dense_detail', 'too_much'), ('matched_detail', 'matched')]:
            report = self.reports[case]
            row, = report['regions']
            self.assertEqual(report['detail_alignment']['status'], expected)
            self.assertEqual(row['detail_level']['status'], expected)
            self.assertEqual(row['geometry']['changed_shared_pixels'], 0)
            self.assertEqual(row['geometry']['reference_unmatched'], 0)
            self.assertEqual(row['geometry']['candidate_unmatched'], 0)
            self.assertIn('detail-level.png', report['images'])

    def test_repaint_from_real_capture_yields_appearance_feedback_without_geometry_actions(self):
        workspace = self.workspace
        candidate = self.manifests['sparse_detail']
        first = self.reports['sparse_detail']['regions'][0]
        self.assertEqual(first['regional_geometry']['status'],'shape_equivalent')
        self.assertGreater(first['regional_geometry']['state_changes'],0)
        manifest = json.loads((workspace/candidate['manifest']).read_text(encoding='utf-8'))
        result = review_detail_candidates(workspace,dict(
            reference=self.manifests['level_reference'],view='front',regions=[WALL],
            candidates=[dict(id='paint',render=candidate,source_sha256=manifest['source_sha256'],
                candidate_sha256='paint',shape_sha256='same-geometry',validation=dict(block_states=True,bounds=True),
                output='nbt_models/_workspaces/reference-reviews/paint-actions')]))
        row, = result['candidates']
        self.assertFalse(row['suggested_actions'])
        self.assertEqual(row['detail_level'][0]['status'],'too_little')
        action, = row['appearance_actions']
        self.assertEqual((action['action'],action['modeled_geometry']),('review_appearance','shape_equivalent'))

    def test_relative_detail_level_compares_amount_without_requiring_exact_pixel_positions(self):
        x = np.arange(352)
        brightness = 120 + 38 * np.sin(2 * np.pi * x / 32)
        base = np.repeat(brightness[None, :, None], 288, axis=0)
        base = np.repeat(base, 3, axis=2)
        visible = np.ones(base.shape[:2], dtype=bool)
        reference = SimpleNamespace(rgb=base, visible=visible)
        region = dict(crop=[112, 96, 240, 192])
        for pixels in (np.roll(base, 13, axis=1), base * .55):
            candidate = SimpleNamespace(rgb=pixels, visible=visible)
            appearance = _appearance(reference, candidate, visible, 16)
            level = appearance.detail_level(region, 'same_render_lighting')
            self.assertEqual(level['status'], 'matched')
            self.assertLess(abs(level['delta']), .035)

    def test_detail_level_exposes_a_shift_between_fine_and_coarse_scales(self):
        x = np.arange(352)
        visible = np.ones((288, 352), dtype=bool)

        def stripes(period):
            rgb = np.broadcast_to((120 + 38 * np.sin(2 * np.pi * x / period))[None, :, None], (288, 352, 3))
            return SimpleNamespace(rgb=rgb, visible=visible)

        appearance = _appearance(stripes(32), stripes(112), visible, 16)
        level = appearance.detail_level(dict(crop=[80, 64, 272, 224]), 'same_render_lighting')
        self.assertEqual(level['status'], 'different_scales')
        self.assertEqual(level['bands'][0]['status'], 'too_little')
        self.assertEqual(level['bands'][-1]['status'], 'too_much')

    def test_missing_eave_is_inconclusive_when_ignored(self):
        ignore = self.workspace / 'inputs' / 'occlusion.png'
        image = Image.new('L', IMAGE_SIZE, 0)
        x0, y0, x1, y1 = EAVE['crop']
        ImageDraw.Draw(image).rectangle((x0, y0, x1 - 1, y1 - 1), fill=255)
        image.save(ignore)
        result = compare_detail(self.workspace, dict(
            reference=self.manifests['reference'], candidate=self.manifests['missing'], view='front',
            regions=[EAVE], ignore=dict(file=ignore.relative_to(self.workspace).as_posix(), sha256=sha(ignore)),
            output='nbt_models/_workspaces/reference-reviews/occluded'))
        region, = result['regions']
        self.assertEqual(region['status'], 'inconclusive')
        self.assertEqual(region['valid_fraction'], 0)
        self.assertIsNone(region['location']['reference_blocks'])
        self.assertTrue(all(band['reference_energy'] is None for band in region['appearance']['bands']))
        self.assertEqual(region['detail_level']['status'], 'inconclusive')

    def test_concept_compares_marked_edges_and_validates_held_out_anchor(self):
        picture = self.workspace / 'renders/reference/front.png'
        specification = annotated_reference(self.workspace, picture)
        request = dict(reference=specification, candidate=self.manifests['shifted'],
                       view='front', regions=[WINDOW, EAVE],
                       output='nbt_models/_workspaces/reference-reviews/concept')
        result = compare_detail(self.workspace, request)
        window = result['regions'][0]
        self.assertEqual(window['status'], 'shifted')
        self.assertEqual(window['shift']['world_blocks'], [1, 0, 0])
        self.assertIsNone(window['location']['reference_blocks'])
        self.assertIsNone(window['geometry']['candidate_unmatched'])
        self.assertEqual(result['reference_input']['registration']['check_max_blocks'], 0)
        specification['anchors'][-1]['pixel'][0] += 10
        request['output'] += '-bad'
        with self.assertRaisesRegex(ValueError, '锚点残差'):
            compare_detail(self.workspace, request)
        self.assertFalse((self.workspace / request['output']).exists())

    def test_concept_detail_amount_can_be_compared_without_marking_geometry(self):
        picture = self.workspace / 'renders/reference/front.png'
        specification = annotated_reference(self.workspace, picture)
        del specification['parts']
        report = compare_detail(self.workspace, dict(
            reference=specification, candidate=self.manifests['dense_detail'], view='front', regions=[WALL],
            output='nbt_models/_workspaces/reference-reviews/concept-level-only'))
        row, = report['regions']
        self.assertEqual(row['detail_level']['status'], 'too_much')
        self.assertEqual(row['status'], 'inconclusive')

    def test_parallel_sides_support_shift_when_one_top_edge_is_unobservable(self):
        reference = np.zeros((2, 40, 48), dtype=bool)
        reference[0, 5:30, 10] = reference[0, 5:30, 30] = True
        reference[1, 5, 10:31] = True
        candidate = np.zeros_like(reference)
        candidate[0, 5:30, 15] = candidate[0, 5:30, 35] = True
        unpaired, _ = _match(reference, candidate, 2)
        shift = _directional_shift(reference, candidate, unpaired, 2, 8, _camera_axes(VIEW))
        self.assertEqual(shift['pixels'], [5, 0])
        self.assertEqual(shift['evidence_direction'], 'screen_x')
        self.assertFalse(_internal_break(reference, unpaired, 8))
        stripe = np.zeros_like(reference)
        stripe[1, 5, 4:42] = True
        gap = np.zeros_like(stripe)
        gap[1, 5, 20:28] = True
        self.assertTrue(_internal_break(stripe, gap, 8))

    def test_refuses_different_camera_and_stale_layer(self):
        with tempfile.TemporaryDirectory(dir=self.workspace) as temp:
            temporary = Path(temp)
            camera = temporary / 'moved.json'
            write_json(camera, [dict(VIEW, eye=[10, 7.5, -35], target=[10, 7.5, 3])])
            source = self.workspace / 'nbt_models/standalone/facade/reference/master/model.snbt'
            moved = render_source(self.workspace, source, camera, temporary / 'moved')
            output = 'nbt_models/_workspaces/reference-reviews/rejected'
            request = dict(reference=self.manifests['reference'], candidate=moved, view='front',
                           regions=[WINDOW], output=output)
            with self.assertRaisesRegex(ValueError, '相同相机'):
                compare_detail(self.workspace, request)
            stale = temporary / 'stale'
            original = self.workspace / self.manifests['missing']['manifest']
            shutil.copytree(original.parent, stale)
            raw_layer = stale / 'front-depth.rgba'
            raw = raw_layer.read_bytes()
            raw_layer.write_bytes(bytes((raw[0] ^ 1,)) + raw[1:])
            request['candidate'] = dict(manifest=(stale / original.name).relative_to(self.workspace).as_posix(),
                                        sha256=sha(original))
            with self.assertRaisesRegex(ValueError, '细节诊断输入哈希不一致'):
                compare_detail(self.workspace, request)
            self.assertFalse((self.workspace / output).exists())


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, help='Preserve real-render acceptance evidence in a new directory')
    args, rest = parser.parse_known_args()
    OUTPUT = args.output
    unittest.main(argv=[sys.argv[0], *rest])
