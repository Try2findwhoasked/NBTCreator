"""Compare distinct facade selections under the same three-preview budget."""
import argparse
from copy import copy
from itertools import combinations
from pathlib import Path
import json
import runpy
import sys
from time import monotonic

from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'support'))
from authoring_fixture import box
from detail_fixture import sha, write_json
from nbt_agent.authoring_supervision import _scoped_source
from nbt_assembly import Volume
from nbt_building.detail_search import _half_cells
from nbt_building.detail_selection import diverse_cohort, shape_distance
from nbt_collision import collision_cells
from nbt_composition.working_model import WorkingModel, value_at
from nbt_tools import modelling_plan

FACADE = runpy.run_path(str(Path(__file__).with_name('detail-engine-facade.py')))
GROUP_LABELS = dict(flat='平直', layered='木构分层', masonry='石套', shallow='浅托檐', arch='石肩拱')
VIEWS = [row for row in FACADE['VIEWS'] if row['id'] in ('threshold', 'overview', 'corner')]


def read(path):
    return json.loads(path.read_text(encoding='utf8'))


def masonry_window(world, inward, axis, start, end):
    rows = FACADE['window'](world, inward, axis, start, end, False)
    for u in range(start, end + 1):
        rows[world(u, 3, 1)] = 'stone_brick_slab[type=bottom]'
        rows[world(u, 3, 2)] = 'stone_brick_slab[type=bottom]'
        rows[world(u, 8, 1)] = 'stone_bricks'
        rows[world(u, 8, 2)] = 'stone_brick_slab[type=top]'
    for u in (start, end):
        for y in range(4, 8):
            rows[world(u, y, 1)] = 'polished_andesite'
        rows[world(u, 7, 2)] = f'stone_brick_stairs[facing={inward},half=top]'
        rows[world(u, 2, 2)] = f'polished_andesite_stairs[facing={inward},half=top]'
    for u in (start+1, end-1):
        rows[world(u, 7, 1)] = f'stone_brick_stairs[facing={inward},half=top]'
    return rows


def stone_portal():
    rows = FACADE['portal'](False)
    for x in (14, 19):
        for y in range(2, 7):
            rows[x, y, 3] = 'chiseled_stone_bricks' if y in (2, 6) else 'stone_bricks'
    for x, face in ((15, 'west'), (18, 'east')):
        rows[x, 6, 3] = f'stone_brick_stairs[facing={face},half=top]'
    for x in range(14, 20):
        rows[x, 7, 3] = 'stone_bricks'
        rows[x, 7, 4] = 'stone_bricks'
        rows[x, 8, 3] = 'stone_brick_slab[type=bottom]'
    return rows


def shallow_eave():
    rows = {pos: value for pos, value in FACADE['eave'](True).items()
            if value != 'spruce_slab[type=top]'}
    for side, (world, _, _, _) in FACADE['SIDES'].items():
        low, high = (5, 28) if side in ('north', 'south') else (6, 22)
        for u in range(low, high + 1):
            rows.setdefault(world(u, 9, 1), 'dark_oak_slab[type=top]')
    return rows


def expand(nodes):
    windows = []
    extra = {'portal': ('arch', stone_portal()), 'eave': ('shallow', shallow_eave())}
    for side, (world, inward, axis, openings) in FACADE['SIDES'].items():
        for index, (lo, hi) in enumerate(openings, 1):
            name = f'{side}_window_{index}'
            windows.append(name)
            extra[name] = 'masonry', masonry_window(world, inward, axis, lo, hi)
    for node in nodes:
        name = node['id']
        variant, blocks = extra[name]
        node['variants'].append(dict(id=variant, blocks=[[list(pos), value] for pos, value in sorted(blocks.items())]))
        node['box'] = FACADE['bounds']([row[0] for option in node['variants'] for row in option['blocks']])
    return windows


def common_roof(workspace, working):
    op = dict(kind='auto_roof', roof='gable', ridge_axis='z', lo=[3, 11, 3], hi=[30, 18, 25],
              rise=6.5, finish='half_steps', state='dark_prismarine', slab_state='dark_prismarine_slab',
              stair_state='dark_prismarine_stairs', verge_materials=dict(state='dark_oak_planks',
                  slab_state='dark_oak_slab', stair_state='dark_oak_stairs'))
    edits, report = modelling_plan(Volume(working.model.size), op)
    planned = {pos: 'minecraft:air' for pos, value in working.model.blocks.items()
               if pos[1] >= 11 and value == 'minecraft:dark_prismarine' and pos not in working.walls}
    for pos, value in edits:
        if pos in working.walls:
            assert set(collision_cells(value)[0]) <= set(collision_cells(working.model.get(pos))[0])
            continue
        assert working.model.get(pos) in ('minecraft:air', 'minecraft:dark_prismarine', 'minecraft:spruce_planks')
        planned[pos] = value
    changes = []
    for pos, value in sorted(planned.items()):
        before = value_at(working.model, working.walls, pos)
        if before != [value, False]:
            changes.append(dict(pos=list(pos), before=before, after=[value, False]))
    walls = set(working.walls)
    working.patch(changes)
    assert working.walls == walls and working.validate()['whole_model']['passed']
    saved = working.save_draft()
    updated = WorkingModel.open(workspace, saved['source'], source_sha256=saved['source_sha256'])
    return updated, report['profile']


def candidate_shapes(working, nodes, candidates):
    shapes = []
    for candidate in candidates:
        model = copy(working)
        model.patch(candidate['patches'])
        assert model.validate()['model_sha256'] == candidate['validation']['model_sha256']
        sections = {}
        for node in nodes:
            key = node['id']
            blocks = next(row['blocks'] for row in node['variants'] if row['id'] == candidate['choices'][key])
            voxels = {tuple(pos): [model.model.get(tuple(pos)), False] for pos, _ in blocks}
            sections[key] = _half_cells(voxels, key)
        shapes.append(sections)
    return shapes


def measure(windows, candidates, shapes, groups):
    return dict(minimum_shape_distance=round(min(shape_distance(a, b, groups) for a, b in combinations(shapes, 2)), 6),
                windows=len({row['choices'][windows[0]] for row in candidates}),
                eaves=len({row['choices']['eave'] for row in candidates}),
                portals=len({row['choices']['portal'] for row in candidates}))


def render(workspace, working, camera, row, title):
    model = copy(working)
    model.patch(row['patches'])
    limits = box([0, 0, 0], [length-1 for length in model.model.size])
    bound = _scoped_source(workspace, workspace/'nbt_models/_workspaces/diversity', model.model, model.walls, [limits])
    path = workspace/title
    FACADE['render_full'](workspace, workspace/bound['source'], path, camera)
    manifest = read(path/'render_manifest.json')
    assert manifest['source_sha256'] == bound['source_sha256']
    assert all(sha(path/item['image']) == item['sha256'] for item in manifest['images'])
    return dict(path=title, source=bound['source'], source_sha256=bound['source_sha256'],
                camera_sha256=manifest['cameras_sha256'], choices=row['choices'])


def comparison(workspace, records, view, window, labels=None, choice_labels=None):
    boards = [(arm, row) for arm, rows in records.items() for row in rows]
    font_path = Path('C:/Windows/Fonts/msyh.ttc')
    chinese = font_path.is_file()
    font = ImageFont.truetype(font_path, 26) if chinese else ImageFont.load_default(size=26)
    w, h, header, gutter = 1008, 672, 52, 6
    board = Image.new('RGB', (w*3 + gutter*2, 2*(header+h) + gutter), '#ebedf0')
    labels = labels or {'ranked': '原排序', 'diverse': '几何多样选图'}
    choice_labels = GROUP_LABELS | (choice_labels or {})
    for index, (arm, row) in enumerate(boards):
        x, y = index % 3 * (w+gutter), index // 3 * (header+h+gutter)
        choices = [row['choices'][key] for key in (window, 'eave', 'portal')]
        name = labels[arm] if chinese else arm
        captions = [choice_labels[key] for key in choices] if chinese else choices
        ImageDraw.Draw(board).text((x+18, y+10), f'{name} {index%3+1}  ·  ' + ' / '.join(captions), fill='#202831', font=font)
        with Image.open(workspace/row['path']/f'{view}.png') as image:
            assert image.size == (w, h)
            board.paste(image, (x, y+header))
    board.save(workspace/f'{view}-comparison.png')


def facade_case(workspace):
    working, nodes, hosts, contacts = FACADE['design'](workspace)
    working, roof = common_roof(workspace, working)
    nodes = [row for row in nodes if not row['id'].endswith('_verge')]
    contacts = [row for row in contacts if not row['part'].endswith('_verge')]
    hosts = {key: bounds for key, bounds in hosts.items() if not key.endswith('_verge_roof')}
    windows = expand(nodes)
    search = dict(nodes=[{key: row[key] for key in ('id', 'box', 'variants')} for row in nodes], hosts=hosts,
                  contacts=contacts, mode='generate', match_variants=[windows])
    return working, nodes, search, roof


def run(workspace):
    workspace.mkdir(parents=True)
    working, nodes, search, roof = facade_case(workspace)
    windows, = search['match_variants']
    groups = [windows] + [(row['id'],) for row in nodes if row['id'] not in windows]
    trial = FACADE['STUDY']['Trial'](workspace)
    _, leaf, _ = FACADE['setup_supervision'](trial, working, nodes)
    task_map = {row['id']: row['id'] for row in nodes}
    limits = dict(states=180, candidates=3, max_changed_positions=960, timeout_ms=45000)
    baseline = trial.call('supervision_status', **leaf)
    results, data = {}, {}
    for arm in ('ranked', 'diverse'):
        started = monotonic()
        result = trial.call('supervision_detail_search', **leaf, search=dict(search, selection=arm),
                            task_map=task_map, limits=limits)
        elapsed = monotonic() - started
        assert len(result['candidates']) == 3, result['issues']
        assert not result['proposal_created'] and not result['approval_created']
        results[arm] = result['candidates']
        shapes = candidate_shapes(working, nodes, result['candidates'])
        data[arm] = dict(search=result['search'], **measure(windows, result['candidates'], shapes, groups),
                         elapsed_seconds=round(elapsed, 3))
        write_json(workspace/f'{arm}-search.json', result)
    pool_size = result['selection']['examined_legal_candidates']
    control = trial.call('supervision_detail_search', **leaf, search=search, task_map=task_map,
                         limits=dict(limits, candidates=pool_size))
    assert len(control['candidates']) == pool_size
    control_shapes = candidate_shapes(working, nodes, control['candidates'])
    sampled, _ = diverse_cohort(control['candidates'], control_shapes, groups, limits['candidates'])
    same_pool = dict(search=control['search'], examined_legal_candidates=pool_size,
                     **measure(windows, sampled, candidate_shapes(working, nodes, sampled), groups))
    assert trial.call('supervision_status', **leaf) == baseline
    assert data['diverse']['windows'] > data['ranked']['windows']
    assert data['diverse']['eaves'] > data['ranked']['eaves']
    assert data['diverse']['minimum_shape_distance'] > data['ranked']['minimum_shape_distance']
    assert all(row['search']['visited'] <= limits['states'] for row in data.values())
    camera = workspace/'cameras.json'
    write_json(camera, VIEWS)
    renders = {arm: [render(workspace, working, camera, row, f'{arm}-{index+1}')
                    for index, row in enumerate(rows)] for arm, rows in results.items()}
    assert len({row['camera_sha256'] for rows in renders.values() for row in rows}) == 1
    for view in ('threshold', 'overview'):
        comparison(workspace, renders, view, windows[0])
    write_json(workspace/'trial.json', dict(limits=limits, results=data, renders=renders, common_roof=roof,
                                         same_legal_pool_control=same_pool,
                                         meaning='geometry_and_visual_comparison', human_preference='pending'))
    print(f'{workspace / "trial.json"}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    run(parser.parse_args().output.resolve())
