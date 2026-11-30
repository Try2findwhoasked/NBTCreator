"""Search, review and install thin window designs in the complete reading hall."""

import argparse
from copy import copy
from itertools import product
from pathlib import Path
import runpy
import tempfile

glazing = runpy.run_path(str(Path(__file__).with_name('detail-engine-archive-glazing.py')))
lighting = runpy.run_path(str(Path(__file__).with_name('detail-engine-local-light-review.py')))
native = glazing['native']
Trial, WorkingModel, box, read, sha, write_json = (
    glazing[key] for key in ('Trial', 'WorkingModel', 'box', 'read', 'sha', 'write_json'))

from detail_fixture import render_source
from nbt_building.detail_glazing import compile_glazing_panel
from nbt_building.detail_search import search_bound_details
from nbt_collision import PLAYER_WIDTH, _Space, check_routes
from nbt_connections import DIRECTIONS, family
from nbt_registry import effective
from nbt_snbt import save_snbt
from nbt_review.detail_diagnostics import compare_detail


NAME = '栖雨阅览馆'
OPENINGS = {
    'north': ([[8,4,5],[11,7,5]], [[23,4,5],[26,7,5]]),
    'south': ([[8,4,23],[11,7,23]], [[23,4,23],[26,7,23]]),
    'west': ([[4,4,11],[4,7,13]], [[4,4,17],[4,7,19]]),
    'east': ([[29,4,11],[29,7,13]], [[29,4,17],[29,7,19]]),
}
VIEWS = [
    dict(id='overview', role='整栋与入口侧窗组', eye=[-18,22,-21], target=[17,6,14], fov=44),
    dict(id='front', role='入口正立面两跨', eye=[17,8,-8], target=[17,5.7,5], fov=79),
    dict(id='rear', role='后墙两跨', eye=[17,9,40], target=[17,5.7,23], fov=69),
    dict(id='reading', role='阅览席望向西侧窗组', eye=[16.5,3.62,16.5], target=[7.2,5.2,17], fov=76,
         lighting_options=dict(emissive_scale=.5)),
    dict(id='counter', role='服务台望向东侧窗组', eye=[18.5,3.62,11.5], target=[28,5.2,15], fov=78,
         lighting_options=dict(emissive_scale=.5)),
]
PROJECTIONS = {
    'north': ([17,9,-32],[17,6,5]),
    'south': ([17,9,60],[17,6,23]),
    'west': ([-24,8,15],[4,5.8,15]),
    'east': ([56,8,15],[29,5.8,15]),
}
LABELS = {'clear':'薄清玻璃', 'gray':'浅灰薄玻璃', 'split':'四格宽窗分跨'}


def source_copy(folder, workspace):
    record = read(folder/'trial.json')
    original = WorkingModel.open(folder, folder/record['source'], source_sha256=record['source_sha256'])
    staged = WorkingModel(workspace, original.model.size, original.context)
    staged.model.blocks, staged.walls = dict(original.model.blocks), set(original.walls)
    staged.open_declared()
    saved = staged.save_draft(name_zh=NAME)
    work = WorkingModel.open(workspace, saved['source'], source_sha256=saved['source_sha256'])
    assert work.model.fingerprint() == original.model.fingerprint()
    return record, work


def panel_options(face):
    for index, opening in enumerate(OPENINGS[face]):
        base = dict(opening=opening, face=face)
        repairs_sill = face=='north' and index==0
        if repairs_sill:
            base['sill_material'] = 'stone_brick_slab[type=double]'
        gray = dict(base, material='light_gray_stained_glass_pane')
        variants = {'clear':base, 'gray':gray}
        if face in ('north','south'):
            variants['split'] = dict(gray, mullions=[2-index])
        if face == 'north':
            variants['gap'] = {key:value for key,value in gray.items() if key!='sill_material'}
        effect = compile_glazing_panel(gray)
        write = [list(opening[0]), list(opening[1])]
        if repairs_sill:
            write[0][1] -= 1
        id = f'{face}_{index+1}'
        node = dict(id=id, box=write, replace=[pos for pos,_ in effect['blocks']],
                    variants=[dict(id=key,glazing_panel=spec) for key,spec in variants.items()])
        yield node, variants, effect['read_box']


def plan_face(face):
    panels = list(panel_options(face))
    nodes = [node for node,_,_ in panels]
    request = dict(nodes=nodes, hosts={}, contacts=[], selection='diverse', allow_material_variants=True,
                   match_variants=[[node['id'] for node in nodes]])
    return panels, request


def candidates_by_option(face, search):
    options = {}
    for candidate in search['candidates']:
        choice, = set(candidate['choices'].values())
        assert len(candidate['glazing_panel_checks'])==2
        options[choice] = candidate
    assert set(options)==({'clear','gray','split'} if face in ('north','south') else {'clear','gray'})
    if face=='north':
        fail, = [issue for issue in search['issues'] if issue['code']=='GLAZING_FRAME_MISSING']
        assert fail['neighbour']==[8,3,5] and fail['variant']=='gap'
    return options


def portfolio(workspace, before):
    configurations = {}
    for face in OPENINGS:
        panels, request = plan_face(face)
        result = search_bound_details(before, dict(request, read_boxes=[r for _,_,r in panels]))
        configurations[face] = candidates_by_option(face, result)
        write_json(workspace/f'{face}-search.json',result)
    views = [view for view in VIEWS if view['id'] != 'counter']
    originals = lighting['capture'](workspace,before.source,'before',views)
    for label,name in LABELS.items():
        patches = [patch for face, options in configurations.items()
                   for patch in options.get(label,options['gray'])['patches']]
        variant = copy(before)
        variant.patch(patches)
        source = workspace/f'candidate-{label}.snbt'
        save_snbt(source, variant.model, variant.walls)
        images = lighting['capture'](workspace,source,label,views)
        for view in views:
            key = view['id']
            lighting['pair'](workspace,f'{label}-{key}.png', [('既有实块玻璃',originals[key]),(name,images[key])])
    return configurations


def prepare_leaf(face, choice):
    panels, request = plan_face(face)
    components = [dict(id=node['id'],position=variants[choice]['opening'][0],intent='薄窗与真实支承窗框')
                  for node,variants,_ in panels]
    checks = [dict(id=node['id'],glazing_panel=variants[choice]) for node,variants,_ in panels]
    writes, reads = [box(*node['box']) for node,_,_ in panels],[box(*r) for _,_,r in panels]
    return dict(id=face,write_boxes=writes,read_boxes=reads,components=components,detail_checks=checks), request


def submit(workspace, trial, leaf, search, choice):
    face = leaf['id']
    lease = trial.claim(face)
    trial.call('heartbeat',ttl_seconds=600,**lease)
    tasks = [dict(id=node['id'],components=[node['id']],write_box=write,read_box=read_box)
             for node,write,read_box in zip(search['nodes'],leaf['write_boxes'],leaf['read_boxes'],strict=True)]
    opened = trial.call('supervision_open',**lease,tasks=tasks)
    actors = {row['participant']:row for row in opened['invitations']}
    task_map = {row['id']:row['id'] for row in tasks}
    report = trial.call('supervision_detail_search',**lease,search=search,task_map=task_map)
    options = candidates_by_option(face,report)
    selected = options[choice]
    checkpoint = trial.selected(lease,actors,selected)
    eye, look = PROJECTIONS[face]
    camera = workspace/f'{face}-camera.json'
    write_json(camera,[dict(id=face,eye=eye,target=look,projection='orthographic',ortho_height=15)])
    manifests = {}
    for stage in ('baseline','candidate'):
        binding = checkpoint[stage]
        manifests[stage] = render_source(workspace,workspace/binding['source'],camera,
                                          workspace/'supervision'/face/stage,size=(384,256),glazing=True)
    diagnostic = compare_detail(workspace,dict(reference=manifests['baseline'],candidate=manifests['candidate'],
                view=face,geometry_surface='glazing',regions=[dict(id=f'window_{i+1}',bounds=opening)
                                                            for i,opening in enumerate(OPENINGS[face])],
                output=f'nbt_models/_workspaces/reference-reviews/{face}-glazing'))
    recorded = trial.call('supervision_evidence',**lease,checkpoint_sha256=checkpoint['sha256'],manifests=manifests,
               diagnostic=dict(report=diagnostic['report'],sha256=diagnostic['report_sha256']))
    review = trial.actor(actors['supervisor'],'supervision_review',checkpoint_sha256=checkpoint['sha256'],
                         evidence_sha256=recorded['sha256'],status='accepted',findings=[],
                         note='按复核配方及同机位玻璃几何检查窗框和玻璃面。')
    context = trial.call('context',**lease)
    pages = [context['page_receipt']] + [trial.call('context',page=i,**lease)['page_receipt']
                                          for i in range(1,context['pages'])]
    result = trial.call('submit',**lease,read_sha256=context['read_sha256'],patches=selected['patches'],
                        components=[dict(id=row['id'],status='complete') for row in tasks],page_receipts=pages,
                        supervision_review_sha256=review['sha256'])
    assert result['detail_checks']==checkpoint['validation']['detail_checks']
    return result,dict(checkpoint=checkpoint['sha256'],review=review['sha256'],diagnostic=diagnostic,
                       candidate_sha256=selected['candidate_sha256'],
                       candidates={key:row['shape_sha256'] for key,row in options.items()})


def verify_native(server, workspace, work, routes):
    import hashlib
    oracle = native['oracle']
    assert hashlib.sha1(server.read_bytes()).hexdigest()==oracle['BUNDLE_SHA1']
    with tempfile.TemporaryDirectory(prefix='reading-glazing-',dir=workspace) as temp:
        staging = Path(temp)
        oracle['unpack_server'](server,staging)
        boxes = native['probe'](work.model,staging)
        request = ''.join(f'{x}\t{y}\t{z}\t{state}\n' for (x,y,z),state in work.model.blocks.items())
        response = oracle['run_java_probe'](request,staging,native['PROBE'],'--pane-updates')
    panes = {p:(v,f) for p,v in work.model.blocks.items()
             for name,f in [effective(v)] if family(name)=='pane'}
    native_replies = {}
    for line in response.splitlines():
        if '\t' in line:
            x,y,z,*flags = line.split('\t')
            native_replies[int(x),int(y),int(z)] = dict(zip(DIRECTIONS,flags,strict=True))
    assert native_replies.keys()==panes.keys()
    for p,(value,flags) in panes.items():
        assert native_replies[p]=={key:flags[key] for key in DIRECTIONS}
        assert native['shape_relation'](value,boxes[p])=='fractional_exact'
    replay = native['NativeBoxes'](boxes)
    assert all(replay.replay(row['path'],PLAYER_WIDTH) is None for row in routes['targets'])
    return dict(stable_panes=len(panes), routes=len(routes['targets']),
                segments=sum(len(row['path'])-1 for row in routes['targets']),world_loaded=False)


def publish(workspace,before,choices,previous,server):
    layouts = {face:prepare_leaf(face,choice) for face,choice in choices.items()}
    trial = Trial(workspace)
    trial.parent_hash = before.source_sha256
    whole = box((0,0,0),tuple(axis-1 for axis in before.model.size))
    trial.call('create',mode='text_only',task='栖雨阅览馆四面薄窗和北窗窗台')
    trial.call('bind_baseline',run_revision=1,source=str(before.source),source_sha256=trial.parent_hash,
               spaces=[dict(id='hall',purpose='阅览馆四面窗与窗台',box=whole)])
    root = trial.claim('root','阅览馆整体负责人')
    trial.call('heartbeat',ttl_seconds=600,**root)
    trial.issue(root,dict(id='fenestration',write_boxes=[whole],read_boxes=[whole]))
    parent = trial.claim('fenestration','窗跨负责人')
    trial.call('heartbeat',ttl_seconds=600,**parent)
    trial.issue(parent,*(leaf for leaf,_ in layouts.values()))
    accepted,traces = [],{}
    for face,(leaf,search) in layouts.items():
        candidate,traces[face] = submit(workspace,trial,leaf,search,choices[face])
        accepted.append(candidate)
    selection = trial.select(*accepted)
    merge = trial.call('plan_merge',**trial.merge_params(root,selection))
    saved = trial.call('save_draft',**trial.merge_params(root,selection),merge_sha256=merge['merge_sha256'],
                       technical_trial='pending_visual_review')
    after = WorkingModel.open(workspace,saved['source'],source_sha256=saved['source_sha256'])
    assert after.validate()['model_sha256']==merge['model_sha256'] and not saved['approval_created']
    assert after.walls==before.walls
    checks = merge['validation']['detail_checks']
    assert len(checks)==8
    expected = {tuple(pos) for leaf,_ in layouts.values() for row in leaf['detail_checks']
                for pos,_ in compile_glazing_panel(row['glazing_panel'])['blocks']}
    actual = {pos for pos in before.model.blocks.keys()|after.model.blocks.keys()
              if before.model.get(pos)!=after.model.get(pos)}
    assert actual==expected and len(actual)==116
    old = read(previous/'route-audit.json')['after']
    assert old['geometry_sha256']==before.model.fingerprint()
    routes = check_routes(after.model,after.context['start'],{row['name']:row['feet'] for row in old['targets']})
    assert routes['passed'] and len(routes['targets'])==14
    assert {row['name']:row['path'] for row in routes['targets']}=={row['name']:row['path'] for row in old['targets']}
    report = verify_native(server,workspace,after,routes)
    for work in (before,after):
        for view in VIEWS[3:]:
            x,y,z = view['eye']
            assert _Space(work.model).standing((x,y-1.62,z))
    images = glazing['finish']['compare'](workspace,before,after,VIEWS)
    write_json(workspace/'trial.json',dict(source=saved['source'],source_sha256=saved['source_sha256'],
               previous_sha256=before.source_sha256, choices=choices, changes=len(actual),
               panels=checks, original=report, supervisor=traces, views=images))
    print(workspace/'trial.json')


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--server-jar',type=Path)
    parser.add_argument('--choose',nargs=4,metavar=('NORTH','SOUTH','WEST','EAST'),
                        choices=tuple(LABELS))
    args = parser.parse_args()
    folder, source = args.output.resolve(), args.source.resolve()
    folder.mkdir(parents=True)
    _, before = source_copy(source,folder)
    if args.choose:
        if 'split' in args.choose[2:]:
            parser.error('Only the four-block north and south windows accept split')
        if args.server_jar is None:
            parser.error('--choose needs --server-jar')
        publish(folder,before,dict(zip(OPENINGS,args.choose,strict=True)),source,args.server_jar.resolve())
    else:
        portfolio(folder,before)
        print(folder)
