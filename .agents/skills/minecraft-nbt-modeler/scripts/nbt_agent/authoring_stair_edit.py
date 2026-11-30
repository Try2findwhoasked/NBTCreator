"""Complete explicit dry stair edits with their dependent local state changes."""
from collections import ChainMap, Counter
from copy import copy
from itertools import product
from math import prod

from nbt_agent import protocol
from nbt_agent.authoring_detail_candidates import validate_detail_edits
from nbt_agent.authoring_fixture_repair import MAX_SITES, _close_stair_neighbours, _site_scope
from nbt_agent.authoring_tasks import boxes
from nbt_building.detail_bearing import BearingBaseline, audit_bearing
from nbt_building.detail_effect import verify_fixture_edits
from nbt_building.detail_selection import interleave
from nbt_building.detail_tradeoffs import compile_tradeoffs, pareto_cohort
from nbt_building.stair_states import (
    CARDINAL, UNREAD_STAIR_SIDE, audit_stair_updates, neighbours, stair_direction, stair_shape_from_sides,
)
from nbt_composition.change_policy import ChangePolicyError
from nbt_composition.object_scene import inside
from nbt_composition.working_model import ModelConflict, point, value_at
from nbt_model import AIR_NAMES
from nbt_registry import effective, normalize


def _stair_or_air(value):
    if not isinstance(value,list) or len(value)!=2 or not isinstance(value[0],str) or type(value[1]) is not bool:
        raise ValueError('Stair edit states need a block string and wall-layer boolean')
    block, wall = normalize(value[0]),value[1]
    if block in AIR_NAMES:
        if wall:
            raise ValueError('Air cannot belong to the wall layer')
        return [block,False]
    if stair_direction(block) is None or effective(block)[1]['waterlogged']=='true':
        raise ValueError('Stair edit seeds must be dry stairs or air')
    return [block,wall]


def _with_shape(value, shape):
    name,props = effective(value)
    if props['shape']==shape:
        return value
    explicit = dict(pair.split('=',1) for pair in value.partition('[')[2].rstrip(']').split(',') if pair)
    return normalize(dict(Name=name,Properties=dict(explicit,shape=shape)))


def _close_shapes(model, edits, readable, writable):
    """Resolve seed stairs before replaying direction changes on adjacent stairs."""
    overlay = copy(model)
    overlay.blocks = ChainMap(edits,model.blocks)
    for pos, value in list(edits.items()):
        direction = stair_direction(value)
        if direction is None:
            continue
        around = neighbours(pos)

        def read_side(side):
            other = around[side]
            return stair_direction(overlay.get(other)) if readable(other) else UNREAD_STAIR_SIDE

        shape = stair_shape_from_sides(direction,read_side)
        if shape is None:
            return {},dict(code='STAIR_EDIT_OUTSIDE_READ',position=list(pos))
        edits[pos] = _with_shape(value,shape)

    induced = {}
    for _ in range(MAX_SITES+1):
        _,drift = audit_stair_updates(model,overlay,dict.fromkeys(edits,'stair_edit'),visible=readable)
        if not drift:
            return induced,None
        if drift['outside_read_scope']:
            return {},dict(code='STAIR_EDIT_OUTSIDE_READ',outside_read_scope=True)
        if len(edits.keys()|{tuple(row['position']) for row in drift['findings']})>MAX_SITES:
            break
        for row in drift['findings']:
            pos = tuple(row['position'])
            violation = writable(pos)
            if violation:
                return {},dict(code=violation,position=list(pos),kind='stair',induced=True)
            value = overlay.get(pos)
            if effective(value)[1]['waterlogged']=='true':
                return {},dict(code='STAIR_EDIT_UNVERIFIED',position=list(pos),kind='stair')
            edits[pos] = _with_shape(value,row['resolved_shape'])
            induced[pos] = dict(kind='stair',properties=['shape'],
                values={'shape':dict(before=row['saved_shape'],after=row['resolved_shape'])},
                induced_by=[source['position'] for source in row['neighbouring_writes']])
    return {},dict(code='STAIR_EDIT_NEIGHBOUR_LIMIT',maximum_positions=MAX_SITES)


def _search_scope(working,package,team,request,name,spec):
    task_map = request['task_map']
    if not isinstance(task_map,dict) or set(task_map)!={name} or len(team['tasks'])!=1:
        raise ValueError('Stair search requires one active task mapped from '+name)
    key = task_map[name]
    task = team['tasks'].get(key) if isinstance(key,str) else None
    if task is None:
        raise ValueError('Stair edit task is missing')
    bound, = boxes([spec['bounds']],[task['read_box']])
    boxes([bound],package['read_boxes'])
    if type(spec['max_writes']) is not int or not 1<=spec['max_writes']<=min(32,working.limits['max_written_positions']):
        raise ValueError('Stair search exceeds its write limit')
    model = working.model

    def readable(pos):
        return (not model.in_bounds(pos) or (inside(pos,task['read_box'])
                and any(inside(pos,area) for area in package['read_boxes'])))

    def writable(pos):
        if not model.in_bounds(pos) or not inside(pos,bound):
            return 'FIXTURE_REPAIR_NEIGHBOUR_OUTSIDE_BOUNDS'
        return _site_scope(pos,task,package['protected_boxes'])

    result = dict(package_id=package['id'],package_revision=package['revision'],task_revisions={key:task['revision']},
                  proposal_created=False,approval_created=False,attempted=0,candidates=[],issues=[])
    return key,bound,readable,writable,result


def _plan_edit(working,seeds,wall_flags,readable,writable,limit):
    model = working.model
    edits = dict(seeds)
    shapes,issue = _close_shapes(model,edits,readable,writable)
    if issue is None:
        connectors,issue = _close_stair_neighbours(model,edits,readable,writable)
    if issue:
        incomplete = issue['code'] in ('STAIR_EDIT_OUTSIDE_READ','STAIR_EDIT_UNVERIFIED','STAIR_EDIT_NEIGHBOUR_LIMIT',
            'FIXTURE_REPAIR_NEIGHBOUR_OUTSIDE_READ','FIXTURE_REPAIR_NEIGHBOUR_UNVERIFIED','FIXTURE_REPAIR_NEIGHBOUR_LIMIT')
        return None,'evidence_incomplete' if incomplete else 'infeasible',issue
    edits = {pos:value for pos,value in edits.items() if effective(value)!=effective(model.get(pos))
             or wall_flags.get(pos,pos in working.walls)!=(pos in working.walls)}
    if not edits:
        return None,'no_change_needed',None
    if len(edits)>limit:
        return None,'budget_exhausted',dict(code='FIXTURE_REPAIR_WRITE_BUDGET',minimum_writes=len(edits),
                                            induced_positions=[list(pos) for pos in sorted(edits.keys()-seeds.keys())])

    def target(pos):
        return edits[pos] if pos in edits else model.get(pos)

    effect = verify_fixture_edits(model,target,edits,readable=readable)
    if effect['status']=='unverified_geometry':
        return None,'evidence_incomplete',dict(code='FIXTURE_REPAIR_GEOMETRY_UNVERIFIED',geometry_effect=effect)
    return dict(edits=edits,wall_flags=wall_flags,requested=sorted(seeds),
                dependencies=shapes|connectors,effect=effect),'planned',None


def _verify_edit(working,package,key,plan,identity):
    edits = plan['edits']
    try:
        candidate = validate_detail_edits(working,package,key,edits,wall_flags=plan['wall_flags'])
    except (protocol.ProtocolError,ModelConflict,ChangePolicyError,ValueError) as error:
        code = error.kind if isinstance(error,ChangePolicyError) else getattr(error,'code','STAIR_EDIT_VALIDATION_FAILED')
        issue = dict(code=code)
        if isinstance(error,protocol.ProtocolError):
            issue.update({field:error.details[field] for field in ('check','kind') if field in error.details})
            if 'code' in error.details:
                issue['check_code'] = error.details['code']
        return None,issue
    effect = plan['effect']
    dependencies = plan['dependencies']
    identity = [*identity,candidate['patches'],candidate['model_sha256'],effect]
    return dict(**candidate,task_patches={key:candidate['patches']},geometry_effect=effect,
        requested_positions=[list(pos) for pos in plan['requested']],
        induced_changes=[dict(position=list(pos),**dependencies[pos]) for pos in sorted(dependencies.keys()&edits.keys())],
        candidate_sha256=protocol.fingerprint('stair_edit_candidate',identity)),None


def search_stair_edit(working,package,team,request):
    search = request['search']
    spec = search['stair_edit']
    if (set(search)!={'stair_edit'} or not isinstance(spec,dict) or set(spec)!={'bounds','max_writes','edits'}
            or 'feedback' in request or 'limits' in request):
        raise ValueError('Stair edit needs bounds, explicit edits and a write budget')
    key,_,readable,writable,result = _search_scope(working,package,team,request,'stair_edit',spec)
    entries = spec['edits']
    if not isinstance(entries,list) or not 1<=len(entries)<=min(32,working.limits['max_written_positions']):
        raise ValueError('Stair edit exceeds its write limit')
    model = working.model

    def finish(status,issue=None):
        working._unchanged()
        result['status'] = status
        if issue:
            result['issues'].append(issue)
        return result

    seeds,wall_flags = {},{}
    for row in entries:
        if not isinstance(row,dict) or set(row)!={'pos','before','after'}:
            raise ValueError('Each stair edit needs pos, before and after')
        pos = point(row['pos'])
        prior,next_value = _stair_or_air(row['before']),_stair_or_air(row['after'])
        if pos in seeds or prior==next_value or all(value[0] in AIR_NAMES for value in (prior,next_value)):
            raise ValueError('Stair edits must be unique changes at distinct positions')
        violation = writable(pos)
        if violation:
            return finish('infeasible',dict(code=violation,position=list(pos)))
        if prior!=value_at(model,working.walls,pos):
            return finish('infeasible',dict(code='PATCH_BASE_MISMATCH',position=list(pos)))
        seeds[pos],wall_flags[pos] = next_value

    plan,status,issue = _plan_edit(working,seeds,wall_flags,readable,writable,spec['max_writes'])
    if plan is None:
        return finish(status,issue)
    result['attempted'] = 1
    identity = [package['source_binding'],package['id'],package['revision'],team['fence'],result['task_revisions'],spec]
    candidate,issue = _verify_edit(working,package,key,plan,identity)
    if issue:
        return finish('infeasible',issue)
    result['candidates'].append(candidate)
    return finish('candidates_ready')


def _profiles(spec,name,allowed,original):
    values = spec.get(name,[original])
    if (not isinstance(values,list) or not values or any(not isinstance(v,str) or v not in allowed for v in values)
            or len(set(values))!=len(values)):
        raise ValueError('Stair relocation '+name+' must list unique supported values')
    return sorted(values,key=lambda value:(value!=original,value))


def search_stair_relocation(working,package,team,request):
    search = request['search']
    spec = search['stair_relocation']
    required = {'bounds','landing','source','max_writes'}
    if (set(search)!={'stair_relocation'} or not isinstance(spec,dict)
            or not required<=spec.keys()<=required|{'facings','halves','max_plans','max_trials'}
            or 'feedback' in request or 'limits' in request):
        raise ValueError('Stair relocation requires a source stair, landing region and write budget')
    key,bound,readable,writable,result = _search_scope(working,package,team,request,'stair_relocation',spec)
    landing, = boxes([spec['landing']],[bound])
    sizes = [hi-lo+1 for lo,hi in zip(landing['lo'],landing['hi'],strict=True)]
    if prod(sizes)>4096:
        raise ValueError('Stair relocation landing region exceeds 4096 cells')
    max_plans,max_trials = spec.get('max_plans',128),spec.get('max_trials',32)
    if type(max_plans) is not int or not 1<=max_plans<=256 or type(max_trials) is not int or not 1<=max_trials<=128:
        raise ValueError('Stair relocation exceeds its planning or validation limit')
    source = spec['source']
    if not isinstance(source,dict) or set(source)!={'pos','before'}:
        raise ValueError('Stair relocation source needs pos and before')
    origin = point(source['pos'])
    prior,wall = _stair_or_air(source['before'])
    if prior in AIR_NAMES:
        raise ValueError('Stair relocation requires an existing dry stair')
    model = working.model
    blocked = Counter()

    def record(issue,choice=None):
        blocked[issue['code']] += 1
        if len(result['issues'])<16:
            result['issues'].append(dict(issue,**({'landing':choice} if choice else {})))

    violation = writable(origin)
    if violation or [prior,wall]!=value_at(model,working.walls,origin):
        record(dict(code=violation or 'PATCH_BASE_MISMATCH',position=list(origin)))
        working._unchanged()
        return dict(result,status='infeasible')
    material,props = effective(prior)
    facings = _profiles(spec,'facings',CARDINAL,props['facing'])
    halves = _profiles(spec,'halves',('top','bottom'),props['half'])
    states = {(face,half):normalize(dict(Name=material,Properties=dict(props,facing=face,half=half,shape='straight')))
              for face,half in product(facings,halves)}

    def distance(pos):
        return sum(abs(a-b) for a,b in zip(origin,pos,strict=True))

    eligible = []
    excluded = Counter()
    for pos in product(*(range(lo,hi+1) for lo,hi in zip(landing['lo'],landing['hi'],strict=True))):
        if pos==origin:
            excluded['source'] += 1
        elif writable(pos) or not readable(pos):
            excluded['outside_write_or_protected'] += 1
        elif model.get(pos) not in AIR_NAMES:
            excluded['occupied'] += 1
        else:
            eligible.append(pos)
    eligible.sort(key=lambda pos:(distance(pos),pos))
    planned,within_budget,plans,planning_status = 0,0,[],set()
    bearing = BearingBaseline(model)
    for pos,(face,half) in product(eligible,states):
        if planned>=max_plans:
            break
        planned += 1
        choice = dict(position=list(pos),facing=face,half=half,distance=distance(pos))
        seeds = {origin:'minecraft:air',pos:states[face,half]}
        plan,status,issue = _plan_edit(working,seeds,{origin:False,pos:wall},readable,writable,spec['max_writes'])
        if plan is not None:
            within_budget += 1
            edits = plan['edits']
            overlay = copy(model)
            overlay.blocks = ChainMap(edits,model.blocks)
            _,failure = audit_bearing(bearing,overlay,dict.fromkeys(edits,key),visible=readable)
            if not failure:
                plans.append((choice,plan))
                continue
            issue = dict(code=failure['code'],outside_read_scope=failure['outside_read_scope'])
            status = ('evidence_incomplete' if failure['outside_read_scope']
                      or failure['code']=='DETAIL_BEARING_UNVERIFIED' else 'infeasible')
        planning_status.add(status)
        if issue:
            record(issue,choice)

    def preference(choice):
        return choice['facing']!=props['facing'],choice['half']!=props['half'],choice['position'],choice['facing'],choice['half']

    by_distance = sorted(range(len(plans)),key=lambda i:(plans[i][0]['distance'],len(plans[i][1]['edits']),
                                                          preference(plans[i][0])))
    by_writes = sorted(range(len(plans)),key=lambda i:(len(plans[i][1]['edits']),plans[i][0]['distance'],
                                                        preference(plans[i][0])))
    identity = [package['source_binding'],package['id'],package['revision'],team['fence'],result['task_revisions'],spec]
    visited = set()
    for index in interleave((iter(by_distance),iter(by_writes))):
        if result['attempted']>=max_trials:
            break
        if index in visited:
            continue
        visited.add(index)
        result['attempted'] += 1
        choice,plan = plans[index]
        candidate,issue = _verify_edit(working,package,key,plan,[*identity,choice])
        if issue:
            record(issue,choice)
        else:
            result['candidates'].append(dict(candidate,landing=choice,move_distance=choice['distance']))
    total = len(eligible)*len(states)
    truncated = planned<total or result['attempted']<len(plans)
    objectives = compile_tradeoffs(dict(selection='pareto',objectives=[
        dict(metric='stair_move_distance'),dict(metric='changed_blocks')]),{},extra=('stair_move_distance',))
    candidates,selection = pareto_cohort(result['candidates'],objectives,count=3,
                                         pool_complete=not truncated and 'evidence_incomplete' not in planning_status)
    status = ('candidates_ready' if candidates else 'budget_exhausted' if truncated or 'budget_exhausted' in planning_status
              else 'evidence_incomplete' if 'evidence_incomplete' in planning_status else 'infeasible')
    working._unchanged()
    return dict(result,status=status,candidates=candidates,selection=selection,search_truncated=truncated,
                planning=dict(eligible_positions=len(eligible),possible_placements=total,checked=planned,
                              within_write_budget=within_budget,ready_for_validation=len(plans),
                              excluded=dict(excluded),rejected=dict(blocked)))
