"""Replay the archived roof revisions through the continuity and supervision gates."""

import argparse
from pathlib import Path
import runpy

finish = runpy.run_path(str(Path(__file__).with_name('detail-engine-archive-finish.py')))
archive = finish['ARCHIVE']
Trial, WorkingModel, box, read, write_json = (
    archive[key] for key in ('Trial', 'WorkingModel', 'box', 'read', 'write_json'))

from detail_fixture import render_source
from nbt_assembly import Volume
from nbt_building.roof_continuity import compile_roof_continuity, verify_roof_continuity
from nbt_composition.working_model import value_at
from nbt_review.detail_diagnostics import compare_detail


AREA = [[6,10,6],[30,11,26]]
REQUIREMENT = dict(outline=finish['ROOF_OUTLINE'], y_range=[10,11],
                   max_interior_run=0, max_eave_step=1)


def patches_between(original, candidate, effect):
    return [dict(pos=[x,y,z], before=value_at(original.model,original.walls,(x,y,z)),
                 after=value_at(candidate.model,candidate.walls,(x,y,z)))
            for x,z in effect['footprint'] for y in effect['levels']
            if original.model.get((x,y,z))!=candidate.model.get((x,y,z))]


def run(source, workspace, repair, tradeoffs=False):
    prior = read(source/'trial.json')
    original = WorkingModel.open(source, Path(prior['previous_source']), source_sha256=prior['previous_sha256'])
    polished = WorkingModel.open(source, source/prior['source'], source_sha256=prior['source_sha256'])
    effect = compile_roof_continuity(REQUIREMENT, original.model.size)
    copy = WorkingModel(workspace, original.model.size, original.context)
    copy.model.blocks, copy.walls = dict(original.model.blocks), set(original.walls)
    copy.open_declared()
    baseline = copy.save_draft(name_zh=archive['NAME'])
    assert baseline['source_sha256']==original.source_sha256
    area = box(*AREA)
    trial = Trial(workspace)
    trial.parent_hash = baseline['source_sha256']
    trial.call('create',mode='text_only',task='验收屋面中央连续性与檐边半格过渡')
    trial.call('bind_baseline',run_revision=1,source=baseline['source'],source_sha256=trial.parent_hash,
               spaces=[dict(id='roof',purpose='两翼屋面',box=area)])
    root = trial.claim('root','整体负责人')
    trial.call('heartbeat',ttl_seconds=600,**root)
    trial.issue(root,dict(id='roof',write_boxes=[area],read_boxes=[area]))
    lead = trial.claim('roof','屋面负责人')
    spec = dict(id='slope',write_boxes=[area],read_boxes=[area],expected_views=['roof'],
                components=[dict(id='tiles',position=[6,10,6],intent='去除屋面中央长立沿')],
                detail_checks=[dict(id='roof_shape',roof_continuity=REQUIREMENT)])
    narrow = box(AREA[0],[AREA[1][0],10,AREA[1][2]])
    trial.issue(lead,dict(spec,id='incomplete_range',read_boxes=[narrow]),error='SCOPE_EXCEEDED')
    trial.issue(lead,spec)
    leaf = trial.claim('slope')
    trial.call('heartbeat',ttl_seconds=600,**leaf)
    opened = trial.call('supervision_open',**leaf,tasks=[dict(id='tiles',components=['tiles'],
                        write_box=area,read_box=area)])
    actors = {row['participant']:row for row in opened['invitations']}
    stored = trial.actor(actors['tiles'],'supervision_propose',task_revision=0,depends_on={},patches=[
        dict(pos=[8,10,8],before=value_at(original.model,original.walls,(8,10,8)),
             after=['minecraft:deepslate_tile_slab[type=bottom]',False])])
    rejected = trial.call('supervision_checkpoint',**leaf,proposals={'tiles':stored['sha256']},
                          error='DETAIL_CHECK_FAILED')['details']
    assert rejected['code']=='ROOF_INTERIOR_RISER' and rejected['run']['length_half_blocks']==32

    search = None
    if repair:
        recipe = dict(check='roof_shape',cube='dark_prismarine',slab='dark_prismarine_slab',
                      stairs='dark_prismarine_stairs',max_raise=1,max_drop=1,max_writes=405)
        criteria = dict(roof_repair=recipe)
        if tradeoffs:
            criteria.update(selection='pareto',objectives=[dict(metric='changed_blocks'),
                             dict(metric='roof_peak_deviation',check='roof_shape')])
        search = trial.call('supervision_detail_search',**leaf,search=criteria,
                            task_map={'roof_shape':'tiles'})
        assert not search['proposal_created'] and not search['search_truncated']
        by_top = {row['section_top_y'][0]:row for row in search['candidates']}
        assert by_top.keys()=={10.5,11.0},search['issues']
        if tradeoffs:
            entries = search['selection']['entries']
            assert {tuple(r['values']) for r in entries}=={(116,.5),(258,0)}
            assert all(r['dominated_by'] is None for r in entries)
            assert search['selection']['pool_complete'] and search['selection']['preview_complete']
        assert all(row['task_patches']['tiles']==row['patches'] for row in by_top.values())
        blocked = trial.call('supervision_detail_search',**leaf,
                             search={'roof_repair':dict(recipe,max_writes=1)},task_map={'roof_shape':'tiles'})
        assert not blocked['candidates'] and blocked['issues'][-1]['code']=='ROOF_WRITE_BUDGET'
        choose = max if repair=='raise' else min
        chosen = by_top[choose(by_top)]
        patches = chosen['patches']
        assert all((x,z) in effect['interior'] for row in patches for x,_,z in [row['pos']])
    else:
        patches = patches_between(original, polished, effect)
    checkpoint = trial.selected(leaf,actors,dict(task_patches={'tiles':patches}))
    proof, = checkpoint['validation']['detail_checks']
    assert proof['before']['interior']['longest']==32 and proof['after']['interior']['longest']==0
    assert proof['after']['eave']['max_height']==int(repair!='drop') and not proof['trapped_half_cells_after']
    if search:
        assert chosen['detail_checks']==[proof]
    camera = workspace/'cameras.json'
    write_json(camera,[dict(id='roof',role='两翼屋面正交复核',eye=[18,25,16],target=[18,10,16],
                            up=[0,0,-1],projection='orthographic',ortho_height=29)])
    renders = {key:render_source(workspace,workspace/checkpoint[key]['source'],camera,
                                  workspace/key,size=(512,320)) for key in ('baseline','candidate')}
    convolution = compare_detail(workspace,dict(reference=renders['baseline'],candidate=renders['candidate'],
                                 view='roof',regions=[dict(id='roof',bounds=AREA)],
                                 output='nbt_models/_workspaces/reference-reviews/continuity'))
    evidence = trial.call('supervision_evidence',**leaf,checkpoint_sha256=checkpoint['sha256'],
                          manifests=renders,diagnostic=dict(report=convolution['report'],sha256=convolution['report_sha256']))
    review = trial.actor(actors['supervisor'],'supervision_review',checkpoint_sha256=checkpoint['sha256'],
                         evidence_sha256=evidence['sha256'],status='accepted',
                         note='核对真实屋面立沿与同机位深度变化。',findings=[])
    context = trial.call('context',**leaf)
    pages = [context['page_receipt']]+[trial.call('context',page=i,**leaf)['page_receipt']
                                      for i in range(1,context['pages'])]
    receipt = trial.call('submit',**leaf,read_sha256=context['read_sha256'],page_receipts=pages,patches=patches,
                         components=[dict(id='tiles',status='complete')],supervision_review_sha256=review['sha256'])
    candidates = trial.select(receipt)
    merged = trial.call('plan_merge',**trial.merge_params(root,candidates))
    assert merged['validation']['detail_checks']==[proof]
    saved = trial.call('save_draft',**trial.merge_params(root,candidates),merge_sha256=merged['merge_sha256'],
                       technical_trial='pending_visual_review')
    after = WorkingModel.open(workspace,saved['source'],source_sha256=saved['source_sha256'])
    if search:
        assert after.validate()['model_sha256']==chosen['model_sha256']
        perimeter = set(effect['footprint']) - effect['interior']
        assert all(after.model.get((x,y,z))==original.model.get((x,y,z))
                   for x,z in perimeter for y in effect['levels'])
        comparisons = finish['compare'](workspace,original,after,finish['VIEWS'][:2])
    else:
        assert patches_between(after,polished,effect)==[]
        comparisons = None

    negative = Volume(after.model.size)
    negative.blocks = dict(after.model.blocks)
    negative.put((7,10,6),'air')
    _, missing = verify_roof_continuity(original.model,negative,effect)
    assert missing['code']=='ROOF_SURFACE_INVALID'
    negative.blocks = dict(after.model.blocks)
    negative.put((7,11,6),'deepslate_tiles')
    _, high = verify_roof_continuity(original.model,negative,effect)
    assert high['code']=='ROOF_EAVE_RISER'
    proof_path = workspace/'trial.json'
    write_json(proof_path,dict(source=saved['source'],source_sha256=saved['source_sha256'],
               baseline_sha256=original.source_sha256,target_sha256=polished.source_sha256,checks=proof,
               rejected=[rejected,missing,high],views=renders,diagnostic=convolution['report'],
               diagnostic_sha256=convolution['report_sha256'],review_sha256=review['sha256'],
               repair=repair,search=search,comparisons=comparisons))
    print(proof_path)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--repair',choices=['raise','drop'])
    parser.add_argument('--tradeoffs',action='store_true')
    args = parser.parse_args()
    if args.tradeoffs and not args.repair:
        parser.error('--tradeoffs requires --repair')
    args.output.mkdir(parents=True)
    run(args.source.resolve(), args.output.resolve(), args.repair, args.tradeoffs)
