"""Offer supported relocations for a blocked, signed occupied worktop approach."""

from nbt_agent import protocol
from nbt_agent.authoring_detail_candidates import validate_detail_edits
from nbt_building.detail_requirements import compile_detail_checks
from nbt_building.detail_tradeoffs import compile_tradeoffs, pareto_cohort
from nbt_building.work_surface import verify_work_surface
from nbt_building.worktop_relocation import compile_relocation, relocation_options, zone_relocation_options
from nbt_composition.change_policy import ChangePolicyError
from nbt_composition.object_scene import inside
from nbt_composition.working_model import ModelConflict
from nbt_project.authoring_runs import identifier


def search_worktop_relocation(working,package,team,request):
    search = request['search']
    spec = search['worktop_relocation']
    required = {'check','source_box','destination_box','max_writes'}
    optional = {'max_trials','max_source_probes','max_moved_items','max_layout_probes','movable','assemblies'}
    if (set(search)-{'selection','objectives'}!={'worktop_relocation'}
            or search.get('selection','ranked') not in ('ranked','pareto')
            or not isinstance(spec,dict) or not required<=spec.keys()<=required|optional
            or 'feedback' in request or 'limits' in request):
        raise ValueError('Occupied relocation needs a signed work surface, authorized boxes, exact states and write budget')
    key = identifier(spec['check'])
    mapping = request['task_map']
    if not isinstance(mapping,dict) or set(mapping)!={key}:
        raise ValueError('Map the signed work surface to one active execution task')
    task = team['tasks'].get(identifier(mapping[key]))
    if task is None:
        raise ValueError('Occupied relocation requires an active execution task')
    budget,limit = spec['max_writes'],spec.get('max_trials',24)
    probe_limit = spec.get('max_source_probes',128)
    group_limit = spec.get('max_moved_items',1)
    layout_limit = spec.get('max_layout_probes',256)
    if type(budget) is not int or not 1<=budget<=working.limits['max_written_positions']:
        raise ValueError('Occupied relocation write budget exceeds source limits')
    if type(limit) is not int or not 1<=limit<=64:
        raise ValueError('Occupied relocation accepts 1 to 64 placement trials')
    if type(probe_limit) is not int or not 1<=probe_limit<=128:
        raise ValueError('Occupied relocation accepts 1 to 128 source probes')
    if type(group_limit) is not int or not 1<=group_limit<=3:
        raise ValueError('Occupied relocation can move up to three furniture items')
    if type(layout_limit) is not int or not 1<=layout_limit<=1024:
        raise ValueError('Occupied relocation accepts 1 to 1024 joint layout probes')
    size = working.model.size
    read = package['read_boxes']
    bounds = dict(lo=[0]*3,hi=[n-1 for n in size])
    checks = compile_detail_checks(package.get('detail_checks',[]),package['write_boxes'],read,bounds)
    surface = next((effect for name,kind,effect,_ in checks if name==key and kind=='work_surface'),None)
    tier = surface.get('step',{}).get('surface',{}) if surface else {}
    if surface is None or not any(plane.get(name) for plane in (surface,tier) for name in ('occupied_access','use_zones')):
        raise ValueError('Worktop relocation requires signed occupied access or use zones')
    config = compile_relocation(spec,size)
    if (any(not inside(p,task['read_box']) for p in surface['read_box'])
            or any(not inside(p,task['write_box']) or not inside(p,task['read_box'])
                   for box in (config['source_box'],config['destination_box']) for p in box)):
        protocol.error('SCOPE_EXCEEDED','台面、占用来路和移位范围须在执行任务授权区内',details=dict(check=key))
    objectives = compile_tradeoffs(search,{name:kind for name,kind,_,_ in checks},extra=('worktop_move_distance',))
    revisions = {task['id']:task['revision']}
    result = dict(package_id=package['id'],package_revision=package['revision'],task_revisions=revisions,
                  check=key,candidates=[],issues=[],proposal_created=False,approval_created=False,
                  source_probes=0,unverified_source_probes=0,blockers=[],placement_trials=0,eligible_placements=0,
                  excluded_by_write_budget=0,source_search_truncated=False,layout_probes=0,layout_search_truncated=False,
                  search_truncated=False)

    def finish(status):
        working._unchanged()
        return dict(result,status=status)

    start = working.context.get('start')
    _,issue = verify_work_surface(working.model,surface,start=start)
    if issue is None:
        return finish('no_change_needed')
    result['baseline_issue'] = issue
    zone_issue = issue['code']=='WORK_SURFACE_ZONE_TOO_SMALL'
    if not zone_issue and issue['code']!='WORK_SURFACE_OCCUPIED_ROUTE_BLOCKED':
        return finish('evidence_incomplete' if issue['code']=='WORK_SURFACE_OCCUPIED_ROUTE_UNVERIFIED'
                      else 'unsupported_failure')
    if zone_issue and not issue['blockers']:
        return finish('evidence_incomplete' if issue['unverified_half_cells'] else 'no_verified_relocation')
    if budget<2:
        result['issues'].append(dict(code='WORKTOP_RELOCATION_WRITE_BUDGET',required_writes=2))
        return finish('budget_exhausted')
    plane = tier if issue.get('tier')=='step' else surface

    def readable(pos):
        return inside(pos,task['read_box']) and any(inside(pos,box) for box in read)

    def writable(pos):
        return (inside(pos,task['write_box']) and pos not in working.walls
                and not any(inside(pos,box) for box in package['protected_boxes']))

    options = dict(writable=writable,readable=readable,max_source_probes=probe_limit,
                   max_moved_items=group_limit,max_layout_probes=layout_limit)
    if zone_issue:
        plans,stats = zone_relocation_options(working.model,surface,issue,config,start=start,**options)
    else:
        plans,stats = relocation_options(working.model,plane['occupied_access'],issue,config,**options)
    affordable = [plan for plan in plans if len(plan['edits'])<=budget]
    result.update(stats,eligible_placements=len(plans),excluded_by_write_budget=len(plans)-len(affordable),
                  search_truncated=stats['source_search_truncated'] or stats['layout_search_truncated']
                                   or len(affordable)>limit)
    if plans and not affordable:
        result['issues'].append(dict(code='WORKTOP_RELOCATION_WRITE_BUDGET',
                                     required_writes=min(len(plan['edits']) for plan in plans)))
        return finish('budget_exhausted')
    candidates = []
    for plan in affordable[:limit]:
        edits = plan.pop('edits')
        result['placement_trials'] += 1
        try:
            verified = validate_detail_edits(working,package,task['id'],edits)
        except (protocol.ProtocolError,ModelConflict,ChangePolicyError) as failure:
            code = failure.kind if isinstance(failure,ChangePolicyError) else failure.code
            details = failure.details if code=='DETAIL_CHECK_FAILED' else {}
            result['issues'].append(dict(plan,code=code,**({'details':details} if details else {})))
            continue
        proof = next(row for row in verified['detail_checks'] if row['check']==key)
        if issue.get('tier')=='step':
            proof = proof['step']
        move = dict(plan)
        if access := proof.get('occupied_access'):
            move.update(occupied_length=access['total_length'],minimum_width=access['minimum_width'])
        if zone_issue:
            move.update(cleared_zone=issue['zone'],zone=proof['use_zones'][issue['zone']])
        binding = [package['source_binding'],package['revision'],team['fence'],revisions,spec,verified['patches'],
                   verified['model_sha256']]
        candidates.append(dict(**verified,relocation=move,task_patches={task['id']:verified['patches']},
                               candidate_sha256=protocol.fingerprint('worktop_relocation',binding)))
    def rank(row):
        move = row['relocation']
        return (move.get('occupied_length',0),-move.get('minimum_width',0),move['move_distance'],
                [item['destination'] for item in move.get('items',[move])])

    candidates.sort(key=rank)
    if objectives:
        result['candidates'],result['selection'] = pareto_cohort(candidates,objectives,count=3,
            pool_complete=not (result['search_truncated'] or result['unverified_source_probes']))
    else:
        result['candidates'] = candidates[:3]
    status = ('candidates_ready' if candidates else 'budget_exhausted' if result['search_truncated']
              else 'evidence_incomplete' if result['unverified_source_probes'] else 'no_verified_relocation')
    return finish(status)
