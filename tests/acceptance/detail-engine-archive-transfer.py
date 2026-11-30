"""Transfer four detail recipes to the L-shaped archive through the authoring protocol."""
import argparse
import json
from pathlib import Path
import runpy
import sys

from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'support'))
from authoring_fixture import box
from detail_fixture import sha, write_json
from nbt_agent.protocol import ProtocolError
from nbt_assembly import Volume
from nbt_building.detail_requirements import verify_detail_access
from nbt_building.stair_states import updated_stair
from nbt_collision import _Space
from nbt_composition.whole_validation import validate_whole
from nbt_composition.working_model import WorkingModel, value_at
from nbt_model import state
from nbt_registry import effective

FACADE = runpy.run_path(str(Path(__file__).with_name('detail-engine-facade.py')))
Trial = FACADE['STUDY']['Trial']
render = FACADE['render_full']
NAME = '折岸档案廊'
VIEWS = [
    dict(id='overview', eye=[48,24,44], target=[18,5,15], fov=42, role='整栋与凹庭'),
    dict(id='overview_entry', eye=[-14,20,-19], target=[18,5.5,13], fov=42, role='入口侧整栋'),
    dict(id='entrance', eye=[10,6,-5], target=[15.5,5,6], fov=50, role='档案廊入口'),
    dict(id='counter', eye=[19.2,3.62,8.5], target=[22.8,3.3,11], fov=70, role='从主廊看借还台'),
    dict(id='reading', eye=[11.5,3.62,17], target=[15,3.45,20], fov=70, role='院侧窗边阅览'),
    dict(id='shelves', eye=[12.5,3.62,16.5], target=[7.7,4.2,16.3], fov=70, role='西窗储物与取书'),
]


def read(path):
    return json.loads(path.read_text(encoding='utf8'))


def clone(source_workspace, workspace):
    result = read(source_workspace/'trial.json')
    original = WorkingModel.open(source_workspace, source_workspace/result['source'],
                                 source_sha256=result['source_sha256'])
    copied = WorkingModel(workspace, original.model.size, original.context)
    copied.model, copied.walls = original.model, set(original.walls)
    copied.open_declared()
    saved = copied.save_draft(name_zh=NAME)
    work = WorkingModel.open(workspace, saved['source'], source_sha256=saved['source_sha256'])
    assert work.validate()['model_sha256'] == original.validate()['model_sha256']
    return result, work


def use(name, position, face, feet, height, start):
    return dict(id=name, box=[position, position], face=face, feet=feet, height=height,
                start=start, max_distance=1)


def layouts():
    return [
        dict(id='entrance', intent='半格青瓦雨檐与两侧承托', kind='door_hood',
             recipe=dict(opening=[[14,2,6],[16,5,6]],face='north',projection=2),
             write=[[13,6,4],[17,7,5]], read=[[11,1,3],[19,10,8]],
             host=[[13,6,6],[17,6,6]], contact='south',
             replace=[[13,6,5],[17,6,5]]),
        dict(id='counter', intent='朝主廊的高低借还面和朝内侧柜', kind='counter_run',
             recipe=dict(start=[22,2,9],end=[22,2,12],visitor_face='west',return_length=2,low_span=[1,1]),
             write=[[21,2,9],[24,3,12]], read=[[19,1,7],[27,6,14]],
             host=[[21,1,9],[24,1,12]], contact='down',
             replace=[[x,y,10] for x in range(21,25) for y in (2,3)],
             stops=[
                 use('low', [22,2,10],'west',[21.5,2,10.5],.75,[20.5,2,8.5]),
                 use('visitor', [22,3,11],'west',[21.5,2,11.5],1.25,[20.5,2,8.5]),
                 use('staff', [22,3,9],'east',[23.5,2,9.5],1.25,[25.5,2,9.5]),
             ]),
        dict(id='reading', intent='院侧窗边的双向斜撑、阅览桌和低扶手凳', kind='reading_bay',
             recipe=dict(start=[13,2,20],end=[17,2,20],seat_side='north'),
             write=[[13,2,18],[17,3,20]], read=[[11,1,16],[18,6,22]],
             host=[[13,1,18],[17,1,20]], contact='down',
             stops=[
                 use('desk', [15,3,20],'north',[15.5,2,19.5],1.25,[11.5,2,19.5]),
                 use('seat', [15,2,18],'south',[15.5,2,19.5],.25,[11.5,2,19.5]),
             ]),
        dict(id='shelves', intent='西窗下储物，两侧高书架和朝东的取书面', kind='book_wall',
             recipe=dict(start=[7,2,11],end=[7,2,21],face='east',post_projection=1,projected_posts='outer',
                         bays=[dict(width=1,tiers=3),dict(width=5,tiers=0),dict(width=1,tiers=3)]),
             write=[[7,2,11],[8,6,21]], read=[[6,1,10],[11,8,22]],
             host=[[7,1,11],[8,1,21]], contact='down',
             stops=[
                 use('west_case',[7,3,12],'east',[8.5,2,12.5],1.25,[9.5,2,12.5]),
                 use('window_base',[7,2,16],'east',[8.5,2,16.5],.75,[9.5,2,12.5]),
                 use('south_case',[7,3,20],'east',[8.5,2,20.5],1.25,[9.5,2,12.5]),
             ]),
    ]


def plan(item):
    key = item['id']
    proof = dict(id=key, **{item['kind']:item['recipe']})
    spec = dict(id=key, write_boxes=[box(*item['write'])], read_boxes=[box(*item['read'])],
                expected_views=[key], components=[dict(id=key,intent=item['intent'],position=item['write'][0])])
    if item.get('stops'):
        proof['use_stops'] = [dict(stop, route_box=item['read']) for stop in item['stops']]
    spec['detail_checks'] = [proof]
    node = dict(id=key,box=item['write'],replace=item.get('replace',[]),
                variants=[dict(id='layout', **{item['kind']:item['recipe']})])
    request = dict(nodes=[node],hosts=dict(backing=item['host']),
                   contacts=[dict(part=key,target='backing',face=item['contact'])],
                   use_stops=[dict(stop,part=key,route_box=item['read']) for stop in item.get('stops',[])])
    return spec, request


def assemble(workspace, working):
    items = layouts()
    specs = [plan(item) for item in items]
    full = box([0,0,0],[axis-1 for axis in working.model.size])
    trial = Trial(workspace)
    trial.parent_hash = working.source_sha256
    trial.call('create', mode='text_only', task='在 L 形档案廊布置雨檐、借还台、桌席与书柜')
    trial.call('bind_baseline',run_revision=1,source=str(working.source),source_sha256=trial.parent_hash,
               spaces=[dict(id='archive',purpose='从主廊到院侧阅览与西窗取书',box=full)])
    root = trial.claim('root','档案廊整体负责人')
    trial.call('heartbeat',ttl_seconds=600,**root)
    trial.issue(root,dict(id='detailing',write_boxes=[full],read_boxes=[full]))
    parent = trial.claim('detailing','构件负责人')
    trial.call('heartbeat',ttl_seconds=600,**parent)
    trial.issue(parent,*(spec for spec,_ in specs))

    submissions, traces = [], {}
    for item,(spec,request) in zip(items,specs,strict=True):
        key = item['id']
        lease = trial.claim(key)
        trial.call('heartbeat',ttl_seconds=600,**lease)
        opened = trial.call('supervision_open',**lease,tasks=[dict(id=key,components=[key],
                            write_box=spec['write_boxes'][0],read_box=spec['read_boxes'][0])])
        actors = {row['participant']:row for row in opened['invitations']}
        search = trial.call('supervision_detail_search',**lease,search=request,task_map={key:key})
        assert search['status'] == 'candidates_ready',search['issues']
        candidate, = search['candidates']
        assert all(stop['route_reachable'] for stop in candidate.get('use_stops',[]))
        checkpoint = trial.selected(lease,actors,candidate)
        assert checkpoint['model_sha256'] == candidate['validation']['model_sha256']
        if spec.get('detail_checks'):
            assert len(checkpoint['validation']['detail_checks']) == 1
        camera = workspace/(key+'-camera.json')
        write_json(camera,[view for view in VIEWS if view['id']==key])
        manifests = {}
        for stage in ('baseline','candidate'):
            folder = workspace/'monitored'/key/stage
            binding = checkpoint[stage]
            render(workspace,workspace/binding['source'],folder,camera)
            manifest = folder/'render_manifest.json'
            assert read(manifest)['source_sha256'] == binding['source_sha256']
            manifests[stage] = dict(manifest=manifest.relative_to(workspace).as_posix(),sha256=sha(manifest))
        evidence = trial.call('supervision_evidence',**lease,checkpoint_sha256=checkpoint['sha256'],manifests=manifests)
        reviewed = trial.actor(actors['supervisor'],'supervision_review',checkpoint_sha256=checkpoint['sha256'],
                               evidence_sha256=evidence['sha256'],status='accepted',
                               note='受控技术试验复验几何与真实渲染。',findings=[])
        reading = trial.call('context',**lease)
        receipts = [reading['page_receipt']] + [trial.call('context',page=i,**lease)['page_receipt']
                    for i in range(1,reading['pages'])]
        submitted = trial.call('submit',**lease,read_sha256=reading['read_sha256'],patches=candidate['patches'],
                    components=[dict(id=key,status='complete')],page_receipts=receipts,
                    supervision_review_sha256=reviewed['sha256'])
        assert submitted.get('detail_checks') == checkpoint['validation'].get('detail_checks')
        submissions.append(submitted)
        traces[key] = dict(candidate=candidate,checkpoint=checkpoint['sha256'],review=reviewed['sha256'],
                           submission=submitted['candidate_sha256'])

    selected = trial.select(*submissions)
    merge = trial.call('plan_merge',**trial.merge_params(root,selected))
    assert len(merge['validation']['detail_checks']) == 4
    assert len(merge['validation']['detail_access']['stops']) == 8
    assert all(row['reachable'] for row in merge['validation']['detail_access']['stops'])
    saved = trial.call('save_draft',**trial.merge_params(root,selected),merge_sha256=merge['merge_sha256'],
                       technical_trial='pending_visual_review')
    assert not saved['approval_created']
    final = WorkingModel.open(workspace,saved['source'],source_sha256=saved['source_sha256'])
    report = final.validate()
    assert report['whole_model']['routes']['passed'] and report['model_sha256'] == merge['model_sha256']
    uses = [row for stage in traces.values() for row in stage['candidate'].get('use_stops',[])]
    targets = dict(final.context['targets'])
    targets.update({row['part']+'_'+row['id']:row['feet'] for row in uses})
    route_audit = validate_whole(final.model,dict(final.context,targets=targets))
    assert route_audit['passed'] and all(row['reachable'] for row in route_audit['routes']['targets'])
    assert len(route_audit['routes']['targets']) == len(final.context['targets']) + len(uses)
    write_json(workspace/'whole-route-audit.json',route_audit)
    written = {tuple(row['pos']) for stage in traces.values() for row in stage['candidate']['patches']}
    assert all(value_at(final.model,final.walls,pos)==value_at(working.model,working.walls,pos)
               for pos in (final.model.blocks.keys()|working.model.blocks.keys())-written)
    write_json(workspace/'trace.json',dict(details=traces,merge=merge['merge_sha256'],checks=merge['validation']['detail_checks'],
                                         access=merge['validation']['detail_access']))
    return final, dict(source=final.source.relative_to(workspace).as_posix(),source_sha256=saved['source_sha256'],
                      changed_positions=len(written),detail_checks=merge['validation']['detail_checks'],
                      detail_access=merge['validation']['detail_access'],
                      use_stops=uses,
                      route_targets=[row['name'] for row in route_audit['routes']['targets']],
                      runtime_verified=False, approval_created=False)


def compare(workspace, original, final):
    camera = workspace/'cameras.json'
    write_json(camera,VIEWS)
    for work in (original,final):
        space = _Space(work.model)
        assert all(space.standing((row['eye'][0],row['eye'][1]-1.62,row['eye'][2]))
                   for row in VIEWS if row['id'] not in ('overview','overview_entry','entrance'))
    folders = workspace/'before',workspace/'after'
    manifests = []
    for folder,work in zip(folders,(original,final),strict=True):
        render(workspace,work.source,folder,camera)
        manifests.append(read(folder/'render_manifest.json'))
        assert manifests[-1]['source_sha256']==sha(work.source)
    assert all(manifests[0][name]==manifests[1][name] for name in
               ('width','height','quality','pixel_ratio','cameras_sha256'))
    font = ImageFont.truetype('C:/Windows/Fonts/msyh.ttc',24)
    proof = {}
    w,h = manifests[0]['width'],manifests[0]['height']
    for view in VIEWS:
        name = view['id']
        sheet = Image.new('RGB',(2*w+6,h+48),'#ecf0f2')
        draw = ImageDraw.Draw(sheet)
        pair = []
        cameras = []
        for i,(folder,manifest,label) in enumerate(zip(folders,manifests,('原档案廊','加入细部后的技术样板'),strict=True)):
            record = next(row for row in manifest['images'] if row['image']==name+'.png')
            assert sha(folder/record['image'])==record['sha256']
            assert sha(folder/record['metadata'])==record['metadata_sha256']
            cameras.append(read(folder/record['metadata'])['camera'])
            x = (w+6)*i
            draw.text((x+20,8),label,fill='#202831',font=font)
            with Image.open(folder/record['image']) as photo:
                sheet.paste(photo,(x,48))
            pair.append(record['sha256'])
        assert cameras[0]==cameras[1]
        target = workspace/f'compare-{name}.png'
        sheet.save(target)
        proof[name] = dict(before=pair[0],after=pair[1],comparison=sha(target))
    return proof


def audit_blocked_aisle(workspace, final, detail_checks):
    """Inject a shelf in the desk aisle and a separate, harmless change."""
    base = final.model
    alternate = Volume(base.size)
    alternate.blocks = dict(base.blocks)
    changes = {}
    for pos, package, value in (((12,2,19),'aisle_fixture','bookshelf'), ((28,2,14),'remote_trim','spruce_planks')):
        assert base.get(pos) == 'minecraft:air'
        alternate.put(pos,value)
        changes[pos] = package,dict(before=[base.get(pos),False],after=[alternate.get(pos),False])
    try:
        verify_detail_access(alternate,final.context['start'],detail_checks,before=base,
                             changes=changes,host_targets=final.context['targets'])
    except ProtocolError as error:
        assert error.code == 'DETAIL_ACCESS_FAILED',error.details
        failed = {row['name'] for row in error.details['inaccessible']}
        assert failed == {'reading/reading/desk','reading/reading/seat'},failed
        diagnosis = error.details['diagnosis']
        assert diagnosis['status'] == 'verified_route_recovery'
        assert diagnosis['position_count'] == 1 and diagnosis['positions'][0]['pos'] == [12,2,19]
        write_json(workspace/'aisle-conflict-audit.json',dict(source_sha256=sha(final.source),
                   induced_changes=[dict(pos=list(pos),package_id=owner,**patch) for pos,(owner,patch) in changes.items()],
                   error=error.code,details=error.details))
    else:
        raise AssertionError('The blocked reading aisle retained unexpected access')


def audit_window_join(workspace, final):
    """Reassemble a real pair of courtyard brackets through two authoring runs."""
    zone = workspace/'window-join'
    zone.mkdir()
    p, q = (20,2,18), (21,2,18)
    values = {pos: final.model.get(pos) for pos in (p,q)}
    corrected = updated_stair(final.model.get,p)
    name, properties = effective(corrected)
    assert properties['shape'] == 'inner_right'
    original_straight = state(dict(Name=name,Properties=dict(properties,shape='straight')))
    assert updated_stair(final.model.get,q) == values[q]
    scratch = WorkingModel(zone, final.model.size, final.context)
    scratch.model.blocks = dict(final.model.blocks)
    scratch.walls = set(final.walls)
    for pos in values:
        assert pos not in scratch.walls
        scratch.model.put(pos,'air')
    scratch.open_declared()
    baseline = scratch.save_draft(name_zh=NAME)

    def submit_groups(groups):
        trial = Trial(zone)
        trial.parent_hash = baseline['source_sha256']
        area = box((18,1,16),(23,4,20))
        trial.call('create', mode='text_only', task='复验凹庭两跨窗台的支托交接')
        trial.call('bind_baseline',run_revision=1,source=baseline['source'],source_sha256=trial.parent_hash,
                   spaces=[dict(id='courtyard',purpose='凹庭窗台收口',box=area)])
        root = trial.claim('root','制作负责人')
        trial.issue(root,dict(id='courtyard',write_boxes=[area],read_boxes=[area]))
        region = trial.claim('courtyard','窗台负责人')
        specs = [dict(id=key,write_boxes=[box(pos,pos) for pos in states],
                      read_boxes=grants,components=[dict(id=key+'_bracket',intent='接续窗台承托',position=list(next(iter(states))))])
                 for key,states,grants in groups]
        trial.issue(region,*specs)
        submissions = []
        for (key,states,_), spec in zip(groups,specs,strict=True):
            edits = [dict(pos=list(pos),before=['minecraft:air',False],after=[value,False]) for pos,value in states.items()]
            submissions.append(trial.submit(trial.claim(key),spec,edits))
        return trial, trial.merge_params(root,trial.select(*submissions))

    split = [('west',{p:original_straight},[box(p,p)]),('east',{q:values[q]},[box(q,q)])]
    trial, request = submit_groups(split)
    failure = trial.call('plan_merge',error='STAIR_UPDATE_DRIFT',**request)
    finding, = failure['details']['findings']
    assert finding['position'] == list(p) and finding['resolved_shape'] == 'inner_right'
    assert finding['restoring_neighbours'] == [dict(position=list(q),owner='east')]
    joined = [('junction',{p:corrected,q:values[q]},[box((19,1,17),(22,3,19))])]
    trial, request = submit_groups(joined)
    receipt = trial.call('plan_merge',**request)
    request['run_revision'] = trial.call('inspect')['revision']
    saved = trial.call('save_draft',**request,merge_sha256=receipt['merge_sha256'],technical_trial='pending_visual_review')
    repaired = WorkingModel.open(zone,zone/saved['source'],source_sha256=saved['source_sha256'])
    assert repaired.model.get(p) == corrected and repaired.model.get(q) == values[q]
    assert repaired.model.blocks == (final.model.blocks | {p:corrected}) and repaired.walls == final.walls
    assert updated_stair(repaired.model.get,p) == corrected
    assert repaired.validate()['whole_model']['routes']['passed']
    audit = dict(baseline_sha256=baseline['source_sha256'], previous_building_sha256=final.source_sha256,
                 split_rejection=failure, joined_proof=receipt['validation']['stair_updates'],
                 source=saved['source'], source_sha256=saved['source_sha256'])
    write_json(zone/'audit.json',audit)


def run(source, workspace):
    workspace.mkdir(parents=True)
    snapshot, baseline = clone(source, workspace)
    final, result = assemble(workspace, baseline)
    audit_blocked_aisle(workspace,final,result['detail_checks'])
    audit_window_join(workspace,final)
    result['original_source_sha256'] = snapshot['source_sha256']
    result['views'] = compare(workspace, baseline, final)
    write_json(workspace/'trial.json',result)
    print(workspace/'trial.json')


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    run(args.source.resolve(),args.output.resolve())
