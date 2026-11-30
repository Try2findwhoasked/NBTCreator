"""Verify operating faces while furnishing a complete reading hall through supervision."""
import argparse
import json
from pathlib import Path
import runpy
import sys

from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'support'))
from authoring_fixture import box
from detail_fixture import sha, write_json
from detail_search_fixture import FULL_VIEWS, NAME, SIZE, base, context
from nbt_building.detail_search import search_details
from nbt_composition.working_model import WorkingModel, value_at

STUDY = runpy.run_path(str(Path(__file__).with_name('detail-engine-study.py')))
RENDER = runpy.run_path(str(Path(__file__).with_name('detail-engine-facade.py')))['render_full']
USE_ROOM = [[4, 1, 0], [29, 10, 23]]
VISIBLE_ROOM = [[0, 0, 0], [33, 18, 28]]
VIEWS = FULL_VIEWS[:2] + [
    dict(id='visitor', eye=[19.5, 3.62, 10.5], target=[24.5, 3.5, 15.2], fov=74, role='访客柜台'),
    dict(id='staff', eye=[25.5, 3.62, 18.5], target=[25, 3.5, 13], fov=80, role='员工工作区'),
    dict(id='shelves', eye=[9.5, 3.62, 8.5], target=[9.5, 3.8, 20.5], fov=74, role='阅览桌和书墙'),
]


def desk():
    rows = {}
    for x in range(22, 27):
        if x in (22, 26):
            base = 'stripped_dark_oak_log[axis=y]'
        elif x == 24:
            base = 'bookshelf'
        else:
            base = 'spruce_stairs[facing=south,half=bottom]'
        rows[x, 2, 13] = base
        rows[x, 3, 13] = 'dark_oak_slab[type=bottom]'
    for z in range(14, 17):
        rows[26, 2, z] = 'stripped_spruce_log[axis=z]'
        rows[26, 3, z] = 'dark_oak_slab[type=bottom]'
    return rows


def shelves(low=False):
    rows = {}
    for x in range(6, 15):
        post = x in (6, 10, 14)
        rows[x, 2, 22] = 'stripped_dark_oak_log[axis=y]' if post else 'bookshelf'
        if low and not post:
            continue
        top = 5 if post or x >= 11 else 4
        for y in range(3, top):
            rows[x, y, 22] = 'stripped_dark_oak_log[axis=y]' if post else 'bookshelf'
        rows[x, top, 22] = 'spruce_slab[type=bottom]'
    return rows


def reading_tables():
    rows = {}
    for z in (12, 17):
        for x in range(11, 14):
            side = x in (11, 13)
            if side:
                rows[x, 2, z] = 'stripped_dark_oak_log[axis=y]'
            rows[x, 3, z] = 'dark_oak_slab[type=bottom]' if side else 'spruce_slab[type=bottom]'
            rows[x, 2, z+2] = 'spruce_stairs[facing=south]'
    return rows


def benches():
    return {(5, 2, z): 'spruce_stairs[facing=west,half=bottom]' for z in (11, 12, 13, 17, 18, 19)}


def staff_storage():
    rows = {}
    for z in range(10, 19):
        rows[28, 2, z] = 'bookshelf' if z in (11, 13, 14, 17) else 'stripped_spruce_log[axis=y]'
        rows[28, 3, z] = 'spruce_slab[type=bottom]'
    return rows


def node(working, key, bounds, variants):
    replace = [list(pos) for pos in sorted(working.model.blocks)
               if all(lo <= value <= hi for value, lo, hi in zip(pos, *bounds))]
    assert not any(tuple(pos) in working.walls for pos in replace)
    return dict(id=key, box=bounds, replace=replace, variants=[
        dict(id=name, blocks=[[list(pos), value] for pos, value in sorted(entries.items())])
        for name, entries in variants.items()])


def requests(working, *, parametric=False, generated_reading=False, generated_books=False):
    counter = desk()
    blocked = counter | {(24, 2, 14): 'oak_planks'}
    nodes = [node(working, 'counter', [[22, 2, 13], [26, 3, 16]], dict(open=counter, blocked=blocked)),
             node(working, 'shelves', [[6, 2, 21], [14, 5, 22]], dict(low=shelves(True), stepped=shelves())),
             node(working, 'tables', [[11, 2, 12], [13, 3, 19]], dict(open=reading_tables())),
             node(working, 'benches', [[5, 2, 11], [5, 2, 19]], dict(window_side=benches())),
             node(working, 'storage', [[28, 2, 10], [28, 3, 18]], dict(low=staff_storage()))]
    if generated_reading:
        rows = []
        for key, z in (('table_near', 12), ('table_far', 17)):
            row = node(working, key, [[11, 2, z], [13, 3, z+2]], {})
            row['variants'] = [dict(id='trestle', reading_bay=dict(start=[11, 2, z],
                                    end=[13, 2, z], seat_side='south'))]
            rows.append(row)
        nodes[2:3] = rows
    if generated_books:
        recipe = dict(start=[5,2,22], end=[14,2,22], face='north', post_projection=1, projected_posts='outer')
        bays = [dict(width=1, tiers=3), dict(width=4, tiers=0), dict(width=1, tiers=3)]
        tall = [dict(row, tiers=3) for row in bays]
        books = node(working, 'shelves', [[5,2,21],[14,6,22]], {})
        books['variants'] = [dict(id='framed', book_wall=dict(recipe, bays=bays)),
                             dict(id='tall', book_wall=dict(recipe, bays=tall))]
        nodes[1] = books
    floor = {row['id'] + '_floor': [[row['box'][0][0], 1, row['box'][0][2]],
                                   [row['box'][1][0], 1, row['box'][1][2]]] for row in nodes}
    contacts = [dict(part=row['id'], target=row['id'] + '_floor', face='down') for row in nodes]
    counter_face = [[22, 3, 13], [26, 3, 13]]
    stops = [dict(id='visitor', part='counter', box=counter_face, face='north', feet=[24.5, 2, 12.5],
                  height=1.25, max_distance=1),
             dict(id='staff', part='counter', box=counter_face, face='south', feet=[24.5, 2, 14.5],
                  start=[27.5, 2, 17.5], route_box=[[22, 1, 13], [29, 7, 20]], height=1.25, max_distance=1),
             dict(id='reader', part='tables', box=[[11, 3, 12], [13, 3, 12]], face='south',
                  feet=[12.5, 2, 13.5], height=1.25, max_distance=1),
             dict(id='shelf', part='shelves', box=[[7, 3, 22], [9, 3, 22]], face='north',
                  feet=[8.5, 2, 21.5], height=1.25, max_distance=1)]
    if parametric:
        nodes[0]['variants'][0] = dict(id='open', counter_run=dict(start=[22, 2, 13], end=[26, 2, 13],
                                     return_length=3, visitor_face='north', low_span=[1, 1]))
        stops.append(dict(id='visitor_low', part='counter', box=[[23, 2, 13], [23, 2, 13]],
                          face='north', feet=[23.5, 2, 12.5], height=.75, max_distance=1))
        stops.append(dict(id='return_storage', part='counter', box=[[26, 2, 14], [26, 2, 14]], face='west',
                          feet=[25.5, 2, 14.5], start=[27.5, 2, 17.5], height=.75, max_distance=1))
    if generated_reading:
        stops = [row for row in stops if row['id'] != 'reader']
        for suffix, z in (('near', 12), ('far', 17)):
            feet = [12.5, 2, z+1.5]
            stops.extend([
                dict(id='reader_'+suffix, part='table_'+suffix, box=[[12, 3, z], [12, 3, z]],
                     face='south', feet=feet, height=1.25, max_distance=1),
                dict(id='seat_'+suffix, part='table_'+suffix, box=[[12, 2, z+2], [12, 2, z+2]],
                     face='north', feet=feet, height=.25, max_distance=1),
            ])
    if generated_books:
        stops = [row for row in stops if row['id'] != 'shelf']
        for key, x in (('shelf_west', 6), ('shelf_east', 13)):
            stops.append(dict(id=key, part='shelves', box=[[x,3,22],[x,3,22]], face='north',
                              feet=[x+.5,2,21.5], height=1.25, max_distance=1))
    return dict(nodes=nodes, hosts=floor, contacts=contacts,
                use_stops=[dict(row, route_box=row.get('route_box', USE_ROOM)) for row in stops])


def setup(trial, working, nodes):
    trial.parent_hash = working.source_sha256
    trial.call('create', mode='text_only', task='从入口借还、员工分拣、到桌前阅览和取书')
    read = box(*VISIBLE_ROOM)
    trial.call('bind_baseline', run_revision=1, source=str(working.source), source_sha256=working.source_sha256,
               spaces=[dict(id='main_hall', purpose='借还和阅览', box=box(*USE_ROOM))],
               protected_boxes=[box((15, 2, 5), (18, 5, 5))])
    root = trial.claim('root', '建筑负责人')
    trial.call('heartbeat', ttl_seconds=600, **root)
    trial.issue(root, dict(id='hall', write_boxes=[read], read_boxes=[read]))
    area = trial.claim('hall', '室内负责人')
    components = [dict(id=row['id'], intent='用真实操作面复验', position=row['box'][0]) for row in nodes]
    trial.issue(area, dict(id='furniture', write_boxes=[box(*row['box']) for row in nodes], read_boxes=[read],
                           components=components, expected_views=['visitor', 'staff', 'shelves']))
    leaf = trial.claim('furniture', '家具负责人')
    trial.call('heartbeat', ttl_seconds=600, **leaf)
    opened = trial.call('supervision_open', **leaf, tasks=[dict(id=row['id'], components=[row['id']],
                        write_box=box(*row['box']), read_box=box(*row['box'])) for row in nodes])
    return root, leaf, {row['participant']: row for row in opened['invitations']}


def compare(workspace, view):
    with Image.open(workspace/'before'/f'{view}.png') as before, Image.open(workspace/'after'/f'{view}.png') as after:
        w, h = before.size
        assert before.size == after.size
        board = Image.new('RGB', (2*w+6, h+52), '#e7eaed')
        draw = ImageDraw.Draw(board)
        chinese_font = Path('C:/Windows/Fonts/msyh.ttc')
        font = ImageFont.truetype(chinese_font, 24) if chinese_font.is_file() else ImageFont.load_default(size=24)
        left, right = ('初稿', '通过操作面与通路筛选') if chinese_font.is_file() else ('Baseline', 'Checked candidate')
        draw.text((24, 10), left, fill='#202831', font=font)
        draw.text((w+30, 10), right, fill='#202831', font=font)
        board.paste(before, (0, 52))
        board.paste(after, (w+6, 52))
        board.save(workspace/f'{view}-comparison.png')


def run(workspace, *, parametric=False, generated_reading=False, generated_books=False):
    workspace.mkdir(parents=True)
    working = WorkingModel(workspace, SIZE, context())
    working.model, working.walls = base(True)
    if generated_books:
        working.model.box((8, 4, 23), (11, 7, 23), 'glass')
    for x, z in ((5, 10), (5, 20), (28, 9), (28, 19)):
        working.model.put((x, 2, z), 'chiseled_stone_bricks')
        working.model.put((x, 3, z), 'lantern')
    working.open_declared()
    saved = working.save_draft(name_zh=NAME)
    source = Path(saved['source'])
    working = WorkingModel.open(workspace, source, source_sha256=sha(source))
    search = requests(working, parametric=parametric, generated_reading=generated_reading, generated_books=generated_books)
    ids = [row['id'] for row in search['nodes']]
    trial = STUDY['Trial'](workspace)
    root, leaf, actors = setup(trial, working, search['nodes'])
    task_map = dict(zip(ids, ids))
    physical = trial.call('supervision_detail_search', **leaf, search=dict(search, use_stops=[]), task_map=task_map)
    guided = trial.call('supervision_detail_search', **leaf, search=search, task_map=task_map)
    assert len(physical['candidates']) == (2 if generated_books else 4) and guided['status'] == 'candidates_ready', guided['issues']
    chosen, = guided['candidates']
    expected = dict(counter='open', shelves='framed' if generated_books else 'stepped', benches='window_side', storage='low')
    expected.update(dict(table_near='trestle', table_far='trestle') if generated_reading else dict(tables='open'))
    assert chosen['choices'] == expected
    assert all(row['route_reachable'] for row in chosen['use_stops'])
    assert len(chosen['use_stops']) == (6 if parametric else 4) + (3 if generated_reading else 0) + int(generated_books)
    if generated_reading:
        assert all((row['footwell_cells'], row['passage_cells']) == (1, 6) for row in chosen['reading_clearance'])
    assert {row['stop'] for row in guided['issues'] if row['code'] == 'USE_FACE_FAILED'} == (
        {'staff'} if generated_books else {'staff', 'shelf'})
    if generated_books:
        assert any(row['code'] == 'BOOK_WALL_GLAZING_BLOCKED' for row in physical['issues'])
        assert chosen['book_wall_glazing'][0]['glazing_cells'] > 0
    write_json(workspace/'guided-search.json', guided)

    checkpoint = trial.selected(leaf, actors, chosen)
    camera = workspace/'cameras.json'
    write_json(camera, VIEWS)
    manifests = {}
    for side in ('baseline', 'candidate'):
        folder = workspace/'monitored'/side
        RENDER(workspace, workspace/checkpoint[side]['source'], folder, camera)
        path = folder/'render_manifest.json'
        manifests[side] = dict(manifest=path.relative_to(workspace).as_posix(), sha256=sha(path))
    evidence = trial.call('supervision_evidence', **leaf, checkpoint_sha256=checkpoint['sha256'], manifests=manifests)
    review = trial.actor(actors['supervisor'], 'supervision_review', checkpoint_sha256=checkpoint['sha256'],
                         evidence_sha256=evidence['sha256'], status='accepted', findings=[],
                         note='技术复验通过。声明的柜台、阅览和书架操作位可达并能触及实际表面。')
    read = trial.call('context', **leaf)
    pages = [read['page_receipt']] + [trial.call('context', **leaf, page=page)['page_receipt']
                                    for page in range(1, read['pages'])]
    response = trial.call('submit', **leaf, patches=chosen['patches'],
                         read_sha256=read['read_sha256'], page_receipts=pages,
                         components=[dict(id=key, status='complete') for key in ids], supervision_review_sha256=review['sha256'])
    selected = trial.select(response)
    merge = trial.call('plan_merge', **trial.merge_params(root, selected))
    draft = trial.call('save_draft', **trial.merge_params(root, selected), merge_sha256=merge['merge_sha256'],
                       technical_trial='pending_visual_review')
    final_source = workspace / draft['source']
    final = WorkingModel.open(workspace, final_source, source_sha256=draft['source_sha256'])
    assert final.validate()['model_sha256'] == chosen['validation']['model_sha256'] == checkpoint['model_sha256']
    assert final.walls == working.walls
    edited = {tuple(row['pos']) for row in chosen['patches']}
    assert all(value_at(final.model, final.walls, p) == value_at(working.model, working.walls, p)
               for p in (working.model.blocks.keys() | final.model.blocks.keys()) - edited)
    fixed_nodes = [dict(row, variants=[entry for entry in row['variants'] if entry['id'] == chosen['choices'][row['id']]])
                   for row in search['nodes']]
    pinned = search_details(workspace, dict(search, nodes=fixed_nodes, source=str(final_source),
                            source_sha256=sha(final_source), mode='repair', read_boxes=[VISIBLE_ROOM]))
    assert pinned['status'] == 'no_change_needed' and pinned['candidates'][0]['use_stops'] == chosen['use_stops']
    RENDER(workspace, source, workspace/'before', camera)
    RENDER(workspace, final_source, workspace/'after', camera)
    before, after = [json.loads((workspace/side/'render_manifest.json').read_text(encoding='utf8'))
                     for side in ('before', 'after')]
    assert before['source_sha256'] == sha(source) and after['source_sha256'] == sha(final_source)
    assert before['cameras_sha256'] == after['cameras_sha256']
    for view in ('visitor', 'staff', 'shelves'):
        compare(workspace, view)
    write_json(workspace/'trial.json', dict(source=draft['source'], source_sha256=draft['source_sha256'],
               physical_candidates=len(physical['candidates']), qualified_candidates=len(guided['candidates']),
               visits=guided['search']['visited'], use_stops=chosen['use_stops'], changes=len(edited),
               review=review['sha256'], final_search=pinned['status'], approvals_created=False, runtime_verified=False,
               generated_counters=guided.get('generated_counters', []),
               generated_reading_bays=guided.get('generated_reading_bays', []),
               reading_clearance=chosen.get('reading_clearance', []), book_wall_glazing=chosen.get('book_wall_glazing', [])))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--parametric-counter', action='store_true')
    parser.add_argument('--parametric-reading', action='store_true')
    parser.add_argument('--parametric-books', action='store_true')
    args = parser.parse_args()
    run(args.output.resolve(), parametric=args.parametric_counter or args.parametric_reading or args.parametric_books,
        generated_reading=args.parametric_reading or args.parametric_books, generated_books=args.parametric_books)
