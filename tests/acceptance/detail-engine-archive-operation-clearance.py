"""Use measured staff clearance to choose between equal-length cabinet panels."""

import argparse
from pathlib import Path
import runpy

routes = runpy.run_path(str(Path(__file__).with_name('detail-engine-archive-operation-route.py')))
worktops = runpy.run_path(str(Path(__file__).with_name('detail-engine-archive-stepped-worktops.py')))
archive,finish,Trial,WorkingModel,box,write_json = (
    routes[key] for key in ('archive','finish','Trial','WorkingModel','box','write_json'))
accept_detail = routes['previous']['accept_worktop']

from nbt_building.operation_route import compile_operation_route, verify_operation_route
from nbt_refine import save_master


WRITE = [[26,3,9],[27,3,10]]
READ = [[10,0,7],[29,7,23]]
TOP = dict(id='sorting',role='正俯视柜员工作带和分拣柜',eye=[25.1,17,10.8],target=[25.1,2.5,10.8],
           up=[0,0,-1],projection='orthographic',ortho_height=16,
           cuts=[dict(axis='y',position=4,removed_side='above')])
READING = dict(room=[[10,1,16],[18,6,23]],stops=dict(book=[12.5,2,20.5],writing=[15.5,2,19]),
               order=['book','writing','book'],max_length=10)


def run(source,workspace,*,optimize_paths=False):
    _,baseline = archive['clone'](source,workspace)
    trial = Trial(workspace)
    trial.parent_hash = baseline.source_sha256
    title = '柜员工作带的等长动线净宽比较'
    trial.call('create',mode='text_only',task=title)
    whole = box((0,0,0),tuple(n-1 for n in baseline.model.size))
    trial.call('bind_baseline',run_revision=1,source=str(baseline.source),source_sha256=baseline.source_sha256,
               spaces=[dict(id='archive',purpose=title,box=whole)])
    lead = trial.claim('root','整体负责人')
    trial.call('heartbeat',ttl_seconds=600,**lead)
    trial.issue(lead,dict(id='interior',write_boxes=[whole],read_boxes=[whole]))
    designer = trial.claim('interior','室内负责人')
    policy = 'shortest_widest' if optimize_paths else 'first'
    flow,reading = dict(routes['FLOW'],path_selection=policy),dict(READING,path_selection=policy)
    spec = dict(id='sorting',write_boxes=[box(*WRITE)],read_boxes=[box(*READ)],expected_views=[TOP['id']],
                components=[dict(id='cabinet_panel',position=[27,3,10],intent='为分拣柜收边并保留走道净宽')],
                detail_checks=[dict(id='turnover',operation_route=flow),
                               dict(id='reading_transfer',operation_route=reading),
                               dict(id='cabinet_cap',work_surface=dict(xz=[[27,8],[28,10]],y=3.5,
                                                                        clear_height=.5,min_size=[1,2])),
                               dict(id='return_worktop',work_surface=worktops['COUNTER']['check']),
                               dict(id='reading_worktop',work_surface=worktops['READING']['check'])])
    trial.issue(designer,spec)
    leaf = trial.claim('sorting')
    trial.call('heartbeat',ttl_seconds=600,**leaf)
    opened = trial.call('supervision_open',**leaf,tasks=[
        dict(id='panel',components=['cabinet_panel'],write_box=box(*WRITE),read_box=box(*READ))])
    actors = {row['participant']:row for row in opened['invitations']}
    request = dict(worktop_trim=dict(check='cabinet_cap',faces=['west','south'],lengths=[1],
                                    slab='dark_oak_slab',stair='dark_oak_stairs',panel='dark_oak_trapdoor',
                                    level=[],max_writes=1))
    lookup = dict(leaf,task_map=dict(cabinet_cap='panel'))
    raw = trial.call('supervision_detail_search',**lookup,search=request)
    choices = {row['face']:row for row in raw['candidates']}
    assert set(choices)=={'west','south'} and all(row['form']=='panel' for row in choices.values()),raw['issues']
    paths = {name:next(p for p in choices[face]['detail_checks'] if p['check']=='turnover')
             for name,face in (('aisle_side','west'),('front_edge','south'))}
    assert paths['aisle_side']['length']==paths['front_edge']['length']==12
    assert (paths['aisle_side']['minimum_width'],paths['front_edge']['minimum_width'])==(
        (1,1) if optimize_paths else (.625,1))
    objectives = [dict(metric='operation_length',check='turnover'),
                  dict(metric='operation_clearance_margin',check='turnover')]
    if optimize_paths:
        assert (paths['aisle_side']['turns'],paths['front_edge']['turns'])==(4,2)
        objectives.append(dict(metric='operation_turns',check='turnover'))
    ranked = trial.call('supervision_detail_search',**lookup,search=dict(request,selection='pareto',objectives=objectives))
    chosen, = ranked['candidates']
    assert chosen['face']=='south'
    assert len(ranked['selection']['entries'])==2 and ranked['selection']['pool_complete']
    checkpoint = trial.selected(leaf,actors,chosen)
    assert checkpoint['validation']['detail_checks']==chosen['detail_checks']
    receipt,evidence = accept_detail(trial,workspace,dict(id=TOP['id'],write=WRITE,camera=TOP),leaf,actors,chosen,checkpoint,
                                    review_note='对比两种等长布置，核对分拣柜挡板、窄点和台面站位。',
                                    component_id='cabinet_panel')
    selected = trial.select(receipt)
    merged = trial.call('plan_merge',**trial.merge_params(lead,selected))
    saved = trial.call('save_draft',**trial.merge_params(lead,selected),merge_sha256=merged['merge_sha256'],
                       technical_trial='pending_visual_review')
    after = WorkingModel.open(workspace,saved['source'],source_sha256=saved['source_sha256'])
    assert after.validate()['model_sha256']==merged['model_sha256'] and not saved['approval_created']
    assert len(merged['validation']['detail_access']['stops'])==10

    alternative = WorkingModel.open(workspace,baseline.source,source_sha256=baseline.source_sha256)
    alternative.patch(choices['west']['patches'])
    scratch = workspace/'aisle-side.snbt'
    save_master(scratch,alternative.model,alternative.walls)
    default_paths = paths
    if optimize_paths:
        default_flow = compile_operation_route(routes['FLOW'],baseline.model.size)
        default_paths = {}
        for name,current in (('aisle_side',alternative),('front_edge',after)):
            proof,issue = verify_operation_route(current.model,default_flow)
            assert issue is None and proof['turns']==5
            default_paths[name] = proof
        assert default_paths['aisle_side']['minimum_width']==.625
    assert default_paths['aisle_side']['bottleneck']['blocker']['position']==[26,3,9]
    tight = compile_operation_route(dict(routes['FLOW'],clearance_width=.75),baseline.model.size)
    wide,wide_issue = verify_operation_route(after.model,tight)
    narrow,narrow_issue = verify_operation_route(alternative.model,tight)
    assert wide_issue is None and narrow_issue is None and wide['length']==narrow['length']==12
    assert wide['legs'][0]['path']==default_paths['front_edge']['legs'][0]['path']
    assert narrow['legs'][0]['path']!=default_paths['aisle_side']['legs'][0]['path']
    cameras = workspace/'route-cameras.json'
    write_json(cameras,[TOP])
    for stage,source in (('narrow',scratch),('wide',after.source)):
        archive['render'](workspace,source,workspace/stage,cameras)
    views = [row for row in finish['VIEWS'] if row['id'] in ('overview','interior')]
    comparisons = finish['compare'](workspace,baseline,after,views)
    report = workspace/'trial.json'
    write_json(report,dict(source=saved['source'],source_sha256=saved['source_sha256'],
                           baseline_sha256=baseline.source_sha256,routes=paths,default_paths=default_paths,
                           ranking=ranked['selection'],
                           strict_width=dict(width=.75,wide=wide,narrow=narrow),validation=merged['validation'],
                           comparison=comparisons,**evidence))
    print(report)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--optimize-paths',action='store_true')
    args = parser.parse_args()
    args.output.mkdir(parents=True)
    run(args.source.resolve(),args.output.resolve(),optimize_paths=args.optimize_paths)
