"""Reject misgraded tiles and replay an automatically fitted gable on a complete hall."""

import argparse
from pathlib import Path
import runpy

finish = runpy.run_path(str(Path(__file__).with_name('detail-engine-archive-finish.py')))
archive = finish['ARCHIVE']
Trial, WorkingModel, box, read, write_json = (
    archive[key] for key in ('Trial', 'WorkingModel', 'box', 'read', 'write_json'))

from detail_fixture import render_source
from nbt_building.roof_continuity import compile_roof_continuity, roof_surface, verify_roof_continuity
from nbt_composition.working_model import value_at
from nbt_refine import save_master
from nbt_review.detail_diagnostics import compare_detail


AREA = [[2,10,3],[31,17,25]]
SPEC = dict(outline=[[2,3],[32,3],[32,26],[2,26]], y_range=[10,17],
            max_interior_run=50,max_eave_step=2,gable=dict(ridge_axis='z',max_slope_step=1))
VIEWS = [
    dict(id='overview',role='栖雨阅览馆整栋',eye=[-21,27,-15],target=[16.5,8,14],fov=44),
    dict(id='courses',role='横向瓦带与山墙',eye=[-9,20,3],target=[16,13,14],fov=54),
]


def prepare(root, workspace):
    prior = read(root/'trial.json')
    source = WorkingModel.open(root,root/prior['source'],source_sha256=prior['source_sha256'])
    effect = compile_roof_continuity(SPEC,source.model.size)
    original, issue = verify_roof_continuity(source.model,source.model,effect)
    assert issue is None and original['gable']['max_step_half_blocks']==1
    roof = roof_surface(source.model,effect)
    working = WorkingModel(workspace,source.model.size,source.context)
    working.model.blocks, working.walls = dict(source.model.blocks),set(source.walls)
    working.open_declared()
    faults = [(x,roof[x,z],z) for x in (7,24) for z in range(4,25)]
    working.patch([dict(pos=list(p),before=value_at(source.model,source.walls,p),
                        after=['minecraft:dark_prismarine',p in source.walls]) for p in faults])
    _, wrong = verify_roof_continuity(source.model,working.model,effect)
    assert wrong['code']=='ROOF_GABLE_SLOPE' and wrong['heights_y']==[13.0,14.0]
    saved = working.save_draft(name_zh='栖雨阅览馆')
    baseline = WorkingModel.open(workspace,saved['source'],source_sha256=saved['source_sha256'])
    return source, baseline, set(faults), wrong


def run(root, workspace):
    source, baseline, faults, wrong = prepare(root,workspace)
    trial = Trial(workspace)
    trial.parent_hash = baseline.source_sha256
    scope = box(*AREA)
    trial.call('create',mode='text_only',task='栖雨阅览馆两条起伏瓦带的同层顺坡修复')
    trial.call('bind_baseline',run_revision=1,source=str(baseline.source),source_sha256=trial.parent_hash,
               spaces=[dict(id='roof',purpose='保留檐边和脊线的双坡',box=scope)])
    lead = trial.claim('root','整体负责人')
    trial.call('heartbeat',ttl_seconds=600,**lead)
    trial.issue(lead,dict(id='gable',write_boxes=[scope],read_boxes=[scope]))
    designer = trial.claim('gable','屋面负责人')
    trial.issue(designer,dict(id='courses',write_boxes=[scope],read_boxes=[scope],expected_views=['roof'],
                 components=[dict(id='slope',position=[7,13,14],intent='沿原脊线恢复半格顺坡')],
                 detail_checks=[dict(id='pitch',roof_continuity=SPEC)]))
    leaf = trial.claim('courses')
    trial.call('heartbeat',ttl_seconds=600,**leaf)
    opened = trial.call('supervision_open',**leaf,tasks=[dict(id='slope',components=['slope'],
                        write_box=scope,read_box=scope)])
    actors = {row['participant']:row for row in opened['invitations']}
    recipe = dict(check='pitch',cube='dark_prismarine',slab='dark_prismarine_slab[type=bottom]',
                  stairs='dark_prismarine_stairs',max_raise=1,max_drop=1,max_writes=84)
    task_map = dict(pitch='slope')
    options = trial.call('supervision_detail_search',**leaf,task_map=task_map,search=dict(roof_repair=recipe))
    candidates = options['candidates']
    assert [len(row['patches']) for row in candidates]==[84,63,42],options['issues']
    assert all(row['detail_checks'][0]['gable']['max_step_half_blocks']==1 for row in candidates)
    blocked = trial.call('supervision_detail_search',**leaf,task_map=task_map,
                         search=dict(roof_repair=dict(recipe,max_writes=41)))
    assert not blocked['candidates'] and blocked['issues'][-1]['code']=='ROOF_GABLE_NO_PROFILE'
    minimal = candidates[-1]
    patches = minimal['patches']
    assert {tuple(row['pos']) for row in patches}==faults
    checkpoint = trial.selected(leaf,actors,minimal)
    proof, = checkpoint['validation']['detail_checks']
    assert proof==minimal['detail_checks'][0]
    camera = workspace/'camera.json'
    write_json(camera,[dict(id='roof',role='西向斜俯核对瓦带',eye=[-19,37,4],target=[17,13,14],
                           projection='orthographic',ortho_height=30)])
    renders = {stage:render_source(workspace,workspace/checkpoint[stage]['source'],camera,
                                   workspace/'monitored'/stage,size=(512,320)) for stage in ('baseline','candidate')}
    diagnostic = compare_detail(workspace,dict(reference=renders['baseline'],candidate=renders['candidate'],
                                view='roof',regions=[dict(id='roof',bounds=AREA)],
                                output='nbt_models/_workspaces/reference-reviews/gable-repair'))
    evidence = trial.call('supervision_evidence',**leaf,checkpoint_sha256=checkpoint['sha256'],manifests=renders,
                          diagnostic=dict(report=diagnostic['report'],sha256=diagnostic['report_sha256']))
    review = trial.actor(actors['supervisor'],'supervision_review',checkpoint_sha256=checkpoint['sha256'],
                         evidence_sha256=evidence['sha256'],status='accepted',findings=[],
                         note='复核错向瓦带恢复，脊线和檐边实际高度一致。')
    context = trial.call('context',**leaf)
    pages = [context['page_receipt']]+[trial.call('context',page=i,**leaf)['page_receipt']
                                      for i in range(1,context['pages'])]
    receipt = trial.call('submit',**leaf,read_sha256=context['read_sha256'],page_receipts=pages,patches=patches,
                         components=[dict(id='slope',status='complete')],supervision_review_sha256=review['sha256'])
    selected = trial.select(receipt)
    merged = trial.call('plan_merge',**trial.merge_params(lead,selected))
    assert merged['validation']['detail_checks']==[proof]
    saved = trial.call('save_draft',**trial.merge_params(lead,selected),merge_sha256=merged['merge_sha256'],
                       technical_trial='pending_visual_review')
    after = WorkingModel.open(workspace,saved['source'],source_sha256=saved['source_sha256'])
    assert after.validate()['model_sha256']==minimal['model_sha256']
    assert all(after.model.get(p)==source.model.get(p) for p in faults)
    assert not saved['approval_created'] and after.walls==source.walls
    comparison = finish['compare'](workspace,baseline,after,VIEWS)

    alternate = WorkingModel.open(workspace,str(baseline.source),source_sha256=baseline.source_sha256)
    alternate.patch(candidates[0]['patches'])
    alternative = workspace/'tighter-profile.snbt'
    save_master(alternative,alternate.model,alternate.walls)
    exterior = workspace/'alternative-cameras.json'
    write_json(exterior,VIEWS)
    archive['render'](workspace,alternative,workspace/'tighter-profile',exterior)
    result = workspace/'trial.json'
    write_json(result,dict(source=saved['source'],source_sha256=saved['source_sha256'],
                          original_sha256=source.source_sha256,baseline_sha256=baseline.source_sha256,
                          fault=wrong,checks=proof,comparison=comparison,search=options,
                          diagnostic=diagnostic['report'],diagnostic_sha256=diagnostic['report_sha256'],
                          review_sha256=review['sha256']))
    print(result)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True)
    run(args.source.resolve(),args.output.resolve())
