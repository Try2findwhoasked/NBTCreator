"""Install and review timber ceiling frames in the latest archive hall."""
import argparse
from pathlib import Path
import runpy


finish = runpy.run_path(str(Path(__file__).with_name('detail-engine-archive-finish.py')))
archive = finish['ARCHIVE']
Trial, WorkingModel, box, read, render, sha, write_json = (
    archive[key] for key in ('Trial','WorkingModel','box','read','render','sha','write_json'))
from nbt_building.ceiling_frame import compile_ceiling_frame
from nbt_building.detail_requirements import enforce_detail_checks, verify_detail_access
from nbt_building.pendants import CHAIN
from nbt_agent.protocol import ProtocolError
from nbt_assembly import Volume
from nbt_composition.working_model import value_at


VIEWS = [
    dict(id='entry_axis', role='从入口看两翼顶构', eye=[15.5,3.62,8.5], target=[22.3,5.55,12], fov=81),
    dict(id='counter', role='借还台顶构', eye=[18.5,3.62,7.5], target=[24,5.35,11.5], fov=76),
    dict(id='reading', role='窗侧阅览区顶构', eye=[10.5,3.62,18.5], target=[15.6,5.15,20], fov=78),
    dict(id='frames', role='整栋顶构剖视', eye=[54,41,-23], target=[18,3.5,15], fov=35,
         cuts=[dict(axis='y',position=10,removed_side='above')]),
]


def span(key,start,end,**options):
    return dict(id=key,ceiling_frame=dict(start=list(start),end=list(end),**options))


def plans(work):
    service = [span(f'beam_x{x}',(x,8,7),(x,8,15),corbel='spruce_stairs',floor_y=1,
                lights=[dict(offset=z-7,drop=2) for u,z in ((24,10),(27,12)) if u==x]) for x in (21,24,27)]
    service.extend(span(f'rib_{x}_{z}',(x,8,z),(x+1,8,z),beam='spruce_slab[type=top]')
                   for x in (22,25) for z in (9,13))
    reading = [span(f'beam_z{z}',(7,8,z),(17,8,z),corbel='spruce_stairs',floor_y=1,
                lights=[dict(offset=x-7,drop=1) for x in (14,16)] if z==20 else []) for z in (17,20,23)]
    reading.extend(span(f'rib_{x}_{z}',(x,8,z),(x,8,z+1),beam='spruce_slab[type=top]')
                   for x in (10,14) for z in (18,21))
    for key,rows,write,scope,columns in (
        ('counter',service,box((21,7,7),(27,9,15)),box((20,1,6),(28,9,16)),((24,10),(27,12))),
        ('reading',reading,box((7,7,17),(17,9,23)),box((6,1,16),(18,9,24)),((14,20),(16,20))),
    ):
        changes = {}
        for x,z in columns:
            for y in (8,9):
                assert work.model.get((x,y,z))==CHAIN
                changes[x,y,z]='minecraft:air'
        for recipe in rows:
            for pos,value in compile_ceiling_frame(recipe['ceiling_frame'])['blocks']:
                p = tuple(pos)
                assert value_at(work.model,work.walls,p) in (['minecraft:air',False],[CHAIN,False])
                assert p not in changes or changes[p]=='minecraft:air'
                changes[p] = value
        spec = dict(id=key,write_boxes=[write],read_boxes=[scope],expected_views=[key],
                    components=[dict(id=key+'_frame',intent='沿真实墙面安装梁架和梁下灯',position=write['lo'])],
                    detail_checks=rows)
        patches = [dict(pos=list(p),before=value_at(work.model,work.walls,p),after=[v,False])
                   for p,v in sorted(changes.items())]
        yield spec,patches


def submit(workspace, trial, spec, patches, *, camera_view=None, revision=1,
           review_note='室内顶构技术试验，登记梁端、灯具和真实渲染。'):
    key = spec['id']
    components = [row['id'] for row in spec['components']]
    lease = trial.claim(key,revision=revision)
    trial.call('heartbeat',ttl_seconds=600,**lease)
    opened = trial.call('supervision_open',**lease,tasks=[dict(id=key,components=components,
                            write_box=spec['write_boxes'][0],read_box=spec['read_boxes'][0])])
    actors = {row['participant']:row for row in opened['invitations']}
    checkpoint = trial.selected(lease,actors,dict(task_patches={key:patches}))
    camera = workspace/f'{key}-supervision-camera.json'
    write_json(camera,[camera_view] if camera_view else [view for view in VIEWS if view['id']==key])
    manifests = {}
    for stage in ('baseline','candidate'):
        binding = checkpoint[stage]
        folder = workspace/'monitored'/key/stage
        render(workspace,workspace/binding['source'],folder,camera)
        manifest = folder/'render_manifest.json'
        assert read(manifest)['source_sha256']==binding['source_sha256']
        manifests[stage] = dict(manifest=manifest.relative_to(workspace).as_posix(),sha256=sha(manifest))
    evidence = trial.call('supervision_evidence',**lease,checkpoint_sha256=checkpoint['sha256'],manifests=manifests)
    review = trial.actor(actors['supervisor'],'supervision_review',checkpoint_sha256=checkpoint['sha256'],
                         evidence_sha256=evidence['sha256'],status='accepted',
                         note=review_note, findings=[])
    context = trial.call('context',**lease)
    receipts = [context['page_receipt']] + [trial.call('context',page=i,**lease)['page_receipt']
                                          for i in range(1,context['pages'])]
    result = trial.call('submit',**lease,read_sha256=context['read_sha256'],patches=patches,
                        components=[dict(id=name,status='complete') for name in components],page_receipts=receipts,
                        supervision_review_sha256=review['sha256'])
    assert result.get('detail_checks', [])==checkpoint['validation'].get('detail_checks', [])
    return result,dict(checkpoint=checkpoint['sha256'],review=review['sha256'])


def replay_missing_contacts(before,after,specs):
    probes = [((24,8,6),'counter','CEILING_SOCKET_UNBACKED','socket'),
              ((14,7,20),'reading','CEILING_LIGHT_MISSING','position')]
    failures = []
    for position,package,code,key in probes:
        modified = Volume(after.model.size)
        modified.blocks = dict(after.model.blocks)
        assert modified.get(position)!='minecraft:air'
        modified.put(position,'air')
        try:
            enforce_detail_checks(specs[package],before.model,modified)
        except ProtocolError as error:
            assert error.code=='DETAIL_CHECK_FAILED'
            assert error.details['code']==code and error.details[key]==list(position)
            failures.append(error.details)
        else:
            raise AssertionError('The missing ceiling contact was not detected')
    return failures


def run(source, layout, workspace):
    workspace.mkdir(parents=True)
    original,before = archive['clone'](source,workspace)
    trial = Trial(workspace)
    trial.parent_hash = before.source_sha256
    whole = box((0,0,0),tuple(n-1 for n in before.model.size))
    trial.call('create',mode='text_only',task='在折岸档案廊的已有室内上安装两翼梁架')
    trial.call('bind_baseline',run_revision=1,source=str(before.source),source_sha256=trial.parent_hash,
               spaces=[dict(id='archive',purpose='阅览与借还室内',box=whole)])
    root = trial.claim('root','档案廊整体负责人')
    trial.call('heartbeat',ttl_seconds=600,**root)
    trial.issue(root,dict(id='ceiling',write_boxes=[whole],read_boxes=[whole]))
    parent = trial.claim('ceiling','顶构负责人')
    proposals = list(plans(before))
    trial.issue(parent,*(spec for spec,_ in proposals))
    accepted,traces = zip(*(submit(workspace,trial,spec,edits) for spec,edits in proposals),strict=True)
    selected = trial.select(*accepted)
    merge = trial.call('plan_merge',**trial.merge_params(root,selected))
    checks = merge['validation']['detail_checks']
    sockets = sum(len(row['bearings']) for row in checks)
    lights = [light for row in checks for light in row['lights']]
    assert len(checks)==14 and sockets==40 and len(lights)==4
    saved = trial.call('save_draft',**trial.merge_params(root,selected),merge_sha256=merge['merge_sha256'],
                       technical_trial='pending_visual_review')
    assert not saved['approval_created']
    after = WorkingModel.open(workspace,saved['source'],source_sha256=saved['source_sha256'])
    assert after.validate()['model_sha256']==merge['model_sha256']
    previous_interiors = read(layout)['interiors']
    former_lights = previous_interiors['fixtures']
    assert {tuple(row['lantern']) for row in former_lights}=={tuple(row['lantern']) for row in lights}
    chain_counts = dict(before=sum(row['chains'] for row in former_lights),after=sum(row['chains'] for row in lights))
    assert chain_counts==dict(before=14,after=6)
    access = verify_detail_access(after.model,after.context['start'],previous_interiors['checks'])
    assert len(access['stops'])==8 and sum(row.get('clearance_width')==1.2 for row in access['stops'])==2
    patch_positions = {tuple(row['pos']) for _,rows in proposals for row in rows}
    all_positions = after.model.blocks.keys() | before.model.blocks.keys()
    assert all(value_at(after.model,after.walls,p)==value_at(before.model,before.walls,p) for p in all_positions-patch_positions)
    missing = replay_missing_contacts(before,after,{spec['id']:spec for spec,_ in proposals})
    views = finish['compare'](workspace,before,after,VIEWS)
    write_json(workspace/'trial.json',dict(source=saved['source'],source_sha256=saved['source_sha256'],
               original_sha256=original['source_sha256'],model_sha256=merge['model_sha256'],
               checks=checks,bearing_sockets=sockets,lighting=lights,chain_counts=chain_counts,
               operating_stops=access,missing_contacts=missing,technical_reviews=traces,views=views))
    print(workspace/'trial.json')


if __name__=='__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--source',type=Path,required=True)
    cli.add_argument('--layout',type=Path,required=True)
    cli.add_argument('--output',type=Path,required=True)
    args = cli.parse_args()
    run(args.source.resolve(),args.layout.resolve(),args.output.resolve())
