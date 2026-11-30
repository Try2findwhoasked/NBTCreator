"""Compare real jamb-seat repairs on all six projecting archive window benches."""
import argparse
from copy import deepcopy
import hashlib
from pathlib import Path
import runpy
import tempfile

guard = runpy.run_path(str(Path(__file__).with_name('detail-engine-archive-edge-guard.py')))
archive, native, finish = (guard[key] for key in ('archive','native','finish'))
Trial, WorkingModel, box, sha, write_json = (
    archive[key] for key in ('Trial','WorkingModel','box','sha','write_json'))

from detail_fixture import render_source
from nbt_agent.protocol import ProtocolError
from nbt_assembly import Volume
from nbt_building.detail_requirements import enforce_detail_checks
from nbt_building.detail_search import search_bound_details
from nbt_building.detail_windows import compile_sill_seat
from nbt_building.stair_states import neighbours
from nbt_refine import save_master
from nbt_registry import effective
from nbt_review.authoring_supervision import check_evidence
from nbt_review.detail_diagnostics import _capture, compare_detail


SITES = {
    'east': ('east', [[31,4,9],[31,4,14]], [[30,3,9],[30,3,14]], 'west'),
    'west': ('west', [[5,4,13],[5,4,19]], [[6,3,13],[6,3,19]], 'east'),
    'entry_west': ('north', [[7,4,5],[12,4,5]], [[7,3,6],[12,3,6]], 'south'),
    'entry_east': ('north', [[21,4,5],[27,4,5]], [[21,3,6],[27,3,6]], 'south'),
    'court_west': ('east', [[19,4,18],[19,4,24]], [[18,3,18],[18,3,24]], 'west'),
    'court_north': ('south', [[21,4,17],[27,4,17]], [[21,3,16],[27,3,16]], 'north'),
}
PROFILES = ('solid','stepped')
REGION = [[30,2,8],[32,5,15]]
MODEL_VIEWS = [
    dict(id='east_detail', role='从东翼走道看木框落座', eye=[33.5,3.62,8.0],
         target=[31.8,3.8,10.0], fov=80, lighting_options=dict(emissive_scale=.5)),
    dict(id='east_assembly', role='东翼整窗与座沿', eye=[38.5,5.25,6.5],
         target=[31.4,4.4,11.6], fov=54, lighting_options=dict(emissive_scale=.5)),
    dict(id='court', role='凹庭两跨窗与转角', eye=[25,5.2,25.5],
         target=[21,3.7,19.3], fov=69, lighting_options=dict(emissive_scale=.5)),
    guard['STREET_VIEW'],
]
EVIDENCE_VIEW = dict(id='seat',role='正交测量竖框和窗台端头',eye=[43,5.6,8.5],
                     target=[31,3.8,11.5],projection='orthographic',ortho_height=17,
                     lighting_options=dict(emissive_scale=.5))
TOP_VIEW = dict(id='seat_top',role='俯视核对竖木遮挡',eye=[31,18,11.5],target=[31,4,11.5],
                up=[0,0,-1],projection='orthographic',ortho_height=17,
                cuts=[dict(axis='y',position=6,removed_side='above')])
ACROSS_VIEW = dict(EVIDENCE_VIEW,id='seat_across',role='从另一侧补看窗台',eye=[43,5.6,14.5])


def compile_options(before):
    specs, nodes, hosts, contacts, write, reads = {}, [], {}, [], {}, {}
    for key,(face,jambs,host,direction) in SITES.items():
        variants = [dict(id=profile,sill_seat=dict(jambs=jambs,face=face,profile=profile))
                    for profile in PROFILES]
        effect = compile_sill_seat(variants[0]['sill_seat'])
        cells = [pos for pos,_ in effect['blocks']]
        write[key] = [list(map(bound,zip(*cells))) for bound in (min,max)]
        reads[key] = effect['read_box']
        nodes.append(dict(id=key,box=write[key],replace=cells,variants=variants))
        hosts[key+'_wall'] = host
        contacts.append(dict(part=key,target=key+'_wall',face=direction))
        specs[key] = {row['id']:row['sill_seat'] for row in variants}
    response = search_bound_details(before,dict(nodes=nodes,hosts=hosts,contacts=contacts,
                                   read_boxes=list(reads.values()),match_variants=[list(specs)]))
    result = {row['choices']['east']:row for row in response['candidates']}
    assert result.keys()==set(PROFILES), response['issues']
    for profile,row in result.items():
        assert set(row['choices'].values()) == {profile} and len(row['patches'])==12
    return specs, result, write, reads


def render_options(workspace,before,candidates):
    camera = workspace/'options-cameras.json'
    write_json(camera,MODEL_VIEWS[:2])
    stages = {}
    for name,candidate in candidates.items():
        source = workspace/f'{name}.snbt'
        output = workspace/f'option-{name}'
        save_master(source,guard['model_with'](before,candidate),before.walls)
        archive['render'](workspace,source,output,camera)
        stages[name] = dict(source=str(source), source_sha256=sha(source),
                            image=str(output/'east_assembly.png'))
    return stages


def save_candidate(workspace,before,specs,candidate,write,reads):
    whole = box((0,0,0),tuple(axis-1 for axis in before.model.size))
    write_boxes = [box(*area) for area in write.values()]
    trial = Trial(workspace)
    trial.parent_hash = before.source_sha256
    trial.call('create',mode='text_only',task='六跨木窗竖框与半砖窗台收口')
    trial.call('bind_baseline',run_revision=1,source=str(before.source),source_sha256=trial.parent_hash,
               spaces=[dict(id='archive',purpose='各跨窗台与竖框',box=whole)])
    root = trial.claim('root','档案廊整体负责人')
    trial.call('heartbeat',ttl_seconds=600,**root)
    trial.issue(root,dict(id='facades',write_boxes=write_boxes,read_boxes=[whole]))
    parent = trial.claim('facades','建筑立面负责人')
    trial.call('heartbeat',ttl_seconds=600,**parent)
    components = [dict(id=key,intent='补齐竖框下沿与旧托脚接面',position=area[0]) for key,area in write.items()]
    checks = [dict(id=key,sill_seat=spec) for key,spec in specs.items()]
    cameras = [EVIDENCE_VIEW,TOP_VIEW,ACROSS_VIEW]
    package = dict(id='sill_seats',write_boxes=write_boxes,read_boxes=[whole],components=components,
                   expected_views=[row['id'] for row in cameras],detail_checks=checks)
    trial.issue(parent,package)
    leaf = trial.claim('sill_seats','半砖收口负责人')
    trial.call('heartbeat',ttl_seconds=600,**leaf)
    tasks = [dict(id=key,components=[key],write_box=box(*area),read_box=box(*reads[key]))
             for key,area in write.items()]
    opened = trial.call('supervision_open',**leaf,tasks=tasks)
    actors = {row['participant']:row for row in opened['invitations']}
    edits = {tuple(p['pos']):p for p in candidate['patches']}
    by_task = {key:[edits[tuple(p)] for p,_ in compile_sill_seat(spec)['blocks']] for key,spec in specs.items()}
    checkpoint = trial.selected(leaf,actors,dict(task_patches=by_task))

    camera = workspace/'evidence-cameras.json'
    write_json(camera,cameras)
    frames = {role:render_source(workspace,workspace/checkpoint[role]['source'],camera,
                                workspace/'monitored'/role,size=(512,320))
              for role in ('baseline','candidate')}
    reports = {}
    for view in package['expected_views']:
        row = compare_detail(workspace,dict(reference=frames['baseline'],candidate=frames['candidate'],view=view,
                             regions=[dict(id='east',bounds=REGION)],
                             output='nbt_models/_workspaces/reference-reviews/east-sill-'+view))
        reports[view] = dict(report=row['report'],report_sha256=row['report_sha256'],regions=row['regions'])
    evidence = trial.call('supervision_evidence',**leaf,checkpoint_sha256=checkpoint['sha256'],manifests=frames,
                          diagnostics=[dict(report=row['report'],sha256=row['report_sha256']) for row in reports.values()])
    status = trial.actor(actors['supervisor'],'supervision_status')
    coverage = {row['view']:row['regions'][0]['shape_visibility']['added'] for row in status['detail']['views']}
    assert coverage['seat']['total']>0 and coverage['seat']['visible']>0
    assert coverage['seat_top']==dict(total=coverage['seat']['total'],visible=0)
    joint = evidence['joint_visibility']
    assert status['detail']['joint_visibility']==joint
    summary, = joint['regions']
    assert summary['channel']=='half' and summary['id']=='east'
    if specs['east']['profile']=='solid':
        assert summary['added']==dict(total=8,visible=8,unseen_examples=[])
        assert [(row['view'],row['added']) for row in summary['preferred_views']]==[('seat',6),('seat_across',2)]

    altered = deepcopy(evidence)
    altered['joint_visibility']['regions'][0]['added']['visible'] += 1
    try:
        check_evidence(workspace,package,checkpoint,altered)
    except ProtocolError as error:
        assert error.code=='EVIDENCE_INVALID' and '联合入镜覆盖率' in str(error)
    else:
        raise AssertionError('Forged joint coverage was accepted')

    review = trial.actor(actors['supervisor'],'supervision_review',checkpoint_sha256=checkpoint['sha256'],
                         evidence_sha256=evidence['sha256'],status='accepted',
                         note='复核竖框落座、托脚接面、各跨写域与真实图层。',findings=[])
    context = trial.call('context',**leaf)
    pages = [context['page_receipt']] + [trial.call('context',page=i,**leaf)['page_receipt']
                                       for i in range(1,context['pages'])]
    receipt = trial.call('submit',**leaf,read_sha256=context['read_sha256'],patches=candidate['patches'],
                        components=[dict(id=key,status='complete') for key in specs],page_receipts=pages,
                        supervision_review_sha256=review['sha256'])
    selected = trial.select(receipt)
    merge = trial.call('plan_merge',**trial.merge_params(root,selected))
    saved = trial.call('save_draft',**trial.merge_params(root,selected),merge_sha256=merge['merge_sha256'],
                       technical_trial='pending_visual_review')
    assert not saved['approval_created']
    after = WorkingModel.open(workspace,saved['source'],source_sha256=saved['source_sha256'])
    assert after.validate()['model_sha256']==merge['model_sha256']
    monitored = dict(checkpoint=checkpoint['sha256'],evidence=evidence['sha256'],review=review['sha256'],
                     diagnostic=reports['seat'],top_diagnostic=reports['seat_top'],visibility=coverage,
                     joint_visibility=joint)
    return after, monitored, merge['validation']['detail_checks']


def touching(lower,upper):
    return round(4*sum(max(0,min(a[3],b[3])-max(a[0],b[0]))*max(0,min(a[5],b[5])-max(a[2],b[2]))
                       for a in lower for b in upper if a[4]==1 and b[1]==0))


def vanilla_replay(bundle,workspace,before,after,prior,candidates):
    oracle = native['oracle']
    assert hashlib.sha1(bundle.read_bytes()).hexdigest()==oracle['BUNDLE_SHA1']
    routes = native['saved_paths'](before,prior)
    routes.extend((name,leg['width'],leg['path']) for name,leg in prior['walks'].items())
    routes.append(('new_reading_case',.6,prior['new_reading_path']))
    with tempfile.TemporaryDirectory(prefix='sill-vanilla-',dir=workspace) as stage:
        stage = Path(stage)
        oracle['unpack_server'](bundle,stage)
        baseline = native['probe'](before.model,stage)
        comparisons = {}
        for name,candidate in candidates.items():
            model = guard['model_with'](before,candidate)
            actual = native['probe'](model,stage)
            space = native['NativeBoxes'](actual)
            assert all(space.replay(path,width) is None for _,width,path in routes)
            joints = [row for proof in candidate['sill_seat_checks'] for row in proof['joints']]
            updated = {}
            for joint in joints:
                p,q,r = (tuple(joint[key]) for key in ('backing','seat','jamb'))
                assert touching(baseline[q],baseline[r])==0
                assert touching(actual[p],actual[q])==joint['lower_half_faces']==4
                assert touching(actual[q],actual[r])==joint['upper_half_faces']
                assert native['shape_relation'](model.get(q),actual[q])=='exact'
                if name=='stepped':
                    updated[q] = effective(model.get(q))[1]['shape']
            if updated:
                query = ''.join('\t'.join((str(i),oracle['serialize'](model.get(p)),
                                 *(oracle['serialize'](model.get(q)) for q in neighbours(p).values())))+'\n'
                                for i,p in enumerate(updated))
                output = oracle['run_java_probe'](query,stage,oracle['PROBE'])
                answer = dict(line.split('\t',1) for line in output.splitlines() if '\t' in line)
                assert answer=={str(i):value for i,value in enumerate(updated.values())}
            comparisons[name] = dict(jambs=len(joints),native_stair_updates=len(updated),
                                     upper_half_faces=sum(row['upper_half_faces'] for row in joints),
                                     lower_half_faces=sum(row['lower_half_faces'] for row in joints))
        final = native['NativeBoxes'](native['probe'](after.model,stage))
        assert all(final.replay(path,width) is None for _,width,path in routes)
    return dict(routes=len(routes),segments=sum(len(path)-1 for _,_,path in routes),
                streets=len(prior['walks']['street_to_seat']['path'])-1,options=comparisons)


def missing_contact_control(before,after,spec,write,read):
    altered = Volume(after.model.size)
    altered.blocks = dict(after.model.blocks)
    altered.put((31,2,9),'stone_brick_slab[type=bottom]')
    try:
        enforce_detail_checks(dict(id='east',write_boxes=[box(*write)],read_boxes=[box(*read)],
                               detail_checks=[dict(id='east',sill_seat=spec)]),before.model,altered)
    except ProtocolError as error:
        assert error.code=='DETAIL_CHECK_FAILED' and error.details['code']=='SILL_SEAT_CONTACT_MISSING'
        assert error.details['backing']==[31,2,9]
        return error.details
    raise AssertionError('The broken underside contact was accepted')


def check_visible_seat_face(workspace,after):
    camera = workspace/'face-probe.json'
    write_json(camera,[dict(id='face',role='检查外侧下半砖后露出的石座',
                           eye=[45,3.75,9.5],target=[31,3.75,9.5],projection='orthographic',ortho_height=16)])
    render = render_source(workspace,after.source,camera,workspace/'face-probe',size=(400,320))
    frame,_,_ = _capture(workspace,render,'face')
    samples = {}
    for key,pixel,expected in (('raised_face',(160,200),[31,3,9]),('outer_slab',(170,200),[32,3,9])):
        assert frame.visible[pixel] and frame.blocks[pixel].tolist()==expected, (key,frame.blocks[pixel])
        samples[key] = dict(pixel=list(reversed(pixel)), position=expected, depth=float(frame.depth[pixel]))
    return dict(render=render,samples=samples)


def run(args):
    workspace = args.output.resolve()
    workspace.mkdir(parents=True)
    prior,before = archive['clone'](args.source.resolve(),workspace)
    specs, candidates, write, reads = compile_options(before)
    images = render_options(workspace,before,candidates)
    choice = args.choose
    if args.preview_only:
        return
    chosen = {key:options[choice] for key,options in specs.items()}
    after,monitor,checks = save_candidate(workspace,before,chosen,candidates[choice],write,reads)
    assert after.model.fingerprint()==guard['model_with'](before,candidates[choice]).fingerprint()
    assert after.walls==before.walls
    control = missing_contact_control(before,after,chosen['east'],write['east'],reads['east'])
    replay = vanilla_replay(args.server_jar.resolve(),workspace,before,after,prior,candidates)
    support = after.support_audit()
    assert support['status']=='passed'
    visible_faces = check_visible_seat_face(workspace,after)
    views = finish['compare'](workspace,before,after,MODEL_VIEWS)
    write_json(workspace/'trial.json',dict(source=after.source.relative_to(workspace).as_posix(),
               source_sha256=after.source_sha256,previous_sha256=prior['source_sha256'],
               selected=prior['selected'], operating_stops=prior['operating_stops'],
               walks=prior['walks'], new_reading_path=prior['new_reading_path'], profile=choice, checks=checks,
               support=support['counts'], original_guard=prior['guard'], monitor=monitor, missing_contact=control,
               native=replay, visible_faces=visible_faces, alternatives=images, views=views))
    print(workspace/'trial.json')


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('source','server-jar','output'):
        parser.add_argument('--'+key,type=Path,required=True)
    parser.add_argument('--choose',choices=PROFILES,default='solid')
    parser.add_argument('--preview-only',action='store_true')
    run(parser.parse_args())
