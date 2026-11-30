"""Measure a repaint and a supervised eave repair on the same regional depth rays."""
import argparse
import json
from math import cos, radians, sin
from pathlib import Path
import shutil
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'support'))
from detail_fixture import render_source, sha, write_json
from detail_search_fixture import EAVE_BOX, IMAGE_SIZE, REGIONS
from nbt_assembly import Volume
from nbt_collision import collision_cells
from nbt_composition.working_model import digest
from nbt_model import state
from nbt_registry import effective
from nbt_review.detail_candidate_review import review_detail_candidates
from nbt_review.detail_diagnostics import _capture, compare_detail
from nbt_review.detail_feedback import view_votes
from nbt_snbt import read_snbt, save_snbt


def read(path):
    return json.loads(path.read_text(encoding='utf8'))


def binding(workspace, file):
    return dict(manifest=file.relative_to(workspace).as_posix(), sha256=sha(file))


def repaint(source, output):
    model, walls = read_snbt(source)
    count = 0
    for position, value in tuple(model.blocks.items()):
        if not all(lo <= p <= hi for lo, p, hi in zip(EAVE_BOX[0], position, EAVE_BOX[1])):
            continue
        cells, reason = collision_cells(value)
        if reason:
            continue
        name, properties = effective(value)
        bright = (position[0]//2 + position[2]) % 2 == 0
        if name.endswith('_slab'):
            material = 'quartz_slab' if bright else 'polished_deepslate_slab'
            replacement = state(dict(Name='minecraft:'+material, Properties=properties))
        elif name.endswith('_stairs'):
            material = 'quartz_stairs' if bright else 'polished_deepslate_stairs'
            replacement = state(dict(Name='minecraft:'+material, Properties=properties))
        elif len(cells) == 8 and 'glass' not in name:
            replacement = 'minecraft:white_concrete' if bright else 'minecraft:black_concrete'
        else:
            continue
        assert collision_cells(replacement) == (cells, None)
        if replacement != value:
            model.put(position, replacement)
            count += 1
    assert count > 10
    output.parent.mkdir(parents=True, exist_ok=True)
    save_snbt(output, model, walls)
    return count


def candidate(workspace, name, file, prefix):
    report = read(file)
    source = Path(report['source'])
    assert sha(source) == report['source_sha256']
    model, _ = read_snbt(source)
    shapes = [(tuple(pos), collision_cells(value)[0]) for pos, value in sorted(model.blocks.items())]
    return dict(id=name, render=binding(workspace, file), source_sha256=report['source_sha256'],
                candidate_sha256=digest([name, report['source_sha256']]), shape_sha256=digest(shapes),
                validation=dict(block_states=True, bounds=True),
                output=f'nbt_models/_workspaces/reference-reviews/{prefix}-{name}')


def verify(workspace, *, projected=False):
    workspace = workspace.resolve()
    prefix = 'relief-controls-projected' if projected else 'relief-controls'
    output = workspace/prefix
    output.mkdir()
    targets = workspace/'images/target/front/render_manifest.json'
    initial = workspace/'images/first/candidate/render_manifest.json'
    repaired = workspace/'images/selected/candidate/render_manifest.json'
    source = Path(read(targets)['source'])
    paint_path = workspace/f'nbt_models/_workspaces/{prefix}/paint.snbt'
    changed = repaint(source, paint_path)
    paint = render_source(workspace, paint_path, workspace/'front-camera.json', output/'paint', size=IMAGE_SIZE)
    files = dict(paint=workspace/paint['manifest'], first=initial, repaired=repaired)
    candidates = [candidate(workspace, name, file, prefix) for name, file in files.items()]
    region = dict(next(row for row in REGIONS['front'] if row['id'] == 'eave'))
    if projected:
        del region['crop']
    cohort = review_detail_candidates(workspace, dict(reference=binding(workspace, targets),
                                      candidates=candidates, view='front', regions=[region]))
    by_id = {row['id']: row for row in cohort['candidates']}
    repaint_report = read(Path(by_id['paint']['report']))['regions'][0]
    assert repaint_report['appearance']['rgb_mae'] > .05
    relief = {name: row['relief'][0] for name, row in by_id.items()}
    assert relief['paint']['status'] == relief['repaired']['status'] == 'matched'
    assert relief['first']['status'] == 'less_relief'
    band = next(row for row in relief['first']['bands'] if row['location'])
    assert band['location']['candidate_block']
    assert all(row['delta_blocks'] in (0, None) for row in relief['paint']['bands'])
    write_json(output/'controls.json', dict(repainted_blocks=changed, repaint_rgb_mae=repaint_report['appearance']['rgb_mae'],
               relief=relief, scopes=cohort['relief_scope'], reports=[row['report'] for row in cohort['candidates']]))

    labels = ('冻结目标', '只换材质', '初稿檐下', '深度反馈后')
    font_file = Path('C:/Windows/Fonts/msyh.ttc')
    if font_file.is_file():
        font = ImageFont.truetype(font_file, 19)
    else:
        font = ImageFont.load_default(size=19)
        labels = ('Target', 'Repaint only', 'Initial', 'After feedback')
    panel_w, panel_h = IMAGE_SIZE[0], 166
    image = Image.new('RGB', (2*panel_w + 6, 2*(panel_h + 33) + 6), '#eaedf0')
    draw = ImageDraw.Draw(image)
    entries = [targets, files['paint'], initial, repaired]
    for index, (label, manifest) in enumerate(zip(labels, entries, strict=True)):
        x, y = index % 2 * (panel_w+6), index // 2 * (panel_h+39)
        draw.text((x+12, y+5), label, fill='#202831', font=font)
        with Image.open(manifest.parent/'front.png') as original:
            image.paste(original.crop((0, 61, panel_w, 61+panel_h)), (x, y+33))
        if index == 2:
            px, py = band['location']['pixel']
            center_x, center_y = x+px, y+33+py-61
            draw.ellipse((center_x-8, center_y-8, center_x+8, center_y+8), outline='#ffde55', width=3)
    image.save(output/'relief-comparison.png')
    print(output/'controls.json')


def verify_window(fixture, workspace, *, oblique=False, projected=False):
    workspace = workspace.resolve()
    workspace.mkdir(parents=True)
    camera = workspace/'camera.json'
    front = dict(id='east', eye=[52, 5.5, 11], target=[29.5, 5.5, 11], projection='orthographic',
                 ortho_height=15, up=[0, 1, 0], lighting='day')
    views = [front]
    oblique_views = [('oblique', 20)] if oblique else []
    if projected:
        oblique_views = [('oblique20', 20), ('oblique35', 35)]
    for key, angle in oblique_views:
        yaw = radians(angle)
        views.append(dict(front, id=key, eye=[29.5+32*cos(yaw), 5.5, 11+32*sin(yaw)]))
    write_json(camera, views)
    refs = {}
    for name in ('lintel', 'corbelled'):
        manifest = read(fixture/name/'render_manifest.json')
        source = Path(manifest['source'])
        assert sha(source) == manifest['source_sha256']
        copy = workspace/f'nbt_models/_workspaces/window-relief/{name}.snbt'
        copy.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, copy)
        refs[name] = render_source(workspace, copy, camera, workspace/name, size=IMAGE_SIZE)
    region = dict(id='wide', crop=[110, 68, 278, 215], bounds=[[29, 2, 7], [31, 9, 14]])
    if projected:
        region.pop('crop')
        measure_projected_window(workspace, views, refs, region)
        return
    report = compare_detail(workspace, dict(reference=refs['corbelled'], candidate=refs['lintel'], view='east',
                            regions=[region], output='nbt_models/_workspaces/reference-reviews/wide'))
    relief = report['regions'][0]['relief']
    assert relief['status'] == 'less_relief' and relief['bands'][0]['location']
    record = dict(report=report['report'], sha256=report['report_sha256'], relief=relief)
    if oblique:
        alternate = dict(region, crop=[116, 57, 281, 212])
        comparison = compare_detail(workspace, dict(reference=refs['corbelled'], candidate=refs['lintel'],
                    view='oblique', regions=[alternate], output='nbt_models/_workspaces/reference-reviews/oblique'))
        second = comparison['regions'][0]['relief']
        assert relief['bands'][1]['status'] == 'inconclusive'
        assert second['bands'][1]['status'] == 'less_relief'
        assert relief['bands'][2]['status'] == second['bands'][2]['status'] == 'inconclusive'
        record['oblique'] = dict(report=comparison['report'], sha256=comparison['report_sha256'], relief=second)
        font_file = Path('C:/Windows/Fonts/msyh.ttc')
        font = ImageFont.truetype(font_file, 19) if font_file.is_file() else ImageFont.load_default(size=19)
        labels = ('托肩窗套', '平梁窗套') if font_file.is_file() else ('Corbelled', 'Lintel')
        directions = ('东正视', '东斜视') if font_file.is_file() else ('Front', 'Oblique')
        width, height = IMAGE_SIZE
        board = Image.new('RGB', (2*width+6, 2*(height+32)+6), '#eaedf0')
        draw = ImageDraw.Draw(board)
        for row, view_id in enumerate(('east', 'oblique')):
            for column, mode in enumerate(('corbelled', 'lintel')):
                x, y = column*(width+6), row*(height+38)
                draw.text((x+10, y+5), directions[row]+' · '+labels[column], font=font, fill='#202831')
                with Image.open(workspace/mode/(view_id+'.png')) as original:
                    board.paste(original, (x, y+32))
        board.save(workspace/'window-comparison.png')
    write_json(workspace/'trial.json', record)
    print(workspace/'trial.json')


def measure_projected_window(workspace, views, refs, region):
    output = 'nbt_models/_workspaces/reference-reviews/'
    width, height = IMAGE_SIZE
    board = Image.new('RGB', (2*width+6, len(views)*(height+38)-6), '#eaedf0')
    draw = ImageDraw.Draw(board)
    font = ImageFont.truetype('C:/Windows/Fonts/msyh.ttc', 19)
    measurements = {}
    for row, camera in enumerate(views):
        name = camera['id']
        request = dict(reference=refs['corbelled'], candidate=refs['lintel'], view=name)
        comparison = compare_detail(workspace, dict(request, regions=[region], output=output+name))
        result = comparison['regions'][0]
        x0, y0, x1, y1 = result['crop']
        assert result['projected_crop'] == result['crop'] and not result['projection_clipped']
        manual = compare_detail(workspace, dict(request, regions=[dict(region, crop=result['crop'])],
                                                 output=output+name+'-manual'))
        for old, new in zip(manual['regions'][0]['relief']['bands'], result['relief']['bands'], strict=True):
            assert old['samples'] == new['samples'] and old['coverage'] == new['frame_coverage']
            if old['delta_blocks'] is not None:
                assert old['delta_blocks'] == new['delta_blocks']
        measurements[name] = dict(report=comparison['report'], sha256=comparison['report_sha256'],
                                  bounds=region['bounds'], crop=result['crop'],
                                  relief=result['relief'], detail_level=result['detail_level'])
        lo, hi = region['bounds']
        for column, candidate in enumerate(('corbelled', 'lintel')):
            frame, _, _ = _capture(workspace, refs[candidate], name)
            visible = frame.visible & np.all((frame.blocks >= lo) & (frame.blocks <= hi), axis=-1)
            yy, xx = np.nonzero(visible)
            assert len(xx) > 0 and x0 <= xx.min() <= xx.max() < x1 and y0 <= yy.min() <= yy.max() < y1
            x, y = column*(width+6), row*(height+38)
            direction = ('东正视', '东向斜视 20°', '东向斜视 35°')[row]
            label = ('托肩窗套', '平梁窗套')[column]
            draw.text((x+10, y+5), f'{direction} · {label}', font=font, fill='#202831')
            with Image.open(workspace/candidate/(name+'.png')) as image:
                board.paste(image, (x, y+32))
            draw.rectangle((x+x0, y+32+y0, x+x1-1, y+32+y1-1), outline='#f3cf78', width=2)
    assert len({tuple(row['crop']) for row in measurements.values()}) == 3
    assert measurements['east']['relief']['bands'][1]['status'] == 'less_relief'
    assert measurements['oblique35']['relief']['bands'][1]['status'] == 'less_relief'
    assert [row['relief']['bands'][2]['status'] for row in measurements.values()] == [
        'less_relief', 'less_relief', 'inconclusive']
    assert measurements['oblique35']['relief']['bands'][2]['coverage_gap'] == 'insufficient_shared_surface'
    # The same real data also exercises clipped coverage through candidate ranking.
    clipped_region = dict(region, id='clipped', bounds=[region['bounds'][0], [31, 15, 14]])
    _, meta, _ = _capture(workspace, refs['lintel'], 'east')
    cohort = review_detail_candidates(workspace, dict(reference=refs['corbelled'], view='east',
        regions=[region, clipped_region], candidates=[dict(id='lintel', render=refs['lintel'],
        source_sha256=meta['source_sha256'], candidate_sha256=meta['source_sha256'],
        shape_sha256=meta['geometry_sha256'], validation=dict(block_states=True, bounds=True),
        output=output+'cohort-east')]))
    scope = cohort['comparison_scope']
    clipped = scope['regions'][1]
    assert clipped['projection_clipped'] is True and clipped['projected_crop'][1] < clipped['crop'][1] == 0
    assert scope['status'] == 'incomplete_common_evidence'
    assert all(action['region'] != 'clipped' for action in cohort['candidates'][0]['suggested_actions'])
    pair = read(Path(cohort['candidates'][0]['report']))
    assert pair['regions'][1]['projected_crop'] == clipped['projected_crop']
    board.save(workspace/'window-comparison.png')
    write_json(workspace/'trial.json', dict(views=measurements, clipped_control=clipped,
               cohort_status=scope['status'], validated_against='matching manual crops and actual block IDs'))
    print(workspace/'trial.json')


def verify_conflict(workspace):
    workspace = workspace.resolve()
    workspace.mkdir(parents=True)
    camera = workspace/'cameras.json'
    common = dict(projection='orthographic', ortho_height=14, up=[0, 1, 0], lighting='day')
    write_json(camera, [dict(common, id='front', eye=[12, 7, -32], target=[12, 7, 7]),
                        dict(common, id='side', eye=[-32, 7, 13.5], target=[5, 7, 13.5])])
    renders = {}
    for name in ('reference', 'candidate'):
        model = Volume((24, 14, 24))
        model.box((6, 3, 7), (17, 10, 7), 'stone_bricks')
        model.box((5, 3, 8), (5, 10, 19), 'stone_bricks')
        if name == 'reference':
            for z in (8, 12, 16):
                model.box((4, 3, z), (4, 10, z+1), 'stone_bricks')
        else:
            for x in (6, 10, 14):
                model.box((x, 3, 6), (x+1, 10, 6), 'stone_bricks')
        source = workspace/f'nbt_models/_workspaces/{name}.snbt'
        source.parent.mkdir(parents=True, exist_ok=True)
        save_snbt(source, model, set())
        renders[name] = render_source(workspace, source, camera, workspace/name, size=IMAGE_SIZE)
    detail_regions = [dict(id='return', crop=[69, 61, 315, 226], bounds=[[4, 3, 6], [17, 10, 19]])]
    rows = {}
    for view in ('front', 'side'):
        comparison = compare_detail(workspace, dict(**renders, view=view, regions=detail_regions,
            output=f'nbt_models/_workspaces/reference-reviews/{view}'))
        rows[view] = dict(report=comparison['report'], relief=comparison['regions'][0]['relief'])
    records = [dict(view=view, usable=True, bands=row['relief']['bands']) for view, row in rows.items()]
    status, votes = view_votes(records, [[1, 2]], 'less_relief', 'more_relief')
    assert status == 'conflicting_views'
    assert votes[0]['votes'] == dict(front='more_relief', side='less_relief')
    write_json(workspace/'trial.json', dict(status=status, votes=votes, views=rows))
    print(workspace/'trial.json')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workspace', type=Path, required=True)
    parser.add_argument('--window-fixture', type=Path)
    parser.add_argument('--oblique', action='store_true')
    parser.add_argument('--projected', action='store_true')
    parser.add_argument('--view-conflict', action='store_true')
    args = parser.parse_args()
    if args.view_conflict:
        verify_conflict(args.workspace)
    elif args.window_fixture:
        verify_window(args.window_fixture.resolve(), args.workspace, oblique=args.oblique, projected=args.projected)
    else:
        verify(args.workspace, projected=args.projected)
