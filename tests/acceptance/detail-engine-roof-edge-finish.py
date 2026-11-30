"""Verify same-profile eave finishes on two complete, differently shaped roofs."""

import argparse
from pathlib import Path
import runpy

hip = runpy.run_path(str(Path(__file__).with_name('detail-engine-archive-roof-continuity.py')))
gable = runpy.run_path(str(Path(__file__).with_name('detail-engine-reading-gable-repair.py')))
archive,finish,Trial,WorkingModel,box,read,write_json = (
    hip[key] for key in ('archive','finish','Trial','WorkingModel','box','read','write_json'))

from detail_fixture import render_source
from nbt_composition.working_model import value_at
from nbt_refine import save_master
from nbt_review.detail_diagnostics import compare_detail


def palette(key,cube,slab,stairs):
    return dict(id=key,cube=cube,slab=slab,stairs=stairs)


def fixture(kind):
    if kind=='archive':
        source = ['dark_prismarine','dark_prismarine_slab','dark_prismarine_stairs']
        palettes = [palette('slate','deepslate_tiles','deepslate_tile_slab','deepslate_tile_stairs'),
                    palette('blackstone','polished_blackstone_bricks','polished_blackstone_brick_slab',
                            'polished_blackstone_brick_stairs')]
        views = finish['VIEWS'][:2]
        return '折岸档案廊',hip['REQUIREMENT'],hip['AREA'],source,palettes,views,[6,10,11],(87,87)
    source = ['spruce_slab','dark_oak_slab','dark_oak_stairs']
    palettes = [palette('spruce','spruce_planks','spruce_slab','spruce_stairs'),
                palette('oak','oak_planks','oak_slab','oak_stairs')]
    return '栖雨阅览馆',gable['SPEC'],gable['AREA'],source,palettes,gable['VIEWS'][:1],None,(56,102)


def run(source,workspace,kind):
    name,base_spec,area,materials,palettes,views,negative,counts = fixture(kind)
    report = read(source/'trial.json')
    original = WorkingModel.open(source,source/report['source'],source_sha256=report['source_sha256'])
    copy = WorkingModel(workspace,original.model.size,original.context)
    copy.model.blocks,copy.walls = dict(original.model.blocks),set(original.walls)
    copy.open_declared()
    saved = copy.save_draft(name_zh=name)
    baseline = WorkingModel.open(workspace,saved['source'],source_sha256=saved['source_sha256'])
    trial = Trial(workspace)
    trial.parent_hash = baseline.source_sha256
    title = '按同一檐缘轮廓比较瓦缘材质'
    whole = box((0,0,0),tuple(n-1 for n in baseline.model.size))
    read_scope = box([max(0,n-1) for n in area[0]],
                     [min(n+1,s-1) for n,s in zip(area[1],baseline.model.size,strict=True)])
    write = box(*area)
    trial.call('create',mode='text_only',task=title)
    trial.call('bind_baseline',run_revision=1,source=str(baseline.source),source_sha256=baseline.source_sha256,
               spaces=[dict(id='whole',purpose=title,box=whole)])
    lead = trial.claim('root','整体负责人')
    trial.call('heartbeat',ttl_seconds=600,**lead)
    trial.issue(lead,dict(id='roof',write_boxes=[write],read_boxes=[read_scope]))
    designer = trial.claim('roof','屋面负责人')
    requirement = dict(base_spec,preserve_eave_profile=True)
    trial.issue(designer,dict(id='finish',write_boxes=[write],read_boxes=[read_scope],expected_views=['roof'],
                              components=[dict(id='edge',position=area[0],intent=title)],
                              detail_checks=[dict(id='shape',roof_continuity=requirement)]))
    leaf = trial.claim('finish')
    trial.call('heartbeat',ttl_seconds=600,**leaf)
    opened = trial.call('supervision_open',**leaf,tasks=[
        dict(id='tiles',components=['edge'],write_box=write,read_box=read_scope)])
    actors = {row['participant']:row for row in opened['invitations']}
    recipe = dict(check='shape',palettes=palettes,source_materials=materials,max_writes=max(counts))
    result = trial.call('supervision_detail_search',**leaf,task_map=dict(shape='tiles'),search=dict(roof_finish=recipe))
    choices = result['candidates']
    assert [len(row['patches']) for row in choices]==list(counts),result['issues']
    noproof = trial.call('supervision_detail_search',**leaf,task_map=dict(shape='tiles'),
                        search=dict(roof_finish=dict(recipe,max_writes=min(counts)-1)))
    assert not noproof['candidates'] and all(i['code']=='ROOF_WRITE_BUDGET' for i in noproof['issues'])
    refused = None
    if negative:
        faulty = dict(pos=negative,before=value_at(baseline.model,baseline.walls,tuple(negative)),
                      after=['minecraft:dark_prismarine_slab[type=bottom]',tuple(negative) in baseline.walls])
        attempt = trial.actor(actors['tiles'],'supervision_propose',task_revision=0,depends_on={},patches=[faulty])
        refused = trial.call('supervision_checkpoint',**leaf,proposals=dict(tiles=attempt['sha256']),
                            error='DETAIL_CHECK_FAILED')['details']
        assert refused['code']=='ROOF_EAVE_PROFILE_CHANGED',refused
    chosen,alternate = choices
    checkpoint = trial.selected(leaf,actors,chosen)
    proof, = checkpoint['validation']['detail_checks']
    assert proof['before']==proof['after'] and proof['eave_profile']['changed_positions']==0
    assert proof==chosen['detail_checks'][0]
    camera = workspace/'roof-camera.json'
    write_json(camera,[dict(id='roof',role='同机位复查檐瓦材质与形态',eye=[44,33,43],target=[17,11,15],
                            projection='orthographic',ortho_height=29)])
    renders = {stage:render_source(workspace,workspace/checkpoint[stage]['source'],camera,
                                   workspace/'monitored'/stage,size=(512,320)) for stage in ('baseline','candidate')}
    diagnostic = compare_detail(workspace,dict(reference=renders['baseline'],candidate=renders['candidate'],view='roof',
                regions=[dict(id='roof',bounds=area)],output='nbt_models/_workspaces/reference-reviews/edge-finish'))
    evidence = trial.call('supervision_evidence',**leaf,checkpoint_sha256=checkpoint['sha256'],manifests=renders,
                          diagnostic=dict(report=diagnostic['report'],sha256=diagnostic['report_sha256']))
    review = trial.actor(actors['supervisor'],'supervision_review',checkpoint_sha256=checkpoint['sha256'],
                         evidence_sha256=evidence['sha256'],status='accepted',findings=[],
                         note='检查实际檐缘未改形，比较材质效果。')
    context = trial.call('context',**leaf)
    pages = [context['page_receipt']]+[trial.call('context',page=i,**leaf)['page_receipt']
                                      for i in range(1,context['pages'])]
    receipt = trial.call('submit',**leaf,read_sha256=context['read_sha256'],page_receipts=pages,
                         patches=chosen['patches'],components=[dict(id='edge',status='complete')],
                         supervision_review_sha256=review['sha256'])
    selected = trial.select(receipt)
    merge = trial.call('plan_merge',**trial.merge_params(lead,selected))
    saved = trial.call('save_draft',**trial.merge_params(lead,selected),merge_sha256=merge['merge_sha256'],
                       technical_trial='pending_visual_review')
    after = WorkingModel.open(workspace,saved['source'],source_sha256=saved['source_sha256'])
    assert after.validate()['model_sha256']==chosen['model_sha256'] and after.walls==baseline.walls
    assert merge['validation']['detail_checks']==[proof] and not saved['approval_created']
    comparisons = finish['compare'](workspace,baseline,after,views)
    scratch = WorkingModel.open(workspace,baseline.source,source_sha256=baseline.source_sha256)
    scratch.patch(alternate['patches'])
    assert scratch.validate()['model_sha256']==alternate['model_sha256']
    path = workspace/'alternate.snbt'
    save_master(path,scratch.model,scratch.walls)
    archive['render'](workspace,path,workspace/'alternate',workspace/'cameras.json')
    result_file = workspace/'trial.json'
    write_json(result_file,dict(source=saved['source'],source_sha256=saved['source_sha256'],
                               baseline_sha256=baseline.source_sha256,check=proof,chosen=chosen['palette'],
                               alternatives=result,comparison=comparisons,refused=refused,
                               diagnostic=diagnostic['report'],diagnostic_sha256=diagnostic['report_sha256'],
                               review_sha256=review['sha256']))
    print(result_file)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fixture',choices=['archive','reading'],required=True)
    parser.add_argument('--source',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True)
    run(args.source.resolve(),args.output.resolve(),args.fixture)
