"""Check the archive's service sequence against actual Java 1.20.1 selection rays."""
import argparse
import hashlib
import math
from pathlib import Path
import runpy
import tempfile

previous = runpy.run_path(str(Path(__file__).with_name('detail-engine-archive-reading-stand.py')))
lower, roof, native, archive, finish = (previous[k] for k in ('lower','roof','native','archive','finish'))
Trial, WorkingModel, box, write_json = (archive[k] for k in ('Trial','WorkingModel','box','write_json'))

from nbt_assembly import Volume
from nbt_building.detail_counters import compile_counter_run
from nbt_building.detail_requirements import verify_detail_access
from nbt_building.detail_search import search_bound_details
from nbt_building.intent import trace_segment, visible_location
from nbt_collision import _Space, check_routes


STAFF = dict(id='staff_case', role='从柜员站位看三种后柜', eye=[25.5,3.62,11.5],
             target=[28,3.1,11.5], fov=72, lighting_options=dict(emissive_scale=.5))
FRONT = next(view for view in finish['VIEWS'] if view['id'] == 'counter')
ACTIVITY = ('returns','register','catalog')


def staff_paths(model, by_role):
    sequence = [[23.5,2,9.5],*(by_role[role] for role in ACTIVITY)]
    paths = []
    for index,(start,end) in enumerate(zip(sequence,sequence[1:])):
        report = check_routes(model,start,{ACTIVITY[index]:end})
        assert report['passed']
        paths.append(report['targets'][0]['path'])
    return paths


def layouts(work):
    item = lower['furnishings']()[0][0][0]
    item['host'] = [[22,1,9],[28,1,13]]
    _, request = archive['plan'](item)
    node, = request['nodes']
    layouts = {
        'returns_near_staff': ['archive','returns','register','catalog','archive'],
        'catalog_near_staff': ['archive','catalog','register','returns','archive'],
    }
    node['variants'] = [dict(id=key,counter_run=item['recipe'] | {'rear_case':dict(offset=6,bays=bays)})
                        for key,bays in layouts.items()]
    # These cells are the existing backbar, rather than free authoring scope.
    node['replace'] = [[28,y,z] for y in range(2,5) for z in range(9,14)
                       if work.model.get((28,y,z)) != 'minecraft:air']
    request['read_boxes'] = [item['read']]
    request['allow_material_variants'] = True
    original, *_ = node['variants']
    effect = compile_counter_run(original['counter_run'])
    stops = []
    for bay in effect['rear_case']['bays']:
        if 'fixture' not in bay:
            continue
        x,y,z = p = bay['fixture']
        offset = .73 if bay['role'] == 'register' else .55
        stops.append(dict(id=bay['role'], box=[p,p], face='west', feet=[26.5,2,z+.5],
                          start=[23.5,2,9.5], height=1.62, max_distance=2,
                          target_point=[x+.10,y+offset,z+.5], route_box=item['read']))
    request['use_stops'] += [dict(stop,part='counter') for stop in stops]
    search = search_bound_details(work,request)
    assert len(search['candidates']) == 2, search['issues']
    measured = {}
    candidates = {}
    for row in search['candidates']:
        model = Volume(work.model.size)
        model.blocks = dict(work.model.blocks)
        for patch in row['patches']:
            model.put(patch['pos'],patch['after'][0])
        near = 'barrel' in model.get((28,2,10))
        key = 'returns_near_staff' if near else 'catalog_near_staff'
        by_role = dict(returns=[26.5,2,10.5 if near else 12.5], register=[26.5,2,11.5],
                       catalog=[26.5,2,12.5 if near else 10.5])
        measured[key] = [len(path)-1 for path in staff_paths(model,by_role)]
        candidates[key] = row
    selected = min(measured, key=lambda key: (sum(measured[key]),key))
    assert selected == 'returns_near_staff'
    item['recipe'] = original['counter_run']
    item['stops'] += stops
    return item, stops, search, candidates[selected], measured


def publish(workspace, before, item, winner):
    whole = box((0,0,0), tuple(n-1 for n in before.model.size))
    trial = Trial(workspace)
    trial.parent_hash = before.source_sha256
    trial.call('create', mode='text_only', task='折岸档案廊后台归还、登记、分类')
    trial.call('bind_baseline', run_revision=1, source=str(before.source), source_sha256=trial.parent_hash,
               spaces=[dict(id='service_room', purpose='借还和分拣', box=whole)])
    root = trial.claim('root', '档案廊整体负责人')
    trial.call('heartbeat', ttl_seconds=600, **root)
    trial.issue(root, dict(id='interior', write_boxes=[whole], read_boxes=[whole]))
    designer = trial.claim('interior', '室内负责人')
    trial.call('heartbeat', ttl_seconds=600, **designer)
    leaf, _ = archive['plan'](item)
    leaf['expected_views'] = [STAFF['id']]
    trial.issue(designer, leaf)
    result, monitor = roof['ceiling']['submit'](workspace,trial,leaf,winner['patches'],camera_view=STAFF,
                                               review_note='核对低服务口、登记架实接、柜员使用侧和接近路线。')
    selected = trial.select(result)
    merged = trial.call('plan_merge', **trial.merge_params(root,selected))
    saved = trial.call('save_draft', **trial.merge_params(root,selected), merge_sha256=merged['merge_sha256'],
                       technical_trial='pending_visual_review')
    assert not saved['approval_created']
    after = WorkingModel.open(workspace,saved['source'],source_sha256=saved['source_sha256'])
    assert after.validate()['model_sha256'] == merged['model_sha256']
    return after, monitor, merged['validation']['detail_checks']


def native_rays(stage, model, queries):
    request = ''.join(f'{x}\t{y}\t{z}\t{state}\n' for (x,y,z),state in sorted(model.blocks.items()))
    request += ''.join('ray\t'+'\t'.join((name,*map(str,eye+target)))+'\n'
                       for name,eye,target in queries)
    raw = native['oracle']['run_java_probe'](request,stage,native['PROBE'],'--rays')
    result = {}
    for line in raw.splitlines():
        if '\t' not in line:
            continue
        key,*values = line.split('\t')
        if values == ['miss']:
            result[key] = None
        else:
            x,y,z,direction,*hit = values
            result[key] = dict(position=[int(x),int(y),int(z)],face=direction,hit=list(map(float,hit)))
    assert result.keys() == {row[0] for row in queries}
    return result



def native_fixture_matrix(stage):
    headings = dict(north=(0,-1), east=(1,0), south=(0,1), west=(-1,0))
    model, queries, expected = Volume((80,8,15)), [], {}
    fixtures = ('lectern','barrel','chiseled_bookshelf')
    for i,(kind,face) in enumerate((kind,face) for kind in fixtures for face in headings):
        x,y,z = 4+6*i,3,8
        dx,dz = headings[face]
        model.put((x,y,z),f'{kind}[facing={face}]')
        eye = [x+.5+2*dx,y+.62,z+.5+2*dz]
        aim = [x+.5+.4*dx,y+(.73 if kind=='lectern' else .55),z+.5+.4*dz]
        key = f'{kind}/{face}'
        queries.append((key,eye,aim))
        expected[key] = ([x,y,z],face,trace_segment(model,eye,aim,through_glass=False))
    native_hits = native_rays(stage,model,queries)
    for key,hit in native_hits.items():
        pos,face,python = expected[key]
        assert not python['uncertain'] and hit['position']==python['blocker']==pos
        assert hit['face']==python['hit_face']==face
        assert math.dist(hit['hit'],python['hit_position'])<1e-8
    return len(native_hits)


def run(args):
    source,workspace = args.source.resolve(),args.output.resolve()
    workspace.mkdir(parents=True)
    before_record,before = archive['clone'](source,workspace)
    setup,stops,search,winner,measured = layouts(before)
    after,monitor,checks = publish(workspace,before,setup,winner)
    footprint_changes = {p for p in before.model.blocks.keys() | after.model.blocks.keys()
                         if before.model.get(p) != after.model.get(p)}
    assert footprint_changes == {tuple(row['pos']) for row in winner['patches']}
    assert all(x==28 for x,_,_ in footprint_changes) and before.walls==after.walls
    assert native['saved_paths'](before,before_record) == native['saved_paths'](after,before_record)
    support = after.support_audit()['counts']
    assert not support['disconnected'] and not support['unverified']

    # Retain other rooms' original proof IDs when extending the whole-building check.
    previous_groups = {}
    for stop in before_record['operating_stops']['stops']:
        package,check,key = stop['id'].split('/',2)
        if package!='counter':
            previous_groups.setdefault((package,check),[]).append(dict(stop,id=key))
    other = [dict(package_id=package,check=check,use_stops=rows)
             for (package,check),rows in previous_groups.items()]
    operating = verify_detail_access(after.model,after.context['start'],other+checks)
    recorded = {row['id']:row for row in checks[0]['use_stops'] if row.get('scope')=='fixture_outline'}
    assert set(recorded)==set(ACTIVITY)
    pose_by_role = {row['id']:row['feet'] for row in stops}
    paths = staff_paths(after.model,pose_by_role)
    assert [len(path)-1 for path in paths] == measured['returns_near_staff']
    eye_rays = [(row['id'],[row['feet'][0],row['feet'][1]+row['height'],row['feet'][2]],row['target_point'])
                for row in stops]

    oracle = native['oracle']
    bundle = args.server_jar.resolve()
    assert hashlib.sha1(bundle.read_bytes()).hexdigest()==oracle['BUNDLE_SHA1']
    with tempfile.TemporaryDirectory(prefix='service-native-',dir=workspace) as staging:
        stage = Path(staging)
        oracle['unpack_server'](bundle,stage)
        matrix_cases = native_fixture_matrix(stage)
        actual = native_rays(stage,after.model,eye_rays)
        for key,row in recorded.items():
            proof = actual[key]
            assert (proof['position'],proof['face'])==(row['hit_block'],row['hit_face'])
            assert math.dist(proof['hit'],row['hit_position'])<1e-8
        blocked = Volume(after.model.size)
        blocked.blocks = dict(after.model.blocks)
        p = (27,3,11)
        assert blocked.get(p)=='minecraft:air'
        blocked.put(p,'glass')
        reg, = [ray for ray in eye_rays if ray[0]=='register']
        reject = native_rays(stage,blocked,[reg])['register']
        trace = trace_segment(blocked,reg[1],reg[2],through_glass=False)
        view = visible_location(blocked,reg[1],reg[2],reg[2],60)
        assert reject['position']==trace['blocker']==list(p) and view['blocker']==recorded['register']['hit_block']
        direct = native['saved_paths'](after,dict(operating_stops=operating))
        collisions = native['NativeBoxes'](native['probe'](after.model,stage))
        assert all(collisions.replay(path,width) is None for _,width,path in direct)
        assert all(collisions.replay(path,.6) is None for path in paths)
    for work in (before,after):
        assert _Space(work.model).standing((25.5,2,11.5))
    views = finish['compare'](workspace,before,after,[STAFF,FRONT,finish['VIEWS'][0]])
    write_json(workspace/'trial.json',dict(source=after.source.relative_to(workspace).as_posix(),
               source_sha256=after.source_sha256,previous_sha256=before_record['source_sha256'],
               selected=before_record['selected'],support=support,operating_stops=operating,
               chosen_case=setup['recipe']['rear_case'], alternatives=search['generated_counters'],
               patch_count=len(footprint_changes), fixture_hits=recorded, vanilla_hits=actual, vanilla_fixture_matrix=matrix_cases,
               glass_control=reject, routes=len(direct), staff_legs=measured,
               supervision=monitor,views=views))
    print(workspace/'trial.json')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('source','output','server-jar'):
        parser.add_argument('--'+key,type=Path,required=True)
    run(parser.parse_args())
