
"""Four-arm technical comparison on two frozen facade hosts with anonymous review packs."""
import argparse
from copy import copy
import json
from pathlib import Path
import runpy
import sys
from time import monotonic

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'support'))
from authoring_fixture import box
from detail_fixture import render_source, sha, write_json
from detail_search_fixture import (
    EAVE_BOX, IMAGE_SIZE, READ_BOX, SIZE, WINDOW_BOX, base, context, spec,
)
from nbt_agent.authoring_supervision import _scoped_source
from nbt_building.detail_search import search_details
from nbt_composition.working_model import WorkingModel
from nbt_review.blind_review import prepare_review, verify_review

STUDY = runpy.run_path(str(Path(__file__).with_name('detail-engine-study.py')))
PARTS = ('sill', 'frame', 'front', 'return')
PRESETS = (
    ('upper', 'plain', 'plain', 'plain'),
    ('lower', 'plain', 'plain', 'plain'),
    ('lower', 'rebated', 'plain', 'bracketed'),
)
TARGET = ('lower', 'rebated', 'bracketed', 'bracketed')


def adjust_rows(rows, part, narrow):
    if not narrow:
        return rows
    result = {}
    for raw, material in rows:
        x, y, z = raw
        if part in ('sill', 'frame'):
            x = max(8, min(11, x))
        if part == 'return' and z > 11:
            continue
        result[x, y, z] = material.replace('dark_prismarine', 'deepslate_brick')
    return [[list(pos), value] for pos, value in sorted(result.items())]


def fixture(workspace, case, narrow):
    model, walls = base(False)
    if narrow:
        for pos in walls:
            if model.get(pos) == 'minecraft:stone_bricks':
                model.put(pos, 'polished_blackstone_bricks')
        for x in (8, 11):
            model.box((x, 4, 5), (x, 7, 5), 'polished_blackstone_bricks')
    request, flawed = spec(case)
    if narrow:
        next(row for row in request['contacts'] if row['part'] == 'sill')['min_faces'] = 8
    for node in request['nodes']:
        name = node['id']
        for variant in node['variants']:
            variant['blocks'] = adjust_rows(variant['blocks'], name, narrow)
        node['replace'] = [pos for pos, _ in adjust_rows(
            [[pos, 'stone'] for pos in node['replace']], name, narrow)]
    working = WorkingModel(workspace, SIZE, context())
    working.model, working.walls = model, walls
    if case == 'repair':
        for pos, material in flawed:
            name = 'sill' if pos[1] == 3 else 'return'
            for adjusted, state in adjust_rows([[pos, material]], name, narrow):
                model.put(tuple(adjusted), state)
    working.open_declared()
    draft = working.save_draft(name_zh='留出窄窗茶廊' if narrow else '留出长檐阅廊')
    source = Path(draft['source'])
    working = WorkingModel.open(workspace, source, source_sha256=sha(source))
    request.update(source=str(source), source_sha256=sha(source), write_boxes=[WINDOW_BOX, EAVE_BOX],
                   read_boxes=[READ_BOX])
    return working, request


def frozen_target(working, request):
    target = copy(working)
    target.model = copy(working.model)
    target.model.blocks = dict(working.model.blocks)
    for node in request['nodes']:
        for pos in node['replace']:
            target.model.put(tuple(pos), 'air')
        label = dict(zip(PARTS, TARGET, strict=True))[node['id']]
        variant = next(item for item in node['variants'] if item['id'] == label)
        for pos, material in variant['blocks']:
            target.model.put(tuple(pos), material)
    return _scoped_source(working.workspace, working.workspace / 'nbt_models/_workspaces/detail-engine/target',
                          target.model, target.walls, [box(*READ_BOX)])


def fixed_pool(workspace, request):
    candidates = []
    attempts = []
    for selection in PRESETS:
        pinned = dict(zip(PARTS, selection, strict=True))
        nodes = [dict(node, variants=[row for row in node['variants'] if row['id'] == pinned[node['id']]])
                 for node in request['nodes']]
        report = search_details(workspace, dict(request, nodes=nodes), limits=dict(candidates=1))
        attempts.append(dict(preset=pinned, result=report['status'], visited=report['search']['visited']))
        candidates.extend(report['candidates'])
    return candidates, attempts


def render_pool(working, cameras, name, candidates):
    workspace = working.workspace
    result = []
    for index, candidate in enumerate(candidates):
        sibling = copy(working)
        sibling.patch(candidate['patches'])
        assert sibling.validate()['model_sha256'] == candidate['validation']['model_sha256']
        binding = _scoped_source(workspace, workspace / 'nbt_models/_workspaces/detail-engine/pools',
                                 sibling.model, sibling.walls, [box(*READ_BOX)])
        label = f'{name}-{index + 1}'
        render = render_source(workspace, workspace / binding['source'], cameras,
                               workspace / 'pools' / label, size=IMAGE_SIZE)
        result.append(dict(candidate, id=label, source_sha256=binding['source_sha256'], render=render))
    return result


def blind_pack(workspace, name, left, right):
    request = dict(renders=[left['render'], right['render']], crop=None,
                   scope='窗套、窗台和转角檐口。对比构造完整性、层次和风格，可判平局。',
                   output=f'nbt_models/_workspaces/reference-reviews/blind-{name}')
    first = prepare_review(workspace, request)
    reverse = prepare_review(workspace, dict(request, output=request['output'] + '-reversed',
                             reverse_of={key: first[key] for key in ('binding', 'binding_sha256')}))
    return dict(first=first['public'], reversed=reverse['public'], human_rating='pending')


def run_case(workspace, case, narrow):
    workspace.mkdir(parents=True)
    working, request = fixture(workspace, case, narrow)
    started = monotonic()
    fixed, attempts = fixed_pool(workspace, request)
    fixed_seconds = round(monotonic() - started, 3)
    started = monotonic()
    searched = search_details(workspace, request, limits=dict(candidates=3))
    search_seconds = round(monotonic() - started, 3)
    assert fixed and searched['candidates'], (attempts, searched['issues'][:4])
    assert len(fixed) <= 3 and len(searched['candidates']) <= 3
    write_json(workspace / 'request.json', request)
    cameras, single = STUDY['layout_cameras'](workspace)
    target = frozen_target(working, request)
    rendered_targets = {key: render_source(workspace, workspace / target['source'], value,
                      workspace / 'target-renders' / key, size=IMAGE_SIZE) for key, value in single.items()}
    arms, blind = {}, {}
    for group, candidates, pair in [('fixed', fixed, ('A', 'B')), ('search', searched['candidates'], ('C', 'D'))]:
        rendered = render_pool(working, cameras, group, candidates)
        scores = STUDY['compare'](workspace, rendered, rendered_targets, prefix=group + '-')
        chosen, ranks = STUDY['select_candidate'](rendered, scores)
        # The unscored technical control uses the first valid candidate. Blind packs are separate.
        for agent, candidate in zip(pair, (rendered[0], chosen), strict=True):
            rank = next(row for row in ranks if row['candidate_sha256'] == candidate['candidate_sha256'])
            arms[agent] = dict(choices=candidate['choices'], legal_in_pool=len(rendered),
                              joint_checks=len(candidate['joints']), changed_positions=len(candidate['patches']),
                              ranking=rank['ranking'][:2], qualified=candidate['validation']['whole_model']['passed'],
                              candidate_sha256=candidate['candidate_sha256'])
        blind[group] = blind_pack(workspace, group, rendered[0], chosen)
        write_json(workspace / f'{group}-scores.json', scores)
    return dict(task=case, host='narrow-blackstone' if narrow else 'long-stone',
                arms=arms, blind_review=blind, fixed_attempts=attempts, search=searched['search'],
                fixed_seconds=fixed_seconds, search_seconds=search_seconds,
                scope='Technical first-valid versus frozen-target ranking within each shared candidate pool')


def audit_case(workspace, group):
    reviews = workspace / 'nbt_models/_workspaces/reference-reviews'
    bindings = []
    votes = {'agent': [], 'human': []}
    for order, suffix in [('original', ''), ('reversed', '-reversed')]:
        pack = f'blind-{group}{suffix}'
        binding = reviews / pack / 'private/binding.json'
        binding_sha = sha(binding)
        verify_review(workspace, binding, binding_sha)
        contract = json.loads(binding.read_bytes())
        bindings.append(contract)
        for actor, stream in votes.items():
            record = reviews / f'{pack}-{actor}.json'
            if not record.is_file():
                continue
            record_sha = sha(record)
            verify_review(workspace, binding, binding_sha, record, record_sha)
            observation = json.loads(record.read_bytes())
            if observation['actor'] != actor:
                raise ValueError('观察者类型和登记文件不符')
            choice = observation['decision']
            selected = ('control', 'convolution')[contract['assignment']['AB'.index(choice)]] if choice in ('A', 'B') else choice
            stream.append(dict(order=order, selected=selected, record=record.relative_to(workspace).as_posix(),
                               record_sha256=record_sha))
    first, reversed_order = bindings
    if first['renders'] != reversed_order['renders'] or first['assignment'] != reversed_order['assignment'][::-1]:
        raise ValueError('交换顺序必须沿用同一对渲染和反向排列')
    return dict(votes=votes, paired_agreement={actor: rows[0]['selected'] == rows[1]['selected'] if len(rows) == 2 else None
                                               for actor, rows in votes.items()})


def main():
    cases = [('narrow-creation', 'generate', True), ('long-repair', 'repair', False)]
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--output', type=Path)
    mode.add_argument('--audit', type=Path)
    args = parser.parse_args()
    if args.audit:
        result = {name: {group: audit_case(args.audit.resolve() / name, group) for group in ('fixed', 'search')}
                  for name, _, _ in cases}
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    root = args.output.resolve()
    root.mkdir(parents=True)
    for name, case, narrow in cases:
        result = run_case(root / name, case, narrow)
        write_json(root / name / 'factorial.json', result)
        print(name, {arm: [row['legal_in_pool'], row['ranking']] for arm, row in result['arms'].items()}, flush=True)


if __name__ == '__main__':
    main()
