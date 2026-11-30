"""Compare and publish an archive corner guard with exact vanilla fence replay."""
import argparse
import hashlib
from itertools import product
from pathlib import Path
import runpy
import tempfile

fixtures = runpy.run_path(str(Path(__file__).with_name('detail-engine-fixture-support.py')))
archive, native, finish, write_json = (fixtures[k] for k in ('archive','native','finish','write_json'))
ceiling = runpy.run_path(str(Path(__file__).with_name('detail-engine-archive-ceiling.py')))
Trial, WorkingModel, box, read, sha = (archive[k] for k in ('Trial','WorkingModel','box','read','sha'))

from detail_fixture import render_source
from nbt_assembly import Volume
from nbt_building.edge_guard import compile_edge_guard, fence_attachment
from nbt_building.support_audit import _component, footing
from nbt_building.detail_search import search_bound_details
from nbt_collision import TALL_OBSTACLES, _Space, fixture_outline_boxes
from nbt_connections import DIRECTIONS, family
from nbt_model import state
from nbt_refine import save_master
from nbt_registry import effective, registry
from nbt_review.detail_diagnostics import compare_detail


CORNER = dict(id='guard',role='沿街看转角护边与窗下座沿',eye=[40,6.4,-2.9],target=[32,2.4,7],fov=48,
              lighting_options=dict(emissive_scale=.5))
STREET_VIEW = dict(id='outer_overview',role='正门与东翼整栋',eye=[46,15,-16],target=[20,4.8,13],fov=45)
WALK = dict(id='guard_walk',role='从窗座外的原走道看护边',eye=[33.5,3.62,5.5],target=[34,2.9,11.5],fov=82,
            lighting_options=dict(emissive_scale=.5))
WRITE = [[27,1,2],[34,3,14]]
READ = [[26,1,1],[35,7,15]]
LINE = [[27,2],[34,2],[34,14]]
STYLES = ('baluster','parapet')


def choose_options(before):
    specs = {key:dict(y=1,points=LINE,profile=key) for key in STYLES}
    options = [dict(id=key,edge_guard=value) for key,value in specs.items()]
    request = dict(nodes=[dict(id='guard',box=WRITE,variants=options)],
                   read_boxes=[READ],hosts={'floor':[[33,1,3],[33,1,14]]},
                   contacts=[dict(part='guard',target='floor',face='any')])
    result = search_bound_details(before,request)
    candidates = {row['choices']['guard']:row for row in result['candidates']}
    assert candidates.keys()==specs.keys(), result['issues']
    return specs,candidates


def model_with(before, candidate):
    result = Volume(before.model.size)
    result.blocks = dict(before.model.blocks)
    for edit in candidate['patches']:
        assert edit['after'][1] is False
        result.put(edit['pos'],edit['after'][0])
    return result


def preview(workspace,before,candidates):
    camera = workspace/'guard-options-camera.json'
    write_json(camera,[CORNER])
    views = {}
    for key,option in candidates.items():
        source,folder = workspace/f'{key}.snbt',workspace/f'option-{key}'
        save_master(source,model_with(before,option),before.walls)
        finish['render'](workspace,source,folder,camera)
        manifest = read(folder/'render_manifest.json')
        assert manifest['status']=='complete' and manifest['source_sha256']==sha(source)
        views[key] = dict(image=str(folder/'guard.png'),checks=option['edge_guard_checks'])
    return views


def publish(workspace,before,spec,option):
    trial = Trial(workspace)
    trial.parent_hash = before.source_sha256
    trial.call('create',mode='text_only',task='折岸东翼转角的护边、实底与通行')
    site,scope = box(*WRITE),box(*READ)
    trial.call('bind_baseline',run_revision=1,source=str(before.source),source_sha256=trial.parent_hash,
               spaces=[dict(id='outside_corner',purpose='东翼绕行护边',box=scope)])
    root = trial.claim('root','档案廊整体负责人')
    trial.call('heartbeat',ttl_seconds=600,**root)
    trial.issue(root,dict(id='east',write_boxes=[site],read_boxes=[scope]))
    lead = trial.claim('east','东翼负责人')
    trial.call('heartbeat',ttl_seconds=600,**lead)
    leaf = dict(id='guard',write_boxes=[site],read_boxes=[scope],expected_views=[CORNER['id']],
                components=[dict(id='rim',intent='端柱、方角和柱础连接到既有台沿',position=[34,2,2])],
                detail_checks=[dict(id='edge',edge_guard=spec)])
    trial.issue(lead,leaf)
    receipt, review = ceiling['submit'](workspace,trial,leaf,option['patches'],camera_view=CORNER,
                                         review_note='复核护边实底、转角收头和窗座外通路。')
    selected = trial.select(receipt)
    merged = trial.call('plan_merge',**trial.merge_params(root,selected))
    saved = trial.call('save_draft',**trial.merge_params(root,selected),merge_sha256=merged['merge_sha256'],
                       technical_trial='pending_visual_review')
    assert not saved['approval_created']
    after = WorkingModel.open(workspace,saved['source'],source_sha256=saved['source_sha256'])
    assert after.validate()['model_sha256']==merged['model_sha256']
    proof, = merged['validation']['detail_checks']
    return after,review,proof


def raw_shapes(world,stage,mode):
    data = ''.join(f'{x}\t{y}\t{z}\t{value}\n' for (x,y,z),value in sorted(world.blocks.items()))
    out = native['oracle']['run_java_probe'](data,stage,native['PROBE'],mode)
    return [line.split('\t') for line in out.splitlines() if '\t' in line]


def shape_matrix(stage):
    stock = sorted(name for name in TALL_OBSTACLES if name.endswith('_fence')
                   and 'minecraft:'+name in registry()['blocks'])
    flags_by_species = list(product(('false','true'),repeat=4))
    model = Volume((3*len(flags_by_species),4,3*len(stock)))
    for (i,species),(j,flags) in product(enumerate(stock),enumerate(flags_by_species)):
        value = dict(Name=species,Properties=dict(zip(DIRECTIONS,flags,strict=True),waterlogged='false'))
        model.put((3*j,1,3*i),value)
    exact = native['probe'](model,stage)
    for pos,value in model.blocks.items():
        assert native['shape_relation'](value,exact[pos])=='fractional_exact'
    outlines = set()
    for x,y,z,*raw in raw_shapes(model,stage,'--outline'):
        p = int(x),int(y),int(z)
        values = list(map(float,raw))
        truth = [tuple(values[i:i+6]) for i in range(0,len(values),6)]
        aimed = fixture_outline_boxes(model.get(p))
        assert native['covered_by'](truth,aimed) and native['covered_by'](aimed,truth)
        outlines.add(p)
    assert outlines==model.blocks.keys()
    return len(outlines)


def checked_connections(stage,model):
    observed = { (int(x),int(y),int(z)):dict(zip(DIRECTIONS,flags,strict=True))
                for x,y,z,*flags in raw_shapes(model,stage,'--fence-updates')}
    expected = {p:{key:effective(value)[1][key] for key in DIRECTIONS} for p,value in model.blocks.items()
                if family(effective(value)[0]) in ('wood_fence','nether_fence')}
    assert observed==expected
    return len(observed)


def connector_matrix(stage):
    hosts = ['air','stone_bricks','stripped_spruce_log[axis=y]','glass','glass_pane','oak_leaves',
             'spruce_fence','nether_brick_fence']
    world = Volume((4*2*len(hosts)*len(DIRECTIONS),5,5))
    expected = {}
    for i,(rail,host,side) in enumerate(product(('spruce_fence','nether_brick_fence'),hosts,DIRECTIONS)):
        p = i*4,2,2
        dx,_,dz = DIRECTIONS[side]
        q = p[0]+dx,p[1],p[2]+dz
        # Westward hosts remain inside the extent even for the first case.
        p = p[0]+2,p[1],p[2]
        q = q[0]+2,q[1],q[2]
        world.put(p,dict(Name=rail,Properties=dict.fromkeys(DIRECTIONS,'false')))
        world.put(q,host)
        expected[p] = (side,fence_attachment(state(host),state(rail),side))
    tested = 0
    for x,y,z,*flags in raw_shapes(world,stage,'--fence-updates'):
        p = int(x),int(y),int(z)
        if p in expected:
            side,result = expected[p]
            assert result is not None and (dict(zip(DIRECTIONS,flags))[side]=='true')==result
            tested+=1
    assert tested==len(expected)
    return tested


def check_native(bundle,workspace,before,after,route_record,candidates,selected_style):
    oracle = native['oracle']
    assert hashlib.sha1(bundle.read_bytes()).hexdigest()==oracle['BUNDLE_SHA1']
    with tempfile.TemporaryDirectory(prefix='guard-vanilla-',dir=workspace) as stage:
        stage = Path(stage)
        oracle['unpack_server'](bundle,stage)
        matrix, joins = shape_matrix(stage),connector_matrix(stage)
        routes = native['saved_paths'](before,route_record)
        routes.extend((name,leg['width'],leg['path']) for name,leg in route_record['walks'].items())
        if route_record.get('new_reading_path'):
            routes.append(('new_reading_case',.6,route_record['new_reading_path']))
        original = native['NativeBoxes'](native['probe'](before.model,stage))
        assert all(original.replay(path,width) is None for _,width,path in routes)
        checked = {}
        for key,row in candidates.items():
            model = model_with(before,row)
            if key == selected_style:
                assert after.model.fingerprint() == model.fingerprint()
            collision = native['NativeBoxes'](native['probe'](model,stage))
            for name,width,path in routes:
                assert collision.replay(path,width) is None, (key,name)
            checked[key] = checked_connections(stage,model)
        selected = native['NativeBoxes'](native['probe'](after.model,stage))
        path = [[33.5,2,8.5], [34,2,8.5], [34.5,2,8.5]]
        blocked = selected.replay(path,.6)
        assert blocked and (34,2,8) in map(tuple,blocked['blockers']), blocked
        clear = Volume(after.model.size)
        clear.blocks = dict(after.model.blocks)
        clear.put((34,2,8),'air')
        clear.put((34,3,8),'air')
        assert _Space(clear).standing(path[-1]) and not _Space(after.model).standing(path[-1])
        unguarded = native['NativeBoxes'](native['probe'](clear,stage))
        assert unguarded.replay(path,.6) is None
    return dict(shape_states=matrix,connector_cases=joins,fences=checked,original_routes=len(routes),
                exterior_routes=len(route_record['walks']),
                preserved_street_segments=len(route_record['walks']['street_to_seat']['path'])-1,
                guard_control=dict(path=path,with_guard=blocked,without_guard='passed'))


def depth_review(workspace,before,after):
    camera = workspace/'guard-ortho.json'
    write_json(camera,[dict(id='guard',role='正交转角护边',eye=[43,9,-9],target=[32.5,2.5,6.5],
                            projection='orthographic',ortho_height=19)])
    frames = [render_source(workspace,work.source,camera,workspace/f'guard-depth-{key}',size=(512,360))
              for key,work in (('before',before),('after',after))]
    response = compare_detail(workspace,dict(reference=frames[0],candidate=frames[1],view='guard',
                           output='nbt_models/_workspaces/reference-reviews/guard',
                           regions=[dict(id='guard',bounds=WRITE)]))
    return dict(report=response['report'],report_sha256=response['report_sha256'],regions=response['regions'])


def run(args):
    workspace = args.output.resolve()
    workspace.mkdir(parents=True)
    prior,before = archive['clone'](args.source.resolve(),workspace)
    route_reference = read(args.route_reference.resolve()) if args.route_reference else prior
    if args.route_reference:
        route_record = dict(route_reference, new_reading_path=prior.get('verification',{}).get('new_reading_path'))
    else:
        route_record = route_reference
    specs,candidates = choose_options(before)
    choices = preview(workspace,before,candidates)
    selected = candidates[args.choose]
    after,reviews,proof = publish(workspace,before,specs[args.choose],selected)
    assert after.model.fingerprint()==model_with(before,selected).fingerprint() and after.walls==before.walls
    effect = compile_edge_guard(specs[args.choose])
    rooted,_ = _component(after.model,footing(after.model,after.context['start'],None),set())
    assert set(effect['footing']) <= rooted
    bearing = after.support_audit()
    assert bearing['status']=='passed'
    assert all(_Space(work.model).standing([33.5,2,5.5]) for work in (before,after))
    exact = check_native(args.server_jar.resolve(),workspace,before,after,route_record,candidates,args.choose)
    pictures = finish['compare'](workspace,before,after,[CORNER,STREET_VIEW,WALK])
    depth = depth_review(workspace,before,after)
    write_json(workspace/'trial.json',dict(source=after.source.relative_to(workspace).as_posix(),
               source_sha256=after.source_sha256,previous_sha256=prior['source_sha256'],
               selected=prior.get('selected', prior.get('roof')), operating_stops=route_record['operating_stops'],
               walks=route_record['walks'], walks_source_sha256=route_reference['source_sha256'],
               new_reading_path=route_record.get('new_reading_path'),
               chosen_guard=args.choose,alternatives=choices,guard=proof,fixture_support=bearing,
               native=exact,monitor=reviews,views=pictures,convolution=depth))
    print(workspace/'trial.json')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('source','output','server-jar'):
        parser.add_argument('--'+key,type=Path,required=True)
    parser.add_argument('--route-reference',type=Path,
                        help='An earlier trial.json carrying exterior routes to replay on the input and candidates')
    parser.add_argument('--choose',choices=STYLES,default='baluster')
    run(parser.parse_args())
