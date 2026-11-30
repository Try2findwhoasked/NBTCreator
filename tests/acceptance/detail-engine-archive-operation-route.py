"""Compare sorting-cabinet positions against the real archive's staff sequence."""

import argparse
from pathlib import Path
import runpy

previous = runpy.run_path(str(Path(__file__).with_name('detail-engine-archive-work-surface.py')))
archive,finish,Trial,WorkingModel,box,read,write_json = (
    previous[key] for key in ('archive','finish','Trial','WorkingModel','box','read','write_json'))

from nbt_building.operation_route import compile_operation_route, verify_operation_route
from nbt_refine import save_master


ROOM = [[21,1,7],[28,5,14]]
FLOW = dict(room=ROOM,stops=dict(staff=[23.5,2,9.5],returns=[26.5,2,10.5],register=[26.5,2,11.5],
                               catalog=[26.5,2,12.5]),
            order=['staff','returns','register','catalog','staff'],max_length=12)
WRITE = [[25,2,8],[27,3,10]]
COUNTER = dict(previous['COUNTER'],write=WRITE,
               camera=dict(id='counter',role='从上方核对分拣柜与柜员动线',eye=[24.5,7.2,11],target=[24.5,2.5,11],
                           up=[0,0,-1],projection='orthographic',ortho_height=16))
VIEWS = [finish['VIEWS'][0],next(v for v in finish['VIEWS'] if v['id']=='interior'),
         dict(id='staff',role='服务台背后的分拣柜',eye=[24.5,5.1,7.3],target=[26.0,3.08,10.8],fov=72)]


def cabinet(name,x,z):
    return dict(id=name,blocks=[
        [[x,2,z],'barrel[facing=west]'],[[x,2,z+1],'chiseled_bookshelf[facing=west]'],
        [[x,3,z],'dark_oak_slab[type=bottom]'],[[x,3,z+1],'dark_oak_slab[type=bottom]']])


def run(source, workspace):
    _, baseline = archive['clone'](source,workspace)
    trial = Trial(workspace)
    trial.parent_hash = baseline.source_sha256
    whole = box([0,0,0],[n-1 for n in baseline.model.size])
    trial.call('create',mode='text_only',task='用柜员实际操作顺序选择分拣柜位置')
    trial.call('bind_baseline',run_revision=1,source=str(baseline.source),source_sha256=trial.parent_hash,
               spaces=[dict(id='archive',purpose='前台与柜员工作带',box=whole)])
    lead = trial.claim('root','整体负责人')
    trial.call('heartbeat',ttl_seconds=600,**lead)
    trial.issue(lead,dict(id='interior',write_boxes=[whole],read_boxes=[whole]))
    designer = trial.claim('interior','室内负责人')
    write = box(*WRITE)
    read_scope = box([18,0,7],[28,6,15])
    spec = dict(id='counter',write_boxes=[write],read_boxes=[read_scope],expected_views=['counter'],
                components=[dict(id='counter_trim',position=[27,2,8],intent='两格带桶仓的低分拣柜')],
                detail_checks=[dict(id='turnover',operation_route=FLOW),
                               dict(id='public_worktop',work_surface=COUNTER['check'])])
    trial.issue(designer,dict(spec,id='narrow',read_boxes=[box([18,1,7],[27,6,15])]),error='SCOPE_EXCEEDED')
    trial.issue(designer,spec)
    lease = trial.claim('counter')
    trial.call('heartbeat',ttl_seconds=600,**lease)
    opened = trial.call('supervision_open',**lease,tasks=[dict(id='trim',components=['counter_trim'],
                        write_box=write,read_box=read_scope)])
    actors = {row['participant']:row for row in opened['invitations']}
    mapping = dict(trim='trim')
    request = dict(nodes=[dict(id='trim',box=WRITE,variants=[cabinet('crossing',25,9),cabinet('wall_side',27,8)])],
                   hosts=dict(floor=[[25,1,8],[27,1,10]]),
                   contacts=[dict(part='trim',target='floor',face='down')])
    raw = trial.call('supervision_detail_search',**lease,task_map=mapping,
                     search=dict(request,work_surface_checks=['public_worktop']))
    alternatives = {row['choices']['trim']:row for row in raw['candidates']}
    assert alternatives.keys()=={'crossing','wall_side'},raw['issues']
    screened = trial.call('supervision_detail_search',**lease,task_map=mapping,
                          search=dict(request,work_surface_checks=['public_worktop'],operation_route_checks=['turnover']))
    candidate, = screened['candidates']
    assert candidate['choices']['trim']=='wall_side'
    rejected = next(row for row in screened['issues'] if row['code']=='OPERATION_ROUTE_TOO_LONG')
    assert rejected['length']==14 and rejected['legs'][0]['length']==6
    assert candidate['operation_route_checks'][0]['length']==12
    assert candidate['work_surface_checks'][0]['size']==[1,2]
    cross = alternatives['crossing']['patches']
    proposed = trial.actor(actors['trim'],'supervision_propose',task_revision=0,depends_on={},patches=cross)
    denied = trial.call('supervision_checkpoint',**lease,proposals=dict(trim=proposed['sha256']),
                        error='DETAIL_CHECK_FAILED')['details']
    assert denied['code']=='OPERATION_ROUTE_TOO_LONG' and denied['length']==14
    checkpoint = trial.selected(lease,actors,candidate)
    assert checkpoint['validation']['detail_checks']==candidate['operation_route_checks']+candidate['work_surface_checks']
    receipt,evidence = previous['accept_worktop'](trial,workspace,COUNTER,lease,actors,candidate,checkpoint,
                                                  review_note='核对分拣柜位置、原借还面和柜员循环动线。')
    selected = trial.select(receipt)
    merged = trial.call('plan_merge',**trial.merge_params(lead,selected))
    assert len(merged['validation']['detail_access']['stops'])==5
    saved = trial.call('save_draft',**trial.merge_params(lead,selected),merge_sha256=merged['merge_sha256'],
                       technical_trial='pending_visual_review')
    after = WorkingModel.open(workspace,saved['source'],source_sha256=saved['source_sha256'])
    assert after.validate()['model_sha256']==merged['model_sha256']
    assert not saved['approval_created'] and after.walls==baseline.walls
    comparisons = finish['compare'](workspace,baseline,after,VIEWS)

    comparison = WorkingModel.open(workspace,baseline.source,source_sha256=baseline.source_sha256)
    comparison.patch(cross)
    alternative = workspace/'crossing.snbt'
    save_master(alternative,comparison.model,comparison.walls)
    loop = compile_operation_route(dict(FLOW,max_length=32),comparison.model.size)
    crossed, issue = verify_operation_route(comparison.model,loop)
    assert issue is None and crossed['length']==14
    original, issue = verify_operation_route(baseline.model,loop)
    assert issue is None and original['length']==12
    top = workspace/'route-camera.json'
    write_json(top,[dict(COUNTER['camera'],id='layout',role='柜员工作带正俯视')])
    for name,work in (('crossing',alternative),('wall-side',after.source)):
        archive['render'](workspace,work,workspace/name,top)
    report = workspace/'trial.json'
    write_json(report,dict(source=saved['source'],source_sha256=saved['source_sha256'],
                           baseline_sha256=baseline.source_sha256,chosen=candidate,rejected=rejected,
                           checkpoint_issue=denied,baseline_route=original,crossing_route=crossed,
                           comparison=comparisons,operation_access=merged['validation']['detail_access'],**evidence))
    print(report)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True)
    run(args.source.resolve(),args.output.resolve())
