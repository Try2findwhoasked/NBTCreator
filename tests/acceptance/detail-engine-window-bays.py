"""Generate multi-width exterior window surrounds through the scoped authoring API."""
import argparse
from itertools import product
from pathlib import Path
import runpy
import sys

from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'support'))
from detail_fixture import render_source, sha, write_json
from nbt_building.detail_search import search_details
from nbt_composition.working_model import WorkingModel, value_at
from nbt_model import state

DIVERSITY = runpy.run_path(str(Path(__file__).with_name('detail-engine-diversity.py')))
FACADE = DIVERSITY['FACADE']
PROFILES = ('lintel', 'cornice', 'corbelled')
VIEWS = [dict(id='overview', role='东南斜视全景', eye=[52, 21, -25], target=[17, 6, 13], fov=39),
         dict(id='wide', role='东侧六格宽窗', eye=[44, 8, 4], target=[29.5, 5.8, 11], fov=61),
         dict(id='corner', role='檐下与窗台托件', eye=[35, 3.6, .5], target=[30.5, 6.5, 12], fov=67)]


def fixture(workspace):
    working, _, _, _ = FACADE['design'](workspace)
    working, roof = DIVERSITY['common_roof'](workspace, working)
    static = {pos: value for pos, value in FACADE['eave'](True).items() if pos[1] == 10}
    static.update(DIVERSITY['stone_portal']())
    wide_glass = [(29, y, z) for y in range(4, 8) for z in range(8, 11)]
    edits = [dict(pos=list(pos), before=value_at(working.model, working.walls, pos), after=[state(value), False])
             for pos, value in sorted(static.items())]
    for pos in wide_glass:
        before = value_at(working.model, working.walls, pos)
        assert before[1]
        edits.append(dict(pos=list(pos), before=before, after=['minecraft:glass', True]))
    working.patch(edits)
    saved = working.save_draft()
    working = WorkingModel.open(workspace, saved['source'], source_sha256=saved['source_sha256'])
    nodes, hosts, contacts, glazing = [], {}, [], set()
    bounds = FACADE['bounds']
    for side, (world, inward, _, openings) in FACADE['SIDES'].items():
        for index, (lo, hi) in enumerate(openings, 1):
            left, right = (8, 13) if (side, index) == ('east', 1) else (lo+1, hi-1)
            window = bounds((world(left, 4, 0), world(right, 7, 0)))
            name = f'{side}_window_{index}'
            box = bounds((world(left-1, 2, 1), world(right+1, 9, 2)))
            choices = [dict(id=key, window_bay=dict(opening=window, face=side, profile=key,
                       frame_material='polished_andesite', head_material='stone_bricks')) for key in PROFILES]
            nodes.append(dict(id=name, box=box, variants=choices, intent='保留玻璃，按开口实际宽度生成外窗套'))
            hosts[name+'_wall'] = bounds((world(left-1, 2, 0), world(right+1, 9, 0)))
            contacts.append(dict(part=name, target=name+'_wall', face=inward))
            glazing.update(product(*(range(a, b+1) for a,b in zip(*window))))
    assert all(value_at(working.model, working.walls, pos) == ['minecraft:glass', True] for pos in glazing)
    return working, nodes, hosts, contacts, glazing, roof


def compare(workspace, renders):
    font_file = Path('C:/Windows/Fonts/msyh.ttc')
    font = ImageFont.truetype(font_file, 25) if font_file.is_file() else ImageFont.load_default(size=25)
    labels = dict(zip(PROFILES, ('平梁窗套', '出檐窗套', '托肩窗套'))) if font_file.is_file() else dict(zip(PROFILES, PROFILES))
    for view in ('overview', 'wide'):
        w, h, gutter = 1008, 672, 6
        board = Image.new('RGB', (3*w+2*gutter, h+52), '#e7eaed')
        draw = ImageDraw.Draw(board)
        for index, profile in enumerate(PROFILES):
            x = index*(w+gutter)
            draw.text((x+22, 9), labels[profile], font=font, fill='#202831')
            with Image.open(workspace/renders[profile]['path']/f'{view}.png') as image:
                board.paste(image, (x, 52))
        board.save(workspace/f'{view}-comparison.png')


def run(workspace):
    workspace.mkdir(parents=True)
    working, nodes, hosts, contacts, glazing, roof = fixture(workspace)
    trial = FACADE['STUDY']['Trial'](workspace)
    root, leaf, actors = FACADE['setup_supervision'](trial, working, nodes)
    ids = [node['id'] for node in nodes]
    search = dict(nodes=[{key: row[key] for key in ('id', 'box', 'variants')} for row in nodes], hosts=hosts,
                  contacts=contacts, match_variants=[ids], selection='diverse', mode='generate')
    task_map = dict(zip(ids, ids))
    limits = dict(states=64, candidates=3, max_changed_positions=960, timeout_ms=30000)
    result = trial.call('supervision_detail_search', **leaf, search=search, task_map=task_map, limits=limits)
    write_json(workspace/'search.json', result)
    candidates = {row['choices'][ids[0]]: row for row in result['candidates']}
    assert set(candidates) == set(PROFILES), result['issues']
    assert len(result['generated_windows']) == 24
    assert {tuple(row['size_uv']) for row in result['generated_windows']} == {(3, 4), (4, 4), (6, 4)}
    assert {row['face'] for row in result['generated_windows']} == {'north', 'south', 'west', 'east'}
    assert all(not ({tuple(row['pos']) for row in candidate['patches']} & glazing) for candidate in candidates.values())
    camera = workspace/'cameras.json'
    write_json(camera, VIEWS)
    renders = {profile: DIVERSITY['render'](workspace, working, camera, candidate, profile)
               for profile, candidate in candidates.items()}
    assert len({row['camera_sha256'] for row in renders.values()}) == 1
    compare(workspace, renders)

    chosen = candidates['corbelled']
    checkpoint = trial.selected(leaf, actors, chosen)
    detail = workspace/'monitored-cameras.json'
    write_json(detail, FACADE['DETAIL_VIEWS'])
    manifests = {side: render_source(workspace, workspace/checkpoint[side]['source'], detail,
                workspace/'monitored'/side, size=FACADE['IMAGE_SIZE']) for side in ('baseline', 'candidate')}
    evidence = trial.call('supervision_evidence', **leaf, checkpoint_sha256=checkpoint['sha256'], manifests=manifests)
    review = trial.actor(actors['supervisor'], 'supervision_review', checkpoint_sha256=checkpoint['sha256'],
                         evidence_sha256=evidence['sha256'], status='accepted', findings=[],
                         note='技术试验核对八个开口、四个朝向和窗台支撑，整模路线在检查点复验。')
    read = trial.call('context', **leaf)
    pages = [read['page_receipt']] + [trial.call('context', **leaf, page=page)['page_receipt']
                                    for page in range(1, read['pages'])]
    candidate = trial.call('submit', **leaf, read_sha256=read['read_sha256'], page_receipts=pages,
                           patches=chosen['patches'], components=[dict(id=key, status='complete') for key in ids],
                           supervision_review_sha256=review['sha256'])
    selected = trial.select(candidate)
    merge = trial.call('plan_merge', **trial.merge_params(root, selected))
    draft = trial.call('save_draft', **trial.merge_params(root, selected), merge_sha256=merge['merge_sha256'],
                       technical_trial='pending_visual_review')
    source = workspace/draft['source']
    final = WorkingModel.open(workspace, source, source_sha256=draft['source_sha256'])
    validation = final.validate()
    assert validation['model_sha256'] == chosen['validation']['model_sha256'] == checkpoint['model_sha256']
    assert final.walls == working.walls and validation['whole_model']['routes']['passed']
    assert all(value_at(final.model, final.walls, pos) == value_at(working.model, working.walls, pos) for pos in glazing)
    replay = dict(search, mode='repair', source=str(source), source_sha256=sha(source),
                  nodes=[dict(node, variants=[row for row in node['variants'] if row['id'] == 'corbelled'])
                         for node in search['nodes']])
    pinned = search_details(workspace, replay, limits=limits)
    assert pinned['status'] == 'no_change_needed'
    FACADE['render_full'](workspace, source, workspace/'draft', camera)
    write_json(workspace/'trial.json', dict(windows=len(ids), generated_variants=len(result['generated_windows']),
               opening_sizes=sorted({tuple(row['size_uv']) for row in result['generated_windows']}),
               protected_glass=len(glazing), preserved_wall_membership=True, selected_profile='corbelled',
               patches=len(chosen['patches']), final_search=pinned['status'], source=draft['source'],
               source_sha256=draft['source_sha256'], common_roof=roof, renders=renders, runtime_verified=False))
    print(workspace/'trial.json')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    run(parser.parse_args().output.resolve())
