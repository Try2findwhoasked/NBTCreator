"""Repair a turned archive's clerestory and roof lining from one unturned reference."""

import argparse
from functools import cache
from pathlib import Path
import runpy
from shutil import copyfile

window = runpy.run_path(str(Path(__file__).with_name('detail-engine-archive-precise-window-joint.py')))
roof = window['fixture']
archive, Trial, WorkingModel, box, read, write_json = (
    window[key] for key in ('archive','Trial','WorkingModel','box','read','write_json'))
accept_detail = roof['previous']['accept_worktop']

from nbt_building.contact_seam import compile_contact_seam, verify_contact_seam
from nbt_composition.working_model import value_at
from nbt_review.seam_template import SeamFrame, extract_seam_template


def turn_box(frame,lo,hi):
    pairs = tuple(zip(frame.position(lo),frame.position(hi),strict=True))
    return box([min(pair) for pair in pairs],[max(pair) for pair in pairs])


def turn_camera(frame,view):
    output = dict(view,eye=frame.position(view['eye'],continuous=True),
                  target=frame.position(view['target'],continuous=True))
    if 'cuts' in view:
        output['cuts'] = []
        for cut in view['cuts']:
            axis = 'xyz'.index(cut['axis'])
            mapped,sign = frame.axes[axis]
            point = [0,0,0]
            point[axis] = cut['position']
            side = cut['removed_side']
            output['cuts'].append(dict(axis='xyz'[mapped],position=frame.position(point,continuous=True)[mapped],
                                       removed_side=side if sign>0 else ('above' if side=='below' else 'below')))
    return output


def prepare(workspace,original,frame,faults):
    context = dict(original.context,start=frame.position(original.context['start'],continuous=True),
                   targets={key:frame.position(value,continuous=True)
                            for key,value in original.context['targets'].items()})
    turn_state = cache(frame.state)
    working = WorkingModel(workspace,frame.size,context)
    working.model.blocks = {tuple(frame.position(pos)):turn_state(value) for pos,value in original.model.blocks.items()}
    working.walls = {tuple(frame.position(pos)) for pos in original.walls}
    working.open_declared()
    expected = working.validate()['model_sha256']
    working.patch([dict(pos=list(pos),before=value_at(working.model,working.walls,pos),after=[turn_state(value),pos in working.walls])
                   for pos,value in faults.items()])
    saved = working.save_draft(name_zh='折岸档案廊')
    baseline = WorkingModel.open(workspace,saved['source'],source_sha256=saved['source_sha256'])
    return baseline,expected


def repair(trial,workspace,parent,site,reference,turns):
    key,area,scope,camera = (site[k] for k in ('id','area','scope','camera'))
    title = site['title']
    component = f'{key}_join'
    trial.issue(parent,dict(id=key,write_boxes=[area],read_boxes=[scope],expected_views=[camera['id']],
                            components=[dict(id=component,position=site['component'],intent=title)],
                            detail_checks=[dict(id='seam',contact_seam=site['template']['contact_seam'])]))
    leaf = trial.claim(key)
    trial.call('heartbeat',ttl_seconds=600,**leaf)
    opened = trial.call('supervision_open',**leaf,tasks=[
        dict(id='repair',components=[component],write_box=area,read_box=scope)])
    actors = {row['participant']:row for row in opened['invitations']}
    spec = dict(check='seam',reference=reference,max_writes=len(site['positions']))
    if site.get('one_trial'):
        spec['max_trials'] = 1
    search = dict(seam_repair=spec)
    found = trial.call('supervision_detail_search',**leaf,task_map=dict(seam='repair'),search=search)
    chosen, = found['candidates']
    assert found['reference']['quarter_turns']==turns
    if 'match' in reference:
        match = found['reference']['match']
        assert found['reference']['translation']==[0,0,0] and match['matching_offsets']==1
        assert {row['quarter_turns'] for row in match['orientations']}==set(range(4))
    assert {tuple(edit['pos']) for edit in chosen['patches']}==set(site['positions'])
    limited = None
    if site.get('one_trial'):
        assert found['attempted']==1 and found['selection']['pool_complete']
        assert found['minimum_writes']==len(site['positions'])
        limited = trial.call('supervision_detail_search',**leaf,task_map=dict(seam='repair'),
                             search=dict(seam_repair=dict(spec,max_writes=len(site['positions'])-1)))
        assert (limited['attempted'],limited['issues'][0]['code'])==(0,'SEAM_REPAIR_WRITE_BUDGET')
    checkpoint = trial.selected(leaf,actors,chosen)
    measured, = checkpoint['validation']['detail_checks']
    assert measured['missing_area']==0 and measured.get('intruded_area',0)==0
    item = dict(id=camera['id'],write=[area['lo'],area['hi']],camera=camera)
    receipt,proof = accept_detail(trial,workspace,item,leaf,actors,chosen,checkpoint,
                                  review_note=title,component_id=component)
    return receipt,dict(template=site['template'],search=found,repaired=measured,write_budget_control=limited,**proof)


def run(source,workspace,*,long_run=False,turns=1,orientation_search=False):
    saved = read(source/'trial.json')
    original = WorkingModel.open(source,source/saved['source'],source_sha256=saved['source_sha256'])
    copy = workspace/'references/original.snbt'
    copy.parent.mkdir()
    copyfile(original.source,copy)
    reference = dict(source=copy.relative_to(workspace).as_posix(),source_sha256=original.source_sha256,quarter_turns=turns)
    frame = SeamFrame(original.model.size,quarter_turns=turns)
    window_regions = [dict(lo=[8,6,25],hi=[11,6,26],face='up',along='x'),
                      dict(lo=[10,6,25],hi=[10,7,26],face='east',along='y')]
    window_faults = {window['SILL_POS']:window['FAULTS'][window['SILL_POS']],
                     window['PANE_POS']:window['SOLID_GLASS']}
    slabs = {'minecraft:deepslate_tiles':'deepslate_tile_slab[type=top]',
             'minecraft:polished_deepslate':'polished_deepslate_slab[type=top]'}
    roof_positions = [(x,10,8) for x in range(9,27)] if long_run else roof['FAULTS']
    roof_faults = {pos:slabs[original.model.get(pos)] for pos in roof_positions}
    roof_regions,roof_view,roof_scope = roof['STRIPS'],roof['VIEW'],([7,8,7],[16,11,9])
    if long_run:
        roof_regions = [dict(lo=[7,10,8],hi=[30,10,8.5],face='up',along='x')]
        roof_scope = ([6,8,7],[30,11,9])
        cuts = [dict(cut,position=7 if cut['removed_side']=='below' else 30)
                if cut['axis']=='x' else cut for cut in roof_view['cuts']]
        roof_view = dict(roof_view,eye=[18.5,10.1,-8],target=[18.5,10.1,8],ortho_height=19,cuts=cuts)
    all_faults,sites = {},[]
    anchor_points = dict(window=[(7,5,26)],lining=[(7,8,7),(16,9,9)])
    for key,title,view,regions,faults,read_bounds,resolution in (
        ('window','按原朝向参考恢复高侧窗连接和留空',window['SIDE_VIEW'],window_regions,window_faults,([7,4,24],[11,7,26]),16),
        ('lining','按原朝向参考恢复檐下木衬接面',roof_view,roof_regions,roof_faults,roof_scope,2),
    ):
        positions = [tuple(frame.position(pos)) for pos in faults]
        all_faults.update(zip(positions,faults.values(),strict=True))
        template = extract_seam_template(workspace,dict(reference,regions=regions,resolution=resolution,
                                                         preserve_voids=key=='window'))
        assert template['status']=='template_ready',template
        provider = reference
        if orientation_search:
            provider = {key:value for key,value in reference.items() if key!='quarter_turns'}
            provider['match'] = dict(source_box=box(*read_bounds),
                                     anchors=[frame.position(pos) for pos in anchor_points[key]],
                                     orientations=[dict(quarter_turns=n) for n in range(4)])
        sites.append(dict(id=key,title=title,template=template,positions=positions,component=list(positions[0]),
                          camera=turn_camera(frame,view),scope=turn_box(frame,*read_bounds),one_trial=long_run,provider=provider,
                          area=box([min(p) for p in zip(*positions)],[max(p) for p in zip(*positions)])))

    baseline,expected = prepare(workspace,original,frame,all_faults)
    window_effect = compile_contact_seam(sites[0]['template']['contact_seam'],frame.size)
    _,window_fault = verify_contact_seam(baseline.model,window_effect)
    assert (window_fault['missing_area'],window_fault['intruded_area'])==(.0625,1.75)
    trial = Trial(workspace)
    trial.parent_hash = baseline.source_sha256
    whole = box((0,0,0),tuple(n-1 for n in frame.size))
    trial.call('create',mode='text_only',task='转向后的高侧窗与檐下木衬接面')
    trial.call('bind_baseline',run_revision=1,source=str(baseline.source),source_sha256=trial.parent_hash,
               spaces=[dict(id='shell',purpose='整栋外壳',box=whole)])
    lead = trial.claim('root','整体负责人')
    trial.call('heartbeat',ttl_seconds=600,**lead)
    trial.issue(lead,dict(id='shell',write_boxes=[row['area'] for row in sites],read_boxes=[whole]))
    parent = trial.claim('shell','外壳负责人')
    repairs = [repair(trial,workspace,parent,site,site['provider'],turns) for site in sites]
    selected = trial.select(*(receipt for receipt,_ in repairs))
    merge = trial.call('plan_merge',**trial.merge_params(lead,selected))
    saved = trial.call('save_draft',**trial.merge_params(lead,selected),merge_sha256=merge['merge_sha256'],
                       technical_trial='pending_visual_review')
    after = WorkingModel.open(workspace,saved['source'],source_sha256=saved['source_sha256'])
    assert after.validate()['model_sha256']==expected and not saved['approval_created']

    rear_views = runpy.run_path(str(Path(__file__).with_name('detail-engine-archive-rear-reveals.py')))
    camera_file = workspace/'comparison-cameras.json'
    write_json(camera_file,[turn_camera(frame,rear_views['OVERVIEW']),*(row['camera'] for row in sites)])
    for key,model in (('before',baseline),('after',after)):
        archive['render'](workspace,model.source,workspace/key,camera_file)
    report = workspace/'trial.json'
    write_json(report,dict(reference=reference,orientation_search=orientation_search,baseline_sha256=baseline.source_sha256,
                           source=saved['source'],source_sha256=saved['source_sha256'],
                           rotated_reference_model_sha256=expected,accepted_model_sha256=after.validate()['model_sha256'],
                           repairs={site['id']:result for site,(_,result) in zip(sites,repairs,strict=True)}))
    print(report)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--long-run',action='store_true')
    parser.add_argument('--turns',type=int,choices=[1,3],default=1)
    parser.add_argument('--orientation-search',action='store_true')
    args = parser.parse_args()
    if args.orientation_search and args.long_run:
        parser.error('--orientation-search uses the short lining fixture')
    args.output.mkdir(parents=True)
    run(args.source.resolve(),args.output.resolve(),long_run=args.long_run,turns=args.turns,
        orientation_search=args.orientation_search)
