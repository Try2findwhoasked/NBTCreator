"""Compose flush floor inlays for recorded operating positions in the reading hall."""
import argparse
from pathlib import Path
import runpy


hall = runpy.run_path(str(Path(__file__).with_name('detail-engine-reading-hall-ceiling.py')))
Trial, WorkingModel, box, read, write_json = (hall[key] for key in (
    'Trial','WorkingModel','box','read','write_json'))
from nbt_building.floor_inlay import compile_floor_inlay
from nbt_collision import _Space, check_routes
from nbt_composition.working_model import value_at
from nbt_review.detail_diagnostics import compare_detail
from detail_fixture import render_source


NAME = '栖雨阅览馆'
LABELS = dict(muted='中灰主道',dark='深灰主道')
VIEWS = [
    dict(id='approach',role='从主通道看地面分流',eye=[16.5,3.62,9.5],target=[16.5,2.4,15],fov=78),
    dict(id='entrance',role='入口看地面引导',eye=[16.5,3.62,5.5],target=[16.5,2.3,14],fov=77),
    dict(id='counter',role='借还台及等候带',eye=[18.5,3.62,11.5],target=[24,2.3,13.5],fov=77),
    dict(id='reading',role='两组窗边桌席',eye=[16.5,3.62,16.5],target=[11.3,2.3,15.0],fov=83),
    dict(id='whole_floor',role='整栋齐平铺地剖视',eye=[54,39,-25],target=[17,2.5,14],fov=34,
         cuts=[dict(axis='y',position=7,removed_side='above')]),
]
WRITE = box((10,1,8),(27,1,20))
READ = box((9,1,7),(28,3,21))


def plan():
    spine = dict(y=1,ribbon=dict(points=[[16,9],[16,19],[16,12],[19,12]],width=3))
    reading = dict(y=1,rectangle=[[10,10],[14,20]])
    service = dict(y=1,rectangle=[[21,12],[27,18]])
    palettes = {
        'axis': dict(muted=dict(field='stone_bricks',edge='tuff',corner='chiseled_stone_bricks'),
                     dark=dict(field='polished_deepslate',edge='tuff',corner='chiseled_stone_bricks')),
        'reading': dict.fromkeys(LABELS,dict(field='cyan_terracotta',edge='dark_oak_planks',corner='polished_andesite')),
        'service': dict.fromkeys(LABELS,dict(field='stripped_spruce_log[axis=z]',edge='oak_planks',corner='polished_andesite')),
    }
    nodes = []
    for key,form in (('axis',spine),('reading',reading),('service',service)):
        forms = [dict(id=choice,floor_inlay=dict(form,materials=palette)) for choice,palette in palettes[key].items()]
        compiled = compile_floor_inlay(forms[0]['floor_inlay'])
        nodes.append(dict(id=key,box=compiled['read_box'],variants=forms,replace=[p for p,_ in compiled['blocks']]))
    return dict(nodes=nodes,allow_material_variants=True,match_variants=[[row['id'] for row in nodes]],
                hosts=dict(threshold=[[15,1,7],[17,1,7]],left=[[9,1,15],[9,1,18]],right=[[28,1,14],[28,1,15]]),
                contacts=[dict(part=key,target=host,face=face) for key,host,face in
                          (('axis','threshold','north'),('reading','left','west'),('service','right','east'))])


def package(checks=None):
    spec = dict(id='approach',write_boxes=[WRITE],read_boxes=[READ],expected_views=['approach'],
                components=[dict(id='floor_design',intent='用齐平嵌地表达入口、桌席和借还',position=[16,1,8])])
    return dict(spec,detail_checks=checks) if checks else spec


def find_layout(workspace, before, design):
    trial = Trial(workspace)
    trial.parent_hash = before.source_sha256
    whole = box((0,0,0),tuple(n-1 for n in before.model.size))
    trial.call('create',mode='text_only',task='栖雨阅览馆齐平铺地材质对照')
    trial.call('bind_baseline',run_revision=1,source=str(before.source),source_sha256=trial.parent_hash,
               spaces=[dict(id='hall',purpose='入口、借还及阅览',box=whole)])
    root = trial.claim('root','整体负责人')
    trial.call('heartbeat',ttl_seconds=600,**root)
    trial.issue(root,dict(id='floor',write_boxes=[whole],read_boxes=[whole]))
    parent = trial.claim('floor','铺地负责人')
    trial.call('heartbeat',ttl_seconds=600,**parent)
    trial.issue(parent,package())
    lease = trial.claim('approach')
    trial.call('supervision_open',**lease,tasks=[dict(id='approach',components=['floor_design'],
                            write_box=WRITE,read_box=READ)])
    report = trial.call('supervision_detail_search',**lease,search=design,
                        task_map={node['id']:'approach' for node in design['nodes']})
    assert report['status']=='candidates_ready',report['issues']
    assert len(report['candidates'])==2
    assert len({row['shape_sha256'] for row in report['candidates']})==1
    return trial,root,parent,report


def inspect_floor_surface(workspace,before,after,checks):
    camera = workspace/'floor-capture.json'
    write_json(camera,[dict(id='plane',role='铺地颜色和深度复验',eye=[17,32,14],target=[17,1,14],up=[0,0,-1],
         projection='orthographic',ortho_height=29,cuts=[dict(axis='y',position=2,removed_side='above')])])
    captures = [render_source(workspace,work.source,camera,workspace/f'floor-capture-{stage}',size=(512,384))
                for stage,work in (('before',before),('after',after))]
    regions = [dict(id=check['id'],bounds=compile_floor_inlay(check['floor_inlay'])['read_box']) for check in checks]
    report = compare_detail(workspace,dict(reference=captures[0],candidate=captures[1],view='plane',regions=regions,
                                           output='nbt_models/_workspaces/reference-reviews/flush-floor'))
    for region in report['regions']:
        assert region['relief']['status']=='matched',region['relief']
        assert all(band['delta_blocks']==0 for band in region['relief']['bands']),region['relief']
    return dict(report=report['report'],report_sha256=report['report_sha256'],regions=report['regions'])


def run(source_workspace, workspace, choice):
    workspace.mkdir(parents=True)
    source_record = read(source_workspace/'trial.json')
    source = WorkingModel.open(source_workspace,source_workspace/source_record['source'],
                               source_sha256=source_record['source_sha256'])
    base = WorkingModel(workspace,source.model.size,source.context)
    base.model.blocks,base.walls = dict(source.model.blocks),set(source.walls)
    base.open_declared()
    saved_base = base.save_draft(name_zh=NAME)
    before = WorkingModel.open(workspace,saved_base['source'],source_sha256=saved_base['source_sha256'])
    assert before.validate()['model_sha256']==source.validate()['model_sha256']
    prior_routes = read(source_workspace/'route-audit.json')['after']
    assert prior_routes['geometry_sha256']==before.model.fingerprint()
    targets = {row['name']:row['feet'] for row in prior_routes['targets']}
    request = plan()
    trial,root,parent,report = find_layout(workspace,before,request)
    options = hall['review_options'](workspace,before,report['candidates'],view=VIEWS[0],node='axis',labels=LABELS)
    selected = next(row for row in report['candidates'] if row['choices']['axis']==choice)
    checks = [dict(id=node['id'],floor_inlay=next(item['floor_inlay'] for item in node['variants']
                     if item['id']==choice)) for node in request['nodes']]
    leaf = package(checks)
    parent_scope = dict(parent,parent_id=parent['package_id'])
    del parent_scope['package_id']
    trial.call('reissue',**parent_scope,run_revision=trial.call('inspect')['revision'],target_id='approach',
               target_revision=1,package=leaf)
    submitted,trace = hall['ceiling']['submit'](workspace,trial,leaf,selected['patches'],camera_view=VIEWS[0],revision=2)
    candidates = trial.select(submitted)
    merge = trial.call('plan_merge',**trial.merge_params(root,candidates))
    assert merge['model_sha256']==selected['validation']['model_sha256']
    saved = trial.call('save_draft',**trial.merge_params(root,candidates),merge_sha256=merge['merge_sha256'],
                       technical_trial='pending_visual_review')
    assert not saved['approval_created']
    after = WorkingModel.open(workspace,saved['source'],source_sha256=saved['source_sha256'])
    assert after.validate()['model_sha256']==merge['model_sha256']
    route_after = check_routes(after.model,after.context['start'],targets)
    assert route_after['passed'] and len(route_after['targets'])==14
    assert {row['name']:row['path'] for row in route_after['targets']}=={
        row['name']:row['path'] for row in prior_routes['targets']}
    changes = {tuple(row['pos']) for row in selected['patches']}
    assert all(p[1]==1 for p in changes)
    assert all(value_at(before.model,before.walls,p)==value_at(after.model,after.walls,p)
               for p in (before.model.blocks.keys()|after.model.blocks.keys()) - changes)
    for stage in (before,after):
        space = _Space(stage.model)
        for view in VIEWS[:-1]:
            x,y,z = view['eye']
            assert space.standing((x,y-1.62,z)),view['id']
    write_json(workspace/'route-audit.json',dict(before=prior_routes,after=route_after))
    views = hall['ceiling']['finish']['compare'](workspace,before,after,VIEWS)
    surface = inspect_floor_surface(workspace,before,after,checks)
    write_json(workspace/'trial.json',dict(source=saved['source'],source_sha256=saved['source_sha256'],choice=choice,
               original_sha256=source_record['source_sha256'],patches=len(changes),
               checked_floor=merge['validation']['detail_checks'],options=options,technical_review=trace,
               routes_matched=len(targets),views=views,surface=surface))
    print(workspace/'trial.json')


if __name__=='__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--source',type=Path,required=True)
    cli.add_argument('--output',type=Path,required=True)
    cli.add_argument('--choose',choices=tuple(LABELS),default='dark')
    args = cli.parse_args()
    run(args.source.resolve(),args.output.resolve(),args.choose)
