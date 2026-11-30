"""Fit, compare and publish the archive entrance landing in its actual setting."""
import argparse
import hashlib
from pathlib import Path
import runpy
import tempfile

fixtures = runpy.run_path(str(Path(__file__).with_name('detail-engine-fixture-support.py')))
archive, native, finish, write_json = (fixtures[k] for k in ('archive','native','finish','write_json'))
ceiling = runpy.run_path(str(Path(__file__).with_name('detail-engine-archive-ceiling.py')))
Trial, WorkingModel, box, read = (archive[k] for k in ('Trial','WorkingModel','box','read'))

from detail_fixture import render_source
from nbt_assembly import Volume
from nbt_building.detail_door_hood import compile_door_hood, verify_door_hood
from nbt_building.detail_lighting import compile_pendant_detail
from nbt_building.detail_search import search_bound_details
from nbt_building.pendants import pendant_lights_plan
from nbt_collision import _Space, check_routes
from nbt_composition.working_model import value_at
from nbt_refine import save_master
from nbt_review.detail_diagnostics import compare_detail


STREET = dict(id='entry_street',role='沿街斜看平台、门柱和雨眉',eye=[10.2,5.7,-2],
              target=[15.5,3.7,4.8],fov=49,lighting_options=dict(emissive_scale=.5))
DECK = dict(id='entry_deck',role='从原门前平台看向主廊',eye=[15.5,3.62,4.5],
             target=[15.5,3.7,8],fov=85,lighting_options=dict(emissive_scale=.5))
SHELL = [[13,0,1],[17,7,6]]
READ = [[11,0,0],[19,9,8]]
CHOICES = {
    'compact': dict(apron=2,tread_depth=1,materials=dict(path='polished_andesite')),
    'deep_tread': dict(apron=1,tread_depth=2,materials=dict(path='polished_deepslate')),
}


def edit_candidates(before):
    opening = dict(opening=[[14,2,6],[16,5,6]],face='north',projection=2)
    plans = {key:dict(opening,landing=detail) for key,detail in CHOICES.items()}
    written = {tuple(pos) for spec in plans.values() for pos,_ in compile_door_hood(spec)['blocks']}
    occupied = [list(p) for p in sorted(written) if before.model.get(p)!='minecraft:air']
    search = search_bound_details(before,dict(
        nodes=[dict(id='entry',box=SHELL,replace=occupied,
                    variants=[dict(id=key,door_hood=row) for key,row in plans.items()])],
        read_boxes=[READ],hosts=dict(inside=[[14,1,7],[16,1,7]]),
        contacts=[dict(part='entry',target='inside',face='south')]))
    candidates = {row['choices']['entry']:row for row in search['candidates']}
    assert candidates.keys()==plans.keys(), search['issues']
    drafts = {}
    for key, candidate in candidates.items():
        model = Volume(before.model.size)
        model.blocks = dict(before.model.blocks)
        patches = list(candidate['patches'])
        walls = set(before.walls)
        for row in patches:
            p = tuple(row['pos'])
            model.put(p,row['after'][0])
            if row['after'][1]:
                walls.add(p)
            else:
                walls.discard(p)
        hood, = candidate['door_hood_checks']
        lighting = dict(fixtures=[dict(mount=pos,drop=0) for pos in hood['landing']['sconce_mounts']],
                        min_clearance=1.5)
        detail = compile_pendant_detail(lighting)
        lamps, _ = pendant_lights_plan(model,detail['operation'])
        for p, value in lamps:
            patches.append(dict(pos=list(p),before=value_at(before.model,before.walls,p),after=[value,False]))
            model.put(p,value)
        patches.sort(key=lambda row: row['pos'])
        drafts[key] = dict(model=model,walls=walls,patches=patches,hood=hood['landing'],lighting=lighting)
    return plans,drafts


def publish(workspace,before,spec,alternative):
    trial = Trial(workspace)
    trial.parent_hash = before.source_sha256
    trial.call('create',mode='text_only',task='折岸档案廊门前平台、双半格踏面与柱灯')
    read_box, writes = box(*READ), box(*SHELL)
    trial.call('bind_baseline',run_revision=1,source=str(before.source),source_sha256=trial.parent_hash,
               spaces=[dict(id='entry',purpose='外平台至门廊',box=read_box)])
    root = trial.claim('root','档案廊整体负责人')
    trial.call('heartbeat',ttl_seconds=600,**root)
    trial.issue(root,dict(id='front',write_boxes=[writes],read_boxes=[read_box]))
    lead = trial.claim('front','外部负责人')
    trial.call('heartbeat',ttl_seconds=600,**lead)
    leaf = dict(id='landing',write_boxes=[writes],read_boxes=[read_box],expected_views=[STREET['id']],
                components=[dict(id='approach',intent='双半格踏面连接门槛，灯设于边柱前',position=[15,1,4])],
                detail_checks=[dict(id='hood',door_hood=spec),
                               dict(id='lights',pendant_lights=alternative['lighting'])])
    trial.issue(lead,leaf)
    receipt, review = ceiling['submit'](workspace,trial,leaf,alternative['patches'],camera_view=STREET,
                                          review_note='复核门廊接地、两级踏面、中央净空和两端柱灯。')
    picked = trial.select(receipt)
    merge = trial.call('plan_merge',**trial.merge_params(root,picked))
    saved = trial.call('save_draft',**trial.merge_params(root,picked),merge_sha256=merge['merge_sha256'],
                       technical_trial='pending_visual_review')
    assert not saved['approval_created']
    after = WorkingModel.open(workspace,saved['source'],source_sha256=saved['source_sha256'])
    assert merge['model_sha256']==after.validate()['model_sha256']
    return after,review,merge['validation']


def measurement(workspace,before,after):
    camera = workspace/'entry-orthographic.json'
    write_json(camera,[dict(id='entry',role='正交门廊深度',eye=[15.5,8,-9],target=[15.5,3.5,5],
                            projection='orthographic',ortho_height=19)])
    frames = {label:render_source(workspace,work.source,camera,workspace/f'entry-depth-{label}',size=(480,360))
              for label,work in (('before',before),('after',after))}
    result = compare_detail(workspace,dict(reference=frames['before'],candidate=frames['after'],view='entry',
                            output='nbt_models/_workspaces/reference-reviews/entry-depth',
                            regions=[dict(id='threshold',bounds=SHELL)]))
    return dict(report=result['report'],report_sha256=result['report_sha256'],regions=result['regions'])


def option_views(workspace,drafts):
    camera = workspace/'options-camera.json'
    write_json(camera,[STREET])
    artifacts = {}
    for key,row in drafts.items():
        source = workspace/f'{key}.snbt'
        save_master(source,row['model'],row['walls'])
        folder = workspace/f'option-{key}'
        finish['render'](workspace,source,folder,camera)
        manifest = read(folder/'render_manifest.json')
        assert manifest['status']=='complete' and manifest['source_sha256']==finish['sha'](source)
        artifacts[key] = dict(image=str(folder/(STREET['id']+'.png')),landing=row['hood'],edits=len(row['patches']))
    return artifacts


def check_game(bundle,workspace,after,record,landing):
    origin = landing['poses'][0]
    final = after.context['targets']['counter']
    arrival = check_routes(after.model,origin,{'desk':final})
    assert arrival['passed']
    walk = arrival['targets'][0]['path']
    oracle = native['oracle']
    assert hashlib.sha1(bundle.read_bytes()).hexdigest()==oracle['BUNDLE_SHA1']
    with tempfile.TemporaryDirectory(prefix='entry-native-',dir=workspace) as staging:
        stage = Path(staging)
        oracle['unpack_server'](bundle,stage)
        native_boxes = native['NativeBoxes'](native['probe'](after.model,stage))
        stops = native['saved_paths'](after,record)
        for _,width,path in stops:
            assert native_boxes.replay(path,width) is None
        for row in landing['paths']:
            assert native_boxes.replay(row['points'],row['clearance_width']) is None
        assert native_boxes.replay(walk,.6) is None
        lamps = fixtures['native_lamps'](after.model,stage)
        lamps_at_entry = [tuple(x-d for x,d in zip(p,(0,1,0))) for p in landing['sconce_mounts']]
        assert all(lamps[p] for p in lamps_at_entry)
    return dict(old_routes=len(stops),entry_paths=len(landing['paths']),arrival_segments=len(walk)-1,
                sconces=[list(p) for p in lamps_at_entry],arrival_path=walk)


def run(args):
    workspace = args.output.resolve()
    workspace.mkdir(parents=True)
    base_record,before = archive['clone'](args.source.resolve(),workspace)
    specs,drafts = edit_candidates(before)
    options = option_views(workspace,drafts)
    chosen = drafts[args.choose]
    after,review,proof = publish(workspace,before,specs[args.choose],chosen)
    assert after.model.fingerprint()==chosen['model'].fingerprint() and after.walls==chosen['walls']
    changes = {p for p in before.model.blocks.keys() | after.model.blocks.keys()
               if before.model.get(p)!=after.model.get(p)}
    assert changes=={tuple(row['pos']) for row in chosen['patches']}
    for work in (before,after):
        assert _Space(work.model).standing([DECK['eye'][0],DECK['eye'][1]-1.62,DECK['eye'][2]])
    landing = next(row['landing'] for row in proof['detail_checks'] if row['kind']=='door_hood')
    assert landing==chosen['hood']
    bad = Volume(after.model.size)
    bad.blocks = dict(after.model.blocks)
    for x in range(13,18):
        bad.put((x,1,3),'air')
    _, lost = verify_door_hood(bad,compile_door_hood(specs[args.choose]))
    assert lost['code']=='DOOR_LANDING_ROUTE_FAILED'
    support = after.support_audit(limit=100)
    assert support['status']=='passed',support
    world = check_game(args.server_jar.resolve(),workspace,after,base_record,landing)
    overview = next(row for row in finish['VIEWS'] if row['id']=='overview_entry')
    views = finish['compare'](workspace,before,after,[STREET,DECK,overview])
    depth = measurement(workspace,before,after)
    foot = landing['poses'][0]
    camera = workspace/'arrival-camera.json'
    write_json(camera,[dict(id='new_arrival',role='从新增低平台走向门廊',
                    eye=[foot[0],foot[1]+1.62,foot[2]],target=[15.5,4.2,6.5],fov=76)])
    folder = workspace/'arrival-view'
    finish['render'](workspace,after.source,folder,camera)
    manifest = folder/'render_manifest.json'
    payload = read(manifest)
    assert payload['status']=='complete' and payload['source_sha256']==after.source_sha256
    arrival = dict(manifest=str(manifest),sha256=finish['sha'](manifest),image=str(folder/'new_arrival.png'))
    write_json(workspace/'trial.json',dict(source=after.source.relative_to(workspace).as_posix(),
               source_sha256=after.source_sha256,previous_sha256=base_record['source_sha256'],
               selected=base_record['selected'],operating_stops=base_record['operating_stops'],
               selected_entry=args.choose,options=options,changed_blocks=len(changes),landing=landing,
               support=support,native=world,controlled_missing_tread=lost,monitor=review,
               fixture_support=proof.get('fixture_support'),views=views,convolution=depth,arrival_view=arrival))
    print(workspace/'trial.json')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('source','output','server-jar'):
        parser.add_argument('--'+key,type=Path,required=True)
    parser.add_argument('--choose',choices=tuple(CHOICES),default='deep_tread')
    run(parser.parse_args())
