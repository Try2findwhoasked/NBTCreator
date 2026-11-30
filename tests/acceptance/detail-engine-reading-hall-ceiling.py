"""Search and install a second hall's ceiling bay through the authoring protocol."""
import argparse
from copy import copy
from pathlib import Path
import runpy

from PIL import Image, ImageDraw, ImageFont


ceiling = runpy.run_path(str(Path(__file__).with_name('detail-engine-archive-ceiling.py')))
Trial, WorkingModel, box, read, render, sha, write_json = (ceiling[key] for key in (
    'Trial','WorkingModel','box','read','render','sha','write_json'))
from nbt_collision import _Space, check_routes
from nbt_composition.working_model import value_at
from nbt_snbt import save_snbt


NAME = '栖雨阅览馆'
VIEWS = [
    dict(id='interior',role='主通道看后部顶构',eye=[16.5,3.62,9.5],target=[16.5,6.2,19],fov=75),
    dict(id='entrance',role='入口至阅览馆后跨',eye=[16.5,3.62,2.5],target=[16.5,5.45,18],fov=83),
    dict(id='junction',role='室内梁端与侧墙',eye=[24.5,3.62,14.5],target=[27.5,8.4,17],fov=74),
    dict(id='whole',role='整栋屋盖剖视',eye=[54,43,-25],target=[17,4,14],fov=33,
         cuts=[dict(axis='y',position=11,removed_side='above')]),
]
WRITE = box((5,9,13),(28,10,21))
READ = box((4,8,11),(29,11,23))
LABELS = {'light':'半高主梁', 'deep':'实木主梁与墙托'}


def design():
    main = dict(start=[5,10,17],end=[28,10,17])
    options = dict(light=dict(main,beam='dark_oak_slab[type=top]'),deep=dict(main,corbel='spruce_stairs'),
                   missed=dict(main,start=[6,10,17]))
    nodes = [dict(id='main',box=[[5,9,17],[28,10,17]],variants=[
        dict(id=key,ceiling_frame=info) for key,info in options.items()])]
    hosts = dict(east=[[29,9,17],[29,10,17]])
    contacts = [dict(part='main',target='east',face='east')]
    for x in (10,23):
        for a,b,anchor,face in ((13,16,12,'north'),(18,21,22,'south')):
            key = f'rib_{x}_{a}'
            form = dict(start=[x,10,a],end=[x,10,b],beam='spruce_slab[type=top]')
            nodes.append(dict(id=key,box=[form['start'],form['end']],variants=[
                dict(id=option,ceiling_frame=form) for option in options]))
            host = f'old_{x}_{anchor}'
            hosts[host] = [[x,10,anchor]]*2
            contacts.append(dict(part=key,target=host,face=face))
    return dict(nodes=nodes,hosts=hosts,contacts=contacts,
                match_variants=[[node['id'] for node in nodes]])


def package(checks=None):
    spec = dict(id='interior',write_boxes=[WRITE],read_boxes=[READ],expected_views=['interior'],
                components=[dict(id='interior_frame',intent='安装后跨梁与次梁',position=[17,10,17])])
    return dict(spec,detail_checks=checks) if checks else spec


def search(workspace, working, request):
    whole = box((0,0,0),tuple(n-1 for n in working.model.size))
    trial = Trial(workspace)
    trial.parent_hash = working.source_sha256
    trial.call('create',mode='text_only',task='栖雨阅览馆后跨梁架方案对照')
    trial.call('bind_baseline',run_revision=1,source=str(working.source),source_sha256=trial.parent_hash,
               spaces=[dict(id='hall',purpose='走廊与阅览后跨',box=whole)])
    root = trial.claim('root','整体负责人')
    trial.call('heartbeat',ttl_seconds=600,**root)
    trial.issue(root,dict(id='ceiling',write_boxes=[whole],read_boxes=[whole]))
    parent = trial.claim('ceiling','顶构负责人')
    trial.call('heartbeat',ttl_seconds=600,**parent)
    trial.issue(parent,package())
    lease = trial.claim('interior')
    trial.call('supervision_open',**lease,tasks=[dict(id='interior',components=['interior_frame'],
                            write_box=WRITE,read_box=READ)])
    report = trial.call('supervision_detail_search',**lease,search=request,
                        task_map={node['id']:'interior' for node in request['nodes']})
    assert report['status']=='candidates_ready',report['issues']
    assert {item['choices']['main'] for item in report['candidates']}==LABELS.keys()
    issue = next(row for row in report['issues'] if row['code']=='CEILING_SOCKET_UNBACKED')
    assert issue['variant']=='missed' and issue['socket']==[5,10,17]
    return trial,root,parent,report


def review_options(workspace, working, candidates, *, view=None, node='main', labels=None):
    camera = workspace/'choice-camera.json'
    view = view or VIEWS[0]
    labels = labels or LABELS
    write_json(camera,[view])
    manifests, sheet, camera_binding = {}, None, None
    font = ImageFont.truetype('C:/Windows/Fonts/msyh.ttc',26)
    for index,row in enumerate(sorted(candidates,key=lambda row: len(row['patches']))):
        key = row['choices'][node]
        trial = copy(working)
        assert trial.patch(row['patches'])['model_sha256']==row['validation']['model_sha256']
        folder = workspace/'options'/key
        folder.mkdir(parents=True)
        source = folder/'model.snbt'
        save_snbt(source,trial.model,trial.walls)
        render(workspace,source,folder/'image',camera)
        image = folder/'image'/f"{view['id']}.png"
        meta = read(image.with_suffix('.json'))
        assert meta['source_sha256']==sha(source) and meta['image_sha256']==sha(image)
        if sheet is None:
            width,height = meta['width'],meta['height']
            camera_binding = meta['camera']
            sheet = Image.new('RGB',(2*width+8,height+50),'#edf1f3')
            draw = ImageDraw.Draw(sheet)
        assert meta['camera']==camera_binding and (meta['width'],meta['height'])==(width,height)
        x = index*(width+8)
        draw.text((x+20,7),labels[key],font=font,fill='#253039')
        with Image.open(image) as frame:
            sheet.paste(frame,(x,50))
        manifests[key] = dict(source_sha256=sha(source),image_sha256=sha(image))
    target = workspace/'compare-options.png'
    sheet.save(target)
    return dict(candidates=manifests,camera=camera_binding,comparison_sha256=sha(target))


def operating_targets(working, receipts):
    targets = dict(working.context['targets'])
    for path in receipts:
        for item in read(path)['use_stops']:
            key = item['part']+'/'+item['id']
            assert key not in targets
            targets[key] = item['feet']
    assert len(targets)==14
    return targets


def transverse_beams(model):
    beam_materials = {'minecraft:stripped_dark_oak_log','minecraft:dark_oak_slab'}
    return [z for z in range(6,23) if all(model.get((x,10,z)).partition('[')[0] in beam_materials
                                        for x in range(5,29))]


def run(original, source_workspace, workspace, choice, activity_receipts):
    workspace.mkdir(parents=True)
    source_record = read(original)
    source = WorkingModel.open(source_workspace,source_record['after'],source_sha256=source_record['after_sha256'])
    copy_base = WorkingModel(workspace,source.model.size,source.context)
    copy_base.model.blocks,copy_base.walls = dict(source.model.blocks),set(source.walls)
    copy_base.open_declared()
    saved_base = copy_base.save_draft(name_zh=NAME)
    before = WorkingModel.open(workspace,saved_base['source'],source_sha256=saved_base['source_sha256'])
    assert before.validate()['model_sha256']==source.validate()['model_sha256']
    targets = operating_targets(before,activity_receipts)
    route_before = check_routes(before.model,before.context['start'],targets)
    assert route_before['passed'],[row['name'] for row in route_before['targets'] if not row['reachable']]
    request = design()
    trial,root,parent,report = search(workspace,before,request)
    pictures = review_options(workspace,before,report['candidates'])
    chosen = next(row for row in report['candidates'] if row['choices']['main']==choice)
    checks = [dict(id=node['id'],ceiling_frame=next(item['ceiling_frame'] for item in node['variants']
                    if item['id']==chosen['choices'][node['id']])) for node in request['nodes']]
    issued = package(checks)
    parent_scope = dict(parent,parent_id=parent['package_id'])
    del parent_scope['package_id']
    trial.call('reissue',**parent_scope,run_revision=trial.call('inspect')['revision'],target_id='interior',
               target_revision=1,package=issued)
    receipt,trace = ceiling['submit'](workspace,trial,issued,chosen['patches'],camera_view=VIEWS[0],revision=2)
    selected = trial.select(receipt)
    merge = trial.call('plan_merge',**trial.merge_params(root,selected))
    assert merge['model_sha256']==chosen['validation']['model_sha256']
    saved = trial.call('save_draft',**trial.merge_params(root,selected),merge_sha256=merge['merge_sha256'],
                       technical_trial='pending_visual_review')
    assert not saved['approval_created']
    after = WorkingModel.open(workspace,saved['source'],source_sha256=saved['source_sha256'])
    assert after.validate()['model_sha256']==merge['model_sha256']
    for stage in (before,after):
        space = _Space(stage.model)
        for view in VIEWS[:-1]:
            x,y,z = view['eye']
            assert space.standing((x,y-1.62,z)),view['id']
    route_after = check_routes(after.model,after.context['start'],targets)
    assert route_after['passed'],[row['name'] for row in route_after['targets'] if not row['reachable']]
    written = {tuple(row['pos']) for row in chosen['patches']}
    assert all(value_at(before.model,before.walls,p)==value_at(after.model,after.walls,p)
               for p in (before.model.blocks.keys()|after.model.blocks.keys()) - written)
    stations = dict(before=transverse_beams(before.model),after=transverse_beams(after.model))
    assert stations==dict(before=[6,12,22],after=[6,12,17,22])
    spacing = {key:[b-a for a,b in zip(row,row[1:])] for key,row in stations.items()}
    views = ceiling['finish']['compare'](workspace,before,after,VIEWS)
    write_json(workspace/'route-audit.json',dict(before=route_before,after=route_after))
    write_json(workspace/'trial.json',dict(source=saved['source'],source_sha256=saved['source_sha256'],
               original_sha256=source_record['after_sha256'],choice=choice,beam_stations=stations,
               beam_spacing=spacing,routes=list(targets),search=report,technical_review=trace,
               checks=merge['validation']['detail_checks'],options=pictures,views=views))
    print(workspace/'trial.json')


if __name__=='__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--source',type=Path,required=True)
    cli.add_argument('--source-workspace',type=Path,required=True)
    cli.add_argument('--output',type=Path,required=True)
    cli.add_argument('--activity-receipts',type=Path,nargs='+',required=True)
    cli.add_argument('--choose',choices=tuple(LABELS),default='light')
    args = cli.parse_args()
    run(args.source.resolve(),args.source_workspace.resolve(),args.output.resolve(),args.choose,args.activity_receipts)
