"""Fit a recessed clerestory pair and a load-connected rear wall treatment."""
import argparse
import hashlib
from pathlib import Path
import runpy
import tempfile

fixtures = runpy.run_path(str(Path(__file__).with_name('detail-engine-fixture-support.py')))
archive, native, finish, write_json = (fixtures[k] for k in ('archive','native','finish','write_json'))
ceiling = runpy.run_path(str(Path(__file__).with_name('detail-engine-archive-ceiling.py')))
Trial, WorkingModel, box, read, sha = (archive[k] for k in ('Trial','WorkingModel','box','read','sha'))

from detail_fixture import render_source
from nbt_assembly import Volume
from nbt_building.detail_glazing import compile_glazing_panel
from nbt_building.detail_search import search_bound_details
from nbt_building.intent import visible_location
from nbt_building.stair_states import neighbours, updated_stair
from nbt_collision import _Space, check_routes
from nbt_composition.working_model import value_at
from nbt_connections import DIRECTIONS, family
from nbt_model import state
from nbt_refine import save_master
from nbt_registry import effective
from nbt_review.detail_diagnostics import compare_detail


BACK = dict(id='rear',role='斜看背墙窗口、木柱和石墙脚',eye=[20.5,8.2,38],
            target=[12,4.2,26.5],fov=49,lighting_options=dict(emissive_scale=.5))
OVERVIEW = dict(id='rear_whole',role='背立面与整栋',eye=[-13,21,49],target=[17,4.5,16],fov=45)
FOOT = dict(id='rear_walk',role='从背墙通道抬头看高侧窗',eye=[11.5,3.62,28.5],
            target=[11.5,6.5,26],fov=92,lighting_options=dict(emissive_scale=.5))
ROOM = dict(id='rear_room',role='从阅览区看内退高侧窗',eye=[12.5,3.62,20.5],
             target=[12.5,5.4,25.9],fov=84,lighting_options=dict(emissive_scale=.5))
WRITE = [[4,1,25],[19,7,29]]
READ = [[4,0,24],[20,9,30]]
ALTERNATIVES = ('ribbon','mullion')


def masonry():
    edits = {(x,1,29):'polished_andesite' for x in range(4,20)}
    for x in range(6,19):
        edits[x,2,27] = 'polished_andesite'
        edits[x,3,27] = 'polished_andesite_stairs[facing=north,half=bottom,shape=straight,waterlogged=false]'
        if x in (6,12,18):
            edits[x,3,27] = 'chiseled_stone_bricks'
            for y in (4,5,6):
                edits[x,y,27] = 'stripped_spruce_log[axis=y]'
            edits[x,7,27] = 'dark_oak_stairs[facing=north,half=bottom,shape=straight,waterlogged=false]'
        else:
            edits[x,7,27] = 'spruce_slab[type=top,waterlogged=false]'
    return {p:state(value) for p,value in edits.items()}


def alternatives(before):
    nodes, specs = [], {key:{} for key in ALTERNATIVES}
    for key,x in (('west',8),('east',14)):
        ribbon = dict(opening=[[x,6,26],[x+2,6,26]],face='south',material='light_gray_stained_glass_pane',
                      reveal=dict(depth=1,lining='stone_bricks',infill='stone_bricks'))
        specs['ribbon'][key] = ribbon
        specs['mullion'][key] = dict(ribbon,mullions=[1],mullion_material='stripped_dark_oak_log[axis=y]')
        effect = compile_glazing_panel(ribbon)
        points = [p for p,_ in effect['blocks']]
        bounds = [list(map(fn,zip(*points))) for fn in (min,max)]
        nodes.append(dict(id=key,box=bounds,replace=[list(p) for p in effect['reveal']['clear']],
                          variants=[dict(id=style,glazing_panel=specs[style][key]) for style in ALTERNATIVES]))
    search = search_bound_details(before,dict(nodes=nodes,hosts={},contacts=[],read_boxes=[READ],
                                             match_variants=[['west','east']]))
    rows = {value['choices']['east']:value for value in search['candidates']}
    assert rows.keys()==specs.keys(), search['issues']
    drafts = {}
    for key,item in rows.items():
        patches = list(item['patches'])
        for p,value in masonry().items():
            assert before.model.get(p)=='minecraft:air'
            patches.append(dict(pos=list(p),before=value_at(before.model,before.walls,p),after=[value,False]))
        patches.sort(key=lambda row:row['pos'])
        model = Volume(before.model.size)
        model.blocks = dict(before.model.blocks)
        walls = set(before.walls)
        for row in patches:
            p = tuple(row['pos'])
            model.put(p,row['after'][0])
            if row['after'][1]:
                walls.add(p)
            else:
                walls.discard(p)
        drafts[key] = dict(model=model,walls=walls,patches=patches, proof=item['glazing_panel_checks'])
    return specs,drafts


def option_views(workspace,drafts):
    camera = workspace/'options-camera.json'
    write_json(camera,[BACK])
    result = {}
    for key,row in drafts.items():
        source,folder = workspace/f'{key}.snbt',workspace/f'option-{key}'
        save_master(source,row['model'],row['walls'])
        finish['render'](workspace,source,folder,camera)
        manifest = read(folder/'render_manifest.json')
        assert manifest['status']=='complete' and manifest['source_sha256']==sha(source)
        result[key] = dict(image=str(folder/'rear.png'),proof=row['proof'],patches=len(row['patches']))
    return result


def publish(workspace,before,spec,alternative):
    trial = Trial(workspace)
    trial.parent_hash = before.source_sha256
    trial.call('create',mode='text_only',task='折岸档案廊背墙石脚、柱网与两跨高侧窗')
    site, scope = box(*WRITE),box(*READ)
    trial.call('bind_baseline',run_revision=1,source=str(before.source),source_sha256=trial.parent_hash,
               spaces=[dict(id='south_wall',purpose='背墙和通行地台',box=scope)])
    root = trial.claim('root','档案廊整体负责人')
    trial.call('heartbeat',ttl_seconds=600,**root)
    trial.issue(root,dict(id='south',write_boxes=[site],read_boxes=[scope]))
    lead = trial.claim('south','外立面负责人')
    trial.call('heartbeat',ttl_seconds=600,**lead)
    leaf = dict(id='rear',write_boxes=[site],read_boxes=[scope],expected_views=[BACK['id']],
                components=[dict(id='assembly',intent='后退高窗、石脚和落地柱',position=[12,2,27])],
                detail_checks=[dict(id=key,glazing_panel=panel) for key,panel in spec.items()])
    trial.issue(lead,leaf)
    receipt, monitor = ceiling['submit'](workspace,trial,leaf,alternative['patches'],camera_view=BACK,
                                         review_note='复核薄玻璃内退、外墙柱脚实接与背墙通行。')
    selected = trial.select(receipt)
    merge = trial.call('plan_merge',**trial.merge_params(root,selected))
    saved = trial.call('save_draft',**trial.merge_params(root,selected),merge_sha256=merge['merge_sha256'],
                       technical_trial='pending_visual_review')
    assert not saved['approval_created']
    after = WorkingModel.open(workspace,saved['source'],source_sha256=saved['source_sha256'])
    assert merge['model_sha256']==after.validate()['model_sha256']
    return after, monitor, merge['validation']


def convolution(workspace,before,after):
    camera = workspace/'rear-orthographic.json'
    write_json(camera,[dict(id='rear',role='正交看墙脚和高窗',eye=[12.5,5.5,43],target=[12.5,5.5,26],
                            projection='orthographic',ortho_height=19)])
    frames = {label:render_source(workspace,work.source,camera,workspace/f'rear-depth-{label}',size=(512,360))
              for label,work in (('before',before),('after',after))}
    result = compare_detail(workspace,dict(reference=frames['before'],candidate=frames['after'],view='rear',
                       output='nbt_models/_workspaces/reference-reviews/rear',
                       regions=[dict(id='rear_wall',bounds=[[6,2,25],[18,8,27]]),
                                dict(id='west_reveal',bounds=[[7,5,25],[11,7,27]]),
                                dict(id='east_reveal',bounds=[[13,5,25],[17,7,27]])]))
    return dict(report=result['report'],report_sha256=result['report_sha256'],regions=result['regions'])


def replay_native(bundle,workspace,after,record,walk):
    oracle = native['oracle']
    assert hashlib.sha1(bundle.read_bytes()).hexdigest()==oracle['BUNDLE_SHA1']
    with tempfile.TemporaryDirectory(prefix='rear-native-',dir=workspace) as staging:
        stage = Path(staging)
        oracle['unpack_server'](bundle,stage)
        boxes = native['probe'](after.model,stage)
        routes = native['saved_paths'](after,record)
        collisions = native['NativeBoxes'](boxes)
        assert all(collisions.replay(path,width) is None for _,width,path in routes)
        assert collisions.replay(walk,1.2) is None
        arrival = record['native']['arrival_path']
        assert collisions.replay(arrival,.6) is None
        posts = (6,12,18)
        for x in posts:
            assert boxes[x,3,27] == boxes[x,4,27] == ((0.,0.,0.,1.,1.,1.),)
        reveal_panes = [(x,6,25) for x in (8,9,10,14,15,16)
                        if family(effective(after.model.get((x,6,25)))[0])=='pane']
        setbacks = {27-(p[2]+max(b[5] for b in boxes[p])) for p in reveal_panes}
        assert setbacks=={23/16}
        payload = ''.join(f'{x}\t{y}\t{z}\t{v}\n' for (x,y,z),v in sorted(after.model.blocks.items()))
        answer = oracle['run_java_probe'](payload,stage,native['PROBE'],'--pane-updates')
        panes = {}
        for line in answer.splitlines():
            if '\t' not in line:
                continue
            x,y,z,*flags = line.split('\t')
            panes[int(x),int(y),int(z)] = dict(zip(DIRECTIONS, flags))
        expected = {p:{way:props[way] for way in DIRECTIONS}
                     for p,value in after.model.blocks.items()
                     for name,props in (effective(value),) if family(name)=='pane'}
        assert panes==expected
        stair_states = [(p,value) for p,value in after.model.blocks.items()
                        if effective(value)[0].endswith('_stairs')]
        query = ''.join('\t'.join((str(i),oracle['serialize'](value),
                       *(oracle['serialize'](after.model.get(q)) for q in neighbours(p).values())))+'\n'
                        for i,(p,value) in enumerate(stair_states))
        raw = oracle['run_java_probe'](query,stage,oracle['PROBE'])
        shapes = dict(line.split('\t',1) for line in raw.splitlines() if '\t' in line)
        assert all(shapes[str(i)]==effective(value)[1]['shape']==effective(updated_stair(after.model.get,p))[1]['shape']
                   for i,(p,value) in enumerate(stair_states))
        thin = fixtures['native_witnesses'](after,stage)
    return dict(old_routes=len(routes), rear_steps=len(walk)-1, entry_steps=len(arrival)-1,
                panes=len(panes), stairs=len(stair_states),
                clerestory_panes=len(reveal_panes), pane_setback=next(iter(setbacks)), full_column_feet=len(posts),
                fixture_witnesses=thin)


def interior_sight(work):
    result = [visible_location(work.model,ROOM['eye'],[x,6.5,25.6],ROOM['target'],ROOM['fov'])
              for x in (9.5,15.5)]
    assert all(row['passed'] for row in result)
    return result


def run(args):
    workspace = args.output.resolve()
    workspace.mkdir(parents=True)
    record,before = archive['clone'](args.source.resolve(),workspace)
    spec,drafts = alternatives(before)
    previews = option_views(workspace,drafts)
    alternative = drafts[args.choose]
    after,monitor,proof = publish(workspace,before,spec[args.choose],alternative)
    assert after.model.fingerprint()==alternative['model'].fingerprint() and after.walls==alternative['walls']
    assert len(proof['detail_checks'])==2
    for model in (before.model,after.model):
        space = _Space(model)
        assert space.standing([11.5,2,28.5]) and space.standing([12.5,2,20.5])
    rear = check_routes(after.model,[6.5,2,29.],{'east_end':[18.5,2,29.]},clearance_width=1.2)
    assert rear['passed']
    support = after.support_audit(limit=100)
    assert support['status']=='passed',support
    exact = replay_native(args.server_jar.resolve(),workspace,after,record,rear['targets'][0]['path'])
    sight = interior_sight(after)
    pictures = finish['compare'](workspace,before,after,[BACK,OVERVIEW,FOOT,ROOM])
    depth = convolution(workspace,before,after)
    write_json(workspace/'trial.json',dict(source=after.source.relative_to(workspace).as_posix(),
               source_sha256=after.source_sha256,previous_sha256=record['source_sha256'],
               selected=record['selected'],operating_stops=record['operating_stops'],
               selected_rear=args.choose, options=previews, support=support, native=exact, monitor=monitor,
               views=pictures, glazing=proof['detail_checks'], interior_sight=sight, convolution=depth))
    print(workspace/'trial.json')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('source','output','server-jar'):
        parser.add_argument('--'+key,type=Path,required=True)
    parser.add_argument('--choose',choices=ALTERNATIVES,default='ribbon')
    run(parser.parse_args())
