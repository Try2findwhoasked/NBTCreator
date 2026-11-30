"""Compare coordinated facade alternatives and verify the selected construction after saving."""
import argparse
from pathlib import Path
import runpy
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'support'))
from detail_fixture import render_source, sha, write_json
from nbt_building.detail_search import search_details
from nbt_composition.working_model import WorkingModel

DIVERSITY = runpy.run_path(str(Path(__file__).with_name('detail-engine-diversity.py')))
FACADE = DIVERSITY['FACADE']


def intent(window):
    def profile(name, surround, other, choices):
        return dict(id=name, options={window: [surround], other: choices})

    return [dict(id='surrounds', profiles=[
        profile('quiet_wood', 'flat', 'portal', ['flat', 'layered']),
        profile('layered_wood', 'layered', 'portal', ['layered']),
        profile('masonry', 'masonry', 'portal', ['arch']),
    ]), dict(id='eave_character', profiles=[
        profile('quiet_wood', 'flat', 'eave', ['flat', 'shallow']),
        profile('layered_wood', 'layered', 'eave', ['layered', 'shallow']),
        profile('masonry', 'masonry', 'eave', ['shallow']),
    ])]


def conforms(choices, policy):
    return all(any(all(choices[key] in variants for key, variants in row['options'].items())
                   for row in rule['profiles']) for rule in policy)


def run(workspace):
    workspace.mkdir(parents=True)
    working, nodes, search, roof = DIVERSITY['facade_case'](workspace)
    windows, = search['match_variants']
    policy = intent(windows[0])
    trial = FACADE['STUDY']['Trial'](workspace)
    root, leaf, actors = FACADE['setup_supervision'](trial, working, nodes)
    task_map = {node['id']: node['id'] for node in nodes}
    search['selection'] = 'diverse'
    limits = dict(states=180, candidates=3, max_changed_positions=960, timeout_ms=45000)
    control = trial.call('supervision_detail_search', **leaf, search=search, task_map=task_map, limits=limits)
    guided = trial.call('supervision_detail_search', **leaf, search=dict(search, compositions=policy),
                        task_map=task_map, limits=limits)
    write_json(workspace/'search.json', dict(control=control, coordinated=guided))
    assert len(control['candidates']) == len(guided['candidates']) == 3, guided['issues']
    comparison = {key: sum(conforms(row['choices'], policy) for row in report['candidates'])
                  for key, report in [('control', control), ('coordinated', guided)]}
    assert comparison['control'] < comparison['coordinated'] == 3
    assert {row['composition_profiles']['surrounds'][0] for row in guided['candidates']} == {
        'quiet_wood', 'layered_wood', 'masonry'}

    camera = workspace/'cameras.json'
    views = DIVERSITY['VIEWS']
    write_json(camera, views)
    output = {key: [DIVERSITY['render'](workspace, working, camera, candidate, f'{key}-{index+1}')
                    for index, candidate in enumerate(report['candidates'])]
              for key, report in [('unconstrained', control), ('coordinated', guided)]}
    assert len({row['camera_sha256'] for group in output.values() for row in group}) == 1
    for view in ('threshold', 'overview'):
        DIVERSITY['comparison'](workspace, output, view, windows[0], labels={
            'unconstrained': '自由搭配', 'coordinated': '按建筑意图搭配'})

    selected = next(row for row in guided['candidates'] if row['composition_profiles']['surrounds'] == ['masonry'])
    checkpoint = trial.selected(leaf, actors, selected)
    assert checkpoint['model_sha256'] == selected['validation']['model_sha256']
    # Scoped review evidence uses the existing two orthographic cameras required by this package.
    detail = workspace/'monitored-cameras.json'
    write_json(detail, FACADE['DETAIL_VIEWS'])
    manifests = {}
    for side in ('baseline', 'candidate'):
        folder = workspace/'monitored'/side
        manifests[side] = render_source(workspace, workspace/checkpoint[side]['source'], detail, folder,
                                        size=FACADE['IMAGE_SIZE'])
    evidence = trial.call('supervision_evidence', **leaf, checkpoint_sha256=checkpoint['sha256'], manifests=manifests)
    review = trial.actor(actors['supervisor'], 'supervision_review', checkpoint_sha256=checkpoint['sha256'],
                         evidence_sha256=evidence['sha256'], status='accepted', findings=[],
                         note='技术试验选择石套窗、石肩入口和浅托檐，按既定组合与完整路线复核。')
    read = trial.call('context', **leaf)
    pages = [read['page_receipt']] + [trial.call('context', **leaf, page=page)['page_receipt']
                                    for page in range(1, read['pages'])]
    candidate = trial.call('submit', **leaf, read_sha256=read['read_sha256'], page_receipts=pages,
                           patches=selected['patches'], components=[dict(id=key, status='complete') for key in task_map],
                           supervision_review_sha256=review['sha256'])
    candidates = trial.select(candidate)
    merge = trial.call('plan_merge', **trial.merge_params(root, candidates))
    saved = trial.call('save_draft', **trial.merge_params(root, candidates), merge_sha256=merge['merge_sha256'],
                       technical_trial='pending_visual_review')
    final_path = workspace/saved['source']
    final = WorkingModel.open(workspace, final_path, source_sha256=saved['source_sha256'])
    validation = final.validate()
    assert validation['model_sha256'] == checkpoint['model_sha256'] and final.walls == working.walls
    assert validation['whole_model']['routes']['passed']
    # Keep the declared domains intact so the same policy is rechecked, then turn the selected
    # node cells into the authored replacement scope for a no-change replay.
    replay_nodes = [dict(node, replace=[row[0] for opt in node['variants'] for row in opt['blocks']
                          if opt['id'] == selected['choices'][node['id']]]) for node in search['nodes']]
    pinned = search_details(workspace, dict(search, nodes=replay_nodes, compositions=policy, mode='repair',
                            source=str(final_path), source_sha256=sha(final_path)), limits=limits)
    assert pinned['status'] == 'no_change_needed'
    assert pinned['candidates'][0]['composition_profiles'] == selected['composition_profiles']
    assert pinned['composition']['policy_sha256'] == guided['composition']['policy_sha256']
    FACADE['render_full'](workspace, final_path, workspace/'draft', camera)
    write_json(workspace/'trial.json', dict(conforming_in_each_cohort=comparison, composition=guided['composition'],
               selected=selected['composition_profiles'], roof=roof, checkpoint=checkpoint['sha256'],
               source=saved['source'], source_sha256=saved['source_sha256'], final_search=pinned['status'],
               reviewed_routes=len(validation['whole_model']['routes']['targets']), renders=output,
               human_approval_created=False, runtime_verified=False))
    print(workspace/'trial.json')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    run(parser.parse_args().output.resolve())
