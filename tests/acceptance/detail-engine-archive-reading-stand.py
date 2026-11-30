"""Compare archive reading stations through search, monitoring and vanilla outlines."""
import argparse
import hashlib
from itertools import product
from pathlib import Path
import runpy
import tempfile

valley = runpy.run_path(str(Path(__file__).with_name('detail-engine-archive-valley.py')))
lower, roof, native, archive, finish = (valley[k] for k in ('lower','roof','native','archive','finish'))
Trial, WorkingModel, box, write_json = (archive[k] for k in ('Trial','WorkingModel','box','write_json'))

from detail_fixture import render_source
from nbt_review.detail_diagnostics import compare_detail
from nbt_assembly import Volume
from nbt_building.detail_reading import compile_reading_bay
from nbt_building.detail_requirements import verify_detail_access
from nbt_building.detail_search import search_bound_details
from nbt_building.intent import visible_location
from nbt_collision import _Space, check_routes, fixture_outline_boxes


READING = next(row for row in finish['VIEWS'] if row['id'] == 'reading')


def alternatives(work):
    item = lower['furnishings']()[0][1][0]
    item['host'] = [[13,1,17],[17,1,20]]
    _, request = archive['plan'](item)
    node, = request['nodes']
    node['variants'] = [dict(id=end, reading_bay=item['recipe'] | {'lectern_end':end}) for end in ('start','end')]
    node['replace'] = [compile_reading_bay(row['reading_bay'])['lectern']['position'] for row in node['variants']]
    request['read_boxes'] = [item['read']]
    result = search_bound_details(work, request)
    assert len(result['candidates']) == 2, result['issues']
    options = {}
    for candidate in result['candidates']:
        proof, = candidate['reading_clearance']
        fixture = proof['lectern']
        x,y,z = fixture['position']
        end = 'start' if x == item['recipe']['start'][0] else 'end'
        model = Volume(work.model.size)
        model.blocks = dict(work.model.blocks)
        for row in candidate['patches']:
            model.put(row['pos'],row['after'][0])
        feet = [x+.5,2.,19.]
        eye = [feet[0],feet[1]+1.62,feet[2]]
        # Aim at the front edge of the upper surface, not the full voxel.
        target = [x+.5,y+.73,z+.1]
        hallway = visible_location(model, READING['eye'], target, READING['target'], READING['fov'])
        facing = visible_location(model, eye, target, target, 68)
        space = _Space(model)
        assert space.standing(feet) and facing['blocker'] == fixture['position'] and not facing['uncertain']
        routes = check_routes(model, work.context['start'], {end:feet})
        assert routes['passed']
        options[end] = dict(fixture=fixture, feet=feet, eye=eye, target=target,
                            hallway=hallway, facing=facing, candidate=candidate,
                            route=routes['targets'][0]['path'])
    return item, options


def publish(workspace, before, item, chosen, camera):
    whole = box((0,0,0), tuple(n-1 for n in before.model.size))
    trial = Trial(workspace)
    trial.parent_hash = before.source_sha256
    trial.call('create', mode='text_only', task='折岸档案廊窗边桌端查阅位')
    trial.call('bind_baseline', run_revision=1, source=str(before.source), source_sha256=trial.parent_hash,
               spaces=[dict(id='reading_room', purpose='窗边阅览与查阅台', box=whole)])
    root = trial.claim('root', '档案廊整体负责人')
    trial.call('heartbeat', ttl_seconds=600, **root)
    trial.issue(root, dict(id='interior', write_boxes=[whole], read_boxes=[whole]))
    designer = trial.claim('interior', '室内负责人')
    trial.call('heartbeat', ttl_seconds=600, **designer)
    spec, _ = archive['plan'](item)
    spec['expected_views'] = [camera['id']]
    trial.issue(designer, spec)
    candidate, review = roof['ceiling']['submit'](workspace, trial, spec, chosen['candidate']['patches'],
                                         camera_view=camera, review_note='核对台端实体支座、板面朝向与窗边实脚位。')
    selected = trial.select(candidate)
    merge = trial.call('plan_merge', **trial.merge_params(root, selected))
    saved = trial.call('save_draft', **trial.merge_params(root, selected), merge_sha256=merge['merge_sha256'],
                       technical_trial='pending_visual_review')
    assert not saved['approval_created']
    after = WorkingModel.open(workspace, saved['source'], source_sha256=saved['source_sha256'])
    assert after.validate()['model_sha256'] == merge['model_sha256']
    return after, review, merge['validation']['detail_checks']


def union_match(a, b):
    cuts = [sorted({row[i] for row in a+b} | {row[i+3] for row in a+b}) for i in range(3)]
    mids = [( (lo+hi)/2 for lo,hi in zip(axis,axis[1:]) ) for axis in cuts]

    def inside(point, boxes):
        return any(all(row[i] < value < row[i+3] for i,value in enumerate(point)) for row in boxes)

    return all(inside(p,a) == inside(p,b) for p in product(*mids))


def check_native(bundle, workspace, after, selected):
    oracle = native['oracle']
    assert hashlib.sha1(bundle.read_bytes()).hexdigest() == oracle['BUNDLE_SHA1']
    with tempfile.TemporaryDirectory(prefix='reading-outlines-', dir=workspace) as stage:
        stage = Path(stage)
        oracle['unpack_server'](bundle,stage)
        states = [f'lectern[facing={face},powered={powered},has_book={book}]'
                  for face,powered,book in product(('north','east','south','west'),('true','false'),('true','false'))]
        payload = ''.join(f'{i*2}\t0\t0\t{value}\n' for i,value in enumerate(states))
        result = oracle['run_java_probe'](payload,stage,native['PROBE'],'--outline')
        checked = set()
        for line in result.splitlines():
            if '\t' not in line:
                continue
            x,_,_,*raw = line.split('\t')
            index = int(x)//2
            values = tuple(map(float,raw))
            boxes = tuple(values[i:i+6] for i in range(0,len(values),6))
            assert union_match(fixture_outline_boxes(states[index]),boxes), states[index]
            checked.add(index)
        assert len(checked) == len(states)
        collision = native['NativeBoxes'](native['probe'](after.model,stage))
        assert collision.replay(selected['route'],.6) is None
    return dict(outline_states=len(checked), independent_path_segments=len(selected['route'])-1)


def measure_desk(workspace, before, after):
    camera = workspace/'desk-orthographic.json'
    write_json(camera, [dict(id='desk', role='正交复核桌端起伏', eye=[15,15,20], target=[15,3,20],
                             up=[0,0,-1], projection='orthographic', ortho_height=19,
                             cuts=[dict(axis='y', position=5, removed_side='above')])])
    frames = {label: render_source(workspace, model.source, camera, workspace/f'desk-geometry-{label}',
                                  size=(480,360)) for label,model in (('before',before),('after',after))}
    report = compare_detail(workspace, dict(reference=frames['before'], candidate=frames['after'], view='desk',
                   output='nbt_models/_workspaces/reference-reviews/reading-desk',
                   regions=[dict(id='desk', bounds=[[13,2,19],[17,4,20]])]))
    return dict(report=report['report'], report_sha256=report['report_sha256'], regions=report['regions'])


def run(args):
    workspace = args.output.resolve()
    workspace.mkdir(parents=True)
    record,before = archive['clone'](args.source.resolve(),workspace)
    item, options = alternatives(before)
    selected = options[args.end]
    item['recipe'] |= {'lectern_end':args.end}
    action = dict(id='at_desk', role='站在窗边操作带看桌端', eye=selected['eye'],
                  target=selected['target'], fov=68, lighting_options=dict(emissive_scale=.5))
    views = [READING,action,finish['VIEWS'][0]]
    after, monitor, checks = publish(workspace,before,item,selected,action)
    p = tuple(selected['fixture']['position'])
    changed = {q for q in before.model.blocks.keys() | after.model.blocks.keys()
               if before.model.get(q) != after.model.get(q)}
    assert changed == {p} and before.walls == after.walls
    final_focus = visible_location(after.model,action['eye'],action['target'],action['target'],action['fov'])
    assert final_focus == selected['facing']
    prior = [dict(id=row['id'], feet=row['feet'], clearance_width=row.get('clearance_width',.6))
             for row in record['operating_stops']['stops'] if not row['id'].startswith('reading/')]
    remaining = [dict(package_id='prior',check='kept',use_stops=prior)]
    operating = verify_detail_access(after.model,after.context['start'],remaining+checks)
    assert len(operating['stops']) == 8
    assert native['saved_paths'](before,record) == native['saved_paths'](after,record)
    supports = after.support_audit()['counts']
    assert not supports['disconnected'] and not supports['unverified']
    _, _, footprint = finish['eave_footprint'](finish['ROOF_OUTLINE'], after.model.size)
    surface = roof['top_blocks'](after.model,footprint)
    lining = [(x,9,z) for x,z in surface if 'spruce_slab[type=top' in after.model.get((x,9,z))]
    game = lower['check_game'](args.server_jar.resolve(),workspace,after,record['operating_stops'],
                                [(x,3,17) for x in (14,15,16)],lining)
    game |= check_native(args.server_jar.resolve(),workspace,after,selected)
    measurements = measure_desk(workspace,before,after)
    images = finish['compare'](workspace,before,after,views)
    write_json(workspace/'trial.json',dict(source=after.source.relative_to(workspace).as_posix(),
               source_sha256=after.source_sha256, previous_sha256=record['source_sha256'],
               selected=record['selected'], chosen_end=args.end, operating_stops=record['operating_stops'],
               reading_checks=checks, options={key:{k:v for k,v in row.items() if k!='candidate'} for key,row in options.items()},
               support=supports, vanilla=game, supervision=monitor, convolution=measurements, views=images))
    print(workspace/'trial.json')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('source','output','server-jar'):
        parser.add_argument('--'+key,type=Path,required=True)
    parser.add_argument('--end',choices=('start','end'),default='end')
    run(parser.parse_args())
