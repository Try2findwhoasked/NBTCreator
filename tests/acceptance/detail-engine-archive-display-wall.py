"""Compare and mount two display widths in the complete archive."""

import argparse
from pathlib import Path
import runpy

route_demo = runpy.run_path(str(Path(__file__).with_name('detail-engine-archive-operation-route.py')))
previous = route_demo['previous']
archive,finish,Trial,WorkingModel,box,read,write_json = (
    previous[key] for key in ('archive','finish','Trial','WorkingModel','box','read','write_json'))

from nbt_assembly import Volume
from nbt_building.display_wall import compile_display_wall, verify_display_wall
from nbt_building.operation_route import compile_operation_route, verify_operation_route
from nbt_building.work_surface import compile_work_surface, verify_work_surface
from nbt_collision import check_routes


WEST = dict(id='west',write=[[7,2,7],[7,5,10]],read=[[6,1,6],[13,6,11]],host=[[6,2,7],[6,5,10]],
            direction='west',selected='lit',recipe=dict(start=[7,2,7],end=[7,2,10],face='east',height=4),
            camera=dict(id='west',role='西侧陈列背墙和小灯',eye=[11,6.1,8.5],target=[7.5,3.6,9],
                        projection='orthographic',ortho_height=16),
            station=dict(id='drawer',box=[[7,2,8],[7,2,8]],face='east',feet=[8.5,2,8.5],
                         height=1.62,max_distance=2,target_point=[7.9,2.55,8.5]))
FOYER = dict(id='foyer',write=[[17,2,7],[21,4,7]],read=[[16,1,6],[23,6,13]],host=[[17,2,6],[21,4,6]],
             direction='north',selected='quiet',recipe=dict(start=[17,2,7],end=[21,2,7],face='south',height=3),
             camera=dict(id='foyer',role='入口侧墙低柜的卷柜与凹面',eye=[20.2,6.3,10.1],target=[19,3.2,7.5],
                         projection='orthographic',ortho_height=16),
             station=dict(id='drawer',box=[[18,2,7],[18,2,7]],face='south',feet=[18.5,2,8.5],
                          height=1.62,max_distance=2,target_point=[18.5,2.55,7.9]))
VIEWS = [finish['VIEWS'][0],next(v for v in finish['VIEWS'] if v['id']=='interior'),
         dict(id='arrival',role='从入口走进档案廊',eye=[14.5,3.62,8.5],target=[7.45,3.75,9],fov=69),
         dict(id='entry_display',role='从近处看西侧陈列',eye=[10.5,3.62,8.5],target=[7.45,3.75,9],fov=73),
         dict(id='foyer_display',role='从主廊看入口侧墙低柜',eye=[19.5,3.62,11.5],target=[19,3.15,7.45],fov=77)]


def options(item):
    grouped = dict(dense=['books'],mixed=['display','books'],quiet=['drawers','display'])
    result = {key:dict(item['recipe'],bays=bays) for key,bays in grouped.items()}
    if item['id']=='west':
        result['lit'] = dict(result['mixed'],light_bay=0)
    return result


def run_leaf(trial, workspace, item, package):
    key = item['id']
    component = f'{key}_display'
    lease = trial.claim(key)
    trial.call('heartbeat',ttl_seconds=600,**lease)
    opened = trial.call('supervision_open',**lease,tasks=[dict(id='display',components=[component],
                        write_box=package['write_boxes'][0],read_box=package['read_boxes'][0])])
    actors = {row['participant']:row for row in opened['invitations']}
    recipes = options(item)
    variants = [dict(id=tag,display_wall=spec) for tag,spec in recipes.items()]
    search = dict(nodes=[dict(id='unit',box=item['write'],variants=variants)],hosts=dict(wall=item['host']),
                  contacts=[dict(part='unit',target='wall',face=item['direction'])],
                  use_stops=[dict(item['station'],part='unit',start=item['station']['feet'])])
    results = trial.call('supervision_detail_search',**lease,search=search,task_map=dict(unit='display'))
    by_option = {row['choices']['unit']:row for row in results['candidates']}
    assert by_option.keys()==recipes.keys(),results['issues']
    choice = by_option[item['selected']]
    proof, = choice['display_wall_checks']
    assert bool(proof['supported_lights'])==(key=='west')
    assert bool(proof['exposed_half_cells'])==(key=='foyer')
    checked = trial.selected(lease,actors,choice)
    measured, = checked['validation']['detail_checks']
    assert measured['use_stops'][0]['hit_face']==item['recipe']['face']
    receipt,evidence = previous['accept_worktop'](trial,workspace,item,lease,actors,choice,checked,
                            review_note='核对柜体、实体墙背、凹面、读者站位和同机位细部。',
                            component_id=component)
    return receipt,dict(measured=measured,options={name:row['display_wall_checks'][0] for name,row in by_option.items()},
                        **evidence)


def verify_preserved(baseline, after):
    loop = compile_operation_route(route_demo['FLOW'],after.model.size)
    before, issue = verify_operation_route(baseline.model,loop)
    assert issue is None
    current, issue = verify_operation_route(after.model,loop)
    assert issue is None and current==before
    surface = compile_work_surface(route_demo['COUNTER']['check'],after.model.size)
    before, issue = verify_work_surface(baseline.model,surface)
    assert issue is None
    current, issue = verify_work_surface(after.model,surface)
    assert issue is None and current==before
    probes = {v['id']:[v['eye'][0],v['eye'][1]-1.62,v['eye'][2]] for v in VIEWS[2:]}
    paths = check_routes(after.model,after.context['start'],probes)
    assert paths['passed']
    return dict(operation_length=12,worktop=current['size'],views=probes)


def verify_negative(baseline, after):
    effect = compile_display_wall(options(WEST)['lit'])
    damaged = Volume(after.model.size)
    damaged.blocks = dict(after.model.blocks)
    plinth = effect['lights'][0]['footing']
    damaged.put(plinth,'spruce_slab[type=bottom]')
    _, lack = verify_display_wall(baseline.model,damaged,effect)
    assert lack['code']=='DISPLAY_LAMP_UNBACKED'
    damaged.blocks = dict(after.model.blocks)
    backing = effect['backing'][0]
    damaged.put(backing,'glass')
    _, changed = verify_display_wall(baseline.model,damaged,effect)
    assert changed['code']=='DISPLAY_BACKING_CHANGED'
    damaged.blocks = dict(after.model.blocks)
    damaged.put(effect['lights'][0]['position'],'lantern[hanging=true]')
    _, suspended = verify_display_wall(baseline.model,damaged,effect)
    assert suspended['code']=='DISPLAY_LAMP_UNBACKED'
    return [lack,changed,suspended]


def run(source, workspace):
    _, baseline = archive['clone'](source,workspace)
    trial = Trial(workspace)
    trial.parent_hash = baseline.source_sha256
    trial.call('create',mode='text_only',task='折岸入廊的分层档案陈列')
    whole = box([0,0,0],[n-1 for n in baseline.model.size])
    trial.call('bind_baseline',run_revision=1,source=str(baseline.source),source_sha256=trial.parent_hash,
               spaces=[dict(id='archive',purpose='进入档案廊的陈列',box=whole)])
    lead = trial.claim('root','整体负责人')
    trial.call('heartbeat',ttl_seconds=600,**lead)
    trial.issue(lead,dict(id='interior',write_boxes=[whole],read_boxes=[whole]))
    designer = trial.claim('interior','室内负责人')
    items = WEST,FOYER
    specs = [dict(id=item['id'],write_boxes=[box(*item['write'])],read_boxes=[box(*item['read'])],
                  expected_views=[item['id']],components=[dict(id=f"{item['id']}_display",position=item['write'][0],
                                                               intent='有原墙背板的档案陈列')],
                  detail_checks=[dict(id='display',display_wall=options(item)[item['selected']],
                                      use_stops=[item['station']])]) for item in items]
    trial.issue(designer,*specs)
    results = [run_leaf(trial,workspace,item,spec) for item,spec in zip(items,specs)]
    selected = trial.select(*(receipt for receipt,_ in results))
    merged = trial.call('plan_merge',**trial.merge_params(lead,selected))
    assert len(merged['validation']['detail_access']['stops'])==2
    saved = trial.call('save_draft',**trial.merge_params(lead,selected),merge_sha256=merged['merge_sha256'],
                       technical_trial='pending_visual_review')
    after = WorkingModel.open(workspace,saved['source'],source_sha256=saved['source_sha256'])
    assert after.validate()['model_sha256']==merged['model_sha256'] and after.walls==baseline.walls
    proof = verify_preserved(baseline,after)
    rejected = verify_negative(baseline,after)
    comparisons = finish['compare'](workspace,baseline,after,VIEWS)
    report = workspace/'trial.json'
    write_json(report,dict(source=saved['source'],source_sha256=saved['source_sha256'],
                           baseline_sha256=baseline.source_sha256,preserved=proof,rejected=rejected,
                           checks={item['id']:detail for item,(_,detail) in zip(items,results)},
                           measurements=merged['validation'],comparisons=comparisons))
    print(report)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True)
    run(args.source.resolve(),args.output.resolve())
