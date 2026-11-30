"""Compare coherent facade profiles on one building and save a supervised technical draft."""
import argparse
from copy import copy
from pathlib import Path
import runpy
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'support'))
from authoring_fixture import ENGINE, box
from detail_fixture import render_source, sha, write_json
from detail_search_fixture import DETAIL_VIEWS, FULL_VIEWS, IMAGE_SIZE, NAME, SIZE, base, context
from nbt_agent.authoring_supervision import _scoped_source
from nbt_building.detail_search import search_details
from nbt_building.window_frames import sill_material
from nbt_composition.working_model import WorkingModel, value_at
from nbt_review.detail_candidate_review import review_detail_candidates
from nbt_review.detail_diagnostics import compare_detail

STUDY = runpy.run_path(str(Path(__file__).with_name('detail-engine-study.py')))
READ = [[2, 2, 3], [31, 17, 25]]
PORTAL_KEEP_CLEAR = [[15, 2, 3], [18, 5, 5]]
PROFILES = ('flat', 'layered')
SIDES = {
    'north': (lambda u, y, d: (u, y, 5 - d), 'south', 'x', [(7, 12), (22, 27)]),
    'west': (lambda u, y, d: (4 - d, y, u), 'east', 'z', [(10, 14), (16, 20)]),
    'east': (lambda u, y, d: (29 + d, y, u), 'west', 'z', [(10, 14), (16, 20)]),
    'south': (lambda u, y, d: (u, y, 23 + d), 'north', 'x', [(7, 12), (22, 27)]),
}
VIEWS = FULL_VIEWS + [
    dict(id='rear', role='背面和东侧收口', eye=[51, 17, 50], target=[17, 6, 13], fov=40),
    dict(id='threshold', role='门套和两侧窗组', eye=[16.5, 4.3, -14], target=[16.5, 5.4, 5], fov=67),
]
REGIONS = {
    'front': [dict(id='window', bounds=[[7, 2, 3], [12, 8, 5]], crop=[221, 116, 320, 220]),
              dict(id='entry', bounds=[[14, 2, 3], [19, 8, 5]], crop=[137, 116, 232, 220]),
              dict(id='eave', bounds=[[2, 9, 3], [31, 10, 5]], crop=[0, 91, 384, 132])],
    'side': [dict(id='return', bounds=[[2, 9, 3], [4, 10, 25]], crop=[94, 91, 384, 132]),
             dict(id='side_window', bounds=[[2, 2, 10], [4, 8, 14]], crop=[119, 116, 199, 220])],
}


def bounds(positions):
    axes = list(zip(*positions))
    return [[min(axis) for axis in axes], [max(axis) for axis in axes]]


def node(name, intent, profiles):
    return dict(id=name, intent=intent, box=bounds(set().union(*(row.keys() for row in profiles.values()))),
                variants=[dict(id=key, blocks=[[list(pos), value] for pos, value in sorted(rows.items())])
                          for key, rows in profiles.items()])


def window(world, inward, axis, start, end, layered):
    stile = 'stripped_spruce_log[axis=y]'
    rail = f'stripped_spruce_log[axis={axis}]'
    sill = sill_material(dict(sill_material='polished_andesite_slab'))
    step = f'polished_andesite_stairs[facing={inward},half=top]'
    rows = {}
    for u in range(start, end + 1):
        rows[world(u, 3, 1)] = sill
        rows[world(u, 8, 1)] = rail
        if layered:
            rows[world(u, 3, 2)] = sill
            rows[world(u, 8, 2)] = 'spruce_slab[type=bottom]'
            rows[world(u, 6, 1)] = 'spruce_slab[type=top]'
    for u in (start, end):
        for y in range(4, 8):
            rows[world(u, y, 1)] = stile
            if layered and y in (4, 7):
                half = 'top' if y == 7 else 'bottom'
                rows[world(u, y, 2)] = f'spruce_stairs[facing={inward},half={half}]'
        if layered:
            for d in (1, 2):
                rows[world(u, 2, d)] = step
    return rows


def portal(layered):
    rows = {(x, 6, 4): 'stripped_spruce_log[axis=x]' for x in range(14, 20)}
    for x in (14, 19):
        rows[x, 2, 4] = 'polished_andesite'
        for y in range(3, 6):
            rows[x, y, 4] = 'stripped_spruce_log[axis=y]'
        if layered:
            rows[x, 2, 3] = 'chiseled_stone_bricks'
            for y in range(3, 6):
                rows[x, y, 3] = 'stripped_spruce_log[axis=y]'
            rows[x, 6, 3] = 'spruce_stairs[facing=south,half=top]'
    if layered:
        for x in range(14, 20):
            rows[x, 7, 4] = 'stripped_spruce_log[axis=x]'
            rows[x, 7, 3] = 'stripped_dark_oak_log[axis=x]'
            rows[x, 8, 3] = 'spruce_slab[type=bottom]'
    return rows


def eave(layered):
    rows = {}
    brackets = {'north': (6, 14, 20, 27), 'south': (6, 14, 20, 27),
                'west': (7, 10, 15, 20, 23), 'east': (7, 10, 15, 20, 23)}
    for side, (world, inward, axis, _) in SIDES.items():
        low, high = (4, 29) if axis == 'x' else (5, 23)
        for u in range(low, high + 1):
            rows[world(u, 10, 1)] = f'stripped_dark_oak_log[axis={axis}]' if layered else 'dark_oak_slab[type=bottom]'
            if layered:
                rows[world(u, 10, 2)] = 'spruce_slab[type=top]'
        if layered:
            for u in brackets[side]:
                rows[world(u, 9, 1)] = f'spruce_stairs[facing={inward},half=top]'
    for x, outer_x in [(3, 2), (30, 31)]:
        for z, outer_z in [(4, 3), (24, 25)]:
            rows[x, 10, z] = 'stripped_dark_oak_log[axis=y]' if layered else 'dark_oak_slab[type=bottom]'
            if layered:
                for offset_x, offset_z in ((outer_x, z), (x, outer_z), (outer_x, outer_z)):
                    rows[offset_x, 10, offset_z] = 'spruce_slab[type=top]'
                rows[x, 9, z] = 'stripped_spruce_log[axis=y]'
    return rows


def verge(z, layered):
    def height(x):
        return 11 + min(x - 3, 30 - x) // 2

    rows = {}
    for x in range(4, 30):
        y = height(x)
        rows[x, y, z] = 'dark_oak_slab[type=top]'
        if layered and min(height(x - 1), height(x + 1)) < y:
            uphill = 'east' if height(x - 1) < y else 'west'
            rows[x, y, z] = f'dark_oak_stairs[facing={uphill},half=top]'
            rows[x, y - 1, z] = 'dark_oak_slab[type=top]'
    return rows


def design(workspace):
    volume, walls = base(True)
    nodes, hosts, contacts = [], {}, []
    for side, (world, inward, axis, openings) in SIDES.items():
        for index, (start, end) in enumerate(openings, 1):
            name = f'{side}_window_{index}'
            # A common host with real glazing and a solid perimeter for both profiles.
            for u in range(start, end + 1):
                for y in range(4, 8):
                    if start < u < end:
                        volume.put(world(u, y, 0), 'glass')
            nodes.append(node(name, '保留玻璃并统一窗台、竖框、窗顶和退深', {
                key: window(world, inward, axis, start, end, key == 'layered') for key in PROFILES}))
            hosts[name + '_wall'] = bounds((world(start, 2, 0), world(end, 8, 0)))
            contacts.append(dict(part=name, target=name + '_wall', face=inward, min_faces=16))

    nodes.extend([node('portal', '用门套和过梁标记入口，保留四格洞口',
                       {key: portal(key == 'layered') for key in PROFILES}),
                  node('eave', '四面等高檐带连续绕角，托座对齐墙柱',
                       {key: eave(key == 'layered') for key in PROFILES})])
    hosts['portal_wall'] = [[14, 2, 5], [19, 8, 5]]
    contacts.append(dict(part='portal', target='portal_wall', face='south', min_faces=32))
    for side, (world, inward, axis, _) in SIDES.items():
        low, high = (4, 29) if axis == 'x' else (5, 23)
        name = f'{side}_roof_wall'
        hosts[name] = bounds((world(low, 9, 0), world(high, 10, 0)))
        contacts.append(dict(part='eave', target=name, face=inward, min_faces=30))
    for side, z, roof_z, inward in [('north', 3, 4, 'south'), ('south', 25, 24, 'north')]:
        name = f'{side}_verge'
        nodes.append(node(name, '沿瓦坡收掉山墙裸边', {key: verge(z, key == 'layered') for key in PROFILES}))
        hosts[name + '_roof'] = [[4, 11, roof_z], [29, 17, roof_z]]
        contacts.append(dict(part=name, target=name + '_roof', face=inward, min_faces=40))
    working = WorkingModel(workspace, SIZE, context())
    working.model, working.walls = volume, walls
    working.open_declared()
    saved = working.save_draft(name_zh=NAME)
    source = Path(saved['source'])
    return WorkingModel.open(workspace, source, source_sha256=sha(source)), nodes, hosts, contacts


def render_full(workspace, source, folder, cameras):
    run = subprocess.run([sys.executable, '-B', str(ENGINE / 'nbt_task.py'), 'render', '--source', str(source),
                          '--cameras', str(cameras), '--output', str(folder), '--width', '1008', '--height', '672'],
                         cwd=workspace, capture_output=True, encoding='utf8', timeout=150)
    if run.returncode:
        raise RuntimeError(run.stdout + run.stderr)


def setup_supervision(trial, working, nodes):
    trial.parent_hash = working.source_sha256
    trial.call('create', mode='text_only', task='栖雨阅览馆的窗组、入口和连续檐带')
    read = box(*READ)
    trial.call('bind_baseline', run_revision=1, source=str(working.source), source_sha256=trial.parent_hash,
               spaces=[dict(id='facade', purpose='立面窗组与入口', box=read)],
               protected_boxes=[box(*PORTAL_KEEP_CLEAR)])
    root = trial.claim('root', '整体负责人')
    trial.call('heartbeat', ttl_seconds=600, **root)
    trial.issue(root, dict(id='facade', write_boxes=[read], read_boxes=[read]))
    area = trial.claim('facade', '立面负责人')
    components = [dict(id=row['id'], intent=row['intent'], position=row['box'][0]) for row in nodes]
    trial.issue(area, dict(id='exterior_detail', write_boxes=[box(*row['box']) for row in nodes], read_boxes=[read],
                           components=components, expected_views=['front', 'side']))
    leaf = trial.claim('exterior_detail', '细部负责人')
    trial.call('heartbeat', ttl_seconds=600, **leaf)
    tasks = [dict(id=row['id'], components=[row['id']], write_box=box(*row['box']), read_box=box(*row['box']))
             for row in nodes]
    opened = trial.call('supervision_open', **leaf, tasks=tasks)
    return root, leaf, {row['participant']: row for row in opened['invitations']}


def run(workspace, selected_profile):
    workspace.mkdir(parents=True)
    working, nodes, hosts, contacts = design(workspace)
    ids = [row['id'] for row in nodes]
    trial = STUDY['Trial'](workspace)
    root, leaf, actors = setup_supervision(trial, working, nodes)
    search = dict(nodes=[{key: row[key] for key in ('id', 'box', 'variants')} for row in nodes],
                  hosts=hosts, contacts=contacts, mode='generate', match_variants=[ids])
    task_map = dict(zip(ids, ids))
    limits = dict(states=32, candidates=2, max_changed_positions=960, timeout_ms=30000)
    result = trial.call('supervision_detail_search', **leaf, search=search, task_map=task_map, limits=limits)
    write_json(workspace / 'search.json', result)
    assert result['status'] == 'candidates_ready', result['issues']
    assert [set(row['choices'].values()) for row in result['candidates']] == [{key} for key in PROFILES]
    assert result['search']['visited'] == len(ids) * len(PROFILES)

    cameras = workspace / 'detail-cameras.json'
    full_cameras = workspace / 'full-cameras.json'
    write_json(cameras, DETAIL_VIEWS)
    write_json(full_cameras, VIEWS)
    preview_dir = workspace / 'nbt_models/_workspaces/detail-facade/sources'
    full = box((0, 0, 0), tuple(axis - 1 for axis in SIZE))
    before = render_source(workspace, working.source, cameras, workspace / 'detail/baseline', size=IMAGE_SIZE)
    render_full(workspace, working.source, workspace / 'previews/baseline', full_cameras)
    cohort = []
    for key, candidate in zip(PROFILES, result['candidates'], strict=True):
        candidate_model = copy(working)
        candidate_model.patch(candidate['patches'])
        assert candidate_model.validate()['model_sha256'] == candidate['validation']['model_sha256']
        scoped = _scoped_source(workspace, preview_dir, candidate_model.model, candidate_model.walls, [full])
        source = workspace / scoped['source']
        rendered = render_source(workspace, source, cameras, workspace / 'detail' / key, size=IMAGE_SIZE)
        cohort.append(dict(candidate, id=key, render=rendered, source_sha256=scoped['source_sha256']))
        render_full(workspace, source, workspace / 'previews' / key, full_cameras)

    comparison = {view: review_detail_candidates(workspace, dict(
        reference=before, candidates=[dict(row, output=STUDY['review_path'](view, row['id'])) for row in cohort],
        view=view, regions=regions)) for view, regions in REGIONS.items()}
    assert any(row['comparison_scope']['status'] == 'comparable' for row in comparison.values())
    write_json(workspace / 'convolution-comparison.json', dict(reference='building_before_facade_work',
                         interpretation='descriptive_change_only', views=comparison))

    chosen = next(row for row in cohort if row['id'] == selected_profile)
    checkpoint = trial.selected(leaf, actors, chosen)
    renders = {key: render_source(workspace, workspace / checkpoint[key]['source'], cameras,
                                  workspace / 'detail/supervision' / key, size=IMAGE_SIZE)
               for key in ('baseline', 'candidate')}
    diagnostic = compare_detail(workspace, dict(reference=renders['baseline'], candidate=renders['candidate'],
                                view='front', regions=REGIONS['front'], output=STUDY['review_path']('selected', 'front')))
    evidence = trial.call('supervision_evidence', **leaf, checkpoint_sha256=checkpoint['sha256'], manifests=renders,
                          diagnostic=dict(report=diagnostic['report'], sha256=diagnostic['report_sha256']))
    review = trial.actor(actors['supervisor'], 'supervision_review', checkpoint_sha256=checkpoint['sha256'],
                         evidence_sha256=evidence['sha256'], status='accepted', findings=[],
                         note='回读核对整组匹配、四面接墙、入口留空和三条声明路线。卷积报告记录相对原壳体的变化。')
    read = trial.call('context', **leaf)
    pages = [read['page_receipt']] + [trial.call('context', **leaf, page=page)['page_receipt']
                                    for page in range(1, read['pages'])]
    submitted = trial.call('submit', **leaf, read_sha256=read['read_sha256'], page_receipts=pages,
                           patches=chosen['patches'], components=[dict(id=key, status='complete') for key in ids],
                           supervision_review_sha256=review['sha256'])
    selected = trial.select(submitted)
    merge = trial.call('plan_merge', **trial.merge_params(root, selected))
    draft = trial.call('save_draft', **trial.merge_params(root, selected), merge_sha256=merge['merge_sha256'],
                       technical_trial='pending_visual_review')
    source = workspace / draft['source']
    final = WorkingModel.open(workspace, source, source_sha256=draft['source_sha256'])
    validation = final.validate()
    assert validation['model_sha256'] == chosen['validation']['model_sha256'] == checkpoint['model_sha256']
    assert validation['whole_model']['passed'] and validation['whole_model']['routes']['passed']
    edited = {tuple(row['pos']) for row in chosen['patches']}
    unchanged = (working.model.blocks.keys() | final.model.blocks.keys()) - edited
    assert all(value_at(working.model, working.walls, pos) == value_at(final.model, final.walls, pos) for pos in unchanged)
    pinned = [dict(row, variants=[variant for variant in row['variants'] if variant['id'] == selected_profile])
              for row in search['nodes']]
    verified = search_details(workspace, dict(search, nodes=pinned, mode='repair', source=str(source),
                              source_sha256=sha(source), protected_boxes=[PORTAL_KEEP_CLEAR]), limits=limits)
    assert verified['status'] == 'no_change_needed'
    output = workspace / 'previews/draft'
    render_full(workspace, source, output, full_cameras)
    write_json(workspace / 'trial.json', dict(
        source=draft['source'], source_sha256=sha(source), selected_profile=selected_profile,
        walk_validation=validation['whole_model']['routes'], options={row['id']: len(row['patches']) for row in cohort},
        changed_positions=len(edited), matched_nodes=ids, joints=chosen['joints'], outside_patch_unchanged=True,
        search=result['search'], final_search_status=verified['status'], checkpoint=checkpoint['sha256'],
        review=review['sha256'], convolution='convolution-comparison.json', previews='previews/draft',
        approval_created=False, runtime_verified=False))
    print(f'{selected_profile}: {len(edited)} positions, {len(ids)} coordinated nodes, {workspace / "trial.json"}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--profile', choices=PROFILES, default='layered')
    args = parser.parse_args()
    run(args.output.resolve(), args.profile)
