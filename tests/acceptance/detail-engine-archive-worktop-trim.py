"""Replace the archive's bulky worktop edges using signed thin-panel search."""

import argparse
from pathlib import Path
import runpy

previous = runpy.run_path(str(Path(__file__).with_name('detail-engine-archive-work-surface.py')))
archive,finish,Trial,WorkingModel,box,read,write_json = (
    previous[key] for key in ('archive','finish','Trial','WorkingModel','box','read','write_json'))

from nbt_building.work_surface import compile_work_surface, verify_work_surface


COUNTER = dict(previous['COUNTER'],write=[[21,3,11],[23,3,12]],
               trim=dict(faces=['east','west'],lengths=[1,2],slab='polished_andesite_slab[type=bottom]',
                         stair='polished_andesite_stairs',panel='dark_oak_trapdoor',
                         level=[[22,3,11],[22,3,12]]))
READING = dict(previous['READING'],write=[[14,3,19],[16,3,21]],
               trim=dict(faces=['south','north'],lengths=[1,2],slab='oak_slab[type=bottom]',
                         stair='spruce_stairs',panel='dark_oak_trapdoor',level=[[14,3,20]]))


def run_leaf(trial, workspace, item, spec, baseline, tradeoffs):
    key = item['id']
    lease = trial.claim(key)
    trial.call('heartbeat',ttl_seconds=600,**lease)
    opened = trial.call('supervision_open',**lease,tasks=[dict(id='trim',components=[f'{key}_trim'],
                        write_box=spec['write_boxes'][0],read_box=spec['read_boxes'][0])])
    actors = {row['participant']:row for row in opened['invitations']}
    recipe = dict(item['trim'],check='usable',max_writes=8)
    search = trial.call('supervision_detail_search',**lease,task_map=dict(usable='trim'),
                        search=dict(worktop_trim=recipe))
    assert not search['proposal_created'] and search['task_revisions']=={'trim':0}
    ranking = None
    if tradeoffs:
        objectives = [dict(metric='changed_blocks'),dict(metric='work_surface_area',check='usable'),
                      dict(metric='trim_length'),dict(metric='trim_relief_volume')]
        ranking = trial.call('supervision_detail_search',**lease,task_map=dict(usable='trim'),
                             search=dict(worktop_trim=recipe,selection='pareto',objectives=objectives))
        frontier = ranking['selection']
        selected = {tuple(row['values']) for row in frontier['entries'] if row['dominated_by'] is None}
        expected = ({(3,2,1,.09375),(1,1,1,.25)} if key=='counter' else
                    {(3,3,2,.1875),(2,3,1,.09375),(1,2,1,.25)})
        assert selected==expected and frontier['pool_complete'] and frontier['preview_complete'],frontier
        actual = {row['candidate_sha256'] for row in ranking['candidates']}
        assert actual=={row['candidate_sha256'] for row in frontier['entries'] if row['dominated_by'] is None}
        assert all(not row['dominated_by'] or row['dominated_by'] in actual for row in frontier['entries'])
    choice = search['candidates'][0]
    assert choice['form']=='panel' and choice['width']==3/16,search['issues']
    assert choice['face']==item['trim']['faces'][0]
    assert any(row['code']=='DETAIL_CHECK_FAILED' and row['details']['code']=='WORK_SURFACE_TOO_SMALL'
               for row in search['issues'])
    if key=='counter':
        assert choice['length']==1
        assert any(row['code']=='WORKTOP_TRIM_OCCUPIED' and row['form']=='panel' and row['length']==2
                   for row in search['issues'])
    else:
        assert choice['length']==2
    station = choice['detail_access']['stops'][0]
    assert station['reachable']
    blocked = trial.call('supervision_detail_search',**lease,task_map=dict(usable='trim'),
                         search=dict(worktop_trim=dict(recipe,max_writes=1)))
    assert not any(row['form']=='panel' and row['face']==choice['face'] for row in blocked['candidates'])
    checked = trial.selected(lease,actors,choice)
    proof, = checked['validation']['detail_checks']
    assert proof==choice['detail_checks'][0]
    baseline_proof, issue = verify_work_surface(baseline.model,compile_work_surface(item['check'],baseline.model.size))
    assert issue is None and proof['size'][0]>baseline_proof['size'][0] and proof['size'][1]==baseline_proof['size'][1]
    receipt,evidence = previous['accept_worktop'](trial,workspace,item,lease,actors,choice,checked)
    return receipt,dict(baseline=baseline_proof,choice=choice,options=search,tradeoffs=ranking,**evidence)


def run(source, workspace, tradeoffs=False):
    _, baseline = archive['clone'](source,workspace)
    trial = Trial(workspace)
    trial.parent_hash = baseline.source_sha256
    trial.call('create',mode='text_only',task='折岸两处台面换为侧挂薄木收边')
    whole = box([0,0,0],[n-1 for n in baseline.model.size])
    trial.call('bind_baseline',run_revision=1,source=str(baseline.source),source_sha256=trial.parent_hash,
               spaces=[dict(id='archive',purpose='服务台与阅览桌',box=whole)])
    lead = trial.claim('root','整体负责人')
    trial.call('heartbeat',ttl_seconds=600,**lead)
    trial.issue(lead,dict(id='interior',write_boxes=[whole],read_boxes=[whole]))
    designer = trial.claim('interior','室内负责人')
    items = COUNTER,READING
    specs = [dict(id=item['id'],write_boxes=[box(*item['write'])],read_boxes=[box(*item['read'])],
                  expected_views=[item['id']],components=[dict(id=f"{item['id']}_trim",position=item['write'][0],
                                                               intent='贴合原台面的薄木收边')],
                  detail_checks=[dict(id='usable',work_surface=item['check'])]) for item in items]
    trial.issue(designer,*specs)
    reviewed = [run_leaf(trial,workspace,item,spec,baseline,tradeoffs) for item,spec in zip(items,specs)]
    selected = trial.select(*(receipt for receipt,_ in reviewed))
    merged = trial.call('plan_merge',**trial.merge_params(lead,selected))
    assert len(merged['validation']['detail_access']['stops'])==2
    support = merged['validation']['fixture_support']
    assert support['checked_fixtures']>=3 and not support['unverified_new_fixtures'] and not support['local_only_new_fixtures']
    saved = trial.call('save_draft',**trial.merge_params(lead,selected),merge_sha256=merged['merge_sha256'],
                       technical_trial='pending_visual_review')
    after = WorkingModel.open(workspace,saved['source'],source_sha256=saved['source_sha256'])
    assert after.validate()['model_sha256']==merged['model_sha256'] and after.walls==baseline.walls
    views = [row for row in read(source/'cameras.json') if row['id'] in ('overview','interior','counter','reading_bay')]
    comparisons = finish['compare'](workspace,baseline,after,views)
    report = workspace/'trial.json'
    write_json(report,dict(source=saved['source'],source_sha256=saved['source_sha256'],
                           baseline_sha256=baseline.source_sha256,zones={item['id']:detail for item,(_,detail)
                                                                        in zip(items,reviewed)},
                           validation=merged['validation'],comparisons=comparisons))
    print(report)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--tradeoffs',action='store_true')
    args = parser.parse_args()
    args.output.mkdir(parents=True)
    run(args.source.resolve(),args.output.resolve(),args.tradeoffs)
