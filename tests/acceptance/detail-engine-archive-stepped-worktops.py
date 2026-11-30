"""Refine both archive worktops and verify their connected high and low working areas."""

import argparse
from pathlib import Path
import runpy

prior = runpy.run_path(str(Path(__file__).with_name('detail-engine-archive-work-surface.py')))
archive,finish,Trial,WorkingModel,box,write_json = (
    prior[key] for key in ('archive','finish','Trial','WorkingModel','box','write_json'))

from nbt_building.work_surface import compile_work_surface, verify_work_surface
from nbt_registry import effective


LOW_COUNTER = dict(xz=[[22,10],[24,11]],y=3,clear_height=.5,min_size=[1,1],
                   station=dict(feet=[21.5,2,10.5],max_reach=2.75))
LOW_WRITING = dict(xz=[[13,20],[14,22]],y=3,clear_height=.5,min_size=[1,1],
                   station=dict(feet=[12.5,2,20.5],max_reach=2.75))
DISPLAY = dict(projection='orthographic',ortho_height=12,
               cuts=[dict(axis='y',position=6,removed_side='above')],
               lighting_options=dict(emissive_scale=.5))


COUNTER = dict(id='counter',title='借还台低位接书面',write=[[22,2,10],[23,2,10]],read=prior['COUNTER']['read'],
               host=[[22,1,10],[23,1,10]],check=dict(prior['COUNTER']['check'],
               step=dict(face='north',min_edge=1,surface=LOW_COUNTER,support=[[22,1,10],[23,1,10]])),
               camera=dict(id='counter',role='借还台的两级台面',eye=[11.4,18.2,.3],target=[22.6,3,11.1],
                           **DISPLAY))
READING = dict(id='writing',title='阅览桌低位置书面',write=[[13,2,20],[13,3,21]],read=prior['READING']['read'],
               host=[[13,1,20],[13,1,21]],check=dict(prior['READING']['check'],
               step=dict(face='west',min_edge=1,surface=LOW_WRITING,support=[[13,1,20],[13,1,21]])),
               camera=dict(id='writing',role='桌端置书面与连续写字面',eye=[-.8,16.4,10],target=[14.4,3.2,20.0],
                           **DISPLAY))


def alternatives(site):
    clear = []
    if site['id']=='counter':
        near,far = (22,2,10),(23,2,10)
        narrow = {near:'stripped_oak_wood[axis=x]'}
        extended = dict(narrow)
        extended[far] = 'stripped_oak_wood[axis=x]'
    else:
        near,far = (13,2,20),(13,2,21)
        narrow = {near:'dark_oak_stairs[facing=east,half=top]'}
        extended = dict(narrow)
        extended[far] = 'dark_oak_planks'
        clear = [[13,3,20]]
    detached = dict(extended)
    detached[near] = 'spruce_slab[type=bottom]'
    variants = [dict(id=key,blocks=[[list(pos),value] for pos,value in edits.items()])
                for key,edits in (('narrow',narrow),('extended',extended),('detached',detached))]
    return dict(nodes=[dict(id='tray',box=site['write'],replace=[list(pos) for pos in extended]+clear,variants=variants)],
                hosts=dict(floor=site['host']),contacts=[dict(part='tray',target='floor',face='down')])


def generated(trial,fields,site,objectives):
    if site['id']=='counter':
        preferred = 'oak'
        palettes = [dict(id=preferred,field='stripped_oak_wood[axis=x]'),dict(id='stone',field='polished_andesite')]
        replace,clear = ['dark_oak_stairs[facing=east,half=top]'],[]
    else:
        preferred = 'dark'
        palettes = [dict(id=preferred,field='dark_oak_planks',edge='dark_oak_stairs'),
                    dict(id='light',field='oak_planks',edge='oak_stairs')]
        replace,clear = ['spruce_stairs[facing=east,half=top]'],['spruce_slab[type=bottom]']
    request = dict(check='usable',palettes=palettes,replace=replace,clear=clear,max_writes=5)
    lease = dict(fields,task_map=dict(usable='tray'))
    search = dict(worktop_step=request,selection='pareto',objectives=objectives)
    result = trial.call('supervision_detail_search',**lease,search=search)
    assert len(result['candidates'])==4 and result['selection']['pool_complete'],result['issues']
    choice, = [row for row in result['candidates'] if row['palette']==preferred and row['secondary_area']==2]
    assert {row['secondary_area'] for row in result['candidates']}=={1,2}
    assert not result['proposal_created'] and not result['approval_created']
    bounded = trial.call('supervision_detail_search',**lease,search=dict(search,worktop_step=dict(
                         request,max_writes=len(choice['patches'])-1)))
    assert {row['secondary_area'] for row in bounded['candidates']}=={1}
    assert any(row['code']=='WORKTOP_STEP_WRITE_BUDGET' for row in bounded['issues'])
    if clear:
        blocked = trial.call('supervision_detail_search',**lease,search=dict(search,worktop_step=dict(request,clear=[])))
        assert not blocked['candidates']
        assert any(row['code']=='WORKTOP_STEP_CLEARANCE_OCCUPIED' for row in blocked['issues'])
    return result,choice


def repair(trial,workspace,site,baseline,auto):
    key = site['id']
    component = f'{key}_step'
    lease = trial.claim(key)
    trial.call('heartbeat',ttl_seconds=600,**lease)
    opened = trial.call('supervision_open',**lease,tasks=[
        dict(id='tray',components=[component],write_box=box(*site['write']),read_box=box(*site['read']))])
    actors = {row['participant']:row for row in opened['invitations']}
    fields = dict(lease,task_map=dict(tray='tray'))
    request = alternatives(site)
    raw = trial.call('supervision_detail_search',**fields,search=request)
    rejected = next(row for row in raw['candidates'] if row['choices']['tray']=='detached')
    objectives = [dict(metric='changed_blocks'),dict(metric='work_surface_step_area',check='usable'),
                  dict(metric='work_surface_shared_edge',check='usable')]
    measured = trial.call('supervision_detail_search',**fields,search=dict(request,work_surface_checks=['usable'],
                                                                           selection='pareto',objectives=objectives))
    choices = {row['choices']['tray']:row for row in measured['candidates']}
    assert set(choices)=={'narrow','extended'},measured['issues']
    failure = next(row for row in measured['issues'] if row['code']=='WORK_SURFACE_STEP_DISCONNECTED')
    assert failure['longest_usable_edge']==0
    choice = choices['extended']
    short, = choices['narrow']['work_surface_checks']
    complete, = choice['work_surface_checks']
    assert sorted(short['step']['size'])==[1,1] and sorted(complete['step']['size'])==[1,2]
    assert complete['step']['height_delta']==-.5 and complete['step']['shared_edge']==1
    assert len(complete['use_stops'])==2
    automatic = None
    if auto:
        automatic,generated_choice = generated(trial,fields,site,objectives)
        def states(candidate):
            return {tuple(row['pos']):(effective(row['after'][0]),row['after'][1]) for row in candidate['patches']}
        assert states(generated_choice)==states(choice)
        choice = generated_choice
    bad = trial.actor(actors['tray'],'supervision_propose',task_revision=0,depends_on={},
                      patches=rejected['task_patches']['tray'])
    rejected_checkpoint = trial.call('supervision_checkpoint',**lease,proposals=dict(tray=bad['sha256']),
                                     error='DETAIL_CHECK_FAILED')['details']
    assert rejected_checkpoint['code']=='WORK_SURFACE_STEP_DISCONNECTED'
    checkpoint = trial.selected(lease,actors,choice)
    verified, = checkpoint['validation']['detail_checks']
    assert verified==complete
    evidence_site = dict(site,camera=dict(site['camera'],ortho_height=16))
    receipt,evidence = prior['accept_worktop'](trial,workspace,evidence_site,lease,actors,choice,checkpoint,
                        review_note=f"核对{site['title']}和主台面之间的连续边及两侧操作位。",component_id=component)
    before,baseline_issue = verify_work_surface(baseline.model,compile_work_surface(site['check'],baseline.model.size))
    return receipt,dict(before=before or baseline_issue,after=complete,frontier=measured['selection'],automatic=automatic,
                        rejected=rejected_checkpoint,patches=choice['patches'],**evidence)


def run(source,workspace,*,auto=False):
    _,baseline = archive['clone'](source,workspace)
    trial = Trial(workspace)
    trial.parent_hash = baseline.source_sha256
    title = '借还台和阅览桌的双层工作面'
    trial.call('create',mode='text_only',task=title)
    whole = box((0,0,0),tuple(n-1 for n in baseline.model.size))
    trial.call('bind_baseline',run_revision=1,source=str(baseline.source),source_sha256=baseline.source_sha256,
               spaces=[dict(id='archive',purpose=title,box=whole)])
    lead = trial.claim('root','整体负责人')
    trial.call('heartbeat',ttl_seconds=600,**lead)
    trial.issue(lead,dict(id='interior',write_boxes=[whole],read_boxes=[whole]))
    designer = trial.claim('interior','室内负责人')
    sites = (COUNTER,READING)
    trial.issue(designer,*(dict(id=site['id'],write_boxes=[box(*site['write'])],read_boxes=[box(*site['read'])],
                              expected_views=[site['id']],components=[dict(id=f"{site['id']}_step",
                                  position=site['write'][0],intent=site['title'])],
                              detail_checks=[dict(id='usable',work_surface=site['check'])]) for site in sites))
    reviewed = [repair(trial,workspace,site,baseline,auto) for site in sites]
    selected = trial.select(*(receipt for receipt,_ in reviewed))
    merge = trial.call('plan_merge',**trial.merge_params(lead,selected))
    saved = trial.call('save_draft',**trial.merge_params(lead,selected),merge_sha256=merge['merge_sha256'],
                       technical_trial='pending_visual_review')
    after = WorkingModel.open(workspace,saved['source'],source_sha256=saved['source_sha256'])
    assert after.validate()['model_sha256']==merge['model_sha256'] and not saved['approval_created']
    assert len(merge['validation']['detail_access']['stops'])==4
    views = [view for view in finish['VIEWS'] if view['id'] in ('overview','interior')]
    views.extend(dict(site['camera'],id=f"{site['id']}_step") for site in sites)
    comparisons = finish['compare'](workspace,baseline,after,views)
    report = workspace/'trial.json'
    write_json(report,dict(source=saved['source'],source_sha256=saved['source_sha256'],
                           baseline_sha256=baseline.source_sha256,validation=merge['validation'],
                           zones={site['id']:row for site,(_,row) in zip(sites,reviewed,strict=True)},
                           comparisons=comparisons))
    print(report)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--auto',action='store_true')
    args = parser.parse_args()
    args.output.mkdir(parents=True)
    run(args.source.resolve(),args.output.resolve(),auto=args.auto)
