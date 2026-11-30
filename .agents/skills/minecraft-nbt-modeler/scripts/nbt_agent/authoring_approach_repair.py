"""Generate and validate edits to observed blockers in a signed approach."""
from nbt_agent import protocol
from nbt_agent.authoring_detail_candidates import validate_detail_edits
from nbt_building.detail_requirements import compile_detail_checks
from nbt_building.detail_tradeoffs import compile_tradeoffs, pareto_cohort
from nbt_building.operation_route import verify_operation_route
from nbt_building.operation_visibility_repair import approach_repair_options, compile_approach_replacements
from nbt_collision import EPS
from nbt_composition.change_policy import ChangePolicyError
from nbt_composition.object_scene import inside
from nbt_composition.working_model import ModelConflict
from nbt_project.authoring_runs import identifier


def approach_route_preserved(before,after):
    for first,second in zip(before['legs'],after['legs'],strict=True):
        if first['path']!=second['path'] or any(
                later+EPS<earlier for earlier,later in zip(first['segment_widths'],second['segment_widths'],strict=True)):
            return False
    return True


def search_approach_repair(working,package,team,request):
    search = request['search']
    spec = search['approach_repair']
    required = {'check','replacements','max_writes'}
    if (set(search)-{'selection','objectives'}!={'approach_repair'} or search.get('selection','ranked') not in ('ranked','pareto')
            or not isinstance(spec,dict) or not required<=spec.keys()<=required|{'max_trials'}
            or 'feedback' in request or 'limits' in request):
        raise ValueError('Approach repair needs a signed route, replacement rules and a write budget')
    key = identifier(spec['check'])
    mapping = request['task_map']
    if not isinstance(mapping,dict) or set(mapping)!={key}:
        raise ValueError('Map the signed approach check to an execution task')
    task = team['tasks'].get(identifier(mapping[key]))
    if task is None:
        raise ValueError('Approach repair requires an active execution task')
    budget,trials = spec['max_writes'],spec.get('max_trials',32)
    if type(budget) is not int or not 1<=budget<=working.limits['max_written_positions']:
        raise ValueError('Approach repair write budget exceeds the source limit')
    if type(trials) is not int or not 1<=trials<=128:
        raise ValueError('Approach repair accepts 1 to 128 search trials')
    bounds = dict(lo=[0,0,0],hi=[n-1 for n in working.model.size])
    checks = compile_detail_checks(package.get('detail_checks',[]),package['write_boxes'],package['read_boxes'],bounds)
    effect = next((effect for name,kind,effect,_ in checks if name==key and kind=='operation_route'),None)
    if not effect or not effect.get('approaches'):
        raise ValueError('Approach repair requires an operation_route with a signed approach')
    objectives = compile_tradeoffs(search,{name:kind for name,kind,_,_ in checks})
    rules = compile_approach_replacements(spec['replacements'])
    revisions = {name:row['revision'] for name,row in team['tasks'].items()}
    result = dict(package_id=package['id'],package_revision=package['revision'],task_revisions=revisions,
                  check=key,candidates=[],issues=[],proposal_created=False,approval_created=False)

    def finish(status):
        working._unchanged()
        return dict(result,status=status)

    walking,issue = verify_operation_route(working.model,{k:v for k,v in effect.items() if k!='approaches'})
    if issue:
        result['issues'].append(issue)
        return finish('evidence_incomplete' if issue['code']=='OPERATION_ROUTE_UNVERIFIED' else 'infeasible')

    def writable(pos):
        return (inside(pos,task['write_box']) and inside(pos,task['read_box'])
                and not any(inside(pos,box) for box in package['protected_boxes']))

    options,stats,baseline,initial_issue = approach_repair_options(
        working.model,effect,walking,rules,writable=writable,max_writes=budget,max_trials=trials)
    result.update(stats,walking_basis=walking,baseline_approaches=baseline,baseline_visibility_issue=initial_issue)
    candidates = []
    for option in options:
        edits = option['edits']
        try:
            candidate = validate_detail_edits(working,package,task['id'],edits)
        except (protocol.ProtocolError,ModelConflict,ChangePolicyError) as failure:
            code = failure.kind if isinstance(failure,ChangePolicyError) else failure.code
            result['issues'].append(dict(code=code,positions=[list(p) for p in sorted(edits)][:32]))
            continue
        after = next(row for row in candidate['detail_checks'] if row['check']==key)
        if not approach_route_preserved(walking,after) or option['approaches']!=after['approaches']:
            result['issues'].append(dict(code='APPROACH_REPAIR_ROUTE_DRIFT',positions=[list(p) for p in sorted(edits)][:32]))
            continue
        candidate.update(task_patches={task['id']:candidate['patches']},
                         candidate_sha256=protocol.fingerprint('approach_repair',[
                             package['source_binding'],package['revision'],team['fence'],revisions,spec,candidate]))
        candidates.append(candidate)
    if objectives:
        result['candidates'],result['selection'] = pareto_cohort(candidates,objectives,count=3,
            pool_complete=not (stats['search_truncated'] or stats['evidence_incomplete']))
    else:
        result['candidates'] = candidates[:3]
    status = ('candidates_ready' if candidates else 'budget_exhausted' if stats['search_truncated']
              else 'evidence_incomplete' if stats['evidence_incomplete']
              else 'no_change_needed' if baseline else 'infeasible')
    return finish(status)
