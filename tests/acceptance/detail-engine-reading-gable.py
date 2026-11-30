"""Install and verify a backed clerestory at each end of the saved reading hall."""

import argparse
from pathlib import Path
import runpy

hall = runpy.run_path(str(Path(__file__).with_name('detail-engine-reading-glazing.py')))
Trial, WorkingModel, box, read, write_json = (
    hall[key] for key in ('Trial','WorkingModel','box','read','write_json'))
from detail_fixture import render_source
from nbt_agent.protocol import ProtocolError
from nbt_assembly import Volume
from nbt_building.detail_requirements import enforce_detail_checks
from nbt_building.gable_clerestory import compile_gable_clerestory
from nbt_collision import _Space, check_routes
from nbt_composition.working_model import value_at
from nbt_review.detail_diagnostics import compare_detail


SIDES = {'north':5, 'south':23}
VIEWS = [
    dict(id='overview',role='整栋与山墙',eye=[-18,21,-22],target=[17,8,14],fov=45),
    dict(id='front',role='入口山墙和高窗',eye=[17,13.8,-13],target=[17,11.8,5],fov=60),
    dict(id='rear',role='后山墙与高窗',eye=[17,13.8,41],target=[17,11.8,23],fov=60),
    dict(id='inside',role='从厅内仰看高窗',eye=[16.5,3.62,14.5],target=[17,12.3,5],fov=73,
         lighting_options=dict(emissive_scale=.5)),
]


def package(face):
    z = SIDES[face]
    spec = dict(opening=[[14,12,z],[19,13,z]],face=face,panel_material='spruce_planks')
    effect = compile_gable_clerestory(spec)
    write = box([min(p[i] for p,_ in effect['blocks']) for i in range(3)],
                [max(p[i] for p,_ in effect['blocks']) for i in range(3)])
    leaf = dict(id=face,write_boxes=[write],read_boxes=[box(*effect['read_box'])],
                components=[dict(id=f'{face}_high_window',intent='原山墙内挑高窗、带后衬外木框和收薄横梁',position=[14,12,z])],
                detail_checks=[dict(id='clerestory',gable_clerestory=spec)])
    return leaf,effect


def submit(workspace,trial,leaf,effect,before):
    face = leaf['id']
    lease = trial.claim(face)
    trial.call('heartbeat',ttl_seconds=600,**lease)
    component = leaf['components'][0]['id']
    opened = trial.call('supervision_open',**lease,tasks=[dict(id='clerestory',components=[component],
                         write_box=leaf['write_boxes'][0],read_box=leaf['read_boxes'][0])])
    actors = {row['participant']:row for row in opened['invitations']}
    patches = []
    for raw,value in effect['blocks']:
        pos = tuple(raw)
        prior = value_at(before.model,before.walls,pos)
        assert prior[0] != value
        patches.append(dict(pos=raw,before=prior,after=[value,prior[1]]))
    checkpoint = trial.selected(lease,actors,dict(task_patches={'clerestory':patches}))
    z = SIDES[face]
    camera = workspace/f'{face}-camera.json'
    write_json(camera,[dict(id=face,eye=[12,13,z+(-23 if face=='north' else 23)],
         target=[17,12.5,z],projection='orthographic',ortho_height=15)])
    manifests = {}
    for stage in ('baseline','candidate'):
        binding = checkpoint[stage]
        manifests[stage] = render_source(workspace,workspace/binding['source'],camera,
                                          workspace/'supervision'/face/stage,size=(384,256),glazing=True)
    regions = [dict(id='clerestory',bounds=[[13,11,z-1],[20,14,z+1]])]
    report = compare_detail(workspace,dict(reference=manifests['baseline'],candidate=manifests['candidate'],
                     view=face,geometry_surface='glazing',regions=regions,
                     output=f'nbt_models/_workspaces/reference-reviews/{face}-clerestory'))
    assert report['regions'][0]['geometry']['changed_shared_pixels']>50
    evidence = trial.call('supervision_evidence',**lease,checkpoint_sha256=checkpoint['sha256'],manifests=manifests,
                         diagnostic=dict(report=report['report'],sha256=report['report_sha256']))
    review = trial.actor(actors['supervisor'],'supervision_review',checkpoint_sha256=checkpoint['sha256'],
                         evidence_sha256=evidence['sha256'],status='accepted',findings=[],
                         note='复核木框背面、窗头支座和玻璃在山墙中的实际退进。')
    context = trial.call('context',**lease)
    pages = [context['page_receipt']] + [trial.call('context',page=i,**lease)['page_receipt']
                                          for i in range(1,context['pages'])]
    result = trial.call('submit',**lease,read_sha256=context['read_sha256'],patches=patches,
                        components=[dict(id=component,status='complete')],page_receipts=pages,
                        supervision_review_sha256=review['sha256'])
    assert result['detail_checks']==checkpoint['validation']['detail_checks']
    return result,dict(checkpoint=checkpoint['sha256'],review=review['sha256'],report=report['report'],
                       report_sha256=report['report_sha256'],region=report['regions'][0])


def negative_checks(before,after,leaf,effect):
    found = []
    for role in ('seat','header_end'):
        host = next(q for _,q,_,tag in effect['contacts'] if tag==role)
        damaged = Volume(after.model.size)
        damaged.blocks = dict(after.model.blocks)
        damaged.put(host,'air')
        try:
            enforce_detail_checks(leaf,before.model,damaged)
        except ProtocolError as error:
            assert error.code=='DETAIL_CHECK_FAILED' and error.details['code']=='GABLE_BEARING_MISSING'
            assert error.details['neighbour']==list(host) and error.details['role']==role
            found.append(error.details)
        else:
            raise AssertionError(f'Missed missing {role} of the saved clerestory')
    return found


def run(source,floor,server,workspace):
    workspace.mkdir(parents=True)
    original,before = hall['source_copy'](source,workspace)
    trial = Trial(workspace)
    trial.parent_hash = before.source_sha256
    whole = box((0,0,0),tuple(axis-1 for axis in before.model.size))
    trial.call('create',mode='text_only',task='栖雨阅览馆两端山墙的高窗和木构')
    trial.call('bind_baseline',run_revision=1,source=str(before.source),source_sha256=trial.parent_hash,
               spaces=[dict(id='hall',purpose='两端高窗与屋架',box=whole)])
    root = trial.claim('root','阅览馆整体负责人')
    trial.call('heartbeat',ttl_seconds=600,**root)
    trial.issue(root,dict(id='gable',write_boxes=[whole],read_boxes=[whole]))
    parent = trial.claim('gable','山墙负责人')
    trial.call('heartbeat',ttl_seconds=600,**parent)
    layouts = [package(face) for face in SIDES]
    trial.issue(parent,*(leaf for leaf,_ in layouts))
    candidates,traces = zip(*(submit(workspace,trial,leaf,effect,before) for leaf,effect in layouts),strict=True)
    selected = trial.select(*candidates)
    merge = trial.call('plan_merge',**trial.merge_params(root,selected))
    saved = trial.call('save_draft',**trial.merge_params(root,selected),merge_sha256=merge['merge_sha256'],
                       technical_trial='pending_visual_review')
    after = WorkingModel.open(workspace,saved['source'],source_sha256=saved['source_sha256'])
    assert after.validate()['model_sha256']==merge['model_sha256'] and not saved['approval_created']
    assert after.walls==before.walls
    planned = {tuple(p):v for _,effect in layouts for p,v in effect['blocks']}
    changed = {p for p in before.model.blocks.keys()|after.model.blocks.keys()
               if before.model.get(p)!=after.model.get(p)}
    assert changed==planned.keys() and all(after.model.get(p)==value for p,value in planned.items())
    assert all(y>=11 and y<=14 for _,y,_ in changed)
    assert len(changed)==100
    old = read(floor/'route-audit.json')['after']
    routes = check_routes(after.model,after.context['start'],{r['name']:r['feet'] for r in old['targets']})
    assert routes['passed'] and len(routes['targets'])==14
    assert {r['name']:r['path'] for r in routes['targets']}=={r['name']:r['path'] for r in old['targets']}
    vanilla = hall['verify_native'](server,workspace,after,routes)
    assert vanilla['stable_panes']==136
    for work in (before,after):
        x,y,z = VIEWS[-1]['eye']
        assert _Space(work.model).standing((x,y-1.62,z))
    pictures = hall['glazing']['finish']['compare'](workspace,before,after,VIEWS)
    evidence = merge['validation']['detail_checks']
    assert len(evidence)==2 and sum(len(row['contacts']) for row in evidence)==100
    failures = negative_checks(before,after,*layouts[0])
    write_json(workspace/'trial.json',dict(source=saved['source'],source_sha256=saved['source_sha256'],
               previous_sha256=original['source_sha256'],positions=len(changed),checks=evidence,traces=traces,
               controlled_failures=failures,vanilla=vanilla,views=pictures))
    print(workspace/'trial.json')


if __name__=='__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--source',type=Path,required=True)
    cli.add_argument('--floor',type=Path,required=True)
    cli.add_argument('--server-jar',type=Path,required=True)
    cli.add_argument('--output',type=Path,required=True)
    opt = cli.parse_args()
    run(opt.source.resolve(),opt.floor.resolve(),opt.server_jar.resolve(),opt.output.resolve())
