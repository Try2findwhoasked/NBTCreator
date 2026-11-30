"""Apply and verify two glazed courtyard window bays in the saved archive hall."""

import argparse
import hashlib
from itertools import product
from pathlib import Path
import runpy
import tempfile

ceiling = runpy.run_path(str(Path(__file__).with_name('detail-engine-archive-ceiling.py')))
native = runpy.run_path(str(Path(__file__).with_name('detail-engine-vanilla-routes.py')))
finish, archive = ceiling['finish'], ceiling['archive']
Trial, WorkingModel, box, read, sha, write_json = (
    archive[key] for key in ('Trial', 'WorkingModel', 'box', 'read', 'sha', 'write_json'))

from detail_fixture import render_source
from nbt_agent.protocol import ProtocolError
from nbt_assembly import Volume
from nbt_building.detail_glazing import plan_glazing_panel
from nbt_building.detail_requirements import enforce_detail_checks, verify_detail_access
from nbt_collision import _Space, fixture_clearance_boxes
from nbt_composition.working_model import value_at
from nbt_connections import DIRECTIONS, family
from nbt_registry import effective
from nbt_review.detail_diagnostics import compare_detail


SURROUNDS = [
    ('reading', dict(opening=[[18,4,19],[18,6,23]], face='east')),
    ('service', dict(opening=[[22,4,16],[26,6,16]], face='south')),
]
VIEWS = [
    dict(id='courtyard', role='凹庭斜看阅览窗', eye=[25.5,7.2,27], target=[18,5,21.5], fov=61),
    dict(id='both', role='凹庭两翼窗面', eye=[34,12.3,31], target=[21,5.2,18.7], fov=52),
    dict(id='inside', role='阅览席向凹庭', eye=[12.5,3.62,19.5], target=[18,5,21.5], fov=75,
         lighting_options=dict(emissive_scale=.5)),
    finish['VIEWS'][0],
]
ORTHOGRAPHIC = [
    dict(id='reading', role='正交复核阅览薄窗', eye=[30,7,26], target=[18,5,21.5],
         projection='orthographic', ortho_height=14),
    dict(id='service', role='正交复核借还区薄窗', eye=[30,8,28], target=[24,5,16],
         projection='orthographic', ortho_height=14),
]


def packages(model):
    for key, opening in SURROUNDS:
        spec = dict(opening, material='light_gray_stained_glass_pane', mullions=[2])
        planned = plan_glazing_panel(model, spec)
        lo, hi = spec['opening']
        leaf = dict(id=key, write_boxes=[box(lo, hi)], read_boxes=[box(*planned['read_box'])],
                    components=[dict(id=key+'_window', intent='薄玻璃平接侧框，木中梃与上、下框实接', position=lo)],
                    detail_checks=[dict(id='glazing', glazing_panel=spec)])
        yield leaf, planned


def publish(workspace, before):
    whole = box((0,0,0), tuple(n-1 for n in before.model.size))
    trial = Trial(workspace)
    trial.parent_hash = before.source_sha256
    trial.call('create', mode='text_only', task='折岸档案廊凹庭两翼浅灰薄窗与木中梃')
    trial.call('bind_baseline', run_revision=1, source=str(before.source), source_sha256=trial.parent_hash,
               spaces=[dict(id='court', purpose='借还与阅览两翼凹庭窗', box=whole)])
    root = trial.claim('root', '建筑整体负责人')
    trial.call('heartbeat', ttl_seconds=600, **root)
    trial.issue(root, dict(id='windows', write_boxes=[whole], read_boxes=[whole]))
    designer = trial.claim('windows', '窗构造负责人')
    trial.call('heartbeat', ttl_seconds=600, **designer)
    layouts = list(packages(before.model))
    trial.issue(designer, *(leaf for leaf, _ in layouts))
    results = []
    for leaf, plan in layouts:
        patches = [dict(pos=list(pos), before=value_at(before.model, before.walls, pos),
                        after=[value, pos in before.walls]) for pos, value in sorted(plan['states'].items())]
        monitored = VIEWS[0 if leaf['id'] == 'reading' else 1]
        results.append(ceiling['submit'](workspace, trial, leaf, patches, camera_view=monitored))
    candidates = trial.select(*(candidate for candidate, _ in results))
    merge = trial.call('plan_merge', **trial.merge_params(root, candidates))
    saved = trial.call('save_draft', **trial.merge_params(root, candidates), merge_sha256=merge['merge_sha256'],
                       technical_trial='pending_visual_review')
    assert not saved['approval_created']
    after = WorkingModel.open(workspace, saved['source'], source_sha256=saved['source_sha256'])
    assert merge['model_sha256'] == after.validate()['model_sha256']
    assert len(merge['validation']['detail_checks']) == 2
    return saved, after, layouts, [trace for _, trace in results], merge['validation']['detail_checks']


def convention_replays(before, after, leaf):
    findings = {}
    for tag, position, value, code in (
        ('spur', (19,4,19), 'stone_bricks', 'GLAZING_LINK_MISMATCH'),
        ('sill', (18,3,21), 'air', 'GLAZING_FRAME_MISSING'),
    ):
        changed = Volume(after.model.size)
        changed.blocks = dict(after.model.blocks)
        changed.put(position, value)
        try:
            enforce_detail_checks(leaf, before.model, changed)
        except ProtocolError as error:
            assert error.code == 'DETAIL_CHECK_FAILED'
            assert error.details['code'] == code and error.details['neighbour'] == list(position)
            findings[tag] = error.details
        else:
            raise AssertionError(f'Missed glazing regression {tag}')
    return findings


def diagnostic_regions(area):
    lo, hi = area['opening']
    frame = [[value-1 for value in lo], [value+1 for value in hi]]
    return [dict(id='window', bounds=area['opening']), dict(id='frame', bounds=frame)]


def convolution(workspace, before, after):
    camera = workspace/'glass-orthographic.json'
    write_json(camera, ORTHOGRAPHIC)
    frames = {key:render_source(workspace, work.source, camera, workspace/f'glass-ortho-{key}', size=(320,240))
              for key, work in (('before', before), ('after', after))}
    outputs = {}
    for key, area in SURROUNDS:
        report = compare_detail(workspace, dict(reference=frames['before'], candidate=frames['after'], view=key,
                   output=f'nbt_models/_workspaces/reference-reviews/glazing-{key}',
                   regions=diagnostic_regions(area)))
        outputs[key] = dict(report=report['report'], report_sha256=report['report_sha256'], regions=report['regions'])
    return outputs


def original_oracle(bundle, workspace, after, existing_routes):
    oracle, probe = native['oracle'], native['PROBE']
    assert hashlib.sha1(bundle.read_bytes()).hexdigest() == oracle['BUNDLE_SHA1']
    with tempfile.TemporaryDirectory(prefix='glass-oracle-', dir=workspace) as temp:
        stage = Path(temp)
        oracle['unpack_server'](bundle, stage)
        boxes = native['probe'](after.model, stage)
        world = ''.join(f'{x}\t{y}\t{z}\t{value}\n' for (x,y,z), value in sorted(after.model.blocks.items()))
        raw = oracle['run_java_probe'](world, stage, probe, '--pane-updates')
        connections = {}
        for line in raw.splitlines():
            if '\t' in line:
                x,y,z,*fields = line.split('\t')
                assert len(fields) == len(DIRECTIONS)
                connections[int(x),int(y),int(z)] = dict(zip(DIRECTIONS, fields, strict=True))
        count = 0
        for point, value in after.model.blocks.items():
            name, props = effective(value)
            if family(name) == 'pane':
                assert connections[point] == {side:props[side] for side in DIRECTIONS}
                assert native['shape_relation'](value, boxes[point]) == 'fractional_exact'
                count += 1
        assert count == len(connections) == 24

        fixtures = Volume((272,1,1))
        from nbt_collision import COLORS
        materials = ['glass_pane'] + [f'{color}_stained_glass_pane' for color in COLORS]
        variants = list(product(materials, product(('false','true'), repeat=len(DIRECTIONS))))
        assert len(variants) == 272
        for x,(material, flags) in enumerate(variants):
            value = dict(Name=material, Properties=dict(zip(DIRECTIONS, flags, strict=True), waterlogged='false'))
            fixtures.put((x,0,0), value)
        actual = native['probe'](fixtures, stage)
        assert all(fixture_clearance_boxes(value) and
                   native['shape_relation'](value, actual[pos]) == 'fractional_exact'
                   for pos, value in fixtures.blocks.items())
    replay = native['NativeBoxes'](boxes)
    paths = native['saved_paths'](after, {'operating_stops':existing_routes})
    assert len(paths) == 11
    assert all(replay.replay(path, width) is None for _, width, path in paths)
    return dict(server_bundle_sha1=oracle['BUNDLE_SHA1'], pane_states_tested=len(variants),
                stable_panes=count, routes=len(paths), segments=sum(len(path)-1 for _,_,path in paths),
                world_loaded=False)


def run(args):
    workspace = args.output.resolve()
    workspace.mkdir(parents=True)
    record, before = archive['clone'](args.source.resolve(), workspace)
    saved, after, layouts, review, checks = publish(workspace, before)
    expected = {pos for _, plan in layouts for pos in plan['states']}
    changes = {p for p in before.model.blocks.keys() | after.model.blocks.keys() if before.model.get(p)!=after.model.get(p)}
    assert changes == expected and len(changes) == 30 and after.walls == before.walls
    replay = convention_replays(before, after, layouts[0][0])
    previous = read(args.runtime.resolve())['interiors']['checks']
    access = verify_detail_access(after.model, after.context['start'], previous)
    assert len(access['stops']) == 8
    native_report = original_oracle(args.server_jar.resolve(), workspace, after, access)
    for work in (before, after):
        x,y,z = next(view['eye'] for view in VIEWS if view['id'] == 'inside')
        assert _Space(work.model).standing((x, y-1.62, z))
    views = finish['compare'](workspace, before, after, VIEWS)
    write_json(workspace/'trial.json', dict(source=saved['source'], source_sha256=saved['source_sha256'],
               original_sha256=record['source_sha256'], changes=len(changes), panel_checks=checks,
               deliberate_failures=replay, operating_stops=access, vanilla=native_report,
               convolution=convolution(workspace, before, after), technical_review=review, views=views))
    print(workspace/'trial.json')


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--source', type=Path, required=True)
    cli.add_argument('--runtime', type=Path, required=True)
    cli.add_argument('--server-jar', type=Path, required=True)
    cli.add_argument('--output', type=Path, required=True)
    run(cli.parse_args())
