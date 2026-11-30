"""Search and save real archive trim variants under signed worktop constraints."""

import argparse
from pathlib import Path
import runpy

finish = runpy.run_path(str(Path(__file__).with_name('detail-engine-archive-finish.py')))
archive = finish['ARCHIVE']
Trial, WorkingModel, box, read, write_json = (
    archive[key] for key in ('Trial','WorkingModel','box','read','write_json'))

from detail_fixture import render_source
from nbt_review.detail_diagnostics import compare_detail


COUNTER = dict(id='counter', write=[[22,3,11],[22,3,12]], read=[[18,0,8],[27,6,15]],
               host=[[22,2,11],[22,2,12]],contact='down',title='靠工作人员侧的借还台挡边',
               check=dict(xz=[[22,11],[23,13]],y=3.5,clear_height=.5,min_size=[.5,2],
                          station=dict(feet=[21.5,2,11.5],max_reach=2.5)),
               camera=dict(id='counter',role='借还台面',eye=[20,8,9],target=[22.4,3.4,11.9],
                           projection='orthographic',ortho_height=16))
READING = dict(id='writing',write=[[14,3,20],[16,3,20]],read=[[10,0,16],[18,7,23]],
               host=[[15,3,20],[15,3,20]],contact='any',title='单侧带靠边的读写桌',
               check=dict(xz=[[14,20],[17,21]],y=3.5,clear_height=.5,min_size=[2,1],
                          station=dict(feet=[15.5,2,19],max_reach=2.5)),
               camera=dict(id='writing',role='阅览桌面',eye=[12,7,17],target=[15.1,3.5,20.4],
                           projection='orthographic',ortho_height=16))


def search(item, baseline):
    if item['id']=='counter':
        sites = [(22,3,11),(22,3,12)]
        options = {name:{p:f'polished_andesite_stairs[facing={face}]' for p in sites}
                   for name,face in (('open','east'),('blocked','north'))}
    else:
        sites = [(14,3,20),(16,3,20)]
        trim = 'spruce_stairs[facing=south]'
        options = dict(open={sites[0]:trim,sites[1]:baseline.model.get(sites[1])},
                       blocked=dict.fromkeys(sites,trim))
    variants = [dict(id=name,blocks=[[list(p),v] for p,v in values.items()]) for name,values in options.items()]
    return dict(nodes=[dict(id='trim',box=item['write'],replace=[list(p) for p in sites],variants=variants)],
                hosts=dict(support=item['host']),contacts=[dict(part='trim',target='support',face=item['contact'])])


def run_leaf(trial, workspace, item, spec, baseline):
    key = spec['id']
    component = f'{key}_trim'
    lease = trial.claim(key)
    trial.call('heartbeat',ttl_seconds=600,**lease)
    opened = trial.call('supervision_open',**lease,tasks=[dict(id='trim',components=[component],
                        write_box=spec['write_boxes'][0],read_box=spec['read_boxes'][0])])
    actors = {row['participant']:row for row in opened['invitations']}
    fields = dict(lease,task_map=dict(trim='trim'))
    request = search(item,baseline)
    raw = trial.call('supervision_detail_search',**fields,search=request)
    options = {row['choices']['trim']:row for row in raw['candidates']}
    assert options.keys()=={'open','blocked'},raw['issues']
    checked = trial.call('supervision_detail_search',**fields,search=dict(request,work_surface_checks=['usable']))
    open_side, = checked['candidates']
    assert open_side['choices']['trim']=='open' and not checked['proposal_created']
    rejected = next(row for row in checked['issues'] if row['code']=='WORK_SURFACE_TOO_SMALL')
    assert rejected['check']=='usable'

    trial.call('supervision_detail_search',**fields,search=dict(request,work_surface_checks=['not_signed']),
               error='VALIDATION_ERROR')
    bad = trial.actor(actors['trim'],'supervision_propose',task_revision=0,depends_on={},
                      patches=options['blocked']['task_patches']['trim'])
    checkpoint_error = trial.call('supervision_checkpoint',**lease,proposals=dict(trim=bad['sha256']),
                                  error='DETAIL_CHECK_FAILED')['details']
    assert checkpoint_error['code']=='WORK_SURFACE_TOO_SMALL'
    checkpoint = trial.selected(lease,actors,open_side)
    measured, = checkpoint['validation']['detail_checks']
    assert measured==open_side['work_surface_checks'][0]
    assert measured['size']==item['check']['min_size']
    receipt, evidence = accept_worktop(trial,workspace,item,lease,actors,open_side,checkpoint)
    return receipt,dict(proof=measured,rejected=rejected,checkpoint_issue=checkpoint_error,**evidence)


def accept_worktop(trial, workspace, item, lease, actors, choice, checkpoint,
                   review_note='核对提高区边缘与保留的连续操作面。', component_id=None):
    key = item['id']
    component = component_id or f'{key}_trim'
    camera = workspace/f'{key}-camera.json'
    write_json(camera,[item['camera']])
    renders = {side:render_source(workspace,workspace/checkpoint[side]['source'],camera,
                                  workspace/'monitored'/key/side,size=(512,320)) for side in ('baseline','candidate')}
    diagnostic = compare_detail(workspace,dict(reference=renders['baseline'],candidate=renders['candidate'],view=key,
                                regions=[dict(id=key,bounds=item['write'])],
                                output=f'nbt_models/_workspaces/reference-reviews/{key}-worktop'))
    evidence = trial.call('supervision_evidence',**lease,checkpoint_sha256=checkpoint['sha256'],manifests=renders,
                          diagnostic=dict(report=diagnostic['report'],sha256=diagnostic['report_sha256']))
    review = trial.actor(actors['supervisor'],'supervision_review',checkpoint_sha256=checkpoint['sha256'],
                         evidence_sha256=evidence['sha256'],status='accepted',findings=[],
                         note=review_note)
    context = trial.call('context',**lease)
    pages = [context['page_receipt']]+[trial.call('context',page=i,**lease)['page_receipt']
                                      for i in range(1,context['pages'])]
    receipt = trial.call('submit',**lease,read_sha256=context['read_sha256'],page_receipts=pages,
                         patches=choice['patches'],components=[dict(id=component,status='complete')],
                         supervision_review_sha256=review['sha256'])
    return receipt,dict(search_sha256=choice['candidate_sha256'],review_sha256=review['sha256'],
                        diagnostic=diagnostic['report'],diagnostic_sha256=diagnostic['report_sha256'])


def run(source, workspace):
    _, baseline = archive['clone'](source,workspace)
    trial = Trial(workspace)
    trial.parent_hash = baseline.source_sha256
    trial.call('create',mode='text_only',task='折岸服务台和阅览桌的连续工作面')
    whole = box([0,0,0],[n-1 for n in baseline.model.size])
    trial.call('bind_baseline',run_revision=1,source=str(baseline.source),source_sha256=trial.parent_hash,
               spaces=[dict(id='archive',purpose='借还与阅览',box=whole)])
    lead = trial.claim('root','整体负责人')
    trial.call('heartbeat',ttl_seconds=600,**lead)
    trial.issue(lead,dict(id='interior',write_boxes=[whole],read_boxes=[whole]))
    designer = trial.claim('interior','室内负责人')
    items = COUNTER,READING
    specs = [dict(id=item['id'],write_boxes=[box(*item['write'])],read_boxes=[box(*item['read'])],
                  expected_views=[item['id']],components=[dict(id=f"{item['id']}_trim",position=item['write'][0],
                                                               intent=item['title'])],
                  detail_checks=[dict(id='usable',work_surface=item['check'])]) for item in items]
    trial.issue(designer,*specs)
    working = [run_leaf(trial,workspace,item,spec,baseline) for item,spec in zip(items,specs)]
    selected = trial.select(*(receipt for receipt,_ in working))
    merged = trial.call('plan_merge',**trial.merge_params(lead,selected))
    assert len(merged['validation']['detail_access']['stops'])==2
    saved = trial.call('save_draft',**trial.merge_params(lead,selected),merge_sha256=merged['merge_sha256'],
                       technical_trial='pending_visual_review')
    after = WorkingModel.open(workspace,saved['source'],source_sha256=saved['source_sha256'])
    assert after.validate()['model_sha256']==merged['model_sha256'] and after.walls==baseline.walls
    views = [row for row in read(source/'cameras.json') if row['id'] in ('overview','interior','counter','reading_bay')]
    comparisons = finish['compare'](workspace,baseline,after,views)
    report = workspace/'trial.json'
    write_json(report,dict(source=saved['source'],source_sha256=saved['source_sha256'],
                           baseline_sha256=baseline.source_sha256,checks={row['id']:details for row,(_,details)
                                                                        in zip(items,working)},
                           access=merged['validation']['detail_access'],comparisons=comparisons))
    print(report)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True)
    run(args.source.resolve(),args.output.resolve())
