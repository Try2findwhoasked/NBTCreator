"""Compose a planted archive court and restore its exterior approach."""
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
from nbt_building.courtyard_planter import compile_courtyard_planter
from nbt_building.floor_inlay import compile_floor_inlay
from nbt_building.support_audit import _component, footing
from nbt_building.detail_search import search_bound_details
from nbt_building.intent import visible_location
from nbt_collision import _Space, check_routes
from nbt_composition.working_model import value_at
from nbt_refine import save_master
from nbt_registry import effective
from nbt_review.detail_diagnostics import compare_detail


COURT = dict(id='court',role='斜看两翼窗前、铺地带与种植池',eye=[32.5,7.4,34.5],
             target=[24,2.5,23.3],fov=58,lighting_options=dict(emissive_scale=.5))
SEAT = dict(id='seat',role='从通行带斜看短凳、种植池与窗前',eye=[23.5,3.62,27.5],
             target=[26.1,3.55,21.5],fov=80,lighting_options=dict(emissive_scale=.5))
LINK_VIEW = dict(id='link',role='看台沿绕过正门与东翼窗座的转角',eye=[46,11,-6],
                 target=[29,2.7,8],fov=49,lighting_options=dict(emissive_scale=.5))
YARD = [[22,1,19],[31,3,28]]
READ = [[20,1,18],[33,6,29]]
AT_SEAT = [24.5,2,23.5]
TERRACE = [18.5,2,28.5]
STREET = [15.5,1,1.5]
STYLES = ('low','layered')


def approach_candidates(before):
    report = before.route_repair(dict(lo=[3,1,2],hi=[34,1,29]),AT_SEAT)
    assert report['status']=='candidates_ready'
    by_style = {row['style']:row for row in report['candidates']}
    assert {key:row['added_tiles'] for key,row in by_style.items()} == {
        'reuse_floor':17,'edge_walk':25,'square_corner':26}
    return report,by_style['square_corner']['patches']


def alternatives(before):
    plants = [dict(position=[27,23],leaves='azalea_leaves'),
              dict(position=[28,24],leaves='flowering_azalea_leaves'),
              dict(position=[29,23],leaves='azalea_leaves')]
    low = dict(rectangle=[[26,22],[30,25]],y=1,seat_face='west',planting=plants)
    tall = dict(low,planting=[*plants[:2],dict(plants[2],height=2)])
    gardens = dict(low=low,layered=tall)
    band = dict(y=1,ribbon=dict(points=[[23,20],[23,27],[30,27]],width=3),
                materials=dict(field='stone_bricks',edge='polished_andesite',corner='chiseled_stone_bricks'))
    bed, paving = compile_courtyard_planter(low), compile_floor_inlay(band)
    stop = dict(id='seat_front',box=[[25,2,23],[25,2,24]],face='west',feet=AT_SEAT,
                start=[23.5,2,20.5],height=.25,max_distance=1,route_box=READ)
    search = search_bound_details(before,dict(
        nodes=[dict(id='garden',box=[[25,1,22],[30,3,25]],replace=[p for p,_ in bed['blocks'] if p[1]==1],
                     variants=[dict(id=key,courtyard_planter=spec) for key,spec in gardens.items()]),
               dict(id='band',box=paving['read_box'],replace=[p for p,_ in paving['blocks']],
                     variants=[dict(id='paving',floor_inlay=band)])],
        read_boxes=[READ],hosts=dict(garden_foot=[[26,1,22],[26,1,25]],court_floor=[[21,1,19],[21,1,28]]),
        contacts=[dict(part='garden',target='garden_foot',face='any'),dict(part='band',target='court_floor',face='west')],
        use_stops=[dict(stop,part='garden')]))
    candidates = {p['choices']['garden']:p for p in search['candidates']}
    assert candidates.keys()==gardens.keys(), search['issues']
    return gardens,band,stop,candidates


def preview_options(workspace,before,candidates,connection):
    camera = workspace/'options-camera.json'
    write_json(camera,[COURT])
    pictures = {}
    for key,row in candidates.items():
        trial = Volume(before.model.size)
        trial.blocks = dict(before.model.blocks)
        walls = set(before.walls)
        for edit in [*row['patches'],*connection]:
            p = tuple(edit['pos'])
            trial.put(p,edit['after'][0])
            if edit['after'][1]:
                walls.add(p)
            else:
                walls.discard(p)
        source, destination = workspace/f'{key}.snbt',workspace/f'option-{key}'
        save_master(source,trial,walls)
        finish['render'](workspace,source,destination,camera)
        manifest = read(destination/'render_manifest.json')
        assert manifest['status']=='complete' and manifest['source_sha256']==sha(source)
        pictures[key] = dict(image=str(destination/'court.png'),planter=row['courtyard_planter_checks'])
    return pictures


def publish(workspace,before,garden,band,stop,selected,connection):
    trial = Trial(workspace)
    trial.parent_hash = before.source_sha256
    trial.call('create',mode='text_only',task='折岸档案廊凹庭的停留用地和外部通道')
    site, scope = box(*YARD),box(*READ)
    positions = [row['pos'] for row in connection]
    a,b = [list(map(fn,zip(*positions))) for fn in (min,max)]
    lead_site = box(a,b)
    lead_scope = box((a[0]-1,1,a[2]-1),(b[0]+1,7,b[2]+2))
    trial.call('bind_baseline',run_revision=1,source=str(before.source),source_sha256=trial.parent_hash,
               spaces=[dict(id='court',purpose='庭院窗前停留',box=scope),
                       dict(id='link',purpose='从正门绕东翼的外侧台沿',box=lead_scope)])
    root = trial.claim('root','档案廊整体负责人')
    trial.call('heartbeat',ttl_seconds=600,**root)
    trial.issue(root,dict(id='exterior',write_boxes=[site,lead_site],read_boxes=[scope,lead_scope]))
    lead = trial.claim('exterior','室外负责人')
    trial.call('heartbeat',ttl_seconds=600,**lead)
    leaf = dict(id='court',write_boxes=[site],read_boxes=[scope],expected_views=[COURT['id']],
                components=[dict(id='garden',intent='下沉苔土、连续石边和凳前站位',position=[25,2,23])],
                detail_checks=[dict(id='planter',courtyard_planter=garden,use_stops=[stop]),
                               dict(id='ribbon',floor_inlay=band)])
    ledge = dict(id='ledge',write_boxes=[lead_site],read_boxes=[lead_scope],expected_views=[LINK_VIEW['id']],
                 components=[dict(id='link',intent='接通被窗下座沿压窄的外圈通道',position=[33,1,3])])
    trial.issue(lead,leaf,ledge)
    court, court_review = ceiling['submit'](workspace,trial,leaf,selected['patches'],camera_view=COURT,
                                               review_note='核对栽植台实底、短凳接面和窗前位置。')
    failed = trial.call('plan_merge',error='DETAIL_ACCESS_FAILED',**trial.merge_params(root,trial.select(court)))
    link, link_review = ceiling['submit'](workspace,trial,ledge,connection,camera_view=LINK_VIEW,
                                             review_note='核对铺地同高，绕开东翼窗座后接回原地台。')
    candidates = trial.select(court,link)
    merged = trial.call('plan_merge',**trial.merge_params(root,candidates))
    saved = trial.call('save_draft',**trial.merge_params(root,candidates),merge_sha256=merged['merge_sha256'],
                       technical_trial='pending_visual_review')
    assert not saved['approval_created']
    after = WorkingModel.open(workspace,saved['source'],source_sha256=saved['source_sha256'])
    assert merged['model_sha256']==after.validate()['model_sha256']
    extra, = merged['validation']['detail_access']['stops']
    return after,extra,dict(court=court_review,ledge=link_review,only_court=failed,
                            checks=merged['validation']['detail_checks'])


def local_paths(after):
    legs = [
        ('west_side',[23.5,2,20.5],[23.5,2,27.5],1.2),
        ('east_side',[32,2,19.5],[32,2,27.5],1.2),
        ('ends',[23.5,2,27.5],[32,2,27.5],1.2),
        ('rear_link',TERRACE,[23.5,2,27.5],.6),
        ('street_to_seat',STREET,AT_SEAT,.6),
        ('street_to_counter',STREET,after.context['targets']['counter'],.6),
        ('rear_aisle',[6.5,2,29.],[18.5,2,29.],1.2),
    ]
    reports = {}
    for name,a,b,width in legs:
        route = check_routes(after.model,a,{name:b},clearance_width=width)
        assert route['passed'], (name,route['targets'][0])
        reports[name] = dict(width=width,path=route['targets'][0]['path'])
    return reports


def verify_wide_bypass(before,stage):
    whole = before.route_repair(dict(lo=[3,1,2],hi=[34,1,29]),[23.5,2,27.5],clearance_width=1.2)
    assert whole['status']=='no_verified_repair'
    bypass = before.route_repair(dict(lo=[31,1,6],hi=[34,1,17]),[32,2,16.5],
                                 start=[32,2,7.5],clearance_width=1.2)
    assert bypass['status']=='candidates_ready'
    choice = bypass['candidates'][0]
    assert choice['added_tiles']==8
    alternate = Volume(before.model.size)
    alternate.blocks = dict(before.model.blocks)
    for row in choice['patches']:
        alternate.put(row['pos'],row['after'][0])
    native_space = native['NativeBoxes'](native['probe'](alternate,stage))
    assert native_space.replay(choice['path'],1.2) is None
    return dict(whole_route=whole['status'],bypass_start=bypass['start'],bypass_target=bypass['target'],
                bypass_candidate=choice)


def check_native(bundle,workspace,before,after,record,legs,repair,court_edits):
    oracle = native['oracle']
    assert hashlib.sha1(bundle.read_bytes()).hexdigest()==oracle['BUNDLE_SHA1']
    alternative_walks = {}
    with tempfile.TemporaryDirectory(prefix='court-native-',dir=workspace) as staging:
        stage = Path(staging)
        oracle['unpack_server'](bundle,stage)
        boxes = native['probe'](after.model,stage)
        hits = native['NativeBoxes'](boxes)
        old = native['saved_paths'](after,record)
        assert all(hits.replay(path,width) is None for _,width,path in old)
        assert all(hits.replay(row['path'],row['width']) is None for row in legs.values())
        for option in repair['candidates']:
            alternate = Volume(before.model.size)
            alternate.blocks = dict(before.model.blocks)
            for row in option['patches']:
                alternate.put(row['pos'],row['after'][0])
            witness = native['NativeBoxes'](native['probe'](alternate,stage))
            assert witness.replay(option['path'],repair['clearance_width']) is None
            for row in court_edits:
                alternate.put(row['pos'],row['after'][0])
            mixed = check_routes(alternate,STREET,{'seat':AT_SEAT})
            assert mixed['passed']
            full_witness = native['NativeBoxes'](native['probe'](alternate,stage))
            path = mixed['targets'][0]['path']
            assert full_witness.replay(path,.6) is None
            alternative_walks[option['style']] = dict(before_court_segments=option['segments'],
                                                       street_to_seat_segments=len(path)-1,
                                                       added_tiles=option['added_tiles'])

        plants = []
        for p,value in after.model.blocks.items():
            x,y,z = p
            name, props = effective(value)
            if 26 <= x <= 30 and 22 <= z <= 25 and name.endswith('_leaves'):
                assert props['persistent']=='true' and boxes[p]==((0.,0.,0.,1.,1.,1.),)
                plants.append(list(p))
        wide = verify_wide_bypass(before,stage)
    return dict(existing_routes=len(old),plant_boxes=len(plants),alternative_walks=alternative_walks,
                wide_clearance=wide,
                new_segments={key:len(row['path'])-1 for key,row in legs.items()})


def convolution(workspace,before,after):
    camera = workspace/'court-orthographic.json'
    write_json(camera,[dict(id='court',role='庭院铺地和种植池正交量测',eye=[26.5,22,23.5],target=[26.5,1,23.5],
                            up=[0,0,-1],projection='orthographic',ortho_height=19)])
    frames = {label:render_source(workspace,work.source,camera,workspace/f'court-depth-{label}',size=(512,360))
              for label,work in (('before',before),('after',after))}
    result = compare_detail(workspace,dict(reference=frames['before'],candidate=frames['after'],view='court',
                       output='nbt_models/_workspaces/reference-reviews/court',
                       regions=[dict(id='yard',bounds=[[22,1,19],[32,3,28]]),
                                dict(id='planter',bounds=[[25,1,22],[30,3,25]])]))
    return dict(report=result['report'],report_sha256=result['report_sha256'],regions=result['regions'])


def seat_camera_sight(work):
    assert _Space(work.model).standing((23.5,2,27.5))
    result = [visible_location(work.model,SEAT['eye'],p,SEAT['target'],SEAT['fov'])
              for p in ([25.5,2.52,24.5],[28.5,3.02,24.5],[25.5,4.5,17.1])]
    assert all(row['passed'] for row in result)
    return result


def repair_comparison(workspace,before,repair):
    from types import SimpleNamespace

    root = workspace/'repair-variants'
    root.mkdir()
    drafts = []
    for style in ('reuse_floor','square_corner'):
        option, = (row for row in repair['candidates'] if row['style']==style)
        alternate = Volume(before.model.size)
        alternate.blocks = dict(before.model.blocks)
        for row in option['patches']:
            alternate.put(row['pos'],row['after'][0])
        source = root/f'{style}.snbt'
        save_master(source,alternate,before.walls)
        drafts.append(SimpleNamespace(model=alternate,source=source))
    camera = dict(id='ledge_shape',role='少铺版与方角收边版',eye=[38.5,6.3,-1.8],
                  target=[31.5,1.5,6.2],fov=44,lighting_options=dict(emissive_scale=.5))
    views = finish['compare'](root,*drafts,[camera])
    return dict(views['ledge_shape'],image=str(root/'compare-ledge_shape.png'))


def run(args):
    workspace = args.output.resolve()
    workspace.mkdir(parents=True)
    prior,before = archive['clone'](args.source.resolve(),workspace)
    baseline = check_routes(before.model,before.context['start'],{'court':AT_SEAT})
    assert not baseline['targets'][0]['reachable']
    gardens,band,stop,candidates = alternatives(before)
    repair,approach = approach_candidates(before)
    previews = preview_options(workspace,before,candidates,approach)
    shape = candidates[args.choose]
    after,seat,monitor = publish(workspace,before,gardens[args.choose],band,stop,shape,approach)
    edited = {p for p in before.model.blocks.keys() | after.model.blocks.keys() if before.model.get(p)!=after.model.get(p)}
    assert edited=={tuple(row['pos']) for row in [*shape['patches'],*approach]}
    legs = local_paths(after)
    roots = footing(after.model,after.context['start'],None)
    rooted, _ = _component(after.model,roots,set())
    assert {tuple(row['pos']) for row in approach} <= rooted
    support = after.support_audit()
    assert support['status']=='passed'
    # Reuse the same physical viewpoint on both model versions.
    assert all(_Space(work.model).standing(AT_SEAT) for work in (before,after))
    comparisons = repair_comparison(workspace,before,repair)
    native_result = check_native(args.server_jar.resolve(),workspace,before,after,prior,legs,repair,shape['patches'])
    manual = None
    if args.reference:
        previous, historical = native['read_model'](args.reference.resolve())
        assert after.model.fingerprint()==previous.model.fingerprint() and after.walls==previous.walls
        manual = dict(source_sha256=historical['source_sha256'],equal_geometry_and_walls=True)
    overview = next(row for row in finish['VIEWS'] if row['id']=='overview')
    sight = seat_camera_sight(after)
    pictures = finish['compare'](workspace,before,after,[COURT,SEAT,overview,LINK_VIEW])
    depth = convolution(workspace,before,after)
    stops = prior['operating_stops'] | {'stops':[*prior['operating_stops']['stops'],seat]}
    write_json(workspace/'trial.json',dict(source=after.source.relative_to(workspace).as_posix(),
                source_sha256=after.source_sha256,previous_sha256=prior['source_sha256'],
                chosen=args.choose, selected=prior['selected'], operating_stops=stops, options=previews,
                terrace_extension=len(approach), changed_positions=len(edited), monitors=monitor,
                route_repair=repair, repair_comparison=comparisons, manual_reference=manual,
                native=native_result, walks=legs, support=support, views=pictures, seat_camera_sight=sight, convolution=depth))
    print(workspace/'trial.json')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('source','output','server-jar'):
        parser.add_argument('--'+key,type=Path,required=True)
    parser.add_argument('--choose',choices=STYLES,default='low')
    parser.add_argument('--reference',type=Path)
    run(parser.parse_args())
