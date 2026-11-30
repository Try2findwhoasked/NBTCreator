"""Repaint a frozen wall and verify search keeps the appearance hint shape-preserving."""

import argparse
import json
from pathlib import Path
import runpy

study = runpy.run_path(str(Path(__file__).with_name('detail-engine-study.py')))
Trial,WorkingModel,box,render_source,sha,write_json = (
    study[key] for key in ('Trial','WorkingModel','box','render_source','sha','write_json'))

from nbt_assembly import Volume
from nbt_refine import save_master
from nbt_review.detail_candidate_review import review_detail_candidates
from nbt_review.detail_diagnostics import compare_detail


REGION = dict(id='wall',bounds=[[2,1,4],[11,6,4]])
VIEW = dict(id='front',role='受控立面配色',eye=[7,4,-15],target=[7,4,4],up=[0,1,0],
            projection='orthographic',ortho_height=16)
SITE = [5,1,4]


def run(workspace):
    model = Volume((14,9,8))
    model.box((0,0,0),(13,0,7),'stone')
    model.box((2,1,4),(11,6,4),'light_gray_concrete')
    working = WorkingModel(workspace,model.size,dict(mode='standalone',openings=[],
                         start=[5.5,1,2.5],targets={'front':[5.5,1,3.5]}))
    working.model = model
    working.open_declared()
    baseline = working.save_draft(name_zh='等形配色验收样件')
    target = Volume(model.size)
    target.blocks = dict(model.blocks)
    for x in range(2,12):
        for y in range(1,7):
            target.put((x,y,4),'white_concrete' if (x//2+y//2)%2 else 'black_concrete')
    source = workspace/'target.snbt'
    save_master(source,target,set())
    cameras = workspace/'cameras.json'
    write_json(cameras,[VIEW])
    target_render = render_source(workspace,source,cameras,workspace/'target-render',size=(352,288))
    target_image = workspace/'target-render/front.png'
    trial = Trial(workspace)
    trial.parent_hash = baseline['source_sha256']
    title = '等形配色与构造反馈核验'
    trial.call('create',mode='image_guided',task=title)
    registered = trial.call('bind_reference',run_revision=1,pack=dict(images=[
        dict(id='front_target',path=target_image.relative_to(workspace).as_posix(),sha256=sha(target_image),
             kind='orthographic',role=title,source=dict(kind='synthetic_renderer'))]))
    scope,write = box((0,0,0),(13,8,7)),box(SITE,SITE)
    trial.call('bind_baseline',run_revision=registered['revision'],source=baseline['source'],
               source_sha256=trial.parent_hash,spaces=[dict(id='wall',purpose=title,box=scope)])
    lead = trial.claim('root','整体负责人')
    trial.call('heartbeat',ttl_seconds=600,**lead)
    trial.issue(lead,dict(id='facade',write_boxes=[write],read_boxes=[scope],reference_refs=['front_target']))
    parent = trial.claim('facade','立面负责人')
    trial.issue(parent,dict(id='surface',write_boxes=[write],read_boxes=[scope],expected_views=['front'],
                            reference_refs=['front_target'],components=[dict(id='tile',position=SITE,intent=title)]))
    leaf = trial.claim('surface')
    trial.call('heartbeat',ttl_seconds=600,**leaf)
    trial.call('supervision_open',**leaf,tasks=[dict(id='worker',components=['tile'],write_box=write,read_box=scope)])
    checkpoint = trial.call('supervision_checkpoint',**leaf,proposals={})
    views = {side:render_source(workspace,workspace/checkpoint[side]['source'],cameras,
                                workspace/f'bound-{side}',size=(352,288)) for side in ('baseline','candidate')}
    diagnostic = compare_detail(workspace,dict(reference=target_render,candidate=views['candidate'],view='front',
                          regions=[REGION],output=study['review_path']('appearance','diagnostic')))
    row, = diagnostic['regions']
    assert row['regional_geometry']['status']=='shape_equivalent' and row['detail_level']['status']=='too_little'
    selected = [band['scale_blocks'] for band in row['detail_level']['bands'] if band['status']=='too_little']
    evidence = trial.call('supervision_evidence',**leaf,checkpoint_sha256=checkpoint['sha256'],manifests=views,
                          diagnostic=dict(report=diagnostic['report'],sha256=diagnostic['report_sha256']),
                          target=dict(target_render,ref='front_target'))
    variants = [dict(id=name,blocks=[[SITE,state]]) for name,state in
                [('palette','black_concrete'),('shape','quartz_slab[type=bottom]')]]
    search = dict(nodes=[dict(id='tile',box=[SITE,SITE],replace=[SITE],variants=variants)],
                  hosts=dict(floor=[[5,0,4],[5,0,4]]),contacts=[dict(part='tile',target='floor',face='down')])
    hint = dict(channel='appearance',action='add',bands=selected)
    def guided(binding):
        return trial.call('supervision_detail_search',**leaf,search=search,task_map=dict(tile='worker'),
                        feedback=dict(checkpoint_sha256=checkpoint['sha256'],evidence_sha256=binding['sha256'],
                                      nodes=dict(tile=dict(region='wall',variants=dict.fromkeys(('palette','shape'),hint)))))
    result = guided(evidence)
    mapping, = result['feedback']['mappings']
    assert mapping['preferred']==['palette']
    assert mapping['variant_decisions']['shape']['geometry_effect']['status']=='shape_changed'
    assert set(row['choices']['tile'] for row in result['candidates'])=={'palette','shape'}
    modern = Path(diagnostic['report'])
    legacy = modern.with_name('legacy-report.json')
    old = json.loads(modern.read_text(encoding='utf-8'))
    old['regional_geometry_method'] = 'regional-modeled-occupancy-v1'
    write_json(legacy,old)
    legacy_evidence = trial.call('supervision_evidence',**leaf,checkpoint_sha256=checkpoint['sha256'],manifests=views,
                                 diagnostic=dict(report=str(legacy),sha256=sha(legacy)),
                                 target=dict(target_render,ref='front_target'))
    legacy_result = guided(legacy_evidence)
    assert legacy_result['feedback']['mappings']==[mapping]
    checks = dict(block_states=True,bounds=True)
    cohort = review_detail_candidates(workspace,dict(reference=target_render,view='front',regions=[REGION],
        candidates=[dict(id='plain',render=views['candidate'],source_sha256=checkpoint['candidate']['source_sha256'],
                         candidate_sha256=checkpoint['sha256'],shape_sha256=checkpoint['sha256'],validation=checks,
                         output=study['review_path']('appearance','cohort'))]))
    item, = cohort['candidates']
    assert not item['suggested_actions'] and item['appearance_actions'][0]['action']=='review_appearance'
    report = workspace/'trial.json'
    write_json(report,dict(diagnostic=diagnostic['report'],diagnostic_sha256=diagnostic['report_sha256'],
                           feedback=mapping,legacy_feedback=legacy_result['feedback']['mappings'][0],review=cohort))
    print(report)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True)
    run(args.output.resolve())
