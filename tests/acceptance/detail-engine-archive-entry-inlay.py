"""Fit an original open-book floor inlay to the full archive foyer."""
import argparse
import csv
import hashlib
import math
from pathlib import Path
import runpy
import tempfile

ceiling = runpy.run_path(str(Path(__file__).with_name('detail-engine-archive-ceiling-lining.py')))
rays = runpy.run_path(str(Path(__file__).with_name('detail-engine-archive-service-case.py')))
archive, native, light, finish, write_json = (ceiling[k] for k in ('archive','native','light','finish','write_json'))
Trial, WorkingModel, box, sha = (archive[k] for k in ('Trial','WorkingModel','box','sha'))

from detail_fixture import render_source
from nbt_agent.protocol import ProtocolError
from nbt_assembly import Volume
from nbt_building.detail_requirements import enforce_detail_checks
from nbt_building.detail_search import search_bound_details
from nbt_building.floor_inlay import compile_floor_inlay
from nbt_building.intent import trace_segment, visible_location
from nbt_collision import _Space
from nbt_refine import save_master
from nbt_review.detail_diagnostics import compare_detail


ROWS = ['ee...ee','ePPbPPe','eQQbQQe','ePPbPPe','ePPbPPe','.eebee.']
ORIGIN = [12,8]
WRITE = [[12,1,8],[18,1,13]]
READ = [[12,1,7],[18,1,13]]
HOST = [[12,1,7],[18,1,7]]
PALETTES = {
    'paper':dict(e='light_gray_terracotta',P='white_terracotta',Q='light_gray_terracotta',b='polished_deepslate'),
    'walnut':dict(e='dark_oak_planks',P='light_gray_terracotta',Q='brown_terracotta',b='stripped_dark_oak_wood[axis=z]'),
}
THRESHOLD = dict(id='threshold',role='从原门槛看翻页镶嵌',eye=[15.5,3.62,4.5],
                 target=[15.5,1.85,10.3],fov=66,lighting_options=dict(emissive_scale=.45))
FOYER = dict(id='foyer',role='从门内看书页、刻线和书脊',eye=[15.5,3.62,6.5],
             target=[15.5,1.85,10],fov=77,lighting_options=dict(emissive_scale=.45))
TOP = dict(id='legend',role='俯看入口与厅内地饰',eye=[15.5,16,10.5],target=[15.5,2,10.5],
           up=[0,0,-1],projection='orthographic',ortho_height=11,
           cuts=[dict(axis='y',position=4,removed_side='above')])
DIAGNOSTIC_VIEW = dict(TOP,id='flush',role='正交复查着色与齐平边缘',ortho_height=17)


def candidate_options(before):
    specs = {name:dict(y=1,stencil=dict(origin=ORIGIN,rows=ROWS),materials=palette)
             for name,palette in PALETTES.items()}
    # A whole bounding box is deliberately replaceable. Dots still retain
    # their actual source tiles and must never enter the selected patches.
    replace = [[x,1,z] for x in range(12,19) for z in range(8,14)]
    node = dict(id='book',box=WRITE,replace=replace,
                variants=[dict(id=name,floor_inlay=spec) for name,spec in specs.items()])
    response = search_bound_details(before,dict(nodes=[node],hosts={'floor':HOST},
                   contacts=[dict(part='book',target='floor',face='north')],read_boxes=[READ],
                   allow_material_variants=True))
    candidates = {row['choices']['book']:row for row in response['candidates']}
    assert candidates.keys()==specs.keys(),response['issues']
    assert candidates['paper']['shape_sha256']==candidates['walnut']['shape_sha256']
    assert all(len(row['patches'])==37 for row in candidates.values())
    return specs,candidates


def preview(workspace,before,candidates):
    camera = workspace/'choice-cameras.json'
    write_json(camera,[THRESHOLD,FOYER,TOP])
    choices = {}
    for name,candidate in candidates.items():
        source,folder = workspace/f'{name}.snbt',workspace/f'option-{name}'
        model = ceiling['lamps']['with_patch'](before,candidate['patches'])
        save_master(source,model,before.walls)
        archive['render'](workspace,source,folder,camera)
        choices[name] = dict(source=str(source),source_sha256=sha(source),image=str(folder/'foyer.png'))
    return choices


def publish(workspace,before,spec,choice):
    trial = Trial(workspace)
    trial.parent_hash = before.source_sha256
    trial.call('create',mode='text_only',task='档案廊门内翻页主题地饰')
    site,read = box(*WRITE),box(*READ)
    trial.call('bind_baseline',run_revision=1,source=str(before.source),source_sha256=trial.parent_hash,
               spaces=[dict(id='archive',purpose='正门至两翼的迎宾地面',box=read)])
    root = trial.claim('root','档案廊整体负责人')
    trial.call('heartbeat',ttl_seconds=600,**root)
    trial.issue(root,dict(id='entrance',write_boxes=[site],read_boxes=[read]))
    lead = trial.claim('entrance','入口负责人')
    trial.call('heartbeat',ttl_seconds=600,**lead)
    components = [dict(id='book',position=[15,1,10],intent='同一地面上的翻页与书脊')]
    package = dict(id='floor_book',write_boxes=[site],read_boxes=[read],components=components,
                   expected_views=[DIAGNOSTIC_VIEW['id']],detail_checks=[dict(id='flush',floor_inlay=spec)])
    trial.issue(lead,package)
    leaf = trial.claim('floor_book','室内地饰负责人')
    trial.call('heartbeat',ttl_seconds=600,**leaf)
    opened = trial.call('supervision_open',**leaf,tasks=[dict(id='book',components=['book'],write_box=site,read_box=read)])
    actors = {row['participant']:row for row in opened['invitations']}
    patches = choice['patches']
    checkpoint = trial.selected(leaf,actors,dict(task_patches={'book':patches}))
    camera = workspace/'supervision-cameras.json'
    write_json(camera,[DIAGNOSTIC_VIEW])
    renders = {name:render_source(workspace,workspace/checkpoint[name]['source'],camera,
                                  workspace/'monitored'/name,size=(512,320)) for name in ('baseline','candidate')}
    report = compare_detail(workspace,dict(reference=renders['baseline'],candidate=renders['candidate'],view='flush',
                regions=[dict(id='book',bounds=WRITE)],output='nbt_models/_workspaces/reference-reviews/entry-book'))
    row, = report['regions']
    assert row['geometry']['changed_shared_pixels']==0 and row['status']=='appearance_only'
    evidence = trial.call('supervision_evidence',**leaf,checkpoint_sha256=checkpoint['sha256'],
                          manifests=renders,diagnostic=dict(report=report['report'],sha256=report['report_sha256']))
    review = trial.actor(actors['supervisor'],'supervision_review',checkpoint_sha256=checkpoint['sha256'],
                         evidence_sha256=evidence['sha256'],status='accepted',
                         note='核对翻页纹样齐平、原留白和门内视线。',findings=[])
    context = trial.call('context',**leaf)
    pages = [context['page_receipt']] + [trial.call('context',page=i,**leaf)['page_receipt']
                                       for i in range(1,context['pages'])]
    receipt = trial.call('submit',**leaf,read_sha256=context['read_sha256'],page_receipts=pages,patches=patches,
                         components=[dict(id='book',status='complete')],supervision_review_sha256=review['sha256'])
    selected = trial.select(receipt)
    merged = trial.call('plan_merge',**trial.merge_params(root,selected))
    saved = trial.call('save_draft',**trial.merge_params(root,selected), merge_sha256=merged['merge_sha256'],
                       technical_trial='pending_visual_review')
    assert not saved['approval_created']
    result = WorkingModel.open(workspace,saved['source'],source_sha256=saved['source_sha256'])
    proof, = merged['validation']['detail_checks']

    control = Volume(result.model.size)
    control.blocks = dict(result.model.blocks)
    control.put((15,1,10),'polished_deepslate_slab[type=bottom]')
    try:
        enforce_detail_checks(package,before.model,control)
    except ProtocolError as error:
        assert error.code=='DETAIL_CHECK_FAILED' and error.details['position']==[15,1,10]
        rejected = error.details
    else:
        raise AssertionError('A recessed spine passed the flush-floor check')
    return result,proof,dict(review=review['sha256'],report=report['report'],report_sha256=report['report_sha256'],
                             negative=rejected)


def sight(model, effect, stages):
    proofs = {}
    for view in (THRESHOLD,FOYER):
        tests, expected, targets = [], {}, {}
        for i,(pos,_) in enumerate(effect['blocks']):
            x,y,z = pos
            aim = [x+.5,y+.96,z+.5]
            view_test = visible_location(model,view['eye'],aim,view['target'],view['fov'])
            if view_test['framed']:
                name = str(i)
                tests.append((name,view['eye'],aim))
                expected[name] = trace_segment(model,view['eye'],aim,through_glass=False)
                targets[name]=pos
        native_results = rays['native_rays'](stages,model,tests)
        visible = []
        for name,result in expected.items():
            game = native_results[name]
            assert not result['uncertain']
            assert (game['position'] if game else None)==result['blocker']
            if game and game['position']==targets[name]:
                assert game['face']=='up' and math.dist(game['hit'],result['hit_position'])<1e-8
                visible.append(targets[name])
        assert len(visible)>=16 and any(p[0]==15 for p in visible)
        proofs[view['id']] = dict(in_frame=len(tests),visible=len(visible),cells=visible,eye=view['eye'])
    return proofs


def game_replay(bundle,workspace,prior,before,after,spec):
    oracle = light['oracle']
    assert hashlib.sha1(bundle.read_bytes()).hexdigest()==oracle['BUNDLE_SHA1']
    routes = native['saved_paths'](before,prior)
    routes.extend((key,row['width'],row['path']) for key,row in prior['walks'].items())
    routes.append(('new_reading_case',.6,prior['new_reading_path']))
    old_csv = Path(prior['samples_csv_prior'])
    measured_ref = archive['read'](old_csv.parent/'trial.json')
    assert sha(old_csv)==measured_ref['samples_sha256']
    with old_csv.open(encoding='utf8') as stream:
        expected = {tuple(int(row[key]) for key in ('x','y','z')):
                    (int(row['after_sky']),int(row['after_block'])) for row in csv.DictReader(stream)}
    effect = compile_floor_inlay(spec)
    with tempfile.TemporaryDirectory(prefix='entry-emblem-vanilla-',dir=workspace) as temp:
        stage = Path(temp)
        oracle['unpack_server'](bundle,stage)
        collision = native['NativeBoxes'](native['probe'](after.model,stage))
        assert all(collision.replay(path,width) is None for _,width,path in routes)
        levels = light['measure'](after.model,sorted(expected),stage,margin=2)
        assert expected==levels
        visible = sight(after.model,effect,stage)
    return dict(routes=len(routes),segments=sum(len(path)-1 for _,_,path in routes),
                light_points=len(expected),sight=visible)


def run(args):
    workspace = args.output.resolve()
    workspace.mkdir(parents=True)
    prior,before = archive['clone'](args.source.resolve(),workspace)
    specs,candidates = candidate_options(before)
    photographs = preview(workspace,before,candidates)
    spec, candidate = specs[args.choose], candidates[args.choose]
    after,proof,monitor = publish(workspace,before,spec,candidate)
    assert after.model.fingerprint()==ceiling['lamps']['with_patch'](before,candidate['patches']).fingerprint()
    assert after.walls==before.walls and after.support_audit()['status']=='passed'
    for row in (THRESHOLD,FOYER):
        x,y,z = row['eye']
        assert all(_Space(work.model).standing([x,y-1.62,z]) for work in (before,after))
    native_result = game_replay(args.server_jar.resolve(),workspace,prior,before,after,spec)
    pictures = finish['compare'](workspace,before,after,[THRESHOLD,FOYER,TOP])
    write_json(workspace/'trial.json',dict(source=after.source.relative_to(workspace).as_posix(),
         source_sha256=after.source_sha256,previous_sha256=prior['source_sha256'],
         selected=prior['selected'],operating_stops=prior['operating_stops'],walks=prior['walks'],
         new_reading_path=prior['new_reading_path'],samples_csv_prior=prior['samples_csv_prior'],
         choice=args.choose,pattern=spec['stencil'],proof=proof,native=native_result,
         monitor=monitor,alternatives=photographs,images=pictures))
    print(workspace/'trial.json')


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ('source','output','server-jar'):
        parser.add_argument('--'+field,type=Path,required=True)
    parser.add_argument('--choose',choices=tuple(PALETTES),default='paper')
    run(parser.parse_args())
