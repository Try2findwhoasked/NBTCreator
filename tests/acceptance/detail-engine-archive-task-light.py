"""Choose and save two coordinated archive lighting changes using native light measurements."""
import argparse
import csv
import hashlib
from math import floor
from pathlib import Path
import runpy
import tempfile

drain = runpy.run_path(str(Path(__file__).with_name('detail-engine-archive-rain-chain.py')))
light = runpy.run_path(str(Path(__file__).with_name('detail-engine-native-light.py')))
prior_lighting = runpy.run_path(str(Path(__file__).with_name('detail-engine-reading-light.py')))
archive, native, finish, write_json = (drain[k] for k in ('archive','native','finish','write_json'))
Trial, WorkingModel, box, sha = (archive[k] for k in ('Trial','WorkingModel','box','sha'))

from detail_fixture import render_source
from nbt_agent.protocol import ProtocolError
from nbt_assembly import Volume
from nbt_building.detail_lighting import compile_pendant_detail, verify_pendant_detail
from nbt_building.detail_requirements import enforce_detail_checks
from nbt_building.detail_search import search_bound_details
from nbt_building.wall_lamp import compile_wall_lamp, verify_wall_lamp
from nbt_collision import _Space, fixture_clearance_boxes
from nbt_composition.working_model import value_at
from nbt_model import AIR_NAMES
from nbt_review.detail_diagnostics import compare_detail


WEST_WRITE = [[7,5,13],[8,7,14]]
WEST_READ = [[6,1,13],[8,7,14]]
READ_WRITE = [[16,5,20],[16,8,23]]
DESK_READ = [[16,1,20],[16,8,23]]
READ_SCOPE = [[6,1,11],[17,8,25]]
RETIRE = ((16,6,20),(16,7,20))
ARM = dict(backing=[16,8,20],face='south',projection=1,drop=2)
REAR = dict(fixtures=[dict(mount=[16,8,23],drop=1)],floor_y=1)
VARIANTS = {
    'back_move': ('pendant_lights', REAR, RETIRE),
    'staggered': ('wall_lamp', ARM, RETIRE),
    'added': ('pendant_lights', REAR, ()),
}
COMPILE = {'wall_lamp':compile_wall_lamp,'pendant_lights':compile_pendant_detail}
VERIFY = {'wall_lamp':verify_wall_lamp,'pendant_lights':verify_pendant_detail}
WEST = dict(id='west',role='西侧高书架与窗下柜',eye=[12.5,3.62,17.5],target=[7.2,4.3,13.7],fov=78,
            lighting_options=dict(emissive_scale=.38))
READING = dict(id='reading',role='窗边桌与取书柜分区',eye=[12.5,3.62,21.5],
               target=[16,4.2,22.7],fov=78,lighting_options=dict(emissive_scale=.38))
STAFF = dict(id='service',role='朝借还区看室内照明层次',eye=[19.5,3.62,7.5],
             target=[24.8,4.2,11],fov=79,lighting_options=dict(emissive_scale=.38))
VIEWS = [WEST,READING,STAFF,dict(WEST,id='west_night',role='西侧取书区夜景',lighting='night'),
                           dict(READING,id='reading_night',role='阅览桌与取书柜夜景',lighting='night')]
EVIDENCE = [
    dict(id='west_arm',role='核对旧墙与新横臂',eye=[15,5.4,19],target=[7,5.2,14],
         projection='orthographic',ortho_height=17,lighting_options=dict(emissive_scale=0)),
    dict(id='desk_arm',role='核对旧梁与窗边灯臂',eye=[12,7,24],target=[16,5.6,21],
         projection='orthographic',ortho_height=17,lighting_options=dict(emissive_scale=0)),
]


def with_patch(before, patches):
    model = Volume(before.model.size)
    model.blocks = dict(before.model.blocks)
    for edit in patches:
        model.put(edit['pos'],edit['after'][0])
    return model


def west_options(before):
    specs = {f'z{z}_drop{drop}':dict(backing=[6,7,z],face='east',projection=2,drop=drop)
             for z in (13,14) for drop in (0,1)}
    node = dict(id='west',box=WEST_WRITE,variants=[dict(id=name,wall_lamp=spec)
                                                for name,spec in specs.items()])
    result = search_bound_details(before,dict(nodes=[node],hosts={'wall':[[6,7,13],[6,7,14]]},
                                 contacts=[dict(part='west',target='wall',face='west')],read_boxes=[WEST_READ]))
    candidates = {row['choices']['west']:row for row in result['candidates']}
    assert candidates.keys()==specs.keys(),result['issues']
    return specs,candidates


def named_samples(record):
    points = {row['id']:(floor(row['feet'][0]),floor(row['feet'][1]+1.62),floor(row['feet'][2]))
              for row in record['operating_stops']['stops']}
    points.update(reading_left=(14,3,19),reading_right=(16,3,19),
                  new_case=(15,3,23),case_front=(16,3,24))
    return points


def update_reading(before, start, name):
    kind,spec,retract = VARIANTS[name]
    effect = COMPILE[kind](spec)
    extra = [dict(pos=list(p),before=value_at(before.model,before.walls,p),after=['minecraft:air',False]) for p in retract]
    extra += [dict(pos=pos,before=value_at(before.model,before.walls,tuple(pos)),after=[value,False])
              for pos,value in effect['blocks']]
    assert all('lantern' in row['before'][0] or 'chain' in row['before'][0] for row in extra[:len(retract)])
    patches = sorted(start+extra,key=lambda row:row['pos'])
    model = with_patch(before,patches)
    proof, issue = VERIFY[kind](before.model,model,effect)
    assert not issue,issue
    return dict(model=model,patches=patches,light_delta=1+int(not retract),proof=proof,kind=kind,spec=spec)


def choose(before,record,stage,paths):
    poses = named_samples(record)
    route = {(floor(x),floor(y+1.62),floor(z)) for _,_,path in paths for x,y,z in path}
    zones = [((7,2,7),(17,4,25)),((19,2,7),(29,4,14))]
    room = {p for bounds in zones for p in light['coordinates'](bounds) if before.model.get(p) in AIR_NAMES}
    points = sorted(set(poses.values()) | route | room)
    basis = light['measure'](before.model,points,stage)
    west_specs,west_variants = west_options(before)
    fields, west_summary = {}, {}
    west_targets = ('shelves/shelves/west_case','shelves/shelves/window_base')
    for name,row in west_variants.items():
        levels = light['measure'](with_patch(before,row['patches']),points,stage)
        west_summary[name] = {key:levels[poses[key]][1] for key in west_targets}
    best = min(west_summary,key=lambda name:(-min(west_summary[name].values()),
                               -sum(west_summary[name].values()),name))
    assert best=='z14_drop1'
    options = {name:update_reading(before,west_variants[best]['patches'],name) for name in VARIANTS}
    evaluated = {}
    for name,row in options.items():
        field = light['measure'](row['model'],points,stage)
        eyes = {key:dict(position=p,before=basis[p],after=field[p]) for key,p in poses.items()}
        route_gain = prior_lighting['gain'](basis,field,route)
        room_gain = prior_lighting['gain'](basis,field,room)
        qualifies = (all(field[p][1]>=basis[p][1] for p in poses.values()) and not route_gain['decreased']
                     and field[poses['new_case']][1]>=basis[poses['new_case']][1]+2
                     and all(field[poses[key]][1]>basis[poses[key]][1] for key in west_targets))
        evaluated[name] = dict(eyes=eyes,room=room_gain,routes=route_gain,qualified=qualifies,
                               lamp_delta=row['light_delta'])
        fields[name] = field
    legal = [name for name,row in evaluated.items() if row['qualified']]
    assert legal,evaluated
    name = min(legal,key=lambda key:(evaluated[key]['lamp_delta'],-evaluated[key]['room']['mean'],key))
    assert name=='staggered',evaluated
    return name,west_specs[best],options[name],evaluated,west_summary,basis,fields[name],room,route


def publish(workspace,before,west,layout):
    whole = box((0,0,0),tuple(axis-1 for axis in before.model.size))
    trial = Trial(workspace)
    trial.parent_hash = before.source_sha256
    trial.call('create',mode='text_only',task='折岸档案廊西柜取书与窗边照明分区')
    trial.call('bind_baseline',run_revision=1,source=str(before.source),source_sha256=trial.parent_hash,
               spaces=[dict(id='archive',purpose='西柜、阅览桌与窗下书柜照明',box=whole)])
    lead = trial.claim('root','档案廊整体负责人')
    trial.call('heartbeat',ttl_seconds=600,**lead)
    zones = [box(*WEST_WRITE), box(*READ_WRITE)]
    read = box(*READ_SCOPE)
    trial.issue(lead,dict(id='lighting',write_boxes=zones,read_boxes=[read]))
    parent = trial.claim('lighting','照明负责人')
    trial.call('heartbeat',ttl_seconds=600,**parent)
    checks = [dict(id='west',wall_lamp=west),dict(id='reading',**{layout['kind']:layout['spec']})]
    components = [dict(id=key,position=area['lo'],intent='在原构件上核实灯臂与净空')
                  for key,area in zip(('west','reading'),zones,strict=True)]
    package = dict(id='task_lights',write_boxes=zones,read_boxes=[read],components=components,
                   expected_views=[row['id'] for row in EVIDENCE],detail_checks=checks)
    trial.issue(parent,package)
    leaf = trial.claim('task_lights','灯具节点负责人')
    trial.call('heartbeat',ttl_seconds=600,**leaf)
    tasks = [dict(id=key,components=[key],write_box=area,read_box=box(*local))
             for key,area,local in zip(('west','reading'),zones,(WEST_READ,DESK_READ),strict=True)]
    opened = trial.call('supervision_open',**leaf,tasks=tasks)
    actors = {row['participant']:row for row in opened['invitations']}
    patches = layout['patches']
    checkpoint = trial.selected(leaf,actors,dict(task_patches=dict(
        west=[row for row in patches if row['pos'][0]<10],
        reading=[row for row in patches if row['pos'][0]>=10])))
    camera = workspace/'supervision-cameras.json'
    write_json(camera,EVIDENCE)
    frames = {key:render_source(workspace,workspace/checkpoint[key]['source'],camera,
                                workspace/'monitored'/key,size=(512,320)) for key in ('baseline','candidate')}
    diagnostics = []
    for view,bounds in zip(EVIDENCE,(WEST_WRITE,READ_WRITE),strict=True):
        key = view['id']
        report = compare_detail(workspace,dict(reference=frames['baseline'],candidate=frames['candidate'],
             view=key,regions=[dict(id=key,bounds=bounds)],
             output='nbt_models/_workspaces/reference-reviews/'+key))
        diagnostics.append(dict(report=report['report'],sha256=report['report_sha256']))
    evidence = trial.call('supervision_evidence',**leaf,checkpoint_sha256=checkpoint['sha256'],manifests=frames,
                          diagnostics=diagnostics)
    review = trial.actor(actors['supervisor'],'supervision_review',checkpoint_sha256=checkpoint['sha256'],
                         evidence_sha256=evidence['sha256'],status='accepted',
                         note='复核两个现有支点、灯链、净空和使用侧。',findings=[])
    context = trial.call('context',**leaf)
    pages = [context['page_receipt']] + [trial.call('context',page=i,**leaf)['page_receipt']
                                       for i in range(1,context['pages'])]
    receipt = trial.call('submit',**leaf,read_sha256=context['read_sha256'],page_receipts=pages,patches=patches,
                         components=[dict(id=r['id'],status='complete') for r in components],
                         supervision_review_sha256=review['sha256'])
    candidates = trial.select(receipt)
    merge = trial.call('plan_merge',**trial.merge_params(lead,candidates))
    saved = trial.call('save_draft',**trial.merge_params(lead,candidates),merge_sha256=merge['merge_sha256'],
                       technical_trial='pending_visual_review')
    assert not saved['approval_created']
    after = WorkingModel.open(workspace,saved['source'],source_sha256=saved['source_sha256'])
    assert after.validate()['model_sha256']==merge['model_sha256']
    controls = Volume(after.model.size)
    controls.blocks = dict(after.model.blocks)
    controls.put(west['backing'],'air')
    try:
        enforce_detail_checks(package,before.model,controls)
    except ProtocolError as error:
        assert error.code=='DETAIL_CHECK_FAILED' and error.details['code']=='WALL_LAMP_UNBACKED'
        missing = error.details
    else:
        raise AssertionError('Removing wall-lamp backing did not invalidate the installation')
    return after,merge['validation']['detail_checks'],dict(evidence=evidence['sha256'],review=review['sha256'],
                                                          reports=diagnostics,missing=missing)


def run(args):
    workspace = args.output.resolve()
    workspace.mkdir(parents=True)
    record,before = archive['clone'](args.source.resolve(),workspace)
    paths = native['saved_paths'](before,record)
    paths.extend((key,row['width'],row['path']) for key,row in record['walks'].items())
    paths.append(('new_reading_case',.6,record['new_reading_path']))
    bundle = args.server_jar.resolve()
    oracle = light['oracle']
    assert hashlib.sha1(bundle.read_bytes()).hexdigest()==oracle['BUNDLE_SHA1']
    with tempfile.TemporaryDirectory(prefix='read-light-native-',dir=workspace) as temp:
        stage = Path(temp)
        oracle['unpack_server'](bundle,stage)
        name,west,choice,options,west_options_report,basis,expected,room,route = choose(before,record,stage,paths)
        after,checks,monitor = publish(workspace,before,west,choice)
        assert after.model.fingerprint()==choice['model'].fingerprint() and after.walls==before.walls
        measured = light['measure'](after.model,sorted(basis),stage,margin=2)
        assert measured==expected and all(basis[key][0]==measured[key][0] for key in basis)
        boxes = native['probe'](after.model,stage)
        collision = native['NativeBoxes'](boxes)
        assert all(collision.replay(path,width) is None for _,width,path in paths)
        native_mounts = prior_lighting['survival'](after.model,stage)
        new_lamps = {tuple(fixture['lantern']) for row in checks for fixture in row['fixtures']}
        assert len(new_lamps)==2 and all(native_mounts[p] for p in new_lamps)
        fitted = {tuple(row['pos']) for row in choice['patches'] if fixture_clearance_boxes(row['after'][0])}
        assert new_lamps <= fitted
        assert all(native['shape_relation'](after.model.get(p),boxes[p])=='fractional_exact' for p in fitted)
    assert after.support_audit()['status']=='passed'
    for view in VIEWS:
        x,y,z = view['eye']
        assert all(_Space(work.model).standing((x,y-1.62,z)) for work in (before,after)),view['id']
    images = finish['compare'](workspace,before,after,VIEWS)
    samples = workspace/'samples.csv'
    with samples.open('x',newline='',encoding='utf8') as stream:
        writer = csv.writer(stream)
        writer.writerow(['x','y','z','room','route','before_sky','before_block','after_sky','after_block'])
        for p in sorted(basis):
            writer.writerow([*p,int(p in room),int(p in route),*basis[p],*measured[p]])
    write_json(workspace/'trial.json',dict(source=after.source.relative_to(workspace).as_posix(),
               source_sha256=after.source_sha256,previous_sha256=record['source_sha256'],
               selected=record['selected'],operating_stops=record['operating_stops'],
               walks=record['walks'],new_reading_path=record['new_reading_path'],choice=name,
               west_options=west_options_report,west=west,options=options,checks=checks,
               routes=dict(count=len(paths),segments=sum(len(path)-1 for _,_,path in paths)),
               images=images,monitor=monitor,native_fixture_shapes=len(fitted),
               samples_csv=samples.name,samples_sha256=sha(samples)))
    print(workspace/'trial.json')


if __name__=='__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    for field in ('source','output','server-jar'):
        cli.add_argument('--'+field,type=Path,required=True)
    run(cli.parse_args())
