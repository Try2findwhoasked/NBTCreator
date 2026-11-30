"""Compare facade candidates against a measurable entrance hierarchy."""
import argparse
from pathlib import Path
import runpy
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'support'))
from authoring_fixture import box
from detail_fixture import render_source, sha, write_json
from nbt_building.detail_design import compile_design_checks, evaluate_design_checks
from nbt_building.detail_search import _half_cells, search_details
from nbt_composition.working_model import WorkingModel
from nbt_snbt import read_snbt

DIVERSITY = runpy.run_path(str(Path(__file__).with_name('detail-engine-diversity.py')))
FACADE = DIVERSITY['FACADE']
READ = box([2, 1, 2], [31, 18, 25])
ENTRY = box([15, 2, 2], [18, 5, 5])
LABELS = dict(a_plain='平门框', b_lintel='木过梁', c_spike='孤立凸饰', d_stone='石门罩',
              e_wood='木门罩', f_tall='齐檐重冠', fascia='同款通檐')
VIEWS = [dict(id='overview', role='整栋斜视', eye=[-17, 19, -26], target=[17, 6, 11], fov=40),
         dict(id='threshold', role='入门正视', eye=[16.5, 4.3, -14], target=[16.5, 6.1, 5], fov=66),
         dict(id='arrival', role='来路仰视门罩', eye=[12.5, 3.62, .5], target=[16.5, 6.3, 3.2], fov=82)]


def canopy(material, tall=False):
    rows = DIVERSITY['stone_portal']() if material == 'stone' else FACADE['portal'](True)
    wall = 'stone_bricks' if material == 'stone' else 'stripped_spruce_log[axis=y]'
    fascia = 'stone_bricks' if material == 'stone' else 'stripped_dark_oak_log[axis=x]'
    cap = 'polished_andesite_slab[type=bottom]' if material == 'stone' else 'spruce_slab[type=bottom]'
    ornament = 'chiseled_stone_bricks' if material == 'stone' else 'stripped_spruce_log[axis=x]'
    for x in (14, 19):
        rows[x, 2, 2] = 'chiseled_stone_bricks'
        for y in range(3, 7):
            rows[x, y, 2] = wall
    for x, facing in ((15, 'west'), (18, 'east')):
        rows[x, 6, 2] = f'{"stone_brick" if material == "stone" else "spruce"}_stairs[facing={facing},half=top]'
    for x in range(14, 20):
        rows[x, 7, 2] = fascia
        rows[x, 8, 2] = cap if x in (14, 19) and material == 'stone' else ornament if x in (16, 17) else fascia
    for x in range(14 if material == 'wood' else 15, 20 if material == 'wood' else 19):
        rows[x, 9, 2] = fascia if tall else cap
    return rows


def isolated_projection():
    rows = DIVERSITY['stone_portal']()
    for x in range(14, 20):
        rows[x, 8, 3] = 'stone_bricks'
    for x in range(15, 19):
        rows[x, 9, 3] = 'polished_andesite_slab[type=bottom]'
    rows[16, 8, 2] = 'stone_brick_slab[type=bottom]'
    return rows


def study(workspace):
    working, nodes, search, roof = DIVERSITY['facade_case'](workspace)
    alternatives = dict(a_plain=FACADE['portal'](False), b_lintel=FACADE['portal'](True),
                        c_spike=isolated_projection(),
                        d_stone=canopy('stone'), e_wood=canopy('wood'), f_tall=canopy('stone', tall=True))
    entrance = FACADE['node']('portal', '主入口以足够宽的门罩高出窗套，檐下留分缝', alternatives)
    fixed_eave = {pos: value for pos, value in FACADE['eave'](True).items() if pos[1] == 10}
    eave = FACADE['node']('eave', '固定通长檐带作高度参照', {'fascia': fixed_eave})
    nodes = [row for row in nodes if row['id'] not in ('portal', 'eave')] + [entrance, eave]
    search['nodes'] = [{key: row[key] for key in ('id', 'box', 'variants')} for row in nodes]
    return working, nodes, search, roof


def constraints():
    checks = []
    for i in (1, 2):
        window = f'north_window_{i}'
        checks.append(dict(id=f'rise_{i}', face='north', a=dict(part='portal', metric='top', span_half=6),
                           b=dict(part=window, metric='top', span_half=4), min_half=1))
        checks.append(dict(id=f'projection_{i}', face='north', min_half=2,
                           a=dict(part='portal', metric='front', span_half=6, box=[[14, 6, 2], [19, 9, 4]]),
                           b=dict(part=window, metric='front', span_half=4)))
    checks.append(dict(id='minimum_canopy', face='north', min_half=-4,
                       a=dict(part='portal', metric='front', span_half=6, box=[[14, 6, 2], [19, 9, 4]])))
    checks.append(dict(id='eave_gap', face='north', min_half=1,
                       a=dict(part='eave', metric='bottom', span_half=6, box=[[13, 10, 3], [20, 10, 4]]),
                       b=dict(part='portal', metric='top', span_half=6)))
    return checks


def setup(trial, working, nodes):
    trial.parent_hash = working.source_sha256
    trial.call('create', mode='text_only', task='让主入口高出窗套并保留檐下分缝')
    trial.call('bind_baseline', run_revision=1, source=str(working.source), source_sha256=working.source_sha256,
               spaces=[dict(id='facade', purpose='窗组和主入口', box=READ)], protected_boxes=[ENTRY])
    root = trial.claim('root', '整体负责人')
    trial.call('heartbeat', ttl_seconds=600, **root)
    trial.issue(root, dict(id='facade', write_boxes=[READ], read_boxes=[READ]))
    area = trial.claim('facade', '立面负责人')
    components = [dict(id=row['id'], intent=row['intent'], position=row['box'][0]) for row in nodes]
    trial.issue(area, dict(id='entry_detail', write_boxes=[box(*row['box']) for row in nodes], read_boxes=[READ],
                           components=components, expected_views=['front', 'side']))
    leaf = trial.claim('entry_detail', '入口负责人')
    trial.call('heartbeat', ttl_seconds=600, **leaf)
    opened = trial.call('supervision_open', **leaf, tasks=[dict(id=row['id'], components=[row['id']],
                        write_box=box(*row['box']), read_box=box(*row['box'])) for row in nodes])
    return root, leaf, {row['participant']: row for row in opened['invitations']}


def verify_preview(workspace, render, nodes, checks):
    model, walls = read_snbt(workspace/render['source'])
    selected = {}
    measured_parts = {rule['a'].part for rule in checks}
    measured_parts.update(rule['b'].part for rule in checks if rule['b'])
    for node in nodes:
        key = node['id']
        if key not in measured_parts:
            continue
        choice = render['choices'][key]
        blocks = next(row['blocks'] for row in node['variants'] if row['id'] == choice)
        values = {tuple(pos): [model.get(tuple(pos)), tuple(pos) in walls] for pos, _ in blocks}
        selected[key] = dict(id=choice, cells=_half_cells(values, key))
    measurements, failure = evaluate_design_checks(checks, selected, {})
    return dict(path=render['path'], passed=failure is None, measurements=measurements, failure=failure)


def run(workspace):
    workspace.mkdir(parents=True)
    working, nodes, search, roof = study(workspace)
    windows, = search['match_variants']
    trial = FACADE['STUDY']['Trial'](workspace)
    root, leaf, actors = setup(trial, working, nodes)
    task_map = {node['id']: node['id'] for node in nodes}
    common = dict(search, selection='diverse')
    required = dict(common, design_checks=constraints())
    limits = dict(states=180, candidates=3, max_changed_positions=1150, timeout_ms=45000)
    control = trial.call('supervision_detail_search', **leaf, search=common, task_map=task_map, limits=limits)
    guided = trial.call('supervision_detail_search', **leaf, search=required, task_map=task_map, limits=limits)
    write_json(workspace/'search.json', dict(control=control, guided=guided))
    assert len(control['candidates']) == len(guided['candidates']) == 3, guided['issues']
    assert all(len(row['design_checks']) == 6 for row in guided['candidates'])
    assert {row['choices']['portal'] for row in guided['candidates']} <= {'d_stone', 'e_wood'}
    assert any(row['choices']['portal'] not in {'d_stone', 'e_wood'} for row in control['candidates'])
    assert {row['check'] for row in guided['issues'] if row['code'] == 'DESIGN_RULE_CONFLICT'} >= {
        'rise_1', 'minimum_canopy', 'eave_gap'}

    camera = workspace/'cameras.json'
    write_json(camera, VIEWS)
    renders = {name: [DIVERSITY['render'](workspace, working, camera, row, f'{name}-{index+1}')
                      for index, row in enumerate(result['candidates'])]
               for name, result in [('control', control), ('guided', guided)]}
    assert len({row['camera_sha256'] for options in renders.values() for row in options}) == 1
    compiled = compile_design_checks(required['design_checks'], required['nodes'])
    assessed = {name: [verify_preview(workspace, row, required['nodes'], compiled) for row in rows]
                for name, rows in renders.items()}
    assert sum(row['passed'] for row in assessed['control']) < 3
    assert all(row['passed'] for row in assessed['guided'])
    for view in ('overview', 'threshold'):
        DIVERSITY['comparison'](workspace, renders, view, windows[0],
                                labels={'control': '自由组合', 'guided': '按主次筛选'}, choice_labels=LABELS)
    chosen = next(row for row in guided['candidates']
                  if row['choices']['portal'] == 'd_stone' and row['choices'][windows[0]] == 'masonry')
    checkpoint = trial.selected(leaf, actors, chosen)
    assert checkpoint['model_sha256'] == chosen['validation']['model_sha256']
    detail = workspace/'monitored-cameras.json'
    write_json(detail, FACADE['DETAIL_VIEWS'])
    manifests = {side: render_source(workspace, workspace/checkpoint[side]['source'], detail,
                                     workspace/'monitored'/side, size=FACADE['IMAGE_SIZE'])
                 for side in ('baseline', 'candidate')}
    evidence = trial.call('supervision_evidence', **leaf, checkpoint_sha256=checkpoint['sha256'], manifests=manifests)
    review = trial.actor(actors['supervisor'], 'supervision_review', checkpoint_sha256=checkpoint['sha256'],
                         evidence_sha256=evidence['sha256'], status='accepted', findings=[],
                         note='技术核验入口连续出挑、标高、檐下分缝与主通路。')
    read = trial.call('context', **leaf)
    pages = [read['page_receipt']] + [trial.call('context', **leaf, page=page)['page_receipt']
                                    for page in range(1, read['pages'])]
    candidate = trial.call('submit', **leaf, read_sha256=read['read_sha256'], page_receipts=pages,
                           patches=chosen['patches'], components=[dict(id=key, status='complete') for key in task_map],
                           supervision_review_sha256=review['sha256'])
    selected = trial.select(candidate)
    merge = trial.call('plan_merge', **trial.merge_params(root, selected))
    saved = trial.call('save_draft', **trial.merge_params(root, selected), merge_sha256=merge['merge_sha256'],
                       technical_trial='pending_visual_review')
    source = workspace/saved['source']
    final = WorkingModel.open(workspace, source, source_sha256=saved['source_sha256'])
    validation = final.validate()
    assert validation['model_sha256'] == checkpoint['model_sha256'] and final.walls == working.walls
    assert validation['whole_model']['routes']['passed']
    fixed = [dict(node, variants=[row for row in node['variants'] if row['id'] == chosen['choices'][node['id']]])
             for node in required['nodes']]
    pinned = search_details(workspace, dict(required, nodes=fixed, mode='repair', source=str(source),
                            source_sha256=sha(source)), limits=limits)
    assert pinned['status'] == 'no_change_needed'
    assert pinned['candidates'][0]['design_checks'] == chosen['design_checks']
    FACADE['render_full'](workspace, source, workspace/'draft', camera)
    write_json(workspace/'trial.json', dict(roof=roof, source=saved['source'], source_sha256=saved['source_sha256'],
               choices=chosen['choices'], checks=chosen['design_checks'], search=guided['design'],
               comparison=renders, same_camera_checks=assessed, final_search=pinned['status'],
               routes=len(validation['whole_model']['routes']['targets']), runtime_verified=False))
    print(workspace/'trial.json')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    run(parser.parse_args().output.resolve())
