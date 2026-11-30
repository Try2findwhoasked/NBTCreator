"""Review a directly backed wood ceiling across both wings of the full archive."""
import argparse
import csv
import hashlib
from pathlib import Path
import runpy
import tempfile

lamps = runpy.run_path(str(Path(__file__).with_name('detail-engine-archive-task-light.py')))
sill = runpy.run_path(str(Path(__file__).with_name('detail-engine-archive-sill-seats.py')))
archive, native, light, finish, write_json = (lamps[k] for k in ('archive','native','light','finish','write_json'))
Trial, WorkingModel, box, sha = (archive[k] for k in ('Trial','WorkingModel','box','sha'))

from detail_fixture import render_source
from nbt_agent.protocol import ProtocolError
from nbt_assembly import Volume
from nbt_building.ceiling_lining import compile_ceiling_lining
from nbt_building.detail_requirements import enforce_detail_checks
from nbt_building.detail_search import search_bound_details
from nbt_collision import _Space
from nbt_model import AIR_NAMES
from nbt_refine import save_master
from nbt_review.detail_diagnostics import compare_detail


WRITE = [[7,9,7],[29,9,25]]
READ = [[7,9,7],[29,10,25]]
ROOF = [[7,10,7],[29,10,25]]
BAYS = [[[7,7],[29,15]],[[7,16],[17,25]],[[18,16],[18,16]]]
STYLES = ('continuous','framed')
VIEWS = [
    dict(id='west',role='西柜玩家仰视与墙顶收口',eye=[12.5,3.62,17.5],target=[7.4,7.25,14.5],fov=85,
         lighting_options=dict(emissive_scale=.38)),
    dict(id='reading',role='阅览桌和新书柜的梁间衬板',eye=[10.5,3.62,18.5],target=[15.2,7.1,21.7],fov=89,
         lighting_options=dict(emissive_scale=.38)),
    dict(id='counter',role='借还台从走道看顶构',eye=[18.5,3.62,7.5],target=[24.5,6.9,10.4],fov=84,
         lighting_options=dict(emissive_scale=.38)),
    dict(id='entry_axis',role='由入口向上看两翼梁板',eye=[15.5,3.62,8.5],target=[21.4,7.25,13.8],fov=88,
         lighting_options=dict(emissive_scale=.38)),
]
EVIDENCE = [
    dict(id='west_lining',role='正交核对西侧内顶面',eye=[8.8,3.4,14.0],target=[10.5,8.5,12.0],
         projection='orthographic',ortho_height=18,lighting_options=dict(emissive_scale=0)),
    dict(id='west_across',role='从通道另一端复验西侧顶面',eye=[13.8,3.6,10.0],target=[9.5,8.5,14.5],
         projection='orthographic',ortho_height=18,lighting_options=dict(emissive_scale=0)),
]
REGION = [[7,9,8],[13,9,16]]


def options(before):
    base = dict(y=9,bays=BAYS)
    specs = dict(continuous=base,framed=dict(base,border='dark_oak_slab[type=top]'))
    effect = compile_ceiling_lining(base)
    old = [pos for pos,_ in effect['blocks'] if before.model.get(tuple(pos)) not in AIR_NAMES]
    node = dict(id='lining',box=WRITE,replace=old,variants=[dict(id=name,ceiling_lining=spec)
                for name,spec in specs.items()])
    found = search_bound_details(before,dict(nodes=[node],allow_material_variants=True,
                   hosts={'roof':ROOF},contacts=[dict(part='lining',target='roof',face='up')],read_boxes=[READ]))
    candidates = {row['choices']['lining']:row for row in found['candidates']}
    assert candidates.keys()==specs.keys(),found['issues']
    assert candidates['continuous']['shape_sha256']==candidates['framed']['shape_sha256']
    return specs,candidates


def preview(workspace,before,candidates):
    camera = workspace/'options-cameras.json'
    write_json(camera,VIEWS[:3])
    result = {}
    for name,row in candidates.items():
        target, folder = workspace/f'{name}.snbt',workspace/f'option-{name}'
        save_master(target,lamps['with_patch'](before,row['patches']),before.walls)
        archive['render'](workspace,target,folder,camera)
        result[name] = dict(source=str(target),sha256=sha(target),image=str(folder/'west.png'))
    return result


def publish(workspace,before,spec,option):
    trial = Trial(workspace)
    trial.parent_hash = before.source_sha256
    trial.call('create',mode='text_only',task='折岸档案廊两翼既有屋壳下的木衬顶')
    site,scope = box(*WRITE),box(*READ)
    trial.call('bind_baseline',run_revision=1,source=str(before.source),source_sha256=trial.parent_hash,
               spaces=[dict(id='archive',purpose='两翼室内衬顶',box=scope)])
    root = trial.claim('root','档案廊整体负责人')
    trial.call('heartbeat',ttl_seconds=600,**root)
    trial.issue(root,dict(id='ceiling',write_boxes=[site],read_boxes=[scope]))
    lead = trial.claim('ceiling','顶构负责人')
    trial.call('heartbeat',ttl_seconds=600,**lead)
    package = dict(id='lining',write_boxes=[site],read_boxes=[scope],
                   expected_views=[row['id'] for row in EVIDENCE],
                   components=[dict(id='tiles',position=[9,9,12],intent='上半砖贴合既有屋壳')],
                   detail_checks=[dict(id='contact',ceiling_lining=spec)])
    trial.issue(lead,package)
    leaf = trial.claim('lining','木衬顶负责人')
    trial.call('heartbeat',ttl_seconds=600,**leaf)
    opened = trial.call('supervision_open',**leaf,tasks=[dict(id='tiles',components=['tiles'],
                        write_box=site,read_box=scope)])
    actors = {row['participant']:row for row in opened['invitations']}
    patches = option['patches']
    checkpoint = trial.selected(leaf,actors,dict(task_patches={'tiles':patches}))
    camera = workspace/'supervision-cameras.json'
    write_json(camera,EVIDENCE)
    renders = {name:render_source(workspace,workspace/checkpoint[name]['source'],camera,
                                  workspace/'monitored'/name,size=(512,320)) for name in ('baseline','candidate')}
    diagnostics = []
    for view in package['expected_views']:
        report = compare_detail(workspace,dict(reference=renders['baseline'],candidate=renders['candidate'],
                   view=view,regions=[dict(id='wood_lining',bounds=REGION)],
                   output='nbt_models/_workspaces/reference-reviews/'+view))
        diagnostics.append(dict(report=report['report'],sha256=report['report_sha256']))
    evidence = trial.call('supervision_evidence',**leaf,checkpoint_sha256=checkpoint['sha256'],
                          manifests=renders,diagnostics=diagnostics)
    review = trial.actor(actors['supervisor'],'supervision_review',checkpoint_sha256=checkpoint['sha256'],
                         evidence_sha256=evidence['sha256'],status='accepted',
                         note='用原版上下接面和室内实际视角复验木衬。',findings=[])
    context = trial.call('context',**leaf)
    pages = [context['page_receipt']] + [trial.call('context',page=i,**leaf)['page_receipt']
                                       for i in range(1,context['pages'])]
    receipt = trial.call('submit',**leaf,read_sha256=context['read_sha256'],page_receipts=pages,patches=patches,
                         components=[dict(id='tiles',status='complete')],supervision_review_sha256=review['sha256'])
    selected = trial.select(receipt)
    merge = trial.call('plan_merge',**trial.merge_params(root,selected))
    saved = trial.call('save_draft',**trial.merge_params(root,selected),merge_sha256=merge['merge_sha256'],
                      technical_trial='pending_visual_review')
    assert not saved['approval_created']
    after = WorkingModel.open(workspace,saved['source'],source_sha256=saved['source_sha256'])
    assert after.validate()['model_sha256']==merge['model_sha256']
    proof, = merge['validation']['detail_checks']
    changed = Volume(after.model.size)
    changed.blocks = dict(after.model.blocks)
    lost = (8,10,14)
    changed.put(lost,'air')
    try:
        enforce_detail_checks(package,before.model,changed)
    except ProtocolError as error:
        assert error.code=='DETAIL_CHECK_FAILED' and error.details['code']=='CEILING_LINING_UNBACKED'
        assert error.details['roof']==list(lost)
        failure=error.details
    else:
        raise AssertionError('Missing roof contact passed lining verification')
    return after,proof,dict(report_bindings=diagnostics,review=review['sha256'],
                            joint=evidence.get('joint_visibility'),counterexample=failure)


def game_replay(bundle,workspace,source_workspace,prior,before,after,spec):
    oracle = light['oracle']
    assert hashlib.sha1(bundle.read_bytes()).hexdigest()==oracle['BUNDLE_SHA1']
    samples = source_workspace/prior['samples_csv']
    assert sha(samples)==prior['samples_sha256']
    with samples.open(encoding='utf8') as stream:
        expected = {tuple(int(row[key]) for key in ('x','y','z')):
                    (int(row['after_sky']),int(row['after_block'])) for row in csv.DictReader(stream)}
    routes = native['saved_paths'](before,prior)
    routes.extend((name,leg['width'],leg['path']) for name,leg in prior['walks'].items())
    routes.append(('new_reading_case',.6,prior['new_reading_path']))
    with tempfile.TemporaryDirectory(prefix='lining-vanilla-',dir=workspace) as stage:
        stage = Path(stage)
        oracle['unpack_server'](bundle,stage)
        native_boxes = native['probe'](after.model,stage)
        spaces = native['NativeBoxes'](native_boxes)
        assert all(spaces.replay(path,width) is None for _,width,path in routes)
        for (x,y,z),_ in compile_ceiling_lining(spec)['blocks']:
            p,q = (x,y,z),(x,y+1,z)
            assert sill['touching'](native_boxes[p],native_boxes[q])==4, p
        actual = light['measure'](after.model,sorted(expected),stage,margin=2)
        changes = [dict(position=p,before=expected[p],after=actual[p]) for p in expected if actual[p]!=expected[p]]
        assert all(actual[p][1]>=expected[p][1] and actual[p][0]>=expected[p][0]
                   for _,_,path in routes for x,y,z in path
                   if (p:=(int(x),int(y+1.62),int(z))) in expected)
        asserts = lamps['prior_lighting']['survival'](after.model,stage)
        assert asserts and all(asserts.values())
    return dict(routes=len(routes),segments=sum(len(path)-1 for _,_,path in routes),
                light_points=len(expected),light_changes=changes,mounts=len(asserts))


def run(args):
    workspace, source = args.output.resolve(),args.source.resolve()
    workspace.mkdir(parents=True)
    prior,before = archive['clone'](source,workspace)
    specs,candidates = options(before)
    alternatives = preview(workspace,before,candidates)
    if args.preview_only:
        return
    name = args.choose
    option, spec = candidates[name],specs[name]
    after,proof,monitor = publish(workspace,before,spec,option)
    assert after.model.fingerprint()==lamps['with_patch'](before,option['patches']).fingerprint()
    assert after.walls==before.walls and all(row['pos'][1]==9 for row in option['patches'])
    assert after.support_audit()['status']=='passed'
    for direction in VIEWS:
        x,y,z = direction['eye']
        assert all(_Space(w.model).standing((x,y-1.62,z)) for w in (before,after))
    regression = game_replay(args.server_jar.resolve(),workspace,source,prior,before,after,spec)
    views = finish['compare'](workspace,before,after,VIEWS)
    write_json(workspace/'trial.json',dict(source=after.source.relative_to(workspace).as_posix(),
        source_sha256=after.source_sha256,previous_sha256=prior['source_sha256'],
        selected=prior['selected'],operating_stops=prior['operating_stops'],walks=prior['walks'],
        new_reading_path=prior['new_reading_path'],samples_csv_prior=str(source/prior['samples_csv']),
        profile=name,proof=proof,patches=len(option['patches']),native=regression,alternatives=alternatives,
        monitor=monitor,views=views))
    print(workspace/'trial.json')


if __name__=='__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    for key in ('source','output','server-jar'):
        cli.add_argument('--'+key,type=Path,required=True)
    cli.add_argument('--choose',choices=STYLES,default='framed')
    cli.add_argument('--preview-only',action='store_true')
    run(cli.parse_args())
