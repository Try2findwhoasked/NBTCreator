"""Generate and publish a parametric eave around a complete L-shaped archive hall."""
import argparse
from pathlib import Path
import runpy
import sys

from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'support'))
from authoring_fixture import box
from detail_fixture import sha, write_json
from nbt_assembly import Volume
from nbt_building.detail_eaves import CARDINAL, PROFILES, eave_footprint
from nbt_building.detail_search import search_details
from nbt_building.detail_windows import compile_window_bay
from nbt_composition.working_model import WorkingModel, value_at

DIVERSITY = runpy.run_path(str(Path(__file__).with_name('detail-engine-diversity.py')))
FACADE = DIVERSITY['FACADE']
SIZE = (38, 20, 32)
OUTLINE = [[6, 6], [31, 6], [31, 17], [19, 17], [19, 27], [6, 27]]
READ = box([0, 0, 0], [37, 19, 31])
EAVE = box([4, 8, 4], [32, 9, 28])
ENTRY = box([14, 2, 6], [16, 5, 6])
VIEWS = [dict(id='overview', role='檐口总体', eye=[48, 24, 44], target=[18, 5, 15], fov=42),
         dict(id='inner', role='院内仰看凹角', eye=[24.5, 3.62, 22.5], target=[18.7, 8.3, 17.6], fov=76),
         dict(id='entry', role='入口与外凸转角', eye=[-10, 13, -14], target=[18, 5, 10], fov=46)]


def fixture(workspace):
    _, _, footprint = eave_footprint(OUTLINE, SIZE)
    model = Volume(SIZE)
    walls = set()
    model.box((4, 1, 4), (32, 1, 28), 'polished_andesite')
    for x, z in footprint:
        model.put((x, 1, z), 'spruce_planks')
        if any((x + dx, z + dz) not in footprint for dx, dz in CARDINAL):
            for y in range(2, 10):
                material = 'polished_andesite' if y == 2 else 'stone_bricks'
                if x % 6 == 0 and z % 5 == 1:
                    material = 'stripped_spruce_log[axis=y]'
                model.put((x, y, z), material)
                walls.add((x, y, z))
    for x in range(14, 17):
        for y in range(2, 6):
            model.put((x, y, 6), 'air')
            walls.remove((x, y, 6))
    for x in (13, 17):
        model.box((x, 2, 5), (x, 6, 5), 'stripped_spruce_log[axis=y]')
    model.box((13, 6, 5), (17, 6, 5), 'stripped_dark_oak_log[axis=x]')

    for face, opening in [('north', [[8,4,6],[11,6,6]]), ('north', [[22,4,6],[26,6,6]]),
                          ('south', [[22,4,16],[26,6,16]]), ('east', [[18,4,19],[18,6,23]]),
                          ('east', [[30,4,10],[30,6,13]]), ('west', [[6,4,14],[6,6,18]])]:
        model.box(*opening, 'glass')
        surround = compile_window_bay(dict(opening=opening, face=face, profile='cornice',
                     frame_material='stripped_spruce_log', head_material='stripped_dark_oak_log',
                     trim_material='spruce_slab', stair_material='spruce_stairs'))
        for pos, value in surround['blocks']:
            model.put(tuple(pos), value)

    # A stepped green hip is common to all alternatives and follows both wings.
    remaining, depth = set(footprint), 0
    while remaining:
        boundary = {(x, z) for x, z in remaining if any((x + dx, z + dz) not in remaining for dx, dz in CARDINAL)}
        y = 10 + depth // 2
        for x, z in boundary:
            for level in range(10, y):
                model.put((x, level, z), 'spruce_planks')
            model.put((x, y, z), 'dark_prismarine' if depth % 2 else 'dark_prismarine_slab[type=bottom]')
        remaining -= boundary
        depth += 1
    model.box((8, 2, 23), (11, 4, 23), 'bookshelf')
    model.box((21, 2, 10), (24, 2, 10), 'stripped_spruce_log[axis=x]')
    model.box((21, 3, 10), (24, 3, 10), 'dark_oak_slab[type=bottom]')
    context = dict(mode='standalone', require_enclosure=False, openings=[], openings_policy='optional',
                   require_routes=True, start=[15.5,2,4.5], targets={
                       'entrance':[15.5,2,8.5], 'archive':[10.5,2,22.5], 'counter':[23.5,2,9.5]})
    working = WorkingModel(workspace, SIZE, context)
    working.model, working.walls = model, walls
    working.open_declared()
    saved = working.save_draft(name_zh='折岸档案廊')
    return WorkingModel.open(workspace, saved['source'], source_sha256=saved['source_sha256'])


def print_comparison(workspace, renders, view):
    font_file = Path('C:/Windows/Fonts/msyh.ttc')
    font = ImageFont.truetype(font_file, 25) if font_file.is_file() else ImageFont.load_default(size=25)
    labels = ('薄滴水', '连续檐板', '双层托檐') if font_file.is_file() else PROFILES
    w, h, gutter = 1008, 672, 6
    board = Image.new('RGB', (3*w+2*gutter, h+52), '#e7eaed')
    draw = ImageDraw.Draw(board)
    for index, profile in enumerate(PROFILES):
        x = index*(w+gutter)
        draw.text((x+22, 9), labels[index], font=font, fill='#202831')
        with Image.open(workspace/renders[profile]['path']/f'{view}.png') as image:
            board.paste(image, (x, 52))
    board.save(workspace/f'{view}-comparison.png')


def run(workspace):
    workspace.mkdir(parents=True)
    working = fixture(workspace)
    trial = FACADE['STUDY']['Trial'](workspace)
    trial.parent_hash = working.source_sha256
    trial.call('create', mode='text_only', task='为内凹院角和外凸转角生成连续檐带')
    trial.call('bind_baseline', run_revision=1, source=str(working.source), source_sha256=working.source_sha256,
               spaces=[dict(id='hall', purpose='档案与取阅', box=READ)], protected_boxes=[ENTRY])
    root = trial.claim('root', '档案馆负责人')
    trial.call('heartbeat', ttl_seconds=600, **root)
    trial.issue(root, dict(id='exterior', write_boxes=[EAVE], read_boxes=[READ]))
    area = trial.claim('exterior', '外部负责人')
    trial.issue(area, dict(id='eave_detail', write_boxes=[EAVE], read_boxes=[READ], expected_views=['overview','inner'],
                           components=[dict(id='eave', intent='檐带绕过内外角，从实际墙段取得背衬', position=[4,9,4])]))
    leaf = trial.claim('eave_detail', '檐口负责人')
    trial.call('heartbeat', ttl_seconds=600, **leaf)
    opened = trial.call('supervision_open', **leaf, tasks=[dict(id='eave', components=['eave'], write_box=EAVE, read_box=READ)])
    actors = {row['participant']: row for row in opened['invitations']}
    node = dict(id='eave', box=[EAVE['lo'], EAVE['hi']], variants=[dict(id=profile, eave_run=dict(
        outline=OUTLINE, y=9, profile=profile, band_material='stripped_dark_oak_wood',
        corner_material='stone_bricks', max_unbacked_span=0))
        for profile in PROFILES])
    search = dict(nodes=[node], hosts={'anchor': [[6, 8, 6], [6, 9, 6]]},
                  contacts=[dict(part='eave', target='anchor', face='any')], selection='diverse', mode='generate')
    limits = dict(max_changed_positions=1200)
    result = trial.call('supervision_detail_search', **leaf, search=search, task_map={'eave': 'eave'}, limits=limits)
    write_json(workspace/'search.json', result)
    candidates = {row['choices']['eave']: row for row in result['candidates']}
    assert set(candidates) == set(PROFILES), result['issues']
    assert all((row['convex_corners'], row['concave_corners']) == (5, 1) for row in result['generated_eaves'])
    camera = workspace/'cameras.json'
    write_json(camera, VIEWS)
    renders = {profile: DIVERSITY['render'](workspace, working, camera, candidate, profile)
               for profile, candidate in candidates.items()}
    assert len({row['camera_sha256'] for row in renders.values()}) == 1
    for view in ('overview', 'inner'):
        print_comparison(workspace, renders, view)

    chosen = candidates['bracketed']
    assert all(row['longest_unbacked'] == 0 for row in chosen['eave_backing'][0]['runs'])
    checkpoint = trial.selected(leaf, actors, chosen)
    manifests = {}
    for side in ('baseline', 'candidate'):
        folder = workspace/'monitored'/side
        FACADE['render_full'](workspace, workspace/checkpoint[side]['source'], folder, camera)
        path = folder/'render_manifest.json'
        manifests[side] = dict(manifest=path.relative_to(workspace).as_posix(), sha256=sha(path))
    evidence = trial.call('supervision_evidence', **leaf, checkpoint_sha256=checkpoint['sha256'], manifests=manifests)
    review = trial.actor(actors['supervisor'], 'supervision_review', checkpoint_sha256=checkpoint['sha256'],
                         evidence_sha256=evidence['sha256'], status='accepted', findings=[],
                         note='技术核对六段墙体的真实接面及内外转角。')
    read = trial.call('context', **leaf)
    pages = [read['page_receipt']] + [trial.call('context', **leaf, page=page)['page_receipt']
                                    for page in range(1, read['pages'])]
    receipt = trial.call('submit', **leaf, read_sha256=read['read_sha256'], page_receipts=pages,
                         patches=chosen['patches'], components=[dict(id='eave', status='complete')],
                         supervision_review_sha256=review['sha256'])
    selected = trial.select(receipt)
    merge = trial.call('plan_merge', **trial.merge_params(root, selected))
    saved = trial.call('save_draft', **trial.merge_params(root, selected), merge_sha256=merge['merge_sha256'],
                       technical_trial='pending_visual_review')
    source = workspace/saved['source']
    final = WorkingModel.open(workspace, source, source_sha256=saved['source_sha256'])
    validation = final.validate()
    assert validation['model_sha256'] == checkpoint['model_sha256'] == chosen['validation']['model_sha256']
    assert final.walls == working.walls and validation['whole_model']['routes']['passed']
    assert all(value_at(final.model, final.walls, pos) == value_at(working.model, working.walls, pos)
               for pos in final.walls)
    replay = dict(search, mode='repair', source=str(source), source_sha256=sha(source),
                nodes=[dict(node,variants=[row for row in node['variants'] if row['id']=='bracketed'])])
    pinned = search_details(workspace, replay, limits=limits)
    assert pinned['status'] == 'no_change_needed' and pinned['candidates'][0]['eave_backing'] == chosen['eave_backing']
    FACADE['render_full'](workspace, source, workspace/'draft', camera)
    write_json(workspace/'trial.json', dict(source=saved['source'], source_sha256=saved['source_sha256'],
        outline=OUTLINE, profiles=result['generated_eaves'], backing=chosen['eave_backing'], patches=len(chosen['patches']),
        walked_routes=len(validation['whole_model']['routes']['targets']), final_search=pinned['status'],
        preserved_walls=True, renders=renders, runtime_verified=False))
    print(workspace/'trial.json')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    run(parser.parse_args().output.resolve())
