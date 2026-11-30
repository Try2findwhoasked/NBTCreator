"""Compare equal-area defects at a real roof-lining seam and save the full repair."""

import argparse
from pathlib import Path
import runpy

previous = runpy.run_path(str(Path(__file__).with_name('detail-engine-archive-work-surface.py')))
archive,finish,Trial,WorkingModel,box,read,write_json = (
    previous[key] for key in ('archive','finish','Trial','WorkingModel','box','read','write_json'))

from nbt_building.contact_seam import compile_contact_seam, verify_contact_seam
from nbt_composition.working_model import value_at
from nbt_refine import save_master


STRIPS = [dict(lo=[8,10,8],hi=[10,10,8.5],face='up',along='x'),
          dict(lo=[10,10,8],hi=[16,10,8.5],face='up',along='x')]
SEAM = dict(strips=STRIPS,max_missing_area=1,max_gap=1)
WRITE = [[9,10,8],[12,10,8]]
CUTS = [dict(axis=axis,position=at,removed_side=side)
        for axis,lo,hi in (('x',8,16),('y',9,11),('z',8,9)) for at,side in ((lo,'below'),(hi,'above'))]
VIEW = dict(id='roof_join',role='真屋面和木衬接缝剖切',eye=[12,10.1,-8],target=[12,10.1,8],
            projection='orthographic',ortho_height=16,cuts=CUTS)
ITEM = dict(id='roof_join',write=[[8,9,8],[15,10,8]],camera=VIEW)
FAULTS = tuple((x,10,8) for x in range(9,13))


def prepare(root, workspace):
    receipt = read(root/'trial.json')
    source = WorkingModel.open(root,root/receipt['source'],source_sha256=receipt['source_sha256'])
    effect = compile_contact_seam(SEAM,source.model.size)
    original, issue = verify_contact_seam(source.model,effect)
    assert issue is None and original['contact_area']==4
    clone = WorkingModel(workspace,source.model.size,source.context)
    clone.model.blocks, clone.walls = dict(source.model.blocks),set(source.walls)
    clone.open_declared()
    slabs = {'minecraft:deepslate_tiles':'deepslate_tile_slab[type=top]',
             'minecraft:polished_deepslate':'polished_deepslate_slab[type=top]'}
    clone.patch([dict(pos=list(p),before=value_at(source.model,source.walls,p),
                      after=['minecraft:'+slabs[source.model.get(p)],p in source.walls]) for p in FAULTS])
    assert verify_contact_seam(clone.model,effect)[1]['longest_gap']==4
    saved = clone.save_draft(name_zh='折岸档案廊')
    baseline = WorkingModel.open(workspace,saved['source'],source_sha256=saved['source_sha256'])
    return source,baseline


def run(root, workspace, auto_repair=False):
    original,baseline = prepare(root,workspace)
    trial = Trial(workspace)
    trial.parent_hash = baseline.source_sha256
    title = '等面积断缝实模对照及完整接面修复'
    trial.call('create',mode='text_only',task=title)
    read_scope = box([7,8,7],[16,11,9])
    trial.call('bind_baseline',run_revision=1,source=str(baseline.source),source_sha256=trial.parent_hash,
               spaces=[dict(id='roof',purpose=title,box=read_scope)])
    lead = trial.claim('root','整体负责人')
    trial.call('heartbeat',ttl_seconds=600,**lead)
    area = box(*WRITE)
    trial.issue(lead,dict(id='roof',write_boxes=[area],read_boxes=[read_scope]))
    designer = trial.claim('roof','屋面负责人')
    spec = dict(id='roof_join',write_boxes=[area],read_boxes=[read_scope],expected_views=['roof_join'],
                components=[dict(id='caps',position=list(FAULTS[0]),intent='消除木衬与屋面的连续缺口')],
                detail_checks=[dict(id='interface',contact_seam=SEAM)])
    trial.issue(designer,dict(spec,id='too_narrow',read_boxes=[box([7,10,7],[16,11,9])]),error='SCOPE_EXCEEDED')
    trial.issue(designer,spec)
    lease = trial.claim('roof_join')
    trial.call('heartbeat',ttl_seconds=600,**lease)
    opened = trial.call('supervision_open',**lease,tasks=[dict(id='roof',components=['caps'],
                        write_box=area,read_box=read_scope)])
    actors = {row['participant']:row for row in opened['invitations']}
    alterations = {'cluster':{11,12},'split':{10,12},'closed':{9,10,11,12}}
    variants = [dict(id=key,blocks=[[list(p),(original if p[0] in xs else baseline).model.get(p),p in baseline.walls]
                                    for p in FAULTS]) for key,xs in alterations.items()]
    search = dict(nodes=[dict(id='tiles',box=WRITE,replace=[list(p) for p in FAULTS],variants=variants)],
                  hosts=dict(lining=[[9,9,8],[12,9,8]]),contacts=[dict(part='tiles',target='lining',face='down')])
    mapping = dict(tiles='roof')
    unrestricted = trial.call('supervision_detail_search',**lease,task_map=mapping,search=search)
    choices = {row['choices']['tiles']:row for row in unrestricted['candidates']}
    assert choices.keys()==alterations.keys(),unrestricted['issues']
    constraints = [dict(metric='changed_blocks'),dict(metric='seam_missing_area',check='interface'),
                   dict(metric='seam_longest_gap',check='interface')]
    qualified = trial.call('supervision_detail_search',**lease,task_map=mapping,search=dict(search,
                    contact_seam_checks=['interface'],selection='pareto',objectives=constraints))
    frontier = {row['choices']['tiles']:row for row in qualified['candidates']}
    assert set(frontier)=={'split','closed'},qualified
    rejection = next(row for row in qualified['issues'] if row['code']=='CONTACT_SEAM_GAP')
    assert (rejection['missing_area'],rejection['longest_gap'])==(1,2)
    split, = frontier['split']['contact_seam_checks']
    assert (split['missing_area'],split['longest_gap'])==(1,1)
    automatic = None
    winner = frontier['closed']
    if auto_repair:
        recipes = [{'from':baseline.model.get(p),'to':[original.model.get(p)]}
                   for p in (FAULTS[0],FAULTS[1])]
        request = dict(check='interface',replacements=recipes,max_writes=4)
        automatic = trial.call('supervision_detail_search',**lease,task_map=dict(interface='roof'),
                               search=dict(seam_repair=request))
        assert automatic['attempted']==11 and automatic['eligible_positions']==4
        assert automatic['minimum_writes']==2 and not automatic['required_positions']
        assert not automatic['proposal_created'] and automatic['task_revisions']=={'roof':0}
        assert {tuple(row['values']) for row in automatic['selection']['entries']}=={(2,1,1),(3,.5,1),(4,0,0)}
        assert automatic['selection']['pool_complete']
        winner, = [row for row in automatic['candidates'] if row['detail_checks'][0]['missing_area']==0]
        assert {tuple(row['pos']) for row in winner['patches']}==set(FAULTS)
        bounded = trial.call('supervision_detail_search',**lease,task_map=dict(interface='roof'),
                             search=dict(seam_repair=dict(request,max_trials=1)))
        assert bounded['search_truncated'] and not bounded['selection']['pool_complete']
        constrained = trial.call('supervision_detail_search',**lease,task_map=dict(interface='roof'),
                                 search=dict(seam_repair=dict(request,max_writes=1)))
        assert constrained['status']=='infeasible' and not constrained['candidates'] and constrained['attempted']==0
    dropped = trial.actor(actors['roof'],'supervision_propose',task_revision=0,depends_on={},
                          patches=choices['cluster']['patches'])
    refused = trial.call('supervision_checkpoint',**lease,proposals={'roof':dropped['sha256']},
                         error='DETAIL_CHECK_FAILED')['details']
    assert refused['code']=='CONTACT_SEAM_GAP'
    checkpoint = trial.selected(lease,actors,winner)
    winner_proof = winner['detail_checks'] if auto_repair else winner['contact_seam_checks']
    assert checkpoint['validation']['detail_checks']==winner_proof
    receipt,evidence = previous['accept_worktop'](trial,workspace,ITEM,lease,actors,winner,checkpoint,
                        review_note='同机位复核屋面下侧接合；保存方案闭合全部声明接面。',component_id='caps')
    selected = trial.select(receipt)
    merged = trial.call('plan_merge',**trial.merge_params(lead,selected))
    saved = trial.call('save_draft',**trial.merge_params(lead,selected),merge_sha256=merged['merge_sha256'],
                       technical_trial='pending_visual_review')
    model = WorkingModel.open(workspace,saved['source'],source_sha256=saved['source_sha256'])
    assert model.validate()['model_sha256']==original.validate()['model_sha256']
    assert not saved['approval_created']
    cameras = workspace/'section.json'
    write_json(cameras,[VIEW])
    for key in ('cluster','split','closed'):
        candidate = WorkingModel.open(workspace,baseline.source,source_sha256=baseline.source_sha256)
        candidate.patch(choices[key]['patches'])
        model_path = workspace/(key+'.snbt')
        save_master(model_path,candidate.model,candidate.walls)
        archive['render'](workspace,model_path,workspace/key,cameras)
    report = workspace/'trial.json'
    write_json(report,dict(source=saved['source'],source_sha256=saved['source_sha256'],
                           baseline_sha256=baseline.source_sha256,original_sha256=original.source_sha256,
                           rejected=rejection,checkpoint_issue=refused,split=split,
                           closed=winner_proof[0],selection=qualified['selection'],automatic=automatic,**evidence))
    print(report)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--auto-repair',action='store_true')
    args = parser.parse_args()
    args.output.mkdir(parents=True)
    run(args.source.resolve(),args.output.resolve(),args.auto_repair)
