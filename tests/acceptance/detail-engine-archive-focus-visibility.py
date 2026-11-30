"""Filter furniture placements that would hide the archive's entrance display."""

import argparse
from pathlib import Path
import runpy

previous = runpy.run_path(str(Path(__file__).with_name('detail-engine-archive-display-wall.py')))
archive, finish, Trial, WorkingModel, box, write_json = (
    previous[key] for key in ('archive','finish','Trial','WorkingModel','box','write_json'))

from nbt_building.focus_visibility import compile_focus_visibility, verify_focus_visibility
from nbt_collision import check_routes
from nbt_refine import save_master


VIEWS = [
    dict(id='arrival',feet=[14.5,2,8.5],look_at=[7.45,3.75,9],fov=69),
    dict(id='near',feet=[12.5,2,8.5],look_at=[7.45,3.75,9],fov=72),
]
FOCUS = dict(views=VIEWS,targets=[
    dict(id='lantern',position=[7,4,8],face='east',min_percent=50,
         state='lantern[hanging=false,waterlogged=false]'),
    dict(id='books',position=[7,3,9],face='east',min_percent=60,state='bookshelf'),
])
WRITE = [[8,2,8],[11,5,10]]
ITEM = dict(id='focus',write=WRITE,camera=dict(id='focus',role='斜俯核对端柜接合',
            eye=[12,6.55,8.3],target=[8.2,3.8,9.5],projection='orthographic',ortho_height=16))


def cabinet(name,x,z):
    materials = ('chiseled_bookshelf[facing=east]','bookshelf','bookshelf','dark_oak_slab[type=bottom]')
    return dict(id=name,blocks=[[[x,y,z],value] for y,value in enumerate(materials,2)])


def run(source, workspace, tradeoffs=False):
    _, baseline = archive['clone'](source,workspace)
    trial = Trial(workspace)
    trial.parent_hash = baseline.source_sha256
    title = '增加西侧端柜并保住入口陈列的视线'
    trial.call('create',mode='text_only',task=title)
    whole = box([0,0,0],[n-1 for n in baseline.model.size])
    trial.call('bind_baseline',run_revision=1,source=str(baseline.source),source_sha256=trial.parent_hash,
               spaces=[dict(id='archive',purpose=title,box=whole)])
    lead = trial.claim('root','整体负责人')
    trial.call('heartbeat',ttl_seconds=600,**lead)
    trial.issue(lead,dict(id='interior',write_boxes=[whole],read_boxes=[whole]))
    designer = trial.claim('interior','室内负责人')
    grant, sight = box(*WRITE),box([7,1,7],[15,6,11])
    spec = dict(id='focus',write_boxes=[grant],read_boxes=[sight],expected_views=['focus'],
                components=[dict(id='end_case',position=[8,2,10],intent='衔接现有陈列的窄端柜')],
                detail_checks=[dict(id='entry_focus',focus_visibility=FOCUS)])
    trial.issue(designer,dict(spec,id='cut_scope',read_boxes=[box([8,1,7],[15,6,11])]),error='SCOPE_EXCEEDED')
    trial.issue(designer,spec)
    lease = trial.claim('focus')
    trial.call('heartbeat',ttl_seconds=600,**lease)
    opened = trial.call('supervision_open',**lease,tasks=[dict(id='case',components=['end_case'],
                        write_box=grant,read_box=sight)])
    actors = {row['participant']:row for row in opened['invitations']}
    request = dict(nodes=[dict(id='item',box=WRITE,variants=[cabinet('middle',11,8),cabinet('edge',8,10)])],
                   hosts=dict(floor=[[8,1,8],[11,1,10]]),contacts=[dict(part='item',target='floor',face='down')])
    mapping = dict(item='case')
    raw = trial.call('supervision_detail_search',**lease,search=request,task_map=mapping)
    by_name = {row['choices']['item']:row for row in raw['candidates']}
    assert by_name.keys()=={'edge','middle'},raw['issues']
    checked = trial.call('supervision_detail_search',**lease,task_map=mapping,
                         search=dict(request,focus_visibility_checks=['entry_focus']))
    choice, = checked['candidates']
    assert choice['choices']['item']=='edge'
    ranking = None
    if tradeoffs:
        ranking = trial.call('supervision_detail_search',**lease,task_map=mapping,
                    search=dict(request,focus_visibility_checks=['entry_focus'],selection='pareto',
                                objectives=[dict(metric='changed_blocks'),
                                            dict(metric='focus_minimum_visible',check='entry_focus')]))
        winner, = ranking['selection']['entries']
        finalist, = ranking['candidates']
        assert winner['candidate_sha256']==finalist['candidate_sha256']==choice['candidate_sha256']
        assert winner['values']==[4,100] and winner['previewed']
        assert any(row['code']=='FOCUS_VISIBILITY_TOO_LOW' for row in ranking['issues'])
    report = next(row for row in checked['issues'] if row['code']=='FOCUS_VISIBILITY_TOO_LOW')
    hidden = [row for row in report['failures'] if row['target']=='lantern']
    assert len(hidden)==2 and all(row['visible_percent']==0 for row in hidden)
    assert all(row['blockers'][0]['position']==[11,3,8] for row in hidden)
    bad_patch = by_name['middle']['patches']
    bad = trial.actor(actors['case'],'supervision_propose',task_revision=0,depends_on={},patches=bad_patch)
    denied = trial.call('supervision_checkpoint',**lease,proposals=dict(case=bad['sha256']),
                        error='DETAIL_CHECK_FAILED')['details']
    assert denied['code']=='FOCUS_VISIBILITY_TOO_LOW'
    checkpoint = trial.selected(lease,actors,choice)
    assert checkpoint['validation']['detail_checks']==choice['focus_visibility_checks']
    receipt,evidence = previous['previous']['accept_worktop'](trial,workspace,ITEM,lease,actors,choice,checkpoint,
                        review_note='复核端柜正面、灯龛和书脊从实际来路都能看到。',component_id='end_case')
    selected = trial.select(receipt)
    merged = trial.call('plan_merge',**trial.merge_params(lead,selected))
    assert len(merged['validation']['detail_access']['stops'])==2
    saved = trial.call('save_draft',**trial.merge_params(lead,selected),merge_sha256=merged['merge_sha256'],
                       technical_trial='pending_visual_review')
    after = WorkingModel.open(workspace,saved['source'],source_sha256=saved['source_sha256'])
    assert after.validate()['model_sha256']==merged['model_sha256'] and after.walls==baseline.walls
    effect = compile_focus_visibility(FOCUS,after.model.size)
    kept, issue = verify_focus_visibility(after.model,effect)
    assert issue is None and all(row['visible_percent']==100 for row in kept['measurements'])
    passway = check_routes(after.model,[14.5,2,8.5],{'display':[10.5,2,8.5]},clearance_width=1.2)
    assert passway['passed']

    scene_views = [finish['VIEWS'][0],next(v for v in finish['VIEWS'] if v['id']=='interior')]
    scene_views += [dict(id=v['id'],role='从入口看西侧灯龛' if v['id']=='arrival' else '从主廊看西侧灯龛',
                        eye=[v['feet'][0],v['feet'][1]+1.62,v['feet'][2]],target=v['look_at'],fov=v['fov']) for v in VIEWS]
    comparisons = finish['compare'](workspace,baseline,after,scene_views)
    alternate = WorkingModel.open(workspace,baseline.source,source_sha256=baseline.source_sha256)
    alternate.patch(bad_patch)
    model = workspace/'middle.snbt'
    save_master(model,alternate.model,alternate.walls)
    camera = workspace/'focus-alternatives.json'
    write_json(camera,scene_views[-2:])
    archive['render'](workspace,model,workspace/'middle',camera)
    result = workspace/'trial.json'
    write_json(result,dict(source=saved['source'],source_sha256=saved['source_sha256'],
                          baseline_sha256=baseline.source_sha256,kept=kept,rejected=report,
                          checkpoint_issue=denied,access=merged['validation']['detail_access'],
                          passway=passway['targets'][0],comparison=comparisons,tradeoffs=ranking,**evidence))
    print(result)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--tradeoffs',action='store_true')
    args = parser.parse_args()
    args.output.mkdir(parents=True)
    run(args.source.resolve(),args.output.resolve(),args.tradeoffs)
