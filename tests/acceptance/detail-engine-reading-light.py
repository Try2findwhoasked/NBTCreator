"""Select and install task lighting using exact Java 1.20.1 block-light evidence."""

import argparse
import csv
import hashlib
from pathlib import Path
import runpy
import tempfile

light = runpy.run_path(str(Path(__file__).with_name('detail-engine-native-light.py')))
hall = runpy.run_path(str(Path(__file__).with_name('detail-engine-reading-glazing.py')))
Trial, WorkingModel, box, read, sha, write_json = (
    hall[key] for key in ('Trial','WorkingModel','box','read','sha','write_json'))
from nbt_agent.protocol import ProtocolError
from nbt_assembly import Volume
from nbt_building.detail_lighting import compile_pendant_detail
from nbt_building.detail_requirements import enforce_detail_checks
from nbt_building.pendants import pendant_lights_plan
from nbt_collision import _Space, check_routes, PLAYER_WIDTH
from nbt_composition.working_model import value_at


OPTIONS = {
    'rear_move': ((22,),[(8,6,22)]),
    'two_moves': ((12,22),[(12,6,12),(8,6,22)]),
    'rear_add': ((),[(8,6,22)]),
    'lower_front_rear_add': ((12,),[(16,6,12),(8,6,22)]),
    'move_front_rear_add': ((12,),[(12,6,12),(8,6,22)]),
    'add_pair': ((),[(12,6,12),(8,6,22)]),
}
REQUIRED_EYES = ['near/near_desk','shelves/west']
VIEWS = [
    dict(id='reading',role='近侧阅览桌',eye=[16.5,3.62,12.5],target=[11,4.3,15],fov=81,
         lighting_options=dict(emissive_scale=.4)),
    dict(id='west',role='西侧书架取书区',eye=[12.5,3.62,18.5],target=[8.5,4.9,21.8],fov=74,
         lighting_options=dict(emissive_scale=.4)),
    dict(id='axis',role='主廊、阅览和书架的灯具关系',eye=[16.5,3.62,6.5],target=[16.5,6,19],fov=70,
         lighting_options=dict(emissive_scale=.4)),
    dict(id='west_night',role='同机位夜间预览',eye=[12.5,3.62,18.5],target=[8.5,4.9,21.8],fov=74,
         lighting='night',lighting_options=dict(emissive_scale=.5)),
]


def fixture(p):
    x,y,z = p
    return dict(mount=[x,10,z],drop=9-y)


def model_variant(model,retract,placements):
    trial = Volume(model.size)
    trial.blocks = dict(model.blocks)
    for z in retract:
        for y in range(7,10):
            point = (16,y,z)
            assert any(name in model.get(point) for name in ('lantern','chain'))
            trial.put(point,'air')
    changes,proof = pendant_lights_plan(trial,dict(kind='pendant_lights',lo=[5,1,6],hi=[28,10,22],
                            fixtures=[fixture(p) for p in placements],min_clearance=2.5))
    for pos,value in changes:
        trial.put(pos,value)
    return trial,proof['fixtures']


def gain(before, after, samples):
    diff = [after[pos][1]-before[pos][1] for pos in samples]
    return dict(samples=len(diff),increased=sum(v>0 for v in diff),decreased=sum(v<0 for v in diff),
                greatest_gain=max(diff), greatest_loss=min(0,min(diff)),
                mean=round(sum(diff)/len(diff),4))


def choose_layout(model,eyes,route_points,sampled,stage):
    positions = sorted(set(eyes.values())|route_points|sampled)
    before = light['measure'](model,positions,stage)
    options, readings = {}, {}
    for key,(retract,placements) in OPTIONS.items():
        candidate,geometry = model_variant(model,retract,placements)
        measured = light['measure'](candidate,positions,stage)
        readings[key] = measured
        eye = {name:measured[pos][1]-before[pos][1] for name,pos in eyes.items()}
        options[key] = dict(lamp_delta=len(placements)-len(retract),eye_delta=eye,
                            room=gain(before,measured,sampled),routes=gain(before,measured,route_points),
                            fixtures=geometry)
    legal = [key for key,opt in options.items()
             if all(opt['eye_delta'][target]>0 for target in REQUIRED_EYES)
             and not opt['room']['decreased'] and not opt['routes']['decreased']]
    assert legal, options
    selected = min(legal,key=lambda key:(options[key]['lamp_delta'],-options[key]['room']['mean'],key))
    return selected,options,before,readings[selected]


def leaf(key,placement):
    spec = dict(fixtures=[fixture(placement)],floor_y=1,min_clearance=2.5)
    effect = compile_pendant_detail(spec)
    x,y,z = placement
    owner = dict(id=key,write_boxes=[box([x,y,z],[x,9,z])],read_boxes=[box(*effect['read_box'])],
                 components=[dict(id=key+'_lamp',position=list(placement),intent='局部工作面照明')],
                 detail_checks=[dict(id='pendant',pendant_lights=spec)])
    return owner,effect


def publish(workspace,work,fittings):
    trial = Trial(workspace)
    trial.parent_hash = work.source_sha256
    whole = box((0,0,0),tuple(axis-1 for axis in work.model.size))
    trial.call('create',mode='text_only',task='栖雨阅览馆阅读桌与书架分区补灯')
    trial.call('bind_baseline',run_revision=1,source=str(work.source),source_sha256=trial.parent_hash,
               spaces=[dict(id='hall',purpose='阅览桌与书架分区照明',box=whole)])
    main = trial.claim('root','整体负责人')
    trial.call('heartbeat',ttl_seconds=600,**main)
    trial.issue(main,dict(id='lighting',write_boxes=[whole],read_boxes=[whole]))
    branch = trial.claim('lighting','室内灯具负责人')
    trial.call('heartbeat',ttl_seconds=600,**branch)
    layouts = [leaf(key,p) for key,p in zip(('reading','west'),fittings,strict=True)]
    trial.issue(branch,*(row for row,_ in layouts))
    results = []
    for index,(owner,effect) in enumerate(layouts):
        patches = [dict(pos=pos,before=value_at(work.model,work.walls,tuple(pos)),after=[value,False])
                   for pos,value in effect['blocks']]
        results.append(hall['glazing']['ceiling']['submit'](workspace,trial,owner,patches,camera_view=VIEWS[index]))
    selections = trial.select(*(row for row,_ in results))
    merge = trial.call('plan_merge',**trial.merge_params(main,selections))
    saved = trial.call('save_draft',**trial.merge_params(main,selections),merge_sha256=merge['merge_sha256'],
                       technical_trial='pending_visual_review')
    after = WorkingModel.open(workspace,saved['source'],source_sha256=saved['source_sha256'])
    assert not saved['approval_created'] and after.validate()['model_sha256']==merge['model_sha256']
    return saved,after,layouts,merge['validation']['detail_checks'],[trace for _,trace in results]


def controlled_losses(before, after, layout):
    leaf,effect = layout
    targets = [('mount',effect['mounts'][0],'PENDANT_GEOMETRY_FAILED'),
               ('chain',tuple(effect['blocks'][1][0]),'DETAIL_STATE_MISMATCH')]
    results = {}
    for name,pos,code in targets:
        test = Volume(after.model.size)
        test.blocks = dict(after.model.blocks)
        test.put(pos,'air')
        try:
            enforce_detail_checks(leaf,before.model,test)
        except ProtocolError as error:
            assert error.code=='DETAIL_CHECK_FAILED' and error.details['code']==code
            results[name] = dict(position=pos,proof=error.details)
        else:
            raise AssertionError(f'Pendant loss {name} went unnoticed')
    return results


def survival(model, stage):
    probes = light['native']
    request = ''.join(f'{x}\t{y}\t{z}\t{value}\n' for (x,y,z),value in model.blocks.items())
    answer = light['oracle']['run_java_probe'](request,stage,probes['PROBE'],'--lantern-survival')
    states = {}
    for line in answer.splitlines():
        if '\t' in line:
            x,y,z,status = line.split('\t')
            assert status in ('true','false')
            states[int(x),int(y),int(z)] = status=='true'
    return states


def run(args):
    workspace = args.output.resolve()
    workspace.mkdir(parents=True)
    _, before = hall['source_copy'](args.source.resolve(),workspace)
    incoming = read(args.source.resolve()/'trial.json')['source_sha256']
    audit = read(args.light_audit.resolve()/'trial.json')
    assert audit['model_sha256']['after']==incoming
    eyes = {tag:tuple(item['pos']) for tag,item in audit['operating_eye_samples'].items()}
    old = read(args.floor.resolve()/'route-audit.json')['after']
    route_points = {(int(x),int(y+1.62),int(z)) for row in old['targets'] for x,y,z in row['path']}
    sampled = set()
    source = args.light_audit.resolve()/audit['samples_csv']
    assert sha(source)==audit['samples_csv_sha256']
    with source.open(encoding='utf8') as input:
        for row in csv.DictReader(input):
            if int(row['y']) in (2,3,4):
                sampled.add(tuple(int(row[axis]) for axis in ('x','y','z')))
    server = args.server_jar.resolve()
    assert hashlib.sha1(server.read_bytes()).hexdigest() == light['oracle']['BUNDLE_SHA1']
    with tempfile.TemporaryDirectory(prefix='lamp-evidence-',dir=workspace) as temporary:
        stage = Path(temporary)
        light['oracle']['unpack_server'](server,stage)
        selection,options,basis,expected_light = choose_layout(before.model,eyes,route_points,sampled,stage)
        assert selection=='add_pair'
        _,fittings = OPTIONS[selection]
        saved,after,layouts,checks,traces = publish(workspace,before,fittings)
        assert before.walls==after.walls
        modified = {p for p in before.model.blocks.keys()|after.model.blocks.keys()
                    if before.model.get(p)!=after.model.get(p)}
        assert modified=={tuple(p) for _,effect in layouts for p,_ in effect['blocks']}
        assert len(modified)==8
        final = light['measure'](after.model,sorted(basis),stage,margin=2)
        assert final==expected_light
        assert all(final[p][0]==basis[p][0] for p in basis)
        assert gain(basis,final,sampled)==options[selection]['room']
        assert gain(basis,final,route_points)==options[selection]['routes']
        assert {name:final[pos][1]-basis[pos][1] for name,pos in eyes.items()}==options[selection]['eye_delta']
        forces = survival(after.model,stage)
        assert all(forces[p] for p in fittings)
        previous = survival(before.model,stage)
        assert {pos:forces[pos] for pos in previous}==previous
        collision = light['native']['NativeBoxes'](light['native']['probe'](after.model,stage))
        assert all(collision.replay(row['path'],PLAYER_WIDTH) is None for row in old['targets'])
    routes = check_routes(after.model,after.context['start'],{row['name']:row['feet'] for row in old['targets']})
    assert routes['passed'] and len(routes['targets'])==14
    assert {row['name']:row['path'] for row in routes['targets']}=={row['name']:row['path'] for row in old['targets']}
    for work in (before,after):
        for view in VIEWS:
            x,y,z = view['eye']
            assert _Space(work.model).standing((x,y-1.62,z)),view['id']
    views = hall['glazing']['finish']['compare'](workspace,before,after,VIEWS)
    grid = workspace/'samples.csv'
    with grid.open('x', newline='', encoding='utf8') as output:
        writer = csv.writer(output)
        writer.writerow(['x','y','z','room','route','before_sky','before_block','after_sky','after_block'])
        for point in sorted(basis):
            writer.writerow([*point,int(point in sampled),int(point in route_points),*basis[point],*final[point]])
    write_json(workspace/'trial.json',dict(source=saved['source'],source_sha256=saved['source_sha256'],
             previous_sha256=incoming,choice=selection,options=options,changes=len(modified),checks=checks,traces=traces,
             roles={name:dict(position=pos,before=basis[pos],after=final[pos]) for name,pos in eyes.items()},
             survival=dict(lanterns=len(forces),verified=sum(forces.values()),
             failed_positions=[pos for pos,status in forces.items() if not status]),
             controlled_failures=controlled_losses(before,after,layouts[0]),native_routes=len(routes['targets']),
             sky_unchanged=True,samples=dict(file=grid.name,sha256=sha(grid)),views=views))
    print(workspace/'trial.json')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('source','light-audit','floor','server-jar','output'):
        parser.add_argument('--'+name,type=Path,required=True)
    run(parser.parse_args())
