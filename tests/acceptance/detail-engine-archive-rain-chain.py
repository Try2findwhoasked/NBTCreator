"""Fit and review one real eave rain chain on the complete archive."""
import argparse
import hashlib
from pathlib import Path
import runpy
import tempfile

fixture = runpy.run_path(str(Path(__file__).with_name('detail-engine-archive-edge-guard.py')))
archive, native, finish, write_json = (fixture[key] for key in ('archive','native','finish','write_json'))
Trial, WorkingModel, box, sha = (archive[key] for key in ('Trial','WorkingModel','box','sha'))

from detail_fixture import render_source
from nbt_agent.protocol import ProtocolError
from nbt_assembly import Volume
from nbt_building.detail_requirements import enforce_detail_checks
from nbt_building.detail_search import search_bound_details
from nbt_building.rain_chain import compile_rain_chain
from nbt_collision import _Space, fixture_outline_boxes
from nbt_refine import save_master
from nbt_review.detail_diagnostics import compare_detail


WRITE = [[20,2,22],[20,9,26]]
READ = [[19,1,22],[20,9,26]]
HOST = [[19,8,22],[19,9,26]]
GUTTER = [[20,9,22],[20,9,26]]
SITES = dict(recessed=25,end=26)
CLOSE = dict(id='rain',role='凹庭西檐的铜沿、雨链与集水盆',eye=[27.5,6.8,31.5],
             target=[20,5.7,24.8],fov=53,lighting_options=dict(emissive_scale=.5))
WALK = dict(id='court_walk',role='从原庭院走道看落水位置',eye=[23.5,3.62,27.5],
            target=[20.2,4.6,24.8],fov=80,lighting_options=dict(emissive_scale=.5))
ROOF = dict(id='roof',role='低坡屋面与铜色檐边',eye=[30,21,35],target=[17,7.2,20],fov=55)
WHOLE = dict(id='whole',role='折岸档案廊整栋与凹庭',eye=[48,24,44],target=[18,4,15],fov=46)
EVIDENCE = [
    dict(id='rain_face',role='正交复查立链与盆脚',eye=[39,6.3,31],target=[20,5.4,24.5],
         projection='orthographic',ortho_height=17),
    dict(id='rain_head',role='从檐沿上方复查铜带',eye=[30,17,30],target=[20,6.5,24.4],
         projection='orthographic',ortho_height=17),
]


def choose_options(before):
    specs = {name:dict(gutter=GUTTER,mouth=[20,9,z],floor_y=1,face='east') for name,z in SITES.items()}
    node = dict(id='drain',box=WRITE,replace=[list(p) for p in compile_rain_chain(specs['end'])['gutter']],
                variants=[dict(id=name,rain_chain=spec) for name,spec in specs.items()])
    response = search_bound_details(before,dict(nodes=[node],read_boxes=[READ],hosts={'beam':HOST},
                                contacts=[dict(part='drain',target='beam',face='west')]))
    candidates = {row['choices']['drain']:row for row in response['candidates']}
    assert candidates.keys()==specs.keys(),response['issues']
    assert all(len(row['patches'])==12 for row in candidates.values())
    return specs,candidates


def preview(workspace,before,candidates):
    camera = workspace/'option-camera.json'
    write_json(camera,[CLOSE,ROOF])
    renders = {}
    for key,option in candidates.items():
        source,output = workspace/f'{key}.snbt',workspace/f'option-{key}'
        save_master(source,fixture['model_with'](before,option),before.walls)
        archive['render'](workspace,source,output,camera)
        renders[key] = dict(image=str(output/'rain.png'),source_sha256=sha(source))
    return renders


def publish(workspace,before,spec,choice):
    trial = Trial(workspace)
    trial.parent_hash = before.source_sha256
    trial.call('create',mode='text_only',task='折岸档案廊西檐静态落水构造')
    site,read = box(*WRITE),box(*READ)
    trial.call('bind_baseline',run_revision=1,source=str(before.source),source_sha256=trial.parent_hash,
               spaces=[dict(id='drainage',purpose='平檐铜沿与集水位置',box=read)])
    root = trial.claim('root','档案廊整体负责人')
    trial.call('heartbeat',ttl_seconds=600,**root)
    trial.issue(root,dict(id='eave',write_boxes=[site],read_boxes=[read]))
    owner = trial.claim('eave','檐口负责人')
    trial.call('heartbeat',ttl_seconds=600,**owner)
    components = [dict(id='drain',intent='落水铜沿、实接挂点和收水盆',position=spec['mouth'])]
    package = dict(id='rain_chain',write_boxes=[site],read_boxes=[read],components=components,
                   expected_views=[row['id'] for row in EVIDENCE],detail_checks=[dict(id='assembly',rain_chain=spec)])
    trial.issue(owner,package)
    leaf = trial.claim('rain_chain','落水节点负责人')
    trial.call('heartbeat',ttl_seconds=600,**leaf)
    opened = trial.call('supervision_open',**leaf,tasks=[dict(id='drain',components=['drain'],
                        write_box=site,read_box=read)])
    actors = {r['participant']:r for r in opened['invitations']}
    checkpoint = trial.selected(leaf,actors,dict(task_patches={'drain':choice['patches']}))
    camera = workspace/'supervision-cameras.json'
    write_json(camera,EVIDENCE)
    bindings = {key:render_source(workspace,workspace/checkpoint[key]['source'],camera,
                                  workspace/'monitored'/key,size=(512,320)) for key in ('baseline','candidate')}
    reports = []
    for view in EVIDENCE:
        key = view['id']
        report = compare_detail(workspace,dict(reference=bindings['baseline'],candidate=bindings['candidate'],
            view=key,regions=[dict(id='rain_chain',bounds=WRITE)],
            output='nbt_models/_workspaces/reference-reviews/'+key))
        reports.append(dict(report=report['report'],sha256=report['report_sha256']))
    evidence = trial.call('supervision_evidence',**leaf,checkpoint_sha256=checkpoint['sha256'],
                          manifests=bindings,diagnostics=reports)
    review = trial.actor(actors['supervisor'],'supervision_review',checkpoint_sha256=checkpoint['sha256'],
                         evidence_sha256=evidence['sha256'],status='accepted',
                         note='复核原檐高、完整链、盆脚和庭院通路。',findings=[])
    context = trial.call('context',**leaf)
    pages = [context['page_receipt']] + [trial.call('context',**leaf,page=i)['page_receipt']
                                       for i in range(1,context['pages'])]
    result = trial.call('submit',**leaf,read_sha256=context['read_sha256'],page_receipts=pages,
                        patches=choice['patches'],components=[dict(id='drain',status='complete')],
                        supervision_review_sha256=review['sha256'])
    selected = trial.select(result)
    merged = trial.call('plan_merge',**trial.merge_params(root,selected))
    stored = trial.call('save_draft',**trial.merge_params(root,selected),merge_sha256=merged['merge_sha256'],
                        technical_trial='pending_visual_review')
    assert not stored['approval_created']
    after = WorkingModel.open(workspace,stored['source'],source_sha256=stored['source_sha256'])
    proof, = merged['validation']['detail_checks']
    assert after.validate()['model_sha256']==merged['model_sha256']
    monitor = dict(checkpoint=checkpoint['sha256'],review=review['sha256'],diagnostics=reports,
                   joint=evidence.get('joint_visibility'))
    return after,proof,monitor


def native_replay(bundle,workspace,before,after,record,candidates,site):
    oracle = native['oracle']
    assert hashlib.sha1(bundle.read_bytes()).hexdigest()==oracle['BUNDLE_SHA1']
    paths = native['saved_paths'](before,record)
    paths.extend((name,leg['width'],leg['path']) for name,leg in record['walks'].items())
    paths.append(('new_reading_case',.6,record['new_reading_path']))
    with tempfile.TemporaryDirectory(prefix='rain-vanilla-',dir=workspace) as stage:
        stage = Path(stage)
        oracle['unpack_server'](bundle,stage)
        for model in (before.model,after.model,*(fixture['model_with'](before,row) for row in candidates.values())):
            boxes = native['probe'](model,stage)
            collision = native['NativeBoxes'](boxes)
            assert all(collision.replay(path,width) is None for _,width,path in paths)
            for p in boxes.keys():
                if model.get(p) in ('minecraft:cauldron','minecraft:chain[axis=y,waterlogged=false]') and p[0]==20:
                    assert native['shape_relation'](model.get(p),boxes[p])=='fractional_exact'
        sample = Volume((3,3,3))
        sample.put((1,1,1),'cauldron')
        value, = fixture['raw_shapes'](sample,stage,'--outline')
        wire = list(map(float,value[3:]))
        vanilla = tuple(tuple(wire[i:i+6]) for i in range(0,len(wire),6))
        outline = fixture_outline_boxes('cauldron')
        assert native['covered_by'](vanilla,outline) and native['covered_by'](outline,vanilla)
    return dict(routes=len(paths),segments=sum(len(path)-1 for _,_,path in paths),
                basin=list(site),vanilla_outline_equal=True,vanilla_clearance_equal=True)


def missing_mount(before,after,spec,proof):
    copy = Volume(after.model.size)
    copy.blocks = dict(after.model.blocks)
    copy.put(proof['mount_host'],'air')
    try:
        enforce_detail_checks(dict(id='rain_chain',write_boxes=[box(*WRITE)],read_boxes=[box(*READ)],
                              detail_checks=[dict(id='assembly',rain_chain=spec)]),before.model,copy)
    except ProtocolError as error:
        assert error.code=='DETAIL_CHECK_FAILED' and error.details['code']=='RAIN_CHAIN_MOUNT_UNBACKED'
        assert error.details['position']==proof['mount_host']
        return error.details
    raise AssertionError('Rain-chain hanger with missing eave backing passed')


def run(args):
    workspace = args.output.resolve()
    workspace.mkdir(parents=True)
    prior,before = archive['clone'](args.source.resolve(),workspace)
    specs,candidates = choose_options(before)
    images = preview(workspace,before,candidates)
    if args.preview_only:
        return
    candidate = candidates[args.choose]
    spec = specs[args.choose]
    after,proof,monitor = publish(workspace,before,spec,candidate)
    assert after.model.fingerprint()==fixture['model_with'](before,candidate).fingerprint()
    assert after.walls==before.walls
    assert all(_Space(work.model).standing([23.5,2,27.5]) for work in (before,after))
    support = after.support_audit()
    assert support['status']=='passed',support['fixtures']
    assert support['fixtures']['by_kind']['cauldron']=={'attached':1}
    exact = native_replay(args.server_jar.resolve(),workspace,before,after,prior,candidates,proof['basin'])
    counterexample = missing_mount(before,after,spec,proof)
    images_pair = finish['compare'](workspace,before,after,[CLOSE,WALK,ROOF,WHOLE])
    write_json(workspace/'trial.json',dict(source=after.source.relative_to(workspace).as_posix(),
        source_sha256=after.source_sha256,previous_sha256=prior['source_sha256'],selected=prior['selected'],
        operating_stops=prior['operating_stops'],walks=prior['walks'],new_reading_path=prior['new_reading_path'],
        choice=args.choose,proof=proof,controls=counterexample,native=exact,monitor=monitor,support=support['counts'],
        alternatives=images,views=images_pair))
    print(workspace/'trial.json')


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('source','server-jar','output'):
        parser.add_argument('--'+key,type=Path,required=True)
    parser.add_argument('--choose',choices=tuple(SITES),default='recessed')
    parser.add_argument('--preview-only',action='store_true')
    run(parser.parse_args())
